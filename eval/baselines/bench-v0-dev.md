# bench-v0-dev: evaluation report

- 60 documents, splits dev; created 2026-10-27T10:11:59+00:00; 590.4 s.
- Manifest sha256 `5cd3d0ada48a08c8…`; config sha256 `901c81efaf00150a…`; DocuMind 0.1.0, OCR tesseract 5.5.0 + rapidocr 3.10.0 (PP-OCRv6 small, onnxruntime), comparators fields-v0.

## Safety

- Accepted: 20 of 60 (33.3%, 95% CI 21.7–45.0%).
- **Accepted with a wrong field: 0** (95% upper bound 15.0%, rule of three).
- **Line items verified but wrong: 0**.

## Fields

| Field | TP | FP | FN | TN | Precision | Recall | F1 (95% CI) | Wrong-value rate |
|---|---|---|---|---|---|---|---|---|
| supplier_name | 56 | 4 | 4 | 0 | 0.933 | 0.933 | 0.933 [0.867, 0.983] | 0.067 |
| document_number | 58 | 1 | 2 | 0 | 0.983 | 0.967 | 0.975 [0.932, 1.000] | 0.017 |
| date | 58 | 0 | 2 | 0 | 1.000 | 0.967 | 0.983 [0.957, 1.000] | 0.000 |
| due_date | 38 | 0 | 2 | 20 | 1.000 | 0.950 | 0.974 [0.930, 1.000] | 0.000 |
| currency | 40 | 0 | 0 | 20 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| subtotal | 58 | 1 | 2 | 0 | 0.983 | 0.967 | 0.975 [0.932, 1.000] | 0.017 |
| tax | 59 | 1 | 1 | 0 | 0.983 | 0.983 | 0.983 [0.950, 1.000] | 0.017 |
| total | 60 | 0 | 0 | 0 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| amount_paid | 20 | 0 | 0 | 40 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |

Micro F1 0.978 [0.966, 0.990]; macro F1 0.980 [0.969, 0.991]; wrong-value rate 0.015.

## Line items (v0: amount-multiset matching)

- Documents with every row exact: 52 of 60; row recall 0.977, row precision 0.987; status {'verified': 49, 'unverified': 11}.

## Field confidence (calibration)

- 454 fields with a value, 7 wrong; ECE 0.005, AUROC 0.980.
- Threshold 0.925: 0.980 of fields kept, 1 wrong among them (error rate 0.002).

## By reading path

| Path | Documents | Accepted | Accepted wrong | Micro F1 | Median s |
|---|---|---|---|---|---|
| photo | 20 | 0 | 0 | 1.000 | 31.7537 |
| scan_ocr | 20 | 0 | 0 | 0.936 | 32.3689 |
| text_layer | 20 | 20 | 0 | 1.000 | 1.8799 |

Decisions: {'accept': 20, 'retake_photo': 6, 'human_review': 34}. Top review reasons: {'document_number:ocr_document_number_unchecked': 34, 'line_items_unverified': 7, 'numbers_unreadable': 6, 'document_number:uncertain_ocr': 5, 'supplier_name:uncertain_ocr': 4, 'supplier_name:low_field_confidence': 3, 'marginal_resolution': 2, 'subtotal:failed:R-ARITH-002': 2}.

Errors listed per document in the JSON report: 13.
