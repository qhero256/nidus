'use strict';
/* Nidus · la única página que ve un móvil sin vincular. El código llega en la parte «#» de la dirección, que no viaja por la red. */
(() => {
  const $ = id => document.getElementById(id), ua = navigator.userAgent;
  const enApp = /NidusApp/.test(ua), android = /Android/.test(ua), iphone = /iPhone|iPad/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  const codigo = (location.hash.match(/^#v=([a-z0-9-]{1,40})$/i) || [])[1] || '';
  history.replaceState(null, '', '/');                      // que no quede en el historial
  if (enApp) return void (location.href = 'nidus://vincular');      // la app tiene su propia pantalla, que además comprueba la clave del PC

  $('v-codigo').value = codigo;
  $('v-nombre').value = iphone ? (/iPhone/.test(ua) ? 'Mi iPhone' : 'Mi iPad') : android ? 'Mi Android' : 'Mi navegador';
  if (codigo) $('v-intro').textContent = 'Ponle un nombre para reconocerlo en el PC y pulsa «Vincular».';
  $('v-iphone').hidden = !iphone;
  $('v-app').hidden = !(android && document.documentElement.classList.contains('con-apk'));
  document.querySelectorAll('.v-abrir').forEach(a => { a.href = 'nidus://vincular?' + new URLSearchParams({ d: location.host, c: codigo }); });

  $('v-forma').addEventListener('submit', async e => {
    e.preventDefault();
    const b = e.target.querySelector('button'), fallo = $('v-error');
    b.disabled = true; fallo.hidden = true;
    try {
      const r = await fetch('/vincular', { method: 'POST', headers: { 'X-Nidus': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ codigo: $('v-codigo').value, nombre: $('v-nombre').value }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || 'No se pudo vincular.');
      location.reload();
    } catch (er) {
      fallo.textContent = er instanceof TypeError ? 'No llego al PC. Mira que esté encendido y que los dos estéis en la misma wifi.' : er.message;
      fallo.hidden = false; b.disabled = false;
    }
  });
})();
