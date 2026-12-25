"""Application de bureau : une fenêtre dédiée, sans terminal.

Le serveur local démarre, la fenêtre s'ouvre (moteur d'Edge ou de Chrome), et tout
s'arrête quelques secondes après la fermeture de la fenêtre.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import webbrowser
from pathlib import Path

from . import VERSION
from .demo import Demo
from .donnees import Binance
from .maj import SUR_PLACE, VARIABLE, MiseAJour
from .service import dossier_donnees
from .synchro import Synchro
from .telephone import Telephone
from .web import creer_serveur

PORTS = range(47620, 47630)
DELAI_DEMARRAGE = 90  # secondes laissées à la fenêtre pour s'ouvrir
DELAI_FERMETURE = 20  # secondes sans fenêtre avant l'arrêt


def trouver_navigateur():
    """Edge (présent sur Windows 10 et 11) ou Chrome, sinon None."""
    if os.environ.get("ANALYSE_CRYPTO_NAVIGATEUR"):
        return os.environ["ANALYSE_CRYPTO_NAVIGATEUR"]
    if os.name != "nt":
        return shutil.which("google-chrome") or shutil.which("chromium")
    import winreg
    for programme in ("msedge.exe", "chrome.exe"):
        for racine in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                chemin = winreg.QueryValue(
                    racine, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{programme}")
            except OSError:
                continue
            chemin = chemin.strip('"')
            if os.path.isfile(chemin):
                return chemin
    return None


def ouvrir_fenetre(adresse, dossier):
    navigateur = trouver_navigateur()
    if navigateur:
        try:
            subprocess.Popen([
                navigateur, f"--app={adresse}", f"--user-data-dir={dossier / 'fenetre'}",
                "--start-maximized", "--no-first-run", "--no-default-browser-check",
                # Les alertes doivent continuer, avec leur son, quand la fenêtre est réduite.
                "--disable-background-timer-throttling", "--disable-renderer-backgrounding",
                "--disable-backgrounding-occluded-windows",
                "--autoplay-policy=no-user-gesture-required"])
            return
        except OSError:
            traceback.print_exc()
    webbrowser.open(adresse)


def deja_ouverte(version=VERSION):
    """Adresse de l'application si cette version tourne déjà."""
    for port in PORTS:
        adresse = f"http://127.0.0.1:{port}"
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(
                    adresse + "/api/identite", timeout=0.5) as r:
                if json.load(r) == {"application": "analyse-crypto", "version": version}:
                    return adresse
        except (OSError, ValueError):
            continue
    return None


def ouvrir_serveur(creer, repris=None):
    """Le port de la fenêtre déjà ouverte d'abord : il peut mettre un instant à se libérer."""
    limite = time.monotonic() + 15
    while repris:
        try:
            return creer(repris)
        except OSError as e:
            print(f"Port {repris} : {e}")
            if time.monotonic() > limite:
                break
            time.sleep(0.5)
    for port in PORTS:
        try:
            return creer(port)
        except OSError as e:
            print(f"Port {port} : {e}")
    raise RuntimeError("Aucun port local disponible.")


def surveiller(serveur):
    """Arrête le serveur quand plus aucune fenêtre n'est ouverte."""
    limite = time.monotonic() + DELAI_DEMARRAGE
    while time.monotonic() < limite:
        time.sleep(1)
        if serveur.fenetres > 0:
            limite = time.monotonic() + DELAI_FERMETURE
    serveur.shutdown()


def lancer():
    dossier = dossier_donnees()
    # Sans terminal, il n'y a pas de sortie standard : les messages vont dans un journal.
    sys.stdout = sys.stderr = open(dossier / "journal.txt", "a" if os.environ.get(VARIABLE) else "w", encoding="utf-8", buffering=1)
    adresse = deja_ouverte()
    if adresse:
        return ouvrir_fenetre(adresse, dossier)
    maj = MiseAJour(dossier)
    if maj.au_demarrage(deja_ouverte):
        return None
    demo = Demo(Binance(), dossier / "demo.json")
    synchro = Synchro(demo, dossier / "synchro.json")
    telephone = Telephone(dossier / "telephone.json", lambda port, code: creer_serveur(
        Binance(), "0.0.0.0", port, demo, code=code, synchro=synchro))
    repris = int(os.environ.pop(SUR_PLACE, 0))
    serveur = ouvrir_serveur(lambda p: creer_serveur(
        Binance(), port=p, demo=demo, maj=maj, telephone=telephone, synchro=synchro), repris)
    port = serveur.server_port
    demo.demarrer()
    synchro.demarrer()
    maj.surveiller()
    telephone.reprendre()
    threading.Thread(target=surveiller, args=(serveur,), daemon=True).start()
    if port != repris:  # sinon la fenêtre ouverte se recharge toute seule
        ouvrir_fenetre(f"http://127.0.0.1:{port}", dossier)
    serveur.serve_forever()
    serveur.server_close()
    if maj.a_lancer:
        demo.arreter()
        telephone.arreter()
        maj.relancer(deja_ouverte, port)


def main():
    try:
        lancer()
    except Exception as e:
        traceback.print_exc()
        if os.name == "nt":
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, f"L'application n'a pas pu démarrer.\n\n{e}", "Analyse Crypto", 0x10)
        sys.exit(1)


if __name__ == "__main__":
    main()
