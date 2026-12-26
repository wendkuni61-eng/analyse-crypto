"""Interface web locale : python3 -m analyse_crypto.web

Lecture seule : aucune route ne permet de passer un ordre.
"""
import argparse
import hmac
import json
import math
import os
import re
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import VERSION, copie
from .bourses import source_de
from .cryptos import NOMS_AFFICHES
from .donnees import DUREES, Binance, ErreurDonnees, Simulation, normaliser_symbole
from .demo import LEVIER_MAXIMUM, SUIVI_MAXIMUM, TAILLE_MINIMUM, Demo
from .moteur import HORIZONS
from .service import RACINE, analyser_strategies, charger_preuves, dossier_donnees, lire_config
from .strategies import STRATEGIES
from .zones import nouveautes, zones

PAGE = Path(__file__).resolve().parent / "page.html"
ICONE = PAGE.with_name("icone.svg")


def lire_strategies(parametres):
    choix = parametres.get("strategie", "repli")
    if choix == "toutes":
        return tuple(STRATEGIES)
    if choix not in STRATEGIES:
        raise ValueError("Stratégie inconnue.")
    return (choix,)


def lire_nombre(texte, nom, mini, maxi):
    try:
        x = float(re.sub(r"\s", "", texte).replace(",", "."))
    except ValueError:
        x = math.nan
    if not mini <= x <= maxi:  # faux aussi pour NaN
        raise ValueError(f"{nom} : entrez un nombre entre {mini:g} et {maxi:,.0f}.".replace(",", " "))
    return x


def etudier(source, preuves, parametres):
    config = lire_config()
    mode = parametres.get("mode", "spot")
    horizon = parametres.get("horizon", "moyen")
    if mode not in ("spot", "futures") or horizon not in HORIZONS:
        raise ValueError("Mode ou horizon inconnu.")
    symbole = normaliser_symbole(parametres.get("symbole", ""))
    if "capital" in parametres:
        config["capital"] = lire_nombre(parametres["capital"], "Capital", 1, 1e9)
    if "risque" in parametres:
        config["risque_pct"] = lire_nombre(parametres["risque"], "Risque (%)", 0.01, 10)

    strategie, = lire_strategies(parametres)[:1]
    _, analyses = analyser_strategies(source, symbole, mode, config, (horizon,), tuple(STRATEGIES), True)
    a = analyses[strategie, horizon]
    if isinstance(a, str):
        raise ValueError(a)
    return {
        "strategie": strategie, "strategies": [
            {"id": s, **textes, "decision": analyses[s, horizon]["decision"],
             "preuve": preuves.get((s, horizon, mode))} for s, textes in STRATEGIES.items()],
        "symbole": symbole, "horizon": horizon, "source": source.nom,
        "heure": int(time.time() * 1000), "unites": list(HORIZONS[horizon]),
        "capital": config["capital"], "risque_pct": config["risque_pct"],
        "analyse": a,
        "duree_tendance": DUREES[HORIZONS[horizon][0]],
        "reglages": {"glissement_pct": config["glissement_stop_pct"], "frais_pct": config["frais_pct"][mode], "levier_conseille_max": config["levier_maximum"],
                     "maintenance_pct": config["marge_maintenance_pct"]},
        "preuve": preuves.get((strategie, horizon, mode)),
    }


def graphique(source, parametres):
    """Bougies à afficher, dans l'unité de temps choisie. Sans effet sur l'analyse."""
    mode, unite = parametres.get("mode", "spot"), parametres.get("unite", "4h")
    if mode not in ("spot", "futures") or unite not in DUREES:
        raise ValueError("Mode ou unité de temps inconnu.")
    symbole = normaliser_symbole(parametres.get("symbole", ""))
    bougies, en_cours = source.serie(symbole, unite, mode, 499)
    return {
        "symbole": symbole, "mode": mode, "unite": unite, "duree": DUREES[unite],
        "bougies": [[b.temps, b.ouverture, b.haut, b.bas, b.cloture, b.volume]
                    for b in bougies + ([en_cours] if en_cours else [])],
        "en_cours": en_cours is not None,  # la dernière bougie n'est pas terminée
    }


def scanner(source, preuves, parametres):
    """Analyse une crypto sur les trois horizons, avec le même moteur que l'écran principal."""
    config = lire_config()
    mode = parametres.get("mode", "spot")
    if mode not in ("spot", "futures"):
        raise ValueError("Mode inconnu.")
    symbole = normaliser_symbole(parametres.get("symbole", ""))
    prix, analyses = analyser_strategies(source, symbole, mode, config,
                                         strategies=lire_strategies(parametres))
    resultats = []
    for (strategie, horizon), r in analyses.items():
        if isinstance(r, str):  # crypto trop récente pour cet horizon
            resultats.append({"strategie": strategie, "horizon": horizon, "decision": "impossible",
                              "motif": r})
            continue
        ligne = {"strategie": strategie, "horizon": horizon, "decision": r["decision"],
                 "motif": r["motif"]}
        if r["plan"]:
            bas, haut = r["plan"]["zone_entree"]
            ligne.update(
                zone_entree=[bas, haut], stop=r["plan"]["stop"],
                objectif=r["plan"]["objectifs"][0]["prix"],
                ratio=r["plan"]["objectifs"][0]["ratio"],
                r_moyen=preuves.get((strategie, horizon, mode), {}).get("r_moyen"),
                # Mouvement nécessaire pour atteindre la zone, 0 si le prix y est déjà.
                distance_pct=100 * ((haut if prix > haut else bas if prix < bas else prix)
                                    / prix - 1),
                brusque=any("brusque" in a for a in r["avertissements"]))
        resultats.append(ligne)
    return {"symbole": symbole, "source": source.nom, "prix": prix, "resultats": resultats}


def analyse_complete(source, parametres):
    """Toutes les stratégies sur tous les horizons : signaux du moment et zones à surveiller.

    `connus` : clés déjà annoncées, pour ne renvoyer dans `messages` que les nouveautés.
    """
    config = lire_config()
    mode = parametres.get("mode", "spot")
    if mode not in ("spot", "futures"):
        raise ValueError("Mode inconnu.")
    symbole = normaliser_symbole(parametres.get("symbole", ""))
    prix, analyses = analyser_strategies(source, symbole, mode, config,
                                         strategies=tuple(STRATEGIES), avec_scenarios=True)
    liste = zones(prix, analyses, config["ratio_minimum"])
    messages, cles = nouveautes(symbole, mode, parametres.get("plateforme") or "binance", liste,
                                set(parametres.get("connus", "").split(",")))
    faites = [a for a in analyses.values() if not isinstance(a, str)]
    if not faites:
        raise ValueError("Cette crypto est trop récente pour être analysée.")
    return {"symbole": symbole, "mode": mode, "source": source.nom, "prix": prix,
            "heure": int(time.time() * 1000), "analyses": len(faites), "zones": liste,
            "tendances": {h: analyses["repli", h]["tendance"] for h in HORIZONS
                          if not isinstance(analyses["repli", h], str)},
            "messages": messages, "cles": cles}


def candidats(source, parametres):
    mode = parametres.get("mode", "spot")
    if mode not in ("spot", "futures"):
        raise ValueError("Mode inconnu.")
    return {"symboles": source.candidats(mode)}


def lister_cryptos(source):
    return {"liste": [{**m, "nom": NOMS_AFFICHES.get(m["symbole"][:-4], "")}
                      for m in source.toutes("spot")]}


def suivre_marches(source, parametres):
    """Prix en direct : la liste (spot) et la crypto affichée, dans son mode."""
    symboles = [normaliser_symbole(s) for s in parametres.get("symboles", "").split(",") if s]
    mode = parametres.get("mode", "spot")
    if len(symboles) > SUIVI_MAXIMUM or mode not in ("spot", "futures"):
        raise ValueError("Demande invalide.")
    liste = source.marches(symboles) if symboles else []
    actif = None
    if parametres.get("actif"):
        symbole = normaliser_symbole(parametres["actif"])
        actif = next((m for m in liste if m["symbole"] == symbole and mode == "spot"), None)
        try:
            actif = actif or source.marche(symbole, mode)
        except ErreurDonnees:
            pass  # la liste reste utile même si ce marché est indisponible
    return {"liste": liste, "actif": actif}


def lectures(source, preuves, chemin, parametres):
    """Le calcul demandé par une adresse en lecture seule, ou None si elle n'existe pas."""
    def ici():
        return source_de(source, parametres.get("plateforme"))
    return {
        "/api/marches": lambda: suivre_marches(ici(), parametres),
        "/api/bougies": lambda: graphique(ici(), parametres),
        "/api/cryptos": lambda: lister_cryptos(ici()),
        "/api/candidats": lambda: candidats(ici(), parametres),
        "/api/scanner": lambda: scanner(ici(), preuves, parametres),
        "/api/complet": lambda: analyse_complete(ici(), parametres),
        "/api/analyse": lambda: etudier(ici(), preuves, parametres),
    }.get(chemin)


def executer(calcul, noter=lambda e: None):
    """(statut, réponse) : la page doit toujours recevoir une réponse lisible."""
    try:
        return 200, calcul()
    except ErreurDonnees as e:
        return 502, {"erreur": str(e)}
    except ValueError as e:
        return 400, {"erreur": str(e)}
    except Exception as e:
        noter(e)
        return 500, {"erreur": "Erreur interne."}


def lire_prix_ordre(d):
    """(limite, stop) selon le type d'ordre ; (None, None) au marché."""
    genre = d.get("type") or "marche"
    if genre not in ("marche", "limite", "stop"):
        raise ValueError("Type d'ordre inconnu.")
    lire = lambda cle, nom: lire_nombre(str(d.get(cle, "")), nom, 1e-12, 1e9)
    stop = lire("stop", "Prix stop ($)") if genre == "stop" else None
    return (None if genre == "marche" else lire("limite", "Prix limite ($)")), stop


def lire_sltp(d):
    """Stop loss et take profit, tous deux facultatifs."""
    return [lire_nombre(str(d[cle]), nom, 1e-12, 1e9) if str(d.get(cle) or "").strip() else None
            for cle, nom in (("sl", "Stop loss ($)"), ("tp", "Take profit ($)"))]


def agir_demo(demo, d):
    """Actions sur le compte démo (argent fictif)."""
    with demo.actions:
        _agir_demo(demo, d)
        demo.marquer()


def _agir_demo(demo, d):
    action = d.get("action")
    if action == "fermer":
        demo.fermer(d.get("id"))
    elif action == "acheter":
        montant = lire_nombre(str(d.get("montant", "")), "Montant ($)", TAILLE_MINIMUM, 1e9)
        limite, stop = lire_prix_ordre(d)
        demo.acheter(str(d.get("symbole", "")), montant, limite, d.get("plateforme") or "binance",
                     stop, *lire_sltp(d))
    elif action == "proteger":
        demo.proteger(d.get("id"), *lire_sltp(d))
    elif action == "securiser":
        demo.securiser(d.get("actif") is True, d["attendre"] is True if "attendre" in d else None)
    elif action == "vendre":
        demo.vendre(d.get("id"), *lire_prix_ordre(d))
    elif action == "annuler_vente":
        demo.annuler_vente(d.get("id"))
    elif action == "reinitialiser":
        demo.reinitialiser(lire_nombre(str(d.get("capital", "")), "Capital de départ", 10, 1e9))
    elif action in ("ordre", "auto"):
        risque = lire_nombre(str(d.get("risque", "")), "Risque (%)", 0.01, 10)
        if action == "ordre":
            levier = mise = None
            if d.get("mode") == "futures":
                levier = int(lire_nombre(str(d.get("levier", "")), "Levier", 1, LEVIER_MAXIMUM))
                if str(d.get("mise") or "").strip():
                    mise = lire_nombre(str(d["mise"]), "Mise ($)", 1, 1e9)
            demo.ordre(str(d.get("symbole", "")), d.get("mode"), d.get("horizon"),
                       d.get("sens"), risque, levier, mise, d.get("marche") is True,
                       lire_strategies(d)[0], d.get("plateforme") or "binance")
        else:
            symboles = d.get("symboles")
            if not isinstance(symboles, list):
                raise ValueError("Demande invalide.")
            strategies = d.get("strategies", ["repli"])
            if not isinstance(strategies, list) or not all(s in STRATEGIES for s in map(str, strategies)):
                raise ValueError("Stratégie inconnue.")
            demo.regler_auto(d.get("actif") is True, d.get("mode"), [str(s) for s in symboles],
                             risque, [str(s) for s in strategies],
                             d.get("plateforme") or "binance",
                             lire_nombre(str(d["part"]), "Part du capital (%)", 1, 10) if d.get("part") else None,
                             d["tri"] is True if "tri" in d else None)
            demo.relancer()
    else:
        raise ValueError("Action inconnue.")


def adresse_en_ligne():
    """Adresse de la version téléphone, publiée par GitHub Pages."""
    proprietaire, depot = (Path(__file__).parent / "depot.txt").read_text(encoding="utf-8").strip().split("/")[3:5]
    return f"https://{proprietaire}.github.io/{depot}/"


def creer_serveur(source, hote="127.0.0.1", port=8000, demo=None, maj=None,
                  telephone=None, code=None, synchro=None):
    """`code` : secret exigé de chaque demande, pour le serveur ouvert au téléphone."""
    preuves = charger_preuves()

    class Requete(BaseHTTPRequestHandler):
        def handle(self):
            try:
                super().handle()
            except ConnectionError:
                pass  # la page a été fermée ou rechargée avant la réponse

        def _repondre(self, statut, contenu, type_mime, contenu_page=False):
            self.send_response(statut)
            self.send_header("Content-Type", f"{type_mime}; charset=utf-8")
            self.send_header("Content-Length", str(len(contenu)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            if code is not None and contenu_page:
                self.send_header("Set-Cookie", f"code={code}; Path=/; Max-Age=31536000; HttpOnly; SameSite=Lax")
            self.end_headers()
            self.wfile.write(contenu)

        def _json(self, statut, objet):
            self._repondre(statut, json.dumps(objet, ensure_ascii=False).encode(),
                           "application/json")

        def _autorise(self):
            if code is None:
                return True
            # Le code arrive par le QR code, puis le téléphone le garde dans un cookie.
            recus = parse_qs(urlsplit(self.path).query).get("c", [])
            recus += [c[5:] for c in self.headers.get("Cookie", "").split("; ") if c.startswith("code=")]
            if any(hmac.compare_digest(r.encode(), code.encode()) for r in recus):
                return True
            self._repondre(403, "<!DOCTYPE html><meta name=viewport content='width=device-width'><body "
                           "style='font:18px sans-serif;padding:24px'>Accès refusé. Sur votre ordinateur, "
                           "ouvrez Analyse Crypto, cliquez sur « Téléphone », puis scannez le QR "
                           "code.".encode(), "text/html")
            return False

        def do_GET(self):
            if not self._autorise():
                return None
            url = urlsplit(self.path)
            if url.path == "/":
                return self._repondre(200, PAGE.read_bytes(), "text/html", True)
            if url.path == "/t" and code is not None and demo:
                with demo.verrou:
                    contenu = copie.page(demo.etat, adresse_en_ligne(), synchro.invitation() if synchro else "")
                return self._repondre(200, contenu.encode(), "text/html")
            if url.path == "/icone.svg":
                return self._repondre(200, ICONE.read_bytes(), "image/svg+xml")
            if url.path == "/api/identite":
                return self._json(200, {"application": "analyse-crypto", "version": VERSION})
            if url.path == "/api/presence":
                return self._presence()
            if url.path == "/api/maj":
                return self._json(200, maj.resume() if maj else {"active": False})
            if url.path == "/api/telephone":
                return self._json(200, telephone.resume() if telephone else {"possible": False})
            if url.path == "/api/synchro":
                return self._json(200, synchro.resume() if synchro and code is None else {"possible": False})
            if url.path == "/api/demo" and demo:
                return self._traiter(demo.resume)
            calcul = lectures(source, preuves, url.path,
                              {k: v[0] for k, v in parse_qs(url.query).items()})
            if not calcul:
                return self._json(404, {"erreur": "Page introuvable."})
            self._traiter(calcul)

        def do_POST(self):
            if not self._autorise():
                return None
            # Cet en-tête empêche un autre site ouvert dans le navigateur d'agir à notre place.
            if self.path == "/api/maj" and maj and self.headers.get("X-Analyse-Crypto"):
                taille = int(self.headers.get("Content-Length") or 0)
                if not taille:
                    maj.noter(vue=True, echec=None)
                    return self._json(200, {})
                if taille > 1000:
                    return self._json(400, {"erreur": "Demande invalide."})
                corps = self.rfile.read(taille)
                self._traiter(lambda: maj.agir(json.loads(corps)["action"]))
                if maj.a_lancer:
                    self.server.arret = True
                    threading.Thread(target=self.server.shutdown, daemon=True).start()
                return None
            if self.path not in ("/api/demo", "/api/telephone", "/api/synchro") or not demo or not self.headers.get("X-Analyse-Crypto"):
                return self._json(403, {"erreur": "Demande refusée."})

            def agir():
                taille = int(self.headers.get("Content-Length", 0))
                if not 0 < taille < 10_000:
                    raise ValueError("Demande invalide.")
                d = json.loads(self.rfile.read(taille))
                if not isinstance(d, dict):
                    raise ValueError("Demande invalide.")
                if self.path == "/api/telephone":
                    if not telephone:
                        raise ValueError("Ce réglage se fait sur l'ordinateur.")
                    telephone.activer(d.get("actif") is True, d.get("nouveau_code") is True)
                    return telephone.resume()
                if self.path == "/api/synchro":
                    if not synchro or code is not None:
                        raise ValueError("Ce réglage se fait sur l'ordinateur.")
                    synchro.arreter()
                    return synchro.resume()
                agir_demo(demo, d)
                return demo.resume()
            self._traiter(agir)

        def _traiter(self, calcul):
            self._json(*executer(calcul, lambda e: self.log_error("%r", e)))

        def _presence(self):
            """Connexion gardée ouverte par la page : permet de savoir si une fenêtre existe."""
            with self.server.verrou:
                self.server.fenetres += 1
            try:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                while not self.server.arret:
                    self.wfile.write(b": ok\n\n")
                    self.wfile.flush()
                    time.sleep(2)
            except OSError:
                pass  # fenêtre fermée
            finally:
                with self.server.verrou:
                    self.server.fenetres -= 1

        def log_request(self, *_):
            pass

    class Serveur(ThreadingHTTPServer):
        # Sous Windows, cette option laisserait deux applications partager le même port.
        allow_reuse_address = os.name != "nt"
        fenetres, arret = 0, False
        verrou = threading.Lock()

    return Serveur((hote, port), Requete)


def main():
    a = argparse.ArgumentParser(description="Interface web de l'analyse crypto")
    a.add_argument("--port", type=int, default=8000)
    a.add_argument("--reseau", action="store_true",
                   help="ouvrir aux appareils du même réseau (ex. téléphone)")
    a.add_argument("--source", choices=("binance", "simulation"), default="binance")
    a.add_argument("--sans-navigateur", action="store_true")
    args = a.parse_args()
    source = Binance() if args.source == "binance" else Simulation()
    demo = Demo(source, dossier_donnees() / (
        "demo.json" if args.source == "binance" else "demo-simulation.json"))
    # Si le port est pris (application déjà ouverte, par exemple), on essaie les suivants.
    for port in range(args.port, args.port + 10):
        try:
            serveur = creer_serveur(source, "0.0.0.0" if args.reseau else "127.0.0.1", port, demo)
            break
        except OSError as e:
            erreur = e
    else:
        sys.exit(f"Aucun port disponible à partir de {args.port} ({erreur}).")
    demo.demarrer()
    adresse = f"http://localhost:{port}"
    print(f"Application ouverte sur {adresse}  (Ctrl+C pour arrêter)", flush=True)
    if not args.sans_navigateur:
        threading.Timer(0.5, webbrowser.open, (adresse,)).start()
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        print("\nApplication arrêtée.")


if __name__ == "__main__":
    main()
