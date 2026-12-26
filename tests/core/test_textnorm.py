"""The ASCII fast path of the search fold gives the same text as the full Unicode fold."""

from __future__ import annotations

from hypothesis import given
from hypothesis import strategies as st

from app.core.textnorm import _search_fold_unicode, search_fold


@given(st.text(alphabet=st.characters(max_codepoint=127), max_size=60))
def test_the_ascii_path_folds_like_the_unicode_one(value: str) -> None:
    assert search_fold(value) == (_search_fold_unicode(value) if value else "")


def test_accents_and_case_still_fold() -> None:
    assert (
        search_fold("  FARMÁCIA  Central ")
        == search_fold("farmacia central")
        == ("farmacia central")
    )
