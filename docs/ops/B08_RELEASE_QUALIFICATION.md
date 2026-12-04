# B08 — Qualification opérationnelle

Baseline candidate : 9c6fb1ac87be2b8d1a527ebdd894b799a28c9ce3.

## Gates

- Vérifier les signatures et attestations des images candidates et rollback.
- Restaurer une sauvegarde récente dans un réseau et volume isolés.
- Vérifier le schéma initial, migrer vers 0094, puis vérifier intégrité, RLS et volumes.
- Exécuter les parcours métier avec la nouvelle API et le nouveau frontend.
- Rejouer les mêmes parcours avec les anciennes images sur le schéma migré.
- Utiliser exclusivement des comptes fictifs autorisés ; préserver MFA et TLS.
- Ne pas réutiliser de secrets de production dans des environnements non autorisés.
- Vérifier les identifiants des conteneurs actifs avant/après l'exercice.
- Détruire les ressources temporaires après collecte des preuves non sensibles.

## Couverture

business-smoke.py couvre SPA, assets, PMTiles, login, profil, sites, flotte,
missions, zones, alertes et positions GPS. Il ne couvre pas toutes les opérations
d'écriture, la maintenance, le carburant, les pneus, HSE ou la finance.

Compléter les scénarios sur la copie isolée : création et lecture d'une mission,
cycle d'ordre de travail, mouvements carburant, inspection HSE, contrôle des droits
et isolation inter-tenant. Comparer les résultats avant/après rollback applicatif.
Aucun downgrade de la base ni changement sur le staging actif pendant l'exercice.

## Décision

NO-GO si un contrôle obligatoire échoue ou reste non exécuté. Le smoke technique
health/ready ne remplace pas une qualification métier. L'approbation explicite du
déploiement reste obligatoire. Aucune preuve d'exécution n'est créée par ce document.
