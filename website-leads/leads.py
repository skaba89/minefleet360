"""Service de prospects du site vitrine : isolé de l'application, base SQLite dédiée.

Aucune route de lecture publique : le suivi commercial passe par la ligne de commande (cli.py).
"""

import hashlib
import hmac
import logging
import os
import re
import secrets
import smtplib
import sqlite3
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from urllib.parse import parse_qs

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import PlainTextResponse, RedirectResponse, Response

log = logging.getLogger("leads")

KINDS = ("demo", "quote", "callback", "partnership", "contact")
STATUSES = ("new", "contacted", "qualified", "proposal", "won", "lost")
SECTORS = ("bauxite", "fer", "or", "sous-traitance", "route", "minerai", "logistique", "btp", "carrieres",
           "entreprises", "institutions")
MODULES = ("fleet", "gps", "maintenance", "fuel", "tyres", "mining", "dispatch", "hse", "weighing", "tower", "iot",
           "wheel", "smartfuel", "predictive", "vision", "data")
MAX_BODY = 32 * 1024
EMAIL = re.compile(r"[^@\s,;<>\"]{1,64}@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")
PHONE = re.compile(r"\+?[0-9 ().-]{6,31}")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

SCHEMA = """
CREATE TABLE IF NOT EXISTS lead (
  id TEXT PRIMARY KEY, created_at TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'new',
  kind TEXT NOT NULL, lang TEXT NOT NULL, name TEXT NOT NULL, company TEXT NOT NULL, email TEXT NOT NULL,
  phone TEXT NOT NULL, country TEXT NOT NULL, sector TEXT NOT NULL, vehicles INTEGER, modules TEXT NOT NULL,
  hardware TEXT NOT NULL, message TEXT NOT NULL, consent_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lead_event (
  id INTEGER PRIMARY KEY, lead_id TEXT NOT NULL REFERENCES lead(id) ON DELETE CASCADE,
  at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, note TEXT NOT NULL
);
"""


def now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Settings:
    database: str
    origin: str
    retention_days: int
    per_ip_hour: int = 5
    total_hour: int = 100
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = field(default="", repr=False)
    mail_from: str = ""
    mail_to: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        env = os.environ
        missing = [k for k in ("LEADS_DATABASE", "LEADS_ORIGIN", "LEADS_RETENTION_DAYS") if not env.get(k)]
        if missing:
            # Sans durée de conservation décidée, le service ne collecte rien.
            raise RuntimeError(f"Configuration requise : {', '.join(missing)}")
        retention = int(env["LEADS_RETENTION_DAYS"])
        if retention < 1:
            raise RuntimeError("LEADS_RETENTION_DAYS doit être positif")
        return cls(
            database=env["LEADS_DATABASE"], origin=env["LEADS_ORIGIN"].rstrip("/"), retention_days=retention,
            smtp_host=env.get("LEADS_SMTP_HOST", ""), smtp_port=int(env.get("LEADS_SMTP_PORT", "587")),
            smtp_user=env.get("LEADS_SMTP_USER", ""), smtp_password=env.get("LEADS_SMTP_PASSWORD", ""),
            mail_from=env.get("LEADS_MAIL_FROM", ""), mail_to=env.get("LEADS_MAIL_TO", ""),
        )


@contextmanager
def connect(path: str) -> Iterator[sqlite3.Connection]:
    """Transaction courte : validée à la sortie, annulée sur exception, connexion toujours fermée."""
    db = sqlite3.connect(path, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA secure_delete = ON")
        with db:
            yield db
    finally:
        db.close()


def init(path: str) -> None:
    with connect(path) as db:
        db.executescript(SCHEMA)


def add_event(db: sqlite3.Connection, lead_id: str, actor: str, action: str, note: str = "") -> None:
    db.execute("INSERT INTO lead_event (lead_id, at, actor, action, note) VALUES (?, ?, ?, ?, ?)",
               (lead_id, now().isoformat(), actor, action, note))


def set_status(db: sqlite3.Connection, lead_id: str, status: str, actor: str, note: str = "") -> bool:
    if status not in STATUSES:
        raise ValueError(f"Statut inconnu : {status}")
    if db.execute("UPDATE lead SET status = ? WHERE id = ?", (status, lead_id)).rowcount != 1:
        return False
    add_event(db, lead_id, actor, f"status:{status}", note)
    return True


def purge(db: sqlite3.Connection, retention_days: int) -> int:
    limit = (now() - timedelta(days=retention_days)).isoformat()
    return db.execute("DELETE FROM lead WHERE created_at < ?", (limit,)).rowcount


class Limiter:
    """Fenêtre glissante d'une heure, en mémoire (un seul processus). L'adresse IP n'est jamais conservée en clair."""

    def __init__(self, per_key: int, total: int) -> None:
        self.per_key, self.total = per_key, total
        self.salt = secrets.token_bytes(32)
        self.hits: deque[tuple[float, bytes]] = deque()
        self.lock = threading.Lock()

    def allow(self, ip: str) -> bool:
        key = hmac.new(self.salt, ip.encode(), hashlib.sha256).digest()
        moment = time.monotonic()
        with self.lock:
            while self.hits and self.hits[0][0] < moment - 3600:
                self.hits.popleft()
            if len(self.hits) >= self.total or sum(k == key for _, k in self.hits) >= self.per_key:
                return False
            self.hits.append((moment, key))
            return True


class Invalid(ValueError):
    pass


def validate(form: dict[str, list[str]]) -> dict[str, object]:
    def one(name: str, limit: int, required: bool = False, multiline: bool = False) -> str:
        values = form.get(name, [""])
        if len(values) != 1:
            raise Invalid(name)
        value = values[0].strip()
        checked = re.sub(r"[\r\n\t]", "", value) if multiline else value
        if len(value) > limit or (required and not value) or CONTROL.search(checked):
            raise Invalid(name)
        return value

    def choice(name: str, allowed: tuple[str, ...], optional: bool = False) -> str:
        value = one(name, 40)
        if value not in allowed and not (optional and value == ""):
            raise Invalid(name)
        return value

    if one("consent", 3) != "yes":
        raise Invalid("consent")
    email = one("email", 254, required=True)
    if not EMAIL.fullmatch(email):
        raise Invalid("email")
    phone = one("phone", 32)
    if phone and not PHONE.fullmatch(phone):
        raise Invalid("phone")
    raw_vehicles = one("vehicles", 6)
    if raw_vehicles and not re.fullmatch(r"[0-9]{1,6}", raw_vehicles):
        raise Invalid("vehicles")
    vehicles = int(raw_vehicles) if raw_vehicles else None
    if vehicles is not None and vehicles > 100_000:
        raise Invalid("vehicles")
    modules = form.get("modules", [])
    if len(modules) != len(set(modules)) or any(m not in MODULES for m in modules):
        raise Invalid("modules")
    return {
        "kind": choice("kind", KINDS), "lang": choice("lang", ("fr", "en")),
        "name": one("name", 120, required=True), "company": one("company", 160, required=True),
        "email": email, "phone": phone, "country": one("country", 80, required=True),
        "sector": choice("sector", SECTORS, optional=True), "vehicles": vehicles, "modules": ",".join(modules),
        "hardware": one("hardware", 300), "message": one("message", 4000, multiline=True),
    }


def notify(settings: Settings, lead_id: str) -> None:
    """Avertit l'équipe, sans donnée personnelle dans le courriel ni dans les journaux."""
    if not (settings.smtp_host and settings.mail_from and settings.mail_to):
        action = "notification:disabled"
    else:
        message = EmailMessage()
        message["From"], message["To"] = settings.mail_from, settings.mail_to
        message["Subject"] = f"MineFleet360 : nouvelle demande {lead_id}"
        message.set_content(f"Une demande est enregistrée sous la référence {lead_id}. Consultez-la avec cli.py show.")
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                smtp.starttls()
                if settings.smtp_user:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(message)
            action = "notification:sent"
        except (OSError, smtplib.SMTPException) as error:
            log.error("notification impossible lead=%s cause=%s", lead_id, type(error).__name__)
            action = "notification:failed"
    with connect(settings.database) as db:
        add_event(db, lead_id, "system", action)


def create_app(settings: Settings) -> FastAPI:
    init(settings.database)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    limiter = Limiter(settings.per_ip_hour, settings.total_hour)

    def refuse(status: int, text: str) -> Response:
        return PlainTextResponse(text, status_code=status, headers={"Cache-Control": "no-store"})

    @app.get("/healthz")
    def health() -> PlainTextResponse:
        with connect(settings.database) as db:
            db.execute("SELECT 1 FROM lead LIMIT 1")
        return PlainTextResponse("ok")

    @app.post("/api/leads")
    async def submit(request: Request, tasks: BackgroundTasks) -> Response:
        if request.headers.get("origin") != settings.origin:
            return refuse(403, "Origine refusée. / Origin refused.")
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/x-www-form-urlencoded":
            return refuse(415, "Format non pris en charge. / Unsupported format.")
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY:
                return refuse(413, "Demande trop longue. / Request too long.")
        try:
            form = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=60, errors="strict")
        except ValueError:
            return refuse(422, "Demande illisible. / Unreadable request.")
        # X-Real-IP est posé par le Caddy du site, seul à pouvoir joindre ce service.
        client = request.headers.get("x-real-ip") or (request.client.host if request.client else "")
        if not limiter.allow(client):
            return refuse(429, "Trop de demandes. Réessayez dans une heure. / Too many requests. Try again in an hour.")
        target = "/en/thank-you/" if form.get("lang") == ["en"] else "/merci/"
        done = RedirectResponse(target, status_code=303, headers={"Cache-Control": "no-store"})
        if any(form.get("website", [])):  # pot de miel : réponse identique, rien d'enregistré
            return done
        try:
            data = validate(form)
        except Invalid as error:
            return refuse(422, f"Champ à corriger : {error}. Revenez en arrière. / Field to fix: {error}. Go back.")
        lead_id, moment = secrets.token_hex(8), now().isoformat()
        record = {"id": lead_id, "created_at": moment, "consent_at": moment, **data}
        columns = ", ".join(record)  # clés fixes, définies dans ce module
        marks = ", ".join(f":{name}" for name in record)
        with connect(settings.database) as db:
            db.execute(f"INSERT INTO lead ({columns}) VALUES ({marks})", record)
            add_event(db, lead_id, "system", "received")
        tasks.add_task(notify, settings, lead_id)
        done.background = tasks
        return done

    return app


def app() -> FastAPI:
    return create_app(Settings.from_env())
