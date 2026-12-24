import json
import re
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from analyse_crypto import copie
from analyse_crypto.demo import Demo
from analyse_crypto.donnees import Simulation
from analyse_crypto.telephone import Telephone
from analyse_crypto.web import creer_serveur


class AccesTelephone(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dossier = Path(t.name)
        self.demo = Demo(Simulation(), self.dossier / "demo.json")
        self.tel = self.nouveau()
        self.addCleanup(lambda: self.tel.activer(False))

    def nouveau(self):
        t = Telephone(self.dossier / "telephone.json", lambda port, code: creer_serveur(
            Simulation(), "127.0.0.1", port, self.demo, code=code), port=0)
        return t

    def lire(self, chemin, cookie=None, corps=None):
        entetes = {"X-Analyse-Crypto": "1"} if corps else {}
        if cookie:
            entetes["Cookie"] = cookie
        r = urllib.request.Request(
            f"http://127.0.0.1:{self.tel.serveur.server_port}{chemin}", corps, entetes)
        try:
            r = urllib.request.urlopen(r, timeout=5)
        except urllib.error.HTTPError as e:
            r = e
        with r:
            return r.status, r.headers.get("Set-Cookie"), r.read()

    def test_code_exige_partout(self):
        self.assertIsNone(self.tel.serveur)  # désactivé par défaut
        self.tel.activer(True)
        for chemin in ("/", "/?c=faux", "/?c=", "/?c=%C3%A9", "/api/demo", "/api/identite", "/icone.svg"):
            statut, cookie, _ = self.lire(chemin)
            self.assertEqual((statut, cookie), (403, None), chemin)
        d = json.dumps({"action": "reinitialiser", "capital": "5000"}).encode()
        self.assertEqual(self.lire("/api/demo", "code=faux", d)[0], 403)
        self.assertEqual(self.demo.solde(), 1000)
        statut, cookie, _ = self.lire("/?c=" + self.tel.code)
        self.assertEqual(statut, 200)
        cookie = cookie.split(";")[0]
        self.assertEqual(self.lire("/api/demo", cookie)[0], 200)
        self.assertEqual(self.lire("/api/demo", cookie, d)[0], 200)
        self.assertEqual(self.demo.solde(), 5000)  # même compte que sur l'ordinateur
        # Le téléphone ne peut pas modifier l'accès lui-même.
        self.assertEqual(self.lire("/api/telephone", cookie, b'{"actif": false}')[0], 400)
        ancien = cookie
        self.tel.activer(True, nouveau_code=True)
        self.assertEqual(self.lire("/api/demo", ancien)[0], 403)

    def test_reglage_garde(self):
        self.tel.activer(True)
        code = self.tel.code
        self.tel.activer(False)
        self.assertIsNone(self.tel.serveur)
        self.assertFalse(self.nouveau().voulu)
        self.tel.activer(True)
        autre = self.nouveau()
        self.assertEqual((autre.code, autre.voulu), (code, True))

    def test_copie_du_compte(self):
        self.demo.acheter("BTC", 100, sl=1)
        self.demo.acheter("ETH", 50, limite=1)
        self.demo.etat["auto"]["actif"] = True
        self.tel.activer(True)
        self.assertEqual(self.lire("/t")[0], 403)
        self.assertEqual(self.lire("/t?c=faux")[0], 403)
        statut, cookie, corps = self.lire("/t?c=" + self.tel.code)
        self.assertEqual((statut, cookie), (200, None))
        texte = corps.decode()
        self.assertIn("1 crypto achetée, 1 ordre en attente", texte)
        lien = re.search(r'id="lien" href="([^"]+)"', texte)[1]
        self.assertTrue(lien.startswith("https://wendkuni61-eng.github.io/analyse-crypto/#compte="))
        code = re.search(r'aria-label="Code à copier">([^<]+)<', texte)[1]
        attendu = json.loads(json.dumps(self.demo.etat))
        attendu["auto"]["actif"] = False
        self.assertEqual(copie.deballer(lien), attendu)
        self.assertEqual(copie.deballer(f" {code[:30]}\n{code[30:]} "), attendu)
        self.assertTrue(self.demo.etat["auto"]["actif"])  # le compte du PC n'a pas changé
        for abime in ("", "bonjour", code[:-9], code[:40] + "AAAA" + code[44:], None):
            with self.assertRaises(ValueError, msg=abime):
                copie.deballer(abime)

    def test_copie_piegee_refusee(self):
        self.demo.acheter("BTC", 100)

        def piege(changer):
            e = json.loads(json.dumps(self.demo.etat))
            changer(e)
            with self.assertRaises(ValueError):
                copie.deballer(copie.emballer(e))
        piege(lambda e: e["achats"][0].update(symbole="<img src=x>"))
        piege(lambda e: e["achats"][0].update(motif="<b>"))
        piege(lambda e: e["achats"][0].update(montant="100"))
        piege(lambda e: e["achats"][0].update(montant=float("inf")))
        piege(lambda e: e["achats"][0].update(plateforme="ailleurs"))
        piege(lambda e: e["achats"][0].pop("suivi"))
        piege(lambda e: e.update(trades=[1]))
        piege(lambda e: e.pop("achats"))


if __name__ == "__main__":
    unittest.main()
