"""Documents that look like invoices but are not (Stage 3.5, experiment E28).

Each is a synthetic invoice with its title and invoice-only wording changed, so the layout,
amounts and supplier look exactly like an invoice. A router that keys on "has a total and a
number" would call them invoices; they must come out as `other`.
"""

from __future__ import annotations

from dataclasses import replace

from documind.synth.invoice import PAGE_HEIGHT_PT, PAGE_WIDTH_PT, make_invoice
from documind.synth.pdf import write_pdf

# kind: (title, replacements for the invoice's own wording)
OTHER_KINDS = {
    "quotation": (
        "QUOTATION",
        {"Invoice No:": "Quote No:", "Due date:": "Valid until:", "Payment terms:": "Validity:"},
    ),
    "purchase_order": (
        "PURCHASE ORDER",
        {"Invoice No:": "PO No:", "Due date:": "Delivery date:", "Payment terms:": "Terms:"},
    ),
    "debit_note": ("DEBIT NOTE", {"Invoice No:": "Debit Note No:"}),
    "statement": ("STATEMENT OF ACCOUNT", {"Invoice No:": "Account No:"}),
    # The hardest: the word "invoice" and an invoice number, but not a demand for payment.
    "pro_forma": ("PRO FORMA INVOICE", {}),
}
# Since Stage 6.2 these are types of their own (synth.notes makes proper ones). These bare
# versions, an invoice with the title and number label changed, lack what the type requires
# (the original invoice; a total quantity) and must go to review, never be accepted.
RETYPED_KINDS = {
    "credit_note": (
        "CREDIT NOTE",
        {"Invoice No:": "Credit Note No:", "Due date:": "Refund by:"},
    ),
    "delivery_note": (
        "DELIVERY NOTE",
        {"Invoice No:": "Delivery No:", "Due date:": "Delivered:", "Payment terms:": "Carrier:"},
    ),
}


def make_other(seed: int, kind: str) -> bytes:
    title, swaps = OTHER_KINDS[kind] if kind in OTHER_KINDS else RETYPED_KINDS[kind]
    invoice = make_invoice(seed)
    runs = []
    for run in invoice.runs:
        text = title if run.text == "INVOICE" else run.text
        for old, new in swaps.items():
            text = text.replace(old, new)
        runs.append(replace(run, text=text))
    return write_pdf(runs, invoice.font, PAGE_WIDTH_PT, PAGE_HEIGHT_PT)
