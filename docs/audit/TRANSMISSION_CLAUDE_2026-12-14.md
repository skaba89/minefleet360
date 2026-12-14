# Transmission FINAL99 phase 6 — 14 décembre 2026

Base : `main` = `1ef830a0` (#985), tête Alembic 0110. Score officiel **86/100** et verdict **NO-GO commercial / GO conditionnel pilote fermé** inchangés. Rien n'a été fusionné ni déployé pendant cette session.

Le registre `docs/roadmap/FINAL99_REGISTRY.md` est modifié par #986 ; il sera remis à jour après les fusions, pour éviter des conflits entre PR.

## PR ouvertes

L'état des contrôles se lit sur chaque PR : il a pu changer depuis cette page.

| PR | Lot | Contenu | Point à savoir avant fusion |
|---|---|---|---|
| #986 | P03-A | permis, habilitations et inspections dans la tour de contrôle | **ouvre la tour de contrôle aux RH** |
| #987 | P04-C | écran des identifiants de passerelle IoT | — |
| #988 | P03-D | comparaison à la période précédente | — |
| #989 | G03 | essai du cache derrière un vrai Caddy en CI | workflow modifié |
| #990 | P07-A/B | saisies hors connexion refusées conservées, envoi depuis toutes les pages | aucun essai sur téléphone physique |
| #992 | P06-D | client de la passerelle IA, coupé par défaut | aucun échange réel ; remplace #991, fermée |
| #993 | P01-C | anomalies de roue ouvertes plus anciennes que la période | — |
| #994 | CI | délai du contrôle `backend` de 20 à 30 minutes | workflow modifié |

Aucune de ces PR n'ajoute de migration. #986, #990 et #992 modifient `ROLE_PAGE_ACTION_MATRIX.md` ; #986, #992 et #993 modifient `schema.d.ts`. Après chaque fusion, intégrer `main` dans les suivantes et régénérer (commandes dans le registre).

## G01 — réévaluation proposée, non officielle

Grille officielle de `COMMERCIAL_READINESS_CURRENT.md`, mêmes règles que le 17 novembre : seules comptent les preuves vérifiables, aucun point sans terrain, matériel ou audit indépendant.

| Axe | Poids | Officiel | Proposé | Motif |
|---|---:|---:|---:|---|
| Sécurité et isolation | 20 | 17 | 17 | fuites d'existence corrigées et audit complété (#949, #961) ; toujours aucun audit indépendant |
| Fiabilité et résilience | 20 | 15 | 15 | contenu restauré comparé à la source (#951), en CI seulement |
| Fonctionnalités métier | 20 | 18 | **19** | tour de contrôle et échéances (#948, #967, #970 à #974), qualité des données (#952, #958), indicateurs communs (#968, #969), écarts de carburant suivis jusqu'à l'atelier (#975 à #983) |
| UX/UI et offline | 15 | 14 | 14 | aucun appareil Android réel |
| Exploitation DevOps/SRE | 15 | 14 | 14 | alertes toujours pas éprouvées |
| Commercialisation SaaS | 10 | 8 | 8 | tarif, contrat et SLA absents |
| **Total** | **100** | **86** | **87** | **proposition : seul le propriétaire peut la rendre officielle** |

Seul du code déjà fusionné est compté. Le verdict ne changerait pas.

## G02 — recette

Lecture du 14 décembre : la recette tourne sur `64222589` (#509, 22 novembre), 471 commits derrière `main`. Elle ne reflète donc aucun lot FINAL99, ni la correction du cache #984. Une mise à jour applique toutes les migrations jusqu'à 0110 : sauvegarde vérifiée et répétition sur une copie d'abord. Accord requis.

## P10-C — protections GitHub constatées

Lecture seule, `gh api`, 14 décembre. La protection de `main` n'était pas lisible la veille ; elle l'est maintenant.

| Réglage | Constat | Recommandation |
|---|---|---|
| Visibilité | **public** | décider ; passer en privé si ce n'est pas voulu |
| Contrôles exigés sur `main` | `backend`, `frontend`, `tenant-isolation`, `browser-smoke`, `demo-journeys` | ajouter `Secret scanning (Git history)`, `SAST Python (high severity and confidence)`, `ops-monitoring`, `backup-restore` |
| Force-push et suppression de `main` | interdits | conserver |
| Application aux administrateurs | **non** | activer |
| Revue avant fusion | aucune | 1 revue, si une seconde personne est disponible |
| Branche à jour avant fusion | non exigée | activer, au prix d'une CI de plus par PR |
| Rulesets | aucun | inutile si la protection ci-dessus est complétée |
| Fusion automatique | autorisée | désactiver |
| Alertes et correctifs Dependabot | désactivés | activer les alertes |
| Secret scanning et blocage à l'envoi | désactivés | activer |
| Analyse de code GitHub | aucune | facultatif : le SAST tourne déjà en CI |
| Actions autorisées | toutes, sans version figée par empreinte | figer les actions tierces |
| Jeton des workflows | lecture seule | conserver |

Aujourd'hui, une PR dont le scan de secrets échoue reste fusionnable. Aucun réglage n'a été modifié.

## Décisions du propriétaire

| # | Décision | Recommandation |
|---|---|---|
| 1 | Tonnage visible dans les coûts | exiger aussi `dispatch.indicators.read`, comme dans les autres modules |
| 2 | Seuils de pression et de température des roues | les obtenir du constructeur de pneus ; aucune valeur n'est proposée ici |
| 3 | Mesures IoT d'une société suspendue | avis HSE avant tout choix |
| 4 | Pose de capteur antidatée, 7 jours au plus | confirmer avec l'atelier |
| 5 | Délais de rappel et d'escalade | confirmer avec un exploitant |
| 6 | Protections GitHub | tableau ci-dessus |
| 7 | Audit du VPS et mise à jour de la recette | autoriser d'abord la lecture seule |
| 8 | Traceur GPS et capteur TPMS d'essai | un exemplaire de chaque suffit pour le banc |
| 9 | Seuils de performance acceptés | les fixer après une mesure sur recette à jour |
| 10 | Restauration depuis un coffre externe | autoriser un exercice isolé, `docs/ops/PROTOCOLE_RESTAURATION_EXTERNE.md` |
| 11 | Activation de la passerelle IA | après #992, en recette seulement |
| 12 | Tablettes partagées | l'expiration de session d'un compte efface les saisies en attente des autres comptes de l'appareil : à confirmer si des tablettes sont partagées |

## Non commencé dans cette phase

P05-A, P05-B (historique, export, seuils par client), P05-D, P06-A, P08-A, P08-C, P09-C et P11-C. P11-B et P11-D attendent un accès ou un accord.

## Conditions toujours bloquantes

Les 8 conditions de `docs/qa/GO_NO_GO.md` restent sans preuve : recette à jour, restauration externe, isolation sur recette, revue juridique, traceur physique, Android physique, capacité GPS mesurée, alertes éprouvées.

## Prochaine action

Fusionner les PR vertes une par une, en commençant par #994, puis remettre le registre à jour.
