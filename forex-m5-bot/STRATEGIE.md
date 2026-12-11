# Stratégie ForexM5Bot : règles exactes

Version 1.0. Unité de temps : M5. Paires : EURUSD, GBPUSD, USDJPY.
Les heures sont en **heure de Londres**, sauf mention « GMT ».
Le code de référence est `research/strategy.py`. L'EA `mql5/ForexM5Bot.mq5` applique les mêmes règles.

## Idée générale

Le bot combine deux comportements connus du marché des changes :

1. **La volatilité augmente fortement à l'ouverture de Londres.** Pendant la nuit (session asiatique), EURUSD, GBPUSD et USDJPY bougent peu et forment un « range ». À l'ouverture de Londres, le prix sort souvent de ce range avec de l'élan. Le module A joue cette sortie.
2. **Une tendance de fond continue souvent après une petite correction.** Quand la tendance H1 est nette, le module B achète les replis (ou vend les rebonds) sur le M5, au moment où le prix repart dans le sens de la tendance.

Les deux modules ont des stops de 6 à 30 pips. C'est voulu : en M5, le spread (environ 1 pip) mange une grosse part d'un trade de 3 pips. Il pèse beaucoup moins sur un trade de 15 pips.

## Module A : cassure du range asiatique

1. **Range** : plus haut et plus bas des barres M5 de 00:00 à 07:00. Il faut au moins 60 barres (sinon données incomplètes, pas de trade).
2. **Filtre de largeur** : le range doit mesurer entre 15 % et 60 % de l'ATR(14) journalier, et au moins 10 pips. Un range trop étroit donne de fausses cassures ; un range trop large veut dire que le mouvement du jour est déjà fait.
3. **Niveaux** : achat à plus haut + 1 pip, vente à plus bas − 1 pip. Ce sont des ordres « virtuels » : l'EA envoie un ordre au marché quand le prix touche le niveau. Il n'y a pas d'ordre en attente chez le broker.
4. **Filtre de tendance** : achat seulement si l'EMA 50 H1 est au-dessus de l'EMA 200 H1 ; vente seulement dans le cas inverse.
5. **Fenêtre** : de 07:00 à 10:30. Un seul trade A par paire et par jour.
6. **Stop** : à 50 % de la largeur du range (+1 pip) de l'autre côté du prix d'entrée. **Objectif** : 2 fois le risque (2R).
7. **Sortie forcée** à 16:00 si ni le stop ni l'objectif n'est touché.

## Module B : pullback dans la tendance H1

1. **Tendance H1 haussière** : EMA 50 au-dessus de l'EMA 200, dernière clôture H1 au-dessus de l'EMA 50, ADX Wilder(14) ≥ 20. Pour une tendance baissière, c'est l'inverse. Sinon, pas de trade B.
2. **Sur le M5**, l'EMA 20 doit être du bon côté de l'EMA 50.
3. **Pullback** : dans les 6 dernières barres, le prix a touché l'EMA 20 et le RSI(14) est descendu à 40 ou moins (monté à 60 ou plus en vente).
4. **Signal** : la barre qui vient de clôturer est haussière, clôture au-dessus de l'EMA 20 et au-dessus du plus haut de la barre précédente (miroir pour la vente). Entrée au marché à l'ouverture de la barre suivante.
5. **Stop** : sous le plus bas des 10 dernières barres, moins 0,3 ATR(14) M5. Au minimum 6 pips. Si le stop dépasse 4 ATR, le trade est ignoré.
6. **Objectif** : 2R. **Fenêtre de signal** : de 07:00 à 15:30. **Sortie forcée** à 19:00.
7. Après une perte, le module B attend 6 barres (30 minutes) sur cette paire.

## Gestion commune des positions

- À +1R de gain, le stop passe au prix d'entrée + 0,5 pip (break-even).
- Une seule position à la fois par paire.
- Pas d'entrée si le spread dépasse 2 pips.
- Pas d'entrée de 20:30 à 23:00 GMT : c'est le changement de jour (rollover), où les spreads s'élargissent.
- Vendredi : dernière entrée à 16:00 GMT. Tout est fermé à 20:00 GMT, donc aucune position n'est gardée le week-end.
- En réel, pas d'entrée 30 minutes avant ou après une actualité à fort impact sur l'une des deux devises de la paire (calendrier économique MQL5).

## Gestion du risque (dans le code, jamais modifiée par le bot)

| Règle | Valeur | Effet |
|---|---|---|
| Risque par trade | 0,75 % du solde | Taille du lot calculée pour perdre 0,75 % si le stop est touché |
| Lot minimum | accepté s'il risque au plus 1,5 fois la cible | Sinon le trade est ignoré (important sous 500 $) |
| Positions simultanées | 3 au maximum | Toutes paires confondues |
| Même sens sur le dollar | 2 au maximum | Acheter EURUSD et GBPUSD revient à vendre deux fois le dollar |
| Perte journalière | 3 % | Tout est fermé, reprise le lendemain |
| Drawdown maximal | 15 % depuis le plus haut | Arrêt total, réarmement manuel uniquement |

## Ce qui reste à prouver

Ces règles sont des **hypothèses**. Elles reposent sur des comportements de marché connus, mais aucun backtest sur données réelles n'a encore été fait. L'accès aux données historiques était bloqué depuis l'environnement de développement. Les paramètres sont des valeurs de départ raisonnables, pas des valeurs optimisées. Voir `README.md`, section « Valider avant de risquer de l'argent ».
