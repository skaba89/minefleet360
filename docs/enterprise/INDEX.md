# Documentation Enterprise — sommaire

Rédigé le 19 décembre 2026 (lot FINAL99 P12-20), sur la base `main@02f6dbc8`. Ce dossier sert de point d'entrée
pour un client, un exploitant ou un auditeur. Il **relie** les documents existants du dépôt sans les remplacer.
Chaque affirmation renvoie à son fichier source ; en cas d'écart, le fichier source fait foi.

> **Situation à la date de rédaction** : NO-GO commercial, GO conditionnel pour préparer un pilote fermé. Score
> officiel 89/100 sur la grille interne, validé par le propriétaire le 18 décembre 2026
> ([GO_NO_GO.md](../qa/GO_NO_GO.md), [qualification P9-30](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md)).
> Ce score est une évaluation interne : ce n'est ni une certification ni un avis indépendant.

## 1. Guides de ce dossier

| Document | Public | Contenu |
|---|---|---|
| [GUIDE_UTILISATEUR.md](GUIDE_UTILISATEUR.md) | utilisateurs métier, formateurs | parcours par rôle, écrans accessibles d'après la matrice des droits, saisies hors ligne et leurs garanties réelles, fonctions non disponibles |
| [GUIDE_ADMINISTRATEUR.md](GUIDE_ADMINISTRATEUR.md) | administrateurs de la société et de la plateforme | société et comptes, rôles et sites, MFA, traceurs et IoT, sauvegardes, supervision, mises à jour, retour arrière |
| [ONBOARDING_ET_SUPPORT.md](ONBOARDING_ET_SUPPORT.md) | exploitant, direction de DSIG Consulting | mise en service d'un client pilote, conditions du pilote fermé, support proposé, modèle de SLA (proposition sans engagement) |

## 2. Dossier sécurité

| Document | Rôle | Avertissement |
|---|---|---|
| [DOSSIER_AUDIT_EXTERNE.md](../security/DOSSIER_AUDIT_EXTERNE.md) | dossier préparé pour un auditeur externe : périmètre, architecture, preuves, trous connus | **audit interne** : ne vaut ni certification, ni attestation, ni audit indépendant |
| [DOSSIER_AUDIT_SECURITE.md](../security/DOSSIER_AUDIT_SECURITE.md) | dossier P9-25 (isolation, journaux, passerelle IA, appareil partagé) | interne |
| [OPEN_RISKS.md](../security/OPEN_RISKS.md) | registre des risques ouverts | aucun audit indépendant ni test d'intrusion réalisé (R-P1121-4) |
| [MENACES_ET_CONTROLES.md](../MENACES_ET_CONTROLES.md) | modèle de menaces | — |
| [MATRICE_RBAC.md](../MATRICE_RBAC.md), [ROLE_PAGE_ACTION_MATRIX.md](../qa/ROLE_PAGE_ACTION_MATRIX.md) | modèle d'autorisation ; matrice générée des rôles, écrans et routes | la matrice générée décrit ce que le code autorise, pas ce qui est validé sur le terrain |
| [ROTATION_SECRETS.md](../ops/ROTATION_SECRETS.md) | rotation des secrets | — |

## 3. Qualification fonctionnelle et preuves

| Document | Contenu |
|---|---|
| [GO_NO_GO.md](../qa/GO_NO_GO.md) | verdict, conditions bloquantes du pilote et de la vente |
| [QUALIFICATION_FINAL99_P9-30_2026-12-18.md](../audit/QUALIFICATION_FINAL99_P9-30_2026-12-18.md) | score officiel, état des chantiers, conditions pour 90, 95 et 99 |
| [PROTOCOLE_PILOTE.md](../ops/PROTOCOLE_PILOTE.md) | protocole de pilote fermé (prêt, non exécuté) |
| [INDUSTRIAL_ACCEPTANCE_TESTS.md](../qa/INDUSTRIAL_ACCEPTANCE_TESTS.md), [RECETTE_TERRAIN_LOTS_RECENTS.md](../qa/RECETTE_TERRAIN_LOTS_RECENTS.md) | parcours rejoués en CI |
| [OFFLINE_FIELD_ACCEPTANCE.md](../OFFLINE_FIELD_ACCEPTANCE.md) | hors ligne : garanties testées en émulation, essais physiques non concluants ou non faits |
| [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md) | GPS : capacités, valeurs de travail non qualifiées, distance routière et ETA absentes |
| [AI_GATEWAY.md](../AI_GATEWAY.md), [AI_COPILOT.md](../AI_COPILOT.md) | IA : passerelle coupée, copilote déterministe sans IA |
| [DR_CAMPAGNE_R1_2026-12-16.md](../ops/DR_CAMPAGNE_R1_2026-12-16.md), [DR_NOUVEL_HOTE.md](../ops/DR_NOUVEL_HOTE.md) | reprise après sinistre : objectifs RPO 24 h et RTO 4 h, mesures et limites |
| [RELEASE_STAGING_2026-12-19_11fff2b4.md](../audit/preuves/staging/RELEASE_STAGING_2026-12-19_11fff2b4.md) | dernière mise à jour de la recette : restauration du coffre, isolation (0 fuite), smoke métier |
| [ENTERPRISE_COMMERCIAL_ACCEPTANCE.md](../ops/ENTERPRISE_COMMERCIAL_ACCEPTANCE.md), [ENTERPRISE_PRODUCT_QUALIFICATION.md](../ops/ENTERPRISE_PRODUCT_QUALIFICATION.md) | critères d'admission Enterprise (tous `NOT_RUN` à l'origine) |

## 4. Points juridiques — à faire valider par un juriste

**Aucun de ces points n'est déclaré conforme.** Le dépôt ne contient aucun avis juridique. La conformité guinéenne
est explicitement hors du périmètre du dossier sécurité ([DOSSIER_AUDIT_EXTERNE.md §1](../security/DOSSIER_AUDIT_EXTERNE.md))
et la règle du projet impose de valider les exigences propres à la Guinée avec un conseil juridique local avant la
production ([CLAUDE.md](../../CLAUDE.md)).

| Point à faire valider par un juriste | État dans le dépôt | Source |
|---|---|---|
| Géolocalisation des conducteurs : base légale, finalités, information, consentement | brouillon de notice pour le juriste, sans article de loi ni durée | [NOTICE_CONFIDENTIALITE_GPS_BROUILLON.md](../audit/NOTICE_CONFIDENTIALITE_GPS_BROUILLON.md), [OPEN_RISKS.md](../security/OPEN_RISKS.md) (R04) |
| Durées de conservation (positions GPS, journaux, documents) | 180 jours = valeur de travail de simulation ; purges non planifiées | [LIVRAISON_GPS_AVANCE.md](../LIVRAISON_GPS_AVANCE.md), [LEDGER_BRUT_RETENTION_OPTIONS.md](../audit/LEDGER_BRUT_RETENTION_OPTIONS.md) |
| Hébergement des données hors de Guinée | bloquant listé avant la production | [DEPLOIEMENT_OVH.md §5](../DEPLOIEMENT_OVH.md) |
| Données des salariés (RH, permis, habilitations) | masquage et séparation des tâches dans le code ; aucune validation juridique | [MATRICE_RBAC.md](../MATRICE_RBAC.md), [PROTOCOLE_PILOTE.md §5](../ops/PROTOCOLE_PILOTE.md) |
| Contrats, pièces justificatives et signature électronique | aucune signature juridiquement qualifiée simulée ; prestataire à sélectionner | [LEGAL_CONTRACTS_INSURANCE_ROADMAP.md](../LEGAL_CONTRACTS_INSURANCE_ROADMAP.md), [legal-contract-document-security.md](../legal-contract-document-security.md) |
| Facturation : mentions, taxe, suivi des règlements, export PDF | à arbitrer avec un expert-comptable | [GO_NO_GO.md](../qa/GO_NO_GO.md), conditions avant vente |
| Contrat de service, SLA, conditions générales, politique de confidentialité | inexistants ; modèle de SLA proposé sans engagement | [ONBOARDING_ET_SUPPORT.md §5](ONBOARDING_ET_SUPPORT.md), [GO_NO_GO.md](../qa/GO_NO_GO.md) |
| Accord de pilote (données opérationnelles, restitution, suppression) | modèle de protocole, champs à remplir | [PROTOCOLE_PILOTE.md](../ops/PROTOCOLE_PILOTE.md) |

## 5. Ce que ce dossier ne contient pas

Aucun tarif ni prix, aucun engagement contractuel, aucune déclaration de conformité juridique, aucune
certification (sécurité, matériel ou disponibilité). Les tarifs et SLA sont à approuver par DSIG Consulting
([ENTERPRISE_COMMERCIAL_ACCEPTANCE.md](../ops/ENTERPRISE_COMMERCIAL_ACCEPTANCE.md)).
