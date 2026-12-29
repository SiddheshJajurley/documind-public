# Design: phone photos of receipts (cut-off, routing, unlabelled dates, supplier)

**Status:** built (ADR-0054 to ADR-0057, 2026-11-04), with all three recommendations. Follows the bench-wild baseline
(ADR-0053: micro F1 0.48, 0 accepted wrong). Measured on the cached OCR of the 100 bench-wild dev
photos (`scripts/ocr_cache.py`, outputs in `var/` only).

**Data rule.** WildReceipt is used only to measure, as you decided. Anything learned comes from
CORD **train** (receipts) and FATURA **train** (invoices), as in fixes 3 and 4. No word lists are
typed by hand.

## 1. Cut-off: judge what is lost, not only the paper

**Measured.** 69 of 100 photos are sent to retake as `document_cut_off`. I looked at a sample:
the detector is mostly *right*. WildReceipt photos are cropped tight, and the receipt runs off
the frame, often its barcode or footer at the bottom, or a few letters at the sides. In most of
them, however, the part we need is all there: shop name, items, subtotal, tax, total.

| Check that fired (69 photos) | Photos |
|---|---|
| words at the edge + ink at the edge + an end cut | 32 |
| an end cut only | 10 |
| ink at the edge only | 9 |
| other combinations | 18 |

On 19 of the 69, the arithmetic still checks the total (subtotal + tax = total). On 24, no
total was read at all.

**Proposed.** A cut photo is still read, and the arithmetic decides what to do:
- **the total is confirmed by arithmetic** (R-ARITH-002 passes, or the items sum to the
  subtotal): human review, with the reason `document_cut_off`. The reviewer sees the values
  instead of being asked to photograph the receipt again;
- **otherwise:** retake, as today.

A cut photo is **never accepted**. That is unchanged, so this cannot add an accepted wrong value.
Expected: about 19 of the 69 move from retake to review. Field scores do not change: fields are
read either way.

## 2. Receipt routing: learn what a receipt looks like

**Measured.** 76 of 100 receipts are routed `unknown`, so receipt rules and checks do not apply.
- 40 receipts have none of the typed routing phrases ("receipt", "thank you", "cashier"...);
- 34 have one weak phrase (1 point; 2 are needed).

**What tells a receipt apart: its width in characters.** Receipt paper is narrow, so a line holds
about 30–48 characters; an A4 invoice holds 70–100. Measured as the text block's width divided by
the median character width:

| Data | 5% | median | 95% |
|---|---|---|---|
| CORD train receipts (800) | 24 | 34 | 43 |
| FATURA train invoices (150) | 30 | 79 | 94 |
| bench-wild dev receipts (100, measure only) | 33 | 42 | 59 |

**Proposed.**
- `scripts/build_routing.py` learns the width threshold from CORD train and FATURA train: the
  value that misroutes the fewest of either, weighted equally.
- In `classify`, a page **with no invoice evidence** (0 invoice points) and text narrower than the
  threshold becomes a receipt, with the signal `narrow_text`.
- Pages with invoice evidence are decided as today, so an invoice with a title is never turned
  into a receipt.

Expected: most of the 76 `unknown` receipts become `receipt`. Routing never accepts anything on
its own; all the receipt checks still apply.

## 3. Dates: glued labels and unlabelled dates

**Measured** on the 43 receipts with a gold date (found: 6):
- **Glued labels.** OCR often joins the label and the date into one word: ":9/24/2016",
  "DATE:-27-02-2014", ":21-09-15". The date parser sees one word that is not a date. This
  affects 5 or more of the 8 receipts where no date is found today.
- **No label at all.** Receipts print the date alone, next to the time. On 35 of the 43, the page
  shows **exactly one** distinct date. On 32 of those it is the gold date. Of the other 3:
  - 2 are **mistakes in my gold builder** (`make_bench_wild.py` misreads year-first dates such as
    2016-01-22);
  - 1 is an OCR misreading, "9881-1-1", which the date rules already reject as a future date.

**Proposed.**
- **Glued labels.** The date parser also tries the part of a word after its last ":" or leading
  punctuation. This is general; no words are listed.
- **Unlabelled date.** When no labelled date is found, and the page shows exactly one distinct
  date, that date is the document's date (resolution `single_date_on_page`).
  - A page with two or more dates (a purchase date and a "return by" date) is left missing:
    nothing is learned or guessed about which one is meant.
  - A date can never be confirmed by arithmetic, so its OCR agreement and the calibrated
    confidence decide review, as for every date.
- **Gold fix.** `make_bench_wild.py` reads year-first dates correctly, for dev and test gold.
  The test split has never been run. Its manifest hash, which covers images and paths, is
  unchanged.

## 4. Supplier on receipts

**Measured.** The supplier is right on 25 of 100. A line containing part of the gold name is
among the first 5 text lines on 75 of them. So the name is usually read; the rule picks the wrong
line:
- an address line ("City, ST 12345") after a stylised name;
- a logo read as junk ("AUSTR A L").

Simple rules compared on the cached photos:

| Rule (receipts) | Exactly right |
|---|---|
| today (fix 4: the line above contact lines, else the tallest top line) | 25 |
| the tallest top line | 16 |
| the first line with 3 or more letters, above the first contact line | **31** |
| the same, keeping only lines with OCR agreement ≥ A (0.713, ADR-0050) | 19 |

**Proposed.** For a page routed `receipt`: the supplier is the first line with at least 3 letters
above the first contact line (a phone number, a street number, an email or web address, or a
learned contact key). Invoices keep fix 4's rule.

**Honest limit.** The other errors are logos that OCR cannot read, and gold names that span two
lines ("shop name / branch"). A large gain needs a model that reads the logo, which Part A now
makes possible as a later proposer. The supplier always goes to review, as before.

## How it is measured

Each fix is its own commit, in this order: dates, routing, cut-off, supplier. Each is measured on:
- **bench-wild dev** (cached OCR, then one full run at the end);
- **bench-real dev:** CORD and FATURA must not get worse, with 0 accepted wrong;
- the **E25 synthetic photos** and the **150-document snapshot:** no unexplained change.

## Decisions for you

1. **Cut-off:** cut photos whose total the arithmetic confirms go to **review instead of retake**
   (recommended), or keep every cut photo as retake.
2. **Unlabelled dates:** a single date on the page becomes the document date and goes through
   the usual confidence checks (recommended), or such dates always go to review.
3. **Supplier:** include the receipt rule (recommended: +6 on dev, at no cost to invoices), or
   leave the supplier for a later logo-reading model.
