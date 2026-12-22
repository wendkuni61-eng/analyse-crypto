#!/bin/sh
# Construit l'installateur Windows. Usage : construire.sh <python-windows> <sortie.exe>
# <python-windows> : dossier « tools » du paquet NuGet officiel « python ». Requiert nsis.
set -eu
ici=$(cd "$(dirname "$0")" && pwd); racine=$(dirname "$ici")
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
cp -r "$1" "$tmp/python"
cp -r "$racine/analyse_crypto" "$racine/config.json" "$racine"/resultats_*.json "$ici/icone.ico" "$tmp/"
rm -rf "$tmp/analyse_crypto/__pycache__"
version=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$racine/analyse_crypto/__init__.py")
makensis -V2 -INPUTCHARSET UTF8 "-DSOURCE=$tmp" "-DSORTIE=$2" "-DVERSION=$version" "$ici/installateur.nsi"
