/* LumTracker service worker: caches the app shell only. API responses are NEVER cached here
 * (see docs/pwa.md); offline library data comes from the page's own per-user persisted cache. */
const VERSION = "v1";
const SHELL_CACHE = `lumtracker-shell-${VERSION}`;
const STATIC = ["/", "/manifest.webmanifest", "/icon.svg", "/icon-192.png", "/icon-512.png", "/icon-maskable-512.png", "/apple-touch-icon.png", "/favicon.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL_CACHE);
      // Fetch the shell fresh and precache the hashed bundles it references.
      const shell = await fetch("/", { cache: "reload" });
      const html = await shell.clone().text();
      const assets = [...new Set(html.match(/\/assets\/[^"'\s)]+/g) ?? [])];
      await cache.put("/", shell);
      await cache.addAll([...STATIC.filter((u) => u !== "/"), ...assets]);
      await self.skipWaiting();
    })(),
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    (async () => {
      const names = await caches.keys();
      await Promise.all(names.filter((n) => n.startsWith("lumtracker-") && n !== SHELL_CACHE).map((n) => caches.delete(n)));
      await self.clients.claim();
    })(),
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  // Never touch the API (authenticated data) or the worker script itself.
  if (url.pathname === "/api" || url.pathname.startsWith("/api/") || url.pathname === "/sw.js") return;

  if (req.mode === "navigate") {
    // Network first; offline falls back to the cached SPA shell (every route is client-rendered).
    event.respondWith(
      fetch(req).catch(async () => (await caches.match("/", { cacheName: SHELL_CACHE })) ?? Response.error()),
    );
    return;
  }

  if (url.pathname.startsWith("/assets/")) {
    // Content-hashed, so immutable: cache first.
    event.respondWith(
      (async () => {
        const hit = await caches.match(req, { cacheName: SHELL_CACHE });
        if (hit) return hit;
        const res = await fetch(req);
        if (res.ok) (await caches.open(SHELL_CACHE)).put(req, res.clone());
        return res;
      })(),
    );
    return;
  }

  if (STATIC.includes(url.pathname)) {
    // Icons/manifest: serve cached, refresh in the background.
    event.respondWith(
      (async () => {
        const cache = await caches.open(SHELL_CACHE);
        const hit = await cache.match(req);
        const fresh = fetch(req)
          .then((res) => {
            if (res.ok) cache.put(req, res.clone());
            return res;
          })
          .catch(() => undefined);
        event.waitUntil(fresh);
        return hit ?? (await fresh) ?? Response.error();
      })(),
    );
  }
});
