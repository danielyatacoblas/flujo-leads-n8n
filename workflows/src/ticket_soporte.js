// Nodo Code de n8n — "Crear ticket" (soporte tipo Zoho Desk, Clínica Ejemplo ficticia)
// Espejo en JavaScript de crear_ticket() en src/captacion_clinica.py.
// La paridad está cubierta por tests/test_paridad_captacion.py.
// Se inyecta en el workflow con: python scripts/build_workflow_captacion.py
//
// El CRM de pacientes demo vive en workflowStaticData (sembrado con 5
// pacientes sintéticos) para que el flujo funcione SIN credenciales; en
// producción lo reemplaza el nodo Zoho CRM (búsqueda de contactos).
// Solo nombre y contacto: nada de datos clínicos.

const PACIENTES_DEMO = [
  { id: 'PAC-00001', nombre: 'Paciente Demo Uno', email: 'paciente1@example.com' },
  { id: 'PAC-00002', nombre: 'Paciente Demo Dos', email: 'paciente2@example.com' },
  { id: 'PAC-00003', nombre: 'Paciente Demo Tres', email: 'paciente3@example.com' },
  { id: 'PAC-00004', nombre: 'Paciente Demo Cuatro', email: 'paciente4@example.com' },
  { id: 'PAC-00005', nombre: 'Paciente Demo Cinco', email: 'paciente5@example.com' },
];

// Orden = prioridad en caso de empate.
const TIPOS_TICKET = ['queja', 'informe_mutua', 'factura', 'reprogramar_cita'];
const KEYWORDS_TICKET = {
  queja: ['queja', 'reclamacion', 'reclamar', 'maltrato', 'mal trato',
    'insatisfech', 'disconform', 'espera excesiva'],
  informe_mutua: ['informe', 'mutua', 'aseguradora', 'autorizacion',
    'poliza', 'volante'],
  factura: ['factura', 'cobro', 'recibo', 'importe', 'pago', 'cargo'],
  reprogramar_cita: ['reprogramar', 'cambiar la cita', 'cambiar mi cita',
    'cambiar cita', 'cambio de cita', 'anular',
    'cancelar la cita', 'aplazar', 'mover la cita'],
};
// 'manana' suelto no vale: "por la mañana" es una franja horaria, no urgencia.
const PRIORIDAD_ALTA_KW = ['hoy', 'para manana', 'cita manana', 'cita de manana',
  'urgente', 'mutua rechaza'];
const PRIORIDAD_MEDIA_KW = ['error', 'incorrect', 'duplicad', 'pendiente'];
const DEPARTAMENTO_TICKET = {
  queja: 'Dirección',
  informe_mutua: 'Mutuas y seguros',
  factura: 'Administración',
  reprogramar_cita: 'Recepción',
  consulta_general: 'Atención al paciente',
};
const PRIORIDAD_DESK = { alta: 'High', media: 'Medium', baja: 'Low' };
const MAX_DESCRIPCION = 500;

// Quita tildes/diéresis (rango de marcas diacríticas combinantes en escapes Unicode).
const sinTildes = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '');

// Equivalente al str.title() de Python (ver procesar_lead.js).
const titleCase = (s) =>
  s.normalize('NFC').toLowerCase()
    .replace(/(^|[^\p{L}\p{M}])(\p{L})/gu, (_, prev, letra) =>
      prev + letra.toUpperCase());

const emailOk = (e) => /^[^@\s]+@[^@\s]+\.[^@\s]{2,}$/.test(e || '');

function clasificarTicket(texto) {
  let mejor = 'consulta_general';
  let mejorN = 0;
  for (const tipo of TIPOS_TICKET) {
    const n = KEYWORDS_TICKET[tipo].filter((k) => texto.includes(k)).length;
    if (n > mejorN) { mejor = tipo; mejorN = n; }
  }
  return mejor;
}

function prioridadTicket(texto, tipo) {
  if (PRIORIDAD_ALTA_KW.some((k) => texto.includes(k))) return 'alta';
  if (tipo === 'queja' || tipo === 'informe_mutua' ||
      PRIORIDAD_MEDIA_KW.some((k) => texto.includes(k))) return 'media';
  return 'baja';
}

// ── Ejecución ──
const store = $getWorkflowStaticData('global');
if (!Array.isArray(store.pacientes)) store.pacientes = PACIENTES_DEMO.slice();
if (typeof store.tickets !== 'number') store.tickets = 0;

const salida = [];

for (const item of $input.all()) {
  const crudo = item.json.body || item.json;   // el webhook entrega el payload en .body
  const g = (k) => (crudo[k] === null || crudo[k] === undefined ? '' : crudo[k]);

  const email = String(g('email')).trim().toLowerCase();
  const nombre = titleCase(String(g('nombre')).trim().replace(/\s+/g, ' '));
  let asunto = String(g('asunto')).replace(/\s+/g, ' ').trim();
  const descripcion = String(g('mensaje')).replace(/\s+/g, ' ').trim().slice(0, MAX_DESCRIPCION);

  if (!emailOk(email)) {
    salida.push({ json: { resultado: 'invalido', motivo: 'sin email válido', vinculado: false } });
    continue;
  }
  if (!asunto && !descripcion) {
    salida.push({ json: { resultado: 'invalido', motivo: 'sin asunto ni mensaje', vinculado: false } });
    continue;
  }
  if (!asunto) asunto = descripcion.slice(0, 60);

  const texto = sinTildes((asunto + ' ' + descripcion).toLowerCase());
  const tipo = clasificarTicket(texto);
  const prioridad = prioridadTicket(texto, tipo);
  const paciente = store.pacientes.find((p) => p.email === email) || null;

  store.tickets += 1;

  const desk = {
    subject: asunto,
    description: descripcion,
    departmentId: 'REEMPLAZAR_ID_DEPTO_' + tipo.toUpperCase(),   // en Desk cada departamento tiene su ID
    contact: { lastName: nombre || email.split('@')[0], email },
    priority: PRIORIDAD_DESK[prioridad],
    channel: 'Web',
    status: 'Open',
  };
  if (paciente) desk.cf = { cf_crm_paciente_id: paciente.id };

  salida.push({
    json: {
      resultado: 'ticket',
      vinculado: paciente !== null,
      paciente: paciente ? { id: paciente.id, nombre: paciente.nombre } : null,
      tipo,
      prioridad,
      departamento: DEPARTAMENTO_TICKET[tipo],
      ticket: {
        id: 'TCK-' + String(store.tickets).padStart(4, '0'),
        asunto,
        descripcion,
        estado: 'Abierto',
        etiqueta: paciente ? 'vinculado' : 'sin vincular',
      },
      zoho_desk: desk,
    },
  });
}

return salida;
