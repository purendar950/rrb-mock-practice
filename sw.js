const CACHE_NAME = 'mmh-rrb-cache-v102';
const DATA_CACHE_NAME = 'mmh-rrb-data-v1';
const RUNTIME_ASSET_CACHE = 'mmh-runtime-assets-v1';
const CORE_SHELL = [
  './',
  './index.html',
  './quiz.html',
  './manifest.webmanifest',
  './icon-192.png',
  './icon-512.png',
  './icon.svg',
  './railway-summary.json',
  './ssc-summary.json',
  './updates.json',
  './data-hi-cache.json',
];

function isTrustedCdnAsset(url) {
  if (url.origin === 'https://cdn.jsdelivr.net' && url.pathname.startsWith('/npm/mathjax@3/')) return true;
  if (url.origin === 'https://raw.githubusercontent.com' && url.pathname.startsWith('/mockmatrixhub/')) return true;
  if (url.origin === 'https://res.cloudinary.com') return true;
  if (url.origin === 'https://cdn.testbook.com') return true;
  return false;
}

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME).then(async cache => {
      for (const url of CORE_SHELL) {
        try { await cache.add(url); } catch (_) {}
      }
    }).then(() => self.skipWaiting())
  );
});

self.addEventListener('activate', event => {
  event.waitUntil(
    caches.keys().then(keys =>
      Promise.all(
        keys
          .filter(k => k.startsWith('mmh-rrb-cache-') && k !== CACHE_NAME && k !== DATA_CACHE_NAME && k !== RUNTIME_ASSET_CACHE)
          .map(k => caches.delete(k))
      )
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', event => {
  const req = event.request;
  if (req.method !== 'GET' || req.headers.has('range')) return;
  const url = new URL(req.url);

  if (url.origin !== self.location.origin) {
    if (!isTrustedCdnAsset(url)) return;
    event.respondWith(
      caches.open(RUNTIME_ASSET_CACHE).then(async cache => {
        const hit = await cache.match(req);
        if (hit) return hit;
        const resp = await fetch(req);
        if (resp && (resp.ok || resp.type === 'opaque')) {
          cache.put(req, resp.clone()).catch(() => {});
        }
        return resp;
      })
    );
    return;
  }

  // updates.json, summaries & data-hi-cache.json: network-first so new releases appear immediately
  if (/\/(updates|railway-summary|ssc-summary|data-hi-cache)\.json$/i.test(url.pathname)) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async cache => {
        try {
          const resp = await fetch(req, { cache: 'no-cache' });
          if (resp && resp.ok && resp.status === 200) {
            cache.put(url.origin + url.pathname, resp.clone()).catch(() => {});
          }
          return resp;
        } catch (_) {
          const hit = await cache.match(req, { ignoreSearch: true });
          if (hit) return hit;
          throw _;
        }
      })
    );
    return;
  }

  // Versioned data-*.js bundles & chunks (kept in permanent DATA_CACHE_NAME across app updates)
  const isDataBundle = /\/data-[^/]+\.js$/i.test(url.pathname);
  const isChunkAsset = /\/chunks\/(?:examwise|chapterwise|rrb-gc-math)\/.+\.js$/i.test(url.pathname);
  const isStaticAsset = /\/icon-|\.(png|svg|webmanifest)$/i.test(url.pathname);
  if (isDataBundle || isChunkAsset) {
    event.respondWith(
      caches.open(DATA_CACHE_NAME).then(async cache => {
        const hit = await cache.match(req);
        if (hit) return hit;
        const resp = await fetch(req);
        if (resp && resp.ok && resp.status === 200) {
          const existing = await cache.keys();
          for (const prevReq of existing) {
            const pu = new URL(prevReq.url);
            if (pu.pathname === url.pathname && prevReq.url !== req.url) {
              cache.delete(prevReq).catch(() => {});
            }
          }
          cache.put(req, resp.clone()).catch(() => {});
        }
        return resp;
      })
    );
    return;
  }
  if (isStaticAsset) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async cache => {
        const hit = await cache.match(req, { ignoreSearch: true });
        if (hit) return hit;
        const resp = await fetch(req);
        if (resp && resp.ok && resp.status === 200) {
          cache.put(req, resp.clone()).catch(() => {});
        }
        return resp;
      })
    );
    return;
  }

  // HTML / shell: network-first so UI updates land immediately, with instant offline fallback
  if (req.mode === 'navigate' || /\/($|index\.html$|quiz\.html$)/i.test(url.pathname)) {
    event.respondWith(
      caches.open(CACHE_NAME).then(async cache => {
        try {
          const resp = await fetch(req, { cache: 'no-cache' });
          if (resp && resp.ok && resp.status === 200) {
            cache.put(req, resp.clone()).catch(() => {});
          }
          return resp;
        } catch (_) {
          const hit = (await cache.match(req, { ignoreSearch: true }))
            || (await cache.match('./index.html'))
            || (await cache.match('./quiz.html'))
            || (await cache.match('./'));
          if (hit) return hit;
          throw _;
        }
      })
    );
  }
});
