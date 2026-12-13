# Transmission Claude Code — 13 décembre 2026

Document de reprise pour Codex, Claude Code ou Cursor. Registre de référence : `docs/roadmap/FINAL99_REGISTRY.md`.

## État vérifié au démarrage

- `main` : `7c8ebcff755a353445d734b35b1461c93433ae70` (#935), aucune PR ouverte, `ci` / `e2e-isolation` / `security-static` verts.
- Tête Alembic 0104. Backend local 7 321 tests (+ 69 subtests) ; frontend Vitest 464/464, `tsc` OK.
- Score officiel inchangé : **86/100**, NO-GO commercial / GO conditionnel pilote fermé.

## Livré dans cette session (non fusionné)

| Lot | PR | Branche | SHA | État |
|---|---|---|---|---|
| P01-A + P01-C partiel | #936 | `feature/final99-p01-a` | `0e5568d` | CI 9/9 verte, brouillon |
| P02-B + P02-D partiel | #937 | `feature/final99-p02-b` | `69db464` | CI 9/9 verte, brouillon |
| Registre + transmission | cette PR | `feature/final99-registry` | — | documentation |

Défauts réels trouvés et reproduits avant correction :
1. affectation d'une anomalie de roue à un compte sans droit de décision sur le site (conducteur, mécanicien, autre site) ;
2. prise en compte déclarée par un autre que l'affectataire ;
3. en base, site de décision et comptes acteur/affectataire non contraints (0104).

## Environnement local reproductible

PostgreSQL 16.16 + `postgresql-16-postgis-3`, `infra/db/init/00_bootstrap.sh` avec mots de passe éphémères, venv Python 3.12 (`pip install -e ".[dev]"`), variables `MF_ENV=test MF_DB_HOST=localhost MF_DB_PORT=5432 MF_DB_NAME=minefleet_test`. Pas de `pytest-xdist` : la suite complète tourne en série (~16-18 min).

## Ne pas reprendre en parallèle

Fichiers réservés : voir le registre. Toute nouvelle migration doit réviser 0105 (#937), ou se rebaser si #937 est abandonnée.

## Bloqué hors code

P10-C (paramètres GitHub du propriétaire), P11 (accès staging/OVH non fournis), P04-D / P07-D (matériel), P10-D (juriste), P06-B (labels physiques), P12-C/D (8 conditions GO).

## Prochaine action

1. Propriétaire : revoir #936 et #937 (indépendantes, fusion dans n'importe quel ordre).
2. Agent suivant : P01-B (réaffectation, justification de clôture, escalade) sur la base de #936 fusionnée ; puis P01-D (E2E navigateur du parcours décision).
3. Ne pas déployer, ne pas utiliser de données de production, ne pas lancer de démonstration publique.

## Mise à jour — second cycle parallèle (13 décembre 2026)

Quatre chantiers lancés en parallèle (agents, worktrees et bases `minefleet_<lot>_test` isolés) depuis `bfe9445` :

| Lot | PR | État |
|---|---|---|
| P09-D galerie responsive | #940 | fusionnée par le propriétaire |
| P10-A isolation RBAC/RLS | #942 | fusionnée par le propriétaire (`5ba8897`) |
| P01-B workflow Smart Wheel (migration 0106) | #941 | brouillon, en revue |
| P04-C sécurité machine IoT | #943 | brouillon, en revue |

Tête Alembic après fusion de #941 : 0106. Toute nouvelle migration doit la réviser.

Prochaines actions proposées : P01-B suite (route de lecture échéance/escalade dans la matrice), route HTTP d'ingestion IoT + cycle de vie des identifiants (P04-A/C), capteurs fictifs dans `seed-fictif` pour capturer le panneau Smart Wheel, alignement 404 du module minier, audit de création des contrats.
