// Nodo Code de n8n — "Carpeta del paciente nuevo (idempotente)"
// Espejo en JavaScript de crear_carpeta_si_falta() en src/emparejar_carpetas.py.
// La paridad está cubierta por tests/test_paridad_carpetas.py.
// Se inyecta en el workflow con: python scripts/build_workflow_carpetas.py
//
// Decide si hay que crear la carpeta de Drive de un paciente recién dado de alta
// en el CRM. Idempotente: si el paciente ya tiene folder_id en el CRM, o ya
// existe una carpeta con su código PAC-xxxxx, NO crea otra.
// PRIVACIDAD (datos de salud): el CRM solo guarda el ID de la carpeta; el
// contenido clínico vive en Drive.
//
const RE_CODIGO = /pac[-_ ]?([0-9]{5})/;

function extraerCodigo(texto) {
  const m = RE_CODIGO.exec(String(texto || '').toLowerCase());
  return m ? 'PAC-' + m[1] : '';
}

// Índice código → folder_id; si un código aparece dos veces, gana la primera.
function indexarDrive(lista) {
  const indice = {};
  for (const c of lista) {
    const cod = extraerCodigo(c.nombre);
    if (cod && !(cod in indice)) indice[cod] = c.folder_id || '';
  }
  return indice;
}

const limpiar = (s) => String(s || '').split(/\s+/).filter(Boolean).join(' ');

// El bloque FUENTE_DATOS cambia entre demo y producción:
//   demo → el "Drive" es una lista guardada en workflowStaticData (sin credenciales);
//   prod → el build lo sustituye por la salida del nodo Google Drive (buscar).

// <FUENTE_DATOS>
const store = $getWorkflowStaticData('global');
if (!Array.isArray(store.carpetas)) store.carpetas = [];
const driveIndex = indexarDrive(store.carpetas);
const pacientes = $input.all().map((i) => i.json.body || i.json);
// </FUENTE_DATOS>

function crearCarpetaSiFalta(paciente, driveIdx) {
  const codigo = extraerCodigo(paciente.codigo_paciente);
  const base = { codigo_paciente: codigo, id_crm: paciente.id_crm || '',
    nombre_carpeta: '', folder_id: '' };
  if (!codigo) return { ...base, accion: 'error', motivo: 'sin_codigo_paciente' };
  const folderCrm = String(paciente.folder_id || '').trim();
  if (folderCrm) {
    return { ...base, accion: 'existente', motivo: 'folder_id_en_crm', folder_id: folderCrm };
  }
  if (Object.prototype.hasOwnProperty.call(driveIdx, codigo)) {
    return { ...base, accion: 'existente', motivo: 'codigo_en_drive',
      folder_id: driveIdx[codigo] };
  }
  const nombre = limpiar(paciente.nombre);
  const apellidos = limpiar(paciente.apellidos);
  const etiqueta = apellidos && nombre ? `${apellidos}, ${nombre}` : (apellidos || nombre);
  return { ...base, accion: 'crear', motivo: 'sin_carpeta',
    nombre_carpeta: `${codigo} - ${etiqueta}` };
}

const salida = [];
for (const paciente of pacientes) {
  const r = crearCarpetaSiFalta(paciente, driveIndex);
  // <REGISTRO_DEMO>
  // Demo: "crea" la carpeta anotándola en workflowStaticData, así una segunda
  // llamada con el mismo paciente responde "existente" (idempotencia visible).
  if (r.accion === 'crear') {
    r.folder_id = 'drv_demo_' + r.codigo_paciente.slice(4);
    store.carpetas.push({ folder_id: r.folder_id, nombre: r.nombre_carpeta });
    driveIndex[r.codigo_paciente] = r.folder_id;
  }
  // </REGISTRO_DEMO>
  salida.push({ json: r });
}
return salida;
