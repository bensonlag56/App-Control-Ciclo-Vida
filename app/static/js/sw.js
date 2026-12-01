/* Service worker: guarda la interfaz para abrir los formularios sin conexión (RF-034).
   Los datos no se guardan aquí: la cola de registros pendientes vive en localStorage. */
const CACHE = 'activos-v1';
const BASE = ['/static/css/app.css', '/static/js/app.js', '/static/vendor/bootstrap.min.css',
  '/static/vendor/bootstrap.bundle.min.js', '/static/img/icono.svg'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(BASE)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;
  if (url.pathname.startsWith('/static/')) {
    e.respondWith(caches.match(req).then(r => r || fetch(req).then(resp => {
      const copia = resp.clone(); caches.open(CACHE).then(c => c.put(req, copia)); return resp;
    })));
    return;
  }
  // Páginas: primero la red; sin conexión, la última copia (solo inicio, fallas y lecturas)
  const guardable = req.mode === 'navigate' && /^\/(inicio|fallas\/nueva|lecturas)/.test(url.pathname);
  if (req.mode === 'navigate') {
    e.respondWith(fetch(req).then(resp => {
      if (guardable && resp.ok) { const copia = resp.clone(); caches.open(CACHE).then(c => c.put(req, copia)); }
      return resp;
    }).catch(() => caches.match(req).then(r => r || new Response(
      '<meta charset="utf-8"><p style="font-family:sans-serif;padding:24px">Sin conexión. Abre «Reportar falla» o «Registrar lectura» desde el inicio: se guardarán en el dispositivo.</p>',
      { headers: { 'Content-Type': 'text/html; charset=utf-8' } }))));
  }
});
