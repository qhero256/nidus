'use strict';
/* Nidus · escritorio remoto: la sección, la petición de entrar y el visor del otro PC. Se carga antes que app.js. */

const ES = { v: null, preguntado: '' };
const TECLAS_RAPIDAS = [['Alt + Tab', ['AltLeft', 'Tab']], ['Tecla Windows / Super', ['MetaLeft']], ['Ctrl + Mayús + Esc', ['ControlLeft', 'ShiftLeft', 'Escape']],
  ['Alt + F4', ['AltLeft', 'F4']], ['Ctrl + W', ['ControlLeft', 'KeyW']], ['F11', ['F11']], ['Esc', ['Escape']], ['Supr', ['Delete']], ['Impr Pant', ['PrintScreen']]];
const esMac = /mac/i.test(navigator.platform || '');

/* ---------- la sección */
function pintarEscritorio() {
  const e = E.escritorio; if (!e) return;
  const x = (k, t, d) => `<div class="ajuste"><div>${t}<small>${d}</small></div><label class="interruptor"><input type="checkbox" data-esc="${k}" ${e[k] ? 'checked' : ''}><span></span></label></div>`;
  const barra = $('#esc-barra');
  const enseña = !!e.sesion && !ES.v;     // con el visor abierto taparía su barra
  barra.hidden = !enseña; document.body.classList.toggle('con-visita', enseña);
  if (enseña) pon(barra, `${ico('pc')}<span>${e.sesion.control ? `<b>${esc(e.sesion.nombre)}</b> está manejando el PC desde las ${reloj(e.sesion.desde)}` : `<b>${esc(e.sesion.nombre)}</b> está viendo el PC desde las ${reloj(e.sesion.desde)}`}</span><button class="boton chico" data-accion="esc-cortar">Cortar ahora</button>`);
  if (e.pendiente && e.pendiente.id !== ES.preguntado) { ES.preguntado = e.pendiente.id; preguntarEntrada(e.pendiente); }
  if (seccion() !== 'escritorio') return;

  const gente = E.chat.personas.filter(p => p.estado === 'ok');
  const suyo = !ES_MOVIL ? '' : `<div class="lista" style="margin-bottom:8px"><div class="item ${e.activo ? 'clic' : ''}" ${e.activo ? 'data-accion="esc-este"' : ''}>${ico('pc', 'grande')}<div class="nombre" style="white-space:normal"><b>${esc(E.movil.pc)}</b>
    <small>${e.impide ? esc(e.impide) : e.activo ? 'Tu PC. Pulsa para verlo y manejarlo' : 'Tu PC. Para entrar, enciende antes «Escritorio remoto» en él'}</small></div></div></div>`;
  pon($('#esc-entrar'), `${suyo}<div class="titulo-lista"><h3>Entrar en otro PC</h3><button class="boton chico" data-accion="esc-otro">+ Otro PC</button></div>
    <p class="suave">Tiene que tener Nidus abierto y el escritorio remoto encendido. Necesitas la clave que se ve allí.</p>
    ${gente.length ? `<div class="lista">${gente.map(p => `<div class="item clic" data-accion="esc-conectar" data-c="${p.clave}">${cara(p)}<div class="nombre">${esc(p.nombre)}<small>${p.en_linea ? VIAS[p.via] || 'Conectado' : 'Pulsa para buscarlo'}</small></div>${ico('pc')}</div>`).join('')}</div>`
      : `<div class="vacio">${ico('pc')}<p>Añade primero el otro PC: elígelo si está en tu red o con su usuario de Nidus.</p></div>`}`);
  pon($('#esc-dejar'), `<h3>Dejar entrar en este PC</h3>${e.impide ? `<p class="nota">${esc(e.impide)}</p>` : `
    ${x('activo', 'Escritorio remoto encendido', 'Apagado, nadie puede ni intentarlo.')}
    ${!e.activo ? '' : `<div class="esc-clave">${e.fija ? `<small class="suave">Clave para entrar</small><b class="propia">Tu clave propia</b>` : `<small class="suave">Clave para entrar (cambia tras cada visita)</small><b class="seleccionable">${esc(e.clave)}</b>`}
        <div class="fila-botones">${e.fija ? '<button class="boton chico" data-accion="esc-aleatoria">Usar una aleatoria</button><button class="boton chico" data-accion="esc-propia">Cambiarla</button>'
          : '<button class="boton chico" data-accion="esc-copiar">Copiar</button><button class="boton chico" data-accion="esc-otra">Otra</button><button class="boton chico" data-accion="esc-propia">Poner la mía</button>'}</div></div>
      ${x('control', 'Permitir ratón y teclado', 'Apagado, solo podrán mirar.')}
      ${e.fija ? x('sin_nadie', 'Entrar sin nadie delante', 'Para tus propios PC. Las personas de tu chat que sepan tu clave entran sin que nadie lo acepte.') : ''}`}`}`);
  pon($('#esc-accesos'), e.accesos.length ? `<h3>Últimas conexiones a este PC</h3><div class="lista">${e.accesos.map(a => `<div class="item">${ico(a.control ? 'llave' : 'pc')}<div class="nombre">${esc(a.nombre)}<small>${dia(a.desde)} · ${reloj(a.desde)} – ${reloj(a.hasta)} · ${a.control ? 'con ratón y teclado' : 'solo mirando'}</small></div></div>`).join('')}</div>` : '');
  $('#esc-accesos').hidden = !e.accesos.length;
}

function entrarEn(clave) { const p = E.chat.personas.find(x => x.clave === clave); if (p) conectarEscritorio(p); }

function preguntarEntrada(p) {
  let dicho = false;
  const m = modal(`<h2>${p.control ? `${esc(p.nombre)} quiere manejar este PC` : `${esc(p.nombre)} quiere ver este PC`}</h2>
    <p>${p.control ? 'Podrá usar el ratón y el teclado, abrir tus archivos y ver todo lo que tengas en pantalla.' : 'Verá todo lo que tengas en pantalla.'} Podrás cortarlo cuando quieras.</p>
    ${p.conocido ? '' : '<p class="nota"><b>No está en tus contactos.</b> El nombre lo ha elegido esa persona. Si no esperabas esta conexión, o alguien te ha llamado para pedírtela, di que no: es la estafa más habitual.</p>'}
    <div class="pie"><button class="boton" data-m="no">No</button><button class="boton ${p.control ? '' : 'primario'}" data-m="ver">Solo mirar</button>${p.control ? '<button class="boton primario" data-m="control">Dejar que lo maneje</button>' : ''}</div>`);
  m.addEventListener('click', e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    dicho = true; m.cerrar(); api('escritorio/responder', { id: p.id, permiso: b.dataset.m }).then(refrescar).catch(fallo);
  });
  const espera = () => E.escritorio.pendiente && E.escritorio.pendiente.id === p.id, t = setInterval(() => { if (!espera()) m.cerrar(); }, 500);
  m.addEventListener('cerrado', () => {
    clearInterval(t);
    if (!dicho && espera()) api('escritorio/responder', { id: p.id, permiso: 'no' }).then(refrescar).catch(fallo);      // cerrar sin elegir es decir que no
  });
}

function claveEscritorio() {
  const m = modal(`<h2>Tu clave para entrar</h2><p class="suave">Al menos 10 caracteres. Mejor una frase que no uses en ningún otro sitio. Nidus no la guarda: solo lo necesario para comprobarla.</p>
    <label class="campo">Clave<input id="esc-k1" type="password" autocomplete="new-password"></label><label class="campo">Repítela<input id="esc-k2" type="password" autocomplete="new-password"></label>
    <div class="pie"><button class="boton" data-m="no">Cancelar</button><button class="boton primario" data-m="si">Guardar</button></div>`);
  const va = async () => {
    const a = $('#esc-k1', m).value, b = $('#esc-k2', m).value;
    if (a !== b) return aviso('Las dos no son iguales.', 'error');
    if (!a.trim()) return aviso('Escribe una clave.', 'error');
    try { await api('escritorio/clave', { propia: a }); m.cerrar(); refrescar(); aviso('Clave guardada', 'ok'); } catch (e) { fallo(e); }
  };
  $('#esc-k1', m).focus();
  conIntro(m, va);
  m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) b.dataset.m === 'si' ? va() : m.cerrar(); });
}

function conectarEscritorio(p) {
  if (!p) return;
  const m = modal(`<h2>${p.clave === 'pc' ? `Entrar en ${esc(p.nombre)}` : `Entrar en el PC de ${esc(p.nombre)}`}</h2><p class="suave">La clave se ve en su Nidus, en «Escritorio remoto». ${ES_MOVIL ? 'Tu PC la usa solo para demostrar que la sabes y no la guarda.' : 'No sale de este PC: solo se demuestra que la sabes.'}</p>
    <label class="campo">Clave<input id="esc-clave" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="Por ejemplo: k7m-p92-xqa"></label>
    <label class="opcion-linea"><input type="checkbox" id="esc-mirar"> Solo mirar, sin tocar nada</label>
    <div class="pie"><button class="boton" data-m="no">Cancelar</button><button class="boton primario" data-m="si">Conectar</button></div>`);
  const va = async () => {
    try {
      const r = await api('escritorio/conectar', { clave: p.clave, contra: $('#esc-clave', m).value, control: !$('#esc-mirar', m).checked });
      m.cerrar(); abrirVisor(r, p);
    } catch (e) { fallo(e); }
  };
  $('#esc-clave', m).focus();
  conIntro(m, va);
  m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) b.dataset.m === 'si' ? va() : m.cerrar(); });
}

/* ---------- el visor */
function abrirVisor(r, persona) {
  if (ES.v) ES.v.cerrar();
  const d = document.createElement('div'), pend = [], bajas = new Set();
  let ocupado = false, vivo = true, control = false, mac = false, pantallas = [], cual = 0, zoom = 1, cx = 32768, cy = 32768;
  d.className = 'visor';
  d.innerHTML = `<div class="v-barra"><b>${esc(r.nombre)}</b><span class="v-estado">Conectando…</span><span class="v-hueco"></span>
      <select data-v="pantalla" title="Pantalla" hidden></select>
      <select data-v="calidad" title="Calidad"><option value="fluida">Más fluida</option><option value="normal" selected>Equilibrada</option><option value="nitida">Más nítida</option></select>
      <button class="boton icono" data-v="zoom" title="Acercar">${ico('buscar')}</button><button class="boton icono solo-control" data-v="teclado" title="Teclado">${ico('teclado')}</button>
      <button class="boton icono solo-control" data-v="teclas" title="Teclas especiales">${ico('mas')}</button><button class="boton icono solo-control" data-v="porta" title="Copiar y pegar">${ico('copiar')}</button>
      <button class="boton icono" data-v="archivo" title="Enviar un archivo">${ico('subir')}</button><button class="boton icono" data-v="completa" title="Pantalla completa">${ico('ampliar')}</button>
      <button class="boton peligro" data-v="cerrar">Desconectar</button></div>
    <div class="v-caja"><div class="v-lienzo"><canvas width="16" height="9"></canvas><i class="v-puntero" hidden></i></div><div class="v-mensaje"><span class="giro"></span><p>Buscando a ${esc(r.nombre)}…</p></div>
      <textarea class="v-teclado" autocapitalize="off" autocomplete="off" autocorrect="off" spellcheck="false" aria-label="Teclado"></textarea></div>`;
  document.body.appendChild(d);
  const lienzo = $('canvas', d), ctx = lienzo.getContext('2d', { alpha: false }), caja = $('.v-caja', d), tecl = $('.v-teclado', d), puntero = $('.v-puntero', d), hoja = $('.v-lienzo', d);
  const mensaje = (t, final) => { const m = $('.v-mensaje', d); m.hidden = !t; m.innerHTML = final ? `<p>${esc(t)}</p><button class="boton primario" data-v="cerrar">Cerrar</button>` : `<span class="giro"></span><p>${esc(t)}</p>`; };
  const estadoV = t => { $('.v-estado', d).textContent = t; };

  /* lo que se manda, en orden y de una petición en una */
  function manda(o) { if (vivo) { pend.push(o); bombea(); } }
  const evento = (...l) => control && manda({ t: 'e', l: [l] });
  async function bombea() {
    if (ocupado) return;
    ocupado = true;
    while (pend.length && vivo) {
      const l = [];
      for (const o of pend.splice(0)) {
        const u = l[l.length - 1];
        if (o.t === 'e' && u && u.t === 'e' && u.l.length < 150) {
          if (o.l[0][0] === 'm' && u.l[u.l.length - 1][0] === 'm') u.l.pop();     // solo cuenta el último movimiento seguido
          u.l.push(...o.l);
        } else l.push(o);
      }
      try { await api('escritorio/orden', { id: r.id, l }); } catch (e) { if (vivo && !/ya no está/.test(e.message)) fallo(e); }
    }
    ocupado = false;
  }

  /* ratón y dedos */
  const punto = e => { const c = lienzo.getBoundingClientRect(); return [(e.clientX - c.left) / c.width * 65535, (e.clientY - c.top) / c.height * 65535].map(n => Math.round(Math.max(0, Math.min(65535, n)))); };
  const dedos = new Map(); let toque = null, resto = [0, 0];
  function marcaPuntero() { puntero.style.left = cx / 655.35 + '%'; puntero.style.top = cy / 655.35 + '%'; }
  function seguir() {   // con zoom, la vista acompaña al puntero
    if (zoom === 1) return;
    const x = cx / 65535 * hoja.offsetWidth, y = cy / 65535 * hoja.offsetHeight, m = 60;
    if (x < caja.scrollLeft + m) caja.scrollLeft = x - m; else if (x > caja.scrollLeft + caja.clientWidth - m) caja.scrollLeft = x - caja.clientWidth + m;
    if (y < caja.scrollTop + m) caja.scrollTop = y - m; else if (y > caja.scrollTop + caja.clientHeight - m) caja.scrollTop = y - caja.clientHeight + m;
  }
  hoja.addEventListener('pointerdown', e => {
    e.preventDefault(); hoja.setPointerCapture(e.pointerId);
    if (e.pointerType !== 'touch') { tecl.focus({ preventScroll: true }); evento('m', ...punto(e)); evento('b', e.button, 1); return; }
    dedos.set(e.pointerId, [e.clientX, e.clientY]);
    if (dedos.size === 1) {     // como un panel táctil: tocar = clic, mantener = clic derecho, tocar y arrastrar = arrastrar
      const doble = toque && Date.now() - toque.fin < 280;
      toque = { x: e.clientX, y: e.clientY, t: Date.now(), movido: false, arrastra: doble, max: 1 };
      if (doble) evento('b', 0, 1);
      toque.largo = setTimeout(() => { if (!toque.movido && !toque.arrastra && dedos.size === 1) { toque.hecho = true; evento('b', 2, 1); evento('b', 2, 0); navigator.vibrate && navigator.vibrate(20); } }, 550);
    } else { toque.max = dedos.size; clearTimeout(toque.largo); }
  });
  hoja.addEventListener('pointermove', e => {
    if (e.pointerType !== 'touch') { if (control) { [cx, cy] = punto(e); evento('m', cx, cy); } return; }
    const a = dedos.get(e.pointerId); if (!a) return;
    const dx = e.clientX - a[0], dy = e.clientY - a[1];
    if (!toque.movido && Math.hypot(e.clientX - toque.x, e.clientY - toque.y) < 8) return;
    toque.movido = true; clearTimeout(toque.largo); dedos.set(e.pointerId, [e.clientX, e.clientY]);
    if (dedos.size === 2) { resto[0] -= dx / 2; resto[1] -= dy / 2; const n = resto.map(v => Math.trunc(v / 14)); if (n[0] || n[1]) { resto = resto.map((v, i) => v - n[i] * 14); evento('r', ...n); } return; }
    if (!control) { caja.scrollLeft -= dx; caja.scrollTop -= dy; return; }
    const k = 1 + Math.min(1.5, Math.hypot(dx, dy) / 12);
    cx = Math.max(0, Math.min(65535, cx + dx * k / hoja.offsetWidth * 65535)); cy = Math.max(0, Math.min(65535, cy + dy * k / hoja.offsetHeight * 65535));
    marcaPuntero(); seguir(); evento('m', Math.round(cx), Math.round(cy));
  });
  const suelta = e => {
    if (e.pointerType !== 'touch') { evento('m', ...punto(e)); evento('b', e.button, 0); return; }
    dedos.delete(e.pointerId); if (dedos.size || !toque) return;
    clearTimeout(toque.largo);
    if (toque.arrastra) { evento('b', 0, 0); if (!toque.movido) { evento('b', 0, 1); evento('b', 0, 0); } toque = null; return; }
    if (!toque.movido && !toque.hecho) { const n = toque.max === 2 ? 2 : 0; evento('b', n, 1); evento('b', n, 0); }
    toque.fin = toque.movido ? 0 : Date.now();
  };
  hoja.addEventListener('pointerup', suelta);
  hoja.addEventListener('pointercancel', e => { dedos.delete(e.pointerId); if (toque) clearTimeout(toque.largo); if (!dedos.size) manda({ t: 'soltar' }); });
  hoja.addEventListener('contextmenu', e => e.preventDefault());
  let rueda = [0, 0];
  caja.addEventListener('wheel', e => {
    if (!control) return;
    e.preventDefault();
    const f = e.deltaMode ? 40 : 1; rueda[0] += e.deltaX * f; rueda[1] += e.deltaY * f;
    const n = rueda.map(v => Math.trunc(v / 60)); if (n[0] || n[1]) { rueda = rueda.map((v, i) => v - n[i] * 60); evento('r', ...n); }
  }, { passive: false });

  /* teclado: las letras van como texto (acentos, eñes y cualquier idioma, sea cual sea el teclado de allí); el resto, como teclas */
  const cod = c => esMac && !mac && /^Meta/.test(c) ? c.replace('Meta', 'Control') : c;
  const baja = c => { c = cod(c); bajas.add(c); evento('k', c, 1); }, sube = c => { c = cod(c); if (bajas.delete(c)) evento('k', c, 0); };
  const soltar = () => { if (bajas.size) { bajas.clear(); manda({ t: 'soltar' }); } };
  const MODS = { ctrlKey: 'ControlLeft', altKey: 'AltLeft', metaKey: 'MetaLeft', shiftKey: 'ShiftLeft' };
  tecl.addEventListener('keydown', e => {
    e.stopPropagation();
    if (!control || e.isComposing || e.key === 'Dead' || e.key === 'Unidentified' || e.keyCode === 229) return;
    const altgr = e.getModifierState && e.getModifierState('AltGraph');
    if (/^(Shift|AltGraph)$/.test(e.key) || /^(Control|Alt|Meta|OS)$/.test(e.key)) { if (e.key !== 'Shift') e.preventDefault(); return; }   // salen con la tecla a la que acompañan
    if (e.key.length === 1 && (altgr || !(e.ctrlKey || e.altKey || e.metaKey))) { if (e.key === ' ') { e.preventDefault(); evento('x', ' '); } return; }
    e.preventDefault();
    for (const [k, c] of Object.entries(MODS)) if (e[k] && !bajas.has(cod(c))) baja(c);
    if (e.code) baja(e.code); else if (/^(Backspace|Enter|Tab|Escape|Delete|Arrow\w+)$/.test(e.key)) { evento('k', e.key, 1); evento('k', e.key, 0); }
  });
  tecl.addEventListener('keyup', e => {
    e.stopPropagation();
    if (/^(Control|Alt|Meta|OS|Shift)$/.test(e.key)) { const m = { Control: 'Control', Alt: 'Alt', Meta: 'Meta', OS: 'Meta', Shift: 'Shift' }[e.key]; sube(m + 'Left'); sube(m + 'Right'); } else if (e.code) sube(e.code);
  });
  const limpia = () => { tecl.value = '··'; tecl.setSelectionRange(2, 2); };      // algo que borrar: así el móvil avisa de «borrar»
  const escrito = () => { const t = tecl.value; if (t.length > 2) evento('x', t.replace(/^·{0,2}/, '')); else if (t.length < 2) { evento('k', 'Backspace', 1); evento('k', 'Backspace', 0); } limpia(); };
  tecl.addEventListener('input', e => { if (!e.isComposing) escrito(); });
  tecl.addEventListener('compositionend', () => setTimeout(() => tecl.value !== '··' && escrito(), 0));
  tecl.addEventListener('paste', e => { e.preventDefault(); const s = e.clipboardData.getData('text'); if (s) evento('x', s.slice(0, 4000)); });
  tecl.addEventListener('blur', soltar); limpia();

  /* barra */
  const medir = () => { const an = caja.clientWidth, al = caja.clientHeight, f = Math.min(an / lienzo.width, al / lienzo.height) * zoom; hoja.style.width = lienzo.width * f + 'px'; hoja.style.height = lienzo.height * f + 'px'; };
  const alMedir = new ResizeObserver(medir); alMedir.observe(caja);
  function ponPantallas() {
    const s = $('[data-v=pantalla]', d); s.hidden = pantallas.length < 2;
    s.innerHTML = pantallas.map((p, i) => `<option value="${i}">Pantalla ${i + 1}</option>`).join('') + '<option value="-1">Todas</option>'; s.value = cual = Math.min(cual, pantallas.length - 1);
  }
  const ver = () => manda({ t: 'ver', calidad: $('[data-v=calidad]', d).value, pantalla: +cual });
  d.addEventListener('change', e => { if (e.target.dataset.v === 'pantalla') cual = +e.target.value; ver(); tecl.focus({ preventScroll: true }); });
  d.addEventListener('click', async e => {
    const b = e.target.closest('button[data-v]'); if (!b) return;
    const k = b.dataset.v, raiz = document.documentElement;        // a pantalla completa va la página entera: así se ven los menús y los avisos
    if (k === 'cerrar') cerrar();
    else if (k === 'zoom') { zoom = zoom >= 3 ? 1 : zoom + 1; medir(); seguir(); }
    else if (k === 'teclado') tecl.focus();
    else if (k === 'completa') document.fullscreenElement ? document.exitFullscreen() : raiz.requestFullscreen && raiz.requestFullscreen().then(() => navigator.keyboard && navigator.keyboard.lock && navigator.keyboard.lock()).catch(() => {});
    else if (k === 'teclas') menu(b, TECLAS_RAPIDAS.map(([t, l]) => ({ ico: 'teclado', texto: t, hacer: () => { l.forEach(c => evento('k', c, 1)); [...l].reverse().forEach(c => evento('k', c, 0)); tecl.focus(); } })));
    else if (k === 'porta') menu(b, ES_MOVIL ? [{ ico: 'subir', texto: 'Escribir o pegar un texto allí', hacer: () => textoAlli() }, { ico: 'bajar', texto: 'Traer lo que hay copiado allí', hacer: () => manda({ t: 'dame' }) }] : [{ ico: 'subir', texto: 'Llevar allí lo que tengo copiado', hacer: () => manda({ t: 'pegar' }) }, { ico: 'bajar', texto: 'Traer lo que hay copiado allí', hacer: () => manda({ t: 'dame' }) }]);
    else if (k === 'archivo') {
      const ruta = ES_MOVIL ? '' : await explorarModal({ titulo: `Enviar un archivo a ${r.nombre}`, archivos: true, carpetas: false });
      if (ES_MOVIL && persona.clave === 'pc') { const l = await pedirArchivos(); if (l.length) alPC(l, f => '/api/subir?' + q({ nombre: f.name }), 'Guardado en tu PC'); }
      else if (ES_MOVIL) { cerrar(); abrirConversacion(persona.clave); } else if (ruta) api('chat/archivo', { clave: persona.clave, ruta }).then(() => aviso('Lo tiene en el chat, para descargarlo', 'ok')).catch(fallo);
    }
  });

  /* el portapapeles del móvil no se puede leer solo: pasa por una ventana */
  function textoAlli() {
    const m = modal(`<h2>Pegar un texto en ${esc(r.nombre)}</h2><label class="campo">Texto<textarea id="v-texto" rows="6" maxlength="100000"></textarea></label>
      <div class="pie"><button class="boton" data-m="no">Cancelar</button><button class="boton primario" data-m="si">Dejarlo en su portapapeles</button></div>`);
    $('#v-texto', m).focus();
    m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (!b) return; const s = $('#v-texto', m).value; if (b.dataset.m === 'si' && s) manda({ t: 'pegar', s }); m.cerrar(); });
  }
  function copiadoAlli(s) {
    const m = modal(`<h2>Copiado en ${esc(r.nombre)}</h2><textarea rows="8" readonly>${esc(s)}</textarea><div class="pie"><button class="boton" data-m="no">Cerrar</button><button class="boton primario" data-m="si">Copiar</button></div>`);
    m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (!b) return; if (b.dataset.m === 'si') copiar(s); m.cerrar(); });
  }

  /* lo que llega: tamaño (4), tipo (1) y contenido */
  async function cuadro(b) {
    const v = new DataView(b.buffer, b.byteOffset, b.byteLength), an = v.getUint16(4), al = v.getUint16(6), n = v.getUint16(8), zonas = [];
    for (let i = 0, p = 10; i < n; i++) { const t = v.getUint32(p + 8); zonas.push([v.getUint16(p), v.getUint16(p + 2), createImageBitmap(new Blob([b.subarray(p + 12, p + 12 + t)], { type: 'image/jpeg' }))]); p += 12 + t; }
    if (lienzo.width !== an || lienzo.height !== al) { const viejo = await createImageBitmap(lienzo); lienzo.width = an; lienzo.height = al; ctx.drawImage(viejo, 0, 0, an, al); medir(); }
    for (const [x, y, im] of zonas) { const m = await im; ctx.drawImage(m, x, y); m.close(); }
    manda({ t: 'ok' });
  }
  function orden(o) {
    if (o.error) { mensaje(o.error, true); estadoV('Desconectado'); vivo = false; return; }
    if (o.t === 'espera') mensaje('Esperando a que lo acepten en el otro PC…');
    else if (o.t === 'listo') {
      control = !!o.control; mac = o.sistema === 'darwin'; pantallas = Array.isArray(o.pantallas) ? o.pantallas : []; ponPantallas(); mensaje(''); d.classList.toggle('mira', !control);
      estadoV(control ? '' : 'Solo mirando'); puntero.hidden = control && matchMedia('(pointer: fine)').matches; if (!ES_MOVIL) tecl.focus({ preventScroll: true });
    } else if (o.t === 'pantallas' && Array.isArray(o.l)) { pantallas = o.l; ponPantallas(); }
    else if (o.t === 'raton' && Array.isArray(o.p) && (!control || !dedos.size)) { if (!(control && matchMedia('(pointer: fine)').matches)) { cx = +o.p[0] || 0; cy = +o.p[1] || 0; marcaPuntero(); } }
    else if (o.t === 'aviso') aviso(String(o.s).slice(0, 200));
    else if (o.t === 'copiado' && ES_MOVIL) copiadoAlli(String(o.s).slice(0, 1e6));
    else if (o.t === 'puesto') aviso('Ya está en su portapapeles: pégalo allí.', 'ok');
  }
  (async () => {
    try {
      const res = await fetch('/api/escritorio/flujo?' + q({ id: r.id }), { headers: cabeceras() });
      if (!res.ok) throw 0;
      const lee = res.body.getReader(); let buf = new Uint8Array(0);
      while (vivo) {
        const { done, value } = await lee.read(); if (done) break;
        const j = new Uint8Array(buf.length + value.length); j.set(buf); j.set(value, buf.length); buf = j;
        while (buf.length >= 5) {
          const n = new DataView(buf.buffer, buf.byteOffset).getUint32(0); if (buf.length < 5 + n) break;
          const c = buf.subarray(5, 5 + n), bin = buf[4]; buf = buf.subarray(5 + n);
          if (bin) await cuadro(c); else orden(JSON.parse(new TextDecoder().decode(c)));
        }
      }
    } catch { /* se cortó: se dice abajo */ }
    if (vivo && d.isConnected) { mensaje('Se cortó la conexión.', true); estadoV('Desconectado'); }
    vivo = false;
  })();
  function cerrar() {
    vivo = false; alMedir.disconnect(); if (document.fullscreenElement) document.exitFullscreen(); d.remove(); if (ES.v === yo) ES.v = null;
    api('escritorio/cerrar', { id: r.id }).catch(() => {});
  }
  const yo = ES.v = { cerrar };
}

const A_ESCRITORIO = {
  'esc-este': () => conectarEscritorio({ clave: 'pc', nombre: E.movil.pc }),
  'esc-conectar': b => entrarEn(b.dataset.c),
  'esc-otro': () => CH.st && nuevoChat(true),
  'esc-cortar': () => api('escritorio/cortar', {}).then(refrescar).catch(fallo),
  'esc-copiar': () => copiar(E.escritorio.clave),
  'esc-otra': () => api('escritorio/clave', { otra: true }).then(refrescar).catch(fallo),
  'esc-propia': () => claveEscritorio(),
  'esc-aleatoria': () => api('escritorio/clave', { propia: '' }).then(refrescar).catch(fallo),
};
function prepararEscritorio() {
  $('#escritorio').addEventListener('change', async e => {
    const k = e.target.dataset.esc; if (!k) return;
    const si = e.target.checked;
    if (k === 'sin_nadie' && si && !await confirmar('Entrar sin nadie delante', 'Cualquier persona de tu chat que sepa tu clave podrá usar este PC a cualquier hora, sin que nadie lo acepte. Úsalo solo para tus propios equipos.', 'Activar', true)) { e.target.checked = false; return; }
    try { await api('escritorio/ajustes', { [k]: si }); } catch (er) { e.target.checked = !si; fallo(er); }
    refrescar();
  });
}
