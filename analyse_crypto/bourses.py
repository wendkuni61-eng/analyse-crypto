"""Bybit et OKX, lues comme Binance : mêmes symboles, mêmes unités de temps, sans clé."""
import gzip
import http.client
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .cryptos import NOMS, est_crypto
from .donnees import CACHE, DUREES, VOLUME_MINIMUM, Binance, ErreurDonnees, Simulation
from .indicateurs import Bougie

SATURE = "sature"


class Bourse:
    """Partie commune. Une plateforme fournit : _demander, _tous, serie, depuis, contexte_futures."""

    def __init__(self):
        self._verrous = {"spot": threading.Lock(), "futures": threading.Lock()}
        self._cache = {}

    def _get(self, chemin, **parametres):
        url = f"{self.adresse}/{chemin}?{urllib.parse.urlencode(parametres)}"
        demande = urllib.request.Request(url, headers={
            "Accept-Encoding": "gzip", "User-Agent": "Mozilla/5.0 (analyse-crypto)"})
        for essai in range(4):
            try:
                with urllib.request.urlopen(demande, timeout=15) as r:
                    corps = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        corps = gzip.decompress(corps)
                resultat = self._lire(json.loads(corps))
            except urllib.error.HTTPError as e:
                if e.code == 429:
                    resultat = SATURE
                elif e.code in (403, 451):
                    raise ErreurDonnees(f"{self.nom} refuse l'accès depuis votre pays ou votre "
                                        f"connexion (code {e.code}).") from e
                else:
                    raise ErreurDonnees(f"{self.nom} a répondu {e.code}.") from e
            except (OSError, ValueError, EOFError, http.client.HTTPException) as e:
                raise ErreurDonnees(f"{self.nom} est inaccessible : {e}") from e
            if resultat is not SATURE:
                return resultat
            time.sleep(0.5 + essai)
        raise ErreurDonnees(f"{self.nom} reçoit trop de demandes. Réessayez dans une minute.")

    def _absent(self, symbole, mode):
        return ErreurDonnees(f"{symbole.removesuffix('USDT')} n'est pas disponible en "
                             f"{'Spot' if mode == 'spot' else 'Futures'} sur {self.nom}.")

    def _marches(self, mode):
        """Tous les marchés en USDT, gardés quelques secondes en mémoire."""
        with self._verrous[mode]:
            date, tous = self._cache.get(mode, (0, None))
            if tous is None or time.monotonic() - date > CACHE / 2:
                tous = {m["symbole"]: m for m in self._tous(mode)}
                self._cache[mode] = time.monotonic(), tous
            return tous

    def bougies(self, symbole, intervalle, mode, limite=300):
        return self.serie(symbole, intervalle, mode, limite)[0]

    def marches(self, symboles):
        tous = self._marches("spot")
        return [tous[s] for s in symboles if s in tous]

    def marche(self, symbole, mode):
        m = self._marches(mode).get(symbole)
        if not m:
            raise self._absent(symbole, mode)
        return m

    def prix(self, symbole, mode):
        return self.marche(symbole, mode)["prix"]

    def _est_crypto(self, base):
        return est_crypto(base, self.nom)

    def toutes(self, mode):
        return sorted((m for s, m in self._marches(mode).items() if self._est_crypto(s[:-4])),
                      key=lambda m: -m["volume"])

    def connues(self, mode):
        return [m for m in self.toutes(mode) if m["symbole"][:-4] in NOMS]

    def candidats(self, mode):
        return [m["symbole"] for m in self.connues(mode) if m["volume"] >= VOLUME_MINIMUM]


def _marche(symbole, prix, variation, haut, bas, volume):
    return {"symbole": symbole, "prix": float(prix), "variation": variation, "haut": float(haut),
            "bas": float(bas), "volume": float(volume)}


class Bybit(Bourse):
    nom, adresse = "Bybit", "https://api.bybit.com/v5/market"
    CATEGORIES = {"spot": "spot", "futures": "linear"}
    UNITES = {"1m": "1", "5m": "5", "15m": "15", "30m": "30", "1h": "60", "4h": "240",
              "1d": "D", "1w": "W", "1M": "M"}

    def _lire(self, d):
        if d["retCode"] == 10006:
            return SATURE
        if d["retCode"]:
            if "symbol" in d["retMsg"].lower():
                return None
            raise ErreurDonnees(f"Bybit a répondu : {d['retMsg']}")
        return d["result"]

    def _tous(self, mode):
        for x in self._get("tickers", category=self.CATEGORIES[mode])["list"]:
            if x["symbol"].endswith("USDT") and float(x["lastPrice"] or 0):
                yield _marche(x["symbol"], x["lastPrice"], 100 * float(x["price24hPcnt"] or 0),
                              x["highPrice24h"], x["lowPrice24h"], x["turnover24h"])

    def _bougies(self, symbole, intervalle, mode, **options):
        r = self._get("kline", category=self.CATEGORIES[mode], symbol=symbole,
                      interval=self.UNITES[intervalle], **options)
        if r is None:
            raise self._absent(symbole, mode)
        return [Bougie(int(x[0]), *map(float, x[1:6])) for x in reversed(r["list"])]

    def serie(self, symbole, intervalle, mode, limite=300):
        toutes = self._bougies(symbole, intervalle, mode, limit=limite)
        if not toutes:
            raise self._absent(symbole, mode)
        if toutes[-1].temps + DUREES[intervalle] > time.time() * 1000:
            return toutes[:-1], toutes[-1]
        return toutes, None

    def depuis(self, symbole, intervalle, mode, debut, fin=None):
        duree, maintenant = DUREES[intervalle], time.time() * 1000
        # Sans borne de fin, Bybit donnerait les bougies les plus récentes, pas les premières.
        fin = min(fin or debut + 1000 * duree - 1, debut + 1000 * duree - 1)
        return [b for b in self._bougies(symbole, intervalle, mode, start=debut, end=fin, limit=1000)
                if b.temps >= debut and b.temps + duree <= maintenant]

    def contexte_futures(self, symbole):
        r = self._get("tickers", category="linear", symbol=symbole)
        if not r or not r["list"]:
            raise self._absent(symbole, "futures")
        x = r["list"][0]
        return {"funding_pct": float(x["fundingRate"] or 0) * 100,
                "open_interest": float(x["openInterestValue"] or 0) or None}


class OKX(Bourse):
    nom, adresse = "OKX", "https://www.okx.com/api/v5"
    PAGE = 100
    _verrou_actions, _actions = threading.Lock(), (-1e9, set())
    # « utc » : sans cela, les journées d'OKX commencent à l'heure de Hong Kong.
    UNITES = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1H", "4h": "4H",
              "1d": "1Dutc", "1w": "1Wutc", "1M": "1Mutc"}

    def _est_crypto(self, base):
        """OKX classe lui-même ses marchés : la catégorie 1 est celle des cryptos."""
        with self._verrou_actions:
            if time.monotonic() - self._actions[0] > 3600:
                self._actions = time.monotonic(), {
                    x["baseCcy"] for x in self._get("public/instruments", instType="SPOT")
                    if x.get("instCategory", "1") != "1"} - {"PAXG", "XAUT"}
        return base not in self._actions[1] and est_crypto(base, self.nom)

    @staticmethod
    def _id(symbole, mode):
        return f"{symbole[:-4]}-USDT" + ("-SWAP" if mode == "futures" else "")

    def _lire(self, d):
        if d["code"] == "50011":
            return SATURE
        if d["code"] == "51001":  # marché inconnu
            return None
        if d["code"] != "0":
            raise ErreurDonnees(f"OKX a répondu : {d['msg']}")
        return d["data"]

    def _tous(self, mode):
        fin = "-USDT" if mode == "spot" else "-USDT-SWAP"
        for x in self._get("market/tickers", instType="SPOT" if mode == "spot" else "SWAP"):
            if x["instId"].endswith(fin) and float(x["last"] or 0) and float(x["open24h"] or 0):
                prix = float(x["last"])
                # Volume en dollars au comptant, en crypto pour les contrats.
                volume = float(x["volCcy24h"] or 0) * (1 if mode == "spot" else prix)
                yield _marche(x["instId"].removesuffix(fin) + "USDT", prix,
                              100 * (prix / float(x["open24h"]) - 1), x["high24h"], x["low24h"], volume)

    def _bougies(self, symbole, intervalle, mode, chemin="market/candles", **options):
        """Renvoie [(bougie, terminée)], de la plus ancienne à la plus récente."""
        lignes = self._get(chemin, instId=self._id(symbole, mode), bar=self.UNITES[intervalle],
                           **options)
        if lignes is None:
            raise self._absent(symbole, mode)
        v = 5 if mode == "spot" else 6  # volume en crypto (la colonne 5 des contrats compte des lots)
        return [(Bougie(int(x[0]), *map(float, x[1:5]), float(x[v])), x[8] == "1")
                for x in reversed(lignes)]

    def serie(self, symbole, intervalle, mode, limite=300):
        toutes = self._bougies(symbole, intervalle, mode, limit=min(limite, 300))
        while toutes and len(toutes) < limite:
            demande = min(limite - len(toutes), 300)
            page = self._bougies(symbole, intervalle, mode, limit=demande, after=toutes[0][0].temps)
            toutes = page + toutes
            if len(page) < demande:
                break
        if not toutes:
            raise self._absent(symbole, mode)
        return ([b for b, finie in toutes if finie],
                next((b for b, finie in toutes if not finie), None))

    def depuis(self, symbole, intervalle, mode, debut, fin=None):
        duree, maintenant, sortie = DUREES[intervalle], int(time.time() * 1000), []
        fin = min(fin or maintenant, maintenant)
        for _ in range(10):
            if debut > fin:
                break
            # « candles » ne garde que les 1440 dernières bougies.
            recent = maintenant - debut < 1400 * duree
            page = self._bougies(symbole, intervalle, mode,
                                 "market/candles" if recent else "market/history-candles",
                                 before=debut - 1, after=debut + self.PAGE * duree, limit=self.PAGE)
            sortie += [b for b, finie in page if finie and debut <= b.temps <= fin]
            debut += self.PAGE * duree
        return sortie

    def contexte_futures(self, symbole):
        i = self._id(symbole, "futures")
        taux, ouvert = (self._get("public/funding-rate", instId=i),
                        self._get("public/open-interest", instType="SWAP", instId=i))
        if not taux:
            raise self._absent(symbole, "futures")
        interet = float(ouvert[0].get("oiUsd") or 0) if ouvert else 0
        return {"funding_pct": float(taux[0]["fundingRate"] or 0) * 100, "open_interest": interet or None}


PLATEFORMES = {"binance": Binance(), "bybit": Bybit(), "okx": OKX()}


def source_de(source, plateforme):
    """La plateforme demandée. La source de départ (Binance ou simulation) sert par défaut."""
    plateforme = plateforme or "binance"
    if plateforme not in PLATEFORMES:
        raise ValueError("Plateforme inconnue.")
    if plateforme == "binance" or isinstance(source, Simulation):
        return source
    return PLATEFORMES[plateforme]
