"""Chargement des données et analyse d'une crypto, partagés par le scanner et le compte démo."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .moteur import HORIZONS, analyser, preparer

RACINE = Path(__file__).resolve().parent.parent
PREUVES = RACINE / "resultats_strategies.json"
PREUVES_PROTEGES = RACINE / "resultats_proteges.json"  # avec la sécurisation des gains, tôt
PREUVES_GRANDIR = RACINE / "resultats_grandir.json"  # et quand elle attend que le gain égale le risque


def lire_config():
    return json.loads((RACINE / "config.json").read_text(encoding="utf-8"))


def charger_preuves(protege=False, attendre=False):
    """Résultats mesurés sur l'historique, par (stratégie, horizon, mode)."""
    try:
        d = json.loads((PREUVES_GRANDIR if attendre else PREUVES_PROTEGES if protege else PREUVES).read_text(encoding="utf-8"))
        return {(e["strategie"], e["horizon"], e["mode"]): {
            **{k: e[k] for k in ("trades", "gagnants_pct", "r_moyen", "ic95", "ic_strict", "moities")},
            "cryptos": len(d["cryptos"])} for e in d["ensembles"] if e["trades"]}
    except (OSError, ValueError, KeyError):
        return {}


def dossier_donnees():
    """Dossier des données de l'utilisateur, conservé lors des mises à jour."""
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share"
    dossier = Path(base) / "AnalyseCrypto"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def analyser_strategies(source, symbole, mode, config, horizons=tuple(HORIZONS),
                        strategies=("repli",), avec_scenarios=False):
    """Renvoie (prix actuel, {(stratégie, horizon): analyse, ou texte si l'historique est court})."""
    unites = sorted({u for h in horizons for u in HORIZONS[h]})
    with ThreadPoolExecutor(6) as pool:
        prix = pool.submit(source.prix, symbole, mode)
        contexte = pool.submit(source.contexte_futures, symbole) if mode == "futures" else None
        series = dict(zip(unites, pool.map(lambda u: source.bougies(symbole, u, mode), unites)))
        prix, contexte = prix.result(), contexte.result() if contexte else None
    analyses = {}
    for h in horizons:
        grande, petite = (series[u] for u in HORIZONS[h])
        try:
            base = preparer(grande, petite)
        except ValueError as e:
            analyses.update({(s, h): str(e) for s in strategies})
            continue
        for s in strategies:
            analyses[s, h] = analyser(grande, petite, prix, mode, config, contexte,
                                      avec_scenarios, s, base)
    return prix, analyses
