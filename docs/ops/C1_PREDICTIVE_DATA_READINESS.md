# Predictive maintenance data readiness

Status: NOT_RUN. No trained model or production inference.

Required dataset: effective-dated sensor/vehicle/tyre association; measured and received timestamps; provenance; maintenance orders; confirmed failure labels and inspection outcomes; operating hours and duty cycle. Separate simulated and physical data. Do not equate missing data with normal operation.

Use temporal train/validation/test splits and hold out vehicles/sites. Exclude features created after the prediction cutoff. Record dataset version, missingness, label coverage, lead time, precision, recall and false alerts per vehicle-hour. Compare with a non-ML baseline. Human review and approved operational limits are mandatory. No automatic immobilisation.

Exit: representative physical dataset, approved labels, reproducible benchmark and documented field acceptance. All evidence NOT_RUN.

## Mesure des données disponibles (P12-16)

`backend/app/maintenance/predictive_readiness.py` mesure, sans modèle, les données de maintenance disponibles
(historique, pannes étiquetées par symptôme, séparation temporelle, régularité de l'horamètre, provenance).
Statut toujours « prédictif NON QUALIFIÉ ». Exposé en lecture seule depuis P14-07
(`docs/audit/P14-07_PREDICTIF_2026-12-25.md`) ; non exécuté sur données réelles. Détails :
`docs/audit/final99-phase12/P12-16_CARBURANT_DISPATCH_PREDICTIF.md`.
