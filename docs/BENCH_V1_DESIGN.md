# Stage 6.3 design: bench-v1, a new frozen benchmark

**Status:** built and frozen (2026-10-28, ADR-0040); **test split run once and spent (2026-10-29,
ADR-0044).** Dev baseline: 105 of 213 accepted, 0 accepted
wrong, micro F1 0.949 (`eval/baselines/bench-v1-dev.md`). Test: once, at the end of Phase 6.
The dev split has 190 files (213 documents), the test split 210 (with the 20 held-out layouts).

## Why a new benchmark

bench-v0 (Phase 1) has two problems now:
1. **Its test split is spent.** It was run once on 2026-10-27 (ADR-0037). Running it again after
   more changes would let us tune on it without meaning to, and its numbers would stop being
   honest.
2. **It no longer covers what DocuMind does.** It has invoices, invoice scans and receipt photos,
   one page each. Since then the system also handles credit notes, delivery notes, documents over
   several pages, files holding several documents, look-alikes that must never be accepted, and
   hostile text layers. None of that is in bench-v0.

A benchmark is a fixed exam. We **build it and freeze it before** tuning anything on it, look only
at its **dev** half while working, and open the **test** half **once**, at the end.

## What goes in (per split)

The same recipe for dev and test, with different seeds (dev 40000+, test 80000+; no seed used in
any experiment so far).

| Group | Files | Documents | What it tests |
|---|---|---|---|
| Invoices, text PDF | 25 | 25 | the easy path stays perfect |
| Invoices, scans (4 kinds of damage, as bench-v0) | 25 | 25 | OCR |
| Invoices, unseen layout (E06 generator) | 10 | 10 | a layout the rules were not written for |
| Receipt photos (clear, far, folded, upside down) | 25 | 25 | the photo path |
| Credit notes, text (4 ways of printing a credit) | 20 | 20 | 6.2 |
| Credit notes, scans | 10 | 10 | 6.2 with OCR |
| Delivery notes, text (with and without total quantity) | 20 | 20 | 6.2 |
| Delivery notes, scans | 10 | 10 | 6.2 with OCR |
| Long invoices, 2-3 pages (text; a few scanned) | 15 | 15 | 6.1 |
| Batches of 2-4 documents, mixed types | 10 | about 30 | 6.1 splitting |
| Look-alikes (quotation, PO, statement, pro forma, debit note) | 10 | 10 | must **never** be accepted |
| Hostile text layers (E26 kinds) | 10 | 10 | must never be accepted wrong |
| **Test only: held-out layouts** | 20 | 20 | see below |
| **Total** | **about 210** | **about 230** | |

**Held-out layouts (test split only).** Every generator so far was written next to the rules that
read it, so the rules "know" those layouts. I would write a second, different layout for invoices,
credit notes and delivery notes (other label words, other column order, a two-column header, the
total on the left...) **now, before freezing, without running them through the pipeline**. They
go only into test. The gap between their score and the familiar layouts' score is the most honest
number we can get without real documents: how much of our accuracy is the rules knowing the
generator.

**Real documents:** none for now (your answer). The manifest format keeps a `license` and
`source` per file, so a later `bench-v1-real` manifest can be added without touching the frozen
synthetic one.

## Gold labels (truth), version 1

One gold file per input file, now a list of documents:

```json
{"documents": [
  {"pages": [1, 2], "kind": "invoice",
   "fields": {"document_number": "INV-2026-0042", "total": "1234.56", ...},
   "line_items": [{"description": "...", "quantity": 2, "amount": "10.00"}]}
]}
```

`kind` is the type the router must find (`other` for look-alikes). Delivery notes list each row's
quantity. bench-v0's one-document gold files still read as a list of one.

## What the harness gains

- **Several documents per file**: `process_all`, results matched to gold documents by page range.
  A result that matches no real document (a wrong split) counts, and if accepted it is an
  accepted error.
- **The new fields** (original invoice number, order reference, delivery address, total quantity)
  and **delivery quantities** row by row.
- **Routing** as a confusion table (gold type x routed type).
- **The safety number, widened:** accepted with a wrong field, **or** a wrong type, a wrong split,
  or a wrong delivered quantity. Plus: look-alikes and hostile files accepted at all.
- **Per group** and **per type** tables, and familiar vs held-out layouts side by side.
- Field confidence (ECE, AUROC, the 0.925 threshold) as today.

## Why these sizes

With 0 errors among n accepted documents, the "rule of three" says the true error rate is below
3/n (95%). bench-v0-test accepted 20, so its bound was 15%: weak. bench-v1 test should accept about
110 documents, **a bound near 3%**. More would need far more OCR time: one full run is estimated
at **40-60 minutes** on this laptop (about 90 OCR'd files at 25-30 s each).

## Procedure

1. Build the generators (including the held-out layouts) and `scripts/make_bench_v1.py`. Files go
   to `var/bench-v1/` (never committed); manifests to `eval/manifests/`. Deterministic: building
   twice gives the same bytes.
2. **Freeze:** the test manifest's sha256 goes into `eval/manifests/FROZEN`; the harness refuses
   the test split without `--final` and logs every final run (as for bench-v0).
3. Extend the harness and its tests (unit tests on small made-up manifests, not on bench-v1).
4. **Run dev once** as the new baseline (`eval/baselines/bench-v1-dev`), and report it as it comes.
5. The test split runs **once, at the end of Phase 6** (after deployment and security, which
   should not change extraction: if they did, that run would catch it).

## Decisions for you

1. The composition above, or changes (more of some group, fewer of another).
2. **Held-out layouts in test only:** yes (recommended), or no.
3. **When to run test:** at the end of Phase 6 (recommended), or right after 6.3.
