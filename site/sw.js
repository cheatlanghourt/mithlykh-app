// Retire v0.3 offline demo caches. Never cache personal or API data.
self.addEventListener('install',e=>e.waitUntil(self.skipWaiting()));
self.addEventListener('activate',e=>e.waitUntil((async()=>{for(const k of await caches.keys())if(k.startsWith('mithly-shell-'))await caches.delete(k);await self.clients.claim()})()));
