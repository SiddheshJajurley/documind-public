# ADR-0079: An amount the LLM filled is withdrawn when the arithmetic fails

- **Status:** Accepted (deployed 2026-12-23)
- **Date:** 2026-12-23
- **Changes:** ADR-0032 (fill mode)

## Context

ADR-0032 saw the LLM do well on PDF text and badly on OCR, on very few OCR documents. The plan was
to ask it only about PDFs with exact text. E34 tested that on 83 documents: it would drop 35
right values and still keep 6 wrong ones. What separated right from wrong amounts was the
arithmetic: all 20 wrong amounts failed R-ARITH-002 or R-PAY-001.

## Decision

After validation, an amount filled by the LLM that takes part in a failed R-ARITH-002 or R-PAY-001
goes back to what the rules had (missing or in conflict), and the arithmetic is checked again.
The field keeps the review reason `llm_value_failed_arithmetic`, so withdrawing a value can never
make a document easier to accept. The LLM's answer stays in the stored result (`llm.proposed`,
`llm.used`).

The LLM is still asked about OCR documents and receipts. The setting and the prompt do not change.

## Result (the recorded answers replayed through this code)

| | Before | After |
|---|---|---|
| Right values filled | 154 | 140 |
| Wrong values filled | 27 | 7 |
| Values that cannot be scored | 49 | 24 |
| Documents whose decision changed | | 0 |

The price is 14 right values a reviewer now types. A wrong number shown as the answer is worse
than an empty field. The rule was chosen on these same 83 documents, so new documents may do
less well; the check itself is the one every invoice already goes through.

## Not done: stopping OCR early

Also in the plan: skip further OCR passes when the first agree. Measured on 5 bench-real dev pages:
the passes after the first two take 2 to 10 s of a page's 11 to 18 s, but the first two agreed on
0 to 95 % of the words, on no page on all. Clean pages already use only two passes (`plan_views`).
It would also change the agreement scores the confidence model was calibrated on. Not built.

## Verified by

`tests/unit/test_llm_fill.py`, `experiments/E34-llm-by-source`.
