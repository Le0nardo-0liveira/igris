// Service worker mínimo: só permite instalar como app. Nada é guardado em cache
// (o painel mostra dados ao vivo do Mac; offline não faz sentido).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", e => e.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {});
