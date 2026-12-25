import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

from analyse_crypto.donnees import DUREES, Binance, ErreurDonnees, Simulation, normaliser_symbole
from analyse_crypto.web import creer_serveur
from analyse_crypto.demo import Demo


class Web(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dossier = tempfile.TemporaryDirectory()
        demo = Demo(Simulation(), Path(cls.dossier.name) / "demo.json")
        cls.serveur = creer_serveur(Simulation(), port=0, demo=demo)
        cls.base = f"http://127.0.0.1:{cls.serveur.server_port}"
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()
        cls.serveur.server_close()
        cls.dossier.cleanup()

    def lire(self, chemin="/api/analyse", **p):
        try:
            r = urllib.request.urlopen(f"{self.base}{chemin}?{urllib.parse.urlencode(p)}")
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, r.read()

    def test_page(self):
        code, corps = self.lire("/")
        self.assertEqual(code, 200)
        self.assertIn(b"Analyse Crypto", corps)

    def test_presence(self):
        self.assertEqual(self.serveur.fenetres, 0)
        with urllib.request.urlopen(self.base + "/api/presence") as r:
            r.readline()
            self.assertEqual(self.serveur.fenetres, 1)
        fin = time.time() + 10
        while self.serveur.fenetres and time.time() < fin:
            time.sleep(0.2)
        self.assertEqual(self.serveur.fenetres, 0)

    def test_toutes_les_analyses(self):
        for mode in ("spot", "futures"):
            for horizon in ("court", "moyen", "long"):
                code, corps = self.lire(symbole="btc", mode=mode, horizon=horizon)
                d = json.loads(corps)
                self.assertEqual(code, 200)
                self.assertEqual((d["symbole"], d["source"]), ("BTCUSDT", "SIMULATION"))
                self.assertGreater(d["preuve"]["trades"], 100)

    def test_scanner_identique_a_l_analyse(self):
        """Le scanner et l'écran principal doivent toujours donner la même réponse."""
        plans = 0
        for symbole in ("BTC", "ETH", "SOL", "ADA", "XRP"):
            for mode in ("spot", "futures"):
                scan = json.loads(self.lire("/api/scanner", symbole=symbole, mode=mode)[1])
                self.assertEqual(len(scan["resultats"]), 3)
                for r in scan["resultats"]:
                    a = json.loads(self.lire(symbole=symbole, mode=mode,
                                             horizon=r["horizon"])[1])["analyse"]
                    self.assertEqual((r["decision"], r["motif"]), (a["decision"], a["motif"]))
                    if a["plan"]:
                        plans += 1
                        self.assertEqual(r["zone_entree"], a["plan"]["zone_entree"])
                        self.assertEqual(r["stop"], a["plan"]["stop"])
                        cible = scan["prix"] * (1 + r["distance_pct"] / 100)
                        self.assertGreaterEqual(cible, r["zone_entree"][0] * (1 - 1e-9))
                        self.assertLessEqual(cible, r["zone_entree"][1] * (1 + 1e-9))
        self.assertGreater(plans, 0)
        self.assertEqual(self.lire("/api/scanner", symbole="BTC", mode="x")[0], 400)

    def test_unites_de_temps(self):
        for unite, duree in DUREES.items():
            if unite == "1M":  # durée variable : vérifiée à part
                continue
            d = json.loads(self.lire("/api/bougies", symbole="BTC", unite=unite)[1])
            b = d["bougies"]
            self.assertGreater(len(b), 100, unite)
            self.assertEqual({y[0] - x[0] for x, y in zip(b, b[1:])}, {duree}, unite)
            self.assertTrue(all(x[3] <= min(x[1], x[4]) <= max(x[1], x[4]) <= x[2] for x in b))
        d = json.loads(self.lire("/api/bougies", symbole="BTC", unite="1M")[1])
        self.assertEqual(d["unite"], "1M")
        self.assertGreater(len(d["bougies"]), 5)
        self.assertEqual(self.lire("/api/bougies", symbole="BTC", unite="2h")[0], 400)

    def demo(self, entete=True, **d):
        r = urllib.request.Request(self.base + "/api/demo", json.dumps(d).encode(),
                                   {"X-Analyse-Crypto": "1"} if entete else {})
        try:
            r = urllib.request.urlopen(r)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, json.loads(r.read())

    def test_acheter(self):
        self.demo(action="reinitialiser", capital="1000")
        o = {"action": "acheter", "symbole": "BTC"}
        for faux in ({"montant": ""}, {"montant": "5"}, {"montant": "2000"}, {"montant": "-20"},
                     {"montant": "50", "type": "limite"}, {"montant": "50", "type": "limite", "limite": "0"}):
            self.assertEqual(self.demo(**o, **faux)[0], 400, faux)
        self.assertEqual(self.demo(False, **o, montant="50")[0], 403)
        code, c = self.demo(**o, montant="50,5")
        self.assertEqual((code, c["achats"][0]["statut"], c["achats"][0]["montant"]), (200, "detenu", 50.5))
        code, c = self.demo(**o, montant="1 00", type="limite", limite="1")
        self.assertEqual(c["achats"][1]["statut"], "attente")
        n = c["achats"][0]["id"]
        for faux in ({"type": "stop", "limite": "1"}, {"type": "stop", "stop": "1"}, {"type": "x"},
                     {"type": "stop", "stop": "1", "limite": "2"}):
            self.assertEqual(self.demo(action="vendre", id=n, **faux)[0], 400, faux)
        code, c = self.demo(action="vendre", id=n, type="stop", stop="2", limite="1,5")
        self.assertEqual((code, c["achats"][0]["vente"]["stop"], c["achats"][0]["vente"]["limite"]), (200, 2, 1.5))
        code, c = self.demo(action="annuler_vente", id=n)
        self.assertIsNone(c["achats"][0]["vente"])
        for faux in ({}, {"sl": "x"}, {"sl": "9e8"}, {"tp": "1"}):
            self.assertEqual(self.demo(action="proteger", id=n, **faux)[0], 400, faux)
        code, c = self.demo(action="proteger", id=n, sl="1,5", tp="9e8")
        self.assertEqual((code, c["achats"][0]["vente"]["sl"], c["achats"][0]["vente"]["tp"]), (200, 1.5, 9e8))
        self.assertEqual(self.demo(**o, montant="20", sl="1", tp="")[1]["achats"][2]["vente"]["sl"], 1)
        c = self.demo(action="vendre", id=n + 2)[1]
        for a in c["achats"]:
            code, c = self.demo(action="vendre", id=a["id"])
        self.assertEqual((code, c["achats"], len(c["vendus"])), (200, [], 2))
        self.demo(action="reinitialiser", capital="1000")

    def test_compte_demo(self):
        self.assertEqual(self.demo(False, action="reinitialiser", capital="500")[0], 403)
        for d in ({"action": "x"}, {"action": "reinitialiser", "capital": "-5"},
                  {"action": "auto", "actif": True, "mode": "spot", "risque": "50", "symboles": ["BTC"]},
                  {"action": "auto", "actif": True, "mode": "x", "risque": "1", "tri": True, "symboles": ["BTC"]},
                  {"action": "auto", "actif": True, "mode": "spot", "risque": "1", "part": "11", "symboles": ["BTC"]},
                  {"action": "auto", "actif": True, "mode": "spot", "risque": "1", "part": "0,5", "symboles": ["BTC"]},
                  {"action": "ordre", "risque": "1", "symbole": "BTC", "mode": "spot",
                   "horizon": "moyen", "sens": -1}, {"action": "fermer", "id": 999}):
            self.assertEqual(self.demo(**d)[0], 400, d)
        code, c = self.demo(action="reinitialiser", capital="2000")
        self.assertEqual((code, c["valeur"], c["en_cours"]), (200, 2000, []))
        code, c = self.demo(action="ordre", symbole="BTC", mode="spot", horizon="moyen", sens=1,
                            risque="1,5")
        self.assertEqual((code, len(c["en_cours"])), (200, 1))
        self.assertEqual(self.demo(action="ordre", symbole="BTC", mode="spot", horizon="moyen",
                                   sens=1, risque="1")[0], 400)  # déjà en cours
        code, c = self.demo(action="fermer", id=c["en_cours"][0]["id"])
        self.assertEqual((code, c["en_cours"], c["annules"], c["valeur"]), (200, [], 1, 2000))
        self.assertEqual(json.loads(self.lire("/api/demo")[1])["valeur"], 2000)
        o = dict(action="ordre", symbole="ETH", mode="futures", horizon="moyen", sens=1, risque="1")
        for faux in ({}, {"levier": "0"}, {"levier": "51"}, {"levier": "5", "mise": "abc"},
                     {"levier": "5", "mise": "3000"}):
            self.assertEqual(self.demo(**o, **faux)[0], 400, faux)
        code, c = self.demo(**o, levier="5", mise="100")
        t = c["en_cours"][0]
        self.assertEqual((code, t["levier"]), (200, 5))
        self.assertAlmostEqual(t["marge"], 100)
        self.assertAlmostEqual(t["taille"], 500)
        self.demo(action="fermer", id=t["id"])

    def test_symboles(self):
        self.assertEqual(normaliser_symbole("btc/usdt"), "BTCUSDT")
        self.assertEqual(normaliser_symbole("牛来"), "牛来USDT")
        for mauvais in ("", "A&B", "BTC?x=1", "../x"):
            with self.assertRaises(ErreurDonnees):
                normaliser_symbole(mauvais)

    def test_candidats(self):
        appels = []

        class Faux(Binance):
            def _get(self, mode, chemin, **p):
                if chemin == "exchangeInfo":
                    return {"symbols": [{"symbol": s + "USDT", "status": e} for s, e in (
                        ("BTC", "TRADING"), ("ETH", "TRADING"), ("SOL", "BREAK"),
                        ("NVDAB", "TRADING"), ("USDC", "TRADING"), ("NEO", "TRADING"))]}
                appels.append(p)
                if "symbols" in p:
                    raise ErreurDonnees("Binance a répondu 400. Invalid symbol.")
                return [{"symbol": s + "USDT", "quoteVolume": v, "lastPrice": "1", "highPrice": "1",
                         "lowPrice": "1", "priceChangePercent": "0"} for s, v in (
                    ("ETH", "5e6"), ("BTC", "9e6"), ("SOL", "8e6"), ("NVDAB", "9e9"),
                    ("USDC", "9e9"), ("NEO", "10"))
                    if p.get("symbolStatus") != "TRADING" or s != "SOL"]
        source = Faux()
        self.assertEqual(source.candidats("spot"), ["BTCUSDT", "ETHUSDT"])
        self.assertEqual([m["symbole"] for m in source.connues("spot")], ["BTCUSDT", "ETHUSDT", "NEOUSDT"])
        self.assertEqual([m["symbole"] for m in source.toutes("spot")],
                         ["BTCUSDT", "ETHUSDT", "NEOUSDT"])  # ni action ni stablecoin
        self.assertEqual(len(appels), 1)  # les demandes suivantes viennent de la mémoire
        # Une crypto absente de Binance ne prive pas les autres de leur prix.
        self.assertEqual([m["symbole"] for m in source.marches(["BTCUSDT", "OKBUSDT"])], ["BTCUSDT"])
        self.assertEqual(source.marches(["OKBUSDT"]), [])
        d = json.loads(self.lire("/api/cryptos")[1])["liste"]
        self.assertEqual((d[0]["symbole"], d[0]["nom"]), ("BTCUSDT", "Bitcoin"))
        self.assertEqual(self.lire("/api/candidats", mode="x")[0], 400)
        self.assertEqual(len(json.loads(self.lire("/api/candidats")[1])["symboles"]), 20)

    def test_marches(self):
        d = json.loads(self.lire("/api/marches", symboles="BTC,ETHUSDT", actif="SOL",
                                 mode="futures")[1])
        self.assertEqual([m["symbole"] for m in d["liste"]], ["BTCUSDT", "ETHUSDT"])
        self.assertEqual(d["actif"]["symbole"], "SOLUSDT")
        self.assertEqual(self.lire("/api/marches", symboles="BTC", mode="x")[0], 400)

    def test_capital_et_risque(self):
        p = dict(symbole="BTC", mode="futures", horizon="long")
        d = json.loads(self.lire(**p, capital="2 000", risque="0,5")[1])
        self.assertAlmostEqual(d["analyse"]["plan"]["perte_au_stop"], 10)

    def test_erreurs(self):
        for p in ({"capital": "abc"}, {"capital": "nan"}, {"risque": "50"}, {"mode": "x"}):
            code, corps = self.lire(symbole="BTC", **p)
            self.assertEqual(code, 400, p)
            self.assertTrue(json.loads(corps)["erreur"])
        self.assertEqual(self.lire(symbole="<b>")[0], 502)
        self.assertEqual(self.lire("/config.json")[0], 404)


if __name__ == "__main__":
    unittest.main()
