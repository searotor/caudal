"""Deployment tests (phase 6, criteria 4 and 5): the standalone image run as the compose file says.

They need Docker and a built image, so they run in the CI job ``deployment (compose, backup,
restore)``, which sets ``CAUDAL_DEPLOY_IMAGE`` to the image it built. Elsewhere:

* no Docker on the machine: the tests are skipped, unless the environment variable ``CI`` is set,
  where a missing Docker is a failure (the job must never pass by skipping);
* Docker present, ``CI`` not set and no ``CAUDAL_DEPLOY_IMAGE``: the image is built here;
* Docker present, ``CI`` set and no ``CAUDAL_DEPLOY_IMAGE``: skipped (the generic test jobs run
  every folder of ``tests/``; only the deployment job provides the image).
"""

from __future__ import annotations

import os
import socket
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from tests.deploy.support import REPO, Stack, docker_available, run
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

LOCAL_TAG = "caudal:deploy-local"


@pytest.fixture(scope="session")
def docker() -> None:
    if docker_available():
        return
    if os.environ.get("CI"):
        pytest.fail("Docker is not available in CI: the deployment tests cannot be skipped there")
    pytest.skip("Docker is not available on this machine")


@pytest.fixture(scope="session")
def image(docker: None) -> str:
    named = os.environ.get("CAUDAL_DEPLOY_IMAGE")
    if named:
        return named
    if os.environ.get("CI"):
        pytest.skip("CAUDAL_DEPLOY_IMAGE is set only by the deployment job")
    run(
        "docker", "build", "-f", str(REPO / "docker" / "Dockerfile"), "--target", "standalone",
        "-t", LOCAL_TAG, str(REPO), timeout=1800,
    )  # fmt: skip
    return LOCAL_TAG


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def stack_factory(image: str, tmp_path: Path) -> Iterator[Callable[..., Stack]]:
    stacks: list[Stack] = []

    def make(*, no_restart: bool = False) -> Stack:
        stack = Stack(image=image, port=free_port(), workdir=tmp_path, no_restart=no_restart)
        stacks.append(stack)
        return stack

    yield make
    for stack in stacks:
        stack.down()


def volume_job(image: str, volume: str, script: str, *, extra: tuple[str, ...] = ()) -> str:
    """Run ``script`` as root in a throwaway container with ``volume`` at ``/data``."""
    done: subprocess.CompletedProcess[str] = run(
        "docker", "run", "--rm", "--user", "0", "--entrypoint", "sh", "-v", f"{volume}:/data",
        *extra, image, "-c", script,
    )  # fmt: skip
    return done.stdout
