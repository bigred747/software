/* Caches the call sheet so a hosted copy can open with no signal after the first visit. */
var CACHE = "ashton-torres-2026-12-20.1";
var FILES = ["./", "./index.html", "./Ashton-Torres.html", "./app.js", "./engine.js", "./book.js", "./diagrams.js", "./styles.css", "./icon.png", "./cougar.png", "./manifest.webmanifest"];

self.addEventListener("install", function (event) {
  event.waitUntil(caches.open(CACHE).then(function (cache) { return cache.addAll(FILES); }).then(function () { return self.skipWaiting(); }));
});

self.addEventListener("activate", function (event) {
  event.waitUntil(caches.keys().then(function (keys) {
    return Promise.all(keys.filter(function (key) { return key !== CACHE; }).map(function (key) { return caches.delete(key); }));
  }).then(function () { return self.clients.claim(); }));
});

self.addEventListener("fetch", function (event) {
  if (event.request.method !== "GET") return;
  event.respondWith(fetch(event.request).then(function (res) {
    var copy = res.clone();
    caches.open(CACHE).then(function (cache) { cache.put(event.request, copy); });
    return res;
  }).catch(function () {
    return caches.match(event.request).then(function (hit) {
      return hit || caches.match("./Ashton-Torres.html");
    });
  }));
});
