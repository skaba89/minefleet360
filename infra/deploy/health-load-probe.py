#!/usr/bin/env python3
"""Bounded read-only health load probe for an explicitly approved local/staging origin."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import math
import time
import urllib.request
from urllib.parse import urlsplit


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def probe(url: str) -> tuple[bool, float]:
    start = time.monotonic()
    try:
        with _OPENER.open(url, timeout=5) as response:
            payload = json.loads(response.read(4096))
            ok = response.status == 200 and isinstance(payload, dict) and payload.get("status") == "ok"
    except (OSError, ValueError, AttributeError):
        ok = False
    return ok, (time.monotonic() - start) * 1000


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--approve", required=True, choices=["staging-health-only"])
    args = parser.parse_args()
    origin = urlsplit(args.origin)
    if (
        origin.scheme not in {"http", "https"}
        or not origin.hostname
        or origin.username is not None
        or origin.password is not None
        or origin.path not in {"", "/"}
        or origin.query
        or origin.fragment
        or (origin.scheme == "http" and origin.hostname not in {"localhost", "127.0.0.1", "::1"})
    ):
        parser.error("credential-free HTTPS origin or loopback HTTP required")
    if not 1 <= args.requests <= 1000 or not 1 <= args.workers <= 10:
        parser.error("requests must be 1..1000; workers must be 1..10")
    url = args.origin.rstrip("/") + "/api/v1/health"
    start = time.monotonic()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(probe, [url] * args.requests))
    elapsed = time.monotonic() - start
    latencies = sorted(ms for _, ms in results)
    failures = sum(not ok for ok, _ in results)
    print(json.dumps({
        "requests": args.requests,
        "workers": args.workers,
        "failures": failures,
        "p95_ms": round(latencies[math.ceil(0.95 * len(latencies)) - 1], 2),
        "requests_per_second": round(args.requests / max(elapsed, 0.001), 2),
    }))
    return int(failures > 0)


if __name__ == "__main__":
    raise SystemExit(main())
