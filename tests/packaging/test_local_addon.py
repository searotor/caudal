"""The local add-on bundle (scripts/make_local_addon.sh): a folder Home Assistant can build."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "make_local_addon.sh"

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="no POSIX shell")


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("local-addon") / "caudal"
    subprocess.run(["sh", str(SCRIPT), "--allow-dirty", str(out)], check=True, capture_output=True)  # noqa: S603
    return out


def _copy_sources(dockerfile: str) -> list[str]:
    text = re.sub(r"\\\n", " ", dockerfile)
    sources: list[str] = []
    for line in text.splitlines():
        if line.startswith("COPY ") and "--from=" not in line:
            sources += line.split()[1:-1]
    return sources


def test_every_file_the_dockerfile_copies_is_in_the_bundle(bundle: Path) -> None:
    sources = _copy_sources((bundle / "Dockerfile").read_text("utf-8"))
    assert {"pyproject.toml", "uv.lock", "README.md", "app", "docker/dbtool.py"} <= set(sources)
    for source in sources:
        assert (bundle / source).exists(), source


def test_the_dockerignore_lets_every_copied_path_in(bundle: Path) -> None:
    ignore = (bundle / ".dockerignore").read_text("utf-8").splitlines()
    allowed = [ln[1:] for ln in ignore if ln.startswith("!")]
    for source in _copy_sources((bundle / "Dockerfile").read_text("utf-8")):
        assert any(source == a or source == a.rstrip("/") for a in allowed), source


def test_dockerfile_builds_the_addon_stage_by_default(bundle: Path) -> None:
    froms = [ln for ln in (bundle / "Dockerfile").read_text("utf-8").splitlines()]
    froms = [ln for ln in froms if ln.startswith("FROM ")]
    assert froms[-1] == "FROM runtime AS addon"
    assert not any("standalone" in ln for ln in froms)
    assert "USER 10001:10001" not in (bundle / "Dockerfile").read_text("utf-8").split("AS addon")[1]


def test_config_has_no_image_so_that_home_assistant_builds_it(bundle: Path) -> None:
    config = yaml.safe_load((bundle / "config.yaml").read_text("utf-8"))
    original = yaml.safe_load((REPO / "addon" / "config.yaml").read_text("utf-8"))
    assert "image" not in config
    assert "image" in original  # the repository keeps it for the published images
    assert {k: v for k, v in original.items() if k != "image"} == config
    assert config["ingress"] is True


def test_nothing_private_or_extra_in_the_bundle(bundle: Path) -> None:
    names = {p.name for p in bundle.iterdir()}
    assert names.isdisjoint({"private", "tests", "demo", ".git", "docs"})
    # Of profiles/, only the community catalog, and only its tracked files.
    assert {p.name for p in (bundle / "profiles").iterdir()} == {"community"}
    shipped = {
        p.relative_to(bundle).as_posix() for p in (bundle / "profiles").rglob("*") if p.is_file()
    }
    tracked = subprocess.run(
        ["git", "ls-files", "profiles/community"],
        cwd=REPO, capture_output=True, text=True, check=True,
    ).stdout.split()  # fmt: skip
    assert shipped == set(tracked)
    assert not list(bundle.rglob("__pycache__"))
    assert not list(bundle.rglob("*.pyc"))
    assert (REPO / "addon" / "config.yaml").read_text("utf-8").count("image:") == 1


def test_refuses_a_non_empty_output(bundle: Path) -> None:
    result = subprocess.run(  # noqa: S603
        ["sh", str(SCRIPT), "--allow-dirty", str(bundle)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1


INPUTS = [
    "addon/translations", "app", "pyproject.toml", "uv.lock", "README.md", ".dockerignore",
    "docker/entrypoint.sh", "docker/drop.sh", "docker/dbtool.py", "docker/healthcheck.py",
]  # fmt: skip


def test_bundle_app_files_are_exactly_the_tracked_ones(bundle: Path) -> None:
    tracked = subprocess.run(
        ["git", "ls-files", "--", "app"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.split()
    # tracked files that still exist in the working tree (--allow-dirty copies those)
    expected = {t for t in tracked if (REPO / t).is_file()}
    found = {p.relative_to(bundle).as_posix() for p in (bundle / "app").rglob("*") if p.is_file()}
    assert found == {t for t in expected}
    assert not [f for f in found if ".DS_Store" in f]


def test_untracked_files_never_enter_the_bundle(tmp_path: Path) -> None:
    junk = REPO / "app" / ".DS_Store"
    existed = junk.exists()
    junk.write_text("junk", "utf-8")
    try:
        out = tmp_path / "caudal"
        subprocess.run(  # noqa: S603
            ["sh", str(SCRIPT), "--allow-dirty", str(out)], check=True, capture_output=True
        )
        assert not list(out.rglob(".DS_Store"))
    finally:
        if not existed:
            junk.unlink()


def test_refuses_uncommitted_changes_without_allow_dirty(tmp_path: Path) -> None:
    dirty = subprocess.run(  # noqa: S603
        ["git", "status", "--porcelain", "--untracked-files=no", "--", *INPUTS],
        cwd=REPO, capture_output=True, text=True, check=True,
    ).stdout.strip()  # fmt: skip
    result = subprocess.run(  # noqa: S603
        ["sh", str(SCRIPT), str(tmp_path / "caudal")], capture_output=True, text=True, check=False
    )
    if dirty:
        assert result.returncode == 1
        assert "--allow-dirty" in result.stderr
    else:
        assert result.returncode == 0


def test_the_bundle_ships_the_community_catalog_where_the_app_looks(bundle: Path) -> None:
    # The image installs the app into the virtual environment (--no-editable), so the catalog
    # cannot be found next to the package: the Dockerfile copies it to IMAGE_CATALOG_ROOT.
    from app.imports.catalog import IMAGE_CATALOG_ROOT

    assert (bundle / "profiles" / "community" / "README.md").is_file()
    dockerfile = (bundle / "Dockerfile").read_text("utf-8")
    assert f"COPY profiles/community {IMAGE_CATALOG_ROOT}" in dockerfile
    allowed = (bundle / ".dockerignore").read_text("utf-8").splitlines()
    assert "!profiles/community/" in allowed


_LINK = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)[^)]*\)|<img[^>]+src=\"([^\"]+)\"|srcset=\"([^\"]+)\"")


@pytest.mark.parametrize("name", ["README.md", "DOCS.md"])
def test_the_pages_home_assistant_shows_link_only_to_what_the_bundle_has(
    bundle: Path, name: str
) -> None:
    # Home Assistant renders README.md on the add-on page and DOCS.md in its Documentation tab;
    # a relative link or image there must point to a file of the folder (or be an anchor or URL).
    text = (bundle / name).read_text("utf-8")
    for match in _LINK.finditer(text):
        target = next(g for g in match.groups() if g)
        if target.startswith(("http://", "https://", "#", "mailto:")):
            continue
        assert (bundle / target.split("#")[0]).is_file(), f"{name} links to {target}"


def test_the_bundle_readme_is_the_add_on_page_not_the_repository_one(bundle: Path) -> None:
    text = (bundle / "README.md").read_text("utf-8")
    assert text == (REPO / "addon" / "README.bundle.md").read_text("utf-8")
    assert "<img" not in text and "](" not in text
