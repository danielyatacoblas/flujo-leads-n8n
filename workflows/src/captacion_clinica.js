// Nodo Code de n8n — "Procesar y puntuar" (Clínica Ejemplo de Rehabilitación, ficticia)
// Espejo en JavaScript de src/captacion_clinica.py (misma lógica, misma salida).
// La paridad entre ambos está cubierta por tests/test_paridad_captacion.py.
// Se inyecta en el workflow con: python scripts/build_workflow_captacion.py
//
// El CRM demo vive en workflowStaticData para que el flujo funcione SIN
// credenciales de Zoho (en producción lo reemplaza el nodo Zoho CRM).
//
// Privacidad: datos 100 % sintéticos. El CRM guarda solo el motivo de consulta
// (texto libre, máx. 200 caracteres) y el área: nada de datos clínicos.

// <compartido>
// Bloque reutilizado por el nodo "Seguimiento 48 h" (lo extrae el build).
const HORAS_SEGUIMIENTO = 48;

const COORDINACION = {
  pediatrica: { nombre: 'Coordinación Pediátrica (ficticia)', email: 'coord.pediatrica@example.com' },
  neurologica: { nombre: 'Coordinación Neurológica (ficticia)', email: 'coord.neurologica@example.com' },
  suelo_pelvico: { nombre: 'Coordinación Suelo pélvico (ficticia)', email: 'coord.suelopelvico@example.com' },
  respiratoria: { nombre: 'Coordinación Respiratoria (ficticia)', email: 'coord.respiratoria@example.com' },
  traumatologia_deportiva: { nombre: 'Coordinación Traumatología deportiva (ficticia)', email: 'coord.traumatologia@example.com' },
  general: { nombre: 'Recepción (ficticia)', email: 'recepcion@example.com' },
};

// Horas desde el último contacto (o desde el alta). null si no hay fecha.
function horasSinContacto(fila, ahoraMs) {
  const base = fila.ultimo_contacto || fila.fecha;
  const t = Date.parse(base);
  if (isNaN(t)) return null;
  return (ahoraMs - t) / 3600000;
}

// True si el lead sigue 'nuevo', no se le avisó ya y pasaron >= 48 h sin
// contacto. seguimiento_enviado evita repetir el aviso cada hora.
function necesitaSeguimiento(fila, ahoraMs) {
  if (fila.estado !== 'nuevo' || fila.seguimiento_enviado) return false;
  const h = horasSinContacto(fila, ahoraMs);
  return h !== null && h >= HORAS_SEGUIMIENTO;
}
// </compartido>

const AREAS = ['pediatrica', 'neurologica', 'suelo_pelvico', 'respiratoria',
  'traumatologia_deportiva'];   // orden = prioridad en caso de empate ('general' es el resto)

const ETIQUETA_AREA = {
  pediatrica: 'Pediátrica',
  neurologica: 'Neurológica',
  suelo_pelvico: 'Suelo pélvico',
  respiratoria: 'Respiratoria',
  traumatologia_deportiva: 'Traumatología deportiva',
  general: 'Atención general',
};

// Zonas del cuerpo y tipos de servicio, no diagnósticos.
const KEYWORDS_AREA = {
  pediatrica: ['hijo', 'hija', 'nino', 'nina', 'pediatr', 'infantil',
    'mi bebe', 'recien nacido', 'gateo', 'colegio'],
  neurologica: ['neurolog', 'ictus', 'cerebral', 'parkinson', 'esclerosis',
    'paralisis', 'hemiplej', 'equilibrio', 'temblor', 'lesion medular'],
  suelo_pelvico: ['pelvic', 'incontinencia', 'posparto', 'postparto',
    'embaraz', 'prolapso', 'vejiga', 'matrona', 'tras el parto',
    'despues del parto', 'dar a luz'],
  respiratoria: ['respirar', 'respirat', 'pulmon', 'falta de aire',
    'ahogo', 'asma', 'bronqu', 'oxigeno', 'secreciones'],
  traumatologia_deportiva: ['rodilla', 'hombro', 'tobillo', 'ligamento',
    'menisco', 'tendon', 'esguince', 'fractura',
    'protesis', 'deport', 'futbol', 'running',
    'lumbar', 'cervical', 'contractura', 'muscul',
    'lesion'],
};

const URGENCIA_KW = ['me operaron', 'post-operatorio', 'postoperatorio',
  'post operatorio', 'no puedo caminar', 'dolor fuerte',
  'alta del hospital', 'alta hospitalaria', 'urgente', 'urgencia',
  'cuanto antes', 'lo antes posible', 'hoy', 'para manana',
  'cita manana', 'cita de manana'];

const PUNTOS_CANAL = { derivacion_medico: 15, mutua: 12, google_ads: 8, instagram: 6, web: 5 };
const PUNTOS_CANAL_OTRO = 3;
const PUNTOS_AREA = {
  neurologica: 15, traumatologia_deportiva: 12, pediatrica: 12,
  suelo_pelvico: 10, respiratoria: 10, general: 0,
};
const UMBRAL_CALIENTE = 70;
const UMBRAL_TIBIO = 40;
const MAX_MOTIVO = 200;
const MAX_MOTIVO_CORTO = 140;   // longitud del campo Motivo_Corto en Zoho
const CANALES_CRM = ['derivacion_medico', 'mutua', 'google_ads', 'instagram', 'web'];

const LEAD_SOURCE = {
  web: 'Web', google_ads: 'Advertisement', derivacion_medico: 'External Referral',
  mutua: 'Partner', instagram: 'Social Media',
};

// Quita tildes/diéresis (rango de marcas diacríticas combinantes en escapes
// Unicode, para no dejar caracteres invisibles en el código fuente).
const sinTildes = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '');

// Clave propia del objeto (evita 'constructor', 'toString'... heredadas).
const propio = (obj, k) => Object.prototype.hasOwnProperty.call(obj, k);

// Equivalente al str.title() de Python (ver procesar_lead.js): mayúscula tras
// todo carácter no alfabético; NFC primero por el "í" de macOS.
const titleCase = (s) =>
  s.normalize('NFC').toLowerCase()
    .replace(/(^|[^\p{L}\p{M}])(\p{L})/gu, (_, prev, letra) =>
      prev + letra.toUpperCase());

// ── Normalizar ──
// Teléfono español a E.164 (+34#########).
function normalizarTelefono(crudo) {
  let t = String(crudo || '').replace(/[^0-9+]/g, '');
  if (t.startsWith('00')) t = '+' + t.slice(2);
  if (t.startsWith('+34')) {
    // ya está en formato E.164
  } else if (t.startsWith('34') && t.length === 11) {
    t = '+' + t;
  } else if (t.length === 9) {
    t = '+34' + t;
  }
  return t;
}

const emailOk = (e) => /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(e || '');
const telOk = (t) => /^\+34[6-9][0-9]{8}$/.test(t || '');
const consentimiento = (v) =>
  ['true', 'si', '1', 'on', 'yes'].includes(
    sinTildes(String(v === null || v === undefined ? '' : v).trim().toLowerCase()));

function normalizarConsulta(crudo) {
  const g = (k) => (crudo[k] === null || crudo[k] === undefined ? '' : crudo[k]);
  const mensaje = String(g('mensaje')).replace(/\s+/g, ' ').trim();
  return {
    nombre: titleCase(String(g('nombre')).trim().replace(/\s+/g, ' ')),
    email: String(g('email')).trim().toLowerCase(),
    telefono: normalizarTelefono(g('telefono')),
    mensaje: mensaje.slice(0, MAX_MOTIVO),
    canal: String(g('canal') || 'web').trim().toLowerCase() || 'web',
    fecha: String(g('fecha') || '') || new Date().toISOString().slice(0, 19),
    mutua: String(g('mutua')).replace(/\s+/g, ' ').trim(),
    area_solicitada: sinTildes(String(g('area')).trim().toLowerCase()),
    consentimiento: consentimiento(g('consentimiento')),
  };
}

// ── Validar ──
function validarConsulta(lead) {
  if (!lead.nombre) return { ok: false, motivo: 'sin nombre' };
  if (!emailOk(lead.email) && !telOk(lead.telefono)) {
    return { ok: false, motivo: 'sin email ni teléfono válidos' };
  }
  if (!lead.consentimiento) return { ok: false, motivo: 'sin consentimiento RGPD' };
  return { ok: true, motivo: 'ok' };
}

// ── Deduplicar (email o teléfono) ──
function esDuplicado(lead, crm) {
  return crm.some((f) =>
    (lead.email && lead.email === f.email) ||
    (lead.telefono && lead.telefono === f.telefono));
}

// ── Clasificar área ──
const textoDe = (lead) => sinTildes(String(lead.mensaje || '').toLowerCase());

function clasificarArea(lead) {
  const texto = textoDe(lead);
  let mejor = 'general';
  let mejorN = 0;
  for (const area of AREAS) {
    const n = KEYWORDS_AREA[area].filter((k) => texto.includes(k)).length;
    if (n > mejorN) { mejor = area; mejorN = n; }
  }
  if (mejor === 'general' && AREAS.includes(lead.area_solicitada || '')) {
    return lead.area_solicitada;
  }
  return mejor;
}

// ── Lead scoring ──
function temperatura(score) {
  if (score >= UMBRAL_CALIENTE) return 'caliente';
  if (score >= UMBRAL_TIBIO) return 'tibio';
  return 'frio';
}

// urgencia 30 · canal 15 · mutua 10 · datos completos 20 · área 15 · detalle 10
function puntuarLead(lead, area) {
  const desglose = [];
  const regla = (nombre, puntos, motivo) => desglose.push({ regla: nombre, puntos, motivo });

  const texto = textoDe(lead);
  const kw = URGENCIA_KW.find((k) => texto.includes(k)) || null;
  regla('urgencia', kw ? 30 : 0,
    kw ? 'frase de urgencia: ' + kw : 'sin señales de urgencia');

  const canal = lead.canal || '';
  regla('canal', propio(PUNTOS_CANAL, canal) ? PUNTOS_CANAL[canal] : PUNTOS_CANAL_OTRO,
    'canal ' + canal);

  const tieneMutua = Boolean(lead.mutua);
  regla('mutua', tieneMutua ? 10 : 0,
    tieneMutua ? 'con mutua o aseguradora' : 'sin mutua ni aseguradora');

  const eOk = emailOk(lead.email);
  const tOk = telOk(lead.telefono);
  if (lead.nombre && eOk && tOk) {
    regla('datos_completos', 20, 'nombre, email y teléfono válidos');
  } else if (lead.nombre && (eOk || tOk)) {
    regla('datos_completos', 10, 'solo un medio de contacto válido');
  } else {
    regla('datos_completos', 0, 'datos insuficientes');
  }

  regla('area', PUNTOS_AREA[area], 'área ' + area);

  const n = (lead.mensaje || '').length;
  if (n >= 80) regla('detalle', 10, 'motivo detallado (80 o más caracteres)');
  else if (n >= 40) regla('detalle', 5, 'motivo breve (40 a 79 caracteres)');
  else regla('detalle', 0, 'motivo muy corto (menos de 40 caracteres)');

  const total = desglose.reduce((a, r) => a + r.puntos, 0);
  return { score: Math.min(100, total), desglose };
}

// ── Acciones ──
function dividirNombre(nombre) {
  const partes = nombre.split(' ');
  if (partes.length > 1) return [partes[0], partes.slice(1).join(' ')];
  return ['', partes[0]];
}

// Payload del módulo Leads de Zoho CRM. Los campos personalizados (Lead_Score,
// Area_Terapia, Temperatura, Canal, Motivo_Corto, Mutua, Consentimiento_Salud)
// están definidos en zoho/modulos.md.
function zohoLead(lead, area, score, temp) {
  const [nombre, apellidos] = dividirNombre(lead.nombre);
  return {
    First_Name: nombre,
    Last_Name: apellidos,
    Email: lead.email,
    Phone: lead.telefono,
    Company: lead.mutua || 'Particular',
    Lead_Source: (propio(LEAD_SOURCE, lead.canal) ? LEAD_SOURCE[lead.canal] : 'Web'),
    Description: lead.mensaje,
    Lead_Status: 'Not Contacted',
    Lead_Score: score,
    Area_Terapia: area,
    Temperatura: temp,
    Canal: CANALES_CRM.includes(lead.canal) ? lead.canal : 'otro',
    Motivo_Corto: lead.mensaje.slice(0, MAX_MOTIVO_CORTO),
    Mutua: lead.mutua,
    Consentimiento_Salud: lead.consentimiento,
  };
}

function respuesta(nombre, temp, area) {
  const primero = nombre.split(' ')[0];
  if (temp === 'caliente') {
    return 'Gracias, ' + primero + '. Coordinación de ' + ETIQUETA_AREA[area] +
      ' le llamará hoy para proponerle una primera valoración.';
  }
  if (temp === 'tibio') {
    return 'Gracias, ' + primero + '. Le escribiremos en las próximas ' +
      '24 horas laborables con información y horarios.';
  }
  return 'Gracias, ' + primero + '. Hemos recibido su consulta y le ' +
    'responderemos en un máximo de 72 horas.';
}

// ── Ejecución ──
const store = $getWorkflowStaticData('global');
if (!Array.isArray(store.crm)) store.crm = [];

const salida = [];

for (const item of $input.all()) {
  const crudo = item.json.body || item.json;   // el webhook entrega el payload en .body
  const lead = normalizarConsulta(crudo);

  const v = validarConsulta(lead);
  if (!v.ok) {
    salida.push({ json: { resultado: 'invalido', motivo: v.motivo, lead } });
    continue;
  }

  if (esDuplicado(lead, store.crm)) {
    salida.push({ json: { resultado: 'duplicado', lead } });
    continue;
  }

  const area = clasificarArea(lead);
  const p = puntuarLead(lead, area);
  const score = p.score;
  const temp = temperatura(score);
  const contacto = lead.email || lead.telefono;

  let accion, mensajeCoord, cita, secuencia;
  if (temp === 'caliente') {
    accion = 'aviso_coordinacion';
    mensajeCoord = 'Lead caliente ' + score + '/100 [' + ETIQUETA_AREA[area] + '] ' +
      lead.nombre + ' (' + lead.canal + ') — ' + contacto +
      '. Proponer primera valoración en 24 h. ' +
      'Motivo: "' + lead.mensaje.slice(0, 140) + '"';
    cita = { tipo: 'primera valoración', plazo_horas: 24 };
    secuencia = null;
  } else {
    accion = 'nurturing';
    mensajeCoord = null;
    cita = null;
    secuencia = temp === 'tibio'
      ? { id: 'nurturing_tibio', descripcion: '3 correos en 7 días: qué esperar de la primera valoración' }
      : { id: 'nurturing_frio', descripcion: 'boletín mensual de hábitos saludables' };
  }

  const fila = {
    nombre: lead.nombre, email: lead.email, telefono: lead.telefono,
    motivo: lead.mensaje, canal: lead.canal, fecha: lead.fecha, mutua: lead.mutua,
    area, score, temperatura: temp,
    estado: 'nuevo', ultimo_contacto: '', seguimiento_enviado: false,
  };
  store.crm.push(fila);

  salida.push({
    json: {
      resultado: 'nuevo',
      area,
      score,
      desglose: p.desglose,
      temperatura: temp,
      accion,
      coordinacion: COORDINACION[area],
      mensaje_coordinacion: mensajeCoord,
      cita_propuesta: cita,
      secuencia,
      respuesta: respuesta(lead.nombre, temp, area),
      lead,
      crm_fila: fila,
      zoho_lead: zohoLead(lead, area, score, temp),
      crm_total: store.crm.length,
    },
  });
}

return salida;
