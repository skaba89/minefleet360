"""Offline tests for the bounded health probe."""
import importlib.util
import io
import json
import unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("health_probe", Path(__file__).with_name("health-load-probe.py"))
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class HealthLoadProbeTests(unittest.TestCase):
    def test_redirect_handler_refuses_followup(self):
        handler = probe.NoRedirect()
        for code in (301, 302, 303, 307, 308):
            with self.subTest(code=code):
                self.assertIsNone(handler.redirect_request(None, None, code, "", {}, "https://example.invalid/"))

    def test_opener_has_no_environment_proxy_handler(self):
        self.assertFalse(any(isinstance(handler, probe.urllib.request.ProxyHandler)
                             for handler in probe._OPENER.handlers))

    def test_unsafe_origins_refused_before_network(self):
        for origin in ("http://example.invalid", "https://user@example.invalid",
                       "https://example.invalid/path", "https://example.invalid?x=1",
                       "https://example.invalid#fragment", "ftp://example.invalid"):
            with self.subTest(origin=origin):
                argv = ["probe", "--origin", origin, "--approve", "staging-health-only"]
                with patch("sys.argv", argv), patch.object(probe, "probe") as request:
                    with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                        probe.main()
                    request.assert_not_called()

    def test_invalid_health_payloads_fail(self):
        for payload in (b"[]", b"null", b"{}", b'{"status":"error"}', b"invalid"):
            with self.subTest(payload=payload):
                response = unittest.mock.MagicMock()
                response.__enter__.return_value = response
                response.status = 200
                response.read.return_value = payload
                with patch.object(probe._OPENER, "open", return_value=response):
                    ok, _ = probe.probe("https://example.invalid/api/v1/health")
                self.assertFalse(ok)

    def test_health_requires_http_200_and_ok_status(self):
        for status, expected in ((200, True), (201, False), (503, False)):
            with self.subTest(status=status):
                response = unittest.mock.MagicMock()
                response.__enter__.return_value = response
                response.status = status
                response.read.return_value = b'{"status":"ok"}'
                with patch.object(probe._OPENER, "open", return_value=response):
                    ok, _ = probe.probe("https://example.invalid/api/v1/health")
                self.assertEqual(ok, expected)

    def test_bounds_refused_before_network(self):
        for option, value in (("--requests", "1001"), ("--workers", "11")):
            with self.subTest(option=option):
                with patch("sys.argv", ["probe", "--origin", "http://127.0.0.1", "--approve",
                                        "staging-health-only", option, value]):
                    with patch.object(probe, "probe") as request, redirect_stderr(io.StringIO()):
                        with self.assertRaises(SystemExit):
                            probe.main()
                        request.assert_not_called()

    def test_reports_failed_requests_and_nonzero_status(self):
        argv = ["probe", "--origin", "http://127.0.0.1", "--approve",
                "staging-health-only", "--requests", "2", "--workers", "1"]
        output = io.StringIO()
        with patch("sys.argv", argv), patch.object(probe, "probe", side_effect=[(True, 5), (False, 20)]):
            with redirect_stdout(output):
                self.assertEqual(probe.main(), 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["failures"], 1)
        self.assertEqual(result["p95_ms"], 20)


if __name__ == "__main__":
    unittest.main()
