// G-Toolbox Service Worker: keeps the app shell available when the server is
// unreachable. Served from /sw.js so its scope covers the whole app ("/").
// Note: browsers only enable service workers on secure origins, which includes
// http://127.0.0.1 / localhost but not plain-HTTP LAN addresses.
const CACHE_NAME = 'gtoolbox-shell-v3';
const SHELL = [
  '/',
  '/static/css/style.css',
  '/static/js/app.js',
  '/static/vendor/tailwind.css',
  '/static/vendor/fontawesome/css/all.min.css',
  '/static/vendor/fontawesome/webfonts/fa-solid-900.woff2',
  '/static/vendor/fontawesome/webfonts/fa-regular-400.woff2',
  '/static/vendor/fontawesome/webfonts/fa-brands-400.woff2',
  '/static/vendor/fontawesome/webfonts/fa-v4compatibility.woff2',
  '/static/vendor/fonts/fonts.css',
  '/static/vendor/fonts/files/inter-latin-300-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-400-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-500-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-600-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-700-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-800-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-ext-300-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-ext-400-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-ext-500-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-ext-600-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-ext-700-normal.woff2',
  '/static/vendor/fonts/files/inter-latin-ext-800-normal.woff2',
  '/static/vendor/fonts/files/jetbrains-mono-latin-400-normal.woff2',
  '/static/vendor/fonts/files/jetbrains-mono-latin-500-normal.woff2',
  '/static/vendor/fonts/files/jetbrains-mono-latin-ext-400-normal.woff2',
  '/static/vendor/fonts/files/jetbrains-mono-latin-ext-500-normal.woff2',
  '/static/vendor/qrcode/qrcode.js',
  '/static/favicon.ico',
  '/static/icon.png',
  '/static/icon-192.png',
  '/static/icon-512.png',
  '/static/manifest.json'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(SHELL)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(
      keys.filter((key) => key !== CACHE_NAME).map((key) => caches.delete(key))
    ))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);
  // Only the app shell (page + static assets) without query strings is cached;
  // never cache ?token=... pairing URLs, API calls, uploads, or downloads.
  const isShell = url.origin === self.location.origin &&
    !url.search &&
    (url.pathname === '/' || url.pathname.startsWith('/static/'));
  if (req.method !== 'GET' || !isShell) return;

  // Network first so updates show up immediately; cache as offline fallback.
  event.respondWith(
    fetch(req)
      .then((resp) => {
        if (resp.ok && !resp.redirected) {
          const copy = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
        }
        return resp;
      })
      .catch(() => caches.match(req).then((cached) =>
        cached || new Response('Offline', { status: 503, statusText: 'Service Unavailable' })
      ))
  );
});
