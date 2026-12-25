/* Alertes quand l'application est fermée : GitHub surveille, le téléphone reçoit une notification.
   Le téléphone crée ses clés, donne à recopier un code dans GitHub, puis envoie ses réglages chiffrés. */
"use strict";
(() => {
  if (!("PushManager" in window) || !("serviceWorker" in navigator)) return;
  const CLE_D = "analyse-crypto-distance", RELAIS = "https://ntfy.sh/", CASIER = "alertes-recues";
  const m = /^([\w-]+)\.github\.io$/.exec(location.hostname), depot = m && `https://github.com/${m[1]}/${location.pathname.split("/")[1]}`;
  let d = null; try { d = JSON.parse(localStorage.getItem(CLE_D)); } catch {}
  const garderD = () => localStorage.setItem(CLE_D, JSON.stringify(d));
  const b64 = o => { let t = ""; for (const x of new Uint8Array(o)) t += String.fromCharCode(x); return btoa(t).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, ""); };
  const deB64 = t => Uint8Array.from(atob(t.replace(/-/g, "+").replace(/_/g, "/")), c => c.charCodeAt(0));

  const zone = document.createElement("div"); zone.id = "distance";
  zone.innerHTML = `<h3>Même quand l'application est fermée</h3><p class="note" id="diEtat" role="status"></p><p class="note ko" id="diErreur" role="alert" hidden></p>
<div id="diEtapes" hidden><ol><li>Copiez le code : <button class="bouton" id="diCopier">Copier le code</button></li><li>Ouvrez GitHub, connecté à votre compte : <button class="bouton sobre" id="diGithub">Ouvrir GitHub</button></li><li>Dans la case <b>Name</b> (Nom), tapez <b>ALERTES</b>.</li><li>Dans la case <b>Secret</b>, collez le code.</li><li>Touchez <b>Add secret</b> (Ajouter un secret).</li></ol><p>Une notification confirmera que tout marche, en général en moins d'une heure. Ce code est secret : ne l'envoyez à personne.</p></div>
<div class="rangee"><button class="bouton" id="diInstaller">Installer</button><button class="bouton sobre" id="diArret" hidden>Arrêter</button></div>`;
  const style = document.createElement("style"); style.textContent = "#distance ol{padding-left:20px}#distance li{margin:10px 0}#distance li .bouton{display:block;margin-top:6px}"; document.head.append(style);
  $("alPositions").closest(".cases").after(zone);
  const erreurD = t => { $("diErreur").hidden = !t; $("diErreur").textContent = t || ""; };

  /* Vérifié depuis GitHub : ces plateformes refusent ses serveurs. */
  const bloquees = () => { const non = (pf, mode) => pf === "bybit" || pf === "binance" && mode === "futures"; return [...al.prix, ...al.attentes].some(a => non(a.pf, a.mode)) || al.actif && al.modes.some(m => non(etat.plateforme, m)); };
  function afficherD() {
    $("diEtat").textContent = !d ? "Arrêtées. GitHub peut surveiller vos alertes de prix et vos signaux à la place du téléphone. C'est gratuit, avec environ une heure de retard, parfois plus."
      : d.perdu ? "Le téléphone a changé d'adresse de notification : touchez « Refaire », puis recopiez le nouveau code dans GitHub."
      : d.active ? `Activées. ${al.prix.length} alerte${al.prix.length > 1 ? "s" : ""} de prix, ${al.attentes.length} crypto${al.attentes.length > 1 ? "s" : ""} en attente, signaux ${al.actif ? "activés" : "coupés"}. ${d.envoye === cleReglages() ? "Vos derniers réglages sont envoyés à GitHub." : "Envoi de vos réglages…"} Vos positions démo ne sont pas surveillées à distance.${bloquees() ? " Attention : GitHub ne peut lire ni les Futures de Binance, ni Bybit. Pour ceux-là, choisissez OKX." : ""}`
      : "Encore une étape : placez le code dans GitHub.";
    $("diEtapes").hidden = !d || d.active || d.perdu; $("diArret").hidden = !d; $("diInstaller").hidden = !!d && !d.perdu; $("diInstaller").textContent = d ? "Refaire" : "Installer";
  }
  const code = () => b64(new TextEncoder().encode(JSON.stringify({abonnement: d.abonnement, vapid: d.vapid, cle: d.cle, sujet: d.sujet, site: location.origin})));

  $("diInstaller").onclick = async () => {
    erreurD(); $("diInstaller").disabled = true;
    try {
      if (await Notification.requestPermission() !== "granted") throw new Error("Les notifications sont bloquées. Autorisez-les pour cette application dans les réglages du téléphone, puis réessayez.");
      const r = await navigator.serviceWorker.ready, vieux = await r.pushManager.getSubscription(); if (vieux) await vieux.unsubscribe();
      const p = await crypto.subtle.generateKey({name: "ECDSA", namedCurve: "P-256"}, true, ["sign"]), publique = await crypto.subtle.exportKey("raw", p.publicKey), jwk = await crypto.subtle.exportKey("jwk", p.privateKey);
      let a; try { a = await r.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: publique}); } catch (e) { console.error(e); throw new Error("Ce navigateur n'a pas pu s'abonner aux notifications. Vérifiez internet, ou installez l'application avec Chrome."); }
      const {endpoint, keys} = a.toJSON(), alea = n => b64(crypto.getRandomValues(new Uint8Array(n)));
      d = {abonnement: {endpoint, keys}, vapid: jwk.d, cle: alea(32), sujet: "ac-" + alea(24), active: false}; garderD(); synchroniser();
    } catch (e) { erreurD(e.message); }
    $("diInstaller").disabled = false; afficherD();
  };
  $("diCopier").onclick = async e => { try { await navigator.clipboard.writeText(code()); e.target.textContent = "Copié ✓"; } catch { erreurD("Le code n'a pas pu être copié. Rechargez l'application, puis réessayez."); } };
  $("diGithub").onclick = () => window.open(depot ? depot + "/settings/secrets/actions/new" : "https://github.com", "_blank", "noopener");
  $("diArret").onclick = async () => {
    erreurD(); try { await envoyerReglages({arret: true}); } catch { return erreurD("Pas de connexion : réessayez dans un instant."); }
    try { const a = await (await navigator.serviceWorker.ready).pushManager.getSubscription(); if (a) await a.unsubscribe(); } catch {}
    d = null; garderD(); afficherD();
  };

  /* ---- envoi des réglages, chiffrés : le relais ne voit qu'un texte illisible ---- */
  const reglages = () => ({actif: al.actif, modes: al.modes, strategies: al.strategies, horizons: al.horizons, pf: etat.plateforme, symboles: al.actif ? symboles() : [], attentes: al.attentes.map(({s, pf, mode}) => ({s, pf, mode})), prix: al.prix.map(({id, s, pf, mode, cible, sens, date}) => ({id, s, pf, mode, cible, sens, date}))});
  const cleReglages = () => JSON.stringify(reglages());
  async function envoyerReglages(objet) {
    const cle = await crypto.subtle.importKey("raw", deB64(d.cle), "AES-GCM", false, ["encrypt"]), n = crypto.getRandomValues(new Uint8Array(12));
    const c = new Uint8Array(await crypto.subtle.encrypt({name: "AES-GCM", iv: n}, cle, new TextEncoder().encode(JSON.stringify({maj: Date.now(), ...objet})))), tout = new Uint8Array(12 + c.length); tout.set(n); tout.set(c, 12);
    const texte = b64(tout); if (texte.length > 4000) throw new Error("trop long");
    const r = await fetch(RELAIS + d.sujet, {method: "POST", body: texte, credentials: "omit", referrerPolicy: "no-referrer", keepalive: true}); if (!r.ok) throw new Error(r.status);
  }
  let envoi = false, attendre = 0;
  async function synchroniser() {
    for (const a of al.prix) if (!a.id) { a.id = b64(crypto.getRandomValues(new Uint8Array(9))); a.date ??= Date.now(); garderAl(); }
    if (!d || d.perdu || envoi || Date.now() < attendre) return; const k = cleReglages();
    // Le relais oublie au bout de 12 h, et rien ne dit que GitHub a eu le temps de lire : on renvoie.
    if (k === d.envoye && Date.now() - d.quand < 6 * 36e5) return;
    envoi = true; try { await envoyerReglages(reglages()); if (d) { d.envoye = k; d.quand = Date.now(); garderD(); } erreurD(); } catch (e) { attendre = Date.now() + 60000; if (e.message === "trop long") erreurD("Votre liste est trop longue pour la surveillance à distance."); else erreurD("Vos réglages n'ont pas pu être envoyés à GitHub. Nouvel essai dans une minute."); }
    envoi = false; if ($("alertesDlg").open) afficherD();
  }
  setInterval(synchroniser, 3000);

  /* ---- alertes reçues pendant que l'application était fermée ---- */
  async function ramasser() {
    const c = await caches.open(CASIER), cles = await c.keys(); if (!cles.length) return;
    const recues = []; for (const k of cles) { try { recues.push(await (await c.match(k)).json()); } catch {} await c.delete(k); }
    recues.sort((a, b) => b.date - a.date); const finies = new Set(recues.map(r => r.id).filter(Boolean));
    al.prix = al.prix.filter(a => !finies.has(a.id)); al.historique = [...recues, ...al.historique].sort((a, b) => b.date - a.date).slice(0, 20); garderAl(); afficherAl(); $("cloche").classList.add("neuf");
    if (d && !d.active) { d.active = true; d.envoye = null; garderD(); synchroniser(); } afficherD();
  }
  async function verifierAbonnement() {
    if (!d || d.perdu) return; const a = await (await navigator.serviceWorker.ready).pushManager.getSubscription();
    if (d && (!a || a.endpoint !== d.abonnement.endpoint)) { d.perdu = true; garderD(); afficherD(); }
  }
  navigator.serviceWorker.addEventListener("message", e => { if (e.data && e.data.recue) ramasser(); });
  document.addEventListener("visibilitychange", () => { if (document.hidden) synchroniser(); else ramasser(); });
  $("ouvrirAlertes").addEventListener("click", () => { erreurD(); afficherD(); });
  if (location.hash.startsWith("#voir=")) { try { const x = JSON.parse(decodeURIComponent(location.hash.slice(6))); if (/^\w{2,30}$/.test(x.s) && ["spot", "futures"].includes(x.mode) && PLATEFORMES[x.pf]) { history.replaceState(null, "", location.pathname); if (!STRATEGIES[x.strategie] || !HOR[x.horizon]) delete x.strategie; voirAlerte(x); } } catch {} }
  afficherD(); ramasser(); verifierAbonnement().catch(() => {});
})();
