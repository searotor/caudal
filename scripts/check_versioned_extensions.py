"""Fail if a data-file extension is versioned outside the allowed exceptions (REP-I2).

    uv run python scripts/check_versioned_extensions.py

The repository is public: real statements usually travel as .csv, .xls, .xlsx, .xml, .ods or
.pdf. Test and demo files are generated at run time, never committed. Exceptions: the invented
fund sample of phase 2, the optional ``demo/expected/pp_reference.json``, the generated
``profiles/community/index.json``, the figures of the
invented households in ``tests/golden/`` and the invented
sample and ``expected.json`` of each community profile, and the ``.html`` Jinja templates
under ``app/<package>/templates/``. Messages carry
the path only. Exit code 0 when clean, 1 otherwise.
"""

from __future__ import annotations

import subprocess  # nosec B404
import sys
from collections.abc import Iterable, Sequence
from pathlib import PurePosixPath

FORBIDDEN_SUFFIXES = frozenset(
    {
        ".csv", ".tsv", ".txt", ".json", ".xls", ".xlsx", ".xlsm", ".xlsb", ".xml", ".ods",
        ".pdf", ".html", ".htm", ".ofx", ".qif", ".zip", ".gz", ".caudal",
    }
)  # fmt: skip
# addon/apparmor.txt: the file name Home Assistant requires for an add-on AppArmor profile.
ALLOWED_EXACT = frozenset(
    {
        "docs/providers/funds_sample_60.csv",
        "demo/expected/pp_reference.json",
        "addon/apparmor.txt",
        # licence texts of the included software (1.0.0rc7): no data of anybody
        "THIRD_PARTY_LICENSES.txt",
        # generated list of the community profiles (refs and hashes): no data of anybody
        "profiles/community/index.json",
        # figures of the two invented households, written by scripts/update_figures.py
        "tests/golden/small.json",
        "tests/golden/large.json",
    }
)
# Community profile folders (SPEC 6.5, COM-I2): text samples and the expected result only.
COMMUNITY_FILES = frozenset({"sample.csv", "sample.html", "sample.txt", "expected.json"})


def is_allowed(path: str) -> bool:
    if path in ALLOWED_EXACT:
        return True
    parts = PurePosixPath(path).parts
    # Hash-pinned CI tool requirements (Dependabot needs the requirements-*.txt name).
    if (
        len(parts) == 3
        and parts[:2] == (".github", "tools")
        and parts[2].startswith("requirements-")
        and parts[2].endswith(".txt")
    ):
        return True
    # Jinja templates of the web interface (SPEC 10): code, never data.
    if (
        len(parts) >= 4
        and parts[0] == "app"
        and parts[2] == "templates"
        and PurePosixPath(path).suffix == ".html"
    ):
        return True
    return (
        len(parts) >= 4 and parts[:2] == ("profiles", "community") and parts[-1] in COMMUNITY_FILES
    )


def violations(paths: Iterable[str]) -> list[str]:
    return sorted(
        p
        for p in paths
        if PurePosixPath(p).suffix.lower() in FORBIDDEN_SUFFIXES and not is_allowed(p)
    )


def tracked_files() -> list[str]:
    out = subprocess.run(  # nosec B603 B607
        ["git", "ls-files", "-z"],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout
    return [p.decode("utf-8", "surrogateescape") for p in out.split(b"\0") if p]


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    bad = violations(args or tracked_files())
    for path in bad:
        sys.stderr.write(f"E_VERSIONED_DATA_FILE {path}\n")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
