/* Fait tourner le moteur Python à part, pour que l'écran reste fluide. */
"use strict";
const PYODIDE = "pyodide-0.27.7/";
let app, base, suivant = 1;

const ouvrirBase = () => new Promise((ok, ko) => {
  const r = indexedDB.open("analyse-crypto", 1);
  r.onupgradeneeded = () => r.result.createObjectStore("compte");
  r.onsuccess = () => ok(r.result); r.onerror = () => ko(r.error);
});
const lireCompte = () => new Promise((ok, ko) => {
  const r = base.transaction("compte").objectStore("compte").get("demo"); r.onsuccess = () => ok(r.result); r.onerror = () => ko(r.error);
});
const garderCompte = texte => new Promise((ok, ko) => {
  const t = base.transaction("compte", "readwrite"); t.objectStore("compte").put(texte, "demo"); t.oncomplete = () => ok(); t.onerror = t.onabort = () => ko(t.error);
});

/* [statut, texte] ; 0 si la plateforme est injoignable ou refuse ce navigateur. */
async function telecharger(url) {
  for (let essai = 0; ; essai++) {
    const arret = new AbortController(), minuterie = setTimeout(() => arret.abort(), 20000);
    let r;
    try { const x = await fetch(url, {signal: arret.signal, credentials: "omit", referrerPolicy: "no-referrer"}); r = [x.status, await x.text()]; } catch { r = [0, ""]; }
    clearTimeout(minuterie);
    if (r[0] !== 429 && !(r[0] === 200 && r[1].includes('"50011"') && r[1].length < 200) || essai === 3) return r;
    await new Promise(f => setTimeout(f, 700 * (essai + 1)));
  }
}

async function demander(methode, chemin, corps) {
  const n = suivant++;
  try {
    let r = JSON.parse(app.commencer(n, methode, chemin, corps ?? null)), tours = 0;
    while (r.manque) {
      if (++tours > 500) throw new Error("Trop de demandes.");
      const recues = {}; await sauver();
      await Promise.all(r.manque.map(async u => { recues[u] = await telecharger(u); }));
      r = JSON.parse(app.continuer(n, JSON.stringify(recues)));
    }
    await sauver();
    return r;
  } finally { app.abandonner(n); }
}
let ecriture = Promise.resolve();
function sauver() {
  const texte = app.compte_a_garder();
  if (texte != null) ecriture = ecriture.catch(() => {}).then(() => garderCompte(texte));
  return ecriture;
}

let enCours = false;
async function passer() {
  if (enCours) return; enCours = true;
  try { await demander("GET", "passer"); } catch (e) { console.error(e); } finally { enCours = false; }
}

const pret = (async () => {
  importScripts(PYODIDE + "pyodide.js");
  const [py, moteur] = await Promise.all([loadPyodide({indexURL: PYODIDE}), fetch("moteur.zip").then(r => { if (!r.ok) throw new Error("moteur " + r.status); return r.arrayBuffer(); }), ouvrirBase().then(b => { base = b; })]);
  py.unpackArchive(moteur, "zip", {extractDir: "/app"});
  py.globals.set("compte", await lireCompte() ?? null);
  app = py.runPython(`
import os, sys
sys.path.insert(0, "/app")
from analyse_crypto import autonome
autonome.installer()
os.makedirs("/donnees", exist_ok=True)
autonome.Application("/donnees", compte)`);
})();
pret.then(() => { postMessage({pret: true}); passer(); }, e => postMessage({echec: String(e && e.message || e)}));

onmessage = async ({data: d}) => {
  try { await pret; } catch { return; }
  if (d.passer) return passer();
  try {
    const r = await demander(d.methode, d.chemin, d.corps);
    postMessage({id: d.id, statut: r.statut, corps: r.corps}); if (app.passage_demande()) passer();
  } catch (e) { console.error(e); postMessage({id: d.id, statut: 500, corps: {erreur: e && e.name === "QuotaExceededError" ? "Le téléphone n'a plus de place pour enregistrer le compte démo." : "Erreur interne."}}); }
};
