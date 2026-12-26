from __future__ import annotations

from tests.api.conftest import Harness


def test_home_for_each_level(harness: Harness) -> None:
    for who in ("admin", "viewer", "guest"):
        r = harness.call(who, "GET", "/", headers={"Accept": "application/json"})
        assert r.status_code == 200, (who, r.text)
    guest = harness.call("guest", "GET", "/", headers={"Accept": "application/json"}).json()
    assert set(guest) == {"app_name", "version", "display_name", "locale", "message"}
