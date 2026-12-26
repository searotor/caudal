"""Coverage test of price providers for funds (SPEC 7.3) with the public sample of docs/providers.

Prints only aggregate percentages: resolved, with a price on one of the last two business days,
and with at least one year of history. Uses the application's own providers and
GuardedHttpClient (same allow list, limits and redaction). Nothing is written anywhere.

    CAUDAL_EODHD_KEY=... uv run python scripts/eval_fund_providers.py eodhd
    uv run python scripts/eval_fund_providers.py eodhd --sample my_isins.txt

`--sample` accepts the semicolon CSV of docs/providers or a plain list of ISINs (one per line),
so the maintainer can measure his own ISINs locally and report only the percentages.
Run it only against providers whose terms of use allow automated access (DECISIONS, phase 2).
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.prices.http import GuardedHttpClient
from app.prices.registry import PROVIDERS, allowed_hosts
from app.prices.service import minus_business_days
from app.prices.types import ApiKey, InstrumentRef, ProviderError
from app.prices.validate import isin_check_digit_ok

SAMPLE = Path(__file__).resolve().parents[1] / "docs" / "providers" / "funds_sample_60.csv"


def load(path: Path) -> list[tuple[str, str]]:
    text = path.read_text("utf-8")
    if text.startswith("isin;"):
        return [
            (r["isin"], r["currency"]) for r in csv.DictReader(text.splitlines(), delimiter=";")
        ]
    return [(line.strip(), "") for line in text.splitlines() if line.strip()]


async def evaluate(
    provider_id: str, sample: list[tuple[str, str]], *, direct: bool = False
) -> tuple[dict[str, int], dict[str, int]]:
    cls = next(p for p in PROVIDERS if p.id == provider_id)
    env = os.environ.get(f"CAUDAL_{provider_id.upper()}_KEY")
    key = ApiKey(env) if env else None
    today = datetime.now(UTC).date()
    recent = minus_business_days(today, 2)
    counts = {"total": 0, "resolved": 0, "recent": 0, "one_year": 0, "errors": 0}
    codes: dict[str, int] = {}
    # No retries: on a small free quota a retried 429 would spend calls for nothing.
    async with GuardedHttpClient(allowed_hosts(), pause=(1.0, 3.0), retries=0) as http:
        provider = cls(http)
        for isin, currency in sample:
            if not isin_check_digit_ok(isin):
                continue
            counts["total"] += 1
            ref = InstrumentRef(
                isin=isin, ticker=None, exchange_mic=None, currency=currency or "EUR", kind="fund"
            )
            try:
                if direct:  # one call per ISIN: the provider's own symbol for European funds
                    symbol, ccy = f"{isin}.EUFUND", currency or "EUR"
                else:
                    cands = await provider.resolve(ref, key)
                    match = next(
                        (c for c in cands if not currency or c.currency in (None, currency)), None
                    )
                    if match is None:
                        continue
                    symbol, ccy = match.provider_symbol, match.currency or currency or "EUR"
                quotes = await provider.fetch(symbol, ccy, today - timedelta(days=400), today, key)
            except ProviderError as exc:
                counts["errors"] += 1
                codes[exc.code] = codes.get(exc.code, 0) + 1
                if exc.code in ("E_PROVIDER_AUTH", "E_PROVIDER_QUOTA"):
                    break  # quota exhausted or key refused: stop spending calls
                continue
            if quotes or not direct:
                counts["resolved"] += 1
            days = [q.on for q in quotes]
            if days and max(days) >= recent:
                counts["recent"] += 1
            # free plans serve exactly one year: allow a week of slack before calling it short
            if days and min(days) <= today - timedelta(days=358):
                counts["one_year"] += 1
    return counts, codes


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=[p.id for p in PROVIDERS])
    parser.add_argument("--sample", type=Path, default=SAMPLE)
    parser.add_argument("--limit", type=int, default=None, help="only N ISINs, evenly spread")
    parser.add_argument(
        "--direct",
        action="store_true",
        help="eodhd only: skip the search and ask ISIN.EUFUND directly (1 call per ISIN)",
    )
    args = parser.parse_args()
    if args.direct and args.provider != "eodhd":
        parser.error("--direct only applies to eodhd")
    sample = load(args.sample)
    if args.limit:  # evenly spread over the sample, not only its first rows
        sample = sample[:: max(1, len(sample) // args.limit)][: args.limit]
    counts, codes = asyncio.run(evaluate(args.provider, sample, direct=args.direct))
    total = counts["total"] or 1
    for name in ("resolved", "recent", "one_year"):
        sys.stdout.write(f"{name}: {100 * counts[name] / total:.0f} %\n")
    sys.stdout.write(
        f"date: {datetime.now(UTC).date().isoformat()} tested: {counts['total']} "
        f"of {len(sample)} "
        f"errors: {counts['errors']} {sorted(codes.items())}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
