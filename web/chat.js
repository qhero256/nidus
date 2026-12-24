'use strict';
/* Nidus · la sección Chat. Se carga antes que app.js y usa sus piezas ($, esc, api, modal, menu…) al ejecutarse.
   Todo lo que escriben los demás pasa por esc(): nunca llega como HTML. */

const CH = { clave: '', datos: null, rev: -1, st: null, borradores: {}, fotos: new Map(), mas: 0, tecleo: 0, pide: false };
const EMOJIS = '😀 😁 😂 🤣 😊 😍 😘 😎 🤔 😴 😢 😭 😡 😱 🥳 🤗 🙃 😉 👍 👎 👏 🙏 💪 👌 ✌️ 🤝 👋 ❤️ 💚 💙 🔥 ✨ 🎉 🎂 ⭐ ✅ ⚠️ 💡 📷 📎 📞 ⏰ 🚀 ☕ 🍕 🌙 ☀️'.split(' ');
const SEGUROS = /\.(jpe?g|png|gif|webp|bmp|heic|pdf|txt|md|csv|mp3|ogg|opus|m4a|wav|flac|mp4|mkv|webm|avi|mov|docx?|xlsx?|pptx?|od[tsp]|zip|7z|rar)$/i;
const COLORES = ['#0e9f6e', '#2563eb', '#c2410c', '#7c3aed', '#be185d', '#0e7490', '#a16207', '#4d7c0f'];
const VIAS = { red: 'Conectado en tu red', internet: 'Conectado por internet', bluetooth: 'Conectado por Bluetooth' };

const inicial = n => ([...String(n).trim()][0] || '?').toUpperCase();
const cara = p => `<span class="cara" style="background:${COLORES[parseInt(p.clave.slice(0, 2), 16) % COLORES.length]}">${esc(inicial(p.nombre))}${p.en_linea ? '<i></i>' : ''}</span>`;
const reloj = t => new Date(t * 1000).toLocaleTimeString(LOC, { hour: '2-digit', minute: '2-digit' });
function dia(t) {
  const d = new Date(t * 1000), hoy = new Date(), ayer = new Date(Date.now() - 864e5);
  return d.toDateString() === hoy.toDateString() ? 'Hoy' : d.toDateString() === ayer.toDateString() ? 'Ayer'
    : d.toLocaleDateString(LOC, { day: 'numeric', month: 'long', ...(d.getFullYear() === hoy.getFullYear() ? {} : { year: 'numeric' }) });
}
const cuando = t => new Date(t * 1000).toDateString() === new Date().toDateString() ? reloj(t) : new Date(t * 1000).toLocaleDateString(LOC, { day: 'numeric', month: 'short' });
const conEnlaces = t => esc(t).replace(/https?:\/\/(?:(?!&(?:lt|gt|quot|#39);)[^\s<>"'])+/g, u => {   // ya escapado: la dirección se enseña entera, sin disfraz
  let n = u.length; while ('.,:!?)]'.includes(u[n - 1])) n--;        // el punto o el paréntesis final no es de la dirección
  const a = u.slice(0, n);
  return a.endsWith('//') ? u : `<a href="${a}" target="_blank" rel="noopener noreferrer">${a}</a>${u.slice(n)}`;
});
const marcaDe = m => !m.mio ? '' : m.estado === 'pendiente' ? `<span title="Saldrá en cuanto esa persona esté disponible">${ico('reloj')}</span>`
  : `<span class="${m.estado === 'leido' ? 'leido' : ''}" title="${m.estado === 'leido' ? 'Leído' : 'Entregado'}">${ico(m.estado === 'leido' ? 'doble' : 'check')}</span>`;

const personaChat = () => CH.st && CH.st.personas.find(p => p.clave === CH.clave);
const enChat = () => seccion() === 'chat';
const mirando = () => enChat() && CH.clave && !document.hidden && (ES_MOVIL || document.hasFocus());    // en el móvil no hay foco hasta tocar un campo

function pintarInsigniaChat() { $('#ins-chat').textContent = (CH.st || E.chat).nuevos || ''; }

/* Con la sección abierta se pregunta más a menudo, y solo por el chat. */
async function latidoChat() {
  if (enChat()) await refrescarChat();
  setTimeout(latidoChat, enChat() ? (document.hidden ? 4000 : 800) : 1500);
}
async function refrescarChat() {
  if (CH.pide) return;
  CH.pide = true;
  try {
    CH.st = await api('chat/estado');
    if (CH.clave && !personaChat()) cerrarConversacion();
    if (CH.clave && (CH.st.rev !== CH.rev || CH.st.bajando)) {
      const primero = () => CH.datos && CH.datos.mensajes.length ? CH.datos.mensajes[0].n : 0;
      const de = CH.clave, desde = primero(), d = await api('chat/mensajes?' + q({ clave: de, desde }));       // todo lo que está a la vista: lo antiguo también cambia
      if (de === CH.clave && desde === primero()) { CH.datos = { mensajes: d.mensajes, mas: d.mas }; CH.rev = d.rev; }
    }
    if (mirando()) api('chat/visto', { clave: CH.clave }).catch(() => {});
    pintarChat();
  } catch { /* lo cuenta el panel de la izquierda */ } finally { CH.pide = false; }
}

function pintarChat() {
  if (!CH.st || !enChat()) return;
  pintarInsigniaChat();
  const s = CH.st, p = personaChat();
  $('#chat').classList.toggle('con-persona', !!p);
  const co = E.conecta;
  $('#ch-yo').hidden = !!s.roto || !s.activo;
  pon($('#ch-yo'), !co.activo ? `<small>${ES_MOVIL ? 'Para que te escriban desde fuera de tu red, enciende «Por internet» en el PC.' : 'Para que te escriban desde fuera de tu red, enciende «Por internet».'}</small><button class="boton chico solo-pc" data-accion="conecta-si">Encender</button>`
    : co.usuario ? `<div class="nombre"><small>Tu usuario</small><b class="usuario seleccionable">${esc(co.usuario)}</b></div><button class="boton chico icono solo-pc" data-accion="mi-usuario" title="Cambiar tu nombre">${ico('lapiz')}</button><button class="boton chico icono" data-accion="copiar" data-t="${esc(co.usuario)}" title="Copiar tu usuario">${ico('copiar')}</button>`
    : '<small>Preparando tu usuario…</small>');
  pon($('#ch-lista'), s.roto ? `<div class="vacio">${ico('mensaje')}<p>${esc(s.roto)}</p></div>` : !s.activo ? `<div class="vacio">${ico('mensaje')}<p>El chat está apagado.${ES_MOVIL ? ' Enciéndelo en el PC.' : ''}</p><button class="boton primario solo-pc" data-accion="ch-encender">Encender</button></div>`
    : s.personas.length ? s.personas.map(x => `<div class="contacto ${x.clave === CH.clave ? 'elegido' : ''}" data-accion="ch-abrir" data-c="${x.clave}">${cara(x)}
      <div class="nombre"><b>${esc(x.nombre)}${x.comprobada ? ico('escudo') : ''}</b><small>${x.escribiendo ? '<em>escribiendo…</em>' : x.estado === 'solicitud' ? '<em>Quiere hablar contigo</em>' : x.estado === 'bloqueado' ? 'Bloqueado'
        : x.ultimo ? (x.ultimo.mio ? 'Tú: ' : '') + (x.ultimo.tipo === 'borrado' ? 'Mensaje eliminado' : (x.ultimo.tipo === 'archivo' ? '📎 ' : '') + esc(x.ultimo.texto)) : 'Sin mensajes todavía'}</small></div>
      <div class="lado"><small>${x.ultimo ? cuando(x.ultimo.hora) : ''}</small>${x.nuevos ? `<span class="insignia">${x.nuevos}</span>` : ''}</div></div>`).join('')
      : `<div class="vacio">${ico('mensaje')}<p>Habla de PC a PC: sin cuentas y cifrado de extremo a extremo.</p><button class="boton primario" data-accion="ch-nuevo">Empezar un chat</button></div>`);
  if (!p) { pon($('#ch-cabeza'), ''); pon($('#ch-mensajes'), `<div class="vacio">${ico('mensaje')}<p>Elige una conversación.</p></div>`); $('#ch-pie').hidden = true; return; }

  const estado = p.escribiendo ? 'escribiendo…' : p.en_linea ? VIAS[p.via] || 'Conectado' : 'Sin conexión: tus mensajes saldrán cuando vuelva';
  pon($('#ch-cabeza'), `<button class="boton icono volver" data-accion="ch-volver" title="Volver">${ico('atras')}</button>${cara(p)}
    <div class="nombre"><b>${esc(p.nombre)}${p.comprobada ? ico('escudo') : ''}</b><small class="suave">${p.estado === 'ok' ? estado : p.estado === 'solicitud' ? 'No está en tus contactos' : 'Bloqueado'}</small></div>
    ${p.estado === 'ok' ? `<button class="boton icono" data-accion="ch-escritorio" title="Ver o controlar su PC">${ico('pc')}</button>` : ''}<button class="boton icono" data-accion="ch-menu" title="Más opciones">${ico('mas')}</button>`);

  const caja = $('#ch-mensajes'), abajo = caja.scrollHeight - caja.scrollTop - caja.clientHeight < 90, deOtro = caja.dataset.c !== CH.clave;
  let previo = '';
  const lineas = (CH.datos ? CH.datos.mensajes : []).map(m => {
    const d = dia(m.hora), corte = d !== previo ? `<div class="dia"><span>${d}</span></div>` : ''; previo = d;
    return corte + burbuja(m);
  }).join('');
  const antes = caja.scrollHeight;
  pon(caja, (CH.datos && CH.datos.mas ? '<div class="dia"><a data-accion="ch-antes">Ver mensajes anteriores</a></div>' : '') + (lineas || (CH.datos ? '<div class="vacio">Todavía no hay mensajes. ¡Saluda!</div>' : ''))
    + (p.estado === 'solicitud' ? `<div class="tarjeta solicitud-chat"><b>¿Hablas con ${esc(p.nombre)}?</b><p class="suave">No está en tus contactos. No sabrá nada de ti ni si lo has leído hasta que aceptes, y no puede enviarte archivos. El nombre lo ha elegido esa persona: si dice ser alguien que conoces, compruébalo por otro medio.</p>
      <div class="fila-botones"><button class="boton primario" data-accion="ch-aceptar" data-si="1">Aceptar</button><button class="boton" data-accion="ch-aceptar" data-si="0">Borrar</button><button class="boton peligro" data-accion="ch-bloquear" data-si="1">Bloquear</button></div></div>`
      : p.estado === 'bloqueado' ? '<div class="dia"><span>No recibes nada de esta persona.</span> <a data-accion="ch-bloquear" data-si="0">Desbloquear</a></div>' : ''));
  if (deOtro || abajo) caja.scrollTop = caja.scrollHeight;
  else if (CH.mas) caja.scrollTop += caja.scrollHeight - antes;
  CH.mas = 0; caja.dataset.c = CH.clave;
  $('#ch-pie').hidden = p.estado !== 'ok';
  if (deOtro) { const t = $('#ch-texto'); crecer(t); if (matchMedia('(min-width: 761px)').matches) t.focus(); }
  ponerFotos(caja);
}

function burbuja(m) {
  let c;
  if (m.tipo === 'borrado') c = '<em class="suave">Mensaje eliminado</em>';
  else if (m.tipo === 'archivo') {
    const foto = m.imagen && m.ruta ? `<div class="foto" data-foto="${m.id}" data-accion="ch-ver-foto" data-id="${m.id}"></div>` : '';
    const bot = m.bajando != null ? `<div class="barra verde"><i style="width:${m.bajando}%"></i></div><small>${m.bajando} % · <a data-accion="ch-parar" data-id="${m.id}">Cancelar</a></small>`
      : m.mio ? (m.ruta ? '' : '<small class="nota">Ya no está en su sitio: no podrá descargarlo.</small>')
        : m.ruta && ES_MOVIL ? `<button class="boton chico" data-accion="mov-chat" data-id="${m.id}">${ico('bajar')}Guardar en el móvil</button>`
        : m.ruta ? (SEGUROS.test(m.ruta) ? `<a data-accion="abrir" data-r="${esc(m.ruta)}">Abrir</a> · ` : '') + `<a data-accion="ch-carpeta">Ver en la carpeta</a>`
          : `<button class="boton chico" data-accion="ch-bajar" data-id="${m.id}">${ico('bajar')}${ES_MOVIL ? 'Descargar en el PC' : 'Descargar'}</button>${m.error ? `<small class="nota">${esc(m.error)}</small>` : ''}`;
    c = `${foto}<div class="adjunto">${ico('archivo')}<div><b>${esc(m.texto)}</b><small>${tam(m.tam)}</small></div></div>${bot}`;
  } else c = conEnlaces(m.texto);
  return `<div class="burbuja ${m.mio ? 'mia' : ''}" data-id="${m.id}"><div class="cuerpo seleccionable">${c}</div><div class="sello"><a data-accion="ch-opciones" data-id="${m.id}" title="Opciones">${ico('mas')}</a>${reloj(m.hora)}${marcaDe(m)}</div></div>`;
}

/* Las fotos se piden con la cabecera de seguridad, así que no pueden ir en un <img src> normal. */
function ponerFotos(caja) {
  $$('[data-foto]:empty', caja).forEach(async d => {
    const id = d.dataset.foto;
    if (!CH.fotos.has(id)) CH.fotos.set(id, fetch('/api/chat/imagen?' + q({ clave: CH.clave, id }), { headers: cabeceras() }).then(r => { if (!r.ok) throw 0; return r.blob(); }).then(b => URL.createObjectURL(b)));
    try {
      const u = await CH.fotos.get(id), i = new Image(), abajo = caja.scrollHeight - caja.scrollTop - caja.clientHeight < 120;
      i.onload = () => { if (abajo) caja.scrollTop = caja.scrollHeight; };
      i.alt = 'Foto'; i.src = u; if (!d.firstChild) d.appendChild(i);
    } catch { CH.fotos.delete(id); d.remove(); }
  });
}

function crecer(t) { t.style.height = 'auto'; t.style.height = Math.min(150, t.scrollHeight + 2) + 'px'; }
function dejarConversacion(clave) {      // guarda lo que se estaba escribiendo y suelta la memoria de las fotos
  const t = $('#ch-texto');
  if (CH.clave) CH.borradores[CH.clave] = t.value;
  CH.fotos.forEach(p => p.then(u => URL.revokeObjectURL(u), () => {})); CH.fotos.clear();
  Object.assign(CH, { clave, datos: null, rev: -1 });
  t.value = CH.borradores[clave] || '';      // ya: si no, Intro mandaría a esta persona lo escrito para la otra
  pon($('#ch-mensajes'), '');
}
function abrirConversacion(clave) {
  dejarConversacion(clave);
  $('#ch-mensajes').dataset.c = '';
  if (enChat()) refrescarChat(); else location.hash = 'chat';
}
function cerrarConversacion() {
  dejarConversacion('');
  pintarChat();
}
async function mandarTexto() {
  const t = $('#ch-texto'), texto = t.value.trim(), clave = CH.clave;
  if (!texto || !clave) return;
  t.value = ''; CH.borradores[clave] = ''; crecer(t);
  try { await api('chat/enviar', { clave, texto }); $('#ch-mensajes').scrollTop = 1e9; refrescarChat(); }
  catch (e) {
    if (CH.clave === clave) { t.value = texto + (t.value ? '\n' + t.value : ''); crecer(t); } else CH.borradores[clave] = texto;     // puede estar ya en otra conversación
    aviso(e.message, 'error');
  }
}
async function mandarArchivos(lista) {   // soltados, pegados o desde el móvil: primero pasan a la carpeta de Nidus
  const clave = CH.clave, p = personaChat();
  if (!p || p.estado !== 'ok') return aviso('Abre primero una conversación.', 'error');
  for (const f of lista) {
    try {
      const barra = x => pon($('#ch-subida'), x == null ? '' : `<small class="suave">Preparando «${esc(f.name)}» · ${Math.round(100 * x / (f.size || 1))} %</small>`);
      barra(0); await subirXHR('/api/chat/subir?' + q({ clave, nombre: f.name || 'imagen.png' }), f, barra); barra(null);
    } catch (e) { pon($('#ch-subida'), ''); aviso(e.message, 'error'); }
  }
  refrescarChat();
}

async function nuevoChat(escritorio) {      // con «escritorio», lo mismo para añadir el PC en el que se quiere entrar
  const filas = (t, l) => l.length ? `<h3 style="margin-top:14px">${t}</h3><div class="lista">${l.join('')}</div>` : '';
  const fila = (id, ic, n, d) => `<div class="item clic" data-m="ir" data-d="${esc(id)}">${ico(ic)}<div class="nombre">${esc(n)}<small>${esc(d)}</small></div></div>`;
  const m = modal(`<h2>${escritorio ? 'Añadir otro PC' : 'Nuevo chat'}</h2><p class="suave">${escritorio ? 'Elige el PC en el que quieres entrar. Tiene que tener Nidus abierto y el escritorio remoto encendido.' : 'La otra persona necesita Nidus abierto. Con quien no está ahora, el mensaje espera y sale solo.'}</p>
    <div data-r="u"></div><div data-r="c"></div><div class="pie"><button class="boton" data-m="cerrar">Cerrar</button></div>`);
  let bt = [];
  const pinta = () => {
    const red = E.destinos.filter(d => d.id.startsWith('r:') && d.modelo === 'Nidus'), con = E.destinos.filter(d => d.contacto);
    pon($('[data-r=u]', m), E.conecta.activo ? `<label class="campo">${escritorio ? 'El usuario de ese PC' : 'Escribe su usuario'}<div class="fila"><input id="ch-usuario" autocapitalize="off" autocomplete="off" spellcheck="false" placeholder="Por ejemplo: ${EJEMPLO_USUARIO}"><button class="boton primario" data-m="usuario">${escritorio ? 'Añadir' : 'Hablar'}</button></div></label>`
      : `<div class="nota fila"><span style="flex:1">${ES_MOVIL ? 'Para encontrar a alguien por su usuario, enciende «Por internet» en el PC.' : 'Para encontrar a alguien por su usuario, enciende «Por internet».'}</span><button class="boton chico solo-pc" data-accion="conecta-si">Encender</button></div>`);
    pon($('[data-r=c]', m), `${filas('En tu red', red.map(d => fila(d.id, 'red', d.nombre, 'Equipo con Nidus')))}${filas('Tus contactos', con.map(d => fila(d.id, 'mundo', d.nombre, d.usuario || 'Por internet')))}
      ${filas('Por Bluetooth', bt.map(b => fila('b:' + b.mac, 'bluetooth', b.nombre, 'Emparejado con este equipo')))}
      ${red.length || con.length || bt.length ? '' : `<div class="vacio">${E.conecta.activo ? 'Todavía no veo a nadie. Abre Nidus en el otro equipo de tu red o escribe su usuario.' : 'Todavía no veo a nadie. Abre Nidus en el otro equipo de tu red.'}</div>`}`);
  };
  pinta(); api('enviar/buscar', {}).catch(() => {}); conIntro(m, () => $('[data-m=usuario]', m).click());
  if (CH.st.ajustes.bluetooth) api('chat/bluetooth').then(r => { bt = r.equipos; pinta(); }).catch(() => {});
  const t = setInterval(pinta, 1500); m.addEventListener('cerrado', () => clearInterval(t));
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    if (b.dataset.m === 'cerrar') return m.cerrar();
    b.style.opacity = .5; b.disabled = true;
    try {
      let destino = b.dataset.d;
      if (b.dataset.m === 'usuario') {
        const k = await altaContacto($('#ch-usuario', m).value);
        if (!k) { b.style.opacity = 1; b.disabled = false; return; }
        destino = 'c:' + k.codigo;
      }
      const r = await api('chat/iniciar', { destino }); if (escritorio) await refrescar(); m.cerrar(); escritorio ? entrarEn(r.clave) : abrirConversacion(r.clave);
    } catch (er) { b.style.opacity = 1; b.disabled = false; aviso(er.message, 'error'); }
  });
}

async function verSeguridad() {
  const f = await api('chat/persona?' + q({ clave: CH.clave }));
  const m = modal(`<h2>Comprobar que es ${esc(f.nombre)}</h2><p class="suave">Comparad este código por teléfono o en persona. Si a los dos os sale igual, nadie se ha metido en medio ni se hace pasar por el otro.</p>
    <div class="codigo-seguro seleccionable">${f.seguridad.replace(/\s/g, '').match(/.{1,5}/g).map(x => `<span>${x}</span>`).join('')}</div>${f.alias && f.alias !== f.nombre ? `<p class="suave">Se llama a sí mismo «${esc(f.alias)}».</p>` : ''}
    <div class="pie"><button class="boton" data-m="0">${f.comprobada ? 'Quitar la marca' : 'Cerrar'}</button><button class="boton primario" data-m="1">Coincide</button></div>`);
  m.addEventListener('click', async e => {
    const b = e.target.closest('[data-m]'); if (!b) return;
    try { if (b.dataset.m === '1' || f.comprobada) await api('chat/persona', { clave: f.clave, comprobada: b.dataset.m === '1' }); } catch (er) { return fallo(er); }
    m.cerrar(); refrescarChat();
  });
}
function renombrar(p) {
  const m = modal(`<h2>Cómo quieres llamarle</h2><label class="campo">Nombre (solo lo ves tú)<input id="ch-nombre" maxlength="40" value="${esc(p.nombre)}"></label>
    <div class="pie"><button class="boton" data-m="no">Cancelar</button><button class="boton primario" data-m="si">Guardar</button></div>`);
  const va = async () => { try { await api('chat/persona', { clave: p.clave, nombre: $('#ch-nombre', m).value }); m.cerrar(); refrescarChat(); } catch (e) { fallo(e); } };
  $('#ch-nombre', m).select();
  conIntro(m, va);
  m.addEventListener('click', e => { const b = e.target.closest('[data-m]'); if (b) b.dataset.m === 'si' ? va() : m.cerrar(); });
}
function ajustesChat() {
  const a = CH.st.ajustes, bt = CH.st.bluetooth, x = (k, t, d, on = a[k]) => `<div class="ajuste"><div>${t}<small>${d}</small></div><label class="interruptor"><input type="checkbox" data-k="${k}" ${on ? 'checked' : ''}><span></span></label></div>`;
  const m = modal(`<h2>Ajustes del chat</h2>${x('activo', 'Chat encendido', 'Apagado, nadie puede escribirte.', CH.st.activo)}${x('leidos', 'Decir que lo he leído', 'Los demás ven cuándo lees sus mensajes.')}
    ${x('desconocidos', 'Recibir solicitudes', 'Quien no conoces puede pedirte hablar. Tú decides.')}
    ${bt.hay ? x('bluetooth', 'Bluetooth, si no hay red', 'Con equipos emparejados y cercanos. Es lento: para texto y archivos pequeños.' + (bt.error ? ' ' + esc(bt.error) : '')) : '<p class="suave">Este equipo no puede usar Bluetooth para el chat.</p>'}
    <p class="suave" style="margin-top:12px">Los mensajes se guardan solo en este PC y en el de la otra persona, en un archivo que solo puede leer tu usuario.</p><div class="pie"><button class="boton primario" data-m="ok">Listo</button></div>`);
  m.addEventListener('change', e => e.target.dataset.k && api('chat/ajustes', { [e.target.dataset.k]: e.target.checked }).then(refrescarChat).catch(er => { e.target.checked = !e.target.checked; fallo(er); }));
  m.addEventListener('click', e => { if (e.target.closest('[data-m]')) m.cerrar(); });
}

const fallo = e => aviso(e.message, 'error');
const conClave = (ruta, d = {}) => api('chat/' + ruta, { clave: CH.clave, ...d }).then(refrescarChat).catch(fallo);
const A_CHAT = {
  'ch-abrir': b => b.dataset.c !== CH.clave && abrirConversacion(b.dataset.c),
  'ch-volver': () => cerrarConversacion(),
  'ch-nuevo': () => CH.st && nuevoChat(),
  'ch-ajustes': () => CH.st && ajustesChat(),
  'ch-encender': () => api('chat/ajustes', { activo: true }).then(refrescarChat).catch(fallo),
  'ch-enviar': () => mandarTexto(),
  'ch-adjuntar': async b => {
    if (ES_MOVIL) return $('#ch-archivo').click();
    const r = await explorarModal({ titulo: 'Elige el archivo que quieres enviar', archivos: true, carpetas: false });
    if (r) conClave('archivo', { ruta: r });
  },
  'ch-emoji': b => {
    const d = document.createElement('div'); d.className = 'menu emojis'; d.innerHTML = EMOJIS.map(e => `<a>${e}</a>`).join(''); document.body.appendChild(d);
    const r = b.getBoundingClientRect(); d.style.left = Math.max(8, Math.min(r.left, innerWidth - d.offsetWidth - 8)) + 'px'; d.style.top = r.top - d.offsetHeight - 8 + 'px';
    d.addEventListener('click', e => { if (e.target.tagName !== 'A') return; const t = $('#ch-texto'); t.setRangeText(e.target.textContent, t.selectionStart, t.selectionEnd, 'end'); crecer(t); t.focus(); });
    setTimeout(() => document.addEventListener('mousedown', function f(e) { if (!d.contains(e.target)) { d.remove(); document.removeEventListener('mousedown', f); } }), 0);
  },
  'ch-bajar': b => conClave('descargar', { id: b.dataset.id }),
  'ch-parar': b => conClave('parar', { id: b.dataset.id }),
  'ch-carpeta': () => api('abrir', { ruta: E.enviar.carpeta }).catch(fallo),
  'ch-ver-foto': b => { const i = $('img', b); if (i) { const m = modal(`<img class="foto-grande" src="${i.src}" alt="Foto">`, true); m.classList.add('visor-foto'); m.addEventListener('click', () => m.cerrar()); } },
  'ch-aceptar': b => conClave('aceptar', { si: b.dataset.si === '1' }),
  'ch-bloquear': b => conClave('bloquear', { si: b.dataset.si === '1' }),
  'ch-antes': async () => {
    const de = CH.clave, antes = CH.datos.mensajes[0].n, d = await api('chat/mensajes?' + q({ clave: de, antes }));
    if (de !== CH.clave || !CH.datos || CH.datos.mensajes[0].n !== antes) return;       // cambió de conversación o pulsó dos veces
    CH.datos = { mensajes: d.mensajes.concat(CH.datos.mensajes), mas: d.mas }; CH.mas = 1; pintarChat();
  },
  'ch-opciones': b => {
    const m = CH.datos.mensajes.find(x => x.id === b.dataset.id), id = m.id;
    menu(b, [...(m.tipo === 'texto' ? [{ ico: 'copiar', texto: 'Copiar', hacer: () => copiar(m.texto) }] : []),
      ...(m.mio && m.tipo !== 'borrado' ? [{ ico: 'papelera', texto: 'Borrar para los dos', peligro: true, hacer: () => conClave('borrar', { id, todos: true }) }] : []),
      { ico: 'papelera', texto: 'Borrar solo aquí', peligro: true, hacer: () => conClave('borrar', { id }) }]);
  },
  'ch-escritorio': () => conectarEscritorio(personaChat()),
  'ch-menu': b => {
    const p = personaChat();
    menu(b, [...(p.estado === 'ok' ? [{ ico: 'escudo', texto: 'Comprobar su identidad', hacer: () => verSeguridad().catch(fallo) }] : []), { ico: 'archivo', texto: 'Cambiar nombre', hacer: () => renombrar(p) },
      { ico: 'papelera', texto: 'Vaciar conversación', peligro: true, hacer: async () => { if (await confirmar('Vaciar conversación', 'Se borran los mensajes de tu PC. La otra persona conserva los suyos.', 'Vaciar', true)) conClave('borrar'); } },
      { ico: 'x', texto: p.estado === 'bloqueado' ? 'Desbloquear' : 'Bloquear', peligro: true, hacer: () => conClave('bloquear', { si: p.estado !== 'bloqueado' }) },
      { ico: 'x', pc: true, texto: 'Quitar del chat', peligro: true, hacer: async () => { if (await confirmar('Quitar del chat', 'Se borran la conversación y la persona de este PC. Si vuelve a escribirte, llegará como solicitud.', 'Quitar', true)) conClave('quitar'); } }]);
  },
};

function prepararChat() {
  const t = $('#ch-texto'), z = $('#ch-conversacion');
  t.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && !ES_MOVIL) { e.preventDefault(); mandarTexto(); } });
  t.addEventListener('input', () => { crecer(t); if (Date.now() - CH.tecleo > 3000 && t.value) { CH.tecleo = Date.now(); api('chat/escribiendo', { clave: CH.clave }).catch(() => {}); } });
  t.addEventListener('paste', e => { const f = [...e.clipboardData.files]; if (f.length) { e.preventDefault(); mandarArchivos(f); } });
  $('#ch-archivo').addEventListener('change', e => { mandarArchivos([...e.target.files]); e.target.value = ''; });
  z.addEventListener('dragover', e => { e.preventDefault(); z.classList.add('encima'); });
  ['dragleave', 'drop'].forEach(n => z.addEventListener(n, () => z.classList.remove('encima')));
  z.addEventListener('drop', e => {
    e.preventDefault();
    if ([...e.dataTransfer.items].some(i => { const x = i.webkitGetAsEntry && i.webkitGetAsEntry(); return x && x.isDirectory; })) return aviso('Por el chat van archivos sueltos. Para una carpeta entera, usa «Enviar».', 'error');
    mandarArchivos([...e.dataTransfer.files]);
  });
  latidoChat();
}
