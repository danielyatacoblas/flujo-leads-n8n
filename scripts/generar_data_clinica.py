#!/usr/bin/env python3
"""Genera data SINTÉTICA de una "Clínica Ejemplo de Rehabilitación" (ficticia).

    python scripts/generar_data_clinica.py

Escribe en data/:
  clinica_pacientes_crm.csv    ~3.000 pacientes (Contactos de Zoho CRM)
  clinica_carpetas_drive.csv   3.200 carpetas de historia clínica en Drive
  clinica_verdad_terreno.csv   a quién pertenece de verdad cada carpeta (solo
                               para medir aciertos en los tests)

PRIVACIDAD: todo es inventado y reproducible (semilla fija). Solo hay nombres,
códigos PAC-xxxxx, correos @example.com, fechas y rutas. No hay DNI/NIF ni
ningún contenido clínico. Es una combinación aleatoria de nombres y apellidos
comunes: cualquier parecido con una persona real es casualidad.

Casos incluidos a propósito (columna `caso` de la verdad de terreno):
  nombre_exacto · codigo (PAC-xxxxx en el nombre) · solo_codigo · mayus_tildes
  · orden_invertido ("Apellido1 Apellido2, Nombre") · sin_ap2 (segundo
  apellido omitido) · tipeo · duplicado (dos carpetas del mismo paciente)
  · ambiguo (dos pacientes casi iguales) · homonimo (mismo nombre, dos
  pacientes) · sin_registro (alta antigua sin Contacto en el CRM).
"""
from __future__ import annotations

import csv
import random
import sys
from datetime import date, timedelta
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# La data se genera con la MISMA normalización que usa el emparejador: así el
# generador puede garantizar que los pacientes "normales" no se parecen entre sí
# y que solo hay ambigüedad donde la pedimos a propósito.
from src.emparejar_carpetas import normalizar_nombre, ratio_levenshtein  # noqa: E402

DATA = ROOT / "data"
RNG = random.Random(20260601)   # reproducible: mismos datos en cada corrida

N_PACIENTES = 3000
N_CARPETAS = 3200
N_PARES_AMBIGUO_TIPEO = 10
N_PARES_AMBIGUO_APELLIDO = 5
N_PARES_HOMONIMO = 5
N_SIN_CARPETA = 200        # pacientes recién dados de alta, aún sin carpeta
N_DUPLICADAS = 130
N_SIN_REGISTRO = 270       # carpetas de altas antiguas sin Contacto en el CRM

NOMBRES = [
    "Alejandro", "Álvaro", "Andrés", "Antonio", "Carlos", "Daniel", "David",
    "Diego", "Eduardo", "Emilio", "Enrique", "Fernando", "Francisco", "Gonzalo",
    "Héctor", "Hugo", "Ignacio", "Javier", "Jorge", "José", "Juan", "Julián",
    "Luis", "Manuel", "Marcos", "Miguel", "Nicolás", "Óscar", "Pablo", "Pedro",
    "Rafael", "Raúl", "Ricardo", "Rubén", "Sergio", "Tomás", "Víctor",
    "Adriana", "Alicia", "Ana", "Beatriz", "Blanca", "Carmen", "Clara",
    "Cristina", "Elena", "Eva", "Inés", "Irene", "Isabel", "Julia", "Laura",
    "Lucía", "Marta", "María", "Mónica", "Natalia", "Nuria", "Olga", "Paula",
    "Pilar", "Raquel", "Rosa", "Sara", "Silvia", "Sonia", "Teresa", "Valeria",
    "Verónica",
]
APELLIDOS = [
    "García", "Fernández", "González", "Rodríguez", "López", "Martínez",
    "Sánchez", "Pérez", "Gómez", "Martín", "Jiménez", "Ruiz", "Hernández",
    "Díaz", "Moreno", "Muñoz", "Álvarez", "Romero", "Alonso", "Gutiérrez",
    "Navarro", "Torres", "Domínguez", "Vázquez", "Ramos", "Gil", "Ramírez",
    "Serrano", "Blanco", "Molina", "Morales", "Suárez", "Ortega", "Delgado",
    "Castro", "Ortiz", "Rubio", "Marín", "Sanz", "Núñez", "Iglesias", "Medina",
    "Garrido", "Cortés", "Castillo", "Santos", "Lozano", "Guerrero", "Cano",
    "Prieto", "Méndez", "Cruz", "Calvo", "Gallego", "Vidal", "León", "Márquez",
    "Herrera", "Peña", "Flores", "Cabrera", "Campos", "Vega", "Fuentes",
    "Carrasco", "Díez", "Reyes", "Caballero", "Nieto", "Aguilar", "Pascual",
    "Santana", "Herrero", "Montero", "Lorenzo", "Hidalgo", "Giménez", "Ibáñez",
    "Ferrer", "Durán", "Santiago", "Benítez", "Mora", "Vicente", "Vargas",
    "Arias", "Carmona", "Crespo", "Román", "Pastor", "Soto", "Sáez", "Velasco",
    "Moya", "Soler", "Parra", "Esteban", "Bravo", "Gallardo", "Rojas",
]

_ABC = "abcdefghijklmnopqrstuvwxyz"


def _sin_tildes(s: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", s)
                   if not "̀" <= c <= "ͯ")


# ── Registro: garantiza que los pacientes "normales" no se parezcan ─────────

class Registro:
    """Rechaza un nombre nuevo si se parece demasiado a uno ya aceptado.

    Compara solo contra los que comparten al menos 2 prefijos de palabra
    (rápido) y rechaza ratio >= 0.72 o igual clave "nombre + primer apellido".
    """

    def __init__(self) -> None:
        self.prefijos: dict[str, list[str]] = {}
        self.claves: set[str] = set()
        self.cortas: set[str] = set()

    @staticmethod
    def _corta(nombre: str, apellidos: str) -> str:
        return normalizar_nombre(f"{nombre} {apellidos.split()[0]}")

    def acepta(self, nombre: str, apellidos: str) -> bool:
        clave = normalizar_nombre(f"{nombre} {apellidos}")
        if clave in self.claves or self._corta(nombre, apellidos) in self.cortas:
            return False
        cuenta: dict[str, int] = {}
        for pref in {t[:3] for t in clave.split()}:
            for otra in self.prefijos.get(pref, ()):
                cuenta[otra] = cuenta.get(otra, 0) + 1
        for otra, n in cuenta.items():
            if n >= 2 and ratio_levenshtein(clave, otra) >= 0.72:
                return False
        return True

    def agrega(self, nombre: str, apellidos: str) -> None:
        clave = normalizar_nombre(f"{nombre} {apellidos}")
        self.claves.add(clave)
        self.cortas.add(self._corta(nombre, apellidos))
        for pref in {t[:3] for t in clave.split()}:
            self.prefijos.setdefault(pref, []).append(clave)


def _persona_nueva(reg: Registro) -> tuple[str, str]:
    while True:
        nombre = RNG.choice(NOMBRES)
        a1, a2 = RNG.sample(APELLIDOS, 2)
        apellidos = f"{a1} {a2}"
        if reg.acepta(nombre, apellidos):
            reg.agrega(nombre, apellidos)
            return nombre, apellidos


# ── Variantes de nombre de carpeta ──────────────────────────────────────────

def _tipeo(s: str) -> str:
    """1 error de tipeo (2 si el nombre es largo): sustituir, borrar, cambiar
    de orden dos letras o insertar una."""
    veces = 2 if len(s) >= 22 and RNG.random() < 0.5 else 1
    for _ in range(veces):
        pos = [i for i, c in enumerate(s) if c.isalpha()]
        i = RNG.choice(pos)
        op = RNG.choice(("sub", "del", "swap", "ins"))
        if op == "swap" and i + 1 < len(s) and s[i + 1].isalpha() and s[i] != s[i + 1]:
            s = s[:i] + s[i + 1] + s[i] + s[i + 2:]
        elif op == "del":
            s = s[:i] + s[i + 1:]
        elif op == "ins":
            s = s[:i] + RNG.choice(_ABC) + s[i:]
        else:
            s = s[:i] + RNG.choice([c for c in _ABC if c != s[i].lower()]) + s[i + 1:]
    return s


def _nombre_carpeta(p: dict, caso: str) -> str:
    completo = f"{p['nombre']} {p['apellidos']}"
    if caso == "nombre_exacto":
        return completo
    if caso == "codigo":
        return RNG.choice((f"{p['codigo']} - {completo}", f"{completo} ({p['codigo']})"))
    if caso == "solo_codigo":
        return p["codigo"]
    if caso == "mayus_tildes":
        return RNG.choice((completo.upper(), _sin_tildes(completo).lower(),
                           _sin_tildes(completo).upper()))
    if caso == "orden_invertido":
        return f"{p['apellidos']}, {p['nombre']}"
    if caso == "sin_ap2":
        return f"{p['nombre']} {p['apellidos'].split()[0]}"
    if caso == "tipeo":
        return _tipeo(completo)
    raise ValueError(caso)


CASOS_PRIMARIA = ("codigo", "nombre_exacto", "mayus_tildes", "orden_invertido",
                  "sin_ap2", "tipeo", "solo_codigo")
PESOS_PRIMARIA = (18, 30, 14, 14, 6, 14, 4)


def _fecha(desde: date, hasta: date) -> str:
    return (desde + timedelta(days=RNG.randint(0, (hasta - desde).days))).isoformat()


def main() -> None:
    reg = Registro()
    pacientes: list[dict] = []     # cada uno: nombre, apellidos, (codigo, id_crm al final)
    carpetas: list[dict] = []      # nombre, owner (dict paciente|None), caso, rival, ruta?

    def nuevo(nombre: str, apellidos: str) -> dict:
        p = {"nombre": nombre, "apellidos": apellidos,
             "estado": "activo" if RNG.random() < 0.82 else "alta"}
        pacientes.append(p)
        return p

    def carpeta(nombre: str, owner: dict | None, caso: str, rival: dict | None = None,
                fuerza_archivo: bool = False) -> dict:
        c = {"nombre": nombre, "owner": owner, "caso": caso, "rival": rival,
             "archivo": fuerza_archivo}
        carpetas.append(c)
        return c

    # 1) Casos ambiguos y homónimos (se crean primero: se saltan la regla de "no parecerse")
    for _ in range(N_PARES_AMBIGUO_TIPEO):
        # A y B difieren en 1 letra de un apellido; la carpeta difiere en OTRA
        # letra de ese mismo lugar: queda a distancia 1 de los dos → empate.
        while True:
            nombre = RNG.choice(NOMBRES)
            apellidos = " ".join(RNG.sample(APELLIDOS, 2))
            a1, a2 = apellidos.split()
            cand = [i for i in range(1, len(a2) - 1) if a2[i] in _ABC]
            if not cand or not reg.acepta(nombre, apellidos):
                continue
            i = RNG.choice(cand)
            c1, c2 = RNG.sample([c for c in _ABC if c != a2[i]], 2)
            a2_b = a2[:i] + c1 + a2[i + 1:]
            a2_f = a2[:i] + c2 + a2[i + 1:]
            if normalizar_nombre(f"{nombre} {a1} {a2_b}") in reg.claves:
                continue
            break
        reg.agrega(nombre, apellidos)
        reg.agrega(nombre, f"{a1} {a2_b}")
        pa = nuevo(nombre, apellidos)
        pb = nuevo(nombre, f"{a1} {a2_b}")
        carpeta(f"{nombre} {a1} {a2_f}", pa, "ambiguo", pb)
        carpeta(f"{nombre} {a1} {a2_b}", pb, "nombre_exacto")

    for _ in range(N_PARES_AMBIGUO_APELLIDO):
        # Mismo nombre y primer apellido, distinto segundo apellido; la carpeta
        # omite el segundo apellido → no se sabe de cuál de los dos es.
        while True:
            nombre = RNG.choice(NOMBRES)
            a1, a2a, a2b = RNG.sample(APELLIDOS, 3)
            ka = normalizar_nombre(f"{nombre} {a1} {a2a}")
            kb = normalizar_nombre(f"{nombre} {a1} {a2b}")
            if (ratio_levenshtein(ka, kb) < 0.70 and reg.acepta(nombre, f"{a1} {a2a}")):
                break
        reg.agrega(nombre, f"{a1} {a2a}")
        reg.agrega(nombre, f"{a1} {a2b}")
        pa = nuevo(nombre, f"{a1} {a2a}")
        pb = nuevo(nombre, f"{a1} {a2b}")
        carpeta(f"{nombre} {a1}", pa, "ambiguo", pb)
        carpeta(f"{nombre} {a1} {a2b}", pb, "nombre_exacto")

    for _ in range(N_PARES_HOMONIMO):
        nombre, apellidos = _persona_nueva(reg)
        pa = nuevo(nombre, apellidos)
        pb = nuevo(nombre, apellidos)         # mismo nombre, otro paciente
        carpeta(f"{nombre} {apellidos}", pa, "homonimo", pb)
        carpeta("__CODIGO__", pb, "codigo")   # se completa cuando hay códigos

    especiales = len(pacientes)

    # 2) Pacientes normales
    regulares: list[dict] = []
    while len(pacientes) < N_PACIENTES:
        nombre, apellidos = _persona_nueva(reg)
        regulares.append(nuevo(nombre, apellidos))

    # 3) Códigos y IDs del CRM: orden mezclado, así los casos especiales no
    #    quedan todos juntos al principio.
    RNG.shuffle(pacientes)
    for n, p in enumerate(pacientes, start=1):
        p["codigo"] = f"PAC-{n:05d}"
        p["id_crm"] = f"crm_{n:06d}"
    for c in carpetas:
        if c["nombre"] == "__CODIGO__":
            c["nombre"] = _nombre_carpeta(c["owner"], "codigo")

    # 4) Carpeta principal de cada paciente normal (salvo los recién dados de alta)
    sin_carpeta = set(id(p) for p in RNG.sample(regulares, N_SIN_CARPETA))
    for p in regulares:
        if id(p) in sin_carpeta:
            p["estado"] = "activo"
            continue
        caso = RNG.choices(CASOS_PRIMARIA, PESOS_PRIMARIA)[0]
        carpeta(_nombre_carpeta(p, caso), p, caso)

    # 5) Duplicadas: segunda carpeta del mismo paciente (copia en el archivo)
    ids_regulares = {id(p) for p in regulares}
    candidatas = [c for c in carpetas
                  if id(c["owner"]) in ids_regulares and c["caso"] in
                  ("nombre_exacto", "codigo", "mayus_tildes", "orden_invertido")]
    for c in RNG.sample(candidatas, N_DUPLICADAS):
        p = c["owner"]
        var = RNG.choice((f"{p['nombre']} {p['apellidos']} (copia)",
                          f"{p['apellidos']}, {p['nombre']}",
                          f"{p['nombre']} {p['apellidos']}"))
        c["caso"] = "duplicado"
        carpeta(var, p, "duplicado", fuerza_archivo=True)

    # 6) Altas antiguas sin Contacto en el CRM
    for _ in range(N_SIN_REGISTRO):
        nombre, apellidos = _persona_nueva(reg)
        caso = RNG.choice(("nombre_exacto", "nombre_exacto", "orden_invertido",
                           "mayus_tildes"))
        p = {"nombre": nombre, "apellidos": apellidos, "codigo": ""}
        carpeta(_nombre_carpeta(p, caso), None, "sin_registro", fuerza_archivo=True)

    assert len(pacientes) == N_PACIENTES, len(pacientes)
    assert len(carpetas) == N_CARPETAS, len(carpetas)

    # 7) Salida: rutas, fechas, ids de carpeta (todo falso)
    RNG.shuffle(carpetas)
    ids: set[str] = set()
    filas_drive, filas_verdad = [], []
    for c in carpetas:
        while True:
            fid = "drv_" + "".join(RNG.choices(_ABC + "0123456789", k=14))
            if fid not in ids:
                ids.add(fid)
                break
        owner = c["owner"]
        if c["archivo"] or (owner and owner["estado"] == "alta"):
            anio = RNG.randint(2014, 2023)
            base = f"/Clinica Ejemplo/Archivo/Altas {anio}"
            if c["caso"] == "duplicado":
                base = "/Clinica Ejemplo/Archivo/Duplicados"
            fecha = _fecha(date(anio, 1, 1), date(anio, 12, 31))
        else:
            base = "/Clinica Ejemplo/Historias/Activos"
            fecha = _fecha(date(2019, 1, 1), date(2025, 6, 30))
        filas_drive.append({"folder_id": fid, "nombre": c["nombre"],
                            "ruta": f"{base}/{c['nombre']}", "fecha": fecha})
        filas_verdad.append({
            "folder_id": fid,
            "id_crm_real": owner["id_crm"] if owner else "",
            "caso": c["caso"],
            "id_crm_rival": c["rival"]["id_crm"] if c["rival"] else "",
        })

    pacientes.sort(key=lambda p: p["codigo"])
    filas_crm = []
    for p in pacientes:
        slug = _sin_tildes(f"{p['nombre']}.{p['apellidos']}").lower().replace(" ", ".")
        filas_crm.append({
            "id_crm": p["id_crm"],
            "codigo_paciente": p["codigo"],
            "nombre": p["nombre"],
            "apellidos": p["apellidos"],
            "email": f"{slug}@example.com",
            "estado": p["estado"],
            "folder_id": "",
        })

    DATA.mkdir(parents=True, exist_ok=True)
    for nombre, filas in (("clinica_pacientes_crm.csv", filas_crm),
                          ("clinica_carpetas_drive.csv", filas_drive),
                          ("clinica_verdad_terreno.csv", filas_verdad)):
        with (DATA / nombre).open("w", newline="", encoding="utf-8") as f:
            wr = csv.DictWriter(f, fieldnames=list(filas[0].keys()),
                                lineterminator="\n")
            wr.writeheader()
            wr.writerows(filas)
        print(f"✓ data/{nombre} — {len(filas)} filas")

    por_caso: dict[str, int] = {}
    for v in filas_verdad:
        por_caso[v["caso"]] = por_caso.get(v["caso"], 0) + 1
    print("  casos:", ", ".join(f"{k}={n}" for k, n in sorted(por_caso.items())))
    print(f"  {len(sin_carpeta)} pacientes sin carpeta · {especiales} pacientes de casos especiales")


if __name__ == "__main__":
    main()
