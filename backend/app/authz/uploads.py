"""Réception d'un fichier par une route authentifiée (P10-B).

L'API tourne dans une seule boucle d'événements : l'antivirus, le stockage et la base ne s'y exécutent
jamais. Pendant la réception, ni connexion ni verrou de base n'est retenu : un client lent n'épuise pas le
pool. Session et droits sont donc réévalués une fois le fichier reçu.
"""

from collections.abc import Callable
from datetime import timedelta
from typing import Any

from anyio import fail_after
from fastapi import Request
from starlette.concurrency import run_in_threadpool

from app.authz.dependencies import Authorized, Require, authenticate
from app.core.config import get_settings
from app.core.errors import AppError
from app.core.ratelimit import FailureLimiter

# Large pour un réseau mobile lent ; borne la durée d'une requête, pas une connexion de base.
UPLOAD_TIMEOUT_SECONDS = 120
# Par compte, toutes routes confondues : large pour une tournée de photos, étroit pour saturer l'antivirus.
UPLOAD_RATE_LIMIT = 30
UPLOAD_RATE_WINDOW = timedelta(minutes=1)


def _check_rate(auth: Authorized) -> None:
    limiter = FailureLimiter("tokens", UPLOAD_RATE_LIMIT, UPLOAD_RATE_WINDOW)
    key, now = f"upload:{auth.tenant_id}:{auth.user_id}", auth.clock.now()
    if limiter.is_blocked(key, now):
        raise AppError("RATE_LIMITED", headers={"Retry-After": str(int(UPLOAD_RATE_WINDOW.total_seconds()))})
    limiter.record_failure(key, now)


async def _read_body(request: Request, max_bytes: int) -> bytes:
    payload = bytearray()
    try:
        with fail_after(UPLOAD_TIMEOUT_SECONDS):
            async for part in request.stream():
                if len(payload) + len(part) > max_bytes:
                    raise AppError("VALIDATION_ERROR", details=[{"field": "body", "type": "too_large"}])
                payload.extend(part)
    except TimeoutError:
        raise AppError("VALIDATION_ERROR", message_fr="Réception du fichier trop lente.") from None
    return bytes(payload)


async def receive_upload[T](
    auth: Authorized,
    request: Request,
    *,
    max_bytes: int,
    check: Callable[[Authorized], Any],
    persist: Callable[[Authorized, bytes], T],
) -> T:
    """`check` refuse avant de lire le fichier ; `persist` doit refaire ces contrôles avant d'écrire."""

    def before() -> None:
        check(auth)
        auth.db.rollback()
        _check_rate(auth)

    def after(content: bytes) -> T:
        principal = authenticate(auth.db, auth.clock, get_settings(), request.headers.get("authorization"))
        current = Require(auth.scope.permission)(request, principal, auth.db, auth.clock)
        return persist(current, content)

    await run_in_threadpool(before)
    content = await _read_body(request, max_bytes)
    return await run_in_threadpool(after, content)
