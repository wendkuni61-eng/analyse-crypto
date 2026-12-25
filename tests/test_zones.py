"""Analyse complète et zones à surveiller : python3 -m unittest tests.test_zones"""
import unittest

from analyse_crypto import web
from analyse_crypto.donnees import Simulation
from analyse_crypto.strategies import STRATEGIES
from analyse_crypto.zones import MAXIMUM, nouveautes, zones


def plan(bas, haut, stop, cible, ratio=2):
    return {"zone_entree": [bas, haut], "stop": stop, "objectifs": [{"prix": cible, "ratio": ratio}]}


def attente(p, sens=1, reserves=()):
    return {"decision": "pas de trade", "plan": None,
            "scenarios": [{"sens": sens, "plan": p, "reserves": list(reserves)}]}


class Zones(unittest.TestCase):
    def test_tri_et_reunion(self):
        r = zones(100, {
            ("repli", "court"): attente(plan(94, 96, 92, 105)),
            ("rebond", "court"): attente(plan(95, 97, 93, 104)),
            ("cassure", "long"): attente(plan(98, 99, 96, 110), reserves=["c'est contre la grande tendance"]),
            ("croisement", "long"): {"decision": "vente (short)", "plan": plan(101, 103, 106, 90),
                                     "scenarios": []},
            ("repli", "long"): "Historique trop court"}, 1.5)
        self.assertEqual([(z["sens"], z["valide"]) for z in r], [(-1, True), (1, False), (1, False)])
        self.assertEqual(r[1]["methodes"], [["rebond", "court"], ["repli", "court"]])
        self.assertTrue(r[2]["contre"])
        self.assertAlmostEqual(r[1]["distance_pct"], -3)
        self.assertEqual([(z["entree"], z["a_attendre"]) for z in r], [(101, False), (97, False), (99, False)])

    def test_zones_inutiles_ecartees(self):
        self.assertEqual(zones(100, {
            ("repli", "court"): attente(plan(60, 62, 55, 80)),       # trop loin
            ("rebond", "court"): attente(plan(108, 110, 105, 120)),  # stop déjà dépassé
        }, 1.5), [])

    def test_gain_faible_signale(self):
        z, = zones(100, {("rebond", "court"): attente(plan(95, 97, 93, 98, 0.5))}, 1.5)
        self.assertIn("le gain visé est trop faible pour le risque", z["reserves"])

    def test_nouveautes_une_seule_fois(self):
        loin = zones(100, {("repli", "court"): attente(plan(94, 96, 92, 105))}, 1.5)
        self.assertEqual(nouveautes("BTCUSDT", "spot", "okx", loin, set()), ([], []))
        dedans = zones(95, {("repli", "court"): attente(plan(94, 96, 92, 105))}, 1.5)
        m, cles = nouveautes("BTCUSDT", "spot", "okx", dedans, set())
        self.assertEqual(m[0]["titre"], "BTC : le prix est dans une zone d'achat")
        self.assertIn("Pas encore un signal", m[0]["texte"])
        self.assertEqual(m[0]["x"]["pf"], "okx")
        self.assertEqual(nouveautes("BTCUSDT", "spot", "okx", dedans, set(cles)), ([], cles))
        valide = zones(95, {("repli", "court"): {"decision": "achat (long)", "scenarios": [],
                                                "plan": plan(94, 96, 92, 105)}}, 1.5)
        m, _ = nouveautes("BTCUSDT", "spot", "okx", valide, set(cles))  # la zone devient un signal
        self.assertEqual(m[0]["titre"], "BTC : achat possible")

    def test_identique_a_l_analyse_simple(self):
        """Une zone valide est exactement un signal de l'analyse par stratégie, et inversement."""
        for symbole in ("BTC", "ETH", "SOL", "XRP"):
            for mode in ("spot", "futures"):
                source = Simulation()
                d = web.analyse_complete(source, {"symbole": symbole, "mode": mode})
                self.assertLessEqual(len(d["zones"]), MAXIMUM)
                valides = {tuple(m) for z in d["zones"] if z["valide"] for m in z["methodes"]}
                for h in ("court", "moyen", "long"):
                    r = web.etudier(source, {}, {"symbole": symbole, "mode": mode, "horizon": h})
                    for s in r["strategies"]:
                        if (s["id"], h) in valides and s["decision"] == "pas de trade":
                            # réunie avec un signal voisin : ce n'est pas elle qui le porte
                            self.assertTrue(any(z["valide"] and [s["id"], h] in z["methodes"]
                                                and [z["strategie"], z["horizon"]] != [s["id"], h]
                                                for z in d["zones"]))
                for z in d["zones"]:
                    self.assertTrue(z["zone"][0] <= z["entree"] <= z["zone"][1])
                    self.assertTrue((z["objectifs"][0] - z["entree"]) * z["sens"] > 0)
                    self.assertEqual(z["sens"] == 1, z["stop"] < z["zone"][0])
                    self.assertTrue(z["sens"] == 1 or mode == "futures")
                self.assertEqual(set(STRATEGIES) & {z["strategie"] for z in d["zones"]},
                                 {z["strategie"] for z in d["zones"]})


if __name__ == "__main__":
    unittest.main()
