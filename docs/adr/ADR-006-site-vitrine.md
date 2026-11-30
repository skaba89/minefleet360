# ADR-006 — Site vitrine statique et isolé

**Date** : 1er décembre 2026. **Statut** : proposé.

## Contexte

Le site public doit être référençable, rapide sur réseau faible et sans accès aux données opérationnelles.
L'application (`frontend/`) est une SPA authentifiée : elle n'est pas réutilisée ni migrée.

## Décisions

1. **Astro en génération statique**, dans `website/`, sans lien de code avec `frontend/` ni `backend/`. Aucun script
   côté navigateur, donc CSP `default-src 'none'`. Next.js écarté : serveur Node permanent sans besoin.
2. **Français et anglais dans la même entrée de contenu** : une traduction manquante casse le build.
   Ajouter une langue demande d'étendre `langs`, `t()` et les paires de textes.
3. **Statut adossé à une preuve** : un module `available` doit citer des tests existants du dépôt. Le test vérifie
   l'existence du fichier, pas la justesse de la phrase commerciale : la relecture humaine reste nécessaire.
4. **Fermé par défaut** : `noindex`, formulaire masqué. Construire une image indexable ou ouverte aux prospects
   échoue tant que `src/content/site.json` n'est pas complété et `legalApproved` posé par une personne habilitée.
5. **Contenu versionné dans git** : brouillon (branche), prévisualisation (build), validation (PR), historique et
   retour arrière (revert). **Ce n'est pas le CMS demandé au §20** : ni interface d'édition, ni rôles, ni médiathèque.
   Le CMS reste à faire, après choix entre outil auto-hébergé et interface maison.
6. **Aucune photo ni capture** tant que les droits et l'absence de donnée réelle ne sont pas vérifiés.
   `mining-login.png` n'est pas repris : sa provenance n'est pas documentée.

## Conséquences

- Aucun déploiement, DNS ou proxy modifié. L'image n'est pas publiée par `release-images`.
- Les polices sont servies localement (Archivo, licence OFL).
