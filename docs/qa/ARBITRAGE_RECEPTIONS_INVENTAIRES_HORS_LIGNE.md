# Dossier d'arbitrage — réceptions et inventaires carburant hors ligne (§11.5)

- **Objet** : préparer l'arbitrage restant du document de continuité §11.5 — « réceptions/inventaires
  carburant hors ligne (écritures de stock) **ou** retour au protocole pilote » — avec l'état réel du
  code, les options, leurs implications et une recommandation motivée. La décision reste humaine
  (propriétaire produit + finance pour la valorisation) ; rien n'est implémenté avant arbitrage.
- **État réel constaté dans main (30 nov 2026)** :
  - domaine carburant complet côté serveur : `fuel_tank`, `fuel_pump`, `fuel_pump_meter_reading`,
    `fuel_stock_alert`, `fuel_supplier`, `fuel_purchase_order`, `fuel_purchase_decision` (4 yeux),
    `fuel_purchase_receipt`, `fuel_issue`, `fuel_issue_decision`, `fuel_stocktake`,
    `fuel_stock_movement`, anomalies pompe (`app/fuel/models.py`) ;
  - l'**outbox terrain** (phase 4 hors ligne, #482-#485) couvre incidents, inspections HSE, relevés
    de compteur, signalements de panne et étapes de mission — verrou Web Locks par compte,
    `Idempotency-Key = operationId`, accusés exigés, rejets affichés ;
  - le lot carburant hors ligne a ajouté **`/fuel/issues`** à l'outbox (idempotence complète,
    rejeu → même sortie, clé liée au compte, 403 avant réservation) — **mais ni les réceptions
    (`FuelPurchaseReceipt`) ni les inventaires (`FuelStocktake`/`FuelStockMovement`) ne sont
    capturables hors ligne** : c'est exactement le §11.5.

## 1. Les trois options

### Option A — écritures de stock hors ligne complètes

Réceptions **et** inventaires dans l'outbox, mutatrices de stock.

- **Pour** : continuité d'usage totale en zone blanche (le même cas que le GPS hors ligne).
- **Contre** : le client devrait tenir un solde pour aider la saisie — deux agents hors ligne
  simultanés divergent ; la valorisation et l'alerte de stock se calculent côté serveur, donc
  l'« écriture de stock » côté client est un leurre dangereux ; rapprochement compteur/stock et
  décisions 4 yeux rendent la réconciliation post-hors-ligne complexe à recetter.

### Option B — retour au protocole pilote (tout en ligne)

Réceptions et inventaires en ligne uniquement pendant le pilote.

- **Pour** : cohérence comptable immédiate (le serveur calcule tout), périmètre de recette réduit,
  aucun nouveau code avant le pilote.
- **Contre** : rupture d'usage documentée — les sites miniers ont des zones blanches réelles
  (c'est la motivation même du contrat GPS hors-ligne durable) ; un réceptionnaire sur site ne
  pourra pas saisir sa réception jusqu'au retour du réseau.

### Option C — hybride « événement » (recommandée)

Réceptions **hors ligne** sous forme d'**événement append-only** (jamais un solde) ; inventaires
en ligne uniquement.

- **Principe** : le client hors ligne soumet un **événement de réception** (livraison constatée :
  fournisseur, produit, quantité mesurée, horodatage terrain, pièce jointe photo du bon) —
  exactement le modèle déjà prouvé de `/fuel/issues`. **Le serveur est seul détenteur du stock** :
  à l'arrivée (réseau), il recalcule `FuelStockMovement` et l'alerte, dans la même transaction.
- **Inventaires en ligne** : un stocktake est une lecture de niveau + rapprochement avec les
  mouvements — faisable en ligne après déplacement ; le relevé de compteur pompe est **déjà**
  capturable hors ligne (outbox) et alimente le rapprochement.
- **Pour** : réutilise l'infrastructure prouvée (idempotence, accusés, rejets affichés, Web Locks) ;
  aucun solde client ; réconciliation simple (événements ordonnés à l'arrivée) ; l'inventaire
  reste là où sa précision comptable exige le serveur.
- **Contre** : la réception arrivée « tardive » doit composer avec les mouvements intermédiaires
  (ordre d'application à définir et tester — concurrence + rapprochement) ; recette dédiée requise.

## 2. Conditions de garde-fou (identiques à celles déjà prouvées, non négociables)

1. `Idempotency-Key = operationId` avec rejeu → même sortie et `IDEMPOTENCY_KEY_REUSED` (422) sur
   clé réutilisée avec corps altéré — motif `/fuel/issues`.
2. Accusé complet exigé avant effacement local ; rejets **affichés** à l'utilisateur, jamais muets.
3. Clé liée au compte (deux réceptionnaires → deux réceptions).
4. Aucun calcul de solde côté client ; l'alerte de stock reste serveur.
5. Test de concurrence : deux réceptions hors ligne du même réservoir rejouées dans le désordre →
   le serveur les applique dans un ordre déterministe documenté (piste d'audit conservée).
6. Recette : la chaîne « capture hors ligne → perte réseau → retour → réconciliation → rapprochement
   compteur » rejouée sur staging (cahier #628, modèle scénario 6).

## 3. Recommandation (pour arbitrage, non appliquée)

**Option C**, bornée par les conditions §2, en **deux tranches** : ① réceptions hors ligne
(événement) ; ② décision séparée sur les inventaires après le pilote (les relevés de compteur hors
ligne suffisent au rapprochement terrain pendant le pilote). Si l'arbitrage refuse, **B** est le
repli zero-code documenté — jamais A en un seul lot.

| Décision | Qui | Consignée où |
|---|---|---|
| Choisir A, B ou C | propriétaire produit + finance | ce fichier (colonne décision) puis §11.5 du document de continuité |
| Transfert ① en lot | même arbitre après accord | PR dédiée avec tests concurrence/rapprochement + CI 9/9 |
