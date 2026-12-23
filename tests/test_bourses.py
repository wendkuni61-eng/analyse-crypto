import json
import tempfile
import time
import unittest
from pathlib import Path

from analyse_crypto.bourses import OKX, PLATEFORMES, Bybit, source_de
from analyse_crypto.cryptos import est_crypto
from analyse_crypto.demo import Demo
from analyse_crypto.donnees import HEURE, MINUTE, ErreurDonnees, Simulation

H = int(time.time() * 1000) // HEURE * HEURE  # heure en cours


def avec(classe, reponses):
    """Plateforme dont les réponses sont écrites ici, au format de sa documentation officielle."""
    class Fausse(classe):
        appels = []

        def _get(self, chemin, **p):
            self.appels.append((chemin, p))
            r = reponses[chemin]
            return self._lire(r(p) if callable(r) else r)
    f = Fausse()
    f.appels = []
    return f


class TestBybit(unittest.TestCase):
    def test_bougies(self):
        lignes = [[str(H - i * HEURE), "10", "12", "9", str(11 + i), "5", "55"] for i in range(3)]
        b = avec(Bybit, {"kline": {"retCode": 0, "retMsg": "OK", "result": {"list": lignes}}})
        finies, en_cours = b.serie("BTCUSDT", "1h", "futures", 3)
        self.assertEqual([x.temps for x in finies], [H - 2 * HEURE, H - HEURE])
        self.assertEqual((en_cours.temps, en_cours.cloture, en_cours.volume), (H, 11, 5))
        self.assertEqual(b.appels[0][1]["category"], "linear")
        self.assertEqual([x.temps for x in b.depuis("BTCUSDT", "1h", "spot", H - HEURE)], [H - HEURE])
        self.assertEqual(b.appels[1][1]["end"], H - HEURE + 1000 * HEURE - 1)

    def test_marches(self):
        x = {"lastPrice": "110", "price24hPcnt": "0.1", "highPrice24h": "120", "lowPrice24h": "90",
             "turnover24h": "2e6", "fundingRate": "0.0001", "openInterestValue": "5e6"}
        b = avec(Bybit, {"tickers": {"retCode": 0, "retMsg": "OK", "result": {"list": [
            {**x, "symbol": "BTCUSDT"}, {**x, "symbol": "BTCUSDC"}, {**x, "symbol": "TSLAXUSDT"}]}}})
        m = b.marche("BTCUSDT", "spot")
        self.assertEqual((m["prix"], m["variation"], m["volume"]), (110, 10, 2e6))
        self.assertEqual(b.candidats("futures"), ["BTCUSDT"])
        self.assertEqual(b.contexte_futures("BTCUSDT"), {"funding_pct": 0.01, "open_interest": 5e6})
        with self.assertRaisesRegex(ErreurDonnees, "ZZ n'est pas disponible en Spot sur Bybit"):
            b.prix("ZZUSDT", "spot")

    def test_symbole_inconnu(self):
        b = avec(Bybit, {"kline": {"retCode": 10001, "retMsg": "Not supported symbols", "result": {}}})
        with self.assertRaisesRegex(ErreurDonnees, "pas disponible"):
            b.serie("ZZUSDT", "1h", "spot")


class TestOKX(unittest.TestCase):
    @staticmethod
    def bougies(p):
        fin = p.get("after", H + 1)
        debut = max(p.get("before", 0), H - 700 * HEURE)
        temps = [t for t in range(H, H - 800 * HEURE, -HEURE) if debut < t < fin][:p["limit"]]
        return {"code": "0", "msg": "", "data": [
            [str(t), "10", "12", "9", "11", "700", "7", "77", "0" if t == H else "1"] for t in temps]}

    def test_pages(self):
        o = avec(OKX, {"market/candles": self.bougies})
        finies, en_cours = o.serie("BTCUSDT", "1h", "futures", 499)
        self.assertEqual((len(finies), en_cours.temps, en_cours.volume), (498, H, 7))
        self.assertTrue(all(b.temps - a.temps == HEURE for a, b in zip(finies, finies[1:])))
        self.assertEqual(o.appels[0][1]["instId"], "BTC-USDT-SWAP")
        self.assertEqual(o.serie("BTCUSDT", "1h", "spot", 5)[1].volume, 700)

    def test_depuis(self):
        o = avec(OKX, {"market/candles": self.bougies, "market/history-candles": self.bougies})
        s = o.depuis("BTCUSDT", "1h", "spot", H - 250 * HEURE)
        self.assertEqual([b.temps for b in s], list(range(H - 250 * HEURE, H, HEURE)))
        o.depuis("BTCUSDT", "1m", "spot", H - 40 * HEURE, H - 39 * HEURE)
        self.assertEqual(o.appels[-1][0], "market/history-candles")

    def test_marches(self):
        x = {"last": "110", "open24h": "100", "high24h": "120", "low24h": "90", "volCcy24h": "50000"}
        o = avec(OKX, {"market/tickers": lambda p: {"code": "0", "msg": "", "data": [
            {**x, "instId": "BTC-USDT" + ("-SWAP" if p["instType"] == "SWAP" else "")},
            {**x, "instId": "ETH-USD"}, {**x, "instId": "NEW-USDT", "last": ""}]},
            "public/instruments": {"code": "0", "msg": "", "data": []}})
        self.assertAlmostEqual(o.marche("BTCUSDT", "spot")["variation"], 10)
        self.assertEqual(o.marche("BTCUSDT", "spot")["volume"], 50000)
        self.assertEqual(o.marche("BTCUSDT", "futures")["volume"], 5.5e6)
        self.assertEqual((o.candidats("spot"), o.candidats("futures")), ([], ["BTCUSDT"]))


class TestTri(unittest.TestCase):
    def test_vraies_cryptos(self):
        for base in ("BTC", "BNB", "SHIB", "BB", "GIGGLE", "币安人生"):
            self.assertTrue(est_crypto(base, "Binance"), base)
        for base in ("NVDAB", "TSLAB", "USDC", "WBTC", "EUR"):
            self.assertFalse(est_crypto(base, "Binance"), base)
        self.assertTrue(est_crypto("AVAX", "Bybit"))
        self.assertFalse(est_crypto("NVDAX", "Bybit"))

    def test_categories_okx(self):
        x = {"last": "1", "open24h": "1", "high24h": "1", "low24h": "1", "volCcy24h": "5"}
        o = avec(OKX, {
            "market/tickers": {"code": "0", "msg": "", "data": [
                {**x, "instId": f"{b}-USDT"} for b in ("BTC", "XTSLA", "NEUVE", "PAXG", "TEST14")]},
            "public/instruments": {"code": "0", "msg": "", "data": [
                {"baseCcy": "BTC", "instCategory": "1"}, {"baseCcy": "XTSLA", "instCategory": "3"},
                {"baseCcy": "PAXG", "instCategory": "4"}]}})
        self.assertEqual([m["symbole"] for m in o.toutes("spot")], ["BTCUSDT", "NEUVEUSDT", "PAXGUSDT"])
        self.assertEqual([m["symbole"] for m in o.connues("spot")], ["BTCUSDT"])


class TestChoix(unittest.TestCase):
    def test_source(self):
        s = Simulation()
        self.assertIs(source_de(s, "okx"), s)  # jamais de vrais prix mêlés aux prix inventés
        self.assertIs(source_de(PLATEFORMES["binance"], "okx"), PLATEFORMES["okx"])
        with self.assertRaises(ValueError):
            source_de(s, "autre")

    def test_demo_suit_la_bonne_plateforme(self):
        lus = []

        class Panne:
            def depuis(self, *a):
                lus.append("okx")
                raise ErreurDonnees("OKX est inaccessible")

        class Vide:
            def depuis(self, *a):
                lus.append("binance")
                return []
        trade = {"statut": "attente", "suivi": H - MINUTE, "expire": H + 99 * HEURE, "mode": "spot",
                 "symbole": "BTCUSDT"}
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "demo.json"
            f.write_text(json.dumps({"auto": {}, "trades": [
                {**trade, "plateforme": "okx"}, trade]}), encoding="utf-8")
            demo, avant = Demo(Vide(), f), PLATEFORMES["okx"]
            PLATEFORMES["okx"] = Panne()
            try:
                with self.assertRaisesRegex(ErreurDonnees, "OKX"):
                    demo.suivre()
            finally:
                PLATEFORMES["okx"] = avant
        self.assertEqual(demo.etat["auto"]["plateforme"], "binance")
        self.assertEqual(lus, ["okx", "binance"])  # la panne n'arrête pas les autres


if __name__ == "__main__":
    unittest.main()
