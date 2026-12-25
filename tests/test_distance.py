"""Surveillance à distance : python3 -m unittest tests.test_distance (demande distance/requirements.txt)"""
import io
import json
import secrets
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "distance"))
try:
    import veille
except ImportError as e:
    raise unittest.SkipTest(str(e))
from analyse_crypto.donnees import Bougie

T = 1_800_000_000_000
MIN = 60_000


class Source:
    def __init__(self):
        self.cours, self.barres = 100, []

    def prix(self, s, mode):
        return self.cours

    def bougies(self, s, unite, mode, limite):
        return self.barres


class Distance(unittest.TestCase):
    def setUp(self):
        self.cle = secrets.token_bytes(32)
        self.code = {"abonnement": {"endpoint": "https://x/1"}, "cle": veille.b64(self.cle),
                     "sujet": "ac-test", "vapid": "v", "site": "https://x/"}
        self.reglages = {"maj": 1, "actif": False, "modes": ["spot"], "strategies": ["cassure"],
                         "horizons": ["long"], "pf": "binance", "symboles": ["ETHUSDT"],
                         "prix": [{"id": "a", "s": "BTCUSDT", "pf": "binance", "mode": "spot",
                                   "cible": 110, "sens": 1, "date": T}]}
        self.source, self.etat, self.envois = Source(), {}, []
        self.lignes = lambda r, passe=None: self.scan
        self.patchs = [mock.patch.object(veille, "source_de", lambda s, pf: s),
                       mock.patch.object(veille, "lire_reglages", lambda c, a: self.reglages),
                       mock.patch.object(veille.web, "lectures",
                                         lambda *a: lambda: {"resultats": self.scan})]
        for p in self.patchs:
            p.start()
            self.addCleanup(p.stop)
        self.scan = []

    def passer(self, minutes):
        self.envois.clear()
        self.resume = veille.passer(self.code, self.etat, self.source, T + minutes * MIN,
                                    lambda c, m: self.envois.append(m) or True)
        # L'état doit survivre au chiffrement entre deux passages.
        self.etat = veille.dechiffrer(veille.chiffrer(self.etat, self.cle), self.cle)
        return [m["titre"] for m in self.envois]

    def barre(self, minutes, haut, bas=99):
        return Bougie(T + minutes * MIN, 100, haut, bas, 100, 1)

    def test_prix_meme_entre_deux_passages(self):
        self.source.barres = [self.barre(-5, 120)]  # avant la création de l'alerte
        self.assertEqual(self.passer(1), ["Alertes à distance activées"])
        self.source.barres += [self.barre(4, 111)]  # touché puis reparti
        self.assertEqual(self.passer(10), ["BTC a atteint 110,000"])
        self.assertEqual(self.passer(20), [])
        self.assertNotIn("BTC", self.resume)  # le journal est public

    def test_prix_a_la_baisse(self):
        self.reglages["prix"][0].update(cible=90, sens=-1)
        self.passer(1)
        self.source.barres = [self.barre(5, 101, 89)]
        self.assertEqual(len(self.passer(10)), 1)

    def signal(self, decision="achat (long)", distance=-3):
        self.scan = [{"strategie": "cassure", "horizon": "long", "decision": decision,
                      **({"zone_entree": [95, 100], "stop": 90, "objectif": 120,
                          "distance_pct": distance} if decision != "pas de trade" else {})}]

    def test_signaux(self):
        self.reglages.update(actif=True, prix=[])
        self.signal()
        self.assertEqual(self.passer(0), ["Alertes à distance activées"])  # déjà annoncé par l'appli
        self.signal("pas de trade")
        self.passer(10)
        self.signal()
        self.assertEqual(self.passer(20), [])  # revenu trop vite
        self.signal(distance=0)
        self.assertEqual(self.passer(30), ["ETH : le prix est à l'entrée"])
        self.assertEqual(self.passer(40), [])
        self.signal("pas de trade")
        self.passer(50)
        self.signal()
        self.assertEqual(self.passer(300), ["ETH : achat possible"])
        self.signal("vente (short)")
        self.assertEqual(self.passer(310), ["ETH : vente possible"])

    def test_arret_et_nouvel_abonnement(self):
        self.passer(0)
        self.code["abonnement"] = {"endpoint": "https://x/2"}
        self.assertEqual(self.passer(10), ["Alertes à distance activées"])
        self.reglages = {"maj": 2, "arret": True}
        self.assertEqual(self.passer(20), [])

    def test_reglages_chiffres(self):
        for p in self.patchs:
            p.stop()
        self.addCleanup(lambda: [p.start() for p in self.patchs])
        ligne = lambda o, cle: json.dumps({"event": "message", "message": veille.chiffrer(o, cle)})
        texte = "\n".join(['{"event":"open"}', ligne({"maj": 5}, self.cle), ligne({"maj": 3}, self.cle),
                           ligne({"maj": 9}, secrets.token_bytes(32)), '{"event":"message","message":"zz"}'])
        with mock.patch("urllib.request.urlopen", lambda *a, **k: io.BytesIO(texte.encode())):
            self.assertEqual(veille.lire_reglages(self.code, None), {"maj": 5})
            self.assertEqual(veille.lire_reglages(self.code, {"maj": 7}), {"maj": 7})
        with mock.patch("urllib.request.urlopen", side_effect=OSError), redirect_stdout(io.StringIO()):
            self.assertEqual(veille.lire_reglages(self.code, {"maj": 7}), {"maj": 7})

    def test_reglages_pas_encore_recus(self):
        """Le relais a oublié les réglages : la surveillance reprend dès que le téléphone les renvoie."""
        bons, self.reglages = self.reglages, None
        self.assertEqual(self.passer(1), ["Alertes à distance activées"])
        self.assertIn("pas encore reçus", self.resume)
        self.reglages = bons
        self.passer(11)
        self.assertIn("1 alertes de prix", self.resume)

    def test_attentes(self):
        """La première analyse est muette, puis chaque nouveauté est envoyée une seule fois."""
        self.reglages["attentes"] = [{"s": "SOLUSDT", "pf": "okx", "mode": "spot"}]
        demandes, cles = [], []

        def lectures(source, preuves, chemin, parametres):
            demandes.append((chemin, parametres))
            neuves = [c for c in cles if c not in parametres["connus"].split(",")]
            return lambda: {"cles": list(cles), "messages": [
                {"titre": f"SOL : {c}", "texte": "t", "x": {"s": "SOLUSDT"}} for c in neuves]}
        with mock.patch.object(veille.web, "lectures", lectures):
            cles[:] = ["z|1|repli|long"]
            self.assertEqual(self.passer(1), ["Alertes à distance activées"])
            self.assertEqual(demandes[0][0], "/api/complet")
            cles.append("s|1|repli|long")
            self.assertEqual(self.passer(11), ["SOL : s|1|repli|long"])
            self.assertEqual(self.passer(21), [])
        self.assertIn("1 attentes", self.resume)


if __name__ == "__main__":
    unittest.main()
