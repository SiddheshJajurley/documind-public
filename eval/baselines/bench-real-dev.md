# bench-real-dev: evaluation report

- 150 documents, splits dev; created 2026-11-03T16:17:39+00:00; 11451.7 s.
- Manifest sha256 `c951c72f35e92db3…`; config sha256 `82b657f6a9cc680b…`; DocuMind 0.1.0, OCR tesseract 5.5.0 + rapidocr 3.10.0 (PP-OCRv6 small, onnxruntime), comparators fields-v1.

## Safety

- Accepted: 0 of 150 (0.0%, 95% CI 0.0–0.0%).
- **Accepted with a wrong field: 0**.
- **Line items verified but wrong: 2**.
- Item names on matched rows: 59 of 131 right; corrected 1 (1 right after correction, 0 right before and wrong after).
- Accepted wrong, by cause: field 0, document type 0, split 0, delivered quantity 0; look-alikes accepted 0.
- Files: 150, split into exactly the right documents: 150.

## Fields

| Field | TP | FP | FN | TN | Precision | Recall | F1 (95% CI) | Wrong-value rate |
|---|---|---|---|---|---|---|---|---|
| supplier_name | 25 | 15 | 15 | 0 | 0.625 | 0.625 | 0.625 [0.486, 0.775] | 0.375 |
| document_number | 47 | 0 | 3 | 0 | 1.000 | 0.940 | 0.969 [0.925, 1.000] | 0.000 |
| date | 50 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| due_date | 40 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| currency | 31 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| subtotal | 70 | 6 | 31 | 0 | 0.921 | 0.693 | 0.791 [0.711, 0.857] | 0.079 |
| tax | 36 | 12 | 30 | 0 | 0.750 | 0.545 | 0.632 [0.518, 0.742] | 0.250 |
| total | 104 | 16 | 42 | 0 | 0.867 | 0.712 | 0.782 [0.716, 0.837] | 0.133 |
| amount_paid | 0 | 0 | 0 | 0 | — | — | —  | — |
| original_invoice_number | 0 | 0 | 0 | 0 | — | — | —  | — |
| order_reference | 0 | 0 | 0 | 0 | — | — | —  | — |
| delivery_address | 0 | 0 | 0 | 0 | — | — | —  | — |
| total_quantity | 0 | 0 | 0 | 0 | — | — | —  | — |

Micro F1 0.826 [0.781, 0.861]; macro F1 0.850 [0.818, 0.878]; wrong-value rate 0.108.

## Line items (v0: amount-multiset matching)

- Documents with every row exact: 34 of 97; row recall 0.569, row precision 0.688; status {'unverified': 75, 'verified': 36, 'absent': 39}.
- Verified but wrong: `cord-dev-020` pages (1, 1) (retake_photo): gold rows not found ['10000.00', '5000.00'], rows not in the gold ['0.00'].
- Verified but wrong: `cord-dev-099` pages (1, 1) (retake_photo): gold rows not found ['0.00'], rows not in the gold [].

## Field confidence (calibration)

- 452 fields with a value, 49 wrong; ECE 0.060, AUROC 0.784.
- Threshold 0.925: 0.648 of fields kept, 14 wrong among them (error rate 0.048).

## By reading path

| Path | Documents | Accepted | Accepted wrong | Micro F1 | Median s |
|---|---|---|---|---|---|
| photo | 97 | 0 | 0 | 0.625 | 28.036 |
| rejected | 3 | 0 | 0 | — | 1622.7458 |
| scan_ocr | 50 | 0 | 0 | 0.946 | 62.5562 |

## By group

| Group | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| cord | 100 | 0 | 0 | 0 | 0.609 | 26 |
| fatura-template-06 | 5 | 4 | 0 | 0 | 1.000 | 2 |
| fatura-template-09 | 5 | 1 | 0 | 0 | 1.000 | 0 |
| fatura-template-10 | 5 | 3 | 0 | 0 | 0.821 | 0 |
| fatura-template-17 | 5 | 5 | 0 | 0 | 1.000 | 0 |
| fatura-template-18 | 5 | 4 | 0 | 0 | 0.872 | 0 |
| fatura-template-33 | 5 | 4 | 0 | 0 | 1.000 | 0 |
| fatura-template-38 | 5 | 5 | 0 | 0 | 1.000 | 2 |
| fatura-template-43 | 5 | 5 | 0 | 0 | 0.939 | 2 |
| fatura-template-47 | 5 | 4 | 0 | 0 | 1.000 | 0 |
| fatura-template-48 | 5 | 4 | 0 | 0 | 0.844 | 4 |

## By document type

| Type | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| invoice | 50 | 39 | 0 | 0 | 0.946 | 10 |
| receipt | 100 | 0 | 0 | 0 | 0.609 | 26 |

## Familiar vs held-out layouts

| Layout | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| real | 100 | 0 | 0 | 0 | 0.609 | 26 |
| unseen-template | 50 | 39 | 0 | 0 | 0.946 | 10 |

## Routing (gold type: routed types)

- invoice: {'invoice': 39, 'unknown': 11}
- receipt: {'unknown': 97, 'rejected': 3}

Decisions: {'retake_photo': 92, 'human_review': 55, 'rejected': 3}. Top review reasons: {'document_cut_off': 49, 'document_number:ocr_document_number_unchecked': 47, 'subtotal:failed:R-ARITH-002': 35, 'total:failed:R-ARITH-002': 35, 'numbers_unreadable': 33, 'supplier_name:low_field_confidence': 31, 'total:low_field_confidence': 25, 'line_items_unverified': 24}.

Errors listed per document in the JSON report: 235.
