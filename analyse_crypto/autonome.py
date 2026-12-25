"""Version téléphone : le même moteur, exécuté dans le navigateur par Pyodide, sans serveur.

Un navigateur ne sait ni attendre une réponse au milieu d'un calcul Python, ni lancer de fils
d'exécution. Chaque demande est donc rejouée : le calcul s'arrête au premier prix manquant
(`Manque`), le navigateur télécharge ce qui manque, puis le calcul recommence avec ces réponses.
Les actions du compte démo lisent tous leurs prix avant de modifier le compte : une action
interrompue n'a donc rien changé, et n'est jamais comptée deux fois.
"""
import concurrent.futures
import io
import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


class Manque(BaseException):
    """Adresses à télécharger. BaseException : aucun `except Exception` ne doit l'avaler."""

    def __init__(self, adresses):
        self.adresses = set(adresses)


class _Resultat:
    def __init__(self, calcul, manques):
        self.valeur = self.erreur = None
        try:
            self.valeur = calcul()
        except Manque as e:
            manques |= e.adresses
            self.erreur = e
        except Exception as e:
            self.erreur = e

    def result(self):
        if self.erreur:
            raise self.erreur
        return self.valeur


class Pool:
    """Remplace ThreadPoolExecutor : tout s'exécute à la suite, et les prix manquants de toutes
    les tâches sont demandés ensemble."""

    def __init__(self, *_, **__):
        self.manques = set()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.manques:
            raise Manque(self.manques)

    def submit(self, calcul, *valeurs):
        return _Resultat(lambda: calcul(*valeurs), self.manques)

    def map(self, calcul, valeurs):
        taches = [self.submit(calcul, v) for v in valeurs]
        return [None if isinstance(t.erreur, Manque) else t.result() for t in taches]


class _Reponse(io.BytesIO):
    headers = {}


_recues = {}  # réponses déjà téléchargées pour la demande en cours


def _ouvrir(demande, timeout=None):
    url = demande.full_url
    if url not in _recues:
        raise Manque([url])
    statut, texte = _recues[url]
    if statut == 0:
        # Un navigateur ne dit pas si c'est une panne d'internet ou un refus de la plateforme.
        raise OSError("vérifiez internet. Sur téléphone, les Futures de Binance peuvent être "
                      "bloqués : essayez OKX, dans « Marchés »" if "fapi." in url else
                      "vérifiez internet, ou choisissez une autre plateforme dans « Marchés »")
    if statut >= 400:
        raise urllib.error.HTTPError(url, statut, "", {}, io.BytesIO(texte.encode()))
    return _Reponse(texte.encode())


# À faire avant d'importer le moteur, qui prend ces fonctions à son chargement.
_origine = concurrent.futures.ThreadPoolExecutor, urllib.request.urlopen, time.sleep


def installer():
    concurrent.futures.ThreadPoolExecutor = Pool
    urllib.request.urlopen = _ouvrir
    time.sleep = lambda _: None  # l'attente entre deux essais est faite par le navigateur


def desinstaller():
    concurrent.futures.ThreadPoolExecutor, urllib.request.urlopen, time.sleep = _origine


class Application:
    def __init__(self, dossier, compte=None, lien=None):
        from . import VERSION, copie, donnees, web
        from .demo import Demo
        from .synchro import Synchro
        self.version, self.web, self.copie = VERSION, web, copie
        donnees.CACHE = 30  # la liste complète est lourde pour un forfait mobile
        fichier = Path(dossier) / "demo.json"
        if compte:
            fichier.write_text(compte, encoding="utf-8")

        class DemoTelephone(Demo):
            modifie = False
            a_relancer = False

            def _enregistrer(self):
                super()._enregistrer()
                self.modifie = True

            def relancer(self):
                self.a_relancer = True

        self.fichier, self.demo = fichier, DemoTelephone(donnees.Binance(), fichier)
        self.synchro = Synchro(self.demo, Path(dossier) / "synchro.json", lien)
        self.preuves = web.charger_preuves()
        self.demandes = {}

    def _calcul(self, methode, chemin, corps):
        url = urlsplit(chemin)
        if chemin == "passer":
            return self.demo.passer
        if url.path == "/api/identite":
            return lambda: {"application": "analyse-crypto", "version": self.version}
        if url.path == "/api/maj":
            return lambda: {"active": False}
        if url.path == "/api/telephone":
            return lambda: {"possible": False, "recevoir": True}
        if url.path == "/api/synchro":
            return self._arreter_synchro if methode == "POST" else self.synchro.resume
        if url.path == "/api/copie":
            d = json.loads(corps)
            return lambda: self._recevoir(d)
        if url.path == "/api/demo":
            if methode == "POST":
                d = json.loads(corps)
                return lambda: self.web.agir_demo(self.demo, d)
            return self.demo.resume
        return self.web.lectures(self.demo.source, self.preuves, url.path,
                                 {k: v[0] for k, v in parse_qs(url.query).items()})

    def _arreter_synchro(self):
        self.synchro.arreter()
        return self.synchro.resume()

    # Le navigateur fait les demandes au relais : ces fonctions préparent et lisent.
    def synchro_adresse(self):
        return self.synchro.adresse()

    def synchro_recevoir(self, statut, texte):
        return self.synchro.recevoir(statut, texte)

    def synchro_a_envoyer(self):
        return json.dumps(self.synchro.a_envoyer())

    def synchro_envoyee(self, statut):
        self.synchro.envoyee(statut)

    def lien_a_garder(self):
        if not self.synchro.modifie:
            return None
        self.synchro.modifie = False
        return self.synchro.fichier.read_text(encoding="utf-8")

    def _recevoir(self, d):
        """Remplace le compte du téléphone par celui du PC ; sans `confirmer`, le décrit seulement."""
        copie = self.copie
        etat = copie.deballer(d.get("texte"))
        ici = copie.compter(self.demo.etat)
        if d.get("confirmer") is True:
            self.demo.etat = etat
            self.demo._enregistrer()
            lien = copie.invitation(d["texte"])
            if lien:
                self.synchro.relier(*lien)
            self.demo.relancer()
        return {"relie": bool(copie.invitation(d["texte"])), "recu": copie.phrase(copie.compter(etat)),
                "ici": copie.phrase(ici) if any(ici.values()) else None}

    def commencer(self, numero, methode, chemin, corps=None):
        """Renvoie {"statut", "corps"}, ou {"manque": [adresses]} à passer à `continuer`."""
        self.demandes[numero] = [self._calcul(methode, chemin, corps), {},
                                 methode == "POST" and chemin == "/api/demo"]
        return self.continuer(numero, "{}")

    def continuer(self, numero, reponses):
        demande = self.demandes[numero]
        calcul, recues, action = demande
        recues.update(json.loads(reponses))
        _recues.clear()
        _recues.update(recues)
        try:
            if not calcul:
                statut, corps = 404, {"erreur": "Page introuvable."}
            else:
                statut, corps = self.web.executer(calcul, lambda e: print(repr(e)))
                if action and statut == 200:
                    # L'action est faite : seul l'affichage peut encore être rejoué.
                    demande[0], demande[2] = self.demo.resume, False
                    statut, corps = self.web.executer(self.demo.resume)
        except Manque as e:
            return json.dumps({"manque": sorted(e.adresses)})
        finally:
            _recues.clear()
        del self.demandes[numero]
        return json.dumps({"statut": statut, "corps": corps}, ensure_ascii=False)

    def abandonner(self, numero):
        self.demandes.pop(numero, None)

    def compte_a_garder(self):
        """Texte du compte démo s'il a changé depuis le dernier appel, sinon None."""
        if not self.demo.modifie:
            return None
        self.demo.modifie = False
        return self.fichier.read_text(encoding="utf-8")

    def passage_demande(self):
        demande, self.demo.a_relancer = self.demo.a_relancer, False
        return demande
