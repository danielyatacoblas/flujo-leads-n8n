"""Emparejado de carpetas de Google Drive con pacientes del CRM — sin renombrar nada.

Caso ficticio: "Clínica Ejemplo de Rehabilitación". Hay ~3.200 carpetas de
historia clínica en Drive, con nombres escritos a mano durante años, y ~3.000
Contactos (pacientes) en Zoho CRM. Se quiere que cada Contacto guarde el ID de
su carpeta (campo custom `Drive_Folder_ID`) SIN renombrar ni mover ninguna
carpeta: el archivo de la clínica se queda como está.

PRIVACIDAD (datos de salud, RGPD art. 9)
    En el CRM solo vive el ID de la carpeta. El contenido clínico se queda en
    Drive, con sus permisos. Este módulo solo ve nombres y códigos de carpeta:
    nunca abre ni lee los documentos. Toda la data de ejemplo es SINTÉTICA.

Estrategia, de más a menos segura:
    1. Clave fuerte: el código `PAC-00001` en el nombre de la carpeta → vínculo
       directo.
    2. Nombre normalizado (minúsculas, sin tildes, sin puntuación, sin sufijos
       societarios, palabras ordenadas): "García López, María" == "maria garcia
       lopez".
    3. Segundo apellido omitido ("María García"): nunca se vincula sola, va a
       revisión (en salud es peor vincular mal que vincular tarde).
    4. Similitud propia (ratio de Levenshtein sobre las palabras ordenadas) con
       bloqueo por llaves para no comparar 3.200 × 3.000 pares.

Franjas: >= 0.92 `vincular` · 0.80–0.92 `revision` · < 0.80 `sin_pareja`.
Si dos carpetas caen en el mismo paciente, o un paciente empata con otro,
el resultado es `revision`: NUNCA se vincula solo.

Solo librería estándar. El espejo JS para el nodo Code de n8n está en
workflows/src/emparejar_carpetas.js (paridad cubierta por tests).
"""
from __future__ import annotations

import math
import re
import sys
import time
import unicodedata

# ── Parámetros (los mismos valores en el espejo JS) ─────────────────────────
UMBRAL_VINCULAR = 0.92
UMBRAL_REVISION = 0.80
PISO_INFORMATIVO = 0.70     # por debajo no se calcula el score exacto (se informa 0.0)
MARGEN_EMPATE = 0.03        # dos candidatos a menos de esto → ambiguo → revisión
MAX_CANDIDATOS = 30         # candidatos que sobreviven al bloqueo por llaves
LARGO_LLAVE = 3             # prefijo y sufijo de cada palabra: llaves de bloqueo
SCORE_APELLIDO_OMITIDO = 0.90

# Palabras que ensucian el nombre de la carpeta y no identifican a nadie.
_PALABRAS_RUIDO = {"copia", "duplicado"}

# Sufijos societarios (por si entra una mutua o empresa). Orden: de más largo a
# más corto, para que "s l u" no se confunda con "s l".
_SUFIJOS = (("s", "l", "u"), ("s", "l", "p"), ("s", "c", "p"),
            ("s", "l"), ("s", "a"), ("slu",), ("slp",), ("scp",),
            ("sl",), ("sa",))

_RE_CODIGO = re.compile(r"pac[-_ ]?([0-9]{5})")


# ── Normalización ───────────────────────────────────────────────────────────

def _sin_tildes(s: str) -> str:
    """Quita marcas diacríticas (rango U+0300–U+036F, igual que el espejo JS)."""
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if not "̀" <= c <= "ͯ")


def extraer_codigo(texto) -> str:
    """Devuelve el código `PAC-00001` que aparezca en el texto, o ''."""
    m = _RE_CODIGO.search(str(texto or "").lower())
    return "PAC-" + m.group(1) if m else ""


def _quitar_sufijo(tokens: list[str]) -> list[str]:
    for suf in _SUFIJOS:
        n = len(suf)
        if len(tokens) > n and tuple(tokens[-n:]) == suf:
            return tokens[:-n]
    return tokens


def normalizar_nombre(texto) -> str:
    """Clave de comparación: minúsculas, sin tildes, sin código, sin
    puntuación, sin sufijos societarios y con las palabras ordenadas.

    El orden alfabético hace que "Apellido, Nombre" y "Nombre Apellido" den la
    misma clave.
    """
    s = _sin_tildes(str(texto or "")).lower()
    s = _RE_CODIGO.sub(" ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    tokens = [t for t in s.split() if t not in _PALABRAS_RUIDO]
    return " ".join(sorted(_quitar_sufijo(tokens)))


# ── Similitud: Levenshtein propio (sin difflib ni dependencias) ─────────────

def distancia_levenshtein(a: str, b: str, tope: int | None = None) -> int | None:
    """Distancia de edición entre `a` y `b`.

    Con `tope` calcula solo una banda alrededor de la diagonal y devuelve
    `None` en cuanto la distancia es seguro mayor que `tope` (mucho más rápido
    para descartar candidatos lejanos). Sin `tope` es el algoritmo clásico.
    """
    la, lb = len(a), len(b)
    if tope is not None and abs(la - lb) > tope:
        return None
    inf = la + lb + 1
    prev = list(range(lb + 1))
    for i in range(1, la + 1):
        lo, hi = 1, lb
        if tope is not None:
            lo, hi = max(1, i - tope), min(lb, i + tope)
        cur = [inf] * (lb + 1)
        minimo = inf
        if lo == 1:
            cur[0] = i
            minimo = i
        ai = a[i - 1]
        for j in range(lo, hi + 1):
            v = prev[j - 1] + (0 if ai == b[j - 1] else 1)
            t = prev[j] + 1
            if t < v:
                v = t
            t = cur[j - 1] + 1
            if t < v:
                v = t
            cur[j] = v
            if v < minimo:
                minimo = v
        if tope is not None and minimo > tope:
            return None
        prev = cur
    d = prev[lb]
    if tope is not None and d > tope:
        return None
    return d


def ratio_levenshtein(a: str, b: str) -> float:
    """Similitud 0..1 = 1 − distancia / largo del más largo."""
    m = max(len(a), len(b))
    if m == 0:
        return 0.0
    return 1 - distancia_levenshtein(a, b) / m


def _redondear(x: float) -> float:
    # floor(x·10⁴ + 0.5) en vez de round(): mismo resultado en Python y JS.
    return math.floor(x * 10000 + 0.5) / 10000


# ── Índices ─────────────────────────────────────────────────────────────────

def nombre_completo(paciente: dict) -> str:
    return " ".join(
        f"{paciente.get('nombre', '')} {paciente.get('apellidos', '')}".split())


def _clave_sin_segundo_apellido(paciente: dict) -> str:
    """Clave con nombre + primer apellido ('' si no hay dos apellidos)."""
    aps = str(paciente.get("apellidos", "")).split()
    if len(aps) < 2:
        return ""
    return normalizar_nombre(f"{paciente.get('nombre', '')} {aps[0]}")


def _llaves(clave: str) -> set[str]:
    """Llaves de bloqueo: primeras y últimas letras de cada palabra. Con las
    dos, un error de tipeo al principio de una palabra no la deja fuera."""
    llaves = set()
    for t in clave.split(" "):
        llaves.add(t[:LARGO_LLAVE])
        llaves.add("$" + t[-LARGO_LLAVE:])
    return llaves


def _indexar_pacientes(pacientes: list[dict]) -> dict:
    por_codigo: dict[str, int] = {}
    por_clave: dict[str, list[int]] = {}
    por_corta: dict[str, list[int]] = {}
    por_prefijo: dict[str, list[int]] = {}
    claves: list[str] = []
    for i, p in enumerate(pacientes):
        cod = extraer_codigo(p.get("codigo_paciente"))
        if cod and cod not in por_codigo:
            por_codigo[cod] = i
        clave = normalizar_nombre(nombre_completo(p))
        claves.append(clave)
        if not clave:
            continue
        por_clave.setdefault(clave, []).append(i)
        corta = _clave_sin_segundo_apellido(p)
        if corta:
            por_corta.setdefault(corta, []).append(i)
        for pref in _llaves(clave):
            por_prefijo.setdefault(pref, []).append(i)
    return {"por_codigo": por_codigo, "por_clave": por_clave,
            "por_corta": por_corta, "por_prefijo": por_prefijo,
            "claves": claves}


# ── Emparejado ──────────────────────────────────────────────────────────────

def _resultado(carpeta: dict, paciente: dict | None, score: float,
               franja: str, motivo: str) -> dict:
    return {
        "folder_id": carpeta.get("folder_id", ""),
        "nombre": carpeta.get("nombre", ""),
        "id_crm": paciente.get("id_crm", "") if paciente else "",
        "score": _redondear(score),
        "franja": franja,
        "motivo": motivo,
    }


def _candidatos_similares(clave: str, ind: dict) -> list[tuple[float, int]]:
    """Bloqueo por llaves + Levenshtein con banda. Devuelve (ratio, idx)
    de los candidatos con ratio >= PISO_INFORMATIVO, mejores primero."""
    cuenta: dict[int, int] = {}
    for pref in _llaves(clave):
        for i in ind["por_prefijo"].get(pref, ()):
            cuenta[i] = cuenta.get(i, 0) + 1
    ordenados = sorted(cuenta.items(), key=lambda kv: (-kv[1], kv[0]))
    ordenados = ordenados[:MAX_CANDIDATOS]
    salida = []
    for i, _ in ordenados:
        otra = ind["claves"][i]
        m = max(len(clave), len(otra))
        d = distancia_levenshtein(clave, otra, (3 * m) // 10)
        if d is None:
            continue
        salida.append((1 - d / m, i))
    salida.sort(key=lambda t: (-t[0], t[1]))
    return salida


def _evaluar_carpeta(carpeta: dict, pacientes: list[dict], ind: dict) -> dict:
    nombre = carpeta.get("nombre", "")

    # 1) Clave fuerte
    codigo = extraer_codigo(nombre)
    if codigo:
        i = ind["por_codigo"].get(codigo)
        if i is not None:
            return _resultado(carpeta, pacientes[i], 1.0, "vincular", "codigo")
        return _resultado(carpeta, None, 0.0, "revision", "codigo_desconocido")

    clave = normalizar_nombre(nombre)
    if not clave:
        return _resultado(carpeta, None, 0.0, "sin_pareja", "nombre_vacio")

    # 2) Nombre normalizado idéntico
    lista = ind["por_clave"].get(clave)
    if lista:
        if len(lista) == 1:
            return _resultado(carpeta, pacientes[lista[0]], 1.0, "vincular",
                              "nombre_exacto")
        return _resultado(carpeta, pacientes[lista[0]], 1.0, "revision",
                          "homonimo")

    # 3) Segundo apellido omitido: siempre a revisión
    lista = ind["por_corta"].get(clave)
    if lista:
        motivo = ("segundo_apellido_omitido" if len(lista) == 1 else "ambiguo")
        return _resultado(carpeta, pacientes[lista[0]], SCORE_APELLIDO_OMITIDO,
                          "revision", motivo)

    # 4) Similitud
    cands = _candidatos_similares(clave, ind)
    if not cands or cands[0][0] < UMBRAL_REVISION:
        if cands:
            return _resultado(carpeta, None, cands[0][0], "sin_pareja",
                              "sin_candidato_suficiente")
        return _resultado(carpeta, None, 0.0, "sin_pareja", "sin_candidato")
    mejor = cands[0]
    if (len(cands) > 1 and cands[1][0] >= UMBRAL_REVISION
            and mejor[0] - cands[1][0] < MARGEN_EMPATE):
        return _resultado(carpeta, pacientes[mejor[1]], mejor[0], "revision",
                          "ambiguo")
    if mejor[0] >= UMBRAL_VINCULAR:
        return _resultado(carpeta, pacientes[mejor[1]], mejor[0], "vincular",
                          "similitud")
    return _resultado(carpeta, pacientes[mejor[1]], mejor[0], "revision",
                      "similitud_media")


def emparejar(pacientes: list[dict], carpetas: list[dict]) -> list[dict]:
    """Empareja cada carpeta con un paciente. Una fila por carpeta:
    folder_id, nombre, id_crm (candidato), score, franja, motivo."""
    ind = _indexar_pacientes(pacientes)
    resultados = [_evaluar_carpeta(c, pacientes, ind) for c in carpetas]

    # Dos carpetas "seguras" para el mismo paciente → nunca se vincula sola:
    # alguien debe decidir cuál es la historia buena.
    grupos: dict[str, list[int]] = {}
    for k, r in enumerate(resultados):
        if r["franja"] == "vincular":
            grupos.setdefault(r["id_crm"], []).append(k)
    for ks in grupos.values():
        if len(ks) > 1:
            for k in ks:
                resultados[k]["franja"] = "revision"
                resultados[k]["motivo"] = "carpeta_duplicada"
    return resultados


def resumen(resultados: list[dict]) -> dict:
    """Conteos por franja y por motivo."""
    por_motivo: dict[str, int] = {}
    for r in resultados:
        por_motivo[r["motivo"]] = por_motivo.get(r["motivo"], 0) + 1
    return {
        "total": len(resultados),
        "vincular": sum(1 for r in resultados if r["franja"] == "vincular"),
        "revision": sum(1 for r in resultados if r["franja"] == "revision"),
        "sin_pareja": sum(1 for r in resultados if r["franja"] == "sin_pareja"),
        "por_motivo": dict(sorted(por_motivo.items())),
    }


# ── Carpeta de un paciente nuevo (idempotente) ──────────────────────────────

def indexar_drive(carpetas: list[dict]) -> dict[str, str]:
    """Índice código → folder_id con las carpetas que ya existen en Drive.
    Si un código aparece dos veces, gana la primera."""
    indice: dict[str, str] = {}
    for c in carpetas:
        cod = extraer_codigo(c.get("nombre"))
        if cod and cod not in indice:
            indice[cod] = c.get("folder_id", "")
    return indice


def crear_carpeta_si_falta(paciente: dict, drive_index) -> dict:
    """Decide si hay que crear la carpeta de un paciente. Idempotente:
    llamarla dos veces con el mismo paciente nunca crea dos carpetas.

    `drive_index` es el dict de `indexar_drive` (o la lista de carpetas, que se
    indexa aquí). No crea nada: devuelve la acción y el nombre a usar.
    """
    if not isinstance(drive_index, dict):
        drive_index = indexar_drive(drive_index)
    codigo = extraer_codigo(paciente.get("codigo_paciente"))
    base = {"codigo_paciente": codigo, "id_crm": paciente.get("id_crm", ""),
            "nombre_carpeta": "", "folder_id": ""}
    if not codigo:
        return {**base, "accion": "error", "motivo": "sin_codigo_paciente"}
    folder_crm = str(paciente.get("folder_id", "") or "").strip()
    if folder_crm:
        return {**base, "accion": "existente", "motivo": "folder_id_en_crm",
                "folder_id": folder_crm}
    if codigo in drive_index:
        return {**base, "accion": "existente", "motivo": "codigo_en_drive",
                "folder_id": drive_index[codigo]}
    nombre = " ".join(str(paciente.get("nombre", "")).split())
    apellidos = " ".join(str(paciente.get("apellidos", "")).split())
    etiqueta = f"{apellidos}, {nombre}" if apellidos and nombre else (apellidos or nombre)
    return {**base, "accion": "crear", "motivo": "sin_carpeta",
            "nombre_carpeta": f"{codigo} - {etiqueta}"}


# ── Uso desde la terminal ───────────────────────────────────────────────────

def main() -> None:
    import csv
    from pathlib import Path
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    datos = Path(__file__).resolve().parent.parent / "data"
    with (datos / "clinica_pacientes_crm.csv").open(encoding="utf-8", newline="") as f:
        pacientes = list(csv.DictReader(f))
    with (datos / "clinica_carpetas_drive.csv").open(encoding="utf-8", newline="") as f:
        carpetas = list(csv.DictReader(f))
    t0 = time.perf_counter()
    res = emparejar(pacientes, carpetas)
    seg = time.perf_counter() - t0
    r = resumen(res)
    print(f"{r['total']} carpetas · {len(pacientes)} pacientes · {seg:.2f} s")
    print(f"  vincular {r['vincular']} · revision {r['revision']} · "
          f"sin_pareja {r['sin_pareja']}")
    for motivo, n in r["por_motivo"].items():
        print(f"    {motivo}: {n}")


if __name__ == "__main__":
    main()
