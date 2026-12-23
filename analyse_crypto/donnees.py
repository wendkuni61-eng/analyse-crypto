"""Sources de prix : Binance (données publiques, sans clé) ou simulation."""
import gzip
import http.client
import json
import math
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .cryptos import NOMS, est_crypto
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
    if not re.fullmatch(r"[^\W_]{2,20}", s):
        raise ErreurDonnees(f"Symbole invalide : {texte!r}")
    return s if s.endswith("USDT") and s != "USDT" else s + "USDT"


VOLUME_MINIMUM = 1_000_000  # dollars échangés en 24 h, pour chercher des opportunités
CACHE = 8  # secondes : plusieurs écrans ouverts ne multiplient pas les demandes


class Binance:
    nom = "Binance"

    def __init__(self):
        self._verrou, self._cache, self._ouvertes = threading.Lock(), {}, (-1e9, set())
        self._absentes = set()

    def _get(self, mode, chemin, **parametres):
        url = f"{BASES[mode]}/{chemin}?{urllib.parse.urlencode(parametres)}"
        try:
            # Compressées, les réponses de Binance sont dix fois plus légères.
            demande = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})
            with urllib.request.urlopen(demande, timeout=15) as r:
                corps = r.read()
                return json.loads(gzip.decompress(corps)
                                  if r.headers.get("Content-Encoding") == "gzip" else corps)
        except urllib.error.HTTPError as e:
            if e.code == 451:
                raise ErreurDonnees(
                    f"Binance {mode} n'est pas disponible depuis la localisation de cette "
                    "machine (code 451).") from e
            try:
                corps = e.read()
                detail = json.loads(gzip.decompress(corps) if corps[:2] == b"\x1f\x8b"
                                    else corps).get("msg", "")
            except (OSError, ValueError, AttributeError):
                detail = ""
            raise ErreurDonnees(f"Binance a répondu {e.code}. {detail}".strip()) from e
        except (OSError, ValueError, EOFError, http.client.HTTPException) as e:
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
        # Une seule crypto absente de Binance ferait refuser toute la demande.
        symboles = [s for s in symboles if s not in self._absentes]
        if not symboles:
            return []
        liste = json.dumps(symboles, separators=(",", ":"), ensure_ascii=False)
        try:
            return [self._marche(x) for x in self._get("spot", "ticker/24hr", symbols=liste)]
        except ErreurDonnees as e:
            if "Invalid symbol" not in str(e):
                raise
        existent = {x["symbol"]: x for x in self._get("spot", "ticker/24hr")}
        self._absentes |= {s for s in symboles if s not in existent}
        return [self._marche(existent[s]) for s in symboles if s in existent]

    def marche(self, symbole, mode):
        return self._marche(self._get(mode, "ticker/24hr", symbol=symbole))

    def _ouverts(self, mode):
        """Marchés ouverts à l'échange, avec leur prix sur 24 h."""
        if mode == "spot":
            return self._get(mode, "ticker/24hr", symbolStatus="TRADING")
        if time.monotonic() - self._ouvertes[0] > 3600:
            self._ouvertes = time.monotonic(), {
                x["symbol"] for x in self._get(mode, "exchangeInfo")["symbols"]
                if x["status"] == "TRADING"}
        return [x for x in self._get(mode, "ticker/24hr") if x["symbol"] in self._ouvertes[1]]

    def toutes(self, mode):
        """Toutes les cryptos ouvertes à l'échange, avec leur prix, par volume décroissant."""
        with self._verrou:
            date, liste = self._cache.get(mode, (0, None))
            if liste is None or time.monotonic() - date > CACHE:
                liste = sorted((self._marche(x) for x in self._ouverts(mode)
                                if x["symbol"].endswith("USDT")
                                and est_crypto(x["symbol"][:-4], self.nom)),
                               key=lambda m: -m["volume"])
                self._cache[mode] = time.monotonic(), liste
            return liste

    def connues(self, mode):
        return [m for m in self.toutes(mode) if m["symbole"][:-4] in NOMS]

    def candidats(self, mode):
        """Cryptos connues et assez échangées, où chercher des opportunités."""
        return [m["symbole"] for m in self.connues(mode) if m["volume"] >= VOLUME_MINIMUM]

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
        return [m["symbole"] for m in self.connues(mode)]

    def toutes(self, mode):
        return self.connues(mode)

    def connues(self, mode):
        return self.marches([f"{s}USDT" for s in list(NOMS)[:20]])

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
