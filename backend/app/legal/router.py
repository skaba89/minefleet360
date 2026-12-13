"""Read-only legal and insurance registries, constrained by RBAC and site scope."""

import uuid
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import Date, Numeric, String, func, select, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from app.audit.contracts import record
from app.authz.audited import record_write
from app.authz.dependencies import Authorized, Require
from app.authz.routing import SecuredRoute
from app.authz.uploads import receive_upload
from app.core.config import get_settings
from app.core.db import Base
from app.core.errors import AppError
from app.core.http import Page, Pagination
from app.legal.authorized_ingestion import ingest_authorized_contract_pdf
from app.legal.clamav_factory import build_contract_malware_scanner
from app.legal.document_registry import (
    record_pending_contract_document,
    validate_contract_document_filename,
)
from app.legal.document_upload_policy import DocumentUploadContext, contract_document_upload_allowed
from app.legal.document_validation import MAX_PDF_BYTES
from app.legal.document_verification_usecase import verify_contract_pdf_usecase
from app.legal.insurance_rules import CoverageStatus, coverage_status
from app.legal.reconciliation_service import summarize_tenant_contract_storage
from app.legal.s3_factory import build_private_contract_store
from app.legal.schemas import ContractDraftInput, InsurancePolicyInput
from app.organization.models import Site
from app.partners.contracts import subcontractor_status

router = APIRouter(tags=["juridique"], route_class=SecuredRoute)
ContractRead = Annotated[Authorized, Depends(Require("legal.contract.read"))]
ContractCreate = Annotated[Authorized, Depends(Require("legal.contract.create"))]
ContractSubmit = Annotated[Authorized, Depends(Require("legal.contract.submit"))]
ContractReview = Annotated[Authorized, Depends(Require("legal.contract.review"))]
InsuranceRead = Annotated[Authorized, Depends(Require("legal.insurance.read"))]
InsuranceCreate = Annotated[Authorized, Depends(Require("legal.insurance.create"))]


class LegalContract(Base):
    __tablename__ = "legal_contract"
    contract_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reference: Mapped[str] = mapped_column(String)
    title: Mapped[str] = mapped_column(String)
    contract_type: Mapped[str] = mapped_column(String)
    counterparty_name: Mapped[str] = mapped_column(String)
    status: Mapped[str] = mapped_column(String)
    document_sha256: Mapped[str | None] = mapped_column(String)
    # Organisation sous-traitante (lot 1) : contrat SUBCONTRACTOR seulement (ck_legal_contract_subcontractor).
    subcontractor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class InsurancePolicy(Base):
    __tablename__ = "insurance_policy"
    insurance_policy_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    tenant_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    policy_number: Mapped[str] = mapped_column(String)
    insurer_name: Mapped[str] = mapped_column(String)
    coverage_type: Mapped[str] = mapped_column(String)
    coverage_start: Mapped[date] = mapped_column(Date)
    coverage_end: Mapped[date] = mapped_column(Date)
    premium_amount: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String)
    contract_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))


class ContractOut(BaseModel):
    contract_id: uuid.UUID
    site_id: uuid.UUID
    reference: str
    title: str
    contract_type: str
    counterparty_name: str
    status: str
    document_sha256: str | None
    subcontractor_id: uuid.UUID | None = None


class InsuranceOut(BaseModel):
    insurance_policy_id: uuid.UUID
    site_id: uuid.UUID
    policy_number: str
    insurer_name: str
    coverage_type: str
    coverage_start: date
    coverage_end: date
    premium_amount: Decimal | None
    currency: str
    contract_id: uuid.UUID | None


class InsuranceExpiringOut(InsuranceOut):
    validity: Literal["EXPIRING", "EXPIRED"]


class ReconciliationSummaryOut(BaseModel):
    orphan_count: int
    missing_count: int
    consistent: bool


class ContractDocumentOut(BaseModel):
    document_id: uuid.UUID
    original_filename: str
    sha256: str
    byte_size: int
    status: Literal["PENDING", "VERIFIED"]
    created_at: datetime


@router.get("/legal-contracts/{contract_id}/documents", response_model=list[ContractDocumentOut])
def list_contract_documents(contract_id: uuid.UUID, auth: ContractRead) -> list[ContractDocumentOut]:
    """Consultation des justificatifs déposés (états PENDING/VERIFIED exposés à l'UI)."""
    contract = auth.db.scalar(
        select(LegalContract).where(
            LegalContract.tenant_id == auth.tenant_id,
            LegalContract.contract_id == contract_id,
        )
    )
    if contract is None or not auth.scope.covers_site(contract.site_id):
        raise AppError("NOT_FOUND")
    rows = auth.db.execute(
        text(
            "SELECT document_id, original_filename, sha256, byte_size, status, created_at "
            "FROM legal_contract_document "
            "WHERE tenant_id = :tenant AND contract_id = :contract "
            "ORDER BY created_at, document_id"
        ),
        {"tenant": auth.tenant_id, "contract": contract_id},
    ).all()
    return [
        ContractDocumentOut(
            document_id=row.document_id,
            original_filename=row.original_filename,
            sha256=row.sha256,
            byte_size=row.byte_size,
            status=row.status,
            created_at=row.created_at,
        )
        for row in rows
    ]


@router.post("/legal-contracts/{contract_id}/documents/{document_id}/verify", status_code=200)
def verify_contract_document(
    contract_id: uuid.UUID, document_id: uuid.UUID, auth: ContractReview
) -> dict[str, str]:
    """Reverify private bytes before recording a document as VERIFIED."""
    # Hide foreign/missing documents before checking unavailable external services.
    exists = auth.db.scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM legal_contract_document "
            "WHERE tenant_id = :tenant AND contract_id = :contract "
            "AND document_id = :document AND status = 'PENDING')"
        ),
        {"tenant": auth.tenant_id, "contract": contract_id, "document": document_id},
    )
    if not exists:
        raise AppError("NOT_FOUND")
    settings = get_settings()
    if not settings.legal_malware_scan_enabled or not settings.legal_object_storage_enabled:
        raise AppError("SERVICE_BUSY")
    try:
        verified = verify_contract_pdf_usecase(
            auth.db,
            tenant_id=auth.tenant_id,
            contract_id=contract_id,
            document_id=document_id,
            actor_user_id=auth.user_id,
            review_permission_granted=True,
            tenant_wide=auth.scope.tenant_wide,
            accessible_site_ids=frozenset(auth.scope.site_ids),
            scanner=build_contract_malware_scanner(settings),
            store=build_private_contract_store(settings),
        )
        if not verified:
            auth.db.rollback()
            raise AppError("NOT_FOUND")
        auth.db.commit()
    except (OSError, RuntimeError, ValueError):
        auth.db.rollback()
        raise AppError("SERVICE_BUSY") from None
    return {"document_id": str(document_id), "status": "VERIFIED"}


@router.get("/legal-contracts/storage-reconciliation", response_model=ReconciliationSummaryOut)
def get_contract_storage_reconciliation(auth: ContractReview) -> ReconciliationSummaryOut:
    """Tenant-wide reviewers only; expose counts, not private object keys."""
    if not auth.scope.tenant_wide:
        raise AppError("NOT_FOUND")
    try:
        store = build_private_contract_store(get_settings())
        summary = summarize_tenant_contract_storage(
            authenticated_tenant_id=auth.tenant_id,
            s3_client=store.client,
            bucket=store.bucket,
            db=auth.db,
        )
    except (OSError, RuntimeError, ValueError):
        raise AppError("SERVICE_BUSY") from None
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        actor_user_id=auth.user_id,
        action="legal.contract.storage_reconciliation.read",
        entity_type="legal_contract_document",
        after={
            "orphan_count": summary.orphan_count,
            "missing_count": summary.missing_count,
            "consistent": summary.consistent,
        },
    )
    auth.db.commit()
    return ReconciliationSummaryOut(
        orphan_count=summary.orphan_count,
        missing_count=summary.missing_count,
        consistent=summary.consistent,
    )


@router.get("/legal-contracts", response_model=Page[ContractOut])
def list_contracts(
    auth: ContractRead, page: Pagination, site_id: uuid.UUID | None = None
) -> Page[ContractOut]:
    if site_id is not None and not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    query = select(LegalContract).where(LegalContract.tenant_id == auth.tenant_id)
    if not auth.scope.tenant_wide:
        query = query.where(LegalContract.site_id.in_(auth.scope.site_ids))
    if site_id is not None:
        query = query.where(LegalContract.site_id == site_id)
    total = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.scalars(
        query.order_by(LegalContract.contract_id.desc()).offset(page.offset).limit(page.page_size)
    ).all()
    return Page(
        items=[ContractOut.model_validate(row, from_attributes=True) for row in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.get("/insurance-policies", response_model=Page[InsuranceOut])
def list_insurance(
    auth: InsuranceRead, page: Pagination, site_id: uuid.UUID | None = None
) -> Page[InsuranceOut]:
    if site_id is not None and not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    query = select(InsurancePolicy).where(InsurancePolicy.tenant_id == auth.tenant_id)
    if not auth.scope.tenant_wide:
        query = query.where(InsurancePolicy.site_id.in_(auth.scope.site_ids))
    if site_id is not None:
        query = query.where(InsurancePolicy.site_id == site_id)
    total = auth.db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = auth.db.scalars(
        query.order_by(InsurancePolicy.insurance_policy_id.desc()).offset(page.offset).limit(page.page_size)
    ).all()
    return Page(
        items=[InsuranceOut.model_validate(row, from_attributes=True) for row in rows],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.get("/insurance-policies/expiring", response_model=list[InsuranceExpiringOut])
def expiring_insurance(
    auth: InsuranceRead,
    within_days: Annotated[int, Query(ge=0, le=365)] = 45,
    site_id: uuid.UUID | None = None,
) -> list[InsuranceExpiringOut]:
    """Polices échues ou arrivant à échéance dans l'horizon (règles pures de insurance_rules)."""
    if site_id is not None and not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")
    today = auth.clock.now().date()
    horizon = today + timedelta(days=within_days + 1)
    query = select(InsurancePolicy).where(
        InsurancePolicy.tenant_id == auth.tenant_id,
        InsurancePolicy.coverage_end <= horizon,
    )
    if not auth.scope.tenant_wide:
        query = query.where(InsurancePolicy.site_id.in_(auth.scope.site_ids))
    if site_id is not None:
        query = query.where(InsurancePolicy.site_id == site_id)
    rows = auth.db.scalars(query.order_by(InsurancePolicy.coverage_end).limit(500)).all()
    expirantes: list[InsuranceExpiringOut] = []
    for row in rows:
        validity = coverage_status(row.coverage_start, row.coverage_end, today, warning_days=within_days)
        if validity in (CoverageStatus.EXPIRING, CoverageStatus.EXPIRED):
            item = InsuranceOut.model_validate(row, from_attributes=True).model_dump()
            expirantes.append(InsuranceExpiringOut(**item, validity=validity.value))
    return expirantes


def _require_site_in_scope(auth: Authorized, site_id: uuid.UUID) -> None:
    """Site du corps : existant dans le tenant ET couvert par la portée, sinon 404 indiscernable.

    Sans la recherche explicite, un rôle de portée TENANT qui envoyait le site d'un autre tenant
    (ou un UUID inexistant) n'était arrêté que par la clé étrangère composite : 409 CONFLICT au
    lieu du 404 documenté (P10-A, MATRICE_RBAC §1.1.6).
    """
    exists = auth.db.scalar(
        select(Site.site_id).where(Site.tenant_id == auth.tenant_id, Site.site_id == site_id)
    )
    if exists is None or not auth.scope.covers_site(site_id):
        raise AppError("NOT_FOUND")


@router.post("/legal-contracts", response_model=ContractOut, status_code=status.HTTP_201_CREATED)
def create_contract_draft(body: ContractDraftInput, auth: ContractCreate) -> ContractOut:
    """Create a draft only; signing and activation require separate workflows."""
    _require_site_in_scope(auth, body.site_id)
    if body.subcontractor_id is not None:
        # Nouveau rattachement : sous-traitant actif du tenant (inconnu et étranger sont indiscernables).
        status_of = subcontractor_status(auth.db, body.subcontractor_id)
        if status_of is None:
            raise AppError("REFERENCE_NOT_FOUND", details=[{"field": "subcontractor_id"}])
        if status_of != "ACTIVE":
            raise AppError("VALIDATION_ERROR", details=[{"field": "subcontractor_id", "type": "not_active"}])
    contract = LegalContract(
        tenant_id=auth.tenant_id,
        site_id=body.site_id,
        reference=body.reference,
        title=body.title,
        contract_type=body.contract_type,
        counterparty_name=body.counterparty_name,
        status="DRAFT",
        document_sha256=body.document_sha256,
        subcontractor_id=body.subcontractor_id,
        created_by=auth.user_id,
    )
    auth.db.add(contract)
    try:
        auth.db.flush()
    except IntegrityError:
        auth.db.rollback()
        raise AppError("CONFLICT") from None
    result = ContractOut.model_validate(contract, from_attributes=True)
    record_write(
        auth,
        "legal.contract.create",
        "legal_contract",
        contract.contract_id,
        site_id=contract.site_id,
        after={"reference": contract.reference, "contract_type": contract.contract_type, "status": "DRAFT"},
    )
    auth.db.commit()
    return result


@router.post("/insurance-policies", response_model=InsuranceOut, status_code=status.HTTP_201_CREATED)
def create_insurance_policy(body: InsurancePolicyInput, auth: InsuranceCreate) -> InsuranceOut:
    _require_site_in_scope(auth, body.site_id)
    if body.contract_id is not None:
        linked = auth.db.scalar(
            select(LegalContract.contract_id).where(
                LegalContract.tenant_id == auth.tenant_id,
                LegalContract.contract_id == body.contract_id,
                LegalContract.site_id == body.site_id,
            )
        )
        if linked is None:
            raise AppError("NOT_FOUND")
    policy = InsurancePolicy(
        tenant_id=auth.tenant_id,
        site_id=body.site_id,
        policy_number=body.policy_number,
        insurer_name=body.insurer_name,
        coverage_type=body.coverage_type,
        coverage_start=body.coverage_start,
        coverage_end=body.coverage_end,
        premium_amount=body.premium_amount,
        currency=body.currency,
        contract_id=body.contract_id,
        created_by=auth.user_id,
    )
    auth.db.add(policy)
    try:
        auth.db.flush()
    except IntegrityError:
        auth.db.rollback()
        raise AppError("CONFLICT") from None
    result = InsuranceOut.model_validate(policy, from_attributes=True)
    record_write(
        auth,
        "legal.insurance.create",
        "insurance_policy",
        policy.insurance_policy_id,
        site_id=policy.site_id,
        after={
            "coverage_type": policy.coverage_type,
            "coverage_start": policy.coverage_start.isoformat(),
            "coverage_end": policy.coverage_end.isoformat(),
        },
    )
    auth.db.commit()
    return result


@router.post("/legal-contracts/{contract_id}/documents/preflight")
def preflight_contract_document(contract_id: uuid.UUID, auth: ContractCreate) -> dict[str, bool]:
    """Authorize a future upload without accepting, scanning or storing bytes."""
    contract = auth.db.scalar(
        select(LegalContract).where(
            LegalContract.tenant_id == auth.tenant_id,
            LegalContract.contract_id == contract_id,
        )
    )
    if contract is None or not auth.scope.covers_site(contract.site_id):
        raise AppError("NOT_FOUND")
    context = DocumentUploadContext(
        authenticated_tenant_id=auth.tenant_id,
        contract_tenant_id=contract.tenant_id,
        contract_site_id=contract.site_id,
        accessible_site_ids=frozenset(auth.scope.site_ids),
        tenant_wide=auth.scope.tenant_wide,
        contract_status=contract.status,
    )
    if not contract_document_upload_allowed(context):
        raise AppError("CONFLICT")
    return {"allowed": True}


@router.post("/legal-contracts/{contract_id}/documents", status_code=201)
async def upload_contract_document(
    contract_id: uuid.UUID,
    request: Request,
    auth: ContractCreate,
    filename: Annotated[str | None, Header(alias="X-Filename")] = None,
) -> dict[str, str]:
    """Store scanned PDF metadata as PENDING; never certify a document automatically."""

    def check(current: Authorized, *, lock: bool = False) -> tuple[LegalContract, DocumentUploadContext, str]:
        query = select(LegalContract).where(
            LegalContract.tenant_id == current.tenant_id, LegalContract.contract_id == contract_id
        )
        contract = current.db.scalar(query.with_for_update() if lock else query)
        if contract is None or not current.scope.covers_site(contract.site_id):
            raise AppError("NOT_FOUND")
        context = DocumentUploadContext(
            authenticated_tenant_id=current.tenant_id,
            contract_tenant_id=contract.tenant_id,
            contract_site_id=contract.site_id,
            accessible_site_ids=frozenset(current.scope.site_ids),
            tenant_wide=current.scope.tenant_wide,
            contract_status=contract.status,
        )
        if not contract_document_upload_allowed(context):
            raise AppError("CONFLICT")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/pdf":
            raise AppError("VALIDATION_ERROR")
        try:
            name = validate_contract_document_filename(filename or "")
        except ValueError:
            raise AppError("VALIDATION_ERROR") from None
        return contract, context, name

    def persist(current: Authorized, payload: bytes) -> dict[str, str]:
        contract, context, name = check(current, lock=True)
        settings = get_settings()
        if not settings.legal_malware_scan_enabled or not settings.legal_object_storage_enabled:
            raise AppError("SERVICE_BUSY")
        try:
            document = ingest_authorized_contract_pdf(
                context=context,
                contract_id=contract_id,
                payload=payload,
                scanner=build_contract_malware_scanner(settings),
                store=build_private_contract_store(settings),
            )
        except ValueError:
            raise AppError("VALIDATION_ERROR") from None
        except (OSError, RuntimeError):
            raise AppError("SERVICE_BUSY") from None
        document_id = record_pending_contract_document(
            current.db,
            tenant_id=current.tenant_id,
            contract_id=contract_id,
            actor_id=current.user_id,
            original_filename=name,
            document=document,
        )
        record(
            current.db,
            tenant_id=current.tenant_id,
            site_id=contract.site_id,
            action="legal.contract.document.upload",
            entity_type="legal_contract_document",
            entity_id=document_id,
            actor_user_id=current.user_id,
            before=None,
            after={"status": "PENDING"},
            changed_fields=["status"],
        )
        current.db.commit()
        return {"document_id": str(document_id), "status": "PENDING"}

    return await receive_upload(auth, request, max_bytes=MAX_PDF_BYTES, check=check, persist=persist)


@router.post("/legal-contracts/{contract_id}/submit", response_model=ContractOut)
def submit_contract(contract_id: uuid.UUID, auth: ContractSubmit) -> ContractOut:
    """Atomically submit a document-backed draft without approving or signing."""
    contract = auth.db.scalar(
        select(LegalContract).where(
            LegalContract.tenant_id == auth.tenant_id,
            LegalContract.contract_id == contract_id,
        )
    )
    if contract is None or not auth.scope.covers_site(contract.site_id):
        raise AppError("NOT_FOUND")
    if contract.status != "DRAFT" or contract.document_sha256 is None:
        raise AppError("CONFLICT")
    # Fail closed until the private upload, scan and verification workflow exists.
    # A caller-supplied digest alone is never evidence of stored, safe bytes.
    evidence = auth.db.scalar(
        text(
            "SELECT EXISTS (SELECT 1 FROM legal_contract_document "
            "WHERE tenant_id = :tenant AND contract_id = :contract_id "
            "AND sha256 = :sha AND status = 'VERIFIED' "
            "AND stored_object_verified = true AND malware_scan_passed = true)"
        ),
        {"tenant": auth.tenant_id, "contract_id": contract_id, "sha": contract.document_sha256},
    )
    if not evidence:
        raise AppError("CONFLICT")
    updated = auth.db.execute(
        text(
            "UPDATE legal_contract SET status = 'PENDING_REVIEW', submitted_at = now() "
            "WHERE tenant_id = :tenant AND contract_id = :contract_id "
            "AND status = 'DRAFT' AND document_sha256 IS NOT NULL "
            "RETURNING contract_id"
        ),
        {"tenant": auth.tenant_id, "contract_id": contract_id},
    ).first()
    if updated is None:
        auth.db.rollback()
        raise AppError("CONFLICT")
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        site_id=contract.site_id,
        action="legal.contract.submit",
        entity_type="legal_contract",
        entity_id=contract_id,
        actor_user_id=auth.user_id,
        before={"status": "DRAFT"},
        after={"status": "PENDING_REVIEW"},
        changed_fields=["status", "submitted_at"],
    )
    auth.db.refresh(contract)
    result = ContractOut.model_validate(contract, from_attributes=True)
    auth.db.commit()
    return result


class ContractDecisionIn(BaseModel):
    action: str
    note: str = Field(min_length=1, max_length=500)


@router.post("/legal-contracts/{contract_id}/decision", response_model=ContractOut)
def decide_contract(
    contract_id: uuid.UUID, auth: ContractReview, body: ContractDecisionIn | None = None
) -> ContractOut:
    """Approve or reject a submitted contract; never act as an electronic signature."""
    contract = auth.db.scalar(
        select(LegalContract).where(
            LegalContract.tenant_id == auth.tenant_id,
            LegalContract.contract_id == contract_id,
        )
    )
    if contract is None or not auth.scope.covers_site(contract.site_id):
        raise AppError("NOT_FOUND")
    if body is None or body.action not in {"APPROVE", "REJECT"} or not body.note.strip():
        raise AppError("VALIDATION_ERROR")
    if contract.created_by == auth.user_id or contract.status != "PENDING_REVIEW":
        raise AppError("CONFLICT")
    target = "APPROVED" if body.action == "APPROVE" else "REJECTED"
    changed = auth.db.execute(
        text(
            "UPDATE legal_contract SET status = :target, reviewed_by = :actor, "
            "reviewed_at = now(), review_note = :note "
            "WHERE tenant_id = :tenant AND contract_id = :contract_id "
            "AND status = 'PENDING_REVIEW' AND created_by <> :actor "
            "AND document_sha256 IS NOT NULL RETURNING contract_id"
        ),
        {
            "target": target,
            "actor": auth.user_id,
            "note": body.note.strip(),
            "tenant": auth.tenant_id,
            "contract_id": contract_id,
        },
    ).first()
    if changed is None:
        auth.db.rollback()
        raise AppError("CONFLICT")
    record(
        auth.db,
        tenant_id=auth.tenant_id,
        site_id=contract.site_id,
        action="legal.contract.review",
        entity_type="legal_contract",
        entity_id=contract_id,
        actor_user_id=auth.user_id,
        before={"status": "PENDING_REVIEW"},
        after={"status": target},
        changed_fields=["status", "reviewed_by", "reviewed_at", "review_note"],
    )
    auth.db.refresh(contract)
    result = ContractOut.model_validate(contract, from_attributes=True)
    auth.db.commit()
    return result
