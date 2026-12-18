#!/usr/bin/env python3
"""Contrôles de remise en service d'un hôte neuf (dr-rebuild-host.sh), sans secret affiché.

Sous-commandes :
  probe-api BASE --timeout S       attend /api/v1/health et /api/v1/ready (200, {"status": "ok"})
  probe-web BASE                   page web servie (racine SPA) et script versionné servi
  business-read BASE               connexion d'un compte FICTIF (MF_SMOKE_CREDENTIALS_FILE, format de
                                   business-smoke.py) puis lectures métier : /me, /sites, /vehicles ;
                                   au moins un site et un engin visibles sous RLS (rôle mf_app de l'API)
  report --steps F --facts F --out F   rapport JSON (durées, empreintes, tête Alembic, codes)

BASE est toujours une origine locale http://127.0.0.1:<port> : l'instance reconstruite n'a ni
DNS, ni TLS, ni proxy. Chaque sous-commande écrit une ligne JSON (codes HTTP et nombres seulement :
aucun mot de passe, jeton ni donnée métier).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

LOCAL_BASE = re.compile(r"http://127\.0\.0\.1:([0-9]{2,5})")
BUSINESS_READS = (
    ("/api/v1/me", None),
    ("/api/v1/sites?page_size=5", "items"),
    ("/api/v1/vehicles?page_size=5", "items"),
)


class CheckError(RuntimeError):
    pass


def _smoke() -> Any:  # noqa: ANN401
    """Réutilise login/request/load_credentials de business-smoke.py (même contrat de comptes)."""
    path = Path(__file__).with_name("business-smoke.py")
    spec = importlib.util.spec_from_file_location("business_smoke", path)
    if spec is None or spec.loader is None:
        raise CheckError("business-smoke.py introuvable")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def local_base(value: str) -> str:
    match = LOCAL_BASE.fullmatch(value)
    if not match or not 1 <= int(match.group(1)) <= 65535:
        raise CheckError("BASE doit être http://127.0.0.1:<port> (aucune exposition publique)")
    return value


def probe_api(base: str, timeout: float, smoke: Any = None, sleep: Any = time.sleep) -> dict[str, Any]:  # noqa: ANN401
    smoke = smoke or _smoke()
    deadline = time.monotonic() + timeout
    codes: dict[str, int] = {}
    while True:
        codes = {}
        ok = True
        for route in ("/api/v1/health", "/api/v1/ready"):
            try:
                status, body, _ = smoke.request(base, route)
            except smoke.SmokeError:
                status, body = 0, b""
            codes[route] = status
            try:
                payload = json.loads(body) if status == 200 else None
            except ValueError:
                payload = None
            ok = ok and status == 200 and payload == {"status": "ok"}
        if ok:
            return {"health": codes["/api/v1/health"], "ready": codes["/api/v1/ready"]}
        if time.monotonic() >= deadline:
            raise CheckError(
                f"API non prête : /health={codes['/api/v1/health']} /ready={codes['/api/v1/ready']}"
            )
        sleep(2)


def probe_web(base: str, smoke: Any = None) -> dict[str, Any]:  # noqa: ANN401
    smoke = smoke or _smoke()
    status, body, _ = smoke.request(base, "/")
    if status != 200 or b'<div id="root"' not in body:
        raise CheckError(f"page web : HTTP {status} ou racine de l'application absente")
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', body)
    if not asset:
        raise CheckError("page web : aucun script versionné référencé")
    asset_status, _, _ = smoke.request(base, asset.group(1).decode())
    if asset_status != 200:
        raise CheckError(f"script versionné : HTTP {asset_status}")
    return {"web": status, "web_asset": asset_status}


def business_read(base: str, credentials_file: str, smoke: Any = None) -> dict[str, Any]:  # noqa: ANN401
    smoke = smoke or _smoke()
    credentials = smoke.load_credentials(credentials_file)
    token = smoke.login(base, credentials)
    reads: list[dict[str, Any]] = []
    for path, collection in BUSINESS_READS:
        status, body, _ = smoke.request(base, path, token=token)
        route = path.split("?")[0]
        if status != 200:
            raise CheckError(f"GET {route} : HTTP {status}")
        payload = json.loads(body)
        entry: dict[str, Any] = {"route": route, "status": status}
        if collection:
            items = payload.get(collection) if isinstance(payload, dict) else None
            if not isinstance(items, list) or not items:
                raise CheckError(f"GET {route} : aucune ligne visible pour la société du dump")
            entry["visible"] = len(items)
        reads.append(entry)
    # Seul le code de la société (identifiant fictif de connexion) est consigné ; jamais e-mail ni mot de passe.
    return {"login": 200, "workspace": credentials["MF_SMOKE_WORKSPACE"], "reads": reads}


def build_report(steps_file: Path, facts_file: Path) -> dict[str, Any]:
    steps = []
    if steps_file.is_file():
        for line in steps_file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                name, status, millis = line.split("\t")
                steps.append({"etape": name, "statut": status, "secondes": round(int(millis) / 1000, 3)})
    facts: dict[str, Any] = {}
    if facts_file.is_file():
        for line in facts_file.read_text(encoding="utf-8").splitlines():
            if "\t" in line:
                key, value = line.split("\t", 1)
                try:
                    facts[key] = json.loads(value) if value[:1] in "{[" else value
                except ValueError:
                    facts[key] = value
    total = round(sum(step["secondes"] for step in steps), 3)
    return {"schema": 1, "faits": facts, "etapes": steps, "duree_totale_secondes": total}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    api = sub.add_parser("probe-api")
    api.add_argument("base")
    api.add_argument("--timeout", type=float, default=120)
    web = sub.add_parser("probe-web")
    web.add_argument("base")
    business = sub.add_parser("business-read")
    business.add_argument("base")
    business.add_argument("--credentials", required=True)
    report = sub.add_parser("report")
    report.add_argument("--steps", required=True, type=Path)
    report.add_argument("--facts", required=True, type=Path)
    report.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "report":
            content = build_report(args.steps, args.facts)
            args.out.write_text(json.dumps(content, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return 0
        base = local_base(args.base)
        if args.command == "probe-api":
            result = probe_api(base, args.timeout)
        elif args.command == "probe-web":
            result = probe_web(base)
        else:
            result = business_read(base, args.credentials)
    except (CheckError, ValueError, OSError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    except Exception as error:  # SmokeError de business-smoke.py (module chargé dynamiquement)
        if type(error).__name__ != "SmokeError":
            raise
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
