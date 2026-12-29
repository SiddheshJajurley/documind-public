# ADR-0019: Apache-2.0 for DocuMind, with a license policy for dependencies, models and data

- **Status:** Accepted on 2026-10-21 (decision M-2 approved)
- **Date:** 2026-10-21

## Context

DocuMind is meant to be a public portfolio project, and possibly more later (question Q-2). Its own
license decides which components it may include. The research turned up several components with
strong copyleft, non-commercial or field-of-use restrictions, often on model **weights** even when
the code is permissive.

*This is engineering guidance, not legal advice.*

## Alternatives

| DocuMind license | Effect |
|---|---|
| **Apache-2.0** | Permissive, with an explicit patent grant. Matches most of the stack (Tesseract, PaddleOCR, RapidOCR, docTR, Docling's heron model, Qwen3, OpenCV 4.5+) [OCR-6, OCR-1, OCR-9, OCR-8, LAY-4, MOD-12, IMG-1]. Excludes AGPL and non-commercial components from the default install. |
| MIT | Equally permissive, shorter; no explicit patent grant |
| AGPL-3.0 | Would allow PyMuPDF [PDF-1]. Forces every network deployment to publish its source, and limits who can reuse the work. |

## Decision

**Apache-2.0**, plus this policy:

| Category | Allowed in the default install | Allowed as an opt-in extra or local experiment | Not allowed |
|---|---|---|---|
| Code licenses | Apache-2.0, MIT, BSD, MPL-2.0 (unmodified), LGPL used as an unmodified library (for example psycopg [INF-6]; FFmpeg inside OpenCV wheels [IMG-1]) | — | AGPL / GPL inside the application (PyMuPDF [PDF-1]; Marker 1.x [LAY-9]) |
| Model weights | Apache-2.0, MIT, CDLA-Permissive | Gemma Terms of Use, Llama 3.2 Community License (custom, attribution and naming conditions) [MOD-16, MOD-17]: only as optional, documented choices | Non-commercial or research-only weights: LayoutLMv2/v3, LayoutXLM [MOD-2, MOD-3]; Qwen2.5-VL-3B [MOD-9]; MonkeyOCR v1 [LAY-13]. Revenue- or competition-restricted weights: Surya and Marker [OCR-11, LAY-9]. MinerU's custom license [LAY-8]. |
| Datasets | See [ADR-0021](0021-datasets-and-benchmark.md) | | |

**Enforcement:**
- `models.lock.yaml` must carry a `license` field for every model.
- A CI script fails on unknown or disallowed licenses, in dependencies and in models.
- A `THIRD_PARTY_NOTICES.md` lists the attributions, for example the LGPL components in OpenCV
  wheels.

## Rationale

The policy keeps your options open (public, commercial or employer use) at almost no capability
cost. Every excluded component has a permissively licensed alternative in this design.

## Consequences

- **The license file.** Not added yet: you chose not to add it before the first commit. When it is
  added, it is the standard Apache-2.0 text in a root `LICENSE` file.
- **Decisions that follow from this one.** This policy rules out the main alternative in two other
  records:
  - PDF handling uses pypdfium2, because PyMuPDF is AGPL (ADR-0004, decision M-3).
  - Fine-tuning uses LiLT, because LayoutLMv3 is non-commercial (ADR-0020, decision M-12).

  Both records stay Proposed until you confirm them.

## Verified facts relied on

PDF-1, OCR-11, LAY-8, LAY-9, LAY-13, MOD-2, MOD-3, MOD-9, MOD-16, MOD-17, INF-6, IMG-1.

## Reconsider when

You decide DocuMind should be AGPL, or strictly private. Either changes which components are
acceptable.

## Validating experiment

Not applicable. The CI license check is the ongoing control.
