"""Tri des stratégies de l'automatique : python3 -m unittest tests.test_tri"""
import tempfile
import unittest
from pathlib import Path

from analyse_crypto.demo import Demo
from analyse_crypto.donnees import Simulation
from analyse_crypto.moteur import HORIZONS
from analyse_crypto.service import charger_preuves
from analyse_crypto.strategies import STRATEGIES
from analyse_crypto.tri import retenues, trier


def preuve(r, moities=(0.1, 0.1)):
    return {"r_moyen": r, "moities": list(moities)}


class Tri(unittest.TestCase):
    def test_vrais_resultats(self):
        attendu = {(s, h) for s in ("repli", "cassure", "croisement") for h in ("moyen", "long")}
        for mode in ("spot", "futures"):
            self.assertEqual(retenues(charger_preuves(), mode), attendu, mode)

    def test_vrais_resultats_proteges(self):
        p, long = charger_preuves(True), {("cassure", "long"), ("croisement", "long")}
        self.assertEqual(retenues(p, "spot"), {("croisement", "long")})  # cassure : +0,049, juste sous le minimum
        self.assertEqual(retenues(p, "futures"), long)

    def test_vrais_resultats_grandir(self):
        p, long = charger_preuves(attendre=True), {("cassure", "long"), ("croisement", "long")}
        self.assertEqual(retenues(p, "spot"), long)
        self.assertEqual(retenues(p, "futures"), long | {("repli", "long"), ("croisement", "moyen")})

    def test_regles(self):
        p = {("repli", "long", "spot"): preuve(.2), ("repli", "moyen", "spot"): preuve(.04),
             ("repli", "court", "spot"): preuve(-.1), ("cassure", "long", "spot"): preuve(.3, (.7, -.1))}
        r = {(x["strategie"], x["horizon"]): x["raison"] for x in trier(p, "spot")}
        self.assertEqual(len(r), len(STRATEGIES) * len(HORIZONS))
        self.assertIsNone(r["repli", "long"])
        self.assertIn("trop faible", r["repli", "moyen"])
        self.assertIn("perd", r["repli", "court"])
        self.assertIn("irrégulier", r["cassure", "long"])
        self.assertEqual(r["rebond", "long"], "pas testée")

    def test_compte_demo_peut_ecarter(self):
        p = {("repli", "long", "spot"): preuve(.2)}
        t = {"strategie": "repli", "horizon": "long", "mode": "spot", "r": -.2}
        self.assertTrue(retenues(p, "spot", [t] * 99))  # trop peu pour juger
        self.assertFalse(retenues(p, "spot", [t] * 100))
        self.assertTrue(retenues(p, "spot", [{**t, "mode": "futures"}] * 100))


class Automatique(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.demo = Demo(Simulation(), Path(d.name) / "demo.json")

    def test_seulement_les_retenues(self):
        d, s = self.demo, ["BTC", "ETH", "SOL", "LINK", "DOGE", "XRP", "ADA", "BNB"]
        d.regler_auto(True, "futures", s, 1, tuple(STRATEGIES), tri=False)
        d.passer()
        couple = lambda t: (t["strategie"], t["horizon"])
        vus = {couple(t) for t in d.etat["trades"]}
        self.assertGreater(len(vus), 1)
        # Un couple qui trade sans tri devient perdant dans les tests : il doit disparaître.
        perdant = sorted(vus)[0]
        d.preuves_proteges = {(*c, "futures"): preuve(-.2 if c == perdant else .2) for c in vus}
        d.regler_auto(True, "futures", s, 1, ("rebond",), tri=True)  # les cases ne comptent plus
        for t in d.etat["trades"]:
            self.assertEqual(t["statut"], "annule" if couple(t) == perdant else "attente")
        for t in d.etat["trades"]:
            t["statut"] = "annule"
        n = len(d.etat["trades"])
        d.passer()
        self.assertEqual({couple(t) for t in d.etat["trades"][n:]}, vus - {perdant})
        self.assertEqual(set(d.etat["auto"]["scans"]), {h for _, h in vus - {perdant}})

    def test_tests_selon_la_securisation(self):
        d = self.demo
        d.preuves, d.preuves_proteges = {("repli", "long", "spot"): preuve(.2)}, {}
        auto = d.etat["auto"] | {"tri": True, "mode": "spot"}
        self.assertEqual(d._choix(auto), set())
        d.securiser(False)
        self.assertEqual(d._choix(auto), {("repli", "long")})
        self.assertFalse(Demo(Simulation(), d.fichier).etat["proteger"])  # réglage gardé

    def test_aucune_retenue(self):
        self.demo.preuves_proteges = {}
        self.demo.regler_auto(True, "spot", ["BTC"], 1)
        self.demo.passer()
        self.assertEqual(self.demo.etat["trades"], [])
        self.assertIn("attend", self.demo.erreur)

    def test_resume(self):
        self.demo.regler_auto(True, "spot", ["BTC"], 1, plateforme="okx")
        a = self.demo.resume()["auto"]
        self.assertEqual(a["plateforme"], "okx")
        self.assertTrue(a["tri"])
        self.assertEqual({m: len(c) for m, c in a["choix"].items()}, {"spot": 12, "futures": 12})


if __name__ == "__main__":
    unittest.main()
