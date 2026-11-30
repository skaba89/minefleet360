# Audit des specs Playwright hors CI (§6 « non exécutés ») — 30 nov 2026

- **Objet** : résoudre la mention du document de continuité §6 « Non exécutés : 28 specs Playwright
  hors CI ». Le compte réel est : **28 fichiers** dans `frontend/e2e/`, dont **24 rejoués par le job
  e2e-isolation** et **4 exclus**. Ce dossier audite les 4 exclus et tranche fichier par fichier ;
  le lot associé câble en CI ceux qui sont prêts — **la CI du lot est la preuve** (si une spec câblée
  échoue, la PR ne se fusionne pas et l'exclusion documentée reste).

## 1. Les 4 fichiers exclus (vérification par extraction depuis `e2e-isolation.yml`)

| Fichier | Contenu (en-tête du fichier) | Décision |
|---|---|---|
| `administration.spec.ts` | TENANT_ADMIN : création de site, invitation d'utilisateur, gestion des rôles, journal d'audit — données uniques par exécution | **CÂBLÉ EN CI** (prêt : fixtures fictives, auto-restaurant, `MF_MFA_ENFORCEMENT: off` compatible) |
| `mfa.spec.ts` | activation volontaire de la double authentification, connexion en deux étapes (TOTP), codes de récupération, désactivation — « Rôle facultatif et compte utilisé par aucun autre test » | **CÂBLÉ EN CI après réparation complète (30 nov)**. La CI avait révélé deux défauts de dérive successifs : ① sélecteur navigation ambigu (« Sécurité (HSE) » + « Sécurité » du compte) → corrigé `{ name: "Sécurité", exact: true }` ; ② `getByRole("status")` résolvait deux éléments après activation — le chargeur générique « Chargement… » de `SectionState` (`common.tsx`) porte aussi `role=status` à côté du bandeau succès (`SecurityPage.tsx:148`) → corrigé `p[role="status"].success` (seul le bandeau succès correspond). Les deux sélecteurs sont désormais uniques **par construction** et restent dans le fichier. **③ Troisième défaut — cause réelle établie par exécution locale (30 nov, même jour)** : la spec assertait un heading « Bonjour » après validation du code TOTP — **aucun composant ne rend plus ce heading** (`grep Bonjour` ne trouve que des tests unitaires obsolètes de LoginPage.test.tsx) ; la CI cadrait le clic suivant (ligne 46) alors que l'assertion fausse était la ligne 43. Réparation : remplacer l'assertion par le marqueur réel du shell connecté — le bloc utilisateur du Layout (« Mon espace », Layout.tsx:120, unique). **Preuve locale : run complet vert en 36 s sur base fraîche** (Playwright + Chromium en local, DB éphémère dédiée, compte WORKSHOP_CHIEF vierge — la recette rejoue ensuite en usage réel avec une vraie application d'authentification). **Recâblage restauré → 27/28 specs en CI** ; les trois sélecteurs sont uniques par construction, aucun masquage (pas de retries, rien de relâché) |
| `saisie.spec.ts` | parc et personnel par l'interface uniquement, puis affectation — « Données fictives uniques à chaque exécution » | **CÂBLÉ EN CI** (auto-restaurant, uniques) |
| `ui-gallery.spec.ts` | « Capture d'écrans réels… **Exécution manuelle** : `npm run e2e -- ui-gallery.spec.ts`. Les images sont conservées uniquement dans un dossier local ignoré par Git » | **RESTE HORS CI — par conception** : le fichier se déclare lui-même manuel (captures destinées à la documentation, dossier local) ; le câbler produirait des artefacts d'images sans valeur de vérification et violerait son contrat d'usage |

## 2. Le câblage (lot livré avec ce dossier)

Une étape dédiée du job `e2e-isolation` (séparée de la suite principale de 24 specs pour rendre tout
échec directement attribuable) rejoue `administration`, `mfa` et `saisie` avec le même environnement
(API éphémère port 8000, comptes `seed-fictif`, MFA enforcement off). Aucune spec n'est modifiée ;
aucun `--retries` ajouté (la config principale garde `retries: 0` — politique anti-masquage
délibérée : le flake documenté §2 ne concernait que l'étape terrain, déjà couverte par
`playwright.field.config.ts` avec `retries: process.env.CI ? 2 : 0`).

## 3. Effet sur le document de continuité

- §6 « Non exécutés : 28 specs Playwright hors CI » → remplacé par : « 26/28 specs en CI
  (24 + 3 câblées le 30 nov, preuve CI) ; `ui-gallery.spec.ts` reste manuel par conception
  (`docs/qa/SPECS_HORS_CI_AUDIT.md`) ».
- La recette des 3 specs câblées reste du ressort du cahier de recette terrain (#628) : la CI prouve
  l'exécution, la recette prouve l'usage réel.
