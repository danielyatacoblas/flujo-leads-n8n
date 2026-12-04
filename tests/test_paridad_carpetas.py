"""Test de paridad: los nodos Code de n8n (JS) deben dar el MISMO resultado que
la implementación Python sobre toda la data sintética de la clínica ficticia.

Cubre el emparejado de carpetas (3.200 carpetas × 3.000 pacientes) y la
creación idempotente de la carpeta de un paciente nuevo. Si alguien toca el JS
sin tocar el Python (o al revés), este test falla.

Requiere Node.js. Si no está instalado, los tests se saltan.
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.emparejar_carpetas import (  # noqa: E402
    crear_carpeta_si_falta, emparejar, indexar_drive)

PACIENTES = ROOT / "data" / "clinica_pacientes_crm.csv"
CARPETAS = ROOT / "data" / "clinica_carpetas_drive.csv"
RUNNER = ROOT / "tests" / "correr_carpetas_js.mjs"

pytestmark = [
    pytest.mark.skipif(shutil.which("node") is None,
                       reason="Node.js no está instalado"),
    pytest.mark.skipif(not (PACIENTES.exists() and CARPETAS.exists()),
                       reason="corre antes: python scripts/generar_data_clinica.py"),
]


def _leer(ruta: Path) -> list[dict]:
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def _js(modo: str) -> list[dict]:
    proc = subprocess.run(
        ["node", str(RUNNER), modo, str(PACIENTES), str(CARPETAS)],
        capture_output=True, text=True, encoding="utf-8", cwd=str(ROOT))
    if proc.returncode != 0:
        pytest.fail(f"el nodo JS falló:\n{proc.stderr}")
    return json.loads(proc.stdout)


def test_emparejado_js_y_python_dan_el_mismo_resultado():
    py = emparejar(_leer(PACIENTES), _leer(CARPETAS))
    js = _js("emparejar")
    assert len(py) == len(js), "distinta cantidad de carpetas procesadas"
    difs = [(i, p, j) for i, (p, j) in enumerate(zip(py, js)) if p != j]
    assert not difs, (
        f"el nodo n8n (JS) y la lógica Python divergen en {len(difs)} carpetas. "
        f"Primera: idx={difs[0][0]}\n  python={difs[0][1]}\n  js    ={difs[0][2]}")


def test_carpeta_nueva_js_y_python_dan_el_mismo_resultado():
    pacientes, carpetas = _leer(PACIENTES), _leer(CARPETAS)
    indice = indexar_drive(carpetas)
    py = [crear_carpeta_si_falta(p, indice) for p in pacientes]
    js = _js("nuevo")
    assert len(py) == len(js)
    for i, (p, j) in enumerate(zip(py, js)):
        # En la demo el JS "crea" la carpeta y le pone un ID simulado; Python
        # solo decide. Se compara la decisión y, si ya existía, su ID.
        assert p["accion"] == j["accion"], (i, p, j)
        assert p["motivo"] == j["motivo"], (i, p, j)
        assert p["nombre_carpeta"] == j["nombre_carpeta"], (i, p, j)
        assert p["codigo_paciente"] == j["codigo_paciente"], (i, p, j)
        if p["accion"] == "existente":
            assert p["folder_id"] == j["folder_id"], (i, p, j)
    acciones = {p["accion"] for p in py}
    assert acciones == {"crear", "existente"}
