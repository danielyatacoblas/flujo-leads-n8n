#!/usr/bin/env python3
"""Construye los workflows de n8n del caso "Clínica Ejemplo (ficticia)":
emparejar carpetas de historia clínica de Google Drive con Contactos de Zoho CRM
sin renombrar carpetas, y crear la carpeta de un paciente nuevo sin duplicarla.

    python scripts/generar_data_clinica.py     # una vez: crea data/clinica_*.csv
    python scripts/build_workflow_carpetas.py

Genera en workflows/:
  workflow_carpetas_demo.json                  → importable y ejecutable SIN credenciales
  workflow_carpetas.json                       → producción (Google Drive + Zoho CRM + Sheets)
  workflow_carpeta_paciente_nuevo_demo.json    → webhook idempotente, SIN credenciales
  workflow_carpeta_paciente_nuevo.json         → producción (Drive crear carpeta + Zoho CRM)

PRIVACIDAD (datos de salud, RGPD art. 9): en el CRM solo se guarda el ID de la
carpeta (campo custom `Drive_Folder_ID` en Contactos). El contenido clínico se
queda en Drive. Los workflows solo ven nombres y códigos de carpeta.

El JS de los nodos Code vive en workflows/src/*.js (revisable y con resaltado).
El bloque `// <FUENTE_DATOS>` de cada archivo es lo único que cambia entre demo
y producción; este script lo sustituye. La salida es determinista: correr el
build dos veces no cambia ningún archivo.
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_workflow import _cond, _node  # noqa: E402  (helpers del build existente)

SRC = ROOT / "workflows" / "src"
OUT = ROOT / "workflows"
DATA = ROOT / "data"

# Cuántos ejemplos de cada caso lleva la muestra embebida en el workflow demo.
CUOTAS_MUESTRA = {
    "codigo": 6, "solo_codigo": 3, "nombre_exacto": 8, "mayus_tildes": 6,
    "orden_invertido": 6, "tipeo": 10, "sin_ap2": 4, "ambiguo": 5,
    "homonimo": 3, "sin_registro": 8,
}
PACIENTES_DUPLICADOS_EN_MUESTRA = 5


def _leer_csv(nombre: str) -> list[dict]:
    ruta = DATA / nombre
    if not ruta.exists():
        raise SystemExit(f"falta {ruta.relative_to(ROOT)}: "
                         "corre antes python scripts/generar_data_clinica.py")
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def muestra_demo() -> dict:
    """Muestra reducida (~100 carpetas) de la data sintética, con al menos
    unos cuantos ejemplos de cada caso. Va embebida en el workflow demo para
    que importe y corra sin archivos externos."""
    pacientes = _leer_csv("clinica_pacientes_crm.csv")
    carpetas = _leer_csv("clinica_carpetas_drive.csv")
    verdad = _leer_csv("clinica_verdad_terreno.csv")

    elegidas: set[str] = set()
    ids_pacientes: set[str] = set()
    usados: dict[str, int] = {}
    duplicados: list[str] = []
    for v in verdad:
        caso = v["caso"]
        if caso == "duplicado":
            if v["id_crm_real"] not in duplicados and len(duplicados) < PACIENTES_DUPLICADOS_EN_MUESTRA:
                duplicados.append(v["id_crm_real"])
            continue
        if usados.get(caso, 0) < CUOTAS_MUESTRA.get(caso, 0):
            usados[caso] = usados.get(caso, 0) + 1
            elegidas.add(v["folder_id"])
            ids_pacientes.update(x for x in (v["id_crm_real"], v["id_crm_rival"]) if x)
    for v in verdad:
        if v["caso"] == "duplicado" and v["id_crm_real"] in duplicados:
            elegidas.add(v["folder_id"])
            ids_pacientes.add(v["id_crm_real"])

    return {
        "pacientes": [
            {k: p[k] for k in ("id_crm", "codigo_paciente", "nombre", "apellidos", "folder_id")}
            for p in pacientes if p["id_crm"] in ids_pacientes],
        "carpetas": [
            {"folder_id": c["folder_id"], "nombre": c["nombre"]}
            for c in carpetas if c["folder_id"] in elegidas],
    }


def _inyectar(js: str, nuevo: str, marca: str = "FUENTE_DATOS") -> str:
    """Sustituye el bloque `// <MARCA> … // </MARCA>` del JS por `nuevo`."""
    ini, fin = f"// <{marca}>", f"// </{marca}>"
    i, j = js.find(ini), js.find(fin)
    if i < 0 or j < 0:
        raise SystemExit(f"no se encontró el bloque {marca} en el JS fuente")
    return js[:i] + nuevo.rstrip("\n") + "\n" + js[j + len(fin):].lstrip("\n")


def _set(nid, nombre, pos, asignaciones):
    return _node(nid, nombre, "n8n-nodes-base.set", 3.4, pos,
                 {"assignments": {"assignments": [
                     {"id": f"{nid}-{k}", "name": n, "value": v, "type": "string"}
                     for k, (n, v) in enumerate(asignaciones)]},
                  "includeOtherFields": True, "options": {}})


def _nota(nid, pos, texto, ancho=360, alto=160):
    return _node(nid, "Nota", "n8n-nodes-base.stickyNote", 1, pos,
                 {"content": texto, "height": alto, "width": ancho})


def _link(*destinos):
    return {"main": [[{"node": d, "type": "main", "index": 0} for d in destinos]]}


JS_RESUMEN = (
    "// Conteos del emparejado (espejo de resumen() en src/emparejar_carpetas.py)\n"
    "const filas = $input.all().map((i) => i.json);\n"
    "const porMotivo = {};\n"
    "for (const f of filas) porMotivo[f.motivo] = (porMotivo[f.motivo] || 0) + 1;\n"
    "const cuenta = (franja) => filas.filter((f) => f.franja === franja).length;\n"
    "return [{ json: {\n"
    "  total: filas.length,\n"
    "  vincular: cuenta('vincular'),\n"
    "  revision: cuenta('revision'),\n"
    "  sin_pareja: cuenta('sin_pareja'),\n"
    "  por_motivo: porMotivo,\n"
    "} }];\n")

NOTA_PRIVACIDAD = ("DATOS SINTÉTICOS de una clínica ficticia. Privacidad (RGPD art. 9): "
                   "en el CRM solo vive el ID de la carpeta (Drive_Folder_ID); "
                   "el contenido clínico se queda en Drive.")


def _switch_franja(nid, pos):
    return _node(nid, "Enrutar por franja", "n8n-nodes-base.switch", 3, pos,
                 {"rules": {"values": [
                     {"conditions": _cond("={{ $json.franja }}", "vincular", f"{nid}-1"),
                      "renameOutput": True, "outputKey": "vincular"},
                     {"conditions": _cond("={{ $json.franja }}", "revision", f"{nid}-2"),
                      "renameOutput": True, "outputKey": "revision"},
                     {"conditions": _cond("={{ $json.franja }}", "sin_pareja", f"{nid}-3"),
                      "renameOutput": True, "outputKey": "sin_pareja"},
                 ]}, "options": {}})


def _envoltorio(wid, nombre, nodes, connections, etiquetas):
    # n8n solo guarda workflowStaticData si el id tiene <= 21 caracteres
    # (isWorkflowIdValid); con un id más largo la persistencia falla en silencio
    # y la demo idempotente respondería siempre "Carpeta creada".
    assert 0 < len(wid) <= 21, f"id de workflow demasiado largo para n8n: {wid!r}"
    return {
        "id": wid,
        "name": nombre,
        "nodes": nodes,
        "connections": connections,
        "settings": {"executionOrder": "v1"},
        "pinData": {},
        "meta": {"instanceId": "clinica-ejemplo-" + wid},
        "tags": [{"name": t} for t in etiquetas],
    }


# ── 1) Emparejar carpetas ───────────────────────────────────────────────────

def build_carpetas_demo(js: str, muestra: dict) -> dict:
    """Manual → Cargar datos → Emparejar → Switch por franja → 3 Set.
    "Resumen" cuelga de Emparejar (rama paralela) para ejecutarse UNA vez con
    todas las filas. No usa ninguna credencial."""
    datos_js = (
        "// DATOS 100% SINTÉTICOS (clínica ficticia): muestra reducida de\n"
        "// data/clinica_*.csv, embebida para que el workflow corra sin archivos\n"
        "// ni credenciales. Regenerar con: python scripts/build_workflow_carpetas.py\n"
        "const datos = "
        + json.dumps(muestra, ensure_ascii=False, separators=(",", ":"))
        + ";\nreturn [{ json: datos }];\n")
    nodes = [
        _nota("n-0", [-260, 80], NOTA_PRIVACIDAD),
        _node("mt-1", "Al ejecutar (manual)", "n8n-nodes-base.manualTrigger", 1,
              [-220, 300], {}),
        _node("cd-1", "Cargar datos sintéticos", "n8n-nodes-base.code", 2,
              [20, 300], {"jsCode": datos_js}),
        _node("em-1", "Emparejar", "n8n-nodes-base.code", 2, [260, 300], {"jsCode": js}),
        _switch_franja("sw-1", [500, 300]),
        _set("st-v", "Vincular en CRM", [760, 140],
             [("accion", "Escribir Drive_Folder_ID en el Contacto de Zoho CRM"),
              ("drive_folder_id", "={{ $json.folder_id }}")]),
        _set("st-r", "Cola de revisión", [760, 300],
             [("accion", "Enviar a la cola de revisión humana (ver columna motivo)")]),
        _set("st-s", "Sin pareja", [760, 460],
             [("accion", "Dejar sin vincular: alta antigua sin Contacto en el CRM")]),
        _node("rs-1", "Resumen", "n8n-nodes-base.code", 2, [500, 600],
              {"jsCode": JS_RESUMEN},
              {"notes": "Se ejecuta una vez con las filas de 'Emparejar'"}),
    ]
    connections = {
        "Al ejecutar (manual)": _link("Cargar datos sintéticos"),
        "Cargar datos sintéticos": _link("Emparejar"),
        "Emparejar": _link("Enrutar por franja", "Resumen"),
        "Enrutar por franja": {"main": [
            [{"node": "Vincular en CRM", "type": "main", "index": 0}],
            [{"node": "Cola de revisión", "type": "main", "index": 0}],
            [{"node": "Sin pareja", "type": "main", "index": 0}],
        ]},
    }
    return _envoltorio("clinicacarpetasdemo",
                       "Clínica Ejemplo · Emparejar carpetas Drive ↔ CRM (DEMO sin credenciales)",
                       nodes, connections, ["clinica-ejemplo", "demo"])


FUENTE_PROD_EMPAREJAR = """\
// En producción los datos vienen de los nodos Zoho CRM y Google Drive anteriores.
// Ajusta los nombres de campo si tu CRM usa otros (Codigo_Paciente y
// Drive_Folder_ID son campos custom del módulo Contactos).
const pacientes = $('Zoho CRM · Obtener pacientes').all().map((i) => ({
  id_crm: i.json.id,
  codigo_paciente: i.json.Codigo_Paciente || '',
  nombre: i.json.First_Name || '',
  apellidos: i.json.Last_Name || '',
  folder_id: i.json.Drive_Folder_ID || '',
}));
const carpetas = $('Drive · Listar carpetas').all().map((i) => ({
  folder_id: i.json.id,
  nombre: i.json.name,
}));
"""

CRED_DRIVE = {"googleDriveOAuth2Api": {"id": "REEMPLAZAR_ID_CREDENCIAL",
                                       "name": "Google Drive (REEMPLAZAR)"}}
CRED_ZOHO = {"zohoOAuth2Api": {"id": "REEMPLAZAR_ID_CREDENCIAL",
                               "name": "Zoho CRM (REEMPLAZAR)"}}
CRED_SHEETS = {"googleSheetsOAuth2Api": {"id": "REEMPLAZAR_ID_CREDENCIAL",
                                         "name": "Google Sheets (REEMPLAZAR)"}}


def _zoho_guardar_folder(nid, nombre, pos, contact_id, folder_id):
    return _node(nid, nombre, "n8n-nodes-base.zohoCrm", 1, pos,
                 {"resource": "contact", "operation": "update",
                  "contactId": contact_id,
                  "updateFields": {"customFields": {"customFields": [
                      {"fieldId": "Drive_Folder_ID", "value": folder_id}]}}},
                 {"credentials": CRED_ZOHO,
                  "notes": "Solo se guarda el ID de la carpeta (RGPD art. 9)"})


def build_carpetas_prod(js: str) -> dict:
    """Producción: Google Drive (listar) + Zoho CRM (Contactos) → Emparejar →
    Switch → Zoho (guardar Drive_Folder_ID) / Google Sheets (cola de revisión)."""
    js_prod = _inyectar(js, FUENTE_PROD_EMPAREJAR)
    nodes = [
        _node("mt-1", "Al ejecutar (manual)", "n8n-nodes-base.manualTrigger", 1,
              [-460, 300], {},
              {"notes": "Sustituir por Schedule Trigger si se quiere repetir cada semana"}),
        _node("dr-1", "Drive · Listar carpetas", "n8n-nodes-base.googleDrive", 3,
              [-240, 300],
              {"resource": "fileFolder", "operation": "search", "returnAll": True,
               "filter": {"folderId": {"__rl": True, "mode": "id",
                                       "value": "REEMPLAZAR_ID_CARPETA_HISTORIAS"},
                          "whatToSearch": "folders"},
               "options": {}},
              {"credentials": CRED_DRIVE, "alwaysOutputData": True}),
        _node("zo-1", "Zoho CRM · Obtener pacientes", "n8n-nodes-base.zohoCrm", 1,
              [0, 300],
              {"resource": "contact", "operation": "getAll", "returnAll": True,
               "options": {}},
              {"credentials": CRED_ZOHO,
               "notes": "Módulo Contactos. Necesita los campos custom Codigo_Paciente y Drive_Folder_ID"}),
        _node("em-1", "Emparejar", "n8n-nodes-base.code", 2, [240, 300], {"jsCode": js_prod}),
        _switch_franja("sw-1", [480, 300]),
        _zoho_guardar_folder("zo-2", "Zoho CRM · Guardar Drive_Folder_ID", [760, 140],
                             "={{ $json.id_crm }}", "={{ $json.folder_id }}"),
        _node("gs-1", "Sheets · Cola de revisión", "n8n-nodes-base.googleSheets", 4.5,
              [760, 300],
              {"operation": "append",
               "documentId": {"__rl": True, "value": "REEMPLAZAR_ID_HOJA", "mode": "id"},
               "sheetName": {"__rl": True, "value": "Cola de revisión", "mode": "name"},
               "columns": {"mappingMode": "autoMapInputData", "value": {}},
               "options": {}},
              {"credentials": CRED_SHEETS,
               "notes": "Columnas: folder_id,nombre,id_crm,score,franja,motivo"}),
        _node("no-1", "Sin pareja · Solo log", "n8n-nodes-base.noOp", 1, [760, 460], {}),
        _node("rs-1", "Resumen", "n8n-nodes-base.code", 2, [480, 600],
              {"jsCode": JS_RESUMEN}),
    ]
    connections = {
        "Al ejecutar (manual)": _link("Drive · Listar carpetas"),
        "Drive · Listar carpetas": _link("Zoho CRM · Obtener pacientes"),
        "Zoho CRM · Obtener pacientes": _link("Emparejar"),
        "Emparejar": _link("Enrutar por franja", "Resumen"),
        "Enrutar por franja": {"main": [
            [{"node": "Zoho CRM · Guardar Drive_Folder_ID", "type": "main", "index": 0}],
            [{"node": "Sheets · Cola de revisión", "type": "main", "index": 0}],
            [{"node": "Sin pareja · Solo log", "type": "main", "index": 0}],
        ]},
    }
    return _envoltorio("clinicacarpetasprod",
                       "Clínica Ejemplo · Emparejar carpetas Drive ↔ CRM (producción)",
                       nodes, connections, ["clinica-ejemplo", "carpetas"])


# ── 2) Carpeta del paciente nuevo ───────────────────────────────────────────

FUENTE_PROD_NUEVO = """\
// En producción el "Drive" es la salida del nodo de búsqueda de Google Drive
// (carpetas cuyo nombre contiene el código del paciente).
const pacientes = [$('Webhook · Paciente nuevo').first().json.body];
const driveIndex = indexarDrive(
  $('Drive · Buscar carpeta del paciente').all()
    .map((i) => i.json)
    .filter((j) => j.id)
    .map((j) => ({ folder_id: j.id, nombre: j.name })));
"""


def build_nuevo_demo(js: str) -> dict:
    """Webhook → Código idempotente → IF crear → Set → Responder.
    Llamar dos veces con el mismo paciente: la segunda responde "Ya existía"."""
    nodes = [
        _nota("n-0", [-260, 80], NOTA_PRIVACIDAD + " Pruébalo con: POST /webhook/clinica/paciente-nuevo "
              "{\"id_crm\":\"crm_900001\",\"codigo_paciente\":\"PAC-90001\","
              "\"nombre\":\"Ana\",\"apellidos\":\"Torres Gil\"}", 520, 180),
        _node("wh-1", "Webhook · Paciente nuevo", "n8n-nodes-base.webhook", 2,
              [-220, 300],
              {"httpMethod": "POST", "path": "clinica/paciente-nuevo",
               "responseMode": "responseNode", "options": {}},
              {"webhookId": "clinica-paciente-nuevo-demo"}),
        _node("cd-1", "Carpeta idempotente", "n8n-nodes-base.code", 2, [20, 300],
              {"jsCode": js}),
        _node("if-1", "¿Crear carpeta?", "n8n-nodes-base.if", 2, [260, 300],
              {"conditions": _cond("={{ $json.accion }}", "crear", "cif"),
               "options": {}}),
        _set("st-c", "Carpeta creada", [520, 200], [("estado", "Carpeta creada")]),
        _set("st-e", "Ya existía", [520, 400],
             [("estado", "={{ $json.accion === 'error' ? 'Error: ' + $json.motivo : 'Ya existía' }}")]),
        _node("rp-1", "Responder al webhook", "n8n-nodes-base.respondToWebhook", 1,
              [780, 300], {"respondWith": "allIncomingItems", "options": {}}),
    ]
    connections = {
        "Webhook · Paciente nuevo": _link("Carpeta idempotente"),
        "Carpeta idempotente": _link("¿Crear carpeta?"),
        "¿Crear carpeta?": {"main": [
            [{"node": "Carpeta creada", "type": "main", "index": 0}],
            [{"node": "Ya existía", "type": "main", "index": 0}],
        ]},
        "Carpeta creada": _link("Responder al webhook"),
        "Ya existía": _link("Responder al webhook"),
    }
    return _envoltorio("clinicapacnuevodemo",
                       "Clínica Ejemplo · Carpeta de paciente nuevo (DEMO sin credenciales)",
                       nodes, connections, ["clinica-ejemplo", "demo"])


def build_nuevo_prod(js: str) -> dict:
    """Producción: Webhook → buscar en Drive → Código idempotente → IF →
    Drive (crear carpeta) → Zoho CRM (guardar Drive_Folder_ID)."""
    js_prod = _inyectar(js, FUENTE_PROD_NUEVO)
    js_prod = _inyectar(js_prod, "", "REGISTRO_DEMO")
    nodes = [
        _node("wh-1", "Webhook · Paciente nuevo", "n8n-nodes-base.webhook", 2,
              [-460, 300],
              {"httpMethod": "POST", "path": "clinica/paciente-nuevo",
               "responseMode": "responseNode", "options": {}},
              {"webhookId": "clinica-paciente-nuevo",
               "notes": "Lo llama Zoho CRM (Deluge/webhook) al crear un Contacto"}),
        _node("dr-1", "Drive · Buscar carpeta del paciente", "n8n-nodes-base.googleDrive", 3,
              [-240, 300],
              {"resource": "fileFolder", "operation": "search",
               "searchMethod": "name",
               "queryString": "={{ $json.body.codigo_paciente }}",
               "returnAll": True,
               "filter": {"folderId": {"__rl": True, "mode": "id",
                                       "value": "REEMPLAZAR_ID_CARPETA_HISTORIAS"},
                          "whatToSearch": "folders"},
               "options": {}},
              {"credentials": CRED_DRIVE, "alwaysOutputData": True,
               "notes": "Si no hay resultados sigue con un item vacío (alwaysOutputData)"}),
        _node("cd-1", "Carpeta idempotente", "n8n-nodes-base.code", 2, [0, 300],
              {"jsCode": js_prod}),
        _node("if-1", "¿Crear carpeta?", "n8n-nodes-base.if", 2, [240, 300],
              {"conditions": _cond("={{ $json.accion }}", "crear", "cif"),
               "options": {}}),
        _node("dr-2", "Drive · Crear carpeta", "n8n-nodes-base.googleDrive", 3,
              [500, 200],
              {"resource": "folder", "operation": "create",
               "name": "={{ $json.nombre_carpeta }}",
               "driveId": {"__rl": True, "mode": "list", "value": "My Drive"},
               "folderId": {"__rl": True, "mode": "id",
                            "value": "REEMPLAZAR_ID_CARPETA_HISTORIAS"},
               "options": {}},
              {"credentials": CRED_DRIVE}),
        _zoho_guardar_folder("zo-1", "Zoho CRM · Guardar Drive_Folder_ID", [740, 200],
                             "={{ $('Carpeta idempotente').item.json.id_crm }}",
                             "={{ $('Drive · Crear carpeta').item.json.id }}"),
        _set("st-c", "Carpeta creada", [980, 200], [("estado", "Carpeta creada")]),
        _set("st-e", "Ya existía", [740, 420],
             [("estado", "={{ $json.accion === 'error' ? 'Error: ' + $json.motivo : 'Ya existía' }}")]),
        _node("rp-1", "Responder al webhook", "n8n-nodes-base.respondToWebhook", 1,
              [1220, 300], {"respondWith": "allIncomingItems", "options": {}}),
    ]
    connections = {
        "Webhook · Paciente nuevo": _link("Drive · Buscar carpeta del paciente"),
        "Drive · Buscar carpeta del paciente": _link("Carpeta idempotente"),
        "Carpeta idempotente": _link("¿Crear carpeta?"),
        "¿Crear carpeta?": {"main": [
            [{"node": "Drive · Crear carpeta", "type": "main", "index": 0}],
            [{"node": "Ya existía", "type": "main", "index": 0}],
        ]},
        "Drive · Crear carpeta": _link("Zoho CRM · Guardar Drive_Folder_ID"),
        "Zoho CRM · Guardar Drive_Folder_ID": _link("Carpeta creada"),
        "Carpeta creada": _link("Responder al webhook"),
        "Ya existía": _link("Responder al webhook"),
    }
    return _envoltorio("clinicapacnuevoprod",
                       "Clínica Ejemplo · Carpeta de paciente nuevo (producción)",
                       nodes, connections, ["clinica-ejemplo", "paciente-nuevo"])


def main():
    js_emp = (SRC / "emparejar_carpetas.js").read_text(encoding="utf-8")
    js_nue = (SRC / "carpeta_paciente_nuevo.js").read_text(encoding="utf-8")
    muestra = muestra_demo()
    OUT.mkdir(parents=True, exist_ok=True)
    for nombre, wf in (
            ("workflow_carpetas_demo.json", build_carpetas_demo(js_emp, muestra)),
            ("workflow_carpetas.json", build_carpetas_prod(js_emp)),
            ("workflow_carpeta_paciente_nuevo_demo.json", build_nuevo_demo(js_nue)),
            ("workflow_carpeta_paciente_nuevo.json", build_nuevo_prod(js_nue))):
        p = OUT / nombre
        # newline="\n" a propósito: en Windows Python escribiría CRLF y el
        # archivo saldría "modificado" en cada build, aunque no cambie nada.
        p.write_text(json.dumps(wf, indent=2, ensure_ascii=False),
                     encoding="utf-8", newline="\n")
        print(f"✓ {p.relative_to(ROOT)} — {len(wf['nodes'])} nodos")
    print(f"  muestra demo: {len(muestra['pacientes'])} pacientes, "
          f"{len(muestra['carpetas'])} carpetas")
    print("\nImporta los *_demo.json en n8n (Workflows → Import from File):")
    print("  funcionan sin ninguna credencial.")


if __name__ == "__main__":
    main()
