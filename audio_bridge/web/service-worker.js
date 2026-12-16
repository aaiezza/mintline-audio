const cachePrefix = 'mintline-audio-offline-';
const cacheName = `${cachePrefix}v1`;
const offlinePage = '/offline.html';
const offlineAssets = [offlinePage, '/offline.css', '/icon-192.png'];

self.addEventListener('install', (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll(offlineAssets);
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith(cachePrefix) && key !== cacheName)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

async function openController(request) {
  const abort = new AbortController();
  const timeout = setTimeout(() => abort.abort(), 4000);
  try {
    return await fetch(request, {signal: abort.signal});
  } catch {
    return await caches.match(offlinePage, {cacheName}) || Response.error();
  } finally {
    clearTimeout(timeout);
  }
}

self.addEventListener('fetch', (event) => {
  const {request} = event;
  const url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== self.location.origin) return;

  if (request.mode === 'navigate' && (url.pathname === '/' || url.pathname === '/index.html')) {
    event.respondWith(openController(request));
  } else if (!url.search && offlineAssets.includes(url.pathname)) {
    event.respondWith(caches.match(request, {cacheName}).then((cached) => cached || fetch(request)));
  }
});
