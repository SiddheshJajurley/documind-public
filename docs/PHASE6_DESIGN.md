# Phase 6 design: more documents, more pages, deployment

**Status:** in progress. **6.0 and 6.1 done (2026-10-27, ADR-0038):** every page read, files split
into documents; E30: 41/41 files split right, 508/508 fields, 0 accepted wrong. Deployment target:
this laptop (your decision); no real documents yet. **6.2 done (ADR-0039):** credit and delivery
notes are types of their own; E31: 126/126 routed right, 773 fields right, 0 accepted wrong.
**6.3 done (ADR-0040):** bench-v1 built and frozen; dev baseline 0 accepted wrong of 105, micro
F1 0.949. **6.4 done (ADR-0042):** accounts, HTTPS through Caddy, the `documind-prod` stack, nightly
backups; 17/17 checks. **6.5 done (ADR-0043):** threat model, pip-audit + Trivy, SBOM, licence and model checks, pinned
images. **Phase 6 closed (2026-10-29, ADR-0044):** bench-v1 test run once: 0 of 99 accepted wrong (bound
3.0%), micro F1 0.928; held-out layouts F1 0.696, all sent to review. Phase 5 (GPU fine-tuning) is moved to after
this phase (your decision: the RTX 4060 is not in this laptop yet).

## First: a safety gap found while preparing this design

DocuMind reads **only page 1** of a PDF. A test today: one PDF with two invoices
(INV-2023-1217 for 15,360.48 and INV-2024-6966 for 5,964.35) was **accepted** with the first invoice
only; the second was silently dropped. The output says `pages_ignored: 1`, but nothing turns that
into a review.

**Proposed immediate fix (stage 6.0, minutes):** any PDF with more than one page goes to review
(`pages_not_read`) until stage 6.1 reads them. No silent loss, at the cost of reviewing multi-page
PDFs for now.

## The stages, in the order I recommend

| Order | Stage | What it does, simply |
|---|---|---|
| 0 | **6.0 Multi-page guard** | The fix above, today |
| 1 | **6.1 Every page, and splitting** | Read all pages; decide where one document ends and the next begins; a PDF can produce several results |
| 2 | **6.2 Credit notes and delivery notes** | Today they are routed `other` and always reviewed; make them real document types with their own fields and rules |
| 3 | **6.3 A new benchmark, bench-v1** | bench-v0's test split is spent (ADR-0037); a new frozen set with multi-page PDFs and the new types, run once at the end |
| 4 | **6.4 Deployment** | Accounts and roles, HTTPS, a production Compose file, scheduled backups |
| 5 | **6.5 Security basics** | Threat model, dependency vulnerability scan, software bill of materials |
| later | 6.6 Purchase-order matching, other languages, handwriting flags | Only if you need them (see the end) |

## 6.1 Every page, and splitting multi-document PDFs

**Today:** page 1 only. **Two different cases hide behind "more than one page":**
- **one document over several pages** (a long invoice: items on pages 1-2, totals on page 2);
- **several documents in one file** (a scanner batch: three invoices, one PDF).

**How:**
1. **Read every page** (limit: 20 pages, then `too_many_pages` → review), through the same sandbox,
   size guard, text-layer trust check and OCR as page 1 today.
2. **Decide boundaries page by page**, from signals already computed:
   - a new title at the top ("INVOICE", "CREDIT NOTE") and a document number different from the
     previous page's: **new document**;
   - "Page 2 of 3", "continued", no title, the same number repeated, or items without a total yet:
     **same document**;
   - unclear: **review** (`document_boundary_uncertain`), never a guess.
3. **One document over several pages:** its fields come from all its pages (the total from the last
   page, the header from the first), items concatenated, the same rules over the whole.
4. **Several documents:** each becomes its own extraction (its page range recorded), reviewed and
   accepted on its own. The review page gets a page selector.

**Data:** extractions gain `page_from`, `page_to` and an index within the file (migration 0004); the
API lists the documents found in a file. The schemas move to **2.0.0**: one result now describes a
page range, a breaking change by ADR-0013.

**Measured by:** generated multi-page invoices (2-3 pages) and batch PDFs (2-5 documents, mixed
types): boundary accuracy, field F1, and **no accepted document with a field from another document**.

## 6.2 Credit notes and delivery notes

**Today:** the router calls them `other` (E28) and they are always reviewed. Making them real types:

| | Credit note | Delivery note |
|---|---|---|
| Schema | `credit_note/1.0.0` | `delivery_note/1.0.0` |
| Key fields | supplier, credit note number, date, **original invoice number**, subtotal, tax, total (a refund) | supplier, delivery number, date, **order/PO reference**, delivery address, items with **quantities** |
| Rules | the same arithmetic as invoices; a total printed negative or as a refund is read as a positive credit, with its sign recorded | items have quantities; amounts are usually absent (not required) |
| New check | the original invoice number looks like an invoice number | quantity per row is a positive whole number |

Quotations, purchase orders, statements and pro forma invoices stay `other` (reviewed), unless you
want one of them as a type too.

**Measured by:** new generators for both types, through the same benchmark harness.

## 6.3 bench-v1

A new benchmark, built and frozen **before** the stages it measures are tuned: invoices, receipts,
credit notes, delivery notes, multi-page invoices and batch PDFs; dev and test splits; the test split
run **once**, at the end of Phase 6. Real documents would make it far more meaningful: if you have
some you are allowed to use (your own receipts, sample invoices with permission), this is where they
go.

## 6.4 Deployment

**Target:** one Linux machine (a small VM or this laptop) running the Compose stack, reachable over
HTTPS, used by a few named reviewers.

- **Accounts and roles** (replacing typed names and the single API key): users with passwords
  (Argon2-hashed), sessions with secure cookies, roles `reviewer` (review, approve, reject) and
  `admin` (also delete, reprocess, manage users). The audit records the account, not a typed name.
- **HTTPS and limits:** Caddy as a reverse proxy in front of the API: automatic TLS (Let's Encrypt
  on a real domain, a local certificate otherwise), the upload size limit at the edge, security
  headers. The API itself stays on the internal network.
- **`compose.prod.yaml`:** secrets from a `.env` file (never in the image), no ports except Caddy's,
  restart policies, memory caps, log rotation.
- **Scheduled backups:** the verified procedure (runbook) run nightly by a small container, with
  retention (7 daily, 4 weekly) and an optional copy off the machine.
- **Verified:** brought up from scratch on this laptop with the production file: HTTPS works, a
  login is required, a review is recorded under the account, a backup appears.

## 6.5 Security basics

- **Threat model** (one page): who could attack what (an uploaded file, a reviewer's browser, the
  network, a stolen backup), and what stops it (sandbox, size guard, text-layer check, auth, TLS,
  redacted logs) or what is still open.
- **Dependency vulnerability scan** (`pip-audit` against the locked versions) as a check, and a
  **software bill of materials** (CycloneDX) generated from the lock file.
- Container images: non-root (already), read-only file systems where possible.

## 6.6 Not proposed now (tell me if you need any)

- **Purchase-order matching** (an invoice against its PO: quantities, prices): needs a store of
  POs, which DocuMind does not have. Useful only if you have POs to match.
- **Other languages** (German, French labels and dates): needs label lists and test documents per
  language.
- **Handwriting:** flagging handwritten marks (not reading them).

## What I need from you

1. Go-ahead for **6.0 now** (the multi-page guard).
2. The order above, or a different one.
3. **Deployment target:** this laptop only (production-like, local certificate) for now, or a VM /
   domain you have.
4. Whether any **real documents** can go into bench-v1.
