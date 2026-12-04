"""Offline contract tests: python3 -m unittest discover -s infra/deploy -p test_business_smoke_contract.py."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("business_smoke", Path(__file__).with_name("business-smoke.py"))
smoke = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(smoke)


class BusinessSmokeContract(unittest.TestCase):
    def test_totp_reference_vector(self):
        # RFC 6238 SHA1 at t=59, reduced to six digits.
        self.assertEqual(smoke.totp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 59), "287082")

    def test_credentials_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "smoke.env"
            p.write_text("MF_SMOKE_WORKSPACE=demo\nMF_SMOKE_EMAIL=test@example.invalid\nMF_SMOKE_PASSWORD=fake-test-only\n")
            os.chmod(p, 0o644)
            with self.assertRaises(smoke.SmokeError):
                smoke.load_credentials(str(p))
            os.chmod(p, 0o600)
            self.assertEqual(smoke.load_credentials(str(p))["MF_SMOKE_WORKSPACE"], "demo")

    def test_totp_preflight_normalizes_and_rejects_invalid_values(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / "smoke.env"
            base = "MF_SMOKE_WORKSPACE=demo\nMF_SMOKE_EMAIL=test@example.invalid\nMF_SMOKE_PASSWORD=fake-test-only\n"
            p.write_text(base + "MF_SMOKE_TOTP_SECRET=gez dgnbvgy3tqojqgezdgnbvgy3tqojq\n")
            os.chmod(p, 0o600)
            self.assertEqual(
                smoke.load_credentials(str(p))["MF_SMOKE_TOTP_SECRET"],
                "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
            )
            p.write_text(base + "MF_SMOKE_TOTP_SECRET=not-a-valid-key!\n")
            with self.assertRaisesRegex(smoke.SmokeError, "invalid Base32"):
                smoke.load_credentials(str(p))

    def test_mfa_required_without_seed_fails_closed(self):
        credentials = {
            "MF_SMOKE_WORKSPACE": "demo",
            "MF_SMOKE_EMAIL": "test@example.invalid",
            "MF_SMOKE_PASSWORD": "fake-test-only",
        }
        with patch.object(smoke, "request", return_value=(200, b'{"mfa_required":true,"mfa_token":"fake"}', {})) as request:
            with self.assertRaisesRegex(smoke.SmokeError, "MF_SMOKE_TOTP_SECRET is absent"):
                smoke.login("https://example.invalid", credentials)
            request.assert_called_once()


if __name__ == "__main__":
    unittest.main()
