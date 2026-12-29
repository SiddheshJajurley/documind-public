# ADR-0015: A server-rendered review UI inside the monolith

- **Status:** Accepted on 2026-10-21 (decision M-10 approved)
- **Date:** 2026-10-21

## Context

A reviewer must see the page image with evidence boxes, the field values with their statuses and
reasons, candidate alternatives, and controls to confirm or correct each field. One user, local.

## Alternatives

| Option | For | Against |
|---|---|---|
| **Jinja templates served by FastAPI; page image plus an SVG overlay of normalized boxes; a small amount of vanilla JavaScript for highlighting and form posts** | No second toolchain; uses the same API and auth; easy to test with HTTP tests | Less polished than a SPA; we write some JavaScript |
| Streamlit | Very fast to prototype | A separate app and state model; awkward for optimistic locking and audit; harder to keep as "the product" UI |
| React (or similar) single-page app | Rich UX | A second language toolchain, build system and test stack; overkill for one reviewer |
| Label Studio as the review UI | Mature labeling UI [INF-20] | It is a labeling tool, not a review workflow: no link to our resolver, statuses or optimistic locking. It stays the **dataset** labeling tool (ADR-0021). |

## Decision

Server-rendered review pages in `documind.web`, using the same review API that external clients
use.

## Rationale

The simplest option that meets the need. Evidence overlay is just scaling normalized boxes
(ADR-0003) to the displayed image.

## Consequences

The review UI can double as a lightweight labeling tool for the private real-document set: a
confirmed review is a gold label.

## Verified facts relied on

INF-20.

## Reconsider when

More than one reviewer works concurrently, or the UI needs interactions that server rendering makes
painful (for example drawing new boxes).

## Validating experiment

Phase 4.1: complete the F.2 walkthrough through the UI. Then run the two-tab concurrent-edit test,
which must return 409 and show it.
