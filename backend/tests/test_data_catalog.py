"""Catalogue des données (P05-D) : aucune table ni colonne de texte sans classement, document à jour."""

import copy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.db import get_engine

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "gen_data_catalog.py"
spec = spec_from_file_location("gen_data_catalog", SCRIPT)
assert spec is not None and spec.loader is not None
catalog_script = module_from_spec(spec)
spec.loader.exec_module(catalog_script)


@pytest.fixture
def schema(client: TestClient) -> dict[str, Any]:
    with get_engine().connect() as db:
        return catalog_script.read_schema(db)  # type: ignore[no-any-return]


def test_every_table_and_text_column_is_classified(schema: dict[str, Any]) -> None:
    assert catalog_script.problems(schema, catalog_script.load_catalog()) == []


def test_document_is_up_to_date(schema: dict[str, Any]) -> None:
    expected = catalog_script.render(schema, catalog_script.load_catalog())
    assert catalog_script.TARGET.read_text(encoding="utf-8") == expected, (
        "docs/DATA_CATALOG.md est périmé : python ../scripts/gen_data_catalog.py"
    )


def test_omissions_are_reported(schema: dict[str, Any]) -> None:
    changed = copy.deepcopy(schema)
    changed["driver"]["columns"]["nickname"] = "text"
    changed["driver"]["columns"]["latitude"] = "double precision"
    changed["driver"]["columns"]["seniority_years"] = "integer"  # nombre : rien à classer
    changed["nouvelle_table"] = {"isolated": True, "append_only": False, "columns": {}}
    changed["site"]["isolated"] = False
    del changed["tyre"]
    assert catalog_script.problems(changed, catalog_script.load_catalog()) == [
        "table non classée : nouvelle_table",
        "table inconnue de la base : tyre",
        "colonne non classée : driver.nickname",
        "colonne non classée : driver.latitude",
        "table sans isolation par société ni justification `shared` : site",
    ]


def test_view_omissions_are_reported(schema: dict[str, Any]) -> None:
    """Data marts (P9-07) : vue non classée, ou exécutée sous l'identité de son propriétaire : signalée."""
    changed = copy.deepcopy(schema)
    changed["mart_dim_site"]["isolated"] = False
    changed["mart_nouvelle_vue"] = {"isolated": True, "append_only": False, "view": True, "columns": {}}
    changed["mart_dim_vehicle"]["columns"]["commentaire"] = "text"
    del changed["mart_dim_material"]
    assert catalog_script.problems(changed, catalog_script.load_catalog()) == [
        "vue non classée : mart_nouvelle_vue",
        "vue inconnue de la base : mart_dim_material",
        "vue sans security_invoker (RLS de l'appelant) : mart_dim_site",
        "colonne non classée : mart_dim_vehicle.commentaire",
    ]


def test_secret_columns_are_never_named_in_the_api_contract(client: TestClient) -> None:
    secrets = {c for e in catalog_script.load_catalog()["tables"].values() for c in e.get("secret", [])}
    # `app.main` n'est pas importé ici : il figerait les réglages que d'autres tests posent à la collecte.
    schemas = client.app.openapi()["components"]["schemas"]  # type: ignore[attr-defined]
    exposed = {f"{n}.{p}" for n, s in schemas.items() for p in s.get("properties", {}) if p in secrets}
    assert len(secrets) >= 10
    assert exposed == set()
