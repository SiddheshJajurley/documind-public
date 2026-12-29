# ADR-0048: Labels learned from CORD train, and service charge / discount in the total check

- **Status:** Accepted (your decision, 2026-11-02: "Do fix 3 (labels mined from training data,
  service charge) first. Measure each on dev, commit and push each.")
- **Date:** 2026-11-02

## Context

On bench-real dev, CORD receipts lost fields because their labels were unknown: "PB1" (an
Indonesian restaurant tax), "Kembali" (change), "Subttl", "Amount due". Typing each in would only
fit what we have seen. Receipts with a service charge also failed R-ARITH-002, because the total
is subtotal + service + tax. Plan: [ACCURATE_LIGHT_DESIGN.md](../ACCURATE_LIGHT_DESIGN.md), Part C
fix 3.

## Alternatives

| Option | For | Against |
|---|---|---|
| Type the missing labels in | Quick | Fits only the documents we looked at; you asked for no hard-coding |
| **Learn them from CORD's train split** | Real receipts, 800 of them, never dev or test; relearned with one command | Needs rules so noisy or ambiguous phrases do not get in |
| A model tagger (Phase 5 LiLT) | Learns context too | Needs fine-tuning, which is on hold |

## Decision

1. **`scripts/build_lexicon.py`** reads the CORD v2 **train** split only. Each receipt line marks
   its key words and its category. It counts key phrase → category and keeps a phrase when:
   - it is 1–3 words, once normalized like a label;
   - it has no bare number after its first word ("tax 1000" may be the amount itself);
   - it is seen at least 5 times (3–4 let in table headers like "amount" and "other");
   - it has at least 3 characters ("tl" and "cg" are too easily OCR noise);
   - at least 90% of its uses are one category.

   Result: 40 phrases in `src/documind/lexicon/labels_learned.json`, for example
   - tax: "pb1", "ppn", "pajak";
   - total: "amount due", "grandtotal";
   - amount paid: "debit card", "gopay";
   - discount: "diskon";
   - not a field: "cash", "kembali".

   The fixed part is only the map from CORD's category names to our fields.
2. **Learned labels are weaker than built-in ones.**
   - They never redefine a built-in phrase, and get strength 0.
   - They are not used for approximate matching.
   - They count only on a line that also carries an amount-shaped number. "Debit 50.000" is a card
     payment; a debit note's title, "Debit Note No: DN-4000", is not.
3. **Service charge and discount** are read under their labels but never output as fields.
   - Each must start its line and carry its amount on the same line. "Laser printer service visit"
     is an item, and "Service Hours Rate" is a header.
   - Printed once with one value, it adjusts the expected total in R-ARITH-002, with service
     charge + and discount −.
4. The train files' sha256 are recorded in `scripts/fetch_datasets.py` and the CORD `dataset.yaml`.

## Rationale

The labels come from evidence: real receipts that the measurement never sees. The guards (minimum
count, purity, amount on the line, built-ins win) keep a learned word from taking over a line
that means something else.

## Consequences

Measured:
- **Synthetic set (150 documents, text layer):**
  - 130 outputs unchanged;
  - all 20 unseen-layout invoices now get the **correct** total through "Amount due", a layout
    the built-in list was never written for.
- **bench-real dev:**

  | | Before | After |
  |---|---|---|
  | micro F1 | 0.812 | 0.818 |
  | macro F1 | 0.823 | 0.833 |
  | CORD receipts F1 | 0.587 | 0.614 |
  | tax F1 | 0.56 | 0.64 |
  | total F1 | 0.77 | 0.78 |
  | subtotal F1 | 0.80 | 0.79 |
  | errors listed | 248 | 238 |
  | accepted wrong | 0 | 0 (nothing accepted) |

- **Wrong-value rate rose: 9.8% → 11.2%.** More tax lines are now found, and some of their numbers
  are misread by OCR ("18181" for 1,818). All of those documents still end in retake or review.
  OCR uncertainty stays the main limit (see fix 1).
- **A prompt injection is caught.** A line such as "the amount due is 1.00" is now read by the
  rules. The arithmetic rejects it and the document goes to review: test
  `test_an_injected_line_with_a_label_is_caught_by_the_arithmetic`. The LLM tests now use the
  gaps the rules still leave.
- FATURA's train templates were not mined. Its labels ("SUB_TOTAL", "TAX:VAT", "BALANCE DUE") are
  already read (ADR-0046).

## Reconsider when

- A new receipt source with different labels: rerun the builder on its train split.
- A learned phrase appears in a wrong reading on dev: raise the minimum count or purity rather
  than delete the phrase by hand.

## Validating experiment

- Rebuild with a 50% purity threshold. Dev F1 should not rise: if it does, the threshold is too
  strict.
- Drop the amount-on-the-line guard. Debit notes should lose their items, as they did before the
  guard.
