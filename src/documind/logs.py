"""Structured JSON logs with redaction (Stage 4.4, docs/PHASE4_DESIGN.md).

One JSON object per line on stderr: `ts`, `level`, `logger`, `msg`, and allowlisted context
(`extraction_id`, `seconds`, `status`...). **What a document says never reaches the logs:**
- our own log calls pass ids, codes and timings only, as `extra={...}`; any other extra key is
  dropped (`ALLOWED`);
- **exceptions** are logged as their type and stack frames (file, line, function), never their
  message: a parser or LLM error can quote the document ("the LLM's answer is not JSON: {...}");
- **URLs** lose their query string (`DELETE /v1/documents/{id}?by=<name>&reason=<why>`);
- third-party loggers that print their own coloured lines (RapidOCR) are routed through this
  formatter at WARNING.
The redaction test (`tests/integration/test_api_db.py::test_logs_never_contain_document_values`)
processes and reviews a document whose values are known and searches every log line for them.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import sys
import traceback

ALLOWED = frozenset(
    {
        "extraction_id",
        "document_id",
        "user",  # an account name (Stage 6.4), never a password
        "job_id",
        "attempts",
        "status",
        "action",
        "path",
        "seconds",
        "reasons",
        "code",
        "count",
        "runs",
        "method",
        "http_status",
    }
)
QUERY = re.compile(r"\?[^\s\"']*")


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        out = {
            "ts": dt.datetime.fromtimestamp(record.created, dt.UTC).isoformat(
                timespec="milliseconds"
            ),
            "level": record.levelname.lower(),
            "logger": record.name,
            "msg": _message(record),
        }
        out |= {k: v for k, v in record.__dict__.items() if k in ALLOWED}
        if record.exc_info and record.exc_info[0] is not None:
            kind, _, tb = record.exc_info
            out["error"] = kind.__name__
            out["stack"] = [
                f"{frame.filename.rsplit('/', 1)[-1]}:{frame.lineno} {frame.name}"
                for frame in traceback.extract_tb(tb)
            ][-8:]
        return json.dumps(out, default=str)


def _message(record: logging.LogRecord) -> str:
    if record.name == "uvicorn.access" and isinstance(record.args, tuple) and len(record.args) == 5:
        _, method, path, _, status = record.args
        record.method, record.http_status = method, status
        return f"{method} {QUERY.sub('', str(path))} {status}"
    try:
        message = record.getMessage()
    except Exception:  # noqa: BLE001 - a bad format string must not lose the record
        message = str(record.msg)
    return QUERY.sub("", message)


def configure(level: str | None = None) -> None:
    """JSON lines on stderr for the API and the worker (DOCUMIND_LOG_LEVEL, default INFO)."""
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(level or os.environ.get("DOCUMIND_LOG_LEVEL", "INFO"))
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "procrastinate", "RapidOCR"):
        logger = logging.getLogger(name)
        logger.handlers[:] = []
        logger.propagate = True
    logging.getLogger("RapidOCR").setLevel(logging.WARNING)
    logging.getLogger("httpx").setLevel(logging.WARNING)
