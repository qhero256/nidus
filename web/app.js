'use strict';
/* Nidus · interfaz de la ventana. Sin dependencias: habla con servidor.py por /api. */

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const q = o => new URLSearchParams(o).toString();

const ES_MOVIL = document.documentElement.classList.contains('movil');   // la misma ventana, vista desde el móvil vinculado
const VER_APP = +(navigator.userAgent.match(/NidusApp\/(\d+)/) || [])[1] || 0;      // 0 si no es la app
const DE_TIENDA = /NidusApp\/\d+ tienda/.test(navigator.userAgent);     // la de Google Play o App Store: se actualiza allí y lleva anuncios
let LLAVE = (!ES_MOVIL && sessionStorage.getItem('llave')) || '1';      // el móvil se identifica con su vínculo
const cabeceras = () => ({ 'X-Nidus': LLAVE });
/* La ventana llega con un pase de un uso detrás de «#» y lo cambia por la llave, que ninguna otra página ni usuario ve. */
async function entrar() {
  const [, pase, sec] = location.hash.match(/^#pase=([\w-]*)(?:&(\w*))?/) || [];      // sin «$»: un pase mal escrito también se quita, o ir() lo pediría sin fin
  if (pase === undefined) return false;
  history.replaceState(null, '', '#' + (sec || ANTES || 'inicio'));
  if (pase) try { LLAVE = (await api('entrar', { pase })).llave || LLAVE; sessionStorage.setItem('llave', LLAVE); } catch { /* caducado: si ya tenía llave, sigue */ }
  return true;
}
let ANTES = '';

async function api(ruta, datos) {
  const op = datos === undefined ? { headers: cabeceras() }
    : { method: 'POST', headers: { ...cabeceras(), 'Content-Type': 'application/json' }, body: JSON.stringify(datos) };
  if (ES_MOVIL && /^(estado$|chat\/(estado|mensajes))/.test(ruta) && AbortSignal.timeout) op.signal = AbortSignal.timeout(8000);   // al cambiar de red, la petición puede quedarse colgada
  const r = await fetch('/api/' + ruta, op);
  if (r.status === 403 && !ES_MOVIL) throw Object.assign(new Error('Abre Nidus desde su icono.'), { sinLlave: true });
  if (r.status === 401 && ES_MOVIL) location.reload();      // lo quitaron en el PC: sale la página de vincular
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || 'Error ' + r.status);
  return j;
}

/* ---------- formato */
function tam(b) {
  if (b == null || b < 0) return '';
  const u = IDIOMA === 'fr' ? ['o', 'Ko', 'Mo', 'Go', 'To', 'Po'] : ['B', 'KB', 'MB', 'GB', 'TB', 'PB']; let i = 0;
  while (b >= 1024 && i < u.length - 1) { b /= 1024; i++; }
  return (document.dir === 'rtl' ? '\u200e' : '') + (i ? b.toFixed(b < 10 ? 1 : 0) : b) + ' ' + u[i];   // la marca: en árabe, «38 GB» y no «GB 38»
}
function hace(t) {
  if (!t) return 'aún no';
  const m = Math.floor((Date.now() / 1000 - t) / 60);
  return m < 1 ? 'hace un momento' : m < 60 ? `hace ${m} min` : m < 1440 ? `hace ${Math.floor(m / 60)} h` : `hace ${Math.floor(m / 1440)} d`;
}
const dur = s => s == null ? '' : s < 60 ? `${Math.round(s)} s` : s < 3600 ? `${Math.round(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.round(s % 3600 / 60)} min`;
const pct = p => p && p.total ? Math.min(100, Math.round(100 * p.bytes / p.total)) : null;
const nombreDe = r => String(r).split(/[\\/]/).filter(Boolean).pop() || r;
const IDIOMA = document.documentElement.lang || 'es';
const LOC = new Intl.Locale((navigator.languages || []).find(l => l.split('-')[0] === IDIOMA) || IDIOMA, { numberingSystem: 'latn' }).toString();   // el idioma de Nidus, con las costumbres de su región
const cifra = n => Number(n || 0).toLocaleString(LOC);
const enCuanto = t => { const m = Math.round((t - Date.now() / 1000) / 60); return m < 60 ? `en ${m} min` : `a las ${new Date(t * 1000).toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit' })}`; };
const avance = p => [`${tam(p.bytes)} de ${tam(p.total)}`, p.velocidad ? tam(p.velocidad) + '/s' : '', p.eta ? `quedan ${dur(p.eta)}` : ''].filter(Boolean).join(' · ');
function segmentos(ruta) {
  const win = /^[A-Za-z]:\\/.test(ruta), out = []; let acc = '';
  ruta.split(/[\\/]/).filter(Boolean).forEach((p, i) => { acc = win ? (i ? acc.replace(/\\?$/, '\\') + p : p + '\\') : acc + '/' + p; out.push([p, acc]); });
  return out;
}
const tituloTrabajo = t => t.solo && t.solo.length ? (t.solo.length <= 2 ? t.solo.join(' y ') : `${t.solo.slice(0, 2).join(', ')} y ${t.solo.length - 2} más`) : nombreDe(t.origen);

const IC = {
  info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/>',
  check: '<path d="M20 6L9 17l-5-5"/>', subir: '<path d="M12 19V5M5 12l7-7 7 7"/>', bajar: '<path d="M12 5v14M19 12l-7 7-7-7"/>',
  nube: '<path d="M7 18h10a4 4 0 0 0 .5-7.97A6 6 0 0 0 6.1 9.2 4.5 4.5 0 0 0 7 18z"/>', pausa: '<path d="M9 5v14M15 5v14"/>',
  alerta: '<path d="M12 9v4M12 17h.01"/><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/>',
  sinred: '<path d="M2 2l20 20M8.5 16.4a5 5 0 0 1 7 0M5 12.9a10 10 0 0 1 5.2-2.8M19 12.9a10 10 0 0 0-2.2-1.7M12 20h.01"/>',
  red: '<path d="M5 12.5a10 10 0 0 1 14 0M8.5 16a5 5 0 0 1 7 0M2 9a15 15 0 0 1 20 0M12 20h.01"/>',
  carpeta: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  disco: '<rect x="2" y="13" width="20" height="8" rx="2"/><path d="M6 17h.01M10 17h.01M4 13l3-8h10l3 8"/>',
  archivo: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
  refrescar: '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>', mas: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  restaurar: '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>', papelera: '<path d="M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14"/>',
  movil: '<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>', pc: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
  mundo: '<circle cx="12" cy="12" r="10"/><path d="M2 12h20M12 2a15 15 0 0 1 0 20M12 2a15 15 0 0 0 0 20"/>',
  enlace: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  atras: '<path d="M15 18l-6-6 6-6"/>', reloj: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>', doble: '<path d="M18 6L7 17l-4-4M22 10l-7.5 7.5L13 16"/>',
  buscar: '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>', teclado: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>',
  ampliar: '<path d="M8 3H5a2 2 0 0 0-2 2v3M21 8V5a2 2 0 0 0-2-2h-3M16 21h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/>',
  bluetooth: '<path d="M6.5 6.5l11 11L12 23V1l5.5 5.5-11 11"/>',
  lapiz: '<path d="M17 3a2.8 2.8 0 0 1 4 4L7.5 20.5 2 22l1.5-5.5z"/>',
  copiar: '<rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
  abrir: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14L21 3"/>', x: '<path d="M18 6L6 18M6 6l12 12"/>',
  mensaje: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
  escudo: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>', pdf: '<path d="M6 9V2h12v7M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>',
  llave: '<circle cx="7.5" cy="15.5" r="5.5"/><path d="M21 2l-9.6 9.6M15.5 7.5l3 3L22 7l-3-3"/>',
};
const ico = (n, c = '') => `<svg class="ico ${c}" viewBox="0 0 24 24">${IC[n] || ''}</svg>`;

/* Pinta solo si cambió, sin perder lo que el usuario está escribiendo. */
function pon(el, html) {
  if (!el || el._h === html) return;
  const foco = document.activeElement;
  const dentro = foco && el !== foco && el.contains(foco), CON_FOCO = 'button, input, a, [tabindex]', sitio = dentro ? $$(CON_FOCO, el).indexOf(foco) : -1;
  if (dentro && /INPUT|TEXTAREA|SELECT/.test(foco.tagName) && foco.type !== 'checkbox') return;      // no se pisa lo que se está escribiendo
  const valores = {};
  $$('input[id],textarea[id]', el).forEach(i => { if (i.type !== 'checkbox' && i.value !== i.defaultValue) valores[i.id] = i.value; });
  el.innerHTML = html; el._h = html;
  Object.entries(valores).forEach(([id, v]) => { const i = document.getElementById(id); if (i) i.value = v; });
  if (sitio < 0) return;
  accesible(el);
  const c = $$(CON_FOCO, el)[sitio], igual = a => c && c.getAttribute(a) === foco.getAttribute(a);
  if (c && c.tagName === foco.tagName && ['id', 'data-accion', 'data-id', 'data-k', 'data-esc'].every(igual)) c.focus({ preventScroll: true });
}

function aviso(msg, tipo = '') {
  const d = document.createElement('div');
  d.className = 'aviso ' + tipo; d.textContent = msg;
  $('#avisos').appendChild(d);
  setTimeout(() => d.remove(), tipo === 'error' ? 7000 : 4000);
}

function modal(html, ancho = false) {
  const v = document.createElement('div');
  v.className = 'velo';
  v.innerHTML = `<div class="modal ${ancho ? 'ancho' : ''}">${html}</div>`;
  const m = v.firstElementChild, volver = document.activeElement, detras = [...document.body.children].filter(x => !x.inert && !x.matches('#avisos, script'));
  m.setAttribute('role', 'dialog'); m.setAttribute('aria-modal', 'true'); m.tabIndex = -1;
  detras.forEach(x => { x.inert = true; });           // el tabulador no se sale de la ventana abierta
  document.body.appendChild(v); m.focus({ preventScroll: true });
  m.cerrar = () => { if (v.isConnected) { v.remove(); detras.forEach(x => { x.inert = false; }); if (volver && volver.isConnected) volver.focus({ preventScroll: true }); m.dispatchEvent(new Event('cerrado')); } };
  v.addEventListener('mousedown', e => { if (e.target === v) m.cerrar(); });
  return m;
}
document.addEventListener('focusin', e => $$('.menu:not(.emojis)').forEach(x => { if (!x.contains(e.target)) x.remove(); }));      // al salir con el tabulador
document.addEventListener('keydown', e => {
  const b = e.target;
  if (e.key === 'Escape') { const n = $('.menu'), v = $$('.velo').pop(); if (n) { n.remove(); if (n.boton && n.boton.isConnected) n.boton.focus(); } else if (v) v.firstElementChild.cerrar(); }
  else if ((e.key === 'Enter' || e.key === ' ') && b.tagName !== 'BUTTON' && b.getAttribute && b.getAttribute('role') === 'button') { e.preventDefault(); b.click(); }
});
const conIntro = (m, va) => m.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.tagName === 'INPUT' && !e.isComposing) va(); });    // con el foco en «Cancelar», Intro cancela

/* Los enlaces sin dirección y las filas que hacen de botón también se usan con el teclado, y cada interruptor dice qué cambia. */
const PULSABLES = 'a:not([href]), [data-accion]:not(a, button, input, select, textarea), [data-m]:not(a, button, input, select, textarea)';
function accesible(r) {
  const cada = (s, f) => { if (r.matches(s)) f(r); $$(s, r).forEach(f); };
  cada(PULSABLES, x => { if (!x.hasAttribute('role')) { x.setAttribute('role', 'button'); x.tabIndex = 0; } });
  cada('.interruptor input:not([aria-label]), .ajuste input:not([aria-label]), .ajuste select:not([aria-label])', x => {
    const f = x.closest('.ajuste, .item'), t = f && [...(f.querySelector('.nombre') || f.firstElementChild).childNodes].find(n => n.nodeType === 3 && n.data.trim());
    if (t) x.setAttribute('aria-label', t.data.trim());
  });
}
accesible(document.body);
new MutationObserver(l => l.forEach(c => c.addedNodes.forEach(n => { if (n.nodeType === 1) accesible(n); }))).observe(document.body, { childList: true, subtree: true });

function confirmar(titulo, texto, boton = 'Aceptar', peligro = false) {
  return new Promise(res => {
    const m = modal(`<h2>${esc(titulo)}</h2><p class="suave">${texto}</p><div class="pie"><button class="boton" data-m="no">Cancelar</button><button class="boton ${peligro ? 'peligro' : 'primario'}" data-m="si">${esc(boton)}</button></div>`);
    let r = false;
    m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) { r = b.dataset.m === 'si'; m.cerrar(); } });
    m.addEventListener('cerrado', () => res(r));
  });
}

function menu(boton, items) {       // «pc»: lo que solo se puede hacer en el propio PC
  if (ES_MOVIL) items = items.filter(it => !it.pc);
  $$('.menu').forEach(x => x.remove());
  const d = document.createElement('div');
  d.className = 'menu';
  d.innerHTML = items.map((it, i) => `<a data-i="${i}" class="${it.peligro ? 'peligro' : ''}">${ico(it.ico)}${esc(it.texto)}</a>`).join('');
  document.body.appendChild(d);
  const r = boton.getBoundingClientRect();
  d.style.top = Math.min(r.bottom + 6, innerHeight - d.offsetHeight - 10) + 'px';
  d.style.left = (document.dir === 'rtl' ? Math.min(r.left, innerWidth - d.offsetWidth - 10) : Math.max(10, r.right - d.offsetWidth)) + 'px';
  d.boton = boton; accesible(d); if (!ES_MOVIL) $('a', d).focus({ preventScroll: true });
  d.addEventListener('click', e => { const a = e.target.closest('[data-i]'); if (a) { d.remove(); items[a.dataset.i].hacer(); } });
  setTimeout(() => document.addEventListener('mousedown', function f(e) { if (!d.contains(e.target)) { d.remove(); document.removeEventListener('mousedown', f); } }), 0);
}

async function copiar(t) {
  try { await navigator.clipboard.writeText(t); } catch {     // sin permiso o sin esa función: a la antigua
    const a = document.createElement('textarea'); a.value = t; a.readOnly = true; a.style.cssText = 'position:fixed;top:0;opacity:0';
    ($$('.modal').pop() || document.body).appendChild(a); a.select();
    const bien = document.execCommand('copy'); a.remove();
    if (!bien) return aviso('No se pudo copiar', 'error');
  }
  aviso('Copiado', 'ok');
}
/* Elegir archivos del propio aparato y guardar los que llegan. */
function pedirArchivos() {
  return new Promise(res => {
    const i = document.createElement('input'); i.type = 'file'; i.multiple = true; i.hidden = true;
    i.onchange = () => { i.remove(); res([...i.files]); }; i.oncancel = () => { i.remove(); res([]); };
    document.body.appendChild(i); i.click();
  });
}
function guardarAqui(url) {
  const a = document.createElement('a'); a.href = url; a.download = ''; a.hidden = true;
  document.body.appendChild(a); a.click(); a.remove(); aviso('Descargando en el móvil…');
}
const bajarAqui = que => api('bajar', que).then(r => guardarAqui(r.url)).catch(e => aviso(e.message, 'error'));

/* ---------- estado y navegación */
let E = null, fallos = 0, destinoSel = ES_MOVIL ? 'pc' : '', NUBES = [], AJ = null;
const ESTADOS = {
  al_dia: ['ok', 'check', 'Al día'], pendiente: ['activo', 'subir', 'Cambios detectados'], subiendo: ['activo', 'subir', 'Subiendo'],
  revisando: ['activo', 'refrescar', 'Comprobando'], preparando: ['activo', 'refrescar', 'Preparando'], pausado: ['pausa', 'pausa', 'En pausa'],
  problemas: ['aviso', 'alerta', 'Con avisos'], sin_conexion: ['aviso', 'sinred', 'Sin internet'], llena: ['aviso', 'nube', 'Nube llena'],
  desconectado: ['aviso', 'disco', 'Disco desconectado'],
  error: ['error', 'alerta', 'Error'], reconectar: ['error', 'nube', 'Reconectar'], sin_trabajos: ['pausa', 'nube', 'Sin copias'],
};
const meta = e => ESTADOS[e] || ['activo', 'refrescar', e];
const SECCIONES = ['inicio', 'enviar', 'chat', 'recuperar', 'movil', 'escritorio', 'nubes', 'actividad', 'ajustes', 'ayuda'].filter(s => !ES_MOVIL || !/nubes|movil/.test(s));
const CARGAR = { ayuda: () => { if (E) $('#mi-carpeta').dataset.r = E.carpeta; }, chat: () => refrescarChat(), escritorio: () => E && pintarEscritorio(), movil: () => E && pintarMovil(), nubes: () => cargarNubes(), recuperar: () => cargarRecuperar(), ajustes: () => cargarAjustes(), enviar: () => api('enviar/buscar', {}).catch(() => {}) };
const seccion = () => SECCIONES.includes(location.hash.slice(1)) ? location.hash.slice(1) : 'inicio';

function ir() {
  if (location.hash.startsWith('#pase=')) return entrar().then(ir);
  const sec = ANTES = seccion();
  $$('.seccion').forEach(s => s.classList.toggle('activa', s.id === sec));
  $$('#nav a').forEach(a => {
    a.classList.toggle('activo', a.dataset.sec === sec);
    if (a.dataset.sec !== sec) return a.removeAttribute('aria-current');
    a.setAttribute('aria-current', 'page');
    a.scrollIntoView({ block: 'nearest', inline: 'nearest' });      // en el móvil la barra no cabe entera
  });
  (CARGAR[sec] || (() => {}))();
}
addEventListener('hashchange', ir);
/* El botón «atrás» de Android, que llama la app: cierra lo último que se abrió. Si no queda nada, false y la app se aparta. */
function atras() {
  const n = $('.menu'), v = $$('.velo').pop(), sec = seccion();
  if (n) n.remove();
  else if (v) v.firstElementChild.cerrar();
  else if (ES.v) confirmar('¿Salir del escritorio?', 'Se corta la conexión con ese equipo.', 'Salir').then(si => si && ES.v && ES.v.cerrar());
  else if (sec === 'chat' && CH.clave) cerrarConversacion();
  else if (sec === 'recuperar' && EXP.ruta) explorar(EXP.nube, EXP.ruta.split('/').slice(0, -1).join('/'));
  else if (sec !== 'inicio') location.hash = 'inicio';
  else return false;
  return true;
}

const aMedias = () => !!($('.velo') || ES.v || $('#ch-texto').value.trim() || Object.values(CH.borradores).some(x => x.trim()));
/* Lo pregunta la app de las tiendas antes de un anuncio a pantalla completa: solo si no hay nada abierto, escribiéndose, enviándose ni esperando respuesta. */
const libre = () => !!E && !aMedias() && !$('#progreso-envio').innerHTML && !E.enviar.solicitudes.length && !E.escritorio.sesion;

async function tick() {
  try {
    const primero = !E, sinMotor = E && E.motor.estado !== 'listo';
    E = await api('estado'); fallos = 0; document.body.classList.remove('sin-pc'); pintar();
    if (primero ? CARGAR[seccion()] : sinMotor && E.motor.estado === 'listo' && /nubes|recuperar/.test(seccion())) CARGAR[seccion()]();   // la sección se abrió antes de tener datos
    if (primero) setTimeout(quizaDonar, 4000);
  } catch (e) {
    if (e.sinLlave) pon($('#mini'), '<b>Esta ventana no tiene permiso</b>Ciérrala y abre Nidus desde su icono: así nadie más de este PC puede manejarlo.');
    else if (++fallos >= 4 && VER_APP && e.name !== 'Error' && !aMedias()) return location.reload();        // la app busca el PC por si ha cambiado de dirección
    else if (fallos >= (ES_MOVIL ? 2 : 3)) { pon($('#mini'), '<b>Nidus está cerrado</b>Ábrelo de nuevo desde el menú de aplicaciones.'); document.body.classList.toggle('sin-pc', ES_MOVIL); }
  }
  setTimeout(tick, document.hidden ? 5000 : 1500);
}
const refrescar = () => api('estado').then(e => { E = e; pintar(); }).catch(() => {});

function pintar() {
  if (!E) return;
  const [tono, , etiqueta] = meta(E.pausa_hasta ? 'pausado' : E.general);
  pon($('#mini'), `<b><span class="pill tono-${tono}">●</span>${etiqueta}</b>${E.trabajos.length ? 'Comprobado ' + hace(Math.max(0, ...E.trabajos.map(t => t.ultimo_ok || 0))) : 'Sin copias todavía'}`);
  $('#ins-enviar').textContent = E.enviar.solicitudes.length + (ES_MOVIL ? E.movil.ofertas.filter(o => !o.bajado).length : 0) || '';
  const n = E.tareas.filter(t => t.estado === 'en_curso').length + E.conecta.descargas.filter(d => /conectando|descargando/.test(d.estado)).length;
  $('#ins-actividad').textContent = n || '';
  if (!enChat()) CH.st = E.chat;
  pintarInsigniaChat();
  pintarHero(); pintarTraer(); pintarTrabajos(); pintarProblemas(); pintarOmitidos(); pintarEnviar(); pintarActividad(); pintarAjustes(); pintarEscritorio(); pintarMovil();
}

/* ---------- inicio */
function pintarHero() {
  const ts = E.trabajos, pausado = E.pausa_hasta > 0, g = pausado ? 'pausado' : E.general;
  const [tono, ic] = meta(g);
  const ult = Math.max(0, ...ts.map(t => t.ultimo_ok || 0));
  const activo = ts.find(t => t.progreso && /subiendo|revisando/.test(t.estado));
  const nubeMal = Object.keys(E.nubes_estado).find(k => E.nubes_estado[k] === 'reconectar');
  let tit = '', sub = '', acc = '';
  if (g === 'sin_trabajos') {
    tit = ES_MOVIL ? 'Tu PC no protege nada todavía' : 'Empieza protegiendo tus archivos';
    sub = (ES_MOVIL ? 'Elígelo en el PC: discos, carpetas o archivos. ' : 'Elige discos, carpetas o archivos: ') + 'Nidus guardará una copia exacta en la nube y la mantendrá al día al instante.';
    acc = nubeMal ? `<button class="boton" data-accion="reconectar" data-nube="${esc(nubeMal)}">Reconectar «${esc(nubeMal)}»</button>` : '';
    acc += '<button class="boton primario" data-accion="proteger">Proteger ahora</button>';
    if (!ES_MOVIL && !E.traer) { acc += `<button class="boton" data-accion="traer">${ico('nube')}Traer mis archivos de la nube</button>`; sub += ' ¿PC nuevo? Trae primero los que ya tenías en la nube.'; }
    if (nubeMal) sub += ` Antes, vuelve a conectar «${esc(nubeMal)}»: su sesión caducó.`;
  } else if (g === 'al_dia') {
    const om = cuantosOmitidos(), vivas = ts.every(t => t.viva && t.viva[0] === 'activa');
    tit = om ? 'Tu copia está al día' : 'Todo está protegido';
    sub = om === 1 ? 'Menos un archivo que no se puede copiar: abajo tienes la razón. ' : om ? `Menos ${cifra(om)} archivos que no se pueden copiar: abajo tienes la razón. ` : '';
    sub += `Última comprobación ${hace(ult)}` + ' · ' + (ts.length === 1 ? (vivas ? '1 copia en vivo' : '1 copia') : vivas ? `${ts.length} copias en vivo` : `${ts.length} copias`);
  }
  else if (g === 'pausado') {
    tit = 'Copia en pausa';
    sub = E.pausa_hasta > 1e15 ? 'Hasta que la reanudes. Los cambios se subirán al reanudar.' : `Se reanuda sola ${enCuanto(E.pausa_hasta)}.`;
    acc = '<button class="boton primario" data-accion="reanudar">Reanudar</button>';
  } else if (g === 'reconectar') {
    tit = nubeMal ? `Vuelve a conectar «${esc(nubeMal)}»` : 'Vuelve a conectar tu nube'; sub = 'La sesión con la nube caducó. Tus cambios esperan a salvo en el PC.';
    if (nubeMal) acc = `<button class="boton primario" data-accion="reconectar" data-nube="${esc(nubeMal)}">Reconectar</button>`;
  } else if (g === 'sin_conexion') { tit = 'Sin internet: copia en pausa'; sub = 'No tienes que hacer nada: en cuanto vuelva, Nidus sigue solo. Tus cambios quedan apuntados.'; }
  else if (g === 'llena') {
    const t = ts.find(t => t.estado === 'llena');
    tit = 'Tu nube está llena: copia en pausa'; sub = 'No se pierde nada: lo subido sigue a salvo y lo que cambies queda apuntado. ' + (ES_MOVIL ? 'Compra más espacio, o añade otra nube desde el PC, y Nidus sigue solo.' : 'En cuanto haya sitio, Nidus sigue solo.');
    acc = (ES_MOVIL ? '' : `<button class="boton primario" data-accion="dar-sitio" data-nube="${esc(t.nube)}">${ico('nube')}Conseguir más espacio</button>`) + `<button class="boton" data-accion="seguir">${ico('refrescar')}Comprobar ahora</button>`;
  } else if (g === 'desconectado') { tit = 'No encuentro un disco'; sub = 'Mientras tanto no se toca nada en la nube. Intento montarlo solo y, en cuanto vuelva, busco lo que haya cambiado y sigo.'; }
  else if (g === 'problemas') { tit = 'Casi todo protegido'; sub = 'Algunos archivos no se pudieron copiar. Mira abajo qué les pasa y cómo copiarlos.'; }
  else if (g === 'error') {
    const t = ts.find(t => t.estado === 'error'), mo = E.motor.estado === 'error';
    tit = 'Algo necesita tu atención'; sub = esc(mo || !t ? E.motor.detalle : t.detalle);
    if (mo && !ES_MOVIL) acc = '<button class="boton primario" data-accion="motor-reintentar">Reintentar ahora</button>';
  }
  else if (g === 'preparando') { tit = 'Preparando Nidus…'; sub = esc(E.motor.detalle || (ts.find(t => t.detalle) || {}).detalle || 'Un momento.'); }
  else if (activo) {
    const p = activo.progreso;
    tit = activo.estado === 'revisando' && !activo.ultima_revision ? 'Primera copia: comparando y subiendo lo que falta…' : activo.estado === 'revisando' ? 'Comprobando tu copia…' : 'Subiendo tus cambios…';
    sub = p.total ? avance(p) : `${cifra(p.comprobados)} archivos comparados con la nube`;
  } else { tit = g === 'pendiente' ? 'Cambios detectados' : 'Comprobando tu copia…'; sub = g === 'pendiente' ? 'Se subirán en unos segundos.' : 'Nidus revisa que todo esté en la nube.'; }
  if (ts.length && !pausado) acc += ` ${g === 'llena' ? '' : `<button class="boton" data-accion="sincronizar">${ico('refrescar')}Sincronizar</button>`}<button class="boton" data-accion="pausar">${ico('pausa')}Pausar</button>`;
  const anim = tono === 'activo' ? (ic === 'refrescar' ? 'girar' : 'latir') : '';
  pon($('#hero'), `<div class="hero"><div class="circulo tono-${tono}">${ico(ic, anim)}</div><div><h1>${tit}</h1><p>${sub}</p></div><div class="acciones">${acc}</div></div>`);
}

/* PC nuevo: la copia que protegía el otro, en camino o ya aquí */
function pintarTraer() {
  const tr = E.traer;
  if (!tr) return pon($('#traer'), '');
  const p = (E.tareas.find(t => t.id === tr.tarea) || {}).progreso, x = pct(p), viva = tr.estado === 'trayendo';
  const [ic, tit, sub] = viva ? ['bajar', 'Trayendo tus archivos de la nube…', tr.error ? `${esc(tr.error)} Nidus lo sigue intentando solo.` : p && p.total ? avance(p) : 'Mirando qué hay en la nube…']
    : tr.estado === 'listo' ? ['check', 'Tus archivos ya están aquí', 'Falta un paso: que Nidus los siga copiando desde este PC, en la misma carpeta de la nube. No se vuelve a subir nada.']
      : ['alerta', 'Han llegado casi todos tus archivos', `Algunos no se pudieron traer: ${esc(tr.error)}`];
  pon($('#traer'), `<div class="tarjeta"><div class="t-titulo">${ico(ic)} ${tit}</div><p class="suave">${sub}</p>
    ${viva ? `<div class="barra ${x == null ? 'indef' : ''}"><i style="width:${x ?? 0}%"></i></div>` : ''}
    <div class="t-destino">${ico('nube')} ${esc(tr.nube)} › ${esc(tr.espejo)}</div><div class="t-destino">${ico('carpeta')} ${esc(tr.destino)}</div>
    ${viva ? '<p class="suave">Puedes usar el PC con normalidad. Si se apaga o se va internet, sigue solo.</p>' : ''}
    <div class="fila-botones">${viva ? '<button class="boton chico" data-accion="traer-dejar">Cancelar</button>'
      : `${tr.estado === 'listo' ? '' : '<button class="boton chico primario" data-accion="traer-otra-vez">Volver a intentarlo</button>'}
         <button class="boton chico ${tr.estado === 'listo' ? 'primario' : ''}" data-accion="traer-seguir">Seguir con la copia en vivo</button><button class="boton chico" data-accion="traer-dejar">Ahora no</button>`}</div></div>`);
}

function pintarTrabajos() {
  if (!E.trabajos.length) return pon($('#trabajos'), `<div class="tarjeta vacio">${ico('carpeta')}<div>${ES_MOVIL ? 'Lo que protejas en el PC se verá aquí.' : 'Aún no proteges nada.'}</div></div>`);
  pon($('#trabajos'), E.trabajos.map(t => {
    const [tono, , etiqueta] = meta(t.estado), p = t.progreso, x = pct(p);
    const icono = t.solo.length && t.solo.every(s => /\.[^.]+$/.test(s)) ? 'archivo' : (/Datos PC$/.test(t.espejo) && !t.solo.length) || /^[A-Za-z]:\\?$/.test(t.origen) ? 'disco' : 'carpeta';
    const prog = p && /subiendo|revisando/.test(t.estado) ? `<div class="barra ${x == null ? 'indef' : ''}"><i style="width:${x ?? 0}%"></i></div>
      <div class="cifras"><span>${p.total ? `${tam(p.bytes)} / ${tam(p.total)}` : `${cifra(p.comprobados)} comparados`}</span>${p.velocidad ? `<span>${tam(p.velocidad)}/s</span>` : ''}${p.eta ? `<span>quedan ${dur(p.eta)}</span>` : ''}${p.archivos.length ? `<span>${esc(nombreDe(p.archivos[0]))}</span>` : ''}</div>` : '';
    const detalle = t.detalle || (t.problemas ? (t.problemas === 1 ? '1 archivo necesita atención (abajo)' : `${t.problemas} archivos necesitan atención (abajo)`)
      : `Comprobada ${hace(t.ultimo_ok)}` + (!t.omitidos ? '' : ' · ' + (t.omitidos === 1 ? '1 omitido (abajo)' : `${cifra(t.omitidos)} omitidos (abajo)`)));
    const [viva, frase] = t.viva || ['', ''];   // el único sitio donde se dice cómo va la copia en vivo
    return `<div class="tarjeta trabajo"><div class="t-ico tono-${tono}">${ico(icono)}</div><div class="t-info">
      <div class="t-titulo">${esc(tituloTrabajo(t))}<span class="pill tono-${tono}">${etiqueta}</span></div>
      <div class="t-ruta">${esc(t.origen)}${t.solo.length ? ' · ' + (t.solo.length === 1 ? '1 elemento' : `${t.solo.length} elementos`) : ''}</div><div class="t-destino">${ico('nube')}${esc(t.nube)} › ${esc(t.espejo)}</div>${prog}
      <div class="t-detalle">${esc(detalle)}</div>${viva ? `<div class="viva v-${viva}">${esc(frase)}</div>` : ''}${t.nota ? `<div class="nota">${esc(t.nota)}${t.ampliar && !ES_MOVIL ? ` <a data-accion="ampliar">${viva === 'no' ? 'Activar la copia en vivo' : 'Vigilar todas las carpetas'} (pide tu contraseña)</a>` : ''}</div>` : ''}</div>
      <div class="t-acciones">${t.estado === 'reconectar' ? `<button class="boton chico primario" data-accion="reconectar" data-nube="${esc(t.nube)}">Reconectar</button>` : ''}
      ${t.estado === 'llena' && !ES_MOVIL ? `<button class="boton chico primario" data-accion="dar-sitio" data-nube="${esc(t.nube)}">Conseguir más espacio</button>` : ''}
      ${t.estado === 'desconectado' && t.dispositivo && t.dispositivo.uuid ? `<button class="boton chico primario" data-accion="montar" data-id="${t.id}">${ico('disco')}Montar el disco</button>` : ''}
      <button class="boton icono" title="Opciones" data-accion="menu-trabajo" data-id="${t.id}">${ico('mas')}</button></div></div>`;
  }).join(''));
}

const PROB = {
  lectura: ['Ilegible en el disco (¿sector dañado?)', 'Nidus sube solo lo que se pueda leer, con una única lectura para no dañar más el disco. También puedes pedirlo ahora.'],
  permiso: ['Tu usuario no tiene permiso para leerlo', 'Puedes copiarlo como administrador.'],
  bloqueado: ['Lo está usando otro programa', 'Nidus lo reintentará solo. Si puedes, cierra ese programa.'],
  cambiando: ['Cambiaba mientras se copiaba', 'Nidus lo reintentará solo y, si sigue cambiando, copiará cómo esté en ese momento.'],
  danada: ['El disco no deja abrir este archivo', 'Su nombre sigue en la carpeta, pero el índice del disco está dañado ahí. Nidus lo aparta, conserva la copia de la nube y sigue con todo lo demás. Se arregla reparando el disco.'],
  otro: ['No se pudo copiar', 'Nidus lo reintentará solo.'], rescatado: ['Resuelto', ''],
};
/* Lo que no se puede copiar de ninguna manera: por qué, y qué haría falta */
const OMITIDO = {
  danada: ['El disco no deja abrirlos', 'Sus nombres siguen en la carpeta, pero esa parte del índice del disco está dañada y ningún programa puede abrirlos. Haría falta reparar o cambiar el disco.'],
  lectura: ['El disco no deja leerlos', 'Están en una zona dañada. Nidus ya lo intentó y no insiste, para no dañar más el disco.'],
  nombre: ['La nube no admite su nombre', 'Es demasiado largo o tiene algún carácter que esa nube no acepta. Cámbiale el nombre y se copiará solo.'],
  grande: ['Pesan más de lo que admite la nube', 'Esa nube tiene un tamaño máximo por archivo. Guárdalos en otra nube o divídelos.'],
  permiso: ['Tu usuario no puede leerlos', 'Pediste omitirlos. Si les das permiso de lectura, se copiarán solos.'],
  bloqueado: ['Otro programa no los suelta', 'Llevan más de un día en uso. En cuanto ese programa los cierre, se copiarán solos.'],
  cambiando: ['No paran de cambiar', 'Llevan más de un día escribiéndose sin pausa. En cuanto paren unos segundos, se copiarán solos.'],
  otro: ['La nube los rechazó varias veces', 'Nidus lo intentó varias veces. Al ver los archivos sale el motivo exacto de cada uno.'],
};
const cuantosOmitidos = () => (E.omitidos || []).reduce((n, g) => n + g.n, 0);
const enLaNube = g => !g.en_nube && !g.sin_copia ? '' : !g.sin_copia ? (g.n === 1 ? 'Su última copia está a salvo en la nube.' : g.en_nube < g.n ? `${cifra(g.en_nube)} tienen su última copia a salvo en la nube.` : 'Todos tienen su última copia a salvo en la nube.')
  : g.en_nube ? `${cifra(g.en_nube)} con copia en la nube y ${cifra(g.sin_copia)} sin ninguna copia.` : `${cifra(g.sin_copia)} sin ninguna copia.`;
function pintarOmitidos() {
  const gs = E.omitidos || [];
  pon($('#omitidos'), !gs.length ? '' : `<div class="tarjeta"><h3 style="margin:0 0 6px">${ico('info')} Omitidos (${cifra(cuantosOmitidos())})</h3>
    <p class="suave">Nidus no puede copiarlos, así que los deja aparte y sigue con todo lo demás. No tienes que hacer nada: si un día se puede, los copia solo.</p>
    <div class="lista">${gs.map(g => { const [razon, detalle] = OMITIDO[g.clase] || OMITIDO.otro, nube = enLaNube(g); return `<div class="item">${ico('archivo')}<div class="nombre" style="white-space:normal"><b>${razon} · ${cifra(g.n)}</b>
      <small>${detalle}</small>${nube ? `<small class="${g.sin_copia ? 'sin-copia' : 'con-copia'}">${nube}</small>` : ''}</div>
      <button class="boton chico" data-accion="omitidos" data-clase="${esc(g.clase)}">Ver archivos</button></div>`; }).join('')}</div></div>`);
}
async function verOmitidos(clase) {
  const todos = (await api('omitidos')).lista.filter(p => p.clase === clase), [razon, detalle] = OMITIDO[clase] || OMITIDO.otro, MAX = 300;
  todos.sort((a, b) => (a.en_nube === false ? 0 : 1) - (b.en_nube === false ? 0 : 1));   // primero, los que no tienen copia
  const m = modal(`<h2>${razon}</h2><p class="suave">${detalle}</p><div class="lista rutas">${todos.slice(0, MAX).map(p => `<div class="item"><div class="nombre" style="white-space:normal"><b>${esc(nombreDe(p.ruta))}</b>
      <small class="seleccionable">${esc(p.ruta)}</small>${p.en_nube == null ? '' : `<small class="${p.en_nube ? 'con-copia' : 'sin-copia'}">${p.en_nube ? 'Con copia en la nube' : 'Sin copia en la nube'}</small>`}${clase === 'otro' || clase === 'nombre' || clase === 'grande' ? `<small>${esc(p.error)}</small>` : ''}</div>
      ${clase === 'lectura' && !ES_MOVIL ? `<button class="boton chico" data-accion="rescatar" data-r="${esc(p.ruta)}">Rescatar lo legible</button>` : clase === 'permiso' && !ES_MOVIL ? `<button class="boton chico" data-accion="admin" data-r="${esc(p.ruta)}">Copiar como administrador</button>` : ''}</div>`).join('')}</div>
    ${todos.length > MAX ? `<p class="suave">Y ${cifra(todos.length - MAX)} más. El informe en PDF de «Inicio» los trae todos.</p>` : ''}
    <div class="pie">${clase === 'lectura' ? '' : `<button class="boton" data-otra>${ico('refrescar')}Comprobar de nuevo</button>`}<button class="boton primario" data-cerrar>Cerrar</button></div>`);
  const otra = $('[data-otra]', m);
  $('[data-cerrar]', m).onclick = m.cerrar;
  if (otra) otra.onclick = () => { m.cerrar(); api('problema/reintentar', { clase }).then(() => aviso('Comprobando…')).catch(e => aviso(e.message, 'error')); };
}
function pintarProblemas() {
  const ps = E.problemas;
  if (!ps.length) return pon($('#problemas'), '');
  pon($('#problemas'), `<div class="tarjeta"><div class="titulo-lista" style="margin:0 0 6px"><h3>${ico('alerta')} Archivos que necesitan atención (${ps.length})</h3>
    <button class="boton chico" data-accion="reintentar-todos">${ico('refrescar')}Reintentar todos</button></div>
    <p class="suave">El resto de tus archivos ya está a salvo. Con estos puedes ayudar tú; si no te importan, omítelos y Nidus no preguntará más.</p>
    <div class="lista">${ps.map(p => {
      const [motivo, ayuda] = PROB[p.clase] || PROB.otro, ocupado = !!p.estado;
      const acciones = ocupado ? '' : p.clase === 'lectura' ? `<button class="boton chico primario" data-accion="rescatar" data-r="${esc(p.ruta)}">${ico('escudo')}Rescatar lo legible</button>`
        : p.clase === 'permiso' ? `<button class="boton chico primario" data-accion="admin" data-r="${esc(p.ruta)}">${ico('llave')}Copiar como administrador</button>`
        : p.clase === 'rescatado' ? '' : `<button class="boton chico" data-accion="reintentar" data-r="${esc(p.ruta)}">${p.clase === 'danada' ? 'Comprobar de nuevo' : 'Reintentar'}</button>`;
      return `<div class="item">${ico(p.clase === 'rescatado' ? 'check' : 'archivo')}<div class="nombre" style="white-space:normal"><b>${esc(nombreDe(p.ruta))}</b>
        <small class="seleccionable">${esc(p.ruta)}</small><small>${esc(p.detalle || motivo)}${!p.detalle && ayuda ? ' · ' + esc(ayuda) : ''}${ocupado ? ' …' : ''}</small></div>
        ${acciones}<button class="boton chico icono" title="${p.clase === 'rescatado' ? 'Quitar de la lista' : 'Omitir'}" data-accion="descartar" data-r="${esc(p.ruta)}">${ico('x')}</button></div>`;
    }).join('')}</div></div>`);
}

function menuTrabajo(b) {
  const t = E.trabajos.find(x => x.id === b.dataset.id);
  menu(b, [
    { ico: 'refrescar', texto: 'Comprobar ahora', hacer: () => api(t.estado === 'llena' ? 'trabajo/seguir' : 'trabajo/revisar', { id: t.id }).then(() => aviso('Comprobando…')) },
    { ico: 'restaurar', pc: true, texto: 'Restaurar en este PC…', hacer: () => restaurarDesde(t.nube, t.espejo) },
    { ico: 'nube', texto: 'Ver la copia en la nube', hacer: () => { location.hash = 'recuperar'; explorar(t.nube, t.espejo); } },
    { ico: 'papelera', texto: 'Ver eliminados y versiones', hacer: () => { location.hash = 'recuperar'; explorar(t.nube, t.historial); } },
    { ico: 'abrir', pc: true, texto: 'Abrir la carpeta', hacer: () => api('abrir', { ruta: t.origen }).catch(e => aviso(e.message, 'error')) },
    { ico: 'x', pc: true, texto: 'Dejar de proteger', peligro: true, hacer: async () => {
      if (await confirmar('Dejar de proteger', `Nidus dejará de copiar «${esc(tituloTrabajo(t))}». <b>Lo que ya está en la nube no se borra.</b>`, 'Dejar de proteger', true))
        api('trabajo/quitar', { id: t.id }).then(refrescar).catch(e => aviso(e.message, 'error'));
    } },
  ]);
}

const hastaManana = () => {       // a las 8:00; de madrugada, las de hoy
  const a = new Date(), d = new Date(a);
  if (a.getHours() >= 5) d.setDate(d.getDate() + 1);
  return Math.ceil((d.setHours(8, 0, 0, 0) - a) / 60000);
};
function elegirPausa() {
  const m = modal(`<h2>Pausar la copia</h2><p class="suave">Los cambios se guardan y se subirán al reanudar.</p>
    <div class="elegir">${[[30, '30 minutos'], [120, '2 horas'], [hastaManana(), 'Hasta mañana a las 8:00'], [-1, 'Hasta que la reanude']].map(([v, t]) => `<div class="opcion" data-m="${v}">${ico('pausa')}<b>${t}</b></div>`).join('')}</div>`);
  m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) { api('pausa', { minutos: +b.dataset.m }).then(refrescar); m.cerrar(); } });
}

/* ---------- informe en PDF (se guarda con «Imprimir → Guardar como PDF») */
async function informe() {
  try { NUBES = (await api('nubes')).nubes; } catch { /* sin nubes */ }
  const f = new Date().toLocaleString(LOC);
  const filas = E.trabajos.map(t => `<tr><td><b>${esc(tituloTrabajo(t))}</b><br><small>${esc(t.origen)}${t.solo.length ? '<br>' + t.solo.map(esc).join(', ') : ''}</small></td>
    <td>${esc(t.nube)} › ${esc(t.espejo)}<br><small>Eliminados: ${esc(t.historial)}</small></td><td>${esc(meta(t.estado)[2])}<br><small>Comprobado ${hace(t.ultimo_ok)}</small></td></tr>`).join('');
  const nubes = NUBES.map(n => `<tr><td><b>${esc(n.nombre)}</b> · ${esc(tipoNube(n))}</td><td colspan="2">${n.espacio && n.espacio.total ? `${tam(n.espacio.usado)} usados de ${tam(n.espacio.total)} · ${tam(n.espacio.libre)} libres` : '—'}</td></tr>`).join('');
  let omitidos = [];
  try { omitidos = (await api('omitidos')).lista; } catch { /* sin la lista */ }
  const omis = omitidos.map(p => `<li>${esc(p.ruta)} — ${(OMITIDO[p.clase] || OMITIDO.otro)[0]}${p.en_nube == null ? '' : p.en_nube ? ' · con copia en la nube' : ' · <b>sin copia en la nube</b>'}</li>`).join('');
  const probs = E.problemas.map(p => `<li>${esc(p.ruta)} — ${esc((PROB[p.clase] || PROB.otro)[0])}${p.detalle ? ' · ' + esc(p.detalle) : ''}</li>`).join('');
  $('#informe').innerHTML = `<h1>Informe de copia de seguridad</h1><p>${esc(E.equipo)} · ${esc(f)} · generado por Nidus</p>
    <h2>Lo que se protege</h2><table><tr><th>Qué</th><th>Dónde</th><th>Estado</th></tr>${filas || '<tr><td colspan="3">Nada todavía.</td></tr>'}</table>
    <h2>Nubes</h2><table>${nubes || '<tr><td>Sin nubes conectadas.</td></tr>'}</table>
    <h2>Archivos que necesitan atención</h2>${probs ? `<ul>${probs}</ul>` : '<p>Ninguno.</p>'}
    ${omis ? `<h2>Archivos omitidos: no se pueden copiar</h2><ul>${omis}</ul>` : ''}`;
  window.print();
}

/* ---------- selector de carpetas y archivos (local o en la nube) */
function explorarModal({ titulo, nube = '', ruta = '', archivos = false, carpetas = true }) {
  return new Promise(res => {
    const m = modal(`<h2>${esc(titulo)}</h2><div class="miga" data-r="miga"></div><div class="caja-lista" data-r="lista"></div>
      <div class="pie"><button class="boton" data-m="cancelar">Cancelar</button>${carpetas ? '<button class="boton primario" data-m="esta">Elegir esta carpeta</button>' : ''}</div>`, true);
    let actual = ruta, cargada = false, hecho = false, pedida;
    const fin = v => { hecho = true; m.cerrar(); res(v); };
    m.addEventListener('cerrado', () => { if (!hecho) res(null); });
    async function cargar(r) {
      const esta = pedida = {};
      cargada = false;
      $('[data-r=lista]', m).innerHTML = '<div class="vacio">Cargando…</div>';
      try {
        const d = nube ? { ruta: r, items: (await api('nube/ls?' + q({ nube, ruta: r }))).items } : await api('local?' + q({ ruta: r }));
        if (esta !== pedida) return;        // se entró en otra mientras tanto
        actual = d.ruta; cargada = nube ? true : !!d.ruta;
        const migas = nube ? [[nube, '']].concat(r ? r.split('/').map((p, i, a) => [p, a.slice(0, i + 1).join('/')]) : [])
          : [['Inicio', '']].concat(segmentos(d.ruta || ''));
        $('[data-r=miga]', m).innerHTML = migas.map(([n, v]) => `<a data-m="ir" data-ruta="${esc(v)}">${esc(n)}</a>`).join('<span>›</span>');
        const items = d.items.filter(i => i.dir || archivos);
        $('[data-r=lista]', m).innerHTML = items.length ? items.map(i => `<div class="item clic" data-m="${i.dir ? 'ir' : 'archivo'}" data-ruta="${esc(i.ruta)}">${ico(i.dir ? 'carpeta' : 'archivo')}<div class="nombre">${esc(i.nombre)}${i.tam != null && !i.dir ? `<small>${tam(i.tam)}</small>` : ''}</div></div>`).join('')
          : '<div class="vacio">Carpeta vacía</div>';
      } catch (e) { if (esta === pedida) $('[data-r=lista]', m).innerHTML = `<div class="vacio">${esc(e.message)}</div>`; }
    }
    m.addEventListener('click', e => {
      const b = e.target.closest('[data-m]'); if (!b) return;
      const a = b.dataset.m;
      if (a === 'cancelar') fin(null);
      else if (a === 'esta') cargada ? fin(actual) : aviso('Entra primero en una carpeta.');
      else if (a === 'ir') cargar(b.dataset.ruta);
      else if (a === 'archivo') fin(b.dataset.ruta);
    });
    cargar(ruta);
  });
}

/* Selección múltiple: discos, carpetas y archivos sueltos. */
function elegirVarios(previos = [], titulo = 'Elige qué proteger', texto = 'Marca discos, carpetas o archivos (puedes entrar en las carpetas y marcar en varias).', soloArchivos = false) {
  return new Promise(res => {
    const sel = new Set(previos);
    const m = modal(`<h2>${titulo}</h2><p class="suave">${texto}</p>
      <div class="miga" data-r="miga"></div><div class="caja-lista" data-r="lista"></div>
      <div class="pie"><span class="suave" data-r="cuenta" style="margin-right:auto"></span><button class="boton" data-m="cancelar">Cancelar</button><button class="boton primario" data-m="ok">Listo</button></div>`, true);
    let hecho = false;
    m.addEventListener('cerrado', () => { if (!hecho) res(null); });
    const cuenta = () => { $('[data-r=cuenta]', m).textContent = sel.size === 1 ? '1 elegido' : sel.size ? `${sel.size} elegidos` : ''; };
    let pedida;
    async function cargar(r) {
      const esta = pedida = {};
      $('[data-r=lista]', m).innerHTML = '<div class="vacio">Cargando…</div>';
      try {
        const d = await api('local?' + q({ ruta: r }));
        if (esta !== pedida) return;       // ya se pidió otra carpeta
        $('[data-r=miga]', m).innerHTML = [['Inicio', '']].concat(segmentos(d.ruta || '')).map(([n, v]) => `<a data-m="ir" data-ruta="${esc(v)}">${esc(n)}</a>`).join('<span>›</span>');
        $('[data-r=lista]', m).innerHTML = d.items.length ? d.items.map(i => `<div class="item">${soloArchivos && i.dir ? '' : `<label class="interruptor" style="transform:scale(.8)"><input type="checkbox" data-sel="${esc(i.ruta)}" ${sel.has(i.ruta) ? 'checked' : ''}><span></span></label>`}
          ${ico(i.dir ? (d.ruta ? 'carpeta' : 'disco') : 'archivo')}<div class="nombre ${i.dir ? 'clic' : ''}" ${i.dir ? `data-m="ir" data-ruta="${esc(i.ruta)}" style="cursor:pointer"` : ''}>${esc(i.nombre)}<small>${i.dir ? (d.ruta ? 'Carpeta · pulsa para entrar' : esc(i.ruta)) : tam(i.tam)}</small></div></div>`).join('')
          : '<div class="vacio">Carpeta vacía</div>';
      } catch (e) { if (esta === pedida) $('[data-r=lista]', m).innerHTML = `<div class="vacio">${esc(e.message)}</div>`; }
      cuenta();
    }
    m.addEventListener('change', e => { const c = e.target.closest('[data-sel]'); if (c) { c.checked ? sel.add(c.dataset.sel) : sel.delete(c.dataset.sel); cuenta(); } });
    m.addEventListener('click', e => {
      const b = e.target.closest('[data-m]'); if (!b) return;
      if (b.dataset.m === 'cancelar') m.cerrar();
      else if (b.dataset.m === 'ok') { hecho = true; m.cerrar(); res([...sel]); }
      else if (b.dataset.m === 'ir') cargar(b.dataset.ruta);
    });
    cargar('');
  });
}

/* ---------- PC nuevo: traer la copia del otro */
async function traerDeLaNube() {
  try { NUBES = (await api('nubes')).nubes; } catch (e) { return aviso(e.message, 'error'); }
  if (!NUBES.length) {
    if (!await conectarNube()) return;
    NUBES = (await api('nubes')).nubes;
  }
  const m = modal('<div class="vacio">Buscando tus copias en la nube…</div>', true), fallos = [];
  let hay = [];
  const buscar = async () => {
    fallos.length = 0;
    hay = (await Promise.all(NUBES.map(n => api('nube/copias?' + q({ nube: n.nombre })).then(r => r.copias).catch(e => { fallos.push(`${n.nombre}: ${e.message}`); return []; })))).flat();
    m.innerHTML = `<h2>¿Qué copia quieres traer?</h2><p class="suave">Estas son las copias completas que Nidus encuentra en tu nube. Traerlas no borra ni cambia nada allí.</p>
      ${hay.length ? `<div class="lista caja-lista">${hay.map((c, i) => `<div class="item clic" data-m="copia" data-i="${i}">${ico('nube')}<div class="nombre"><b>${esc(c.espejo)}</b><small>${esc(c.nube)}</small></div></div>`).join('')}</div>` : '<div class="vacio">No encuentro ninguna copia hecha con Nidus.</div>'}
      ${fallos.map(f => `<p class="nota">${esc(f)}</p>`).join('')}
      <div class="fila-botones"><button class="boton" data-m="conectar">+ Conectar otra nube</button><button class="boton" data-m="otra">Está en otra carpeta…</button></div>
      <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button></div>`;
  };
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    if (b.dataset.m === 'otra') { m.cerrar(); return A['restaurar-otra'](); }
    if (b.dataset.m === 'conectar') { if (await conectarNube()) { NUBES = (await api('nubes')).nubes; buscar(); } return; }
    if (b.dataset.m !== 'copia') return;
    const c = hay[b.dataset.i], en = await explorarModal({ titulo: '¿Dónde los dejamos en este PC?' });
    if (!en) return;
    // en un disco vacío, tal cual; en una carpeta con cosas, en una nueva, para no mezclarlas
    const suyos = (await api('local?' + q({ ruta: en })).catch(() => ({ items: [] }))).items.filter(i => !/^(lost\+found|System Volume Information|\$RECYCLE\.BIN)$/.test(i.nombre));
    const destino = suyos.length ? en.replace(/[\\/]$/, '') + (en.includes('\\') ? '\\' : '/') + 'Mis archivos' : en;
    if (!await confirmar('Traer mis archivos', `Se copiará <b>${esc(c.nube)} › ${esc(c.espejo)}</b> en <b>${esc(destino)}</b>. No se borra nada de lo que ya tengas ahí. Puede tardar bastante: si el PC se apaga, sigue solo al encenderlo.`, 'Traer')) return;
    try { await api('traer', { nube: c.nube, espejo: c.espejo, historial: c.historial, destino }); m.cerrar(); location.hash = 'inicio'; refrescar(); }
    catch (er) { aviso(er.message, 'error'); }
  });
  buscar();
}

/* ---------- asistente «Proteger» (`ya`: lo que se trajo de la nube, para seguir con la misma copia) */
async function asistente(ya) {
  const st = { paso: ya ? 3 : 1, sel: [], nube: ya ? ya.nube : '', grupos: ya ? [{ origen: ya.destino, solo: [], espejo: ya.espejo, historial: ya.historial }] : [], analisis: [], mio: !!ya };
  const m = modal('<div class="vacio">Cargando…</div>', true);
  let raices = [], vivo = null, turno = 0;
  try { raices = (await api('local?ruta=')).items.filter(r => r.ruta !== '/'); NUBES = (await api('nubes')).nubes; }
  catch (e) { m.cerrar(); return aviso(e.message, 'error'); }
  const cancelarAnalisis = (ids = st.analisis) => ids.forEach(id => id && api('analizar/cancelar', { id }).catch(() => {}));
  m.addEventListener('cerrado', () => { clearInterval(vivo); cancelarAnalisis(); });
  const pasos = () => `<div class="pasos">${[1, 2, 3].map(i => `<i class="${i <= st.paso ? 'hecho' : ''}"></i>`).join('')}</div>`;
  const esDisco = r => /^\/(media|mnt|run\/media|Volumes)\/|^[A-Z]:\\$/.test(r);

  function analisisHtml(i) {
    const a = E && E.analisis[st.analisis[i]];
    if (!a) return '<div class="cifras"><span>Preparando el cálculo…</span></div>';
    if (a.estado === 'calculando') return `<div class="barra indef"><i></i></div><div class="cifras"><span>Contando lo que hay en tu PC y lo que ya está en la nube… (${Math.round(Date.now() / 1000 - a.inicio)} s)</span></div>`;
    if (a.estado === 'error') return `<div class="nota">No se pudo calcular: ${esc(a.error)}. Puedes proteger igualmente: Nidus compara y sube solo lo que falta.</div>`;
    if (a.estado !== 'listo') return '';
    const l = a.local || { bytes: 0, count: 0 }, n = a.nube || { bytes: 0, count: 0 };
    const falta = Math.max(0, l.bytes - n.bytes), x = l.bytes ? Math.min(100, Math.round(100 * n.bytes / l.bytes)) : 100;
    const cabe = a.libre == null || falta <= a.libre;
    return `<div class="barra verde"><i style="width:${x}%"></i></div><div class="cifras">
      <span>En tu PC: <b>${tam(l.bytes)}</b> (${cifra(l.count)} archivos)</span><span>Ya en la nube: <b>${tam(n.bytes)}</b> (${cifra(n.count)})</span>
      <span>Falta subir: <b>≈ ${tam(falta)}</b></span></div>
      ${ya && n.count > l.count ? `<div class="nota">${ico('alerta')} Aquí faltan <b>${cifra(n.count - l.count)}</b> archivos que sí están en la nube. Si sigues, allí pasarán a «Eliminados y versiones» (no se borran).</div>`
        : n.bytes > 2 * l.bytes && n.count > 20 ? `<div class="nota">${ico('alerta')} En la nube hay bastante más que en tu PC. Lo que aquí falte pasará a «Eliminados y versiones». Si es un disco nuevo o vacío, descarga antes tu copia (Restaurar).</div>` : ''}
      ${a.libre != null ? `<div class="${cabe ? 'suave' : 'nota'}" style="font-size:13px;margin-top:4px">${cabe ? `${ico('check')} Cabe: quedan ${tam(a.libre)} libres en la nube.` : `${ico('alerta')} No cabe: faltan ${tam(falta - a.libre)} de espacio. Libera espacio o combina varias nubes (Nubes → Combinar).`}</div>` : ''}`;
  }

  async function pintarA() {
    if (st.paso === 1) {
      m.innerHTML = `<h2>¿Qué quieres proteger?</h2><p class="suave">Un disco o partición entera, carpetas o archivos sueltos. Puedes elegir varios.</p>${pasos()}
        <div class="elegir">${raices.map(r => `<div class="opcion ${st.sel.includes(r.ruta) ? 'elegido' : ''}" data-m="alternar" data-ruta="${esc(r.ruta)}">${ico(esDisco(r.ruta) ? 'disco' : 'carpeta')}<div><b>${esc(r.nombre)}</b><small>${esc(r.ruta)}</small></div></div>`).join('')}</div>
        <div class="fila-botones"><button class="boton" data-m="varios">${ico('carpeta')}Elegir carpetas o archivos…</button></div>
        ${st.sel.length ? `<div class="lista caja-lista">${st.sel.map(r => `<div class="item">${ico('check')}<div class="nombre seleccionable">${esc(r)}</div><button class="boton chico icono" data-m="quitar" data-ruta="${esc(r)}">${ico('x')}</button></div>`).join('')}</div>` : ''}
        <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="sig" ${st.sel.length ? '' : 'disabled'}>Siguiente</button></div>`;
    } else if (st.paso === 2) {
      m.innerHTML = `<h2>¿En qué nube lo guardamos?</h2><p class="suave">Puedes usar una nube combinada para sumar espacio.</p>${pasos()}
        ${NUBES.length ? `<div class="lista caja-lista">${NUBES.map(n => `<div class="item clic ${st.nube === n.nombre ? 'elegido' : ''}" data-m="nube" data-n="${esc(n.nombre)}">${avatar(n)}<div class="nombre"><b>${esc(n.nombre)}</b><small>${esc(tipoNube(n))}${n.estado === 'reconectar' ? ' · hay que reconectarla' : n.espacio && n.espacio.libre != null ? ' · ' + `${tam(n.espacio.libre)} libres` : ''}</small></div>${st.nube === n.nombre ? ico('check') : ''}</div>`).join('')}</div>`
          : '<div class="vacio">Aún no has conectado ninguna nube.</div>'}
        ${(NUBES.find(n => n.nombre === st.nube) || {}).estado === 'reconectar' ? `<p class="nota">La sesión de «${esc(st.nube)}» caducó: reconéctala para que Nidus pueda comparar y subir. <a data-m="reconectar">Reconectar ahora</a></p>` : ''}
        <div class="fila-botones"><button class="boton" data-m="conectar">+ Conectar una nube</button></div>
        <div class="pie"><button class="boton" data-m="atras">Atrás</button><button class="boton primario" data-m="sig" ${st.nube ? '' : 'disabled'}>Siguiente</button></div>`;
    } else {
      const duda = st.grupos.find(g => g.ya_hay), falta = duda && !st.mio;
      m.innerHTML = `<h2>Revisa y empieza</h2><p class="suave">Nidus compara con lo que ya haya en la nube y sube solo lo que falta: nada se repite ni se pierde.</p>${pasos()}
        ${duda ? `<div class="nota"><b>En «${esc(st.nube)}» ya hay una copia en ${esc(duda.espejo)}. ¿De qué PC es?</b>
          <p>Si es de otro PC y sigues aquí, los dos se mezclarían.</p>
          <div class="fila-botones"><button class="boton chico ${st.mio ? 'primario' : ''}" data-m="mio" aria-pressed="${st.mio}">${st.mio ? ico('check') : ''}De este: seguir donde quedó</button>
            <button class="boton chico" data-m="otro">De otro: guardar este aparte</button></div></div>` : ''}
        ${st.grupos.map((g, i) => `<div class="tarjeta" style="margin-bottom:12px;box-shadow:none">
          <div class="t-titulo">${ico(g.solo.length ? 'carpeta' : esDisco(g.origen) ? 'disco' : 'carpeta')} ${esc(g.solo.length ? (g.solo.length <= 3 ? g.solo.join(', ') : g.solo.length + ' elementos') : nombreDe(g.origen))}</div>
          <div class="t-ruta">${esc(g.origen)}</div>
          <div class="t-destino">${ico('nube')} Copia exacta: ${esc(st.nube)} › ${esc(g.espejo)}</div>
          <div class="t-destino">${ico('papelera')} Eliminados y versiones: ${esc(st.nube)} › ${esc(g.historial)}</div>
          <div data-analisis="${i}">${analisisHtml(i)}</div>
          <details><summary>Cambiar las carpetas de la nube</summary><p></p>
            <label class="campo">Copia exacta<input data-espejo="${i}" value="${esc(g.espejo)}"></label>
            <label class="campo">Eliminados y versiones<input data-historial="${i}" value="${esc(g.historial)}"></label></details></div>`).join('')}
        ${ya ? `<div class="nota">${ico('alerta')} <b>¿El PC de antes sigue usando Nidus?</b> Quita allí este respaldo primero: si no, los dos cambiarían la misma copia.</div>` : ''}
        <p class="suave">No hace falta esperar al cálculo. La primera copia trabaja despacio y con prioridad baja para que no notes nada. Los enlaces simbólicos no se copian: protege también la carpeta a la que llevan.</p>
        <div class="pie">${ya ? '<button class="boton" data-m="cerrar">Cancelar</button>' : '<button class="boton" data-m="atras">Atrás</button>'}<button class="boton primario" data-m="crear" ${falta ? 'disabled' : ''}>${ico('check')}Proteger</button></div>`;
    }
  }
  vivo = setInterval(() => { if (st.paso === 3) st.grupos.forEach((g, i) => { const d = $(`[data-analisis="${i}"]`, m); if (d) d.innerHTML = analisisHtml(i); }); }, 1500);

  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b || b.disabled) return;
    const a = b.dataset.m, mio = ++turno, sigue = () => mio === turno && m.isConnected;
    if (a === 'cerrar') return m.cerrar();
    if (a === 'alternar') { const r = b.dataset.ruta; st.sel = st.sel.includes(r) ? st.sel.filter(x => x !== r) : [...st.sel, r]; }
    if (a === 'quitar') st.sel = st.sel.filter(x => x !== b.dataset.ruta);
    if (a === 'varios') { const r = await elegirVarios(st.sel); if (r) st.sel = r; }
    if (a === 'nube') st.nube = b.dataset.n;
    if (a === 'reconectar') reconectar(st.nube, async () => { NUBES = (await api('nubes')).nubes; if (m.isConnected && st.paso === 2) pintarA(); });
    if (a === 'conectar') { const n = await conectarNube(); if (n) { NUBES = (await api('nubes')).nubes; st.nube = n; } }
    if (a === 'atras') { if (st.paso === 3) { cancelarAnalisis(); st.analisis = []; } st.paso--; }
    if (a === 'mio') { st.mio = true; st.grupos.forEach((g, i) => { g.espejo = $(`[data-espejo="${i}"]`, m).value; g.historial = $(`[data-historial="${i}"]`, m).value; }); }
    if (a === 'sig' || a === 'otro') {
      if (st.paso === 2 || a === 'otro') {
        b.disabled = true;
        try {
          const nube = st.nube, { grupos } = await api('seleccion/plan', { items: st.sel, nube, aparte: a === 'otro' });
          if (!sigue()) return;             // mientras tanto cerró, volvió atrás o eligió otra nube
          const ids = await Promise.all(grupos.map(g => api('analizar', { origen: g.origen, solo: g.solo, nube, espejo: g.espejo }).then(r => r.id).catch(() => null)));
          if (!sigue()) return cancelarAnalisis(ids);
          cancelarAnalisis(); st.grupos = grupos; st.analisis = ids; st.mio = false;
        } catch (er) { if (!sigue()) return; b.disabled = false; return aviso(er.message, 'error'); }
      }
      st.paso = Math.min(3, st.paso + 1);
    }
    if (a === 'crear') {
      const pie = $$('.pie button', m), lista = st.grupos.map((g, i) => ({ origen: g.origen, solo: g.solo, nube: st.nube, espejo: $(`[data-espejo="${i}"]`, m).value, historial: $(`[data-historial="${i}"]`, m).value }));
      pie.forEach(x => { x.disabled = true; });         // «Atrás» a mitad dejaría unas protegidas y otras no
      let hechos = 0;
      for (const g of lista) {
        try { await api('trabajo/crear', g); hechos++; } catch (er) { aviso(`${nombreDe(g.origen)}: ${er.message}`, 'error'); }
      }
      if (hechos) { m.cerrar(); aviso('¡Listo! Nidus ya está protegiendo tus archivos.', 'ok'); refrescar(); } else pie.forEach(x => { x.disabled = false; });
      return;
    }
    pintarA();
  });
  pintarA();
  if (ya) st.analisis = [await api('analizar', { origen: ya.destino, solo: [], nube: ya.nube, espejo: ya.espejo }).then(r => r.id).catch(() => null)];
}

/* ---------- nubes */
const PROV = [
  { t: 'drive', n: 'Google Drive', c: '#1a73e8', l: 'G', oauth: true, mas: 'https://one.google.com/about/plans', nombre: 'gdrive', params: { scope: 'drive' } },
  { t: 'onedrive', n: 'OneDrive', c: '#0364b8', l: 'O', oauth: true, mas: 'https://www.microsoft.com/microsoft-365/onedrive/compare-onedrive-plans', nombre: 'onedrive' },
  { t: 'dropbox', n: 'Dropbox', c: '#0061fe', l: 'D', oauth: true, mas: 'https://www.dropbox.com/plans', nombre: 'dropbox' },
  { t: 'box', n: 'Box', c: '#0061d5', l: 'B', oauth: true, nombre: 'box' },
  { t: 'pcloud', n: 'pCloud', c: '#0b7c88', l: 'P', oauth: true, mas: 'https://www.pcloud.com/cloud-storage-pricing-plans.html', nombre: 'pcloud' },
  { t: 'yandex', n: 'Yandex Disk', c: '#d3300f', l: 'Y', oauth: true, mas: 'https://360.yandex.com/premium-plans/', nombre: 'yandex' },
  { t: 'mega', n: 'MEGA', c: '#d9272e', l: 'M', mas: 'https://mega.io/pricing', nombre: 'mega', campos: [['user', 'Correo'], ['pass', 'Contraseña', 'password']] },
  { t: 'protondrive', n: 'Proton Drive', c: '#6d4aff', l: 'P', mas: 'https://proton.me/drive/pricing', nombre: 'proton', campos: [['username', 'Usuario'], ['password', 'Contraseña', 'password'], ['2fa', 'Código 2FA (si lo usas)']] },
  { t: 'koofr', n: 'Koofr', c: '#1f7a45', l: 'K', mas: 'https://koofr.eu/pricing/', nombre: 'koofr', campos: [['user', 'Correo'], ['password', 'Contraseña de aplicación', 'password']] },
  { t: 'webdav', n: 'Nextcloud / WebDAV', c: '#0072b1', l: 'N', nombre: 'nextcloud', params: { vendor: 'nextcloud' }, campos: [['url', 'Dirección WebDAV (https://…/remote.php/dav/files/usuario)'], ['user', 'Usuario'], ['pass', 'Contraseña', 'password']] },
  { t: 'ftp', n: 'Servidor FTP', c: '#64748b', l: 'FTP', nombre: 'ftp', campos: [['host', 'Servidor'], ['port', 'Puerto', 'text', '21'], ['user', 'Usuario'], ['pass', 'Contraseña', 'password']] },
  { t: 'sftp', n: 'SFTP / SSH', c: '#475569', l: 'SSH', nombre: 'sftp', campos: [['host', 'Servidor'], ['port', 'Puerto', 'text', '22'], ['user', 'Usuario'], ['pass', 'Contraseña', 'password']] },
  { t: 'smb', n: 'Carpeta de red (SMB)', c: '#334155', l: 'SMB', nombre: 'red', campos: [['host', 'Servidor'], ['user', 'Usuario'], ['pass', 'Contraseña', 'password']] },
  { t: '', n: 'Otro servicio', c: '#64748b', l: '+', otro: true },
];
const provDe = n => PROV.find(p => p.t && p.t === n.tipo);
const tipoNube = n => n.tipo === 'union' ? 'Combinada: ' + (n.partes || []).join(' + ') : n.tipo === 'crypt' ? 'Cifrada, dentro de ' + (n.partes || []).join('') : (provDe(n) || {}).n || n.tipo;
const avatar = n => { const p = n.tipo === 'union' ? { c: '#0b7d57', l: '∑' } : n.tipo === 'crypt' ? { c: '#4338ca', l: '✱' } : provDe(n) || { c: '#64748b', l: (n.tipo || '?')[0].toUpperCase() }; return `<span class="avatar" style="background:${p.c}">${esc(p.l)}</span>`; };
const nombreLibre = base => { let n = base, i = 2; while (NUBES.some(x => x.nombre === n)) n = base + i++; return n; };

const GOOGLE = 'https://console.cloud.google.com/';
const PASOS_GOOGLE = [
  ['projectcreate', 'Crea un proyecto', 'Ponle cualquier nombre. Usa la misma cuenta de Google de tu Drive.'],
  ['apis/library/drive.googleapis.com', 'Activa «Google Drive API»', 'Hazlo en ese mismo proyecto.'],
  ['auth/overview', 'Configura la pantalla de permisos', 'Pulsa «Comenzar», ponle un nombre y tu correo, y elige el público <b>Externo</b>.'],
  ['auth/audience', 'Pulsa «Publicar la app»', 'Está en «Público». Si la dejas en pruebas, Google cortará la conexión cada 7 días.'],
  ['auth/clients', 'Crea un cliente', 'De tipo <b>App de escritorio</b>. Copia aquí abajo su ID y su secreto.'],
];
const claveGoogle = () => `<ol class="pasos-qr">${PASOS_GOOGLE.map(([r, t, d]) => `<li><a data-m="url" data-url="${GOOGLE}${r}">${t}</a>. ${d}</li>`).join('')}</ol>
  <label class="campo">ID de cliente<input data-k="client_id" autocomplete="off" spellcheck="false" placeholder="…apps.googleusercontent.com"></label>
  <label class="campo">Secreto del cliente<input data-k="client_secret" type="password" autocomplete="off" placeholder="GOCSPX-…"></label>
  <p class="suave">Al autorizar, Google dirá que no ha verificado la app: es la tuya. Pulsa «Configuración avanzada» y continúa.</p>`;
/* Cómo acabó de conectarse una nube: igual de claro si sale bien que si no */
const resultado = (bien, titulo, texto) => `<div class="final" role="status"><div class="circulo tono-${bien ? 'ok' : 'error'}">${ico(bien ? 'check' : 'x')}</div><h2>${titulo}</h2><p class="suave">${texto}</p></div>`;
function conectada(m, nombre, nueva) {
  m.innerHTML = resultado(true, `«${esc(nombre)}» está conectada`, nueva ? 'Ya puedes guardar en ella la copia de tus archivos.' : 'La copia sigue sola, por donde iba.')
    + '<div class="pie centro"><button class="boton primario" data-m="cerrar">Listo</button></div>';
  $('[data-m=cerrar]', m).focus();
}
const abrirEnlaces = m => m.addEventListener('click', e => { const b = e.target.closest('[data-m=url]'); if (b) api('abrir', { ruta: b.dataset.url }); });

// Pide autorizar una nube y espera el resultado de ESTE intento: el de uno anterior puede seguir en el estado de Nidus
async function autorizar(m, nombre, ruta, datos, alTerminar) {
  const hueco = $('[data-r=espera]', m), intento = await api(ruta, datos);
  let esperando = true;
  const pintarE = () => {
    if (!esperando) return;
    let o = (E && E.oauth[nombre]) || intento;
    if (o.inicio < intento.inicio) o = intento;
    else if (o.inicio > intento.inicio) o = { estado: 'error', error: 'Se empezó otra autorización.' };
    if (o.estado !== 'esperando') { esperando = false; clearInterval(t); }
    if (o.estado === 'ok') { alTerminar(nombre); conectada(m, nombre, ruta === 'nube/conectar'); return; }
    if (o.estado === 'error') {
      hueco.innerHTML = resultado(false, 'No se ha conectado', esc(o.error));
      const b = $('[data-m=ir]', m); if (b) { b.hidden = b.disabled = false; b.textContent = 'Intentar de nuevo'; b.focus(); hueco.scrollIntoView({ block: 'nearest' }); }
      return;
    }
    hueco.innerHTML = `<div class="barra indef"><i></i></div><p>Se ha abierto tu navegador: inicia sesión y pulsa <b>Permitir</b>. Esta ventana se actualizará sola.</p>
      ${o.url ? `<p class="suave">¿No se abrió? <a data-m="url" data-url="${esc(o.url)}">Abrir la página de autorización</a></p>` : ''}`;
  };
  const t = setInterval(() => { refrescar().then(pintarE); }, 1500);
  m.dejar = () => { clearInterval(t); if (esperando) { esperando = false; api('nube/cancelar', {}).catch(() => {}); } };
  m.addEventListener('cerrado', m.dejar);
  if (hueco.isConnected) pintarE(); else m.dejar();   // cerró o volvió atrás antes de que Nidus contestara
}

function reconectar(nombre, alTerminar = cargarNubes) {
  const propia = (NUBES.find(n => n.nombre === nombre) || {}).clave === 'propia';
  const m = modal(`<h2>Reconectar «${esc(nombre)}»</h2><div data-r="espera"></div>
    ${propia ? `<p class="suave">¿Te lo pide cada semana? Tu app de Google está en pruebas: <a data-m="url" data-url="${GOOGLE}auth/audience">pulsa «Publicar la app»</a> y vuelve a conectar.</p>` : ''}
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="ir" hidden>Intentar de nuevo</button></div>`);
  const empezar = () => { $('[data-m=ir]', m).hidden = true; autorizar(m, nombre, 'nube/reconectar', { nombre }, () => { refrescar(); alTerminar(); }).catch(e => { m.cerrar(); aviso(e.message, 'error'); }); };
  abrirEnlaces(m);
  m.addEventListener('click', e => { if (e.target.closest('[data-m=cerrar]')) m.cerrar(); else if (e.target.closest('[data-m=ir]')) empezar(); });
  empezar();
}

function cambiarClave(nombre) {
  const m = modal(`<h2>Clave propia para «${esc(nombre)}»</h2>
    <p>Google va a apagar la clave que comparten todas las apps que usan rclone, como Nidus. Con la tuya, que es gratis, la copia no se corta y suele ir más rápida. Mientras lo haces, todo sigue como está.</p>
    ${claveGoogle()}<div data-r="espera"></div>
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="ir">Guardar y autorizar</button></div>`, true);
  abrirEnlaces(m);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    if (b.dataset.m !== 'ir') return;
    b.disabled = true; b.textContent = 'Esperando…';
    try {
      await autorizar(m, nombre, 'nube/clave', { nombre, id: $('[data-k=client_id]', m).value.trim(), secreto: $('[data-k=client_secret]', m).value.trim() },
        () => { refrescar(); cargarNubes(); });
    } catch (er) { b.disabled = false; b.textContent = 'Guardar y autorizar'; aviso(er.message, 'error'); }
  });
}

function conectarNube() {
  return new Promise(res => {
    const m = modal('', true);
    let hecho = null;
    m.addEventListener('cerrado', () => res(hecho));
    abrirEnlaces(m);
    const fin = n => { hecho = n; cargarNubes(); };
    const inicio = () => {
      m.innerHTML = `<h2>Conectar una nube</h2><p class="suave">Elige tu servicio. Tus contraseñas se guardan solo en este PC, en un archivo que solo puede abrir tu usuario.</p>
        <div class="proveedores">${PROV.map((p, i) => `<div class="proveedor" data-m="prov" data-i="${i}"><span class="avatar" style="background:${p.c}">${esc(p.l)}</span>${esc(p.n)}</div>`).join('')}</div>
        <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button></div>`;
    };
    async function elegir(p) {
      let tipos = [];
      if (p.otro) try { tipos = (await api('tipos')).tipos; } catch (e) { return aviso(e.message, 'error'); }
      m.innerHTML = `<h2>${esc(p.n)}</h2>
        <label class="campo">Nombre para reconocerla<input id="c-nombre" value="${esc(nombreLibre(p.nombre || 'nube'))}"></label>
        ${p.otro ? `<label class="campo">Servicio<select id="c-tipo">${tipos.map(t => `<option value="${esc(t.tipo)}">${esc(t.descripcion)} (${esc(t.tipo)})</option>`).join('')}</select></label>
          <label class="campo">Parámetros (uno por línea: clave=valor)<textarea id="c-params" rows="4" placeholder="host=ejemplo.com&#10;user=yo"></textarea></label>
          <label class="ajuste"><span>Se autoriza en el navegador (Google, Microsoft…)</span><span class="interruptor"><input type="checkbox" id="c-oauth"><span></span></span></label>` : ''}
        ${(p.campos || []).map(([k, t, tipo, def]) => `<label class="campo">${esc(t)}<input data-k="${k}" type="${tipo || 'text'}" value="${esc(def || '')}"></label>`).join('')}
        ${p.t === 'drive' ? `<details open><summary>Tu clave de Google (muy recomendable)</summary><p class="suave">Google va a apagar la que comparten todas las apps que usan rclone. Puedes dejarlo en blanco, pero la copia se cortaría ese día.</p>${claveGoogle()}</details>` : ''}
        ${p.oauth ? '<p class="suave">Al pulsar «Conectar» se abrirá tu navegador para que inicies sesión y des permiso. Nidus nunca ve tu contraseña.</p>' : ''}
        <div data-r="espera"></div>
        <div class="pie"><button class="boton" data-m="volver">Atrás</button><button class="boton primario" data-m="ir">Conectar</button></div>`;
      m.prov = p;
    }
    m.addEventListener('click', async e => {
      const b = e.target.closest('[data-m]'); if (!b) return;
      const a = b.dataset.m;
      if (a === 'cerrar') return m.cerrar();
      if (a === 'volver') { if (m.dejar) m.dejar(); return inicio(); }
      if (a === 'prov') return elegir(PROV[b.dataset.i]);
      if (a !== 'ir') return;
      const p = m.prov, nombre = $('#c-nombre', m).value.trim();
      const params = { ...(p.params || {}) };
      $$('[data-k]', m).forEach(i => { params[i.dataset.k] = i.value; });
      let tipo = p.t, oauth = !!p.oauth;
      if (p.otro) {
        tipo = $('#c-tipo', m).value; oauth = $('#c-oauth', m).checked;
        $('#c-params', m).value.split('\n').forEach(l => { const [k, ...v] = l.split('='); if (k.trim() && v.length) params[k.trim()] = v.join('=').trim(); });
      }
      b.disabled = true; b.textContent = 'Conectando…';
      try {
        const datos = { nombre, tipo, params, oauth };
        if (oauth) await autorizar(m, nombre, 'nube/conectar', datos, fin);
        else { await api('nube/conectar', datos); fin(nombre); conectada(m, nombre, true); }
      } catch (er) { b.disabled = false; b.textContent = 'Conectar'; aviso(er.message, 'error'); }
    });
    inicio();
  });
}

/* Nube llena (o casi): las salidas. Las dos nubes pasan a ser una y la copia sigue en las mismas carpetas */
const debajo = n => !n ? [] : (n.partes || []).length ? n.partes.flatMap(p => debajo(NUBES.find(x => x.nombre === p))) : [n];
async function darSitio(nube) {
  try { NUBES = (await api('nubes')).nubes; } catch (e) { return aviso(e.message, 'error'); }
  const llena = E.trabajos.some(t => t.nube === nube && t.estado === 'llena'), suyas = debajo(NUBES.find(n => n.nombre === nube));
  const m = modal(`<h2>${llena ? `«${esc(nube)}» está llena` : `Más espacio para «${esc(nube)}»`}</h2>
    <p class="suave">${llena ? 'La copia está en pausa y no se pierde nada: lo subido sigue a salvo y lo que cambies queda apuntado. ' : ''}Elige lo que te venga mejor:</p><div data-r="salidas"></div>
    <div class="pie"><button class="boton" data-m="cerrar">${llena ? 'Ahora no' : 'Cerrar'}</button>${llena ? '<button class="boton" data-m="seguir">Ya hay sitio: comprobar ahora</button>' : ''}</div>`);
  const pintar = () => {
    const libres = NUBES.filter(n => n.tipo !== 'crypt' && n.tipo !== 'union' && !suyas.some(s => s.nombre === n.nombre));
    $('[data-r=salidas]', m).innerHTML = `<div class="salida">${ico('nube')}<div><b>Añadir otra nube</b><p class="suave">Nidus usará las dos como si fueran una. No se sube nada otra vez: lo que ya tienes se queda donde está y lo nuevo va a la que tenga más sitio.</p>
        <div class="fila-botones">${libres.map(n => `<button class="boton chico" data-m="sumar" data-n="${esc(n.nombre)}">Usar «${esc(n.nombre)}»</button>`).join('')}<button class="boton chico primario" data-m="nueva">Conectar otra nube</button></div></div></div>
      <div class="salida">${ico('subir')}<div><b>Comprar más espacio</b><p class="suave">En la web de tu nube. Nidus mira cada diez minutos si ya hay sitio y sigue solo.</p>
        <div class="fila-botones">${suyas.filter(s => (provDe(s) || {}).mas).map(s => `<button class="boton chico" data-m="url" data-url="${provDe(s).mas}">Ver los planes de ${esc(provDe(s).n)}</button>`).join('')}</div></div></div>
      <div class="salida">${ico('papelera')}<div><b>Liberar sitio</b><p class="suave">Vacía la papelera de tu nube: lo borrado sigue ocupando hasta entonces. También puedes borrar en su web lo que ya no quieras de «Respaldo PC», donde están las versiones anteriores.</p></div></div>`;
  };
  const sumar = async (otra, b) => {
    $$('button', m).forEach(x => { x.disabled = true; });
    if (b) b.textContent = 'Juntándolas…';
    try {
      const r = await api('nube/ampliar', { nombre: nube, otra });
      m.innerHTML = resultado(true, 'Ya tienes más espacio', `${llena ? 'La copia sigue sola. ' : ''}«${esc(nube)}» y «${esc(otra)}» funcionan ahora como una sola nube${r.nube === nube ? '' : `, «${esc(r.nube)}»`}. Tu copia está repartida entre las dos: no quites ninguna.`)
        + '<div class="pie centro"><button class="boton primario" data-m="cerrar">Listo</button></div>';
      $('[data-m=cerrar]', m).focus(); refrescar(); cargarNubes();
    } catch (e) { $$('button', m).forEach(x => { x.disabled = false; }); pintar(); aviso(e.message, 'error'); }
  };
  abrirEnlaces(m);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'), a = b && b.dataset.m;
    if (a === 'cerrar') m.cerrar();
    else if (a === 'seguir') { m.cerrar(); A.seguir(); }
    else if (a === 'sumar') sumar(b.dataset.n, b);
    else if (a === 'nueva') { const n = await conectarNube(); if (n && m.isConnected) { NUBES = (await api('nubes')).nubes; pintar(); sumar(n, $(`[data-n="${CSS.escape(n)}"]`, m)); } }
  });
  pintar();
}

async function cargarNubes(medir = true) {
  try { NUBES = (await api('nubes')).nubes; }
  catch (e) { return pon($('#lista-nubes'), `<div class="tarjeta vacio">${esc(e.message)}</div>`); }
  pintarNubes();
  if (medir) {
    const viejas = NUBES.filter(n => !n.espacio || Date.now() / 1000 - n.espacio.hora > 600);
    viejas.forEach(n => api('nube/espacio', { nombre: n.nombre }).catch(() => {}));
    if (viejas.length) [3000, 9000, 20000].forEach(ms => setTimeout(() => cargarNubes(false), ms));
  }
}

function pintarNubes() {
  if (!NUBES.length) return pon($('#lista-nubes'), `<div class="tarjeta vacio">${ico('nube')}<div>Aún no hay nubes conectadas.</div></div>`);
  pon($('#lista-nubes'), NUBES.map(n => {
    const s = n.espacio || {}, x = s.total ? Math.round(100 * s.usado / s.total) : null;
    const espacio = n.estado === 'reconectar' ? '<div class="nota">La sesión con esta nube caducó. Pulsa «Reconectar» para autorizarla de nuevo; tus archivos siguen ahí.</div>'
      : s.error ? `<div class="nota">No se pudo consultar: ${esc(s.error.slice(0, 120))}</div>`
      : s.total ? `<div class="barra verde"><i style="width:${x}%"></i></div><div class="cifras"><span>${tam(s.usado)} de ${tam(s.total)}</span><span><b>${tam(s.libre)} libres</b></span></div>`
      : `<div class="cifras"><span>${s.hora ? 'Este servicio no informa del espacio' : 'Midiendo espacio…'}</span></div>`;
    const llena = E.trabajos.some(t => t.nube === n.nombre && t.estado === 'llena'), poco = llena || (x >= 90 && E.trabajos.some(t => t.nube === n.nombre));
    const clave = n.clave !== 'compartida' ? '' : `<div class="nota solo-pc">Google va a apagar la clave compartida que usa esta nube. Pon la tuya, gratis, para que la copia no se corte.</div>`;
    return `<div class="tarjeta nube"><div class="cab">${avatar(n)}<div class="nombre"><b>${esc(n.nombre)}</b><div class="suave">${esc(tipoNube(n))}</div></div>
      ${n.estado === 'reconectar' ? '<span class="pill tono-error">Reconectar</span>' : llena ? '<span class="pill tono-aviso">Llena</span>' : ''}</div>${espacio}${clave}
      <div class="fila-botones" style="margin:0">${poco ? `<button class="boton chico primario" data-accion="dar-sitio" data-nube="${esc(n.nombre)}">Conseguir más espacio</button>` : ''}<button class="boton chico" data-accion="nube-explorar" data-n="${esc(n.nombre)}">Explorar</button>
      ${clave ? `<button class="boton chico primario solo-pc" data-accion="nube-clave" data-n="${esc(n.nombre)}">Poner mi clave</button>` : ''}
      ${provDe(n) && provDe(n).oauth ? `<button class="boton chico" data-accion="reconectar" data-nube="${esc(n.nombre)}">Reconectar</button>` : ''}
      ${n.tipo === 'crypt' ? `<button class="boton chico solo-pc" data-accion="nube-ver-clave" data-n="${esc(n.nombre)}">Ver su clave</button>` : ''}
      <button class="boton chico peligro" data-accion="nube-quitar" data-n="${esc(n.nombre)}">Quitar</button></div></div>`;
  }).join(''));
}

function combinar() {
  const simples = NUBES.filter(n => n.tipo !== 'union');
  if (simples.length < 2) return aviso('Conecta al menos dos nubes para combinarlas.', 'error');
  const m = modal(`<h2>Combinar nubes</h2><p class="suave">Elige las nubes que quieres unir. Verás una sola nube con la suma de su espacio; cada archivo nuevo irá a la que tenga más sitio libre.</p>
    <div class="lista">${simples.map(n => `<label class="item clic">${avatar(n)}<div class="nombre"><b>${esc(n.nombre)}</b><small>${esc(tipoNube(n))}</small></div><span class="interruptor"><input type="checkbox" value="${esc(n.nombre)}"><span></span></span></label>`).join('')}</div>
    <label class="campo" style="margin-top:14px">Nombre de la nube combinada<input id="u-nombre" value="${esc(nombreLibre('combinada'))}"></label>
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="ok">Combinar</button></div>`);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    try {
      await api('nube/combinar', { nombre: $('#u-nombre', m).value.trim(), partes: $$('input[type=checkbox]:checked', m).map(i => i.value) });
      m.cerrar(); aviso('Nubes combinadas', 'ok'); cargarNubes();
    } catch (er) { aviso(er.message, 'error'); }
  });
}

function claveCifrada(clave, nueva) {
  const m = modal(`<h2>${nueva ? 'Guarda esta clave' : 'Clave de la copia cifrada'}</h2>
    <p>Sin ella nadie puede leer tu copia, <b>tampoco tú</b>. Si este PC se pierde, es lo único que la abre. Guárdala fuera de él: en un gestor de contraseñas o en papel.</p>
    <div class="codigo seleccionable" style="font-size:16px;text-align:center">${esc(clave)}</div>
    <div class="pie"><button class="boton" data-m="copiar">Copiar</button><button class="boton primario" data-m="cerrar">${nueva ? 'Ya la he guardado' : 'Cerrar'}</button></div>`);
  m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) b.dataset.m === 'copiar' ? copiar(clave) : m.cerrar(); });
}

function cifrar() {
  const bases = NUBES.filter(n => n.tipo !== 'crypt');
  if (!bases.length) return aviso('Conecta antes una nube.', 'error');
  const m = modal(`<h2>Nube cifrada</h2><p class="suave">Todo se cifra en este PC antes de subir: ni el servicio ni quien entre en tu cuenta puede leer los archivos ni sus nombres. Ocupa una carpeta de tu nube, y después la eliges como destino de una copia.</p>
    <label class="campo">Dentro de<select id="c-base">${bases.map(n => `<option value="${esc(n.nombre)}">${esc(n.nombre)} · ${esc(tipoNube(n))}</option>`).join('')}</select></label>
    <label class="campo">Nombre<input id="c-nombre" value="${esc(nombreLibre('cifrada'))}"></label>
    <details><summary>Ya tengo una copia cifrada y quiero abrirla aquí</summary>
      <label class="campo">Su clave<input id="c-clave" autocomplete="off" spellcheck="false"></label>
      <label class="campo">Segunda contraseña<input id="c-sal" type="password" autocomplete="off" placeholder="Solo si la creaste con rclone"></label></details>
    <p class="suave">Lo que ya subiste sin cifrar sigue como está. Para cifrarlo hay que hacer una copia nueva en esta nube, que sube todo otra vez, y borrar después la antigua.</p>
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="ok">Continuar</button></div>`);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    const clave = $('#c-clave', m).value.trim();
    b.disabled = true; b.textContent = 'Un momento…';
    try {
      const r = await api('nube/cifrar', { nombre: $('#c-nombre', m).value.trim(), base: $('#c-base', m).value, clave, sal: $('#c-sal', m).value });
      m.cerrar(); cargarNubes();
      if (clave) aviso('Copia cifrada abierta', 'ok'); else claveCifrada(r.clave, true);
    } catch (er) { b.disabled = false; b.textContent = 'Continuar'; aviso(er.message, 'error'); }
  });
}

/* ---------- recuperar */
const EXP = { nube: '', ruta: '', items: [], sel: new Set() };
async function cargarRecuperar() {
  let fallo = '';
  try { NUBES = (await api('nubes')).nubes; } catch (e) { fallo = e.message; }
  if (!ES_MOVIL) pon($('#lista-restaurar'), `<div class="lista">${(E ? E.trabajos : []).map(t => `<div class="item">${ico('nube')}<div class="nombre"><b>${esc(tituloTrabajo(t))}</b><small>${esc(t.nube)} › ${esc(t.espejo)}</small></div>
      <button class="boton chico primario" data-accion="restaurar" data-n="${esc(t.nube)}" data-r="${esc(t.espejo)}">Restaurar…</button></div>`).join('')}
    </div><div class="fila-botones"><button class="boton" data-accion="restaurar-otra">${ico('nube')}Elegir otra carpeta de la nube…</button>${E && E.traer ? '' : `<button class="boton" data-accion="traer">${ico('bajar')}Traer la copia de otro PC</button>`}</div>`);
  if (!EXP.nube && NUBES.length) EXP.nube = NUBES[0].nombre;
  if (EXP.nube) explorar(EXP.nube, EXP.ruta); else pon($('#explorador'), fallo ? `<div class="vacio">${esc(fallo)}</div>` : `<div class="vacio">${ES_MOVIL ? 'Conecta una nube en el PC para explorarla.' : 'Conecta una nube para explorarla.'}</div>`);
}

async function restaurarDesde(nube, ruta) {
  const destino = await explorarModal({ titulo: `¿Dónde dejamos «${nombreDe(ruta || nube)}»?` });
  if (!destino) return;
  if (!await confirmar('Restaurar', `Se copiará <b>${esc(nube)} › ${esc(ruta)}</b> en <b>${esc(destino)}</b>. No se borra nada de lo que ya tengas ahí, y si tienes una versión más reciente de un archivo, se conserva la tuya.`, 'Restaurar')) return;
  try { await api('restaurar', { nube, ruta, destino }); aviso('Restauración en marcha', 'ok'); location.hash = 'actividad'; }
  catch (e) { aviso(e.message, 'error'); }
}

async function explorar(nube, ruta) {
  Object.assign(EXP, { nube, ruta, items: [], sel: new Set() });
  pintarExplorador(true);
  let items = [], error = '';
  try { items = (await api('nube/ls?' + q({ nube, ruta }))).items; } catch (e) { error = e.message; }
  if (EXP.nube !== nube || EXP.ruta !== ruta) return;      // ya se pidió otra carpeta
  Object.assign(EXP, { items, error });
  pintarExplorador();
}

function pintarExplorador(cargando = false) {
  const atajos = (E ? E.trabajos : []).flatMap(t => [[`Copia de ${tituloTrabajo(t)}`, t.nube, t.espejo], [`Eliminados de ${tituloTrabajo(t)}`, t.nube, t.historial]]);
  const migas = [[EXP.nube, '']].concat(EXP.ruta ? EXP.ruta.split('/').map((p, i, a) => [p, a.slice(0, i + 1).join('/')]) : []);
  const err = EXP.error; EXP.error = '';
  $('#explorador').innerHTML = `<div class="fila" style="margin-bottom:10px"><select id="exp-nube" style="max-width:240px">${NUBES.map(n => `<option ${n.nombre === EXP.nube ? 'selected' : ''}>${esc(n.nombre)}</option>`).join('')}</select>
      <div class="fila-botones" style="margin:0">${atajos.map(([t, n, r]) => `<button class="boton chico" data-accion="exp-ir" data-n="${esc(n)}" data-r="${esc(r)}">${esc(t)}</button>`).join('')}</div></div>
    <div class="miga">${migas.map(([t, r]) => `<a data-accion="exp-ir" data-n="${esc(EXP.nube)}" data-r="${esc(r)}">${esc(t)}</a>`).join('<span>›</span>')}</div>
    <div class="caja-lista">${cargando ? '<div class="vacio">Cargando…</div>' : err ? `<div class="vacio">${esc(err)}</div>` : EXP.items.length ? EXP.items.map((i, k) => `<div class="item">
      <label class="interruptor solo-pc" style="transform:scale(.8)"><input type="checkbox" data-sel="${k}" ${EXP.sel.has(k) ? 'checked' : ''}><span></span></label>${ico(i.dir ? 'carpeta' : 'archivo')}
      <div class="nombre ${i.dir ? 'clic' : ''}" ${i.dir ? `data-accion="exp-ir" data-n="${esc(EXP.nube)}" data-r="${esc(i.ruta)}" style="cursor:pointer"` : ES_MOVIL ? `data-accion="mov-nube" data-r="${esc(i.ruta)}"` : ''}>${esc(i.nombre)}<small style="unicode-bidi:isolate"><bdi>${i.dir ? 'Carpeta' : tam(i.tam)}</bdi>${i.fecha ? ` · <bdi>${new Date(i.fecha).toLocaleString(LOC)}</bdi>` : ''}</small></div></div>`).join('') : '<div class="vacio">Carpeta vacía</div>'}</div>
    <div class="fila-botones"><button class="boton primario solo-pc" data-accion="exp-bajar">${ico('bajar')}Descargar seleccionados…</button><button class="boton" data-accion="exp-subir">${ico('subir')}Subir aquí…</button>
      <button class="boton" data-accion="exp-restaurar">${ico('restaurar')}Restaurar esta carpeta…</button></div>`;
  $('#exp-nube').onchange = e => explorar(e.target.value, '');
  $$('[data-sel]', $('#explorador')).forEach(c => { c.onchange = () => c.checked ? EXP.sel.add(+c.dataset.sel) : EXP.sel.delete(+c.dataset.sel); });
}

/* ---------- enviar y recibir */
function pintarEnviar() {
  const en = E.enviar, co = E.conecta;
  pon($('#solicitudes'), en.solicitudes.map(s => `<div class="tarjeta solicitud">${ico(s.via === 'internet' ? 'mundo' : 'red', 'grande')}
    <div class="nombre"><b>${esc(s.de)}</b> ${s.contacto ? '<span class="pill tono-ok" title="Ha demostrado que es tu contacto">Tu contacto</span>' : '<span class="pill tono-aviso" title="El nombre lo escribe quien envía: acepta solo si esperabas estos archivos">Sin comprobar</span>'}
    <div>${s.archivos.length === 1 ? (ES_MOVIL ? 'Quiere enviar 1 archivo a tu PC' : 'Quiere enviarte 1 archivo') : ES_MOVIL ? `Quiere enviar ${s.archivos.length} archivos a tu PC` : `Quiere enviarte ${s.archivos.length} archivos`} · ${s.via === 'internet' ? 'por internet' : 'desde tu red'}</div>
    <div class="suave">${s.archivos.slice(0, 4).map(a => esc(a.nombre) + ' · ' + tam(a.tam)).join('<br>')}${s.archivos.length > 4 ? '<br>…' : ''}</div></div>
    <button class="boton" data-accion="responder" data-s="${s.sesion}" data-si="0">Rechazar</button><button class="boton primario" data-accion="responder" data-s="${s.sesion}" data-si="1">Aceptar</button></div>`).join(''));
  if (destinoSel && !E.destinos.some(d => d.id === destinoSel)) destinoSel = '';
  pon($('#destinos'), E.destinos.length ? `<div class="destinos">${E.destinos.map(d => `<div class="destino ${d.id === destinoSel ? 'elegido' : ''}" data-accion="destino" data-id="${esc(d.id)}">
      ${d.contacto ? `<span class="x" data-accion="quitar-contacto" data-c="${esc(d.codigo)}" title="Quitar contacto">×</span>` : ''}${ico(d.tipo === 'mobile' ? 'movil' : 'pc')}
      <b>${esc(d.nombre)}</b>${d.usuario ? `<small class="suave" style="display:block;font-size:11.5px">${esc(d.usuario)}</small>` : ''}<span class="pill ${d.via === 'red' ? 'tono-ok' : 'tono-activo'}">${d.via === 'red' ? 'Misma red' : 'Internet'}</span>${d.cifrado === false ? ' <span class="pill tono-aviso" title="Ese equipo no usa HTTPS: lo que le envíes puede leerlo otra persona de tu red. Actualiza su Nidus o activa el cifrado en su LocalSend.">Sin cifrar</span>' : ''}</div>`).join('')}</div>`
    : `<div class="vacio" style="padding:18px">Buscando equipos… Abre Nidus o LocalSend en el otro equipo, o añade un contacto con su usuario.</div>`);
  pon($('#recibidos'), en.recibidos.length ? `<div class="lista">${en.recibidos.slice(0, 12).map(r => r.texto != null
    ? `<div class="item">${ico('mensaje')}<div class="nombre seleccionable" style="white-space:normal">${esc(r.texto)}<small>${esc(r.de)}${r.contacto ? ' (tu contacto)' : ''} · ${hace(r.hora)}</small></div><button class="boton chico" data-accion="copiar" data-t="${esc(r.texto)}">${ico('copiar')}</button></div>`
    : `<div class="item">${ico('archivo')}<div class="nombre">${esc(r.nombre)}<small>${esc(r.de)} · ${tam(r.tam)} · ${hace(r.hora)}</small></div>${ES_MOVIL ? `<button class="boton chico" data-accion="mov-recibido" data-r="${esc(r.ruta)}">${ico('bajar')}Bajar</button>` : `<button class="boton chico" data-accion="abrir" data-r="${esc(r.ruta)}">Abrir</button>`}</div>`).join('')}</div>`
    : `<div class="vacio" style="padding:18px">${ES_MOVIL ? 'Lo que le envíen a tu PC aparecerá aquí.' : 'Lo que te envíen aparecerá aquí.'}</div>`);
  if (ES_MOVIL) {
    const of = E.movil.ofertas;
    $('#ofertas').hidden = !of.length;
    return pon($('#ofertas'), `<h3>${ico('pc')} Tu PC te ha enviado</h3><div class="lista">${of.map(o => `<div class="item">${ico(o.texto ? 'mensaje' : 'archivo')}
      <div class="nombre ${o.texto ? 'seleccionable' : ''}" ${o.texto ? 'style="white-space:pre-wrap;overflow-wrap:anywhere"' : ''}>${esc(o.texto || o.nombre)}<small>${o.texto ? '' : tam(o.tam) + ' · '}${hace(o.hora)}</small></div>
      ${o.texto ? `<button class="boton chico" data-accion="copiar" data-t="${esc(o.texto)}">${ico('copiar')}</button>` : `<button class="boton chico ${o.bajado ? '' : 'primario'}" data-accion="mov-oferta" data-id="${esc(o.id)}">${ico(o.bajado ? 'check' : 'bajar')}${o.bajado ? 'Bajado' : 'Bajar'}</button>`}
      <button class="boton chico icono" title="Quitar de la lista" data-accion="mov-descartar" data-id="${esc(o.id)}">${ico('x')}</button></div>`).join('')}</div>`);
  }
  const est = { conectando: 'Conectando con la red segura…', descargando: 'Descargando el componente seguro (3 MB)…', error: co.error }[co.estado] || 'Preparando…';
  pon($('#mi-equipo'), `<h3>Tu equipo</h3>
    <label class="campo">Nombre que ven los demás<div class="fila"><input id="alias" value="${esc(en.alias)}"><button class="boton chico" data-accion="guardar-alias">Guardar</button></div></label>
    <div class="ajuste"><div>${ico('red')} Red local<small>${en.activo ? `Visible en tu red (${esc(en.ip)})` : esc(en.error || 'Desactivado')}</small></div></div>
    <div class="ajuste"><div>${ico('mundo')} Por internet (Nidus Conecta)<small>Directo de PC a PC, cifrado de extremo a extremo.</small></div>
      <label class="interruptor"><input type="checkbox" data-accion="conecta" ${co.activo ? 'checked' : ''}><span></span></label></div>
    ${co.activo ? `<div style="padding:4px 0 8px">
      ${co.usuario ? `<small class="suave">Tu usuario (dáselo completo a quien quiera escribirte o enviarte algo):</small>
        <b class="usuario seleccionable">${esc(co.usuario)}</b><div class="fila" style="margin:4px 0 8px"><button class="boton chico" data-accion="mi-usuario">${co.nombre_publico ? 'Cambiar' : 'Elegir nombre'}</button><button class="boton chico primario" data-accion="copiar" data-t="${esc(co.usuario)}">${ico('copiar')}Copiar</button></div>
        <small class="suave">${co.codigo ? (co.publicado.ok ? 'Publicado en el directorio: te pueden encontrar.' : 'Publicando en el directorio…') : est}</small>
        ${co.bloqueado && co.bloqueado.numero ? `<p class="nota">Alguien ha ocupado tu código en el directorio. No puede hacerse pasar por ti y tus contactos actuales no se ven afectados. <a data-accion="numero-nuevo">Darme un código nuevo</a></p>` : ''}
        ${co.enlace_contacto ? `<div class="fila" style="margin-top:8px"><small class="suave" style="flex:1">Tu <b>enlace de contacto</b>: funciona siempre, nadie puede bloquearlo.</small><button class="boton chico" data-accion="copiar" data-t="${esc(co.enlace_contacto)}">${ico('enlace')}Copiar enlace</button></div>` : ''}` : `<p class="${co.estado === 'error' ? 'nota' : 'suave'}">${esc(est)}</p>`}
      ${co.bloqueado && co.bloqueado.nombre ? `<p class="nota">Otra persona usa también el nombre «${esc(co.nombre_publico)}». No pasa nada: da siempre tu usuario completo, con su código.</p>` : ''}
      ${co.codigo ? `<details><summary class="suave" style="font-weight:500">Número y código largo (avanzado)</summary><p class="suave">Tu número, para quien tenga un Nidus anterior: <b class="seleccionable">${esc(co.numero)}</b></p><div class="codigo">${esc(co.codigo)}</div>
        <button class="boton chico" style="margin-top:6px" data-accion="copiar" data-t="${esc(co.codigo)}">${ico('copiar')}Copiar código</button></details>` : ''}
      ${co.estado === 'error' && co.numero ? `<p class="nota">${esc(co.error)}</p>` : ''}</div>` : ''}
    <div class="ajuste"><div>Carpeta de recibidos<small class="seleccionable">${esc(en.carpeta)}</small></div><div><button class="boton chico" data-accion="carpeta-recibidos">Cambiar</button> <button class="boton chico" data-accion="abrir" data-r="${esc(en.carpeta)}">Abrir</button></div></div>
    <div class="ajuste"><div>Aceptar sin preguntar<small>Solo desde tu red local. Por internet siempre se pregunta.</small></div>
      <label class="interruptor"><input type="checkbox" data-accion="auto" ${en.auto ? 'checked' : ''}><span></span></label></div>`);
  pon($('#compartir'), `<h3>${ico('enlace')} Compartir por enlace</h3>
    ${co.activo && co.codigo ? `<p class="suave">Quien tenga el enlace podrá descargarlo desde su Nidus mientras el tuyo esté encendido. Cada enlace vale 7 días.</p>
      <div class="fila-botones"><button class="boton primario" data-accion="compartir-archivo">Elegir archivo…</button></div>
      <div class="lista">${co.compartidos.map(c => `<div class="item">${ico('archivo')}<div class="nombre">${esc(c.nombre)}<small>${c.existe ? `Hasta el ${new Date(c.caduca * 1000).toLocaleDateString(LOC)}` : 'El archivo ya no existe'}</small></div>
        <button class="boton chico" data-accion="copiar" data-t="${esc(c.enlace)}">${ico('copiar')}Enlace</button><button class="boton chico peligro" data-accion="dejar" data-t="${c.token}">Dejar</button></div>`).join('')}</div>`
      : '<p class="suave">Activa «Por internet (Nidus Conecta)» para compartir archivos con un enlace.</p>'}
    <label class="campo">¿Te han pasado un enlace?<div class="fila"><input id="enlace" placeholder="nidus:…"><button class="boton" data-accion="bajar-enlace">Descargar</button></div></label>`);
  const f = E.ftp;
  pon($('#ftp'), `<div class="titulo-lista"><div><h3>Compartir una carpeta por SFTP o FTP</h3><p class="suave" style="margin:0">Para equipos, televisores o apps de tu red. Para conectarte a un servidor, añádelo en <a href="#nubes">Nubes</a>.</p></div>
      <label class="interruptor"><input type="checkbox" data-accion="ftp" ${f.activo ? 'checked' : ''}><span></span></label></div>
    ${f.activo ? `<div class="lista"><div class="item"><div class="nombre">${f.cifrado ? 'Dirección (cifrada)' : 'Dirección (sin cifrar)'}<small class="seleccionable">${esc(f.direccion)}</small></div><button class="boton chico" data-accion="copiar" data-t="${esc(f.direccion)}">${ico('copiar')}</button></div>
      <div class="item"><div class="nombre">Usuario y contraseña<small class="seleccionable">${esc(f.usuario)} · ${esc(f.clave)}</small></div></div>
      <div class="item"><div class="nombre">${f.solo_lectura ? 'Carpeta (solo lectura)' : 'Carpeta'}<small>${esc(f.carpeta)}</small></div></div></div>`
      : `<div class="ajuste"><div>Carpeta<small>${esc(f.carpeta || 'Sin elegir')}</small></div><button class="boton chico" data-accion="ftp-carpeta">${f.carpeta ? 'Cambiar' : 'Elegir'}</button></div>
      <div class="ajuste"><div>Conexión cifrada (SFTP)<small>Quítala solo para un aparato que no la entienda, como algunos televisores: por FTP, la contraseña y los archivos viajan a la vista de tu red.</small></div><label class="interruptor"><input type="checkbox" id="ftp-cif" ${f.cifrado ? 'checked' : ''}><span></span></label></div>
      <div class="ajuste"><div>Solo lectura<small>Los demás pueden descargar pero no subir ni borrar.</small></div><label class="interruptor"><input type="checkbox" id="ftp-ro" ${f.solo_lectura ? 'checked' : ''}><span></span></label></div>`}
    ${f.error ? `<p class="nota">${esc(f.error)}</p>` : ''}`);
}

const datosFtp = () => ({ carpeta: E.ftp.carpeta, puerto: E.ftp.puerto, solo_lectura: $('#ftp-ro') ? $('#ftp-ro').checked : E.ftp.solo_lectura,
  cifrado: $('#ftp-cif') ? $('#ftp-cif').checked : E.ftp.cifrado });

function ponEnvio(texto, fraccion) {
  pon($('#progreso-envio'), texto ? `<div style="margin-top:14px"><div class="cifras"><span>${esc(texto)}</span>${fraccion != null ? `<span>${Math.round(fraccion * 100)} %</span>` : ''}</div>
    <div class="barra verde ${fraccion == null ? 'indef' : ''}"><i style="width:${Math.round((fraccion || 0) * 100)}%"></i></div></div>` : '');
}

function subirXHR(url, archivo, progreso) {
  return new Promise((res, rej) => {
    const x = new XMLHttpRequest();
    x.open('POST', url);
    Object.entries(cabeceras()).forEach(([k, v]) => x.setRequestHeader(k, v));
    x.upload.onprogress = e => progreso(e.loaded);
    x.onload = () => {
      let j = {}; try { j = JSON.parse(x.responseText); } catch { /* sin respuesta legible */ }
      if (x.status === 401 && ES_MOVIL) location.reload();
      if (x.status === 200) res(j); else rej(new Error(j.error || 'Error al enviar'));
    };
    x.onerror = () => rej(new Error('Se cortó la conexión'));
    x.send(archivo);
  });
}

/* Lo que se suelta, con lo que lleven dentro las carpetas (cada archivo recuerda su ruta). */
async function soltados(dt) {
  const sueltos = [...dt.files], raices = [...dt.items].map(i => i.kind === 'file' && i.webkitGetAsEntry ? i.webkitGetAsEntry() : null).filter(Boolean), sale = [];
  if (!raices.some(x => x.isDirectory)) return sueltos;
  const mira = async (x, pre) => {
    if (x.isFile) { const f = await new Promise((si, no) => x.file(si, no)); f.ruta = pre + f.name; return sale.push(f); }
    const l = x.createReader();
    for (let t; (t = await new Promise((si, no) => l.readEntries(si, no))).length;) for (const h of t) await mira(h, pre + x.name + '/');
  };
  for (const x of raices) await mira(x, '');
  return sale;
}

async function enviarArchivos(lista) {
  lista = [...lista];
  if (!lista.length) return;
  const d = E.destinos.find(x => x.id === destinoSel);
  if (!d) return aviso('Elige primero a quién enviarlo.', 'error');
  if (d.id === 'pc') return alPC(lista, f => '/api/subir?' + q({ nombre: f.name }), `Guardado en «${d.nombre}»`);
  const total = lista.reduce((a, f) => a + f.size, 0) || 1;
  ponEnvio(d.via === 'internet' ? `Conectando con ${d.nombre} y esperando a que acepte…` : `Esperando a que ${d.nombre} acepte…`, null);
  try {
    const r = await api('enviar/preparar', { destino: d.id, archivos: lista.map(f => ({ nombre: f.ruta || f.webkitRelativePath || f.name, tam: f.size, tipo: f.type })) });
    let base = 0;
    for (let i = 0; i < lista.length; i++) {
      if (r.ids[i]) await subirXHR('/api/enviar/archivo?' + q({ sesion: r.sesion, id: r.ids[i] }), lista[i],
        b => ponEnvio(`Enviando «${lista[i].name}» (${i + 1} de ${lista.length}) a ${d.nombre}`, (base + b) / total));
      base += lista[i].size;
    }
    aviso(`Enviado a ${d.nombre}`, 'ok');
  } catch (e) { aviso(e.message, 'error'); }
  ponEnvio('');
}

/* Del móvil al PC o a la nube, de uno en uno. */
async function alPC(lista, url, bien) {
  const m = modal('<h2>Enviando…</h2><div data-r="p"></div><p class="suave">Deja esta pantalla abierta hasta que termine.</p>'), malos = [];
  let hechos = 0;
  for (const [i, f] of lista.entries()) {
    const pinta = b => { $('[data-r=p]', m).innerHTML = `<div class="cifras"><span>«${esc(f.name)}» (${i + 1} de ${lista.length})</span><span>${tam(b)} de ${tam(f.size)}</span></div><div class="barra verde"><i style="width:${Math.round(100 * b / (f.size || 1))}%"></i></div>`; };
    pinta(0);
    try { await subirXHR(url(f), f, pinta); hechos++; } catch (e) { malos.push(`${f.name}: ${e.message}`); }
  }
  m.cerrar(); refrescar();
  if (hechos) aviso(hechos > 1 ? bien + ' · ' + `${hechos} archivos` : bien, 'ok');
  if (malos.length) aviso(malos.slice(0, 3).join('\n') + (malos.length > 3 ? '\n' + `…y ${malos.length - 3} más` : ''), 'error');
}

const EJEMPLO_USUARIO = '@ana#ybndrfg8';
/* Usuario, número o enlace → contacto guardado. null si resulta que no es esa persona. */
async function altaContacto(entrada, nombre = '') {
  const r = await api('conecta/contacto', { nombre, entrada: entrada.trim() });
  if (!r.confirmar) return r;       // un nombre a secas lo puede ocupar cualquiera; el código, no
  if (!await confirmar(`¿Es ${r.usuario}?`, `Has escrito solo el nombre, y los nombres los puede usar cualquiera. Ahora mismo «${esc(r.confirmar)}» es <b>${esc(r.usuario)}</b>: pregúntale a esa persona si ese es su usuario completo.`, 'Sí, es su usuario')) return null;
  return api('conecta/contacto', { nombre: nombre || r.confirmar, entrada: r.entrada });
}

function miUsuario() {
  const m = modal(`<h2>Tu usuario</h2><p class="suave">Elige un nombre corto: letras, números, puntos o guiones. Detrás va siempre un código que sale de la clave de tu PC: por eso nadie puede hacerse pasar por ti, aunque use tu mismo nombre.</p>
    <label class="campo">Nombre<input id="mi-nombre" maxlength="41" autocapitalize="off" autocomplete="off" spellcheck="false" value="${esc(E.conecta.nombre_publico)}" placeholder="Por ejemplo: ana"></label>
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="ok">Guardar</button></div>`);
  $('#mi-nombre', m).focus(); conIntro(m, () => $('[data-m=ok]', m).click());
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    b.disabled = true;
    try { const r = await api('conecta/nombre', { nombre: $('#mi-nombre', m).value }); m.cerrar(); await refrescar(); if (enChat()) pintarChat(); aviso(`Ahora eres ${r.usuario}`, 'ok'); }
    catch (er) { b.disabled = false; aviso(er.message, 'error'); }
  });
}

function nuevoContacto() {
  const m = modal(`<h2>Añadir contacto</h2><p class="suave">Escribe su <b>usuario completo</b> o pega su <b>enlace de contacto</b>. Nidus lo encuentra esté donde esté y comprueba que de verdad es su equipo.</p>
    <label class="campo">Usuario, número o enlace<input id="k-entrada" autocapitalize="off" autocomplete="off" spellcheck="false" placeholder="Por ejemplo: ${EJEMPLO_USUARIO}"></label>
    <label class="campo">Cómo quieres llamarle (opcional)<input id="k-nombre" placeholder="Por ejemplo: Ana"></label>
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton primario" data-m="ok">Añadir</button></div>`);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    b.disabled = true; b.textContent = 'Buscando…';
    try {
      const r = await altaContacto($('#k-entrada', m).value, $('#k-nombre', m).value);
      if (!r) { b.disabled = false; b.textContent = 'Añadir'; return; }
      m.cerrar(); refrescar();
      aviso(r.verificado ? `${r.nombre} añadido · identidad comprobada` : `${r.nombre} añadido · se comprobará cuando esté conectado`, 'ok');
    } catch (er) { b.disabled = false; b.textContent = 'Añadir'; aviso(er.message, 'error'); }
  });
}

/* ---------- actividad */
function pintarActividad() {
  const filas = E.tareas.map(t => {
    const p = t.progreso, x = pct(p), viva = t.estado === 'en_curso';
    return `<div class="tarjeta"><div class="titulo-lista" style="margin:0"><div><b>${esc(t.etiqueta)}</b>
      <div class="suave">${viva ? (p && p.total ? avance(p) : 'Preparando…') : t.estado === 'ok' ? 'Terminado' : `No se completó: ${esc(t.error)}`}</div></div>
      ${viva ? `<button class="boton chico" data-accion="cancelar-tarea" data-id="${t.id}">Cancelar</button>` : `<span class="pill ${t.estado === 'ok' ? 'tono-ok' : 'tono-error'}">${t.estado === 'ok' ? 'Hecho' : 'Error'}</span>`}</div>
      ${viva ? `<div class="barra ${x == null ? 'indef' : ''}"><i style="width:${x ?? 0}%"></i></div>` : ''}</div>`;
  }).concat(E.conecta.descargas.map(d => {
    const x = d.total ? Math.round(100 * d.bytes / d.total) : null, viva = /conectando|descargando/.test(d.estado);
    return `<div class="tarjeta"><div class="titulo-lista" style="margin:0"><div><b>${ico('enlace')} ${esc(d.nombre)}</b><div class="suave">${viva ? (d.estado === 'conectando' ? 'Conectando con el otro PC…' : `${tam(d.bytes)} de ${tam(d.total)}`) : d.estado === 'ok' ? 'Descargado' : esc(d.error)}</div></div>
      ${d.estado === 'ok' ? `<button class="boton chico" data-accion="abrir" data-r="${esc(d.ruta)}">Abrir</button>` : viva ? `<button class="boton chico" data-accion="cancelar-descarga" data-id="${esc(d.id)}">Cancelar</button>` : ''}</div>${viva ? `<div class="barra verde ${x == null ? 'indef' : ''}"><i style="width:${x ?? 0}%"></i></div>` : ''}</div>`;
  }));
  pon($('#lista-tareas'), filas.length ? filas.join('') : `<div class="tarjeta vacio">${ico('check')}<div>Nada en curso. Aquí verás restauraciones, descargas y subidas.</div></div>`);
}

/* ---------- donaciones (los mismos datos que arkemu.com/donations; plantilla: Arkemu/docs/plantillas/donaciones-qhero.html) */
const PAYPAL = 'https://www.paypal.com/donate/?hosted_button_id=JKCLBWLEKAQ88', BINANCE = '352090370';
const CRIPTO = [['Bitcoin (BTC)', '13Umy2A2GhnmQUPDZnHzjof5SxhGTRgyot'], ['Ethereum (ETH)', '0x8222f011dff418454908674a58ecc9e53d447187'],
  ['Solana (SOL)', '6ingErDkFdGAcr9nJgCXSQSEMdm2nnqqVWdUAGgZ57Va'], ['BNB (BEP20)', '0x8222f011dff418454908674a58ecc9e53d447187'],
  ['USDT (TRC20)', 'TNdAQhbHEwZWthxHDEyefYPLzMJKXkZrvN'], ['USDC (Solana)', '6ingErDkFdGAcr9nJgCXSQSEMdm2nnqqVWdUAGgZ57Va']];
function apoyar() {
  const fila = (n, v) => `<div class="item"><div class="nombre">${esc(n)}<small class="seleccionable" style="white-space:normal;overflow-wrap:anywhere">${esc(v)}</small></div><button class="boton chico" data-copia="${esc(v)}">${ico('copiar')}Copiar</button></div>`;
  const m = modal(`<h2>Apoya a Qhero</h2><p class="suave">${DE_TIENDA ? 'Nidus es gratis' : 'Nidus es gratis y no tiene publicidad'}. Tu donación paga servidores, mejoras y horas de trabajo. Cada aporte, por pequeño que sea, cuenta.</p>
    <div class="donar"><div><h3>PayPal o tarjeta</h3><p class="suave">Con tu cuenta de PayPal o con tarjeta. Eliges el importe en la página de PayPal.</p>
        <a class="boton boton-paypal" href="${PAYPAL}" target="_blank" rel="noopener noreferrer">Donar con PayPal</a>
        <h3 style="margin-top:18px">Cripto</h3><p class="suave">Envía solo la moneda y la red que dice cada línea: si no, se pierde.</p><div class="lista">${CRIPTO.map(c => fila(...c)).join('')}</div></div>
      <div><h3>Binance Pay</h3><p class="suave">Sin comisiones entre cuentas de Binance. Escanea el código con la app o copia el Pay ID.</p>
        <img src="qr-binance.jpg" width="420" height="548" alt="Código QR de Binance Pay de Qhero (nickname qhero256)"><div class="lista">${fila('Binance Pay ID', BINANCE)}</div></div></div>
    <div class="pie" style="justify-content:space-between;align-items:center"><label class="marcar solo-pc"><input type="checkbox" id="d-callar" ${E && E.donacion.callada ? 'checked' : ''}> No mostrar más <small class="suave">(el botón «Apoyar» sigue aquí)</small></label>
      <button class="boton" data-m="cerrar">Cerrar</button></div>`, true);
  m.addEventListener('click', e => {
    const c = e.target.closest('[data-copia]');
    if (c) copiar(c.dataset.copia); else if (e.target.closest('[data-m]')) m.cerrar();
  });
  if (!ES_MOVIL) m.addEventListener('cerrado', () => api('donacion', { callar: $('#d-callar', m).checked }).then(refrescar).catch(() => {}));
}
/* Aviso legal y licencias: un solo texto (web/*.txt), que también viaja en cada carpeta para enviar. */
async function verTexto(titulo, archivo) {
  let t;
  try { const r = await fetch('/' + archivo, { headers: cabeceras() }); if (!r.ok) throw 0; t = await r.text(); } catch { return aviso('No se pudo abrir el texto. Está en la carpeta de Nidus.', 'error'); }
  const linea = s => esc(s).replace(/https:\/\/[^\s<>()]*[^\s<>().,:]/g, u => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u.slice(8)}</a>`);
  const html = t.trim().split(/\n\s*\n/).map(b => {
    const l = b.split('\n'), cab = l[0].startsWith('## ') ? `<h3>${linea(l.shift().slice(3))}</h3>` : '';
    const trozos = []; l.forEach(x => { const li = x.startsWith('- '), u = trozos[trozos.length - 1]; if (u && u.li === li) u.v.push(x); else trozos.push({ li, v: [x] }); });
    return cab + trozos.map(z => z.li ? `<ul>${z.v.map(x => `<li>${linea(x.slice(2))}</li>`).join('')}</ul>` : `<p>${z.v.map(linea).join('<br>')}</p>`).join('');
  }).join('');
  const otro = archivo === 'legal.txt' ? '<button class="boton" data-m="otro">Licencias de terceros</button>' : '';
  const m = modal(`<h2>${esc(titulo)}</h2><div class="legal seleccionable" tabindex="0">${html}</div><div class="pie">${otro}<button class="boton primario" data-m="cerrar">Cerrar</button></div>`, true);
  m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (!b) return; m.cerrar(); if (b.dataset.m === 'otro') A.licencias(); });
}
let donacionVista = false;
function quizaDonar() {   // una vez por ventana abierta, si toca, y nunca encima de otra ventana
  if (donacionVista || !E.donacion.toca || $('.velo') || document.hidden) return;
  donacionVista = true; apoyar();
}

/* ---------- ajustes */
const VELS = { silenciosa: ['Silenciosa', '0,5 MB/s · casi imperceptible'], equilibrada: ['Equilibrada', '2 MB/s · recomendada'], rapida: ['Rápida', '8 MB/s'], maxima: ['Sin límite', 'Toda tu conexión'] };
async function cargarAjustes() {
  if (ES_MOVIL) return;
  try { AJ = await api('ajustes'); $('#excluir').value = AJ.excluir.join('\n'); $('#ajustes-generales')._h = null; if (E) pintarAjustes(); } catch (e) { aviso(e.message, 'error'); }
}
function pintarAjustes() {
  pon($('#velocidades'), Object.entries(VELS).map(([k, [t, d]]) => `<div class="opcion ${E.velocidad === k ? 'elegido' : ''}" data-accion="velocidad" data-v="${k}"><b>${t}</b><small>${d}</small></div>`).join(''));
  if (ES_MOVIL) pon($('#este-movil'), `<h3>${ico('movil')} Este móvil</h3><div class="ajuste"><div>${esc(E.movil.nombre)}<small>Vinculado con «${esc(E.movil.pc)}». Funciona en la misma wifi que el PC.</small></div>
      <button class="boton chico peligro" data-accion="mov-salir">Desvincular</button></div>${DE_TIENDA ? `<div class="ajuste"><div>Privacidad de los anuncios<small>Esta app lleva anuncios de Google. No reciben nada de lo que haces en Nidus. Aquí cambias lo que elegiste.</small></div><a class="boton chico" href="nidus://privacidad">Cambiar</a></div>` : VER_APP && E.movil.app > VER_APP ? `<div class="ajuste"><div>Hay una versión nueva de la app<small>Descárgala, toca la notificación, entra en la carpeta «Nidus» y abre «Nidus.apk». Se instala encima, sin perder nada.</small></div><button class="boton chico primario" data-accion="mov-app">Descargar</button></div>` : ''}<div class="ajuste"><div>¿Dudas?<small>Lo esencial, sin tecnicismos.</small></div><a class="boton chico" href="#ayuda">Ver la ayuda</a></div>`);
  const horas = AJ ? AJ.revision_horas : 24;
  if (!ES_MOVIL) pon($('#ajustes-generales'), `<h3>General</h3>
    ${AJ ? `<div class="ajuste"><div>Idioma<small>El de esta ventana, los avisos y tu móvil.</small></div><select id="idioma" style="width:auto"><option value="auto">El de tu sistema</option>${Object.entries(AJ.idiomas).map(([k, v]) => `<option value="${k}" lang="${k}" ${k === AJ.idioma ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></div>` : ''}
    <div class="ajuste"><div>Iniciar Nidus al encender el PC<small>Recomendado: así la copia nunca se detiene.</small></div><label class="interruptor"><input type="checkbox" data-accion="autoarranque" ${E.autoarranque ? 'checked' : ''}><span></span></label></div>
    <div class="ajuste"><div>Nombre de este PC en la nube<small>Carpeta principal para las copias nuevas: «Mi PC» y tu sistema (p. ej. «Mi PC Linux»).</small></div><div class="fila"><input id="equipo" style="min-width:0;width:210px;flex:1" value="${esc(E.equipo)}"><button class="boton chico" data-accion="guardar-equipo">Guardar</button></div></div>
    <div class="ajuste"><div>Revisión completa<small>Además de la copia en vivo, Nidus comprueba todo cada cierto tiempo.</small></div>
      <select id="revision" style="width:auto">${[[6, 'Cada 6 horas'], [12, 'Cada 12 horas'], [24, 'Una vez al día'], [72, 'Cada 3 días'], [168, 'Una vez por semana']].map(([v, t]) => `<option value="${v}" ${v === horas ? 'selected' : ''}>${t}</option>`).join('')}</select></div>`);
  const sel = $('#revision');
  if (sel) sel.onchange = () => api('ajustes', { revision_horas: +sel.value }).then(() => { if (AJ) AJ.revision_horas = +sel.value; aviso('Guardado', 'ok'); });
  const idi = $('#idioma');
  if (idi) idi.onchange = () => api('ajustes', { idioma: idi.value }).then(() => location.reload()).catch(e => aviso(e.message, 'error'));
  const mo = E.motor;
  pon($('#motor-info'), `<h3>Acerca de</h3><div class="lista"><div class="item"><div class="nombre">Creado por Qhero<small><a href="https://qhero.net" target="_blank" rel="noopener noreferrer">qhero.net</a> · © 2026 Qhero · software libre (GPL-3.0)</small></div><div class="fila"><button class="boton chico" data-accion="legal">Aviso legal</button><button class="boton chico" data-accion="licencias">Licencias</button></div></div><div class="item"><div class="nombre">Nidus ${esc(E.version || '')}<small>Gratis y de código abierto. Cómo quitarlo del todo: en la Ayuda.</small></div></div>
    <div class="item"><div class="nombre">¿Algo falla?<small>Cuéntalo en la página de contacto de Qhero. Nidus no envía nada por su cuenta.</small></div><a class="boton chico" href="https://qhero.net/contactanos/" target="_blank" rel="noopener noreferrer">Reportar un error</a></div>
    <div class="item"><div class="nombre">Motor: rclone ${esc(mo.version || '')}<small>${esc({ listo: 'Funcionando', descargando: 'Descargando…', iniciando: 'Iniciando…', error: mo.detalle, parado: 'Parado' }[mo.estado] || mo.estado)}</small></div></div>
    ${mo.config ? `<div class="item"><div class="nombre">Configuración de nubes<small class="seleccionable">${esc(mo.config)}</small></div></div>` : ''}</div>`);
}

/* ---------- «Tu móvil», en el PC */
/* Las fichas de las tiendas: el único sitio donde se ponen. Vacías, dicen «Muy pronto» (una prueba exige que los README digan lo mismo). */
const TIENDAS = { android: '', iphone: '' };
const tienda = (nombre, url) => `<span class="junto"><b>${nombre}</b> ${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">Descargar</a>` : '<span class="pill tono-aviso">Muy pronto</span>'}</span>`;
function pintarMovil() {
  if (ES_MOVIL || seccion() !== 'movil') return;
  const m = E.movil, c = m.codigo;
  pon($('#mov-vincular'), `<div class="titulo-lista"><div><h3>Acceso desde el móvil</h3><p class="suave" style="margin:0">Apagado, nadie puede ni intentarlo.</p></div>
      <label class="interruptor"><input type="checkbox" data-accion="mov-activar" ${m.activo ? 'checked' : ''}><span></span></label></div>
    ${m.error ? `<p class="nota">${esc(m.error)}</p>` : ''}
    ${!m.activo ? '' : !c ? `<div class="vacio">${ico('movil')}<p>Vincula tu teléfono una vez. Los dos tienen que estar en la misma wifi.</p><button class="boton primario" data-accion="mov-codigo">Vincular un móvil</button></div>`
      : `<div class="qr"><svg viewBox="-4 -4 41 41" role="img" aria-label="Código QR para vincular el móvil"><rect x="-4" y="-4" width="41" height="41" fill="#fff"/><path d="${esc(c.qr)}" fill="#000"/></svg></div>
      <ol class="pasos-qr"><li>Apunta la <b>cámara del móvil</b> a este código y abre la dirección.</li>
        <li>El navegador avisará de que la conexión no es privada. Es normal: el certificado lo hace este PC. Pulsa <b>Avanzado → Continuar</b> (en iPhone, <b>Mostrar detalles → visitar este sitio web</b>).</li>
        <li>${m.apk ? 'En Android, descarga la app y ábrela; en iPhone, pulsa <b>Vincular</b>.' : 'Pulsa <b>Vincular</b>.'}</li></ol>
      <p class="suave">Sin cámara: escribe <b class="seleccionable">https://${esc(c.direccion)}</b> en el navegador y este código:</p>
      <div class="esc-clave"><b class="seleccionable">${esc(c.texto)}</b><small class="suave">Vale para un solo móvil, hasta las ${reloj(c.hasta)}</small></div>
      <div class="fila-botones"><button class="boton" data-accion="mov-codigo">Otro código</button><button class="boton" data-accion="mov-olvidar">Cancelar</button></div>
      <p class="nota">Hazlo en la wifi de tu casa, no en una pública. No le enseñes este código a nadie.</p>`}
    <p class="suave" id="mov-tiendas">En las tiendas de apps: ${tienda('Android', TIENDAS.android)} · ${tienda('iPhone', TIENDAS.iphone)}</p>`);
  pon($('#mov-lista'), `<h3>Móviles vinculados</h3>${m.moviles.length ? `<div class="lista">${m.moviles.map(x => `<div class="item">${ico('movil')}<div class="nombre"><b>${esc(x.nombre)}</b>
      <small>${x.tipo === 'app' ? 'App de Android' : 'Navegador'} · ${x.dentro ? '<span class="pill tono-ok">Conectado</span>' : `visto ${hace(x.visto)}`}</small>${x.esperan ? `<small>${x.esperan === 1 ? '1 envío por recoger' : `${x.esperan} envíos por recoger`}</small>` : ''}</div>
      <button class="boton chico" data-accion="mov-enviar" data-id="${x.id}">Enviarle…</button><button class="boton chico icono peligro" title="Quitar este móvil" data-accion="mov-quitar" data-id="${x.id}">${ico('x')}</button></div>`).join('')}</div>
      <p class="suave" style="margin-top:12px">Si pierdes un móvil, quítalo: deja de tener acceso en el acto. Los que pasan 90 días sin usarse se quitan solos.</p>`
    : `<div class="vacio">${ico('movil')}<p>Todavía no hay ninguno.</p></div>`}
    <details><summary>¿Qué puede hacer un móvil vinculado?</summary><p>Hablar por el chat, enviar y recibir archivos, ver y descargar tu nube, subir a ella, ver el estado de las copias, pausarlas, y entrar en este PC con la clave del escritorio remoto. No puede borrar copias, quitar nubes, ver claves ni recorrer tus discos.</p></details>`);
}
function enviarAlMovil(id) {
  const x = E.movil.moviles.find(k => k.id === id); if (!x) return;
  const manda = (que, m) => api('movil/ofrecer', { id, ...que }).then(() => { m && m.cerrar(); refrescar(); aviso(`Listo: «${x.nombre}» lo verá en «Enviar»`, 'ok'); }).catch(e => aviso(e.message, 'error'));
  const m = modal(`<h2>Enviar a «${esc(x.nombre)}»</h2><p class="suave">Lo recoge en el móvil, en «Enviar». Espera un día o hasta que cierres Nidus.</p>
    <label class="campo">Un texto o un enlace<textarea id="mov-texto" rows="4" maxlength="20000"></textarea></label>
    <div class="pie"><button class="boton" data-m="cerrar">Cancelar</button><button class="boton" data-m="archivos">Elegir archivos…</button><button class="boton primario" data-m="texto">Enviar el texto</button></div>`);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') m.cerrar();
    else if (b.dataset.m === 'texto') { const texto = $('#mov-texto', m).value.trim(); if (texto) manda({ texto }, m); else aviso('Escribe algo.', 'error'); }
    else { m.cerrar(); const rutas = await elegirVarios([], 'Elige los archivos', 'Marca los archivos que quieres enviar. Las carpetas no se pueden mandar enteras.', true); if (rutas && rutas.length) manda({ rutas }); }
  });
}
const A_MOVIL = {
  'mov-activar': b => api('movil/activar', { activar: b.checked }).then(refrescar).catch(e => { b.checked = !b.checked; aviso(e.message, 'error'); }),
  'mov-codigo': () => api('movil/codigo', {}).then(refrescar).catch(e => aviso(e.message, 'error')),
  'mov-olvidar': () => api('movil/codigo', { olvidar: true }).then(refrescar),
  'mov-enviar': b => enviarAlMovil(b.dataset.id),
  'mov-quitar': async b => {
    const x = E.movil.moviles.find(k => k.id === b.dataset.id);
    if (x && await confirmar('Quitar este móvil', `«${esc(x.nombre)}» dejará de tener acceso a Nidus ahora mismo. Para volver a usarlo habrá que vincularlo otra vez.`, 'Quitar', true)) api('movil/quitar', { id: x.id }).then(refrescar).catch(e => aviso(e.message, 'error'));
  },
  /* en el propio móvil */
  'mov-nube': b => bajarAqui({ de: 'nube', nube: EXP.nube, ruta: b.dataset.r }),
  'mov-recibido': b => bajarAqui({ de: 'recibido', ruta: b.dataset.r }),
  'mov-chat': b => bajarAqui({ de: 'chat', clave: CH.clave, id: b.dataset.id }),
  'mov-app': () => guardarAqui('/nidus.apk'),
  'mov-oferta': b => guardarAqui('/descargar/' + b.dataset.id),
  'mov-descartar': b => api('oferta/descartar', { id: b.dataset.id }).then(refrescar),
  'mov-salir': async () => {
    if (await confirmar('Desvincular este móvil', 'Dejará de tener acceso a tu PC. Podrás vincularlo otra vez cuando quieras.', 'Desvincular', true)) api('salir', {}).then(() => location.reload()).catch(e => aviso(e.message, 'error'));
  },
};

/* ---------- acciones */
const A = {
  apoyar: () => { donacionVista = true; apoyar(); },
  legal: () => verTexto('Aviso legal y privacidad', 'legal.txt'),
  licencias: () => verTexto('Licencias de terceros', 'licencias.txt'),
  proteger: () => asistente(),
  traer: () => traerDeLaNube(),
  'traer-seguir': () => asistente(E.traer),
  'traer-otra-vez': async () => { const { nube, espejo, historial, destino } = E.traer; try { await api('traer', { nube, espejo, historial, destino }); refrescar(); } catch (e) { aviso(e.message, 'error'); } },
  'traer-dejar': async () => {
    const viva = E.traer.estado === 'trayendo';
    if (await confirmar(viva ? 'Dejar de traer' : 'Ahora no', viva ? 'Lo que ya ha bajado se queda en este PC. Si vuelves a empezar en la misma carpeta, sigue donde quedó.' : 'Tus archivos se quedan en este PC, pero lo que cambies no se copiará a la nube hasta que los protejas.', viva ? 'Dejar de traer' : 'Entendido', viva))
      api('traer/dejar', {}).then(refrescar).catch(e => aviso(e.message, 'error'));
  },
  informe: () => informe(),
  reanudar: () => api('pausa', { minutos: 0 }).then(refrescar),
  pausar: () => elegirPausa(),
  'motor-reintentar': () => api('motor/reintentar', {}).then(refrescar),
  sincronizar: () => api('trabajo/revisar', {}).then(() => aviso('Comprobando ahora…')),
  reconectar: b => reconectar(b.dataset.nube),
  'dar-sitio': b => darSitio(b.dataset.nube),
  seguir: () => api('trabajo/seguir', {}).then(() => aviso('Comprobando si ya hay sitio…')).then(refrescar).catch(e => aviso(e.message, 'error')),
  'menu-trabajo': b => menuTrabajo(b),
  montar: b => { aviso('Montando… si el sistema lo pide, escribe tu contraseña.'); api('trabajo/montar', { id: b.dataset.id }).then(() => aviso('Disco montado: sigo en unos segundos', 'ok')).catch(e => aviso(e.message, 'error')); },
  ampliar: () => { aviso('Introduce tu contraseña en la ventana del sistema…'); api('vigilancia/ampliar', {}).then(() => aviso('Hecho: la copia en vivo se está activando sola', 'ok')).catch(e => aviso(e.message, 'error')); },
  'reintentar-todos': () => api('problema/reintentar', {}).then(() => aviso('Reintentando…')),
  reintentar: b => api('problema/reintentar', { ruta: b.dataset.r }).then(() => aviso('Reintentando…')),
  rescatar: async b => {
    if (await confirmar('Rescatar lo legible', 'Nidus leerá el archivo <b>una sola vez</b>, saltando las zonas dañadas (se rellenan con ceros), y subirá el resultado. La versión que hubiera en la nube se guarda en eliminados y versiones.', 'Rescatar'))
      api('problema/rescatar', { ruta: b.dataset.r }).catch(e => aviso(e.message, 'error'));
  },
  admin: b => { aviso('Introduce tu contraseña en la ventana del sistema…'); api('problema/admin', { ruta: b.dataset.r }).catch(e => aviso(e.message, 'error')); },
  omitidos: b => verOmitidos(b.dataset.clase).catch(e => aviso(e.message, 'error')),
  descartar: b => api('problema/descartar', { ruta: b.dataset.r }).then(refrescar),
  conectar: () => conectarNube(),
  combinar: () => combinar(),
  cifrar: () => cifrar(),
  'nube-ver-clave': b => api('nube/ver-clave', { nombre: b.dataset.n }).then(r => claveCifrada(r.clave)).catch(e => aviso(e.message, 'error')),
  'nube-explorar': b => { EXP.nube = b.dataset.n; EXP.ruta = ''; location.hash = 'recuperar'; },
  'nube-clave': b => cambiarClave(b.dataset.n),
  'nube-quitar': async b => {
    const nombre = b.dataset.n, cifrada = NUBES.some(n => n.nombre === nombre && n.tipo === 'crypt');
    let texto = `Nidus olvidará «${esc(nombre)}». Tus archivos en esa nube no se borran.`;
    if (cifrada) {
      const clave = await api('nube/ver-clave', { nombre }).then(r => r.clave).catch(() => '');
      texto += '</p><p>Está <b>cifrada</b>: sin su clave nadie podrá volver a leer esa copia, <b>tampoco tú</b>. ' + (clave
        ? `Guárdala antes fuera de este PC:</p><div class="codigo seleccionable" style="font-size:16px;text-align:center">${esc(clave)}</div><p class="suave">`
        : 'No se cifró desde este Nidus: comprueba que la tienes antes de seguir.</p><p class="suave">');
    }
    if (await confirmar('Quitar nube', texto, cifrada ? 'Tengo la clave: quitar' : 'Quitar', true))
      api('nube/quitar', { nombre, sin_clave: cifrada }).then(() => cargarNubes(false)).catch(e => aviso(e.message, 'error'));
  },
  restaurar: b => restaurarDesde(b.dataset.n, b.dataset.r),
  'restaurar-otra': async () => {
    if (!NUBES.length) return aviso('Conecta primero una nube.', 'error');
    const nube = NUBES.length === 1 ? NUBES[0].nombre : EXP.nube || NUBES[0].nombre;
    const r = await explorarModal({ titulo: `Elige la carpeta de «${nube}» a restaurar`, nube });
    if (r != null) restaurarDesde(nube, r);
  },
  'exp-ir': b => explorar(b.dataset.n, b.dataset.r),
  'exp-bajar': async () => {
    const items = [...EXP.sel].map(k => EXP.items[k]);
    if (!items.length) return aviso('Marca primero lo que quieres descargar.');
    const destino = await explorarModal({ titulo: '¿Dónde lo guardamos?' });
    if (!destino) return;
    const { nube } = EXP;
    let van = 0;
    for (const i of items) await api('descargar', { nube, ruta: i.ruta, dir: i.dir, destino }).then(() => { van++; }, e => aviso(e.message, 'error'));
    if (van) { aviso('Descarga en marcha', 'ok'); location.hash = 'actividad'; }
  },
  'exp-subir': async () => {
    if (ES_MOVIL) {
      const { nube, ruta } = EXP, l = await pedirArchivos();
      if (l.length) { await alPC(l, f => '/api/nube/subir?' + q({ nube, ruta, nombre: f.name }), 'Subido a la nube'); if (EXP.nube === nube && EXP.ruta === ruta) explorar(nube, ruta); }
      return;
    }
    const local = await explorarModal({ titulo: 'Elige un archivo o una carpeta para subir', archivos: true });
    if (!local) return;
    api('subir', { local, nube: EXP.nube, ruta: EXP.ruta }).then(() => { aviso('Subida en marcha', 'ok'); location.hash = 'actividad'; }).catch(e => aviso(e.message, 'error'));
  },
  'exp-restaurar': () => restaurarDesde(EXP.nube, EXP.ruta),
  buscar: () => api('enviar/buscar', {}).then(() => aviso('Buscando equipos en tu red…')),
  contacto: () => nuevoContacto(),
  destino: b => { destinoSel = b.dataset.id; $('#destinos')._h = null; pintarEnviar(); },
  'quitar-contacto': async b => {
    if (await confirmar('Quitar contacto', 'Podrás volver a añadirlo con su usuario.', 'Quitar', true))
      api('conecta/contacto', { entrada: b.dataset.c, quitar: true }).then(refrescar);
  },
  'elegir-archivos': () => $('#archivos').click(),
  'elegir-carpeta': () => $('#carpeta').click(),
  'enviar-texto': async () => {
    const t = $('#texto-mensaje').value.trim();
    if (!t) return;
    if (!destinoSel) return aviso('Elige primero a quién enviarlo.', 'error');
    try { await api('enviar/texto', { destino: destinoSel, texto: t }); $('#texto-mensaje').value = ''; aviso('Mensaje enviado', 'ok'); } catch (e) { aviso(e.message, 'error'); }
  },
  responder: b => api('enviar/responder', { sesion: b.dataset.s, aceptar: b.dataset.si === '1' }).then(refrescar).catch(e => aviso(e.message, 'error')),
  'guardar-alias': () => api('recibir/ajustes', { alias: $('#alias').value }).then(() => aviso('Guardado', 'ok')),
  'numero-nuevo': async () => {
    if (await confirmar('Código nuevo', 'Tu usuario tendrá otro código al instante. Tus contactos actuales te siguen encontrando; a los nuevos dales el usuario nuevo o tu enlace de contacto.', 'Darme un código nuevo'))
      api('conecta/numero-nuevo', {}).then(r => { aviso('Tu usuario nuevo: ' + r.usuario, 'ok'); refrescar(); }).catch(e => aviso(e.message, 'error'));
  },
  'mi-usuario': () => miUsuario(),
  'carpeta-recibidos': async () => { const c = await explorarModal({ titulo: 'Carpeta para lo que recibas' }); if (c) api('recibir/ajustes', { carpeta: c }).then(refrescar); },
  auto: b => api('recibir/ajustes', { auto: b.checked }).then(refrescar),
  conecta: b => api('conecta/activar', { activar: b.checked }).then(refrescar),
  'conecta-si': () => api('conecta/activar', { activar: true }).then(refrescar).then(() => enChat() && pintarChat()).catch(e => aviso(e.message, 'error')),
  copiar: b => copiar(b.dataset.t),
  abrir: b => api('abrir', { ruta: b.dataset.r }).catch(e => aviso(e.message, 'error')),
  'compartir-archivo': async () => {
    const r = await explorarModal({ titulo: 'Elige el archivo a compartir', archivos: true, carpetas: false });
    if (!r) return;
    try { const { token } = await api('conecta/compartir', { ruta: r }); await refrescar(); const c = E.conecta.compartidos.find(x => x.token === token); if (c) copiar(c.enlace); aviso('Enlace creado y copiado', 'ok'); }
    catch (e) { aviso(e.message, 'error'); }
  },
  dejar: b => api('conecta/dejar', { token: b.dataset.t }).then(refrescar),
  'bajar-enlace': () => {
    const v = $('#enlace').value.trim();
    if (!v) return aviso('Pega primero el enlace.');
    api('conecta/descargar', { enlace: v }).then(() => { $('#enlace').value = ''; aviso('Descarga en marcha', 'ok'); location.hash = 'actividad'; }).catch(e => aviso(e.message, 'error'));
  },
  ftp: async b => {
    const datos = datosFtp();   // antes de abrir el selector: los interruptores aún están a la vista
    if (b.checked && !datos.carpeta) datos.carpeta = await explorarModal({ titulo: 'Carpeta que quieres compartir' }) || '';
    if (b.checked && !datos.carpeta) { b.checked = false; return; }
    return api('ftp', { ...datos, activar: b.checked }).then(refrescar);
  },
  'ftp-carpeta': async () => {
    const datos = datosFtp(), c = await explorarModal({ titulo: 'Carpeta que quieres compartir' });
    if (c) api('ftp', { ...datos, activar: false, carpeta: c }).then(refrescar).catch(e => aviso(e.message, 'error'));
  },
  'cancelar-descarga': b => api('conecta/cancelar', { id: b.dataset.id }).then(refrescar),
  'cancelar-tarea': b => api('tarea/cancelar', { id: +b.dataset.id }).then(refrescar),
  velocidad: b => api('velocidad', { nombre: b.dataset.v }).then(refrescar).catch(e => aviso(e.message, 'error')),
  autoarranque: b => api('autoarranque', { activar: b.checked }).then(refrescar),
  'guardar-equipo': () => api('ajustes', { equipo: $('#equipo').value }).then(() => aviso('Guardado', 'ok')).catch(e => aviso(e.message, 'error')),
  'guardar-excluir': () => api('ajustes', { excluir: $('#excluir').value.split('\n') }).then(() => aviso('Guardado', 'ok')).catch(e => aviso(e.message, 'error')),
};

Object.assign(A, A_CHAT, A_ESCRITORIO, A_MOVIL);

document.addEventListener('click', e => {
  const b = e.target.closest('[data-accion]');
  if (!b || b.closest('.velo')) return;
  if (b.type !== 'checkbox') e.preventDefault();
  const f = A[b.dataset.accion], marcada = b.checked;
  if (f) (async () => f(b, e))().catch(er => { if (b.type === 'checkbox') b.checked = !marcada; aviso(er.message, 'error'); });
});
addEventListener('unhandledrejection', e => { if (e.reason instanceof Error) { e.preventDefault(); aviso(e.reason.message, 'error'); } });     // nada falla en silencio

/* ---------- arrastrar y soltar */
const zona = $('#zona-soltar');
['dragenter', 'dragover'].forEach(t => zona.addEventListener(t, e => { e.preventDefault(); zona.classList.add('encima'); }));
['dragleave', 'drop'].forEach(t => zona.addEventListener(t, () => zona.classList.remove('encima')));
zona.addEventListener('drop', e => { e.preventDefault(); soltados(e.dataTransfer).then(enviarArchivos).catch(er => aviso(er.message, 'error')); });
addEventListener('dragover', e => e.preventDefault());
addEventListener('drop', e => e.preventDefault());
['archivos', 'carpeta'].forEach(id => $('#' + id).addEventListener('change', e => { enviarArchivos(e.target.files); e.target.value = ''; }));
$('#texto-mensaje').addEventListener('keydown', e => { if (e.key === 'Enter') A['enviar-texto'](); });

prepararChat();
prepararEscritorio();
entrar().then(() => { ir(); tick(); });
