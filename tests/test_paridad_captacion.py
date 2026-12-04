"""Test de paridad: los nodos Code de n8n (JS) deben dar el MISMO resultado que
la implementación Python (src/captacion_clinica.py) sobre la misma data.

Cubre captación (normalizar, dedup, área, score, temperatura, acciones),
seguimiento a 48 h y tickets de soporte. Si alguien toca el JS sin tocar el
Python (o al revés), estos tests fallan.

Requiere Node.js. Si no está, se saltan (no rompen la suite).
"""
from __future__ import annotations

import csv
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.captacion_clinica import (PACIENTES_DEMO, crear_ticket,  # noqa: E402
                                   necesita_seguimiento, procesar_consulta)

CSV = ROOT / "data" / "clinica_leads_ficticios.csv"
RUNNER = ROOT / "tests" / "correr_captacion_js.mjs"
AHORA = "2026-11-12T12:00:00"

sin_node = pytest.mark.skipif(shutil.which("node") is None,
                              reason="Node.js no está instalado")


def _node(*args: str):
    proc = subprocess.run(["node", str(RUNNER), *args], capture_output=True,
                          text=True, encoding="utf-8", cwd=str(ROOT))
    if proc.returncode != 0:
        pytest.fail(f"el nodo JS falló:\n{proc.stderr}")
    return json.loads(proc.stdout)


def _requiere_csv():
    if not CSV.exists():
        pytest.skip("corre antes: python scripts/generar_data_captacion.py")


def _python_captacion() -> tuple[list[dict], list[dict]]:
    crm: list[dict] = []
    salida = []
    for fila in csv.DictReader(CSV.open(encoding="utf-8")):
        r = procesar_consulta(fila, crm)
        base = r.get("crm_fila") or r["lead"]
        salida.append({
            "resultado": r["resultado"],
            "motivo": r.get("motivo"),
            "area": r.get("area"),
            "score": r.get("score"),
            "temperatura": r.get("temperatura"),
            "accion": r.get("accion"),
            "desglose": r.get("desglose"),
            "email": base["email"],
            "telefono": base["telefono"],
            "nombre": base["nombre"],
            "zoho_lead": r.get("zoho_lead"),
            "mensaje_coordinacion": r.get("mensaje_coordinacion"),
            "respuesta": r.get("respuesta"),
        })
    return salida, crm


@sin_node
def test_captacion_js_y_python_dan_el_mismo_resultado():
    _requiere_csv()
    py, _ = _python_captacion()
    js = _node("captacion", str(CSV))

    assert len(py) == len(js), "distinta cantidad de consultas procesadas"
    dif = [(i, p, j) for i, (p, j) in enumerate(zip(py, js)) if p != j]
    assert not dif, (
        f"el nodo n8n (JS) y Python divergen en {len(dif)} consultas. "
        f"Primera: idx={dif[0][0]}\n  python={dif[0][1]}\n  js    ={dif[0][2]}")


@sin_node
def test_captacion_js_cubre_todos_los_casos():
    _requiere_csv()
    js = _node("captacion", str(CSV))
    conteo = {k: sum(1 for r in js if r["resultado"] == k)
              for k in ("nuevo", "duplicado", "invalido")}
    assert conteo["duplicado"] >= 2 and conteo["invalido"] >= 2 and conteo["nuevo"] > 0
    assert {r["temperatura"] for r in js if r["resultado"] == "nuevo"} == {
        "caliente", "tibio", "frio"}


@sin_node
def test_seguimiento_js_y_python_coinciden(tmp_path):
    _requiere_csv()
    _, crm = _python_captacion()
    # Variamos estado y banderas para cubrir todas las ramas.
    filas = [dict(f) for f in crm]
    for i, f in enumerate(filas):
        if i % 4 == 1:
            f["estado"] = "contactado"
        if i % 4 == 2:
            f["seguimiento_enviado"] = True
        if i % 5 == 3:
            f["ultimo_contacto"] = "2026-11-12T08:00:00"
    filas.append({"estado": "nuevo", "fecha": "no es una fecha"})
    ruta = tmp_path / "filas.json"
    ruta.write_text(json.dumps(filas), encoding="utf-8")

    py = [necesita_seguimiento(f, datetime.fromisoformat(AHORA)) for f in filas]
    js = _node("seguimiento", str(ruta), AHORA)

    assert py == js
    assert any(py) and not all(py), "la data debe cubrir ambos resultados"


TICKETS = [
    {"nombre": "paciente demo uno", "email": "Paciente1@example.com",
     "asunto": "Cambiar mi cita", "mensaje": "Necesito reprogramar la cita de mañana"},
    {"nombre": "Alguien Nuevo", "email": "nuevo@example.com",
     "asunto": "Factura", "mensaje": "El importe de la factura es incorrecto"},
    {"nombre": "Paciente Demo Dos", "email": "paciente2@example.com",
     "asunto": "Informe para la mutua", "mensaje": "La mutua rechaza el informe, es urgente"},
    {"nombre": "Paciente Demo Tres", "email": "paciente3@example.com",
     "asunto": "Queja", "mensaje": "Quiero hacer una queja por la espera excesiva"},
    {"email": "paciente4@example.com", "asunto": "", "mensaje": "Hola, una duda sobre el parking"},
    {"nombre": "Sin Email", "email": "", "asunto": "Factura", "mensaje": "x"},
    {"nombre": "Vacío", "email": "paciente5@example.com", "asunto": "", "mensaje": ""},
    {"nombre": "Nulos", "email": "paciente5@example.com", "asunto": None, "mensaje": None},
]


@sin_node
def test_ticket_js_y_python_coinciden(tmp_path):
    ruta = tmp_path / "tickets.json"
    ruta.write_text(json.dumps(TICKETS), encoding="utf-8")

    py, numero = [], 1
    for t in TICKETS:
        r = crear_ticket(t, PACIENTES_DEMO, numero)
        if r["resultado"] == "ticket":
            numero += 1
        py.append(r)
    js = _node("ticket", str(ruta))

    assert py == js
    assert [r["resultado"] for r in py].count("ticket") == 5
