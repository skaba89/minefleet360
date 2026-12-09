# P11 — MineFleet / Kora integration

Status: NOT_RUN. Proposed contract, not a connected ERP.

Export only authorized tenant/site records with stable source identifiers, period, currency,
amount as decimal string, completeness status and source revision. Do not mix currencies,
infer missing costs as zero, or create accounting entries from partial or estimated totals.
Require an explicit mapping between companies, accounts and cost centers, with human approval.
Test replay, conflicting revisions, reversals, reconciliation and permission denial.
No credentials, automatic posting or external calls until the target contract is approved.
