import json
import unittest
from pathlib import Path

from analyse_crypto.backtest import rejouer, rejouer_tout
from analyse_crypto.donnees import DUREES, Simulation
from analyse_crypto.indicateurs import Bougie, ema
from analyse_crypto.moteur import analyser, preparer
from analyse_crypto.strategies import STRATEGIES, series_ema

CONFIG = json.loads((Path(__file__).resolve().parent.parent / "config.json").read_text("utf-8"))


def serie(clotures, volumes=None):
    r, avant = [], clotures[0]
    for i, c in enumerate(clotures):
        r.append(Bougie(i * 1000, avant, max(avant, c) + .5, min(avant, c) - .5, c,
                        volumes[i] if volumes else 100))
        avant = c
    return r


PLAT = [100 + (i % 4 - 1.5) for i in range(100)]
HAUSSE, BAISSE = [50 + i for i in range(100)], [200 - i for i in range(100)]


class Strategies(unittest.TestCase):
    def analyse(self, strategie, entree, tendance=PLAT, mode="futures", prix=None, volumes=None):
        b = serie(entree, volumes)
        return analyser(serie(tendance), b, prix or entree[-1], mode, CONFIG, None, True, strategie)

    def coherent(self, a, sens):
        p = a["plan"]
        self.assertIsNotNone(p, a["motif"])
        self.assertIn("long" if sens == 1 else "short", a["decision"])
        self.assertLess(sens * p["stop"], sens * p["entree_reference"])
        self.assertTrue(all(sens * (o["prix"] - p["entree_reference"]) > 0 for o in p["objectifs"]))
        self.assertGreaterEqual(p["objectifs"][0]["ratio"], CONFIG["ratio_minimum"])
        self.assertTrue(all(c["ok"] for c in a["criteres"]))
        self.assertEqual(a["scenarios"], [])

    def test_cassure(self):
        fort = [100] * 100 + [300]
        self.coherent(self.analyse("cassure", PLAT + [106], HAUSSE, volumes=fort), 1)
        self.coherent(self.analyse("cassure", PLAT + [94], BAISSE, volumes=fort), -1)
        self.assertIn("couloir", self.analyse("cassure", PLAT)["motif"])
        self.assertIn("Volume", self.analyse("cassure", PLAT + [106], volumes=[100] * 100 + [50])["motif"])
        self.assertIn("grande tendance",
                      self.analyse("cassure", PLAT + [106], BAISSE, volumes=fort)["motif"])
        self.assertIn("spot", self.analyse("cassure", PLAT + [94], BAISSE, mode="spot", volumes=fort)["motif"])
        self.assertIn("Trop tard", self.analyse("cassure", PLAT + [106], HAUSSE, prix=112, volumes=fort)["motif"])
        self.assertIn("annulé", self.analyse("cassure", PLAT + [106], HAUSSE, prix=90, volumes=fort)["motif"])

    def test_croisement(self):
        entree = [150 - i * .3 for i in range(100)]
        self.assertIsNone(self.analyse("croisement", entree)["plan"])
        while ema(entree, 20) <= ema(entree, 50):
            entree.append(entree[-1] + 1.5)
        self.coherent(self.analyse("croisement", entree, HAUSSE), 1)
        # Trop ancien au bout de quelques bougies.
        self.assertIsNone(self.analyse("croisement", entree + [entree[-1] + i for i in range(1, 6)], HAUSSE)["plan"])

    def test_prix_de_croisement(self):
        """Le prix annoncé fait bien se croiser les moyennes, juste au-delà et pas avant."""
        entree = [150 - i * .02 for i in range(100)]
        x = self.analyse("croisement", entree)["scenarios"][0]
        self.assertEqual(x["sens"], 1)
        n = x["plan"]["entree_reference"]
        self.assertGreater(ema(entree + [n + .01], 20), ema(entree + [n + .01], 50))
        self.assertLess(ema(entree + [n - .01], 20), ema(entree + [n - .01], 50))

    def test_rebond(self):
        self.coherent(self.analyse("rebond", PLAT + [97, 84], HAUSSE), 1)
        self.coherent(self.analyse("rebond", PLAT + [103, 116], BAISSE), -1)
        self.assertIn("excès", self.analyse("rebond", PLAT)["motif"])

    def test_attente_n_est_pas_un_signal(self):
        for st in ("cassure", "croisement", "rebond"):
            a = self.analyse(st, [150 - i * .02 for i in range(100)] if st == "croisement" else PLAT)
            self.assertIsNone(a["plan"])
            self.assertTrue(a["scenarios"])
            self.assertTrue(all(x["a_attendre"] for x in a["scenarios"]))

    def test_series_ema(self):
        self.assertEqual(series_ema(HAUSSE, 20)[-1], ema(HAUSSE, 20))
        self.assertAlmostEqual(series_ema(HAUSSE, 20)[-2], ema(HAUSSE[:-1], 20))

    def test_base_partagee(self):
        s = Simulation()
        g, p = s.bougies("BTCUSDT", "1d", "spot"), s.bougies("BTCUSDT", "4h", "spot")
        base = preparer(g, p)
        for st in STRATEGIES:
            self.assertEqual(analyser(g, p, p[-1].cloture, "futures", CONFIG, strategie=st),
                             analyser(None, None, p[-1].cloture, "futures", CONFIG, strategie=st, base=base))

    def test_comptes_independants(self):
        """Tester les stratégies ensemble donne le même résultat que séparément."""
        s = Simulation()
        g, p = s.bougies("ETHUSDT", "1d", "spot"), s.bougies("ETHUSDT", "4h", "spot")
        # La simulation est courte : on la répète pour dépasser la fenêtre d'analyse.
        d = DUREES["4h"]
        p = [Bougie(p[0].temps + i * d, *list(vars(b).values())[1:]) for i, b in enumerate(p + p[::-1])]
        g = [Bougie(p[0].temps - (len(g) - i) * DUREES["1d"], *list(vars(b).values())[1:])
             for i, b in enumerate(g)]
        v = [(m, st) for m in ("spot", "futures") for st in STRATEGIES]
        ensemble = rejouer_tout(g, p, DUREES["1d"], d, v, CONFIG)
        self.assertGreater(sum(map(len, ensemble.values())), 0)
        for m, st in v:
            self.assertEqual(ensemble[m, st], rejouer(g, p, DUREES["1d"], d, m, CONFIG, st))


if __name__ == "__main__":
    unittest.main()
