# DocuMind: how the whole system works (plain-language guide)

*Written 2026-10-22. It describes the code as it is today. Where something is still being
decided, it says so.*

This guide is for reading from top to bottom. It starts with the big idea, follows one receipt
photo through the system step by step, and then walks every folder and file, saying what it
does and *why it is done that way*. Words in **bold** are explained in the glossary at the end.

---

## 1. What DocuMind is, in one paragraph

You give DocuMind an invoice or a receipt: a PDF, a scanned PDF, or a phone photo. It reads it
and gives back the important values: who sold it (supplier), the document number, the date, the
due date, the currency, the subtotal, the tax, the total, the amount paid, and every line item
(description, quantity, unit price, amount). For **every** value it also says:
- **where on the page** it found it (a box around the words);
- **how sure** it is (OCR agreement, which checks confirmed it, a calibrated confidence);
- **what a person should do:** accept it, review it, or retake the photo.

It runs on an ordinary laptop **without a GPU**. A GPU (the RTX 4060 laptop) is only for
training models later.

### The three rules everything follows

1. **Never invent a value.** If a number isn't on the page, the answer is "missing", not a
   guess. If two readings disagree and nothing decides between them, the answer is
   "conflict", and both are shown.
2. **Check with arithmetic, never "fix" with it.** Items must add up to the subtotal, subtotal +
   tax must equal the total, and the tax must match its printed rate. When they don't, that is
   *reported*. Arithmetic may *choose between readings that are actually on the page* (for
   example, "463.54" vs "46354"), but it never makes up a number.
3. **Every claim is measured.** Every rule and threshold came from an experiment (E12–E25)
   with numbers, and the safety numbers are tracked at every step:
   - **accepted with a wrong field:** a document was approved while a value in it was wrong
     (this must stay 0);
   - **items verified but wrong:** the line items were marked as adding up while one of them
     was wrong (this must stay 0).

---

## 2. The big picture

```
                 ┌─────────────────────────────────────────────────────────────┐
  upload  ──►    │  API (FastAPI)  ──►  database row + file saved  ──►  queue  │
  (browser,      └─────────────────────────────────────────────────────────────┘
   curl, CLI)                                                      │
                                                                   ▼
            ┌──────────────────────────── worker ───────────────────────────────┐
            │ 1 check the file      (ingestion)                                  │
            │ 2 choose the path     text PDF / scanned PDF / photo   (pipeline)  │
            │ 3 photo only: find the paper, flatten it, turn it upright (imaging)│
            │ 4 read the text       OCR, several views, vote          (ocr)      │
            │ 5 group words into lines, find labels and values        (extraction)│
            │ 6 turn text into numbers and dates                      (normalize)│
            │ 7 check the arithmetic and the dates                    (validation)│
            │ 8 re-read doubtful amounts from the image                (pipeline) │
            │ 9 decide: accept / review / retake, with reasons                    │
            │ 10 save the result JSON and the page image                           │
            └────────────────────────────────────────────────────────────────────┘
                                                                   │
                                                                   ▼
                     review page in the browser: the page image, a box on every
                     value, pop-out zoom, checks, fields, line items
```

There are three ways in:
1. **Command line:** `python -m documind process file.pdf` does steps 1–9 and prints the JSON.
   It needs no database.
2. **HTTP API:** upload a file, and a background **worker** does steps 1–10. You fetch the
   result later, or open the review page.
3. **Evaluation harness:** runs many test documents through the same steps and measures the
   accuracy.

All three use **the same code** (`pipeline/process.py`), so a number measured in an experiment
is the number you get in real use.

---

## 3. One receipt photo, step by step

Here is what happens, in order, when you drop a phone photo of a receipt on the home page.

### Step 1: The upload (`api/app.py`)

- **The file is read in 1 MB chunks.** Past 20 MB the upload stops at once with a "413 too
  large" error, so a huge file never fills memory.
- **The type is decided from the file's first bytes**, not its name: `%PDF` means PDF, and
  JPEG and PNG have their own signatures. A `.jpg` that is really a text file is refused with
  "415 unsupported".
- **The file is saved under its SHA-256 fingerprint** (`storage/blobs.py`), never under the
  name you gave it. That is safer, and the same file uploaded twice is stored once.
- **Two database rows are created:** a `documents` row (fingerprint, type, size, your file
  name, for display only) and an `extractions` row (status `queued`).
  - The pair (document, settings) is unique. Uploading the same file with the same settings
    returns the *existing* result instead of doing the work again.
- **A job is put in the queue** (Procrastinate, inside PostgreSQL), with a lock named after the
  extraction, so the same job can never be queued twice.
- **The answer is "202 Accepted"** plus a link to poll. The browser goes to the review page,
  which shows "Waiting in the queue…".

### Step 2: The worker picks up the job (`jobs/tasks.py`)

- The worker is a separate program (`python -m documind worker`), usually in its own Docker
  container. It takes the oldest job (higher priority first), marks the extraction `running`,
  and counts the attempt.
- **If the worker dies mid-job** (power cut, crash), its heartbeat stops. Every minute a small
  high-priority task (`retry_stalled_jobs`) puts jobs whose worker has been silent for 30 s back
  in the queue. E12 tested this by hard-killing a worker: 50/50 jobs finished, none lost, none
  done twice, and the re-run started within 34 s.

### Step 2b: The parser sandbox (`sandbox.py`)

Reading a file's bytes is the riskiest step: PDFium and Pillow are C libraries, and a tiny file
can ask for gigabytes (a 637-byte PDF declaring a 200-inch page) or crash them. So:
- **Size guard:** a page is rendered at a lower DPI if it would exceed 40 megapixels; if even
  72 DPI is too much, the file is rejected (`page_too_large`).
- **A child process** does the parsing: one per worker, reused, replaced every 50 files. It is
  killed after 30 s (`parse_timeout`); on Linux it may grow at most 1.5 GB (`too_complex`); if
  it dies, the file is `parser_crashed`. The worker only receives the page image and words.
- **No endless retries:** an extraction started 3 times is failed (`too_many_attempts`), so a
  file that kills workers cannot keep them crashing. The worker container has a 4 GB cap.

E27: 23 hostile cases, all the right outcome; the worker survived every one. ADR-0030.

### Step 3: Safe decoding (`ingestion/images.py`)

- The photo is decoded to a grayscale image. The number of pixels is checked *before*
  decoding, to stop "decompression bombs" (tiny files that expand to gigabytes).
- Phone rotation stored in the photo's EXIF data is applied, so the picture is the way up the
  phone saw it.

### Step 4: Find the paper and flatten it (`imaging/document.py`, `pipeline/photo.py`)

- **Find the receipt:** separate bright paper from the background (Otsu threshold), clean it up
  (morphology), and look for the biggest four-cornered shape. If there isn't a clean one, use
  the tightest rotated rectangle around the paper.
- **Flatten it:** a **homography** (a 3×3 perspective transform, `domain/geometry.py`) maps the
  four corners to a straight rectangle, like scanning the receipt flat. The transform is kept,
  so every box can be mapped back onto the original photo.
- **Raise flags for a person:** the paper touches the photo's edge (probably cut off), or there
  is a second paper next to it ("multiple documents").
- **Turn it upright:** Tesseract's orientation check says whether the page is turned 90/180/270°.
  It is applied only when confident (score ≥ 2); "not sure" is never treated as "upright".

### Step 5: Measure the image (`imaging/quality.py`)

Before reading, the image is measured, because what you do depends on what is wrong:
- **sharpness** (Laplacian variance), and **relative sharpness** (sharpness ÷ contrast²): blur
  only, not fading;
- **noise** (Immerkær's method);
- **contrast** between ink and paper;
- **text height** in pixels: tiny text means the photo was taken from too far away;
- **illumination range:** shadows and uneven light.

### Step 6: Read the text: several views, then a vote (`imaging/views.py`, `ocr/`)

This is DocuMind's core idea for getting good accuracy from a small, CPU-only OCR engine.

- **Views** (`imaging/views.py`): several processed copies of the same page.

  | View | When it is used |
  |---|---|
  | `base` (as is) and `sparse` (Tesseract's "scattered text" mode) | Always |
  | `up2_sharp` and `up2_sparse` (enlarged and sharpened) | Text is small or blurry |
  | `denoise` | Noisy images |
  | `clahe_bin` (contrast-boosted black and white) | Faded ink, but never on noisy images: E15 showed it turns noise into fake letters |
  | `flatten` (background removed) | Shadows |

- **OCR engines** (`ocr/tesseract.py`, `ocr/rapid.py`): each view is read by **Tesseract 5.5**.
  - Tesseract runs in a Docker container kept alive between calls, which costs 0.3 s per call
    instead of 0.8 s.
  - Each word comes back with its text, a confidence and a box.
  - A second engine, **RapidOCR** (PaddleOCR's models, in ONNX), reads each page once and votes
    too, with the weight of two Tesseract views. This is the default since E25 (ADR-0028);
    `DOCUMIND_OCR=tesseract` switches it off.
- **Tall receipts** (`ocr/tiling.py`) are read in overlapping horizontal bands. Words read twice
  in the overlap are kept once, and words cut by a band edge are taken from the band that saw
  them whole.
- **The vote** (`ocr/consensus.py`, `ocr/multiview.py`):
  - **group:** words from all views at the same place on the page;
  - **choose:** the most common reading wins (`unanimous` or `majority`), otherwise the
    middle-most reading (`medoid`) or the most confident (`best_confidence`);
  - **record:** each word gets an **agreement** score, the share of views that agreed. 1.0
    means every view read the same thing. This is the main "how sure is the OCR" signal.
- **Unread-ink recovery** (`ocr/recovery.py`): ink that *no* view turned into a word, such as a
  lone "2" in a quantity column, is cut out, enlarged and read alone three ways. It is kept only
  if 2 of the 3 agree.
- **The readability verdict** (`ocr/readability.py`):

  | Verdict | When |
  |---|---|
  | **retake_photo** | The paper is cut off; the text is under 8 px tall (too far away); or over 30% of the numbers are unreadable |
  | **human_review** | Any uncertain number, small text, more than one paper, or unread marks |
  | **accept** | None of the above |

### A PDF with a text layer: trust, but check (`pdf/trust.py`)

A digital PDF skips steps 3-6: its words come from the text layer, exactly. But the text layer
(what a program reads) can differ from the page (what a person sees): a scanner's hidden OCR
layer with a wrong digit, white or invisible text, a value covered by an image, a broken font
map. These PDFs are the only ones accepted without a person, so before the layer is used:

1. **Garbage?** More than 20% of words made of unusable characters: ignore the layer and OCR
   the page like a scan.
2. **Hidden words?** No ink under a word's box on the rendered page: drop it.
3. **Cross-check:** each word a field's value came from (8 header fields) is cut out of the
   rendered page and read by OCR. If no engine reads what the layer says, that field goes to
   review (`text_layer_mismatch`). Without OCR, the document goes to review
   (`text_layer_unverified`).

E26 showed why: 40 of 80 hostile PDFs were accepted with a wrong field before; 0 after, with 0
false alarms on 718 checked words. Details: `docs/TEXT_LAYER_TRUST_DESIGN.md`, ADR-0029.

### Step 10: A person reviews (`review.py`, the review page)

When the decision is "review", a person opens the review page, clicks a field, compares the
value with the enlarged image, and either confirms it (✓) or types the right value. The
machine's value is never overwritten: the person's value is stored next to it, and the checks
(arithmetic, dates) re-run on the corrected values. **Approve** needs the required values and
every failed check fixed or explicitly accepted with a note; **Reject** needs a note. Every action
is in an audit trail the database itself refuses to change. If two people edit the same document,
the second save is refused (409) and they reload: nothing is lost silently. ADR-0034.

### Step 6b: What kind of document? (`extraction/doctype.py`)

Before fields are trusted, the document is routed: **invoice**, **receipt**, **credit note**,
**delivery note** (Stage 6.2: decided by their title, with their own fields and rules), **other**
(a quotation, purchase order, debit note, statement or pro forma invoice, which look like invoices
but are not demands for payment) or **unknown**. It works with points: a title at the top
("INVOICE", "SALES RECEIPT") counts most, wording counts less ("Invoice No", "Due date", "Paid by
card"). `other` and `unknown` always go to review. The type picks the output schema:
`invoice/1.1.0`, `receipt/1.1.0`, `credit_note/1.0.0`, `delivery_note/1.0.0`, or `document/1.1.0`
(never accepted), and which labels are read: "Total qty" or "Order no" mean something only on a
delivery note (ADR-0039). Schemas are JSON Schema
files in `schemas/`, checked by contract tests.

### Step 7: From words to fields (`extraction/`)

Everything from here on works on **tokens** (a word, its box, its agreement, how it was read).
That is the same for a PDF text layer or for OCR, so the rules are written once.

1. **Lines** (`extraction/tokens.py`): words are grouped into text rows.
   - **The row's height band** is the *median* top and bottom of its words, so one odd word
     cannot stretch it.
   - **Ignored when grouping:** words over twice the normal height (smudges) and specks
     (letters on a box under 35% of the normal height: noise).
   - **Slightly rotated or "fanned" pages** are straightened row by row, using the slope
     measured between neighbouring words nearby.
2. **Labels** (`extraction/labels.py`): a dictionary of words that announce a field ("TOTAL",
   "Grand total", "Subtotal", "VAT", "CGST", "Date", "Due date", "Receipt no",
   "Invoice No", "Paid by card"…).
   - **Longest match first:** "grand total" beats "total", and "due date" never counts as
     "date".
   - **Stray marks are ignored:** "�SUBTOTAL" still counts.
   - **Approximate matching:** a label misread by 1–2 letters still counts ("Recegt" →
     receipt), but only if exactly one label is that close.
3. **Candidates** (`extraction/candidates.py`): for each label, the value to its right on the
   same line, otherwise just below it.
   - The value must parse as the right type: an amount, a date, or an ID with digits.
   - **A printed rate** ("VAT 9%") is kept as evidence too.
   - **A currency next to the amount** ("EUR", "₹") is kept.
   - **Amounts with decimals are preferred**, so a misread rate ("234" for 23%) is not taken as
     the tax.
4. **Normalising text** (`normalize/`):
   - `amounts.py` reads 1,476.00 / 1.476,00 / 1,23,456.78 (Indian), negatives such as (12.50)
     or 12.50-, and currency signs. It notes doubts, for example `no_decimal_separator` for
     "9950".
   - `dates.py` reads dates and says when the day/month order is unknown: 03/04/2026 could be
     3 April or 4 March. The order comes from another date on the same page that proves it
     (27/04 can only be day-first), else from the configured order, else it is a conflict.
5. **Resolver** (`extraction/resolver.py`): many candidates become one value per field.
   - **Same value:** they agree, and their evidence is merged.
   - **Different values:**
     - for the total, arithmetic chooses (the one that equals subtotal + tax);
     - otherwise the stronger label wins;
     - otherwise it is a **conflict** (no value, all readings kept).
   - **Split GST** (CGST + SGST): the total tax is their sum, with status **inferred**, which
     is never auto-accepted.
6. **Whole-document fields** (`extraction/document_fields.py`):
   - **supplier name:** after a "Sold by / Supplier" label, else the tallest text at the top
     (not titles like "INVOICE", not addresses that start with a number);
   - **currency:** every currency printed; two different ones are a conflict, and "$" alone is
     unknown;
   - **payment terms** ("Net 30"): used to check the due date, never to invent one.
7. **Line items** (`extraction/line_items.py`):
   - **The item area:** after the header or the date / number lines, and before the first
     total-type label.
   - **A row:** a description and an amount at the right edge. Every word gets a role:
     description, amount, quantity, unit price, or quantity line.
   - **Quantities:**
     - a "2 x 6.88" line under an item, or "2 x 1.20" inside the item's line, is used only if
       quantity × price equals the item's own amount, exactly;
     - garbled lines are read leniently ("2 x.20:.50" → 2 × 20.50), with the same strict check;
     - a pack size like "Eggs x12" is never a quantity.
   - **Phantoms:** a line whose number ends far left of the amount column is a sub-line, never
     an item ("Box 24073" was "3 x 24.73").
   - **Row notes:** `amount_unreadable`, `amount_no_decimal_point` (1101 for 11.01),
     `decimal_point_from_gap` ("592 96"), `unexpected_currency_symbol` ("$25.30" for 525.30),
     `quantity_inferred`, `quantity_line_repaired`, and others.

### Step 8: Checks (`validation/rules.py`)

| Rule | Checks |
|---|---|
| R-ARITH-001 | line items add up to the subtotal (or total) **exactly** |
| R-ARITH-002 | total = subtotal (tax included) or subtotal + tax |
| R-ARITH-003 | quantity × unit price = amount, per row |
| R-TAX-001 | tax = the printed rate × the amount (1-cent rounding allowed, because this one is computed) |
| R-TAX-002 | CGST = SGST |
| R-PAY-001 | amount paid ≤ total |
| R-DATE-001 | date between 2000 and tomorrow |
| R-DATE-002 / 003 | due date after the date / = date + "Net N" days |
| R-REQ-001 | the required fields (total, date, document number) are present |

Every rule returns `pass`, `fail`, `unable_to_evaluate` or `not_applicable`. **Sums of printed
amounts must match exactly**: a 1-cent allowance once let "12.71" read as "12.72" pass (E21).

**Restoring a lost decimal point** (`extraction/extract.py`): "46354" for 463.54 gets its
point back *only if* a check that failed then passes.

### Step 9: Re-reading doubtful amounts (`pipeline/reread_items.py`, `ocr/amount_reread.py`)

If the items don't add up on a photo:
- **Read again:** each amount's cell is cut from the image, enlarged and read **6 ways**
  (plain, sharpened, digits-only, and twice in pure black-and-white). A value read at least
  twice is a *vote*.
- **Use it only if it adds up:**
  1. if the votes add up to the subtotal exactly, they are used;
  2. otherwise, if the subtotal is confirmed by another rule, at most 2 rows may switch to their
     alternative reading, and only if **exactly one** choice adds up;
  3. otherwise nothing changes.
- **Retake verdicts:** if the photo was told to retake *only* because numbers were unreadable,
  and this re-read makes everything add up, the verdict becomes "review", never "accept".
  E20: 13 values used, 0 wrong.

### Step 10: Reviewing each field and deciding (`extraction/extract.py`)

- **A field needs review if:**
  - its OCR was uncertain and no check confirmed it;
  - it is inferred;
  - a rule involving it failed;
  - it is required but missing;
  - it is a document number read by OCR (always, until a per-supplier check exists:
    ADR-0026).
- **Supplier names and document numbers** need *every* OCR view to agree, because no rule can
  check them.
- **Confidence** (`calibration/model.py`): a small logistic-regression model turns the field's
  signals into a probability that it is right. It is trained on dev data only, read with the
  default OCR setup (its signals depend on the setup, so changing the setup means rebuilding it).
  - Cross-validated: the expected calibration error (ECE) is 0.005, and AUROC (how well it
    separates right from wrong) is 0.965.
- **The decision:**
  - retake if the photo said so;
  - otherwise review if *any* field or check gives a reason;
  - otherwise accept;
  - unverified line items also send the document to review (ADR-0025).

### Step 11: Saving and showing

- **The worker saves:** the JSON (`receipt/0.3.0`), the processed page image (PNG, so the boxes
  match it pixel for pixel), the status and the decision.
- **The review page** (`web/static/review.js`):
  - the page image with an SVG box on every word used, coloured by status;
  - a faint outline on *every* word OCR read, so text with no outline was not read;
  - hover or click a field, a line item or a box to link the two;
  - the pop-out shows the real region cut from the image, enlarged, plus the reasons in plain
    words;
  - checks shown as chips ("✓ Total = subtotal + tax").

---

## 4. The repository, folder by folder

```
documind/
├── src/documind/      the product code (a Python package)
├── tests/             unit and integration tests (pytest)
├── experiments/       E12…E25: one folder per measured question
├── eval/              the benchmark definition: manifests, frozen test, baselines, labelling guide
├── scripts/           generate the benchmark; build the calibrator
├── docs/              designs, decisions (adr/), research, edge cases, this guide
├── docker/            the app image and the Tesseract image
├── compose.yaml       the running service: database, migrations, API, worker
├── pyproject.toml     package, dependencies, tool settings
├── uv.lock            exact versions of every dependency
└── var/               local data (never committed): benchmark files, blobs, caches
```

### `src/documind/`: the product

| Folder or file | What it does | How, in short |
|---|---|---|
| `__main__.py`, `cli.py` | The command line: `process`, `eval run`, `worker`, `api`, `admin migrate` | argparse. Exit codes: 0 processed, 2 input rejected, 3 no OCR engine |
| `config.py` | Settings for the API and the worker, from environment variables | Database URL, blob folder, upload limit, date order, and a fingerprint of the settings |
| `domain/geometry.py` | Boxes and transforms: the shared language of positions | `BBox` (with overlap, union, normalising), `Affine`, `Homography` (4-point fit). No I/O, so it is safe to use everywhere |
| `ingestion/images.py` | Safe image decoding | Checks the signature, the pixel limit before decoding, EXIF rotation; clear error codes |
| `pdf/text_layer.py` | Digital PDFs | pypdfium2: page render and words with boxes; one lock (PDFium is not thread-safe) |
| `sandbox.py` | Parse untrusted bytes in a child process | Time and memory limits, crash detection, the same results as in-process parsing |
| `extraction/doctype.py` | Invoice, receipt, look-alike or unknown? | Titles and wording with points; look-alike titles win |
| `extraction/linker.py` | Where on the page is this value? | Matches amounts, dates and text in any print format; exact or near (partial) |
| `llm/` | The optional small LLM (Qwen3.5-2B on llama.cpp) | A per-page JSON Schema limits answers to values the page shows; values must be found by the linker |
| `logs.py` | JSON logs with redaction | Allowlisted context only; exceptions without their message; URLs without query strings |
| `api/metrics.py` | `/metrics` | Prometheus text computed from the database: counts, decisions, reasons, timings, queue |
| `storage/lifecycle.py` | Delete, retention, fsck | One-transaction deletion with a tombstone; fsck finds orphan, missing and corrupt files and stuck jobs |
| `review.py` | Human review | Value checks, effective values, rules re-run, approval blockers, corrections export |
| `schemas.py` | Output schemas 1.0 | Builds the JSON Schemas; snapshots in `schemas/` |
| `pdf/trust.py` | Can the text layer be trusted? | Garbage characters, hidden words (no ink), value words cross-checked by OCR against the rendered page |
| `imaging/quality.py` | Measure blur, noise, contrast, text height, lighting | Laplacian, Immerkær noise, Otsu, connected components |
| `imaging/views.py` | Plan and render the processed views | Chosen from the measurements; each view keeps a transform back to the page |
| `imaging/document.py` | Find and flatten the paper in a photo; rotate upright | Otsu + morphology + contour approximation + homography |
| `ocr/base.py` | The interface every OCR engine implements | `recognize_batch(images, psm, dpi, charset)` → words with boxes |
| `ocr/tesseract.py` | Tesseract 5.5, native or in Docker | Batch reading via TSV output; orientation detection; a persistent container |
| `ocr/rapid.py` | RapidOCR (PP-OCRv6 small, ONNX, CPU): a second engine | Word boxes from its output; single-line crops without detection; options passed explicitly on every call |
| `ocr/consensus.py` | Vote between views | Cluster words by position, then majority / medoid / most confident; agreement score |
| `ocr/multiview.py` | Read one page through all views (and extra engines) and vote | Calls the engines, tiling and recovery |
| `ocr/tiling.py` | Long receipts in overlapping bands | De-duplicate by position; drop words cut at a band edge |
| `ocr/recovery.py` | Read ink nobody read | Ink blobs not covered by any word, read alone 3 ways, 2 of 3 must agree |
| `ocr/amount_reread.py` | Read single amount cells again, and vote | 6 reads per cell; a colon counts as a decimal point; a value read twice is a vote |
| `ocr/readability.py` | Accept, review or retake the photo | Text height, share of uncertain numbers, cut-off paper, flags |
| `normalize/amounts.py`, `dates.py` | Text → amounts and dates, strictly | Many number and date formats; ambiguity reported, never guessed |
| `extraction/tokens.py` | Tokens and lines | Speck filter, median bands, local skew straightening |
| `extraction/labels.py` | Which words are labels | Longest match first, stray marks ignored, approximate matching for 1–2 letters |
| `extraction/candidates.py` | Values next to labels | Right of the label, else below; type checks; rate and currency kept |
| `extraction/resolver.py` | One value per field, or conflict, or missing | Arithmetic tie-break for the total; inferred split GST |
| `extraction/document_fields.py` | Supplier, currency, payment terms | Layout rule for the supplier; all currency marks |
| `extraction/line_items.py` | Item rows | Roles per word, quantity lines and inline quantities checked by arithmetic, phantom sub-lines, row notes |
| `extraction/extract.py` | Runs extraction for a page and decides | Restores decimal points, reviews each field, adds confidence, decides |
| `extraction/model.py` | The data types: Field, Candidate, Evidence, LineItem, ValidationResult | Frozen dataclasses (values never change in place) |
| `extraction/serialize.py` | Extraction → JSON | Decimals as strings, ISO dates, boxes as 0–1 of the page |
| `validation/rules.py` | The checks in the table above | Pure functions; report only |
| `calibration/model.py` | Confidence for each field | Logistic regression by Newton's method; isotonic regression for comparison; JSON model file |
| `pipeline/pages.py` | Every page; where documents begin | Page signals (title, number, "Page k of n"), segmentation, stacking a document's pages into one |
| `pipeline/process.py` | One file, end to end, for the CLI, the API worker and the evaluation | Chooses text-layer / scan / photo; OCR setups (`tesseract`, `rapid`, `tesseract+rapid`) |
| `pipeline/photo.py` | The photo steps (find, flatten, rotate, read, verdict) | |
| `pipeline/extract.py` | Photo or PDF → extraction (+ re-read), and the `OcrSetup` type | |
| `pipeline/reread_items.py` | Re-read amounts when the items don't add up; soften numbers-only retakes | Votes, then the exact sum decides |
| `storage/blobs.py` | Files stored by their fingerprint | Atomic writes (temporary file, then rename) |
| `storage/models.py`, `db.py`, `migrate.py`, `migrations/` | PostgreSQL tables and access | SQLAlchemy 2; "insert or get" for de-duplication; Alembic revisions 0001 and 0002 |
| `jobs/tasks.py` | The background jobs | Procrastinate: `process_document` (3 tries), `retry_stalled_jobs` (every minute) |
| `api/app.py` | The HTTP API and the web pages | FastAPI; streaming upload limit; errors as RFC 9457 `problem+json`; serves `web/static` |
| `web/static/` | The review website | Plain HTML/CSS/JS, no framework: `overview.html` + `overview.js` (Overview), `documents.html` + `documents.js` (upload, Documents, Approvals), `audit.html` + `audit.js` (audit log), `shell.js` + `ui.js` (sidebar, shared helpers), `review.html` + `review.js` (review page), `app.css` |
| `evaluation/fields.py`, `stats.py`, `harness.py`, `ocr_metrics.py` | Measuring accuracy | TP/FP/FN per field, bootstrap intervals, rule of three, fingerprinted manifests, frozen test split |
| `synth/` | Fake but exact test documents | Invoices and receipts written as PDFs from code (2 layouts), scans and phone photos simulated with known geometry; hostile PDFs (`hostile.py`: hidden layers, white text, covered values, broken font maps) |
| `text/align.py` | Edit distance and alignment | Used by the vote, the metrics and approximate labels |

### `tests/`

- **`tests/unit/`:** fast tests with no OCR engine or database, about 300 of them. Each rule
  has tests on hand-built pages, including the exact cases found in experiments (for example
  `test_a_misread_quantity_line_is_not_a_phantom_item`).
- **`tests/integration/`:** real Tesseract and RapidOCR (marker `engine`), and the real
  database (marker `db`, in its own `documind_test` database).
- **Run them:**
  - `python -m pytest -m "not engine and not db"`: fast, needs nothing else;
  - `python -m pytest`: everything.

### `experiments/`: every rule was measured

| Experiment | Question | Main result |
|---|---|---|
| E12 | Is the queue reliable when a worker is killed? | 50/50 jobs finished, none lost, re-run in 34 s |
| E15 | Does voting between views beat one reading? | Yes, on every kind of damage |
| E16 | Do receipt photos get the right verdict? | 0 accepted with a wrong key value out of 120 |
| E17 | Does reading lone ink help? | Accuracy on numbers 0.818 → 0.943 |
| E18 | Are the header fields right? | 0 accepted wrong out of 124 |
| E19 | Line items | Invoice rows found 0.670 → 0.967 |
| E20 | Re-reading amounts | Items verified 33 → 43, 0 wrong values used |
| E21 | Pure black-and-white views on every page? | Rejected: more retakes, and it exposed the 1-cent bug |
| E22 | Blur sweep: when is a photo too blurry? | Written; to be run |
| E23 | Quantities on the item's line | Read 6 → 360 of 432 |
| E24 | Calibrated confidence | ECE 0.005, AUROC 0.965 (rebuilt for Tesseract + RapidOCR) |
| E25 | Second OCR engine | Tesseract + RapidOCR at vote weight 2: field F1 0.961 → 0.980, item rows 92.5% → 96.9%, at about twice the time; the default (ADR-0028). bench-v0 dev micro F1 0.957 → 0.978 |
| E26 | Can a PDF's text layer be trusted? | Hostile PDFs accepted with a wrong field: 40/80 → 0/80 with the trust check; 0 false alarms in 718 words (ADR-0029) |
| E27 | Do hostile files fail fast, and does the worker survive? | 23/23 hostile files and sandbox hooks got the right outcome; the worker survived every one (ADR-0030) |
| E28 | Is each document routed to the right type? | 292/292; no quotation, PO or credit note ever routed as an invoice (ADR-0031) |
| E05 | Can the linker find a value on the page? | 100% (text) / 97.8% (OCR) of correct values found; 0 of 1,340 slightly wrong values found |
| E06 | Does a small local LLM help, safely? | Qwen3.5-2B: unseen layout 40 → 160 of 160 fields, 0 accepted wrong, ~15 s per call (ADR-0032) |
| E14 | If one value is misread with full confidence, which rule notices? | 1,920 injected errors: silent 381 → 262 after two new rules; the rest are fields no rule can check (ADR-0033) |
| E29 | Load test on this laptop | 200 mixed documents: 9.2/min with 1 worker, 18.2/min with 2; under 0.9 GB per worker; same decisions |
| E07 | Thresholds and the frozen test (run once) | Threshold 0.925 (dev); bench-v0-test: micro F1 0.985, 0 of 20 accepted wrong, ECE 0.005, AUROC 0.991 (ADR-0037) |
| E30 | Every page, and splitting multi-document PDFs | 41/41 files split right, 75 documents, 508/508 fields, 0 accepted wrong (ADR-0038) |
| E31 | Credit notes and delivery notes | 126/126 routed right, 773 fields right, 0 wrong, 0 accepted wrong; delivery notes without a total quantity reviewed (ADR-0039) |
| E32 | Field confidence for the Phase 6 mix | Retrained with credit/delivery notes (tampered layers left to the cross-check): AUROC 0.980, 0.21% wrong kept at 0.925 (ADR-0041) |
| bench-v1 test | The frozen Phase 6 test, run once | 227 documents: 0 of 99 accepted wrong (bound 3.0%), micro F1 0.928, 210/210 files split, 227/227 routed; held-out layouts F1 0.696, 0 accepted; calibration 2.0% wrong kept at 0.925 (ADR-0044) |
| bench-real dev | Public data by others (CORD real receipts, FATURA unseen templates), as is | 0 of 150 accepted, 0 accepted wrong, micro F1 0.711; images judged as bad photos (126 retakes), Indonesian amounts, unknown labels; the Phase 5 baseline (ADR-0045) |
| bench-real dev, after ADR-0046 | Scans read as scans, whole-unit currencies, three labels, CORD sub-items | micro F1 0.711 → 0.810; FATURA amounts 35/35, 20/20, 49/50; 0 accepted wrong; CORD held back by cut-off photos and OCR digits |

Each folder has `run.py`, which reproduces it, and most have a `README.md` with the numbers and
limits. Outputs go to `output/` (not committed).

### `eval/`: the benchmark definition

- `manifests/bench-v0-dev.jsonl`: 60 documents (20 text PDFs, 20 scans, 20 photos). Each
  line has the file's fingerprint, its group (all copies of one source together) and its gold
  labels.
- `manifests/bench-v0-test.jsonl` + `FROZEN`: 60 *different* documents. Their fingerprint is
  frozen, and they run only with `--final`, and every such run is logged. This stops us
  "tuning to the test".
- `baselines/`: the official result to compare against.
- `LABELING_GUIDE.md`: how gold labels are written for hard cases.
- The documents themselves live in `var/bench-v0/`, generated by `scripts/make_bench_v0.py`
  (byte-identical every time). **bench-v0-test is spent** (run once, ADR-0037).
- **bench-v1** (Stage 6.3, ADR-0040, docs/BENCH_V1_DESIGN.md): `bench-v1-dev.jsonl` (190 files)
  and `bench-v1-test.jsonl` (210 files, frozen in `FROZEN`): every document type, multi-page
  files and batches, look-alikes, hostile text layers, and 20 held-out layouts in test only.
  Gold lists the documents in each file. Built by `scripts/make_bench_v1.py` into
  `var/bench-v1/`. The test split runs once, at the end of Phase 6.

### `docs/`

- `ARCHITECTURE_PROPOSAL.md`: the original plan, phases 0–6.
- `adr/`: one file per decision (0001–0027), with the alternatives and the reason. For
  example, 0025: unverified items go to review; 0026: OCR'd document numbers are always
  reviewed; 0027: the document number is required.
- `*_DESIGN.md`: the design written *before* each feature, with the measured outcome added
  after.
- `EDGE_CASES.md`: 64 known hard cases, each with how it is handled and its test.
- `MARKET_AND_OSS_RESEARCH.md`: similar projects and products, licences, and ideas.

### `docker/`, `compose.yaml`

- **`documind/app` image:** Ubuntu 26.04 + Tesseract 5.5 + Python 3.12 + the locked
  dependencies. One image runs both the API and the worker.
- **The `documind` Compose project:**
  - `db`: PostgreSQL 18, at 127.0.0.1:55432;
  - `migrate`: runs once to set up the tables and the queue;
  - `api`: at 127.0.0.1:8077;
  - `worker`: one or more.
- **Always `-p documind`:** another project's containers (ports 5433, 5442) run on this laptop
  and are never touched.

---

## 5. Why some things are done the way they are

| Choice | Reason |
|---|---|
| Several views + a vote, instead of a bigger model | Runs on CPU, and agreement between views is a free "how sure" signal (E15) |
| A second OCR engine as a *voter* | Tesseract's views make the *same* mistakes ("7.13" as "Hels" in all of them); a different engine makes different ones (E25) |
| Arithmetic checks with *exact* sums | Receipts carry their own proof; a 1-cent tolerance let a misread digit through (E21) |
| A value may come only from the page | Prevents silent invention; "missing" and "conflict" are honest answers |
| Boxes on every value + the page image saved | A person can verify anything in one glance |
| Synthetic documents with exact truth | Every experiment can be measured exactly. Limit: real receipts are still needed |
| Frozen test split | Keeps the reported accuracy honest |
| PostgreSQL as the queue, not Redis | One less service to run; E12 proved it reliable |
| Plain HTML/JS pages | Nothing to build; easy to read and change |

---

## 6. How to run it

```powershell
uv sync                                      # install (Tesseract runs in Docker)
$env:DOCUMIND_OCR = "tesseract"             # optional: Tesseract alone (default tesseract+rapid)
.venv\Scripts\python.exe -m pytest -m "not engine and not db"   # quick tests

# One file, no server:
.venv\Scripts\python.exe -m documind process receipt.jpg --date-order DMY

# The service with the review page (http://127.0.0.1:8077):
docker compose -p documind up -d --build

# With the small local LLM (Qwen3.5-2B, ADR-0032): download once, then start the "llm" profile
.venv\Scripts\python.exe scripts/fetch_models.py qwen3.5-2b
$env:DOCUMIND_LLM_MODE = "fill"; docker compose -p documind --profile llm up -d --build

# Accuracy on the benchmark:
.venv\Scripts\python.exe scripts/make_bench_v1.py
.venv\Scripts\python.exe -m documind eval run --manifest eval/manifests/bench-v1-dev.jsonl --out eval/baselines/bench-v1-dev --date-order DMY
```

---

## 7. Where we are in the plan

| Phase | What | State |
|---|---|---|
| 0 | Environment checks | Done |
| 1 | First working system: fields, CLI, evaluation, API, database, worker | **Done** |
| 2 | Robust OCR and layout | Mostly: line grouping, line items, second OCR engine (E25, default), the text-layer trust check (E26) and the parser sandbox (E27) done; left (optional): the preprocessing ablation (2.1, E03), the Docling comparison (2.4, E04) |
| 3 | Full schemas, more rules, a general evidence linker, an optional local LLM, document-type routing | **Done:** routing (E28), schemas 1.0, evidence linker (E05), small LLM (E06), error injection and two new review rules (E14) |
| 4 | Review editing, confidence thresholds, production hardening (deletion, metrics, runbooks, load test) | **Done:** review editing and audit (ADR-0034), deletion and fsck (ADR-0035), metrics, logs, runbooks (ADR-0036), load test (E29), threshold and the frozen test (ADR-0037: test micro F1 0.985, 0 accepted wrong) |
| 5 | Model training on the RTX 4060 (LoRA fine-tuning of the small LLM, LiLT, Donut, small vision models) | **Moved to the end** (your decision, 2026-10-27): the GPU is not in this laptop yet; done after Phase 6 |
| 6 (done) | More document types, deployment | Every page and splitting (6.0-6.1, ADR-0038), credit and delivery notes (6.2, ADR-0039), bench-v1 (6.3, ADR-0040), recalibration (E32, ADR-0041), deployment on this laptop (6.4, ADR-0042), security basics (6.5, ADR-0043); bench-v1 test run once (ADR-0044): 0 of 99 accepted wrong, held-out layouts F1 0.70 (all reviewed). Next: Phase 5 when the RTX 4060 is in |

---

## 8. Glossary

| Word | Meaning |
|---|---|
| **Agreement** | The share of OCR views (and engines) that read a word the same way. 1.0 = all agreed |
| **AUROC** | How well a score separates right from wrong: 1.0 perfect, 0.5 a coin flip |
| **Blob** | A stored file, named by its fingerprint |
| **Bootstrap interval** | A range for a measured number: the measurement repeated on resampled documents to see how much it could vary |
| **Calibrated confidence** | A probability that means what it says: of values at 0.9, about 9 in 10 are right |
| **Consensus** | The vote between views that gives each word its final text |
| **ECE** | Expected calibration error: the average gap between stated confidence and actual accuracy (0 is perfect) |
| **Evidence** | The words (and their boxes) a value was read from |
| **Homography** | A perspective transform: flattens a tilted photo of a page into a straight rectangle |
| **Inferred** | Computed by a rule from other values (for example, CGST + SGST), not printed. Never auto-accepted |
| **OCR** | Optical character recognition: turning an image of text into text |
| **Otsu** | An automatic way to pick the brightness that separates ink from paper |
| **psm** | Tesseract's "page segmentation mode": 3 = whole page, 7 = one line, 8 = one word, 11 = scattered text |
| **Rule of three** | With 0 errors in n cases, the true error rate is below about 3/n (95% confidence) |
| **Silent error** | A document accepted with a wrong value: the one thing the system must never do |
| **Token** | A word with its box, agreement and reading method: the input to extraction |
| **Verified (line items)** | Every row has an amount, they sum exactly to the subtotal, and no row check failed |
| **View** | A processed copy of the page (enlarged, sharpened, black-and-white…) read separately |
