"""Sources de prix : Binance (données publiques, sans clé) ou simulation."""
import json
import math
import random
import re
import time
import urllib.error
import urllib.parse
import urllib.request

from .indicateurs import Bougie

HEURE = 3_600_000
MINUTE = 60_000
DUREES = {"1m": MINUTE, "5m": 5 * MINUTE, "15m": 15 * MINUTE, "30m": 30 * MINUTE,
          "1h": HEURE, "4h": 4 * HEURE, "1d": 24 * HEURE, "1w": 168 * HEURE,
          "1M": 31 * 24 * HEURE}  # un mois au plus : pour l'affichage seulement
BASES = {
    "spot": "https://data-api.binance.vision/api/v3",
    "futures": "https://fapi.binance.com/fapi/v1",
}


class ErreurDonnees(Exception):
    pass


def normaliser_symbole(texte):
    s = re.sub(r"[/\-_ ]", "", texte).upper()
    if not re.fullmatch(r"[A-Z0-9]{2,20}", s):
        raise ErreurDonnees(f"Symbole invalide : {texte!r}")
    return s if s.endswith("USDT") and s != "USDT" else s + "USDT"


# Cryptos établies où chercher des opportunités. La liste est fixe, car les plus gros volumes de
# Binance mêlent aussi des actions, des stablecoins et des jetons en pleine envolée.
ETABLIES = """BTC ETH SOL BNB XRP ADA DOGE TRX LINK AVAX LTC DOT BCH XLM SUI NEAR UNI AAVE HBAR ICP
ETC FIL ATOM APT ARB OP INJ TAO RENDER FET ALGO VET SEI TIA POL ONDO ENA WLD STX IMX GRT LDO THETA
SAND MANA AXS CRV PENDLE JUP PYTH ZEC DASH XTZ IOTA NEO QNT SHIB PEPE BONK FLOKI WIF HYPE""".split()
VOLUME_MINIMUM = 1_000_000  # dollars échangés en 24 h


class Binance:
    nom = "Binance"

    def _get(self, mode, chemin, **parametres):
        url = f"{BASES[mode]}/{chemin}?{urllib.parse.urlencode(parametres)}"
        try:
            with urllib.request.urlopen(url, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 451:
                raise ErreurDonnees(
                    f"Binance {mode} n'est pas disponible depuis la localisation de cette "
                    "machine (code 451).") from e
            try:
                detail = json.loads(e.read()).get("msg", "")
            except (ValueError, AttributeError):
                detail = ""
            raise ErreurDonnees(f"Binance a répondu {e.code}. {detail}".strip()) from e
        except (OSError, ValueError) as e:
            raise ErreurDonnees(f"Binance est inaccessible : {e}") from e

    def bougies(self, symbole, intervalle, mode, limite=300):
        return self.serie(symbole, intervalle, mode, limite)[0]

    def serie(self, symbole, intervalle, mode, limite=300):
        """Renvoie (bougies terminées, bougie en cours ou None)."""
        brut = self._get(mode, "klines", symbol=symbole, interval=intervalle, limit=limite)
        maintenant = time.time() * 1000
        # x[6] = heure de clôture : la bougie en cours est écartée, car elle change encore.
        toutes = [(Bougie(int(x[0]), *map(float, x[1:6])), x[6] < maintenant) for x in brut]
        return ([b for b, finie in toutes if finie],
                next((b for b, finie in toutes if not finie), None))

    def depuis(self, symbole, intervalle, mode, debut, fin=None):
        """Bougies terminées ouvertes à partir de `debut` (ms), 1000 au plus."""
        options = {"endTime": fin} if fin else {}
        brut = self._get(mode, "klines", symbol=symbole, interval=intervalle, startTime=debut,
                         limit=1000, **options)
        maintenant = time.time() * 1000
        return [Bougie(int(x[0]), *map(float, x[1:6])) for x in brut if x[6] < maintenant]

    @staticmethod
    def _marche(x):
        return {"symbole": x["symbol"], "prix": float(x["lastPrice"]),
                "variation": float(x["priceChangePercent"]), "haut": float(x["highPrice"]),
                "bas": float(x["lowPrice"]), "volume": float(x["quoteVolume"])}

    def marches(self, symboles):
        """Prix et variation sur 24 h de plusieurs cryptos (spot)."""
        liste = json.dumps(symboles, separators=(",", ":"))
        return [self._marche(x) for x in self._get("spot", "ticker/24hr", symbols=liste)]

    def marche(self, symbole, mode):
        return self._marche(self._get(mode, "ticker/24hr", symbol=symbole))

    def candidats(self, mode):
        """Cryptos établies, ouvertes à l'échange et assez échangées, par volume décroissant."""
        options = {"permissions": "SPOT", "showPermissionSets": "false"} if mode == "spot" else {}
        ouvertes = {x["symbol"] for x in self._get(mode, "exchangeInfo", **options)["symbols"]
                    if x["status"] == "TRADING"}
        voulues = {f"{s}USDT" for s in ETABLIES} & ouvertes
        volumes = {x["symbol"]: float(x["quoteVolume"]) for x in self._get(mode, "ticker/24hr")
                   if x["symbol"] in voulues}
        return sorted((s for s, v in volumes.items() if v >= VOLUME_MINIMUM),
                      key=lambda s: -volumes[s])

    def prix(self, symbole, mode):
        return float(self._get(mode, "ticker/price", symbol=symbole)["price"])

    def contexte_futures(self, symbole):
        p = self._get("futures", "premiumIndex", symbol=symbole)
        oi = self._get("futures", "openInterest", symbol=symbole)
        return {
            "funding_pct": float(p["lastFundingRate"]) * 100,
            "open_interest": float(oi["openInterest"]) * float(p["markPrice"]),
        }


class Simulation:
    """Prix inventés mais reproductibles, uniquement pour essayer l'application."""
    nom = "SIMULATION"
    DEPARTS = {"BTCUSDT": 60000, "ETHUSDT": 3000, "SOLUSDT": 150}

    def __init__(self, graine=0):
        self.graine = graine
        self._cache = {}

    def _horaires(self, symbole):
        if symbole not in self._cache:
            alea = random.Random(f"{symbole}-{self.graine}")
            prix, derive, serie = float(self.DEPARTS.get(symbole, 10)), 0.0, []
            heures = 168 * 150
            debut = (int(time.time() * 1000) // HEURE - heures) * HEURE
            for i in range(heures):
                if i % 500 == 0:
                    derive = alea.gauss(0, 0.0006)
                o = prix
                prix *= math.exp(derive + alea.gauss(0, 0.006))
                h = max(o, prix) * (1 + abs(alea.gauss(0, 0.002)))
                b = min(o, prix) * (1 - abs(alea.gauss(0, 0.002)))
                serie.append(Bougie(debut + i * HEURE, o, h, b, prix, alea.uniform(500, 1500)))
            self._cache[symbole] = serie
        return self._cache[symbole]

    def bougies(self, symbole, intervalle, mode, limite=300):
        duree = DUREES[intervalle]
        if duree >= HEURE:
            return agreger(self._horaires(symbole), duree // HEURE)[-limite:]
        # Sous l'heure : une marche aléatoire construite à rebours depuis le dernier prix.
        alea = random.Random(f"{symbole}-{intervalle}-{self.graine}")
        fin = self._horaires(symbole)[-1]
        c, serie = fin.cloture, []
        ecart = 0.006 * math.sqrt(duree / HEURE)
        for i in range(1, limite + 1):
            o = c * math.exp(alea.gauss(0, ecart))
            serie.append(Bougie(fin.temps + HEURE - i * duree, o,
                                max(o, c) * (1 + abs(alea.gauss(0, ecart / 3))),
                                min(o, c) * (1 - abs(alea.gauss(0, ecart / 3))),
                                c, alea.uniform(10, 50)))
            c = o
        return serie[::-1]

    def serie(self, symbole, intervalle, mode, limite=300):
        return self.bougies(symbole, intervalle, mode, limite), None

    def depuis(self, symbole, intervalle, mode, debut, fin=None):
        return []  # les prix simulés n'avancent pas

    def marche(self, symbole, mode):
        jour = self._horaires(symbole)[-24:]
        return {"symbole": symbole, "prix": jour[-1].cloture,
                "variation": 100 * (jour[-1].cloture / jour[0].ouverture - 1),
                "haut": max(b.haut for b in jour), "bas": min(b.bas for b in jour),
                "volume": sum(b.volume * b.cloture for b in jour)}

    def candidats(self, mode):
        return [f"{s}USDT" for s in ETABLIES[:20]]

    def marches(self, symboles):
        return [self.marche(s, "spot") for s in symboles]

    def prix(self, symbole, mode):
        return self._horaires(symbole)[-1].cloture

    def contexte_futures(self, symbole):
        return {"funding_pct": 0.01, "open_interest": None}


def agreger(bougies, n):
    """Regroupe n bougies en une ; un dernier groupe incomplet est écarté."""
    groupes = (bougies[i:i + n] for i in range(0, len(bougies) - n + 1, n))
    return [
        Bougie(g[0].temps, g[0].ouverture, max(b.haut for b in g), min(b.bas for b in g),
               g[-1].cloture, sum(b.volume for b in g))
        for g in groupes
    ]
