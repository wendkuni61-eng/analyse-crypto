/* Garde l'application dans le téléphone. FICHIERS et VERSION sont écrits par publier_telephone.py. */
"use strict";
const VERSION = "1.33.0", FICHIERS = {"index.html": "1da0b0003792539d9f9e2c60e2fd1a8ae5edb6dec99383eb7c13c8b6d88f10d3", "pont.js": "d99321c678eb63980dd4c4c04772d83c952174a86401ccd19ee3bd67944ccbf4", "distance.js": "078079c765e3bbb693a42cb1757174fd59e320c92d5edadee3250affac1c2013", "travail.js": "f680c21ec06d6454716fc0b6ec2931fc297111ddb4de37feb41c9d50c2ad2ecf", "moteur.zip": "05784670275c9095946d2226bcf9f0f9fcba521050a759e92503c56c78ba5ab0", "manifest.webmanifest": "350fec1b2211067cebe25a8ecf49043d12514ea0f03b1a161442c37a2bd72a90", "icone.svg": "4855665327b2b8dd449599530cc170a82afa5039e0f563bc21aae80ed23ee3b8", "icone-180.png": "2d3e329dd06e5de114e8fbb84321b2593e82a37c233c5e93d2896cfaab530cd6", "icone-192.png": "15c79964bea1377b45be81c6e30d26b1fa1c4ab5573ec84677423e63510b7548", "icone-512.png": "97059e3f1696c82082170be9dbf353202d10c30c77dcf212e5c3909c2ff8147d", "pyodide-0.27.7/pyodide.js": "b4cb23a53aba19c221659b9fb40a2f18281d685691dc06647fb0afd0681baf98", "pyodide-0.27.7/pyodide.asm.js": "6b4c90de5b7172873f04f21884d0e9d2274e305fe32116558fe3e4fbe3618d51", "pyodide-0.27.7/pyodide.asm.wasm": "a50dd1843f805a0b7c45b61037ee0d7b26dfe85efe0e18ef95a34ad24e401f5f", "pyodide-0.27.7/python_stdlib.zip": "16611534726e5d8ac2bd8f926410b2dcb8d6f49aa24913463533b457a2115c16", "pyodide-0.27.7/pyodide-lock.json": "9c45b916001a750f4102fc287494f3eab215909c7535c626a20db80fd6333e2c"}, MOTEUR = "analyse-crypto-pyodide-0.27.7", CACHE = "analyse-crypto-" + VERSION;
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
/* Alerte envoyée par GitHub, application ouverte ou fermée. La page la ramassera dans « alertes-recues ». */
self.addEventListener("push", e => e.waitUntil((async () => {
  let m; try { m = e.data.json(); } catch { return; }
  const c = await caches.open("alertes-recues"); await c.put("recue-" + (m.id || m.date + "-" + Math.random()), new Response(JSON.stringify({titre: m.titre, texte: m.texte, x: m.x, id: m.id, date: m.date})));
  await self.registration.showNotification(m.titre, {body: m.texte, tag: m.titre, renotify: true, data: m.x, icon: "icone-192.png", vibrate: [200, 100, 200]});
  for (const f of await self.clients.matchAll({type: "window"})) f.postMessage({recue: true});
})()));
self.addEventListener("notificationclick", e => {
  e.notification.close(); const x = e.notification.data;
  e.waitUntil(self.clients.matchAll({type: "window"}).then(l => l.length ? (l[0].postMessage({voir: x}), l[0].focus().catch(() => {})) : self.clients.openWindow(x && x.s ? "./#voir=" + encodeURIComponent(JSON.stringify(x)) : "./")));
});
self.addEventListener("fetch", e => {
  const u = new URL(e.request.url), portee = new URL(self.registration.scope);
  if (e.request.method !== "GET" || u.origin !== portee.origin || !u.pathname.startsWith(portee.pathname)) return;
  const nom = u.pathname.slice(portee.pathname.length) || "index.html"; if (!(nom in FICHIERS)) return;
  e.respondWith(caches.open(casier(nom)).then(c => c.match(nom)).then(r => r || fetch(e.request)));
});
