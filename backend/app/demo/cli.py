"""Sous-commandes `minefleet demo …` (voir docs/DEMO_DATA_ARCHITECTURE.md)."""

import argparse
import sys
from datetime import date

from app.demo.catalog import PROFILES, TENANTS
from app.demo.guards import DemoRefused


def register(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    demo = sub.add_parser("demo", help="environnement de démonstration (base dédiée uniquement)")
    actions = demo.add_subparsers(dest="demo_command", required=True)
    seed = actions.add_parser("seed")
    seed.add_argument("--profile", choices=sorted(PROFILES), default="small")
    seed.add_argument("--seed", type=int, default=42)
    seed.add_argument("--anchor", type=date.fromisoformat, default=None, help="date de fin AAAA-MM-JJ")
    seed.add_argument("--credentials-out", required=True, help="nouveau fichier (créé en 600)")
    seed.add_argument(
        "--parallel", action="store_true", help="une société par processus (profils volumineux)"
    )
    verify = actions.add_parser("verify")
    verify.add_argument("--anchor", type=date.fromisoformat, default=None)
    live = actions.add_parser("live-feed", help="émetteur GPS de démonstration (API locale)")
    live.add_argument("--api-url", default="http://127.0.0.1:8000")
    live.add_argument("--interval", type=float, default=15.0, help="secondes entre deux positions (≥ 5)")
    live.add_argument("--duration", type=float, default=60.0, help="minutes d'émission (≤ 480)")
    reset = actions.add_parser("reset-credentials")
    reset.add_argument("--tenant", required=True, choices=[t.code for t in TENANTS])
    reset.add_argument("--credentials-out", required=True)
    plan = actions.add_parser("recovery-plan", help="contrôle DEMO en lecture seule, sans mot de passe")
    plan.add_argument(
        "--tenant", required=True, choices=["fictif-minier", "fictif-transport", *[t.code for t in TENANTS]]
    )
    plan.add_argument("--email", required=True)


def run(args: argparse.Namespace) -> int:
    from app.seed import SeedRefused

    try:
        if args.demo_command == "seed":
            return _seed(args)
        if args.demo_command == "verify":
            return _verify(args)
        if args.demo_command == "live-feed":
            return _live(args)
        if args.demo_command == "recovery-plan":
            return _recovery_plan(args)
        if args.demo_command == "reset-credentials":
            return _reset(args)
    except (DemoRefused, SeedRefused) as exc:  # refus attendus : message clair, sans trace d'exécution
        print(f"Refusé : {exc}", file=sys.stderr)
        return 3
    return 1


def _seed(args: argparse.Namespace) -> int:
    from app.demo.credentials import ensure_new_file, write_credentials
    from app.demo.generator import seed_demo

    ensure_new_file(args.credentials_out)
    report = seed_demo(profile=args.profile, seed=args.seed, anchor=args.anchor, parallel=args.parallel)
    if report.skipped:
        print("Déjà présentes (inchangées) :", ", ".join(report.skipped))
    print(f"Profil {report.profile}, graine {report.seed}, ancrage {report.anchor}")
    print("Objets créés :", ", ".join(f"{k}={v}" for k, v in sorted(report.counts.items())) or "aucun")
    if report.credentials:
        n = write_credentials(args.credentials_out, report.credentials)
        print(f"{n} identifiants écrits dans {args.credentials_out} (600) — non affichés ici.")
    return 0


def _verify(args: argparse.Namespace) -> int:
    from app.demo.verify import verify_demo

    checks = verify_demo(args.anchor)
    for c in checks:
        print(f"[{'OK' if c.ok else 'ÉCHEC'}] {c.tenant:14} {c.name} — {c.detail}")
    failed = sum(not c.ok for c in checks)
    print(f"{len(checks) - failed}/{len(checks)} contrôles réussis")
    return 1 if failed else 0


def _reset(args: argparse.Namespace) -> int:
    from app.demo.credentials import ensure_new_file, reset_credentials, write_credentials

    ensure_new_file(args.credentials_out)
    creds = reset_credentials(args.tenant)
    n = write_credentials(args.credentials_out, creds)
    print(f"{n} mots de passe régénérés pour {args.tenant} ; écrits dans {args.credentials_out} (600).")
    return 0


def _recovery_plan(args: argparse.Namespace) -> int:
    from sqlalchemy import select

    from app.core.config import get_settings
    from app.core.db import new_session
    from app.core.tenancy import set_login_tenant_code, set_tenant_context
    from app.demo.guards import ensure_demo_database
    from app.identity.models import UserAccount
    from app.organization.models import Tenant

    ensure_demo_database(get_settings())
    db = new_session()
    try:
        set_login_tenant_code(db, args.tenant)
        tenant = db.scalar(select(Tenant).where(Tenant.code == args.tenant))
        if tenant is None or not tenant.is_demo or tenant.kind != "CUSTOMER" or tenant.status != "ACTIVE":
            raise DemoRefused("société absente, inactive ou non DEMO")
        tenant_id = tenant.tenant_id
        db.rollback()
        set_tenant_context(db, tenant_id)
        user = db.scalar(
            select(UserAccount).where(
                UserAccount.tenant_id == tenant_id,
                UserAccount.email == args.email.strip().lower(),
                UserAccount.status == "ACTIVE",
            )
        )
        if user is None:
            raise DemoRefused("compte actif introuvable dans cette société DEMO")
        print("PLAN OK : un compte DEMO actif identifié ; aucune modification effectuée.")
        return 0
    finally:
        db.rollback()
        db.close()


def _live(args: argparse.Namespace) -> int:
    from app.demo.live import http_sender, live_feed

    if not 5 <= args.interval <= 600 or not 0 < args.duration <= 480:
        print("Refusé : --interval entre 5 et 600 s, --duration entre 0 et 480 min.", file=sys.stderr)
        return 2
    send = http_sender(args.api_url)
    print(
        f"Émission GPS DEMO toutes les {args.interval:g} s pendant {args.duration:g} min "
        "(Ctrl+C pour arrêter)."
    )
    try:
        report = live_feed(send=send, interval_s=args.interval, duration_min=args.duration)
    except KeyboardInterrupt:
        print("Arrêt demandé.")
        return 0
    print(
        f"Traceurs renouvelés : {report.trackers} ; positions envoyées : {report.sent}, acceptées : "
        f"{report.accepted}, refusées : {report.refused or 0}"
    )
    return 0 if report.sent == report.accepted else 1
