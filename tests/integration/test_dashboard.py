"""The dashboard routes, served by the real API against real PostgreSQL and Redis."""

import os

import pytest

from tests.conftest import make_call, said

if not (os.environ.get("DATABASE_URL") and os.environ.get("REDIS_URL")):
    if os.environ.get("REQUIRE_SERVICES"):
        raise RuntimeError("services required but DATABASE_URL / REDIS_URL are not set")
    pytest.skip("needs PostgreSQL and Redis: run `make test`", allow_module_level=True)

from fastapi.testclient import TestClient

from tests.integration.services import Stack, fast_settings
from voiceaudit.api.app import create_app


@pytest.fixture
def stack(policy):
    stack = Stack(fast_settings(), policy)
    yield stack
    stack.close()


@pytest.mark.parametrize(
    "url, media_type, marker",
    [
        ("/dashboard", "text/html", 'src="/dashboard.js"'),
        ("/dashboard.js", "text/javascript", 'fetch("/report"'),
        ("/dashboard.css", "text/css", ".badge"),
    ],
)
def test_dashboard_files_are_served_with_a_strict_policy(stack, url, media_type, marker):
    with TestClient(create_app(stack.settings)) as client:
        response = client.get(url)
    assert response.status_code == 200 and marker in response.text
    assert response.headers["content-type"].startswith(media_type)
    csp = response.headers["content-security-policy"]
    assert "default-src 'none'" in csp and "script-src 'self'" in csp and "unsafe" not in csp
    assert response.headers["x-content-type-options"] == "nosniff"


def test_dashboard_routes_are_read_only_and_serve_nothing_else(stack):
    stack.send(make_call(), publish=False)
    before = stack.rows()
    with TestClient(create_app(stack.settings)) as client:
        for url in ("/dashboard", "/dashboard.js", "/dashboard.css"):
            assert client.get(url).status_code == 200
            for method in ("post", "put", "delete"):
                assert getattr(client, method)(url).status_code == 405
        assert client.get("/static/dashboard.js").status_code == 404
    assert stack.rows() == before


def test_report_has_what_the_page_reads_and_masks_numbers(stack):
    hostile = make_call(
        said("agent", "<script>alert(1)</script> we will have you arrested, card 4111111111111111"),
        call_id="<img src=x onerror=alert(1)>",
    )
    stack.send(hostile)
    stack.drain(stack.worker())
    with TestClient(create_app(stack.settings)) as client:
        response = client.get("/report")
    assert response.headers["content-type"].startswith("application/json")
    report = response.json()
    assert {"policy", "summary", "calls", "unidentified", "pending_records"} <= report.keys()
    (call,) = report["calls"]
    assert call["call_id"] == "<img src=x onerror=alert(1)>"  # data stays data; the page must not parse it
    excerpts = [e["text"] for v in call["versions"] for f in v["findings"] for e in f["excerpts"]]
    assert excerpts and all("4111" not in text for text in excerpts)
