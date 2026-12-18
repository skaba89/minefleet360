"""Collecteur du relevé d'observabilité P9-28/P11-23 (infra/deploy/collect-observability.py) avec un faux
`docker` : aucune base, aucun conteneur réel. Vérifie la lecture seule sous le rôle mf_monitor (jamais le
super-utilisateur), le mot de passe transmis par l'environnement et jamais en argument, l'écriture atomique 0640
et qu'un échec ou une réponse mal formée ne remplace jamais le relevé précédent."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DEPLOY = Path(__file__).resolve().parents[1] / "infra" / "deploy"
SCRIPT = DEPLOY / "collect-observability.py"

FEATURES = {"ingestion_journal": True, "normalization_watermark": False, "audit_partitioned": True}
SNAPSHOT = {
    "schema": 1,
    "generated_at": "2026-12-18T12:00:00Z",
    "database": {"in_recovery": False, "server_version_num": 160004},
    "features": FEATURES,
    "tenants": [
        {
            "code": "FICTIF-A",
            "demo": False,
            "status": "ACTIVE",
            "gps_last_received_at": None,
            "journal_last_received_at": None,
            "normalization": None,
        }
    ],
    "audit_partitions": {"covered_months": 11, "scan_months": 36, "default_bytes": 0},
}

PASSWORD = "mot-de-passe-fictif-de-test"

# Faux docker : consigne arguments, mot de passe reçu par l'environnement et script, répond le relevé.
FAKE = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_LOG"
printf 'PGPASSWORD=%s\\n' "${PGPASSWORD:-}" >> "$FAKE_ENV_LOG"
script="$(cat)"
printf '%s\\n=====\\n' "$script" >> "$FAKE_LOG"
[[ "${FAKE_FAIL:-}" == "1" ]] && exit 2
printf '%s\\n' "$FAKE_SNAPSHOT"
"""


class CollectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)
        tool = self.root / "bin" / "docker"
        tool.parent.mkdir()
        tool.write_text(FAKE)
        tool.chmod(tool.stat().st_mode | stat.S_IEXEC)
        self.out = self.root / "state" / "snapshot.json"
        self.out.parent.mkdir()
        self.log = self.root / "docker.log"
        self.env_log = self.root / "docker-env.log"
        self.secret = self.root / "secret" / "mf_monitor"
        self.secret.parent.mkdir()
        self.secret.write_text(PASSWORD + "\n")
        self.secret.chmod(0o600)

    def collect(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        base = {k: v for k, v in os.environ.items() if not k.startswith("MF_OBS_")}
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--out", str(self.out), "--password-file", str(self.secret), *args],
            env={
                **base,
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "FAKE_LOG": str(self.log),
                "FAKE_ENV_LOG": str(self.env_log),
                "FAKE_SNAPSHOT": json.dumps(SNAPSHOT),
                **env,
            },
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_releve_ecrit_en_lecture_seule(self) -> None:
        run = self.collect()
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(self.out.read_text()), SNAPSHOT)
        self.assertEqual(stat.S_IMODE(self.out.stat().st_mode), 0o640)
        log = self.log.read_text()
        self.assertIn(
            "exec -i -e PGPASSWORD -e PGCONNECT_TIMEOUT minefleet-db-1 psql -h minefleet-db -U mf_monitor"
            " -d minefleet -XqAt",
            log,
        )
        self.assertNotIn("postgres", log.replace("minefleet", ""))  # jamais le super-utilisateur
        # Mot de passe : reçu par l'environnement, jamais dans les arguments ni dans les sorties.
        self.assertEqual(self.env_log.read_text(), f"PGPASSWORD={PASSWORD}\n")
        self.assertNotIn(PASSWORD, log)
        self.assertNotIn(PASSWORD, run.stdout + run.stderr)
        scripts = [s for s in log.split("=====") if "BEGIN" in s]
        self.assertEqual(len(scripts), 1)
        script = scripts[0]
        self.assertIn("READ ONLY", script)
        self.assertIn("statement_timeout", script)
        self.assertIn("ROLLBACK;", script)
        self.assertIn("SELECT monitor.snapshot();", script)
        for forbidden in ("INSERT", "UPDATE ", "DELETE", "CREATE", "DROP", "TRUNCATE", "COMMIT", "FROM "):
            self.assertNotIn(forbidden, script)

    def test_conteneur_et_base_configurables_et_valides(self) -> None:
        run = self.collect("--container", "mf-autre-db", "--database", "minefleet_x", "--db-host", "db")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("mf-autre-db psql -h db -U mf_monitor -d minefleet_x", self.log.read_text())
        self.assertEqual(self.collect("--container", "db; rm -rf /").returncode, 2)
        self.assertEqual(self.collect("--database", "-c select").returncode, 2)
        self.assertEqual(self.collect("--db-host", "-c select").returncode, 2)

    def test_fichier_de_mot_de_passe_refuse_sans_rien_lire(self) -> None:
        self.secret.chmod(0o640)
        run = self.collect()
        self.assertEqual(run.returncode, 2)
        self.assertIn("groupe ou aux autres", run.stderr)
        self.secret.chmod(0o600)
        for content in ("", "\n", "a\nb\n", " espace\n"):
            self.secret.write_text(content)
            self.assertEqual(self.collect().returncode, 2, repr(content))
        link = self.root / "secret" / "lien"
        self.secret.write_text(PASSWORD)
        link.symlink_to(self.secret)
        self.assertEqual(self.collect("--password-file", str(link)).returncode, 2)
        self.assertEqual(self.collect("--password-file", str(self.root / "absent")).returncode, 2)
        self.assertFalse(self.log.exists(), "aucune connexion sans mot de passe valide")
        self.assertFalse(self.out.exists())

    def test_echec_conserve_le_releve_precedent(self) -> None:
        self.out.write_text('{"precedent": true}')
        for env in (
            {"FAKE_FAIL": "1"},
            {"FAKE_SNAPSHOT": "pas du json"},
            {"FAKE_SNAPSHOT": json.dumps({**SNAPSHOT, "schema": 9})},
            {"FAKE_SNAPSHOT": json.dumps({**SNAPSHOT, "tenants": [{"x": 1}]})},
            {"FAKE_SNAPSHOT": json.dumps({**SNAPSHOT, "features": {"ingestion_journal": True}})},
        ):
            run = self.collect(**env)
            self.assertEqual(run.returncode, 3, env)
            self.assertNotIn("pas du json", run.stderr + run.stdout)
            self.assertEqual(self.out.read_text(), '{"precedent": true}')
        self.assertEqual([p.name for p in self.out.parent.iterdir()], ["snapshot.json"])

    def test_lien_symbolique_refuse(self) -> None:
        target = self.root / "ailleurs.json"
        target.write_text("{}")
        self.out.symlink_to(target)
        self.assertEqual(self.collect().returncode, 3)
        self.assertEqual(target.read_text(), "{}")

    def test_chemin_relatif_ou_repertoire_absent_refuse(self) -> None:
        base = {k: v for k, v in os.environ.items() if not k.startswith("MF_OBS_")}
        for out in ("relatif.json", str(self.root / "absent" / "s.json")):
            run = subprocess.run(
                [sys.executable, str(SCRIPT), "--out", out],
                env=base,
                capture_output=True,
                text=True,
                timeout=30,
            )
            self.assertEqual(run.returncode, 2)

    def test_plan_n_execute_rien(self) -> None:
        run = self.collect("--plan")
        self.assertEqual(run.returncode, 0)
        self.assertIn("READ ONLY", run.stdout)
        self.assertIn("SELECT monitor.snapshot();", run.stdout)
        self.assertFalse(self.log.exists())


class CollectorUnitTests(unittest.TestCase):
    """Unités systemd fournies mais non activées : collecte seule, relevé lisible par la surveillance."""

    def test_unite_de_collecte(self) -> None:
        service = (DEPLOY / "systemd" / "minefleet-observability-collect.service").read_text()
        self.assertIn(
            "collect-observability.py --out /var/lib/minefleet-observability/snapshot.json", service
        )
        # Mot de passe de mf_monitor par LoadCredential (copie privée), jamais en clair dans l'unité.
        self.assertIn("LoadCredential=mf_monitor:/etc/minefleet/observability-db.secret", service)
        self.assertIn("--password-file %d/mf_monitor", service)
        self.assertNotIn("PGPASSWORD=", service)
        self.assertNotIn("-U postgres", service)
        self.assertIn("Group=minefleet-monitor", service)
        self.assertIn("StateDirectoryMode=0750", service)
        self.assertIn("ProtectSystem=strict", service)
        self.assertNotIn("EnvironmentFile", service)  # aucun secret lu
        self.assertNotIn(".env.prod", service.split("[Service]")[1].replace("ni .env.prod", ""))
        timer = (DEPLOY / "systemd" / "minefleet-observability-collect.timer").read_text()
        self.assertIn("Unit=minefleet-observability-collect.service", timer)

    def test_modele_de_configuration_tout_coupe(self) -> None:
        example = (DEPLOY / "systemd" / "monitor.env.example").read_text()
        active = [line for line in example.splitlines() if line.startswith(("MF_OBS_", "MF_DISK_"))]
        self.assertEqual(active, [], "aucune sonde P9-28 ne doit être active dans le modèle")
        self.assertIn("#MF_OBS_CHECKS=", example)


if __name__ == "__main__":
    unittest.main()
