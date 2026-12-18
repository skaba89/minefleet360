"""Passerelle IA dédiée (P11-04) : invariants de sûreté du déploiement préparé, vérifiés sans rien démarrer.

Lecture statique de infra/ai-gateway et de la surcharge de l'API : aucun conteneur n'est lancé ici.
"""

import json
import re
from pathlib import Path
from typing import Any

import yaml

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
GATEWAY_DIR = ROOT / "infra" / "ai-gateway"
DEFAULT = re.compile(r"^\$\{[A-Z_]+:-([^}]*)\}$")


def _load(path: Path) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _default(value: object) -> str:
    """Valeur par défaut d'une variable `${NOM:-défaut}`, ou la valeur littérale."""
    match = DEFAULT.match(str(value))
    return match.group(1) if match else str(value)


def test_nothing_is_published_and_networks_are_private() -> None:
    compose = _load(GATEWAY_DIR / "compose.yaml")
    services = compose["services"]
    for name, service in services.items():
        assert "ports" not in service, name
        assert service.get("pull_policy") == "never", name
        # Image toujours désignée par le propriétaire : aucune valeur par défaut, échec si absente.
        assert ":?" in service["image"], name
        # Pas de redémarrage automatique par défaut pendant la qualification.
        assert _default(service["restart"]) == "no", name
        assert service.get("mem_limit") and service.get("cpus"), name
    assert all(net["internal"] is True for net in compose["networks"].values())
    # Ollama (sans authentification) n'est que sur le réseau moteur ; l'API ne voit que la passerelle.
    assert set(services["ollama"]["networks"]) == {"moteur"}
    assert set(services["gateway"]["networks"]) == {"moteur", "api"}
    assert compose["networks"]["api"]["name"] == "minefleet-ai-api"
    # Préfixe propre : aucun nom partagé avec la démo GSP, Kora ou ia-essai.
    names = [compose["name"], compose["volumes"]["models"]["name"]]
    names += [net["name"] for net in compose["networks"].values()]
    assert all(n.startswith("minefleet-ai") for n in names)


def test_gateway_runs_confined_and_reads_its_keys_outside_the_repository() -> None:
    gateway = _load(GATEWAY_DIR / "compose.yaml")["services"]["gateway"]
    assert gateway["read_only"] is True
    assert gateway["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in gateway["security_opt"]
    assert not str(gateway["user"]).startswith("0")
    keys = next(v for v in gateway["volumes"] if v.endswith(":/run/dsig/keys.json:ro"))
    assert keys.startswith("${MF_AI_KEYS_FILE:?")
    env = gateway["environment"]
    assert env["QUOTAS_ENABLED"] == "false" and env["EXPOSE_OPENAPI"] == "false"
    # La passerelle de main refuse une réserve inférieure à 3 072 Mio.
    assert int(_default(env["HOST_RESERVE_MIB"])) >= 3072


def test_gateway_gives_up_before_minefleet_does() -> None:
    env = _load(GATEWAY_DIR / "compose.yaml")["services"]["gateway"]["environment"]
    gateway_budget = float(_default(env["AI_TIMEOUT_S"])) + float(_default(env["INFERENCE_MAX_WAIT_S"]))
    # Plafond du délai MineFleet (config.py : le = 60) : au-delà, MineFleet aurait déjà abandonné.
    ceiling = Settings.model_fields["ai_gateway_timeout_seconds"].metadata
    max_timeout = next(m.le for m in ceiling if hasattr(m, "le"))
    assert gateway_budget < max_timeout


def test_model_name_is_the_same_everywhere() -> None:
    env = _load(GATEWAY_DIR / "compose.yaml")["services"]["gateway"]["environment"]
    registry = json.loads((GATEWAY_DIR / "models.json").read_text(encoding="utf-8"))["models"]
    assert [m["name"] for m in registry] == [env["AI_MODEL"]] == [env["AI_ALLOWED_MODELS"]]
    assert registry[0]["tasks"] == ["chat"]
    modelfile = (GATEWAY_DIR / "Modelfile").read_text(encoding="utf-8")
    assert f"ollama create {env['AI_MODEL']} " in modelfile


def test_env_example_holds_no_secret() -> None:
    lines = (GATEWAY_DIR / ".env.example").read_text(encoding="utf-8").splitlines()
    pairs = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    assert all(re.fullmatch(r"MF_AI_[A-Z_]+", key) for key in pairs)
    # Images, chemin des clés et identité : à remplir par le propriétaire, jamais pré-remplis.
    for key in ("MF_AI_OLLAMA_IMAGE", "MF_AI_GATEWAY_IMAGE", "MF_AI_KEYS_FILE", "MF_AI_UID", "MF_AI_GID"):
        assert pairs[key] == "", key


def test_only_the_api_joins_the_gateway_network() -> None:
    overlay = _load(ROOT / "infra" / "deploy" / "docker-compose.ai-gateway.yml")
    assert set(overlay["services"]) == {"api"}
    assert overlay["services"]["api"] == {"networks": {"minefleet-ai-api": {}}}
    assert overlay["networks"] == {"minefleet-ai-api": {"external": True}}
