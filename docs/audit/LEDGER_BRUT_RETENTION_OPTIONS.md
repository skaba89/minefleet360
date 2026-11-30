# Dossier de décision — rétention du ledger brut `telematics_raw_event` (§1.5)

- **Objet** : préparer la décision humaine exigée par `docs/audit/AUDIT_GPS_2026-11-26.md` §1.5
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
