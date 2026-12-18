# Dossier de décision — rétention du ledger brut `telematics_raw_event` (§1.5)

- **Objet** : (partie A) préparer la décision humaine exigée par `docs/audit/AUDIT_GPS_2026-11-26.md` §1.5
  (conservation brute des événements de télémétrie) et le prérequis GO pilote n° 1
  (`docs/qa/GO_NO_GO.md` : « Validation juriste Guinée — rétentions à fixer, bloquant hors code »).
- **Cadre de travail** : aucune migration ni table n'est livrée tant que la décision n'est pas rendue
  (le document de continuité §4 borne ce chantier par l'avis juriste). Ce dossier donne au juriste les
  questions à trancher et à l'ingénierie les options mécaniques déjà prévues — **aucune durée n'est
  pré-choisie**.

## 1. Cadre juridique identifié (à confirmer par le juriste sur le texte intégral)

L'agent a vérifié l'**existence** de l'instrument par plusieurs sources publiques indépendantes, sans
analyser le texte intégral — les articles précis applicables restent à citer par le juriste :

- **Loi L/2016/037/AN du 26 juin 2016 relative à la cybersécurité et à la protection des données à
  caractère personnel en République de Guinée** — instrument de référence identifié :
  - publication du gouvernement guinéen (PDF de la loi annoncé) : https://gouvernement.gov.gn/politique-de-confidentialite ;
  - portail officiel APIP : https://apip.gov.gn/portfolio/loi-relative-a-la-cyber-securite-et-la-protection-des-donnees ;
  - recueil d'instruments ICT Policy Africa : https://ictpolicyafrica.org/fr/entity/f7cvnx50x56 ;
  - synthèse presse juridique locale : https://guinee28.info/cybercriminalite-en-guinee-comment-eviter-le-piege.
- **Évolution législative en cours à surveiller** : un projet de loi portant sur la protection des
  données personnelles a été examiné par le Conseil national de la transition (CNT) —
  https://www.ecofinanceguinee.com/le-cnt-examine-un-projet-de-loi-portant-sur-la-protection-des-donnees-personnelles.
  Le juriste confirmera si ce projet a abouti et modifie le cadre L/2016/037/AN avant la campagne.
- **Limites assumées** : ce dossier ne cite aucun numéro d'article (texte intégral non analysé par
  l'agent) et ne se substitue jamais à l'avis d'un professionnel du droit guinéen (règle mission §5 :
  jamais d'affirmation juridique sans source lue).

## 2. Ce que l'ingénierie a déjà fixé (le juriste n'a pas à trancher ici)

| Garde-fou existant | Preuve |
|---|---|
| Horodatages du traceur **jamais corrigés** (ni `late`, ni futur : la quarantaine trace hors rétention, migration 0094) | #575, #621, `test_gps_future_quarantine.py` |
| Contrat des événements tardifs (la mesure la plus récente fait foi, transitions au temps mesuré) | #622, `test_gps_late_state_contract.py` |
| Conservation des positions par fenêtre glissante côté application ; aucune conservation brute aujourd'hui | audit GPS §1.5 |
| Purge **tracée** exigée pour tout effacement (journal d'audit applicatif) | `app/audit/` |

## 3. Questions à trancher par le juriste (avec les options d'ingénierie associées)

| # | Question juridique | Options mécaniques prêtes |
|---|---|---|
| Q1 | **Base légale** du traitement des positions GPS des salariés (intérêt légitime de sécurité/planification vs consentement) — et le consentement écrit des conducteurs déjà prévu (document signé archivé hors application) suffit-il ? | champ « base légale » documentable par site/tenant ; rien à coder |
| Q2 | **Durée de conservation des positions brutes** au-delà de la fenêtre applicative actuelle | ledger brut avec rétention configurable en jours (setting), purge planifiée par âge |
| Q3 | **Durée du ledger brut d'ingestion** (`telematics_raw_event` : payload tel que reçu, avant décodage) — finalité : preuve d'intégrité, réplay après correction d'adaptateur | options A = 7 j (diagnostic), B = 30 j (réplay campagne), C = 90 j (litiges) ; purge tracée dans les trois cas |
| Q4 | **Droit d'accès / rectification / effacement** des conducteurs : comment honorer l'effacement sur des horodatages bruts sans corrompre la preuve ? | effacement logique + purge physique à l'échéance, trace d'audit ; jamais de réécriture d'horodatage |
| Q5 | **Hébergement hors Guinée** (staging OVH France, futur cloud à décider) : transfert international admissible ? quelles clauses ? | rien à coder ; à documenter dans la notice de confidentialité |
| Q6 | **Notice de confidentialité GPS/salariés** : contenu minimal exigé (finalités, durées, destinataires) | notice à rédiger par le juriste ; l'ingénierie expose les durées effectives via settings |
| Q7 | Le **projet de loi CNT** change-t-il le calendrier (rétentions plus strictes à anticiper) ? | le setting de rétention permet le resserrement sans migration |

## 4. Schéma candidat (documenté, NON déployé — aucune migration livrée)

DDL de référence documenté uniquement, à ne transformer en migration Alembic **qu'après** la décision :

```sql
CREATE TABLE telematics_raw_event (
    telematics_raw_event_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id               uuid NOT NULL REFERENCES tenant(tenant_id),
    vehicle_id              uuid REFERENCES vehicle(vehicle_id),
    device_id               text NOT NULL,
    adapter_code            text NOT NULL,
    received_at             timestamptz NOT NULL DEFAULT now(),
    recorded_at             timestamptz,          -- tel que déclaré par le traceur, jamais corrigé
    raw_payload             bytea NOT NULL,       -- tel que reçu, avant décodage
    sha256                  text NOT NULL,        -- intégrité du payload reçu
    processing_state        text NOT NULL DEFAULT 'PENDING',  -- PENDING/DECODED/REJECTED
    quarantine_reason       text,                 -- horodatage futur (0094) ou autre
    purged_after            timestamptz           -- échéance = received_at + rétention (setting)
);
CREATE INDEX ix_tre_purge ON telematics_raw_event (purged_after) WHERE purged_after IS NOT NULL;
```

- Réécriture interdite : `UPDATE`/`DELETE` réservés à la **purge par âge** et à l'effacement logique
  (Q4), tous deux tracés via le journal d'audit applicatif.
- La purge est un job planifié (même modèle que le balayage `sweep-gps-signal`) : supprime les lignes
  dont `purged_after` est passé, consigne le compte purgé.
- Le setting `MF_TELEMETRICS_RAW_RETENTION_DAYS` (sans valeur par défaut tant que la décision n'est pas
  rendue) porte la durée choisie ; `0` ou absence = **ledger désactivé** (aucune écriture brute).

## 5. Décision attendue (modèle de sortie)

| Sortie | Qui | Où consigner |
|---|---|---|
| Réponses Q1–Q7, avec articles cités de la L/2016/037/AN (ou du texte successeur) | juriste | ce fichier, colonne « décision » ajoutée par PR |
| Durée retenue pour Q3 + notice Q6 | juriste + exploitant | `docs/ops/PROTOCOLE_PILOTE.md` (prérequis n° 1) |
| Transfo du DDL candidat en migration + job de purge + tests | ingénierie, **après** décision | PR dédiée, référencée depuis ce dossier |

---

# Partie B — Gouvernance et conservation : inventaire, simulation, anonymisation (FINAL99 P7, lot 10)

> **Avertissement.** **Aucune durée de conservation n'est approuvée.** Les durées utilisées dans les
> exemples et les tests (30 jours, 10 jours, 1 jour) sont des **paramètres de simulation**, pas des
> recommandations. Toute purge ou anonymisation réelle exige au préalable une **validation juridique
> (droit guinéen, avocat local — Loi L/2016/037/AN ou texte successeur, cf. §1)** et une **validation
> métier** (exploitant, HSE, finance). Ce lot **ne constitue pas un avis juridique**. Il n'exécute
> **aucune suppression ni anonymisation**, même sur des données de test.

## 6. Inventaire par catégorie (constaté sur `cedd11c`, schéma 0110)

Toutes les tables ci-dessous sont isolées par société avec **RLS forcée** (`FORCE ROW LEVEL SECURITY`,
politique `tenant_isolation` ou équivalente pour `audit_event`). Le rôle applicatif `mf_app` n'a le droit
`DELETE` sur **aucune** d'elles, sauf `auth_session`. Ces blocages sont relus **à chaque simulation** dans
le catalogue PostgreSQL (`technical_blockers` du rapport) : ils ne sont pas recopiés à la main.

| Catégorie | Table | Donnée personnelle ou de géolocalisation | Mécanisme actuel | Blocage technique | Obligation à préserver |
|---|---|---|---|---|---|
| GPS brut | `fleet_gps_position` | latitude, longitude, vitesse, cap ; `device_id` ; rattachable au conducteur par les affectations | `minefleet purge-gps` → `app.purge_gps_positions` (propriétaire) ; simulation par défaut ; purge réelle seulement avec `--days` et `--approval`, exceptions appliquées, auditée (P11-12, 0117) ; 180 j = valeur de travail de simulation | déclencheur `tg_fleet_gps_position_append_only` (levé uniquement par la fonction de purge) ; pas de `DELETE` applicatif | preuve d'intégrité (horodatages jamais corrigés), reconstitution d'incident |
| GPS en quarantaine | `fleet_gps_quarantined_position` | latitude, longitude, vitesse ; `discard_reason` (texte libre) | `purge-gps --target quarantine` → `app.purge_gps_quarantined_positions` (P11-12, 0117), `DISCARDED` seulement, mêmes garde-fous | pas de `DELETE` applicatif | trace du refus contractuel (0094) ; revue humaine des lignes `PENDING` |
| Positions liées aux alertes | `gps_alert` | latitude, longitude au déclenchement ; `acknowledgement_note` | **aucune purge** ; la position survit à la purge des positions brutes | `latitude`/`longitude` **NOT NULL** (pas d'effacement par `NULL`) ; référencée par `notification_outbox` (`ON DELETE RESTRICT`) | historique de sécurité (excès de vitesse, zone interdite, perte de signal) |
| Mesures IoT | `iot_wheel_measurement` | aucune donnée nominative ; rattachable à un engin donc à un conducteur | **aucune purge** | pas de `DELETE` applicatif ; référencée par `iot_wheel_review_event` (ajout seul) | preuve des décisions de revue IoT |
| Audit | `audit_event` (partitionnée par mois) | `ip_address`, `user_agent`, acteur ; `before_data`/`after_data` | **aucune purge** | ajout seul (déclencheurs ligne **et** instruction) ; chaîne `prev_hash`/`row_hash` | traçabilité des accès et décisions ; intégrité de la chaîne |
| Comptes | `user_account` | `email`, `display_name`, `phone` ; secrets MFA, empreinte de mot de passe | colonne `anonymized_at` présente, **jamais alimentée** | 78 clés étrangères entrantes (66 tables) : suppression impossible, anonymisation seule envisageable | références d'audit (`actor_user_id`) et d'historique |
| Sessions | `auth_session` | `ip_address`, `user_agent` | aucune purge planifiée | référencée par `fleet_gps_phone_share` | enquête de sécurité sur les connexions |
| Conducteurs | `driver` | `employee_number`, nom, prénom, `phone`, `external_company_name` | colonne `anonymized_at` présente, **jamais alimentée** | référencé par `mission`, `vehicle_assignment`, `fuel_issue`, `driver_license`, `driver_qualification` ; nom, prénom, matricule **NOT NULL** | historique des missions, affectations, carburant, habilitations |
| Textes libres | `hse_incident`, `mission`, `work_order` (échantillon représentatif ; liste complète dans `docs/DATA_CATALOG.md`) | textes pouvant nommer une victime, un témoin, un salarié | aucune purge ni rédaction | `hse_incident.title`/`description` NOT NULL ; `root_cause` obligatoire si `CLOSED` ; événements liés en ajout seul (`hse_incident_event`, `work_order_event`) | déclarations HSE, enquêtes, historique d'entretien, litiges |
| Documents | `legal_contract_document`, `vehicle_document`, `driver_license` | nom de fichier, références, numéro de permis | aucune purge ; le fichier en stockage objet n'est pas couvert par la base | — (pas de clé entrante) ; le fichier objet doit être supprimé séparément | preuve contractuelle (document courant du contrat), conformité de l'engin, habilitation à la date des faits |

**Suspension légale (« legal hold »)** : **non modélisée** dans le schéma. Le rapport le signale
(`legal_hold.status = NOT_MODELED`) ; elle doit être vérifiée hors application avant toute purge.

## 7. Simulation en lecture seule : `minefleet retention-simulate`

```
PYTHONPATH=backend minefleet retention-simulate --tenant-id <uuid société> --policy politique.json \
    [--as-of 2026-12-15T00:00:00+00:00] [--format summary|json] [--json-out <nouveau fichier>]
```

- **Une société par exécution**, rôle applicatif `mf_app`, contexte RLS de la société : aucune lecture
  inter-sociétés possible. Société inconnue ou plateforme : refus (code 3).
- **Transaction `REPEATABLE READ, READ ONLY`** posée en première instruction, revérifiée par le module
  (`SHOW transaction_read_only`), puis **annulée** ; le rapport indique
  `write_transaction_id_assigned` (aucun identifiant de transaction d'écriture attribué — code 4 sinon).
- **Politique fournie en paramètre** (jamais stockée, ni dans `config.py` ni en base) :

  ```json
  {"version": 1, "note": "simulation, durées NON approuvées",
   "categories": {"gps_raw": {"retention_days": 30}, "gps_alert_positions": {"retention_days": 30}}}
  ```

  Catégories : `gps_raw`, `gps_quarantine`, `gps_alert_positions`, `iot_measurements`, `audit`,
  `accounts_drivers`, `free_text`, `documents`. Refus (code 2) : catégorie ou clé inconnue, durée non
  entière, négative, nulle ou supérieure à 36 500 jours, date de référence sans fuseau.
  **Catégorie absente (ou `retention_days: null`) = « non configurée »**, jamais « rien à purger » :
  aucun compte de lignes candidates n'est produit, seul l'inventaire (volume total, plus ancienne et
  plus récente date) est donné.
- **Bornes** : date limite = référence − durée ; une ligne est concernée si sa date est **strictement
  antérieure**. Toutes les dates sont en UTC ; une colonne `date` (fin de validité, sortie d'un
  conducteur) est prise à la **fin de la journée UTC**, indépendamment du fuseau de la session.
- **Sortie** : JSON stable (clés triées, format `minefleet.retention-simulation/1`) et résumé lisible.
  Par catégorie et table : action envisagée (`DELETE`, `ANONYMIZE`, `REDACT`), lignes concernées, plus
  ancienne et plus récente date, ventilation **par site**, lignes **protégées par motif**, lignes
  éligibles, **volume estimé** (`pg_column_size` des lignes, hors index et TOAST), blocages techniques
  relus dans le catalogue, et pour les anonymisations la **prévisualisation** « ce qui serait
  remplacé » (nombre de valeurs non nulles par champ, jamais les valeurs).
- **Motifs de protection** : `audit` (journal entier), `append_only`, `foreign_key:<table>` (ligne
  référencée par une clé `RESTRICT`, pour les suppressions), `exception:<code>` — alerte GPS ouverte sur
  l'engin, incident HSE ouvert sur l'engin, quarantaine en attente de revue, mission ou ordre de travail
  ouvert, rôle encore actif, conducteur encore actif, document courant d'un contrat. Les exceptions sont
  **toujours appliquées** (non désactivables par la politique). Elles sont volontairement larges
  (ex. : toutes les positions d'un engin portant une alerte ouverte) faute de fenêtre temporelle
  approuvée.

Exemple réel (base de test, société et données **FICTIVES** créées par les tests, politique de
simulation à 30 jours, extrait du résumé) :

```
- Positions GPS brutes [gps_raw] : 30 j, avant le 2026-11-15T10:15:24.553419+00:00
    fleet_gps_position (DELETE) : 5 concernées, 2 protégées (exception:open_gps_alert=2), 3 éligibles ≈ 480 octets
- Positions GPS en quarantaine (horodatage futur) [gps_quarantine] : 30 j, ...
    fleet_gps_quarantined_position (DELETE) : 2 concernées, 1 protégées (exception:quarantine_pending_review=1), ...
- Mesures IoT (capteurs de roue) [iot_measurements] : NON CONFIGURÉE (aucune conclusion : ce n'est pas « rien à purger »)
```

Preuves (`backend/tests/test_retention_simulation.py`) : empreinte md5 du contenu de chaque table
examinée identique avant/après pour deux sociétés ; capture de toutes les instructions SQL émises
(uniquement `SET TRANSACTION … READ ONLY`, `SELECT`, `WITH`, `SHOW`) ; refus d'une écriture dans la
transaction ouverte ; refus du module hors transaction en lecture seule ou sous un autre contexte
société ; isolation entre sociétés ; base vide (zéro, pas « non configurée ») ; politiques invalides ;
bornes à la microseconde et indépendance du fuseau (session `Asia/Tokyo`, référence en `+09:00`) ;
absence de toute valeur personnelle dans le rapport ; cohérence du registre avec les clés étrangères
réelles et le catalogue Data.

## 8. Conception de l'anonymisation (proposition, NON implémentée)

Seule la simulation existe (`anonymization_preview.executed = false`). Conception proposée pour
validation :

| Table | Champ | Remplacement proposé |
|---|---|---|
| `user_account` | `email` | `anonymise-<user_account_id>@anonymise.invalid` (unicité préservée, domaine réservé `.invalid`) |
| | `display_name` | « Compte anonymisé » |
| | `phone`, `mfa_secret_encrypted`, `mfa_pending_secret_encrypted` | `NULL` ; `mfa_recovery_hashes` vidé |
| | `password_hash` | marqueur inutilisable ; `status = DISABLED` ; sessions révoquées |
| `driver` | `employee_number` | `ANON-<8 premiers caractères de driver_id>` (NOT NULL, unicité) |
| | `last_name`, `first_name` | « ANONYMISÉ » (NOT NULL) |
| | `phone`, `external_company_name` | `NULL` |
| `gps_alert` | `latitude`, `longitude` | centroïde du site (colonnes NOT NULL ; un `NULL` exigerait une migration) |
| | `acknowledgement_note` | `NULL` |
| Textes libres | champs listés au catalogue | `NULL`, ou « [texte retiré] » si la colonne est NOT NULL ou exigée par une contrainte |

Principes :

1. **Préservation des références d'audit** : les identifiants (`user_account_id`, `driver_id`) ne
   changent jamais ; `audit_event.actor_user_id` et les clés étrangères restent valides. Le journal
   d'audit lui-même n'est **pas** réécrit (ajout seul et chaîne de hachage) : les valeurs personnelles
   éventuellement présentes dans `before_data`/`after_data` et les adresses IP relèvent d'une décision
   séparée (purge par partition mensuelle entière après échéance, sans casser la chaîne d'une partition
   conservée) — **à trancher par le juriste**.
2. **Irréversibilité** : aucune table de correspondance, aucune valeur d'origine conservée, ni dans
   l'audit (`changed_fields` seulement, jamais les valeurs avant/après), ni dans les journaux.
3. **Approbation à quatre yeux** : demande (motif, périmètre, rapport de simulation joint et empreinte
   SHA-256 de ce rapport) par un premier rôle habilité, approbation par un second compte distinct ;
   exécution refusée si la simulation relancée au moment de l'exécution diffère du rapport approuvé.
4. **Journalisation** : une trace `data.anonymized` par ligne (ou par lot avec la liste des
   identifiants), acteur, approbateur, politique et version, nombre de champs remplacés ; pose de
   `anonymized_at`.
5. **Exécution** : transaction unique par société, sous RLS, lots bornés, avec un rôle et des
   privilèges dédiés (pas d'élargissement de `mf_app`).

## 9. Constats (défauts reproduits sur `cedd11c`)

1. **`purge-gps` purge toutes les sociétés à la fois, sans exception métier ni trace d'audit** :
   `app.purge_gps_positions` lève la RLS forcée et supprime globalement ; aucune alerte ouverte ni
   incident n'est préservé ; aucun `audit_event` n'est écrit. **Corrigé par P11-12 (0117)** : trace par
   société et plateforme, exceptions alerte/incident ouverts appliquées, approbation exigée ;
   `xfail` de `test_defect_gps_purge_function_writes_an_audit_trace` retiré (le test passe).
2. **Positions en quarantaine jamais purgeables** : ni fonction propriétaire, ni droit `DELETE`.
   **Corrigé par P11-12 (0117)** (`DISCARDED` seulement) ; `xfail` de
   `test_defect_gps_quarantine_has_a_purge_path` retiré (le test passe).
3. **Positions des alertes** : copiées dans `gps_alert` (NOT NULL), elles survivent à la purge des
   positions brutes ; aucune politique.
4. **Anonymisation des comptes et conducteurs** : `anonymized_at` existe sur `user_account` et `driver`
   mais aucun code ne l'alimente (seules des lectures filtrent `anonymized_at IS NULL`).
5. **Aucune date de désactivation dédiée** sur `user_account` : la simulation utilise `updated_at`
   (approximation signalée dans `date_basis`).
6. **Suspension légale** non modélisée.
7. **`document_retention_days`** (abonnement, 30 à 3 650 j) existe en base mais n'est appliqué par aucun
   traitement.

## 10. Propositions hors périmètre de ce lot (fichiers tenus par un autre flux ce cycle)

- **Migration** (flux Data Quality propriétaire des migrations ce cycle) : rendre
  `app.purge_gps_positions` paramétrable par société, appliquer les exceptions (alerte ou incident
  ouvert), écrire une trace d'audit SYSTEM ; fonction propriétaire de purge de la quarantaine
  (`DISCARDED` uniquement) ; table `legal_hold` (société, périmètre, motif, levée à quatre yeux).
- **Réglage durable** : aucun ajout à `config.py` tant qu'aucune durée n'est approuvée ; à terme, une
  politique versionnée par société (table dédiée, approbation à quatre yeux) plutôt que des variables
  d'environnement globales.
- **Route** (`authz_matrix.yaml`, `main.py`, `schema.d.ts`) : `GET /governance/retention/simulation`
  réservée à un rôle d'administration de la société, mêmes garanties de lecture seule ; non créée ici.
- **Catalogue Data** (`docs/DATA_CATALOG.md`, `docs/data_catalog.yaml`) : renvoyer la section
  « Durées de conservation constatées » vers ce dossier (§6 à §9).

## 11. Décisions attendues du propriétaire

| Décision | Qui |
|---|---|
| Durées par catégorie (§6) et base légale | juriste guinéen + exploitant |
| Fenêtre de protection autour d'une alerte ou d'un incident (aujourd'hui : tout l'historique de l'engin) | HSE + juriste |
| Sort du journal d'audit (adresses IP, `before_data`/`after_data`) | juriste + sécurité |
| Remplacements d'anonymisation (§8), notamment position des alertes | juriste + exploitant |
| Ordre des correctifs de migration (§10) | propriétaire |
