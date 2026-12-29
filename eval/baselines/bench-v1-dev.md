# bench-v1-dev: evaluation report

- 213 documents, splits dev; created 2026-10-29T08:30:22+00:00; 817.6 s.
- Manifest sha256 `1c56de1b697494c1…`; config sha256 `901c81efaf00150a…`; DocuMind 0.1.0, OCR tesseract 5.5.0 + rapidocr 3.10.0 (PP-OCRv6 small, onnxruntime), comparators fields-v1.

## Safety

- Accepted: 105 of 213 (49.3%, 95% CI 43.2–55.9%).
- **Accepted with a wrong field: 0** (95% upper bound 2.9%, rule of three).
- **Line items verified but wrong: 0**.
- Accepted wrong, by cause: field 0, document type 0, split 0, delivered quantity 0; look-alikes accepted 0.
- Files: 190, split into exactly the right documents: 190.

## Fields

| Field | TP | FP | FN | TN | Precision | Recall | F1 (95% CI) | Wrong-value rate |
|---|---|---|---|---|---|---|---|---|
| supplier_name | 181 | 12 | 22 | 0 | 0.938 | 0.892 | 0.914 [0.875, 0.947] | 0.062 |
| document_number | 186 | 6 | 17 | 0 | 0.969 | 0.916 | 0.942 [0.911, 0.968] | 0.031 |
| date | 186 | 2 | 17 | 0 | 0.989 | 0.916 | 0.951 [0.927, 0.975] | 0.011 |
| due_date | 81 | 2 | 15 | 107 | 0.976 | 0.844 | 0.905 [0.849, 0.951] | 0.024 |
| currency | 131 | 0 | 0 | 72 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| subtotal | 152 | 1 | 12 | 39 | 0.994 | 0.927 | 0.959 [0.934, 0.981] | 0.006 |
| tax | 159 | 4 | 5 | 39 | 0.976 | 0.970 | 0.973 [0.945, 0.994] | 0.025 |
| total | 151 | 3 | 13 | 39 | 0.981 | 0.921 | 0.950 [0.917, 0.976] | 0.019 |
| amount_paid | 33 | 0 | 0 | 170 | 1.000 | 1.000 | 1.000 [1.000, 1.000] | 0.000 |
| original_invoice_number | 33 | 0 | 2 | 168 | 1.000 | 0.943 | 0.971 [0.921, 1.000] | 0.000 |
| order_reference | 37 | 2 | 2 | 164 | 0.949 | 0.949 | 0.949 [0.868, 1.000] | 0.051 |
| delivery_address | 33 | 5 | 6 | 164 | 0.868 | 0.846 | 0.857 [0.730, 0.966] | 0.132 |
| total_quantity | 30 | 0 | 1 | 172 | 1.000 | 0.968 | 0.984 [0.946, 1.000] | 0.000 |

Micro F1 0.949 [0.932, 0.966]; macro F1 0.950 [0.930, 0.968]; wrong-value rate 0.026.

## Line items (v0: amount-multiset matching)

- Documents with every row exact: 117 of 128; row recall 0.970, row precision 0.995; status {'verified': 176, 'unverified': 32, 'absent': 5}.

## Field confidence (calibration)

- 1430 fields with a value, 37 wrong; ECE 0.009, AUROC 0.820.
- Threshold 0.925: 0.943 of fields kept, 11 wrong among them (error rate 0.008).

## By reading path

| Path | Documents | Accepted | Accepted wrong | Micro F1 | Median s |
|---|---|---|---|---|---|
| photo | 25 | 0 | 0 | 1.000 | 17.1925 |
| scan_ocr | 49 | 0 | 0 | 0.905 | 21.2893 |
| text_layer | 139 | 105 | 0 | 0.957 | 1.0914 |

## By group

| Group | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| batch | 33 | 33 | 31 | 0 | 1.000 | 31 |
| credit_scan | 10 | 10 | 0 | 0 | 0.923 | 9 |
| credit_text | 20 | 20 | 20 | 0 | 1.000 | 20 |
| delivery_scan | 10 | 10 | 0 | 0 | 0.780 | 4 |
| delivery_text | 20 | 20 | 14 | 0 | 1.000 | 14 |
| hostile | 10 | 10 | 3 | 0 | 0.875 | 9 |
| invoice_scan | 25 | 25 | 0 | 0 | 0.921 | 20 |
| invoice_text | 25 | 25 | 25 | 0 | 1.000 | 25 |
| invoice_unseen_layout | 10 | 10 | 0 | 0 | 0.400 | 0 |
| long_scan | 3 | 3 | 0 | 0 | 1.000 | 0 |
| long_text | 12 | 12 | 12 | 0 | 1.000 | 12 |
| look_alike | 10 | 10 | 0 | 0 | — | 10 |
| receipt_photo | 25 | 25 | 0 | 0 | 1.000 | 22 |

## By document type

| Type | Documents | Routed right | Accepted | Accepted wrong | Micro F1 | Items verified |
|---|---|---|---|---|---|---|
| credit_note | 35 | 35 | 25 | 0 | 0.978 | 34 |
| delivery_note | 39 | 39 | 21 | 0 | 0.942 | 25 |
| invoice | 96 | 96 | 51 | 0 | 0.924 | 77 |
| other | 10 | 10 | 0 | 0 | — | 10 |
| receipt | 33 | 33 | 8 | 0 | 1.000 | 30 |

## Routing (gold type: routed types)

- credit_note: {'credit_note': 35}
- delivery_note: {'delivery_note': 39}
- invoice: {'invoice': 96}
- other: {'other': 10}
- receipt: {'receipt': 33}

Decisions: {'accept': 105, 'human_review': 90, 'retake_photo': 18}. Top review reasons: {'document_number:ocr_document_number_unchecked': 56, 'line_items_unverified': 27, 'supplier_name:low_field_confidence': 26, 'R-REQ-001:fail': 21, 'document_number:required_field_missing': 18, 'numbers_unreadable': 17, 'date:required_field_missing': 12, 'document_number:uncertain_ocr': 10}.

Errors listed per document in the JSON report: 118.
