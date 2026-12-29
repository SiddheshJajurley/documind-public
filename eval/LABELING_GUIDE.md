# Labelling guide (gold labels for evaluation)

Gold labels are JSON, one file per document, next to it in `var/` (never committed). The
manifest line points to both the document and its gold file. This guide records how the
hard cases are labelled, so labels mean the same thing across documents and people.

## Format

```json
{
  "fields": {
    "supplier_name": "Northwind Paper Co",
    "document_number": "INV-2024-9959",
    "date": "2024-09-23",
    "due_date": "2024-11-07",
    "currency": "EUR",
    "subtotal": "15698.92",
    "tax": "1412.90",
    "total": "17111.82",
    "amount_paid": null
  },
  "line_items": [{"description": "...", "quantity": 9, "unit_price": "713.20", "amount": "6418.80"}]
}
```

- **Money:** a decimal string, point as separator, no grouping ("1476.00", not "1,476.00").
- **Dates:** ISO `YYYY-MM-DD`.
- **null** means *not printed on the document*, never "unknown to the labeller". A label that
  cannot be decided goes in the manifest's notes instead, and the document is left out.

## Decisions on hard cases

| Case | Label |
|---|---|
| Currency not printed anywhere (the synthetic receipts) | `currency: null`. Never inferred from the shop's country |
| Only "$" printed | `currency: null` (USD, CAD, AUD, SGD... cannot be told apart), with a note in the manifest |
| Tax-inclusive receipt ("incl. VAT 20%") | `subtotal` and `total` as printed (often equal); `tax` is the printed VAT amount |
| "Paid by card 212.54" | `amount_paid: "212.54"` |
| No due date printed, but "Net 30" | `due_date: null`. Terms alone are not a date |
| Supplier name | The trading name as printed at the top (or after "Sold by" / "Supplier"), exactly, without address or tax ID |
| Document number with a prefix ("Receipt: 0055-586") | Only the identifier: `"0055-586"` |
| A line item printed twice (two packs of milk on two rows) | Two rows. Rows are never merged |
| "2 x 6.88" under an item | `quantity: 2`, `unit_price: "6.88"`, `amount` as printed on the item row |

## Synthetic data

The generators write gold labels from the same values they print (`scripts/make_bench_v0.py`,
`scripts/make_bench_v1.py`), so synthetic labels have no labeller noise.

**Gold format v1** (bench-v1): one file per input, listing its documents in page order:
`{"documents": [{"pages": [1, 2], "kind": "invoice", "fields": {...}, "line_items": [...]}]}`.
`kind` is the type the router must find (`invoice`, `receipt`, `credit_note`, `delivery_note`,
or `other` for a look-alike, whose `fields` is `null`: only "never accepted" is scored). A
field the page does not print is `null`. Credit amounts are positive, as the output writes them.
Delivery note rows carry `quantity` only. Hostile files are labelled with what a person sees. They test the pipeline, not the guide. Real
documents (CORD, FATURA, your own) are labelled by hand with this guide, and about 10% of them
are labelled twice to estimate label noise (proposal I.3).
