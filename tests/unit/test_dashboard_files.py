"""Static checks on the dashboard. They do not run the JavaScript; `make check-dashboard` does."""

import re

import pytest

from tests.conftest import ROOT

STATIC = ROOT / "src" / "voiceaudit" / "api" / "static"
HTML = (STATIC / "dashboard.html").read_text(encoding="utf-8")
SCRIPT = (STATIC / "dashboard.js").read_text(encoding="utf-8")
STYLE = (STATIC / "dashboard.css").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "sink",
    ["innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "createContextualFragment",
     "DOMParser", "srcdoc", "eval(", "Function(", "setTimeout(", "setAttribute(\"on", ".href", ".src"],
)
def test_script_never_turns_text_into_markup_or_code(sink):
    assert sink not in SCRIPT


@pytest.mark.parametrize("source", [HTML, SCRIPT, STYLE], ids=["html", "js", "css"])
def test_nothing_is_loaded_from_another_host(source):
    assert not re.search(r"https?:|['\"(]//|@import", source)


def test_page_has_no_inline_script_style_or_handlers():
    assert re.findall(r"<script[^>]*>(.*?)</script>", HTML, re.S) == [""]
    assert "<style" not in HTML
    assert not re.search(r"\s(on\w+|style)\s*=", HTML)


def test_script_only_reads():
    assert re.findall(r"fetch\(([^,)]*)", SCRIPT) == ['"/report"']
    assert not re.search(r"method\s*:|XMLHttpRequest|sendBeacon|WebSocket", SCRIPT)
