# Dossier trading

Analyse une cryptomonnaie et propose des niveaux d'entrée et de sortie, en spot ou en
futures, à court, moyen et long terme. L'application ne prend **aucune position**.

**Sous Windows** : lancer `Installer-Analyse-Crypto.exe`, puis ouvrir « Analyse Crypto » depuis
le bureau. Rien d'autre n'est à installer.

Sinon, seul Python 3.9 ou plus récent est nécessaire. Commandes à lancer depuis ce dossier :

```bash
python3 -m analyse_crypto.web
python3 -m analyse_crypto SOL --mode futures --horizon moyen
python3 -m analyse_crypto BTC --source simulation
python3 -m analyse_crypto.backtest
python3 -m unittest discover tests
```

`--source simulation` utilise des prix **inventés**, uniquement pour essayer l'application.

La première commande ouvre l'application dans le navigateur (http://localhost:8000).
Options : `--port 8001`, `--source simulation`, et `--reseau` pour y accéder depuis un
téléphone du même Wi-Fi, à l'adresse IP de l'ordinateur (à éviter sur un réseau public).

## Contenu

- `config.json` : capital, risque par trade, ratio minimum, levier maximum, frais
- `analyse_crypto/donnees.py` : prix Binance (publics, sans clé) et simulation
- `analyse_crypto/indicateurs.py` : EMA, RSI, ATR, sommets et creux, niveaux
- `analyse_crypto/moteur.py` : tendance, plan de trade, taille de position
- `analyse_crypto/backtest.py` : test de la méthode sur l'historique
- `analyse_crypto/web.py` et `page.html` : interface web
- Lignes de tendance : les deux derniers sommets et creux comparés par le moteur, prolongés
- Mises à jour automatiques à l'ouverture (`maj.py`) depuis l'adresse de `depot.txt` ; publication avec
  `installateur/publier.py`
- Accès par téléphone sur le même Wi-Fi (`telephone.py`), désactivé par défaut, protégé par un code
- Supports et résistances : solidité (contacts, grande unité de temps), distance et tracé sur le graphique
- Grand graphique : bouton « Agrandir » / « Réduire » ou touche G
- Unités de temps du graphique : 1, 5, 15, 30 min, 1 h, 4 h, 1 jour, 1 semaine, 1 mois (sans effet sur l'analyse)
- Niveaux d'entrée et de sortie toujours affichés ; sans trade validé, ils sont marqués
  « scénario non validé » et ne sont pas un signal
- Compte démo (argent fictif, vrais prix) : trades manuels ou stratégie automatique, avec les
  règles de `backtest.py`, ouverture à l'entrée prévue ou au prix du marché, levier de x1 à x50 en futures avec liquidation simulée ; enregistré dans `%LOCALAPPDATA%\AnalyseCrypto\demo.json`
- « Trouver des opportunités » : environ 60 cryptos établies (`ETABLIES` dans `donnees.py`) ou votre liste
- Le bouton « Scanner ma liste » analyse toutes les cryptos de la liste sur les trois horizons
- `analyse_crypto/bureau.py` : application de bureau (fenêtre dédiée)
- `analyse_crypto/page.html` : écran de type plateforme (marchés, graphique, analyse)
- `installateur/` : construction de l'installateur Windows
- `LANCER.bat` : ancien lancement par double-clic, avec Python dans `python/`
- `tests/` : tests automatiques

## Limites

- **Aucun horizon n'a d'avantage démontré** (voir plus bas) : ne pas suivre les signaux à l'aveugle.
- Le prix de liquidation est une estimation ; seul celui de la plateforme fait foi.
- Binance refuse les données futures depuis certaines localisations (code 451).

## Test sur l'historique (22 décembre 2026)

BTC, ETH et SOL réunis, frais inclus. R = gain moyen par trade, en multiple du risque.

| Horizon | Mode | Trades | Gagnants | R moyen | Intervalle à 95 % |
|---|---|---|---|---|---|
| Court (3 ans) | spot | 470 | 28,5 % | -0,089 | -0,245 à +0,011 |
| Court (3 ans) | futures | 1135 | 29,2 % | -0,017 | -0,109 à +0,078 |
| Moyen (6 ans) | spot | 329 | 32,5 % | +0,094 | -0,071 à +0,213 |
| Moyen (6 ans) | futures | 574 | 31,4 % | +0,105 | -0,057 à +0,257 |
| Long (depuis 2018, SOL 2021) | spot | 95 | 37,9 % | +0,524 | +0,096 à +0,996 |
| Long (depuis 2018, SOL 2021) | futures | 127 | 36,2 % | +0,420 | +0,036 à +0,802 |

Contrôle sur des prix aléatoires sans frais : R = -0,007, donc pas de biais visible.

À garder en tête : peu de trades à long terme, cryptos corrélées et choisies aujourd'hui
parmi celles qui ont survécu, résultat long terme plus faible dans la seconde moitié.
Le mode futures utilise les prix du spot et ne compte pas le funding.
Les détails de chaque trade sont dans `resultats_backtest.json`.

### Vérification sur 22 autres cryptos

Liste fixée avant de voir les résultats, réglages inchangés : BNB, XRP, ADA, LTC, LINK, DOGE,
TRX, AVAX, DOT, ATOM, EOS, NEO, IOTA, XLM, ETC, DASH, ZEC, ALGO, VET, WAVES, XMR, FTT.

| Horizon | Mode | Trades | Gagnants | R moyen | Intervalle à 95 % |
|---|---|---|---|---|---|
| Moyen | spot | 1840 | 29,5 % | +0,052 | -0,119 à +0,195 |
| Moyen | futures | 4066 | 29,5 % | +0,067 | -0,034 à +0,166 |
| Long | spot | 425 | 32,9 % | +0,201 | -0,066 à +0,534 |
| Long | futures | 805 | 30,9 % | +0,093 | -0,102 à +0,308 |

L'avantage vu à long terme sur BTC, ETH et SOL n'est donc pas confirmé. En spot, il est nul
sur la seconde moitié des trades (+0,005), et nul aussi sans les 5 % de meilleurs trades.
Les intervalles sont calculés par trimestres entiers, car les cryptos bougent ensemble.

## Étapes

- [x] Récupération des prix
- [x] Moteur d'analyse et niveaux
- [x] Test sur l'historique
- [x] Interface web
