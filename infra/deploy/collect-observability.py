#!/usr/bin/env python3
"""Collecte le relevé d'observabilité MineFleet (P9-28) en LECTURE SEULE et l'écrit de façon atomique.

NON activé par défaut : l'unité minefleet-observability-collect.timer n'est installée qu'avec l'accord du
propriétaire (docs/ops/OBSERVABILITE_SONDES.md). Exécuté par root (accès Docker), jamais par l'identité de
surveillance, qui ne lit que le fichier produit.

Lecture : `docker exec -i <conteneur db> psql -U postgres` (super-utilisateur local du conteneur, comme
database-fingerprint.sql et audit-staging-readonly.sh), dans une transaction READ ONLY annulée, avec
statement_timeout 20 s. Aucune écriture en base, aucun secret lu (ni .env.prod ni /etc/minefleet).
Sortie : un objet JSON d'agrégats (observability_sql.py), fichier 0640, remplacé atomiquement.

Codes : 0 relevé écrit · 2 configuration · 3 lecture ou validation en échec (relevé précédent conservé :
la sonde le verra vieillir et signalera la collecte arrêtée).
"""

from __future__ import annotations

import argparse
import grp
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from observability_sql import (
    FEATURES_QUERY,
    SCHEMA_VERSION,
    parse_features,
    read_only_script,
    snapshot_query,
)

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


def _psql(container: str, database: str, query: str) -> object:
    command = ["docker", "exec", "-i", container, "psql", "-U", "postgres", "-d", database, "-XqAt"]
    run = subprocess.run(
        command, input=read_only_script(query), capture_output=True, text=True, timeout=60, check=False
    )
    if run.returncode != 0:
        raise RuntimeError("lecture refusée ou base injoignable")
    lines = [line for line in run.stdout.splitlines() if line.strip()]
    if len(lines) != 1:
        raise RuntimeError("réponse inattendue")
    return json.loads(lines[0])


def validate_snapshot(value: object) -> dict:
    """Contrôle de forme minimal : un relevé mal formé n'écrase jamais le précédent."""
    if not isinstance(value, dict) or value.get("schema") != SCHEMA_VERSION:
        raise ValueError("relevé : version inattendue")
    generated = value.get("generated_at")
    if not isinstance(generated, str):
        raise ValueError("relevé : horodatage absent")
    datetime.fromisoformat(generated.replace("Z", "+00:00"))
    parse_features(value.get("features"))
    tenants = value.get("tenants")
    if not isinstance(tenants, list) or not all(
        isinstance(t, dict) and isinstance(t.get("code"), str) for t in tenants
    ):
        raise ValueError("relevé : sociétés mal formées")
    return value


def write_snapshot(path: Path, value: dict, group: str | None) -> None:
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("lien symbolique refusé")
    data = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
    gid = grp.getgrnam(group).gr_gid if group else -1
    fd, tmp_name = tempfile.mkstemp(prefix=".snapshot-", suffix=".tmp", dir=path.parent)
    try:
        os.fchmod(fd, 0o640)
        if gid != -1:
            os.fchown(fd, -1, gid)
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp_name, path)
        tmp_name = ""
    finally:
        if tmp_name:
            os.unlink(tmp_name)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=Path("/var/lib/minefleet-observability/snapshot.json"))
    parser.add_argument("--container", default=os.environ.get("MF_OBS_DB_CONTAINER", "minefleet-db-1"))
    parser.add_argument("--database", default=os.environ.get("MF_OBS_DB_NAME", "minefleet"))
    parser.add_argument("--group", default=os.environ.get("MF_OBS_SNAPSHOT_GROUP") or None)
    parser.add_argument("--plan", action="store_true", help="affiche la requête de détection, n'exécute rien")
    args = parser.parse_args()
    if not _NAME.match(args.container) or not _NAME.match(args.database):
        print("CONFIG : nom de conteneur ou de base invalide", file=sys.stderr)
        return 2
    if args.group is not None and not _NAME.match(args.group):
        print("CONFIG : groupe invalide", file=sys.stderr)
        return 2
    if args.plan:
        print(read_only_script(FEATURES_QUERY))
        return 0
    if not args.out.is_absolute() or not args.out.parent.is_dir():
        print("CONFIG : --out doit être un chemin absolu dans un répertoire existant", file=sys.stderr)
        return 2
    try:
        features = parse_features(_psql(args.container, args.database, FEATURES_QUERY))
        snapshot = validate_snapshot(_psql(args.container, args.database, snapshot_query(features)))
        write_snapshot(args.out, snapshot, args.group)
    except KeyError:
        print("CONFIG : groupe inconnu", file=sys.stderr)
        return 2
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        # Jamais la sortie de psql : elle pourrait contenir des données ou des détails de configuration.
        print(f"ÉCHEC : relevé non mis à jour ({type(exc).__name__})", file=sys.stderr)
        return 3
    print(f"OK : relevé écrit ({len(snapshot['tenants'])} société(s))")
    return 0


if __name__ == "__main__":
    sys.exit(main())
