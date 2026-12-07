# Predictive maintenance data readiness

Status: NOT_RUN. No trained model or production inference.

Required dataset: effective-dated sensor/vehicle/tyre association; measured and received timestamps; provenance; maintenance orders; confirmed failure labels and inspection outcomes; operating hours and duty cycle. Separate simulated and physical data. Do not equate missing data with normal operation.

Use temporal train/validation/test splits and hold out vehicles/sites. Exclude features created after the prediction cutoff. Record dataset version, missingness, label coverage, lead time, precision, recall and false alerts per vehicle-hour. Compare with a non-ML baseline. Human review and approved operational limits are mandatory. No automatic immobilisation.

Exit: representative physical dataset, approved labels, reproducible benchmark and documented field acceptance. All evidence NOT_RUN.
