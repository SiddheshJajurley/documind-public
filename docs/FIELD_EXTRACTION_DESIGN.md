# Field extraction: design (Stage 2, first slice)

**Goal:** turn the words that OCR (or a PDF's text layer) produced into five fields: **total,
subtotal, tax, date and document number** (receipt or invoice number). Each field gets a
status, the evidence on the page, and arithmetic checks that confirm or contradict the values.
This implements the proposal's extraction contract (E.2), the candidates-and-resolver design
(ADR-0007) and the first validation rules (section F).

## The one rule that shapes everything

**A field's value must come from text on the page, or from a documented rule. Never from a
guess.** So:

- **No label, no value.** The total is a number next to a "Total"-type label. The biggest
  number at the bottom is *not* assumed to be the total.
- **Two different readings, no rule to choose:** the field is a **conflict**, with no value,
  and both candidates are shown to a reviewer.
- **Arithmetic is used to check and to choose, never to overwrite.** If the printed total
  disagrees with the items, the disagreement is reported. The total is not "corrected".

## Pipeline

```
words (OCR consensus, or the PDF text layer)
  -> tokens      text, box, agreement between views (1.0 for a text layer)
  -> lines       tokens grouped by vertical overlap, sorted left to right
  -> labels      "TOTAL", "Grand total", "VAT 5%", "Date:", "Receipt:"... matched per line
  -> candidates  for each label: the value to its right on the same line, else just below it
  -> line items  lines above the subtotal that end with an amount; "2 x 6.88" lines attach
  -> resolver    one value -> extracted; several -> tie-breakers or conflict; none -> missing
  -> validation  items = subtotal, subtotal + tax = total (or tax included), qty x price = amount
  -> review      per field and per document, with reason codes
```

### 1. Tokens and lines

A token is a word with its box and an **agreement** score. Agreement is how many OCR views read
it the same way, so it measures OCR certainty. It is not field certainty (proposal E.3). A line
is the set of tokens whose boxes overlap vertically by at least half a height. This is
deterministic geometry that works the same on any engine's output.

### 2. Labels

A small lexicon per field, matched on normalized text (lowercase, trailing `:#.` removed), over
1 to 3 consecutive tokens:

| Field | Labels (examples) | Never confused with |
|---|---|---|
| total | grand total, total amount, total, net payable, bill amount | subtotal, total tax, total items, total qty |
| subtotal | subtotal, sub total, sub-total | |
| tax | vat, gst, cgst, sgst, igst, tax, sales tax (a rate like `5%` on the same line is kept) | total tax counts as tax, not total |
| date | date, invoice date, bill date | **due date** is a different field |
| document number | receipt, receipt no, invoice no, invoice number, bill no | |

Longer labels win over shorter ones ("grand total" beats "total"). The lexicon is plain data,
so adding a label is a one-line change with a test.

### 3. Candidates

For each label, the value is taken from:
- **the first token to its right on the same line** that parses as the right type
  (`parse_amount` for money, `parse_date` for dates, an ID pattern for numbers);
- otherwise, **the nearest token directly below** that overlaps the label horizontally,
  within 1.5 line heights. Some layouts print the label above the value.

Every candidate keeps its evidence: the value's tokens, the label's tokens, the rule that
found it, and the tokens' OCR agreement.

### 4. Line items (for the arithmetic only, in this slice)

Item lines are lines above the subtotal (or total) line that:
- end with an amount;
- contain at least one word;
- are not themselves a labelled field.

A following line shaped like `2 x 6.88` gives the quantity and unit price of the item above
it. On invoices with a header row (Description / Qty / Unit price / Amount), tokens are
assigned to columns by horizontal overlap with the header. **Rows are never merged, even when
two rows are identical** (edge case LONG-05).

### 5. Resolver

Candidates are grouped by normalized value. Then:

| Situation | Status | Value |
|---|---|---|
| no candidate | `missing` | none |
| one distinct value | `extracted` | it |
| several values, and a tie-breaker applies | `extracted` | the winner; the losers stay listed as candidates |
| several values, no tie-breaker | `conflict` | none |

The tie-breakers, in order:
1. **Arithmetic:** the only total that equals subtotal + tax, or equals the amount paid.
2. **Label strength:** "grand total" beats "total".

The rule that decided is recorded in the field.

### 6. Validation rules (deterministic)

| Rule | Check | Tolerance |
|---|---|---|
| R-ARITH-001 | sum of item amounts = subtotal | 0.01 |
| R-ARITH-002 | subtotal + tax = total (tax excluded), **or** total = subtotal (tax included) | 0.01 |
| R-ARITH-003 | quantity × unit price = item amount, per item that has both | 0.01 |
| R-TAX-001 | tax = base × rate / 100 (excluded) or total × rate / (100 + rate) (included), when a rate is printed | 0.01 |
| R-PAY-001 | amount paid ≤ total (equal: paid in full; less: partial payment, so never "correct" the total) | 0.01 |
| R-DATE-001 | date between 2000-01-01 and tomorrow | |
| R-REQ-001 | total and date are present | |

Each rule returns `pass`, `fail`, `unable_to_evaluate` (an input is missing) or
`not_applicable`. Rounding tolerances are configuration (FIN-06).

**Tax included vs excluded** (FIN-07) is decided from the page itself:
- "incl." on the tax label, or total = subtotal, means **included**;
- otherwise **excluded**.

Tax is never added twice.

### 7. Dates (the 03/04 problem)

`03/04/2026` is 3 April in India and the UK, and 4 March in the US. The order is decided by,
in turn:
1. any date on the same document whose day is above 12;
2. the deployment's configured date order (for an Indian deployment, day-month-year), recorded
   as `date_order_from_configuration` in the output;
3. otherwise the field is a **conflict** with both readings.

The order is never inferred from the user's location.

### 8. OCR confidence vs field confidence, in practice

A field needs review when **any token of its value had low OCR agreement, unless an arithmetic
rule involving that field passed.** Example: OCR was unsure about one digit of the total, but
subtotal + tax equals exactly that total. The arithmetic confirms it, so no review is needed
for that field. This is the proposal's E.3 distinction, made concrete. A calibrated
probability replaces this rule once labelled data exists (ADR-0008).

### 9. Output

A versioned JSON record, `receipt/0.1.0` (pre-1.0 because only five fields exist). Each field
has:
- value, status, raw text;
- evidence: page box normalized 0–1, text, OCR agreement;
- candidates, the rule that decided, and review state and reasons.

The record also holds the validation results and one document-level decision that combines
the photo's readability verdict with the field reviews: **accept**, **human_review** or
**retake_photo**.

Plain dataclasses for now. The proposal's Pydantic models (ADR-0012) come once you accept that
ADR. Its JSON Schema snapshot tests come with it.

## Honest limits of this slice

- **The label lexicon is English and was written knowing the synthetic generators' labels.**
  To avoid fooling ourselves, the tests also use layouts and label variants the generators
  don't produce. Real receipts will need more labels; each one should come with a test.
- **No multi-page documents, discounts, several totals with different meanings (amount due),
  or split GST yet.** These are named in docs/EDGE_CASES.md (FIN-04 to FIN-10). This slice
  builds the structure they plug into.
- **Line items are extracted only as far as the arithmetic needs.** A full line-item schema
  comes later.
