"""Client de la passerelle DSIG AI Gateway (P06-D), désactivé par défaut (docs/AI_GATEWAY.md).

Contrat `POST /v1/chat` de la passerelle (relevé sur `dsig-ai-gateway@fe1ecf6`). L'appel est facultatif par
construction : toute panne lève `GatewayUnavailable` et l'appelant rend son résultat calculé sans modèle.
Ni la demande, ni la réponse, ni la clé ne sont journalisées.
"""

import http.client
import json
import logging
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Literal

from app.core.config import Settings

log = logging.getLogger("app.ai_gateway")

Reason = Literal["DISABLED", "BUSY", "REFUSED", "UNAVAILABLE", "INVALID_RESPONSE"]

FAILURE_THRESHOLD = 3
COOLDOWN_S = 60.0
MAX_RESPONSE_BYTES = 64 * 1024


class GatewayUnavailable(Exception):
    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


@dataclass(frozen=True)
class Completion:
    text: str
    model: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Une redirection emporterait la clé vers un autre hôte : elle devient une erreur."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


# Aucun proxy d'environnement : la passerelle est jointe directement ou pas du tout.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class Breaker:
    """Trois échecs consécutifs suspendent les appels pendant `COOLDOWN_S` ; état par processus."""

    def __init__(self) -> None:
        self._failures = 0
        self._open_until = 0.0

    def is_open(self) -> bool:
        return time.monotonic() < self._open_until

    def success(self) -> None:
        self._failures = 0

    def failure(self) -> None:
        self._failures += 1
        if self._failures >= FAILURE_THRESHOLD:
            # Le compteur est conservé : après la pause, un seul nouvel échec suffit à rouvrir.
            self._open_until = time.monotonic() + COOLDOWN_S


breaker = Breaker()
# Un appel à la fois par processus : une passerelle lente n'occupe jamais plus d'un fil de l'API.
_slot = threading.Lock()


def _post(settings: Settings, body: dict[str, object]) -> dict[str, Any]:
    assert settings.ai_gateway_api_key is not None  # garanti par la validation de Settings
    request = urllib.request.Request(  # noqa: S310 - schéma http(s) imposé par Settings
        f"{settings.ai_gateway_url.rstrip('/')}/v1/chat",
        data=json.dumps(body).encode(),
        headers={
            "Authorization": f"Bearer {settings.ai_gateway_api_key.get_secret_value()}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with _opener.open(request, timeout=settings.ai_gateway_timeout_seconds) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == 429:
            raise GatewayUnavailable("BUSY") from None
        raise GatewayUnavailable("UNAVAILABLE" if exc.code >= 500 else "REFUSED") from None
    except (OSError, http.client.HTTPException):  # réseau, délai dépassé, réponse tronquée
        raise GatewayUnavailable("UNAVAILABLE") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise GatewayUnavailable("INVALID_RESPONSE")
    try:
        data = json.loads(raw)
    except ValueError:
        raise GatewayUnavailable("INVALID_RESPONSE") from None
    if not isinstance(data, dict):
        raise GatewayUnavailable("INVALID_RESPONSE")
    return data


def complete(settings: Settings, prompt: str, *, max_tokens: int = 256) -> Completion:
    """Un seul essai : la génération n'est pas idempotente et la passerelle facture chaque appel au quota."""
    if not settings.ai_gateway_enabled:
        raise GatewayUnavailable("DISABLED")
    if breaker.is_open():
        raise GatewayUnavailable("UNAVAILABLE")
    if not _slot.acquire(blocking=False):
        raise GatewayUnavailable("BUSY")
    started = time.monotonic()
    outcome: str = "OK"
    try:
        data = _post(settings, {"prompt": prompt, "max_tokens": max_tokens})
        text, model = data.get("text"), data.get("model")
        if not isinstance(text, str) or not text.strip() or not isinstance(model, str):
            raise GatewayUnavailable("INVALID_RESPONSE")
        breaker.success()
        return Completion(text=text.strip(), model=model[:64])
    except GatewayUnavailable as exc:
        outcome = exc.reason
        if exc.reason != "BUSY":  # saturation ou quota : la passerelle répond, elle n'est pas en panne
            breaker.failure()
        raise
    finally:
        _slot.release()
        log.info("ai_gateway outcome=%s duration_ms=%d", outcome, (time.monotonic() - started) * 1000)
