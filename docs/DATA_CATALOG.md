# Catalogue des données

> Généré par `scripts/gen_data_catalog.py` (base et `docs/data_catalog.yaml`). Ne pas modifier.

128 tables : 120 isolées par société (RLS forcée), 8 communes, 44 protégées contre la modification par un trigger.

Ce classement est technique. Il ne vaut pas avis juridique : la revue par un juriste reste à faire.

## Durées de conservation constatées

- Positions GPS (`fleet_gps_position`) et positions rejetées en quarantaine : aucune purge active. Durée non approuvée (180 jours de `MF_GPS_RETENTION_DAYS` = valeur de travail pour la simulation seulement). Purge réelle seulement par `minefleet purge-gps --apply --days N --approval <référence>`, refusée par la base sans approbation, tracée par société (0117).
- Positions GPS en quarantaine (`fleet_gps_quarantined_position`) et positions des alertes (`gps_alert`) : **aucune purge**. Elles survivent à la purge des positions.
- Comptes et conducteurs : une colonne `anonymized_at` existe, mais **aucune fonction ne l'alimente** : rien n'est anonymisé aujourd'hui.
- Journal d'ingestion (`ingestion_journal`) : flux machine (GPS, TPMS) et, depuis 0119, saisies terrain rejouées (`FIELD_REPLAY`) ; **aucune purge**, ajout seul (trigger) ; ni coordonnées, ni corps de message, ni texte saisi, ni compte : seulement identifiants, horodatages, issue, motif et empreinte (clé de déduplication des saisies = `k:` + SHA-256 de la clé d'idempotence aléatoire). Il survit à la purge des positions.
- Anomalies de qualité suivies (`data_quality_anomaly`, `data_quality_anomaly_event`) et réglages des seuils (`data_quality_threshold`) : **aucune purge**, ajout seul (trigger). Motifs et commentaires en texte libre.
- Lignes normalisées (`gps_position_normalized`, `weighing_ticket_normalized`) : données dérivées, recalculables, sans coordonnées ; supprimées en cascade avec leur ligne source (purge GPS comprise). Curseurs (`normalization_watermark`) : une ligne par société et par flux, mise à jour en place.
- Journal d'audit, adresses IP comprises : aucune purge ; la modification est bloquée par conception.
- Autres tables : aucune purge automatique. Les durées restent à fixer avec un juriste.

## Données communes à toutes les sociétés

- `billing_invoice_sequence` : compteur de numérotation des factures
- `license_category_ref` : catégories de permis
- `role` : liste fermée des rôles
- `role_allowed_scope` : portées autorisées par rôle
- `saas_plan` : plans proposés par la plateforme
- `vehicle_category_document_template` : documents exigés par modèle
- `vehicle_category_template` : modèles de catégories d'engins
- `vehicle_category_template_license` : permis exigés par modèle

## Colonnes : identifie une personne

- `audit_event` : `ip_address`, `user_agent`
- `auth_session` : `ip_address`, `user_agent`
- `driver` : `employee_number`, `last_name`, `first_name`, `phone`
- `driver_license` : `license_number`, `document_reference`
- `driver_qualification` : `issued_by_name`, `reference`
- `user_account` : `email`, `display_name`, `phone`
- `user_alert_notification` : `phone_e164`
- `vehicle_assignment` : `eligibility_snapshot`

## Colonnes : texte libre, peut nommer une personne

- `audit_event` : `before_data`, `after_data`
- `billing_invoice` : `void_reason`, `notes`
- `contract_tariff` : `note`
- `cost_budget` : `note`
- `data_quality_anomaly_event` : `comment`
- `data_quality_threshold` : `reason`
- `driver` : `external_company_name`, `unavailability_reason`
- `driver_license` : `status_note`
- `driver_qualification` : `restrictions`
- `fleet_gps_quarantined_position` : `discard_reason`
- `fuel_consumption_review` : `comment`
- `fuel_pump_anomaly_assignment` : `reason`
- `fuel_pump_anomaly_case` : `qualification_reason`
- `fuel_pump_anomaly_event` : `justification`
- `fuel_supplier` : `name`
- `gps_alert` : `acknowledgement_note`
- `hse_corrective_action` : `title`, `description`, `status_reason`, `completion_note`
- `hse_incident` : `title`, `description`, `location_note`, `immediate_actions`, `status_reason`, `root_cause`, `investigation_summary`
- `hse_incident_event` : `reason`
- `hse_inspection` : `area_note`, `note`
- `hse_inspection_answer` : `comment`
- `iot_wheel_binding` : `close_reason`
- `iot_wheel_review_decision` : `note`
- `legal_contract` : `title`, `counterparty_name`, `review_note`
- `legal_contract_document` : `original_filename`
- `maintenance_plan` : `suspension_reason`
- `maintenance_service_declaration` : `note`, `decision_note`
- `mining_review_decision` : `reason`
- `mining_route_closure` : `reason`
- `mining_tolerance_qualification` : `justification`
- `mining_vehicle_profile` : `justification`
- `mission` : `status_reason`, `notes`
- `mission_event` : `reason`
- `site_objective` : `reason`
- `spare_part_purchase_order` : `supplier_name`
- `spare_part_replenishment` : `decision_note`
- `subcontractor` : `legal_name`, `status_reason`, `notes`
- `tenant_subscription` : `suspension_reason`, `notes`
- `tyre` : `scrap_reason`
- `tyre_event` : `note`
- `vehicle` : `notes`
- `vehicle_assignment` : `status_reason`
- `vehicle_document` : `status_reason`
- `vehicle_meter_reading` : `reset_reason`
- `weighing_ticket` : `degraded_reason`
- `weighing_ticket_decision` : `reason`
- `work_order` : `description`, `status_reason`, `diagnosis`, `work_done`, `parts_note`
- `work_order_event` : `reason`
- `work_order_labour` : `note`

## Colonnes : position d'un engin, donc de son conducteur

- `fleet_gps_position` : `latitude`, `longitude`
- `fleet_gps_quarantined_position` : `latitude`, `longitude`
- `gps_alert` : `latitude`, `longitude`
- `gps_position_normalized` : `segment_m`

## Colonnes : secret ou empreinte de secret

- `account_token` : `token_hash`
- `auth_session` : `refresh_hash_current`, `refresh_hash_previous`, `consumed_refresh_hashes`
- `fleet_gps_device_credential` : `secret_fingerprint`
- `iot_gateway_credential` : `verifier`
- `user_account` : `password_hash`, `mfa_secret_encrypted`, `mfa_pending_secret_encrypted`, `mfa_recovery_hashes`

## Tables par domaine

### Plateforme, comptes et traçabilité

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `account_token` | oui | non | `user_account_id`, `created_by` |
| `audit_event` | oui | oui | `actor_user_id` |
| `auth_session` | oui | non | `user_account_id` |
| `idempotency_record` | oui | non | `user_account_id` |
| `notification_outbox` | oui | non | `user_account_id` |
| `role` | non | non | — |
| `role_allowed_scope` | non | non | — |
| `tenant` | oui | non | `created_by`, `updated_by` |
| `user_account` | oui | non | `user_account_id`, `created_by`, `updated_by` |
| `user_alert_notification` | oui | non | `user_account_id` |
| `user_role_assignment` | oui | non | `user_account_id`, `granted_by`, `revoked_by` |

### Abonnements et facturation SaaS

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `billing_invoice` | oui | non | `created_by`, `updated_by` |
| `billing_invoice_line` | oui | non | `created_by` |
| `billing_invoice_sequence` | non | non | — |
| `saas_plan` | non | non | `created_by`, `updated_by` |
| `tenant_subscription` | oui | non | `created_by`, `updated_by` |

### Sites, lieux et matières

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `material` | oui | non | `created_by`, `updated_by` |
| `site` | oui | non | `created_by`, `updated_by` |
| `site_location` | oui | non | `created_by`, `updated_by` |

### Engins et affectations

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `vehicle` | oui | non | `created_by`, `updated_by` |
| `vehicle_assignment` | oui | non | `driver_id`, `created_by`, `updated_by` |
| `vehicle_category` | oui | non | `created_by`, `updated_by` |
| `vehicle_category_document` | oui | non | `created_by`, `updated_by` |
| `vehicle_category_document_template` | non | non | — |
| `vehicle_category_license_category` | oui | non | — |
| `vehicle_category_template` | non | non | — |
| `vehicle_category_template_license` | non | non | — |
| `vehicle_document` | oui | non | `created_by`, `updated_by` |
| `vehicle_meter_reading` | oui | oui | `recorded_by` |
| `vehicle_status_history` | oui | oui | `changed_by` |

### Conducteurs

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `driver` | oui | non | `driver_id`, `user_account_id`, `created_by`, `updated_by` |
| `driver_license` | oui | non | `driver_id`, `verified_by`, `created_by`, `updated_by` |
| `driver_qualification` | oui | non | `driver_id`, `created_by`, `updated_by` |
| `license_category_ref` | non | non | — |

### GPS

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `fleet_gps_device_binding` | oui | non | — |
| `fleet_gps_device_credential` | oui | non | — |
| `fleet_gps_device_sequence` | oui | non | — |
| `fleet_gps_phone_share` | oui | non | `user_account_id` |
| `fleet_gps_position` | oui | oui | — |
| `fleet_gps_quarantined_position` | oui | non | `discarded_by` |
| `gps_alert` | oui | non | `acknowledged_by` |
| `gps_position_normalized` | oui | non | — |
| `site_geofence` | oui | non | `created_by`, `updated_by` |
| `site_gps_policy` | oui | non | `updated_by` |

### Missions et pesées

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `mission` | oui | non | `driver_id`, `created_by`, `updated_by` |
| `mission_event` | oui | oui | `actor_user_id` |
| `rotation` | oui | non | `driver_id` |
| `weighing_ticket` | oui | oui | `recorded_by` |
| `weighing_ticket_decision` | oui | oui | `decided_by` |
| `weighing_ticket_normalized` | oui | non | — |

### Réseau minier

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `mining_readiness_report` | oui | non | `actor_user_id` |
| `mining_review_decision` | oui | non | `actor_user_id` |
| `mining_road_allowed_category` | oui | non | — |
| `mining_road_restriction` | oui | non | — |
| `mining_route_closure` | oui | non | — |
| `mining_route_node` | oui | non | — |
| `mining_route_revision` | oui | non | `approved_by` |
| `mining_route_segment` | oui | non | — |
| `mining_tolerance_qualification` | oui | non | `responsible_user_id`, `proposed_by`, `approved_by` |
| `mining_vehicle_profile` | oui | non | `approved_by`, `approved_by_secondary` |

### Atelier, entretien et pièces

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `maintenance_counter` | oui | non | — |
| `maintenance_due` | oui | non | — |
| `maintenance_labour_rate` | oui | oui | `created_by` |
| `maintenance_meter_reconciliation_approval` | oui | oui | `approved_by` |
| `maintenance_plan` | oui | non | `created_by`, `updated_by` |
| `maintenance_service_declaration` | oui | non | `declared_by`, `decided_by` |
| `maintenance_service_meter_baseline` | oui | oui | `recorded_by` |
| `spare_part` | oui | non | — |
| `spare_part_balance` | oui | non | — |
| `spare_part_movement` | oui | oui | `recorded_by` |
| `spare_part_purchase_order` | oui | non | `created_by` |
| `spare_part_replenishment` | oui | non | `created_by`, `decision_by` |
| `spare_part_reservation` | oui | non | `created_by` |
| `spare_part_store` | oui | non | — |
| `work_order` | oui | non | `assigned_to`, `reported_by`, `approved_by`, `closed_by`, `created_by`, `updated_by` |
| `work_order_event` | oui | oui | `actor_user_id`, `subject_user_id` |
| `work_order_labour` | oui | oui | `mechanic_id`, `recorded_by` |

### Carburant

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `fuel_consumption_review` | oui | oui | `actor_user_id` |
| `fuel_consumption_work_order` | oui | oui | — |
| `fuel_issue` | oui | oui | `driver_id`, `requested_by` |
| `fuel_issue_decision` | oui | oui | `decided_by` |
| `fuel_pump` | oui | non | `created_by`, `updated_by` |
| `fuel_pump_anomaly_assignment` | oui | oui | `assignee_user_id`, `actor_user_id` |
| `fuel_pump_anomaly_case` | oui | oui | `created_by` |
| `fuel_pump_anomaly_event` | oui | oui | `actor_user_id` |
| `fuel_pump_meter_reading` | oui | oui | `recorded_by` |
| `fuel_purchase_decision` | oui | oui | `decided_by` |
| `fuel_purchase_order` | oui | oui | `created_by` |
| `fuel_purchase_receipt` | oui | oui | `recorded_by` |
| `fuel_stock_alert` | oui | non | `acknowledged_by` |
| `fuel_stock_movement` | oui | oui | `recorded_by` |
| `fuel_stocktake` | oui | oui | `recorded_by` |
| `fuel_supplier` | oui | non | `created_by`, `updated_by` |
| `fuel_tank` | oui | non | `created_by`, `updated_by` |

### Pneus

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `tyre` | oui | non | `created_by`, `updated_by` |
| `tyre_event` | oui | oui | `actor_user_id` |

### Capteurs

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `iot_credential_revocation` | oui | non | — |
| `iot_entitlement` | oui | non | — |
| `iot_gateway` | oui | non | — |
| `iot_gateway_credential` | oui | non | — |
| `iot_manufacturer` | oui | non | — |
| `iot_sensor` | oui | non | — |
| `iot_wheel_binding` | oui | non | `created_by`, `closed_by` |
| `iot_wheel_measurement` | oui | oui | — |
| `iot_wheel_review_decision` | oui | oui | `assignee_user_id`, `actor_user_id` |
| `iot_wheel_review_event` | oui | oui | — |

### Sécurité (HSE)

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `hse_checklist_template` | oui | oui | `created_by` |
| `hse_corrective_action` | oui | non | `owner_user_id`, `completed_by`, `verified_by`, `created_by`, `updated_by` |
| `hse_counter` | oui | non | — |
| `hse_evidence` | oui | oui | `uploaded_by` |
| `hse_incident` | oui | non | `reported_by`, `closed_by`, `created_by`, `updated_by` |
| `hse_incident_event` | oui | oui | `actor_user_id` |
| `hse_inspection` | oui | oui | `performed_by` |
| `hse_inspection_answer` | oui | oui | — |

### Juridique, assurance et sous-traitance

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `insurance_policy` | oui | non | `created_by` |
| `legal_contract` | oui | non | `created_by`, `reviewed_by` |
| `legal_contract_document` | oui | non | `uploaded_by` |
| `subcontractor` | oui | non | `created_by`, `updated_by` |

### Coûts et tarifs

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `contract_tariff` | oui | oui | `created_by` |
| `cost_budget` | oui | oui | `created_by` |

### Qualité des données

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `data_quality_anomaly` | oui | oui | `detected_by` |
| `data_quality_anomaly_event` | oui | oui | `assignee_user_id`, `actor_user_id` |
| `data_quality_result` | oui | oui | — |
| `data_quality_run` | oui | oui | `requested_by` |
| `data_quality_threshold` | oui | oui | `set_by` |
| `ingestion_journal` | oui | oui | — |
| `normalization_watermark` | oui | non | — |

### Objectifs par site

| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |
|---|---|---|---|
| `site_objective` | oui | oui | `created_by` |

## Vues analytiques (data marts)

Aucune donnée copiée : calcul à la lecture, sous la RLS de l'appelant (`security_invoker`). Règles et provenance : `docs/architecture/DATA_ENGINEERING_ARCHITECTURE.md` §10.

| Vue | Domaine | Exécutée sous la RLS de l'appelant | Rôle |
|---|---|---|---|
| `mart_dim_material` | Sites, lieux et matières | oui | dimension matière |
| `mart_dim_site` | Sites, lieux et matières | oui | dimension site (code, nom, type, statut, fuseau effectif du site sinon de la société) |
| `mart_dim_vehicle` | Engins et affectations | oui | dimension engin (site actuel, catégorie, propriété, dates de service) |
| `mart_rotation` | Missions et pesées | oui | fait rotations, une ligne par rotation terminée (jour local de déchargement, trajet, engin, durées des étapes ; aucune personne) |
| `mart_site_production_day` | Missions et pesées | oui | fait production pesée par site, jour local de déchargement et matière (pesées seulement, jamais GPS) |
| `mart_vehicle_fuel_day` | Carburant | oui | fait carburant par engin, site de la sortie et jour local de la demande |
| `mart_vehicle_maintenance_day` | Atelier, entretien et pièces | oui | fait maintenance par engin et jour local de clôture d'OT (correctifs, main-d'œuvre, pièces) |
