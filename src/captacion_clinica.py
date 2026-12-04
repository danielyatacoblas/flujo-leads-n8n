"""Captación de pacientes y soporte — Clínica Ejemplo de Rehabilitación (ficticia).

Referencia en Python (stdlib) de los nodos Code del workflow n8n
(`workflows/workflow_captacion*.json` y `workflows/workflow_ticket*.json`).
El espejo en JavaScript vive en `workflows/src/captacion_clinica.js` y
`workflows/src/ticket_soporte.js`; `tests/test_paridad_captacion.py` comprueba
que ambos den el mismo resultado.

    Webhook → normalizar → validar → deduplicar → clasificar área → puntuar
                                                    → alta en CRM (Leads)
                              caliente → aviso a coordinación + primera cita
                              tibio/frío → secuencia de nurturing
    Cada hora → seguimiento a las 48 h sin contacto

    Webhook (ticket) → buscar paciente por email → tipo, prioridad, departamento
                     → ticket en Zoho Desk (vinculado o "sin vincular")

Privacidad: TODOS los datos son sintéticos y el CRM guarda solo el motivo de
consulta en texto libre corto (máx. 200 caracteres) y el área. Nada de
diagnósticos, informes ni datos clínicos.

Reutiliza la normalización de nombre/email/mensaje de `flujo_leads.py`
(sin modificarlo); cambia solo el teléfono, que aquí es español (+34).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .flujo_leads import _sin_tildes, es_duplicado, normalizar_lead  # noqa: F401

# ── Catálogos ───────────────────────────────────────────────────────────────
# Orden = prioridad en caso de empate de palabras clave.
AREAS = ("pediatrica", "neurologica", "suelo_pelvico", "respiratoria",
         "traumatologia_deportiva", "general")

ETIQUETA_AREA = {
    "pediatrica": "Pediátrica",
    "neurologica": "Neurológica",
    "suelo_pelvico": "Suelo pélvico",
    "respiratoria": "Respiratoria",
    "traumatologia_deportiva": "Traumatología deportiva",
    "general": "Atención general",
}

# Palabras clave sin tildes y en minúsculas. Son zonas del cuerpo o tipos de
# servicio, no diagnósticos.
KEYWORDS_AREA = {
    "pediatrica": ("hijo", "hija", "nino", "nina", "pediatr", "infantil",
                   "mi bebe", "recien nacido", "gateo", "colegio"),
    "neurologica": ("neurolog", "ictus", "cerebral", "parkinson", "esclerosis",
                    "paralisis", "hemiplej", "equilibrio", "temblor",
                    "lesion medular"),
    "suelo_pelvico": ("pelvic", "incontinencia", "posparto", "postparto",
                      "embaraz", "prolapso", "vejiga", "matrona", "tras el parto",
                      "despues del parto", "dar a luz"),
    "respiratoria": ("respirar", "respirat", "pulmon", "falta de aire",
                     "ahogo", "asma", "bronqu", "oxigeno", "secreciones"),
    "traumatologia_deportiva": ("rodilla", "hombro", "tobillo", "ligamento",
                                "menisco", "tendon", "esguince", "fractura",
                                "protesis", "deport", "futbol", "running",
                                "lumbar", "cervical", "contractura", "muscul",
                                "lesion"),
}

# Frases que suben la urgencia (sin tildes, minúsculas).
URGENCIA_KW = ("me operaron", "post-operatorio", "postoperatorio",
               "post operatorio", "no puedo caminar", "dolor fuerte",
               "alta del hospital", "alta hospitalaria", "urgente", "urgencia",
               "cuanto antes", "lo antes posible", "hoy", "para manana",
               "cita manana", "cita de manana")

PUNTOS_CANAL = {"derivacion_medico": 15, "mutua": 12, "google_ads": 8,
                "instagram": 6, "web": 5}
PUNTOS_CANAL_OTRO = 3
PUNTOS_AREA = {"neurologica": 15, "traumatologia_deportiva": 12,
               "pediatrica": 12, "suelo_pelvico": 10, "respiratoria": 10,
               "general": 0}

UMBRAL_CALIENTE = 70
UMBRAL_TIBIO = 40
HORAS_SEGUIMIENTO = 48          # sin contacto en 48 h → recordatorio
MAX_MOTIVO = 200                # el CRM guarda solo un motivo corto
MAX_MOTIVO_CORTO = 140          # longitud del campo Motivo_Corto en Zoho
CANALES_CRM = ("derivacion_medico", "mutua", "google_ads", "instagram", "web")

LEAD_SOURCE = {"web": "Web", "google_ads": "Advertisement",
               "derivacion_medico": "External Referral", "mutua": "Partner",
               "instagram": "Social Media"}

COORDINACION = {
    "pediatrica": {"nombre": "Coordinación Pediátrica (ficticia)",
                   "email": "coord.pediatrica@example.com"},
    "neurologica": {"nombre": "Coordinación Neurológica (ficticia)",
                    "email": "coord.neurologica@example.com"},
    "suelo_pelvico": {"nombre": "Coordinación Suelo pélvico (ficticia)",
                      "email": "coord.suelopelvico@example.com"},
    "respiratoria": {"nombre": "Coordinación Respiratoria (ficticia)",
                     "email": "coord.respiratoria@example.com"},
    "traumatologia_deportiva": {"nombre": "Coordinación Traumatología deportiva (ficticia)",
                                "email": "coord.traumatologia@example.com"},
    "general": {"nombre": "Recepción (ficticia)",
                "email": "recepcion@example.com"},
}


# ── Normalizar / validar ────────────────────────────────────────────────────

def normalizar_telefono(crudo) -> str:
    """Teléfono español a E.164 (+34#########).

    Acepta "600 000 123", "+34 600 000 123", "0034600000123" y "34600000123".
    Lo que no encaja se deja tal cual: la validación lo rechazará.
    """
    t = re.sub(r"[^0-9+]", "", str(crudo or ""))
    if t.startswith("00"):
        t = "+" + t[2:]
    if t.startswith("+34"):
        pass
    elif t.startswith("34") and len(t) == 11:
        t = "+" + t
    elif len(t) == 9:
        t = "+34" + t
    return t


def _email_ok(email: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]{2,}", email or ""))


def _tel_ok(tel: str) -> bool:
    return bool(re.fullmatch(r"\+34[6-9][0-9]{8}", tel or ""))


def _consentimiento(valor) -> bool:
    return _sin_tildes(str(valor if valor is not None else "").strip().lower()) in (
        "true", "si", "1", "on", "yes")


def normalizar_consulta(crudo: dict) -> dict:
    """Limpia el payload de la landing. Recorta el motivo a 200 caracteres:
    la clínica no necesita (ni debe guardar) más detalle en el CRM."""
    limpio = {k: ("" if v is None else v) for k, v in crudo.items()}
    base = normalizar_lead(limpio)          # nombre, email, mensaje, canal, fecha
    return {
        "nombre": base["nombre"],
        "email": base["email"],
        "telefono": normalizar_telefono(limpio.get("telefono", "")),
        "mensaje": base["mensaje"][:MAX_MOTIVO],
        "canal": base["canal"],
        "fecha": base["fecha"],
        "mutua": " ".join(str(limpio.get("mutua", "")).split()),
        "area_solicitada": _sin_tildes(str(limpio.get("area", "")).strip().lower()),
        "consentimiento": _consentimiento(limpio.get("consentimiento")),
    }


def validar_consulta(lead: dict) -> tuple[bool, str]:
    """Válida con nombre, al menos un medio de contacto y consentimiento RGPD."""
    if not lead.get("nombre"):
        return False, "sin nombre"
    if not (_email_ok(lead.get("email", "")) or _tel_ok(lead.get("telefono", ""))):
        return False, "sin email ni teléfono válidos"
    if not lead.get("consentimiento"):
        return False, "sin consentimiento RGPD"
    return True, "ok"


# ── Clasificar área ─────────────────────────────────────────────────────────

def _texto(lead: dict) -> str:
    return _sin_tildes(str(lead.get("mensaje", "")).lower())


def clasificar_area(lead: dict) -> str:
    """Área con más palabras clave distintas en el motivo; empate → el orden
    de AREAS. Sin coincidencias, vale la que eligió el paciente en el
    formulario; si tampoco hay, 'general'."""
    texto = _texto(lead)
    mejor, mejor_n = "general", 0
    for area in AREAS[:-1]:
        n = sum(1 for k in KEYWORDS_AREA[area] if k in texto)
        if n > mejor_n:
            mejor, mejor_n = area, n
    if mejor == "general":
        pista = lead.get("area_solicitada", "")
        if pista in AREAS[:-1]:
            return pista
    return mejor


# ── Lead scoring ────────────────────────────────────────────────────────────

def temperatura(score: int) -> str:
    if score >= UMBRAL_CALIENTE:
        return "caliente"
    if score >= UMBRAL_TIBIO:
        return "tibio"
    return "frio"


def puntuar_lead(lead: dict, area: str) -> dict:
    """Puntúa 0-100 con reglas explicables. Devuelve {"score", "desglose"};
    cada regla del desglose lleva sus puntos y el motivo en una frase.

    urgencia 30 · canal 15 · mutua 10 · datos completos 20 · área 15 · detalle 10
    """
    desglose = []

    def regla(nombre: str, puntos: int, motivo: str) -> None:
        desglose.append({"regla": nombre, "puntos": puntos, "motivo": motivo})

    texto = _texto(lead)
    kw = next((k for k in URGENCIA_KW if k in texto), None)
    regla("urgencia", 30 if kw else 0,
          "frase de urgencia: " + kw if kw else "sin señales de urgencia")

    canal = lead.get("canal", "")
    regla("canal", PUNTOS_CANAL.get(canal, PUNTOS_CANAL_OTRO), "canal " + canal)

    tiene_mutua = bool(lead.get("mutua"))
    regla("mutua", 10 if tiene_mutua else 0,
          "con mutua o aseguradora" if tiene_mutua else "sin mutua ni aseguradora")

    email_ok = _email_ok(lead.get("email", ""))
    tel_ok = _tel_ok(lead.get("telefono", ""))
    if lead.get("nombre") and email_ok and tel_ok:
        regla("datos_completos", 20, "nombre, email y teléfono válidos")
    elif lead.get("nombre") and (email_ok or tel_ok):
        regla("datos_completos", 10, "solo un medio de contacto válido")
    else:
        regla("datos_completos", 0, "datos insuficientes")

    regla("area", PUNTOS_AREA[area], "área " + area)

    n = len(lead.get("mensaje", ""))
    if n >= 80:
        regla("detalle", 10, "motivo detallado (80 o más caracteres)")
    elif n >= 40:
        regla("detalle", 5, "motivo breve (40 a 79 caracteres)")
    else:
        regla("detalle", 0, "motivo muy corto (menos de 40 caracteres)")

    return {"score": min(100, sum(r["puntos"] for r in desglose)),
            "desglose": desglose}


# ── Acciones ────────────────────────────────────────────────────────────────

def _dividir_nombre(nombre: str) -> tuple[str, str]:
    partes = nombre.split(" ")
    if len(partes) > 1:
        return partes[0], " ".join(partes[1:])
    return "", partes[0]


def _zoho_lead(lead: dict, area: str, score: int, temp: str) -> dict:
    """Payload del módulo Leads de Zoho CRM. Los campos personalizados
    (Lead_Score, Area_Terapia, Temperatura, Canal, Motivo_Corto, Mutua,
    Consentimiento_Salud) están definidos en zoho/modulos.md."""
    nombre, apellidos = _dividir_nombre(lead["nombre"])
    return {
        "First_Name": nombre,
        "Last_Name": apellidos,
        "Email": lead["email"],
        "Phone": lead["telefono"],
        "Company": lead["mutua"] or "Particular",
        "Lead_Source": LEAD_SOURCE.get(lead["canal"], "Web"),
        "Description": lead["mensaje"],
        "Lead_Status": "Not Contacted",
        "Lead_Score": score,
        "Area_Terapia": area,
        "Temperatura": temp,
        "Canal": lead["canal"] if lead["canal"] in CANALES_CRM else "otro",
        "Motivo_Corto": lead["mensaje"][:MAX_MOTIVO_CORTO],
        "Mutua": lead["mutua"],
        "Consentimiento_Salud": lead["consentimiento"],
    }


def _respuesta(nombre: str, temp: str, area: str) -> str:
    primero = nombre.split(" ")[0]
    if temp == "caliente":
        return ("Gracias, " + primero + ". Coordinación de " + ETIQUETA_AREA[area]
                + " le llamará hoy para proponerle una primera valoración.")
    if temp == "tibio":
        return ("Gracias, " + primero + ". Le escribiremos en las próximas "
                "24 horas laborables con información y horarios.")
    return ("Gracias, " + primero + ". Hemos recibido su consulta y le "
            "responderemos en un máximo de 72 horas.")


def procesar_consulta(crudo: dict, crm: list[dict]) -> dict:
    """Pipeline completo contra el CRM actual (lista de dicts).

    {"resultado": "nuevo"|"duplicado"|"invalido", ...}. Si es nuevo, agrega la
    fila al CRM, igual que haría el nodo de Zoho CRM.
    """
    lead = normalizar_consulta(crudo)
    ok, motivo = validar_consulta(lead)
    if not ok:
        return {"resultado": "invalido", "motivo": motivo, "lead": lead}
    if es_duplicado(lead, crm):
        return {"resultado": "duplicado", "lead": lead}

    area = clasificar_area(lead)
    p = puntuar_lead(lead, area)
    score, temp = p["score"], temperatura(p["score"])
    contacto = lead["email"] or lead["telefono"]

    if temp == "caliente":
        accion = "aviso_coordinacion"
        mensaje_coord = ("Lead caliente " + str(score) + "/100 [" + ETIQUETA_AREA[area]
                         + "] " + lead["nombre"] + " (" + lead["canal"] + ") — "
                         + contacto + ". Proponer primera valoración en 24 h. "
                         'Motivo: "' + lead["mensaje"][:140] + '"')
        cita = {"tipo": "primera valoración", "plazo_horas": 24}
        secuencia = None
    else:
        accion = "nurturing"
        mensaje_coord = None
        cita = None
        secuencia = ({"id": "nurturing_tibio",
                      "descripcion": "3 correos en 7 días: qué esperar de la primera valoración"}
                     if temp == "tibio" else
                     {"id": "nurturing_frio",
                      "descripcion": "boletín mensual de hábitos saludables"})

    fila = {
        "nombre": lead["nombre"], "email": lead["email"],
        "telefono": lead["telefono"], "motivo": lead["mensaje"],
        "canal": lead["canal"], "fecha": lead["fecha"], "mutua": lead["mutua"],
        "area": area, "score": score, "temperatura": temp,
        "estado": "nuevo", "ultimo_contacto": "", "seguimiento_enviado": False,
    }
    crm.append(fila)

    return {
        "resultado": "nuevo",
        "area": area,
        "score": score,
        "desglose": p["desglose"],
        "temperatura": temp,
        "accion": accion,
        "coordinacion": COORDINACION[area],
        "mensaje_coordinacion": mensaje_coord,
        "cita_propuesta": cita,
        "secuencia": secuencia,
        "respuesta": _respuesta(lead["nombre"], temp, area),
        "lead": lead,
        "crm_fila": fila,
        "zoho_lead": _zoho_lead(lead, area, score, temp),
        "crm_total": len(crm),
    }


# ── Seguimiento 48 h ────────────────────────────────────────────────────────

def horas_sin_contacto(fila: dict, ahora: datetime):
    """Horas desde el último contacto (o desde el alta). None si no hay fecha."""
    base = fila.get("ultimo_contacto") or fila.get("fecha")
    try:
        t = datetime.fromisoformat(base)
    except (TypeError, ValueError):
        return None
    if t.tzinfo is not None:
        t = t.astimezone().replace(tzinfo=None)
    return (ahora - t).total_seconds() / 3600


def necesita_seguimiento(fila: dict, ahora: datetime) -> bool:
    """True si el lead sigue 'nuevo', no se le avisó ya y pasaron ≥48 h sin
    contacto. `seguimiento_enviado` evita repetir el aviso cada hora."""
    if fila.get("estado") != "nuevo" or fila.get("seguimiento_enviado"):
        return False
    h = horas_sin_contacto(fila, ahora)
    return h is not None and h >= HORAS_SEGUIMIENTO


# ── Soporte (ticket tipo Zoho Desk) ─────────────────────────────────────────

# Pacientes sintéticos del CRM demo. Solo nombre y contacto: nada clínico.
PACIENTES_DEMO = (
    {"id": "PAC-00001", "nombre": "Paciente Demo Uno", "email": "paciente1@example.com"},
    {"id": "PAC-00002", "nombre": "Paciente Demo Dos", "email": "paciente2@example.com"},
    {"id": "PAC-00003", "nombre": "Paciente Demo Tres", "email": "paciente3@example.com"},
    {"id": "PAC-00004", "nombre": "Paciente Demo Cuatro", "email": "paciente4@example.com"},
    {"id": "PAC-00005", "nombre": "Paciente Demo Cinco", "email": "paciente5@example.com"},
)

# Orden = prioridad en caso de empate.
TIPOS_TICKET = ("queja", "informe_mutua", "factura", "reprogramar_cita")
KEYWORDS_TICKET = {
    "queja": ("queja", "reclamacion", "reclamar", "maltrato", "mal trato",
              "insatisfech", "disconform", "espera excesiva"),
    "informe_mutua": ("informe", "mutua", "aseguradora", "autorizacion",
                      "poliza", "volante"),
    "factura": ("factura", "cobro", "recibo", "importe", "pago", "cargo"),
    "reprogramar_cita": ("reprogramar", "cambiar la cita", "cambiar mi cita",
                         "cambiar cita", "cambio de cita", "anular",
                         "cancelar la cita", "aplazar", "mover la cita"),
}
# "manana" suelto no vale: "por la mañana" es una franja horaria, no urgencia.
PRIORIDAD_ALTA_KW = ("hoy", "para manana", "cita manana", "cita de manana",
                     "urgente", "mutua rechaza")
PRIORIDAD_MEDIA_KW = ("error", "incorrect", "duplicad", "pendiente")
DEPARTAMENTO_TICKET = {
    "queja": "Dirección",
    "informe_mutua": "Mutuas y seguros",
    "factura": "Administración",
    "reprogramar_cita": "Recepción",
    "consulta_general": "Atención al paciente",
}
# Placeholders: en Zoho Desk cada departamento tiene su propio ID.
DESK_DEPARTAMENTO_ID = {t: "REEMPLAZAR_ID_DEPTO_" + t.upper()
                        for t in DEPARTAMENTO_TICKET}
PRIORIDAD_DESK = {"alta": "High", "media": "Medium", "baja": "Low"}
MAX_DESCRIPCION = 500


def clasificar_ticket(texto: str) -> str:
    mejor, mejor_n = "consulta_general", 0
    for tipo in TIPOS_TICKET:
        n = sum(1 for k in KEYWORDS_TICKET[tipo] if k in texto)
        if n > mejor_n:
            mejor, mejor_n = tipo, n
    return mejor


def prioridad_ticket(texto: str, tipo: str) -> str:
    if any(k in texto for k in PRIORIDAD_ALTA_KW):
        return "alta"
    if tipo in ("queja", "informe_mutua") or any(k in texto for k in PRIORIDAD_MEDIA_KW):
        return "media"
    return "baja"


def crear_ticket(crudo: dict, pacientes, numero: int = 1) -> dict:
    """Crea el ticket de soporte buscando al paciente por email en el CRM.

    Si no está → ticket igualmente creado pero marcado "sin vincular", para
    que recepción lo asocie a mano. Devuelve también el payload de Zoho Desk.
    """
    limpio = {k: ("" if v is None else v) for k, v in crudo.items()}
    base = normalizar_lead(limpio)
    asunto = " ".join(str(limpio.get("asunto", "")).split())
    descripcion = base["mensaje"][:MAX_DESCRIPCION]
    email, nombre = base["email"], base["nombre"]

    if not _email_ok(email):
        return {"resultado": "invalido", "motivo": "sin email válido",
                "vinculado": False}
    if not (asunto or descripcion):
        return {"resultado": "invalido", "motivo": "sin asunto ni mensaje",
                "vinculado": False}
    if not asunto:
        asunto = descripcion[:60]

    texto = _sin_tildes((asunto + " " + descripcion).lower())
    tipo = clasificar_ticket(texto)
    prioridad = prioridad_ticket(texto, tipo)
    departamento = DEPARTAMENTO_TICKET[tipo]
    paciente = next((p for p in pacientes if p["email"] == email), None)

    desk = {
        "subject": asunto,
        "description": descripcion,
        "departmentId": DESK_DEPARTAMENTO_ID[tipo],
        "contact": {"lastName": nombre or email.split("@")[0], "email": email},
        "priority": PRIORIDAD_DESK[prioridad],
        "channel": "Web",
        "status": "Open",
    }
    if paciente:
        desk["cf"] = {"cf_crm_paciente_id": paciente["id"]}

    return {
        "resultado": "ticket",
        "vinculado": paciente is not None,
        "paciente": ({"id": paciente["id"], "nombre": paciente["nombre"]}
                     if paciente else None),
        "tipo": tipo,
        "prioridad": prioridad,
        "departamento": departamento,
        "ticket": {
            "id": "TCK-" + str(numero).zfill(4),
            "asunto": asunto,
            "descripcion": descripcion,
            "estado": "Abierto",
            "etiqueta": "vinculado" if paciente else "sin vincular",
        },
        "zoho_desk": desk,
    }
