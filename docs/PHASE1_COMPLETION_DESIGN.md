# Finishing Phase 1: three more fields, the `process` command, evaluation harness v0

Phase 1 of the proposal is the first working end-to-end version. Three of its exit criteria
are still open:

| Stage | Exit criterion | Missing |
|---|---|---|
| 1.2 | `python -m documind process file.pdf` writes JSON; malformed files are rejected cleanly | the command |
| 1.4 | 8 header fields, each with a status and evidence, or explicitly `missing` | supplier name, due date, currency |
| 1.5 | Evaluation harness v0; bench-v0 dev manifest; `eval/baselines/bench-v0-dev.json` with confidence intervals | all three |

Stage 1.6 (API, database, worker) is a separate step and is not part of this one.

The 8 fields in the proposal and their names in the code:

| Proposal | Code | State |
|---|---|---|
| supplier name | `supplier_name` | new |
| invoice number | `document_number` | done |
| invoice date | `date` | done |
| due date | `due_date` | new |
| currency | `currency` | new |
| subtotal, tax, total | `subtotal`, `tax`, `total` | done |

`amount_paid` stays as a ninth field.

---

## 1. The three new fields

The one rule still holds: **a value comes from text on the page, or from a documented rule.
Never from a guess.**

### Due date (labelled, like the date)

- **Labels:** "due date", "payment due", "due by", "pay by". "Due date" moves out of the
  not-a-field list, where it only protected the invoice date. The longest-match rule still
  stops "due date" from being read as "date".
- **Parsing:** the same as the date, including the day/month order the document proves.
- **New rules:**
  - **R-DATE-002** (error): due date ≥ invoice date.
  - **R-DATE-003**: when the page prints payment terms "Net N", due date = date + N days. A
    pass *confirms* the due date, as arithmetic confirms money: it clears OCR doubt. A fail
    is reported, never corrected.
- **Never inferred.** A due date that is not printed is `missing`. "Net 30" alone does not
  create one: the terms might count from delivery, not from the invoice date.

### Currency (a document-level field)

- **Evidence:**
  - a currency code or symbol printed next to an amount ("Total EUR", "₹1,800");
  - a "Currency: INR" label.
- **Status:**
  - one currency found → `extracted`, with every place it was printed as evidence;
  - two different currencies (a USD invoice with an INR note) → `conflict`;
  - nothing printed → `missing`.
- **"$" alone stays unknown.** USD, CAD, AUD and SGD all use it, so the field is `missing`
  with the note `currency_symbol_ambiguous`. It is not picked from the user's location
  (FIN-14 stays as decided).

### Supplier name (no label, so a layout rule)

Invoices rarely print "Supplier:". The name is the prominent line in the header block. The
rule, in order:
1. **A label wins:** "supplier", "seller", "vendor", "sold by", "from" gives the rest of the line
   (or the line below).
2. **Otherwise, the header block:** lines in the top 30% of the page, above the first item, date
   or number line. On each line, only the text *before* any label counts ("Northwind Paper Co
   Invoice No: …" gives "Northwind Paper Co").
3. **Excluded:**
   - document titles ("INVOICE", "TAX INVOICE", "RECEIPT");
   - lines that start with a digit (addresses, "12 High Street");
   - lines with fewer than 2 letters.
4. **Chosen:** the tallest remaining text (the biggest font), and the topmost on a tie.

- **Status and confidence:** `extracted`, with the rule recorded (`label` or `header_block`).
  - **No rule can confirm a name** the way arithmetic confirms money. So OCR doubt on it
    (agreement < 0.75) always means review.
  - A name chosen by the layout rule carries the note `chosen_by_layout`.
- **Not required by default.** Missing or uncertain, it does not block a receipt.
- **Scoring:** exact after whitespace and case normalization. ANLS (similarity, 0 below 0.5)
  is reported alongside.

### What changes in the output

- The schema becomes `receipt/0.3.0`: three new fields, the same envelope.
- **Required fields** stay `total` and `date`, a deployment setting. Every field, including
  the new ones, has a status and evidence, or is `missing`. That is the 1.4 exit criterion,
  and a test checks it on every synthetic document.

---

## 2. `python -m documind process FILE`

```
python -m documind process invoice.pdf                 # JSON to stdout
python -m documind process receipt.jpg --out r.json     # JSON to a file
    --date-order DMY|MDY     the deployment's date order (default: none, so ambiguous dates are conflicts)
    --items-optional         line_items_required = False (ADR-0025)
    --no-reread              skip re-reading the item amounts (photos)
```

| Input | Path |
|---|---|
| PDF with a text layer | Text layer, exact, no OCR (ADR-0004) |
| PDF without a text layer (a scan) | Render at 300 DPI, then multi-view OCR and the readability verdict, no flattening |
| JPEG or PNG | Safe decoding, then the photo pipeline (find the paper, flatten, orientation, OCR, verdict, re-read) |

- **Page 1 only** in version 1. A multi-page PDF gets the note `pages_ignored: N` in the output.
- **Exit codes** say *whether processing worked*, never what was decided. The decision is in the
  JSON.

| Code | Meaning |
|---|---|
| 0 | Processed (accept, review or retake: read the JSON) |
| 2 | Input rejected, with a code: `unsupported_format`, `corrupt_image`, `image_too_large`, `corrupt_pdf`, `encrypted_pdf`, `unsupported_page`, `empty_file`, `not_found` |
| 3 | OCR needed, but no engine (Tesseract natively, or the Docker image) |
| 1 | Anything unexpected (a bug) |

- **Rejected input** prints `{"error": {"code": …, "message": …}}` as JSON on stdout. Nothing
  half-written is ever output.
- **Hardware:** everything runs on CPU (ADR-0022). OCR needs Tesseract, natively or in Docker.

---

## 3. Evaluation harness v0 and bench-v0 dev

### Layout (proposal section D)

```
src/documind/evaluation/     metric code (in the package, so tests and the CLI use it)
    comparators.py   type-aware equality, versioned: money (Decimal), date (ISO), id (NFKC,
                     upper, no spaces), text (whitespace + case) and ANLS
    fields.py        TP / FP / FN / TN per field and document, P / R / F1, wrong-value rate
    stats.py         bootstrap confidence intervals over documents (seeded), rule of three
    harness.py       run a manifest -> per-document results -> report (JSON + Markdown)
eval/                benchmark definitions (data, not code)
    manifests/bench-v0-dev.jsonl    one line per document
    manifests/bench-v0-test.jsonl   frozen: its sha256 is recorded in eval/manifests/FROZEN
    baselines/bench-v0-dev.json     (+ .md) the Phase 1 baseline
scripts/make_bench_v0.py   generates the documents and gold labels into var/ (gitignored)
```

### bench-v0, version 0: what it is and is not

The proposal's bench-v0 mixes our synthetic invoices, FATURA, CORD and your own documents.
**This first version is synthetic only.** Downloading FATURA and CORD, and collecting your
documents, are separate steps, and only you can provide the private set.

| Group | Dev | Test (frozen) | How it is read |
|---|---|---|---|
| Invoice PDFs with a text layer | 20 | 20 | Text layer |
| Invoice scans (image-only PDFs: blur, 100 DPI, noise + JPEG, phone-like) | 20 | 20 | OCR |
| Receipt photos (clear, far, folded, upside down) | 20 | 20 | Photo pipeline |

- **Fresh seeds.** Dev uses seeds 1000–1019 and test uses 5000–5019, never the seeds that
  E15–E20 tuned on (100–109, 300–307). The baseline is then not measured on the data the rules
  were adjusted to.
- **No leakage.** Every degraded copy of one source document has the same group and the same
  split. A test checks that dev and test share no group.
- **Honest limitation:** two generators (one invoice and one receipt layout) are far from
  "≥ 12 templates". The report says so. The baseline measures the *pipeline*, not
  generalization to unseen layouts.

### Manifest line

```json
{"id": "inv-scan-1003-blur", "path": "var/bench-v0/dev/inv-scan-1003-blur.pdf",
 "sha256": "…", "split": "dev", "group": "invoice-1003", "type": "invoice",
 "degradations": ["blur_2.0"], "gold": "var/bench-v0/dev/inv-scan-1003-blur.gold.json",
 "license": "synthetic (ours)"}
```

The harness checks every file's sha256 before scoring. A changed document fails the run instead
of silently changing the benchmark.

### Metrics (proposal I.2, the parts Phase 1 can measure)

- **Per field:** TP, FP, FN, TN; precision, recall and F1, each with a 95% bootstrap interval
  over documents. Micro and macro F1. A wrong value counts as both FP and FN.
- **Wrong-value rate** = wrong ÷ non-null predictions, per field.
- **The safety metric:**
  - documents *accepted* with a wrong field, with the rule-of-three upper bound when it is 0;
  - line items verified but wrong.
- **Decisions:** accept / review / retake shares; the top review reasons.
- **Line items (v0):** documents with every row exact; row precision and recall on the amount
  multiset. Hungarian matching on description + amount is a later step; v0 says it uses the
  simpler matching.
- **Run facts:** time per document; manifest hash, config hash, versions (DocuMind, Python,
  Tesseract), hardware.

### Commands

```
python scripts/make_bench_v0.py                      # generate var/bench-v0 + manifests (once)
python -m documind eval run --manifest eval/manifests/bench-v0-dev.jsonl --out eval/baselines/bench-v0-dev
python -m documind eval run --manifest eval/manifests/bench-v0-test.jsonl --final   # refused without --final
```

- **Test runs are logged.** Every test-split run appends to `var/eval-runs.log`.
- **No compare yet.** `eval compare` (a paired bootstrap between two reports) comes with the
  first change that needs one.

---

## What is deliberately not in this step

- The API, database and worker (stage 1.6).
- Multi-page documents.
- Real or public data (FATURA, CORD, yours). Each is its own step, with the license recorded
  in its manifest.
- OCR metrics (CER/WER) in the harness. They need line-level gold transcriptions; the synthetic
  generators know every word, so they come in a later version.

---

## Outcome (implemented 2026-10-22)

Built as designed: `extraction/document_fields.py`, rules R-DATE-002/003, `pipeline/process.py`,
`cli.py`, `evaluation/{fields,stats,harness}.py`, `scripts/make_bench_v0.py` (byte-for-byte
deterministic), `eval/LABELING_GUIDE.md`.

**Baseline, bench-v0 dev** (`eval/baselines/bench-v0-dev.json` and `.md`, 60 documents):

| | Text PDFs | Scans | Photos | All |
|---|---|---|---|---|
| Accepted | 20/20 | 5/20 | 10/20 | **35/60** |
| **Accepted with a wrong field** | 0 | **1** | 0 | **1** |
| Micro F1 | 1.000 | 0.873 | 0.993 | 0.955 [0.924, 0.979] |
| Median seconds | 0.05 | 6.7 | 5.7 | |

Line items: 46 of 60 documents exact; 0 verified but wrong.

**What the first baseline run found, and what changed:**
1. **3 wrong values were accepted, all in fields no rule can check.** Two were fixed:
   - "ACME Office Supplies Ltd **Invotee No: INV-…**": a misread label let the supplier name run
     on. The name is now only the leading run of closely spaced words.
   - "Biuebird Stationers" was accepted at OCR agreement 0.8. Supplier name and document number
     now need every OCR view to agree (`min_agreement_unconfirmable = 1.0`).
2. **The benchmark depended on the calendar.** Dates later than "today" fail R-DATE-001, and
   bench-v0 has dates up to December 2026. Evaluation now uses a fixed `--today` (2026-12-31),
   recorded in the config.

**Still open: 1 wrong value accepted.** On scan inv-scan-1005, every OCR view read the
document number as "INV-2026-58457" (truth: "INV-2026-5857"), at agreement 1.0. No OCR signal
and no current rule can catch it. The options are a decision for you; see the final report.

### After ADR-0026 (document numbers read by OCR always reviewed)

Your decision, re-run on the same 60 dev documents:

| | Text PDFs | Scans | Photos | All |
|---|---|---|---|---|
| Accepted | 20/20 | 1/20 | 0/20 | **21/60** (95% CI 23–48%) |
| **Accepted with a wrong field** | 0 | 0 | 0 | **0** (95% upper bound 14%, rule of three) |
| Micro F1 | 1.000 | 0.873 | 0.993 | 0.955 |

- **The cost:** 14 scans and photos that were accepted before now go to review. Their only
  reason is `ocr_document_number_unchecked`, so the reviewer confirms one value. It is the top
  review reason (32 documents).
- **The one scan still accepted** (inv-scan-1013) has *no* document number. Its label was misread
  as "Invotee No:", so the field is `missing`, nothing wrong was claimed, and only total and date
  are required. Whether a missing document number should block acceptance is a separate policy
  question.
- **The field values are unchanged** (micro F1 0.955). The policy changes decisions, not
  readings.

### After ADR-0027 (document number required)

| | Text PDFs | Scans | Photos | All |
|---|---|---|---|---|
| Accepted | 20/20 | 0/20 | 0/20 | **20/60** (95% CI 22–45%) |
| **Accepted with a wrong field** | 0 | 0 | 0 | **0** (95% upper bound 15%) |
| Micro F1 | 1.000 | 0.873 | 0.993 | 0.955 |

- **inv-scan-1013, which has no document number, now goes to review.**
- **Only text-layer PDFs are accepted automatically** under the current policies (ADR-0025,
  ADR-0026, ADR-0027). Scans and photos all reach a person, usually for one reason: confirm the
  number.
- **What would let OCR'd documents be accepted again:** the per-supplier number check that
  ADR-0026 names. It needs the stored document history of stage 1.6.
- **R-REQ-001 now blames only the absent field.** Before, a missing number also flagged the
  total.
