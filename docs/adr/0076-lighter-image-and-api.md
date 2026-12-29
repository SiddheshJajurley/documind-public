# ADR-0076: A smaller image, an API without the reading code, and less loaded per document

- **Status:** Accepted (deployed 2026-12-22)
- **Date:** 2026-12-22

## Context

Measured on the deployed image and code (1677ffc):

- the image carries uv's download cache and uv itself, which nothing uses at run time;
- it installs `tokenizers` (and with it `huggingface_hub` and `hf_xet`) for a trained tagger that
  no deployment has;
- the API imported the whole extraction and OCR code to read its settings and to name a job;
- every job loaded the full stored result (each word of the page and its box) of every confirmed
  document, to use three short values of each;
- asking whether a page image is still used (every deletion and discarded result) scanned the
  table.

## Decision

- **Two-stage build:** the final stage copies Python, the packages and the app.
- **`tagger` extra:** `tokenizers` is installed only with `--extra tagger` (image:
  `--build-arg EXTRAS="--extra tagger"`). A tagger configured without it fails with that message.
- **Light modules** for what the API needs: `extraction/settings.py`, `ocr/setup.py`,
  `jobs/queue.py`. The API queues a job by name; the worker still imports `jobs/tasks.py`. The old
  import paths keep working.
- **`supplier_memory`** selects the supplier, number and kind in SQL.
- **Migration 0010** adds an index on `page_image_sha256`. No row changes.

The base image, the OCR engines and their models are the same.

## Measured

| | Before (1677ffc) | After |
|---|---|---|
| Image, unpacked | 1.85 GB | 1.11 GB |
| API memory at start (resident, Linux) | 114 MB | 95 MB |

The API gain is small: most of what remains is Python, FastAPI, SQLAlchemy, numpy and Pillow. An
earlier estimate of 65 MB was wrong; it read the peak that a container process inherits.

## Verified by

`tests/unit/test_light_api.py` (a fresh process loads no reading code; the queued name is the
worker's task), `tests/integration/test_supplier_memory_db.py`, `test_migrations_db.py`.
