# ADR-0018: DocuMind lives in its own repository, outside MiniRewrite

- **Status:** Accepted on 2026-10-21 (decision M-1 approved)
- **Date:** 2026-10-21

## Context

This proposal was written into `Desktop\transformer\documind\`, as you
asked. But `transformer\` is the root of a different project, **MiniRewrite**:
- It is a Git repository on `main` with nothing committed yet, which you are reviewing.
- Its `pyproject.toml` configures `ruff` for the whole repository (`ruff check .`) and `pytest`
  with `testpaths = ["tests"]`.

What happens if DocuMind stays here:
- MiniRewrite's Git would see `documind/` as untracked files now, and would track it after any
  `git add .`.
- Once DocuMind has Python code, MiniRewrite's root `ruff check .` would lint it with
  MiniRewrite's settings. That is harmless today, because ruff does not lint Markdown.
- MiniRewrite's pytest would not collect DocuMind's tests, because of `testpaths`. That is quietly
  confusing.
- Two `pyproject.toml` files, two lockfiles and two virtual environments would be nested. Tools
  that walk upward to find configuration could pick up the wrong one.

## Alternatives

| Option | For | Against |
|---|---|---|
| **(a) A separate sibling folder with its own Git repository, for example `Desktop\documind`** | Independent history, dependencies, CI and license; no change to MiniRewrite | One more folder to open in VS Code (a multi-root workspace fixes that) |
| (b) Keep `transformer/documind/` and exclude it from MiniRewrite (add it to MiniRewrite's `.gitignore`, `extend-exclude` in ruff) | No move | Requires editing MiniRewrite files under review; two projects tangled in one tree; DocuMind gets no Git history of its own unless nested |
| (c) A monorepo with `minirewrite/` and `documind/` as siblings | One repository | Restructures MiniRewrite, which is under review; the projects share nothing technically |

## Decision

Option (a). On 2026-10-21 the folder was moved to `Desktop\documind`,
and a new Git repository was initialized there on branch `main`. Nothing has been committed yet.
The folder held only Markdown, so the move was a plain copy, verified file by file before the
original was removed from MiniRewrite's root.

## Rationale

The projects share no code, dependencies or release cadence. Separate repositories also make
cleaner portfolio pieces: each has its own README, license and history.

## Consequences

- MiniRewrite is unaffected.
- The proposal's relative links work unchanged after a move, because they are all inside `docs/`.

## Verified facts relied on

None external. This rests on MiniRewrite's own `pyproject.toml` (read, not modified).

## Reconsider when

You later want shared code between the projects, which is unlikely. Then consider a small shared
package, not a merged repository.

## Validating experiment

Not applicable.
