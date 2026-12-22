@echo off
title Analyse crypto
cd /d "%~dp0"
if not exist "python\python.exe" goto manquant
if not exist "analyse_crypto\web.py" goto manquant
echo.
echo   L'application s'ouvre dans votre navigateur.
echo   GARDEZ CETTE FENETRE OUVERTE pendant que vous l'utilisez.
echo   Pour arreter l'application, fermez cette fenetre.
echo.
"python\python.exe" -m analyse_crypto.web %*
echo.
echo   L'application s'est arretee.
pause
exit /b
:manquant
echo.
echo   Il manque des fichiers.
echo   Faites un clic droit sur le fichier ZIP, puis "Extraire tout",
echo   et relancez LANCER.bat depuis le dossier extrait.
echo.
pause
