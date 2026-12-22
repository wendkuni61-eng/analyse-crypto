"""Prépare une mise à jour : python3 installateur/publier.py <dossier-du-depot> "Nouveauté 1" ...

Écrit `version.json` et l'archive du programme, à envoyer ensuite dans le dépôt public.
"""
import hashlib
import json
import sys
import zipfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from analyse_crypto import VERSION  # noqa: E402


def publier(depot, notes, racine=RACINE, version=VERSION):
    depot.mkdir(parents=True, exist_ok=True)
    nom = f"analyse-crypto-{version}.zip"
    fichiers = [f for f in sorted((racine / "analyse_crypto").iterdir()) if f.is_file()]
    fichiers += sorted(racine.glob("resultats_*.json"))
    with zipfile.ZipFile(depot / nom, "w", zipfile.ZIP_DEFLATED) as z:
        for f in fichiers:
            z.write(f, f.relative_to(racine).as_posix())
    empreinte = hashlib.sha256((depot / nom).read_bytes()).hexdigest()
    (depot / "version.json").write_text(json.dumps(
        {"version": version, "fichier": nom, "sha256": empreinte, "notes": notes},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return nom


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    print(publier(Path(sys.argv[1]), sys.argv[2:]))
