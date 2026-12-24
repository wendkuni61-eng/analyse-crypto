/* Relie la page au moteur du téléphone : les demandes « /api/… » n'iront jamais sur internet. */
"use strict";
(() => {
  const vraiFetch = window.fetch.bind(window), attente = new Map(); let id = 0, moteur;
  const voile = document.createElement("div"); voile.id = "voile"; voile.setAttribute("role", "status");
  voile.innerHTML = '<style>#voile{position:fixed;inset:0;z-index:50;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px;padding:28px;text-align:center;background:#0b0e12;color:#eceff3;font:16px/1.5 system-ui,sans-serif}#voile img{width:72px;height:72px}#voile b{font-size:20px}#voile p{margin:0;color:#97a1ae;max-width:320px}#voile button,#nouvelle button{background:#4a9cf5;color:#07121f;font-weight:600;border:0;border-radius:8px;padding:11px 18px;font-size:16px}#nouvelle{position:fixed;left:12px;right:12px;bottom:80px;z-index:40;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:12px 14px;border-radius:10px;border:1px solid #3a4452;background:#1c222b;color:#eceff3;font-size:14px}</style><img src="icone.svg" alt=""><b>Analyse Crypto</b><p></p>';
  document.body.append(voile);
  const dire = (texte, bouton, action) => {
    voile.hidden = false; voile.style.display = ""; voile.querySelector("p").textContent = texte; const b0 = voile.querySelector("button"); if (b0) b0.remove();
    if (bouton) { const b = document.createElement("button"); b.textContent = bouton; b.onclick = action; voile.append(b); }
  };
  dire("Préparation…"); const lent = setTimeout(() => dire("Préparation… La première ouverture télécharge environ 15 Mo et peut prendre une minute. Les suivantes seront plus rapides."), 2500);
  const veille = () => !!(window.enAlerte && window.enAlerte());
  const visible = () => document.hidden && !veille() ? new Promise(ok => document.addEventListener("visibilitychange", function f() { if (!document.hidden) { document.removeEventListener("visibilitychange", f); ok(); } })) : Promise.resolve();

  function lancer() {
    moteur = new Worker("travail.js");
    moteur.onmessage = ({data: d}) => {
      if (d.pret) { clearTimeout(lent); voile.style.display = "none"; installer(); recevoir(); return; }
      if (d.echec) { clearTimeout(lent); console.error(d.echec); dire(navigator.onLine ? "L'application n'a pas pu démarrer. Vérifiez internet, puis réessayez. Si cela continue, mettez à jour votre navigateur." : "Pas de connexion internet. Reconnectez-vous, puis réessayez.", "Réessayer", () => location.reload()); return; }
      const suite = attente.get(d.id); attente.delete(d.id);
      if (suite) suite(new Response(JSON.stringify(d.corps ?? {}), {status: d.statut, headers: {"Content-Type": "application/json"}}));
    };
    moteur.onerror = e => { clearTimeout(lent); console.error(e.message); if (attente.size) dire("L'application s'est arrêtée.", "Rouvrir", () => location.reload()); };
    setInterval(() => { if (!document.hidden || veille()) moteur.postMessage({passer: true}); }, 15000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) moteur.postMessage({passer: true}); });
  }
  window.fetch = async (adresse, options = {}) => {
    const chemin = String(adresse); if (!chemin.startsWith("/api/")) return vraiFetch(adresse, options);
    // Écran éteint : inutile de consommer le forfait. Les alertes, elles, continuent si le téléphone le permet.
    if (!options.method && !chemin.startsWith("/api/scanner")) await visible();
    return new Promise(ok => { const n = ++id; attente.set(n, ok); moteur.postMessage({id: n, methode: options.method || "GET", chemin, corps: options.body}); });
  };
  window.EventSource = class { close() {} };

  /* Deux fenêtres écriraient chacune leur compte démo : seule la dernière ouverte reste active. */
  if (navigator.locks) navigator.locks.request("analyse-crypto", {steal: true}, () => new Promise(() => {})).catch(() => { if (moteur) moteur.terminate(); clearTimeout(lent); dire("L'application est ouverte dans une autre fenêtre.", "Reprendre ici", () => location.reload()); });
  /* Compte envoyé par l'ordinateur dans l'adresse : retiré tout de suite de la barre et de l'historique. */
  let recu = null;
  const prendre = () => { if (!location.hash.startsWith("#compte=")) return; recu = location.hash; history.replaceState(null, "", location.pathname); };
  const recevoir = () => { if (recu) { const t = recu; recu = null; window.recevoirCompte(t); } };
  prendre(); addEventListener("hashchange", () => { prendre(); if (voile.style.display === "none") recevoir(); });
  lancer();

  function installer() {
    if (navigator.storage && navigator.storage.persist) navigator.storage.persist().catch(() => {});
    if (!("serviceWorker" in navigator)) return;
    navigator.serviceWorker.register("sw.js").then(r => {
      r.addEventListener("updatefound", () => {
        const n = r.installing, avant = !!navigator.serviceWorker.controller;
        n.addEventListener("statechange", () => {
          if (n.state !== "activated" || !avant) return;
          const d = document.createElement("div"); d.id = "nouvelle"; d.setAttribute("role", "status"); d.append("Une nouvelle version est prête."); const b = document.createElement("button"); b.textContent = "Recharger"; b.onclick = () => location.reload(); d.append(b); document.body.append(d);
        });
      });
      setInterval(() => { if (!document.hidden) r.update().catch(() => {}); }, 1800000);
    }).catch(e => console.error(e));
  }
})();
