// 앱 설치와 오프라인 보기용. 늘 최신 내용을 먼저 받고, 인터넷이 안 될 때만 저장해 둔 것을 보여준다.
const CACHE = "flight-watch-v2";
const FONTS = ["https://fonts.googleapis.com/", "https://fonts.gstatic.com/"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE)
    .then(c => c.addAll(["./", "manifest.webmanifest", "icons/icon-192.png", "data/deals.json", "data/sales.json"]))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k.startsWith("flight-watch-") && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const { request } = e;
  if (request.method !== "GET") return;
  const url = new URL(request.url);

  if (FONTS.some(f => request.url.startsWith(f))) { // 글꼴은 잘 안 바뀌어서 저장한 것을 먼저
    e.respondWith(caches.match(request).then(hit => hit || fetch(request).then(r => {
      const copy = r.clone();
      if (r.ok || r.type === "opaque") e.waitUntil(caches.open(CACHE).then(c => c.put(request, copy)));
      return r;
    })));
    return;
  }
  if (url.origin !== location.origin) return;

  const key = url.origin + url.pathname; // ?t= 는 빼고 저장
  e.respondWith(fetch(request).then(r => {
    if (r.ok) { const copy = r.clone(); e.waitUntil(caches.open(CACHE).then(c => c.put(key, copy))); }
    return r;
  }).catch(async err => {
    const hit = await caches.match(key);
    if (!hit) throw err;
    const headers = new Headers(hit.headers);
    headers.set("x-saved", "1"); // 화면에서 '저장된 목록'이라고 알릴 수 있게
    return new Response(hit.body, { status: hit.status, headers });
  }));
});
