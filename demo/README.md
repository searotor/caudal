# Datos de demostración / Demo data

> **Aviso / Notice.** Todo lo que genera esta carpeta es **inventado**: titulares, entidades,
> cuentas, fondos, ETF, ETC, acciones, ISIN y tickers (prefijo `QZ`, código de país reservado y sin asignar, con dígito
> de control válido pero ficticio), precios, movimientos, contrapartes y formatos de fichero.
> No procede de ningún extracto ni de ninguna entidad real.
>
> Everything generated here is **invented**: holders, entities, accounts, funds, ETFs, ETCs, stocks, ISINs and tickers
> (`QZ` prefix, a reserved, unassigned country code, with a valid but fictitious check digit),
> prices, movements, counterparties and file layouts. Nothing comes from a real statement or real institution.

## Qué genera / What it generates

Dos titulares (Ana Ejemplo, Luis Muestra), tres entidades ficticias (Banco Ficticio, Gestora
Inventada, Broker Demo), cinco cuentas (conjuntas 50/50 y privativas: `current`, `savings`,
`term_deposit`, `fund_account`, `brokerage`), ocho instrumentos (cinco fondos y tres ETF),
precios diarios de 2021-01-01 a 2025-12-31 y los movimientos asociados: nómina, alquiler, compras
con una devolución, aportaciones y traspasos a fondos y a broker, compras, reembolsos parciales,
un traspaso entre fondos, dividendos con retención, comisiones con su devolución, intereses de una
cuenta corriente y de una cuenta de ahorro, y un depósito a plazo. El libro incluye además un
desdoblamiento 1:10 y un contrasplit 10:1 (escenario solo de libro).

Two holders (Ana Ejemplo, Luis Muestra), three fictitious entities (Banco Ficticio, Gestora
Inventada, Broker Demo), five accounts, eight instruments, daily prices from 2021-01-01 to
2025-12-31 and the movements of all of them: salary, rent, purchases with a refund, transfers to
funds and to the broker, purchases, partial redemptions, a fund switch, dividends with withholding,
fees with their refund, interest on a current and on a savings account, and a term deposit. The
book also has a 1:10 split and a 10:1 reverse split (ledger-only scenario). Phase 4b adds a credit card
account (purchases, a refund and a monthly settlement paired with the current account) and a charge in
the current account that buys a fund without a transfer.

Fase 4b: una cuenta de tarjeta de crédito (`Tarjeta de crédito`, Banco Ficticio, `credit_card`,
50/50) con compras, una devolución y una liquidación mensual desde la cuenta corriente; un cargo sin
traspaso en la cuenta corriente para comprar un fondo; y el oráculo de ingresos y gastos por mes
(`expected/cashflow_monthly.json`) con las reglas de ejemplo de `rules.yaml`, sección «Ingresos,
gastos y ahorro».

Phase 4b: a credit card account (`Tarjeta de crédito`, Banco Ficticio, `credit_card`, 50/50) with
purchases, a refund and a monthly settlement from the current account; a charge with no transfer in the
current account to buy a fund; and the monthly income and expense oracle (`expected/cashflow_monthly.json`)
with the example rules of `rules.yaml`, section «Ingresos, gastos y ahorro».

La fase 4 añade un extracto de caja con saldo para cada una de las cinco cuentas, posiciones en tres
fechas (2022-12-30, 2024-12-31 y 2025-12-31) con una línea de efectivo por cuenta, y una carga inicial: el
libro recortado a la fecha de corte 2022-12-30 y su oráculo.

Phase 4 adds a cash statement with a balance for each of the five accounts, positions at three dates
(2022-12-30, 2024-12-31 and 2025-12-31) with a cash line per account, and an initial-load fixture: the
trimmed book at the cutoff 2022-12-30 and its oracle.

## Ficheros y perfiles / Files and profiles

Todos se escriben en `--out` (por defecto `demo/output/`, sin versionar). Cada fichero importable
tiene su resultado esperado en `expected/imports/<fichero>.json`.

Everything is written to `--out` (default `demo/output/`, not versioned). Each importable file has
its expected import result in `expected/imports/<file>.json`.

| Fichero / File | Formato / Format | Perfil / Profile (`demo/profiles/`) | `kind` |
| --- | --- | --- | --- |
| `fondos_gestora_operaciones.csv` | CSV `;`, coma decimal y punto de miles, dd/mm/aaaa, importes sin signo (el signo viene del tipo), pie de total / CSV `;`, comma decimal, dots as thousands, unsigned amounts | `fondos_gestora_csv.yaml` | transactions |
| `banco_cuenta_corriente.csv` | CSV ISO-8859-1 con metadatos «etiqueta;valor», cabecera localizada por su texto, contraparte, debe y haber, saldo, fecha valor solo si cambia / ISO-8859-1 CSV with `label;value` metadata, header found by its text, counterparty, debit and credit, balance, value date only when it changes | `cuenta_bancaria_csv.yaml` | cash |
| `tarjeta_credito_extracto.csv` | CSV UTF-8 con coma, fechas dd/mm/aaaa, importes con signo y saldo que es negativo mientras la tarjeta debe; liquidaciones como filas `LIQUIDACION` / UTF-8 CSV with comma, dd/mm/yyyy dates, signed amounts and a balance that is negative while the card owes; settlements as `LIQUIDACION` rows | `tarjeta_credito_csv.yaml` | cash |
| `banco_cuenta_ahorro.csv` | Sin cabecera, separado por `\|`, indicador C/D, saldo, orden descendente y pie / No header, `\|` separated, C/D indicator, balance, newest first, footer | `cuenta_ahorro_csv.yaml` | cash |
| `operaciones_broker.xls` | Tabla HTML guardada como `.xls`, un bloque por año abierto por «Contrato:», importes con `€` y negativos entre paréntesis, subtotales y una nota / HTML table saved as `.xls`, one block per year opened by «Contrato:», `€` amounts, negatives in parentheses, subtotals and a note | `operaciones_broker_html.yaml` | transactions |
| `extracto_deposito.xlsx` | XLSX escrito a mano, bloque de título, cabecera de dos filas fusionadas, importes con el signo del banco / Hand-written XLSX, title block, two merged header rows, amounts with the bank's sign | `extracto_deposito_xlsx.yaml` | transactions |
| `posiciones_2025-12-31.xlsx` | XLSX con una hoja por cuenta (fondos y valores), fecha en una etiqueta con mes en español, ISIN dentro de una columna, línea de efectivo y total / XLSX with one sheet per account, Spanish month label, ISIN inside a text column, cash line and total | `posiciones_xlsx.yaml` | positions |
| `precios_historicos.xls` | Binario BIFF8 en contenedor OLE2 escrito a mano, un bloque por ISIN, cotizaciones «-» y «Anulada» / Binary BIFF8 in OLE2, one block per ISIN, `-` quotes and `Anulada` rows | `precios_gestora_xls.yaml` | prices |
| `precios_diarios.csv` | Formato fijo de precios de SPEC 7 (`instrument;date;price;currency`) / SPEC 7 fixed-format price CSV | — (sin perfil / no profile) | — |
| `fondos_gestora_operaciones_grande.csv` | Solo con `--large`: 10 000 filas del mismo formato que el fondo / only with `--large`: 10 000 rows in the fund format | `fondos_gestora_csv.yaml` | transactions |
| `fondos_gestora_efectivo.csv` | Extracto de caja de la cuenta de fondos: CSV `;`, fechas ISO, saldo tras cada efecto; todas las filas son `ignore` (solo guarda el saldo) / Cash statement of the fund account: CSV `;`, ISO dates, balance after each effect; every row is `ignore` (only the balance is stored) | `fondos_gestora_efectivo_csv.yaml` | cash |
| `extracto_deposito_efectivo.csv` | Extracto de caja del depósito: CSV con coma, fechas dd-mm-aaaa, saldo; todas las filas son `ignore` / Cash statement of the deposit: CSV with comma, dd-mm-yyyy dates, balance; every row is `ignore` | `extracto_deposito_efectivo_csv.yaml` | cash |
| `operaciones_broker_efectivo.xlsx` | Extracto de caja del bróker: XLSX con bloque de título, fila «Cuenta», cabecera por texto y saldo; todas las filas (comisiones, compras, ventas, dividendos y traspasos) son `ignore` / Broker cash statement: XLSX with title block, «Cuenta» row, header by text and balance; every row is `ignore` | `operaciones_broker_efectivo_xlsx.yaml` | cash |
| `posiciones_2024-12-31.xlsx` | Posiciones a 31/12/2024, una hoja por cuenta y línea «EFECTIVO» / Positions at 2024-12-31, one sheet per account and an «EFECTIVO» line | `posiciones_xlsx.yaml` | positions |
| `posiciones_2022-12-30.xlsx` | Posiciones en la fecha de corte de la carga inicial (f0), sin coste / Positions at the initial-load cutoff (f0), without cost | `posiciones_xlsx.yaml` | positions |
| `posiciones_2022-12-30_coste.xlsx` | La misma fotografía de f0 con la columna «Coste (EUR)» / The same f0 snapshot with the «Coste (EUR)» column | `posiciones_coste_xlsx.yaml` | positions |

| `pp/demo-portfolio.xml` | XML de Portfolio Performance 0.91.0 (formato 70) con referencias relativas de XStream, del mismo libro (ver «Portfolio Performance») / Portfolio Performance 0.91.0 XML (format 70) with XStream relative references, from the same book (see "Portfolio Performance") | — (importador propio, SPEC 6.1 / own importer) | — |

Oráculos y libro (no se importan) / Oracles and ledger (not imported): `ledger/demo-ledger.json`,
`expected/posiciones_finales.json`, `expected/oracle.json`, `pp/demo-ledger-pp.json` y
`expected/pp_oracle.json` (libro y oráculo de lo que expresa el XML de Portfolio Performance / ledger
and oracle of what the Portfolio Performance XML expresses), `ledger/demo-ledger-trimmed.json` y
`expected/opening_trimmed.json` (carga inicial, ver «Carga inicial y conciliación» / initial load, see
«Carga inicial y conciliación»).

## Cobertura de capacidades / Capability coverage

Cada capacidad de la lista de la fase 3 (SPEC §13, criterio 1) la ejercita al menos un perfil.
`tests/demo/test_profiles.py` comprueba esta tabla contra las claves del YAML.

Each capability of the phase 3 list (SPEC §13, criterion 1) is exercised by at least one profile.
`tests/demo/test_profiles.py` checks this table against the keys of the YAML.

| Capacidad / Capability | Descripción / Description | Perfil / Profile | Fichero / File |
| --- | --- | --- | --- |
| `kind:transactions` | Movimientos / movements | `fondos_gestora_csv.yaml` | `fondos_gestora_operaciones.csv` |
| `kind:positions` | Posiciones a fecha / positions at a date | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `kind:cash` | Extracto de caja / cash statement | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `kind:prices` | Precios / prices | `precios_gestora_xls.yaml` | `precios_historicos.xls` |
| `counterparty` | Contraparte mapeada / mapped counterparty | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `file:csv` | CSV | `fondos_gestora_csv.yaml` | `fondos_gestora_operaciones.csv` |
| `file:xls` | XLS binario BIFF8 / binary BIFF8 | `precios_gestora_xls.yaml` | `precios_historicos.xls` |
| `file:xlsx` | XLSX | `extracto_deposito_xlsx.yaml` | `extracto_deposito.xlsx` |
| `file:html_table` | Tabla HTML / HTML table | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `header:two_rows_merged` | Cabecera de 2 filas con fusión / two-row header with merges | `extracto_deposito_xlsx.yaml` | `extracto_deposito.xlsx` |
| `header:find` | `header.find` (cabecera por texto) / header found by text | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `header:none_index` | `header: none` con columnas por `index` / no header, columns by index | `cuenta_ahorro_csv.yaml` | `banco_cuenta_ahorro.csv` |
| `column:occurrence` | `occurrence` | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `column:header_starts_with` | `header_starts_with` | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `column:const` | `const` (divisa fija) / fixed currency | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `column:join` | `join` (nombre compuesto) / composed name | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `column:extract_isin` | `extract: isin` | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `metadata:cell` | Metadato por celda / metadata by cell | `precios_gestora_xls.yaml` | `precios_historicos.xls` |
| `metadata:label_right` | `label` con `take: right` / label, value to the right | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `metadata:label_same` | `label` con `take: same` / label, same cell | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `metadata:sheet_name` | Nombre de la hoja / sheet name | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `sheets:all` | Todas las hojas / all sheets | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `blocks:capture` | Bloques con `capture` / blocks with `capture` | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `sections` | Filas de sección / section rows | `precios_gestora_xls.yaml` | `precios_historicos.xls` |
| `fill_down` | Relleno hacia abajo / fill down | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `end:before` | Final de tabla por condición / table end by condition | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `end:skip_footer_rows` | Pie descartado / footer skipped | `cuenta_ahorro_csv.yaml` | `banco_cuenta_ahorro.csv` |
| `ignore_rows` | Filas ignoradas / ignored rows | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `skip_if_empty` | Filas saltadas / skipped rows | `precios_gestora_xls.yaml` | `precios_historicos.xls` |
| `amount:signed` | Importe con signo / signed amount | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `amount:signed_invert` | Signo invertido / inverted sign | `extracto_deposito_xlsx.yaml` | `extracto_deposito.xlsx` |
| `amount:debit_credit` | Debe y haber / debit and credit | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `amount:indicator` | Indicador C/D / C/D indicator | `cuenta_ahorro_csv.yaml` | `banco_cuenta_ahorro.csv` |
| `amount:by_type` | Signo por tipo / sign by type | `fondos_gestora_csv.yaml` | `fondos_gestora_operaciones.csv` |
| `types:equals` | `types` por igualdad / equality | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `types:starts_with` | `types` por prefijo / prefix | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `types:contains` | `types` por contención / contains | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `types:otherwise_by_sign` | `otherwise: by_sign` | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `types:fee_refund` | Devolución de comisión / fee refund | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `format:decimal_comma_thousands_dot` | Decimal `,` y miles `.` / decimal `,` and thousands `.` | `fondos_gestora_csv.yaml` | `fondos_gestora_operaciones.csv` |
| `format:negative_parentheses` | Negativos entre paréntesis / negatives in parentheses | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `format:strip` | `strip` de símbolos (`€`) / strip symbols | `operaciones_broker_html.yaml` | `operaciones_broker.xls` |
| `format:month_names_es` | Fechas con `%b` en español / `%b` dates in Spanish | `posiciones_xlsx.yaml` | `posiciones_2025-12-31.xlsx` |
| `table:order_descending_balance_check` | Orden descendente con comprobación de saldos / descending order with balance check | `cuenta_ahorro_csv.yaml` | `banco_cuenta_ahorro.csv` |
| `cash:opening_balance` | Saldo inicial desde la primera fila / opening balance from the first row | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `transfers:pair_by_amount` | Traspasos emparejados por importe / transfers paired by amount | `fondos_gestora_csv.yaml` | `fondos_gestora_operaciones.csv` |
| `cash:transfer_in` | Liquidación de tarjeta: entrada de traspaso en un extracto de caja (fase 4b) / card settlement: transfer-in row in a cash statement (phase 4b) | `tarjeta_credito_csv.yaml` | `tarjeta_credito_extracto.csv` |
| `transfers:cash_paired` | Transferencia de efectivo emparejada (ver `expected/imports`) / cash transfer paired across files | `cuenta_bancaria_csv.yaml` | `banco_cuenta_corriente.csv` |
| `cash:balance_check` | Extracto con columna de saldo y comprobación de coherencia (fase 4) / statement with a balance column and coherence check (phase 4) | `fondos_gestora_efectivo_csv.yaml` | `fondos_gestora_efectivo.csv` |
| `cash:ignored_rows` | Filas de un extracto que solo mueven el saldo (`ignore`) (fase 4) / statement rows that only move the balance (`ignore`) (phase 4) | `operaciones_broker_efectivo_xlsx.yaml` | `operaciones_broker_efectivo.xlsx` |
| `file:csv_comma` | CSV con separador coma (fase 4) / CSV with comma delimiter (phase 4) | `extracto_deposito_efectivo_csv.yaml` | `extracto_deposito_efectivo.csv` |
| `positions:cost_column` | Posiciones con coste declarado (fase 4) / positions with declared cost (phase 4) | `posiciones_coste_xlsx.yaml` | `posiciones_2022-12-30_coste.xlsx` |

## Valores esperados / Expected import results

`expected/imports/<fichero>.json`, uno por fichero importable, con las mismas claves:

- `rows`: recuentos por estado (`ok`, `duplicate`, `ignored`, `skipped`, `error`). Son los de una
  primera importación en una base vacía; reimportar convierte los `ok` en `duplicate`.
- `totals`: por (divisa, tipo de movimiento), número y suma de importes con signo.
- `units`: participaciones por ISIN (signo del libro: venta y traspaso saliente, negativos).
- `transfers`: patas de traspaso con la otra pata en el mismo fichero (`paired_in_file`) o en otro
  (`paired_with_other_files`).
- `opening_balance` y `balance_check`: en extractos de caja.
- `prices`: número de precios y desglose por ISIN (en `kind: prices`).
- `positions` y `cash`: por hoja, en `kind: positions`.
- `reconciliation` y `as_of`: en `kind: positions` (fase 4): por cuenta, saldo y participaciones
  declarados frente a los calculados por `demo/reference.py` en esa fecha, con las tolerancias de
  SPEC 5.7 (0,001 participaciones, 0,01 caja) y el indicador `ok`.
- `last_balance`: en todos los extractos de caja (desde la fase 4): fecha y saldo de la última fila
  del fichero, que debe coincidir con la caja calculada al cierre. En los extractos nuevos las filas `ignore` cuentan
  en `balance_check` pero no en `ok`.

Cuando un fichero tiene varias hojas, las cifras de `positions` y `cash` se dan por hoja. `error` es
siempre 0: los ficheros de la demo son válidos.

Each file's expected result has the same keys. `rows` are the counts of a first import into an empty
database (a reimport turns `ok` into `duplicate`). `totals` are per (currency, movement type) with
signed amounts. `units` are per ISIN with the ledger sign. `transfers` count legs paired inside the
file or with another file. `error` is always 0: the demo files are valid.

## Libro y oráculo / Ledger and oracle

- `ledger/demo-ledger.json`: libro inventado en el modelo canónico de Caudal, descrito en
  `demo/LEDGER_FORMAT.md`: entidades, titulares, cuentas con sus titulares y porcentajes,
  instrumentos con clase de activo, movimientos con los signos de SPEC 4.3 (los traspasos entre
  cuentas propias van emparejados por ambas patas; los desdoblamientos llevan `split_from` y
  `split_to`) y precios de cada día laborable, sin ajustar. Es la entrada de las pruebas de las
  fases 1 a 3, sin importadores. / Invented ledger in Caudal's canonical model (`LEDGER_FORMAT.md`):
  institutions, holders, accounts with shares, instruments, movements with the SPEC 4.3 signs
  (own-account transfers paired on both legs; splits carry `split_from`/`split_to`) and unadjusted
  daily prices. Input of the tests of phases 1 to 3, without importers.
- `expected/oracle.json`: resultados calculados por `demo/reference.py`, una implementación de
  referencia escrita aparte, que no importa nada de `app/`. Incluye participaciones, coste FIFO y
  valor al cierre; saldos y valores por cuenta; y, para el hogar, cada cuenta y cada instrumento,
  el valor inicial y final, los flujos netos, la ganancia, el TWR, el XIRR, los ingresos, las
  retenciones, las comisiones y el resultado realizado, por año natural y en el periodo completo.
  / Results of `demo/reference.py`, a separate reference implementation that imports nothing from
  `app/`: units, FIFO cost, values, balances, and for the household and each account and instrument
  the start and end values, flows, gain, TWR, XIRR, income, taxes, fees and realized result.
- `expected/posiciones_finales.json`: participaciones, coste FIFO, saldos y valores finales de las
  cuentas de banco, fondos y valores. / Final units, FIFO cost, balances and values of the bank,
  fund and brokerage accounts.
- Los importes del libro van como texto con escala fija (4 decimales; participaciones y precios,
  8), nunca como coma flotante. / Ledger amounts are fixed-scale text (4 decimals; units and
  prices, 8), never floating point.
- Escenario solo de libro: cinco cuentas, seis instrumentos (dos en dólares, con su serie
  `fx_rates`; un ETC y una acción con ticker `QZ`, para los proveedores de precios), tres entidades
  y dos desdoblamientos: un 1:10 de `G6` el 2023-04-03 y un contrasplit 10:1 de `G8` el
  2024-06-03, con las cotizaciones en la escala de cada tramo. Solo existen en el libro y en el
  oráculo, nunca en los ficheros. Sus fechas, importes y número de operaciones dependen de la
  semilla. / Ledger-only scenario: five accounts, six instruments (two in USD, with `fx_rates`; an
  ETC and a stock with `QZ` tickers), three entities and two splits (a 1:10 split of `G6` on
  2023-04-03, a 10:1 reverse split of `G8` on 2024-06-03, quotes in the scale of each period). Only
  in the ledger and the oracle, never in a file. Dates, amounts and counts depend on the seed.

## Ingresos, gastos y ahorro / Income, expenses and savings (fase 4b, SPEC 5.10)

**Libro.** Cada movimiento de `ledger/demo-ledger.json` lleva `counterparty` (la contraparte del
extracto, o `null`), y cada cuenta, `track_cashflow` (1 para `current`, `savings` y `credit_card`, el
ámbito del hogar de 5.10). El libro no lleva categorías: estas se asignan con las reglas. / **Ledger.**
Every movement of `ledger/demo-ledger.json` carries `counterparty` (the statement's counterparty, or
`null`), and every account carries `track_cashflow` (1 for `current`, `savings` and `credit_card`, the
household scope of 5.10). The ledger has no categories: they come from the rules.

**Tarjeta de crédito (decisión 28).** La cuenta `TC01` («Tarjeta de crédito», Banco Ficticio, tipo
`credit_card`, 50/50, `track_cashflow` 1) recibe compras (`withdrawal`, con comercio), una devolución
(`contribution`, positiva) y una liquidación mensual el día 25 (pasado a día hábil): un `transfer_out` de `CC01` y un
`transfer_in` de `TC01` con la misma cantidad y el mismo día, emparejados. El saldo se calcula igual
que en cualquier cuenta y es negativo mientras la tarjeta debe (el 76 % de los días del calendario). Arranca con −240,00 de saldo inicial. La última
liquidación es la de noviembre de 2025: diciembre queda pendiente y el extracto termina con saldo
negativo. Las compras no son transferencias: cuentan como gasto por categoría. / **Credit card.**
Account `TC01` («Tarjeta de crédito», Banco Ficticio, type `credit_card`, 50/50, `track_cashflow` 1)
gets purchases (`withdrawal`, with a merchant), one refund (`contribution`, positive) and a monthly
settlement on the 25th (moved to a business day): a `transfer_out` from `CC01` and a `transfer_in` into `TC01` for
the same amount on the same day, paired. It starts owing 240.00 (opening balance). Its balance is negative while the card owes (76 % of the
calendar days). The last settlement is November 2025, so December stays owed and the statement ends negative.
Purchases are not transfers: they count as spending by category.

**Cargo para comprar un fondo.** `CC01` tiene un `withdrawal` de −400,00 el 14/03/2024, concepto
«Cargo suscripcion fondo (compra sin traspaso)», sin pareja ni instrumento: es el caso `internal` de
5.10 (no es ingreso ni gasto). El fondo de la operación no está en el libro de la demo: el cargo queda
como movimiento sin pareja de la cuenta corriente. / **Fund charge.** `CC01` has a `withdrawal` of −400.00 on
2024-03-14, «Cargo suscripcion fondo (compra sin traspaso)», with no pair and no instrument: the
`internal` case of 5.10 (neither income nor expense). The fund side is not in the demo book, so the
charge stays as an unpaired movement of the current account.

**Reglas de ejemplo (`demo/rules.yaml`).** Un objeto con `schema: 1` y `rules`, una lista de como
mucho 500 reglas con las claves `priority` (1–100 000), `field` (`description` o `counterparty`),
`op` (`equals`, `starts_with` o `contains`, literales), `value` (1–100 caracteres, normalizado como
IMPORT_PROFILES § 2), `sign` (`any`, `positive`, `negative`), `account` (`CC01`, `AH01`, `TC01` o
`null` = todas las del hogar) y `category` (código de SPEC 4.2). Gana la de menor `priority` y, a
igualdad, la primera del fichero. Las reglas no se generan a partir del libro: son datos de ejemplo.
/ Example rules: an object with `schema: 1` and `rules`, at most 500, with the keys above. Lowest
priority wins; ties go to the earlier rule. They are example data, not derived from the book.

| Prioridad | Campo / op / valor | Signo | Cuenta | Categoría |
| --- | --- | --- | --- | --- |
| 10 | descripción, empieza por «Nomina mensual» | + | CC01 | `income.salary` |
| 20 | descripción, empieza por «Recibo alquiler» | − | CC01 | `expense.housing.rent_mortgage` |
| 30 | contraparte = «QZ Market Demo» (compra y devolución) | cualquiera | CC01 | `expense.food.groceries` |
| 40 | descripción, empieza por «Cargo suscripcion fondo» | − | CC01 | `internal.own_assets` |
| 50 | descripción, empieza por «Comision» | − | todas | `expense.bank_fees` |
| 60 | descripción, empieza por «Intereses» | + | todas | `income.interest` |
| 70 | descripción, empieza por «Retencion sobre intereses» | − | AH01 | `income.interest` (reduce el ingreso) |
| 100 | contraparte = «Streaming Ficticio SL» | − | TC01 | `expense.leisure.subscriptions` |
| 110 | descripción, empieza por «Restaurante» | − | TC01 | `expense.food.restaurants` |
| 120 | contraparte contiene «Gasolinera» | − | TC01 | `expense.transport.fuel` |
| 130 | descripción contiene «tienda de moda» (compra y devolución) | cualquiera | TC01 | `expense.shopping` |
| 140 | contraparte = «Farmacia Demo» | − | TC01 | `expense.health` |

Sin regla (sin categoría, «uncategorized»): «Movimiento sin clasificar ficticio» (CC01) y «Compra
varios ficticia» (TC01, comercio «Comercio Muestra»). Ambos cuentan como gasto por su signo.

**Códigos de categoría usados (SPEC 4.2, conjunto inicial).** Ingresos: `income.salary`,
`income.interest`. Gastos: `expense.housing.rent_mortgage` (`expense.housing` es su primer nivel),
`expense.food.groceries`, `expense.food.restaurants`, `expense.transport.fuel`, `expense.health`,
`expense.shopping`, `expense.bank_fees`, `expense.leisure.subscriptions`. Internos:
`internal.own_assets`. Para alinear el conjunto inicial de la aplicación, el oráculo usa además todos
los demás códigos de SPEC 4.2 (`expense.*` y `income.*`) como claves (ver abajo). / Category codes
used are the SPEC 4.2 set; the oracle lists every expense and income code of that set. The
application's seeded set should be aligned with these names.

**Oráculo `expected/cashflow_monthly.json`.** Lo calcula `demo/cashflow.py`, una implementación
independiente que no importa `app/`. Claves:

- `schema`, `description`, `seed`, `base_currency` (`EUR`), `scope` (`household`), `accounts` (ids de
  las cuentas con `track_cashflow`), `rules` (número de reglas), `uncategorized_key` (`uncategorized`).
- `months`: una entrada por mes natural de 2021-01 a 2025-12 (60), en orden, con: `month` (`AAAA-MM`);
  `income`, `expense`, `savings` (importes con 2 decimales, texto); `savings_rate` (fracción con 10
  decimales, o `null` si el ingreso no es positivo: «no calculable») y `savings_rate_pct` (2 decimales,
  o `null`); `income_by_category` y `expense_by_category`: por código (hoja y primer nivel, por
  ejemplo `expense.food` y `expense.food.groceries`) más `uncategorized`, con `0.00` si no hay nada.
- `assignments`: por id de movimiento (texto) de cada movimiento categorizable del hogar, su código
  de categoría o `null` (sin regla). Permite comprobar la asignación de cada movimiento.

Reglas de cálculo: solo movimientos sin instrumento de tipo `contribution`, `withdrawal`, `interest`,
`fee` o `tax` en cuentas del hogar; `internal` no cuenta; una devolución dentro de un gasto lo reduce;
un cargo dentro de un ingreso lo reduce; sin categoría, positivo = ingreso y negativo = gasto. Todos los
importes son exactos al céntimo (el oráculo lo comprueba). / **Oracle.** Computed by `demo/cashflow.py`,
an independent implementation that does not import `app/`. Keys: `schema`, `description`, `seed`,
`base_currency`, `scope`, `accounts` (ids with `track_cashflow`), `rules`, `uncategorized_key`, `months`
(one per month from 2021-01 to 2025-12: `month`, `income`, `expense`, `savings` as 2-decimal text,
`savings_rate` as a 10-decimal fraction or `null`, `savings_rate_pct`, `income_by_category` and
`expense_by_category` by code plus `uncategorized`) and `assignments` (movement id → category or `null`).
Income is positive categorized plus uncategorized positive amounts; expense is the negated expense
categories plus uncategorized negative amounts; `internal` counts neither.

## Carga inicial y conciliación / Initial load and reconciliation

**Extractos de caja (fase 4, SPEC 5.7).** Cada cuenta con caja tiene su extracto con columna de
saldo: `banco_cuenta_corriente.csv` (CC01), `banco_cuenta_ahorro.csv` (AH01),
`extracto_deposito_efectivo.csv` (DP01), `fondos_gestora_efectivo.csv` (FD01) y
`operaciones_broker_efectivo.xlsx` (BR01). En los tres nuevos, **todas** las filas (también las
comisiones y, en el depósito, la constitución y los intereses) llegan ya por el fichero de
operaciones de esa cuenta, con la misma referencia, y van como `ignore`: mueven el saldo que se
comprueba y no crean movimientos. La clave de deduplicación incluye el tipo de lote, así que un
lote `cash` no reconoce como duplicados los movimientos de un lote `transactions`; si el extracto
los creara también, importar los dos ficheros los contaría dos veces. Importar uno de estos tres
extractos confirma un lote sin movimientos (`ImportResult.movements == 0`) que solo guarda la
instantánea del último saldo; los tests importan la demo como lo haría una persona (operaciones,
extractos y posiciones) y ya no borran nada después. / All the rows of the three new statements are
`ignore`d (the operations files create the movements; the duplicate key includes the batch kind), so
importing a statement commits a batch with no movements that only stores its last balance as a snapshot.

**Posiciones (fase 4).** `posiciones_2025-12-31.xlsx` y `posiciones_2024-12-31.xlsx` tienen una hoja
por cuenta (el nombre de la hoja es el de la cuenta) y una línea «EFECTIVO» en las cinco. Los valores
los calcula `demo/reference.py` en cada fecha, no el generador. `posiciones_2022-12-30.xlsx` y
`posiciones_2022-12-30_coste.xlsx` son la misma fotografía de la fecha de corte, una sin coste y otra
con «Coste (EUR)»: no se importan a la vez en la misma base (la segunda sería duplicado).

**Carga inicial (SPEC 6.3, fase 4).** La fecha de corte f0 es **2022-12-30**, el último día hábil del
año 2. `ledger/demo-ledger-trimmed.json` es el libro bancario (cuentas 1 a 5, instrumentos 1 a 8) sin
sus movimientos de los dos primeros años, con las cotizaciones completas y los ids originales. Excepción
deliberada: **AH01** (cuenta de ahorro) conserva su mes de diciembre de 2022 (intereses y retención del
28/12/2022), porque su histórico se importó parcialmente. Por eso tiene movimientos en o antes de f0 y
**no** recibe posición de apertura; las demás cuentas (CC01, DP01, FD01 y BR01) no tienen ninguno.
El escenario solo de libro (cuentas 6 a 10) no está en el libro recortado: sus posiciones no aparecen en
ningún fichero. FD01 tiene caja negativa en f0 (−20,00 €, por las comisiones trimestrales); la apertura
la recoge con su signo.

`expected/opening_trimmed.json` fija, por cuenta, si tiene movimientos en o antes de f0 y si es elegible;
las líneas de apertura de cada variante (caja, y por posición ISIN, unidades, precio, valor declarado y
coste que debe usar la aplicación: el del fichero en `con_coste`, o el valor declarado en `sin_coste`, con
el aviso `W_OPENING_COST_ESTIMATED`); y el valor final y el coste FIFO vivo al cierre por cuenta y
posición, tras aplicar la apertura y los movimientos recortados. Las cuentas elegibles coinciden en
unidades, caja y valor con el libro completo al cierre; solo cambia el coste, porque la apertura es un
único lote con el coste declarado. La cuenta no elegible (AH01) tiene solo sus movimientos recortados.

**Initial load (SPEC 6.3, phase 4).** The cutoff f0 is **2022-12-30**, the last business day of year 2.
`ledger/demo-ledger-trimmed.json` is the bank book (accounts 1 to 5, instruments 1 to 8) without its
movements of the first two years, with full quotes and the original ids. Deliberate exception: **AH01**
(savings account) keeps its December 2022 month (interest and withholding of 2022-12-28), because its
history was imported only in part. So it has movements on or before f0 and gets **no** opening position;
the other accounts (CC01, DP01, FD01 and BR01) have none. The ledger-only scenario (accounts 6 to 10) is not
in the trimmed book: its positions are in no file. FD01 has a negative cash balance at f0 (−20.00 €, from
the quarterly fees); the opening keeps its sign.

`expected/opening_trimmed.json` gives, per account, whether it has movements on or before f0 and whether it
is eligible; the opening lines of each variant (cash, and per ISIN the units, price, declared value and the
cost the application must use: the file's cost in `con_coste`, or the declared value in `sin_coste`, with
the warning `W_OPENING_COST_ESTIMATED`); and the final value and live FIFO cost per account and position at
the end date, after the opening and the trimmed movements. For eligible accounts, units, cash and values
match the full book at the end date; only the cost differs, because the opening is one lot with the declared
cost. The non-eligible account (AH01) has only its trimmed movements.

## Portfolio Performance

`pp/demo-portfolio.xml` es el libro de la demo escrito como lo hace Portfolio Performance **0.91.0**
(versión de formato 70; el importador acepta de la 56 a la 70). `demo/ppxml.py` (solo biblioteca
estándar) lo genera sin ninguna entrada externa: sigue el orden de campos de XStream, escribe cada
objeto en su primera aparición y las demás veces como `reference="../.."` (o con `id` si se pide
`mode="id"`).

Portfolio Performance no puede expresar todo el libro, así que el generador lo **proyecta**
(`project_ledger`) y esa proyección es lo que va al XML y al oráculo `expected/pp_oracle.json`
(calculado por `demo/reference.py`, que no importa nada de `app/`):

| Libro | En Portfolio Performance |
| --- | --- |
| Cuentas con caja y valores (`fund_account`, `brokerage` con caja) | Una cuenta de efectivo y una cartera «… (cartera)» cuya cuenta de referencia es esa cuenta |
| Cartera sin caja que liquida en otra cuenta | Cartera con esa cuenta de referencia |
| Compras y ventas | Entrada cruzada `buysell` (un movimiento en Caudal) |
| Aportaciones, retiradas, saldos iniciales | `DEPOSIT` / `REMOVAL` (el saldo inicial pasa a aportación) |
| Intereses, dividendos con retención, comisiones y devolución | `INTEREST`, `DIVIDENDS` con unidad `TAX`, `FEES`, `FEES_REFUND`, `TAXES`, `TAX_REFUND` |
| Transferencias de efectivo (en tránsito de 1 a 5 días) | `account-transfer`, con la fecha propia de cada pata |
| Traspaso entre carteras | `portfolio-transfer` (solo en la proyección: se añade el de todo el último valor comprado a «Cartera secundaria demo», 2 días en tránsito) |
| **Desdoblamiento y contrasplit** | No existen: Portfolio Performance reescribe el histórico. La proyección aplica la proporción a las unidades de las operaciones y a las cotizaciones **anteriores** a la fecha (unidades × `split_to`/`split_from`, cotizaciones × `split_from`/`split_to`) y quita el `split`. Participaciones, coste y valor de cada día son los del oráculo, así que la comparación sigue siendo válida |
| Cuenta sin caja (bolsa EXTERIOR), comisión en participaciones, traspaso entre fondos distintos, entrada sin pareja con coste propio, ajuste de participaciones | Se **excluyen** (con las cuentas y valores que solo existen por ellos): Portfolio Performance no tiene equivalente. Se prueban con los tests del libro, no con el XML |

Portfolio Performance guarda los importes en céntimos: la proyección falla si un importe del libro
no es un número exacto de céntimos.

Portfolio Performance keeps no pocket without cash, fees paid in units, fund switches that keep cost,
unpaired inbound transfers with their own cost or splits (it rewrites history). The generator
projects the book to what it can express: it excludes those movements (and the accounts and
instruments that exist only because of them), applies each split to the earlier units and quotes
(units × `split_to`/`split_from`, quotes × `split_from`/`split_to`), turns opening balances into
deposits and adds one portfolio transfer. `expected/pp_oracle.json` is the output of the independent
`demo/reference.py` on that projected book (`pp/demo-ledger-pp.json`); the cash balances also equal
those of `expected/oracle.json`.

**Importar y comparar (obligatorio, sin Portfolio Performance) / import and compare (required, no
Portfolio Performance needed).** `uv run pytest tests/imports/test_pp_oracle.py` genera la demo en un
directorio temporal, importa el XML con `PortfolioPerformanceImporter` y comprueba movimientos,
participaciones, coste FIFO, saldos, valores y TWR/XIRR (hogar, valores y cuentas) contra el oráculo:
participaciones exactas, importes ±0,01, TWR y XIRR ±0,0001. Con `-m slow` también las semillas 1 y 2.

**Verificación opcional con Portfolio Performance / optional check with Portfolio Performance.**

1. `python3 demo/generate.py --out demo/output --seed 42` y abre `demo/output/pp/demo-portfolio.xml`
   con Portfolio Performance 0.91.0 (Archivo → Abrir). Los precios están cargados en cada valor;
   no hace falta actualizarlos. En Preferencias → Cálculo elige el método de coste FIFO si vas a
   mirar el coste (esa cifra no se compara). / Open the file with Portfolio Performance 0.91.0;
   prices are already in each security; choose FIFO as cost method if you look at cost (not compared).
2. Anota en `demo/expected/pp_reference.json` (solo
   cifras de la demo inventada) las cifras que muestra, con importes en euros con punto decimal y
   las rentabilidades en porcentaje tal como las muestra / Write the figures in
   `demo/expected/pp_reference.json`, amounts in euros with a decimal point and returns in percent as
   shown:

```json
{
  "pp_version": "0.91.0",
  "xml_sha256": "<sha256 de pp/demo-portfolio.xml / of the file>",
  "periods": {
    "2021": {"value_end": "0.00", "ttwror": "0.00", "irr": "0.00"},
    "full": {"value_end": "0.00", "ttwror": "0.00", "irr": "0.00"}
  },
  "securities": {"QZFIC0000014": {"shares": "0", "market_value": "0.00"}},
  "accounts": {"Cuenta corriente conjunta": {"value": "0.00"}}
}
```

   `periods` lleva cada año natural (`"2021"` … `"2025"`) y `"full"` (2021-01-01 a 2025-12-31),
   para el conjunto de cuentas y carteras; `securities` se indexa por ISIN (la suma de todas las
   carteras); `accounts`, por el nombre de la cuenta de efectivo o de la cartera (saldo o valor al
   cierre). Si falta un año, no se compara. / `periods` has each calendar year and `"full"`;
   `securities` are keyed by ISIN (all portfolios added); `accounts` by the name of the cash account
   or portfolio.
3. `uv run pytest tests/imports/test_pp_reference.py -rs`: compara con participaciones exactas,
   importes ±0,01 y TTWROR e IRR ±0,01 puntos. Sin el fichero, o si `xml_sha256` no corresponde al
   XML actual, el test se omite con un aviso y no bloquea. / It skips with a warning if the file is
   missing or `xml_sha256` does not match; it never blocks.

## Cómo ejecutarlo / How to run it

```sh
python3 demo/generate.py --out demo/output --seed 42          # añade --large para el fichero de 10 000 filas
```

Requiere Python 3.12 o superior y solo la biblioteca estándar, salvo PyYAML para leer `demo/rules.yaml`
(ya es dependencia del proyecto; los formatos binarios se escriben a mano en `app/imports/binfmt.py`; el XML de
Portfolio Performance, en `demo/ppxml.py`). La semilla por defecto es 42. Tarda unos 8 s. Dos ejecuciones con la misma
semilla producen ficheros idénticos byte a byte. Cambiar la semilla cambia precios, movimientos y
oráculo.

Requires Python 3.12 or newer and only the standard library, except PyYAML to read `demo/rules.yaml` (already
a project dependency; the binary formats are written by hand in `app/imports/binfmt.py`; the Portfolio Performance
XML, in `demo/ppxml.py`). The default seed is 42. It takes about 8 seconds. Two runs with the same seed
produce byte-identical files. Changing the seed changes prices, movements and the oracle.

Escalas del oráculo (SPEC 4.1): importes 4 decimales, participaciones 8, precios 8, redondeo
`ROUND_HALF_EVEN`. Los importes de los ficheros van en céntimos, como los extractos reales.

Oracle scales (SPEC 4.1): money 4 decimals, units 8, prices 8, `ROUND_HALF_EVEN`. File amounts are
in cents, as real statements are.

`demo/output/` is a generated folder and is not versioned; regenerate it when needed.

## Pruebas / Tests

`uv run pytest tests/demo` comprueba que dos ejecuciones con la misma semilla dan los mismos bytes,
que el libro, el oráculo y los expedientes de importación existen y se leen, que cada perfil valida y
que la tabla de capacidades coincide con los YAML. `tests/demo/test_phase4.py` comprueba los extractos
de caja con saldo, las posiciones en tres fechas (valores del oráculo de referencia, conciliación dentro de
tolerancia), el libro recortado, la elegibilidad de la carga inicial y la coherencia del oráculo, solo con
`demo/reference.py`. / checks that two runs with the same seed give the same bytes, that the ledger, the
oracle and the import results exist and parse, that every profile validates and that the capability table
matches the YAML. `tests/demo/test_phase4.py` checks the cash statements with a balance, the positions at three
dates (values from the reference oracle, reconciliation within tolerance), the trimmed ledger, the
eligibility of the initial load and the oracle's self-consistency, using `demo/reference.py` only.

## `expected/reports.json`

Oráculo de los informes de ingresos y gastos (SPEC 5.11, fase 8a). Lo calcula `demo/reports.py`,
sin usar `app/`: por mes y lado, total, valor por categoría (las de primer nivel suman sus hijas)
y contrapartes (texto normalizado, número de movimientos y valor). / Oracle of the income and
expense reports, computed by `demo/reports.py` without `app/`: per month and side, total, value by
category and counterparties.

## `demo/households.py`: hogares inventados / invented households (etapa 3, E3-B)

Generador determinista (biblioteca estándar) de hogares totalmente inventados para probar el presupuesto
(SPEC 16.3.2 a 16.3.4). `household(seed, months, **options)` devuelve un `Household` con movimientos,
categorías, recibos verdaderos (`recurring`, con sus cargos), nivel de compras (`purchases_a_month`), extraordinarios verdaderos
(`extraordinary`) y meses especiales verdaderos (`special_months`, `specials`). `sample(n, seed)` reparte
`n` hogares entre las 25 combinaciones de meses (2, 4, 8, 14, 30) e ingresos (`salary12`,
`salary14_separate`, `salary14_summed`, `self_employed`, `pension`). Los importes son `Decimal` con dos
decimales y ningún movimiento es posterior a `as_of` (por defecto 2025-12-31). Opciones: `as_of`,
`income`, `accounts` (1 o 2), `specials`, `rent` y `stale` (la segunda cuenta no tiene datos en los últimos 10 días).
Cada hogar tiene su nivel de compras, de 20 a 120 al mes, y cada mes se aparta de él hasta un 25 %. Unos dos
tercios pagan un alquiler o cuota de vivienda, de 400 a 1.100 € y siempre igual, en los 5 primeros días del mes.
Los nombres de contrapartes son ficticios y llevan marca «Demo», «Ficticio» o similar.
Pruebas: `caudal-test pytest -q tests/demo/test_households.py`.

Deterministic generator (standard library) of fully invented households for testing the budget
(SPEC 16.3.2 to 16.3.4). `household(seed, months, **options)` returns a `Household` with its movements,
categories, true recurring charges (`recurring`, with each charge), level of purchases
(`purchases_a_month`), true extraordinary expenses
(`extraordinary`) and true special months (`special_months`, `specials`). `sample(n, seed)` spreads `n`
households over the 25 combinations of months (2, 4, 8, 14, 30) and income (`salary12`,
`salary14_separate`, `salary14_summed`, `self_employed`, `pension`). Amounts are `Decimal` with two decimals
and no movement is later than `as_of` (default 2025-12-31). Options: `as_of`, `income`, `accounts` (1 or 2),
`specials`, `rent` and `stale` (the second account has no data in the last 10 days). Each household has its
level of purchases, 20 to 120 a month, and each month is within 25 % of it. About two thirds pay a rent or
housing payment, 400 to 1,100 € and always the same, in the first 5 days of the month. Counterparty names are
fictitious and carry a marker such as «Demo» or «Ficticio». Tests:
`caudal-test pytest -q tests/demo/test_households.py`.
