// Ejecuta los nodos Code de n8n de captación fuera de n8n, simulando sus globals.
//
// Uso:
//   node tests/correr_captacion_js.mjs captacion   <ruta_csv>
//   node tests/correr_captacion_js.mjs seguimiento <ruta_json_filas> <ahora_iso>
//   node tests/correr_captacion_js.mjs ticket      <ruta_json_tickets>
//
// Salida: JSON por stdout para comparar con la implementación Python.

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, '..');
const leerSrc = (nombre) => readFileSync(join(ROOT, 'workflows', 'src', nombre), 'utf8');

// --- CSV mínimo (sin dependencias) ---
function parseCSV(texto) {
  const filas = [];
  let campo = '', fila = [], enComillas = false;
  for (let i = 0; i < texto.length; i++) {
    const c = texto[i];
    if (enComillas) {
      if (c === '"' && texto[i + 1] === '"') { campo += '"'; i++; }
      else if (c === '"') enComillas = false;
      else campo += c;
    } else if (c === '"') enComillas = true;
    else if (c === ',') { fila.push(campo); campo = ''; }
    else if (c === '\n') { fila.push(campo); filas.push(fila); fila = []; campo = ''; }
    else if (c !== '\r') campo += c;
  }
  if (campo || fila.length) { fila.push(campo); filas.push(fila); }
  const [cab, ...resto] = filas.filter((f) => f.length > 1);
  return resto.map((f) => Object.fromEntries(cab.map((k, i) => [k, f[i] ?? ''])));
}

// --- Simulación de los globals de n8n ---
const staticData = {};
const $getWorkflowStaticData = () => staticData;

// El código del nodo termina en `return`, así que se envuelve en una función.
function ejecutarNodo(jsCode, registros) {
  const $input = { all: () => registros.map((json) => ({ json })) };
  return new Function('$input', '$getWorkflowStaticData', jsCode)($input, $getWorkflowStaticData);
}

const [modo, ruta, extra] = process.argv.slice(2);
let resultado;

if (modo === 'captacion') {
  const salida = ejecutarNodo(leerSrc('captacion_clinica.js'), parseCSV(readFileSync(ruta, 'utf8')));
  // Solo los campos comparables con la implementación Python.
  resultado = salida.map((s) => {
    const j = s.json;
    const base = j.crm_fila ?? j.lead;
    return {
      resultado: j.resultado,
      motivo: j.motivo ?? null,
      area: j.area ?? null,
      score: j.score ?? null,
      temperatura: j.temperatura ?? null,
      accion: j.accion ?? null,
      desglose: j.desglose ?? null,
      email: base.email,
      telefono: base.telefono,
      nombre: base.nombre,
      zoho_lead: j.zoho_lead ?? null,
      mensaje_coordinacion: j.mensaje_coordinacion ?? null,
      respuesta: j.respuesta ?? null,
    };
  });
} else if (modo === 'seguimiento') {
  // Mismo bloque <compartido> que el build inyecta en el nodo "Seguimiento 48 h".
  const m = leerSrc('captacion_clinica.js').match(/\/\/ <compartido>([\s\S]*?)\/\/ <\/compartido>/);
  if (!m) throw new Error('no se encontró el bloque <compartido> en captacion_clinica.js');
  const necesita = new Function(m[1] + '\nreturn necesitaSeguimiento;')();
  const ahoraMs = Date.parse(extra);
  resultado = JSON.parse(readFileSync(ruta, 'utf8')).map((f) => necesita(f, ahoraMs));
} else if (modo === 'ticket') {
  const salida = ejecutarNodo(leerSrc('ticket_soporte.js'), JSON.parse(readFileSync(ruta, 'utf8')));
  resultado = salida.map((s) => s.json);
} else {
  throw new Error('modo desconocido: ' + modo);
}

process.stdout.write(JSON.stringify(resultado));
