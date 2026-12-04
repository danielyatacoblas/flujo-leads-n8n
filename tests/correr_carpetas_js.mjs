// Ejecuta los nodos Code de n8n del emparejado de carpetas fuera de n8n,
// simulando sus globals ($input, $getWorkflowStaticData).
//
// Uso:
//   node tests/correr_carpetas_js.mjs emparejar <pacientes.csv> <carpetas.csv>
//   node tests/correr_carpetas_js.mjs nuevo     <pacientes.csv> <carpetas.csv>
// Salida: JSON por stdout (para comparar con Python en test_paridad_carpetas.py).

import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, '..');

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

const [modo, rutaPacientes, rutaCarpetas] = process.argv.slice(2);
const pacientes = parseCSV(readFileSync(rutaPacientes, 'utf8'));
const carpetas = parseCSV(readFileSync(rutaCarpetas, 'utf8'));

const staticData = {};
const $getWorkflowStaticData = () => staticData;
let jsCode, $input;

if (modo === 'emparejar') {
  jsCode = readFileSync(join(ROOT, 'workflows', 'src', 'emparejar_carpetas.js'), 'utf8');
  $input = { first: () => ({ json: { pacientes, carpetas } }) };
} else if (modo === 'nuevo') {
  jsCode = readFileSync(join(ROOT, 'workflows', 'src', 'carpeta_paciente_nuevo.js'), 'utf8');
  // El "Drive" demo vive en workflowStaticData: se siembra con las carpetas existentes.
  staticData.carpetas = carpetas.map((c) => ({ folder_id: c.folder_id, nombre: c.nombre }));
  $input = { all: () => pacientes.map((json) => ({ json })) };
} else {
  console.error('modo desconocido: usa "emparejar" o "nuevo"');
  process.exit(2);
}

// El código del nodo termina en `return`, así que se envuelve en una función.
const ejecutarNodo = new Function('$input', '$getWorkflowStaticData', jsCode);
const salida = ejecutarNodo($input, $getWorkflowStaticData);
process.stdout.write(JSON.stringify(salida.map((s) => s.json)));
