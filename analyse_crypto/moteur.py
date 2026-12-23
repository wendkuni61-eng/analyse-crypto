"""Moteur d'analyse : tendance, niveaux et plan de trade.

`analyser` ne fait aucun accès réseau : le test sur l'historique pourra donc
utiliser exactement le même calcul que l'application.
"""
from .indicateurs import atr, ema, pivots, pivots_dates, regrouper_niveaux, rsi

# horizon -> (unité de temps de la tendance, unité de temps de l'entrée)
HORIZONS = {"court": ("4h", "1h"), "moyen": ("1d", "4h"), "long": ("1w", "1d")}
MIN_BOUGIES = 60
DISTANCE_MAX_ATR = 3  # au-delà, le niveau est trop loin pour préparer une entrée


def tendance(bougies):
    clotures = [b.cloture for b in bougies]
    e20, e50 = ema(clotures, 20), ema(clotures, 50)
    raisons, score = [], 0

    def noter(positif, texte_plus, texte_moins):
        nonlocal score
        score += 1 if positif else -1
        raisons.append(texte_plus if positif else texte_moins)

    noter(e20 > e50, "EMA20 au-dessus de l'EMA50", "EMA20 sous l'EMA50")
    noter(clotures[-1] > e50, "prix au-dessus de l'EMA50", "prix sous l'EMA50")
    sommets, creux = pivots(bougies)
    if len(sommets) > 1 and len(creux) > 1:
        ds, dc = sommets[-1] - sommets[-2], creux[-1] - creux[-2]
        if ds > 0 and dc > 0:
            score += 1
            raisons.append("sommets et creux montants")
        elif ds < 0 and dc < 0:
            score -= 1
            raisons.append("sommets et creux descendants")
        else:
            raisons.append("sommets et creux sans direction nette")
    sens = "haussière" if score >= 2 else "baissière" if score <= -2 else "neutre"
    return sens, raisons


def dimensionner(entree, stop, mode, config):
    """Taille de position pour que la perte au stop, frais inclus, égale le risque choisi."""
    frais = config["frais_pct"][mode] / 100
    perte_unitaire = abs(entree - stop) + frais * (entree + stop)
    risque = config["capital"] * config["risque_pct"] / 100
    taille = risque / perte_unitaire * entree
    if mode == "spot":
        levier, liquidation = 1, None
    else:
        # La liquidation doit rester au moins deux fois plus loin que le stop.
        maintenance = config["marge_maintenance_pct"] / 100
        distance = abs(entree - stop) / entree
        levier = max(1, min(config["levier_maximum"], int(1 / (2 * distance + maintenance))))
        sens = 1 if stop < entree else -1
        liquidation = max(0.0, entree * (1 - sens * (1 / levier - maintenance)))
    taille = min(taille, config["capital"] * levier)
    return {
        "taille": taille, "marge": taille / levier, "levier_max": levier,
        "liquidation_estimee": liquidation, "perte_au_stop": taille / entree * perte_unitaire,
    }


def construire_plan(s, prix, niveaux, solides, volatilite, mode, config, distance_max=None):
    """Entrée, stop et objectifs dans un sens donné (1 = achat, -1 = vente).

    Renvoie (plan, None), ou (None, motif) si aucun plan ne peut être tracé.
    """
    appuis = [n for n in niveaux if s * (prix - n) >= 0
              and (distance_max is None or s * (prix - n) <= distance_max)]
    if not appuis:
        return None, "Aucun niveau d'appui assez proche du prix actuel."
    appui = max(appuis, key=lambda n: s * n)

    # On calcule tout depuis le bord le moins favorable de la zone d'entrée.
    entree = appui + s * volatilite / 2
    stop = appui - s * volatilite
    if stop <= 0:
        return None, "Volatilité trop forte pour placer un stop valable."
    risque = abs(entree - stop)

    objectifs = [{"prix": n, "origine": "niveau"}
                 for n in sorted(solides, key=lambda n: s * n)
                 if s * (n - entree) > volatilite][:3]
    for multiple in (2, 3):
        cible = entree + s * multiple * risque
        if len(objectifs) < 2 and cible > 0 and (
                not objectifs or s * (cible - objectifs[-1]["prix"]) > 0):
            objectifs.append({"prix": cible, "origine": "projection"})
    if not objectifs:
        return None, "Aucun objectif réaliste."

    frais = config["frais_pct"][mode] / 100
    perte = risque + frais * (entree + stop)
    for o in objectifs:
        gain = s * (o["prix"] - entree) - frais * (entree + o["prix"])
        o["ratio"] = gain / perte
    return {"zone_entree": sorted((appui, entree)), "entree_reference": entree, "stop": stop,
            "objectifs": objectifs}, None


def gain_insuffisant(plan, config):
    ratio, minimum = plan["objectifs"][0]["ratio"], config["ratio_minimum"]
    if ratio >= minimum:
        return None
    ratio, minimum = (f"{x:.2f}".replace(".", ",") for x in (ratio, minimum))
    return f"Premier objectif trop proche : gain de {ratio} fois le risque, minimum {minimum}."


def niveaux_cles(niveaux, proches, majeurs, prix, ecart, nombre=3):
    """Supports et résistances les plus proches, avec leur solidité. Affichage seulement.

    Un niveau voisin d'un niveau déjà retenu (moins de `ecart`) renforce celui-ci.
    """
    contacts, grands = dict(proches), {n for n, _ in majeurs}
    resultat = {}
    for nom, s in (("supports", -1), ("resistances", 1)):
        retenus = []
        for n in sorted((n for n in niveaux if s * (n - prix) > 0), key=lambda n: abs(n - prix)):
            c, g = contacts.get(n, 0), n in grands
            if retenus and abs(n - retenus[-1]["prix"]) <= ecart:
                r = retenus[-1]
                # Un sommet de la grande unité est souvent aussi compté dans la petite : pas d'addition.
                r["contacts"], r["majeur"] = max(r["contacts"], c), r["majeur"] or g
            elif len(retenus) == nombre:
                break
            else:
                retenus.append({"prix": n, "contacts": max(c, 1), "majeur": g})
        for r in retenus:
            points = min(r["contacts"], 3) + (1 if r["majeur"] else 0)
            r["force"] = "fort" if points >= 3 else "moyen" if points == 2 else "faible"
            r["distance_pct"] = (r["prix"] / prix - 1) * 100
            r["tout_pres"] = abs(r["prix"] - prix) <= ecart
        resultat[nom] = retenus
    return resultat


def analyser(bougies_tendance, bougies_entree, prix, mode, config, contexte=None,
             avec_scenarios=False):
    for b in (bougies_tendance, bougies_entree):
        if len(b) < MIN_BOUGIES:
            raise ValueError(f"Historique trop court : {len(b)} bougies, minimum {MIN_BOUGIES}")

    sens, raisons = tendance(bougies_tendance)
    volatilite = atr(bougies_entree)
    force = rsi([b.cloture for b in bougies_entree])

    s1, c1 = pivots(bougies_entree)
    # Les deux derniers sommets et creux : ceux que compare `tendance`, tracés sur le graphique.
    sommets, creux = pivots_dates(bougies_tendance)
    s2, c2 = [p for _, p in sommets], [p for _, p in creux]
    proches = regrouper_niveaux(s1 + c1, volatilite / 2)
    majeurs = regrouper_niveaux(s2 + c2, volatilite / 2)
    niveaux = sorted({n for n, _ in proches + majeurs})
    # Objectifs : niveaux de la grande unité de temps, ou touchés plusieurs fois.
    solides = sorted({n for n, _ in majeurs} | {n for n, c in proches if c >= 2})

    resultat = {
        "mode": mode, "prix": prix, "tendance": sens, "raisons": raisons,
        "lignes": {"sommets": sommets[-2:], "creux": creux[-2:]},
        "rsi": force, "atr": volatilite, "contexte": contexte,
        "supports": [n for n in niveaux if n < prix][-3:][::-1],
        "resistances": [n for n in niveaux if n > prix][:3],
        "niveaux_cles": niveaux_cles(niveaux, proches, majeurs, prix, volatilite / 2),
        "decision": "pas de trade", "motif": None, "plan": None, "avertissements": [],
        "scenarios": [],
    }

    if abs(prix - bougies_entree[-1].cloture) > 1.5 * volatilite:
        resultat["avertissements"].append(
            "Mouvement brusque en cours : la tendance et le RSI n'en tiennent pas encore compte. "
            "Attendre la clôture de la bougie.")

    def scenarios():
        """Niveaux à surveiller quand les règles ne sont pas remplies. Ce ne sont pas des signaux."""
        liste = []
        for s in (1, -1) if mode == "futures" else (1,):
            plan, _ = construire_plan(s, prix, niveaux, solides, volatilite, mode, config)
            if not plan:
                continue
            reserves = []
            if sens == "neutre":
                reserves.append("la tendance n'est pas nette")
            elif (sens == "haussière") != (s == 1):
                reserves.append("c'est contre la tendance")
            if gain_insuffisant(plan, config):
                reserves.append("le gain visé est trop faible pour le risque")
            if s * (prix - plan["entree_reference"]) > (DISTANCE_MAX_ATR - 0.5) * volatilite:
                reserves.append("le prix est encore loin de l'entrée")
            liste.append({"sens": s, "plan": plan, "reserves": reserves})
        return liste

    def refuser(motif):
        resultat["motif"] = motif
        if avec_scenarios:
            resultat["scenarios"] = scenarios()
        return resultat

    if sens == "neutre":
        return refuser("La tendance n'est pas assez nette.")
    if sens == "baissière" and mode == "spot":
        return refuser("Tendance baissière : en spot, on ne peut pas profiter de la baisse.")

    s = 1 if sens == "haussière" else -1  # 1 = achat, -1 = vente
    plan, motif = construire_plan(s, prix, niveaux, solides, volatilite, mode, config,
                                  DISTANCE_MAX_ATR * volatilite)
    motif = motif or gain_insuffisant(plan, config)
    if motif:
        return refuser(motif)

    entree = plan["entree_reference"]
    resultat["decision"] = "achat (long)" if s == 1 else "vente (short)"
    resultat["plan"] = {**plan, **dimensionner(entree, plan["stop"], mode, config)}
    alertes = resultat["avertissements"]
    if s * (prix - entree) > 0:
        alertes.append("Le prix n'est pas encore dans la zone : attendre, ne pas courir après.")
    if (s == 1 and force > 70) or (s == -1 and force < 30):
        alertes.append("RSI extrême : le mouvement est peut-être déjà bien avancé.")
    if contexte and s * contexte["funding_pct"] > 0.05:
        alertes.append("Funding élevé : garder cette position coûte cher.")
    return resultat
