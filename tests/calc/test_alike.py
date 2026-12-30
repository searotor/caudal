"""The same bill with a text that changes (SPEC 16.3.15), by hand: the question, what stops it
and what follows from the answer. Every company, code and amount is invented."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
from typing import Any

import pytest

from app.cashflow.keys import naming_words, text_key
from app.core.calc.alike import MonthlyGuess, alike, follow_groups, monthly_guesses
from app.core.calc.budget import Estimate, EstimateInput, estimate, recurring_series
from app.core.calc.model import CountedRow
from tests.calc.test_budget import INSURANCE, SALARY, book, row

SECRET = b"s" * 32
JUNE = "2025-06-10"
MONTHS = ("2025-01", "2025-02", "2025-03", "2025-04", "2025-05")
CODES = ("ABKQ", "TRMN", "PLOW", "XEDA", "GUVI")


def charges(
    *found: tuple[str, str, str], category: int = INSURANCE, sign: str = "-"
) -> list[CountedRow]:
    """(date, amount, description) with the key that the application gives to each text."""
    return [
        replace(row(on, sign + amount, category), text_key=text_key(SECRET, None, text),
                cp_key=None, desc_key=text)
        for on, amount, text in found
    ]  # fmt: skip


def data(rows: Sequence[CountedRow], today: str = JUNE, **kw: Any) -> EstimateInput:
    words = {r.text_key or "": naming_words(None, r.desc_key) for r in rows}
    # two months before the first charge, so that there is history
    return book(today, [row("2024-06-03", "-1", 4, "x"), *rows], words=words, **kw)


def ask(rows: Sequence[CountedRow], today: str = JUNE, **kw: Any) -> Estimate:
    return estimate(data(rows, today, **kw))


def bill(amount: str = "61.20", codes: Sequence[str] = CODES) -> list[CountedRow]:
    """Each month with other letters where nothing says that they are a number."""
    return charges(
        *((f"{m}-05", amount, f"Recibo Seguros Quimera {c}") for m, c in zip(MONTHS, codes,
          strict=False))
    )  # fmt: skip


def joined(rows: Sequence[CountedRow]) -> dict[str, str]:
    return {r.text_key or "": "group" for r in rows}


def test_the_number_of_the_receipt_is_no_part_of_the_text() -> None:
    """«Nº Recibo», digits, letters and a mandate that does not change: one text, by itself."""
    rows = charges(
        *((f"{m}-05", "61.20", f"Recibo Aguas Inventadas Nº Recibo 0012 {c} Ref. Mandato ZX000999")
          for m, c in zip(MONTHS, CODES, strict=True))
    )  # fmt: skip
    assert len({r.text_key for r in rows}) == 1
    [found] = recurring_series(data(rows))
    assert (found.periodicity, found.possible) == ("monthly", False)
    # the first two of a new bill: it came again this month, so it is not asked if it is yearly
    may, june = rows[4], replace(rows[3], on=date(2025, 6, 5))
    assert recurring_series(data([may, june])) == ()
    assert [s.possible for s in recurring_series(data([may]))] == [True]


def test_the_same_amount_with_other_letters_is_asked() -> None:
    rows = bill()
    assert len({r.text_key for r in rows}) == 5
    found = ask(rows)
    [guess] = found.monthly_guesses
    assert guess == MonthlyGuess(
        "expense", "EUR", D("61.20"), tuple(sorted(joined(rows))),
        tuple(r.movement_id for r in rows),
    )  # fmt: skip
    # it is a question: nothing is a bill yet, and none of them is asked as a yearly one
    assert found.possible == ()
    assert recurring_series(data(rows)) == ()


@pytest.mark.parametrize(
    "rows",
    [
        # a cent more in one of the last three
        [*bill()[:3], *charges(("2025-04-05", "61.21", "Recibo Seguros Quimera XEDA")),
         *bill()[4:]],
        bill()[-2:],  # only two months
        [*bill()[:2], *bill()[3:]],  # one is missing among the last three
        bill()[:3],  # over: nothing since March
        # another company each time, though the bank writes the same around it
        charges(*((f"{m}-05", "61.20", f"Recibo {c} Nº Recibo 12 Ref. Mandato 1234")
                  for m, c in zip(MONTHS, CODES, strict=True))),
        # purchases: another day each month
        charges(*((f"{m}-{d}", "61.20", f"Compra Tienda Quimera {c}")
                  for m, d, c in zip(MONTHS, ("02", "15", "27", "09", "20"), CODES, strict=True))),
        # or three times a month
        charges(*((f"{m}-0{d}", "9.90", f"Compra Tienda Quimera {c}{d}")
                  for m, c in zip(MONTHS, CODES, strict=True) for d in (4, 5, 6))),
    ],
)  # fmt: skip
def test_what_is_not_asked(rows: list[CountedRow]) -> None:
    assert ask(rows).monthly_guesses == ()


def test_month_names_and_a_name_cut_short() -> None:
    names = ("enero", "febrero", "marzo", "abril", "mayo")
    rows = charges(*((f"{m}-05", "30", f"Cuota Gimnasio Quimera {n}")
                     for m, n in zip(MONTHS, names, strict=True)))  # fmt: skip
    assert len(ask(rows).monthly_guesses) == 1
    assert alike(("compania", "electrica", "norte"), ("compania", "electrica", "nor"))
    assert alike(("quimera", "norte"), ("quim", "sur")) is True
    assert not alike(("quimera", "norte", "hogar"), ("fantasia", "norte", "coche"))
    assert not alike((), ("quimera",))


def test_two_contracts_of_the_same_company() -> None:
    """Of different amounts they are two questions; each of its own answer."""
    rows = [*bill(), *bill("18", CODES[::-1])]
    guesses = ask(rows).monthly_guesses
    assert [(g.amount, len(g.movements)) for g in guesses] == [(D("61.20"), 5), (D(18), 5)]


def test_yes_makes_it_monthly_and_the_next_one_follows() -> None:
    rows = bill()
    groups = joined(rows)
    june, july = charges(
        ("2025-06-06", "61.20", "Recibo Seguros Quimera WOZU"),
        ("2025-07-04", "64", "Recibo Seguros Quimera HIJE"),  # it goes up less than a tenth
    )
    found = data([*rows, june, july], "2025-08-10", groups=groups)
    [series] = recurring_series(found)
    assert (series.key, series.periodicity, len(series.charges)) == (("group", "group"),
                                                                     "monthly", 7)  # fmt: skip
    assert series.last_amount == 64
    assert estimate(found).monthly_guesses == ()


@pytest.mark.parametrize(
    "other",
    [
        ("2025-06-06", "80", "Recibo Seguros Quimera WOZU"),  # another amount
        ("2025-06-25", "61.20", "Recibo Seguros Quimera WOZU"),  # another day
        ("2025-06-06", "61.20", "Recibo Seguros Fantasia Norte"),  # another company
        ("2025-05-06", "61.20", "Recibo Seguros Quimera WOZU"),  # May was already charged
        ("2025-10-06", "61.20", "Recibo Seguros Quimera WOZU"),  # it had ended
    ],
)
def test_what_does_not_follow(other: tuple[str, str, str]) -> None:
    rows = bill()
    found = recurring_series(data([*rows, *charges(other)], "2025-10-10", groups=joined(rows)))
    assert all(len(s.charges) == 5 for s in found if s.key[0] == "group")


def test_two_alike_in_the_same_month_are_two_bills() -> None:
    """The same company and amount twice a month: two questions, and with a yes to each of them,
    two bills that go on apart."""
    first, second = bill(), bill(codes=("QATO", "RIBU", "SECU", "TODI", "VUFA"))
    second = [replace(r, on=r.on.replace(day=7)) for r in second]
    guesses = ask([*first, *second]).monthly_guesses
    assert {g.movements for g in guesses} == {
        tuple(r.movement_id for r in first), tuple(r.movement_id for r in second),
    }  # fmt: skip
    groups = joined(first) | {r.text_key or "": "other" for r in second}
    new = charges(
        ("2025-06-05", "61.20", "Recibo Seguros Quimera WOZU"),
        ("2025-06-07", "61.20", "Recibo Seguros Quimera HIJE"),
    )
    found = recurring_series(data([*first, *second, *new], "2025-07-10", groups=groups))
    assert {s.key[1]: s.charges[-1].on.day for s in found} == {"group": 5, "other": 7}
    assert [len(s.charges) for s in found] == [6, 6]


def test_no_is_remembered_for_the_next_months() -> None:
    rows = bill()
    keys = sorted(joined(rows))
    apart = frozenset((a, b) for a in keys for b in keys if a < b)
    [new] = charges(("2025-06-05", "61.20", "Recibo Seguros Quimera WOZU"))
    found = ask([*rows, new], "2025-07-10", told_apart=apart)
    assert found.monthly_guesses == ()
    assert found.possible == ()


def test_what_changed_its_text_goes_on_with_the_old_one() -> None:
    """Three months with one text and then another each month: asked, with the old one inside. A
    bill of the same amount that goes on at the same time is another one."""
    old = charges(*((f"{m}-05", "61.20", "Seguros Quimera") for m in MONTHS[:3]))
    new = bill()[3:]
    [guess] = ask([*old, *new]).monthly_guesses
    assert len(guess.movements) == 5
    more = charges(*((f"{m}-05", "61.20", "Seguros Quimera") for m in MONTHS[3:]))
    assert ask([*old, *new, *more]).monthly_guesses == ()


def test_income_too_and_the_order_does_not_matter() -> None:
    found = [(f"{m}-28", "900", f"Pension Quimera {c}") for m, c in zip(MONTHS, CODES, strict=True)]
    rows = charges(*found, category=SALARY, sign="")
    [guess] = ask(rows).monthly_guesses
    assert guess.direction == "income"
    assert ask(rows[::-1]).monthly_guesses == (guess,)


def test_paid_on_very_different_days_of_each_month() -> None:
    """On the 5th, the 28th, the 6th, the 27th and the 5th: once a month, although the 28th is
    nearer to the date of the next one."""
    days = ("05", "28", "06", "27", "05")
    dates = [f"{m}-{d}" for m, d in zip(MONTHS, days, strict=True)]
    rows = charges(*((on, "61.20", "Seguros Quimera") for on in dates))
    [found] = recurring_series(data(rows))
    assert (found.periodicity, found.per_period, len(found.charges)) == ("monthly", 1, 5)


# ---------------------------------------------------------------- what an answer must not do


def follow(rows: Sequence[CountedRow], old: Sequence[CountedRow], today: str = "2025-10-10",
           **kw: Any) -> list[date]:  # fmt: skip
    """The dates of the charges of the joined bill."""
    found = recurring_series(data(rows, today, groups=joined(old), **kw))
    [mine] = [s for s in found if s.key[0] == "group"]
    return [c.on for c in mine.charges][len(old) :]


def test_two_charges_of_one_month_are_never_joined() -> None:
    """Whatever the texts: with one of them again in July, in a month that has another one."""
    old = bill()
    wozu, hije, again = charges(
        ("2025-06-05", "61.20", "Recibo Seguros Quimera WOZU"),
        ("2025-07-05", "61.20", "Recibo Seguros Quimera HIJE"),
        ("2025-07-08", "61.20", "Recibo Seguros Quimera WOZU"),
    )
    got = follow([*old, wozu, hije, again], old, "2025-08-10")
    assert len({on.month for on in got}) == len(got)
    # or the same new text twice in June
    twice = charges(
        ("2025-06-04", "61.20", "Recibo Seguros Quimera WOZU"),
        ("2025-06-06", "61.20", "Recibo Seguros Quimera WOZU"),
    )
    assert follow([*old, *twice], old, "2025-06-15") == []


def test_another_company_is_never_joined_by_itself() -> None:
    """One word of two is enough to ask, and not to join."""
    old = charges(*((f"{m}-05", "30", f"Gimnasio Norte{' Socio' * (k % 2)}")
                    for k, m in enumerate(MONTHS)))  # fmt: skip
    for amount in ("30", "32.50"):
        [shop] = charges(("2025-06-03", amount, "Farmacia Norte"))
        assert follow([*old, shop], old, "2025-06-15") == []
    # with only one word in common, the next one has to be of the same amount
    old = charges(*((f"{m}-05", "30", f"Quimera {c}") for m, c in zip(MONTHS, CODES, strict=True)))
    [dearer] = charges(("2025-06-05", "31", "Quimera WOZU"))
    [same] = charges(("2025-06-05", "30", "Quimera WOZU"))
    assert follow([*old, dearer], old, "2025-06-15") == []
    assert follow([*old, same], old, "2025-06-15") == [date(2025, 6, 5)]


def test_the_nearest_day_goes_first() -> None:
    """The bill of the 8th is joined; that of the 3rd, still to be answered, is another one."""
    old = [replace(r, on=r.on.replace(day=8)) for r in bill()]
    third, eighth = charges(
        ("2025-06-03", "61.20", "Recibo Seguros Quimera WOZU"),
        ("2025-06-08", "61.20", "Recibo Seguros Quimera HIJE"),
    )
    assert follow([*old, third, eighth], old, "2025-07-10") == [eighth.on]


def test_texts_with_nothing_in_common_are_no_bill() -> None:
    names = ("Seguros Norte", "Norte Gas", "Gas Quimera", "Quimera Hogar", "Hogar Plus")
    rows = charges(*((f"{m}-05", "20", n) for m, n in zip(MONTHS, names, strict=True)))
    assert ask(rows).monthly_guesses == ()


def test_two_equal_bills_that_only_say_the_month() -> None:
    """Two children, 45 each, «enero», «febrero»...: one question, as the texts are the same, and
    then two charges a month, that go on."""
    names = ("enero", "febrero", "marzo", "abril", "mayo")
    said = [(m, n, d) for m, n in zip(MONTHS, names, strict=True) for d in ("05", "06")]
    rows = charges(*((f"{m}-{d}", "45", f"Colegio Quimera Norte {n}") for m, n, d in said))
    [guess] = ask(rows).monthly_guesses
    assert len(guess.movements) == 10
    june = charges(*((f"2025-06-{d}", "45", "Colegio Quimera Norte junio") for d in ("05", "06")))
    [found] = recurring_series(data([*rows, *june], "2025-07-10", groups=joined(rows)))
    assert (found.periodicity, found.per_period, len(found.charges)) == ("monthly", 2, 12)
    # one charge that came twice in one month does not silence the question
    rows = [*bill(), *bill()[2:3]]
    assert len(ask(rows).monthly_guesses) == 1


def test_a_small_rise_is_not_a_yearly_one_either() -> None:
    [dearer] = charges(("2025-05-05", "63", "Recibo Seguros Quimera GUVI"))
    found = ask([*bill()[1:4], dearer])
    assert len(found.monthly_guesses) == 1
    assert found.possible == ()


def test_a_small_rise_after_the_yes_with_one_word_in_common() -> None:
    old = charges(("2025-02-05", "61.20", "Quimera ABKQ"), ("2025-03-05", "61.20", "Quimera TRMN"),
                  ("2025-04-05", "61.20", "Quimera HOLP"))  # fmt: skip
    [dearer] = charges(("2025-05-05", "63", "Quimera WOZU"))
    found = ask([*old, dearer], "2025-05-10", groups=joined(old))
    assert found.possible == ()
    assert follow([*old, dearer], old, "2025-05-10") == []


def test_a_text_that_says_the_month_and_was_cheaper_a_year_ago() -> None:
    names = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
             "septiembre", "octubre", "noviembre", "diciembre")  # fmt: skip
    text = "Cuota Gimnasio Quimera {}"
    before = charges(*((f"2024-{n:02}-05", "28", text.format(names[n - 1])) for n in range(6, 13)))
    old = charges(*((f"2025-{n:02}-05", "30", text.format(names[n - 1])) for n in range(1, 6)))
    new = charges(*((f"2025-{n:02}-05", "30", text.format(names[n - 1])) for n in (6, 7)))
    rows = [*before, *old, *new]
    found = recurring_series(data(rows, "2025-07-10", groups=joined(old)))
    [mine] = found
    assert mine.periodicity == "monthly"
    assert [c.on for c in mine.charges][-7:] == [r.on for r in (*old, *new)]
    assert ask(rows, "2025-07-10", groups=joined(old)).monthly_guesses == ()


def test_with_too_many_texts_it_gives_up_in_time() -> None:
    """20,000 charges of 100 amounts, 200 texts of 24 words each: the pairs that are looked at
    have a limit, and what has fewer texts is still asked about."""
    letters = "abcdefghijklmnopqrstuvwxyz"
    start = date(2023, 6, 1)
    rows = []
    words = {}
    for k in range(20_000):
        text = f"{k:064x}"
        words[text] = tuple(
            f"{letters[(k * (n + 3)) % 26]}{letters[(k + n) % 26]}{letters[n]}{letters[k % 26]}x"
            for n in range(24)
        )
        on = date.fromordinal(start.toordinal() + (k * 7) % 700)
        rows.append(replace(row(on, f"-{k % 100 + 1}", INSURANCE), text_key=text))
    mine = bill()
    words |= {r.text_key or "": naming_words(None, r.desc_key) for r in mine}
    before = time.perf_counter()
    guesses, _ = monthly_guesses([*rows, *mine], date(2025, 6, 1), (), {}, words)
    assert time.perf_counter() - before < 10
    assert D("61.20") in {g.amount for g in guesses}


def test_many_joined_bills_and_many_texts_end_in_time() -> None:
    """40 joined bills of the same day and amount, and 6,000 texts that could go on with any."""
    names = [f"Quimera Seguros {chr(97 + n % 26) * 4}{chr(97 + n // 26)}" for n in range(40)]
    groups = {}
    rows = []
    for name in names:
        mine = charges(*((f"2025-{n:02}-05", "30", f"{name} {c}")
                         for n, c in ((1, "ABKQ"), (2, "TRMN"), (3, "HOLP"))))  # fmt: skip
        groups |= {r.text_key or "": name for r in mine}
        rows += mine
    words = {r.text_key or "": naming_words(None, r.desc_key) for r in rows}
    series = recurring_series(data(rows, "2025-04-02", groups=groups))
    assert len(series) == 40
    for k in range(6_000):
        text = f"{k:064x}"
        words[text] = ("quimera", "seguros", f"zz{chr(97 + k % 26)}{chr(97 + k // 26 % 26)}")
        rows.append(replace(row(date(2025, 4, 1 + k % 10), "-30", INSURANCE), text_key=text))
    before = time.perf_counter()
    follow_groups(rows, series, groups, words)
    assert time.perf_counter() - before < 20
