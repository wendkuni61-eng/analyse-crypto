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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .donnees import DUREES, Binance, normaliser_symbole
from .indicateurs import Bougie
from .moteur import HORIZONS, MIN_BOUGIES, analyser, preparer
from .strategies import STRATEGIES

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


# Sécurisation : dès que le prix a gagné `SEUIL_GAIN` (ou le risque pris, s'il est plus petit), le
# stop passe du côté du gain et garde au moins `PART_GARDEE` du meilleur gain atteint.
# L'automatique attend un peu plus (`SEUIL_AUTO`) : à +2 %, elle ne gagnait presque plus rien dans les tests.
SEUIL_GAIN, SEUIL_AUTO, PART_GARDEE = 0.02, 0.03, 0.3
# « Laisser grandir » : seul le risque pris compte ; `SEUIL_SANS_RISQUE` s'il est inconnu (pas de stop loss).
SEUIL_RISQUE, SEUIL_SANS_RISQUE = 10, 0.05


def stop_securise(sens, entree, pic, risque, frais, glissement, seuil=SEUIL_GAIN):
    """Nouveau stop, ou None si le meilleur gain `pic` ne suffit pas. `risque` None : inconnu."""
    if pic < min(seuil * entree, risque or seuil * entree):
        return None
    zero = entree * (1 + sens * frais) / ((1 - sens * frais) * (1 - sens * glissement))
    stop = sens * max(sens * zero, sens * entree + PART_GARDEE * pic)
    return stop if sens * (stop - entree) < pic else None


class Position:
    # `prudent` : avec de longues bougies, on suppose que le prix a touché le niveau protégé après
    # l'avoir dépassé de justesse. Le compte démo suit la minute et n'en a pas besoin.
    seuil, prudent, pic, protege, repris = SEUIL_AUTO, False, 0.0, False, False  # meilleur gain ; stop remonté ; vendu en redescendant

    def __init__(self, plan, bougie, sens, frais, glissement, capital, proteger=False):
        self.proteger = proteger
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
        # Bougie d'entrée ignorée : son meilleur prix peut dater d'avant l'entrée.
        if self.proteger and not entree and self.objectifs:
            avant, self.pic = self.pic, max(self.pic, s * ((b.haut if s == 1 else b.bas) - self.entree))
            if self.prudent and self._reprise(avant, s * ((b.bas if s == 1 else b.haut))):
                return True
            stop = stop_securise(s, self.entree, self.pic, self.perte_prevue, self.frais, self.glissement, self.seuil)
            # Un stop ne se place que si le prix est passé de l'autre côté : jamais de vente à un prix perdu.
            if stop is not None and s * (stop - self.stop) > 0 \
                    and s * ((b.haut if s == 1 else b.bas) - stop) > 0:
                self.stop, self.protege = stop, True
                if s * (b.cloture - stop) <= 0:  # la clôture vient après le plus haut : stop retraversé
                    self._sortir(stop * (1 - s * self.glissement), self.reste)
                    self.objectifs, self.repris = [], True
        return not self.objectifs

    def _reprise(self, avant, extreme):
        """Pire déroulement d'une bougie qui relève le stop : vendu au premier niveau protégé."""
        s, seuil = self.sens, min(self.seuil * self.entree, self.perte_prevue)
        niveau = lambda pic: stop_securise(s, self.entree, pic, self.perte_prevue, self.frais, self.glissement, self.seuil)
        haut, bas = niveau(self.pic), niveau(max(avant, seuil))
        if haut is None or bas is None or extreme > s * haut or self.pic <= avant:
            return False
        self.stop, self.protege, self.repris = s * max(s * self.stop, s * bas), True, True
        self._sortir(self.stop * (1 - s * self.glissement), self.reste)
        self.objectifs = []
        return True

    def bilan(self, fin):
        return {"debut": self.debut, "fin": fin, "sens": self.sens,
                "r": self.gain / self.perte_prevue, "risque_capital": self.risque_capital}


def rejouer_tout(grande, petite, duree_grande, duree_petite, variantes, config):
    """Rejoue plusieurs (mode, stratégie) en un seul passage, chacune avec son propre compte."""
    glissement = config["glissement_stop_pct"] / 100
    suivis = {v: {"trades": [], "position": None, "plan": None, "sens": 0} for v in variantes}
    j = 0
    for i, b in enumerate(petite):
        cloture = b.temps + duree_petite
        for (mode, _), e in suivis.items():
            plan, sens = e["plan"], e["sens"]
            ferme, e["plan"] = False, None
            if e["position"]:
                ferme = e["position"].suivre(b)
            elif plan and sens * ((b.bas if sens == 1 else b.haut) - plan["entree_reference"]) <= 0 \
                    and sens * (b.ouverture - plan["stop"]) > 0:
                e["position"] = Position(plan, b, sens, config["frais_pct"][mode] / 100, glissement,
                                         config["capital"], config.get("proteger", False))
                e["position"].prudent = True
                ferme = e["position"].suivre(b, entree=True)
            if ferme:
                e["trades"].append(e["position"].bilan(cloture))
                e["position"] = None
        while j < len(grande) and grande[j].temps + duree_grande <= cloture:
            j += 1
        if i + 1 < FENETRE or j < MIN_BOUGIES:
            continue
        base = None
        for (mode, strategie), e in suivis.items():
            if e["position"]:
                continue
            base = base or preparer(grande[max(0, j - FENETRE):j], petite[i + 1 - FENETRE:i + 1])
            r = analyser(None, None, b.cloture, mode, config, strategie=strategie, base=base)
            e["plan"], e["sens"] = r["plan"], 1 if "long" in r["decision"] else -1
    for e in suivis.values():
        if e["position"]:  # encore ouverte à la fin : valorisée au dernier prix
            e["position"]._sortir(petite[-1].cloture, e["position"].reste)
            e["trades"].append(e["position"].bilan(petite[-1].temps + duree_petite))
    return {v: e["trades"] for v, e in suivis.items()}


def rejouer(grande, petite, duree_grande, duree_petite, mode, config, strategie="repli"):
    v = (mode, strategie)
    return rejouer_tout(grande, petite, duree_grande, duree_petite, [v], config)[v]


def intervalle_confiance(trades, tirages=2000, erreur=0.05):
    """Intervalle (à 95 % par défaut) du R moyen, en tirant des trimestres entiers.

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
    return m[int(tirages * erreur / 2)], m[min(tirages - 1, int(tirages * (1 - erreur / 2)))]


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
    symbole, horizon, debut, strategies, config = tache
    g, p = HORIZONS[horizon]
    grande = telecharger(symbole, g, max(0, debut - FENETRE * DUREES[g]))
    petite = telecharger(symbole, p, max(0, debut - FENETRE * DUREES[p]))
    variantes = [(m, s) for s in strategies for m in ("spot", "futures")]
    trades = rejouer_tout(grande, petite, DUREES[g], DUREES[p], variantes, config)
    return [{"symbole": symbole, "horizon": horizon, "mode": m, "strategie": s, "trades": t,
             "depart": petite[min(FENETRE, len(petite)) - 1].temps}
            for (m, s), t in trades.items()]


def main():
    a = argparse.ArgumentParser(description="Test des stratégies sur l'historique")
    a.add_argument("--cryptos", default="BTC,ETH,SOL")
    a.add_argument("--horizons", default=",".join(HORIZONS))
    a.add_argument("--strategies", default=",".join(STRATEGIES))
    a.add_argument("--sortie", default=str(RACINE / "resultats_strategies.json"))
    a.add_argument("--proteger", action="store_true", help="teste avec la sécurisation des gains")
    args = a.parse_args()
    config = json.loads((RACINE / "config.json").read_text(encoding="utf-8"))
    config["proteger"] = args.proteger
    symboles = [normaliser_symbole(c) for c in args.cryptos.split(",")]
    horizons, strategies = args.horizons.split(","), args.strategies.split(",")
    aujourdhui = int(time.time() * 1000) // JOUR * JOUR
    debuts = {h: max(0, aujourdhui - ANNEES[h] * 365 * JOUR) for h in horizons}

    besoins = {(s, i, max(0, debuts[h] - FENETRE * DUREES[i]))
               for s in symboles for h in horizons for i in HORIZONS[h]}
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda b: telecharger(*b), besoins))
    taches = [(s, h, debuts[h], strategies, config) for h in horizons for s in symboles]
    from concurrent.futures import ProcessPoolExecutor  # absent de la version téléphone
    with ProcessPoolExecutor(os.cpu_count()) as pool:
        etudes = [e for lot in pool.map(etude, taches) for e in lot]

    # Plus on compare de stratégies, plus l'une d'elles paraîtra bonne par hasard :
    # `ic_strict` tient compte du nombre de comparaisons (correction de Bonferroni).
    essais = len(strategies) * len(horizons) * 2
    ensembles = []
    print("R = gain moyen par trade, en multiple du risque. Moitiés : début et fin de la période.")
    for h in horizons:
        for st in strategies:
            for m in ("spot", "futures"):
                tous = sorted((t for e in etudes for t in e["trades"]
                               if (e["horizon"], e["mode"], e["strategie"]) == (h, m, st)),
                              key=lambda t: t["debut"])
                ligne = {"horizon": h, "mode": m, "strategie": st, **statistiques(tous)}
                if tous:
                    ligne["ic_strict"] = intervalle_confiance(tous, 20_000, 0.05 / essais)
                    k = len(tous) // 2
                    ligne["moities"] = [sum(t["r"] for t in x) / len(x) if x else None
                                        for x in (tous[:k], tous[k:])]
                    print(f"{h:6} {st:11} {m:8}{len(tous):6} trades {ligne['gagnants_pct']:5.1f}% gagnants"
                          f"  R {ligne['r_moyen']:+.3f} [{ligne['ic95'][0]:+.3f} ; {ligne['ic95'][1]:+.3f}]"
                          f"  strict [{ligne['ic_strict'][0]:+.3f} ; {ligne['ic_strict'][1]:+.3f}]"
                          f"  moitiés {ligne['moities'][0]:+.3f} / {ligne['moities'][1]:+.3f}")
                ensembles.append(ligne)
    date = time.strftime("%Y-%m-%d", time.gmtime(aujourdhui / 1000))
    Path(args.sortie).write_text(json.dumps(
        {"date": date, "cryptos": symboles, "annees": {h: ANNEES[h] for h in horizons},
         "ensembles": ensembles}, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
