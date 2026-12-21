# P13-13 — Revue sécurité du 21-12-2026 : oracle temporel, exports, stockage sur appareils partagés

Revue de code sur `main` et mesures en environnement de développement local, sans production, recette ni
démonstration. Données fictives uniquement. Les audits externes indépendants restent **NON_EXECUTE**.

## 1. Oracle temporel d'existence de compte

Mesure : temps jusqu'à l'envoi de la réponse HTTP, au niveau ASGI. Le client de test attend les tâches
différées, il ne convient donc pas. 60 demandes par cas pour la réinitialisation, 30 pour la connexion,
limiteurs vidés entre deux demandes.

| Route | Cas | Médiane avant | Médiane après #1117 |
|---|---|---|---|
| `POST /auth/password/reset-request` | compte existant | **31,7 ms** | 15,9 ms |
| | compte absent | 22,9 ms | 15,5 ms |
| | espace inconnu | 20,1 ms | 16,1 ms |
| `POST /auth/login` | mauvais mot de passe | 192 ms | inchangé |
| | compte absent | 191 ms | inchangé |
| | espace inconnu | 188 ms | inchangé |

- **Réinitialisation : défaut corrigé (#1117).** La création du jeton, l'audit et le commit précédaient la
  réponse. Désormais, seul le limiteur est consulté avant la 202. Le reste se fait après la réponse, dans une
  session propre. L'audit garde l'IP et l'identifiant de la requête. Un test vérifie l'ordre des opérations.
- **Connexion : pas d'écart.** Le hachage factice (`_DUMMY_HASH`) égalise déjà le coût argon2id.
- Non mesuré : activation d'invitation et confirmation de réinitialisation. Elles partent d'un jeton aléatoire
  (aucun identifiant de compte deviné) et comparent en temps constant (`constant_time_equals`).

## 2. Exports et filtrage par site ligne à ligne

| Export | Filtrage côté serveur | Preuve |
|---|---|---|
| `/analytics/{fait}/export` (5 faits) | site demandé couvert, sinon sites de la permission (`marts.service._sites`) | test ajouté par #1118 : export **sans** `site_id` par un compte de site |
| `/reports/export` | portée recalculée par permission source (`Context.as_reader`) | `test_reports.py` (autre société, public) |
| `/data-quality/history/export`, `/anomalies/export` | intersection portée de route × portée de module, `covers_site` | `test_site_and_company_isolation`, `test_other_company_other_site…` |
| pièce d'inspection HSE | `covers_site(evidence.site_id)` | — |
| `/tenant/export` | TENANT_ADMIN seulement, portée TENANT (matrice) | — |

Aucune faille trouvée. Le nouveau test de #1118 échoue si le filtre par site est retiré (sabotage local,
annulé).

## 3. Stockage sensible sur appareils partagés (frontend)

| Élément | Où | Contenu | Effacement |
|---|---|---|---|
| Jeton d'accès | mémoire de l'onglet | JWT | jamais écrit sur disque (`api/client.ts`) |
| Jeton de rafraîchissement | cookie HttpOnly | — | côté serveur (révocation) |
| Cache du service worker | Cache Storage | coquille, scripts, styles, images, polices | `/api/` jamais mis en cache (`public/sw.js`) |
| File de saisies hors ligne | IndexedDB | déclarations terrain (contenu métier, texte libre possible) | celles du compte : à la déconnexion volontaire ; en attente : gardées à l'expiration (décision n° 12) |
| Brouillons d'atelier | IndexedDB | notes | à la déconnexion et à l'expiration |
| Profil terrain | localStorage | espace, identifiant de compte, **nom affiché**, sites | à la déconnexion volontaire seulement |
| Kit d'inspection | localStorage | sites, checklists, engins (sans personne) | à la déconnexion ; ignoré après 7 jours |
| Journal de synchronisation | localStorage (clé = identifiant de compte) | heures et codes, aucun texte libre (`SAFE_DETAIL`) | non effacé (diagnostic) |

Il n'y a pas de défaut au regard des décisions déjà prises. Pour les trois risques résiduels, le propriétaire
a délégué le choix le 21-12. Décisions prises :

1. **Profil terrain après expiration de session : corrigé (#1120).** Il est daté à chaque session en ligne et
   effacé au-delà de 7 jours, comme le kit d'inspection. Le nom affiché ne reste donc plus indéfiniment sur
   une tablette partagée.
2. **Saisies hors ligne en clair dans IndexedDB : conservé, avec une règle de terrain.** Chiffrer sans réseau
   oblige à garder la clé sur le même appareil : la protection serait illusoire et le mode hors ligne serait
   cassé. La protection exigée relève de l'appareil. **Règle de terrain** pour une tablette partagée :
   - verrouillage par code ;
   - chiffrement du système activé (défaut Android récent) ;
   - pas de compte personnel du système sur la tablette ;
   - déconnexion volontaire en fin de poste. Elle efface les données du compte, alors que l'expiration de
     session les garde.
3. **Pas de `Clear-Site-Data` à la déconnexion : conservé.** Il effacerait aussi les saisies non envoyées des
   autres comptes de la tablette, que la décision n° 12 protège.

## 4. Ce qui n'est pas couvert par cette revue

- Essais sur appareil physique partagé (Android, PWA installée) : **NON_EXECUTE** (matériel requis).
- Audit de sécurité externe indépendant : **NON_EXECUTE**.
- Mesures d'oracle temporel sur la recette (réseau réel) : non faites. Elles demanderaient un volume de
  requêtes sur l'environnement permis, avec accord.
