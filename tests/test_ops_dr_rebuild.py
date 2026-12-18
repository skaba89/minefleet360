"""Remise en service sur hôte neuf (P9-27) : refus et garde-fous de dr-rebuild-host.sh, sans Docker.

``docker`` est remplacé par un faux qui journalise chaque appel : on vérifie qu'un refus arrive
AVANT toute création (aucun ``compose up``) et qu'aucune suppression ne vise un autre projet.
La remise en service réelle (PostGIS, restauration, API, web, lecture métier) est exercée par le
job CI ``backup-restore`` sur une source synthétique.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "infra/deploy"
SCRIPT = DEPLOY / "dr-rebuild-host.sh"
SOURCE_SCRIPT = DEPLOY / "dr-synthetic-source.sh"
OVERRIDE = DEPLOY / "docker-compose.dr.yml"
OBJECT = "minefleet-20261218T120000Z.dump.gpg"

SPEC = importlib.util.spec_from_file_location("dr_rebuild_checks", DEPLOY / "dr_rebuild_checks.py")
checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checks)

FAKE_DOCKER = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$FAKE_DOCKER_LOG"
case "$1 $2" in
  "compose version") exit 0 ;;
  "compose -p")
    case " $* " in *" down "*) exit 0 ;; esac
    exit 0 ;;
  "compose ls") printf '%s\\n' "${FAKE_COMPOSE_LS:-[]}"; exit 0 ;;
  "ps -aq") printf '%s' "${FAKE_PS:-}"; exit 0 ;;
  "network ls") exit 0 ;;
  "volume inspect") exit 1 ;;
  "volume ls") exit 0 ;;
  "inspect --format") printf '%s\\n' "${FAKE_LABEL:-<no value>}"; exit 0 ;;
esac
exit 0
"""


class DrRebuildRefusals(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        bindir = self.tmp / "bin"
        bindir.mkdir()
        docker = bindir / "docker"
        docker.write_text(FAKE_DOCKER)
        docker.chmod(0o700)
        self.log = self.tmp / "docker.log"
        self.log.write_text("")
        self.vault = self.tmp / "vault"
        self.vault.mkdir()
        self.object = self.vault / OBJECT
        self.object.write_bytes(b"synthetic-encrypted-object-without-data")
        digest = subprocess.run(
            ["sha256sum", str(self.object)], check=True, capture_output=True, text=True
        ).stdout.split()[0]
        (self.vault / f"{OBJECT}.sha256").write_text(f"{digest}  {OBJECT}\n")
        self.passphrase = self.tmp / "passphrase"
        self.passphrase.write_text("synthetic-passphrase-for-offline-tests-only-0123456789\n")
        self.passphrase.chmod(0o600)
        self.credentials = self.tmp / "smoke.env"
        self.credentials.write_text(
            "MF_SMOKE_WORKSPACE=fictif-minier\nMF_SMOKE_EMAIL=dispatcher@fictif-minier.example.com\n"
            "MF_SMOKE_PASSWORD=fake-offline-only\n"
        )
        self.credentials.chmod(0o600)
        self.workdir = self.tmp / "work"
        self.env = {
            **os.environ,
            "PATH": f"{bindir}:{os.environ['PATH']}",
            "FAKE_DOCKER_LOG": str(self.log),
            "HOME": str(self.tmp),
        }

    def run_script(self, *extra: str, project: str = "mfdr-test", env: dict[str, str] | None = None,
                   api_port: str | None = None) -> subprocess.CompletedProcess[str]:
        args = [
            "bash", str(SCRIPT), "--project", project, "--object", str(self.object),
            "--passphrase-file", str(self.passphrase), "--api-image", "example.invalid/api:test",
            "--web-image", "example.invalid/web:test", "--smoke-credentials", str(self.credentials),
            "--workdir", str(self.workdir), "--api-port", api_port or str(self.free_port()),
            "--web-port", str(self.free_port()), *extra,
        ]
        return subprocess.run(args, capture_output=True, text=True, env={**self.env, **(env or {})}, timeout=60)  # noqa: S603

    @staticmethod
    def free_port() -> int:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    def docker_calls(self) -> list[str]:
        return [line for line in self.log.read_text().splitlines() if line]

    def assert_nothing_created(self) -> None:
        for call in self.docker_calls():
            self.assertNotRegex(call, r"\b(up|down|run|rm|cp|pull|exec)\b", call)

    def test_scripts_parse(self) -> None:
        for script in (SCRIPT, SOURCE_SCRIPT):
            subprocess.run(["bash", "-n", str(script)], check=True)  # noqa: S603, S607

    def test_foreign_or_reserved_project_names_are_refused_before_docker(self) -> None:
        for name in ("minefleet", "gsp-demo", "kora", "mfdr-", "mfdr-UPPER", "mfdr-x;rm"):
            result = self.run_script(project=name)
            self.assertEqual(result.returncode, 2, (name, result.stderr))
        self.assertEqual(self.docker_calls(), [])

    def test_existing_project_is_refused_without_touching_it(self) -> None:
        result = self.run_script(env={"FAKE_COMPOSE_LS": json.dumps([{"Name": "mfdr-test"}])})
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("existe déjà", result.stderr)
        self.assert_nothing_created()
        report = json.loads((self.workdir / "rapport.json").read_text())
        self.assertEqual(report["faits"]["resultat"], "REFUS")

    def test_existing_containers_of_the_project_are_refused(self) -> None:
        result = self.run_script(env={"FAKE_PS": "abc123\n"})
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assert_nothing_created()

    def test_taken_port_is_refused(self) -> None:
        with socket.socket() as busy:
            busy.bind(("127.0.0.1", 0))
            busy.listen()
            port = str(busy.getsockname()[1])
            result = self.run_script(api_port=port)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn(f"127.0.0.1:{port} est déjà pris", result.stderr)
        self.assert_nothing_created()

    def test_altered_checksum_is_refused_before_decryption(self) -> None:
        sidecar = self.vault / f"{OBJECT}.sha256"
        sidecar.write_text(f"{'0' * 64}  {OBJECT}\n")
        result = self.run_script()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("empreinte refusée", result.stderr)
        self.assert_nothing_created()
        self.assertFalse((self.workdir / OBJECT.removesuffix(".gpg")).exists())

    def test_existing_workdir_is_refused(self) -> None:
        self.workdir.mkdir()
        result = self.run_script()
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assert_nothing_created()

    def test_secret_files_must_be_private(self) -> None:
        self.passphrase.chmod(0o644)
        result = self.run_script()
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.docker_calls(), [])

    def test_report_never_contains_secrets(self) -> None:
        self.run_script(env={"FAKE_COMPOSE_LS": json.dumps([{"Name": "mfdr-test"}])})
        report = (self.workdir / "rapport.json").read_text()
        self.assertNotIn("fake-offline-only", report)
        self.assertNotIn("synthetic-passphrase", report)
        self.assertNotIn("dispatcher@", report)

    def test_destroy_refuses_foreign_or_unlabelled_projects(self) -> None:
        self.workdir.mkdir()
        (self.workdir / "compose.env").write_text("MF_DR_PROJECT=mfdr-autre\n")
        result = subprocess.run(  # noqa: S603
            ["bash", str(SCRIPT), "--destroy", "--project", "mfdr-test", "--workdir", str(self.workdir)],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertEqual(result.returncode, 3, result.stderr)
        (self.workdir / "compose.env").write_text("MF_DR_PROJECT=mfdr-test\n")
        result = subprocess.run(  # noqa: S603
            ["bash", str(SCRIPT), "--destroy", "--project", "mfdr-test", "--workdir", str(self.workdir)],
            capture_output=True, text=True, env={**self.env, "FAKE_PS": "abc\n", "FAKE_LABEL": "<no value>"}, timeout=30,
        )
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertFalse(any(" down " in f" {call} " for call in self.docker_calls()))
        result = subprocess.run(  # noqa: S603
            ["bash", str(SCRIPT), "--destroy", "--project", "minefleet", "--workdir", str(self.workdir)],
            capture_output=True, text=True, env=self.env, timeout=30,
        )
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_destroy_targets_only_its_own_labelled_project(self) -> None:
        self.workdir.mkdir()
        (self.workdir / "compose.env").write_text("MF_DR_PROJECT=mfdr-test\n")
        result = subprocess.run(  # noqa: S603
            ["bash", str(SCRIPT), "--destroy", "--project", "mfdr-test", "--workdir", str(self.workdir)],
            capture_output=True, text=True, env={**self.env, "FAKE_PS": "abc\n", "FAKE_LABEL": "mfdr-test"}, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        downs = [call for call in self.docker_calls() if " down " in f" {call} "]
        self.assertEqual(len(downs), 1)
        self.assertTrue(downs[0].startswith("compose -p mfdr-test "), downs[0])


class DrRebuildStaticContract(unittest.TestCase):
    def test_override_publishes_on_loopback_only(self) -> None:
        text = OVERRIDE.read_text()
        ports = re.findall(r'^\s+- "([^"]+)"\s*$', text, re.MULTILINE)
        self.assertEqual(len(ports), 2)
        for mapping in ports:
            self.assertTrue(mapping.startswith("127.0.0.1:"), mapping)

    def test_every_compose_call_is_scoped_to_the_dr_project(self) -> None:
        for script in (SCRIPT, SOURCE_SCRIPT):
            code = [line for line in script.read_text().splitlines() if not line.lstrip().startswith("#")]
            for line in code:
                if "docker compose" in line:
                    self.assertRegex(line, r'docker compose (-p "\$project"|ls -a|version)', line)


class FakeSmoke:
    class SmokeError(RuntimeError):
        pass

    def __init__(self, responses: dict[str, tuple[int, bytes]]) -> None:
        self.responses = responses
        self.calls: list[str] = []

    def load_credentials(self, path: str) -> dict[str, str]:
        return {"MF_SMOKE_WORKSPACE": "fictif-minier", "MF_SMOKE_EMAIL": "x@example.invalid", "MF_SMOKE_PASSWORD": "p"}

    def login(self, base: str, credentials: dict[str, str]) -> str:
        return "token"

    def request(self, base: str, path: str, **kwargs: object) -> tuple[int, bytes, dict[str, str]]:
        self.calls.append(path)
        status, body = self.responses[path.split("?")[0]]
        return status, body, {}


class DrRebuildChecks(unittest.TestCase):
    def test_only_loopback_http_origins(self) -> None:
        self.assertEqual(checks.local_base("http://127.0.0.1:18300"), "http://127.0.0.1:18300")
        for base in ("https://127.0.0.1:18300", "http://0.0.0.0:80", "http://example.com:80", "http://127.0.0.1:0"):
            with self.assertRaises(checks.CheckError):
                checks.local_base(base)

    def test_business_read_requires_visible_rows(self) -> None:
        ok = FakeSmoke({
            "/api/v1/me": (200, b'{"email": "hidden"}'),
            "/api/v1/sites": (200, b'{"items": [{"name": "hidden"}], "total": 1}'),
            "/api/v1/vehicles": (200, b'{"items": [{}, {}], "total": 2}'),
        })
        result = checks.business_read("http://127.0.0.1:1", "/unused", smoke=ok)
        self.assertEqual([r["status"] for r in result["reads"]], [200, 200, 200])
        self.assertEqual(result["reads"][2]["visible"], 2)
        self.assertNotIn("hidden", json.dumps(result))
        empty = FakeSmoke({
            "/api/v1/me": (200, b"{}"),
            "/api/v1/sites": (200, b'{"items": [], "total": 0}'),
            "/api/v1/vehicles": (200, b'{"items": []}'),
        })
        with self.assertRaisesRegex(checks.CheckError, "aucune ligne"):
            checks.business_read("http://127.0.0.1:1", "/unused", smoke=empty)

    def test_api_probe_times_out_with_codes(self) -> None:
        down = FakeSmoke({"/api/v1/health": (200, b'{"status": "ok"}'), "/api/v1/ready": (503, b"{}")})
        with self.assertRaisesRegex(checks.CheckError, "/ready=503"):
            checks.probe_api("http://127.0.0.1:1", 0, smoke=down, sleep=lambda _: None)

    def test_web_probe_requires_root_and_asset(self) -> None:
        page = b'<div id="root"></div><script src="/assets/index-abc.js"></script>'
        web = FakeSmoke({"/": (200, page), "/assets/index-abc.js": (200, b"")})
        self.assertEqual(checks.probe_web("http://127.0.0.1:1", smoke=web), {"web": 200, "web_asset": 200})
        broken = FakeSmoke({"/": (200, page), "/assets/index-abc.js": (404, b"")})
        with self.assertRaises(checks.CheckError):
            checks.probe_web("http://127.0.0.1:1", smoke=broken)

    def test_report_sums_steps(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            steps = Path(directory) / "s.tsv"
            facts = Path(directory) / "f.tsv"
            steps.write_text("a\tOK\t1500\nb\tREFUS\t250\n")
            facts.write_text('resultat\tREFUS\ncontrole_api\t{"health": 200}\n')
            report = checks.build_report(steps, facts)
        self.assertEqual(report["duree_totale_secondes"], 1.75)
        self.assertEqual(report["faits"]["controle_api"], {"health": 200})


if __name__ == "__main__":
    unittest.main()
