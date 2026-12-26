# Demo ledger and oracle formats / Formatos del libro y del oráculo de la demo

All data described here is **invented** (see `README.md`). These files are the contract between
the demo generator (`demo/generate.py`) and the phase 1 tests (SPEC §13, phase 1, criterion 4).
They are written under the generator's `--out` directory and are never versioned.

Common rules:

- JSON, UTF-8, `indent=2`, keys sorted, trailing newline; byte-identical for the same seed.
- Every decimal is a **string** with a fixed scale (SPEC 4.1): money 4, units 8, price 8,
  rate 10, pct 4. Rates of return (TWR, XIRR) are strings with 10 decimals,
  `ROUND_HALF_EVEN`. `null` = not applicable / not computable.
- Dates are ISO `YYYY-MM-DD`. Ids are positive integers assigned by the generator, stable for a
  given seed.

## `ledger/demo-ledger.json` (canonical model)

```json
{
  "schema": 1,
  "description": "Invented demo ledger (not real data)",
  "seed": 42,
  "base_currency": "EUR",
  "period": {"start": "2021-01-01", "end": "2025-12-31"},
  "institutions": [{"id": 1, "name": "Banco Ficticio", "country": null}],
  "holders": [{"id": 1, "display_name": "Ana Ejemplo", "sensor_slug": "ana_ejemplo"}],
  "accounts": [{
    "id": 1, "institution_id": 1, "name": "Cuenta corriente conjunta", "type": "current",
    "currency": "EUR", "cash_tracking": true, "track_cashflow": true,
    "settlement_account_id": null, "counts_as_liquidity": true, "maturity_on": null,
    "holders": [{"holder_id": 1, "share_pct": "50.0000"}, {"holder_id": 2, "share_pct": "50.0000"}]
  }],
  "instruments": [{
    "id": 1, "isin": "QZ...", "ticker": null, "name": "Fondo Ficticio Global Indexado",
    "kind": "fund", "asset_class": "equity", "currency": "EUR"
  }],
  "movements": [{
    "id": 1, "account_id": 1, "instrument_id": null, "type": "adjustment",
    "trade_date": "2021-01-03", "seq": 0, "units": null, "price": null,
    "amount": "5000.0000", "currency": "EUR", "amount_base": null, "fee": null, "tax": null,
    "cost_override": null, "cash_account_id": null, "transfer_peer_id": null,
    "description": "Saldo inicial", "counterparty": null
  }],
  "prices": {"1": [["2021-01-01", "10.00000000"], ["2021-01-04", "10.01000000"]]},
  "fx_rates": {}
}
```

- `accounts[].type` is one of `current`, `savings`, `term_deposit`, `fund_account`, `brokerage`
  and `credit_card` (SPEC 4.2). `accounts[].track_cashflow` (SPEC 5.10) is `true` for `current`,
  `savings` and `credit_card` and `false` otherwise; it selects the household income and expense
  scope. `credit_card` accounts hold a balance that is zero or negative.
- `movements[].counterparty` is the counterparty of the cash statement (`null` when there is none,
  and in the ledger-only scenario). It is the text the categorization rules match, next to
  `description`. The ledger holds no categories: they come from `rules.yaml` (below).
- `instruments[].kind` is one of `fund`, `etf`, `etc`, `stock`, `bond`, `pension_plan`, `other`
  (the kinds of SPEC 4.2). `instruments[].ticker` is `null` for the bank-file instruments; the
  listed instruments of the ledger-only scenario carry a `QZ` ticker matching
  `^[A-Z0-9.^=-]{1,20}$`. Such an instrument is identified by its ISIN, its ticker, or both.
- `movements` follow SPEC 4.2/4.3 exactly (types, signs, `amount` includes fee and tax, `fee`
  and `tax` are non-negative breakdowns). Paired transfers carry `transfer_peer_id` on both
  sides. Opening balances are `adjustment` movements dated the day before the account's first
  movement, description `Saldo inicial`.
- `movements` are listed in generation order; consumers sort them with the SPEC 4.3 order.
- Splits (phase 3, SPEC 4.3 and 5.4): a movement may carry `split_from` and `split_to`
  (JSON integers 1..1000000, different). They are required on `type: "split"` and `null` (or
  absent) on every other type. A split row has an `instrument_id`, `units: null`,
  `price: null`, `amount: "0.0000"`, `amount_base: null`, `fee`, `tax`, `cost_override`,
  `cash_account_id` and `transfer_peer_id` all `null`. `split_from` old units become `split_to`
  new units: a 1:10 split is `{"split_from": 1, "split_to": 10}` and a 10:1 reverse split is
  `{"split_from": 10, "split_to": 1}`. The account must hold units of the instrument that day.
  `prices` stay as quoted on each date (unadjusted): before the split date in old units, from
  the split date on in new units. Consumers that do not know these keys read them with
  `.get()`; the oracle (`demo/reference.py`) supports them.
- `prices`: instrument id (string key) → list of `[date, price]`, ascending, weekdays only.
- `fx_rates`: currency → list of `[date, per_eur]`, weekdays, ascending, `per_eur` = units of
  the currency per 1 EUR, 10 decimals. The base currency needs no entry (its rate is 1). The demo
  has one foreign currency, `USD`, used only by the ledger-only scenario below.
- `movements[].currency` is the currency of `amount` (the cash box is in the account's
  currency). `amount_base` is `null` in the demo: consumers compute it as
  `ROUND_HALF_EVEN(amount / per_eur(currency), 4)` at `trade_date`, with the last rate on or
  before that date.

## `expected/oracle.json` (independent reference results)

Computed by the generator's **own reference implementation** (`demo/reference.py`), which never
imports anything from `app/`.

```json
{
  "schema": 1, "seed": 42, "as_of": "2025-12-31", "base_currency": "EUR",
  "holdings": [{"account_id": 4, "instrument_id": 1, "units": "...", "cost": "...",
                "price": "...", "value": "..."}],
  "cash": [{"account_id": 1, "currency": "EUR", "balance": "...", "value": "..."}],
  "account_values": [{"account_id": 1, "value": "..."}],
  "performance": [{
    "scope": {"kind": "household", "ref": null},
    "period": "2021",
    "start": "2021-01-01", "end": "2021-12-31",
    "value_start": "...", "value_end": "...", "net_flows": "...", "gain": "...",
    "twr": "0.0123456789", "twr_annualized": null, "xirr": "0.0123456789",
    "income_gross": "...", "taxes": "...", "fees": "...", "income_net": "...",
    "trading_costs": "...", "realized": "..."
  }]
}
```

- `holdings` and `cash`: state at the close of `as_of`; holdings with zero units are omitted.
  `holdings.price` is in the instrument's currency; `cost` and `value` are in base currency.
  `cash.balance` is in the account's currency; `cash.value` is in base currency. Accounts with
  `cash_tracking: false` have no `cash` row.
- `performance`: one entry per scope × period. Scopes: `household`, every `account` (ref =
  account id) and every `instrument` (ref = instrument id). Periods: each calendar year
  (`"2021"` … `"2025"`) and `"full"` (`period.start` … `period.end`).
- `value_start` is V_{s−1} (close of the day before `start`). Definitions of flows, TWR, XIRR,
  gain and income are those of SPEC 5.2–5.6 and 5.4 bis. `xirr` is `null` when there is no
  solution (`XirrNoSolution`). `twr_annualized` is `null` when the period is shorter than 365
  days.

Agreement required by the tests: units exact; money ±0.01; TWR and XIRR ±0.0001.

## `ledger/demo-ledger-trimmed.json` (phase 4, initial load)

The bank part of the canonical ledger, without its movements before the cutoff `2022-12-30`
(SPEC 6.3). Same format as `demo-ledger.json`, with these differences:

- Accounts 1 to 5 and instruments 1 to 8 only; institutions and holders that they reference.
  The ledger-only scenario (accounts 6 to 10, instruments 9 to 14, USD) is not in it.
- `period.start` is `2023-01-01`; `fx_rates` is `{}`; `prices` keeps the full series of instruments 1 to 8.
- Movements keep their ids, `seq` and fields. A movement is kept when its `trade_date` is on or after
  `2023-01-01`, except for account 2 (AH01), which also keeps its movements from `2022-12-01` (its
  December 2022 interest and withholding). No opening balance row is kept (they are dated in 2021).
  Every kept transfer keeps its peer.

Resumen en español: libro bancario sin los movimientos anteriores al corte de carga inicial
(2022-12-30); conserva los ids y las cotizaciones completas de las cuentas 1 a 5. La cuenta 2 (AH01)
conserva su mes de diciembre de 2022, así que no es elegible para la posición de apertura.

## `expected/opening_trimmed.json` (phase 4, initial load oracle)

Resumen en español: qué ajustes de apertura crea la carga inicial en cada cuenta elegible (caja y, por
posición, unidades, precio, valor declarado y coste) en las dos variantes, con y sin coste, y el valor y
el coste FIFO finales al cierre.

Computed by `demo/reference.py` (and `demo/opening.py`, which only reads JSON). It describes what
`Usar como posición de apertura` (SPEC 6.3) must create and the state that results. Keys:

```json
{
  "schema": 1, "seed": 42, "ledger": "ledger/demo-ledger-trimmed.json",
  "cutoff": "2022-12-30", "as_of": "2025-12-31", "base_currency": "EUR",
  "rule": "opening lines only for accounts with no movement on or before the cutoff",
  "accounts": [{"account_id": 1, "code": "CC01", "sheet": "Cuenta corriente conjunta",
                "movements_on_or_before_cutoff": 0, "eligible": true}],
  "variants": {
    "con_coste": {
      "file": "posiciones_2022-12-30_coste.xlsx", "profile": "posiciones_coste_xlsx.yaml",
      "cost_source": "file", "warning": null,
      "opening": [{"account_id": 4, "kind": "position", "instrument_id": 1, "isin": "QZ...",
                   "units": "...", "price": "...", "value": "...", "cost": "...", "amount": null}],
      "final": {"accounts": [{"account_id": 1, "cash": "...", "value": "..."}],
                "holdings": [{"account_id": 4, "instrument_id": 1, "isin": "QZ...",
                              "units": "...", "cost": "...", "value": "..."}]}
    },
    "sin_coste": {"file": "posiciones_2022-12-30.xlsx", "profile": "posiciones_xlsx.yaml",
                  "cost_source": "declared_value", "warning": "W_OPENING_COST_ESTIMATED",
                  "opening": ["..."], "final": {"accounts": ["..."], "holdings": ["..."]}}
  }
}
```

- `accounts[].movements_on_or_before_cutoff` counts the trimmed movements with `trade_date <=
  cutoff`; `eligible` is true when that count is 0. In the demo only AH01 (`account_id` 2) has
  movements on or before the cutoff (two, its December 2022 interest and withholding).
- `variants.*.opening`: one line per opening adjustment, only for eligible accounts. A `kind: cash`
  line has `amount` (the cash balance at the cutoff, zero lines omitted). A `kind: position` line
  has `instrument_id`, `isin`, `units` (8 decimals), `price` (8 decimals), `value` (the declared
  market value at the cutoff, cents, which the file's `Valor de mercado` shows) and `cost` (the cost
  the application must use: the FIFO cost at the cutoff with `con_coste`, the declared value with
  `sin_coste`). Lines are sorted by account, kind and instrument.
- `variants.*.final`: the value and the live FIFO cost at `as_of`, after the opening lines plus the
  trimmed movements. `accounts[].value` is the account value in the base currency (cash plus
  holdings); `holdings[].cost` is the FIFO cost of the lots left. For eligible accounts, `units`,
  `cash` and `value` equal those of `expected/oracle.json` at `as_of`; only the cost differs (one
  opening lot). The non-eligible account has only its trimmed movements in `final`.
- Both variants describe the same snapshot (the positions at the cutoff). Import one of their files
  into a given database, not both: the second one is a duplicate of the first.

Amounts are fixed-scale text (money 4 decimals, units and prices 8), as everywhere in this format.

## Statements and positions expectations (phase 4)

Resumen en español: los extractos de caja con saldo (`last_balance`) y las posiciones con su conciliación
(`reconciliation`, tolerancias de SPEC 5.7) añaden claves a las de la fase 3.

`expected/imports/<fichero>.json` keeps the keys of phase 3, with these additions:

- Cash statements (`kind: cash`, all of them) with `last_balance`: `{"account_id", "currency", "date", "amount"}`,
  the balance after the last row of the file. It equals the cash of the account at the end date
  (`expected/oracle.json`). The rows of `fondos_gestora_efectivo.csv`, `extracto_deposito_efectivo.csv`
  and `operaciones_broker_efectivo.xlsx` that are not cash movements of the statement (purchases,
  sales, dividends, transfers) are counted as `ignored` and move the balance only: `rows.ok` counts
  the cash movements (fees, contributions, interest), `totals` are per type and `balance_check.rows`
  counts every row. These three files have no `opening_balance`.
- Positions (`kind: positions`) with `as_of` and `reconciliation`: `{"tolerance": {"units": "0.001",
  "cash": "0.01"}, "accounts": [{"account_id", "sheet", "cash": {"declared", "calculated", "delta",
  "ok"}, "units": [{"isin", "declared", "calculated", "delta", "ok"}]}]}`. `declared` is the value in
  the file, `calculated` the reference oracle's value at `as_of`; `ok` tells whether |delta| is within
  the tolerance (SPEC 5.7). `positions` and `cash` list one sheet per account; the files at
  2022-12-30 and 2024-12-31 have the same five sheets as the 2025-12-31 file. The cost file adds a
  `cost` to each `positions` entry.

## Ledger-only scenario / Escenario solo de libro

Five accounts (`id` 7 to 11), six instruments (`id` 9 to 14: four in EUR and two in USD), three
institutions (`id` 4 to 6), the USD series and two splits are added to the canonical ledger only.
They are never written to the bank, broker or positions files. The scenario's splits do not change
any bank file: the bank instruments are `id` 1 to 8.

Their dates, amounts and counts depend on the seed (`random.Random(f"{seed}:scenario")`). They
cover the cases of SPEC 4.3 and 5.2-5.4 bis that the bank files do not reach:

| Account | Case |
| --- | --- |
| 8 `fund_account`, `cash_tracking: false` | EXTERIOR pocket: buys are external inflows, custody fees charged outside go through R_a (flow EXTERIOR → R_a), a fee in units (`fee`, units < 0, amount 0, market `price`). |
| 9 `brokerage`, `cash_tracking: false`, `settlement_account_id: 7` | Buys, sales and dividends settle in the cash of account 7. A transfer_in without pair (`transfer_peer_id: null`) with `cost_override`, and a negative unit adjustment (`adjustment`, units < 0, amount 0). |
| 7 → 11 `current` → `savings` | Paired cash transfers, in transit for 1 to 5 calendar days. |
| 8 (G6 → G7) | Paired fund switch, in transit for 1 to 5 days (weekdays on both ends). |
| 10 `brokerage`, `currency: USD` | USD cash box and USD instrument `G9` (ETF, ticker `QZTECH`); valuation converts with `fx_rates.USD`. |
| 9 `brokerage` (settles in 7) | ETC `G10` (kind `etc`, asset class `commodity`, EUR, ticker `QZGLD`): buys in 2021 and later, one partial sale. |
| 10 `brokerage`, `currency: USD` | Stock `G11` (kind `stock`, asset class `equity`, USD, ticker `QZACME`): buys, the first one in 2021. |

Ledger-only instruments: `G6` fund (EUR), `G7` fund (EUR), `G8` ETF (EUR), `G9` ETF (USD, ticker
`QZTECH`), `G10` ETC (EUR, ticker `QZGLD`) and `G11` stock (USD, ticker `QZACME`), all with `QZ`
ISINs. The ETC and the stock have a deterministic weekday price series like the others, and their
first movement is at least one year before `period.end`. Institutions: `Banco Inventado Extra`, `Gestora Sin Caja`, `Corredor Demo Extra`.

Splits (phase 3, SPEC 4.3 and 5.4): `G6` (fund, account 8) has a 1:10 split on 2023-04-03 and
`G8` (ETF, account 9) a 10:1 reverse split on 2024-06-03. On each split day the quotes of the
instrument change scale (before: old units; from the split day: new units), and the holding of the
account is multiplied by `split_to / split_from`. The account holds units on that day (a purchase
in 2021 guarantees it); the split is the first movement of its day.

In transit (SPEC 5.2 and 5.3): from the exit day up to the day before arrival, the value of a
paired transfer belongs to the destination. Its leg is attributed on the exit day. Arrival adds the
units or cash, and the transit ends.

`realized` in the oracle (SPEC 5.4 bis) is the sum of the realized results of sells and of fees in
units. The result of a fee in units is its market value minus the consumed cost (SPEC 5.4).

---

## Escenario solo de libro (resumen)

El libro canónico incluye, además de los ficheros de banco, cinco cuentas (ids 7 a 11), seis
instrumentos (ids 9 a 14, cuatro en EUR y dos en USD), tres entidades (ids 4 a 6) y la serie de USD.
Solo existen en el libro y en el oráculo; no aparecen en los ficheros de banco, de broker ni de
posiciones. Sus fechas, importes y número de operaciones dependen de la semilla.

Dos desdoblamientos (fase 3): `G6` 1:10 el 2023-04-03 y `G8` 10:1 el 2024-06-03; las cotizaciones
cambian de escala ese día y las participaciones se multiplican por `split_to / split_from`.

En la cuenta corriente `CC01` (fase 3) hay movimientos con concepto propio para las reglas de
categorización (SPEC 5.10): nómina, recibo de alquiler, compras con una devolución, traspasos a
fondos y a broker, intereses trimestrales, comisión, un cargo sin traspaso para comprar un fondo y un
concepto sin regla. La contraparte está en `movements[].counterparty` y en el extracto bancario
(`banco_cuenta_corriente.csv`).

**Tarjeta de crédito (fase 4b, decisión 28).** La cuenta `TC01` (id 6, tipo `credit_card`,
`track_cashflow: true`) tiene compras (`withdrawal`), una devolución (`contribution`, positiva) y una
liquidación mensual desde `CC01`: un `transfer_out` en `CC01` y un `transfer_in` en `TC01`, emparejados
por la misma cantidad y el mismo día (`transfer_peer_id` en ambas patas). Su saldo es negativo mientras
la tarjeta debe. Extracto: `tarjeta_credito_extracto.csv`.

## `expected/cashflow_monthly.json` and `rules.yaml` (phase 4b, SPEC 5.10)

`rules.yaml` (`schema: 1`, `rules`) lists the example categorization rules: `priority` (1–100 000),
`field` (`description` or `counterparty`), `op` (`equals`, `starts_with`, `contains`; literal),
`value`, `sign` (`any`, `positive`, `negative`), `account` (`CC01`, `AH01`, `TC01` or `null`) and
`category` (a SPEC 4.2 code). The lowest priority wins; ties go to the earlier rule. The oracle is
computed by `demo/cashflow.py` (an independent implementation) from the ledger and these rules.

`expected/cashflow_monthly.json`: `schema`, `description`, `seed`, `base_currency` (`EUR`), `scope`
(`household`), `accounts` (ids with `track_cashflow`), `rules` (count), `uncategorized_key`
(`uncategorized`), `months` (60 entries, `2021-01` to `2025-12`: `month`, `income`, `expense`,
`savings` as 2-decimal text; `savings_rate`, a 10-decimal fraction, and `savings_rate_pct`, 2 decimals,
both `null` when income is not positive; `income_by_category` and `expense_by_category`, by code, plus
`uncategorized`) and `assignments` (movement id as text → category code or `null`, for every
categorizable movement of the household).

Cubren los casos de SPEC 4.3 y 5.2-5.4 bis que los ficheros no ejercitan: cuenta sin caja
(bolsa EXTERIOR, comisiones cobradas fuera por R_a), liquidación en la cuenta corriente 7,
traspasos y transferencias en tránsito de 1 a 5 días, comisión y ajuste en participaciones,
entrada sin pareja con `cost_override` y un instrumento en dólares con su serie `fx_rates`.
Los instrumentos cotizados nuevos son un ETC en euros (`G10`, ticker `QZGLD`, con una venta parcial)
y una acción en dólares (`G11`, ticker `QZACME`); el ETF en dólares `G9` tiene el ticker `QZTECH`.
Su primer movimiento es anterior en al menos un año a la fecha final.

