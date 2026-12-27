"""The drill-down links of the reports (SPEC 5.11): `/movements` with ids, dates, enumerations
and 64-hex keys only, never a name, a text or an amount (THREAT_MODEL WEB-I2)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlencode


@dataclass(frozen=True)
class Scope:
    """The account and holder filters of the report, repeated in every link."""

    accounts: tuple[int, ...] = ()
    holders: tuple[int, ...] = ()

    def href(
        self,
        start: date,
        end: date,
        *,
        categories: Iterable[int] = (),
        uncategorized: str | None = None,
        cp: str | None = None,
        cpt: str | None = None,
        cpg: str | None = None,
        side: str | None = None,
    ) -> str:
        pairs: list[tuple[str, str]] = [("from", start.isoformat()), ("to", end.isoformat())]
        pairs += [("account", str(i)) for i in self.accounts]
        pairs += [("holder", str(i)) for i in self.holders]
        pairs.append(("counted", "1"))
        ids = sorted(categories)
        pairs += [("category", str(i)) for i in ids]
        if ids:
            pairs.append(("children", "1"))
        if uncategorized is not None:
            pairs.append(("uncategorized", uncategorized))
        for name, value in (("cp", cp), ("cpt", cpt), ("cpg", cpg)):
            if value is not None:
                pairs.append((name, value))
        if side is not None:
            pairs.append(("side", side))
        return "/movements?" + urlencode(pairs)
