"""`GET /metrics`: Prometheus text format, written by hand (Stage 4.4, docs/PHASE4_DESIGN.md).

Everything is computed from the database at scrape time, so the API and the worker need no shared
counters and a restart loses nothing. Only counts, codes and timings: no value from a document
(review reasons are codes like `document_number:uncertain_ocr`).
"""

from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session

import documind

BUCKETS = (1, 2, 5, 10, 20, 30, 60, 120, 300)


def _label(value: object) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")


class _Out:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def metric(self, name: str, kind: str, help_text: str, rows) -> None:
        self.lines += [f"# HELP {name} {help_text}", f"# TYPE {name} {kind}"]
        for labels, value in rows:
            body = ",".join(f'{k}="{_label(v)}"' for k, v in labels.items())
            self.lines.append(f"{name}{{{body}}} {value}" if body else f"{name} {value}")


def render(session: Session, settings: dict) -> str:
    out = _Out()

    def rows(sql: str, *keys: str):
        return [
            ({k: r[i] for i, k in enumerate(keys)}, r[len(keys)])
            for r in session.execute(text(sql)).all()
        ]

    out.metric(
        "documind_build_info",
        "gauge",
        "Version and settings of this DocuMind.",
        [({"version": documind.__version__} | settings, 1)],
    )
    out.metric(
        "documind_documents",
        "gauge",
        "Documents stored.",
        rows("SELECT count(*) FROM documents"),
    )
    out.metric(
        "documind_extractions",
        "gauge",
        "Extractions by status.",
        rows("SELECT status, count(*) FROM extractions GROUP BY status", "status"),
    )
    out.metric(
        "documind_decisions",
        "gauge",
        "Finished extractions by the machine's decision.",
        rows(
            "SELECT action, count(*) FROM extractions WHERE status = 'succeeded' GROUP BY action",
            "action",
        ),
    )
    out.metric(
        "documind_reviews",
        "gauge",
        "Extractions by human review status.",
        rows(
            "SELECT coalesce(review_status, 'not_started'), count(*) FROM extractions"
            " WHERE status = 'succeeded' GROUP BY 1",
            "review_status",
        ),
    )
    out.metric(
        "documind_review_reasons",
        "gauge",
        "Review reason codes across finished extractions.",
        rows(
            "SELECT reason, count(*) FROM extractions,"
            " jsonb_array_elements_text(result->'decision'->'reasons') AS reason"
            " WHERE status = 'succeeded' GROUP BY reason ORDER BY 2 DESC LIMIT 50",
            "reason",
        ),
    )
    out.metric(
        "documind_review_events",
        "gauge",
        "Review actions recorded in the audit.",
        rows("SELECT action, count(*) FROM review_events GROUP BY action", "action"),
    )
    # Processing time, per reading path, as a histogram.
    seconds = session.execute(
        text(
            "SELECT result->'source'->>'path', extract(epoch FROM finished_at - started_at)"
            " FROM extractions WHERE status = 'succeeded' AND started_at IS NOT NULL"
            " AND finished_at IS NOT NULL"
        )
    ).all()
    histogram = []
    for path in sorted({p for p, _ in seconds if p}):
        values = [float(s) for p, s in seconds if p == path]
        for bound in BUCKETS:
            histogram.append(({"path": path, "le": bound}, sum(v <= bound for v in values)))
        histogram.append(({"path": path, "le": "+Inf"}, len(values)))
    out.metric(
        "documind_processing_seconds_bucket",
        "gauge",
        "Processing seconds per document by reading path (cumulative buckets).",
        histogram,
    )
    out.metric(
        "documind_processing_seconds_sum",
        "gauge",
        "Total processing seconds by reading path.",
        [
            ({"path": p}, round(sum(float(s) for q, s in seconds if q == p), 3))
            for p in sorted({p for p, _ in seconds if p})
        ],
    )
    llm = session.execute(
        text(
            "SELECT count(*), coalesce(sum((result->'llm'->>'seconds')::float), 0)"
            " FROM extractions WHERE result->'llm'->>'seconds' IS NOT NULL"
        )
    ).one()
    out.metric(
        "documind_llm_calls", "gauge", "Extractions where the LLM was asked.", [({}, llm[0])]
    )
    out.metric(
        "documind_llm_seconds_sum", "gauge", "Seconds spent in the LLM.", [({}, round(llm[1], 3))]
    )
    if session.execute(text("SELECT to_regclass('procrastinate_jobs') IS NOT NULL")).scalar_one():
        out.metric(
            "documind_worker_seen_seconds",
            "gauge",
            "Seconds since any worker's last heartbeat (every 5 s while one runs); absent: never.",
            rows(
                "SELECT round(extract(epoch FROM now() - max(last_heartbeat))::numeric, 1)"
                " FROM procrastinate_workers HAVING max(last_heartbeat) IS NOT NULL"
            ),
        )
        out.metric(
            "documind_queue_jobs",
            "gauge",
            "Queue jobs by task and status.",
            rows(
                "SELECT task_name, status::text, count(*) FROM procrastinate_jobs"
                " GROUP BY task_name, status",
                "task",
                "status",
            ),
        )
    return "\n".join(out.lines) + "\n"
