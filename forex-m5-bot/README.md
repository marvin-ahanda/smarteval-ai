# ForexM5Bot

Un robot de trading MetaTrader 5 (Expert Advisor) entièrement automatique, en M5, sur EURUSD, GBPUSD et USDJPY. Il analyse, entre, gère et sort seul. Les règles exactes sont dans [STRATEGIE.md](STRATEGIE.md).

> **À lire d'abord.** Aucune stratégie ne garantit un gain, et la majorité des comptes Forex particuliers perdent de l'argent. Ce bot n'a **pas encore été testé sur données réelles** (voir « Valider avant de risquer de l'argent »). Utilisez-le en compte démo jusqu'à ce que les tests ci-dessous soient concluants.

## Contenu

| Fichier | Rôle |
|---|---|
| `mql5/ForexM5Bot.mq5` | Le robot, à compiler dans MetaEditor |
| `STRATEGIE.md` | Les règles de la stratégie, en clair |
| `research/` | Le même système en Python : backtest et tests automatiques |

## Ce dont vous avez besoin

**MetaTrader 5 en version ordinateur (Windows ou Mac), pas la version web.** Le terminal web MT5 ne peut pas faire tourner de robot. MetaEditor, qui compile le robot, est installé avec MT5 desktop. Téléchargez MT5 depuis le site de votre broker et connectez-vous à votre compte démo.

## Installation pas à pas

1. Dans MT5 desktop : **Fichier > Ouvrir le dossier des données**. Ouvrez `MQL5`, puis `Experts`. Copiez-y `ForexM5Bot.mq5`.
2. Appuyez sur **F4** pour ouvrir MetaEditor. Dans le Navigateur à gauche, double-cliquez sur `Experts > ForexM5Bot.mq5`, puis appuyez sur **F7** pour compiler. En bas, l'onglet « Erreurs » doit afficher `0 errors`. Sinon, copiez les messages d'erreur et donnez-les à Claude.
3. Revenez dans MT5. Ouvrez un graphique **EURUSD en M5**. Glissez `ForexM5Bot` depuis le Navigateur (section Expert Advisors) sur ce graphique.
4. Dans la fenêtre qui s'ouvre, onglet **Commun** : cochez « Autoriser le trading algorithmique ». Onglet **Paramètres d'entrée** : réglez les deux valeurs du point suivant.
5. **Heure du serveur.** Le bot doit savoir quelle heure il est à Londres :
   - `InpServerGmtBase` : décalage du serveur en hiver. Pour la plupart des brokers, c'est `2` (GMT+2 en hiver, GMT+3 en été).
   - `InpDstRule` : `DST_US` pour ces brokers (cas le plus courant).
   - Pour vérifier : l'heure de la « Surveillance du marché » moins l'heure GMT réelle donne le décalage du jour.
   - Si votre broker ajoute un suffixe aux symboles (ex. `EURUSD.m`), mettez `.m` dans `InpSymbolSuffix`.
6. Cliquez sur le bouton **Trading algo** dans la barre d'outils : il doit être vert. En haut à droite du graphique, une icône de chapeau bleu signifie que le bot tourne. L'état du bot s'affiche en haut à gauche du graphique, et ses décisions dans l'onglet **Experts** en bas.

Un seul graphique suffit : le bot trade lui-même les 3 paires.

## Valider avant de risquer de l'argent

### 1. Strategy Tester de MT5 (indispensable)

**Affichage > Testeur de stratégie** (Ctrl+R), puis :
- Expert : `ForexM5Bot` ; Symbole : `EURUSD` ; Période : `M5`.
- Dates : les **3 dernières années**.
- Modélisation : **« Chaque tick basé sur des ticks réels »**. Les autres modes donnent des résultats trop optimistes en M5.
- Dépôt : votre capital prévu ; Délai : « Délai aléatoire ».
- Le testeur charge automatiquement GBPUSD et USDJPY, puisque le bot les trade.

Lisez le rapport. Pour passer en démo, il faut au minimum :

| Critère | Seuil minimum |
|---|---|
| Nombre de trades | 300 ou plus |
| Profit factor | 1,20 ou plus |
| Drawdown maximal (equity) | 20 % ou moins |
| Résultat | positif sur chaque année prise séparément, pas seulement au total |

Si ces seuils ne sont pas atteints, ne passez pas en réel. Changez un seul paramètre à la fois et notez chaque essai. Pour éviter de « suradapter » la stratégie au passé, utilisez l'option **Forward** du testeur (1/3) : un réglage n'est valable que s'il reste bon sur la période forward, qu'il n'a jamais vue.

### 2. Backtest Python (contrôle croisé, facultatif)

Dans MT5 desktop : **Affichage > Symboles**, onglet **Barres**. Choisissez EURUSD, période M5, les 3 dernières années, cliquez sur **Requête**, puis sur **Exporter les barres**. Enregistrez sous `data/EURUSD_M5.csv`. Faites de même pour GBPUSD et USDJPY. Ensuite :

```bash
cd research
pip install pandas numpy pytest
python -m pytest -q tests                    # 8 tests, dont 2 anti-biais
python backtest.py --data ../data            # la stratégie
python backtest.py --data ../data --baseline # contrôle : mêmes règles, entrées au hasard
```

La stratégie n'a d'intérêt que si elle fait **nettement mieux que la ligne de base au hasard** (`--baseline`) après coûts. Sinon, ses gains viennent de la gestion du risque ou du hasard, pas de ses signaux.

### 3. Compte démo

Au moins 4 semaines, ou 100 trades, avant toute décision. Comparez les résultats en démo avec ceux du testeur sur la même période. Un gros écart signale un problème d'exécution : spread, glissement ou heure du serveur.

## Faire tourner le bot 24 h/24

Le bot ne fonctionne que si MT5 desktop est ouvert et connecté. Deux options :
- **VPS MQL5 intégré** (environ 10 à 15 $ par mois) : clic droit sur le compte dans le Navigateur, puis « Enregistrer un serveur virtuel ». MT5 y copie le graphique et le bot. Le plus simple.
- **VPS Windows** loué ailleurs, avec MT5 installé dessus.

## Sécurités intégrées

- Chaque position a un stop-loss et un objectif enregistrés chez le broker. Si MT5 se coupe, les positions restent protégées.
- Coupe-circuit : à 15 % de drawdown, le bot ferme tout et s'arrête définitivement. Pour le relancer : `InpResetKillSwitch = true`, une seule fois, puis remettre `false`.
- Le bot ne touche jamais aux trades que vous ouvrez à la main (numéros magiques 260501 et 260502).

## Limites connues

- Le filtre d'actualités ne fonctionne qu'en réel ou en démo : le calendrier économique n'existe pas dans le testeur.
- Sous 500 $, le lot minimum (0,01) peut faire risquer jusqu'à 1,5 fois la cible sur certains trades. Au-delà, le trade est ignoré.
- Le backtest Python compte la perte journalière et le drawdown sur les trades clôturés. Le bot, lui, surveille aussi les pertes en cours, donc il s'arrête plus tôt.
- L'EA n'a pas pu être compilé dans l'environnement où il a été écrit (MetaEditor n'existe que sur Windows et Mac). La première compilation (étape 2 de l'installation) est donc le premier vrai contrôle.
