#!/usr/bin/env python3
"""Collecte le relevé d'observabilité MineFleet (P9-28, P11-23) en LECTURE SEULE et l'écrit de façon atomique.

NON activé par défaut : l'unité minefleet-observability-collect.timer n'est installée qu'avec l'accord du
propriétaire (docs/ops/OBSERVABILITE_SONDES.md). Exécuté par root (accès Docker), jamais par l'identité de
surveillance, qui ne lit que le fichier produit.

Lecture (P11-23) : `docker exec -i -e PGPASSWORD <conteneur db> psql -h <hôte> -U mf_monitor`, puis
`SELECT monitor.snapshot()` (migration 0118) dans une transaction READ ONLY annulée, statement_timeout 20 s.
mf_monitor n'a aucun droit sur les tables, ni super-utilisateur ni BYPASSRLS : il n'obtient que les agrégats
de la fonction. Connexion TCP par l'alias réseau du conteneur (et non par la boucle locale, en « trust » dans
l'image officielle) pour que le mot de passe soit réellement vérifié. Le mot de passe est lu dans un fichier
hors dépôt (0600 ou 0400, jamais un lien), transmis par l'environnement (`-e PGPASSWORD` sans valeur : jamais
dans la ligne de commande), jamais affiché. Aucun autre secret lu (ni .env.prod).
Sortie : un objet JSON d'agrégats, fichier 0640, remplacé atomiquement.

Codes : 0 relevé écrit · 2 configuration · 3 lecture ou validation en échec (relevé précédent conservé :
la sonde le verra vieillir et signalera la collecte arrêtée).
"""

from __future__ import annotations

import argparse
import grp
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from observability_sql import MONITOR_ROLE, SCHEMA_VERSION, SNAPSHOT_QUERY, parse_features, read_only_script

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,62}$")


def read_password(path: Path) -> str:
    """Mot de passe de mf_monitor : fichier régulier, propriétaire seul (0600/0400), une ligne non vide."""
    info = os.lstat(path)
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("fichier de mot de passe : fichier régulier attendu (lien refusé)")
    if stat.S_IMODE(info.st_mode) & 0o077:
        raise ValueError("fichier de mot de passe : accessible au groupe ou aux autres")
    lines = path.read_text(encoding="utf-8").splitlines()
    if len(lines) != 1 or not lines[0] or lines[0] != lines[0].strip():
        raise ValueError("fichier de mot de passe : une seule ligne non vide attendue")
    return lines[0]


def _psql(container: str, host: str, database: str, password: str, query: str) -> object:
    # `-e PGPASSWORD` sans valeur : docker reprend la variable de son environnement, jamais de la ligne de
    # commande (visible dans la liste des processus).
    command = ["docker", "exec", "-i", "-e", "PGPASSWORD", "-e", "PGCONNECT_TIMEOUT", container]
    command += ["psql", "-h", host, "-U", MONITOR_ROLE, "-d", database, "-XqAt"]
    env = {**os.environ, "PGPASSWORD": password, "PGCONNECT_TIMEOUT": "10"}
    run = subprocess.run(
        command,
        input=read_only_script(query),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=env,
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
    # Alias réseau du service db (docker-compose.prod.yml) : connexion TCP authentifiée par mot de passe.
    parser.add_argument("--db-host", default=os.environ.get("MF_OBS_DB_HOST", "minefleet-db"))
    parser.add_argument(
        "--password-file",
        type=Path,
        default=Path(os.environ.get("MF_OBS_DB_PASSWORD_FILE", "/etc/minefleet/observability-db.secret")),
    )
    parser.add_argument("--group", default=os.environ.get("MF_OBS_SNAPSHOT_GROUP") or None)
    parser.add_argument("--plan", action="store_true", help="affiche le script de lecture, n'exécute rien")
    args = parser.parse_args()
    if not all(_NAME.match(value) for value in (args.container, args.database, args.db_host)):
        print("CONFIG : nom de conteneur, d'hôte ou de base invalide", file=sys.stderr)
        return 2
    if args.group is not None and not _NAME.match(args.group):
        print("CONFIG : groupe invalide", file=sys.stderr)
        return 2
    if args.plan:
        print(read_only_script(SNAPSHOT_QUERY))
        return 0
    if not args.out.is_absolute() or not args.out.parent.is_dir():
        print("CONFIG : --out doit être un chemin absolu dans un répertoire existant", file=sys.stderr)
        return 2
    try:
        password = read_password(args.password_file)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"CONFIG : fichier de mot de passe illisible ({type(exc).__name__})", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(f"CONFIG : {exc}", file=sys.stderr)
        return 2
    try:
        snapshot = validate_snapshot(
            _psql(args.container, args.db_host, args.database, password, SNAPSHOT_QUERY)
        )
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
