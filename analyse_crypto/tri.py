"""Tri des stratégies pour l'automatique : garder celles qui réussissent les tests, écarter les autres.

La règle est la même pour toutes et ne regarde que des résultats mesurés, frais compris :
- sur l'historique, un gain moyen d'au moins `GAIN_MINIMUM` fois le risque, positif dans chacune
  des deux moitiés de la période (une seule bonne période ne suffit pas) ;
- sur le compte démo, dès `ESSAIS_MINIMUM` trades terminés, un résultat moyen positif.
Réussir ce tri n'est pas une preuve : aucune combinaison ne passe le seuil statistique strict.
"""
from .moteur import HORIZONS
from .strategies import STRATEGIES

GAIN_MINIMUM = 0.05
ESSAIS_MINIMUM = 100


def trier(preuves, mode, trades=()):
    """[{strategie, horizon, ok, raison, ...}] pour ce mode. `trades` : trades démo terminés."""
    resultat = []
    for s in STRATEGIES:
        for h in HORIZONS:
            e = preuves.get((s, h, mode))
            rs = [t["r"] for t in trades if (t["strategie"], t["horizon"], t["mode"]) == (s, h, mode)]
            demo = sum(rs) / len(rs) if len(rs) >= ESSAIS_MINIMUM else None
            if not e:
                raison = "pas testée"
            elif e["r_moyen"] < 0:
                raison = "perd sur l'historique"
            elif e["r_moyen"] < GAIN_MINIMUM:
                raison = "gain trop faible sur l'historique"
            elif min(e["moities"]) <= 0:
                raison = "résultat irrégulier sur l'historique"
            elif demo is not None and demo <= 0:
                raison = "perd sur votre compte démo"
            else:
                raison = None
            resultat.append({"strategie": s, "horizon": h, "ok": raison is None, "raison": raison,
                             "r_moyen": e and e["r_moyen"], "demo": demo})
    return resultat


def retenues(preuves, mode, trades=()):
    return {(x["strategie"], x["horizon"]) for x in trier(preuves, mode, trades) if x["ok"]}
