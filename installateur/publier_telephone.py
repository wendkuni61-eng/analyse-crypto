"""Construit la version téléphone dans docs/ : python3 installateur/publier_telephone.py [dossier-pyodide]

Le dossier de Pyodide (paquet npm « pyodide » 0.27.7) n'est demandé que la première fois.
"""
import hashlib
import json
import shutil
import sys
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from analyse_crypto import VERSION  # noqa: E402

PYODIDE = "pyodide-0.27.7"
FICHIERS_PYODIDE = ("pyodide.js", "pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip",
                    "pyodide-lock.json")
INUTILES = {"bureau.py", "maj.py", "telephone.py", "qr.py", "page.html", "icone.svg", "depot.txt",
            "__main__.py"}


def page(texte):
    """La page du PC, reliée au moteur du téléphone."""
    for avant, apres in (
            ('href="/icone.svg">', 'href="icone.svg">\n<link rel="manifest" href="manifest.webmanifest">\n'
                                   '<link rel="apple-touch-icon" href="icone-180.png">'),
            ('src="/icone.svg"', 'src="icone.svg"'),
            ("\n<script>\n", '\n<script src="pont.js"></script>\n<script>\n'),
            ("</script>\n</body>", '</script>\n<script src="distance.js"></script>\n</body>')):
        if texte.count(avant) != 1:
            raise SystemExit(f"Page inattendue : {avant!r}")
        texte = texte.replace(avant, apres)
    return texte


def construire(sortie=RACINE / "docs", pyodide=None):
    sortie.mkdir(exist_ok=True)
    source, tel = RACINE / "analyse_crypto", RACINE / "telephone"
    if pyodide:
        (sortie / PYODIDE).mkdir(exist_ok=True)
        for nom in FICHIERS_PYODIDE:
            shutil.copyfile(Path(pyodide) / nom, sortie / PYODIDE / nom)
    (sortie / "index.html").write_text(page((source / "page.html").read_text(encoding="utf-8")),
                                       encoding="utf-8")
    shutil.copyfile(source / "icone.svg", sortie / "icone.svg")
    for nom in ("pont.js", "distance.js", "travail.js", "LISEZMOI.txt", "icone-180.png", "icone-192.png",
                "icone-512.png"):
        shutil.copyfile(tel / nom, sortie / nom)
    (sortie / ".nojekyll").write_text("")
    (sortie / "manifest.webmanifest").write_text(json.dumps({
        "name": "Analyse Crypto", "short_name": "Analyse Crypto", "lang": "fr", "start_url": "./",
        "scope": "./", "display": "standalone", "background_color": "#0b0e12",
        "theme_color": "#0b0e12", "icons": [
            {"src": f"icone-{t}.png", "sizes": f"{t}x{t}", "type": "image/png", "purpose": p}
            for t in (192, 512) for p in ("any", "maskable")]}, indent=1), encoding="utf-8")
    with zipfile.ZipFile(sortie / "moteur.zip", "w", zipfile.ZIP_DEFLATED) as z:
        fichiers = [f for f in sorted(source.glob("*.py")) if f.name not in INUTILES]
        for f in [*fichiers, RACINE / "config.json", RACINE / "resultats_strategies.json", RACINE / "resultats_proteges.json",
                  RACINE / "resultats_grandir.json"]:
            # Date fixe : le même contenu donne toujours le même fichier.
            z.writestr(zipfile.ZipInfo(f.relative_to(RACINE).as_posix()), f.read_bytes(),
                       zipfile.ZIP_DEFLATED)
    noms = ["index.html", "pont.js", "distance.js", "travail.js", "moteur.zip", "manifest.webmanifest", "icone.svg",
            "icone-180.png", "icone-192.png", "icone-512.png"] + [f"{PYODIDE}/{n}" for n in FICHIERS_PYODIDE]
    empreintes = {n: hashlib.sha256((sortie / n).read_bytes()).hexdigest() for n in noms}
    (sortie / "sw.js").write_text((tel / "sw.js").read_text(encoding="utf-8")
                                  .replace("@VERSION@", VERSION)
                                  .replace("@FICHIERS@", json.dumps(empreintes)), encoding="utf-8")
    return sortie


if __name__ == "__main__":
    print(construire(pyodide=sys.argv[1] if len(sys.argv) > 1 else None))
