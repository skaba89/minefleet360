import csv
import io
import smtplib
from dataclasses import replace
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

import cli
import leads

ORIGIN = "https://site.test"
FORM = {"lang": "fr", "kind": "demo", "name": "Personne Fictive", "company": "Société Fictive", "country": "Guinée",
        "email": "contact@exemple.test", "phone": "+224 600 00 00 00", "sector": "bauxite", "vehicles": "12",
        "modules": ["fleet", "fuel"], "message": "Bonjour\r\nligne 2", "consent": "yes", "website": ""}


@pytest.fixture
def settings(tmp_path):
    return leads.Settings(database=str(tmp_path / "leads.db"), origin=ORIGIN, retention_days=30)


@pytest.fixture
def client(settings):
    return TestClient(leads.create_app(settings), follow_redirects=False)


def post(client, headers=None, **changes):
    return client.post("/api/leads", data={**FORM, **changes}, headers={"origin": ORIGIN, **(headers or {})})


def rows(settings, table="lead"):
    with leads.connect(settings.database) as db:
        return [dict(r) for r in db.execute(f"SELECT * FROM {table}")]


def test_nominal(client, settings):
    response = post(client)
    assert (response.status_code, response.headers["location"]) == (303, "/merci/")
    [lead] = rows(settings)
    assert (lead["status"], lead["vehicles"], lead["modules"]) == ("new", 12, "fleet,fuel")
    assert [e["action"] for e in rows(settings, "lead_event")] == ["received", "notification:disabled"]


def test_english_confirmation(client):
    assert post(client, lang="en").headers["location"] == "/en/thank-you/"


@pytest.mark.parametrize("origin", ["https://pirate.test", "null", ORIGIN + ".pirate.test", ""])
def test_origin_etrangere(client, settings, origin):
    assert post(client, headers={"origin": origin}).status_code == 403
    assert rows(settings) == []


def test_origin_absente(client, settings):
    assert client.post("/api/leads", data=FORM).status_code == 403
    assert rows(settings) == []


@pytest.mark.parametrize("change", [
    {"consent": ""}, {"email": "x"}, {"email": "a@b.test\r\nBcc: c@d.test"}, {"email": "a@b.test,c@d.test"},
    {"name": ""}, {"name": "a" * 121}, {"company": "a\x00b"}, {"company": "a\nb"}, {"kind": "admin"}, {"lang": "xx"},
    {"sector": "inconnu"}, {"vehicles": "-1"}, {"vehicles": "100001"}, {"vehicles": "١٢"}, {"modules": ["inconnu"]},
    {"modules": ["fleet", "fleet"]}, {"phone": "<script>"}, {"message": "a" * 4001}, {"name": ["a", "b"]},
])
def test_invalide(client, settings, change):
    assert post(client, **change).status_code == 422
    assert rows(settings) == []


def test_pot_de_miel_indiscernable(client, settings):
    response = post(client, website="spam")
    assert (response.status_code, response.headers["location"]) == (303, "/merci/")
    assert rows(settings) == []


def test_injection_sql_stockee_comme_texte(client, settings):
    attack = "x'); DROP TABLE lead; --"
    assert post(client, company=attack).status_code == 303
    assert rows(settings)[0]["company"] == attack


def test_corps_trop_gros_ou_mauvais_format(client, settings):
    assert post(client, hardware="a" * 40_000).status_code == 413
    assert client.post("/api/leads", json=FORM, headers={"origin": ORIGIN}).status_code == 415
    headers = {"origin": ORIGIN, "content-type": "application/x-www-form-urlencoded"}
    assert client.post("/api/leads", content=b"name=%ff", headers=headers).status_code == 422
    assert rows(settings) == []


def test_limite_par_adresse_puis_globale(settings):
    client = TestClient(leads.create_app(replace(settings, total_hour=7)), follow_redirects=False)
    codes = [post(client, headers={"x-real-ip": "192.0.2.1"}).status_code for _ in range(6)]
    assert codes == [303] * 5 + [429]
    codes = [post(client, headers={"x-real-ip": f"192.0.2.{n}"}).status_code for n in range(2, 5)]
    assert codes == [303, 303, 429]
    assert len(rows(settings)) == 7


def test_aucune_lecture_publique(client):
    post(client)
    for path in ("/api/leads", "/docs", "/openapi.json", "/leads.db"):
        assert client.get(path).status_code in (404, 405)


def test_echec_smtp_ne_perd_pas_la_demande(settings, monkeypatch, caplog):
    def broken(*args, **kwargs):
        raise smtplib.SMTPException("contact@exemple.test")

    monkeypatch.setattr(leads.smtplib, "SMTP", broken)
    configured = replace(settings, smtp_host="smtp.test", mail_from="a@site.test", mail_to="b@site.test")
    client = TestClient(leads.create_app(configured), follow_redirects=False)
    assert post(client).status_code == 303
    assert len(rows(settings)) == 1
    assert rows(settings, "lead_event")[-1]["action"] == "notification:failed"
    assert "exemple.test" not in caplog.text


def test_notification_chiffree_sans_donnee_personnelle(settings, monkeypatch):
    calls = []

    class Fake:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def starttls(self): calls.append("tls")
        def send_message(self, message): calls.append(message.as_string())

    monkeypatch.setattr(leads.smtplib, "SMTP", Fake)
    configured = replace(settings, smtp_host="smtp.test", mail_from="a@site.test", mail_to="b@site.test")
    post(TestClient(leads.create_app(configured), follow_redirects=False))
    assert calls[0] == "tls"
    assert "exemple.test" not in calls[1] and "Fictive" not in calls[1]


def test_suivi_et_historique(client, settings):
    post(client)
    lead_id = rows(settings)[0]["id"]
    assert cli.main(["status", lead_id, "contacted", "--actor", "commercial"], settings.database, 30) == 0
    assert cli.main(["note", lead_id, "Rappeler", "--actor", "commercial"], settings.database, 30) == 0
    assert rows(settings)[0]["status"] == "contacted"
    assert [e["action"] for e in rows(settings, "lead_event")][-2:] == ["status:contacted", "note"]
    assert cli.main(["show", "inconnu"], settings.database, 30) == 1


@pytest.mark.parametrize("formula", ["=1+1", "+1", "-1", "@SUM(A1)", " =1+1"])
def test_export_neutralise_les_formules(client, settings, capsys, formula):
    post(client, company="x")
    with leads.connect(settings.database) as db:
        db.execute("UPDATE lead SET company = ?", (formula,))
    cli.main(["export", "--actor", "commercial"], settings.database, 30)
    [row] = csv.DictReader(io.StringIO(capsys.readouterr().out))
    assert row["company"] == "'" + formula
    assert rows(settings, "lead_event")[-1]["action"] == "exported"


def test_purge_et_effacement(client, settings):
    for _ in range(3):
        post(client)
    old, erased, kept = (r["id"] for r in rows(settings))
    with leads.connect(settings.database) as db:
        stamp = (leads.now() - timedelta(days=31)).isoformat()
        db.execute("UPDATE lead SET created_at = ? WHERE id = ?", (stamp, old))
    cli.main(["purge"], settings.database, 30)
    cli.main(["delete", erased], settings.database, 30)
    assert [r["id"] for r in rows(settings)] == [kept]
    assert {e["lead_id"] for e in rows(settings, "lead_event")} == {kept}


def test_transaction_annulee_sur_erreur(client, settings):
    post(client)
    with pytest.raises(RuntimeError), leads.connect(settings.database) as db:
        db.execute("DELETE FROM lead")
        raise RuntimeError
    assert len(rows(settings)) == 1


@pytest.mark.parametrize("missing", ["LEADS_DATABASE", "LEADS_ORIGIN", "LEADS_RETENTION_DAYS"])
def test_refuse_de_demarrer_sans_configuration(monkeypatch, missing):
    for key, value in {"LEADS_DATABASE": "x", "LEADS_ORIGIN": ORIGIN, "LEADS_RETENTION_DAYS": "30"}.items():
        monkeypatch.setenv(key, value)
    monkeypatch.delenv(missing)
    with pytest.raises(RuntimeError, match=missing):
        leads.Settings.from_env()


def test_secret_absent_de_la_representation(settings):
    assert "motdepasse" not in repr(replace(settings, smtp_password="motdepasse"))


def test_contrat_avec_le_site():
    import json
    from pathlib import Path

    content = Path(__file__).parents[2] / "website" / "src" / "content"
    if not (content / "modules.json").exists():
        pytest.skip("site absent de cette révision")
    ids = {name: tuple(x["id"] for x in json.loads((content / f"{name}.json").read_text("utf-8")))
           for name in ("modules", "sectors")}
    assert set(ids["modules"]) == set(leads.MODULES)
    assert set(ids["sectors"]) == set(leads.SECTORS)
