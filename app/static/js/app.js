/* Comportamiento del lado del navegador: menú, registro sin conexión (RF-034),
   lector QR, asistente por partes (RNF-03) y dictado por voz (RF-035). */
'use strict';

const App = {
  csrf() { const m = document.querySelector('meta[name="csrf-token"]'); return m ? m.content : ''; },
  esc(t) { return String(t ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); },
  uuid() { return (crypto.randomUUID ? crypto.randomUUID() : 'u' + Date.now().toString(36) + Math.random().toString(36).slice(2)); },
  aviso(texto, tipo = 'info') {
    const c = document.querySelector('.content');
    if (!c) return alert(texto);
    const d = document.createElement('div');
    d.className = 'aviso ' + tipo + ' mb-3';
    d.setAttribute('role', 'status');
    d.textContent = texto;
    c.prepend(d);
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }
};

/* ---------- Menú lateral en el celular ---------- */
document.addEventListener('click', e => {
  const side = document.getElementById('menu-lateral');
  if (!side) return;
  if (e.target.closest('[data-menu]')) { side.classList.toggle('open'); return; }
  if (side.classList.contains('open') && !e.target.closest('#menu-lateral')) side.classList.remove('open');
});

/* ---------- Sin conexión: cola local y sincronización (RF-034) ---------- */
const Cola = {
  clave: 'cola-pendientes',
  leer() { try { return JSON.parse(localStorage.getItem(Cola.clave) || '[]'); } catch (e) { return []; } },
  guardar(lista) { try { localStorage.setItem(Cola.clave, JSON.stringify(lista)); } catch (e) { /* sin espacio */ } Cola.pintar(); },
  agregar(item) { const l = Cola.leer(); l.push(item); Cola.guardar(l); },
  pintar() {
    const el = document.getElementById('estado-red');
    if (!el) return;
    const n = Cola.leer().length;
    const online = navigator.onLine;
    el.classList.toggle('off', !online);
    el.querySelector('.txt').textContent = online ? (n ? `Sincronizando ${n}…` : 'En línea') : (n ? `Sin conexión · ${n} pendiente${n > 1 ? 's' : ''}` : 'Sin conexión');
  },
  async sincronizar() {
    const lista = Cola.leer();
    if (!lista.length || !navigator.onLine) { Cola.pintar(); return; }
    try {
      const t = await fetch('/api/csrf', { credentials: 'same-origin' });
      if (!t.ok) return;
      const { token } = await t.json();
      const r = await fetch('/api/sincronizar', {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': token },
        body: JSON.stringify({ pendientes: lista })
      });
      if (!r.ok) return;
      const { resultados } = await r.json();
      const ok = new Set(resultados.filter(x => x.ok).map(x => x.client_uuid));
      const errores = resultados.filter(x => !x.ok);
      Cola.guardar(lista.filter(x => !ok.has(x.client_uuid) && !errores.some(e => e.client_uuid === x.client_uuid)));
      if (ok.size) App.aviso(`Se sincronizaron ${ok.size} registro(s) guardados sin conexión.`, 'ok');
      if (errores.length) App.aviso('Algunos registros no se pudieron sincronizar: ' + errores.map(e => e.error).join('; '), 'danger');
    } catch (e) { /* se reintenta al volver la conexión */ }
    Cola.pintar();
  }
};
window.addEventListener('online', Cola.sincronizar);
window.addEventListener('offline', Cola.pintar);
document.addEventListener('DOMContentLoaded', () => { Cola.pintar(); Cola.sincronizar(); });

document.addEventListener('submit', e => {
  const f = e.target.closest('form[data-offline]');
  if (!f) return;
  const uid = f.querySelector('[name="client_uuid"]');
  if (uid && !uid.value) uid.value = App.uuid();
  if (navigator.onLine) return;
  e.preventDefault();
  const datos = Object.fromEntries(new FormData(f).entries());
  delete datos.csrf_token;
  Object.keys(datos).forEach(k => { if (datos[k] instanceof File) delete datos[k]; });
  const obs = new FormData(f).getAll('obs').filter(Boolean);
  if (obs.length) datos.observacion = [...obs, datos.observacion].filter(Boolean).join('; ');
  datos.tipo = f.dataset.offline;
  datos.detectada_en = datos.fecha = new Date(Date.now() - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 16);
  Cola.agregar(datos);
  f.reset();
  App.aviso('Sin conexión: el registro se guardó en este dispositivo y se enviará solo al volver la conexión. Las fotos no se guardan sin conexión.', 'info');
});

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
}

/* ---------- Lector de códigos QR (RF-011, RF-012, RF-018) ---------- */
const Lector = {
  instancia: null,
  async iniciar(contenedorId, alLeer) {
    if (typeof Html5Qrcode === 'undefined') { App.aviso('El lector QR no está disponible en este navegador.', 'danger'); return; }
    try {
      Lector.instancia = new Html5Qrcode(contenedorId);
      let ultimo = '', cuando = 0;
      await Lector.instancia.start({ facingMode: 'environment' }, { fps: 10, qrbox: 220 }, texto => {
        const ahora = Date.now();
        if (texto === ultimo && ahora - cuando < 2500) return;
        ultimo = texto; cuando = ahora;
        alLeer(texto);
      });
    } catch (e) {
      App.aviso('No se pudo abrir la cámara. Revisa el permiso del navegador o escribe el código.', 'danger');
    }
  },
  async detener() { if (Lector.instancia) { try { await Lector.instancia.stop(); } catch (e) { } Lector.instancia = null; } }
};
window.Lector = Lector;

/* ---------- Diagnóstico de falla cargado aparte ---------- */
document.addEventListener('DOMContentLoaded', () => {
  document.querySelectorAll('[data-cargar]').forEach(async el => {
    try { const r = await fetch(el.dataset.cargar, { credentials: 'same-origin' }); el.innerHTML = await r.text(); }
    catch (e) { el.innerHTML = '<p class="text-muted">No se pudo cargar el diagnóstico.</p>'; }
  });
});

/* ---------- Gráficos (Chart.js) ---------- */
window.grafico = function (id, tipo, etiquetas, series, opciones = {}) {
  const el = document.getElementById(id);
  if (!el || typeof Chart === 'undefined') return;
  const colores = ['#0F4C5C', '#9C5212', '#2D6A4F', '#9B2226', '#2B4A6A'];
  new Chart(el, {
    type: tipo,
    data: { labels: etiquetas, datasets: series.map((s, i) => Object.assign({ borderColor: colores[i], backgroundColor: tipo === 'bar' ? colores[i] : colores[i] + '22', tension: .3, spanGaps: true, pointRadius: 3 }, s)) },
    options: Object.assign({ responsive: true, maintainAspectRatio: false, plugins: { legend: { display: series.length > 1 } },
      scales: { y: { beginAtZero: true, grid: { color: '#E1E4DE' } }, x: { grid: { display: false } } } }, opciones)
  });
};
