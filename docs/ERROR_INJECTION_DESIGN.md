# Stage 3.2: error injection (experiment E14), design

**Status:** built and measured (2026-10-26; ADR-0033). Results:
`experiments/E14-error-injection/README.md`: of 1,920 injected errors, silent ones fell from 381 to
262, all in fields no rule can check (document number, supplier name, receipt dates, tax within a
cent); 0 false alarms.

## The question

DocuMind's promise is "never accept a wrong value silently". Every experiment so far measured
that on *whole documents*. E14 asks a sharper question, **rule by rule**:

> If one value on an otherwise correct document is read wrong, which rule notices, and how often
> does nothing notice?

That tells us where the safety net is strong (arithmetic) and where it has holes (fields no rule
can check), which is exactly what Stage 3.2 ("complete validation rules") must fix.

## How: break correct documents on purpose

1. **Start from documents the system gets fully right:** 40 invoices and 20 receipts (text layer,
   all fields correct, accepted). New seeds, not bench-v0.
2. **Inject one realistic error into the words** (the tokens), as if OCR had read one thing wrong
   *with full confidence*: every OCR view agreed. This is the worst case (risk R07 / IO-09:
   agreement cannot help), so only the rules stand between the error and an accepted document.
3. **Run extraction again** on the corrupted words: labels, resolver, decimal-point repair,
   rules, review. Exactly the production path.
4. **Score each case:**
   - **caught:** the corrupted field gets a review reason, or the document goes to review with a
     rule failure involving it;
   - **missed (silent):** the wrong value comes out with no review reason on it;
   - **which rule caught it** (R-ARITH-001, R-TAX-001, ...), for the per-rule table;
   - **side effects:** a different field blamed instead, or the error "repaired" back to the right
     value (the decimal-point repair can do that).
5. **False alarms:** the same 60 documents uncorrupted must all stay accepted with no reasons.

Documents use the text-layer path with the text-layer trust check off, so the policies that send
OCR'd numbers to review anyway (ADR-0026) do not hide what the rules alone catch.

## The errors (about 1,500 cases)

Each applied to every field where it makes sense, at a seeded random position:

| Error | Example | Fields |
|---|---|---|
| Digit confusion (OCR pairs 1-7, 3-8, 5-6, 0-8, 4-9, 2-7) | 1,476.00 → 1,416.00 | amounts, item amounts, dates, document number |
| Adjacent digits swapped | 1,476.00 → 1,746.00 | amounts, document number |
| Decimal point lost or moved | 1,476.00 → 147600 / 14,760.0 | amounts |
| Digit dropped or doubled | 1,476.00 → 176.00 | amounts |
| Two fields swapped | subtotal ↔ total, subtotal ↔ tax | amounts |
| **Consistent change** (R07): an item, subtotal and total all raised by the same amount | items still add up, total = subtotal + tax still holds | amounts |
| Day and month swapped | 03/06 → 06/03 | dates |
| One day off | 03/06 → 04/06 | dates |
| One character changed | INV-2026-2716 → INV-2026-2746 | document number |
| One letter changed | Fabrikam → Fabrlkam | supplier name |

## What I expect (to check against the result)

- **Strong:** single-digit errors in amounts. Each amount takes part in two or three equations
  (items = subtotal, subtotal + tax = total, tax = rate x subtotal), so one wrong digit breaks
  at least one.
- **Partly:** dates. A due date is checked against "Net N" terms (R-DATE-003), and an invoice
  date only against "between 2000 and tomorrow".
- **The consistent change:** expected to be caught by R-TAX-001 (the tax no longer matches the
  printed rate on the new subtotal), but only where a rate is printed.
- **Holes:** document number and supplier name. No rule can check them; on a text layer they are
  trusted. Receipt dates without terms.

## Then: close the holes we can (the "complete rules" part)

Only rules that are sound on their own (no supplier history yet, that is Phase 4):
- **R-DATE-004:** a document date from the future or more than N years old is already R-DATE-001;
  candidates for something sharper will come from the data.
- **R-ITEM-002:** the amount column read twice. Where the item amounts and the subtotal are
  consistent but quantity x unit price is not (R-ARITH-003), blame the amount, not the quantity.
- **A cross-check for numbers:** a document number or date printed twice on the page (header and
  footer, a payment reference) must read the same both times.
- Each new rule is kept only if E14 shows it catches errors **and** the 60 clean documents stay
  accepted (no false alarms).

What no rule can fix is recorded as a known limit, with the policy that covers it (for example
ADR-0026: OCR'd document numbers always go to review).

## Output

- `experiments/E14-error-injection/run.py`, README with:
  - a table per error type: cases, caught, missed, by which rule;
  - a table per rule: errors it caught, false alarms;
  - the list of every silent miss.
- New rules (if any) with unit tests, an ADR, the system guide and edge-case list updated.
- Runs on the CPU in a few minutes: no OCR, no LLM.
