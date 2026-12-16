// Earn Money (EM) - mise en cache pour une ouverture rapide, même avec un réseau faible.
// Page : réseau d'abord (version à jour), mémoire si le réseau tarde plus de 3 s ou est coupé.
// Cours (data.js?v=...) et générateur PDF : mémoire d'abord (ils ne changent qu'avec une nouvelle version).
const C = 'em-v1';
self.addEventListener('install', e => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  const r = e.request, u = new URL(r.url);
  if (r.method !== 'GET' || u.origin !== location.origin) return;           // Supabase, CDN : passage direct
  if (r.mode === 'navigate' || u.pathname.endsWith('/') || u.pathname.endsWith('index.html')) {
    e.respondWith((async () => {
      const cache = await caches.open(C);
      const net = fetch(r.url, { cache: 'no-store' }).then(res => { if (res.ok) cache.put(r.url.split('?')[0], res.clone()); return res; });
      const timeout = new Promise(ok => setTimeout(() => ok(null), 3000));
      const res = await Promise.race([net.catch(() => null), timeout]);
      return res || (await cache.match(r.url.split('?')[0])) || net;
    })());
    return;
  }
  if (u.pathname.endsWith('data.js') || u.pathname.includes('/lib/')) {
    e.respondWith((async () => {
      const cache = await caches.open(C), hit = await cache.match(r);
      if (hit) return hit;
      const res = await fetch(r);
      if (res.ok) {
        if (u.pathname.endsWith('data.js')) for (const k of await cache.keys()) if (k.url.includes('data.js')) await cache.delete(k); // anciennes versions
        cache.put(r, res.clone());
      }
      return res;
    })());
  }
});
