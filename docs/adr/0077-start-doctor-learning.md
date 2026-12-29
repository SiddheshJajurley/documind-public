# ADR-0077: One command to start, one to diagnose, and reviews that become evidence

- **Status:** Accepted (deployed 2026-12-22)
- **Date:** 2026-12-22

## Context

- Starting DocuMind took five manual steps from a runbook, and finding out why it did not work
  took knowing Docker.
- The local LLM always ran in production (0.9 GB of memory, a 1.3 GB model). It filled 160 of 160
  fields on an unfamiliar text layout where the rules found 40, but both of its fills on scans
  were wrong (E06, bench-v1).
- Accuracy on real documents is unknown: the public sets cannot show it (ADR-0063, 0065). Every
  approval is evidence, but only a raw export existed.

## Decision

- **`documind start`** creates the secrets (never replacing them), starts the stack, waits until
  it answers and creates the first admin. Docker asks for the password; this command never sees
  it. `--build` upgrades, after a backup; if the backup fails nothing is changed.
- **Lite and full:** a new installation has no LLM (`DOCUMIND_LLM_MODE=off`, scale 0 in
  `var/prod.env`). An existing one has neither setting and stays full: this decision changes no
  running system.
- **`documind doctor`** reads only, and prints a fix for each problem. `admin status` answers it
  from inside; `/metrics` gains `documind_worker_seen_seconds` to alert on a dead worker.
- **`documind import FOLDER`** uploads with the program key, which cannot approve anything. The
  key and the files are sent only over HTTPS with a checked certificate, or to this computer.
- **`admin learning-report`**: per field how often the machine was right, how many accepts a
  person changed, median review time, and for each review reason how many of its documents needed
  a change. A reason that never leads to one costs time for nothing.
- **`admin export-benchmark`**: approved documents as files, gold and manifests that `eval run`
  reads. Suppliers are split, not documents: about 30% of them are the test split.

## Limits

- A mistake the reviewer did not notice counts as right in both.
- The export holds real documents: it belongs under `var/`, which git ignores.
- Nothing is learned automatically. Rules, thresholds and lexicons change only through a measured
  change, as before.

## Verified by

`tests/unit/test_launch.py`, `tests/unit/test_importer.py`, `tests/integration/test_learning_db.py`
(correct, approve, export, then `eval run` on the export). `doctor` was run against the production
stack; `start` was not run for real, only against a stand-in for Docker.
