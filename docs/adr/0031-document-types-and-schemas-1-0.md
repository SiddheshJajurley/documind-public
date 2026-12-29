# ADR-0031: Documents are routed by type, and the output follows versioned schemas 1.0

- **Status:** Accepted (your decision, 2026-10-26: "start Phase 3 in the recommended order")
- **Date:** 2026-10-26

## Context

- Every output was labelled `receipt/0.3.0`, invoices included, with no schema file a consumer
  could validate against.
- Nothing stopped a **quotation, purchase order or credit note** from being processed, and
  accepted, as an invoice: its "total" is not a payable amount.

## Decision

1. **Routing** (`extraction/doctype.py`, Stage 3.5): phrases with points (a title in the top 30% of
   the page; labels and wording such as "Invoice No", "Due date", "Paid by card") decide
   `invoice` or `receipt`; a look-alike title ("QUOTATION", "PRO FORMA INVOICE"...) decides
   `other`; too little signal is `unknown`. `other` and `unknown` always go to review
   (`document_type_other:<title>`, `document_type_unknown`).
2. **Schemas 1.0** (`documind/schemas.py`, snapshots in `schemas/`, Stage 3.1):
   `invoice/1.0.0`, `receipt/1.0.0` and `document/1.0.0` (for `other` and `unknown`), JSON Schema
   2020-12 over the full output. Beyond the shape, two contracts: an accepted invoice or receipt
   has a total, a date and a document number and no field under review; a `document/1.0.0` is
   never accepted. Money stays a decimal string, never a float.
3. Versioning as ADR-0013: adding an optional key is a minor version, anything else major.

## Consequences

- **E28:** 292 of 292 documents routed right; no look-alike routed as an invoice or receipt.
- Contract tests validate real outputs against their schema; a snapshot test fails when the
  schema changes without its JSON file being regenerated (`python -m documind.schemas`).
- Consumers can check `schema_id` and validate; the old `receipt/0.3.0` id is gone (nothing
  outside this repository used it).
- Unknown titles and wordings go to review: safe, but a recall cost on real documents.
