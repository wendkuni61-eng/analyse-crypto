import copy
import json
import random
import tempfile
import unittest
from pathlib import Path

from analyse_crypto import copie
from analyse_crypto.demo import Demo
from analyse_crypto.donnees import MINUTE, Simulation
from analyse_crypto.synchro import BUDGET, PART, Synchro, chiffrer, dechiffrer
from analyse_crypto.web import agir_demo


class Relais:
    """ntfy imaginaire."""

    def __init__(self):
        self.messages, self.statut = [], 200

    def lire(self, adresse):
        depuis = adresse.split("since=")[1]
        ids = [m["id"] for m in self.messages]
        debut = ids.index(depuis) + 1 if depuis in ids else 0
        return self.statut, "\n".join(json.dumps(m) for m in self.messages[debut:])

    def ecrire(self, corps, temps):
        assert len(corps) <= 4096
        self.messages.append({"id": f"m{len(self.messages)}", "event": "message", "time": temps // 1000, "message": corps})


class Synchronisation(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dossier, self.relais, self.t = Path(d.name), Relais(), 1_800_000_000_000
        self.pc, self.tel = self.appareil("pc"), self.appareil("tel")
        code = copie.emballer(self.pc.demo.etat) + self.pc.invitation()
        self.tel.demo.etat = copie.deballer(code)
        self.tel.relier(*copie.invitation(code))

    def appareil(self, nom):
        (self.dossier / nom).mkdir(exist_ok=True)
        return Synchro(Demo(Simulation(), self.dossier / nom / "demo.json", horloge=lambda: self.t),
                       self.dossier / nom / "synchro.json")

    def tour(self, s):
        self.t += 1000
        s.recevoir(*self.relais.lire(s.adresse()))
        envoi = s.a_envoyer()
        if envoi:
            for m in envoi[1]:
                self.relais.ecrire(m, self.t)
            s.envoyee(200)

    def tours(self):
        for _ in range(3):
            self.tour(self.pc)
            self.tour(self.tel)

    def acheter(self, s, symbole, montant=100):
        self.t += 1000
        agir_demo(s.demo, {"action": "acheter", "symbole": symbole, "montant": str(montant), "type": "marche"})

    def pareils(self, attendus):
        for s in (self.pc, self.tel):
            self.assertEqual(sorted(a["symbole"] for a in s.demo.etat["achats"]), sorted(x + "USDT" for x in attendus))
        self.assertEqual(self.pc.demo.etat["versions"][-1], self.tel.demo.etat["versions"][-1])

    def test_dans_les_deux_sens(self):
        self.acheter(self.pc, "BTC")
        self.tours()
        self.pareils(["BTC"])
        self.acheter(self.tel, "ETH")
        self.tours()
        self.pareils(["BTC", "ETH"])
        agir_demo(self.tel.demo, {"action": "vendre", "id": 1, "type": "marche"})
        self.tours()
        self.assertEqual([a["statut"] for a in self.pc.demo.etat["achats"]], ["vendu", "detenu"])
        n = len(self.relais.messages)
        self.tours()
        self.assertEqual(len(self.relais.messages), n)  # rien de neuf : rien d'envoyé
        self.assertIsNotNone(self.pc.resume()["recu"])

    def test_chacun_de_son_cote(self):
        self.acheter(self.pc, "SOL")
        self.tours()
        self.acheter(self.pc, "BTC")
        self.acheter(self.tel, "ETH")
        agir_demo(self.tel.demo, {"action": "vendre", "id": 1, "type": "marche"})
        self.acheter(self.pc, "BNB")
        self.tours()
        self.pareils(["SOL", "BTC", "ETH", "BNB"])
        for s in (self.pc, self.tel):
            e = s.demo.etat
            self.assertEqual(len({a["id"] for a in e["achats"]}), 4)
            self.assertEqual(max(a["id"] for a in e["achats"]), e["numero"])
            self.assertEqual([a["statut"] for a in e["achats"] if a["symbole"] == "SOLUSDT"], ["vendu"])

    def test_hasard(self):
        alea = random.Random(4)
        noms = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "LINK"]
        faits = []
        for _ in range(40):
            s = alea.choice((self.pc, self.tel))
            if alea.random() < .4:
                faits.append(alea.choice(noms))
                self.acheter(s, faits[-1], 10)
            else:
                self.tour(s)
        self.tours()
        self.pareils(faits)

    def test_recommencer_a_zero(self):
        self.acheter(self.pc, "BTC")
        self.tours()
        self.t += 1000
        agir_demo(self.pc.demo, {"action": "reinitialiser", "capital": "5000"})
        self.tours()
        self.pareils([])
        self.assertEqual(self.tel.demo.solde(), 5000)

    def test_automatique_sur_un_seul(self):
        def regler(s, actif):
            self.t += 1000
            agir_demo(s.demo, {"action": "auto", "actif": actif, "mode": "spot", "symboles": ["BTC"], "risque": "1",
                               "strategies": ["repli"]})
        auto = lambda s: (s.demo.etat["auto"]["actif"], s.demo.etat["auto"]["ailleurs"])
        regler(self.pc, True)
        self.tours()
        self.assertEqual((auto(self.pc), auto(self.tel)), ((True, False), (False, True)))
        self.acheter(self.tel, "ETH")
        self.tours()
        self.assertEqual((auto(self.pc), auto(self.tel)), ((True, False), (False, True)))
        regler(self.tel, True)
        self.tours()
        self.assertEqual((auto(self.pc), auto(self.tel)), ((False, True), (True, False)))
        regler(self.tel, False)
        self.tours()
        self.assertEqual((auto(self.pc), auto(self.tel)), ((False, False), (False, False)))

    def test_suivi_des_prix(self):
        self.acheter(self.pc, "BTC")
        self.tours()
        a, b = self.pc.demo.etat["achats"][0], self.tel.demo.etat["achats"][0]
        a.update(statut="vendu", suivi=a["suivi"] + 5 * MINUTE, prix_vente=1, fin=self.t)
        self.tours()
        self.assertEqual(self.tel.demo.etat["achats"][0]["statut"], "vendu")
        self.assertEqual(b["statut"], "detenu")

    def test_relais_trop_vieux_puis_rappel(self):
        self.tours()
        self.acheter(self.pc, "BTC")
        self.tour(self.pc)
        self.relais.messages.clear()  # oubliés avant que le téléphone ne lise
        self.t += 7 * 3600 * 1000
        self.tours()
        self.pareils(["BTC"])

    def test_messages_etrangers_et_lot_incomplet(self):
        alea = random.Random(1)
        self.acheter(self.pc, "BTC")
        gros = self.pc.demo.etat["achats"][0]
        self.pc.demo.etat["achats"] += [{**gros, "id": 1, "cree": gros["cree"] + i, "montant": alea.random(),
                                         "quantite": alea.random()} for i in range(1, 300)]
        lots = self.pc.a_envoyer()[1]
        self.assertGreater(len(lots), 2)
        self.assertTrue(all(len(x) <= PART + 60 for x in lots))
        for x in ("bonjour", "a.b.c.d", "x.0.1.AAAA", *lots[:-1]):
            self.relais.ecrire(x, self.t)
        self.assertFalse(self.tel.recevoir(*self.relais.lire(self.tel.adresse())))
        self.relais.ecrire(lots[-1], self.t)
        self.assertTrue(self.tel.recevoir(*self.relais.lire(self.tel.adresse())))
        self.assertEqual(len(self.tel.demo.etat["achats"]), 300)
        self.assertNotIn("BTCUSDT", "".join(lots))

    def test_limite_du_relais(self):
        self.acheter(self.pc, "BTC")
        self.pc.a_envoyer()
        self.pc.envoyee(429)
        self.assertIn("limite", self.pc.resume()["erreur"])
        self.assertIsNone(self.pc.a_envoyer())
        self.t += 16 * MINUTE
        self.assertIsNotNone(self.pc.a_envoyer())
        self.pc.lien["envois"] = [[self.t, BUDGET]]
        self.assertIsNone(self.pc.a_envoyer())
        self.t += 16 * MINUTE
        self.assertIsNotNone(self.pc.a_envoyer())

    def test_chiffrement(self):
        cle = bytes(range(32))
        for n in (0, 1, 31, 32, 33, 5000):
            clair = bytes(i % 251 for i in range(n))
            c = chiffrer(clair, cle)
            self.assertEqual(dechiffrer(c, cle), clair)
            for faux in (c[:-1], bytes([c[0] ^ 1]) + c[1:], c[:-1] + bytes([c[-1] ^ 1])):
                with self.assertRaises(ValueError):
                    dechiffrer(faux, cle)
            with self.assertRaises(ValueError):
                dechiffrer(c, bytes(32))

    def test_lien_garde_et_arrete(self):
        self.acheter(self.pc, "BTC")
        self.tours()
        e = copy.deepcopy(self.pc.lien)
        self.assertEqual(self.appareil("pc").lien, e)
        self.pc.arreter()
        self.assertIsNone(self.pc.adresse())
        self.assertIsNone(self.pc.a_envoyer())
        self.assertFalse(self.appareil("pc").resume()["relie"])
        self.assertNotIn(e["sujet"], self.pc.invitation())  # nouveau lien, nouvelle clé


if __name__ == "__main__":
    unittest.main()
