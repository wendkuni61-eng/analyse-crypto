"""Ligne de commande : python3 -m analyse_crypto SOL --mode futures --horizon moyen"""
import argparse
import json
import sys
from pathlib import Path

from .donnees import Binance, ErreurDonnees, Simulation, normaliser_symbole
from .moteur import HORIZONS, analyser
from .strategies import STRATEGIES

CONFIG = Path(__file__).resolve().parent.parent / "config.json"


def nombre(x):
    decimales = 2 if abs(x) >= 10 else 4 if abs(x) >= 0.1 else 8
    return f"{x:,.{decimales}f}".replace(",", " ").replace(".", ",")


def afficher(r, symbole, horizon, source):
    print(f"\n=== {symbole} | {r['mode']} | {horizon} terme | source : {source} ===")
    if source == "SIMULATION":
        print("!!! PRIX INVENTÉS : ne pas utiliser pour trader !!!")
    print(f"Prix        : {nombre(r['prix'])} $")
    print(f"Tendance    : {r['tendance']} ({', '.join(r['raisons'])})")
    print(f"RSI / ATR   : {nombre(r['rsi'])} / {nombre(r['atr'])} $")
    print("Supports    : " + (" | ".join(map(nombre, r["supports"])) or "aucun"))
    print("Résistances : " + (" | ".join(map(nombre, r["resistances"])) or "aucune"))
    if r["contexte"]:
        print(f"Funding     : {r['contexte']['funding_pct']:.4f} %")
        if r["contexte"]["open_interest"] is not None:
            print(f"Open int.   : {nombre(r['contexte']['open_interest'])} $")
    print(f"\nStratégie   : {STRATEGIES[r['strategie']]['titre']}")
    for c in r["criteres"]:
        print(f"  {'oui' if c['ok'] else 'non' if c['ok'] is False else '-':3} {c['texte']}")
    print(f"DÉCISION    : {r['decision'].upper()}")
    if r["motif"]:
        print(f"Motif       : {r['motif']}")
    p = r["plan"]
    if p:
        print(f"Entrée      : {nombre(p['zone_entree'][0])} à {nombre(p['zone_entree'][1])} $")
        print(f"Stop-loss   : {nombre(p['stop'])} $")
        for i, o in enumerate(p["objectifs"], 1):
            print(f"Objectif {i}  : {nombre(o['prix'])} $ "
                  f"({o['ratio']:.1f} x le risque, {o['origine']})")
        print(f"Position    : {nombre(p['taille'])} $ (perte au stop : "
              f"{nombre(p['perte_au_stop'])} $, frais inclus)")
        if r["mode"] == "futures":
            print(f"Levier max  : x{p['levier_max']} (marge {nombre(p['marge'])} $, "
                  f"liquidation estimée {nombre(p['liquidation_estimee'])} $)")
    for a in r["avertissements"]:
        print(f"Attention   : {a}")
    print("\nAnalyse technique indicative, sans garantie de résultat.")


def main():
    a = argparse.ArgumentParser(prog="analyse_crypto", description="Analyse d'une crypto")
    a.add_argument("symbole", help="ex. BTC, SOL, ETHUSDT")
    a.add_argument("--mode", choices=("spot", "futures"), default="spot")
    a.add_argument("--horizon", choices=(*HORIZONS, "tous"), default="tous")
    a.add_argument("--strategie", choices=tuple(STRATEGIES), default="repli")
    a.add_argument("--source", choices=("binance", "simulation"), default="binance")
    a.add_argument("--json", action="store_true", help="sortie JSON")
    args = a.parse_args()
    source = Binance() if args.source == "binance" else Simulation()
    try:
        config = json.loads(CONFIG.read_text(encoding="utf-8"))
        symbole = normaliser_symbole(args.symbole)
        prix = source.prix(symbole, args.mode)
        contexte = source.contexte_futures(symbole) if args.mode == "futures" else None
    except (ErreurDonnees, ValueError) as e:
        sys.exit(f"Erreur : {e}")
    resultats, erreurs = {}, {}
    for h in HORIZONS if args.horizon == "tous" else (args.horizon,):
        try:
            grande, petite = (source.bougies(symbole, i, args.mode) for i in HORIZONS[h])
            resultats[h] = analyser(grande, petite, prix, args.mode, config, contexte,
                                    strategie=args.strategie)
        except (ErreurDonnees, ValueError) as e:
            erreurs[h] = str(e)
    if args.json:
        print(json.dumps({"symbole": symbole, "source": source.nom, "analyses": resultats,
                          "erreurs": erreurs}, ensure_ascii=False, indent=2))
    else:
        for h, r in resultats.items():
            afficher(r, symbole, h, source.nom)
        for h, e in erreurs.items():
            print(f"\n{h} terme : analyse impossible. {e}")
    if not resultats:
        sys.exit(1)


if __name__ == "__main__":
    main()
