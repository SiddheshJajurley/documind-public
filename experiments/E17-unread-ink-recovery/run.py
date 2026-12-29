"""E17: does unread-ink recovery fix the dropped single-digit quantities, without inventing?

    python experiments/E17-unread-ink-recovery/run.py

Same 10 clean invoices as E15 (seeds 100-109, 200 DPI, all three fonts). For each page:
one full-page Tesseract pass (the base view), then recovery of the ink it left unread.
Reports word and numeric accuracy before and after, how many recovered words were right or
wrong, and how many marks stayed unreadable.
"""

from __future__ import annotations

import json
from pathlib import Path

import pypdfium2 as pdfium

from documind.evaluation.ocr_metrics import LabeledBox, WordScore, score_words
from documind.imaging.views import BASE
from documind.ocr.multiview import read_page
from documind.ocr.tesseract import TesseractEngine
from documind.pdf.text_layer import extract_words, render_gray
from documind.synth.invoice import make_invoice

SEEDS = range(100, 110)
DPI = 200
OUT = Path(__file__).parent / "output"


def main() -> None:
    engine = TesseractEngine.autodetect()
    if engine is None:
        raise SystemExit("no Tesseract found")
    before, after = WordScore(), WordScore()
    right = wrong = unreadable = 0
    examples = []
    for seed in SEEDS:
        page = pdfium.PdfDocument(make_invoice(seed).pdf)[0]
        gray = render_gray(page, DPI)
        h, w = gray.shape
        truth = [LabeledBox(t.text, t.box.scaled(w, h)) for t in extract_words(page)]
        reading = read_page(gray, engine, dpi=DPI, views=(BASE,))
        before += score_words(truth, [LabeledBox(c.text, c.box) for c in reading.consensus.words])
        after += score_words(truth, [LabeledBox(c.text, c.box) for c in reading.words])
        unreadable += len(reading.recovery.unreadable)
        for r in reading.recovery.recovered:
            cx, cy = r.box.center
            match = next(
                (t for t in truth if t.box.expanded(0.3 * t.box.height).contains_point(cx, cy)),
                None,
            )
            ok = match is not None and match.text == r.text
            right += ok
            wrong += not ok
            examples.append(
                {
                    "seed": seed,
                    "read": r.text,
                    "truth": match.text if match else None,
                    "support": r.support,
                }
            )
    report = {
        "word_acc_before": round(before.word_accuracy, 4),
        "word_acc_after": round(after.word_accuracy, 4),
        "numeric_acc_before": round(before.numeric_accuracy, 4),
        "numeric_acc_after": round(after.numeric_accuracy, 4),
        "false_positives_before": before.false_positives,
        "false_positives_after": after.false_positives,
        "recovered_right": right,
        "recovered_wrong": wrong,
        "unreadable_marks": unreadable,
        "examples": examples,
    }
    OUT.mkdir(exist_ok=True)
    (OUT / "report.json").write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "examples"}, indent=1))
    print("wrong recoveries:", [e for e in examples if e["read"] != e["truth"]][:15])


if __name__ == "__main__":
    main()
