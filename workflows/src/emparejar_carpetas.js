// Nodo Code de n8n — "Emparejar"
// Espejo en JavaScript de src/emparejar_carpetas.py (misma lógica, misma salida).
// La paridad entre ambos está cubierta por tests/test_paridad_carpetas.py.
// Se inyecta en el workflow con: python scripts/build_workflow_carpetas.py
//
// Empareja carpetas de Drive con pacientes del CRM sin renombrar nada.
// PRIVACIDAD (datos de salud): solo se leen nombres y códigos de carpeta, nunca
// su contenido. En el CRM solo se guarda el ID de la carpeta (Drive_Folder_ID).
//
// El bloque FUENTE_DATOS es lo único que cambia entre demo y producción:
//   demo → los datos sintéticos llegan del nodo anterior ("Cargar datos sintéticos");
//   prod → el build lo sustituye por la lectura de los nodos Drive y Zoho CRM.

// <FUENTE_DATOS>
const entrada = $input.first().json;
const pacientes = entrada.pacientes;
const carpetas = entrada.carpetas;
// </FUENTE_DATOS>

const UMBRAL_VINCULAR = 0.92;
const UMBRAL_REVISION = 0.80;
const MARGEN_EMPATE = 0.03;
const MAX_CANDIDATOS = 30;
const LARGO_LLAVE = 3;
const SCORE_APELLIDO_OMITIDO = 0.90;

const PALABRAS_RUIDO = new Set(['copia', 'duplicado']);
const SUFIJOS = [['s', 'l', 'u'], ['s', 'l', 'p'], ['s', 'c', 'p'],
  ['s', 'l'], ['s', 'a'], ['slu'], ['slp'], ['scp'], ['sl'], ['sa']];
const RE_CODIGO = /pac[-_ ]?([0-9]{5})/;

// ── Normalización ──
// Quita marcas diacríticas (rango combinante en escapes Unicode, como en Python).
const sinTildes = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '');

function extraerCodigo(texto) {
  const m = RE_CODIGO.exec(String(texto || '').toLowerCase());
  return m ? 'PAC-' + m[1] : '';
}

function quitarSufijo(tokens) {
  for (const suf of SUFIJOS) {
    const n = suf.length;
    if (tokens.length > n && tokens.slice(-n).join(' ') === suf.join(' ')) {
      return tokens.slice(0, tokens.length - n);
    }
  }
  return tokens;
}

function normalizarNombre(texto) {
  let s = sinTildes(String(texto || '')).toLowerCase();
  s = s.replace(new RegExp(RE_CODIGO.source, 'g'), ' ');
  s = s.replace(/[^a-z0-9]+/g, ' ');
  const tokens = s.split(' ').filter((t) => t !== '' && !PALABRAS_RUIDO.has(t));
  return quitarSufijo(tokens).sort().join(' ');
}

// ── Levenshtein propio, con banda opcional (devuelve null si supera el tope) ──
function distanciaLevenshtein(a, b, tope) {
  const la = a.length, lb = b.length;
  const conTope = tope !== undefined && tope !== null;
  if (conTope && Math.abs(la - lb) > tope) return null;
  const inf = la + lb + 1;
  let prev = [];
  for (let j = 0; j <= lb; j++) prev.push(j);
  for (let i = 1; i <= la; i++) {
    let lo = 1, hi = lb;
    if (conTope) { lo = Math.max(1, i - tope); hi = Math.min(lb, i + tope); }
    const cur = new Array(lb + 1).fill(inf);
    let minimo = inf;
    if (lo === 1) { cur[0] = i; minimo = i; }
    const ai = a[i - 1];
    for (let j = lo; j <= hi; j++) {
      let v = prev[j - 1] + (ai === b[j - 1] ? 0 : 1);
      let t = prev[j] + 1;
      if (t < v) v = t;
      t = cur[j - 1] + 1;
      if (t < v) v = t;
      cur[j] = v;
      if (v < minimo) minimo = v;
    }
    if (conTope && minimo > tope) return null;
    prev = cur;
  }
  const d = prev[lb];
  if (conTope && d > tope) return null;
  return d;
}

// floor(x·10⁴ + 0.5) en vez de toFixed/round: mismo resultado que Python.
const redondear = (x) => Math.floor(x * 10000 + 0.5) / 10000;

// ── Índices ──
const nombreCompleto = (p) =>
  `${p.nombre || ''} ${p.apellidos || ''}`.split(/\s+/).filter(Boolean).join(' ');

function claveSinSegundoApellido(p) {
  const aps = String(p.apellidos || '').split(/\s+/).filter(Boolean);
  if (aps.length < 2) return '';
  return normalizarNombre(`${p.nombre || ''} ${aps[0]}`);
}

function pushEn(mapa, llave, valor) {
  if (!mapa.has(llave)) mapa.set(llave, []);
  mapa.get(llave).push(valor);
}

// Llaves de bloqueo: primeras y últimas letras de cada palabra.
function prefijosDe(clave) {
  const llaves = new Set();
  for (const t of clave.split(' ')) {
    llaves.add(t.slice(0, LARGO_LLAVE));
    llaves.add('$' + t.slice(-LARGO_LLAVE));
  }
  return [...llaves];
}

function indexarPacientes(lista) {
  const ind = { porCodigo: new Map(), porClave: new Map(), porCorta: new Map(),
    porPrefijo: new Map(), claves: [] };
  lista.forEach((p, i) => {
    const cod = extraerCodigo(p.codigo_paciente);
    if (cod && !ind.porCodigo.has(cod)) ind.porCodigo.set(cod, i);
    const clave = normalizarNombre(nombreCompleto(p));
    ind.claves.push(clave);
    if (!clave) return;
    pushEn(ind.porClave, clave, i);
    const corta = claveSinSegundoApellido(p);
    if (corta) pushEn(ind.porCorta, corta, i);
    for (const pref of prefijosDe(clave)) pushEn(ind.porPrefijo, pref, i);
  });
  return ind;
}

// ── Emparejado ──
function resultado(carpeta, paciente, score, franja, motivo) {
  return {
    folder_id: carpeta.folder_id || '',
    nombre: carpeta.nombre || '',
    id_crm: paciente ? (paciente.id_crm || '') : '',
    score: redondear(score),
    franja,
    motivo,
  };
}

function candidatosSimilares(clave, ind) {
  const cuenta = new Map();
  for (const pref of prefijosDe(clave)) {
    for (const i of (ind.porPrefijo.get(pref) || [])) {
      cuenta.set(i, (cuenta.get(i) || 0) + 1);
    }
  }
  const ordenados = [...cuenta.entries()]
    .sort((x, y) => (y[1] - x[1]) || (x[0] - y[0]))
    .slice(0, MAX_CANDIDATOS);
  const salida = [];
  for (const [i] of ordenados) {
    const otra = ind.claves[i];
    const m = Math.max(clave.length, otra.length);
    const d = distanciaLevenshtein(clave, otra, Math.floor((3 * m) / 10));
    if (d === null) continue;
    salida.push([1 - d / m, i]);
  }
  salida.sort((x, y) => (y[0] - x[0]) || (x[1] - y[1]));
  return salida;
}

function evaluarCarpeta(carpeta, lista, ind) {
  const nombre = carpeta.nombre || '';

  // 1) Clave fuerte
  const codigo = extraerCodigo(nombre);
  if (codigo) {
    const i = ind.porCodigo.get(codigo);
    if (i !== undefined) return resultado(carpeta, lista[i], 1.0, 'vincular', 'codigo');
    return resultado(carpeta, null, 0.0, 'revision', 'codigo_desconocido');
  }

  const clave = normalizarNombre(nombre);
  if (!clave) return resultado(carpeta, null, 0.0, 'sin_pareja', 'nombre_vacio');

  // 2) Nombre normalizado idéntico
  let exactos = ind.porClave.get(clave);
  if (exactos && exactos.length) {
    if (exactos.length === 1) {
      return resultado(carpeta, lista[exactos[0]], 1.0, 'vincular', 'nombre_exacto');
    }
    return resultado(carpeta, lista[exactos[0]], 1.0, 'revision', 'homonimo');
  }

  // 3) Segundo apellido omitido: siempre a revisión
  const cortos = ind.porCorta.get(clave);
  if (cortos && cortos.length) {
    const motivo = cortos.length === 1 ? 'segundo_apellido_omitido' : 'ambiguo';
    return resultado(carpeta, lista[cortos[0]], SCORE_APELLIDO_OMITIDO, 'revision', motivo);
  }

  // 4) Similitud
  const cands = candidatosSimilares(clave, ind);
  if (cands.length === 0 || cands[0][0] < UMBRAL_REVISION) {
    if (cands.length) {
      return resultado(carpeta, null, cands[0][0], 'sin_pareja', 'sin_candidato_suficiente');
    }
    return resultado(carpeta, null, 0.0, 'sin_pareja', 'sin_candidato');
  }
  const mejor = cands[0];
  if (cands.length > 1 && cands[1][0] >= UMBRAL_REVISION
      && mejor[0] - cands[1][0] < MARGEN_EMPATE) {
    return resultado(carpeta, lista[mejor[1]], mejor[0], 'revision', 'ambiguo');
  }
  if (mejor[0] >= UMBRAL_VINCULAR) {
    return resultado(carpeta, lista[mejor[1]], mejor[0], 'vincular', 'similitud');
  }
  return resultado(carpeta, lista[mejor[1]], mejor[0], 'revision', 'similitud_media');
}

// ── Ejecución ──
const ind = indexarPacientes(pacientes);
const resultados = carpetas.map((c) => evaluarCarpeta(c, pacientes, ind));

// Dos carpetas "seguras" para el mismo paciente → nunca se vincula sola.
const grupos = new Map();
resultados.forEach((r, k) => {
  if (r.franja === 'vincular') pushEn(grupos, r.id_crm, k);
});
for (const ks of grupos.values()) {
  if (ks.length > 1) {
    for (const k of ks) {
      resultados[k].franja = 'revision';
      resultados[k].motivo = 'carpeta_duplicada';
    }
  }
}

return resultados.map((json) => ({ json }));
