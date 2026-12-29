# ADR-0003: One canonical document IR; normalized boxes in the upright page frame

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

- Text comes from at least two kinds of source: a PDF text layer, and OCR engines whose output
  formats differ (word boxes in TSV, line polygons with scores, nested page/block/line/word trees)
  [OCR-6, OCR-1, OCR-8].
- Evidence boxes must survive EXIF rotation, 90° orientation correction, deskew and
  re-rendering at a different DPI.
- Evidence is stored for years, so the convention is expensive to change later.

## Alternatives

| Option | For | Against |
|---|---|---|
| **One IR (pages → tokens → lines → blocks → tables), boxes normalized to [0, 1] in the upright page frame (after EXIF and 90° rotation, before deskew); deskew stored as an affine transform; OCR boxes mapped back through its inverse** | Engines are swappable; boxes are independent of DPI; reviewers see upright pages; deskew error is contained | We must write and test the transforms ourselves |
| Use one engine's native format (for example DoclingDocument) as the IR | No mapping code | Locks the whole system to one library's model and release cadence [LAY-1] |
| Store boxes in pixel coordinates of the processed image | Simple to produce | Breaks at any other DPI and on any reprocessing; evidence becomes unreproducible |
| Use the original (unrotated) frame | Matches the raw file | Reviewers would look at sideways pages; every overlay needs a rotation |

## Decision

A canonical IR owned by `documind.domain`. Every adapter converts into it.

- Boxes are normalized `[x0, y0, x1, y1]` in the upright frame, with origin top-left.
- When deskew rotates a box, an optional 4-point polygon is kept as well.
- Each page records `upright_rotation` (0/90/180/270), plus the deskew transform in its
  preprocessing log, so any box can be mapped to the raw file's frame.

## Rationale

- Swappable engines need a shared vocabulary.
- Normalized coordinates make evidence independent of render settings.
- The upright frame is what a human reviewer sees.

## Consequences

- Every adapter has a mapping function with round-trip tests.
- The review UI draws boxes by scaling normalized coordinates to the displayed image.

## Verified facts relied on

OCR-1, OCR-6, OCR-8 (the different output shapes that need mapping), LAY-3 (Docling's provenance
boxes, for its adapter).

## Reconsider when

- Documents need non-rectangular regions beyond polygons (for example curved text after
  dewarping).
- Or multi-page entities need a different representation.

## Validating experiment

**E00** (top-5 risk #1):
- (a) Push known boxes through the forward transforms and back: IoU ≥ 0.99.
- (b) End to end: OCR boxes on a warped page, mapped back, compared with OCR boxes on the unwarped
  page: median IoU ≥ 0.8.
