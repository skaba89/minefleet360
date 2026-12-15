"""Lot « contrats » du générateur DEMO : un contrat de transport et un tarif à la tonne par site.

Sans contrat, les missions DEMO n'ont aucun revenu et la marge affichée est fortement négative.

Exception documentée à la règle « tout passe par les services » : l'application n'approuve un contrat qu'avec
un PDF stocké et analysé par l'antivirus, services absents d'une instance de démonstration. Le contrat est
créé par le service, puis son approbation est SIMULÉE ici, et seulement pour une société marquée `is_demo` :
- aucun document n'est enregistré et aucune analyse n'est prétendue (`legal_contract_document` reste vide) ;
- l'empreinte exigée par la base est celle du texte fictif `_placeholder`, pas celle d'un document ;
- la simulation est écrite dans le titre, la note de revue et un événement d'audit distinct ;
- deux verrous indépendants : la société doit être `is_demo` ET la base doit être une base de démonstration
  dédiée hors production (`ensure_demo_database`), même pour un appel direct au service ;
- quatre yeux comme dans le circuit réel : le compte qui approuve n'est pas celui qui a créé le brouillon.

Tarifs : HYPOTHÈSES FICTIVES de démonstration (catalog.SiteSpec), à remplacer par ceux d'un vrai client.
"""

import hashlib
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import text

from app.audit.contracts import record
from app.core.config import get_settings
from app.demo.guards import DemoRefused, ensure_demo_database
from app.demo.runtime import as_actor, route
from app.finance import router as finance_router
from app.legal import router as legal_router
from app.legal.schemas import ContractDraftInput
from app.organization.models import Tenant

if TYPE_CHECKING:
    from datetime import datetime

    from app.demo.catalog import TenantSpec
    from app.demo.generator import DemoReport
    from app.seed import _Actor

SIMULATED_NOTE = "Approbation simulée (démonstration) : aucun document, aucune signature."


def _placeholder(reference: str) -> str:
    return hashlib.sha256(
        f"{reference} : contrat fictif de démonstration, sans document".encode()
    ).hexdigest()


def simulate_approval(reviewer: "_Actor", contract_id: uuid.UUID) -> None:
    """Passe un brouillon DEMO à « approuvé » sans document. Refusé pour toute société non DEMO, dans une base
    qui porte une société réelle, et en production."""
    ensure_demo_database(get_settings())
    with as_actor(reviewer, "legal.contract.review") as auth:
        tenant = auth.db.get(Tenant, auth.tenant_id)
        if tenant is None or not tenant.is_demo:
            raise DemoRefused("approbation simulée refusée : société non DEMO")
        now = auth.clock.now()
        site_id = auth.db.scalar(
            text(
                "UPDATE legal_contract SET status = 'APPROVED', submitted_at = :now, reviewed_at = :now, "
                "reviewed_by = :actor, review_note = :note "
                "WHERE tenant_id = :tenant AND contract_id = :contract AND status = 'DRAFT' "
                "AND created_by <> :actor RETURNING site_id"
            ),
            {
                "now": now,
                "actor": auth.user_id,
                "note": SIMULATED_NOTE,
                "tenant": auth.tenant_id,
                "contract": contract_id,
            },
        )
        if site_id is None:
            raise DemoRefused(
                "approbation simulée refusée : contrat absent, déjà traité ou créé par ce même compte"
            )
        record(
            auth.db,
            tenant_id=auth.tenant_id,
            site_id=site_id,
            actor_user_id=auth.user_id,
            action="demo.contract.simulate_approval",
            entity_type="legal_contract",
            entity_id=contract_id,
            reason=SIMULATED_NOTE,
            before={"status": "DRAFT"},
            after={"status": "APPROVED", "simulated": True},
        )
        auth.db.commit()


class ContractsMixin:
    """Méthodes ajoutées au constructeur de société DEMO (attributs fournis par _TenantBuilder)."""

    if TYPE_CHECKING:
        spec: TenantSpec
        start: datetime
        report: DemoReport
        site_ids: dict[str, uuid.UUID]

        def actor(self, role: str, site: str | None = None) -> _Actor: ...

    contracts: dict[str, uuid.UUID]

    def contracts_setup(self) -> None:
        """Aucun tirage aléatoire ici : les noms et valeurs des autres objets DEMO restent inchangés."""
        self.contracts = {}
        for site in self.spec.sites:
            reference = f"DEMO-CT-{site.code}"
            goods = self.spec.material[1].lower()
            contract = route(
                self.actor("OPS_MANAGER"),
                "legal.contract.create",
                legal_router.create_contract_draft,
                ContractDraftInput(
                    site_id=self.site_ids[site.code],
                    reference=reference,
                    title=f"Transport de {goods} (contrat fictif, approbation simulée)",
                    contract_type="TRANSPORT",
                    counterparty_name="DEMO — Client fictif",
                    document_sha256=_placeholder(reference),
                ),
            )
            simulate_approval(self.actor("DIRECTION"), contract.contract_id)
            route(
                self.actor("FINANCE"),
                "finance.tariff.manage",
                finance_router.create_tariff,
                finance_router.TariffIn(
                    contract_id=contract.contract_id,
                    basis="TONNE",
                    unit_price=Decimal(site.tonne_price_gnf),
                    currency="GNF",
                    valid_from=self.start.date() - timedelta(days=30),
                    note="Tarif fictif de démonstration",
                ),
            )
            self.contracts[site.code] = contract.contract_id
            self.report.add("contracts")
