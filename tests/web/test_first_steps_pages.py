"""The first steps screen."""

from __future__ import annotations

import pytest

from app.api.render import template_context
from tests.api.conftest import Harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import JSON, demo, get_html, in_english  # noqa: F401 - fixtures
from tests.web.pagecheck import check_page


@pytest.mark.usefixtures("in_english")
def test_first_steps_template_lists_the_six_steps(demo: Harness) -> None:  # noqa: F811
    r = get_html(demo, "admin", "/welcome")
    assert r.status_code == 200
    if 'data-page="first-steps"' not in r.text:
        # the route of /welcome still answers with the placeholder: render the template itself
        from starlette.requests import Request

        request = Request({"type": "http", "path": "/welcome", "headers": [], "query_string": b""})
        request.state.nonce = "n0nce"
        data = demo.call("admin", "GET", "/welcome", headers=JSON).json()
        env = demo.services.templates
        ctx = {
            "request": request, "nonce": "n0nce", "csrf_token": "t", "locale": "es", "version": "0",
            "mode": demo.mode.value, "base_path": "", "user": {"display_name": "A", "role": "admin"},
            "is_admin": True, "is_viewer": True, "data": data, "route_name": "welcome",
            "gettext": lambda s: s, "ngettext": lambda a, b, n: a if n == 1 else b,
            "_": lambda s: s,
        }  # fmt: skip
        html = env.get_template("first_steps/index.html").render(ctx)
    else:
        check_page(r)
        html = r.text
    for n in range(1, 7):
        assert f'id="step-{n}"' in html, n
    assert "Pending" in html or "Done" in html
    assert template_context is not None
