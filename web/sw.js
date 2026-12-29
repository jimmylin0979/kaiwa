/* Kaiwa — service worker. Its only job is to explain why the app won't open when
   the host computer is unreachable. Nothing else is cached: the AI and the data
   live on that computer, so a cached app couldn't do anything. */
"use strict";

const CACHE = "kaiwa-offline-1";   // bump when offline.html changes
const OFFLINE = "/static/offline.html";
const TIMEOUT_MS = 10000;          // a computer that is switched off never answers at all

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE)
    .then(c => c.add(new Request(OFFLINE, { cache: "reload" })))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  if (e.request.mode === "navigate" && new URL(e.request.url).pathname === "/")
    e.respondWith(openApp(e.request));
});

async function openApp(request) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(request, { signal: abort.signal });
    if (![502, 503, 504].includes(res.status)) return res;  // Tailscale answers 502 when Kaiwa is stopped
  } catch { /* unreachable */ } finally { clearTimeout(timer); }
  return (await caches.match(OFFLINE)) || Response.error();
}
