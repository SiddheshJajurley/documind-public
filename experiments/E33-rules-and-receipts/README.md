# E33: why FATURA fails the rules, and whether receipts can get a proven bar

Train data only; no test split. Both scripts read the calibration cache and run no OCR.

| Script | Question | Result | Record |
|---|---|---|---|
| `analyse_rules.py` | FATURA fails R-ARITH-002 and R-DATE-002: the reading, or the data? | The data: 0 of 510 gold invoices add up; 266 of 540 are due before issue | [ADR-0065](../../docs/adr/0065-fatura-arithmetic-is-random.md) |
| `receipt_only.py` | With all 799 CORD train receipts, does a receipt-only model prove a 0.5% bar? | No: best bound 0.89–1.08% over three fold splits | [ADR-0066](../../docs/adr/0066-receipts-stay-reviewed.md) |

`receipt_only.py` needs every CORD train receipt in the cache; `scripts/build_calibration.py`
reads 300 (`CORD_TRAIN`), so set it to 800 and run its collection first (about an hour).

    .venv/Scripts/python.exe experiments/E33-rules-and-receipts/analyse_rules.py
    .venv/Scripts/python.exe experiments/E33-rules-and-receipts/receipt_only.py
