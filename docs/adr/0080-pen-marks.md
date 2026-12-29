# ADR-0080: A value somebody drew on is not accepted from the text layer

- **Status:** Accepted (deployed 2026-12-23)
- **Date:** 2026-12-23

## Context

A PDF's text layer keeps what was printed. When someone crosses out "9,925.19" with a tablet pen and
writes "450.00" below, the text layer still says 9,925.19. Measured on synthetic invoices that are
accepted automatically, with drawn strokes: 7 of 9 stayed accepted when the total was crossed out
(the crop OCR of ADR-0029 often reads through a line), and 9 of 9 when a new amount was only
written below.

Scans and photos are not covered: none of the 328 in the development sets is accepted
automatically.

## Options

| Option | For | Against |
|---|---|---|
| A handwriting detection model | Would also work on scans | A model and training data to maintain; no suitable licensed set found |
| Compare ink with the text layer's word boxes | Simple | A line through a word is inside its box |
| **Render the page again with its text hidden** | Exactly the ink the text cannot explain; no model | A second render |

## Decision

`pdf/marks.py`. What is left without the text, minus straight rules and solid fills, is judged at
each value: ink through the middle of the word (any checked value or line-item cell), or strokes
beside an amount or a date. Then the field gets the review reason `pen_mark`
(`line_items_pen_mark` for the table). A PDF reader's drawing notes (ink, strike-out, free text,
caret, squiggly) anywhere on a page give `drawing_notes_on_page`.

It can only send a document to review. Nothing is read from the handwriting.

**Shown to the reviewer.** `source.text_layer_check.mark_boxes` holds each mark's kind, place and
the values it casts doubt on (`marks.locate`; it decides nothing). The review page outlines them,
with a "Pen marks" switch, and shows them enlarged in the field's card. Results stored before this
have no boxes and show only the reason; the check's version changed, so uploading the file again
reads it again.

## Result

| | |
|---|---|
| Total or date crossed out, written below, or both, on 40 synthetic invoices | 240 of 240 found |
| Other pens (thin, red, light pencil, circle, one digit changed, written above or right), 12 each | 107 of 108 found |
| With real OCR, invoices accepted before the pen | 12 of 12 go to review |
| False alarms: 157 bench-v0 and bench-v1 dev results from text PDFs | 0 (one flag, on a hostile file with an image pasted over its number) |
| False alarms: 194 public PDFs (mostly the ZUGFeRD corpus; 30 share one generated layout) | 1: a rupee sign drawn as a picture beside the total, in review anyway. None of the 32 the rules accept |

**Human strokes (2026-12-23).** No openly licensed set of modern, pen-corrected invoices was found.
Instead, tablet digits (UCI pen digits, CC BY 4.0) and lines, zigzags, squiggles and circles
(Google Quick, Draw!, CC BY 4.0) were drawn on the total or the date of text PDFs. 256 of 272 were
found; 9 of the other 16 stayed accepted with real OCR. The denser the scribble, the surer the
miss: a value whose middle band was more than 60% ink passed for a shaded cell. Now only a box
filled to 97% is a cell (`FILLED`), and a fill must be 0.6 text heights thick both ways, not 0.4
(`SOLID`), so that a felt pen's digit is not one.

| New rule | |
|---|---|
| The 16 misses | 15 found; the last stroke does not cross the value |
| New invoices, other strokes: 24 invoices, 384 marks | 383 found |
| Flags on 155 public PDFs with more than text on the page | 2 before, the same 2 after, both in review anyway |

A first version flagged seven invoices of one French layout: the short side of a box looked like a
stroke. That was fixed after looking at them, so the public PDFs are not an untouched test.

## Limits

- The strokes were placed and sized by a program. No invoice marked up by a person was tested.
- A short, flat, thin dash through one or two digits looks like a printed rule and is missed (the
  one miss of the 384).
- A thick pen on print much larger than the page's text can still pass for a fill (`SOLID` is
  measured against the usual text height); a line through the whole value is found either way.
- **Writing far from every amount and date is not seen** ("goods short, pay 450" at the foot),
  unless it is a drawing note. Flagging all such ink would flag every logo and signature.
- On a searchable scan (the page is an image), a line through a value is left to the crop OCR.
- A page with more than text is rendered twice.

## Verified by

`tests/unit/test_pen_marks.py`.
