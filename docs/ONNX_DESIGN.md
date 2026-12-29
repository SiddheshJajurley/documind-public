# Design: Part B, the tagger on ONNX Runtime, no PyTorch in production

**Status:** built (ADR-0061, 2026-11-06), with the base-LiLT speed check. Part B of
[ACCURATE_LIGHT_DESIGN.md](ACCURATE_LIGHT_DESIGN.md), after Part A's proposer contract
(ADR-0052).

## Today

The trained word tagger (LiLT, ADR-0047) runs through `models/tagger.py`, which imports
**PyTorch and transformers**. Those come only with the `train` extra: about 1 GB, never in the
production image. So a trained tagger cannot run in production at all.

Production already ships **ONNX Runtime** 1.31, for RapidOCR. A model exported to ONNX needs
nothing else except its tokenizer.

## Measured with the smoke model (prototype, 2026-11-06)

`var/models/lilt-smoke`: the tiny LiLT that the tests train (1 layer, 10 MB). It is for plumbing
only; we have no trained tagger worth shipping.

| Check | Result |
|---|---|
| Export, `torch.onnx.export` with a named-input wrapper, opset 17 | 3.5 s, `model.onnx` 10 MB |
| Tokenizing with the `tokenizers` library alone (`tokenizer.json`, words pre-split) | token ids and boxes **identical** to transformers' LayoutLMv3 tokenizer |
| Logits, ONNX Runtime against PyTorch | largest difference **1.2e-7** |

Two facts from the prototype:
- **LiLT's input order is `input_ids, bbox, attention_mask`.** Passing tensors by position to the
  exporter swaps them. The export goes through a small wrapper with named inputs.
- **The exporter needs the `onnx` package.** It is not in the `train` extra yet; I installed it in
  the local environment only, to test.

## Proposed

1. **`scripts/export_onnx.py MODEL_DIR [--int8]`**, run on a machine with the `train` extra:
   - writes `model.onnx` next to the model's `tokenizer.json` and `documind_tagger.json`;
   - optional `model.int8.onnx`, from `onnxruntime.quantization.quantize_dynamic`;
   - checks itself before finishing: on 20 pages of synthetic text, the ONNX logits match PyTorch
     within **1e-3**, and the tags agree; otherwise it fails and leaves no `model.onnx`.
2. **The tagger runs on ONNX when `model.onnx` is there** (`models/tagger.py`):
   - tokenize with `tokenizers` (words pre-split, boxes copied per sub-word, 0-boxes for the
     special tokens, truncated at 512, as now);
   - run with ONNX Runtime on the CPU;
   - the windows, aggregation and proposals stay unchanged;
   - without `model.onnx`, the PyTorch path stays, so training and today's tests keep working.

   The proposer adapter (`proposers/tagger.py`) does not change.
3. **Dependencies:**
   - `tokenizers` (Apache-2.0, about 3 MB, Rust, no PyTorch) moves to the main dependencies;
   - `onnx` (Apache-2.0) joins the `train` extra, for export only;
   - ADR-0019's licence list gains `tokenizers`.
4. **Quantization (int8)** is exported but trusted only once measured on a real tagger: speed per
   page against fp32, and agreement of tags. With the smoke model, a speed number would mean
   nothing.

## How it is checked

- **Tests:**
  - export the smoke model;
  - tokenizer equality on several pages, including long ones that need windows;
  - logits within 1e-3;
  - the tagger proposer gives the **same proposals** with ONNX as with PyTorch, on the synthetic
    test invoice used in `test_phase5_kit.py`;
  - a fresh process with ONNX shows that `torch` is never imported.
- **The production image:** build it and confirm `torch` and `transformers` are absent and the
  ONNX tagger loads.
- **Benchmarks:** none change, because the tagger is off in every benchmark configuration.

## Honest limit

Without fine-tuning (on hold) there is still no trained tagger to ship. Part B makes any future
model a file drop: export it, copy the folder, set `DOCUMIND_PROPOSERS="tagger:fill"`. Part A's
contract still decides what a model's answer may do.

## Decisions for you

1. **Build Part B as above** (recommended), with `tokenizers` added to production and `onnx` to
   the `train` extra.
2. **Real-size speed check:** also export the untrained base LiLT (`lilt-roberta-en-base`, about
   500 MB download, MIT licence) to measure speed per page and size, fp32 against int8, on this
   laptop (recommended, so the numbers mean something); or skip it until a trained tagger
   exists.
