import json
import unittest
from pathlib import Path

from analyse_crypto.donnees import ErreurDonnees, Simulation, agreger, normaliser_symbole
from analyse_crypto.indicateurs import Bougie, atr, ema, pivots, regrouper_niveaux, rsi
from analyse_crypto.moteur import HORIZONS, analyser, dimensionner, niveaux_cles

CONFIG = json.loads((Path(__file__).parent.parent / "config.json").read_text())


def plate(i, bas, haut):
    return Bougie(i, (bas + haut) / 2, haut, bas, (bas + haut) / 2, 1)


class Indicateurs(unittest.TestCase):
    def test_ema(self):
        self.assertAlmostEqual(ema([1, 2, 3, 4, 5], 3), 4)

    def test_rsi(self):
        self.assertEqual(rsi(list(range(1, 30))), 100)
        self.assertEqual(rsi(list(range(30, 1, -1))), 0)
        self.assertEqual(rsi([5] * 30), 50)

    def test_atr(self):
        self.assertAlmostEqual(atr([plate(i, 9, 11) for i in range(30)]), 2)

    def test_pivots(self):
        b = [plate(i, h - 1, h) for i, h in enumerate([1, 2, 3, 9, 3, 2, 1])]
        self.assertEqual(pivots(b), ([9], []))

    def test_niveaux_cles(self):
        r = niveaux_cles([90, 95, 99.7, 101, 101.4, 110, 120, 130], [(90, 1), (95, 3), (99.7, 2), (101, 1), (110, 1)],
                         [(101.4, 1), (120, 1), (130, 2)], 100, 0.5)
        self.assertEqual([(n["prix"], n["force"]) for n in r["supports"]],
                         [(99.7, "moyen"), (95, "fort"), (90, "faible")])
        # 101.4 est trop proche de 101 : il le renforce au lieu de faire un niveau de plus.
        self.assertEqual([(n["prix"], n["force"]) for n in r["resistances"]],
                         [(101, "moyen"), (110, "faible"), (120, "moyen")])
        self.assertTrue(r["supports"][0]["tout_pres"])
        self.assertFalse(r["resistances"][0]["tout_pres"])
        self.assertAlmostEqual(r["resistances"][1]["distance_pct"], 10)

    def test_niveaux(self):
        self.assertEqual(regrouper_niveaux([100, 101, 110], 2), [(100.5, 2), (110, 1)])


class Donnees(unittest.TestCase):
    def test_symboles(self):
        for t in ("sol", "SOL/USDT", "sol-usdt"):
            self.assertEqual(normaliser_symbole(t), "SOLUSDT")
        with self.assertRaises(ErreurDonnees):
            normaliser_symbole("BTC&x=1")

    def test_agreger(self):
        r = agreger([plate(i, i + 1, i + 3) for i in range(5)], 2)
        self.assertEqual(len(r), 2)
        self.assertEqual((r[0].bas, r[0].haut, r[0].volume), (1, 4, 2))


class Position(unittest.TestCase):
    def test_exemple_sans_frais(self):
        c = {**CONFIG, "frais_pct": {"spot": 0, "futures": 0}}
        p = dimensionner(100, 95, "futures", c)
        self.assertAlmostEqual(p["taille"], 200)
        self.assertAlmostEqual(p["perte_au_stop"], 10)

    def test_spot_ne_depasse_pas_le_capital(self):
        self.assertEqual(dimensionner(100, 99.9, "spot", CONFIG)["taille"], CONFIG["capital"])


class Moteur(unittest.TestCase):
    def test_coherence_des_plans(self):
        """Sur beaucoup de marchés simulés, chaque plan respecte les règles de sécurité."""
        vus = {"achat (long)": 0, "vente (short)": 0, "pas de trade": 0}
        for graine in range(60):
            src = Simulation(graine)
            prix = src.prix("TESTUSDT", "spot")
            for mode in ("spot", "futures"):
                for grande, petite in HORIZONS.values():
                    r = analyser(src.bougies("TESTUSDT", grande, mode),
                                 src.bougies("TESTUSDT", petite, mode), prix, mode, CONFIG)
                    vus[r["decision"]] += 1
                    p = r["plan"]
                    if p is None:
                        self.assertTrue(r["motif"])
                        continue
                    s = 1 if "long" in r["decision"] else -1
                    self.assertFalse(mode == "spot" and s == -1)
                    self.assertGreater(s * (p["entree_reference"] - p["stop"]), 0)
                    ordre = [p["entree_reference"]] + [o["prix"] for o in p["objectifs"]]
                    self.assertEqual(ordre, sorted(ordre, key=lambda x: s * x))
                    self.assertGreaterEqual(p["objectifs"][0]["ratio"], CONFIG["ratio_minimum"])
                    self.assertLessEqual(p["perte_au_stop"], 10.0001)
                    self.assertLessEqual(p["marge"], CONFIG["capital"] + 1e-6)
                    if mode == "futures":
                        self.assertGreater(s * (p["stop"] - p["liquidation_estimee"]), 0)
        print("\nDécisions simulées :", vus)
        self.assertTrue(all(vus.values()), vus)

    def test_lignes_de_tendance(self):
        """Les lignes tracées disent la même chose que les raisons affichées."""
        vus = set()
        for graine in range(30):
            src = Simulation(graine)
            for g, p in HORIZONS.values():
                grande = src.bougies("TESTUSDT", g, "spot")
                a = analyser(grande, src.bougies("TESTUSDT", p, "spot"),
                             src.prix("TESTUSDT", "spot"), "spot", CONFIG)
                s, c = a["lignes"]["sommets"], a["lignes"]["creux"]
                if len(s) < 2 or len(c) < 2:
                    continue
                self.assertTrue(all(any(b.temps == t and b.haut == v for b in grande) for t, v in s))
                self.assertTrue(all(any(b.temps == t and b.bas == v for b in grande) for t, v in c))
                self.assertLess(s[0][0], s[1][0])
                sens = {(True, True): "montants", (False, False): "descendants"}.get(
                    (s[1][1] > s[0][1], c[1][1] > c[0][1]), "sans direction nette")
                self.assertIn(sens, a["raisons"][-1])
                vus.add(sens)
        self.assertEqual(len(vus), 3)

    def test_scenarios(self):
        """Les scénarios ne changent jamais la décision et restent cohérents."""
        vus = 0
        for graine in range(25):
            src = Simulation(graine)
            prix = src.prix("TESTUSDT", "spot")
            for mode in ("spot", "futures"):
                for g, p in HORIZONS.values():
                    donnees = [src.bougies("TESTUSDT", i, mode) for i in (g, p)]
                    sans = analyser(*donnees, prix, mode, CONFIG)
                    avec = analyser(*donnees, prix, mode, CONFIG, avec_scenarios=True)
                    scenarios = avec.pop("scenarios")
                    self.assertEqual(sans.pop("scenarios"), [])
                    self.assertEqual(sans, avec)
                    self.assertFalse(avec["plan"] and scenarios)
                    for x in scenarios:
                        vus += 1
                        s, q = x["sens"], x["plan"]
                        self.assertFalse(mode == "spot" and s == -1)
                        self.assertTrue(x["reserves"], "un scénario refusé doit dire pourquoi")
                        ordre = [q["stop"], q["entree_reference"]] + [
                            o["prix"] for o in q["objectifs"]]
                        self.assertEqual(ordre, sorted(ordre, key=lambda v: s * v))
                        self.assertNotIn("taille", q)
        self.assertGreater(vus, 50)

    def test_mouvement_brusque_signale(self):
        src = Simulation(1)
        g, p = (src.bougies("TESTUSDT", i, "spot") for i in ("1d", "4h"))
        for facteur, attendu in ((1, False), (1.3, True)):
            r = analyser(g, p, p[-1].cloture * facteur, "spot", CONFIG)
            self.assertEqual(any("brusque" in a for a in r["avertissements"]), attendu)

    def test_historique_trop_court(self):
        with self.assertRaises(ValueError):
            analyser([plate(0, 1, 2)], [plate(0, 1, 2)], 1.5, "spot", CONFIG)


if __name__ == "__main__":
    unittest.main()
