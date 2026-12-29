# bench-v1-test: evaluation report

- 227 documents, splits test; created 2026-10-29T06:08:59+00:00; 958.0 s.
- Manifest sha256 `0defa7481addcfc5…`; config sha256 `901c81efaf00150a…`; DocuMind 0.1.0, OCR tesseract 5.5.0 + rapidocr 3.10.0 (PP-OCRv6 small, onnxruntime), comparators fields-v1.

## Safety

- Accepted: 99 of 227 (43.6%, 95% CI 36.6–50.2%).
- **Accepted with a wrong field: 0** (95% upper bound 3.0%, rule of three).
- **Line items verified but wrong: 1**.
- Accepted wrong, by cause: field 0, document type 0, split 0, delivered quantity 0; look-alikes accepted 0.
- Files: 210, split into exactly the right documents: 210.

## Fields

| Field | TP | FP | FN | TN | Precision | Recall | F1 (95% CI) | Wrong-value rate |
|---|---|---|---|---|---|---|---|---|
| supplier_name | 191 | 16 | 26 | 0 | 0.923 | 0.880 | 0.901 [0.861, 0.941] | 0.077 |
| document_number | 185 | 13 | 32 | 0 | 0.934 | 0.853 | 0.892 [0.850, 0.928] | 0.066 |
| date | 199 | 1 | 18 | 0 | 0.995 | 0.917 | 0.954 [0.932, 0.975] | 0.005 |
| due_date | 93 | 1 | 11 | 113 | 0.989 | 0.894 | 0.939 [0.902, 0.974] | 0.011 |
| currency | 143 | 1 | 2 | 71 | 0.993 | 0.986 | 0.990 [0.975, 1.000] | 0.007 |
| subtotal | 146 | 3 | 29 | 42 | 0.980 | 0.834 | 0.901 [0.859, 0.934] | 0.020 |
| tax | 166 | 5 | 9 | 42 | 0.971 | 0.949 | 0.960 [0.931, 0.986] | 0.029 |
| total | 155 | 3 | 20 | 42 | 0.981 | 0.886 | 0.931 [0.897, 0.959] | 0.019 |
| amount_paid | 28 | 1 | 2 | 187 | 0.966 | 0.933 | 0.949 [0.864, 1.000] | 0.035 |
| original_invoice_number | 33 | 1 | 8 | 176 | 0.971 | 0.805 | 0.880 [0.785, 0.951] | 0.029 |
| order_reference | 41 | 1 | 1 | 175 | 0.976 | 0.976 | 0.976 [0.919, 1.000] | 0.024 |
| delivery_address | 35 | 4 | 7 | 175 | 0.897 | 0.833 | 0.864 [0.750, 0.951] | 0.103 |
| total_quantity | 26 | 0 | 8 | 183 | 1.000 | 0.765 | 0.867 [0.762, 0.943] | 0.000 |

Micro F1 0.928 [0.909, 0.946]; macro F1 0.923 [0.901, 0.944]; wrong-value rate 0.034.

## Line items (v0: amount-multiset matching)

- Documents with every row exact: 123 of 143; row recall 0.926, row precision 0.994; status {'verified': 179, 'unverified': 34, 'absent': 14}.

## Field confidence (calibration)

- 1491 fields with a value, 50 wrong; ECE 0.016, AUROC 0.749.
- Threshold 0.925: 0.936 of fields kept, 28 wrong among them (error rate 0.020).

## By reading path

| Path | Documents | Accepted | Accepted wrong | Micro F1 | Median s |
|---|---|---|---|---|---|
| photo | 25 | 0 | 0 | 0.983 | 20.1563 |
| scan_ocr | 49 | 0 | 0 | 0.915 | 26.7331 |
| text_layer | 153 | 99 | 0 | 0.923 | 1.2256 |

## By group

| Group | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| batch | 27 | 27 | 25 | 0 | 1.000 | 25 |
| credit_scan | 10 | 10 | 0 | 0 | 0.925 | 9 |
| credit_text | 20 | 20 | 20 | 0 | 1.000 | 20 |
| delivery_scan | 10 | 10 | 0 | 0 | 0.840 | 7 |
| delivery_text | 20 | 20 | 14 | 0 | 1.000 | 14 |
| heldout_credit_note | 7 | 7 | 0 | 0 | 0.714 | 7 |
| heldout_delivery_note | 6 | 6 | 0 | 0 | 0.353 | 0 |
| heldout_invoice | 7 | 7 | 0 | 0 | 0.857 | 0 |
| hostile | 10 | 10 | 3 | 0 | 0.875 | 9 |
| invoice_scan | 25 | 25 | 0 | 0 | 0.939 | 19 |
| invoice_text | 25 | 25 | 25 | 0 | 1.000 | 25 |
| invoice_unseen_layout | 10 | 10 | 0 | 0 | 0.400 | 0 |
| long_scan | 3 | 3 | 0 | 0 | 0.851 | 0 |
| long_text | 12 | 12 | 12 | 0 | 1.000 | 12 |
| look_alike | 10 | 10 | 0 | 0 | — | 10 |
| receipt_photo | 25 | 25 | 0 | 0 | 0.983 | 22 |

## By document type

| Type | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| credit_note | 41 | 41 | 24 | 0 | 0.938 | 40 |
| delivery_note | 42 | 42 | 18 | 0 | 0.888 | 25 |
| invoice | 104 | 104 | 52 | 0 | 0.921 | 77 |
| other | 10 | 10 | 0 | 0 | — | 10 |
| receipt | 30 | 30 | 5 | 0 | 0.986 | 27 |

## Familiar vs held-out layouts

| Layout | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| familiar | 207 | 207 | 99 | 0 | 0.948 | 172 |
| heldout | 20 | 20 | 0 | 0 | 0.696 | 7 |

## Routing (gold type: routed types)

- credit_note: {'credit_note': 41}
- delivery_note: {'delivery_note': 42}
- invoice: {'invoice': 104}
- other: {'other': 10}
- receipt: {'receipt': 30}

Decisions: {'accept': 99, 'human_review': 111, 'retake_photo': 17}. Top review reasons: {'document_number:ocr_document_number_unchecked': 55, 'R-REQ-001:fail': 40, 'supplier_name:low_field_confidence': 29, 'line_items_unverified': 26, 'document_number:required_field_missing': 26, 'numbers_unreadable': 17, 'date:required_field_missing': 16, 'document_number:uncertain_ocr': 14}.

Errors listed per document in the JSON report: 181.
