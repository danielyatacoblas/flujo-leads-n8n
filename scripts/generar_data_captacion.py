#!/usr/bin/env python3
"""Genera data/clinica_leads_ficticios.csv — consultas de captación SINTÉTICAS.

    python scripts/generar_data_captacion.py

Clínica Ejemplo de Rehabilitación (ficticia): ~80 consultas con semilla fija
(misma salida en cada corrida). Incluye a propósito lo que el flujo debe
resolver: duplicados (email o teléfono), datos incompletos, consultas sin
consentimiento RGPD y mensajes urgentes ("me operaron", "dolor fuerte"...).

Privacidad: nombres inventados, emails @example.com, teléfonos +34 600 0xx xxx
(rango ficticio) y motivos de consulta genéricos, SIN diagnósticos ni datos
clínicos.
"""
from __future__ import annotations

import csv
import random
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent.parent
SALIDA = ROOT / "data" / "clinica_leads_ficticios.csv"
SEMILLA = 2026
CAMPOS = ["nombre", "email", "telefono", "mensaje", "canal", "fecha",
          "mutua", "consentimiento"]

NOMBRES = ["Lucía", "Mateo", "Carmen", "Pablo", "Elena", "Javier", "Marta",
           "Álvaro", "Inés", "Sergio", "Paula", "Diego", "Rosa", "Hugo",
           "Nuria", "Adrián", "Cristina", "Iván", "Silvia", "Rubén"]
APELLIDOS = ["García", "Martínez", "López", "Sánchez", "Pérez", "Gómez",
             "Ruiz", "Díaz", "Moreno", "Muñoz", "Álvarez", "Romero",
             "Navarro", "Torres", "Domínguez", "Vega", "Ramos", "Gil"]
MUTUAS = ["Mutua Ejemplo", "Aseguradora Demo", "Seguros Ficticios S.A.",
          "Mutua Sintética"]

# Motivos de consulta genéricos por área: (corto, medio, largo).
# Corto <40 caracteres, medio 40-79, largo >=80.
MENSAJES = {
    "traumatologia_deportiva": (
        ["Información sobre fisioterapia deportiva", "Quiero cita por una lesión de rodilla"],
        ["Quiero empezar rehabilitación de hombro y ver horarios disponibles",
         "Necesito fisioterapia para el tobillo, juego al fútbol los fines de semana"],
        ["Hola, me gustaría información sobre rehabilitación de rodilla para volver a hacer running, "
         "y saber si trabajan con mutuas",
         "Busco un plan de recuperación para una lesión muscular que me impide entrenar, "
         "¿qué disponibilidad tienen por las tardes?"]),
    "neurologica": (
        ["Información sobre fisioterapia neurológica", "Consulta para un familiar"],
        ["Busco rehabilitación neurológica para mi padre, ¿qué horarios tienen?",
         "Quisiera información sobre terapia para trabajar el equilibrio"],
        ["Mi madre necesita rehabilitación neurológica de forma regular, ¿tienen plazas por la mañana "
         "y cuánto dura cada sesión?",
         "Pedimos información sobre el programa de rehabilitación neurológica y si hay primera "
         "valoración sin compromiso"]),
    "pediatrica": (
        ["Fisioterapia pediátrica, ¿precios?", "Cita para mi hija"],
        ["Quisiera información sobre fisioterapia infantil para mi hijo",
         "Mi niña necesita valoración, ¿atienden por las tardes después del colegio?"],
        ["Hola, tengo un hijo de 6 años y quiero información sobre fisioterapia pediátrica, "
         "horarios después del colegio y precios",
         "Mi bebé necesita una valoración de desarrollo motor, ¿cuándo podríamos ir y qué "
         "tenemos que llevar a la primera visita?"]),
    "suelo_pelvico": (
        ["Información suelo pélvico", "Cita de suelo pélvico"],
        ["Quiero información sobre fisioterapia de suelo pélvico tras el parto",
         "Busco matrona o fisio de suelo pélvico, ¿tienen disponibilidad esta semana?"],
        ["Hola, estoy embarazada y quiero preparar el suelo pélvico, ¿hacen clases individuales "
         "y cuánto cuesta cada sesión?",
         "Hace unos meses fui madre y quiero una valoración de suelo pélvico, "
         "¿qué horarios tienen disponibles por las mañanas?"]),
    "respiratoria": (
        ["Fisioterapia respiratoria, precios", "Información respiratoria"],
        ["Me interesa fisioterapia respiratoria, ¿trabajan con mutuas?",
         "Busco ejercicios para mejorar la falta de aire al subir escaleras"],
        ["Quiero información sobre el programa de fisioterapia respiratoria, cuántas sesiones "
         "recomiendan y si hay primera valoración",
         "Mi marido tiene falta de aire con el esfuerzo y queremos empezar un programa "
         "respiratorio, ¿cómo se pide cita?"]),
    "general": (
        ["Quiero información", "Precios y horarios, gracias", "Buenas, ¿me llamáis?"],
        ["Quisiera saber qué servicios ofrecen y cómo pedir cita",
         "Información general sobre vuestras tarifas y si aceptan mutuas"],
        ["Hola, quisiera conocer los servicios de la clínica, las tarifas por sesión y los "
         "horarios de atención, gracias",
         "Buenas tardes, ¿podrían enviarme información sobre cómo funciona la primera visita "
         "y qué opciones de pago tienen?"]),
}

# Urgentes: motivos con frases de urgencia ("me operaron", "dolor fuerte"...).
URGENTES = [
    "Me operaron de la rodilla la semana pasada y necesito empezar rehabilitación cuanto antes",
    "Tengo el alta del hospital y necesito fisioterapia neurológica esta semana",
    "Mi hijo tiene dolor fuerte al caminar desde ayer, necesitamos cita hoy",
    "Post-operatorio de hombro, necesito cita urgente",
    "No puedo caminar bien desde ayer, ¿podéis darme cita mañana?",
    "Dolor fuerte al respirar tras el alta del hospital, necesito valoración respiratoria",
    "Me operaron del tobillo y quiero empezar fisioterapia lo antes posible",
    "Tras el parto tengo dolor fuerte en la zona pélvica, ¿podéis verme hoy?",
    "Mi madre tiene el alta del hospital y necesita rehabilitación neurológica cuanto antes",
    "Postoperatorio reciente, necesito cita de fisioterapia deportiva urgente",
]

CANALES = ["web", "google_ads", "instagram", "derivacion_medico", "mutua"]
PESOS_CANAL = [40, 20, 15, 15, 10]


def _ascii(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto)
                   if unicodedata.category(c) != "Mn").lower()


def _telefono(rng: random.Random, formato: int | None = None) -> str:
    """+34 600 0xx xxx — rango ficticio, con formatos de escritura variados."""
    xx = rng.randint(0, 99)
    xxx = rng.randint(0, 999)
    n = f"6000{xx:02d}{xxx:03d}"                       # 9 dígitos: 600 0xx xxx
    f = rng.randint(0, 4) if formato is None else formato
    if f == 0:
        return f"+34 {n[:3]} {n[3:6]} {n[6:]}"
    if f == 1:
        return f"+34{n}"
    if f == 2:
        return f"{n[:3]} {n[3:6]} {n[6:]}"
    if f == 3:
        return f"{n[:3]}-{n[3:6]}-{n[6:]}"
    return f"0034{n}"


def _ensuciar_nombre(rng: random.Random, nombre: str) -> str:
    """Variaciones de escritura que el flujo debe normalizar."""
    r = rng.random()
    if r < 0.15:
        return nombre.lower()
    if r < 0.25:
        return nombre.upper()
    if r < 0.30:
        return "  " + nombre.replace(" ", "   ") + " "
    return nombre


def _fecha(rng: random.Random) -> datetime:
    base = datetime(2026, 11, 2, 8, 0, 0)
    return base + timedelta(days=rng.randint(0, 18), hours=rng.randint(0, 12),
                            minutes=rng.choice([0, 15, 30, 45]))


def _mensaje(rng: random.Random, area: str) -> str:
    corto, medio, largo = MENSAJES[area]
    return rng.choice(rng.choices([corto, medio, largo], weights=[30, 35, 35])[0])


def generar() -> list[dict]:
    rng = random.Random(SEMILLA)
    filas: list[dict] = []

    def base(i: int, urgente: bool) -> dict:
        nombre = rng.choice(NOMBRES)
        apellido = rng.choice(APELLIDOS)
        canal = rng.choices(CANALES, weights=PESOS_CANAL)[0]
        area = rng.choice(list(MENSAJES))
        mutua = rng.choice(MUTUAS) if (canal == "mutua" or rng.random() < 0.15) else ""
        email = f"{_ascii(nombre)}.{_ascii(apellido)}{i}@example.com"
        if rng.random() < 0.10:
            email = email.upper()
        return {
            "nombre": _ensuciar_nombre(rng, f"{nombre} {apellido}"),
            "email": email,
            "telefono": _telefono(rng),
            "mensaje": rng.choice(URGENTES) if urgente else _mensaje(rng, area),
            "canal": canal,
            "fecha": _fecha(rng).isoformat(timespec="seconds"),
            "mutua": mutua,
            "consentimiento": "si",
        }

    # 64 consultas completas (14 urgentes) + 6 incompletas + 2 sin consentimiento
    for i in range(64):
        filas.append(base(i, urgente=i < 14))
    for i in range(64, 70):
        f = base(i, urgente=False)
        if i in (64, 65):
            f["telefono"] = ""            # válida: queda el email
        elif i in (66, 67):
            f["email"] = ""               # válida: queda el teléfono
        elif i == 68:
            f["nombre"] = ""              # inválida: sin nombre
        else:
            f["email"] = f["telefono"] = ""   # inválida: sin ningún contacto
        filas.append(f)
    for i in range(70, 72):
        f = base(i, urgente=False)
        f["consentimiento"] = "no"        # inválida: sin consentimiento RGPD
        filas.append(f)

    filas.sort(key=lambda f: f["fecha"])  # orden de llegada

    # 8 duplicados insertados DESPUÉS de su original (el flujo procesa en orden)
    candidatas = [f for f in filas
                  if f["email"] and f["telefono"] and f["nombre"]
                  and f["consentimiento"] == "si"]
    for k, orig in enumerate(rng.sample(candidatas, 8)):
        idx = next(i for i, f in enumerate(filas) if f is orig)   # los inserts desplazan índices
        dup = dict(orig)
        t = datetime.fromisoformat(orig["fecha"]) + timedelta(hours=rng.randint(1, 20))
        dup["fecha"] = t.isoformat(timespec="seconds")
        if k % 2 == 0:       # mismo email (mayúsculas/espacios), otro teléfono
            dup["email"] = "  " + orig["email"].upper() + " "
            dup["telefono"] = _telefono(rng)
        else:                # mismo teléfono (otro formato o igual), otro email
            dup["telefono"] = (_telefono_igual(orig["telefono"]) if k % 4 == 1
                               else orig["telefono"])
            dup["email"] = f"otro.{k}@example.com"
        pos = min(len(filas), idx + 1 + rng.randint(1, 6))
        filas.insert(pos, dup)

    return filas


def _telefono_igual(tel: str) -> str:
    """Mismo número que `tel`, escrito como '600 0xx xxx'."""
    d = "".join(c for c in tel if c.isdigit())[-9:]
    return f"{d[:3]} {d[3:6]} {d[6:]}"


def main() -> None:
    filas = generar()
    SALIDA.parent.mkdir(parents=True, exist_ok=True)
    # newline="" + lineterminator "\n": mismo archivo en Windows y Linux.
    with SALIDA.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=CAMPOS, lineterminator="\n")
        w.writeheader()
        w.writerows(filas)
    print(f"✓ {SALIDA.relative_to(ROOT)} — {len(filas)} consultas ficticias")


if __name__ == "__main__":
    main()
