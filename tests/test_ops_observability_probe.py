"""Sondes d'observabilité P9-28 (infra/deploy/probe-observability.py) : relevés simulés, sans base ni réseau
réel. Vérifie le comportement par défaut (tout coupé), les seuils, « non planifié » et l'absence d'alerte
quand la passerelle IA est coupée."""

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from collections import namedtuple
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

DEPLOY = Path(__file__).resolve().parents[1] / "infra" / "deploy"
SCRIPT = DEPLOY / "probe-observability.py"
spec = importlib.util.spec_from_file_location("probe_observability", SCRIPT)
assert spec and spec.loader
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
FEATURES = {"ingestion_journal": True, "normalization_watermark": True, "audit_partitioned": True}


def iso(minutes_ago: float) -> str:
    return (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def snapshot(**overrides: object) -> dict:
    value = {
        "schema": 1,
        "generated_at": iso(2),
        "database": {"in_recovery": False, "server_version_num": 160004},
        "features": dict(FEATURES),
        "tenants": [
            {
                "code": "FICTIF-A",
                "demo": False,
                "status": "ACTIVE",
                "gps_last_received_at": iso(10),
                "journal_last_received_at": iso(10),
                "normalization": [
                    {"flow": "GPS_POSITION", "status": "UP_TO_DATE", "finished_at": iso(120)},
                    {"flow": "WEIGHING_TICKET", "status": "UP_TO_DATE", "finished_at": iso(120)},
                ],
            },
            {
                "code": "FICTIF-B",
                "demo": True,
                "status": "ACTIVE",
                "gps_last_received_at": None,
                "journal_last_received_at": None,
                "normalization": [],
            },
        ],
        "audit_partitions": {"covered_months": 11, "scan_months": 36, "default_bytes": 0},
    }
    value.update(overrides)
    return value


class ObservabilityProbeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "snapshot.json"

    def run_probe(self, env: dict[str, str], value: dict | None = None):  # type: ignore[no-untyped-def]
        if value is not None:
            self.path.write_text(json.dumps(value))
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("MF_OBS_", "MF_DISK_"))}
        with patch.dict(os.environ, {**clean, "MF_OBS_SNAPSHOT": str(self.path), **env}, clear=True):
            return probe.run(NOW)

    # --- Par défaut ---------------------------------------------------------------------------------

    def test_coupe_par_defaut_aucune_alerte(self) -> None:
        report = self.run_probe({})
        self.assertEqual(report.code, 0)
        self.assertEqual(
            report.lines, ["DISABLED: aucune sonde d'observabilité activée (MF_OBS_CHECKS vide)"]
        )

    def test_script_reel_coupe_par_defaut(self) -> None:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("MF_OBS_", "MF_DISK_"))}
        run = subprocess.run(
            [sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=20
        )
        self.assertEqual(run.returncode, 0)
        self.assertIn("DISABLED", run.stdout)

    def test_sonde_inconnue_ou_seuil_invalide_unknown(self) -> None:
        self.assertEqual(self.run_probe({"MF_OBS_CHECKS": "disk,magie"}).code, 3)
        self.assertEqual(self.run_probe({"MF_OBS_CHECKS": "disk", "MF_DISK_CRIT_PERCENT": "abc"}).code, 3)
        self.assertEqual(
            self.run_probe(
                {"MF_OBS_CHECKS": "disk", "MF_DISK_WARN_PERCENT": "95", "MF_DISK_CRIT_PERCENT": "90"}
            ).code,
            3,
        )

    # --- Disque -------------------------------------------------------------------------------------

    def disk(self, used: int, free: int, **env: str):  # type: ignore[no-untyped-def]
        usage = namedtuple("usage", "total used free")(used + free, used, free)
        with patch.object(probe.shutil, "disk_usage", return_value=usage):
            return self.run_probe({"MF_OBS_CHECKS": "disk", **env})

    def test_disque_seuils(self) -> None:
        self.assertEqual(self.disk(70, 30).code, 0)
        warning = self.disk(79, 21)
        self.assertEqual(warning.code, 0)
        self.assertTrue(warning.lines[0].startswith("WARNING: disque / occupé à 79 %"))
        self.assertEqual(self.disk(91, 9).code, 2)
        self.assertEqual(self.disk(80, 20, MF_DISK_WARN_PERCENT="60", MF_DISK_CRIT_PERCENT="80").code, 2)

    def test_disque_arrondi_comme_df(self) -> None:
        self.assertIn("75 %", self.disk(7401, 2599).lines[0])  # 74,01 % → 75 %, comme df

    def test_disque_illisible_unknown(self) -> None:
        with patch.object(probe.shutil, "disk_usage", side_effect=OSError):
            self.assertEqual(self.run_probe({"MF_OBS_CHECKS": "disk"}).code, 3)

    # --- Passerelle IA ------------------------------------------------------------------------------

    def test_ia_coupee_est_normale(self) -> None:
        report = self.run_probe({"MF_OBS_CHECKS": "ai"})
        self.assertEqual(report.code, 0)
        self.assertIn("coupée", report.lines[0])

    def test_ia_url_refusee(self) -> None:
        for url in (
            "http://exemple.org",
            "https://u:p@exemple.org",
            "https://exemple.org/v1",
            "ftp://10.0.0.1",
        ):
            self.assertEqual(
                self.run_probe({"MF_OBS_CHECKS": "ai", "MF_OBS_AI_GATEWAY_URL": url}).code, 3, url
            )

    def test_ia_active_sante_et_panne(self) -> None:
        statuses = [200, 503]

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(statuses.pop(0) if self.path == "/healthz" else 404)
                self.end_headers()

            def log_message(self, *_args: object) -> None:
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        env = {"MF_OBS_CHECKS": "ai", "MF_OBS_AI_GATEWAY_URL": f"http://127.0.0.1:{server.server_port}"}
        self.assertEqual(self.run_probe(env).code, 0)
        self.assertEqual(self.run_probe(env).code, 2)
        server.shutdown()
        server.server_close()
        self.assertEqual(self.run_probe(env).code, 2)  # active mais injoignable

    # --- Relevé -------------------------------------------------------------------------------------

    def test_releve_absent_perime_futur_ou_lien_unknown(self) -> None:
        env = {"MF_OBS_CHECKS": "database"}
        self.assertEqual(self.run_probe(env).code, 3)
        self.assertEqual(self.run_probe(env, snapshot(generated_at=iso(30))).code, 3)
        self.assertEqual(self.run_probe(env, snapshot(generated_at=iso(-30))).code, 3)
        self.assertEqual(self.run_probe(env, snapshot(schema=2)).code, 3)
        self.path.write_text("{")
        self.assertEqual(self.run_probe(env).code, 3)
        target = Path(self.dir.name) / "vrai.json"
        target.write_text(json.dumps(snapshot()))
        self.path.unlink()
        self.path.symlink_to(target)
        self.assertEqual(self.run_probe(env).code, 3)

    def test_base(self) -> None:
        env = {"MF_OBS_CHECKS": "database"}
        self.assertEqual(self.run_probe(env, snapshot()).code, 0)
        recovering = snapshot(database={"in_recovery": True, "server_version_num": 160004})
        self.assertEqual(self.run_probe(env, recovering).code, 2)

    # --- GPS et journal d'ingestion -----------------------------------------------------------------

    def test_gps_non_configure_aucune_alerte(self) -> None:
        report = self.run_probe({"MF_OBS_CHECKS": "gps"}, snapshot())
        self.assertEqual(report.code, 0)
        self.assertTrue(report.lines[0].startswith("NOT_CONFIGURED: GPS"))

    def test_gps_age_par_societe(self) -> None:
        env = {"MF_OBS_CHECKS": "gps", "MF_OBS_GPS_TENANTS": "FICTIF-A"}
        self.assertEqual(self.run_probe(env, snapshot()).code, 0)
        self.assertEqual(self.run_probe({**env, "MF_OBS_GPS_MAX_AGE_MINUTES": "5"}, snapshot()).code, 2)
        self.assertEqual(self.run_probe({**env, "MF_OBS_GPS_TENANTS": "FICTIF-A:5"}, snapshot()).code, 2)
        # Société listée sans aucune position : critique ; société absente du relevé : inconnue.
        self.assertEqual(self.run_probe({**env, "MF_OBS_GPS_TENANTS": "FICTIF-B"}, snapshot()).code, 2)
        self.assertEqual(self.run_probe({**env, "MF_OBS_GPS_TENANTS": "AUTRE"}, snapshot()).code, 3)
        self.assertEqual(self.run_probe({**env, "MF_OBS_GPS_TENANTS": "FICTIF-A:0"}, snapshot()).code, 3)
        self.assertEqual(self.run_probe({**env, "MF_OBS_GPS_TENANTS": "x;rm"}, snapshot()).code, 3)

    def test_journal_ingestion(self) -> None:
        env = {"MF_OBS_CHECKS": "ingestion", "MF_OBS_INGESTION_TENANTS": "FICTIF-A:30"}
        self.assertEqual(self.run_probe(env, snapshot()).code, 0)
        self.assertEqual(
            self.run_probe({**env, "MF_OBS_INGESTION_TENANTS": "FICTIF-A:5"}, snapshot()).code, 2
        )
        absent = snapshot(features={**FEATURES, "ingestion_journal": False})
        self.assertEqual(self.run_probe(env, absent).code, 3)
        self.assertTrue(
            self.run_probe({"MF_OBS_CHECKS": "ingestion"}, snapshot()).lines[0].startswith("NOT_CONFIGURED")
        )

    # --- Normalisation P9-06 ------------------------------------------------------------------------

    def test_normalisation_non_planifiee_sans_alerte(self) -> None:
        report = self.run_probe({"MF_OBS_CHECKS": "normalization"}, snapshot(tenants=[]))
        self.assertEqual(report.code, 0)
        self.assertTrue(report.lines[0].startswith("NOT_SCHEDULED"))

    def test_normalisation_planifiee(self) -> None:
        env = {"MF_OBS_CHECKS": "normalization", "MF_OBS_NORMALIZATION_MAX_AGE_HOURS": "26"}
        ok = self.run_probe(env, snapshot())
        self.assertEqual(ok.code, 0)
        self.assertIn("2 curseur(s)", ok.lines[-1])
        self.assertEqual(
            self.run_probe({**env, "MF_OBS_NORMALIZATION_MAX_AGE_HOURS": "1"}, snapshot()).code, 2
        )
        failed = snapshot()
        failed["tenants"][0]["normalization"][0]["status"] = "FAILED"
        self.assertEqual(self.run_probe(env, failed).code, 2)
        self.assertEqual(self.run_probe(env, snapshot(tenants=[])).code, 3)  # planifiée mais jamais exécutée
        absent = snapshot(features={**FEATURES, "normalization_watermark": False})
        self.assertEqual(self.run_probe(env, absent).code, 3)

    # --- Partitions d'audit -------------------------------------------------------------------------

    def test_partitions_audit(self) -> None:
        env = {"MF_OBS_CHECKS": "audit-partitions"}
        self.assertEqual(self.run_probe(env, snapshot()).code, 0)
        short = snapshot(audit_partitions={"covered_months": 2, "scan_months": 36, "default_bytes": 0})
        report = self.run_probe(env, short)
        self.assertEqual(report.code, 2)
        self.assertIn("ensure-partitions", report.lines[-1])
        self.assertEqual(self.run_probe({**env, "MF_OBS_AUDIT_MIN_MONTHS": "1"}, short).code, 0)
        dirty = snapshot(audit_partitions={"covered_months": 11, "scan_months": 36, "default_bytes": 8192})
        self.assertEqual(self.run_probe(env, dirty).code, 2)
        missing = snapshot(audit_partitions={"covered_months": 11, "scan_months": 36, "default_bytes": None})
        self.assertEqual(self.run_probe(env, missing).code, 2)
        self.assertEqual(self.run_probe(env, snapshot(audit_partitions=None)).code, 3)

    # --- Agrégation ---------------------------------------------------------------------------------

    def test_critique_l_emporte_sur_inconnu(self) -> None:
        env = {"MF_OBS_CHECKS": "gps audit-partitions", "MF_OBS_GPS_TENANTS": "AUTRE"}
        short = snapshot(audit_partitions={"covered_months": 0, "scan_months": 36, "default_bytes": 0})
        self.assertEqual(self.run_probe(env, short).code, 2)


class ProbeAllIntegrationTests(unittest.TestCase):
    """probe-all.sh : rien ne change si MF_OBS_CHECKS est vide ; sinon la sonde compte comme les autres."""

    def run_all(self, obs_code: int, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
        with tempfile.TemporaryDirectory() as root:
            shutil.copy(DEPLOY / "probe-all.sh", root)
            for name in (
                "probe-database.sh",
                "probe-backup-freshness.sh",
                "probe-scheduled-jobs.sh",
                "probe-health.sh",
            ):
                (Path(root) / name).write_text("exit 0\n")
            (Path(root) / "probe-observability.py").write_text(f"import sys\nsys.exit({obs_code})\n")
            base = {k: v for k, v in os.environ.items() if not k.startswith("MF_OBS_")}
            return subprocess.run(
                ["bash", str(Path(root) / "probe-all.sh")],
                env={**base, "MINEFLEET_BASE_URL": "https://exemple.invalid", **env},
                capture_output=True,
                text=True,
                timeout=20,
            )

    def test_coupee_par_defaut(self) -> None:
        run = self.run_all(2, {})
        self.assertEqual(run.returncode, 0)
        self.assertNotIn("Observability", run.stdout)

    def test_activee_compte_dans_le_resultat(self) -> None:
        self.assertEqual(self.run_all(0, {"MF_OBS_CHECKS": "disk"}).returncode, 0)
        run = self.run_all(2, {"MF_OBS_CHECKS": "disk"})
        self.assertEqual(run.returncode, 2)
        self.assertIn("CRITICAL: Observability (disk)", run.stdout)
        self.assertEqual(self.run_all(3, {"MF_OBS_CHECKS": "disk"}).returncode, 3)


if __name__ == "__main__":
    unittest.main()
