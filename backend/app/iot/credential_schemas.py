"""Contrats du cycle de vie des identifiants machine ; l'empreinte n'est jamais exposée."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.core.http import StrictModel


class CredentialCreate(StrictModel):
    expires_in_days: Annotated[int, Field(ge=1, le=365, strict=True)]


class CredentialIssued(BaseModel):
    credential_id: UUID
    expires_at: datetime
    token: str = Field(description="Affiché une seule fois ; seule son empreinte est conservée.")


class CredentialOut(BaseModel):
    credential_id: UUID
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    status: Literal["USABLE", "EXPIRED", "REVOKED"]
