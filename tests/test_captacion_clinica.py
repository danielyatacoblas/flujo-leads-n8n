"""Tests de la captación de pacientes y el soporte (Clínica Ejemplo, ficticia).

Se ejecutan con: pytest -v tests/test_captacion_clinica.py
Cubren cada paso del workflow: normalización, validación, duplicado, área,
scoring con desglose, temperaturas, acciones, seguimiento a 48 h y tickets.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.captacion_clinica import (PACIENTES_DEMO, clasificar_area,  # noqa: E402
                                   crear_ticket, es_duplicado,
                                   necesita_seguimiento, normalizar_consulta,
                                   normalizar_telefono, procesar_consulta,
                                   puntuar_lead, temperatura, validar_consulta)


def _crudo(**kw) -> dict:
    base = {"nombre": "lucía martínez", "email": "Lucia@Example.com",
            "telefono": "600 000 123", "mensaje": "Información general",
            "canal": "web", "fecha": "2026-11-10T10:00:00",
            "mutua": "", "consentimiento": True}
    base.update(kw)
    return base


def _puntos(r: dict) -> dict:
    return {d["regla"]: d["puntos"] for d in r["desglose"]}


# ── normalización ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("entrada,esperado", [
    ("600000123", "+34600000123"),
    ("600 000 123", "+34600000123"),
    ("600-000-123", "+34600000123"),
    ("+34 600 000 123", "+34600000123"),
    ("34600000123", "+34600000123"),
    ("0034600000123", "+34600000123"),
    ("", ""),
    (None, ""),
])
def test_telefono_a_e164_espana(entrada, esperado):
    assert normalizar_telefono(entrada) == esperado


def test_normaliza_nombre_email_y_recorta_el_motivo():
    n = normalizar_consulta(_crudo(nombre="  lucía   MARTÍNEZ ",
                                   mensaje="x" * 500, mutua="  Mutua   Ejemplo "))
    assert n["nombre"] == "Lucía Martínez"
    assert n["email"] == "lucia@example.com"
    assert n["telefono"] == "+34600000123"
    assert len(n["mensaje"]) == 200          # solo un motivo corto, nada clínico
    assert n["mutua"] == "Mutua Ejemplo"


def test_acepta_valores_nulos_del_webhook():
    n = normalizar_consulta(_crudo(telefono=None, mutua=None, canal=None))
    assert n["telefono"] == "" and n["mutua"] == "" and n["canal"] == "web"


# ── validación ──────────────────────────────────────────────────────────────

def test_validacion():
    ok = lambda **kw: validar_consulta(normalizar_consulta(_crudo(**kw)))  # noqa: E731
    assert ok()[0]
    assert ok(telefono="")[0]                   # basta el email
    assert ok(email="")[0]                      # basta el teléfono
    assert ok(nombre="") == (False, "sin nombre")
    assert ok(email="", telefono="123") == (False, "sin email ni teléfono válidos")
    assert ok(telefono="+34 100 000 123", email="")[0] is False   # no es móvil/fijo español
    assert ok(consentimiento=False) == (False, "sin consentimiento RGPD")
    assert ok(consentimiento="si")[0] and ok(consentimiento="no")[0] is False


# ── duplicados ──────────────────────────────────────────────────────────────

def test_duplicado_por_email_o_telefono():
    crm: list[dict] = []
    assert procesar_consulta(_crudo(), crm)["resultado"] == "nuevo"
    # mismo email, otro teléfono
    r = procesar_consulta(_crudo(email=" LUCIA@example.com", telefono="611 111 111"), crm)
    assert r["resultado"] == "duplicado"
    # mismo teléfono (otro formato), otro email
    r = procesar_consulta(_crudo(email="otra@example.com", telefono="+34 600-000-123"), crm)
    assert r["resultado"] == "duplicado"
    assert len(crm) == 1
    assert procesar_consulta(_crudo(email="otra@example.com", telefono="611111111"),
                             crm)["resultado"] == "nuevo"
    assert es_duplicado({"email": "", "telefono": ""}, crm) is False


def test_invalido_no_entra_al_crm():
    crm: list[dict] = []
    r = procesar_consulta(_crudo(consentimiento=False), crm)
    assert r["resultado"] == "invalido" and crm == []


# ── área ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("mensaje,area", [
    ("Me duele el hombro al entrenar y quiero fisioterapia deportiva", "traumatologia_deportiva"),
    ("Mi padre necesita rehabilitación neurológica para el equilibrio", "neurologica"),
    ("Cita de fisioterapia para mi hija pequeña", "pediatrica"),
    ("Quiero preparar el suelo pélvico tras el parto", "suelo_pelvico"),
    ("Tengo falta de aire y busco fisioterapia respiratoria", "respiratoria"),
    ("Información sobre precios y horarios", "general"),
    ("", "general"),
])
def test_clasifica_cada_area(mensaje, area):
    assert clasificar_area({"mensaje": mensaje}) == area


def test_area_elegida_en_el_formulario_solo_si_el_motivo_no_dice_nada():
    assert clasificar_area({"mensaje": "Quiero información", "area_solicitada": "neurologica"}) == "neurologica"
    assert clasificar_area({"mensaje": "Quiero información", "area_solicitada": "no_se"}) == "general"
    # el motivo manda sobre la casilla
    assert clasificar_area({"mensaje": "Dolor de rodilla", "area_solicitada": "respiratoria"}) \
        == "traumatologia_deportiva"


# ── scoring ─────────────────────────────────────────────────────────────────

def test_scoring_con_desglose_explicable():
    lead = normalizar_consulta(_crudo(
        mensaje="Me operaron de la rodilla y necesito empezar rehabilitación cuanto antes, gracias",
        canal="derivacion_medico", mutua="Mutua Ejemplo"))
    area = clasificar_area(lead)
    r = puntuar_lead(lead, area)
    assert area == "traumatologia_deportiva"
    assert _puntos(r) == {"urgencia": 30, "canal": 15, "mutua": 10,
                          "datos_completos": 20, "area": 12, "detalle": 10}
    assert r["score"] == 97 == sum(_puntos(r).values())
    assert all(d["motivo"] for d in r["desglose"])
    assert "me operaron" in r["desglose"][0]["motivo"]


def test_scoring_minimo_y_tope_100():
    lead = normalizar_consulta(_crudo(telefono="", mensaje="Hola", canal="otro"))
    r = puntuar_lead(lead, "general")
    assert _puntos(r) == {"urgencia": 0, "canal": 3, "mutua": 0,
                          "datos_completos": 10, "area": 0, "detalle": 0}
    assert r["score"] == 13
    assert 0 <= r["score"] <= 100


@pytest.mark.parametrize("score,esperada", [
    (100, "caliente"), (70, "caliente"), (69, "tibio"),
    (40, "tibio"), (39, "frio"), (0, "frio"),
])
def test_temperaturas(score, esperada):
    assert temperatura(score) == esperada


# ── acciones ────────────────────────────────────────────────────────────────

def test_caliente_avisa_a_coordinacion_y_propone_cita():
    crm: list[dict] = []
    r = procesar_consulta(_crudo(
        mensaje="Me operaron del tobillo y quiero empezar fisioterapia lo antes posible",
        canal="derivacion_medico"), crm)
    assert r["temperatura"] == "caliente" and r["accion"] == "aviso_coordinacion"
    assert r["coordinacion"]["email"] == "coord.traumatologia@example.com"
    assert r["cita_propuesta"] == {"tipo": "primera valoración", "plazo_horas": 24}
    assert "primera valoración" in r["mensaje_coordinacion"]
    assert r["secuencia"] is None
    # alta en el módulo Leads con los campos de scoring
    z = r["zoho_lead"]
    assert (z["Lead_Score"], z["Area_Terapia"], z["Temperatura"]) == (
        r["score"], "traumatologia_deportiva", "caliente")
    assert z["Canal"] == "derivacion_medico" and z["Consentimiento_Salud"] is True
    assert z["Motivo_Corto"] and len(z["Motivo_Corto"]) <= 140 and z["Mutua"] == ""
    assert z["Company"] == "Particular" and z["Lead_Status"] == "Not Contacted"
    assert crm[0]["estado"] == "nuevo" and crm[0]["score"] == r["score"]


def test_por_la_manana_no_es_urgencia():
    lead = normalizar_consulta(_crudo(mensaje="¿Tienen plazas por la mañana?"))
    assert _puntos(puntuar_lead(lead, "general"))["urgencia"] == 0
    lead = normalizar_consulta(_crudo(mensaje="¿Me dan cita mañana?"))
    assert _puntos(puntuar_lead(lead, "general"))["urgencia"] == 30
    r = crear_ticket({"email": "a@example.com", "asunto": "Cita", "mensaje": "Prefiero por la mañana"},
                     PACIENTES_DEMO)
    assert r["prioridad"] == "baja"


def test_tibio_y_frio_van_a_nurturing():
    tibio = procesar_consulta(_crudo(
        mensaje="Quisiera información sobre fisioterapia de suelo pélvico tras el parto"), [])
    assert tibio["temperatura"] == "tibio" and tibio["accion"] == "nurturing"
    assert tibio["secuencia"]["id"] == "nurturing_tibio"
    frio = procesar_consulta(_crudo(telefono="", mensaje="Quiero información"), [])
    assert frio["temperatura"] == "frio" and frio["secuencia"]["id"] == "nurturing_frio"
    assert frio["mensaje_coordinacion"] is None and frio["cita_propuesta"] is None


def test_canal_desconocido_va_como_otro_en_zoho():
    r = procesar_consulta(_crudo(canal="tiktok"), [])
    assert r["zoho_lead"]["Canal"] == "otro"


def test_crm_no_guarda_nada_clinico():
    crm: list[dict] = []
    procesar_consulta(_crudo(mensaje="Información sobre rodilla"), crm)
    assert set(crm[0]) == {"nombre", "email", "telefono", "motivo", "canal", "fecha",
                           "mutua", "area", "score", "temperatura", "estado",
                           "ultimo_contacto", "seguimiento_enviado"}


# ── seguimiento 48 h ────────────────────────────────────────────────────────

def test_seguimiento_48h():
    fila = {"estado": "nuevo", "fecha": "2026-11-10T10:00:00"}
    assert necesita_seguimiento(fila, datetime(2026, 11, 12, 10, 0)) is True      # justo 48 h
    assert necesita_seguimiento(fila, datetime(2026, 11, 12, 9, 59)) is False
    assert necesita_seguimiento({**fila, "estado": "contactado"}, datetime(2026, 11, 20)) is False
    assert necesita_seguimiento({**fila, "seguimiento_enviado": True}, datetime(2026, 11, 20)) is False
    assert necesita_seguimiento({"estado": "nuevo", "fecha": "basura"}, datetime(2026, 11, 20)) is False
    # el último contacto reinicia el reloj
    assert necesita_seguimiento({**fila, "ultimo_contacto": "2026-11-12T08:00:00"},
                                datetime(2026, 11, 13, 12, 0)) is False


# ── tickets de soporte ──────────────────────────────────────────────────────

def test_ticket_vinculado_al_paciente_del_crm():
    r = crear_ticket({"nombre": "Paciente Demo Uno", "email": "PACIENTE1@example.com",
                      "asunto": "Cambiar mi cita", "mensaje": "Necesito reprogramar la cita"},
                     PACIENTES_DEMO, numero=7)
    assert r["resultado"] == "ticket" and r["vinculado"] is True
    assert r["paciente"]["id"] == "PAC-00001"
    assert r["tipo"] == "reprogramar_cita" and r["departamento"] == "Recepción"
    assert r["ticket"]["id"] == "TCK-0007" and r["ticket"]["etiqueta"] == "vinculado"
    assert r["zoho_desk"]["cf"] == {"cf_crm_paciente_id": "PAC-00001"}


def test_ticket_sin_vincular_si_el_email_no_esta_en_el_crm():
    r = crear_ticket({"nombre": "Alguien", "email": "nadie@example.com",
                      "asunto": "Factura", "mensaje": "Duda sobre mi factura"},
                     PACIENTES_DEMO)
    assert r["resultado"] == "ticket" and r["vinculado"] is False
    assert r["paciente"] is None and r["ticket"]["etiqueta"] == "sin vincular"
    assert "cf" not in r["zoho_desk"]
    assert r["tipo"] == "factura" and r["departamento"] == "Administración"


@pytest.mark.parametrize("asunto,mensaje,tipo,prioridad", [
    ("Informe", "La mutua rechaza el informe", "informe_mutua", "alta"),
    ("Cita", "Necesito cambiar la cita de hoy", "reprogramar_cita", "alta"),
    ("Cita", "Anular la cita de mañana", "reprogramar_cita", "alta"),
    ("Factura", "Es urgente, no cuadra el importe", "factura", "alta"),
    ("Queja", "No estoy conforme con la atención", "queja", "media"),
    ("Informe", "Necesito un informe para la aseguradora", "informe_mutua", "media"),
    ("Factura", "Hay un error en el recibo", "factura", "media"),
    ("Factura", "Quisiera copia de mi factura", "factura", "baja"),
    ("Otra cosa", "Una duda sobre el aparcamiento", "consulta_general", "baja"),
])
def test_tipo_y_prioridad_del_ticket(asunto, mensaje, tipo, prioridad):
    r = crear_ticket({"email": "paciente1@example.com", "asunto": asunto,
                      "mensaje": mensaje}, PACIENTES_DEMO)
    assert (r["tipo"], r["prioridad"]) == (tipo, prioridad)
    assert r["zoho_desk"]["priority"] == {"alta": "High", "media": "Medium", "baja": "Low"}[prioridad]


def test_ticket_invalido():
    assert crear_ticket({"email": "", "mensaje": "hola"}, PACIENTES_DEMO)["resultado"] == "invalido"
    assert crear_ticket({"email": "a@example.com"}, PACIENTES_DEMO)["motivo"] == "sin asunto ni mensaje"
