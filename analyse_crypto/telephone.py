"""Accès depuis un téléphone relié au même réseau Wi-Fi, protégé par un code secret.

Un second serveur, distinct de celui de l'ordinateur, n'écoute le réseau que si
l'utilisateur l'active. Sans le code (contenu dans le QR code), il ne répond rien.
"""
import json
import os
import secrets
import socket
import threading

from .qr import TAILLE, trace

PORT = 47640


def adresse_locale():
    """Adresse de cet ordinateur sur le réseau local, ou None. N'envoie rien sur le réseau."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
        except OSError:
            return None
    return None if ip.startswith("127.") or ip == "0.0.0.0" else ip


class Telephone:
    def __init__(self, fichier, creer, port=PORT):
        """`creer(port, code)` crée le serveur ouvert au réseau."""
        self.fichier, self.creer, self.port = fichier, creer, port
        self.serveur, self.verrou = None, threading.Lock()
        try:
            e = json.loads(fichier.read_text("utf-8"))
            self.code, self.voulu = str(e["code"]), e["actif"] is True
        except (OSError, ValueError, KeyError, TypeError):
            self.code, self.voulu = self._nouveau_code(), False

    @staticmethod
    def _nouveau_code():
        return secrets.token_hex(6)

    def _enregistrer(self):
        provisoire = self.fichier.with_suffix(".tmp")
        provisoire.write_text(json.dumps({"code": self.code, "actif": self.voulu}), "utf-8")
        os.replace(provisoire, self.fichier)

    def reprendre(self):
        """À l'ouverture : réactive l'accès s'il l'était à la dernière utilisation."""
        if self.voulu:
            try:
                self.activer(True)
            except ValueError as e:
                print("Accès téléphone :", e)

    def activer(self, actif, nouveau_code=False):
        with self.verrou:
            if self.serveur and (not actif or nouveau_code):
                self.serveur.shutdown()
                self.serveur.server_close()
                self.serveur = None
            if nouveau_code:
                self.code = self._nouveau_code()
            if actif and not self.serveur:
                try:
                    self.serveur = self.creer(self.port, self.code)
                except OSError as e:
                    raise ValueError("L'accès par téléphone n'a pas pu s'ouvrir. Fermez puis "
                                     "rouvrez l'application.") from e
                threading.Thread(target=self.serveur.serve_forever, daemon=True).start()
            self.voulu = actif
            self._enregistrer()

    def arreter(self):
        """Libère le port sans oublier que l'utilisateur veut cet accès."""
        with self.verrou:
            if self.serveur:
                self.serveur.arret = True
                self.serveur.shutdown()
                self.serveur.server_close()
                self.serveur = None

    def resume(self):
        ip = adresse_locale() if self.serveur else None
        lien = f"http://{ip}:{self.port}/?c={self.code}" if ip else None
        copie = f"http://{ip}:{self.port}/t?c={self.code}" if ip else None
        return {"qr_copie": trace(copie) if copie else None, "possible": True, "actif": self.serveur is not None, "lien": lien,
                "qr": trace(lien) if lien else None, "cote": TAILLE + 8}
