"""Génère docs/DATA_CATALOG.md : schéma réel de la base croisé avec docs/data_catalog.yaml (P05-D).

Le classement des colonnes est écrit à la main dans le YAML ; isolation, protection contre la modification et
liens vers des personnes sont lus dans PostgreSQL. `tests/test_data_catalog.py` échoue si une table ou une
colonne de texte n'est pas classée, ou si le document est périmé.

Usage, depuis backend/ sur une base à jour : `python ../scripts/gen_data_catalog.py`.
"""

import re
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import Connection, text

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / "docs" / "data_catalog.yaml"
TARGET = ROOT / "docs" / "DATA_CATALOG.md"
CLASSES = {
    "personal": "identifie une personne",
    "free_text": "texte libre, peut nommer une personne",
    "location": "position d'un engin, donc de son conducteur",
    "secret": "secret ou empreinte de secret",
}
PERSON_LINK = re.compile(r"(_by|_by_secondary|user_id|user_account_id|driver_id|mechanic_id|assigned_to)$")
# Extension PostGIS et outil de migration : pas des données de l'application.
TECHNICAL = {"spatial_ref_sys", "alembic_version", "geography_columns", "geometry_columns"}

_TABLES = text(
    "SELECT c.relname AS name, c.relrowsecurity AND c.relforcerowsecurity AS isolated, "
    "EXISTS (SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid = t.tgfoid WHERE t.tgrelid = c.oid "
    "  AND p.proname ~ '(append_only|immutable)$') AS append_only "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition ORDER BY c.relname"
)
# Vues (data marts, P9-07) : « isolée » veut dire exécutée sous la RLS de l'appelant (security_invoker).
_VIEWS = text(
    "SELECT c.relname AS name, 'security_invoker=true' = ANY(COALESCE(c.reloptions, '{}')) AS isolated "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('v', 'm') ORDER BY c.relname"
)
_COLUMNS = text(
    "SELECT c.relname AS table_name, a.attname AS name, format_type(a.atttypid, NULL) AS type "
    "FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm') AND NOT c.relispartition "
    "AND a.attnum > 0 AND NOT a.attisdropped ORDER BY c.relname, a.attnum"
)
# Types sans contenu rédigé ni position, et codes fermés : classés d'office comme données de gestion.
_PLAIN_TYPE = re.compile(
    r"^(uuid|integer|bigint|smallint|boolean|timestamp|date|interval|numeric|double|real)"
)
_CLOSED_CODE = re.compile(r"(status|_code|_type|_kind|currency)$")
_ALWAYS_REVIEWED = re.compile(r"^(latitude|longitude)$")


def must_be_classified(name: str, type_: str) -> bool:
    if _ALWAYS_REVIEWED.search(name):
        return True
    return not _PLAIN_TYPE.match(type_) and not _CLOSED_CODE.search(name)


def load_catalog() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(CATALOG.read_text(encoding="utf-8"))
    return data


def read_schema(db: Connection) -> dict[str, dict[str, Any]]:
    tables = {
        row.name: {"isolated": row.isolated, "append_only": row.append_only, "columns": {}}
        for row in db.execute(_TABLES)
        if row.name not in TECHNICAL
    }
    tables.update(
        {
            row.name: {"isolated": row.isolated, "append_only": False, "view": True, "columns": {}}
            for row in db.execute(_VIEWS)
            if row.name not in TECHNICAL
        }
    )
    for row in db.execute(_COLUMNS):
        if row.table_name in tables:
            tables[row.table_name]["columns"][row.name] = row.type
    return tables


def _split(schema: dict[str, dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]]:
    tables = {n: t for n, t in schema.items() if not t.get("view")}
    return tables, {n: t for n, t in schema.items() if t.get("view")}


def problems(schema: dict[str, dict[str, Any]], catalog: dict[str, Any]) -> list[str]:
    tables, views = _split(schema)
    declared_views = catalog.get("views", {})
    found = [f"table non classée : {name}" for name in tables if name not in catalog["tables"]]
    found += [f"table inconnue de la base : {name}" for name in catalog["tables"] if name not in tables]
    found += [f"vue non classée : {name}" for name in views if name not in declared_views]
    found += [f"vue inconnue de la base : {name}" for name in declared_views if name not in views]
    for name, entry in {**catalog["tables"], **declared_views}.items():
        if name not in schema or bool(schema[name].get("view")) != (name in declared_views):
            continue
        if entry["domain"] not in catalog["domains"]:
            found.append(f"domaine inconnu : {name} → {entry['domain']}")
        listed = [c for key in (*CLASSES, "business") for c in entry.get(key, [])]
        found += [
            f"colonne classée deux fois : {name}.{c}" for c in {c for c in listed if listed.count(c) > 1}
        ]
        columns = schema[name]["columns"]
        found += [f"colonne inconnue de la base : {name}.{c}" for c in listed if c not in columns]
        found += [
            f"colonne non classée : {name}.{c}"
            for c, type_ in columns.items()
            if must_be_classified(c, type_) and c not in listed
        ]
        if schema[name].get("view"):
            if not schema[name]["isolated"]:
                found.append(f"vue sans security_invoker (RLS de l'appelant) : {name}")
            continue
        if not schema[name]["isolated"] and not entry.get("shared"):
            found.append(f"table sans isolation par société ni justification `shared` : {name}")
        if schema[name]["isolated"] and entry.get("shared"):
            found.append(f"justification `shared` périmée : {name}")
    return found


def render(schema: dict[str, dict[str, Any]], catalog: dict[str, Any]) -> str:
    schema, views = _split(schema)
    tables = catalog["tables"]
    isolated = sum(t["isolated"] for t in schema.values())
    append_only = sum(t["append_only"] for t in schema.values())
    lines = [
        "# Catalogue des données",
        "",
        "> Généré par `scripts/gen_data_catalog.py` (base et `docs/data_catalog.yaml`). Ne pas modifier.",
        "",
        f"{len(schema)} tables : {isolated} isolées par société (RLS forcée), "
        f"{len(schema) - isolated} communes, {append_only} protégées contre la modification par un trigger.",
        "",
        "Ce classement est technique. Il ne vaut pas avis juridique : la revue par un juriste reste à faire.",
        "",
        "## Durées de conservation constatées",
        "",
    ]
    lines += [f"- {item}" for item in catalog["retention"]]
    lines += ["", "## Données communes à toutes les sociétés", ""]
    lines += [
        f"- `{name}` : {tables[name]['shared']}" for name in sorted(tables) if tables[name].get("shared")
    ]
    for key, meaning in CLASSES.items():
        lines += ["", f"## Colonnes : {meaning}", ""]
        classified = {**tables, **catalog.get("views", {})}
        for name in sorted(classified):
            if classified[name].get(key):
                lines.append(f"- `{name}` : {', '.join(f'`{c}`' for c in classified[name][key])}")
    lines += ["", "## Tables par domaine", ""]
    for domain, title in catalog["domains"].items():
        lines += [
            f"### {title}",
            "",
            "| Table | Isolée | Modification bloquée par trigger | Liens vers une personne |",
            "|---|---|---|---|",
        ]
        for name in sorted(tables):
            if tables[name]["domain"] != domain:
                continue
            links = ", ".join(f"`{c}`" for c in schema[name]["columns"] if PERSON_LINK.search(c)) or "—"
            facts = " | ".join("oui" if schema[name][k] else "non" for k in ("isolated", "append_only"))
            lines.append(f"| `{name}` | {facts} | {links} |")
        lines.append("")
    if views:
        lines += [
            "## Vues analytiques (data marts)",
            "",
            "Aucune donnée copiée : calcul à la lecture, sous la RLS de l'appelant (`security_invoker`). Règles et "
            "provenance : `docs/architecture/DATA_ENGINEERING_ARCHITECTURE.md` §10.",
            "",
            "| Vue | Domaine | Exécutée sous la RLS de l'appelant | Rôle |",
            "|---|---|---|---|",
        ]
        for name in sorted(views):
            entry = catalog["views"][name]
            invoker = "oui" if views[name]["isolated"] else "non"
            lines.append(
                f"| `{name}` | {catalog['domains'][entry['domain']]} | {invoker} | {entry['purpose']} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main() -> int:
    from app.core.db import get_engine

    catalog = load_catalog()
    with get_engine().connect() as db:
        schema = read_schema(db)
    found = problems(schema, catalog)
    if found:
        print("\n".join(found))
        return 1
    TARGET.write_text(render(schema, catalog), encoding="utf-8")
    print(f"écrit : {TARGET.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
