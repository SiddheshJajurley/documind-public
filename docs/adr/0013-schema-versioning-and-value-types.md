# ADR-0013: Semantic versioning for extraction schemas; money as decimal strings; ISO dates

- **Status:** Proposed
- **Date:** 2026-10-21

## Context

Extraction results are stored and exported for a long time, and consumers depend on their shape.
Money must be exact. Dates on documents are ambiguous (`03/04/2026`).

## Alternatives

| Concern | Options | Choice |
|---|---|---|
| Version scheme | None; date-based; **semantic versioning per schema (`invoice/1.0.0`)** | SemVer. Patch = clarification; minor = optional field added; major = rename, retype or removal. |
| Money | float; integer minor units; **decimal string plus ISO 4217 currency** | Decimal string (`"1476.00"`) and `currency`. Floats cannot represent most decimal fractions exactly. Integer minor units break for currencies with 0 or 3 decimals unless the exponent is carried too. |
| Dates | Raw strings; **ISO 8601 `YYYY-MM-DD` with a normalization log** | ISO, plus a log of how ambiguity was resolved, with the rule ID (proposal F.2) |
| Quantities and rates | float; **decimal strings** | Decimal strings; rates as percentages (`"23"`) with an explicit unit |

## Decision

- Each schema is a Pydantic model with a literal `schema_id`.
- Its generated JSON Schema is committed under `schemas/` and checked by a snapshot test. A
  change fails CI until the snapshot and the version are updated deliberately.
- In Python, money is `decimal.Decimal`, quantized to the currency's minor unit only at output.

## Rationale

- Versioned contracts let old extractions be read correctly after schema changes.
- Exact arithmetic is essential, because validation rules compare sums to the cent.

## Consequences

- We need a migration function per major version to read old payloads.
- A currency minor-unit table (ISO 4217) is needed; it is a small, static dataset.

## Verified facts relied on

INF-3 (Pydantic JSON Schema generation).

## Reconsider when

A consumer requires a different serialization (for example integer minor units). Add it as an
export format; do not change the stored schema.

## Validating experiment

Property-based tests: parse → serialize → parse is the identity for money and dates across
locales; the sum of line items computed with `Decimal` never drifts.
