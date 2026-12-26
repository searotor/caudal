"""Fuzzing of the Portfolio Performance XML reader and mapping with hypothesis.

Only the importer's own errors (``ImportError_``) may escape; whatever the reader accepts must
also validate and map without an unexpected exception. The quick variants run by default; the
10 000-example variants are marked ``slow``.
"""

from __future__ import annotations

from collections.abc import Callable
from xml.sax.saxutils import escape, quoteattr

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.pp.mapping import map_document
from app.imports.pp.model import document_from_workbook
from app.imports.pp.reader import flatten
from app.imports.types import ImportError_, Limits
from tests.imports.pp_support import Doc

LIMITS = Limits(max_bytes=200_000, max_rows=300, max_xml_elements=600, max_xml_depth=64)
NO_DEADLINE = {"deadline": None, "suppress_health_check": list(HealthCheck)}


def check(data: bytes) -> None:
    try:
        book = flatten(data, LIMITS)
    except ImportError_:
        return
    document = document_from_workbook(book)  # the reader's own output always validates
    result = map_document(document)
    assert all(issue.ref.sheet == 4 for issue in result.issues)


def seed_document() -> bytes:
    doc = Doc()
    sec = doc.security("Fondo", isin="QZ0000000009", prices=(("2024-01-02", 1_000_000_000),))
    usd = doc.security("Acción", "USD", isin="QZ0000000017")
    cash, other = doc.account("Caja"), doc.account("Otra")
    port, port2 = doc.portfolio("Cartera", cash), doc.portfolio("Dos", other)
    doc.cash(cash, "DEPOSIT", "2024-01-01T09:00", 100_000)
    doc.cash(
        cash, "DIVIDENDS", "2024-01-05", 500, security=sec, units=(doc.unit("TAX", "EUR", 90),)
    )
    doc.trade(
        port,
        cash,
        sec,
        "BUY",
        "2024-01-02T10:30",
        10_100,
        1_000_000_000,
        units=(doc.unit("FEE", "EUR", 100),),
    )
    doc.trade(
        port,
        cash,
        usd,
        "BUY",
        "2024-01-03",
        9100,
        100_000_000,
        units=(doc.unit("GROSS_VALUE", "EUR", 9000, ("USD", 10000, "0.9")),),
    )
    doc.transfer("account-transfer", cash, other, "2024-01-03", "2024-01-04", 5000, 5000)
    doc.transfer(
        "portfolio-transfer",
        port,
        port2,
        "2024-02-01",
        "2024-02-02",
        6000,
        6000,
        security=sec,
        shares=500_000_000,
    )
    doc.delivery(port, sec, "DELIVERY_INBOUND", "2024-01-09", 100, 100_000_000)
    return doc.bytes()


SEED = seed_document()
SEED_ID = Doc().bytes("id")


def mutate(seed: bytes) -> st.SearchStrategy[bytes]:
    flips = st.lists(st.tuples(st.integers(0, len(seed) - 1), st.integers(0, 255)), max_size=10)
    cuts = st.lists(st.tuples(st.integers(0, len(seed)), st.integers(0, 40)), max_size=4)
    inserts = st.lists(st.tuples(st.integers(0, len(seed)), st.binary(max_size=30)), max_size=3)

    def build(
        f: list[tuple[int, int]], c: list[tuple[int, int]], i: list[tuple[int, bytes]]
    ) -> bytes:
        data = bytearray(seed)
        for pos, value in f:
            data[pos] = value
        for pos, length in c:
            del data[pos : pos + length]
        for pos, blob in i:
            data[pos:pos] = blob
        return bytes(data)

    return st.builds(build, flips, cuts, inserts)


PATHS = st.one_of(
    st.from_regex(r"(\.\./){0,8}[a-z]{1,10}(/[a-z-]{1,12}(\[[0-9]{1,2}\])?){0,6}", fullmatch=True),
    st.text(alphabet="./[]0123456789abcdef-", max_size=40),
    st.integers(0, 40).map(str),
)
TAGS = st.sampled_from(
    [
        "securities",
        "security",
        "accounts",
        "account",
        "portfolios",
        "portfolio",
        "transactions",
        "account-transaction",
        "portfolio-transaction",
        "crossEntry",
        "referenceAccount",
        "units",
        "unit",
        "amount",
        "forex",
        "exchangeRate",
        "date",
        "shares",
        "type",
        "currencyCode",
        "name",
        "prices",
        "price",
        "uuid",
        "isin",
        "portfolioTransaction",
        "accountTransaction",
        "transactionFrom",
        "transactionTo",
        "accountFrom",
        "accountTo",
        "portfolioFrom",
        "portfolioTo",
        "watchlists",
        "settings",
        "other",
    ]
)
ATTRS = st.dictionaries(
    st.sampled_from(["reference", "id", "class", "type", "t", "v", "currency", "amount"]),
    st.one_of(
        PATHS,
        st.sampled_from(
            [
                "buysell",
                "account-transfer",
                "portfolio-transfer",
                "FEE",
                "TAX",
                "GROSS_VALUE",
                "EUR",
                "USD",
                "2024-01-02",
                "100",
            ]
        ),
    ),
    max_size=3,
)
TEXTS = st.one_of(
    st.none(),
    st.sampled_from(
        [
            "BUY",
            "SELL",
            "DEPOSIT",
            "DIVIDENDS",
            "TRANSFER_OUT",
            "TRANSFER_IN",
            "DELIVERY_INBOUND",
            "EUR",
            "USD",
            "2024-01-02T10:00",
            "2024-01-02",
            "100",
            "100000000",
            "-5",
            "0.9",
            "true",
            "false",
            "QZ0000000009",
        ]
    ),
    st.text(max_size=12),
)
Tree = tuple[str, dict[str, str], str | None, list["Tree"]]


def trees() -> st.SearchStrategy[Tree]:
    leaf: st.SearchStrategy[Tree] = st.tuples(TAGS, ATTRS, TEXTS, st.just([]))
    return st.recursive(
        leaf,
        lambda inner: st.tuples(TAGS, ATTRS, st.none(), st.lists(inner, max_size=5)),
        max_leaves=40,
    )


def render(tree: Tree) -> str:
    tag, attrs, text, children = tree
    head = tag + "".join(f" {k}={quoteattr(v)}" for k, v in attrs.items())
    if children:
        return f"<{head}>" + "".join(render(c) for c in children) + f"</{tag}>"
    return f"<{head}>{escape(text)}</{tag}>" if text is not None else f"<{head}/>"


def soup() -> st.SearchStrategy[bytes]:
    def build(children: list[Tree], root_id: bool) -> bytes:
        root = '<client id="1">' if root_id else "<client>"
        body = "<version>70</version><baseCurrency>EUR</baseCurrency>"
        return (root + body + "".join(render(c) for c in children) + "</client>").encode()

    return st.builds(build, st.lists(trees(), max_size=4), st.booleans())


def runner(
    strategy: st.SearchStrategy[bytes],
) -> tuple[Callable[[bytes], None], Callable[[bytes], None]]:
    @settings(max_examples=200, **NO_DEADLINE)  # type: ignore[arg-type]
    @given(strategy)
    def quick(data: bytes) -> None:
        check(data)

    @pytest.mark.slow
    @settings(max_examples=10_000, **NO_DEADLINE)  # type: ignore[arg-type]
    @given(strategy)
    def slow(data: bytes) -> None:
        check(data)

    return quick, slow


test_random_bytes, test_random_bytes_slow = runner(st.binary(max_size=400))
test_prefixed_bytes, test_prefixed_bytes_slow = runner(
    st.binary(max_size=300).map(lambda b: b"<client><version>70</version>" + b)
)
test_mutated_valid_file, test_mutated_valid_file_slow = runner(mutate(SEED))
test_mutated_id_file, test_mutated_id_file_slow = runner(mutate(SEED_ID))
test_element_soup, test_element_soup_slow = runner(soup())


def test_the_seed_document_is_valid() -> None:
    document = document_from_workbook(flatten(SEED, LIMITS))
    assert not map_document(document).issues
