"""Write the figures snapshots of `tests/golden/` again (`small.json` and `large.json`).

    uv run python scripts/update_figures.py [small] [large]

Only for a change of figures that was decided and written down beforehand: `git diff` must then
show that change and nothing else. Takes about two minutes. Invented data only.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from tests.golden import figures, households  # noqa: E402 - needs the repository in the path


def main(names: list[str]) -> int:
    for name in names or ["small", "large"]:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            if name == "small":
                document, today = households.small_document(root / "demo")
            elif name == "large":
                document, today = households.large_document()
            else:
                sys.stderr.write("usage: update_figures.py [small] [large]\n")
                return 2
            households.write_database(document, root / "home.db", today)
            text = figures.snapshot(root / "home.db", root / "data", today, whole=name == "small")
        (REPO / "tests" / "golden" / f"{name}.json").write_text(text, "utf-8")
        sys.stdout.write(f"{name}.json: {len(text)} characters\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
