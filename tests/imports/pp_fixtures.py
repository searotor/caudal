"""Fixtures of the Portfolio Performance tests (loaded with ``pytest_plugins``)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.imports.pp_support import PpEnv, make_pp_env


@pytest.fixture(scope="session")
def demo_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The demo generated once per test session (seed 42)."""
    from tests.integration.demo_ledger import generate

    out = tmp_path_factory.mktemp("pp_demo") / "demo"
    generate(out, 42)
    return out


@pytest.fixture
def pp_env(tmp_path: Path) -> Iterator[PpEnv]:
    yield from make_pp_env(tmp_path / "env")
