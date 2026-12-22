"""Indicateurs techniques, en Python pur."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Bougie:
    temps: int  # ouverture, en millisecondes UTC
    ouverture: float
    haut: float
    bas: float
    cloture: float
    volume: float


def ema(valeurs, periode):
    """Moyenne mobile exponentielle, amorcée par une moyenne simple."""
    if len(valeurs) < periode:
        raise ValueError(f"Il faut au moins {periode} valeurs")
    resultat = sum(valeurs[:periode]) / periode
    k = 2 / (periode + 1)
    for v in valeurs[periode:]:
        resultat += k * (v - resultat)
    return resultat


def rsi(clotures, periode=14):
    """RSI avec le lissage de Wilder."""
    if len(clotures) <= periode:
        raise ValueError(f"Il faut plus de {periode} valeurs")
    ecarts = [b - a for a, b in zip(clotures, clotures[1:])]
    gain = sum(max(e, 0) for e in ecarts[:periode]) / periode
    perte = sum(max(-e, 0) for e in ecarts[:periode]) / periode
    for e in ecarts[periode:]:
        gain = (gain * (periode - 1) + max(e, 0)) / periode
        perte = (perte * (periode - 1) + max(-e, 0)) / periode
    if gain == perte == 0:
        return 50.0
    return 100 * gain / (gain + perte)


def atr(bougies, periode=14):
    """Amplitude moyenne des bougies (volatilité), lissage de Wilder."""
    if len(bougies) <= periode:
        raise ValueError(f"Il faut plus de {periode} bougies")
    amplitudes = [
        max(b.haut - b.bas, abs(b.haut - a.cloture), abs(b.bas - a.cloture))
        for a, b in zip(bougies, bougies[1:])
    ]
    resultat = sum(amplitudes[:periode]) / periode
    for x in amplitudes[periode:]:
        resultat = (resultat * (periode - 1) + x) / periode
    return resultat


def pivots_dates(bougies, fenetre=3):
    """Sommets et creux locaux (temps, prix), confirmés par `fenetre` bougies de chaque côté."""
    sommets, creux = [], []
    for i in range(fenetre, len(bougies) - fenetre):
        voisines = bougies[i - fenetre:i] + bougies[i + 1:i + fenetre + 1]
        if all(bougies[i].haut > v.haut for v in voisines):
            sommets.append((bougies[i].temps, bougies[i].haut))
        if all(bougies[i].bas < v.bas for v in voisines):
            creux.append((bougies[i].temps, bougies[i].bas))
    return sommets, creux


def pivots(bougies, fenetre=3):
    """Prix des sommets et des creux locaux."""
    return tuple([p for _, p in points] for points in pivots_dates(bougies, fenetre))


def regrouper_niveaux(prix, tolerance):
    """Fusionne les prix proches. Renvoie [(niveau moyen, nombre de contacts)]."""
    groupes = []
    for p in sorted(prix):
        if groupes and p - groupes[-1][0] <= tolerance:
            groupes[-1].append(p)
        else:
            groupes.append([p])
    return [(sum(g) / len(g), len(g)) for g in groupes]
