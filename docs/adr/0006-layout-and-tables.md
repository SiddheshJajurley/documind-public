# ADR-0006: Geometric layout and line-item heuristics first; Docling as an optional adapter

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

For invoices, layout analysis matters for two things:
1. Grouping tokens into lines and blocks in a sensible reading order. Rules depend on it, and so
   does any LLM prompt.
2. Finding the line-item table and its cells.

Full page-layout taxonomies (captions, formulas, footnotes) matter much less here than for
scientific papers.

## Alternatives

| Option | License [V] | For | Against |
|---|---|---|---|
| **Geometric heuristics**: line grouping by baseline and overlap; XY-cut reading order; line-item table from a header-keyword row plus column x-alignment | Ours | Transparent; CPU; teaches the geometry; good fit for typical invoice tables | Weak on unusual layouts; multi-page and wrapped rows need care |
| Docling standard pipeline (heron layout, 42.9M parameters; TableFormer) | Code MIT; heron Apache-2.0; `docling-models` tags mixed [LAY-1, LAY-4, LAY-7] | Strong layout and table structure; provenance boxes per item and per cell [LAY-3]; CPU possible [LAY-5] | Heavy dependency; very frequent releases; we learn less about the internals |
| PP-StructureV3 | Apache-2.0 [OCR-4] | Layout, tables and reading order in one pipeline | Requires the PaddlePaddle framework (ADR-0005 avoids it by default) |
| Table Transformer checkpoints (28.8M) | MIT; **repository archived 2026-09-21** [LAY-10] | Small; well documented in its paper | Unmaintained upstream |

## Decision

- Phases 1–2 build the geometric heuristics.
- Phase 2 adds a Docling adapter, behind `LayoutAnalyzer` and `TableExtractor`, as the optional
  extra `docling`.
- **E04** decides the default for line items.
- PP-StructureV3 and Table Transformer are not planned.

## Rationale

- Heuristics are the honest baseline and teach how layout works.
- Docling is the most capable permissively licensed option. Keeping it behind an adapter lets us
  use it without making its document model ours.

## Consequences

- The adapter converts DoclingDocument provenance into IR tokens, blocks and tables. Its
  conformance tests pin a Docling version.
- If Docling wins E04, the `docling` extra becomes recommended, not required.

## Verified facts relied on

LAY-1, LAY-3, LAY-4, LAY-5, LAY-7, LAY-10, OCR-4.

## Reconsider when

- E04 shows Docling ahead on line-item F1 by more than the paired-bootstrap interval. It then
  becomes the default.
- Or Docling's licensing or dependencies change (re-check LAY-1 at each upgrade).

## Validating experiment

**E04:** line-item P/R/F1 and row-count error on bench-v0 dev, heuristic vs Docling, paired.
