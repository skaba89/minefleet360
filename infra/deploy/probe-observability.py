#!/usr/bin/env python3
"""Sondes d'observabilité MineFleet (P9-28), en lecture seule, toutes COUPÉES par défaut.

Activées une à une par MF_OBS_CHECKS (liste séparée par des espaces ou des virgules) :

  disk              taux d'occupation des systèmes de fichiers (MF_DISK_PATHS, seuils en %)
  ai                passerelle IA : URL absente = coupée, état normal, aucune alerte
  gps               âge de la dernière position reçue, par société listée (relevé)
  ingestion         âge de la dernière entrée du journal d'ingestion P9-05, par société listée (relevé)
  normalization     âge et statut du dernier passage de normalisation P9-06 (relevé) ; « non planifiée »
                    tant que MF_OBS_NORMALIZATION_MAX_AGE_HOURS n'est pas renseigné
  audit-partitions  couverture des partitions mensuelles du journal d'audit (relevé, même règle que
                    `minefleet audit check-partitions`)
  database          relevé récent (la base a répondu en lecture) et base primaire (pas en restauration)

Les sondes « relevé » lisent le fichier produit par collect-observability.py (MF_OBS_SNAPSHOT) ; un relevé
absent ou trop ancien est signalé UNKNOWN (collecte arrêtée ou base injoignable).

Tous les seuils par défaut sont des VALEURS DE TRAVAIL, non validées par l'exploitation.
Sortie : une ligne par constat, sans secret ni donnée brute. Codes : 0 OK (avertissements compris),
2 CRITICAL, 3 UNKNOWN (configuration, relevé absent ou illisible). Bibliothèque standard uniquement.
"""

from __future__ import annotations

import ipaddress
import json
import math
import os
import re
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

CHECKS = ("disk", "ai", "gps", "ingestion", "normalization", "audit-partitions", "database")
SNAPSHOT_CHECKS = {"gps", "ingestion", "normalization", "audit-partitions", "database"}
OK, CRITICAL, UNKNOWN = 0, 2, 3
_CODE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


class ConfigError(ValueError):
    """Configuration invalide : la sonde répond UNKNOWN sans rien évaluer."""


class Report:
    def __init__(self) -> None:
        self.code = OK
        self.lines: list[str] = []

    def add(self, level: str, message: str) -> None:
        self.lines.append(f"{level}: {message}")
        if level == "CRITICAL":
            self.code = CRITICAL
        elif level == "UNKNOWN" and self.code != CRITICAL:
            self.code = UNKNOWN


def _int_env(name: str, default: int, low: int, high: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    if not re.fullmatch(r"[0-9]+", raw) or not low <= int(raw) <= high:
        raise ConfigError(f"{name} doit être un entier {low}..{high}")
    return int(raw)


def _list_env(name: str) -> list[str]:
    return [item for item in re.split(r"[\s,]+", os.environ.get(name, "").strip()) if item]


def _targets(name: str, default_minutes: int) -> dict[str, int]:
    """« CODE » ou « CODE:minutes » : seuil propre à la société, sinon le seuil par défaut."""
    targets: dict[str, int] = {}
    for entry in _list_env(name):
        code, _, minutes = entry.partition(":")
        if not _CODE.match(code) or (minutes and not re.fullmatch(r"[1-9][0-9]{0,5}", minutes)):
            raise ConfigError(f"{name} : entrée invalide")
        targets[code] = int(minutes) if minutes else default_minutes
    return targets


def _parse_utc(value: object) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("horodatage mal formé")
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("horodatage sans fuseau")
    return moment


def _age_minutes(moment: datetime, now: datetime) -> float:
    return (now - moment).total_seconds() / 60


# --- Disque -------------------------------------------------------------------------------------------


def check_disk(report: Report) -> None:
    warn = _int_env("MF_DISK_WARN_PERCENT", 75, 1, 99)
    crit = _int_env("MF_DISK_CRIT_PERCENT", 90, 1, 99)
    if warn >= crit:
        raise ConfigError("MF_DISK_WARN_PERCENT doit être inférieur à MF_DISK_CRIT_PERCENT")
    for path in _list_env("MF_DISK_PATHS") or ["/"]:
        try:
            usage = shutil.disk_usage(path)
        except OSError:
            report.add("UNKNOWN", "disque : point de montage illisible")
            continue
        # Même calcul que la colonne Use% de df : utilisé / (utilisé + disponible), arrondi au supérieur.
        percent = math.ceil(100 * usage.used / max(usage.used + usage.free, 1))
        message = f"disque {path} occupé à {percent} % (avertissement {warn} %, critique {crit} %)"
        report.add("CRITICAL" if percent >= crit else "WARNING" if percent >= warn else "OK", message)


# --- Passerelle IA ------------------------------------------------------------------------------------


def _ai_url_allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        return False
    if parts.scheme == "https" and parts.hostname:
        return True
    if parts.scheme != "http" or not parts.hostname:
        return False
    if parts.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parts.hostname).is_private
    except ValueError:
        return False


def check_ai(report: Report) -> None:
    url = os.environ.get("MF_OBS_AI_GATEWAY_URL", "").strip()
    if not url:
        report.add("OK", "passerelle IA coupée (état normal, aucune alerte)")
        return
    if not _ai_url_allowed(url):
        raise ConfigError("MF_OBS_AI_GATEWAY_URL : origine https, ou http privée, sans chemin ni identifiant")
    request = urllib.request.Request(url.rstrip("/") + "/healthz", method="GET")
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        exc.close()
    except (urllib.error.URLError, OSError, ValueError):
        report.add("CRITICAL", "passerelle IA déclarée active mais injoignable")
        return
    if status == 200:
        report.add("OK", "passerelle IA active, /healthz répond 200")
    else:
        report.add("CRITICAL", f"passerelle IA active, /healthz répond HTTP {status}")


# --- Relevé -------------------------------------------------------------------------------------------


def load_snapshot(report: Report, now: datetime) -> dict | None:
    path = Path(os.environ.get("MF_OBS_SNAPSHOT", "/var/lib/minefleet-observability/snapshot.json"))
    max_age = _int_env("MF_OBS_SNAPSHOT_MAX_AGE_MINUTES", 20, 1, 1440)
    if path.is_symlink():
        report.add("UNKNOWN", "relevé : lien symbolique refusé")
        return None
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or snapshot.get("schema") != 1:
            raise ValueError("version")
        generated = _parse_utc(snapshot.get("generated_at"))
        if generated is None or not isinstance(snapshot.get("tenants"), list):
            raise ValueError("forme")
    except FileNotFoundError:
        report.add("UNKNOWN", "relevé d'observabilité absent (collecte non installée ou jamais exécutée)")
        return None
    except (OSError, ValueError):
        report.add("UNKNOWN", "relevé d'observabilité illisible ou mal formé")
        return None
    age = _age_minutes(generated, now)
    if age < -5:
        report.add("UNKNOWN", "relevé daté dans le futur : vérifier la synchronisation des horloges")
        return None
    if age > max_age:
        report.add(
            "UNKNOWN",
            f"relevé vieux de {int(age)} min (> {max_age} min) : collecte arrêtée ou base injoignable",
        )
        return None
    return snapshot


def _tenants(snapshot: dict) -> dict[str, dict]:
    return {
        t["code"]: t for t in snapshot["tenants"] if isinstance(t, dict) and isinstance(t.get("code"), str)
    }


def check_database(report: Report, snapshot: dict) -> None:
    database = snapshot.get("database")
    if not isinstance(database, dict) or not isinstance(database.get("in_recovery"), bool):
        report.add("UNKNOWN", "base : relevé incomplet")
        return
    if database["in_recovery"]:
        # Aucune réplication n'est déployée : une base en restauration n'est pas l'état attendu.
        report.add("CRITICAL", "base en mode restauration (lecture seule) ; aucune réplique n'est prévue")
        return
    report.add("OK", "base primaire lue en transaction READ ONLY lors du dernier relevé")
    report.add("NOTICE", "âge de la dernière sauvegarde : sonde probe-backup-freshness.sh (inchangée)")


def _check_freshness(
    report: Report,
    snapshot: dict,
    now: datetime,
    *,
    label: str,
    field: str,
    variable: str,
    default_minutes: int,
) -> None:
    targets = _targets(variable, default_minutes)
    if not targets:
        report.add("NOT_CONFIGURED", f"{label} : aucune société surveillée ({variable} vide, aucune alerte)")
        return
    tenants = _tenants(snapshot)
    for code, limit in sorted(targets.items()):
        tenant = tenants.get(code)
        if tenant is None:
            report.add("UNKNOWN", f"{label} : société {code} absente du relevé")
            continue
        try:
            last = _parse_utc(tenant.get(field))
        except ValueError:
            report.add("UNKNOWN", f"{label} : horodatage illisible pour {code}")
            continue
        if last is None:
            report.add("CRITICAL", f"{label} : aucune donnée reçue pour {code}")
            continue
        age = _age_minutes(last, now)
        if age > limit:
            report.add("CRITICAL", f"{label} : {code} sans donnée depuis {int(age)} min (seuil {limit} min)")
        else:
            report.add(
                "OK", f"{label} : {code} dernière donnée il y a {max(int(age), 0)} min (seuil {limit} min)"
            )


def check_gps(report: Report, snapshot: dict, now: datetime) -> None:
    default = _int_env("MF_OBS_GPS_MAX_AGE_MINUTES", 60, 1, 10080)
    _check_freshness(
        report,
        snapshot,
        now,
        label="GPS",
        field="gps_last_received_at",
        variable="MF_OBS_GPS_TENANTS",
        default_minutes=default,
    )


def check_ingestion(report: Report, snapshot: dict, now: datetime) -> None:
    if not snapshot.get("features", {}).get("ingestion_journal"):
        report.add("UNKNOWN", "journal d'ingestion absent de la base (migration 0113 non appliquée)")
        return
    default = _int_env("MF_OBS_INGESTION_MAX_AGE_MINUTES", 60, 1, 10080)
    _check_freshness(
        report,
        snapshot,
        now,
        label="journal d'ingestion",
        field="journal_last_received_at",
        variable="MF_OBS_INGESTION_TENANTS",
        default_minutes=default,
    )


def check_normalization(report: Report, snapshot: dict, now: datetime) -> None:
    if not os.environ.get("MF_OBS_NORMALIZATION_MAX_AGE_HOURS", "").strip():
        report.add(
            "NOT_SCHEDULED",
            "normalisation P9-06 non planifiée (aucune alerte tant qu'elle n'est pas décidée)",
        )
        return
    max_hours = _int_env("MF_OBS_NORMALIZATION_MAX_AGE_HOURS", 26, 1, 720)
    if not snapshot.get("features", {}).get("normalization_watermark"):
        report.add("UNKNOWN", "normalisation : curseurs absents de la base (migration 0115 non appliquée)")
        return
    runs = problems = 0
    for code, tenant in sorted(_tenants(snapshot).items()):
        for row in tenant.get("normalization") or []:
            if not isinstance(row, dict):
                continue
            runs += 1
            flow = str(row.get("flow", "?"))
            try:
                finished = _parse_utc(row.get("finished_at"))
            except ValueError:
                report.add("UNKNOWN", f"normalisation : horodatage illisible ({code}, {flow})")
                problems += 1
                continue
            before = len(report.lines)
            if row.get("status") == "FAILED":
                report.add("CRITICAL", f"normalisation : dernier passage en échec ({code}, {flow})")
            elif finished is None:
                report.add("UNKNOWN", f"normalisation : passage jamais terminé ({code}, {flow})")
            elif _age_minutes(finished, now) > max_hours * 60:
                report.add(
                    "CRITICAL", f"normalisation : aucun passage depuis plus de {max_hours} h ({code}, {flow})"
                )
            problems += len(report.lines) - before
    if runs == 0:
        report.add("UNKNOWN", "normalisation déclarée planifiée mais jamais exécutée (aucun curseur)")
    elif problems == 0:
        report.add("OK", f"normalisation : {runs} curseur(s) à jour (seuil {max_hours} h)")


def check_audit_partitions(report: Report, snapshot: dict) -> None:
    min_months = _int_env("MF_OBS_AUDIT_MIN_MONTHS", 3, 1, 36)
    audit = snapshot.get("audit_partitions")
    if not snapshot.get("features", {}).get("audit_partitioned") or not isinstance(audit, dict):
        report.add("UNKNOWN", "journal d'audit non partitionné dans la base relevée")
        return
    covered, default_bytes = audit.get("covered_months"), audit.get("default_bytes")
    if not isinstance(covered, int):
        report.add("UNKNOWN", "partitions d'audit : relevé incomplet")
        return
    if default_bytes is None:
        report.add("CRITICAL", "partition par défaut audit_event_default introuvable")
    elif default_bytes != 0:
        report.add(
            "CRITICAL", "partition par défaut audit_event_default non vide : appliquer le runbook (§8)"
        )
    if covered < min_months:
        report.add(
            "CRITICAL",
            f"partitions d'audit : {max(covered, 0)} mois couverts, minimum {min_months}"
            " (commande : minefleet audit ensure-partitions --months-ahead 12)",
        )
    else:
        report.add("OK", f"partitions d'audit : {covered} mois couverts (minimum {min_months})")


# --- Orchestration ------------------------------------------------------------------------------------


def run(now: datetime | None = None) -> Report:
    report = Report()
    now = now or datetime.now(UTC)
    try:
        enabled = _list_env("MF_OBS_CHECKS")
        unknown = [name for name in enabled if name not in CHECKS]
        if unknown:
            raise ConfigError("MF_OBS_CHECKS : sonde inconnue")
        if not enabled:
            report.add("DISABLED", "aucune sonde d'observabilité activée (MF_OBS_CHECKS vide)")
            return report
        if "disk" in enabled:
            check_disk(report)
        if "ai" in enabled:
            check_ai(report)
        if SNAPSHOT_CHECKS.intersection(enabled):
            snapshot = load_snapshot(report, now)
            if snapshot is not None:
                if "database" in enabled:
                    check_database(report, snapshot)
                if "gps" in enabled:
                    check_gps(report, snapshot, now)
                if "ingestion" in enabled:
                    check_ingestion(report, snapshot, now)
                if "normalization" in enabled:
                    check_normalization(report, snapshot, now)
                if "audit-partitions" in enabled:
                    check_audit_partitions(report, snapshot)
    except ConfigError as exc:
        report.add("UNKNOWN", f"configuration : {exc}")
    return report


def main() -> int:
    report = run()
    for line in report.lines:
        print(line)
    return report.code


if __name__ == "__main__":
    sys.exit(main())
