"""The static web pages keep the rules in design-system/MASTER.md §2 that a browser cannot be
trusted to report: the production CSP (no inline styles or scripts), text-only DOM insertion
(OCR text is attacker-controlled), and token discipline in the CSS. No browser, no server."""

import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "src" / "documind" / "web" / "static"
HTML = sorted(WEB.glob("*.html"))
JS = sorted(WEB.glob("*.js"))
CSS = sorted(WEB.glob("*.css"))


@pytest.mark.parametrize("page", HTML, ids=lambda p: p.name)
def test_html_has_nothing_the_production_csp_would_block(page: Path) -> None:
    text = page.read_text(encoding="utf-8")
    assert "<style" not in text, "inline <style> (style-src 'self')"
    assert not re.search(r"\sstyle\s*=", text), "style attribute (style-src 'self')"
    assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", text), (
        "inline <script> (script-src 'self')"
    )
    assert not re.search(r"\son[a-z]+\s*=", text), "inline event handler (script-src 'self')"
    assert not re.search(r"(src|href)=\"(https?:)?//", text), "a resource from another origin"


@pytest.mark.parametrize("page", HTML, ids=lambda p: p.name)
def test_every_static_file_a_page_names_exists(page: Path) -> None:
    for name in re.findall(r"/static/([\w.-]+)", page.read_text(encoding="utf-8")):
        assert (WEB / name).is_file(), f"{page.name} loads a missing /static/{name}"


@pytest.mark.parametrize("script", JS, ids=lambda p: p.name)
def test_scripts_never_insert_html(script: Path) -> None:
    text = script.read_text(encoding="utf-8")
    for api in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval("):
        assert api not in text, f"{script.name} uses {api}: server values must go in as text"


def _defined_and_used() -> tuple[set[str], set[str]]:
    defined, used = set(), set()
    for sheet in CSS:
        text = sheet.read_text(encoding="utf-8")
        defined |= set(re.findall(r"(--[\w-]+)\s*:", text))
        # Only uses without a fallback must be defined somewhere.
        used |= set(re.findall(r"var\((--[\w-]+)\s*\)", text))
    for script in JS:
        defined |= set(
            re.findall(r"setProperty\(\s*[\"'`](--[\w-]+)", script.read_text(encoding="utf-8"))
        )
    return defined, used


def test_every_css_variable_used_is_defined() -> None:
    defined, used = _defined_and_used()
    assert not used - defined, f"undefined CSS variables: {sorted(used - defined)}"


def _block(text: str, selector: str) -> set[str]:
    start = text.index(selector)
    body = text[text.index("{", start) + 1 : text.index("}", start)]
    return set(re.findall(r"(--[\w-]+)\s*:", body))


def test_both_dark_theme_blocks_define_the_same_tokens() -> None:
    """Dark tokens are written twice (data-theme="dark" and the system media query); a token
    added to one and not the other shows only in one of the two dark modes."""
    text = (WEB / "app.css").read_text(encoding="utf-8")
    dark = _block(text, ':root[data-theme="dark"]')
    system = _block(text, ':root[data-theme="system"]')
    assert dark == system, f"differ: {sorted(dark ^ system)}"
    light = _block(text, ":root {")
    assert dark <= light, f"dark-only tokens with no light value: {sorted(dark - light)}"


def test_the_review_page_says_read_not_confirmed_for_machine_values() -> None:
    """MASTER.md §6: a machine value with no doubt is "Read"; "Checked"/"Corrected" are a
    person's and come from review.fields only."""
    text = (WEB / "review.js").read_text(encoding="utf-8")
    states = re.search(r"const STATES = \{(.*?)\};", text, re.S).group(1)
    assert 'ok: ["Read", "s-machine"]' in states
    assert "Confirmed" not in states and "Checked" not in states
