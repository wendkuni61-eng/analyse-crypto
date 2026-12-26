# Dossier trading

Analyse une cryptomonnaie et propose des niveaux d'entrée et de sortie, en spot ou en
futures, à court, moyen et long terme. L'application ne prend **aucune position**.

**Sous Windows** : lancer `Installer-Analyse-Crypto.exe`, puis ouvrir « Analyse Crypto » depuis
le bureau. Rien d'autre n'est à installer.

Sinon, seul Python 3.9 ou plus récent est nécessaire. Commandes à lancer depuis ce dossier :

```bash
python3 -m analyse_crypto.web
python3 -m analyse_crypto SOL --mode futures --horizon moyen --strategie cassure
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
- `analyse_crypto/bourses.py` : prix Bybit et OKX (publics, sans clé), et choix de la plateforme
- `analyse_crypto/indicateurs.py` : EMA, RSI, ATR, sommets et creux, niveaux
- `analyse_crypto/moteur.py` : tendance, plan de trade, taille de position
- `analyse_crypto/strategies.py` : stratégies au choix (Cassure, Croisement, Rebond ; Repli est dans `moteur.py`)
- `analyse_crypto/backtest.py` : test des stratégies sur l'historique
- `analyse_crypto/web.py` et `page.html` : interface web
- Lignes de tendance : les deux derniers sommets et creux comparés par le moteur, prolongés
- Mises à jour automatiques à l'ouverture (`maj.py`) depuis l'adresse de `depot.txt` ; publication avec
  `installateur/publier.py`
- Accès par téléphone sur le même Wi-Fi (`telephone.py`), désactivé par défaut, protégé par un code
- Supports et résistances : solidité (contacts, grande unité de temps), distance et tracé sur le graphique
- Position tracée à droite du graphique : zone verte de l'entrée au dernier TP, zone rouge jusqu'au SL, en
  pointillés si le trade n'est pas validé ; supports en vert, résistances en rouge
- Alertes : l'application ouverte analyse votre liste toutes les 5 minutes et prévient (Windows, écran, son)
  quand un trade est validé, puis quand le prix atteint son entrée
- Téléphone et fenêtre étroite : un écran à la fois, avec un menu en bas (Marchés, Graphique, Analyse, Trouver, Démo)
- Grand graphique : bouton « Agrandir » / « Réduire » ou touche G
- Unités de temps du graphique : 1, 5, 15, 30 min, 1 h, 4 h, 1 jour, 1 semaine, 1 mois (sans effet sur l'analyse)
- Niveaux d'entrée et de sortie toujours affichés ; sans trade validé, ils sont marqués
  « scénario non validé » et ne sont pas un signal
- Compte démo (argent fictif, vrais prix) : trades manuels ou stratégie automatique, avec les
  règles de `backtest.py`, ouverture à l'entrée prévue ou au prix du marché, levier de x1 à x50 en futures avec liquidation simulée ; enregistré dans `%LOCALAPPDATA%\AnalyseCrypto\demo.json`
- Version téléphone sans PC (dossier `docs/`, publiée par GitHub Pages) : le même moteur Python, exécuté dans le navigateur par Pyodide ; construite par `python3 installateur/publier_telephone.py`
- Alertes de prix, de positions démo (ordre exécuté, stop loss, take profit) et de signaux, tant que l'application est ouverte ; sur Android, les notifications passent par le service worker
- Alertes application fermée : `.github/workflows/alertes.yml` lance `distance/veille.py` toutes les 10 minutes si le secret `ALERTES` existe ; le téléphone crée ses clés, envoie ses réglages chiffrés par ntfy.sh et reçoit des notifications Web Push
- « Relier le téléphone » (dans « Mes positions ») : un seul carré à scanner sur le Wi-Fi, puis le compte démo du PC et du téléphone se synchronisent tout seuls (`synchro.py`), chiffrés, par le relais public ntfy.sh (250 messages par jour et par adresse internet, oubliés après 12 h). Si chacun a agi de son côté, les deux comptes sont réunis ; l'automatique ne tourne que sur un appareil
- « Mes positions » : cryptos achetées, ordres en attente et trades en cours, avec leur gain ou perte
- « Acheter » : achat spot du montant voulu, au marché, en buy limit ou en stop limit, puis vente au marché, en sell limit, en stop limit ou par stop loss et take profit, avec l'argent fictif du compte démo
- Gestes sur le graphique (téléphone, tablette) : un doigt pour remonter le temps, deux doigts pour zoomer, appui pour lire une bougie
- « Outils d'analyse » (à gauche, ou bouton bleu « Outils » au-dessus du graphique) : indicateurs (EMA, Bollinger, VWAP, Fibonacci, RSI, MACD, stochastique) et tracés à la main (toucher un tracé pour le déplacer, le modifier ou le supprimer), gardés par crypto dans le navigateur ; affichage seulement, sans effet sur les stratégies
- « Trouver des opportunités » : les cryptos connues (`cryptos.py`) assez échangées, ou votre liste
- Automatique du compte démo : 1 à 10 % du capital par trade (réglable, 5 % au départ) ; `analyse_crypto/tri.py` garde les couples stratégie + horizon positifs dans les tests passés et écarte ceux qui perdent (historique, ou 100 trades démo)
- Analyse complète (`analyse_crypto/zones.py`, bouton « Analyser ») : 4 stratégies sur 3 horizons, jusqu'à 4 zones à surveiller tracées, puis attente avec alertes (application ouverte ou à distance). Une zone n'est pas un signal
- « Acheter » se remplit avec l'analyse : type d'ordre, entrée, stop loss et take profit de la meilleure zone d'achat, modifiables ; de même pour « Ajouter SL / TP »
- « Sécuriser les gains » (compte démo, actif au départ) : dès +2 % depuis l'entrée, +3 % pour l'automatique (ou le risque pris, s'il est plus petit), même sans stop loss, le stop passe au-dessus de l'entrée et garde au moins 30 % du meilleur gain. Tests avec cette règle : `resultats_proteges.json` (`backtest --proteger`, court terme calculé à part). Plus de trades gagnants, mais un gain moyen plus faible dans la plupart des cas Choix « Laisser grandir les gains » : la protection attend que le gain égale le risque pris (+5 % sans stop loss)
- Achat sans signal, sans stop loss, à court terme ou avec Rebond : un avertissement rouge donne les raisons et demande un deuxième toucher
- Marchés : « Ma liste » (100 au plus, suivie par les alertes et la démo) et « Toutes » (toutes les cryptos en USDT de la plateforme, sans les actions ni les stablecoins), recherche par nom ou symbole
- Le bouton « Scanner ma liste » analyse toutes les cryptos de la liste sur les trois horizons
- `analyse_crypto/bureau.py` : application de bureau (fenêtre dédiée)
- `analyse_crypto/page.html` : écran de type plateforme (marchés, graphique, analyse)
- `installateur/` : construction de l'installateur Windows
- `LANCER.bat` : ancien lancement par double-clic, avec Python dans `python/`
- `tests/` : tests automatiques

## Limites

- **Aucune stratégie n'a d'avantage démontré** (voir plus bas) : ne pas suivre les signaux à l'aveugle.
- Le prix de liquidation est une estimation ; seul celui de la plateforme fait foi.
- Binance refuse les données futures depuis certaines localisations (code 451), Bybit toutes ses données (code 403).
- Les tests sur l'historique ont été faits avec les prix Binance.

## Stratégies au choix

Chaque stratégie a ses propres critères, son plan et ses résultats mesurés (`strategies.py`).

| Stratégie | Signal (unité d'entrée) | Stop | Sorties |
|---|---|---|---|
| Repli | Retour sur un niveau, dans le sens de la grande tendance | Niveau et 1 ATR | Niveaux suivants |
| Cassure | Clôture hors des 20 bougies précédentes, volume au-dessus de la moyenne | 2 ATR | 2 et 4 fois le stop |
| Croisement | EMA20 croisant l'EMA50 depuis 3 bougies au plus | 2 ATR | 2 et 4 fois le stop |
| Rebond | Clôture hors des bandes de Bollinger (20, 2), RSI sous 30 ou au-dessus de 70 | 1 ATR | Moyenne, puis bande opposée |

Pour toutes : jamais contre la grande tendance, jamais de vente en spot, premier gain net d'au moins
1,5 fois le risque. Réglages classiques, fixés avant le test et non retouchés ensuite.

### Test sur l'historique (2026-12-23, 25 cryptos, frais inclus)

R = gain moyen par trade, en multiple du risque. L'intervalle strict tient compte des 24 comparaisons
(Bonferroni) : plus on essaie de stratégies, plus l'une paraît bonne par hasard.

| Horizon | Stratégie | Mode | Trades | Gagnants | R moyen | Intervalle à 95 % | Intervalle strict |
|---|---|---|---|---|---|---|---|
| Court | Repli | spot | 3425 | 27,4 % | -0,060 | -0,171 à +0,017 | -0,246 à +0,049 |
| Court | Repli | futures | 8678 | 27,4 % | -0,040 | -0,077 à -0,007 | -0,099 à +0,009 |
| Court | Cassure | spot | 5176 | 33,8 % | -0,071 | -0,203 à +0,056 | -0,283 à +0,118 |
| Court | Cassure | futures | 9933 | 35,6 % | +0,028 | -0,031 à +0,081 | -0,059 à +0,109 |
| Court | Croisement | spot | 2861 | 31,1 % | -0,148 | -0,267 à -0,037 | -0,335 à +0,029 |
| Court | Croisement | futures | 5569 | 34,2 % | -0,017 | -0,105 à +0,066 | -0,152 à +0,112 |
| Court | Rebond | spot | 3453 | 21,2 % | -0,284 | -0,439 à -0,088 | -0,502 à +0,027 |
| Court | Rebond | futures | 7317 | 22,6 % | -0,134 | -0,233 à -0,015 | -0,285 à +0,050 |
| Moyen | Repli | spot | 2166 | 30,0 % | +0,060 | -0,101 à +0,191 | -0,230 à +0,245 |
| Moyen | Repli | futures | 4636 | 29,7 % | +0,069 | -0,027 à +0,163 | -0,076 à +0,218 |
| Moyen | Cassure | spot | 2959 | 35,2 % | +0,067 | -0,087 à +0,200 | -0,189 à +0,262 |
| Moyen | Cassure | futures | 4747 | 34,9 % | +0,065 | -0,015 à +0,144 | -0,058 à +0,187 |
| Moyen | Croisement | spot | 1284 | 37,1 % | +0,088 | -0,124 à +0,318 | -0,241 à +0,436 |
| Moyen | Croisement | futures | 2431 | 38,4 % | +0,127 | +0,017 à +0,257 | -0,054 à +0,340 |
| Moyen | Rebond | spot | 1843 | 23,9 % | -0,105 | -0,253 à +0,080 | -0,318 à +0,198 |
| Moyen | Rebond | futures | 4401 | 22,9 % | -0,097 | -0,197 à +0,026 | -0,249 à +0,095 |
| Long | Repli | spot | 520 | 33,8 % | +0,261 | -0,013 à +0,567 | -0,108 à +0,733 |
| Long | Repli | futures | 932 | 31,5 % | +0,136 | -0,060 à +0,335 | -0,144 à +0,459 |
| Long | Cassure | spot | 657 | 41,4 % | +0,350 | +0,089 à +0,544 | -0,069 à +0,637 |
| Long | Cassure | futures | 940 | 38,1 % | +0,178 | -0,021 à +0,362 | -0,149 à +0,466 |
| Long | Croisement | spot | 228 | 45,2 % | +0,443 | -0,010 à +0,869 | -0,275 à +1,119 |
| Long | Croisement | futures | 413 | 45,8 % | +0,319 | +0,047 à +0,606 | -0,101 à +0,775 |
| Long | Rebond | spot | 341 | 26,4 % | -0,018 | -0,327 à +0,362 | -0,474 à +0,711 |
| Long | Rebond | futures | 1176 | 18,8 % | -0,250 | -0,417 à -0,036 | -0,503 à +0,094 |

**Aucune stratégie n'a d'avantage démontré** avec l'intervalle strict. Croisement et Cassure sont les plus
encourageantes à long terme, Rebond est négative presque partout. Les cryptos testées ont survécu et ont
beaucoup monté sur la période, ce qui flatte les achats. Les futures utilisent les prix du spot, sans funding.

## Premiers tests de la stratégie Repli (22 décembre 2026)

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
