"""Version téléphone : mêmes réponses que le PC, et aucune action comptée deux fois."""
import io
import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlsplit

from analyse_crypto import VERSION
from analyse_crypto.donnees import DUREES, Binance, Simulation

RACINE = Path(__file__).resolve().parent.parent
SIM = Simulation()


def reponse(url):
    """Binance imaginaire : (statut, texte), toujours pareil pour une même adresse."""
    u = urlsplit(url)
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    nom, s = u.path.rsplit("/", 1)[-1], q.get("symbol")
    if s == "ABSENTUSDT":
        return 400, '{"msg":"Invalid symbol."}'
    if nom == "klines":
        if "startTime" in q:
            return 200, "[]"
        d = DUREES[q["interval"]]
        return 200, json.dumps([[b.temps, b.ouverture, b.haut, b.bas, b.cloture, b.volume, b.temps + d - 1]
                                for b in SIM.bougies(s, q["interval"], "spot", int(q["limit"]))])
    if nom == "price":
        return 200, json.dumps({"price": SIM.prix(s, "spot")})
    if nom == "24hr":
        def ligne(x):
            m = SIM.marche(x, "spot")
            return {"symbol": x, "lastPrice": m["prix"], "priceChangePercent": m["variation"],
                    "highPrice": m["haut"], "lowPrice": m["bas"], "quoteVolume": 5e6}
        if s:
            return 200, json.dumps(ligne(s))
        return 200, json.dumps([ligne(x) for x in (json.loads(q["symbols"]) if "symbols" in q
                                                    else ["BTCUSDT", "ETHUSDT"])])
    return 451, "{}"


# Joue le rôle du navigateur : télécharge ce qui manque, puis reprend.
NAVIGATEUR = """
import json, sys, tempfile
sys.path.insert(0, {racine!r})
from analyse_crypto import autonome
autonome.installer()
sys.path.insert(0, {tests!r})
from test_autonome import reponse
app = autonome.Application(tempfile.mkdtemp())
tours = []
def demander(chemin, corps=None, panne=False):
    methode = "POST" if corps else "GET"
    r, n = json.loads(app.commencer(1, methode, chemin, corps and json.dumps(corps))), 0
    while "manque" in r:
        n += 1
        assert n < 60
        r = json.loads(app.continuer(1, json.dumps(
            {{u: (0, "") if panne else reponse(u) for u in r["manque"]}})))
    tours.append(n)
    assert not app.demandes
    return r
{suite}
"""


def telephone(suite):
    r = subprocess.run([sys.executable, "-c", NAVIGATEUR.format(
        racine=str(RACINE), tests=str(RACINE / "tests"), suite=suite)],
        capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise AssertionError(r.stderr)
    return json.loads(r.stdout.splitlines()[-1])


class Autonome(unittest.TestCase):
    def test_memes_reponses_que_le_pc(self):
        from analyse_crypto import web
        chemins = ["/api/analyse?symbole=BTC&horizon=" + h for h in ("court", "moyen", "long")] + [
            "/api/scanner?symbole=ETH&strategie=toutes", "/api/bougies?symbole=SOL&unite=4h",
            "/api/marches?symboles=BTCUSDT,ETHUSDT&actif=BTCUSDT", "/api/candidats", "/api/cryptos",
            "/api/analyse?symbole=ABSENT", "/api/analyse?symbole=BTC&mode=futures",
            "/api/analyse?symbole=BTC&capital=x", "/api/inconnu"]
        recus = telephone(f"r = [demander(c) for c in {chemins!r}]; print(json.dumps([r, tours]))")

        def ouvrir(demande, timeout=None):
            statut, texte = reponse(demande.full_url)
            if statut != 200:
                raise urllib.error.HTTPError(demande.full_url, statut, "", {}, io.BytesIO(texte.encode()))
            f = io.BytesIO(texte.encode())
            f.headers = {}
            return f
        source, preuves = Binance(), web.charger_preuves()
        sans_heure = lambda c: {k: v for k, v in c.items() if k != "heure"}
        with mock.patch("urllib.request.urlopen", ouvrir):
            for chemin, r in zip(chemins, recus[0]):
                u = urlsplit(chemin)
                calcul = web.lectures(source, preuves, u.path,
                                      {k: v[0] for k, v in parse_qs(u.query).items()})
                statut, corps = web.executer(calcul) if calcul else (404, {"erreur": "Page introuvable."})
                self.assertEqual(r["statut"], statut, chemin)
                self.assertEqual(sans_heure(r["corps"]), sans_heure(json.loads(json.dumps(corps))), chemin)
        self.assertEqual([r["statut"] for r in recus[0]], [200] * 8 + [502, 502, 400, 404])
        self.assertEqual(recus[1][0], 1)  # tous les prix d'une analyse sont demandés ensemble

    def test_actions_une_seule_fois(self):
        r = telephone("""
a = dict(action="acheter", symbole="BTC", montant="100", type="marche")
un = demander("/api/demo", a)["corps"]
texte = app.compte_a_garder()
deux = demander("/api/demo", {**a, "montant": "50", "sl": "1"})["corps"]
refus = demander("/api/demo", {**a, "montant": "5000"})
coupe = demander("/api/demo", a, panne=True)
vendu = demander("/api/demo", dict(action="vendre", id=1))["corps"]
ordre = demander("/api/demo", dict(action="ordre", symbole="ETH", mode="spot", horizon="moyen", sens=1, risque="1", marche=True))
lu = demander("/api/demo")["corps"]
print(json.dumps([len(un["achats"]), un["disponible"], len(json.loads(texte)["achats"]), app.compte_a_garder() is None,
                  len(deux["achats"]), refus["statut"], coupe["statut"], len(vendu["achats"]), len(vendu["vendus"]),
                  ordre["statut"], len(lu["en_cours"]), len(lu["achats"]), tours]))""")
        self.assertEqual(r[:3], [1, 900, 1])
        self.assertEqual(r[4:9], [2, 400, 502, 1, 1])
        self.assertEqual(r[10], 1 if r[9] == 200 else 0)
        self.assertEqual(r[11], 1)

    def test_strategie_automatique(self):
        r = telephone("""
x = demander("/api/demo", dict(action="auto", actif=True, mode="spot", symboles=["BTCUSDT", "ETHUSDT", "SOLUSDT"],
     strategies=["repli", "cassure", "croisement", "rebond"], risque="1"))
demande = app.passage_demande()
p = demander("passer")
print(json.dumps([x["statut"], demande, app.passage_demande(), p["statut"], app.demo.erreur,
                  sorted(app.demo.etat["auto"]["scans"]), len(app.demo.etat["trades"]), tours]))""")
        self.assertEqual(r[:6], [200, True, False, 200, None, ["court", "long", "moyen"]])

    def test_copie_recue_du_pc(self):
        r = telephone("""
from analyse_crypto import copie
demander("/api/demo", dict(action="acheter", symbole="BTC", montant="100", type="marche"))
demander("/api/demo", dict(action="ordre", symbole="ETH", mode="spot", horizon="moyen", sens=1, risque="1", marche=True))
code = copie.emballer(app.demo.etat)
neuf = autonome.Application(tempfile.mkdtemp())
ancienne, app = app, neuf
vu = demander("/api/copie", dict(texte="#compte=" + code))
intact = neuf.demo.etat["achats"] == [] and neuf.compte_a_garder() is None
faux = demander("/api/copie", dict(texte="abc", confirmer=True))
fait = demander("/api/copie", dict(texte=code, confirmer=True))
print(json.dumps([vu, intact, faux["statut"], fait["statut"], neuf.demo.etat == ancienne.demo.etat,
                  neuf.compte_a_garder() is not None, neuf.passage_demande(), demander("passer")["statut"],
                  len(demander("/api/demo")["corps"]["achats"])]))""")
        self.assertEqual(r[0]["statut"], 200)
        self.assertIn("1 crypto achetée", r[0]["corps"]["recu"])
        self.assertIsNone(r[0]["corps"]["ici"])
        self.assertEqual(r[1:], [True, 400, 200, True, True, True, 200, 1])

    def test_compte_relu(self):
        r = telephone("""
demander("/api/demo", dict(action="acheter", symbole="BTC", montant="100", type="limite", limite="1"))
neuf = autonome.Application(tempfile.mkdtemp(), app.compte_a_garder())
print(json.dumps(neuf.demo.etat == app.demo.etat))""")
        self.assertTrue(r)

    def test_docs_a_jour(self):
        """docs/ doit être reconstruit avant chaque publication."""
        sys.path.insert(0, str(RACINE / "installateur"))
        import publier_telephone
        docs = RACINE / "docs"
        self.assertIn(f'"{VERSION}"', (docs / "sw.js").read_text(encoding="utf-8"))
        self.assertEqual((docs / "index.html").read_text(encoding="utf-8"), publier_telephone.page(
            (RACINE / "analyse_crypto" / "page.html").read_text(encoding="utf-8")))
        with zipfile.ZipFile(docs / "moteur.zip") as z:
            for nom in z.namelist():
                self.assertEqual(z.read(nom), (RACINE / nom).read_bytes(), nom)
        for nom in ("pont.js", "distance.js", "travail.js"):
            self.assertEqual((docs / nom).read_bytes(), (RACINE / "telephone" / nom).read_bytes())


if __name__ == "__main__":
    unittest.main()
