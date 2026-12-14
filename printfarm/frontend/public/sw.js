// Service worker mínimo: cacheia apenas o "casco" estático. Dados da API NUNCA são servidos do cache
// (evita exibir estado antigo de impressoras como se fosse atual).
const CACHE = "m2m-shell-v1";
const SHELL = ["/icon.svg", "/manifest.webmanifest"];
self.addEventListener("install", (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL))); self.skipWaiting(); });
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))));
  self.clients.claim();
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.pathname.startsWith("/api") || url.pathname.startsWith("/ws")) return;
  if (url.pathname.startsWith("/_next/static") || SHELL.includes(url.pathname)) {
    e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request).then((res) => {
      const copy = res.clone(); caches.open(CACHE).then((c) => c.put(e.request, copy)); return res;
    })));
  }
});
self.addEventListener("push", (e) => {
  const d = e.data ? e.data.json() : { title: "M2M", body: "" };
  e.waitUntil(self.registration.showNotification(d.title, { body: d.body, icon: "/icon.svg", data: d.url || "/" }));
});
self.addEventListener("notificationclick", (e) => { e.notification.close(); e.waitUntil(clients.openWindow(e.notification.data || "/")); });
