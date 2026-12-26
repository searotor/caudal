"""The six example profiles of IMPORT_PROFILES section 21 (invented formats)."""

from __future__ import annotations

EXAMPLES: dict[str, str] = {
    "21.1": """\
schema: 1
name: Example Fund Manager - operations
kind: transactions
match:
  headers: ["Trade date", "ISIN", "Units", "Net amount"]
file:
  type: csv
  encoding: utf-8
  delimiter: ";"
table:
  header: {row: 1}
  order: ascending
columns:
  date: "Trade date"
  value_date: "Settlement date"
  external_id: "Reference"
  type: "Operation"
  isin: "ISIN"
  name: "Fund"
  units: "Units"
  price: "NAV"
  amount: "Net amount"
  currency: "Currency"
formats:
  date: ["%d/%m/%Y"]
  decimal: ","
  thousands: "."
amount: {mode: by_type}
units: {mode: by_type}
types:
  rules:
    - {equals: "SUBSCRIPTION", type: buy}
    - {equals: "REDEMPTION", type: sell}
    - {equals: "SWITCH IN", type: transfer_in}
    - {equals: "SWITCH OUT", type: transfer_out}
    - {starts_with: "CUSTODY FEE", type: fee}
ignore_rows:
  - {field: type, equals: "OPENING BALANCE"}
transfers:
  pair_by: amount
  max_days: 5
""",
    "21.2": """\
schema: 1
name: Example Bank - current account statement
kind: cash
file:
  type: xlsx
  sheets: {index: 1}
metadata:
  account_ref: {label: {equals: "Account"}, take: right}
  currency: {const: "EUR"}
table:
  header:
    find: {contains_all: ["Movement"], within_rows: 30}
    rows: 2
  end: {before: {column: 1, starts_with: "Total"}}
  order: descending
columns:
  date: "date"
  value_date: "value date"
  description: {join: ["concept", "detail"], separator: " - "}
  counterparty: "payee"
  debit: "movement / charge"
  credit: "movement / payment"
  balance: "balance"
amount: {mode: debit_credit}
types:
  source: description
  rules:
    - {starts_with: "interest", type: interest}
    - {contains: "maintenance fee", type: fee}
    - {starts_with: "withholding", type: tax}
  otherwise: by_sign
cash:
  balance_check: true
""",
    "21.3": """\
schema: 1
name: Example Robo Advisor - positions
kind: positions
file:
  type: xlsx
  sheets: {all: true}
metadata:
  account_ref: {sheet_name: true}
  as_of: {label: {starts_with: "Valuation as of"}, take: same}
table:
  header: {find: {contains_all: ["Product", "Units"]}}
  end: {at: first_empty_row}
columns:
  name: "Product"
  isin: {header: "Product", extract: isin}
  units: "Units"
  price: "Price"
  price_date: "Price date"
  value: {header_starts_with: "Value"}
  currency: "Ccy"
formats:
  date: ["%d %b %Y", "%d/%m/%Y"]
  month_names: en
positions:
  complete: true
  cash_rows: {field: name, starts_with: "Cash"}
""",
    "21.4": """\
schema: 1
name: Example Broker - holdings report
kind: positions
file:
  type: html_table
  encoding: cp1252
  sheets: {index: 2}
metadata:
  as_of: {cell: {row: 2, column: 2}}
table:
  blocks:
    start: {column: 1, starts_with: "Contract:"}
    header_offset: 1
    capture:
      account_ref: {column: 1, strip_prefix: "Contract:"}
  header: {rows: 1}
  end: {before: {column: any, equals: "Grand total"}}
columns:
  ticker: "Symbol"
  name: "Description"
  units: "Quantity"
  price: "Last price"
  value: "Market value"
  currency: "Currency"
formats:
  date: ["%Y-%m-%d"]
  thousands: ","
  negative: [leading_minus, parentheses]
skip_if_empty: [units]
""",
    "21.5": """\
schema: 1
name: Example Savings Bank - fixed layout export
kind: transactions
file:
  type: csv
  encoding: iso-8859-15
  delimiter: "|"
  quote: none
table:
  header: none
  end: {skip_footer_rows: 1}
columns:
  date: {index: 1}
  type: {index: 2}
  isin: {index: 3}
  units: {index: 4}
  amount: {index: 6}
  currency: {const: "EUR"}
  description: {index: 7}
formats:
  date: ["%Y%m%d"]
  decimal: "."
amount:
  mode: indicator
  indicator: {column: {index: 5}, positive: ["C"], negative: ["D"]}
units: {mode: by_type}
types:
  rules:
    - {equals: "BUY", type: buy}
    - {equals: "SEL", type: sell}
    - {equals: "DIV", type: dividend}
    - {equals: "COM", type: fee}
""",
    "21.6": """\
schema: 1
name: Example Fund Manager - NAV history
kind: prices
match:
  cells:
    - {row: 1, column: 1, equals: "NAV history"}
file:
  type: xlsx
  sheets: {all: true}
metadata:
  isin: {label: {starts_with: "ISIN:"}, take: same}
  currency: {label: {equals: "Currency"}, take: right}
table:
  header: {find: {contains_all: ["Date", "NAV"]}}
  end: {at: first_empty_row}
  order: descending
columns:
  date: "Date"
  price: "NAV"
formats:
  date: ["%d/%m/%Y"]
  decimal: ","
  empty_values: ["-", "n/a"]
skip_if_empty: [price]
prices:
  on_conflict: replace
""",
}
