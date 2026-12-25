"""Synchronisation du compte démo entre l'ordinateur et le téléphone, par internet.

Un seul carré à scanner : il transmet une adresse et une clé tirées au hasard. Ensuite, chaque
appareil envoie son compte chiffré à un relais public (ntfy.sh) et lit celui de l'autre. Le relais
ne voit qu'un texte illisible et l'oublie après 12 heures.

Chaque action de l'utilisateur ajoute une marque au compte (`versions`). Un compte qui contient la
dernière marque de l'autre est plus récent : il le remplace. Si chacun a agi de son côté, les deux
sont réunis. L'évolution des trades avec les prix ne compte pas : chaque appareil la calcule.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import traceback
import urllib.error
import urllib.request

from . import copie

RELAIS = "https://ntfy.sh/"
PART = 3800  # au-delà de 4096 caractères, le relais ne garde plus le message tel quel
PARTS_MAXIMUM = 60
RAPPEL = 6 * 3600 * 1000  # le relais oublie au bout de 12 h
JOUR = 24 * 3600 * 1000
BUDGET = 100  # messages par jour avant de ralentir : le relais gratuit en accepte 250
ATTENTE_LOT = 10 * 60 * 1000
RANGS = {"attente": 0, "detenu": 1, "ouvert": 1, "vendu": 2, "ferme": 2, "annule": 2}
MARQUES = 60


def _b64(octets):
    return base64.urlsafe_b64encode(octets).decode().rstrip("=")


def _de_b64(texte):
    return base64.urlsafe_b64decode(texte + "=" * (-len(texte) % 4))


def _flux(cle, n, taille):
    blocs = (hmac.digest(cle, n + i.to_bytes(8, "big"), "sha256") for i in range(taille // 32 + 1))
    return b"".join(blocs)[:taille]


def _ou(a, b):
    return (int.from_bytes(a, "big") ^ int.from_bytes(b, "big")).to_bytes(len(a), "big")


def chiffrer(clair, cle):
    """Python n'a pas d'AES sans module extérieur : flux HMAC-SHA256, puis sceau HMAC-SHA256."""
    n = secrets.token_bytes(16)
    corps = n + _ou(clair, _flux(hmac.digest(cle, b"chiffre", "sha256"), n, len(clair)))
    return corps + hmac.digest(hmac.digest(cle, b"sceau", "sha256"), corps, "sha256")


def dechiffrer(brut, cle):
    corps, sceau = brut[:-32], brut[-32:]
    if len(brut) < 48 or not hmac.compare_digest(
            sceau, hmac.digest(hmac.digest(cle, b"sceau", "sha256"), corps, "sha256")):
        raise ValueError("Message étranger ou abîmé.")
    return _ou(corps[16:], _flux(hmac.digest(cle, b"chiffre", "sha256"), corps[:16], len(corps) - 16))


def _avance(etat):
    """Jusqu'où ce compte a suivi les prix."""
    return max([x["suivi"] for x in etat["trades"] + etat["achats"]]
               + [a["vente"]["suivi"] for a in etat["achats"] if a["vente"]], default=0)


def fusionner(a, b):
    """Réunit deux comptes modifiés chacun de leur côté. Même résultat dans les deux sens."""
    if (a["modifie"], a["versions"][-1]) < (b["modifie"], b["versions"][-1]):
        a, b = b, a  # `a`, le dernier modifié, garde ses réglages
    a = json.loads(json.dumps(a))
    marque = hashlib.sha256("".join(sorted((a["versions"][-1], b["versions"][-1]))).encode()).hexdigest()[:8]
    if a["debut"] == b["debut"]:  # sinon l'un a recommencé à zéro : le plus récent l'emporte
        for liste in ("trades", "achats"):
            cle = lambda x: tuple(x.get(k) for k in ("cree", "symbole", "plateforme", "mode", "strategie", "horizon"))
            places = {cle(x): i for i, x in enumerate(a[liste])}
            for x in json.loads(json.dumps(b[liste])):
                i = places.get(cle(x))
                if i is None:
                    a["numero"] += 1
                    a[liste].append({**x, "id": a["numero"]})
                elif RANGS.get(x["statut"], 0) > RANGS.get(a[liste][i]["statut"], 0):
                    a[liste][i] = {**x, "id": a[liste][i]["id"]}
    connues = [v for v in b["versions"] if v not in a["versions"]]
    a["versions"] = (connues + a["versions"] + [marque])[-MARQUES:]
    return a


class Synchro:
    def __init__(self, demo, fichier, contenu=None):
        self.demo, self.fichier = demo, fichier
        self.verrou, self.modifie, self.erreur = threading.RLock(), False, None
        self.pause, self.en_route = 0, None
        try:
            self.lien = json.loads(contenu if contenu else fichier.read_text("utf-8"))
            _de_b64(self.lien["cle"]), self.lien["sujet"], self.lien["appareil"]
        except (OSError, ValueError, KeyError, TypeError):
            self.lien = None

    def _garder(self):
        self.modifie = True
        provisoire = self.fichier.with_suffix(".tmp")
        provisoire.write_text(json.dumps(self.lien), "utf-8")
        os.replace(provisoire, self.fichier)

    # ---- lien entre les appareils ----
    def relier(self, sujet=None, cle=None):
        with self.verrou:
            self.lien = {"sujet": sujet or "sy-" + secrets.token_urlsafe(24), "cle": cle or _b64(secrets.token_bytes(32)),
                         "appareil": secrets.token_hex(4), "lu": None, "recu": None, "envoye": None,
                         "signature": None, "envois": []}
            self.erreur, self.pause = None, 0
            self._garder()

    def invitation(self):
        """Suite du code de copie, qui relie l'appareil qui le reçoit."""
        with self.verrou:
            if not self.lien:
                self.relier()
            return f"~{self.lien['sujet']}~{self.lien['cle']}"

    def arreter(self):
        with self.verrou:
            self.lien, self.erreur = None, None
            self._garder()

    def resume(self):
        l = self.lien
        return {"possible": True, "relie": bool(l), "recu": l and l["recu"], "envoye": l and l["envoye"],
                "erreur": self.erreur if l else None}

    # ---- lecture ----
    def adresse(self):
        l = self.lien
        return f"{RELAIS}{l['sujet']}/json?poll=1&since={l['lu'] or 'all'}" if l else None

    def recevoir(self, statut, texte):
        """Lit la réponse du relais. Renvoie True si le compte a changé."""
        with self.verrou:
            if not self.lien:
                return False
            if statut != 200:
                self.erreur = ("Le service de synchronisation est très demandé : nouvel essai bientôt."
                               if statut == 429 else "Pas de connexion pour synchroniser : nouvel essai bientôt.")
                return False
            self.erreur = None
            lots, ordre, dernier, change = {}, [], None, False
            for ligne in texte.splitlines():
                try:
                    m = json.loads(ligne)
                    if m["event"] != "message":
                        continue
                    dernier = m["id"]
                    nom, i, n, part = m["message"].split(".")
                    i, n = int(i), int(n)
                    if not 0 <= i < n <= PARTS_MAXIMUM:
                        continue
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue  # message étranger
                if nom not in lots:
                    ordre.append(nom)
                    lots[nom] = {"n": n, "parts": {}, "date": m.get("time", 0) * 1000}
                lots[nom]["parts"][i] = part
            maintenant, incomplet = self.demo.horloge(), False
            for nom in ordre:
                lot = lots[nom]
                if len(lot["parts"]) < lot["n"]:  # la suite peut encore arriver
                    incomplet |= maintenant - lot["date"] < ATTENTE_LOT
                    continue
                try:
                    clair = dechiffrer(_de_b64("".join(lot["parts"][i] for i in range(lot["n"]))),
                                       _de_b64(self.lien["cle"]))
                    entete, brut = clair.split(b"\n", 1)
                    entete = json.loads(entete)
                    if entete["de"] == self.lien["appareil"]:
                        continue
                    etat = copie.lire(brut)
                except (ValueError, KeyError, TypeError):
                    continue
                self.lien["recu"] = max(self.lien["recu"] or 0, lot["date"])
                self.modifie = True
                change |= self._integrer(etat, entete.get("auto") is True)
            if dernier and not incomplet:
                self.lien["lu"] = dernier
            if dernier:
                self._garder()
            return change

    def _integrer(self, autre, auto_ailleurs):
        d = self.demo
        with d.actions, d.passage, d.verrou:
            ici = d.etat
            la, le = ici["versions"][-1], autre["versions"][-1]
            if la == le:
                if _avance(autre) <= _avance(ici):
                    return False
                neuf = autre
            elif le in ici["versions"]:
                return False
            elif la in autre["versions"]:
                neuf = autre
            else:
                neuf = fusionner(ici, autre)
            # L'automatique ne tourne que sur un appareil : le dernier où on l'a démarrée.
            actif = ici["auto"]["actif"] and not (auto_ailleurs and autre["modifie"] > ici["modifie"])
            neuf["auto"].update(actif=actif, ailleurs=auto_ailleurs and not actif, scans=ici["auto"]["scans"])
            d.etat = neuf
            d._enregistrer()
            return True

    # ---- envoi ----
    def _signature(self):
        e = self.demo.etat
        return hashlib.sha256(json.dumps([e["versions"][-1], e["auto"]["actif"]] + [
            [x["id"], x["statut"], x.get("atteintes")] for x in e["trades"] + e["achats"]]).encode()).hexdigest()[:16]

    def a_envoyer(self):
        """Messages à envoyer au relais, ou None si l'autre appareil a déjà tout."""
        with self.verrou, self.demo.verrou:
            l, maintenant = self.lien, self.demo.horloge()
            if not l or maintenant < self.pause:
                return None
            signature = self._signature()
            if signature == l["signature"] and maintenant - (l["envoye"] or 0) < RAPPEL:
                return None
            entete = json.dumps({"de": l["appareil"], "auto": self.demo.etat["auto"]["actif"]}).encode()
            texte = _b64(chiffrer(entete + b"\n" + copie.compresser(self.demo.etat), _de_b64(l["cle"])))
            parts = [texte[i:i + PART] for i in range(0, len(texte), PART)]
            if len(parts) > PARTS_MAXIMUM:
                self.erreur = "Le compte démo est devenu trop gros pour être synchronisé."
                return None
            l["envois"] = [x for x in l["envois"] if maintenant - x[0] < JOUR]
            if sum(n for _, n in l["envois"]) >= BUDGET and maintenant - l["envois"][-1][0] < len(parts) * 15 * 60_000:
                return None
            nom = secrets.token_hex(4)
            self.en_route = signature, len(parts)
            return [RELAIS + l["sujet"], [f"{nom}.{i}.{len(parts)}.{p}" for i, p in enumerate(parts)]]

    def envoyee(self, statut):
        with self.verrou:
            if not self.lien:
                return
            maintenant = self.demo.horloge()
            if statut == 200:
                signature, n = self.en_route
                self.lien.update(signature=signature, envoye=maintenant)
                self.lien["envois"].append([maintenant, n])
                self.erreur = None
                self._garder()
            else:
                self.pause = maintenant + (15 if statut == 429 else 1) * 60_000
                self.erreur = ("Le service gratuit de synchronisation a atteint sa limite du jour : nouvel essai "
                               "dans 15 minutes." if statut == 429 else
                               "L'envoi à l'autre appareil a échoué : nouvel essai dans une minute.")

    # ---- sur l'ordinateur ----
    @staticmethod
    def _demander(adresse, corps=None):
        r = urllib.request.Request(adresse, corps and corps.encode(), {"User-Agent": "analyse-crypto"})
        try:
            with urllib.request.urlopen(r, timeout=20) as f:
                return f.status, f.read(5_000_000).decode()
        except urllib.error.HTTPError as e:
            with e:
                return e.code, ""
        except OSError:
            return 0, ""

    def tour(self):
        adresse = self.adresse()
        if not adresse:
            return
        self.recevoir(*self._demander(adresse))
        envoi = self.a_envoyer()
        if envoi:
            statut = 200
            for corps in envoi[1]:
                if statut == 200:
                    statut = self._demander(envoi[0], corps)[0]
            self.envoyee(statut)

    def demarrer(self):
        def boucle():
            while not self.demo.arrete:
                try:
                    self.tour()
                except Exception:
                    traceback.print_exc()
                time.sleep(15)
        threading.Thread(target=boucle, daemon=True).start()
