# bench-v0-test: evaluation report

- 60 documents, splits test; created 2026-10-27T10:22:17+00:00; 592.4 s.
- Manifest sha256 `7a61d115a1ea4cac…`; config sha256 `901c81efaf00150a…`; DocuMind 0.1.0, OCR tesseract 5.5.0 + rapidocr 3.10.0 (PP-OCRv6 small, onnxruntime), comparators fields-v0.

## Safety

- Accepted: 20 of 60 (33.3%, 95% CI 21.7–45.0%).
- **Accepted with a wrong field: 0** (95% upper bound 15.0%, rule of three).
- **Line items verified but wrong: 0**.

## Fields

| Field | TP | FP | FN | TN | Precision | Recall | F1 (95% CI) | Wrong-value rate |
|---|---|---|---|---|---|---|---|---|
| supplier_name | 57 | 3 | 3 | 0 | 0.950 | 0.950 | 0.950 [0.883, 1.000] | 0.050 |
| document_number | 57 | 0 | 3 | 0 | 1.000 | 0.950 | 0.974 [0.938, 1.000] | 0.000 |
| date | 60 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| due_date | 40 | 0 | 0 | 20 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| currency | 39 | 0 | 1 | 20 | 1.000 | 0.975 | 0.987 [0.955, 1.000] | 0.000 |
| subtotal | 60 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| tax | 58 | 2 | 2 | 0 | 0.967 | 0.967 | 0.967 [0.917, 1.000] | 0.033 |
| total | 60 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| amount_paid | 20 | 0 | 0 | 40 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |

Micro F1 0.985 [0.972, 0.995]; macro F1 0.987 [0.975, 0.995]; wrong-value rate 0.011.

## Line items (v0: amount-multiset matching)

- Documents with every row exact: 56 of 60; row recall 0.990, row precision 0.996; status {'verified': 54, 'unverified': 6}.

## Field confidence (calibration)

- 456 fields with a value, 5 wrong; ECE 0.005, AUROC 0.991.
- Threshold 0.925: 0.983 of fields kept, 1 wrong among them (error rate 0.002).

## By reading path

| Path | Documents | Accepted | Accepted wrong | Micro F1 | Median s |
|---|---|---|---|---|---|
| photo | 20 | 0 | 0 | 1.000 | 31.3896 |
| scan_ocr | 20 | 0 | 0 | 0.956 | 34.5426 |
| text_layer | 20 | 20 | 0 | 1.000 | 1.5615 |

Decisions: {'accept': 20, 'human_review': 34, 'retake_photo': 6}. Top review reasons: {'document_number:ocr_document_number_unchecked': 31, 'numbers_unreadable': 6, 'document_number:uncertain_ocr': 5, 'line_items_unverified': 5, 'supplier_name:uncertain_ocr': 4, 'marginal_resolution': 3, 'document_number:required_field_missing': 3, 'R-REQ-001:fail': 3}.

Errors listed per document in the JSON report: 9.
