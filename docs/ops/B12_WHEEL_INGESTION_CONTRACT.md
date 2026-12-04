# B12 — Smart Wheel Safety : contrat d'intégration proposé

Statut : conception à valider avant ingestion réelle. Le registre et WheelMeasurement existent ; ce document ne constitue pas une preuve de collecte physique.

## Flux cible

Capteur → passerelle authentifiée → adaptateur fabricant → validation WheelMeasurement → transaction PostgreSQL → lecture supervisée et alertes.

## Exigences avant ouverture de l'API

- Identité machine distincte des comptes humains, secret rotatif et révocable, transport TLS.
- Résoudre tenant, site, capteur et provenance côté serveur ; ne jamais faire confiance aux identifiants de périmètre du payload.
- Vérifier entitlement, passerelle et capteur actifs, et correspondance du type de capteur.
- Clé d'idempotence unique par tenant, capteur et identifiant événement ; conflit explicite si même clé et contenu différent.
- Horodatage UTC mesuré distinct de l'heure de réception ; rejeter les dates futures hors tolérance configurée.
- Limiter taille, débit et nombre de mesures ; journaliser les refus sans secrets.
- RLS FORCE, références composites tenant/site, index temporels, rétention documentée.
- Séparer simulation et mesures physiques. Aucune commande physique via ce flux.
- Ne pas inventer de seuil de pression ou température : validation fabricant, modèle de pneu, charge et conditions d'utilisation nécessaires.

## Recette bloquante

| Scénario | Attendu |
|---|---|
| Secret absent, invalide ou révoqué | Refus sans écriture |
| Capteur autre tenant/site | Refus sans fuite |
| Option commerciale inactive | Refus |
| Rejeu identique concurrent | Une seule mesure |
| Rejeu avec contenu différent | Conflit |
| Valeur non finie ou type incompatible | Refus |
| Mesure simulée | Provenance visible, jamais présentée physique |
| Échec transaction | Aucune écriture partielle |
| Perte de connexion | Pas de position ou mesure inventée |

Avant activation physique : protocole constructeur, échantillons réels anonymisés, politique de clés et essai sur banc. Aucun SLA ni seuil de sécurité certifié à ce stade.
