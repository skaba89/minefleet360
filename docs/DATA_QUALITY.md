# Qualité des données (P05-B)

Écran `/qualite-donnees`, menu « Performance & coûts ». `GET /api/v1/data-quality/report?site_id=&period_days=30` (1 à 90 jours). Lecture seule : le rapport constate, il ne corrige rien et ne calcule **aucun score**.

| Contrôle | À revoir quand | Permission du module |
|---|---|---|
| `VEHICLE_WITHOUT_METER_READING` | engin non retiré, de catégorie à compteur, sans aucun relevé | `fleet.meter.read` |
| `VEHICLE_METER_READING_STALE` | engin déjà relevé, mais pas pendant la période | `fleet.meter.read` |
| `VEHICLE_WITHOUT_RATED_PAYLOAD` | charge utile absente : surcharge non détectable | `fleet.vehicle.read` |
| `WEIGHING_ENTERED_MANUALLY` | bon non annulé saisi en mode dégradé | `dispatch.weighing.read` |
| `GPS_CLOCK_SUSPECT` | au moins une position à l'horloge suspecte, par engin et par site | `fleet.vehicle.read` |
| `PHYSICAL_SENSOR_WITHOUT_WHEEL` | capteur physique actif sans roue associée | `iot.registry.read` |
| `ROTATION_COMPLETED_WITHOUT_WEIGHING` | rotation terminée (déchargée sur la période, depuis plus de `grace_hours`) sans bon de pesée non annulé | `dispatch.weighing.read` |
| `MISSION_COMPLETED_WITHOUT_ROTATION` | mission terminée sur la période sans aucune rotation terminée (l'API l'interdit : garde d'invariant contre reprise ou écriture directe) | `dispatch.mission.read` |
| `FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE` | sortie de carburant non rejetée pour un engin `OUT_OF_SERVICE` ou `RETIRED` **à l'instant de la sortie** (historique de statut) | `fuel.stock.read` |
| `GPS_WITHOUT_ASSIGNMENT` | engin ayant des positions traceur hors de toute affectation (active, suspendue ou terminée), élargie de `tolerance_minutes`, par engin et par site | `assignment.vehicle_assignment.read` |
| `GPS_TRACKER_REJECTIONS` | traceur dont la part de messages refusés ou en quarantaine dans le journal d'ingestion dépasse `max_rejected_percent`, à partir de `min_messages` messages | `fleet.gps.manage` |

Les cinq derniers (FINAL99 P9-08) sont des **contrôles croisés** : chacun lit au moins deux domaines, ou un domaine
et le journal d'ingestion (P9-05). Règle déterministe, exprimée en clair dans le code (`Check.rule`), versionnée
(`check_version`). Un constat n'est pas une faute : un engin peut rouler hors affectation pour un essai.

**Pesée sans mission** : non contrôlée, car impossible par construction (`weighing_ticket.mission_id` est `NOT NULL`
et porte une clé étrangère). Le contrôle utile est l'inverse : rotation terminée sans pesée.

## Règles
- `supervision.quality.read` ouvre le rapport, aucune donnée. Chaque contrôle exige en plus la permission ci-dessus, sur ses sites.
- `not_authorized` liste les contrôles non exécutés. L'administrateur de société, qui ne lit ni les pesées, ni les missions, ni les affectations, voit donc `WEIGHING_ENTERED_MANUALLY`, `ROTATION_COMPLETED_WITHOUT_WEIGHING`, `MISSION_COMPLETED_WITHOUT_ROTATION` et `GPS_WITHOUT_ASSIGNMENT` dans cette liste.
- Chaque contrôle paramétré renvoie `parameters` : code, valeur, unité et origine (`VALEUR_DE_TRAVAIL` ou `SOCIETE`).
- `NO_DATA` : rien à examiner. Ce n'est pas un résultat conforme.
- `to_review` est complet ; `examples` est limité à 5 lignes.
- Une sortie de carburant sans compteur n'est pas contrôlée ici : l'API la refuse déjà pour les engins équipés.
- Un constat n'est pas une faute : une pesée dégradée approuvée reste signalée.

## Synthèse
Le bouton « Rédiger une synthèse » produit un texte calculé à partir du rapport, éventuellement reformulé par la passerelle IA si elle est activée : [AI_GATEWAY.md](AI_GATEWAY.md).

## Mesure
Contrôle GPS, le plus lourd : 309 ms pour 864 100 positions synthétiques sur 60 jours (PostgreSQL local, période de 30 jours). Aucun index ajouté. À remesurer avant d'interroger le rapport en continu.

## Historique (FINAL99 P7, lot 08)
`POST /api/v1/data-quality/runs` (`supervision.quality.run` : administrateur de société, responsable d'exploitation de société ou de site), corps `{"site_id": null, "period_days": 30}`, en-tête `Idempotency-Key` **obligatoire**. L'exécution mesure les six contrôles et fige leurs totaux dans `data_quality_run` et `data_quality_result` (migration 0111, RLS forcée, ajout seul : modification et suppression refusées par trigger, même au propriétaire). Elle est journalisée (`data_quality.run`).

| État | Quand | Compteurs |
|---|---|---|
| `CONFORME` | au moins une donnée examinée, aucune anomalie | examinées > 0, anomalies = 0 |
| `NON_CONFORME` | au moins une anomalie | anomalies > 0 |
| `DONNEES_INSUFFISANTES` | rien à examiner : **jamais conforme** | 0 et 0 |
| `NON_AUTORISE` | l'exécutant ne lit pas le module sur **tout** le périmètre | absents |
| `NON_EVALUE` | temps d'exécution (60 s) épuisé avant ce contrôle | absents |
| `INDISPONIBLE` | requête en échec (`QUERY_FAILED`) ou plus longue que 15 s (`TIMEOUT`) | absents |

La contrainte `ck_data_quality_result_counts` impose ces couples état/compteurs dans la base. L'issue de l'exécution vaut `COMPLETE`, `PARTIAL` (au moins un contrôle `INDISPONIBLE` ou `NON_EVALUE` et au moins un mesuré) ou `FAILED` (rien de mesuré). Chaque contrôle tourne dans un point de sauvegarde : un échec n'annule pas les autres. Le message de la base n'est ni stocké ni renvoyé.

- **Périmètre** : un site (`site_id`) ou la société entière (`site_id` absent), réservée à une portée société ; un compte de site reçoit 422 sans `site_id`. Site hors portée, d'une autre société ou inconnu : 404 identique.
- **Contenu** : date, période, version de chaque contrôle (`check_version`), tables lues (`data_source`), nombre de données examinées et d'anomalies. Aucun exemple, aucune référence d'engin ni de personne. Le demandeur (`requested_by`) est gardé pour la traçabilité mais n'est jamais renvoyé ni exporté.
- **Rejeu** : même clé et même corps → même exécution, en-tête `Idempotency-Replayed: true`. Même clé, autre corps → 422 `IDEMPOTENCY_KEY_REUSED`. Deux envois simultanés de la même clé ne créent qu'une exécution (la seconde attend la première dans PostgreSQL).
- **Données tardives** : une exécution n'est jamais recalculée. Une donnée arrivée après elle n'apparaît que dans les exécutions suivantes ; la comparaison le montre.
- **Cohérence** : les contrôles d'une exécution sont mesurés l'un après l'autre (READ COMMITTED). Chacun décrit la base au moment de sa propre requête, pas un instantané commun.

### Lecture (`supervision.quality.read`)
- `GET /data-quality/history?check_code=&site_id=&executed_from=&executed_to=&page=&page_size=` : une ligne par exécution et contrôle, plus récentes d'abord, 200 lignes par page au plus. Sans `site_id`, toutes les exécutions lisibles : celles des sites de la portée, et celles de la société pour une portée société.
- `GET /data-quality/history/compare?site_id=&a_start=&a_end=&b_start=&b_end=` : par contrôle, nombre d'exécutions et d'états par période, dernier résultat, écart d'anomalies entre les derniers résultats mesurés (B − A). Par défaut, B = 30 derniers jours et A = même durée juste avant. Écart absent si l'un des deux côtés n'est pas `CONFORME` ou `NON_CONFORME`.
- `GET /data-quality/history/trend?site_id=&check_code=&start=&end=` : 60 derniers points par contrôle (90 jours par défaut) et un sens `HAUSSE`, `BAISSE`, `STABLE` ou `INDETERMINE`, du premier au dernier résultat mesuré. `DONNEES_INSUFFISANTES`, `INDISPONIBLE` et les autres états non mesurés n'entrent pas dans le sens. Il compte des anomalies, pas un taux : il ne dit pas si la situation est bonne.
- Comparaison et tendance portent sur un périmètre fixe : le site demandé, sinon les exécutions sur la société entière. Plages de 366 jours au plus.
- **Masquage** : un lecteur qui ne lit pas le module d'un contrôle sur le périmètre de l'exécution voit ce contrôle `NON_AUTORISE`, `masked: true`, sans compteur (ex. l'administrateur de société pour les pesées).

## Export (FINAL99 P7, lot 09)
`GET /data-quality/history/export` (`supervision.quality.export`, mêmes rôles que la lecture), mêmes filtres que l'historique. CSV UTF-8 avec BOM, séparateur « ; », cellules entre guillemets : conventions de `frontend/src/lib/csv.ts`. Colonnes : exécution, date d'exécution, début et fin de période (UTC), jours, périmètre (code du site ou « Société entière »), contrôle, libellé, version, domaine, résultat, données examinées, anomalies, erreur, provenance, issue de l'exécution, limites.

- Une cellule qui commence par `=`, `+`, `-`, `@`, une tabulation ou un retour chariot (après d'éventuels blancs) est préfixée d'une apostrophe, sauf un nombre ; les guillemets sont doublés.
- 5 000 lignes au plus ; `X-Export-Rows` et `X-Export-Truncated` le disent. `Cache-Control: no-store`.
- Chaque export est journalisé (`data_quality.history.export`) avec filtres, nombre de lignes et troncature.
- Ni compte, ni adresse, ni exemple : les masquages de la lecture s'appliquent.
- Pas de XLSX : aucune bibliothèque de tableur n'est dépendance du backend.

## Limites et hors lot
- **Seuils de conformité** : non configurables. Toute anomalie rend un contrôle `NON_CONFORME` et rien à examiner le rend `DONNEES_INSUFFISANTES`. Seuls les paramètres de détection ci-dessous le sont (P9-08).
- **Déclenchement** : par l'API seulement (bouton de l'écran). Aucune tâche planifiée et aucune commande en ligne : `trigger_source` n'accepte que `API`.
- **Retour arrière** de la migration 0111 : il supprime l'historique et n'est permis qu'en local, test ou CI (`guard_destructive`). Les autres données ne sont pas touchées (empreinte md5 vérifiée par `test_migration_round_trip_preserves_existing_data`).
- **Rétention** : aucune purge de l'historique.
- Aucune limite de fréquence : chaque exécution relance les six requêtes (voir « Mesure »).

## Paramètres de détection (FINAL99 P9-08)

Quatre paramètres, **tous des valeurs de travail** : choisis pour que le contrôle fonctionne, **non validés** par un
exploitant. Ils ne doivent pas être présentés comme des seuils métier.

| Contrôle | Paramètre | Valeur de travail | Bornes |
|---|---|---|---|
| `ROTATION_COMPLETED_WITHOUT_WEIGHING` | `grace_hours` : délai laissé pour saisir la pesée | 24 h | 1 à 168 |
| `GPS_WITHOUT_ASSIGNMENT` | `tolerance_minutes` : marge autour d'une affectation | 30 min | 0 à 720 |
| `GPS_TRACKER_REJECTIONS` | `min_messages` : messages en dessous desquels le traceur n'est pas jugé | 20 | 1 à 100 000 |
| `GPS_TRACKER_REJECTIONS` | `max_rejected_percent` : part refusée ou en quarantaine tolérée | 10 % | 0 à 100 |

- `GET /data-quality/thresholds` (`supervision.quality.read`) : valeur en vigueur, défaut, bornes, origine, date et motif du dernier réglage.
- `POST /data-quality/thresholds` (`supervision.quality.configure` : administrateur de société, responsable d'exploitation **de portée société**) : `{"check_code", "parameter_code", "value", "reason"}`. Motif de 10 à 500 caractères ; `value: null` revient à la valeur de travail. Paramètre inconnu ou hors bornes : 422.
- **Portée société**, pas de site : un réglage par site demanderait une décision sur la priorité entre réglages.
- Table `data_quality_threshold` (0114) : RLS forcée, **ajout seul** (trigger) ; la valeur en vigueur est la dernière ligne. Chaque réglage est audité (`data_quality.threshold.set`, avant/après).
- Les valeurs appliquées sont figées dans chaque résultat d'historique (`data_quality_result.parameters`) et dans chaque anomalie : un réglage ultérieur ne change pas un constat passé.

## Anomalies suivies (FINAL99 P9-08)

Le rapport constate ; l'anomalie se **traite**. Ouvrir les anomalies d'un site transforme chaque ligne à revoir d'un
contrôle en anomalie avec son lignage, un responsable et un cycle.

| Route | Permission |
|---|---|
| `POST /data-quality/anomalies/scan` `{"site_id", "period_days"}` (site obligatoire) | `supervision.quality.manage` |
| `GET /data-quality/anomalies?site_id=&check_code=&status=&mine=&page=&page_size=` | `supervision.quality.read` |
| `GET /data-quality/anomalies/{id}` (détail, lignage, historique) | `supervision.quality.read` |
| `GET /data-quality/anomalies/{id}/assignees` | `supervision.quality.manage` |
| `POST /data-quality/anomalies/{id}/transitions` `{"action": "START"\|"RESOLVE"\|"IGNORE", "version", "comment"}` | `supervision.quality.manage` |
| `POST /data-quality/anomalies/{id}/assignments` `{"assignee_user_id", "version", "comment"}` | `supervision.quality.manage` |
| `GET /data-quality/anomalies/export` (CSV) | `supervision.quality.export` |

`supervision.quality.manage` : administrateur de société, responsable d'exploitation de société ou du site. Chaque
contrôle exige **en plus** la lecture de son module sur le site, comme pour le rapport : une anomalie de pesée est
invisible (404) pour l'administrateur de société.

- **Cycle** : `OPEN` → `IN_PROGRESS` (prise en charge ou affectation) → `RESOLVED`, ou `IGNORED` avec un motif d'au moins 10 caractères. `RESOLVED` et `IGNORED` sont terminaux. La base impose les couples type d'événement / état / responsable / motif (`ck_data_quality_anomaly_event_transition`).
- **Historique en ajout seul** : `data_quality_anomaly_event`, un événement par changement, numéroté (`seq`, unique par anomalie). L'état courant est le dernier événement. Ni modification ni suppression, même pour le propriétaire de la base (trigger). Chaque action est auditée (`data_quality.anomaly.scan`, `.transition`, `.assign`, `.export`).
- **Concurrence** : chaque action porte la `version` lue (nombre d'événements) ; une version périmée → 409. Deux actions simultanées : une seule passe (verrou consultatif par anomalie et contrainte d'unicité). Deux ouvertures simultanées du même site ne créent pas de doublon (verrou par société et site).
- **Responsable** : seulement une personne qui détient `supervision.quality.manage` **et** la lecture du module sur le site ; sinon 422 `REFERENCE_NOT_FOUND`.
- **Doublons** : une donnée déjà couverte (ouverte, en cours ou écartée) par la même version de contrôle n'est pas rouverte. Une donnée résolue qui reste en défaut ouvre une **nouvelle** anomalie : la résolution n'est pas réécrite.
- **Bornes** : 200 anomalies ouvertes par contrôle et par ouverture (`truncated` le dit, relancer continue) ; 15 s par contrôle (`INDISPONIBLE` sinon, sans message de la base) ; 1 à 90 jours.
- **Lignage** (`lineage`) : contrôle, version, domaine, règle en clair (vide si la version a changé depuis), tables lues, paramètres appliqués avec leur origine, période examinée.
- **Isolation** : les trois tables ont la RLS forcée (`app.apply_tenant_rls`). Anomalie d'une autre société, d'un site hors portée ou d'un module non lu : 404 identique (tests IDOR dans `tests/test_data_quality_anomalies.py`).

### Export des anomalies
Mêmes conventions CSV que l'historique (BOM, « ; », neutralisation des formules), 5 000 lignes au plus, filtres de la
liste. Colonnes : anomalie, périmètre, contrôle, libellé, version, domaine, référence, donnée, état, affectée
(oui/non, **jamais de nom ni d'identifiant de compte**), dates, période, tables lues, paramètres et leur origine.

**Pas de XLSX** : ni le backend ni le frontend n'ont de bibliothèque de tableur. Décision « dépendance XLSX » laissée
au propriétaire (ajouter par exemple `openpyxl`, avec revue de licence et de sécurité), le CSV s'ouvre dans un tableur.

### Alertes
Une anomalie `OPEN` ou `IN_PROGRESS` est un signal de la tour de contrôle (source `DATA_QUALITY_ANOMALY`, catégorie
`DATA_QUALITY`, nature « observation statistique »), avec les mêmes filtres de module ; elle disparaît une fois
résolue ou écartée. Le mécanisme de notification existant (`notification_outbox`) est lié aux alertes GPS (clé
étrangère obligatoire) : aucune notification par courriel n'est envoyée pour une anomalie de qualité.

### Limites (P9-08)
- **Déclenchement manuel** : aucune ouverture planifiée.
- **Performance non mesurée** sur des volumes réels (NON VÉRIFIÉ) ; `GPS_WITHOUT_ASSIGNMENT` lit toutes les positions traceur de la période. Le délai de 15 s par contrôle borne le coût.
- **Conservation** : aucune purge des anomalies, événements et réglages.
- `FUEL_ISSUED_TO_OUT_OF_SERVICE_VEHICLE` : une sortie antérieure à tout historique de statut de l'engin n'est pas examinée.
- `GPS_TRACKER_REJECTIONS` ne voit que les refus journalisés : les refus avant authentification et pour débit ne le sont pas (voir l'architecture des données, §7.4).
- Retour arrière de la migration 0114 : supprime anomalies, réglages et résultats d'historique des cinq nouveaux contrôles ; permis seulement en local, test ou CI.

## Conservation et purges (FINAL99 P11-12)

Gouvernance de la conservation : défauts de purge corrigés (migration `0117`), purge réelle verrouillée,
couverture des partitions d'audit qualifiée. **Aucune durée de conservation n'est approuvée** ; aucune purge
n'est planifiée ni exécutée automatiquement. Dossier de décision : `docs/audit/LEDGER_BRUT_RETENTION_OPTIONS.md`.

### Tests `xfail` et `skip` de la base de référence (CI de `7018ade6`)

| Test | Cause exacte | Masque-t-il un défaut ? | Décision |
|---|---|---|---|
| `test_retention_simulation.py::test_defect_gps_purge_function_writes_an_audit_trace` (xfail strict) | `app.purge_gps_positions` (0056) supprimait des positions de **toutes** les sociétés sans écrire dans `audit_event` | **Oui** (défaut réel) | Corrigé par `0117` ; le test passe réellement, `xfail` retiré |
| `test_retention_simulation.py::test_defect_gps_quarantine_has_a_purge_path` (xfail strict) | Aucun chemin de suppression de `fleet_gps_quarantined_position` (ni fonction propriétaire, ni `DELETE` applicatif) | **Oui** (défaut réel : la quarantaine ne pouvait jamais être purgée) | Corrigé par `0117` (`app.purge_gps_quarantined_positions`) ; `xfail` retiré |
| `e2e-demo/demo-gallery.spec.ts` × 3 (390, 768, 1440 px), contrôle `demo-journeys` | `test.skip` tant que `MF_DEMO_GALLERY` ≠ `1` : galerie de captures produite à la demande, pas un test de comportement | Non : les parcours de démonstration sont couverts par les autres spécifications du même contrôle | Conservé (outil de capture, aucune assertion métier masquée) |

Le contrôle `backend` n'a **aucun** test sauté (`9878 passed, 2 xfailed`). Autres `skip` conditionnels du dépôt,
non exécutés en sauté dans la CI de référence : `test_ops_resilience.py` (base non amorcée par `00_bootstrap.sh`),
`test_authz_matrix.py` (permission absente de tout rôle de la société B), `e2e-demo/direct-url-access.spec.ts`
(compte plateforme non fourni), `e2e/ui-gallery.spec.ts` (galerie sur demande) ; et 6 `skipped 'rclone required'`
dans `ops-monitoring` (unittest, outil absent du poste d'exécution). Aucun n'a été ajouté.

### Défauts corrigés (migration `0117`)

1. **Purge GPS sans trace** : chaque exécution réelle écrit un événement `gps.retention.purge` (acteur `SYSTEM`,
   issue `SUCCESS`) **par société touchée** (borne, lignes supprimées, lignes préservées, référence
   d'approbation) et un récapitulatif dans le contexte plateforme, même quand rien n'est supprimé.
2. **Quarantaine jamais purgeable** : `app.purge_gps_quarantined_positions` supprime seulement les positions
   **rejetées motivées** (`DISCARDED`) reçues avant la borne ; une position `PENDING` (jamais revue) est
   conservée. Trace `gps.quarantine.retention.purge`.
3. **Exceptions annoncées par la simulation mais ignorées par la purge** : les positions d'un engin portant une
   alerte GPS ouverte ou un incident HSE `REPORTED`/`INVESTIGATING` sont désormais préservées ; la simulation de
   la fonction (`p_dry_run = true`) annonce exactement ce que la purge réelle supprime (prouvé par test).
4. **Orphelins** : aucune clé étrangère entrante sur les deux tables ; `gps_position_normalized` suit la position
   (`ON DELETE CASCADE`, 0115) — vérifié après purge (aucune ligne dérivée orpheline). Limite connue : le
   pointeur `prev_retained_position_id` (sans clé étrangère, par conception) d'une ligne normalisée conservée
   peut désigner une position purgée ; la normalisation est un dérivé recalculable.

Accès : fonctions `SECURITY DEFINER` du propriétaire, `EXECUTE` retiré à `PUBLIC` (jamais `mf_app`). Le
propriétaire n'ayant pas `BYPASSRLS`, `0117` lui donne des politiques bornées à `app.current_tenant_id()` :
lecture de `gps_alert` et `hse_incident`, insertion dans `audit_event` limitée aux deux actions de purge
(acteur `SYSTEM`, sans utilisateur). La fonction pose le contexte de chaque société tour à tour puis restaure
celui de l'appelant et la RLS forcée des tables purgées.

### Aucune purge destructive active

| Garde-fou | Où | Preuve |
|---|---|---|
| Simulation par défaut (`purge-gps` sans `--apply` ne supprime rien) | `app/cli.py::purge_gps` | `test_retention_purge.py::test_cli_simulates_by_default_and_refuses_real_purge_without_approved_duration` |
| `--apply` refusé sans durée explicite `--days` : `MF_GPS_RETENTION_DAYS` (180 j) n'est qu'une **valeur de travail** de simulation | `app/cli.py` | même test |
| `--apply` refusé sans `--approval <référence de la décision>` (format de référence, pas de texte libre) | `app/cli.py` **et** en base (`app.retention_approval_ref()`, SQLSTATE `MF003`, avant toute suppression) | `test_real_purge_is_refused_without_approval_reference`, `test_gps_advanced.py::test_retention_purge_is_owner_only` |
| 7 jours d'historique minimum | en base (`MF002`) et CLI | tests existants et nouveaux |
| Journal d'audit de chaque purge réelle (par société et plateforme) | `0117` | `test_gps_purge_preserves_exceptions_audits_each_tenant_and_restores_rls`, `test_quarantine_purge_only_removes_old_discarded_rows_and_is_audited`, `test_cli_real_purge_writes_platform_audit_trace` |
| Aucune minuterie, tâche, script ni workflow n'appelle une purge | `infra/`, `scripts/`, `.github/` | `test_no_purge_is_scheduled_or_automated` |
| `mf_app` ne peut ni exécuter les purges ni supprimer, ni forger une trace pour une autre société | droits et RLS | `test_application_role_can_neither_purge_nor_delete`, `test_owner_retention_policies_are_tenant_bound` |

### Couverture des partitions du journal d'audit

Déjà couvert (`test_audit_partitions.py`, P8-04/P9-09) : création à l'identique de 0004 (propriétaire, RLS
forcée, aucun droit `mf_app`), idempotence sans modification des partitions existantes, mois manquant recréé,
refus du rôle applicatif et des horizons hors bornes, rapport de couverture, détection d'une ligne dans la
partition par défaut. Ajouté par P11-12 :

- partition au bon nom mais aux **bornes fausses** : signalée par `check-partitions`, que `ensure-partitions` ne
  répare pas (elle ne touche jamais une partition existante) — à traiter à la main selon le runbook ;
- les traces de purge tombent dans la partition du mois, la partition par défaut reste vide.

La minuterie `minefleet-audit-partitions` reste **non activée** (décision d'exploitation, `RUNBOOK_RESILIENCE.md`).
Horizon actuel : 12 mois créés par la migration 0004 à l'installation de la base ; sans activation de la
minuterie (ou exécution manuelle mensuelle), la couverture décroît d'un mois chaque mois ;
`minefleet audit check-partitions` (et la sonde `audit-partitions` si elle est activée) le signale.

### Règles de conservation proposées (à valider par juriste)

Aucune durée n'est inventée : la colonne « durée » reste à fixer. Base légale de référence identifiée, articles
non cités : loi L/2016/037/AN (cybersécurité et protection des données personnelles), à confirmer par un juriste
guinéen avec le projet de loi examiné par le CNT (dossier de décision §1).

| Donnée | Table | Finalité à préserver | Base légale (à valider) | Durée proposée | Mécanisme prêt |
|---|---|---|---|---|---|
| Positions GPS brutes | `fleet_gps_position` | reconstitution d'incident, preuve d'intégrité | intérêt légitime de sécurité ou consentement (Q1) | **à valider par juriste** | `purge-gps --days N --apply --approval <réf>` |
| Positions en quarantaine rejetées | `fleet_gps_quarantined_position` (`DISCARDED`) | trace du refus contractuel | idem | **à valider par juriste** | `purge-gps --target quarantine …` |
| Positions des alertes | `gps_alert` | historique de sécurité | idem + obligations HSE | **à valider par juriste** | anonymisation conçue, non implémentée |
| Mesures IoT | `iot_wheel_measurement` | preuve des revues IoT | intérêt légitime (maintenance) | **à valider par juriste** | aucune purge |
| Journal d'audit | `audit_event` | traçabilité des accès et décisions | obligation de sécurité | **à valider par juriste + sécurité** | aucune purge (ajout seul) |
| Comptes, sessions, conducteurs | `user_account`, `auth_session`, `driver` | historique et références d'audit | contrat de travail, intérêt légitime | **à valider par juriste** | anonymisation conçue, non implémentée |
| Textes libres | `hse_incident`, `mission`, `work_order` | déclarations HSE, litiges | obligations HSE | **à valider par juriste + HSE** | aucune |
| Documents | `vehicle_document`, `legal_contract_document`, `driver_license` | preuve contractuelle et de conformité | obligation contractuelle | **à valider par juriste** | aucune (fichier objet à part) |
| Journal d'ingestion | `ingestion_journal` | réconciliation, preuve de rejeu | intérêt légitime | **à valider par juriste** | aucune |

Décisions attendues du propriétaire : durées et bases légales ci-dessus ; activation (ou non) de la minuterie des
partitions d'audit ; fenêtre de protection autour d'une alerte ou d'un incident (aujourd'hui : tout l'historique
de l'engin tant que l'alerte ou l'incident est ouvert) ; suspension légale (non modélisée) à vérifier hors
application avant toute purge réelle.
