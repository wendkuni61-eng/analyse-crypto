"""Copie du compte démo de l'ordinateur vers le téléphone, sous forme d'un texte compact.

Le texte passe par le Wi-Fi puis par la partie « # » d'un lien, jamais envoyée sur internet.
Comme n'importe qui peut fabriquer un tel lien, tout est vérifié avant d'être accepté.
"""
import base64
import binascii
import copy
import html
import json
import math
import re
import zlib

from .demo import PART_DEFAUT, PART_MAXIMUM, PART_MINIMUM, nouvelle_marque
from .strategies import STRATEGIES

MARQUE, TAILLE_MAXIMUM = "#compte=", 20_000_000
_N, _T, _B = (int, float), str, bool
_NN, _TN = (int, float, type(None)), (str, type(None))
_ACHAT = {"id": int, "symbole": _T, "plateforme": _T, "statut": _T, "montant": _N, "quantite": _NN,
          "cree": _N, "suivi": _N, "limite": _NN, "stop": _NN, "sl": _NN, "tp": _NN, "motif": _TN,
          "vente": (dict, type(None))}
_TRADE = {"id": int, "symbole": _T, "plateforme": _T, "statut": _T, "mode": _T, "horizon": _T,
          "strategie": _T, "sens": int, "marge": _N, "quantite": _N, "taille": _N, "cree": _N,
          "suivi": _N, "stop": _N, "objectifs": list, "position": (dict, type(None))}


def compresser(etat):
    """La stratégie automatique est copiée à l'arrêt : elle tournerait sinon aux deux endroits."""
    etat = copy.deepcopy(etat)
    etat["auto"]["actif"] = False
    etat["auto"].pop("ailleurs", None)
    texte = json.dumps(etat, ensure_ascii=False, separators=(",", ":"))
    return zlib.compress(texte.encode(), 9)


def emballer(etat):
    return base64.urlsafe_b64encode(compresser(etat)).decode().rstrip("=")


def _exiger(vrai):
    if not vrai:
        raise ValueError


def _champs(objet, attendus):
    _exiger(isinstance(objet, dict))
    for cle, types in attendus.items():
        _exiger(cle in objet and isinstance(objet[cle], types))
        _exiger(not isinstance(objet[cle], bool))


def _parcourir(x):
    """Ni nombre infini, ni texte qui pourrait contenir autre chose que du texte."""
    if isinstance(x, dict):
        for k, v in x.items():
            _parcourir(k)
            _parcourir(v)
    elif isinstance(x, list):
        for v in x:
            _parcourir(v)
    elif isinstance(x, str):
        _exiger(len(x) <= 300 and not re.search(r"[<>\x00-\x1f]", x))
    elif isinstance(x, (int, float)):
        _exiger(math.isfinite(x) and abs(x) < 1e18)


def _code(texte):
    return re.sub(r"\s", "", str(texte).split(MARQUE)[-1])


def invitation(texte):
    """(adresse, clé) de synchronisation jointes au code, ou None."""
    m = re.fullmatch(r"[A-Za-z0-9_-]+~(sy-[A-Za-z0-9_-]{32})~([A-Za-z0-9_-]{43})", _code(texte))
    return m and m.groups()


def deballer(texte):
    """État du compte contenu dans `texte` (lien entier ou code seul)."""
    try:
        code = _code(texte).split("~")[0]
        _exiger(re.fullmatch(r"[A-Za-z0-9_-]+", code))
        brut = base64.urlsafe_b64decode(code + "=" * (-len(code) % 4))
    except (ValueError, binascii.Error):
        brut = b""
    return lire(brut)


def lire(compresse):
    """Compte vérifié entièrement avant d'être accepté."""
    try:
        d = zlib.decompressobj()
        brut = d.decompress(compresse, TAILLE_MAXIMUM)
        _exiger(d.eof)
        etat = json.loads(brut)
        _parcourir(etat)
        _champs(etat, {"capital_initial": _N, "debut": _N, "numero": int, "trades": list,
                       "achats": list, "auto": dict})
        _champs({k: v for k, v in etat["auto"].items() if k != "actif"},
                {"mode": _T, "symboles": list, "risque": _N, "strategies": list, "plateforme": _T,
                 "scans": dict})
        for liste, attendus, statuts in (
                (etat["achats"], _ACHAT, ("attente", "detenu", "vendu", "annule")),
                (etat["trades"], _TRADE, None)):
            for x in liste:
                _champs(x, attendus)
                _exiger(statuts is None or x["statut"] in statuts)
                _exiger(x["plateforme"] in ("binance", "okx", "bybit"))
                _exiger(re.fullmatch(r"\w{2,30}", x["symbole"]) and x["id"] <= etat["numero"])
                _exiger(x.get("strategie", "repli") in STRATEGIES)
        part = etat["auto"].setdefault("part", PART_DEFAUT)  # absente avant la 1.31
        _exiger(isinstance(part, (int, float)) and PART_MINIMUM <= part <= PART_MAXIMUM)
        _exiger(isinstance(etat["auto"].setdefault("tri", True), bool))
        _exiger(isinstance(etat.setdefault("proteger", True), bool))  # absente avant la 1.32
        _exiger(isinstance(etat.setdefault("attendre", False), bool))  # absente avant la 1.35
        versions = etat.setdefault("versions", [nouvelle_marque()])  # absentes avant la 1.33
        _exiger(isinstance(versions, list) and versions and all(isinstance(v, str) for v in versions))
        _exiger(isinstance(etat.setdefault("modifie", 0), (int, float)))
        etat["auto"]["actif"] = etat["auto"]["ailleurs"] = False
        return etat
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, zlib.error,
            binascii.Error):
        raise ValueError("Cette copie est incomplète ou abîmée. Recommencez depuis "
                         "l'ordinateur.") from None


def compter(etat):
    achats = [a["statut"] for a in etat["achats"]]
    trades = [t["statut"] for t in etat["trades"]]
    return {"achats": achats.count("detenu"), "ordres": achats.count("attente"),
            "trades": trades.count("attente") + trades.count("ouvert"),
            "finis": len(achats) + len(trades) - achats.count("detenu") - achats.count("attente")
            - trades.count("attente") - trades.count("ouvert")}


def phrase(n):
    mots = [f"{n[k]} {un if n[k] == 1 else des}" for k, un, des in (
        ("achats", "crypto achetée", "cryptos achetées"), ("ordres", "ordre en attente", "ordres en attente"),
        ("trades", "trade en cours", "trades en cours"), ("finis", "opération terminée", "opérations terminées"))
        if n[k]]
    return ", ".join(mots) or "aucune position"


def page(etat, adresse, suite=""):
    """Page ouverte sur le téléphone par le carré de l'ordinateur."""
    code = emballer(etat) + suite
    return PAGE.replace("@RESUME@", html.escape(phrase(compter(etat)))).replace(
        "@LIEN@", html.escape(adresse + MARQUE + code)).replace("@CODE@", code)


PAGE = """<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Relier le téléphone</title><style>
body{margin:0;padding:24px 20px;background:#0b0e12;color:#eceff3;font:17px/1.5 system-ui,sans-serif;max-width:480px}
h1{font-size:22px;margin:0 0 6px}p{margin:0 0 16px;color:#b6bfca}b{color:#eceff3}section{border-top:1px solid #2a323d;padding-top:16px;margin-top:22px}
h2{font-size:17px;margin:0 0 8px}a,button{display:block;box-sizing:border-box;width:100%;text-align:center;background:#4a9cf5;color:#07121f;font:600 17px system-ui,sans-serif;border:0;border-radius:10px;padding:14px;text-decoration:none}
textarea{width:100%;box-sizing:border-box;height:52px;margin:0 0 10px;background:#1c222b;color:#97a1ae;border:1px solid #3a4452;border-radius:8px;font-size:16px}body{display:flex;flex-direction:column}.ios #a{order:3}
</style></head><body><header><h1>Relier ce téléphone au PC</h1><p>Compte du PC : <b>@RESUME@</b>. Ensuite, les deux se mettront à jour tout seuls.</p></header>
<section id="a"><h2>Android</h2><p>Touchez ce bouton, puis confirmez dans l'application.</p><a id="lien" href="@LIEN@">Envoyer dans l'application</a></section>
<section id="b"><h2>iPhone, ou si le bouton ne marche pas</h2><p>1. Copiez le code.<br>2. Ouvrez l'application avec son icône.<br>3. Touchez <b>Positions</b>, puis <b>Relier au PC</b>, et collez.</p>
<textarea id="code" readonly aria-label="Code à copier">@CODE@</textarea><button id="copier">Copier le code</button></section>
<script>
if (/iPhone|iPad|Macintosh/.test(navigator.userAgent)) document.body.classList.add("ios");
document.getElementById("copier").onclick = e => { const c = document.getElementById("code"); c.focus(); c.setSelectionRange(0, c.value.length); let ok = false; try { ok = document.execCommand("copy"); } catch {} e.target.textContent = ok ? "Copié ✓" : "Appuyez longtemps sur le code, puis « Copier »"; };
</script></body></html>"""
