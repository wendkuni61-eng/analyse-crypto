"""Test de la méthode sur l'historique : python3 -m analyse_crypto.backtest

Règles de la simulation, volontairement prudentes :
- à chaque clôture, `analyser` ne reçoit que les bougies déjà terminées ;
- un plan devient un ordre limite, valable pendant la bougie suivante seulement ;
- si une bougie touche le stop et un objectif, le stop est compté en premier ;
- aucun objectif n'est compté pendant la bougie d'entrée ;
- la position est répartie à parts égales entre les objectifs, le stop ne bouge pas ;
- une seule position à la fois par crypto.
Les prix sont ceux du spot, même en mode futures ; le funding n'est pas compté.
"""
import argparse
import json
import os
import random
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

from .donnees import DUREES, Binance, normaliser_symbole
from .indicateurs import Bougie
from .moteur import HORIZONS, MIN_BOUGIES, analyser

RACINE = Path(__file__).resolve().parent.parent
FENETRE = 299  # l'application demande 300 bougies et écarte celle en cours
ANNEES = {"court": 3, "moyen": 6, "long": 20}  # 20 = tout l'historique disponible
JOUR = 86_400_000


def telecharger(symbole, intervalle, debut):
    """Bougies terminées depuis `debut` (ms), gardées dans donnees/ pour la journée."""
    dossier = RACINE / "donnees"
    dossier.mkdir(exist_ok=True)
    fichier = dossier / f"{symbole}-{intervalle}-{debut // JOUR}.json"
    if fichier.exists():
        return [Bougie(*x) for x in json.loads(fichier.read_text())]
    source, lignes, curseur, maintenant = Binance(), [], debut, time.time() * 1000
    while True:
        lot = source._get("spot", "klines", symbol=symbole, interval=intervalle,
                          startTime=curseur, limit=1000)
        lignes += [[int(x[0]), *map(float, x[1:6])] for x in lot if x[6] < maintenant]
        if len(lot) < 1000:
            break
        curseur = lot[-1][0] + 1
    fichier.write_text(json.dumps(lignes))
    return [Bougie(*x) for x in lignes]


class Position:
    def __init__(self, plan, bougie, sens, frais, glissement, capital):
        self.sens, self.frais, self.glissement = sens, frais, glissement
        self.stop = plan["stop"]
        self.objectifs = [o["prix"] for o in plan["objectifs"]]
        self.part = 1 / len(self.objectifs)
        reference = plan["entree_reference"]
        # Un ordre limite est exécuté au prix demandé, ou mieux si l'ouverture est meilleure.
        self.entree = min(reference, bougie.ouverture) if sens == 1 else max(
            reference, bougie.ouverture)
        self.perte_prevue = abs(reference - self.stop) + frais * (reference + self.stop)
        self.risque_capital = plan["perte_au_stop"] / capital
        self.debut, self.gain, self.reste = bougie.temps, 0.0, 1.0

    def _sortir(self, prix, part):
        self.gain += part * (self.sens * (prix - self.entree)
                             - self.frais * (self.entree + prix))
        self.reste -= part

    def suivre(self, b, entree=False):
        """Applique une bougie. Renvoie True si la position est fermée."""
        s = self.sens
        if s * ((b.bas if s == 1 else b.haut) - self.stop) <= 0:
            pire = self.stop if entree else s * min(s * self.stop, s * b.ouverture)
            self._sortir(pire * (1 - s * self.glissement), self.reste)
            self.objectifs = []
            return True
        while not entree and self.objectifs and s * (
                (b.haut if s == 1 else b.bas) - self.objectifs[0]) >= 0:
            cible = self.objectifs.pop(0)
            self._sortir(cible, self.part if self.objectifs else self.reste)
        return not self.objectifs

    def bilan(self, fin):
        return {"debut": self.debut, "fin": fin, "sens": self.sens,
                "r": self.gain / self.perte_prevue, "risque_capital": self.risque_capital}


def rejouer(grande, petite, duree_grande, duree_petite, mode, config):
    trades, position, plan, sens, j = [], None, None, 0, 0
    frais = config["frais_pct"][mode] / 100
    glissement = config["glissement_stop_pct"] / 100
    for i, b in enumerate(petite):
        if position:
            ferme = position.suivre(b)
        elif plan and sens * ((b.bas if sens == 1 else b.haut) - plan["entree_reference"]) <= 0 \
                and sens * (b.ouverture - plan["stop"]) > 0:
            position = Position(plan, b, sens, frais, glissement, config["capital"])
            ferme = position.suivre(b, entree=True)
        else:
            ferme = False
        cloture = b.temps + duree_petite
        if ferme:
            trades.append(position.bilan(cloture))
            position = None
        plan = None
        while j < len(grande) and grande[j].temps + duree_grande <= cloture:
            j += 1
        if position or i + 1 < FENETRE or j < MIN_BOUGIES:
            continue
        r = analyser(grande[max(0, j - FENETRE):j], petite[i + 1 - FENETRE:i + 1],
                     b.cloture, mode, config)
        plan, sens = r["plan"], 1 if "long" in r["decision"] else -1
    if position:  # encore ouverte à la fin : valorisée au dernier prix
        position._sortir(petite[-1].cloture, position.reste)
        trades.append(position.bilan(petite[-1].temps + duree_petite))
    return trades


def intervalle_confiance(trades, tirages=2000):
    """Intervalle à 95 % du R moyen, en tirant des trimestres entiers.

    Les cryptos bougent ensemble : traiter chaque trade comme indépendant
    donnerait une précision trompeuse.
    """
    trimestres = {}
    for t in trades:
        d = time.gmtime(t["debut"] / 1000)
        somme = trimestres.setdefault((d.tm_year, (d.tm_mon - 1) // 3), [0.0, 0])
        somme[0] += t["r"]
        somme[1] += 1
    blocs, alea, m = list(trimestres.values()), random.Random(1), []
    for _ in range(tirages):
        tirage = alea.choices(blocs, k=len(blocs))
        m.append(sum(x for x, _ in tirage) / sum(n for _, n in tirage))
    m.sort()
    return m[int(tirages * 0.025)], m[int(tirages * 0.975)]


def statistiques(trades):
    if not trades:
        return {"trades": 0}
    rs = [t["r"] for t in trades]
    gains, pertes = sum(r for r in rs if r > 0), -sum(r for r in rs if r < 0)
    return {
        "trades": len(rs), "gagnants_pct": 100 * sum(r > 0 for r in rs) / len(rs),
        "r_moyen": sum(rs) / len(rs), "ic95": intervalle_confiance(trades),
        "facteur_profit": gains / pertes if pertes else None,
        "duree_moyenne_jours": sum(t["fin"] - t["debut"] for t in trades) / len(rs) / JOUR,
    }


def capital(trades):
    """Rendement cumulé et pire baisse, en %, en réinvestissant les gains."""
    valeur = sommet = 1.0
    baisse = 0.0
    for t in trades:
        valeur *= 1 + t["r"] * t["risque_capital"]
        sommet = max(sommet, valeur)
        baisse = max(baisse, 1 - valeur / sommet)
    return 100 * (valeur - 1), 100 * baisse


def etude(tache):
    symbole, horizon, mode, debut, config = tache
    g, p = HORIZONS[horizon]
    marge = FENETRE * DUREES[p]
    grande = telecharger(symbole, g, max(0, debut - FENETRE * DUREES[g]))
    petite = telecharger(symbole, p, max(0, debut - marge))
    trades = rejouer(grande, petite, DUREES[g], DUREES[p], mode, config)
    # Premier instant où une analyse était possible.
    depart = max(petite[min(FENETRE, len(petite)) - 1].temps,
                 grande[min(MIN_BOUGIES, len(grande)) - 1].temps + DUREES[g])
    utiles = [b for b in petite if b.temps >= depart]
    rendement, baisse = capital(trades)
    return {"symbole": symbole, "horizon": horizon, "mode": mode, "trades": trades,
            "depart": depart, "fin": petite[-1].temps, "rendement_pct": rendement,
            "baisse_max_pct": baisse,
            "conserver_pct": 100 * (utiles[-1].cloture / utiles[0].cloture - 1)}


def main():
    a = argparse.ArgumentParser(description="Test de la méthode sur l'historique")
    a.add_argument("--cryptos", default="BTC,ETH,SOL")
    a.add_argument("--horizons", default=",".join(HORIZONS))
    a.add_argument("--sortie", default=str(RACINE / "resultats_backtest.json"))
    args = a.parse_args()
    config = json.loads((RACINE / "config.json").read_text(encoding="utf-8"))
    symboles = [normaliser_symbole(c) for c in args.cryptos.split(",")]
    horizons = args.horizons.split(",")
    aujourdhui = int(time.time() * 1000) // JOUR * JOUR
    debuts = {h: max(0, aujourdhui - ANNEES[h] * 365 * JOUR) for h in horizons}

    besoins = {(s, i, max(0, debuts[h] - FENETRE * DUREES[i]))
               for s in symboles for h in horizons for i in HORIZONS[h]}
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda b: telecharger(*b), besoins))
    taches = [(s, h, m, debuts[h], config)
              for h in horizons for s in symboles for m in ("spot", "futures")]
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        etudes = list(pool.map(etude, taches))

    def date(ms):
        return time.strftime("%Y-%m-%d", time.gmtime(ms / 1000))

    print(f"{'horizon':8}{'mode':9}{'crypto':9}{'depuis':12}{'trades':>7}{'gagn.%':>8}"
          f"{'R moyen':>9}{'rendement':>11}{'baisse max':>12}{'conserver':>11}")
    for e in etudes:
        s = statistiques(e["trades"])
        e["statistiques"] = s
        print(f"{e['horizon']:8}{e['mode']:9}{e['symbole'][:-4]:9}{date(e['depart']):12}"
              f"{s['trades']:7}{s.get('gagnants_pct', 0):8.1f}{s.get('r_moyen', 0):9.3f}"
              f"{e['rendement_pct']:10.1f}%{e['baisse_max_pct']:11.1f}%{e['conserver_pct']:10.0f}%")
    print("\nToutes cryptos réunies (R = gain moyen par trade, en multiple du risque)")
    ensembles = []
    for h in horizons:
        for m in ("spot", "futures"):
            groupe = [e for e in etudes if (e["horizon"], e["mode"]) == (h, m)]
            tous = sorted((t for e in groupe for t in e["trades"]), key=lambda t: t["debut"])
            lots = {"tout": tous, "1re moitié": tous[:len(tous) // 2],
                    "2e moitié": tous[len(tous) // 2:]}
            if m == "futures":
                lots["achats"] = [t for t in tous if t["sens"] == 1]
                lots["ventes"] = [t for t in tous if t["sens"] == -1]
            for nom, lot in lots.items():
                s = statistiques(lot)
                ensembles.append({"horizon": h, "mode": m, "lot": nom, **s})
                if s["trades"]:
                    pf = s["facteur_profit"]
                    print(f"{h:8}{m:9}{nom:12}{s['trades']:5} trades  {s['gagnants_pct']:5.1f}% "
                          f"gagnants  R {s['r_moyen']:+.3f} [{s['ic95'][0]:+.3f} ; "
                          f"{s['ic95'][1]:+.3f}]  profit {pf if pf is None else round(pf, 2)}  "
                          f"durée {s['duree_moyenne_jours']:.1f} j")
    Path(args.sortie).write_text(json.dumps(
        {"date": date(aujourdhui), "etudes": etudes, "ensembles": ensembles},
        ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
