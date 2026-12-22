"""Chargement des données et analyse d'une crypto, partagés par le scanner et le compte démo."""
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .moteur import HORIZONS, analyser

RACINE = Path(__file__).resolve().parent.parent


def lire_config():
    return json.loads((RACINE / "config.json").read_text(encoding="utf-8"))


def dossier_donnees():
    """Dossier des données de l'utilisateur, conservé lors des mises à jour."""
    base = os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share"
    dossier = Path(base) / "AnalyseCrypto"
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def analyser_crypto(source, symbole, mode, config, horizons=tuple(HORIZONS), avec_scenarios=False):
    """Renvoie (prix actuel, {horizon: analyse, ou texte si l'historique est trop court})."""
    unites = sorted({u for h in horizons for u in HORIZONS[h]})
    with ThreadPoolExecutor(6) as pool:
        prix = pool.submit(source.prix, symbole, mode)
        contexte = pool.submit(source.contexte_futures, symbole) if mode == "futures" else None
        series = dict(zip(unites, pool.map(lambda u: source.bougies(symbole, u, mode), unites)))
        prix, contexte = prix.result(), contexte.result() if contexte else None
    analyses = {}
    for h in horizons:
        grande, petite = HORIZONS[h]
        try:
            analyses[h] = analyser(series[grande], series[petite], prix, mode, config, contexte,
                                   avec_scenarios)
        except ValueError as e:
            analyses[h] = str(e)
    return prix, analyses
