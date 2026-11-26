/* Saathi service worker: caches the app shell ONLY.
 *
 * Served by FastAPI at /sw.js (scope "/") with Cache-Control: no-cache. The server fills in
 * __SHELL_VERSION__ (app version + hash of the static files) and __PRECACHE__, so every deploy that
 * changes a file gets a new cache name and the old caches are deleted on activate.
 *
 * Never cached: /api/*, /ws, /login, /logout, /healthz, /.well-known/*, any non-GET request, other origins.
 * Pages (navigations) always go to the network, so login/auth state is never stale; if the network
 * fails, the offline page is shown. App files are network-first (always fresh after a deploy or a local edit;
 * the cached copy is used only when offline). /static/vendor/* (13 MB of VAD/onnxruntime, versioned) is cache-first.
 */
const VERSION = "__SHELL_VERSION__";
const SHELL = `saathi-shell-${VERSION}`;
const VENDOR = "saathi-vendor-v1";        // /static/vendor/* paths contain versions: safe to keep across deploys
const PRECACHE = __PRECACHE__;
const OFFLINE = "/offline.html";
const NEVER = [/^\/api\//, /^\/ws/, /^\/login/, /^\/logout/, /^\/healthz/, /^\/\.well-known\//, /^\/sw\.js$/];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL);
    // one by one: a single failing file must not break the install
    await Promise.all(PRECACHE.map(async (url) => {
      try {
        const res = await fetch(url, { cache: "no-cache", credentials: "same-origin" });
        if (res.ok && !res.redirected) await cache.put(url, res);
      } catch (_) { /* offline during install: fine */ }
    }));
    // first install: take over now. An update waits until the page says so ("Update available").
    if (!self.registration.active) await self.skipWaiting();
  })());
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) {
      if (key.startsWith("saathi-") && key !== SHELL && key !== VENDOR) await caches.delete(key);
    }
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;                       // POST/PATCH/DELETE: straight to the network
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;        // CDN fallback etc.: browser handles it
  if (NEVER.some((re) => re.test(url.pathname))) return;  // API, WebSocket, auth: never cached

  if (req.mode === "navigate") {
    event.respondWith(fetch(req).catch(async () => (await caches.match(OFFLINE)) || Response.error()));
    return;
  }
  if (url.pathname.startsWith("/static/vendor/")) {
    event.respondWith(cacheFirst(req, VENDOR));
    return;
  }
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest" || url.pathname === OFFLINE) {
    event.respondWith(networkFirst(req));
  }
});

async function cacheFirst(req, name) {
  const cache = await caches.open(name);
  const hit = await cache.match(req);
  if (hit) return hit;
  const res = await fetch(req);
  if (res.ok) cache.put(req, res.clone());
  return res;
}

async function networkFirst(req) {
  const cache = await caches.open(SHELL);
  try {
    const res = await fetch(req);
    if (res.ok && !res.redirected) cache.put(req, res.clone());
    return res;
  } catch (_) {
    return (await cache.match(req, { ignoreSearch: true })) || Response.error();
  }
}

// ---- reminder notifications when Saathi isn't open (Web Push, backend/services/push.py) ----
self.addEventListener("push", (event) => {
  let data = {};
  try { data = event.data ? event.data.json() : {}; } catch (_) { data = { body: event.data && event.data.text() }; }
  const isReminder = data.kind === "reminder";
  event.waitUntil(self.registration.showNotification(data.title || "Saathi", {
    body: data.body || "",
    icon: "/static/icons/icon-192.png",
    badge: "/static/icons/monochrome-512.png",
    tag: data.tag || "saathi",
    renotify: true,
    requireInteraction: isReminder,
    vibrate: [200, 100, 200],
    data,
    actions: isReminder ? [{ action: "snooze", title: "Snooze 10 min" }, { action: "open", title: "Open Saathi" }] : [],
  }));
});

self.addEventListener("notificationclick", (event) => {
  const data = event.notification.data || {};
  event.notification.close();
  if (event.action === "snooze" && data.id) {
    event.waitUntil(fetch(`/api/reminders/${data.id}/snooze`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ minutes: 10 }),
      credentials: "same-origin",
    }).catch(() => {}));
    return;
  }
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    const open = all.find((c) => new URL(c.url).origin === self.location.origin);
    if (open) { await open.focus(); return; }
    await self.clients.openWindow("/");
  })());
});
