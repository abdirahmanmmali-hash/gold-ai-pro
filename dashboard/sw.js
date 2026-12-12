// Gold AI Pro service worker: makes the app installable and shows the last view when offline.
// Market data is never served from cache while online.
const CACHE = "gold-ai-v1";
const SHELL = ["/", "/login", "/manifest.json", "/icon-192.png", "/icon-512.png", "/icon-180.png"];
self.addEventListener("install", e => { e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).catch(() => {})); self.skipWaiting(); });
self.addEventListener("activate", e => { e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))); self.clients.claim(); });
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok && (u.pathname === "/api/dashboard" || SHELL.includes(u.pathname))) {
      const copy = r.clone(); caches.open(CACHE).then(c => c.put(u.pathname === "/api/dashboard" ? "/api/dashboard" : e.request, copy));
    }
    return r;
  }).catch(() => caches.match(u.pathname === "/api/dashboard" ? "/api/dashboard" : e.request)));
});
