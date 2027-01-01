const CACHE_NAME = "statementflow-shell-v1";
const SHELL_ASSETS = ["/", "/index.html", "/logo.png", "/manifest.json"];

self.addEventListener("install", event => {
    event.waitUntil(
        caches.open(CACHE_NAME).then(cache => cache.addAll(SHELL_ASSETS)).catch(() => {})
    );
    self.skipWaiting();
});

self.addEventListener("activate", event => {
    event.waitUntil(
        caches.keys().then(keys =>
            Promise.all(keys.filter(k => k !== CACHE_NAME).map(k => caches.delete(k)))
        )
    );
    self.clients.claim();
});

self.addEventListener("fetch", event => {
    const url = new URL(event.request.url);
    // Never cache backend API requests or non-GET requests
    if (event.request.method !== "GET" || url.origin !== self.location.origin) {
        return;
    }
    event.respondWith(
        fetch(event.request)
            .then(resp => {
                if (resp && resp.status === 200) {
                    const copy = resp.clone();
                    caches.open(CACHE_NAME).then(c => c.put(event.request, copy)).catch(() => {});
                }
                return resp;
            })
            .catch(() => caches.match(event.request))
    );
});
