# ADR-0052: One contract for every model that proposes values

- **Status:** Accepted (your decision, 2026-11-03: "Yes: build Part A with both recommendations
  (keep the old review reason names, re-parse LLM values from the page words).")
- **Date:** 2026-11-03

## Context

Two models could suggest field values: the small LLM (ADR-0032) and the trained tagger
(ADR-0047). Each had its own glue in `extraction/extract.py`, and the two copies differed on a
safety detail: the LLM handed in its own typed value, the tagger a value parsed from page words.
A third model, such as a vision reader, would have needed a third copy. Design:
[PROPOSER_CONTRACT_DESIGN.md](../PROPOSER_CONTRACT_DESIGN.md).

## Decision

`src/documind/proposers/`:
- `base.py`: the contract.
  - A model gets a `Page`: words with boxes and OCR agreement, lines, size, document kind, date
    order, the fields the rules left open, and an image slot for vision models.
  - It returns an `Answer`: `Proposal(field, text, token_ids, score)`s and an `info` dict about
    itself.
  - `ProposerUnavailable` means the rules alone decide.
- `apply.py`: the core every proposer goes through.
  1. **Grounding.** The words a proposal points at, or the words the evidence linker finds for
     its text. Otherwise it is dropped (`not_on_the_page`).
  2. **The rules' parsers.** The value is parsed from those words: amounts in the configured
     locale, dates in the page's date order. A model never hands in a value; words that do not
     parse are dropped (`not_parsed`).
  3. **fill / check.** In fill mode, a missing or conflicting field is filled. In check mode, a
     field the model disagrees with is also marked, which is a review reason.
  4. **Never self-confirming.** A filled value is a review reason unless a rule confirms it.
  5. **Agreement.** Each report lists the fields where the model read the value already found
     (`agrees`). Fix 5 uses this as a signal.
  6. **Order.** Proposers run in the configured order; a field the first filled is only checked
     by the next.
- `llm.py` and `tagger.py`: adapters around the unchanged `llm/propose.py` and
  `models/tagger.py`. Each is about 40 lines. A new model is one such file plus
  `register(name, factory)`.
- **Settings:**
  - `ExtractionSettings.proposers`, for example `("tagger:fill", "llm:check")`;
  - `--proposer NAME:MODE` (repeatable) and `DOCUMIND_PROPOSERS="tagger:fill,llm:check"`.
  - `llm_mode`, `tagger_path` and `tagger_mode` still work and are appended for a model not
    listed, the LLM before the tagger as before.
  - A mistyped entry fails when the settings are made, not on each page.
- **Names kept** (your decision 1): the LLM keeps `proposed_by_llm`, `llm_disagrees` and
  `llm_value_unconfirmed`; the tagger keeps `proposed_by_model`, `model_disagrees` and
  `model_value_unconfirmed`. A new proposer `X` gets `proposed_by:X`, `disagrees:X` and
  `model_value_unconfirmed:X`.
- **LLM values re-parsed** (your decision 2): the LLM's answer is offered as text, found on the
  page, and parsed there. Its evidence is now one entry per word, as for the tagger, instead of
  one merged box.
- **Not in the JSON yet.** A third proposer's report is kept on `Extraction.proposers` but not
  written out. The output schema is a versioned contract (snapshot-tested); the first new
  proposer adds `proposers` to it with a version bump. The `llm` and `tagger` blocks are
  unchanged, with one new key, `agrees`.
- **Unchanged hashes.** An empty `proposers` setting is left out of the settings hash, so stored
  results and benchmark configs keep their hashes.

## Consequences

- **Synthetic text-layer snapshot (150 documents), models off:** byte-identical before and after.
- **Existing tests:**
  - the LLM tests (`test_llm_fill.py`, including the prompt-injection tests) pass unchanged;
  - the tagger's end-to-end smoke-model test passes.
- **New contract tests** (`tests/unit/test_proposers.py`, 13): a scripted model tries to break
  each rule:
  - a value not on the page;
  - a typed value that contradicts the words it points at;
  - overwriting a rule value;
  - self-confirmation;
  - ordering, agreement, cost-gating, an unavailable model, and mistyped settings.
- **bench-real dev:** not rerun. Proposers are off in the benchmark config, which the snapshot
  confirms.
- One small difference for the tagger: a document number is now also stripped of a trailing
  "." or ",", as the LLM's already was.

## Reconsider when

- A vision model is added: fill `Page.image` in `_extract`; today it is always None.
- A proposer should fill line items: the contract covers header fields only.

## Validating experiment

Remove the `grounded` call in `apply.run`. Then `test_a_value_not_on_the_page_is_dropped` and
`test_the_value_comes_from_the_page_words_not_from_the_model` must fail.
