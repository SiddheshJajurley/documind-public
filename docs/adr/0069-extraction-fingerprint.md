# ADR-0069: The extraction fingerprint identifies the models and learned files, and is stored

- **Status:** Accepted (deployed 2026-12-22)
- **Date:** 2026-11-14

## Context

An upload of a file already processed with the same configuration reuses its extraction (one
row per document and `config_sha256`, docs/STAGE_1_6_DESIGN.md). On `main`, `settings_sha256`
hashed the extraction settings and the OCR setup's *name* ("tesseract+rapid-w2"). Checked on
`main`:

- new tagger weights in the same folder: the same hash;
- a different model behind `DOCUMIND_LLM_URL` (production runs the LLM in fill mode): the same
  hash;
- a refit confidence model or lexicon (ADR-0062, 0064), other Tesseract language data: not part
  of the hash at all;
- the same tagger moved to another folder: a *different* hash (the cache thrown away for
  nothing).

So an upload could get an old extraction made by a different model.

## Decision

`documind/fingerprint.py` builds a deterministic record; `config_sha256` is its hash:

| Part | What identifies it |
|---|---|
| settings | the extraction settings, without the tagger path |
| pipeline | DocuMind's version, the text-layer check's version, the sha256 of every packaged learned file (`lexicon/*.json`, `calibration/*.json`) |
| ocr | the setup; Tesseract's version and every `.traineddata` file's sha256 (or, from Docker, the image id); RapidOCR's and ONNX Runtime's versions (RapidOCR's models ship in its wheel) |
| tagger (when used) | the sha256 of its weights, tokenizer, config and label map |
| llm (when used) | the model the server serves (`/v1/models`: id, size, parameters), the prompt's hash, temperature and token limit |

- **Costs:** a file is hashed once per (path, size, modification time); OCR versions once per
  process; the LLM is asked each time (a model can be swapped behind a URL), with a 2 s timeout.
- **An LLM that does not answer** gives the record a one-off value: that upload cannot reuse, or
  be reused by, any other extraction.
- **Stored:** migration 0007 adds `extractions.fingerprint` (JSONB, nullable). The API stores
  the record that keyed a new row; the worker stores its own record with the result and logs a
  warning when its hash differs from the row's (something changed between upload and job).

## Consequences

- **Once, on upgrade:** rows keyed by the old hash no longer match, so a file uploaded again is
  processed again. Necessary: the old hash cannot tell which model made those rows. They stay
  readable, with `fingerprint` NULL.
- Every deploy that changes a learned file starts new extractions for re-uploads, which is right:
  the output can differ.
- Limits: the LLM's identity is what its server reports (a model file replaced with the same name,
  size and parameter count would not be seen); code changes not reflected in the version number
  or a learned file are not seen either.
- **Merge note:** migration 0007 revises 0005; when the live-list migration 0006 (another line of
  work) lands, 0007 must revise 0006.

## Verified by

`tests/unit/test_fingerprint.py` (18) and `tests/integration/test_fingerprint_db.py` (5: the
migration down and up, the stored record, reuse with the same setup and none after new weights,
rows from before stay readable, the worker's own record and warning).

## Reconsider when

The pipeline gets a version number bumped with behaviour changes, or the LLM server can report a
content hash of its model.
