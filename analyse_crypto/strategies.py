"""Stratégies au choix. Chacune donne son sens, son plan, ses critères et ses niveaux à surveiller.

Les réglages sont les valeurs classiques de chaque méthode, fixées avant tout test sur
l'historique : les ajuster après coup donnerait des résultats passés trompeurs.
La stratégie « repli », la première de l'application, est dans `moteur.py`.
"""
from math import floor, log10
from statistics import fmean, pstdev

STRATEGIES = {
    "repli": {
        "nom": "Repli", "titre": "Repli dans la tendance",
        "resume": "Attend que le prix revienne sur un support ou une résistance, puis suit la "
                  "grande tendance."},
    "cassure": {
        "nom": "Cassure", "titre": "Cassure",
        "resume": "Entre quand le prix sort de ses 20 dernières bougies avec un volume plus fort "
                  "que d'habitude."},
    "croisement": {
        "nom": "Croisement", "titre": "Croisement de moyennes",
        "resume": "Entre quand la moyenne rapide (EMA20) croise la moyenne lente (EMA50)."},
    "rebond": {
        "nom": "Rebond", "titre": "Rebond après un excès",
        "resume": "Entre quand le prix est allé trop loin, trop vite, et vise le retour à sa "
                  "moyenne."},
}
PERIODE = 20  # bougies du canal, des bandes et du volume moyen
RECENT = 3  # un croisement reste valable pendant ces dernières bougies
CONTRAIRE = {1: "baissière", -1: "haussière"}


def nombre(x):
    decimales = 2 if x >= 100 else 4 if x >= 1 else min(12, 4 - floor(log10(x))) if x > 0 else 2
    return f"{x:,.{decimales}f}".replace(",", " ").replace(".", ",")


def series_ema(valeurs, periode):
    """Même calcul que `indicateurs.ema`, en gardant les dernières valeurs."""
    e = sum(valeurs[:periode]) / periode
    k, r = 2 / (periode + 1), [e]
    for v in valeurs[periode:]:
        e += k * (v - e)
        r.append(e)
    return r[-RECENT - 1:]


def reperes(bougies, clotures):
    """Mesures communes aux stratégies, calculées sur l'unité d'entrée."""
    avant, bandes = bougies[-PERIODE - 1:-1], clotures[-PERIODE:]
    moyenne, ecart = fmean(bandes), pstdev(bandes)
    return {"haut": max(b.haut for b in avant), "bas": min(b.bas for b in avant),
            "volume_moyen": fmean(b.volume for b in avant),
            "moyenne": moyenne, "bande_haute": moyenne + 2 * ecart, "bande_basse": moyenne - 2 * ecart,
            "ema20": series_ema(clotures, 20), "ema50": series_ema(clotures, 50)}


def plan_direct(s, entree, stop, cibles, volatilite, mode, config):
    """Plan dont l'entrée est le prix du signal. Renvoie None s'il n'est pas traçable."""
    cibles = [c for c in cibles if c > 0 and s * (c - entree) > 0]
    if stop <= 0 or not cibles:
        return None
    frais = config["frais_pct"][mode] / 100
    perte = abs(entree - stop) + frais * (entree + stop)
    return {"zone_entree": sorted((entree - s * volatilite / 2, entree)), "entree_reference": entree,
            "stop": stop, "objectifs": [
                {"prix": c, "origine": "projection",
                 "ratio": (s * (c - entree) - frais * (entree + c)) / perte} for c in cibles]}


def _suivi(s, entree, volatilite, mode, config):
    """Stop à 2 ATR, sorties à 2 et 4 fois cette distance : on laisse courir le mouvement."""
    r = 2 * volatilite
    return plan_direct(s, entree, entree - s * r, [entree + s * 2 * r, entree + s * 4 * r],
                       volatilite, mode, config)


def cassure(m, derniere, force, v, mode, config):
    haut, bas, c = m["haut"], m["bas"], derniere.cloture
    s = 1 if c > haut else -1 if c < bas else 0
    volume = derniere.volume > m["volume_moyen"]
    cote = {1: f"Clôture au-dessus du plus haut de 20 bougies ({nombre(haut)})",
            -1: f"Clôture sous le plus bas de 20 bougies ({nombre(bas)})",
            0: f"Clôture hors du couloir de {nombre(bas)} à {nombre(haut)}"}[s]
    criteres = [(cote, s != 0), ("Volume supérieur à la moyenne", volume)]
    motif = ("Pas de cassure : le prix reste dans son couloir." if not s else
             None if volume else "Volume trop faible pour confirmer la cassure.")
    return s, motif, criteres, _suivi(s, c, v, mode, config) if s else None, {
        d: (_suivi(d, n, v, mode, config),
            f"attendre une clôture {'au-dessus' if d == 1 else 'en dessous'} de {nombre(n)}")
        for d, n in ((1, haut), (-1, bas))}


def croisement(m, derniere, force, v, mode, config):
    ecarts = [a - b for a, b in zip(m["ema20"], m["ema50"])]
    cote = 1 if ecarts[-1] > 0 else -1
    recent = any(cote * e <= 0 for e in ecarts[:-1])
    mots = {1: "au-dessus", -1: "en dessous"}
    criteres = [(f"EMA20 passée {mots[cote]} de l'EMA50 depuis {RECENT} bougies au plus", recent)]
    # Prix de clôture qui ferait se croiser les deux moyennes à la prochaine bougie.
    k1, k2, e1, e2 = 2 / 21, 2 / 51, m["ema20"][-1], m["ema50"][-1]
    x = (e2 * (1 - k2) - e1 * (1 - k1)) / (k1 - k2)
    attente = {}
    if x > 0 and abs(x - derniere.cloture) <= 10 * v:
        attente[-cote] = (_suivi(-cote, x, v, mode, config),
                          f"attendre une clôture {mots[-cote]} de {nombre(x)}, qui croiserait les moyennes")
    return (cote if recent else 0,
            None if recent else "Pas de croisement récent : l'EMA20 est "
            f"{'au-dessus' if cote == 1 else 'en dessous'} de l'EMA50 depuis plus de {RECENT} bougies.", criteres,
            _suivi(cote, derniere.cloture, v, mode, config) if recent else None, attente)


def rebond(m, derniere, force, v, mode, config):
    c, bas, haut = derniere.cloture, m["bande_basse"], m["bande_haute"]
    s = 1 if c < bas else -1 if c > haut else 0
    cote = s or (1 if force < 50 else -1)
    extreme = force < 30 if cote == 1 else force > 70
    criteres = [
        (f"Clôture {'sous la bande basse' if cote == 1 else 'au-dessus de la bande haute'} "
         f"({nombre(bas if cote == 1 else haut)})", s != 0),
        (f"RSI {'sous 30' if cote == 1 else 'au-dessus de 70'} (actuel : {force:.0f})", extreme)]

    def plan(d, entree):
        return plan_direct(d, entree, entree - d * v, [m["moyenne"], haut if d == 1 else bas], v,
                           mode, config)
    motif = ("Pas d'excès : le prix reste entre ses bandes." if not s else
             None if extreme else "Excès trop faible selon le RSI pour parier sur un rebond.")
    return s, motif, criteres, plan(s, c) if s else None, {
        1: (plan(1, bas), f"attendre une clôture sous {nombre(bas)} avec un RSI sous 30"),
        -1: (plan(-1, haut), f"attendre une clôture au-dessus de {nombre(haut)} avec un RSI au-dessus de 70")}


REGLES = {"cassure": cassure, "croisement": croisement, "rebond": rebond}
