"""Structured logs with redaction (Stage 4.4): JSON lines, allowlisted context, exceptions
without their message, URLs without their query string."""

import json
import logging

from documind.logs import JsonFormatter


def line(record: logging.LogRecord) -> dict:
    return json.loads(JsonFormatter().format(record))


def record(msg="hello", args=(), name="documind.test", exc_info=None, **extra) -> logging.LogRecord:
    r = logging.LogRecord(name, logging.INFO, __file__, 1, msg, args, exc_info)
    r.__dict__.update(extra)
    return r


def test_a_line_is_json_with_only_allowed_context() -> None:
    out = line(record(extraction_id="e1", seconds=1.5, supplier_name="ACME Ltd", note="secret"))
    assert out["msg"] == "hello" and out["extraction_id"] == "e1" and out["seconds"] == 1.5
    assert "supplier_name" not in out and "note" not in out


def test_an_exception_keeps_its_type_and_frames_but_not_its_message() -> None:
    try:
        raise ValueError("the LLM's answer is not JSON: {'total': '1234.56'}")
    except ValueError:
        import sys

        out = line(record("extraction failed", exc_info=sys.exc_info()))
    assert out["error"] == "ValueError" and out["stack"]
    assert "1234.56" not in json.dumps(out)


def test_query_strings_are_removed_from_urls() -> None:
    access = record(
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "DELETE", "/v1/documents/abc?by=Priya&reason=erasure", "1.1", 200),
        name="uvicorn.access",
    )
    out = line(access)
    assert out["msg"] == "DELETE /v1/documents/abc 200" and out["http_status"] == 200
    assert "Priya" not in json.dumps(out)
    assert "Priya" not in line(record("GET /x?by=Priya done"))["msg"]
