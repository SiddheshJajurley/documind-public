"""Remediation R-07 (audit F-17): after signing in, the page goes back only to a page on this site.

Runs the real login.js under node (the same WHATWG URL parser as browsers) with a stub page.
Before R-07 the check was a prefix test, and "/\\evil.example" or "/\\t/evil.example" passed:
browsers read both as "//evil.example", a phishing page right after a genuine sign-in."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

LOGIN_JS = Path(__file__).resolve().parents[2] / "src" / "documind" / "web" / "static" / "login.js"
ORIGIN = "https://documind.localhost:8443"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="needs node (the browser's URL parser)")


def next_page(query: str) -> str:
    harness = f"""
        globalThis.location = {{ search: {json.dumps(query)}, origin: {json.dumps(ORIGIN)} }};
        globalThis.document = {{ getElementById: () => ({{ addEventListener() {{}} }}) }};
        // login.js is strict: an eval keeps its functions to itself, so export from inside it.
        eval(require("fs").readFileSync({json.dumps(str(LOGIN_JS))}, "utf8")
             + "\\n;globalThis.nextPage = nextPage;");
        process.stdout.write(globalThis.nextPage());
    """
    done = subprocess.run(
        [NODE, "-e", harness], capture_output=True, text=True, timeout=30, check=True
    )
    return done.stdout


@pytest.mark.parametrize(
    "query",
    [
        "?next=/%5Cevil.example/x",  # /\evil.example/x
        "?next=/%09/evil.example",  # tab, stripped by the parser
        "?next=//evil.example",
        "?next=https://evil.example/",
        "?next=javascript:alert(1)",
        "?next=%5C%5Cevil.example",
    ],
)
def test_a_next_page_on_another_site_goes_home(query) -> None:
    assert next_page(query) == "/"


@pytest.mark.parametrize(
    ("query", "page"),
    [
        ("", "/"),
        ("?next=/documents", "/documents"),
        ("?next=/review/abc%23top", "/review/abc#top"),
        ("?next=/documents%3Fstate%3Dneeds_review", "/documents?state=needs_review"),
        (f"?next={ORIGIN}/audit", "/audit"),  # this site, written in full
    ],
)
def test_a_next_page_on_this_site_is_kept(query, page) -> None:
    assert next_page(query) == page
