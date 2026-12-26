"""CI of the community profile catalog (SPEC 6.5, IMPORT_PROFILES 17 bis, THREAT_MODEL COM-*).

    uv run python scripts/check_community_profiles.py                 # the whole catalog
    uv run python scripts/check_community_profiles.py profiles/community/es/some-bank/statement
    uv run python scripts/check_community_profiles.py --print-expected FOLDER   # contributors

Exit code 0 if every checked folder passes, 1 otherwise. Messages carry a ref, a stable ``E_COM_*``
or ``E_*`` code and a location (file, key path, line or row): never a value from the files.
``--print-expected`` prints the summary that the sample produces, to write ``expected.json``:
review it by hand before committing (it is the declaration that the PR reviewer compares).

Binary samples (``sample.txt`` of an XLS or XLSX profile, see ``app/imports/sample_spec.py``) are
turned into a workbook in memory with the hand-written writers of ``app/imports/binfmt.py``.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.community.index import INDEX_NAME, index_is_current  # noqa: E402
from app.imports.catalog import default_catalog_root  # noqa: E402
from app.imports.catalog_ci import (  # noqa: E402
    Finding,
    check_catalog,
    check_folder,
    discover,
)
from app.imports.community import build_binary  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the community profile catalog.")
    parser.add_argument("folders", nargs="*", type=Path, help="profile folders (default: all)")
    parser.add_argument("--root", type=Path, default=None, help="catalog root")
    parser.add_argument("--print-expected", action="store_true", help="print the sample summary")
    args = parser.parse_args(argv)
    root = (args.root or default_catalog_root()).resolve()
    if not root.is_dir():
        sys.stderr.write("E_COM_STRUCTURE (root)\n")
        return 1
    if args.print_expected:
        by_path = {path.resolve(): ref for ref, path in discover(root)[0]}
        status = 0
        for folder in args.folders:
            ref = by_path.get(folder.resolve())
            if ref is None:
                sys.stderr.write("E_COM_STRUCTURE (not a profile folder)\n")
                status = 1
                continue
            result = check_folder(folder.resolve(), ref, build_binary)
            if result.summary is None:
                sys.stderr.write("".join(f"{f}\n" for f in result.findings))
                status = 1
                continue
            sys.stdout.write(result.summary.to_json())
        return status
    only = [p.resolve() for p in args.folders] or None
    findings = check_catalog(root, only, build_binary)
    # the repository catalog always needs its index; another tree only if it has one
    if (args.root is None or (root / INDEX_NAME).exists()) and not index_is_current(root):
        findings.append(Finding("(catalog)", "E_COM_INDEX_OUTDATED", INDEX_NAME))
    for finding in findings:
        sys.stderr.write(f"{finding}\n")
    if findings:
        sys.stderr.write(f"{len(findings)} finding(s)\n")
        return 1
    sys.stdout.write("community profiles: OK\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
