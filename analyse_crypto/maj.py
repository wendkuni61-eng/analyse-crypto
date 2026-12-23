"""Mises à jour de l'application installée : à l'ouverture, ou par le bouton « Mettre à jour ».

Le dépôt (adresse dans `depot.txt`) contient `version.json` et une archive du programme.
L'archive n'est acceptée que si elle vient de cette adresse en HTTPS et si son empreinte
SHA-256 est celle annoncée. L'ancienne version est remise si la nouvelle ne démarre pas.
"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

from . import VERSION
from .service import RACINE

TAILLE_MAXIMUM = 20_000_000
DELAI_VERIFICATION = 5  # secondes : l'ouverture ne doit pas attendre un réseau lent
DELAI_DEMARRAGE = 45
INTERVALLE = 1800
PERMIS = re.compile(r"analyse_crypto/[\w.-]+|resultats_\w+\.json")
VARIABLE = "ANALYSE_CRYPTO_MAJ"  # présente dans le programme lancé par une mise à jour
SUR_PLACE = "ANALYSE_CRYPTO_PORT"  # port à reprendre quand la fenêtre est déjà ouverte


def deplacer(source, cible):
    """Sous Windows, un antivirus peut bloquer un fichier un court instant : on insiste."""
    for essai in range(12):
        try:
            return os.replace(source, cible)
        except PermissionError:
            if essai == 11:
                raise
            time.sleep(0.5)


def numero(version):
    if not re.fullmatch(r"\d+\.\d+\.\d+", str(version)):
        raise ValueError(f"Version invalide : {version!r}")
    return tuple(map(int, version.split(".")))


class MiseAJour:
    def __init__(self, dossier, racine=RACINE, version=VERSION):
        self.dossier, self.racine, self.version = dossier, racine, version
        self.fichier = dossier / "maj.json"
        self.disponible, self.notes, self.erreur = None, [], None
        self.a_lancer = None  # version installée par le bouton, à lancer après l'arrêt du serveur
        self._verrou, self._reveil, self._cherche = threading.Lock(), threading.Event(), -1e9
        try:
            self.adresse = (racine / "analyse_crypto" / "depot.txt").read_text("utf-8").strip()
        except OSError:
            self.adresse = ""
        u = urllib.parse.urlsplit(self.adresse)
        if u.scheme != "https" and u.hostname != "127.0.0.1":
            self.adresse = ""  # jamais de mise à jour par une connexion non protégée

    def memoire(self):
        try:
            m = json.loads(self.fichier.read_text("utf-8"))
            return m if isinstance(m, dict) else {}
        except (OSError, ValueError):
            return {}

    def noter(self, **valeurs):
        provisoire = self.fichier.with_suffix(".tmp")
        provisoire.write_text(json.dumps({**self.memoire(), **valeurs}, ensure_ascii=False), "utf-8")
        os.replace(provisoire, self.fichier)

    def _lire(self, nom, limite, delai):
        with urllib.request.urlopen(f"{self.adresse}/{nom}", timeout=delai) as r:
            donnees = r.read(limite + 1)
        if len(donnees) > limite:
            raise ValueError("Fichier de mise à jour trop gros.")
        return donnees

    def verifier(self, tout=False):
        """Renvoie la description de la nouvelle version, ou None.

        `tout` : propose aussi une version qui n'avait pas réussi à démarrer."""
        if not self.adresse:
            return None
        v = json.loads(self._lire("version.json", 100_000, DELAI_VERIFICATION))
        if numero(v["version"]) <= numero(self.version) \
                or not tout and v["version"] == self.memoire().get("refusee"):
            return None
        if not re.fullmatch(r"[\w.-]+\.zip", v["fichier"]) or not re.fullmatch(r"[0-9a-f]{64}", v["sha256"]):
            raise ValueError("Description de mise à jour invalide.")
        return v

    def installer(self, v):
        """Remplace le programme. L'ancien est gardé dans `ancien` jusqu'au démarrage réussi."""
        archive = self._lire(v["fichier"], TAILLE_MAXIMUM, 30)
        if hashlib.sha256(archive).hexdigest() != v["sha256"]:
            raise ValueError("Mise à jour refusée : son empreinte ne correspond pas.")
        neuf, ancien = self.racine / "maj-neuf", self.racine / "maj-ancien"
        for d in (neuf, ancien):
            shutil.rmtree(d, ignore_errors=True)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            noms = z.namelist()
            if not all(PERMIS.fullmatch(n) for n in noms) or "analyse_crypto/bureau.py" not in noms:
                raise ValueError("Mise à jour refusée : contenu inattendu.")
            z.extractall(neuf)
        if f'VERSION = "{v["version"]}"' not in (neuf / "analyse_crypto/__init__.py").read_text("utf-8"):
            raise ValueError("Mise à jour refusée : mauvais numéro de version.")
        ancien.mkdir()
        try:
            for f in list(neuf.iterdir()):
                if (self.racine / f.name).exists():
                    deplacer(self.racine / f.name, ancien / f.name)
                deplacer(f, self.racine / f.name)
        except OSError:
            self.restaurer()
            raise
        shutil.rmtree(neuf, ignore_errors=True)

    def restaurer(self):
        ancien = self.racine / "maj-ancien"
        for f in list(ancien.iterdir()):
            cible = self.racine / f.name
            if cible.is_dir():
                shutil.rmtree(cible)
            deplacer(f, cible)
        shutil.rmtree(ancien, ignore_errors=True)

    def au_demarrage(self, repond):
        """Met à jour si possible. Renvoie True si la nouvelle version a pris le relais.

        `repond(version)` dit si l'application de cette version est ouverte.
        """
        if os.environ.get(VARIABLE):
            return False
        try:
            v = self.verifier()
            if not v:
                return False
            print(f"Mise à jour {self.version} -> {v['version']}")
            self.installer(v)
        except Exception as e:  # sans réseau ou en cas d'erreur, l'application s'ouvre normalement
            traceback.print_exc()
            self.erreur = str(e)
            return False
        return self._basculer(v, repond)

    def _basculer(self, v, repond, port=None):
        """Lance la version installée ; remet l'ancienne si elle ne répond pas."""
        processus, sur_place = None, {SUR_PLACE: str(port)} if port else {}
        try:
            self.noter(installee=v["version"], notes=self._notes(v), vue=False, echec=None)
            processus = subprocess.Popen([sys.executable, "-m", "analyse_crypto.bureau"],
                                         cwd=self.racine, env={**os.environ, VARIABLE: "1", **sur_place})
            limite = time.monotonic() + DELAI_DEMARRAGE
            while time.monotonic() < limite and processus.poll() is None:
                if repond(v["version"]):
                    shutil.rmtree(self.racine / "maj-ancien", ignore_errors=True)
                    return True
                time.sleep(0.5)
        except OSError:
            traceback.print_exc()
        print("La nouvelle version n'a pas démarré : retour à la précédente.")
        if processus and processus.poll() is None:
            processus.kill()
            processus.wait()
        self.restaurer()
        self.noter(refusee=v["version"], installee=None, echec=v["version"])
        if port:  # l'ancienne version s'est arrêtée : elle reprend sa place
            subprocess.Popen([sys.executable, "-m", "analyse_crypto.bureau"],
                             cwd=self.racine, env={**os.environ, VARIABLE: "1", **sur_place})
        return False

    @staticmethod
    def _notes(v):
        return [str(n)[:300] for n in v.get("notes", [])][:10]

    # ---- depuis l'application ouverte ----
    def chercher(self, tout=False):
        """Cherche une nouvelle version et note le résultat, sans jamais échouer."""
        with self._verrou:
            self._cherche = time.monotonic()
            try:
                v = self.verifier(tout)
                self.disponible, self.notes = (v["version"], self._notes(v)) if v else (None, [])
                self.erreur = None
                return v
            except Exception as e:
                print("Vérification des mises à jour :", e)
                self.erreur = str(e)
                return None

    def agir(self, action):
        """Bouton de la page. Après « installer », `a_lancer` demande l'arrêt du serveur."""
        if action == "chercher":
            self.chercher(tout=True)
        elif action == "installer":
            v = self.chercher(tout=True)
            if v and not self.a_lancer:
                with self._verrou:
                    try:
                        self.installer(v)
                        self.a_lancer = v
                    except Exception as e:
                        traceback.print_exc()
                        self.erreur = str(e)
        else:
            raise ValueError("Action inconnue.")
        return self.resume()

    def relancer(self, repond, port):
        return self._basculer(self.a_lancer, repond, port)

    def surveiller(self):
        """Pendant l'utilisation, signale une nouvelle version sans rien interrompre."""
        def boucle():
            time.sleep(5)
            while True:
                self._reveil.clear()
                self.chercher()
                self._reveil.wait(INTERVALLE)
        if self.adresse:
            threading.Thread(target=boucle, daemon=True).start()

    def resume(self):
        if time.monotonic() - self._cherche > 300:
            self._reveil.set()  # une fenêtre s'ouvre ou se recharge : vérifie bientôt
        m = self.memoire()
        nouvelle = m.get("installee") == self.version and not m.get("vue")
        return {"version": self.version, "active": bool(self.adresse), "disponible": self.disponible,
                "notes": self.notes, "erreur": self.erreur, "echec": m.get("echec"),
                "relance": self.a_lancer["version"] if self.a_lancer else None,
                "installee": m.get("notes", []) if nouvelle else None}
