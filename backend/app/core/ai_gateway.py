"""Client de la passerelle DSIG AI Gateway (P06-D), désactivé par défaut (docs/AI_GATEWAY.md).

Contrat `POST /v1/chat` de la passerelle, relu sur `dsig-ai-gateway@1f6b630` (identique à `fe1ecf6`
pour cette route ; inchangé jusqu'à `79c05ff` du 18-12, audit P11-04). L'appel est facultatif par
construction : toute panne lève `GatewayUnavailable` et l'appelant rend son résultat calculé sans modèle.
Ni la demande, ni la réponse, ni la clé ne sont journalisées.

Exploitation (P11-04) : chaque tentative, même coupée court par le coupe-circuit ou une pause, écrit une
ligne `app.ai_gateway` structurée (`ai_outcome`, `ai_status`, `ai_code`, `ai_duration_ms`,
`ai_short_circuit`, `gateway_request_id`) ; le formateur JSON y ajoute l'identifiant de la requête
MineFleet (`request_id`). Ces lignes sont la source des mesures ; l'ouverture et la fermeture du
coupe-circuit et les pauses `Retry-After` sont des événements distincts.
"""

import http.client
import json
import logging
import math
import re
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass
from typing import Any, Literal, cast

from app.core.config import Settings

log = logging.getLogger("app.ai_gateway")

Reason = Literal["DISABLED", "BUSY", "REFUSED", "UNAVAILABLE", "INVALID_RESPONSE"]
# Issue d'un appel parti vers la passerelle (DISABLED n'en est jamais une : rien ne part).
Outcome = Literal["OK", "BUSY", "REFUSED", "UNAVAILABLE", "INVALID_RESPONSE"]

FAILURE_THRESHOLD = 3
COOLDOWN_S = 60.0
MAX_RESPONSE_BYTES = 64 * 1024
# Bornes de `ChatRequest` et du corps HTTP de la passerelle : hors bornes, refus local, sans appel.
MAX_PROMPT_CHARS = 6000
MAX_TOKENS = 256
MAX_BODY_BYTES = 32 * 1024
# Un `Retry-After` de la passerelle suspend les appels de ce processus, jamais plus de cinq minutes.
MAX_RETRY_AFTER_S = 300
_ERROR_CODE = re.compile(r"^[a-z][a-z_]{0,39}$")


class GatewayUnavailable(Exception):
    def __init__(self, reason: Reason, *, status: int | None = None, code: str | None = None) -> None:
        super().__init__(reason)
        self.reason: Reason = reason
        self.status = status
        self.code = code


@dataclass(frozen=True)
class Completion:
    text: str
    model: str
    # Identifiant envoyé dans `X-Request-ID` : relie le journal MineFleet au journal d'audit de la passerelle.
    request_id: str = ""


@dataclass(frozen=True)
class BreakerState:
    open_remaining_s: int
    paused_reason: Reason | None
    paused_remaining_s: int
    consecutive_failures: int
    last_outcome: Outcome | None


@dataclass(frozen=True)
class GatewayState:
    """État réel du connecteur dans CE processus (P12-08) : ni adresse, ni clé, ni contenu d'appel."""

    enabled: bool
    configured: bool
    breaker: BreakerState
    call_in_progress: bool


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Une redirection emporterait la clé vers un autre hôte : elle devient une erreur."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


# Aucun proxy d'environnement : la passerelle est jointe directement ou pas du tout.
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


class Breaker:
    """Trois échecs consécutifs suspendent les appels pendant `COOLDOWN_S` ; état par processus.

    S'y ajoute la pause demandée par la passerelle (`Retry-After` d'un 429 ou d'un 503), bornée à
    `MAX_RETRY_AFTER_S` : pendant ce temps, aucun appel ne part.
    """

    def __init__(self) -> None:
        self._failures = 0
        self._open_until = 0.0
        self._held_until = 0.0
        self._held_reason: Reason = "BUSY"
        # Issue du dernier appel réellement parti de ce processus (P12-08, lu par le centre de pilotage).
        self._last_outcome: Outcome | None = None

    def is_open(self) -> bool:
        return time.monotonic() < self._open_until

    def held(self) -> Reason | None:
        return self._held_reason if time.monotonic() < self._held_until else None

    def hold(self, seconds: int, reason: Reason) -> None:
        pause = min(max(seconds, 1), MAX_RETRY_AFTER_S)
        until = time.monotonic() + pause
        if until > self._held_until:
            self._held_until, self._held_reason = until, reason
            log.warning(
                "ai_gateway pause reason=%s seconds=%d",
                reason,
                pause,
                extra={"ai_event": "pause", "ai_outcome": reason, "ai_pause_s": pause},
            )

    def record(self, outcome: "Outcome") -> None:
        self._last_outcome = outcome

    def snapshot(self) -> "BreakerState":
        """État présent, sans effet de bord : rien n'est réinitialisé, aucun appel ne part."""
        now = time.monotonic()
        held = self._held_reason if now < self._held_until else None
        return BreakerState(
            open_remaining_s=max(0, math.ceil(self._open_until - now)),
            paused_reason=held,
            paused_remaining_s=max(0, math.ceil(self._held_until - now)) if held else 0,
            consecutive_failures=self._failures,
            last_outcome=self._last_outcome,
        )

    def success(self) -> None:
        if self._failures >= FAILURE_THRESHOLD:
            log.info("ai_gateway breaker_closed", extra={"ai_event": "breaker_closed"})
        self._failures = 0

    def failure(self) -> None:
        self._failures += 1
        if self._failures >= FAILURE_THRESHOLD:
            # Le compteur est conservé : après la pause, un seul nouvel échec suffit à rouvrir.
            self._open_until = time.monotonic() + COOLDOWN_S
            log.warning(
                "ai_gateway breaker_open failures=%d cooldown_s=%d",
                self._failures,
                COOLDOWN_S,
                extra={
                    "ai_event": "breaker_open",
                    "ai_failures": self._failures,
                    "ai_cooldown_s": COOLDOWN_S,
                },
            )


breaker = Breaker()
# Un appel à la fois par processus : une passerelle lente n'occupe jamais plus d'un fil de l'API.
_slot = threading.Lock()


def state(settings: Settings) -> GatewayState:
    """Lecture de l'état présent (centre de pilotage IA, P12-08) : aucun appel réseau, aucun secret."""
    return GatewayState(
        enabled=settings.ai_gateway_enabled,
        configured=bool(settings.ai_gateway_url.strip()) and settings.ai_gateway_api_key is not None,
        breaker=breaker.snapshot(),
        call_in_progress=_slot.locked(),
    )


def _log_attempt(
    outcome: str,
    *,
    status: int | None,
    code: str | None,
    request_id: str | None,
    started: float,
    short_circuit: bool = False,
) -> None:
    """Une ligne par tentative, OK en INFO, le reste en WARNING ; jamais la demande, la réponse ni la clé."""
    duration_ms = int((time.monotonic() - started) * 1000)
    log.log(
        logging.INFO if outcome == "OK" else logging.WARNING,
        "ai_gateway outcome=%s status=%s code=%s gateway_request_id=%s duration_ms=%d short_circuit=%s",
        outcome,
        status,
        code,
        request_id,
        duration_ms,
        short_circuit,
        extra={
            "ai_event": "attempt",
            "ai_outcome": outcome,
            "ai_status": status,
            "ai_code": code,
            "gateway_request_id": request_id,
            "ai_duration_ms": duration_ms,
            "ai_short_circuit": short_circuit,
        },
    )


def _short_circuit(reason: Reason) -> GatewayUnavailable:
    """Appel non parti (coupe-circuit, pause demandée, appel déjà en cours) : tracé, puis texte calculé."""
    now = time.monotonic()
    _log_attempt(reason, status=None, code=None, request_id=None, started=now, short_circuit=True)
    return GatewayUnavailable(reason)


def _retry_after(value: str | None) -> int | None:
    """La passerelle envoie toujours un nombre entier de secondes ; toute autre forme est ignorée."""
    if value is None or not value.strip().isdigit():
        return None
    return int(value.strip())


def _error_code(raw: bytes) -> str | None:
    """Code machine de l'enveloppe `{"error": {"code": ...}}`, seulement s'il a la forme d'un code fixe."""
    try:
        code = json.loads(raw)["error"]["code"]
    except (ValueError, TypeError, KeyError):
        return None
    return code if isinstance(code, str) and _ERROR_CODE.match(code) else None


def _read(response: http.client.HTTPResponse, deadline: float) -> bytes:
    """Lit au plus `MAX_RESPONSE_BYTES + 1` octets sans dépasser l'échéance globale de l'appel."""
    chunks: list[bytes] = []
    size = 0
    while size <= MAX_RESPONSE_BYTES:
        if time.monotonic() > deadline:
            raise TimeoutError("ai_gateway deadline")
        chunk = response.read1(min(8192, MAX_RESPONSE_BYTES + 1 - size))
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


def _post(settings: Settings, body: bytes, request_id: str) -> dict[str, Any]:
    assert settings.ai_gateway_api_key is not None  # garanti par la validation de Settings
    timeout = settings.ai_gateway_timeout_seconds
    request = urllib.request.Request(  # noqa: S310 - schéma http(s) imposé par Settings
        f"{settings.ai_gateway_url.rstrip('/')}/v1/chat",
        data=body,
        headers={
            "Authorization": f"Bearer {settings.ai_gateway_api_key.get_secret_value()}",
            "Content-Type": "application/json",
            # Corrélation avec le journal d'audit de la passerelle ; aléatoire, sans rien de la société.
            "X-Request-ID": request_id,
        },
        method="POST",
    )
    deadline = time.monotonic() + timeout
    try:
        with _opener.open(request, timeout=timeout) as response:
            raw = _read(response, deadline)
    except urllib.error.HTTPError as exc:
        try:
            code = _error_code(exc.read(4096))
        except (OSError, http.client.HTTPException):
            code = None
        wait = _retry_after(exc.headers.get("Retry-After") if exc.headers else None)
        exc.close()
        if exc.code == 429:
            if wait is not None:
                breaker.hold(wait, "BUSY")
            raise GatewayUnavailable("BUSY", status=429, code=code) from None
        if exc.code >= 500:
            if wait is not None:
                breaker.hold(wait, "UNAVAILABLE")
            raise GatewayUnavailable("UNAVAILABLE", status=exc.code, code=code) from None
        raise GatewayUnavailable("REFUSED", status=exc.code, code=code) from None
    except (OSError, http.client.HTTPException):  # réseau, délai dépassé, réponse tronquée
        raise GatewayUnavailable("UNAVAILABLE") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise GatewayUnavailable("INVALID_RESPONSE", status=200)
    try:
        data = json.loads(raw)
    except ValueError:
        raise GatewayUnavailable("INVALID_RESPONSE", status=200) from None
    if not isinstance(data, dict):
        raise GatewayUnavailable("INVALID_RESPONSE", status=200)
    return data


def complete(settings: Settings, prompt: str, *, max_tokens: int = MAX_TOKENS) -> Completion:
    """Un seul essai : la génération n'est pas idempotente et la passerelle facture chaque appel au quota."""
    if not settings.ai_gateway_enabled:
        raise GatewayUnavailable("DISABLED")
    body = json.dumps({"prompt": prompt, "max_tokens": max_tokens}, ensure_ascii=False).encode()
    if (
        not prompt.strip()
        or len(prompt) > MAX_PROMPT_CHARS
        or not 1 <= max_tokens <= MAX_TOKENS
        or len(body) > MAX_BODY_BYTES
    ):
        # La passerelle répondrait 422 ou 413 : inutile d'appeler, et ce n'est pas une panne de sa part.
        raise GatewayUnavailable("REFUSED")
    if breaker.is_open():
        raise _short_circuit("UNAVAILABLE")
    held = breaker.held()
    if held is not None:
        raise _short_circuit(held)
    if not _slot.acquire(blocking=False):
        raise _short_circuit("BUSY")
    request_id = uuid.uuid4().hex
    started = time.monotonic()
    outcome: Outcome = "OK"
    status: int | None = 200
    code: str | None = None
    try:
        data = _post(settings, body, request_id)
        text, model = data.get("text"), data.get("model")
        if not isinstance(text, str) or not text.strip() or not isinstance(model, str):
            raise GatewayUnavailable("INVALID_RESPONSE", status=200)
        breaker.success()
        return Completion(text=text.strip(), model=model[:64], request_id=request_id)
    except GatewayUnavailable as exc:
        # `DISABLED` ne se produit jamais ici (vérifié avant l'appel) : l'issue est celle de la passerelle.
        outcome, status, code = cast(Outcome, exc.reason), exc.status, exc.code
        if exc.reason != "BUSY":  # saturation ou quota : la passerelle répond, elle n'est pas en panne
            breaker.failure()
        raise
    finally:
        _slot.release()
        breaker.record(outcome)
        _log_attempt(outcome, status=status, code=code, request_id=request_id, started=started)
