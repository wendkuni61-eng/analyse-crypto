import functools
import http.server
import importlib.util
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from analyse_crypto import maj
from analyse_crypto.maj import MiseAJour, numero

spec = importlib.util.spec_from_file_location(
    "publier", Path(__file__).resolve().parent.parent / "installateur" / "publier.py")
publier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publier)


class Muet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


class MisesAJour(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        base = Path(t.name)
        self.depot, self.racine, self.donnees = base / "depot", base / "app", base / "donnees"
        self.depot.mkdir()
        self.donnees.mkdir()
        s = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Muet, directory=self.depot))
        self.addCleanup(s.server_close)
        self.addCleanup(s.shutdown)
        threading.Thread(target=s.serve_forever, daemon=True).start()
        self.adresse = f"http://127.0.0.1:{s.server_port}"
        self.programme(self.racine, "1.0.0")
        (self.racine / "config.json").write_text("reglages")

    def programme(self, racine, version, bureau="import time; time.sleep(30)"):
        p = racine / "analyse_crypto"
        p.mkdir(parents=True)
        (p / "__init__.py").write_text(f'VERSION = "{version}"\n')
        (p / "bureau.py").write_text(bureau)
        (p / "depot.txt").write_text(self.adresse)

    def publier(self, version, **k):
        source = self.depot.parent / f"source-{version}"
        self.programme(source, version, **k)
        publier.publier(self.depot, ["Nouveauté"], source, version)

    def maj(self, version="1.0.0"):
        return MiseAJour(self.donnees, self.racine, version)

    def version(self):
        return (self.racine / "analyse_crypto/__init__.py").read_text().split('"')[1]

    def test_ordre_des_versions(self):
        self.assertGreater(numero("1.10.0"), numero("1.9.0"))
        for v in ("1.2", "1.2.x", "../1.2.3", None):
            with self.assertRaises(ValueError):
                numero(v)

    def test_mise_a_jour_reussie(self):
        self.publier("1.10.0")
        with mock.patch.object(maj.subprocess, "Popen") as p:
            p.return_value.poll.return_value = None
            self.assertTrue(self.maj("1.9.0").au_demarrage(lambda v: v == "1.10.0"))
        self.assertEqual(self.version(), "1.10.0")
        self.assertEqual((self.racine / "config.json").read_text(), "reglages")
        self.assertEqual(list(self.racine.glob("maj-*")), [])
        m = self.maj("1.10.0")
        self.assertEqual(m.resume()["installee"], ["Nouveauté"])
        m.noter(vue=True)
        self.assertIsNone(m.resume()["installee"])
        self.assertIsNone(m.verifier())

    def test_retour_si_la_nouvelle_version_plante(self):
        self.publier("1.1.0", bureau="raise SystemExit(1)")
        self.assertFalse(self.maj().au_demarrage(lambda v: False))
        self.assertEqual(self.version(), "1.0.0")
        self.assertIsNone(self.maj().verifier())  # n'est pas retentée à chaque ouverture
        self.publier("1.1.1")
        self.assertEqual(self.maj().verifier()["version"], "1.1.1")

    def test_retour_si_la_nouvelle_version_se_bloque(self):
        self.publier("1.1.0")
        with mock.patch.object(maj, "DELAI_DEMARRAGE", 1):
            self.assertFalse(self.maj().au_demarrage(lambda v: False))
        self.assertEqual(self.version(), "1.0.0")

    def test_bouton(self):
        m = self.maj()
        self.assertIsNone(m.agir("chercher")["disponible"])
        self.assertIsNone(m.agir("installer")["relance"])
        self.publier("1.1.0")
        r = m.agir("chercher")
        self.assertEqual((r["disponible"], r["notes"], r["relance"]), ("1.1.0", ["Nouveauté"], None))
        self.assertEqual(m.agir("installer")["relance"], "1.1.0")
        self.assertEqual(self.version(), "1.1.0")
        with mock.patch.object(maj.subprocess, "Popen") as p:
            p.return_value.poll.return_value = None
            self.assertTrue(m.relancer(lambda v: v == "1.1.0", 47620))
        self.assertEqual(p.call_args.kwargs["env"][maj.SUR_PLACE], "47620")
        with self.assertRaises(ValueError):
            m.agir("autre")

    def test_bouton_apres_un_echec(self):
        self.publier("1.1.0", bureau="raise SystemExit(1)")
        m = self.maj()
        m.agir("installer")
        self.assertFalse(m.relancer(lambda v: False, 47620))
        self.assertEqual(self.version(), "1.0.0")
        m = self.maj()
        self.assertEqual(m.resume()["echec"], "1.1.0")
        self.assertIsNone(m.verifier())
        self.assertEqual(m.agir("chercher")["disponible"], "1.1.0")  # l'utilisateur peut réessayer

    def test_bouton_sans_reseau(self):
        (self.racine / "analyse_crypto/depot.txt").write_text("http://127.0.0.1:9")
        r = self.maj().agir("installer")
        self.assertTrue(r["erreur"])
        self.assertIsNone(r["relance"])

    def test_fichier_bloque_un_instant(self):
        vrai, pannes = maj.os.replace, [PermissionError(), PermissionError()]

        def capricieux(a, b):
            if pannes:
                raise pannes.pop()
            return vrai(a, b)
        self.publier("1.1.0")
        m = self.maj()
        with mock.patch.object(maj.os, "replace", capricieux), mock.patch.object(maj.time, "sleep"):
            m.installer(m.verifier())
        self.assertEqual(self.version(), "1.1.0")

    def test_archives_refusees(self):
        self.publier("1.1.0")
        d = json.loads((self.depot / "version.json").read_text())
        cas = [{**d, "sha256": "0" * 64}, {**d, "fichier": "../x.zip"}, {**d, "version": "9.9.9"}]
        import hashlib
        import zipfile
        for nom in ("../evasion.py", "python/python.exe", "analyse_crypto/a/b.py"):
            with zipfile.ZipFile(self.depot / "m.zip", "w") as z:
                z.writestr("analyse_crypto/bureau.py", "")
                z.writestr("analyse_crypto/__init__.py", 'VERSION = "1.1.0"')
                z.writestr(nom, "x")
            cas.append({**d, "fichier": "m.zip",
                        "sha256": hashlib.sha256((self.depot / "m.zip").read_bytes()).hexdigest()})
            (self.depot / "version.json").write_text(json.dumps(cas[-1]))
            self.refuse()
        for c in cas[:3]:
            (self.depot / "version.json").write_text(json.dumps(c))
            self.refuse()

    def refuse(self):
        with mock.patch.object(maj.traceback, "print_exc") as erreur:
            self.assertFalse(self.maj().au_demarrage(lambda v: True))
        erreur.assert_called_once()
        self.assertEqual(self.version(), "1.0.0")

    def test_sans_reseau_ou_sans_https(self):
        for adresse, active in (("http://127.0.0.1:9", True), ("http://exemple.org", False), ("", False)):
            (self.racine / "analyse_crypto/depot.txt").write_text(adresse)
            with mock.patch.object(maj.traceback, "print_exc"):
                self.assertFalse(self.maj().au_demarrage(lambda v: True))
            self.assertEqual(self.maj().resume()["active"], active)


if __name__ == "__main__":
    unittest.main()
