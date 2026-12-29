# ADR-0027: The document number is a required field

- **Status:** Accepted (your decision, 2026-10-22)
- **Date:** 2026-10-22

## Context

- **Before:** only total and date were required. A missing or conflicting document number did
  not stop a document from being accepted.
- **What bench-v0 dev showed:** after ADR-0026, scan inv-scan-1013 was still accepted. Its
  "Invoice No:" label was read as "Invotee No:", so no number was found. Nothing wrong was
  claimed, but the accepted record had no number.
- **Why it matters:** the number is what duplicate detection and payment matching use, so a
  record without one is not usable downstream.

## Decision

- **Required fields by default:** total, date and **document number**
  (`ExtractionSettings.required`, used by both the field review and rule R-REQ-001).
- **Effect:** a missing or conflicting document number sends the document to review, with the
  reason `required_field_missing` (or `field_conflict`).
- **Per deployment:** the list stays a setting, so a deployment for till receipts that print
  no number can drop it.

**Fixed along the way:** R-REQ-001 used to blame *every* required field when any one was missing
(a missing number flagged the total too). It now names only the absent fields.

## Consequences

- A document can now be accepted only with a number. Combined with ADR-0026 (numbers read by OCR
  are always reviewed), **only text-layer PDFs are accepted automatically** until a per-supplier
  number check exists. The rerun baseline is in `docs/PHASE1_COMPLETION_DESIGN.md`.
- Receipts without any printed number always go to review under the default list.
