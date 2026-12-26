import json
import tempfile
import unittest
from pathlib import Path

from analyse_crypto.backtest import Position
from analyse_crypto.strategies import STRATEGIES
from analyse_crypto.demo import Demo, plan_au_marche
from analyse_crypto.donnees import DUREES, HEURE, MINUTE, ErreurDonnees, Simulation
from analyse_crypto.indicateurs import Bougie
from analyse_crypto.service import lire_config

DEBUT = 1_800_000_000_000 // HEURE * HEURE
PLAN = {"entree_reference": 100, "stop": 95, "zone_entree": [98, 100],
        "objectifs": [{"prix": 110}, {"prix": 120}]}


class Marche:
    """Prix imposés, minute par minute : [(ouverture, haut, bas, clôture), ...]."""

    def __init__(self, minutes):
        self.minutes = [Bougie(DEBUT + i * MINUTE, *m, 1) for i, m in enumerate(minutes)]
        self.maintenant, self.lectures = DEBUT, []

    def depuis(self, symbole, unite, mode, debut, fin=None):
        self.lectures.append(unite)
        n = DUREES[unite] // MINUTE
        r = []
        for i in range(0, len(self.minutes) - n + 1, n):
            g = self.minutes[i:i + n]
            if g[0].temps >= debut and (not fin or g[0].temps <= fin) \
                    and g[-1].temps + MINUTE <= self.maintenant:
                r.append(Bougie(g[0].temps, g[0].ouverture, max(b.haut for b in g),
                                min(b.bas for b in g), g[-1].cloture, 1))
        return r[:1000]

    def prix(self, symbole, mode):
        return [b for b in self.minutes if b.temps < self.maintenant][-1].cloture

    def marches(self, symboles):
        return [{"symbole": s, "prix": self.prix(s, "spot")} for s in symboles]


class CompteDemo(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.TemporaryDirectory()
        self.fichier = Path(self.dossier.name) / "demo.json"

    def tearDown(self):
        self.dossier.cleanup()

    def compte(self, minutes, sens=1, plan=PLAN, risque=1, mode="spot", expire=DEBUT + 99 * HEURE):
        m = Marche(minutes)
        d = Demo(m, self.fichier, horloge=lambda: m.maintenant)
        t = d._creer("BTCUSDT", mode, "court", sens, plan, risque, True, "manuel", expire)
        d._enregistrer()
        return m, d, t

    def aller(self, m, d, minutes):
        m.maintenant = DEBUT + minutes * MINUTE
        d.passer()
        self.assertIsNone(d.erreur)

    def test_achat_gagnant(self):
        m, d, t = self.compte([(105, 105, 104, 104)] * 3 + [(101, 101, 99, 100), (100, 111, 100, 110),
                                                             (110, 121, 110, 120)])
        self.aller(m, d, 3)
        self.assertEqual(t["statut"], "attente")
        self.aller(m, d, 4)
        self.assertEqual((t["statut"], t["position"]["entree"]), ("ouvert", 100))
        self.aller(m, d, 5)
        self.assertEqual(t["atteintes"], 1)
        self.aller(m, d, 6)
        self.assertEqual((t["statut"], t["atteintes"]), ("ferme", 2))
        frais = 0.001
        attendu = t["quantite"] * (0.5 * (10 - frais * 210) + 0.5 * (20 - frais * 220))
        self.assertAlmostEqual(d.solde(), 1000 + attendu)
        self.assertAlmostEqual(d.resume()["valeur"], d.solde())

    def test_stop_coute_le_risque_choisi(self):
        for sens, plan, minutes in (
                (1, PLAN, [(100, 100, 100, 100)] * 2 + [(100, 100, 94, 95)]),
                (-1, {**PLAN, "stop": 105, "objectifs": [{"prix": 90}]},
                 [(100, 100, 100, 100)] * 2 + [(100, 106, 100, 105)])):
            m, d, t = self.compte(minutes, sens, plan, mode="futures")
            self.aller(m, d, 3)
            self.assertEqual((t["statut"], t["motif"]), ("ferme", "stop touché"))
            self.assertAlmostEqual(d.solde(), 990, delta=0.1)  # 1 %, plus le glissement
            self.fichier.unlink()

    def levier(self, minutes, levier, mise, sens=1, plan=PLAN):
        self.fichier.unlink(missing_ok=True)  # chaque cas part d'un compte neuf
        m = Marche(minutes)
        d = Demo(m, self.fichier, horloge=lambda: m.maintenant)
        t = d._creer("BTCUSDT", "futures", "court", sens, plan, 1, True, "manuel",
                     DEBUT + 99 * HEURE, levier, mise)
        self.aller(m, d, len(minutes))
        return d, t

    def test_levier_multiplie_gain_et_perte(self):
        gain = [(100, 100, 100, 100)] * 2 + [(100, 121, 100, 120)]
        perte = [(100, 100, 100, 100)] * 2 + [(100, 100, 94, 95)]
        for minutes in (gain, perte):
            resultats = []
            for x in (1, 5):
                d, t = self.levier(minutes, x, 100)
                self.assertAlmostEqual(t["marge"], 100)
                self.assertAlmostEqual(t["taille"], 100 * x)
                resultats.append(d.solde() - 1000)
            self.assertAlmostEqual(resultats[1], 5 * resultats[0])
        self.assertAlmostEqual(resultats[1], -25, delta=0.7)  # 5 % de baisse x 5, plus les frais

    def test_liquidation(self):
        for sens, plan, creux in ((1, PLAN, (100, 100, 97, 98)),
                                  (-1, {**PLAN, "stop": 105, "objectifs": [{"prix": 90}]},
                                   (100, 103, 100, 102))):
            d, t = self.levier([(100, 100, 100, 100)] * 2 + [creux], 50, 100, sens, plan)
            self.assertEqual((t["statut"], t["motif"]), ("ferme", "liquidé : mise perdue"))
            self.assertAlmostEqual(d.solde(), 900)
            r = d.resume()
            self.assertEqual((r["strategie"]["trades"], r["essais"]["trades"]), (0, 1))

    def test_perte_limitee_a_la_mise(self):
        """Chute brutale bien au-delà du stop : jamais plus que la mise."""
        d, t = self.levier([(100, 100, 100, 100)] * 2 + [(60, 60, 50, 55)], 10, 100)
        self.assertAlmostEqual(d.solde(), 900)

    def test_levier_sans_mise_garde_le_risque(self):
        for x in (2, 10):
            d, t = self.levier([(105, 105, 104, 104)], x, None)
            self.assertAlmostEqual(t["perte_au_stop"], 10)
            self.assertAlmostEqual(t["marge"], t["taille"] / x)

    def test_mise_trop_elevee(self):
        with self.assertRaisesRegex(ValueError, "Mise trop élevée"):
            self.levier([(105, 105, 104, 104)], 5, 1001)

    def test_plan_au_marche(self):
        c = lire_config()
        p = plan_au_marche(PLAN, 112, 1, c)
        self.assertAlmostEqual(p["entree_reference"], 112 * 1.0002)
        self.assertEqual([o["prix"] for o in p["objectifs"]], [120])  # 110 est déjà dépassé
        vente = {**PLAN, "stop": 105, "objectifs": [{"prix": 90}]}
        self.assertLess(plan_au_marche(vente, 100, -1, c)["entree_reference"], 100)
        for plan, prix, sens in ((PLAN, 94, 1), (PLAN, 121, 1), (vente, 106, -1), (vente, 89, -1)):
            with self.assertRaises(ValueError):
                plan_au_marche(plan, prix, sens, c)

    def test_ordre_au_marche(self):
        for mode in ("spot", "futures"):
            self.fichier.unlink(missing_ok=True)
            src = Simulation()
            d = Demo(src, self.fichier)
            sens = 1
            levier = 5 if mode == "futures" else None
            d.ordre("BTC", mode, "moyen", sens, 1, levier, None, True)
            t = d.etat["trades"][0]
            prix = src.prix("BTCUSDT", mode)
            self.assertEqual((t["statut"], t["valide"], t["marche"]), ("ouvert", False, True))
            self.assertAlmostEqual(t["position"]["entree"], prix * (1 + t["sens"] * 0.0002))
            self.assertLessEqual(t["perte_au_stop"], 10.0001)
            t2 = Demo(src, self.fichier).etat["trades"][0]  # relu après un redémarrage
            self.assertEqual(t2["position"], t["position"])
            perte = 1000 - d.resume()["valeur"]
            self.assertTrue(0 < perte < 2 * 0.002 * t["taille"])  # seulement les frais
            d.fermer(t["id"])
            r = d.resume()
            self.assertEqual((r["strategie"]["trades"], r["essais"]["trades"]), (0, 1))

    def test_ferme_pendant_l_absence(self):
        """Application fermée 5 jours : le stop touché entre-temps est retrouvé."""
        minutes = [(100, 100, 100, 100)] * (5 * 1440)
        minutes[4000] = (100, 100, 90, 100)
        m, d, _ = self.compte(minutes)
        self.aller(m, d, 10)
        d = Demo(m, self.fichier, horloge=lambda: m.maintenant)  # redémarrage
        self.aller(m, d, 5 * 1440)
        t = d.etat["trades"][0]
        self.assertEqual((t["statut"], t["motif"]), ("ferme", "stop touché"))
        self.assertLessEqual(abs(t["fin"] - (DEBUT + 4001 * MINUTE)), HEURE)
        self.assertIn("1h", m.lectures)

    def test_expiration(self):
        m, d, t = self.compte([(105, 105, 104, 104)] * 70 + [(99, 99, 99, 99)] * 5,
                              expire=DEBUT + HEURE)
        self.aller(m, d, 75)
        self.assertEqual((t["statut"], d.solde()), ("annule", 1000))

    def test_prix_anterieurs_ignores(self):
        """Une baisse survenue avant l'ordre ne doit pas le déclencher."""
        m = Marche([(90, 90, 90, 90)] * 5 + [(105, 105, 104, 104)] * 5)
        m.maintenant = DEBUT + 5 * MINUTE + 1000
        d = Demo(m, self.fichier, horloge=lambda: m.maintenant)
        t = d._creer("BTCUSDT", "spot", "court", 1, PLAN, 1, True, "manuel", DEBUT + HEURE)
        self.aller(m, d, 10)
        self.assertEqual(t["statut"], "attente")

    def test_fermer(self):
        m, d, t = self.compte([(100, 100, 100, 100)] * 2 + [(100, 104, 100, 104)])
        self.aller(m, d, 3)
        self.assertGreater(d.resume()["valeur"], 1000)
        d.fermer(t["id"])
        self.assertEqual(t["statut"], "ferme")
        self.assertAlmostEqual(d.solde() - 1000, t["quantite"] * (4 - 0.001 * 204))
        with self.assertRaises(ValueError):
            d.fermer(t["id"])

    def test_argent_disponible(self):
        serre = {**PLAN, "stop": 99.9}  # stop très proche : demanderait tout le capital
        m, d, t = self.compte([(105, 105, 104, 104)], plan=serre)
        self.assertAlmostEqual(t["marge"], 1000)
        with self.assertRaises(ValueError):
            d._creer("ETHUSDT", "spot", "court", 1, PLAN, 1, True, "manuel", DEBUT + HEURE)

    def test_gain_securise_trade(self):
        for s, plan in ((1, PLAN), (-1, {"entree_reference": 100, "stop": 105, "zone_entree": [100, 102],
                                         "objectifs": [{"prix": 90}, {"prix": 80}]})):
            for mode in ("spot", "futures") if s == 1 else ("futures",):
                self.fichier.unlink(missing_ok=True)
                m, d, t = self.compte([tuple(100 + s * x for x in b) for b in
                                       ((1, 1, 1, 1), (0, 0, 0, 0), (0, 7, 0, 6), (6, 6, 5, 5), (5, 5, -9, -9))]
                                      if s == 1 else
                                      [(99, 99, 99, 99), (100, 100, 100, 100), (100, 100, 93, 94),
                                       (94, 95, 94, 95), (95, 109, 95, 109)], s, plan, mode=mode)
                self.aller(m, d, 4)
                x = d.resume()["en_cours"][0]
                self.assertTrue(x["securise"])
                self.assertAlmostEqual(x["stop"], 100 + s * .3 * 7)
                self.aller(m, d, 5)
                f = d.resume()["fermes"][0]
                self.assertEqual(f["motif"], "gain sécurisé")
                self.assertGreater(f["gain"], 0)

    def test_ancien_compte_protege(self):
        m, d, t = self.compte([(100, 100, 100, 100)])
        del d.etat["proteger"]
        d._enregistrer()
        self.assertTrue(Demo(m, self.fichier).etat["proteger"])

    def test_memes_regles_que_le_backtest(self):
        minutes = [(100, 101, 99, 100), (100, 112, 98, 108), (108, 109, 93, 94)]
        m, d, t = self.compte([(100, 100, 100, 100)] + minutes)
        self.aller(m, d, 4)
        c = lire_config()
        p = Position({**PLAN, "perte_au_stop": 10}, Bougie(0, *minutes[0], 1), 1,
                     c["frais_pct"]["spot"] / 100, c["glissement_stop_pct"] / 100, 1000, proteger=True)
        p.suivre(Bougie(0, *minutes[0], 1), entree=True)
        for x in minutes[1:]:
            p.suivre(Bougie(0, *x, 1))
        self.assertAlmostEqual(d.resume()["fermes"][0]["r"], p.gain / p.perte_prevue)

    def test_strategie_automatique(self):
        src = Simulation()
        d = Demo(src, self.fichier)
        d.regler_auto(True, "futures", ["BTC", "ETH", "SOL", "LINK", "DOGE"], 1)
        d.passer()
        trades = d.etat["trades"]
        self.assertGreater(len(trades), 0)
        self.assertTrue(all(t["valide"] and t["origine"] == "auto" for t in trades))
        n = len(trades)
        d.passer()  # même bougie : rien de nouveau
        self.assertEqual(len(d.etat["trades"]), n)
        d.regler_auto(False, "futures", ["BTC"], 1)
        self.assertTrue(all(t["statut"] == "annule" for t in d.etat["trades"]))

    def test_part_du_capital(self):
        """En automatique, chaque trade engage la part choisie, quelle que soit la distance du stop."""
        d = Demo(None, self.fichier)

        def creer(symbole, mode, pourcent, plan=PLAN):
            return d._creer(symbole, mode, "court", 1, plan, 1, True, "auto", DEBUT + HEURE, pourcent=pourcent)
        large, serre = creer("A", "spot", 5), creer("B", "spot", 10, {**PLAN, "stop": 99.9})
        self.assertAlmostEqual(large["marge"], 50)
        self.assertAlmostEqual(large["taille"], 50)
        self.assertAlmostEqual(serre["marge"], 100)
        # Perte au stop de 5 % (prix 100, stop 95) plus les frais, sur 50 $ engagés.
        if PLAN["stop"] == 95 and PLAN["entree_reference"] == 100:
            self.assertAlmostEqual(large["perte_au_stop"], 50 * (.05 + .001 * 1.95))
        f = creer("C", "futures", 2)
        self.assertAlmostEqual(f["marge"], 20)
        self.assertAlmostEqual(f["taille"], 20 * f["levier"])
        self.assertLess(f["perte_au_stop"], f["marge"])
        self.assertFalse(f["liquide_avant_stop"])

    def test_part_petit_compte(self):
        d = Demo(None, self.fichier)
        creer = lambda s, p: d._creer(s, "spot", "court", 1, PLAN, 1, True, "auto", DEBUT + HEURE, pourcent=p)
        d.etat["capital_initial"] = 990
        self.assertAlmostEqual(creer("A", 1)["marge"], 10)  # 9,90 $ relevé au minimum de 10 $
        d.etat["capital_initial"] = 90
        with self.assertRaisesRegex(ValueError, "trop petit"):
            creer("B", 10)

    def test_part_argent_epuise(self):
        """Dix trades à 10 %, puis plus rien : jamais plus que l'argent du compte."""
        d = Demo(None, self.fichier)
        for i in range(10):
            d._creer(f"S{i}", "spot", "court", 1, PLAN, 1, True, "auto", DEBUT + HEURE, pourcent=10)
        self.assertAlmostEqual(d._disponible(), 0)
        with self.assertRaisesRegex(ValueError, "disponible"):
            d._creer("X", "spot", "court", 1, PLAN, 1, True, "auto", DEBUT + HEURE, pourcent=1)

    def test_part_reglee_et_gardee(self):
        d = Demo(Simulation(), self.fichier)
        d.regler_auto(True, "futures", ["BTC", "ETH", "SOL", "LINK", "DOGE"], 1, tuple(STRATEGIES), part=3)
        d.passer()
        self.assertGreater(len(d.etat["trades"]), 0)
        for t in d.etat["trades"]:
            self.assertAlmostEqual(t["marge"], 30)
        d.regler_auto(True, "futures", ["BTC"], 1)  # sans `part` : le réglage reste
        self.assertEqual(Demo(None, self.fichier).etat["auto"]["part"], 3)
        for faux in (0.5, 11, -1):
            with self.assertRaises(ValueError):
                d.regler_auto(True, "spot", ["BTC"], 1, part=faux)
        etat = json.loads(self.fichier.read_text())
        del etat["auto"]["part"]
        self.fichier.write_text(json.dumps(etat))
        self.assertEqual(Demo(None, self.fichier).etat["auto"]["part"], 5)  # ancien compte

    def test_coupure_reseau(self):
        class Panne(Simulation):
            def bougies(self, *a, **k):
                raise ErreurDonnees("panne")
        d = Demo(Panne(), self.fichier)
        d.regler_auto(True, "spot", ["BTC"], 1)
        d.passer()
        self.assertEqual((d.erreur, d.etat["auto"]["scans"]), ("panne", {}))  # sera retenté

    def test_fichier_abime_conserve(self):
        self.fichier.write_text("{abc")
        self.assertEqual(Demo(None, self.fichier).solde(), 1000)
        self.assertEqual(self.fichier.with_suffix(".abime.json").read_text(), "{abc")

    def test_reinitialiser(self):
        _, d, _ = self.compte([(100, 100, 100, 100)])
        d.reinitialiser(500)
        self.assertEqual((d.solde(), json.loads(self.fichier.read_text())["trades"]), (500, []))


class Achats(unittest.TestCase):
    setUp, tearDown, aller = CompteDemo.setUp, CompteDemo.tearDown, CompteDemo.aller

    def neuf(self, minutes):
        m = Marche(minutes)
        m.maintenant = DEBUT + MINUTE
        return m, Demo(m, self.fichier, horloge=lambda: m.maintenant)

    def test_achat_au_marche_puis_vente(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 120, 100, 120)])
        n = d.acheter("BTC", 200)
        a = d.etat["achats"][0]
        self.assertEqual(a["statut"], "detenu")
        self.assertAlmostEqual(a["prix_achat"], 100 * 1.0002)
        self.assertAlmostEqual(a["quantite"], 200 * .999 / 100.02)
        r = d.resume()
        self.assertAlmostEqual(r["disponible"], 800)
        self.assertAlmostEqual(r["valeur"], 800 + a["quantite"] * 100 * .999)
        m.maintenant += MINUTE
        d.vendre(n)
        gain = a["quantite"] * 120 * .9998 * .999 - 200
        self.assertAlmostEqual(a["gain"], gain)
        r = d.resume()
        self.assertAlmostEqual(r["valeur"], 1000 + gain)
        self.assertAlmostEqual(r["disponible"], 1000 + gain)
        self.assertAlmostEqual(r["courbe"][-1][1], 1000 + gain)
        self.assertEqual((r["achats"], len(r["vendus"])), ([], 1))
        with self.assertRaises(ValueError):
            d.vendre(n)

    def test_ordre_limite(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 101, 96, 97), (97, 98, 94, 96), (90, 91, 89, 90)])
        d.acheter("BTC", 100, 95)
        d.acheter("BTC", 100, 92)
        a, b = d.etat["achats"]
        self.assertEqual((a["statut"], d.resume()["disponible"]), ("attente", 800))
        self.aller(m, d, 2)
        self.assertEqual(a["statut"], "attente")
        self.aller(m, d, 3)
        self.assertEqual((a["statut"], a["prix_achat"], b["statut"]), ("detenu", 95, "attente"))
        self.aller(m, d, 4)
        self.assertEqual(b["prix_achat"], 90)  # le marché a sauté sous la limite : meilleur prix
        relu = Demo(m, self.fichier, horloge=lambda: m.maintenant)
        self.assertEqual(relu.etat["achats"], d.etat["achats"])

    def test_limite_au_dessus_du_prix(self):
        _, d = self.neuf([(100, 100, 100, 100)])
        d.acheter("BTC", 100, 150)
        d.acheter("BTC", 100, 100)
        self.assertAlmostEqual(d.etat["achats"][0]["prix_achat"], 100.02)
        self.assertEqual(d.etat["achats"][1]["prix_achat"], 100)  # jamais plus cher que la limite

    def test_annuler_et_argent_insuffisant(self):
        _, d = self.neuf([(100, 100, 100, 100)])
        n = d.acheter("BTC", 700, 90)
        with self.assertRaises(ValueError):
            d.acheter("BTC", 301)
        d.vendre(n)
        self.assertEqual((d.resume()["disponible"], d.resume()["valeur"]), (1000, 1000))
        d.acheter("BTC", 1000)
        self.assertAlmostEqual(d.resume()["disponible"], 0)

    def test_stop_limite_achat(self):
        # (stop 105, limite 106) : touché dans la bougie ; saut au-dessus de la limite, puis retour
        m, d = self.neuf([(100, 100, 100, 100), (100, 104, 99, 104), (104, 107, 103, 107)])
        d.acheter("BTC", 100, 106, stop=105)
        a = d.etat["achats"][0]
        self.aller(m, d, 2)
        self.assertEqual((a["statut"], d.resume()["disponible"]), ("attente", 900))
        self.aller(m, d, 3)
        self.assertEqual(a["statut"], "detenu")
        self.assertAlmostEqual(a["prix_achat"], 105 * 1.0002)

    def test_stop_limite_achat_avec_saut(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 100, 100, 100), (110, 112, 108, 111), (111, 111, 105.5, 107)])
        d.acheter("BTC", 100, 106, stop=105)
        a = d.etat["achats"][0]
        self.aller(m, d, 3)
        self.assertEqual((a["statut"], a["declenche"]), ("attente", True))
        self.aller(m, d, 4)
        self.assertEqual((a["statut"], a["prix_achat"]), ("detenu", 106))

    def test_vente_limite(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 109, 90, 100), (100, 111, 100, 111)])
        n = d.acheter("BTC", 100)
        d.vendre(n, limite=110)
        a = d.etat["achats"][0]
        with self.assertRaises(ValueError):
            d.vendre(n, limite=120)
        self.aller(m, d, 2)
        self.assertEqual(a["statut"], "detenu")
        self.aller(m, d, 3)
        self.assertEqual((a["statut"], a["prix_vente"]), ("vendu", 110))
        self.assertAlmostEqual(d.resume()["valeur"], 900 + a["quantite"] * 110 * .999)

    def test_stop_limite_vente(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 100, 100, 100), (100, 101, 94, 94)])
        d.vendre(d.acheter("BTC", 100), limite=94, stop=95)
        self.aller(m, d, 3)
        a = d.etat["achats"][0]
        self.assertAlmostEqual(a["prix_vente"], 95 * .9998)
        self.assertLess(a["gain"], -5)

    def test_stop_limite_vente_avec_saut(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 100, 100, 100), (90, 92, 88, 91), (91, 91, 80, 85), (85, 96, 85, 96)])
        n = d.acheter("BTC", 100)
        d.vendre(n, limite=94, stop=95)
        a = d.etat["achats"][0]
        self.aller(m, d, 4)
        self.assertEqual(a["statut"], "detenu")  # sous la limite : pas vendu
        self.aller(m, d, 5)
        self.assertEqual((a["statut"], a["prix_vente"]), ("vendu", 94))

    def test_ordres_mal_places(self):
        _, d = self.neuf([(100, 100, 100, 100)])
        for limite, stop in ((96, 95), (104, 105), (None, 105)):
            with self.assertRaises(ValueError):
                d.acheter("BTC", 100, limite, stop=stop)
        n = d.acheter("BTC", 100)
        for limite, stop in ((104, 105), (96, 95), (None, 95)):
            with self.assertRaises(ValueError):
                d.vendre(n, limite, stop)
        d.vendre(n, limite=94, stop=95)
        d.annuler_vente(n)
        with self.assertRaises(ValueError):
            d.annuler_vente(n)
        self.assertIsNone(d.etat["achats"][0]["vente"])
        d.vendre(n, limite=50)  # sous le prix : vendu tout de suite, au prix du marché
        self.assertAlmostEqual(d.etat["achats"][0]["prix_vente"], 99.98)
        n = d.acheter("BTC", 100, 90)
        with self.assertRaises(ValueError):
            d.vendre(n, limite=120)

    def suite(self, sl, tp, *bougies, **achat):
        plat = (100, 100, 100, 100)
        self.fichier.unlink(missing_ok=True)  # un compte neuf à chaque essai
        m, d = self.neuf([plat, plat, *bougies])
        d.acheter("BTC", 100, sl=sl, tp=tp, **achat)
        self.aller(m, d, 2 + len(bougies))
        return d, d.etat["achats"][0]

    def test_stop_loss(self):
        _, a = self.suite(95, 110, (100, 104, 96, 97))  # monte puis retombe dans la même minute
        self.assertEqual(a["motif"], "gain sécurisé")
        self.assertGreater(a["gain"], 0)
        d, a = self.suite(95, 110, (100, 101, 96, 97), (97, 97, 94, 96))
        self.assertEqual((a["statut"], a["motif"]), ("vendu", "stop loss touché"))
        self.assertAlmostEqual(a["prix_vente"], 95 * .9998)
        self.assertAlmostEqual(d.resume()["valeur"], 900 + a["quantite"] * 95 * .9998 * .999)
        _, a = self.suite(95, 110, (90, 92, 89, 91))  # saut : vendu quand même, plus bas
        self.assertAlmostEqual(a["prix_vente"], 90 * .9998)

    def test_gain_securise_achat(self):
        monte, chute = (100, 106, 100, 105), (105, 105, 90, 91)
        _, a = self.suite(95, 120, monte, chute)  # risque 5, meilleur gain 6
        self.assertEqual(a["motif"], "gain sécurisé")
        self.assertAlmostEqual(a["prix_vente"], (a["prix_achat"] + .3 * (106 - a["prix_achat"])) * .9998)
        self.assertGreater(a["gain"], 0)
        # Le stop suit la hausse et ne redescend jamais.
        d, a = self.suite(95, None, monte, (105, 140, 105, 130), (130, 131, 115, 120))
        self.assertEqual(a["statut"], "detenu")
        self.assertAlmostEqual(a["vente"]["sl"], a["prix_achat"] + .3 * (140 - a["prix_achat"]))
        # Gain trop petit : rien ne bouge. Sans stop loss : pas de protection.
        _, a = self.suite(95, None, (100, 101.9, 100, 101))
        self.assertEqual(a["vente"]["sl"], 95)
        # Sans stop loss, sans rien, ou avec un stop loss lointain : protégé dès +2 %.
        for sl, tp in ((None, 120), (None, None), (50, None)):
            _, a = self.suite(sl, tp, (100, 102.5, 100, 102.4), chute)
            self.assertEqual(a["motif"], "gain sécurisé", (sl, tp))
            self.assertGreater(a["gain"], 0)
        # Achat d'avant la mise à jour, sans aucun suivi : protégé lui aussi.
        plat = (100, 100, 100, 100)
        self.fichier.unlink()
        m, d = self.neuf([plat, plat, plat, plat, (100, 103, 100, 103), chute])
        d.acheter("BTC", 100)
        d.etat["achats"][0]["vente"] = None
        self.aller(m, d, 3)
        self.aller(m, d, 6)
        self.assertGreater(d.etat["achats"][0]["gain"], 0)

    def test_position_en_gain_ne_finit_pas_en_perte(self):
        """Prix au hasard, sans saut entre deux minutes : dès +2 %, le résultat est toujours positif."""
        import random
        alea, vus = random.Random(7), 0
        for _ in range(150):
            p, bougies = 100, []
            for _ in range(60):
                chemin = [p]
                for _ in range(4):
                    chemin.append(chemin[-1] * (1 + alea.gauss(0, .006)))
                bougies.append((p, max(chemin), min(chemin), chemin[-1]))
                p = chemin[-1]
            _, a = self.suite(alea.choice([None, 90, 97]), None, *bougies)
            if a["vente"] and a["vente"].get("securise"):
                vus += 1
                self.assertGreater(a["vente"]["sl"], a["prix_achat"])
                if a["statut"] == "vendu":
                    self.assertGreater(a["gain"], 0)
        self.assertGreater(vus, 50)

    def test_gain_deja_perdu_pas_de_vente_fictive(self):
        """Position redescendue avant la mise à jour : aucune vente à l'ancien prix, protégée si elle remonte."""
        plat, bas = (100, 100, 100, 100), (98, 98.5, 97, 98)
        m, d = self.neuf([plat, plat, plat, bas, bas, (98, 103, 98, 102.5), (102, 102, 99, 99)])
        d.acheter("BTC", 100)
        d.etat["achats"][0]["vente"] = d._garde(0, d.etat["achats"][0]["suivi"]) | {"pic": 5, "risque": None}
        self.aller(m, d, 5)
        self.assertEqual(d.etat["achats"][0]["statut"], "detenu")
        self.assertIsNone(d.etat["achats"][0]["vente"]["sl"])
        self.aller(m, d, 7)
        self.assertGreater(d.etat["achats"][0]["gain"], 0)

    def test_ordre_de_vente_protege_aussi(self):
        plat = (100, 100, 100, 100)
        for limite, stop in ((110, None), (89, 90)):
            for suite, motif in (((102, 102, 95, 95), "gain sécurisé"), ((103, 111, 103, 110), "take profit touché")):
                if stop and motif != "gain sécurisé":
                    continue
                self.fichier.unlink(missing_ok=True)
                m, d = self.neuf([plat, plat, plat, (100, 103, 100, 103), suite])
                d.acheter("BTC", 100)
                d.vendre(1, limite, stop)
                self.aller(m, d, 5)
                a = d.etat["achats"][0]
                self.assertEqual(a["motif"], motif, (limite, stop))
                self.assertGreater(a["gain"], 0)

    def test_laisser_grandir(self):
        plat, chute = (100, 100, 100, 100), (102, 102, 97, 97)
        # (stop loss, plus haut, protégé ?) : risque de 5 $ environ, ou +5 % sans stop loss.
        for sl, haut, protege in ((95, 103, False), (95, 107, True), (None, 104, False), (None, 106, True)):
            self.fichier.unlink(missing_ok=True)
            m, d = self.neuf([plat, plat, plat, (100, haut, 100, haut), chute])
            d.securiser(True, True)
            d.acheter("BTC", 100, sl=sl)
            self.aller(m, d, 5)
            a = d.etat["achats"][0]
            self.assertEqual(a["motif"] == "gain sécurisé", protege, (sl, haut))
            self.assertTrue(json.loads(self.fichier.read_text())["attendre"])
        d.securiser(True)  # la case seule ne change pas le choix
        self.assertTrue(d.etat["attendre"])
        self.assertIs(d._preuves(), d.preuves_grandir)
        d.securiser(True, False)
        self.assertIs(d._preuves(), d.preuves_proteges)

    def test_securisation_coupee(self):
        m, d = self.neuf([(100, 100, 100, 100)] * 2 + [(100, 106, 100, 105), (105, 105, 90, 91)])
        d.securiser(False)
        d.acheter("BTC", 100, sl=95, tp=120)
        self.aller(m, d, 4)
        self.assertEqual(d.etat["achats"][0]["motif"], "stop loss touché")

    def test_take_profit(self):
        _, a = self.suite(95, 110, (100, 111, 99, 105))
        self.assertEqual((a["prix_vente"], a["motif"]), (110, "take profit touché"))
        _, a = self.suite(None, 110, (100, 101, 50, 60), (115, 116, 90, 95))
        self.assertEqual(a["prix_vente"], 115)
        _, a = self.suite(95, None, (100, 500, 96, 400))
        self.assertEqual(a["statut"], "detenu")

    def test_sl_et_tp_dans_la_meme_bougie(self):
        _, a = self.suite(95, 110, (100, 120, 90, 100))
        self.assertEqual(a["motif"], "stop loss touché")

    def test_sltp_apres_un_buy_limit(self):
        # Achat à 98, puis stop loss dans la même bougie ; le haut de cette bougie ne compte pas.
        _, a = self.suite(95, 110, (100, 111, 97, 100), (100, 111, 99, 111), limite=98)
        self.assertEqual((a["prix_achat"], a["prix_vente"]), (98, 110))
        self.assertEqual(a["fin"], DEBUT + 4 * MINUTE)
        _, a = self.suite(95, 110, (100, 111, 94, 100), limite=98)
        self.assertEqual((a["prix_achat"], a["motif"]), (98, "stop loss touché"))

    def test_proteger(self):
        m, d = self.neuf([(100, 100, 100, 100)] * 2 + [(100, 100, 94, 95), (95, 96, 91, 92)])
        n = d.acheter("BTC", 100)
        for sl, tp in ((None, None), (100, None), (101, 110), (95, 100), (95, 99)):
            with self.assertRaises(ValueError):
                d.proteger(n, sl, tp)
        d.proteger(n, 95, 110)
        d.proteger(n, 92, 120)  # modifiable
        self.aller(m, d, 3)
        a = d.etat["achats"][0]
        self.assertEqual(a["statut"], "detenu")
        d.annuler_vente(n)
        self.aller(m, d, 4)
        self.assertEqual(a["statut"], "detenu")
        d.proteger(n, 80)
        d.vendre(n, limite=130)  # un autre ordre remplace la protection
        self.assertEqual((a["vente"]["limite"], d._est_sltp(a["vente"])), (130, False))
        with self.assertRaises(ValueError):
            d.proteger(n, 80)
        d.vendre(n)
        self.assertEqual(a["motif"], "vendu à la main")

    def test_sltp_mal_places_a_l_achat(self):
        _, d = self.neuf([(100, 100, 100, 100)])
        for o in ({"sl": 100}, {"tp": 100}, {"sl": 96, "limite": 95}, {"tp": 94, "limite": 95},
                  {"sl": 105, "limite": 106, "stop": 105}, {"tp": 106, "limite": 106, "stop": 105}):
            with self.assertRaises(ValueError, msg=o):
                d.acheter("BTC", 100, **o)
        self.assertEqual(d.etat["achats"], [])
        d.acheter("BTC", 100, 95, sl=90, tp=99)  # au-dessus du prix d'achat : valable
        with self.assertRaises(ValueError):
            d.proteger(1, 90)

    def test_achat_de_la_version_1_23(self):
        m, d = self.neuf([(100, 100, 100, 100), (100, 100, 100, 100), (100, 100, 89, 90)])
        d.acheter("BTC", 100, 90)
        d.acheter("BTC", 100)
        for a in d.etat["achats"]:
            del a["stop"], a["vente"], a["sl"], a["tp"], a["motif"]
        d._enregistrer()
        d = Demo(m, self.fichier, horloge=lambda: m.maintenant)
        self.aller(m, d, 3)
        self.assertEqual([a["statut"] for a in d.resume()["achats"]], ["detenu", "detenu"])

    def test_ancien_fichier(self):
        _, d = self.neuf([(100, 100, 100, 100)])
        del d.etat["achats"]
        d._enregistrer()
        _, d = self.neuf([(100, 100, 100, 100)])
        self.assertEqual(d.resume()["achats"], [])


if __name__ == "__main__":
    unittest.main()
