# MineFleet AI Copilot — socle déterministe en lecture seule (FINAL99 P11-05)

> **Ce socle n'est pas de l'IA.** Les réponses sont calculées par l'application à partir des services
> existants ; l'explication et les recommandations viennent de gabarits fixes. La passerelle IA
> (`docs/AI_GATEWAY.md`) est **coupée** (`MF_AI_GATEWAY_ENABLED=false`) : la réponse le dit toujours dans
> `ai: {available: false, reason: "DISABLED"}`. Écran : `/copilote` (P12-07, section 9).

Code : `backend/app/copilot/` (registre et lecture), tests : `backend/tests/test_copilot.py`.

## 1. Principe

- **Registre fermé.** Une question est un identifiant (`question=COSTLIEST_VEHICLES`…), jamais un texte libre.
  Aucun SQL n'est composé, aucun appel libre n'est possible : un identifiant hors registre, un paramètre
  inconnu (`prompt`, `sql`, `tenant_id`…), une période autre que 7, 30 ou 90 jours, un site qui n'est pas un
  UUID → **422**.
- **Un outil = des sections, chacune = la lecture d'un service existant**, avec la permission de l'écran
  d'origine et ses sites (mécanisme des rapports, `ReportContext`). Les chiffres sont ceux des cartes des
  cockpits (même fonction), les tableaux recopient les champs de la route source. Le copilote ne fait que
  choisir des champs, garder l'ordre du service (ou trier des valeurs déjà calculées, pour le site le plus
  productif) et remplir des phrases.
- **Lecture seule.** Aucune écriture, aucun déclenchement : une recommandation renvoie vers l'écran où un
  humain agit.

## 2. Routes et droits

| Route | Rôle |
|---|---|
| `GET /api/v1/copilot/questions` | Registre : questions, sections, permissions exigées, lisibilité pour le compte, état de la passerelle. |
| `GET /api/v1/copilot/ask?question=…&site_id=…&period_days=30&with_ai=false` | Réponse à une question. |

`GET` plutôt que `POST` : la lecture est idempotente, sans corps, et suit le contrôle commun des paramètres de
requête inconnus (CT-9) comme les cockpits et les rapports.

- Permission **`supervision.copilot.ask`** (le nom `copilot.ask` demandé n'est pas accepté par la matrice, qui
  exige trois segments). Rôles proposés : **union des publics des cockpits** — DIRECTION, OPS_MANAGER,
  DISPATCHER, WORKSHOP_CHIEF, FUEL_MANAGER, HSE, FINANCE, AUDITOR (vérifié par test). **À valider par le
  propriétaire.**
- Cette permission **n'ouvre aucune donnée** : chaque section exige en plus la permission de son écran
  d'origine sur le site choisi. Section illisible : retirée, son titre seul figure dans `hidden_sections`
  (format des rapports). Aucune section lisible : `status: NOT_AUTHORIZED`, explication « Non autorisé pour
  ce périmètre. », aucune valeur.
- Site hors portée ou d'une autre société : **404** (comme une ressource absente). RLS et portée par site
  appliquées par les services sources.

## 3. Questions supportées

| Identifiant | Question | Sections (permission) | Source |
|---|---|---|---|
| `COSTLIEST_VEHICLES` | Quels engins coûtent le plus cher ? | Coût complet (`cost.vehicle.read`) | `GET /costs/vehicles` : 10 premiers engins au coût connu, ordre du service ; carte « Coût d'exploitation » |
| `MOST_PRODUCTIVE_SITE` | Quel site est le plus productif ? | Productivité par site (`maintenance.reliability.read` + `dispatch.indicators.read`) | Carte « Productivité » des cockpits (tonnage mesuré / heures moteur) lue site par site ; sites comparables triés par valeur |
| `ABNORMAL_FUEL_CONSUMPTION` | Quels engins ont une consommation anormale ? | Écarts de consommation (`fuel.stock.read`) | `GET /fuel/dashboard?analysis=true` (P9-13) : engins avec `deviation_count > 0`, écarts par site ; carte « Dossiers d'anomalie ouverts » |
| `EQUIPMENT_NEEDING_INTERVENTION` | Quels équipements nécessitent une intervention ? | Échéances préventives (`maintenance.preventive.read`) ; Ordres de travail ouverts (`maintenance.reliability.read`) | `GET /preventive-dues?status=DUE` ; `GET /maintenance/reliability` (engins avec OT ouverts) ; carte « Disponibilité technique » |
| `ROTATION_SLOWDOWN` | Pourquoi les rotations ralentissent-elles ? | Temps de rotation (`dispatch.indicators.read`) | `GET /dispatch-indicators/cycles` (P06-A) : médianes par trajet, rotations inhabituelles et durée de leurs étapes ; carte « Temps de rotation » |
| `HSE_FOLLOW_UP` | Quels incidents HSE faut-il suivre ? | Suivi HSE (`hse.incident.read`) | `GET /hse/summary` : incidents ouverts, actions en retard, inspections non conformes, par gravité (comptages) |
| `DATA_INCONSISTENCIES` | Quelles données sont incohérentes ? | Qualité des données (`supervision.quality.read`) | `GET /data-quality/report` : contrôles au statut « à vérifier » ; constats de `data_quality/summary.py` |
| `LOSS_MAKING_CONTRACTS` | Quels contrats sont déficitaires ? | Marge par contrat (`finance.revenue.read`) | **Aucune** : méthode de répartition non validée (#1003, `docs/REPARTITION_COUTS_CONTRATS.md`) → `status: METHOD_NOT_VALIDATED`, aucun chiffre, aucun contrat désigné |

## 4. Format de réponse

`question`, `title`, `status` (`ANSWERED` / `NOT_AUTHORIZED` / `METHOD_NOT_VALIDATED`), périmètre (`site_id`,
`sites`), période (`period_days`, `period_start`, `period_end` arrêtés aux 5 minutes rondes), `generated_at`,
`computed_by`, `sections` (format des rapports : chiffres, tableaux, `sources` = route + permission, limites),
`hidden_items` / `hidden_sections`, `explanation` (phrases par gabarit), `recommendations` (`code`, `text`,
`link` vers l'écran, `basis` = règle ou document existant), `limits`, `ai`.

Recommandations : uniquement des gabarits liés à une règle existante et déclenchés par une valeur du service
(ex. échéance atteinte → planifier l'OT préventif ; écart carburant → revue de consommation ; action HSE en
retard → relance et vérification). Aucune n'est inventée, aucune n'est exécutée.

## 5. Limites

- Pas de cause calculée pour les rotations : seules les durées des étapes saisies (chargement, trajet,
  déchargement) des rotations inhabituelles sont données.
- Échéances préventives : celles enregistrées lors de la dernière évaluation (`evaluated_at`).
- Seuils carburant : valeurs de travail non validées (`docs/FUEL_INVENTORY.md`) ; un écart n'est pas une faute.
- Coûts en plusieurs devises : l'ordre ne compare pas des montants convertis (limite affichée).
- Productivité : tonnage mesuré seulement (pesées valides) ; le GPS ne prouve pas une charge.
- HSE : comptages seulement (ni titre, ni description, ni nom) ; aucun taux (heures travaillées non saisies).
- Aucune donnée personnelle : ni nom, ni adresse, ni identifiant de personne ; seuls identifiants techniques
  renvoyés : ceux des sites du périmètre (vérifié par test).

## 6. Ce qui attend la passerelle IA

Point d'extension prêt, **désactivé par défaut** :

- `with_ai=true` n'a **aucun effet** tant que `MF_AI_GATEWAY_ENABLED=false` : `ai = {available: false,
  reason: "DISABLED"}`, la passerelle n'est jamais contactée (test).
- Passerelle active et `with_ai` absent : `ai = {available: true, reason: "NOT_REQUESTED"}`.
- Passerelle active et `with_ai=true` : la connexion PostgreSQL est rendue, puis seuls des **constats sans
  identifiant** (libellés fixes et totaux : ni société, ni site, ni engin) partent vers
  `app/core/ai_gateway.py` (coupe-circuit, repli, journal corrélé). Le texte est **écarté** (`UNFAITHFUL`)
  s'il est coupé ou contient un nombre absent des constats (`is_faithful` de `data_quality/summary.py`) ; une
  panne donne la raison du connecteur (`BUSY`, `UNAVAILABLE`…). L'explication calculée reste inchangée et fait
  foi. Testé avec un **faux serveur local** seulement : aucun échange réel n'est prouvé.
- **Pas de question en texte libre** tant que la passerelle n'est pas qualifiée (mémoire du VPS, fenêtre
  après le 26-12) : l'interprétation d'une question libre vers un identifiant du registre reste à concevoir,
  avec ses propres tests d'injection.

## 7. Ce qui n'est pas présenté comme de l'IA

Tout ce qui précède hors champ `ai.text` : chiffres, tableaux, classement, explication, recommandations et
limites sont calculés par l'application. `computed_by` le dit dans chaque réponse (« Aucune IA »). Un écran
futur ne devra afficher le libellé « IA » que sur `ai.text`, et seulement si `ai.available` est vrai.

## 8. Décisions attendues

1. Rôles de `supervision.copilot.ask` (proposition : publics des cockpits).
2. Méthode de répartition des coûts entre contrats (#1003) : tant qu'elle n'est pas validée,
   `LOSS_MAKING_CONTRACTS` ne produit aucun chiffre.
3. Qualification de la passerelle IA avant toute activation du champ `ai.text`.

## 9. P12-07 — Interface du copilote (`/copilote`)

Écran `frontend/src/pages/CopilotPage.tsx`, tests `CopilotPage.test.tsx` (Vitest) et `e2e-demo/copilote.spec.ts`
(Playwright, job `demo-journeys`, exécuté en CI seulement). Aucune route ni aucun calcul nouveau côté serveur :
l'écran lit `GET /copilot/questions` puis `GET /copilot/ask`.

- **Accès** : menu « Copilote » (domaine « Performance & coûts ») affiché seulement avec `supervision.copilot.ask` ;
  accès direct sans la permission → « Vous n'avez pas accès à cette page. », aucun appel au serveur.
- **Aucune saisie libre** : une liste déroulante des 8 questions du registre (une question non lisible avec les droits
  du compte porte la mention « non lisible avec vos droits » et reste choisissable : la réponse dit alors
  `NOT_AUTHORIZED`), un site (« Tous mes sites » ou un site du compte, initialisé avec le site choisi en haut de page)
  et une période de 7, 30 ou 90 jours. Rien n'est demandé tant qu'aucune question n'est choisie.
- **Parties de la question** (registre) : titre, route source et permission exigée de chaque partie.
- **Réponse** : statut (`ANSWERED` « Réponse calculée », `NOT_AUTHORIZED` « Non autorisé pour ce périmètre »,
  `METHOD_NOT_VALIDATED` « Méthode non validée — aucun chiffre produit »), période exacte, sites, fraîcheur
  (« Calculé le … », `generated_at`), mention `computed_by`, explication (gabarits fixes), puis chaque section :
  chiffres (valeur et unité, état « Calculé / Partiel / Données manquantes / Méthode non validée », période, source et
  lien vers l'écran d'origine, définition), tableaux (source, cellule absente « — », tableau tronqué signalé),
  sources de la section (route et permission), limites. Une valeur absente reste « — », jamais zéro (même règle
  `figureValue` que les rapports).
- **Parties masquées** : bloc « Parties masquées » listant les titres (`hidden_sections`) avec le badge « Masquée »,
  sans aucune valeur.
- **Écrans sources** : tuiles de liens (cibles de 44 px) vers l'écran de chaque chiffre et de chaque recommandation ;
  les recommandations renvoient vers l'écran où un humain agit, rien n'est déclenché.
- **Mention IA** : tant que `ai.available` est faux, l'écran affiche **« Calcul déterministe — IA non activée »** (en
  tête de page et dans la réponse). La case « Demander une reformulation IA » n'apparaît que si le registre annonce
  `ai.available=true` ; le libellé « Reformulation IA » n'est affiché que sur `ai.text` reçu. Toute autre raison
  (`BUSY`, `UNFAITHFUL`…) est dite en clair.
- **Présentation** : composants et jetons existants (aucun ajout à `styles.css`) ; tableaux à défilement interne sur
  téléphone, thème sombre par les jetons, cibles tactiles de 44 px (règles existantes ≤ 700 px). Routes ajoutées à la
  galerie UI (`copilote`, `copilote-reponse`, thème sombre) et à `e2e/responsive.spec.ts`.
