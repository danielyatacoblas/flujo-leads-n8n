"""Tests del emparejado de carpetas de Drive con pacientes del CRM.

Data 100 % sintética (clínica ficticia). Los casos pequeños prueban cada regla
por separado; el test grande corre sobre toda la data generada y comprueba que
nunca se vincula una carpeta al paciente equivocado.
"""
from __future__ import annotations

import csv
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.emparejar_carpetas import (  # noqa: E402
    crear_carpeta_si_falta, distancia_levenshtein, emparejar, extraer_codigo,
    indexar_drive, normalizar_nombre, ratio_levenshtein, resumen)


def _p(n: int, nombre: str, apellidos: str = "", folder_id: str = "") -> dict:
    return {"id_crm": f"c{n}", "codigo_paciente": f"PAC-{n:05d}",
            "nombre": nombre, "apellidos": apellidos, "folder_id": folder_id}


def _c(fid: str, nombre: str) -> dict:
    return {"folder_id": fid, "nombre": nombre}


PACIENTES = [
    _p(1, "María", "García López"),
    _p(2, "Javier", "Moreno Ruiz"),
    _p(3, "Mutua Levante S.L."),                 # empresa: lleva sufijo societario
    _p(4, "Marta", "Gómez Ruiz"),                # casi igual al siguiente
    _p(5, "Marta", "Gómez Ruis"),
    _p(6, "Pedro", "Sanz Vidal"),
    _p(7, "Lucía", "Herrera Cano"),
    _p(8, "Sergio", "Navarro Díaz"),
    _p(9, "Ana", "Torres Gil"),
]


def _una(nombre: str, pacientes=PACIENTES) -> dict:
    return emparejar(pacientes, [_c("f1", nombre)])[0]


# ── Normalización y Levenshtein ─────────────────────────────────────────────

def test_normalizar_quita_tildes_mayusculas_puntuacion_y_ordena():
    assert normalizar_nombre("GARCÍA LÓPEZ, María") == normalizar_nombre("maria garcia lopez")
    assert normalizar_nombre("Mutua Levante, S.L.") == "levante mutua"
    assert normalizar_nombre("Mutua Levante S.A.") == "levante mutua"
    assert normalizar_nombre("Mutua Levante SLU") == "levante mutua"
    assert normalizar_nombre("PAC-00001 - Ana Torres (copia)") == "ana torres"


def test_extraer_codigo():
    assert extraer_codigo("PAC-00012 - Ana") == "PAC-00012"
    assert extraer_codigo("ana torres (pac 00012)") == "PAC-00012"
    assert extraer_codigo("Ana Torres") == ""


def test_levenshtein_propio():
    assert distancia_levenshtein("kitten", "sitting") == 3
    assert distancia_levenshtein("", "abc") == 3
    assert distancia_levenshtein("igual", "igual") == 0
    # con tope: exacto si cabe, None si no
    assert distancia_levenshtein("kitten", "sitting", 3) == 3
    assert distancia_levenshtein("kitten", "sitting", 2) is None
    assert ratio_levenshtein("abcd", "abce") == pytest.approx(0.75)
    assert ratio_levenshtein("", "") == 0.0


# ── Reglas de emparejado ────────────────────────────────────────────────────

def test_codigo_exacto_vincula_aunque_el_nombre_no_se_parezca():
    r = _una("PAC-00007 - nombre cualquiera")
    assert (r["id_crm"], r["franja"], r["motivo"], r["score"]) == ("c7", "vincular", "codigo", 1.0)


def test_codigo_que_no_existe_va_a_revision():
    r = _una("PAC-09999 - Ana Torres Gil")
    assert r["franja"] == "revision" and r["motivo"] == "codigo_desconocido"
    assert r["id_crm"] == ""


def test_tipeo_se_vincula_por_similitud():
    r = _una("Javer Moreno Ruiz")
    assert (r["id_crm"], r["franja"], r["motivo"]) == ("c2", "vincular", "similitud")
    assert 0.92 <= r["score"] < 1.0


def test_sufijo_societario_no_cuenta():
    for nombre in ("MUTUA LEVANTE, S.L.", "Mutua Levante SL", "Levante, Mutua"):
        r = _una(nombre)
        assert (r["id_crm"], r["franja"]) == ("c3", "vincular"), nombre


def test_orden_invertido_tildes_y_mayusculas():
    for nombre in ("García López, María", "MARIA GARCIA LOPEZ", "maría garcía lópez"):
        r = _una(nombre)
        assert (r["id_crm"], r["franja"], r["motivo"]) == ("c1", "vincular", "nombre_exacto"), nombre


def test_segundo_apellido_omitido_nunca_se_vincula_solo():
    r = _una("Lucía Herrera")
    assert (r["id_crm"], r["franja"], r["motivo"]) == ("c7", "revision", "segundo_apellido_omitido")


def test_segundo_apellido_omitido_con_dos_pacientes_es_ambiguo():
    pacs = PACIENTES + [_p(10, "Lucía", "Herrera Pons")]
    r = _una("Lucía Herrera", pacs)
    assert (r["franja"], r["motivo"]) == ("revision", "ambiguo")


def test_carpeta_duplicada_va_a_revision():
    res = emparejar(PACIENTES, [_c("f1", "Pedro Sanz Vidal"),
                                _c("f2", "Sanz Vidal, Pedro"),
                                _c("f3", "Sergio Navarro Díaz")])
    assert [(r["franja"], r["motivo"]) for r in res[:2]] == [("revision", "carpeta_duplicada")] * 2
    assert res[2]["franja"] == "vincular"          # el resto no se contamina


def test_nombre_ambiguo_entre_dos_pacientes_va_a_revision():
    # "Ruix" está a 1 letra de "Ruiz" (c4) y a 1 letra de "Ruis" (c5): empate.
    r = _una("Marta Gómez Ruix")
    assert (r["franja"], r["motivo"]) == ("revision", "ambiguo")


def test_homonimos_van_a_revision():
    pacs = PACIENTES + [_p(10, "Ana", "Torres Gil")]
    r = _una("Ana Torres Gil", pacs)
    assert (r["franja"], r["motivo"]) == ("revision", "homonimo")


def test_alta_antigua_sin_registro_queda_sin_pareja():
    r = _una("Ramón Quintero Bellido")
    assert r["franja"] == "sin_pareja" and r["id_crm"] == ""


def test_resumen_suma_todo():
    res = emparejar(PACIENTES, [_c("f1", "PAC-00001"), _c("f2", "Lucía Herrera"),
                                _c("f3", "Ramón Quintero Bellido")])
    r = resumen(res)
    assert r["total"] == 3
    assert r["vincular"] + r["revision"] + r["sin_pareja"] == 3
    assert (r["vincular"], r["revision"], r["sin_pareja"]) == (1, 1, 1)
    assert sum(r["por_motivo"].values()) == 3


# ── Carpeta de paciente nuevo (idempotencia) ────────────────────────────────

def test_crear_carpeta_si_falta_devuelve_crear_con_el_nombre_esperado():
    nuevo = _p(50, "María", "García López")
    r = crear_carpeta_si_falta(nuevo, indexar_drive([]))
    assert r["accion"] == "crear"
    assert r["nombre_carpeta"] == "PAC-00050 - García López, María"


def test_crear_carpeta_es_idempotente():
    nuevo = _p(50, "María", "García López")
    drive: list[dict] = []
    primera = crear_carpeta_si_falta(nuevo, drive)
    assert primera["accion"] == "crear"
    # "se crea" la carpeta en Drive y se vuelve a llamar con el mismo paciente
    drive.append(_c("drv_nueva", primera["nombre_carpeta"]))
    for _ in range(3):
        r = crear_carpeta_si_falta(nuevo, drive)
        assert (r["accion"], r["folder_id"]) == ("existente", "drv_nueva")
        assert r["motivo"] == "codigo_en_drive"


def test_no_crea_si_el_crm_ya_tiene_folder_id():
    r = crear_carpeta_si_falta(_p(51, "Ana", "Torres Gil", folder_id="drv_x"), {})
    assert (r["accion"], r["motivo"], r["folder_id"]) == ("existente", "folder_id_en_crm", "drv_x")


def test_no_crea_si_ya_existe_carpeta_con_su_codigo_aunque_otro_nombre():
    drive = [_c("drv_vieja", "pac-00052 (carpeta antigua)")]
    r = crear_carpeta_si_falta(_p(52, "Ana", "Torres Gil"), drive)
    assert (r["accion"], r["folder_id"]) == ("existente", "drv_vieja")


def test_paciente_sin_codigo_no_crea_nada():
    r = crear_carpeta_si_falta({"nombre": "Ana", "apellidos": "Torres"}, {})
    assert (r["accion"], r["motivo"]) == ("error", "sin_codigo_paciente")


# ── Data completa ───────────────────────────────────────────────────────────

DATA = ROOT / "data"
ARCHIVOS = ("clinica_pacientes_crm.csv", "clinica_carpetas_drive.csv",
            "clinica_verdad_terreno.csv")


def _leer(nombre: str) -> list[dict]:
    with (DATA / nombre).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


@pytest.mark.skipif(not all((DATA / a).exists() for a in ARCHIVOS),
                    reason="corre antes: python scripts/generar_data_clinica.py")
def test_data_completa_rapida_y_sin_vinculos_equivocados():
    pacientes, carpetas = _leer(ARCHIVOS[0]), _leer(ARCHIVOS[1])
    verdad = {r["folder_id"]: r for r in _leer(ARCHIVOS[2])}
    assert len(pacientes) == 3000 and len(carpetas) == 3200

    t0 = time.perf_counter()
    res = emparejar(pacientes, carpetas)
    segundos = time.perf_counter() - t0
    assert segundos < 5, f"tardó {segundos:.1f} s"

    # Regla de oro: lo que se vincula solo es siempre del paciente correcto.
    malas = [r for r in res if r["franja"] == "vincular"
             and r["id_crm"] != verdad[r["folder_id"]]["id_crm_real"]]
    assert not malas, malas[:3]

    por_caso: dict[str, set] = {}
    for r in res:
        por_caso.setdefault(verdad[r["folder_id"]]["caso"], set()).add(r["franja"])
    assert por_caso["codigo"] == {"vincular"}
    assert por_caso["solo_codigo"] == {"vincular"}
    assert por_caso["nombre_exacto"] == {"vincular"}
    assert por_caso["orden_invertido"] == {"vincular"}
    assert por_caso["mayus_tildes"] == {"vincular"}
    assert por_caso["duplicado"] == {"revision"}
    assert por_caso["ambiguo"] == {"revision"}
    assert por_caso["homonimo"] == {"revision"}
    assert por_caso["sin_ap2"] == {"revision"}
    # altas antiguas sin Contacto: casi todas quedan sin pareja
    sin_reg = [r for r in res if verdad[r["folder_id"]]["caso"] == "sin_registro"]
    assert sum(r["franja"] == "sin_pareja" for r in sin_reg) >= 0.95 * len(sin_reg)
    # el resumen cuadra con el total
    r = resumen(res)
    assert r["vincular"] + r["revision"] + r["sin_pareja"] == 3200
