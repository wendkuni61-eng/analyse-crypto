import json
import unittest
from pathlib import Path

from analyse_crypto.backtest import Position, capital, rejouer
from analyse_crypto.donnees import DUREES, Simulation
from analyse_crypto.indicateurs import Bougie

CONFIG = json.loads((Path(__file__).parent.parent / "config.json").read_text())


def b(o, h, l, c, t=0):
    return Bougie(t, o, h, l, c, 1)


def ouvrir(sens=1, bougie=None):
    s = sens
    plan = {"entree_reference": 100, "stop": 100 - 5 * s, "perte_au_stop": 10,
            "objectifs": [{"prix": 100 + 10 * s}, {"prix": 100 + 20 * s}]}
    return Position(plan, bougie or b(101, 101, 99, 100), s, 0, 0, 1000)


class Sorties(unittest.TestCase):
    def test_stop_vaut_moins_un(self):
        for s in (1, -1):
            p = ouvrir(s, b(100, 100, 100, 100))
            self.assertTrue(p.suivre(b(100, 106, 94, 100)))
            self.assertAlmostEqual(p.bilan(0)["r"], -1)

    def test_stop_prioritaire_sur_objectif(self):
        p = ouvrir()
        self.assertTrue(p.suivre(b(100, 130, 94, 120)))
        self.assertAlmostEqual(p.bilan(0)["r"], -1)

    def test_deux_objectifs(self):
        p = ouvrir()
        self.assertFalse(p.suivre(b(100, 111, 99, 110)))
        self.assertTrue(p.suivre(b(110, 121, 109, 120)))
        self.assertAlmostEqual(p.bilan(0)["r"], 3)  # moyenne de +2 et +4

    def test_objectif_puis_stop(self):
        p = ouvrir()
        p.suivre(b(100, 111, 99, 110))
        self.assertTrue(p.suivre(b(110, 110, 94, 95)))
        self.assertAlmostEqual(p.bilan(0)["r"], 0.5)

    def test_pas_d_objectif_pendant_l_entree(self):
        self.assertFalse(ouvrir().suivre(b(101, 130, 99, 120), entree=True))

    def test_ouverture_sous_le_stop(self):
        p = ouvrir()
        p.suivre(b(90, 91, 89, 90))
        self.assertAlmostEqual(p.bilan(0)["r"], -2)

    def test_capital(self):
        r, d = capital([{"r": 2, "risque_capital": .01}, {"r": -1, "risque_capital": .01}])
        self.assertAlmostEqual(r, 100 * (1.02 * .99 - 1))
        self.assertAlmostEqual(d, 1)


class SansFutur(unittest.TestCase):
    def test_le_futur_ne_change_pas_le_passe(self):
        src = Simulation(3)
        g = src.bougies("TESTUSDT", "1d", "spot", 400)
        p = src.bougies("TESTUSDT", "4h", "spot", 1300)
        coupe = p[900].temps
        def falsifier(x, duree):
            return [y if y.temps + duree <= coupe else
                    Bougie(y.temps, *(v * 3 for v in (y.ouverture, y.haut, y.bas, y.cloture)), 1)
                    for y in x]
        args = (DUREES["1d"], DUREES["4h"], "futures", CONFIG)
        vrai = rejouer(g, p, *args)
        faux = rejouer(falsifier(g, args[0]), falsifier(p, args[1]), *args)
        avant = [t for t in vrai if t["fin"] <= coupe]
        self.assertGreater(len(avant), 3)
        self.assertEqual(avant, [t for t in faux if t["fin"] <= coupe])


if __name__ == "__main__":
    unittest.main()
