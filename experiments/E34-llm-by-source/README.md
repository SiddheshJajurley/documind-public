# E34: when can the local LLM be trusted?

2026-12-23. Qwen3.5-2B Q4 on the laptop's CPU, fill mode, 83 development and train documents on
which the rules left a gap. Question from ADR-0032: is the LLM reliable only on exact PDF text?

| Values the LLM filled | Documents | Right | Wrong | Cannot be scored |
|---|---|---|---|---|
| Exact PDF text | 32 | 119 | 6 | 12 |
| Words read by OCR | 51 | 35 | 21 | 37 |
| - synthetic PDFs | 22 | 110 | 0 | 0 |
| - public PDFs | 10 | 9 | 6 | 12 |
| - FATURA invoices (OCR) | 24 | 22 | 2 | 22 |
| - CORD receipts (OCR) | 16 | 9 | 15 | 14 |

(The four indented rows are parts of the first two; bench-v0/v1 OCR, scans and photos are the rest.)

"Text only" is the wrong rule: PDF text looks perfect only because most of it is synthetic. The
recorded answers replayed under each candidate rule:

| Rule | Right kept | Wrong kept |
|---|---|---|
| Today | 154 | 27 |
| Text PDFs only | 119 | 6 |
| Not on receipts | 145 | 15 |
| **Withdraw amounts that fail the arithmetic** | **140** | **7** |
| The last two together | 135 | 7 |

All 20 wrong amounts failed the arithmetic. The 7 left are document numbers. No filled value was
accepted automatically, before or after. Median answer 24 s, on a laptop also doing other work;
2 of 83 took more than the client's 180 s limit (then the rules' result is used).

One document (an AWS invoice in invoice2data) is accepted by the rules alone and goes to review
when the LLM fills its subtotal and due date.
