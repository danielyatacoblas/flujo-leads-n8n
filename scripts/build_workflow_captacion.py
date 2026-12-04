#!/usr/bin/env python3
"""Construye los workflows n8n de captación y soporte de la Clínica Ejemplo
(ficticia) inyectando el código de workflows/src/*.js.

    python scripts/build_workflow_captacion.py

Genera en workflows/:
  workflow_captacion_demo.json  → Webhook /clinica/lead, SIN credenciales
  workflow_captacion.json       → producción: Zoho CRM + Gmail + Marketing
  workflow_ticket_demo.json     → Webhook /clinica/ticket, SIN credenciales
  workflow_ticket.json          → producción: Zoho CRM + Zoho Desk (HTTP)

El resultado es determinista: dos corridas dan exactamente el mismo JSON.
Ninguna credencial ni ID real: todo lo que hay que configurar va como
REEMPLAZAR_* y las credenciales se asignan dentro de n8n tras importar.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "workflows" / "src"
OUT = ROOT / "workflows"

# typeVersions copiados de scripts/build_workflow.py (n8n 1.x reciente);
# los de Gmail y Zoho CRM son los vigentes del catálogo de nodos.
TV = {"webhook": 2, "code": 2, "switch": 3, "if": 2, "set": 3.4,
      "respond": 1, "schedule": 1.2, "http": 4.2, "gmail": 2.1, "zoho": 1}


# ── helpers ─────────────────────────────────────────────────────────────────

def _cond(left: str, right: str, cid: str) -> dict:
    return {
        "options": {"caseSensitive": True, "leftValue": "",
                    "typeValidation": "strict", "version": 2},
        "conditions": [{
            "id": cid,
            "leftValue": left,
            "rightValue": right,
            "operator": {"type": "string", "operation": "equals"},
        }],
        "combinator": "and",
    }


def _node(nid, name, ntype, tv, pos, params, extra=None):
    n = {"parameters": params, "id": nid, "name": name, "type": ntype,
         "typeVersion": tv, "position": pos}
    if extra:
        n.update(extra)
    return n


def _asig(items: list[tuple[str, str, str]]) -> dict:
    """Assignments del nodo Set: (id, nombre, valor)."""
    return {"assignments": [{"id": i, "name": n, "value": v, "type": "string"}
                            for i, n, v in items]}


def _set(nid, name, pos, items):
    return _node(nid, name, "n8n-nodes-base.set", TV["set"], pos,
                 {"assignments": _asig(items), "includeOtherFields": True,
                  "options": {}})


def _link(*destinos: str) -> dict:
    return {"main": [[{"node": d, "type": "main", "index": 0} for d in destinos]]}


def _bloque_compartido(js: str) -> str:
    """Extrae el bloque <compartido> (constantes y necesitaSeguimiento)."""
    m = re.search(r"// <compartido>\n(.*?)// </compartido>", js, re.S)
    if not m:
        raise SystemExit("falta el bloque <compartido> en workflows/src/captacion_clinica.js")
    return m.group(1)


def _reemplazar(js: str, viejo: str, nuevo: str, que: str) -> str:
    if viejo not in js:
        raise SystemExit(f"no se pudo adaptar a producción ({que}): "
                         "cambió el código en workflows/src/")
    return js.replace(viejo, nuevo)


def _codigo_seguimiento(js: str, prod: bool) -> str:
    """Nodo "Seguimiento 48 h": bloque compartido + lectura del CRM."""
    if prod:
        leer = (
            "// Las filas vienen del nodo Zoho CRM (campos API de Leads)\n"
            "const crm = $input.all().map((i) => ({\n"
            "  id: i.json.id,\n"
            "  nombre: ((i.json.First_Name || '') + ' ' + (i.json.Last_Name || '')).trim(),\n"
            "  email: i.json.Email,\n"
            "  area: i.json.Area_Terapia,\n"
            "  temperatura: i.json.Temperatura,\n"
            "  fecha: i.json.Created_Time,\n"
            "  ultimo_contacto: i.json.Last_Activity_Time || '',\n"
            "  estado: i.json.Lead_Status === 'Not Contacted' ? 'nuevo' : 'contactado',\n"
            "  seguimiento_enviado: i.json.Seguimiento_Enviado === true,\n"
            "}));\n")
    else:
        leer = ("// Demo: el CRM vive en workflowStaticData (lo llena el flujo de captación)\n"
                "const store = $getWorkflowStaticData('global');\n"
                "const crm = Array.isArray(store.crm) ? store.crm : [];\n")
    cuerpo = (
        "\nconst ahora = Date.now();\n"
        "const salida = [];\n"
        "for (const f of crm) {\n"
        "  if (!necesitaSeguimiento(f, ahora)) continue;\n"
        "  const coord = COORDINACION[f.area] || COORDINACION.general;\n"
        "  const horas = Math.floor(horasSinContacto(f, ahora));\n"
        "  salida.push({ json: {\n"
        "    resultado: 'seguimiento',\n"
        "    id: f.id || null,\n"
        "    nombre: f.nombre,\n"
        "    email: f.email,\n"
        "    area: f.area,\n"
        "    temperatura: f.temperatura,\n"
        "    horas_sin_contacto: horas,\n"
        "    coordinacion: coord,\n"
        "    mensaje_recordatorio: 'Lead sin contactar hace ' + horas + ' h: ' + f.nombre +\n"
        "      ' (' + f.area + ', ' + f.temperatura + ') — ' + f.email,\n"
        "  } });\n"
        "  // Marca el aviso para no repetirlo cada hora (en prod lo hace el nodo Zoho)\n"
        "  f.seguimiento_enviado = true;\n"
        "}\n"
        "return salida;\n")
    return ("// Nodo Code — \"Seguimiento 48 h\": leads sin contacto tras 48 h.\n"
            "// Generado por scripts/build_workflow_captacion.py a partir de\n"
            "// workflows/src/captacion_clinica.js (bloque <compartido>).\n"
            + _bloque_compartido(js) + "\n" + leer + cuerpo)


# ── captación: DEMO ─────────────────────────────────────────────────────────

def build_captacion_demo(js: str) -> dict:
    """Webhook → Procesar y puntuar (Code) → Switch temperatura → Set → Responder.

    + rama Schedule (cada hora) → Seguimiento 48 h. Sin credenciales.
    """
    sw = lambda val, key, cid: {                                  # noqa: E731
        "conditions": _cond("={{ $json.temperatura || 'descartado' }}", val, cid),
        "renameOutput": True, "outputKey": key}
    nodes = [
        _node("wh-01", "Webhook · Consulta de paciente", "n8n-nodes-base.webhook",
              TV["webhook"], [-220, 300],
              {"httpMethod": "POST", "path": "clinica/lead",
               "responseMode": "responseNode",
               # La landing se abre desde file:// o localhost: sin esto el
               # navegador bloquea la respuesta por CORS.
               "options": {"allowedOrigins": "*"}},
              {"webhookId": "clinica-ejemplo-captacion-demo"}),
        _node("code-01", "Procesar y puntuar", "n8n-nodes-base.code", TV["code"],
              [20, 300], {"jsCode": js},
              {"notes": "Normaliza, valida, deduplica, clasifica área y puntúa. "
                        "Datos sintéticos; CRM demo en workflowStaticData."}),
        _node("sw-01", "Enrutar por temperatura", "n8n-nodes-base.switch", TV["switch"],
              [260, 300],
              {"rules": {"values": [
                  sw("caliente", "caliente", "c1"),
                  sw("tibio", "tibio", "c2"),
                  sw("frio", "frio", "c3"),
              ]},
               "options": {"fallbackOutput": "extra",
                           "renameFallbackOutput": "descartado"}}),
        _set("set-c", "Acción · Aviso a coordinación", [520, 100], [
            ("a1", "detalle_accion",
             "={{ 'Avisar a ' + $json.coordinacion.nombre + ' <' + $json.coordinacion.email + '> y proponer primera valoración en 24 h' }}")]),
        _set("set-t", "Acción · Nurturing (tibio)", [520, 260], [
            ("a2", "detalle_accion",
             "={{ 'Inscribir en la secuencia ' + $json.secuencia.id + ' (Zoho Campaigns / Marketing Automation)' }}")]),
        _set("set-f", "Acción · Nurturing (frío)", [520, 420], [
            ("a3", "detalle_accion",
             "={{ 'Inscribir en la secuencia ' + $json.secuencia.id + ' (Zoho Campaigns / Marketing Automation)' }}")]),
        _set("set-d", "Acción · Descartado / duplicado", [520, 580], [
            ("a4", "detalle_accion",
             "={{ $json.resultado === 'duplicado' ? 'Duplicado: no se crea lead nuevo, avisar al propietario' : 'Inválido: ' + $json.motivo }}")]),
        _node("resp-01", "Responder a la landing", "n8n-nodes-base.respondToWebhook",
              TV["respond"], [780, 300],
              {"respondWith": "firstIncomingItem", "options": {}}),
        # ── seguimiento 48 h ──
        _node("cron-01", "Cada hora", "n8n-nodes-base.scheduleTrigger", TV["schedule"],
              [-220, 760],
              {"rule": {"interval": [{"field": "hours", "hoursInterval": 1}]}}),
        _node("code-02", "Seguimiento 48 h", "n8n-nodes-base.code", TV["code"],
              [20, 760], {"jsCode": _codigo_seguimiento(js, prod=False)}),
        _set("set-s", "Acción · Recordatorio al coordinador", [260, 760], [
            ("a5", "detalle_accion",
             "={{ 'Recordar a ' + $json.coordinacion.email + ': ' + $json.mensaje_recordatorio }}")]),
    ]
    destino = "Responder a la landing"
    connections = {
        "Webhook · Consulta de paciente": _link("Procesar y puntuar"),
        "Procesar y puntuar": _link("Enrutar por temperatura"),
        "Enrutar por temperatura": {"main": [
            [{"node": "Acción · Aviso a coordinación", "type": "main", "index": 0}],
            [{"node": "Acción · Nurturing (tibio)", "type": "main", "index": 0}],
            [{"node": "Acción · Nurturing (frío)", "type": "main", "index": 0}],
            [{"node": "Acción · Descartado / duplicado", "type": "main", "index": 0}],
        ]},
        "Acción · Aviso a coordinación": _link(destino),
        "Acción · Nurturing (tibio)": _link(destino),
        "Acción · Nurturing (frío)": _link(destino),
        "Acción · Descartado / duplicado": _link(destino),
        "Cada hora": _link("Seguimiento 48 h"),
        "Seguimiento 48 h": _link("Acción · Recordatorio al coordinador"),
    }
    return {
        "id": "clinicacaptaciondemo",
        "name": "Clínica Ejemplo (ficticia) · Captación (DEMO sin credenciales)",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"instanceId": "clinica-ejemplo-demo"},
        "tags": [{"name": "clinica-ejemplo"}, {"name": "demo"}],
    }


# ── captación: PRODUCCIÓN ───────────────────────────────────────────────────

def build_captacion_prod(js: str) -> dict:
    """Zoho CRM (Leads) + Gmail (aviso) + Marketing Automation (placeholder)."""
    # Igual que en el flujo de Club STEM, producción cambia dos cosas:
    #  1. el CRM sale del nodo Zoho CRM, no de la memoria del workflow;
    #  2. el lead entrante se lee del NODO WEBHOOK ($input.all() trae las
    #     filas del CRM, el nodo anterior, no el lead recién llegado).
    js_prod = _reemplazar(
        js,
        "const store = $getWorkflowStaticData('global');\n"
        "if (!Array.isArray(store.crm)) store.crm = [];",
        "// En producción el CRM llega del nodo Zoho CRM anterior (campos API de Leads)\n"
        "const store = { crm: $('Zoho CRM · Buscar leads').all().map((i) => ({\n"
        "  email: String(i.json.Email || '').trim().toLowerCase(),\n"
        "  telefono: normalizarTelefono(i.json.Phone),\n"
        "})) };", "CRM")
    js_prod = _reemplazar(
        js_prod, "for (const item of $input.all()) {",
        "// El lead entrante viene del webhook: $input trae las filas del CRM\n"
        "for (const item of $('Webhook · Consulta de paciente').all()) {", "bucle")

    ctx = "$('Procesar y puntuar').item.json"
    sw = lambda val, key, cid: {                                  # noqa: E731
        "conditions": _cond("={{ $json.temperatura }}", val, cid),
        "renameOutput": True, "outputKey": key}
    nodes = [
        _node("wh-1", "Webhook · Consulta de paciente", "n8n-nodes-base.webhook",
              TV["webhook"], [-480, 300],
              {"httpMethod": "POST", "path": "clinica/lead",
               "responseMode": "responseNode", "options": {}},
              {"webhookId": "clinica-ejemplo-captacion"}),
        _node("zoho-find", "Zoho CRM · Buscar leads", "n8n-nodes-base.zohoCrm", TV["zoho"],
              [-260, 300],
              {"resource": "lead", "operation": "getAll", "returnAll": False,
               "limit": 200, "options": {}},
              {"alwaysOutputData": True,
               "notes": "Trae los últimos 200 leads para deduplicar por email/teléfono. "
                        "Con un CRM grande: sustituir por HTTP Request a la API de búsqueda "
                        "(/crm/v6/Leads/search?email=...). Credencial: Zoho OAuth2."}),
        _node("code-1", "Procesar y puntuar", "n8n-nodes-base.code", TV["code"],
              [-40, 300], {"jsCode": js_prod}),
        _node("if-1", "¿Es lead nuevo?", "n8n-nodes-base.if", TV["if"], [180, 300],
              {"conditions": _cond("={{ $json.resultado }}", "nuevo", "cif"),
               "options": {}}),
        _node("zoho-create", "Zoho CRM · Crear lead", "n8n-nodes-base.zohoCrm", TV["zoho"],
              [420, 180],
              {"resource": "lead", "operation": "create",
               "lastName": "={{ $json.zoho_lead.Last_Name }}",
               "company": "={{ $json.zoho_lead.Company }}",
               "additionalFields": {
                   "firstName": "={{ $json.zoho_lead.First_Name }}",
                   "email": "={{ $json.zoho_lead.Email }}",
                   "phone": "={{ $json.zoho_lead.Phone }}",
                   "description": "={{ $json.zoho_lead.Description }}",
                   "leadSource": "={{ $json.zoho_lead.Lead_Source }}",
                   "customFields": {"customFields": [
                       {"fieldId": "Lead_Score", "value": "={{ $json.zoho_lead.Lead_Score }}"},
                       {"fieldId": "Area_Terapia", "value": "={{ $json.zoho_lead.Area_Terapia }}"},
                       {"fieldId": "Temperatura", "value": "={{ $json.zoho_lead.Temperatura }}"},
                       {"fieldId": "Canal", "value": "={{ $json.zoho_lead.Canal }}"},
                       {"fieldId": "Motivo_Corto", "value": "={{ $json.zoho_lead.Motivo_Corto }}"},
                       {"fieldId": "Mutua", "value": "={{ $json.zoho_lead.Mutua }}"},
                       {"fieldId": "Consentimiento_Salud", "value": "={{ $json.zoho_lead.Consentimiento_Salud }}"},
                   ]}}},
              {"notes": "Crear antes en Zoho CRM los campos personalizados de zoho/modulos.md "
                        "(Lead_Score, Area_Terapia, Temperatura, Canal, Motivo_Corto, Mutua, "
                        "Consentimiento_Salud). Comprobar los nombres API tras importar."}),
        _node("set-ctx", "Restaurar contexto del lead", "n8n-nodes-base.set", TV["set"],
              [640, 180],
              {"mode": "raw",
               "jsonOutput": "={{ JSON.stringify(" + ctx + ") }}",
               "options": {}},
              {"notes": "El nodo Zoho devuelve su propia respuesta: aquí se recupera el "
                        "resultado de 'Procesar y puntuar' para enrutar y responder."}),
        _node("sw-1", "Enrutar por temperatura", "n8n-nodes-base.switch", TV["switch"],
              [860, 180],
              {"rules": {"values": [sw("caliente", "caliente", "c1"),
                                    sw("tibio", "tibio", "c2"),
                                    sw("frio", "frio", "c3")]},
               "options": {"fallbackOutput": "none"}}),
        _node("gm-1", "Gmail · Avisar a coordinación", "n8n-nodes-base.gmail", TV["gmail"],
              [1100, 60],
              {"resource": "message", "operation": "send",
               "sendTo": "={{ $json.coordinacion.email }}",
               "subject": "={{ 'Lead caliente ' + $json.score + '/100 · ' + $json.area }}",
               "message": "={{ $json.mensaje_coordinacion }}",
               "options": {}},
              {"notes": "Alternativa sin Gmail: nodo Send Email (SMTP). Credencial Gmail OAuth2."}),
        _node("set-nur", "Nurturing · Preparar alta en secuencia", "n8n-nodes-base.set",
              TV["set"], [1100, 300],
              {"assignments": _asig([
                  ("n1", "secuencia_id", "={{ $json.secuencia.id }}"),
                  ("n2", "email", "={{ $json.crm_fila.email }}")]),
               "includeOtherFields": True, "options": {}}),
        _node("http-mkt", "Zoho Marketing Automation / Campaigns: añadir a lista",
              "n8n-nodes-base.httpRequest", TV["http"], [1320, 300],
              {"method": "POST",
               "url": "https://campaigns.zoho.eu/api/v1.1/json/listsubscribe",
               "authentication": "predefinedCredentialType",
               "nodeCredentialType": "zohoOAuth2Api",
               "sendQuery": True,
               "queryParameters": {"parameters": [
                   {"name": "resfmt", "value": "JSON"},
                   {"name": "listkey", "value": "REEMPLAZAR_LIST_KEY_NURTURING"},
                   {"name": "contactinfo",
                    "value": "={{ JSON.stringify({ 'Contact Email': $json.email }) }}"}]},
               "options": {}},
              {"disabled": True,
               "notes": "COMENTADO (desactivado): activar cuando exista la lista en Zoho "
                        "Campaigns / Marketing Automation. Placeholders: REEMPLAZAR_LIST_KEY_*; "
                        "la lista depende de $json.secuencia_id (tibio/frío). Credencial OAuth2 "
                        "de Zoho asignada en n8n, nunca en el JSON."}),
        _node("resp-ok", "Responder · Alta", "n8n-nodes-base.respondToWebhook",
              TV["respond"], [1560, 180],
              {"respondWith": "json",
               "responseBody": "={{ JSON.stringify(" + "$('Restaurar contexto del lead').item.json" + ") }}",
               "options": {}}),
        _set("set-no", "Descartado / duplicado · Solo log", [420, 460], [
            ("d1", "detalle_accion",
             "={{ $json.resultado === 'duplicado' ? 'Duplicado: no se crea lead' : 'Inválido: ' + $json.motivo }}")]),
        _node("resp-no", "Responder · Descartado", "n8n-nodes-base.respondToWebhook",
              TV["respond"], [640, 460],
              {"respondWith": "firstIncomingItem", "options": {}}),
        # ── seguimiento 48 h ──
        _node("cron-1", "Cada hora", "n8n-nodes-base.scheduleTrigger", TV["schedule"],
              [-480, 760],
              {"rule": {"interval": [{"field": "hours", "hoursInterval": 1}]}}),
        _node("zoho-read", "Zoho CRM · Leer leads para seguimiento", "n8n-nodes-base.zohoCrm",
              TV["zoho"], [-260, 760],
              {"resource": "lead", "operation": "getAll", "returnAll": False,
               "limit": 200, "options": {}},
              {"alwaysOutputData": True}),
        _node("code-2", "Seguimiento 48 h", "n8n-nodes-base.code", TV["code"],
              [-40, 760], {"jsCode": _codigo_seguimiento(js, prod=True)}),
        _node("gm-2", "Gmail · Recordatorio al coordinador", "n8n-nodes-base.gmail", TV["gmail"],
              [180, 760],
              {"resource": "message", "operation": "send",
               "sendTo": "={{ $json.coordinacion.email }}",
               "subject": "={{ 'Seguimiento pendiente · ' + $json.area }}",
               "message": "={{ $json.mensaje_recordatorio }}",
               "options": {}}),
        _node("zoho-mark", "Zoho CRM · Marcar seguimiento enviado", "n8n-nodes-base.zohoCrm",
              TV["zoho"], [420, 760],
              {"resource": "lead", "operation": "update",
               "leadId": "={{ $('Seguimiento 48 h').item.json.id }}",
               "updateFields": {"customFields": {"customFields": [
                   {"fieldId": "Seguimiento_Enviado", "value": True}]}}},
              {"notes": "Campo personalizado Seguimiento_Enviado (casilla) en Leads: "
                        "evita repetir el aviso cada hora."}),
    ]
    connections = {
        "Webhook · Consulta de paciente": _link("Zoho CRM · Buscar leads"),
        "Zoho CRM · Buscar leads": _link("Procesar y puntuar"),
        "Procesar y puntuar": _link("¿Es lead nuevo?"),
        "¿Es lead nuevo?": {"main": [
            [{"node": "Zoho CRM · Crear lead", "type": "main", "index": 0}],
            [{"node": "Descartado / duplicado · Solo log", "type": "main", "index": 0}],
        ]},
        "Zoho CRM · Crear lead": _link("Restaurar contexto del lead"),
        "Restaurar contexto del lead": _link("Enrutar por temperatura"),
        "Enrutar por temperatura": {"main": [
            [{"node": "Gmail · Avisar a coordinación", "type": "main", "index": 0}],
            [{"node": "Nurturing · Preparar alta en secuencia", "type": "main", "index": 0}],
            [{"node": "Nurturing · Preparar alta en secuencia", "type": "main", "index": 0}],
        ]},
        "Gmail · Avisar a coordinación": _link("Responder · Alta"),
        "Nurturing · Preparar alta en secuencia":
            _link("Zoho Marketing Automation / Campaigns: añadir a lista"),
        "Zoho Marketing Automation / Campaigns: añadir a lista": _link("Responder · Alta"),
        "Descartado / duplicado · Solo log": _link("Responder · Descartado"),
        "Cada hora": _link("Zoho CRM · Leer leads para seguimiento"),
        "Zoho CRM · Leer leads para seguimiento": _link("Seguimiento 48 h"),
        "Seguimiento 48 h": _link("Gmail · Recordatorio al coordinador"),
        "Gmail · Recordatorio al coordinador": _link("Zoho CRM · Marcar seguimiento enviado"),
    }
    return {
        "id": "clinicacaptacionprod",
        "name": "Clínica Ejemplo (ficticia) · Captación (producción)",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"instanceId": "clinica-ejemplo-prod"},
        "tags": [{"name": "clinica-ejemplo"}, {"name": "captacion"}],
    }


# ── tickets de soporte ──────────────────────────────────────────────────────

def build_ticket_demo(js: str) -> dict:
    """Webhook → Crear ticket (Code) → IF vinculado → Set → Responder."""
    nodes = [
        _node("wh-01", "Webhook · Solicitud de soporte", "n8n-nodes-base.webhook",
              TV["webhook"], [-220, 300],
              {"httpMethod": "POST", "path": "clinica/ticket",
               "responseMode": "responseNode", "options": {"allowedOrigins": "*"}},
              {"webhookId": "clinica-ejemplo-ticket-demo"}),
        _node("code-01", "Crear ticket", "n8n-nodes-base.code", TV["code"],
              [20, 300], {"jsCode": js},
              {"notes": "Busca al paciente por email en el CRM demo (5 pacientes ficticios), "
                        "clasifica tipo, prioridad y departamento."}),
        _node("if-01", "¿Paciente vinculado?", "n8n-nodes-base.if", TV["if"], [260, 300],
              {"conditions": _cond("={{ String($json.vinculado) }}", "true", "cv"),
               "options": {}}),
        _set("set-v", "Ticket · Vinculado al paciente", [520, 180], [
            ("t1", "detalle_accion",
             "={{ 'Crear ticket en Desk para ' + $json.paciente.nombre + ' (' + $json.paciente.id + ') · ' + $json.departamento + ' · prioridad ' + $json.prioridad }}")]),
        _set("set-s", "Ticket · Sin vincular", [520, 420], [
            ("t2", "detalle_accion",
             "={{ $json.resultado === 'invalido' ? 'Rechazado: ' + $json.motivo : 'Crear ticket sin vincular · asignar a recepción para asociarlo al paciente' }}")]),
        _node("resp-01", "Responder a la landing", "n8n-nodes-base.respondToWebhook",
              TV["respond"], [780, 300],
              {"respondWith": "firstIncomingItem", "options": {}}),
    ]
    connections = {
        "Webhook · Solicitud de soporte": _link("Crear ticket"),
        "Crear ticket": _link("¿Paciente vinculado?"),
        "¿Paciente vinculado?": {"main": [
            [{"node": "Ticket · Vinculado al paciente", "type": "main", "index": 0}],
            [{"node": "Ticket · Sin vincular", "type": "main", "index": 0}],
        ]},
        "Ticket · Vinculado al paciente": _link("Responder a la landing"),
        "Ticket · Sin vincular": _link("Responder a la landing"),
    }
    return {
        "id": "clinicaticketdemo",
        "name": "Clínica Ejemplo (ficticia) · Soporte tipo Desk (DEMO sin credenciales)",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"instanceId": "clinica-ejemplo-demo"},
        "tags": [{"name": "clinica-ejemplo"}, {"name": "demo"}],
    }


def build_ticket_prod(js: str) -> dict:
    """Zoho CRM (buscar contacto) + Zoho Desk API (HTTP Request, OAuth2)."""
    js_prod = _reemplazar(
        js,
        "const store = $getWorkflowStaticData('global');\n"
        "if (!Array.isArray(store.pacientes)) store.pacientes = PACIENTES_DEMO.slice();\n"
        "if (typeof store.tickets !== 'number') store.tickets = 0;",
        "// En producción los pacientes llegan del nodo Zoho CRM (módulo Contacts);\n"
        "// el número de ticket lo asigna Zoho Desk, aquí es solo provisional.\n"
        "const store = { tickets: 0, pacientes: $('Zoho CRM · Buscar contactos').all()\n"
        "  .filter((i) => i.json.Email)\n"
        "  .map((i) => ({ id: i.json.id,\n"
        "    nombre: ((i.json.First_Name || '') + ' ' + (i.json.Last_Name || '')).trim(),\n"
        "    email: String(i.json.Email).trim().toLowerCase() })) };", "pacientes")
    js_prod = _reemplazar(
        js_prod, "for (const item of $input.all()) {",
        "// La solicitud viene del webhook: $input trae los contactos del CRM\n"
        "for (const item of $('Webhook · Solicitud de soporte').all()) {", "bucle")

    nodes = [
        _node("wh-1", "Webhook · Solicitud de soporte", "n8n-nodes-base.webhook",
              TV["webhook"], [-480, 300],
              {"httpMethod": "POST", "path": "clinica/ticket",
               "responseMode": "responseNode", "options": {}},
              {"webhookId": "clinica-ejemplo-ticket"}),
        _node("zoho-find", "Zoho CRM · Buscar contactos", "n8n-nodes-base.zohoCrm", TV["zoho"],
              [-260, 300],
              {"resource": "contact", "operation": "getAll", "returnAll": False,
               "limit": 200, "options": {}},
              {"alwaysOutputData": True,
               "notes": "Para buscar al paciente por email. Con un CRM grande: HTTP Request a "
                        "/crm/v6/Contacts/search?email=... Credencial: Zoho OAuth2."}),
        _node("code-1", "Crear ticket", "n8n-nodes-base.code", TV["code"],
              [-40, 300], {"jsCode": js_prod}),
        _node("if-1", "¿Paciente vinculado?", "n8n-nodes-base.if", TV["if"], [180, 300],
              {"conditions": _cond("={{ String($json.vinculado) }}", "true", "cv"),
               "options": {}}),
        _set("set-v", "Ticket · Vinculado al paciente", [420, 180], [
            ("t1", "etiqueta_ticket", "vinculado")]),
        _set("set-s", "Ticket · Sin vincular", [420, 420], [
            ("t2", "etiqueta_ticket", "sin vincular")]),
        _node("http-desk", "Zoho Desk · Crear ticket", "n8n-nodes-base.httpRequest", TV["http"],
              [660, 300],
              {"method": "POST",
               "url": "https://desk.zoho.eu/api/v1/tickets",
               "authentication": "predefinedCredentialType",
               "nodeCredentialType": "zohoOAuth2Api",
               "sendHeaders": True,
               "headerParameters": {"parameters": [
                   {"name": "orgId", "value": "REEMPLAZAR_ORG_ID_DESK"}]},
               "sendBody": True, "specifyBody": "json",
               "jsonBody": "={{ JSON.stringify($json.zoho_desk) }}",
               "options": {}},
              {"notes": "API de Zoho Desk (centro de datos .eu). Placeholders: orgId y, en "
                        "$json.zoho_desk.departmentId, los IDs de departamento "
                        "(REEMPLAZAR_ID_DEPTO_*). Credencial OAuth2 con scope Desk.tickets.CREATE "
                        "asignada en n8n, nunca en el JSON. Los tickets 'sin vincular' llevan "
                        "etiqueta para que recepción los asocie a mano."}),
        _node("resp-1", "Responder a la landing", "n8n-nodes-base.respondToWebhook",
              TV["respond"], [900, 300],
              {"respondWith": "json",
               "responseBody": "={{ JSON.stringify($('Crear ticket').item.json) }}",
               "options": {}}),
        _set("set-no", "Rechazado · Solo log", [420, 560], [
            ("t3", "detalle_accion", "={{ 'Rechazado: ' + $json.motivo }}")]),
    ]
    connections = {
        "Webhook · Solicitud de soporte": _link("Zoho CRM · Buscar contactos"),
        "Zoho CRM · Buscar contactos": _link("Crear ticket"),
        "Crear ticket": _link("¿Paciente vinculado?"),
        "¿Paciente vinculado?": {"main": [
            [{"node": "Ticket · Vinculado al paciente", "type": "main", "index": 0}],
            [{"node": "Ticket · Sin vincular", "type": "main", "index": 0}],
        ]},
        "Ticket · Vinculado al paciente": _link("Zoho Desk · Crear ticket"),
        "Ticket · Sin vincular": _link("Zoho Desk · Crear ticket"),
        "Zoho Desk · Crear ticket": _link("Responder a la landing"),
    }
    return {
        "id": "clinicaticketprod",
        "name": "Clínica Ejemplo (ficticia) · Soporte Zoho Desk (producción)",
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"instanceId": "clinica-ejemplo-prod"},
        "tags": [{"name": "clinica-ejemplo"}, {"name": "soporte"}],
    }


def main():
    js_cap = (SRC / "captacion_clinica.js").read_text(encoding="utf-8")
    js_tic = (SRC / "ticket_soporte.js").read_text(encoding="utf-8")
    OUT.mkdir(parents=True, exist_ok=True)
    for nombre, wf in (
        ("workflow_captacion_demo.json", build_captacion_demo(js_cap)),
        ("workflow_captacion.json", build_captacion_prod(js_cap)),
        ("workflow_ticket_demo.json", build_ticket_demo(js_tic)),
        ("workflow_ticket.json", build_ticket_prod(js_tic)),
    ):
        p = OUT / nombre
        # newline="\n" a propósito: en Windows Python escribiría CRLF y el
        # archivo saldría "modificado" en cada build, aunque no cambie nada.
        p.write_text(json.dumps(wf, indent=2, ensure_ascii=False),
                     encoding="utf-8", newline="\n")
        print(f"✓ {p.relative_to(ROOT)} — {len(wf['nodes'])} nodos")
    print("\nImporta los DEMO en n8n (Workflows → Import from File) y actívalos:")
    print("  funcionan sin ninguna credencial (todos los datos son ficticios).")


if __name__ == "__main__":
    main()
