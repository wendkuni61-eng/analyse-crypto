"""Alertes de prix et de signaux quand l'application du téléphone est fermée.

Lancé par GitHub Actions. Le secret ALERTES, créé par le téléphone, contient de quoi lui envoyer
une notification et la clé qui chiffre les réglages. Le dépôt est public, son journal aussi :
rien de personnel n'est affiché, et l'état gardé entre deux passages est chiffré.
"""
import base64
import json
import os
import secrets
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from cryptography.exceptions import InvalidTag  # noqa: E402
from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # noqa: E402

from analyse_crypto import web  # noqa: E402
from analyse_crypto.bourses import source_de  # noqa: E402
from analyse_crypto.donnees import Binance  # noqa: E402

FICHIER = RACINE / ".veille" / "etat"
RELAIS = "https://ntfy.sh/"
SILENCE = 4 * 3600 * 1000  # délai avant de répéter un même signal, comme dans l'application
STRATEGIES = {"repli": "Repli", "cassure": "Cassure", "croisement": "Croisement", "rebond": "Rebond"}
PLATEFORMES = {"binance": "Binance", "okx": "OKX", "bybit": "Bybit"}


def b64(octets):
    return base64.urlsafe_b64encode(octets).decode().rstrip("=")


def de_b64(texte):
    return base64.urlsafe_b64decode(texte + "=" * (-len(texte) % 4))


def chiffrer(objet, cle):
    n = secrets.token_bytes(12)
    return b64(n + AESGCM(cle).encrypt(n, json.dumps(objet).encode(), None))


def dechiffrer(texte, cle):
    brut = de_b64(texte.strip())
    return json.loads(AESGCM(cle).decrypt(brut[:12], brut[12:], None))


def court(symbole):
    return symbole.removesuffix("USDT")


def nombre(x):
    decimales = 2 if x >= 1000 else 3 if x >= 1 else 6
    return f"{x:,.{decimales}f}".replace(",", " ").replace(".", ",")


def lire_reglages(code, anciens):
    """Derniers réglages envoyés par le téléphone, ou les précédents si rien de nouveau."""
    try:
        r = urllib.request.Request(RELAIS + code["sujet"] + "/json?poll=1&since=all",
                                   headers={"User-Agent": "analyse-crypto"})
        with urllib.request.urlopen(r, timeout=20) as f:
            lignes = f.read(2_000_000).decode().splitlines()
    except OSError:
        print("Réglages : relais injoignable, réglages précédents gardés.")
        return anciens
    recent = anciens
    for ligne in lignes:
        try:
            m = json.loads(ligne)
            if m.get("event") != "message":
                continue
            d = dechiffrer(m["message"], de_b64(code["cle"]))
        except (ValueError, KeyError, InvalidTag):
            continue  # message étranger : la clé ne correspond pas
        if d["maj"] > (recent or {"maj": 0})["maj"]:
            recent = d
    return recent


def verifier_prix(source, reglages, etat, maintenant):
    """Regarde aussi les plus hauts et plus bas depuis le dernier passage : rien n'est manqué."""
    faites, messages, rates = set(etat.get("prix_faits", [])), [], 0
    for a in reglages["prix"]:
        if a["id"] in faites:
            continue
        depuis = max(etat.get("prix_vus", {}).get(a["id"], 0), a["date"])
        try:
            s = source_de(source, a["pf"])
            prix = s.prix(a["s"], a["mode"])
            unite, duree = ("1m", 60_000) if maintenant - depuis < 280 * 60_000 else ("15m", 900_000)
            # Une bougie commencée avant l'alerte peut contenir un prix plus ancien qu'elle.
            debut = depuis if depuis == a["date"] else depuis - duree
            bougies = [b for b in s.bougies(a["s"], unite, a["mode"], 300) if b.temps >= debut]
        except Exception:
            rates += 1
            continue
        extreme = (max([prix, *(b.haut for b in bougies)]) if a["sens"] == 1 else
                   min([prix, *(b.bas for b in bougies)]))
        etat.setdefault("prix_vus", {})[a["id"]] = maintenant
        if a["sens"] * (extreme - a["cible"]) >= 0:
            faites.add(a["id"])
            messages.append({"titre": f"{court(a['s'])} a atteint {nombre(a['cible'])}",
                             "texte": f"Le prix est maintenant à {nombre(prix)} sur {PLATEFORMES[a['pf']]}. "
                                      "Cette alerte est terminée.",
                             "id": a["id"], "x": {"s": a["s"], "mode": a["mode"], "pf": a["pf"]}})
    ids = {a["id"] for a in reglages["prix"]}
    etat["prix_faits"] = sorted(faites & ids)
    etat["prix_vus"] = {k: v for k, v in etat.get("prix_vus", {}).items() if k in ids}
    return messages, rates


def verifier_signaux(source, preuves, reglages, etat, maintenant):
    choix = json.dumps([reglages[k] for k in ("pf", "modes", "strategies", "horizons")])
    # Premier passage : l'application vient déjà d'annoncer les signaux présents.
    premier = etat.get("choix") != choix
    suivis = {} if premier else etat["suivis"]
    taches = [(m, s) for m in reglages["modes"] for s in reglages["symboles"]]

    def analyser(t):
        try:
            return t, web.lectures(source, preuves, "/api/scanner", {
                "plateforme": reglages["pf"], "symbole": t[1], "mode": t[0], "strategie": "toutes"})()
        except Exception:
            return t, None
    messages, rates = [], 0
    with ThreadPoolExecutor(4) as pool:
        for (mode, s), d in pool.map(analyser, taches):
            if d is None:
                rates += 1
                continue
            for x in d["resultats"]:
                if x["strategie"] not in reglages["strategies"] or x["horizon"] not in reglages["horizons"]:
                    continue
                sens = 1 if "long" in x["decision"] else -1 if "short" in x["decision"] else 0
                base = "|".join((mode, s, x["strategie"], x["horizon"]))
                for q in (1, -1):
                    if q != sens and f"{base}|{q}" in suivis:
                        suivis[f"{base}|{q}"]["present"] = False
                if not sens:
                    continue
                t, dedans = suivis.get(f"{base}|{sens}"), x["distance_pct"] == 0
                arrivee = False
                if t is None or (not t["present"] and maintenant - t["date"] > SILENCE):
                    suivis[f"{base}|{sens}"] = {"date": maintenant, "present": True, "entree": dedans}
                else:
                    t["present"] = True
                    if not dedans or t["entree"]:
                        continue
                    t["entree"] = arrivee = True
                if premier:
                    continue
                etat_prix = ("" if arrivee else " Le prix est déjà dans la zone d'entrée." if dedans
                             else " Le prix n'y est pas encore : attendez.")
                messages.append({
                    "titre": f"{court(s)} : " + ("le prix est à l'entrée" if arrivee else
                                                 "achat possible" if sens == 1 else "vente possible"),
                    "texte": f"{STRATEGIES[x['strategie']]}, {x['horizon']} terme, "
                             f"{'Spot' if mode == 'spot' else 'Futures'} sur {PLATEFORMES[reglages['pf']]}. "
                             f"Entrée {nombre(x['zone_entree'][0])} à {nombre(x['zone_entree'][1])}, "
                             f"SL {nombre(x['stop'])}, TP1 {nombre(x['objectif'])}.{etat_prix} "
                             "Signal à vérifier, sans garantie.",
                    "x": {"s": s, "mode": mode, "strategie": x["strategie"], "horizon": x["horizon"],
                          "pf": reglages["pf"]}})
    etat["choix"] = choix
    etat["suivis"] = {k: t for k, t in suivis.items()
                      if t["present"] or maintenant - t["date"] <= SILENCE}
    if len(messages) > 2:
        titres = [m["titre"] for m in messages]
        messages = [{"titre": f"{len(messages)} alertes", "x": None,
                     "texte": ", ".join(titres[:6]) + ("…" if len(titres) > 6 else ".")}]
    return messages, rates, len(taches)


def verifier_attentes(source, preuves, reglages, etat, maintenant):
    """Cryptos pour lesquelles l'utilisateur a touché « Attendre » : zones et signaux du moment."""
    anciens, nouveaux, messages, rates = etat.get("attentes", {}), {}, [], 0
    for a in reglages.get("attentes", []):
        cle = "|".join((a["pf"], a["mode"], a["s"]))
        connus = {k: t for k, t in anciens.get(cle, {}).items() if maintenant - t <= SILENCE}
        try:
            d = web.lectures(source, preuves, "/api/complet", {
                "plateforme": a["pf"], "symbole": a["s"], "mode": a["mode"], "connus": ",".join(connus)})()
        except Exception:
            rates += 1
            if cle in anciens:
                nouveaux[cle] = anciens[cle]
            continue
        # Premier passage : l'application vient de montrer ces zones.
        if cle in anciens:
            messages += d["messages"]
        nouveaux[cle] = {**connus, **{k: maintenant for k in d["cles"]}}
    etat["attentes"] = nouveaux
    return messages, rates


def envoyer(code, message):
    """True si la notification est acceptée, False si le téléphone ne la veut plus."""
    from pywebpush import WebPushException, webpush
    for essai in range(3):
        try:
            webpush(code["abonnement"], json.dumps({**message, "date": int(time.time() * 1000)}),
                    vapid_private_key=code["vapid"], vapid_claims={"sub": code["site"]},
                    ttl=6 * 3600, headers={"Urgency": "high"}, timeout=20)
            return True
        except WebPushException as e:
            statut = e.response.status_code if e.response is not None else 0
            print("Notification refusée, code", statut)
            if statut in (401, 403, 404, 410):
                return False
        except OSError:
            print("Service de notification injoignable.")
        time.sleep(3 * (essai + 1))
    return None


def passer(code, etat, source, maintenant, envoyer=envoyer):
    """Un passage complet. Modifie `etat`, renvoie un résumé sans rien de personnel."""
    preuves = web.charger_preuves()
    if etat.get("abonne") != code["abonnement"]["endpoint"]:
        etat.clear()
        if envoyer(code, {"titre": "Alertes à distance activées", "x": None,
                          "texte": "Vous serez prévenu même quand l'application est fermée."}) is not True:
            return "Le téléphone n'a pas pu être joint."
        etat["abonne"] = code["abonnement"]["endpoint"]
    etat["reglages"] = reglages = lire_reglages(code, etat.get("reglages"))
    if not reglages:
        return "Réglages pas encore reçus : ouvrir l'application sur le téléphone."
    if reglages.get("arret"):
        return "Rien à surveiller."
    messages, rates = verifier_prix(source, reglages, etat, maintenant)
    attendues, r = verifier_attentes(source, preuves, reglages, etat, maintenant)
    messages += attendues
    rates += r
    total = 0
    if reglages["actif"]:
        signaux, r, total = verifier_signaux(source, preuves, reglages, etat, maintenant)
        messages += signaux
        rates += r
    else:
        etat.pop("choix", None)
    envoyes = sum(envoyer(code, m) is True for m in messages)
    return (f"{len(reglages['prix'])} alertes de prix, {len(reglages.get('attentes', []))} attentes, {total} analyses, {rates} sans réponse, "
            f"{envoyes} notifications sur {len(messages)}.")


def main():
    if not os.environ.get("ALERTES", "").strip():
        return print("Alertes à distance non installées.")
    try:
        code = json.loads(de_b64("".join(os.environ["ALERTES"].split())))
        cle = de_b64(code["cle"])
        code["abonnement"]["endpoint"], code["sujet"], code["vapid"], code["site"]
    except (ValueError, KeyError, TypeError):
        sys.exit("Le secret ALERTES est incomplet : recopiez le code depuis le téléphone.")
    try:
        etat = dechiffrer(FICHIER.read_text(), cle)
    except (OSError, ValueError, InvalidTag):
        etat = {}
    print(passer(code, etat, Binance(), int(time.time() * 1000)))
    FICHIER.parent.mkdir(exist_ok=True)
    FICHIER.write_text(chiffrer(etat, cle))


if __name__ == "__main__":
    main()
