"""The parser sandbox: a child process with time and memory limits (marker `sandbox`;
docs/SANDBOX_DESIGN.md). A hang, a crash or an over-allocation rejects that file, and the next
file is parsed normally."""

import sys
import time

import pytest

from documind.pipeline.process import InputRejected, process_bytes
from documind.sandbox import ParseRejected, Sandbox
from documind.synth.hostile_files import HOSTILE_FILES
from documind.synth.invoice import make_invoice

pytestmark = pytest.mark.sandbox


@pytest.fixture(scope="module")
def sandbox():
    with Sandbox(timeout=5) as s:
        yield s


def clean_page_works(sandbox) -> None:
    page = sandbox.pdf(make_invoice(1).pdf, 200)
    assert page.pages == 1 and len(page.words) > 20


def test_a_page_is_parsed_the_same_in_the_sandbox(sandbox) -> None:
    from documind.sandbox import parse_pdf

    here, there = parse_pdf(make_invoice(2).pdf, 200), sandbox.pdf(make_invoice(2).pdf, 200)
    assert (here.gray == there.gray).all() and here.words == there.words and here.dpi == there.dpi


def test_a_hang_is_killed_and_the_next_file_works(sandbox) -> None:
    started = time.perf_counter()
    with pytest.raises(ParseRejected) as e:
        sandbox._call("_test_sleep", 60)
    assert e.value.code == "parse_timeout" and time.perf_counter() - started < 10
    clean_page_works(sandbox)


def test_a_crash_is_caught_and_the_next_file_works(sandbox) -> None:
    with pytest.raises(ParseRejected) as e:
        sandbox._call("_test_exit", 139)
    assert e.value.code == "parser_crashed" and "139" in str(e.value)
    clean_page_works(sandbox)


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT_AS exists only on Linux")
def test_an_over_allocation_is_too_complex_and_the_next_file_works(sandbox) -> None:
    with pytest.raises(ParseRejected) as e:
        sandbox._call("_test_allocate", 4096)
    assert e.value.code == "too_complex"
    clean_page_works(sandbox)


def test_the_pipeline_rejects_a_huge_page_through_the_sandbox(sandbox) -> None:
    huge = next(h for h in HOSTILE_FILES if h.name == "page_14400pt")
    with pytest.raises(InputRejected) as e:
        process_bytes(huge.make(), sandbox=sandbox)
    assert e.value.code == "page_too_large"
