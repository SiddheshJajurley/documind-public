# Phase 5 kit: fine-tuning on the RTX 4060 laptop

Phase 5 stage 5.2 trains LiLT, a word tagger that **proposes** values; the rules decide
(ADR-0047, ADR-0052). It runs in production on ONNX Runtime, without PyTorch (ADR-0061).
Revised for ADR-0067 (2026-11-11): three models instead of one, so we can test honestly whether
the tagger makes receipts provable (ADR-0066).

**Who runs what:**

| Part | Machine | Steps | Time |
|---|---|---|---|
| A | GPU laptop (you) | 0–4: set up, check the GPU, build the data, train three models, export them to ONNX | about 3–5 h, mostly unattended |
| B | You | 5: copy three folders to the CPU laptop | minutes |
| C | CPU laptop (Claude) | 6–8: measure reading, test the receipt bar, then the test split once | about 4 h |

## Part A: on the GPU laptop

### 0. Once: get the project and the data

```powershell
git clone https://github.com/SiddheshJajurley/documind-public.git   # or: cd documind; git pull
cd documind
uv sync --extra train --extra cu128          # PyTorch with CUDA 12.8, transformers, onnx
# From here on always `uv run --no-sync`: a plain `uv run` re-syncs WITHOUT the extras and
# uninstalls PyTorch.
uv run --no-sync python scripts/fetch_datasets.py --train   # CORD + FATURA, about 3 GB, checksummed
uv run --no-sync python scripts/make_bench_real.py     # rebuilds bench-real; must print the frozen hash
```

`make_bench_real.py` must print `test manifest frozen: 9ed50b7e…`, the hash in
`eval/manifests/FROZEN`. If it differs, stop: the data or the code differs from the CPU laptop's.

The FATURA export needs Tesseract: run the Docker image as on the CPU laptop
(`docker compose -p documind up -d` starts it), or install Tesseract 5.5.

### 1. Check the GPU (stage 5.1, E13)

```powershell
uv run --no-sync python scripts/gpu_check.py
```

It must say `"cuda_available": true` and `"matmul_ok": true`. If CUDA is false: the NVIDIA
driver must support CUDA 12.8 (`nvidia-smi`), and `uv sync` must have used `--extra cu128`.

### 2. Build the training data (three sets at once)

```powershell
uv run --no-sync python scripts/export_training_data.py --halves
```

- CORD's 800 training receipts, with their own word boxes: no OCR, seconds.
- FATURA's 30 training templates × 20 images, read by DocuMind's own OCR: about 1–2 hours on the
  CPU. It is done **once** and shared by the three sets.
- It writes three sets:

| Folder | CORD receipts | Used for |
|---|---|---|
| `var/training/` | all 800 | the model we would use |
| `var/training-half-a/` | half a (about 400) | reading half b's receipts honestly |
| `var/training-half-b/` | half b (about 400) | reading half a's receipts honestly |

- Each set: 10% of its CORD receipts and 3 FATURA templates for validation. **No bench-real dev
  or test document is ever used.**

### 3. Train the three models (stage 5.2, E08)

```powershell
uv run --no-sync python scripts/train_lilt.py --data var/training        --out var/models/lilt-documind
uv run --no-sync python scripts/train_lilt.py --data var/training-half-a --out var/models/lilt-half-a
uv run --no-sync python scripts/train_lilt.py --data var/training-half-b --out var/models/lilt-half-b
```

- The first run downloads LiLT (`SCUT-DLVCLab/lilt-roberta-en-base`, MIT, 523 MB, pinned).
- 12 epochs, batch 4, learning rate 5e-5, bf16. Each prints the validation macro F1 per epoch
  and keeps the best. Roughly 20–40 minutes each (an estimate; the first run's
  `documind_tagger.json` gives the real time).
- `documind_tagger.json` in each folder records the metrics, **peak GPU memory** and time. If
  memory runs out, add `--batch-size 2` (to all three, so they stay comparable).

### 4. Export each to ONNX (ADR-0061)

```powershell
uv run --no-sync python scripts/export_onnx.py var/models/lilt-documind
uv run --no-sync python scripts/export_onnx.py var/models/lilt-half-a
uv run --no-sync python scripts/export_onnx.py var/models/lilt-half-b
```

Each writes `model.onnx` and checks it against PyTorch: logits within 1e-3 and the same tag for
every word. If the check fails the export is removed and the script fails: tell Claude.

## Part B: copy to the CPU laptop

### 5. Copy three folders

Copy `var/models/lilt-documind`, `var/models/lilt-half-a` and `var/models/lilt-half-b` (with
everything in them, about 1 GB each) to the same paths in the CPU laptop's `documind` folder.
A USB drive is fine.

## Part C: on the CPU laptop (Claude runs these)

### 6. Does it read better? bench-real dev and bench-wild dev

```powershell
.venv\Scripts\python.exe -m documind eval run --manifest eval/manifests/bench-real-dev.jsonl `
    --out var/phase5/bench-real-dev-lilt --date-order DMY --supplier-memory `
    --tagger var/models/lilt-documind --tagger-mode fill
```

The same for bench-wild dev (`--date-order MDY`). Compared with the ADR-0064 runs
(`var/numcheck/dev/`):
- field F1, per field and per dataset;
- **accepted wrong must stay 0**: filled values are reviewed unless arithmetic confirms them.

### 7. Can receipts be proven now? (ADR-0067)

```powershell
.venv\Scripts\python.exe scripts/build_receipt_crossfit.py collect   # about 1.5 h
.venv\Scripts\python.exe scripts/build_receipt_crossfit.py prove
```

- `collect` reads each CORD train receipt with the tagger in **check** mode, using the model that
  never saw that receipt (half a's receipts by the half-b model, and the other way round).
- `prove` cross-validates a receipt-only confidence model on those rows, with and without the
  tagger's agreement as evidence, and asks ADR-0062's question: is a 0.5% bar proven at 95%?
- If it is: the full model runs in production in check mode, with a receipt-only confidence
  model. Then all dev checks again, and any accepted wrong field stops it.

### 8. The test split, once, for the tagger only

The rules alone already had their one test run (ADR-0063). Only when tuning on dev is finished,
the tagger's system is run on bench-real test **once**, with `--final`, and compared with
ADR-0063's recorded result. Every `--final` run is logged in `var/eval-runs.log`.

## Afterwards: keep it (or not)

Commit the reports and each `documind_tagger.json`; the weights stay in `var/` (not in Git).
Record the decision (adopt, reject, more data) in ADR-0067. To use it in production:
`DOCUMIND_TAGGER=/models/lilt-documind` and `DOCUMIND_TAGGER_MODE=fill` (or `check`), with the
folder mounted into the containers. ONNX Runtime is already in the image.

## What is not in this kit (later Phase 5 stages, if wanted)

- 5.3 Donut;
- 5.4 small vision-language models (Qwen-VL), zero-shot;
- 5.5 fine-tuning the OCR's digit recognition.

The harness and bench-real are ready for them too: each needs an adapter like
`documind/models/tagger.py`.
