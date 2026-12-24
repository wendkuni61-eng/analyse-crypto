/* Garde l'application dans le téléphone. FICHIERS et VERSION sont écrits par publier_telephone.py. */
"use strict";
const VERSION = "@VERSION@", FICHIERS = @FICHIERS@, MOTEUR = "analyse-crypto-pyodide-0.27.7", CACHE = "analyse-crypto-" + VERSION;
const casier = nom => nom.startsWith("pyodide-") ? MOTEUR : CACHE;

async function prendre(nom, empreinte) {
  const c = await caches.open(casier(nom)); if (casier(nom) === MOTEUR && await c.match(nom)) return;
  const r = await fetch(nom, {cache: casier(nom) === MOTEUR ? "default" : "reload"}), corps = await r.arrayBuffer();
  const lue = [...new Uint8Array(await crypto.subtle.digest("SHA-256", corps))].map(x => x.toString(16).padStart(2, "0")).join("");
  // GitHub peut servir quelques minutes un ancien fichier : on ne mélange jamais deux versions.
  if (!r.ok || lue !== empreinte) throw new Error("fichier incomplet : " + nom);
  await c.put(nom, new Response(corps, {headers: {"Content-Type": r.headers.get("Content-Type") || ""}}));
}
self.addEventListener("install", e => e.waitUntil(Promise.all(Object.entries(FICHIERS).map(f => prendre(...f))).then(() => self.skipWaiting())));
self.addEventListener("activate", e => e.waitUntil(caches.keys().then(l => Promise.all(l.filter(n => n.startsWith("analyse-crypto-") && n !== CACHE && n !== MOTEUR).map(n => caches.delete(n)))).then(() => self.clients.claim())));
self.addEventListener("notificationclick", e => {
  e.notification.close(); const x = e.notification.data;
  e.waitUntil(self.clients.matchAll({type: "window"}).then(l => l.length ? (l[0].postMessage({voir: x}), l[0].focus().catch(() => {})) : self.clients.openWindow("./")));
});
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url), portee = new URL(self.registration.scope);
  if (e.request.method !== "GET" || u.origin !== portee.origin || !u.pathname.startsWith(portee.pathname)) return;
  const nom = u.pathname.slice(portee.pathname.length) || "index.html"; if (!(nom in FICHIERS)) return;
  e.respondWith(caches.open(casier(nom)).then(c => c.match(nom)).then(r => r || fetch(e.request)));
});
