const CACHE_NAME = 'agri-qa-v3-auth-20261029'
const STATIC_CACHE = 'agri-qa-static-v3-auth-20261029'

const STATIC_ASSETS = [
  '/',
  '/index.html',
  '/manifest.json',
]

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE).then((cache) => {
      return cache.addAll(STATIC_ASSETS)
    })
  )
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => {
      return Promise.all(
        keys
          .filter((key) => key !== CACHE_NAME && key !== STATIC_CACHE)
          .map((key) => caches.delete(key))
      )
    })
  )
  self.clients.claim()
})

self.addEventListener('fetch', (event) => {
  const { request } = event
  const url = new URL(request.url)

  if (request.method !== 'GET') return

  if (url.pathname.startsWith('/api/')) {
    const isOfflineKnowledge = !request.headers.has('Authorization') &&
      (url.pathname.startsWith('/api/knowledge') || url.pathname.startsWith('/api/cases'))
    event.respondWith(
      fetch(request).then((response) => {
        if (isOfflineKnowledge && response.ok) {
          const clone = response.clone()
          caches.open(CACHE_NAME).then((cache) => cache.put(request, clone))
        }
        return response
      }).catch(async () => {
        if (isOfflineKnowledge) {
          const cached = await caches.match(request)
          if (cached) return cached
        }
        return new Response(
          JSON.stringify({
            success: false,
            error: '网络不可用，请检查网络连接后重试',
            offline: true,
          }),
          {
            headers: { 'Content-Type': 'application/json' },
            status: 503,
          }
        )
      })
    )
    return
  }

  // A release must fetch current HTML instead of returning a cached login implementation.
  if (request.mode === 'navigate') {
    event.respondWith(fetch(request).catch(() => caches.match('/')))
    return
  }

  event.respondWith(
    caches.match(request).then((cached) => {
      if (cached) {
        fetch(request).then((response) => {
          if (response && response.status === 200) {
            const clone = response.clone()
            caches.open(CACHE_NAME).then((cache) => {
              cache.put(request, clone)
            })
          }
        }).catch(() => {})
        return cached
      }

      return fetch(request).then((response) => {
        if (!response || response.status !== 200) return response
        const clone = response.clone()
        caches.open(CACHE_NAME).then((cache) => {
          cache.put(request, clone)
        })
        return response
      }).catch(() => {
        if (request.destination === 'document') {
          return caches.match('/')
        }
        return new Response('', { status: 408 })
      })
    })
  )
})
