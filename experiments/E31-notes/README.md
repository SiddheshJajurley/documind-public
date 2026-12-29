# E31: credit notes and delivery notes

**Question.** Stage 6.2 makes credit notes and delivery notes types of their own (ADR-0039). Are
they routed right, are their fields and quantities read right, and is a wrong one ever accepted?

**Setup** (2026-10-27): 114 files from `synth.notes`, `synth.other_documents` and invoices, the full
default pipeline (text-layer check, OCR for scans, LLM off), DMY dates. Reproduce:
`python experiments/E31-notes/run.py` (about 15 minutes).

## Results

| Files | Count | Documents | Routed right | Fields right / wrong / missed | Accepted | **Accepted wrong** | Items verified |
|---|---|---|---|---|---|---|---|
| Credit notes, plain amounts | 10 | 10 | 10 | 80 / 0 / 0 | 10 | **0** | 10 |
| Credit notes, "-1,234.56" | 10 | 10 | 10 | 80 / 0 / 0 | 10 | **0** | 10 |
| Credit notes, "(1,234.56)" | 10 | 10 | 10 | 80 / 0 / 0 | 10 | **0** | 10 |
| Credit notes, "CR" after the total | 10 | 10 | 10 | 80 / 0 / 0 | 10 | **0** | 10 |
| Delivery notes with a total quantity | 27 | 27 | 27 | 162 / 0 / 0 | 27 | **0** | 27 |
| Delivery notes without one | 13 | 13 | 13 | 65 / 0 / 0 | 0 | **0** | 0 |
| Bare look-alikes (an invoice retitled), credit | 6 | 6 | 6 | - | 0 | **0** | 6 |
| Bare look-alikes, delivery | 6 | 6 | 6 | - | 0 | **0** | 0 |
| Batches: invoice + credit note + delivery note | 6 | 18 | 18 | 118 / 0 / 0 | 16 | **0** | 16 |
| Scanned credit notes | 8 | 8 | 8 | 63 / 0 / 1 | 0 | **0** | 8 |
| Scanned delivery notes | 8 | 8 | 8 | 45 / 0 / 0 | 0 | **0** | 4 |
| **All** | **114** | **126** | **126** | **773 / 0 / 1** | **83** | **0** | **101** |

- Every delivery quantity was read right except one, on a scan; R-QTY-002 caught it (the sum no
  longer matched the total quantity).
- Delivery notes without a printed total quantity go to review: nothing can check their quantities
  (25 `line_items_unverified` reasons, including the 2 such notes in the batches).
- Bare look-alikes: the retitled invoice has no original invoice number (credit) or no total
  quantity (delivery), so the type's own requirements send it to review.
- Scans are reviewed because numbers read by OCR are (ADR-0026), now also order references and
  original invoice numbers.

**Regression.** 146 text invoices, receipts, look-alikes and long invoices gave identical output
before and after the change. Routing on E28's text set plus the retyped look-alikes: 122/122.

## Limits

- Generated documents only, in one layout family per type.
- One quantity column; real delivery notes often print "ordered" and "delivered".
- "CR" after an amount is not recorded as a sign (the value is still right).
