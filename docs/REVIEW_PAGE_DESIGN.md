# Review page v1: see every value on the page

**Goal.** Open a processed document and *see* where each value came from: the page image with a
box around every word that was used, a list of fields and line items, and a pop-out with the
real enlarged region next to the value that was read. Hovering or clicking any of them
highlights the others. This version is read-only: editing needs a login and an audit trail
(Phase 4).

## What was wrong in the data (found before building)

1. **Line items carried only their first box** (`evidence[:1]` in the JSON). Hovering "Rice 1kg"
   could not highlight its words or its amount. Now every word of a row is output.
2. **Every word of a row was tagged `value`.** The page could not tell the description from
   the amount. Words now carry a role: `description`, `amount`, `quantity` or `unit_price`, and
   `quantity_line` for a "2 x 6.88" line under the item.
3. **Candidates carried no boxes.** A conflict (two different totals) could not show *where*
   each one was printed. Each candidate now carries its evidence.
4. **The page image was not kept.** Boxes are measured on the page the pipeline actually read:
   the flattened photo, the 300 DPI scan render, or the 200 DPI PDF render. The worker now
   saves that image (PNG, in the blob store), so boxes land exactly on the words.
5. **All OCR words were not kept.** The "all words" and "OCR doubt" layers need them. The
   result now includes every word with its box and agreement.

## Pages

| Route | What |
|---|---|
| `/` | Upload (drag and drop, or pick a file) and the list of recent documents with status and decision. Rows still in the queue refresh themselves |
| `/review/{extraction_id}` | The review page (below). While the job runs, it shows the status and refreshes |

New API endpoints the pages use (and any other client can):
- `GET /v1/extractions?limit=50`: recent extractions, newest first;
- `GET /v1/extractions/{id}/page.png`: the page image the boxes refer to.

## The review page

```
+----------------------------------+----------------------------------------+
| [layers: evidence | all words |  |  pop-out: enlarged crop of the region  |
|  OCR doubt]   [zoom - + fit]     |  value read · status · reason · agreement |
|                                  +----------------------------------------+
|   page image                     |  decision banner (accept / review / retake + reasons)
|   + SVG boxes over every word    |  arithmetic strip: items = subtotal, subtotal + tax = total
|     used by a field or an item   |  fields: name · value · status pill
|                                  |  line items: description · qty · unit · amount · status
+----------------------------------+----------------------------------------+
```

- **Boxes are SVG over the image,** with the SVG `viewBox` = the page's pixel size. They stay
  exactly on the words at any zoom, with no re-computation.
- **One field or item, all its words.** Hovering a field highlights its value words (solid)
  and its label words (dashed), joined by a thin line. Hovering a line item highlights the
  whole row: description words, the amount, and the "2 x 6.88" line if there is one. Hovering
  any box does the reverse: it highlights its field or row and scrolls it into view.
- **Click to pin.** The selection stays until another click or Esc. The pop-out shows:
  - the **real enlarged crop** of the region from the page image (a canvas), with a margin;
  - the value read, the raw text, OCR agreement, and the status with its reasons in plain
    words;
  - the other readings (conflict candidates, re-read votes), each with its own box.
- **Status colours,** from what the extraction already says:

| Colour | Meaning |
|---|---|
| green | value confirmed by a rule (`confirmed_by`), or exact text layer, and no review reason |
| amber | needs a look (any review reason, e.g. OCR doubt, number always reviewed) |
| red | a rule failed for it (`failed:R-…`), or the row is suspect (`amount_not_multiple_of_unit_price`, `amount_unreadable`) |
| grey, dashed | missing (no box: the row says "not found") |

- **Arithmetic strip:** each validation rule as a chip (pass / fail / not evaluated). Hovering
  a chip highlights the boxes of the fields it involves.
- **Layers:** evidence (the default), all OCR words (thin outline), and OCR doubt (words with
  agreement < 0.75 tinted).
- **Keyboard:** ↑/↓ moves through fields and rows; Esc clears.
- **Accessibility:** every box has a `<title>`; the lists are real buttons; nothing depends on
  colour alone (pills carry words).

## Building blocks

- Jinja2 templates plus one plain JavaScript file and one CSS file under `documind/web`. No
  build step, no framework (ADR-0015). Served by the same FastAPI app.
- The pages call the same JSON API as any client; the server renders only the shell.

## How it is checked

- **Unit:**
  - every line-item word is in the JSON with its role;
  - candidates carry boxes;
  - the page image round-trips through the worker;
  - the pages and endpoints respond.
- **In a real browser** against the running stack, on a text PDF, a scan and a photo from
  bench-v0:
  - every field and row with evidence has boxes;
  - hovering "Rice 1kg" style rows highlights description *and* amount;
  - box positions fall on the right words (checked by sampling the boxed text against the
    OCR word under it);
  - the pop-out crop matches the box.

## Outcome (built 2026-10-22)

Built as designed, served at http://127.0.0.1:8077/: `web/static/{index,review}.html`,
`review.js`, `index.js`, `app.css`. API additions: `GET /v1/extractions`, `GET
/v1/extractions/{id}/page.png`. Alembic revision 0002 adds `page_image_sha256`.

**Checked in a real browser** on 4 bench-v0 documents (a text PDF, a 100 DPI scan, a clear
photo and an upside-down photo). A scripted pass hovered every field and line item (76 with
evidence):
- each lit up exactly its own boxes and showed a crop;
- missing fields drew none;
- the words layer and keyboard navigation worked.

Visually, boxes sit on the words for all three reading paths.

**Fixed while checking:**
- The pop-out crop of a whole row was a 502×24 px strip. It is now split at large gaps into
  pieces, each enlarged to about 40 px text height.
- Selecting a row scrolled the whole window and pushed the pop-out away. Now only the lists
  scroll.
- Fields came back in a jumbled order: PostgreSQL JSONB does not keep key order. They are now
  sorted on the page.

**Found by looking (a pipeline weakness, not a page bug):** on photo rcp-photo-1100, OCR never
read the indented "2 x 20.50" quantity lines, and read "3 x 24.73" as "Box 24073", a phantom
line item. The items stay `unverified`, so nothing wrong was accepted. The "All OCR words" layer
shows exactly which printed lines were never read.
