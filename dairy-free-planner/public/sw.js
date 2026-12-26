const CACHE = "brummer-planner-2.5.2";
const SHELL = ["./", "./index.html", "./meals.json", "./new-recipes.json", "./version.json", "./manifest.webmanifest", "./favicon.svg"];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))).then(() => self.clients.claim()),
  );
});

self.addEventListener("fetch", (event) => {
  if (event.request.method !== "GET") return;
  const url = new URL(event.request.url);
  const fresh = url.pathname.endsWith("meals.json") || url.pathname.endsWith("new-recipes.json") || url.pathname.endsWith("version.json") || url.pathname.endsWith("sw.js");
  event.respondWith(
    (fresh ? fetch(event.request) : caches.match(event.request).then((cached) => cached || fetch(event.request)))
      .then((response) => {
        const copy = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, copy)).catch(() => {});
        return response;
      })
      .catch(() => caches.match(event.request).then((cached) => cached || caches.match("./index.html"))),
  );
});
