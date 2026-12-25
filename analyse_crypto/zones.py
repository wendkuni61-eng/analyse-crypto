"""Analyse complète d'une crypto : toutes les stratégies et tous les horizons, réunis en zones.

Une zone à surveiller n'est pas un signal : c'est l'endroit où une stratégie pourrait en donner un.
Seules les zones « valides » respectent toutes les règles d'une stratégie au moment de l'analyse.
"""
from .strategies import STRATEGIES, nombre

MAXIMUM = 4
DISTANCE_MAX = 20  # en %, au-delà le prix est trop loin pour que la zone soit utile
MOTS = {1: "achat", -1: "vente"}


def _distance(prix, bas, haut):
    return 100 * ((haut if prix > haut else bas if prix < bas else prix) / prix - 1)


def zones(prix, analyses, ratio_minimum):
    """Zones triées de la plus à la moins solide. Les zones qui se chevauchent sont réunies."""
    candidates = []
    for (strategie, horizon), a in analyses.items():
        if isinstance(a, str):  # crypto trop récente pour cet horizon
            continue
        plans = ([{"sens": 1 if "long" in a["decision"] else -1, "plan": a["plan"], "reserves": [], "a_attendre": False}]
                 if a["plan"] else a["scenarios"])
        for x in plans:
            p, sens = x["plan"], x["sens"]
            bas, haut = p["zone_entree"]
            ratio, distance = p["objectifs"][0]["ratio"], _distance(prix, bas, haut)
            # Le stop déjà dépassé : la zone ne vaut plus rien.
            if abs(distance) > DISTANCE_MAX or sens * (prix - p["stop"]) <= 0:
                continue
            reserves = list(x["reserves"])
            faible = ratio < ratio_minimum
            if faible and not any("gain visé" in r for r in reserves):
                reserves.append("le gain visé est trop faible pour le risque")
            candidates.append({
                "sens": sens, "valide": a["plan"] is not None, "zone": [bas, haut],
                "entree": p.get("entree_reference", haut if sens == 1 else bas),
                "a_attendre": bool(x.get("a_attendre")),
                "stop": p["stop"], "objectifs": [o["prix"] for o in p["objectifs"]], "ratio": ratio,
                "distance_pct": distance, "contre": any("contre" in r for r in reserves),
                "faible": faible, "reserves": reserves, "strategie": strategie, "horizon": horizon,
                "methodes": [[strategie, horizon]]})
    candidates.sort(key=lambda z: (not z["valide"], z["contre"], z["faible"], abs(z["distance_pct"])))
    retenues = []
    for z in candidates:
        voisine = next((r for r in retenues if r["sens"] == z["sens"] and r["zone"][0] <= z["zone"][1]
                        and z["zone"][0] <= r["zone"][1]), None)
        if voisine:
            voisine["methodes"] += z["methodes"]
        elif len(retenues) < MAXIMUM:
            retenues.append(z)
    return retenues


def _cles(z):
    return [f"{'s' if z['valide'] else 'z'}|{z['sens']}|{s}|{h}" for s, h in z["methodes"]]


def nouveautes(symbole, mode, plateforme, liste, connus):
    """(messages, clés à retenir) : signal validé, ou prix entré dans une zone, depuis `connus`."""
    messages, cles, court = [], [], symbole.removesuffix("USDT")
    for z in liste:
        if not z["valide"] and z["distance_pct"] != 0:
            continue
        siennes = _cles(z)
        cles += siennes
        if any(c in connus for c in siennes):
            continue
        ou = f"{STRATEGIES[z['strategie']]['nom']}, {z['horizon']} terme"
        niveaux = (f"Entrée {nombre(z['zone'][0])} à {nombre(z['zone'][1])}, SL {nombre(z['stop'])}, "
                   f"TP1 {nombre(z['objectifs'][0])}.")
        x = {"s": symbole, "mode": mode, "pf": plateforme, "strategie": z["strategie"],
             "horizon": z["horizon"]}
        if z["valide"]:
            messages.append({"titre": f"{court} : {MOTS[z['sens']]} possible", "x": x,
                             "texte": f"{ou}. {niveaux} Signal à vérifier, sans garantie."})
        else:
            messages.append({"titre": f"{court} : le prix est dans une zone d'{MOTS[z['sens']]}"
                             if z["sens"] == 1 else f"{court} : le prix est dans une zone de vente", "x": x,
                             "texte": f"{ou}. {niveaux} Pas encore un signal"
                             + (" : " + ", ".join(z["reserves"]) if z["reserves"] else "") + "."})
    return messages, cles
