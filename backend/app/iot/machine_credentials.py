"""Opaque machine credential primitives; no authentication endpoint or database access.

Store the verifier only. Credential issuance, rotation, revocation and tenant
resolution must be performed by an authorized service before ingestion.
"""

import hashlib
import hmac
import re
import secrets

_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_VERIFIER = re.compile(r"[0-9a-f]{64}")


def issue_machine_credential() -> tuple[str, str]:
    """Return a high-entropy secret and its SHA-256 verifier."""
    secret = secrets.token_urlsafe(32)
    return secret, hashlib.sha256(secret.encode("ascii")).hexdigest()


def verify_machine_credential(secret: str, verifier: str) -> bool:
    if _TOKEN.fullmatch(secret) is None or _VERIFIER.fullmatch(verifier) is None:
        return False
    candidate = hashlib.sha256(secret.encode("ascii")).hexdigest()
    return hmac.compare_digest(candidate, verifier)
