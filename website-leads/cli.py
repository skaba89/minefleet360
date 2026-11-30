"""Suivi commercial en ligne de commande (accès : personnes autorisées sur l'hôte)."""

import argparse
import csv
import sys

import leads


def safe(value: object) -> str:
    """Neutralise les formules : un prospect ne doit pas exécuter de code dans le tableur de l'équipe."""
    text = "" if value is None else str(value)
    return "'" + text if text.lstrip()[:1] in ("=", "+", "-", "@") or text[:1] in ("\t", "\r", "\n") else text


def main(argv: list[str], database: str, retention_days: int) -> int:
    parser = argparse.ArgumentParser(prog="cli.py")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list").add_argument("--status", choices=leads.STATUSES)
    sub.add_parser("stats")
    sub.add_parser("purge")
    for name in ("show", "delete"):
        sub.add_parser(name).add_argument("id")
    status = sub.add_parser("status")
    status.add_argument("id")
    status.add_argument("value", choices=leads.STATUSES)
    note = sub.add_parser("note")
    note.add_argument("id")
    note.add_argument("text")
    for command in (status, note):
        command.add_argument("--actor", required=True)
    status.add_argument("--note", default="")
    export = sub.add_parser("export")
    export.add_argument("--actor", required=True)
    args = parser.parse_args(argv)

    leads.init(database)
    with leads.connect(database) as db:
        if args.command == "list":
            for row in db.execute("SELECT * FROM lead WHERE ? IS NULL OR status = ? ORDER BY created_at DESC",
                                  (args.status, args.status)):
                print(row["id"], row["created_at"][:16], row["status"], row["kind"], row["company"], sep="\t")
        elif args.command == "stats":
            for column in ("status", "kind", "country"):
                for row in db.execute(f"SELECT {column} AS k, count(*) AS n FROM lead GROUP BY 1 ORDER BY 2 DESC"):
                    print(column, row["k"], row["n"], sep="\t")
        elif args.command == "purge":
            print(leads.purge(db, retention_days))
        elif args.command == "export":
            rows = db.execute("SELECT * FROM lead ORDER BY created_at").fetchall()
            writer = csv.writer(sys.stdout, lineterminator="\n")
            if rows:
                writer.writerow(rows[0].keys())
            for row in rows:
                writer.writerow([safe(value) for value in row])
                leads.add_event(db, row["id"], args.actor, "exported")
        else:
            row = db.execute("SELECT * FROM lead WHERE id = ?", (args.id,)).fetchone()
            if row is None:
                print("Demande introuvable", file=sys.stderr)
                return 1
            if args.command == "show":
                for key in row.keys():  # noqa: SIM118 (sqlite3.Row itère sur les valeurs)
                    print(key, row[key], sep="\t")
                for event in db.execute("SELECT * FROM lead_event WHERE lead_id = ? ORDER BY id", (args.id,)):
                    print(event["at"], event["actor"], event["action"], event["note"], sep="\t")
            elif args.command == "status":
                leads.set_status(db, args.id, args.value, args.actor, args.note)
            elif args.command == "note":
                leads.add_event(db, args.id, args.actor, "note", args.text)
            elif args.command == "delete":
                db.execute("DELETE FROM lead WHERE id = ?", (args.id,))
    return 0


if __name__ == "__main__":
    settings = leads.Settings.from_env()
    sys.exit(main(sys.argv[1:], settings.database, settings.retention_days))
