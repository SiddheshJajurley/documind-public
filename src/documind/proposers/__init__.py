"""Models that propose field values, behind one contract (Part A, ADR-0052,
docs/PROPOSER_CONTRACT_DESIGN.md).

- `base`: what a model sees (`Page`) and what it answers (`Proposal`, `Answer`).
- `apply`: the core. It grounds every answer on the page's words, parses the value with the
  rules' own parsers, fills or checks fields, and records agreement. Safety lives here, once.
- `llm`, `tagger`: the adapters for the small LLM (ADR-0032) and the trained tagger (ADR-0047).
"""
