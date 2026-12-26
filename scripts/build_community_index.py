"""Write ``profiles/community/index.json`` (the list that «Look for new profiles» downloads).

    uv run python scripts/build_community_index.py           # write it
    uv run python scripts/build_community_index.py --check   # exit 1 if it is out of date

Run it after adding or changing a community profile; ``check_community_profiles.py`` fails while
the committed index does not match the folders.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.community.index import INDEX_NAME, IndexInvalid, build_index, index_is_current  # noqa: E402
from app.imports.catalog import default_catalog_root  # noqa: E402


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the community catalog index.")
    parser.add_argument("--root", type=Path, default=None, help="catalog root")
    parser.add_argument("--check", action="store_true", help="only verify the committed index")
    args = parser.parse_args(argv)
    root = (args.root or default_catalog_root()).resolve()
    if args.check:
        if index_is_current(root):
            return 0
        sys.stderr.write("E_COM_INDEX_OUTDATED (index.json)\n")
        return 1
    try:
        text = build_index(root)
    except (IndexInvalid, OSError):
        sys.stderr.write("E_COM_STRUCTURE (index.json)\n")
        return 1
    (root / INDEX_NAME).write_bytes(text.encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
