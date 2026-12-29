"""What happens to every reading after extraction and before it is stored (ADR-0075): the
supplier memory, then the checks a person's approval has to pass. The worker and the evaluation
harness both call `finalize`, so what is measured is what production does.

**The accept check.** Approving a document needs every required value, no failed rule and no open
critical discrepancy (ADR-0072). An automatic accept went through none of that: the discrepancy
engine ran only when somebody opened the document. Now an accept that a person could not approve
as it stands goes to that person, with the same codes the approval would show, prefixed
`approval_check:`. It can only make a decision stricter: nothing else is looked at or changed.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from documind import review as rv
from documind.extraction.extract import with_review
from documind.pipeline.process import ProcessResult
from documind.suppliers import SupplierMemory, apply_memory
from documind.verification.discrepancies import verify

PREFIX = "approval_check"


def check_accept(result: ProcessResult) -> ProcessResult:
    x = result.extraction
    if x.decision.action != "accept":
        return result
    output = result.to_dict()
    v = verify(output, today=x.settings.today)
    blockers = rv.approval_blockers(
        v.values,
        v.checks,
        [],
        rv.required_for(output),
        v.open_critical,
        rv.unchecked_marks(output, {}, v.items),
    )
    if not blockers:
        return result
    reasons = tuple(f"{PREFIX}:{b}" for b in blockers)
    return replace(result, extraction=with_review(x, {}, reasons))


def finalize(
    results: Sequence[ProcessResult], memory: SupplierMemory | None = None
) -> list[ProcessResult]:
    """`memory`: what people have confirmed about suppliers (ADR-0064); None: not used."""
    return [
        check_accept(replace(r, extraction=apply_memory(r.extraction, memory))) for r in results
    ]
