# Changelog

## 1.1.2

- Corregido: precios que no se actualizaban aunque forzaras la descarga. La segunda fuente cubre los días que la primera no da, y
  el botón vuelve a preguntar aunque ya se preguntara hoy.
- Carteras dice «Proveedor desactivado» o «Precio antiguo», y la descarga explica por qué no ha preguntado a un proveedor.
- Gastos recurrentes pregunta si es mensual un cargo del mismo importe exacto cuyo texto cambia un poco. Si dices que sí,
  reconoce solo los siguientes.
- Los ingresos extraordinarios ya no cuentan en el presupuesto, y Caudal también los sugiere.
- Corregido: movimientos vinculados a préstamos que salían como «Sin categorizar».
- Actualiza sin desinstalar, porque desinstalar borra tus datos. Haz antes una copia.

*In English*

- Fixed: prices that did not come up to date even when you forced the download. The second source covers the days the first one
  does not give, and the button asks again even if today's prices were already asked for.
- Portfolios says «Provider disabled» or «Old price», and the download explains why a provider was not asked.
- Recurring expenses asks whether a charge of the exact same amount whose text changes a little is monthly. If you say yes, it
  recognises the next ones by itself.
- Extraordinary income no longer counts in the budget, and Caudal suggests it too.
- Fixed: movements linked to loans that were shown as «Uncategorized».
- Update without uninstalling, because uninstalling deletes your data. Make a backup first.

## 1.1.1

- Presupuesto del mes nuevo: primero, cuánto ahorrarás; un vaso por categoría, que se derrama si te pasas; y los gastos fijos
  aparte. Toca una categoría para cambiar su importe.
- El importe de cada categoría incluye ahora sus recibos. Caudal convierte lo que ya aceptaste sin cambiar ningún total.
- «Ajustar importes», con una meta de ahorro; importes para un solo mes; y partidas de un mes, como un viaje.
- Las preguntas sobre lo que se repite cada año están en Gastos recurrentes; los enlaces, en Previsión > Previsto y real.
- Corregido: recibos mensuales que salían como posibles gastos anuales porque el banco cambia su número cada mes.
- Actualiza sin desinstalar, porque desinstalar borra tus datos. Haz antes una copia.

*In English*

- A new month budget: first, how much you will save; one glass for each category, which spills if you go over; and the fixed
  expenses apart. Choose a category to change its amount.
- The amount of each category now includes its bills. Caudal converts what you had accepted and changes no total.
- «Adjust amounts», with a savings goal; amounts for a single month; and items of one month, such as a trip.
- The questions about what comes back every year are in Recurring expenses; the links, in Forecast > Planned and actual.
- Fixed: monthly bills shown as possible yearly expenses because the bank changes their number every month.
- Update without uninstalling, because uninstalling deletes your data. Make a backup first.

## 1.1.0

- Presupuesto del mes propuesto a partir de tus movimientos, gastos que se repiten y observaciones sobre tu gasto.
- Carteras propias con objetivos: aportar, volver a los objetivos, vender, y siete informes.
- Copia cifrada de todo desde la pantalla, que se restaura en otra instalación, también en Docker.
- Préstamos: disposiciones, amortizaciones y cancelaciones en su fecha, y gastos, con vínculo a sus movimientos.
- Anticipos a justificar: el dinero de otros no cuenta como tuyo.
- Movimientos: selector de categorías con buscador, observaciones, filtro por importe, total de lo filtrado y extraordinarios.
- Si una categoría principal tiene subcategorías, ya no se asigna: se asignan sus subcategorías. Lo clasificado no cambia;
  revisa «Por reasignar» y tus reglas.
- La estimación de Previsión y la proyección del ahorro pueden dar otra cifra: ahora cuentan cada categoría por meses y la
  cuota entera de los préstamos. Tus saldos y movimientos no cambian.
- Corregido: la cuota de un préstamo con una carencia posterior a la firma se vuelve a calcular al terminar la carencia. En
  esos préstamos cambian la cuota, la deuda pendiente y tu patrimonio neto; en los demás, nada.
- El add-on deja de estar marcado como experimental.
- Corregido: en Ingresos y gastos, las categorías con subcategorías salían con el doble en la tabla del mes.
- Corregido: «Proveedores de precios» no se abría si el fichero de claves tenía permisos de más.
- Actualiza sin desinstalar, porque desinstalar borra tus datos. Haz antes una copia.

*In English*

- A budget for the month proposed from your movements, recurring expenses and observations on your spending.
- Your own portfolios with targets: adding money, going back to the targets, selling, and seven reports.
- An encrypted copy of everything from the screen, which is restored in another installation, also on Docker.
- Loans: disbursements, early and full repayments on their date, and expenses, linked to their movements.
- Advances to account for: the money of others does not count as yours.
- Movements: category picker with search, notes, filter by amount, total of what is filtered, and extraordinary ones.
- A main category with subcategories is no longer assigned: its subcategories are. What is classified does not change;
  check «To be reassigned» and your rules.
- The estimate of the forecast and the projection of your savings may give another figure: they now count each category by
  month and the whole payment of the loans. Your balances and movements do not change.
- Fixed: the payment of a loan with a grace period after the signing is worked out again when that period ends. In those
  loans the payment, the outstanding debt and your net worth change; in the others, nothing does.
- The add-on is no longer marked as experimental.
- Fixed: in Income and expenses, categories with subcategories showed twice their amount in the table of the month.
- Fixed: «Price providers» did not open if the file of the keys had too many permissions.
- Update without uninstalling, because uninstalling deletes your data. Make a backup first.

## 1.0.2

- Importing: if a row looks like a movement you already have, written in another way, Caudal shows both and you decide
  whether it is the same one. It remembers your answer.
- Checking an account no longer warns by mistake when a movement has another value date, and the balance you type is right
  by either of the two dates.
- Links of future dates are listed in «Planned against actual», and can be undone in «Already received».
- Larger figures in the boxes of Net worth.
- Withholdings can go to a subcategory of «Taxes», and Caudal tells you when a new category is almost the same as another.
- Update without uninstalling: uninstalling deletes your data.

## 1.0.1

- The balance, the interest and the Budget use the value date when your bank gives one. A movement at the end of a month
  may count in another month in the Budget. Your stored data does not change.
- What you receive or pay before its planned date no longer counts twice in the forecast. New buttons «Already received»
  and «Already paid».
- Categories: moving one inside another works again, lists show the full name, and those created by mistake can be
  deleted.
- Pending movements: filters «Doubtful suggestions» and «Without suggestion».
- A clearer notice when a planned item repeats a loan payment.
- The warnings of the Summary name what they are about and link to where each one is solved.
- Update without uninstalling: uninstalling deletes your data.

## 1.0.0

- First public release.
- The Summary and the Interest screen open faster with thousands of interests in a few days.

## 1.0.0rc7

- Interest and withholdings that do not match: Caudal shows, for each account, the withholding expected, the one
  found and the interests that cause the difference, and lets you settle each one. One line in the Summary.
- Fixed: the page of a cash account left out the interest imported as a contribution. It now adds up to the same
  figures as the Interest screen and the Summary. No need to import again.
- Fixed: the list of interests adds up to its total; interest returned or corrected has its own row.
- «Is it a deposit?» is no longer offered on withholdings.
- Licences of the software included in Caudal, with a link to the source code in the menu.

## 1.0.0rc6

- Checking with the bank: a button accepts all the units Caudal calculates for the account with one click,
  without overwriting what you typed.
- Those figures are shown larger; securities accounts say «bank or broker».
- The community catalog of import profiles is now included in the add-on.
- Fixed: adding a profile whose name was already taken failed when it had a transfer tolerance.
- The add-on page shows its own short text instead of the repository's, with no broken image or links.
- Six import profiles for Spanish banks in the catalog (Santander, Openbank, Pibank, MyInvestor and Inversis).
- «Look for new profiles» downloads new community profiles from GitHub, only when an administrator presses it.
  They arrive unverified and nothing is added or replaced by itself.
- «Prepare for the community» builds, from a profile, a zip with an invented sample to propose it on GitHub.

## 1.0.0rc4

- Visual review: figures of the Summary at one size in two rows; cash accounts show their balance instead of
  «Positions»; charts readable in dark mode; aligned forms and filters; months, period buttons and thousands
  in your language; tables that fit on a computer, iPad and mobile; a new heatmap colour scale.
- New screens to import a Portfolio Performance file and historical prices from a CSV file, with a preview
  before anything is saved.
- An empty installation shows a notice that leads to «First steps».
- New logo: a euro sign over the waves.

## 1.0.0rc3

- Release candidate: everything planned for 1.0 is in; from now on, fixes only until 1.0.0.
- Before migrating, Caudal keeps a copy of the database in `/data/pre-migration/` and goes back to it
  if a migration fails; it refuses to start empty when the database is missing but its keys are there.
- Interest: own withholding per deposit, an interest list with each withholding and the charge chosen by
  hand, withholding rules by country in Settings (Spain at 19 %).
- Category suggestions use amount, day, recurrence, account and institution; a review list of pending
  movements with the category in the row, an explanation of each suggestion and «Always do this».
- Portfolios: totals on each one, «Checked with the bank» with a «Check» button; accounts of an
  institution split into cash and securities; a pending tray and unreliable-savings warnings on the Summary.
- Safari: pages could not be scrolled until the window was resized.
- Requires Home Assistant Core 2026.7.0 or later.
- Security hardening after several audit rounds (copies of the database, keys, total deletion, imports and MQTT).

## 1.0.0rc2

- Home Assistant backups now contain the database (cold backup of the whole of `/data`). Backups made
  with 1.0.0rc1 or earlier do not contain it: do not restore them. Same code as 1.0.0rc1.

## 1.0.0rc1

- Release candidate of 1.0: from now on, fixes only until 1.0.0.
- Rewritten documentation: what Caudal does, installation, first configuration step by step and
  a new «Daily use» chapter.

## 0.1.0.dev15

- Export the lists to CSV, XLSX and ODS: Movements (everything filtered), Portfolio, Deposits,
  Interest, loans and reports.
- Faster Income and expenses, search and exports.
- A full security audit: nothing serious found; everything fixed or documented.
- After updating, check «Users and levels»: a Home Assistant user whose name looks like another
  user's is marked there.

## 0.1.0.dev14

- Home Assistant users: give the viewer level in advance to someone who has never opened Caudal,
  with their Home Assistant user ID or username; you can cancel it before they enter.
- «Revoke access» in the list of users, with at least one administrator always kept.
- Portfolio and Summary: invested, market value and unrealised gain; the Summary also shows the
  interest earned this month and this year.
- Deposits: the maturity date and the percentages are shown correctly («Net yearly return»).
- Returns: «Not enough history» for periods before the account started; the XIRR of less than a
  year is shown over the period.

## 0.1.0.dev13

- Term deposits taken from a savings account: mark the withdrawal that opened one and confirm the
  entry of its maturity. The net worth has no step while it lasts, the account balance stays the
  bank's one, and only the interest counts as income.
- A new Interest screen: what your accounts and deposits earned by year, month and account, with
  an optional withholding percentage and CSV/XLSX export.

## 0.1.0.dev12

- When importing fund or securities operations, the bank charge already saved in a cash account is
  proposed in the preview, so the money is not counted twice.
- Loans: a day count of its own for the interest-only payments, also on a loan already created.
- Payment links prefer the charges with the same concept as the payments already linked.

## 0.1.0.dev11

- Search movements by text (concept or counterparty, without minding capitals or accents) or by
  amount.
- Names with accents show well in the list of users.

## 0.1.0.dev10

- Try a profile without choosing an account, with translated labels, and add type rules for the
  unknown texts from the trial itself.
- Portfolio grouped by securities account, with the state of each price source and a filter.
- Returns of a managed portfolio together with its cash account; cash accounts show interest and
  fees in money.
- Loans paid out in phases (self-build mortgages) and interest-only payments at the start.
- Transfers between your accounts compare the value date too; by hand you can pair a withdrawal
  with a contribution, also with the entry up to 3 days before, and a refusal says why.
- Loans paid on the last day of each month (28 or 29 February, 31 March...).
- Rename the initial categories of income and expenses (for example «Health»).
- Fix: a full statement that starts at zero before an older opening balance offers to move it.

## 0.1.0.dev9

- Possible transfers: apply every safe proposal of a window at once, apply the marked ones
  (doubtful ones only with a confirmation) and undo several applied ones.
- After confirming an import, its page tells how many proposals are still undecided around its
  dates, also between movements already stored, and offers to apply the safe ones there.
- Fixes: after updating, the browser no longer keeps the previous version's scripts (the
  «Adapt the profile to this file» button now appears); pop-up messages are readable, with the
  error code apart in «Technical details»; on a sale, Possible transfers says the balance goes
  down (not up) when its duplicated credit is ignored.
- Prices with a small daily plan: the instruments with the oldest price go first; older
  movements imported later complete the price history; «Download the whole history» (Settings >
  Price providers) also downloads instruments no longer held.

## 0.1.0.dev8

- Urgent fix: the summary and Accounts no longer fail (download of `api.json`) when a linked
  account lacks an exchange rate; errors show a readable page with a link to Import.
- The settlement notice of an import counts only undecided charges and shows its dates properly.
- Bank `.xls` files that are web pages (ISO-8859 or Windows-1252) are read as they come, without
  converting them.
- «Adaptar el perfil a este fichero»: a profile made from the converted `.xlsx` is copied for the
  original `.xls`, keeping its columns and rules, and checked with a trial preview.

## 0.1.0.dev7

- Prices: the button of a fund downloads only that fund; a new «Descargar todos los precios» on the
  portfolio and on the provider settings.
- Accounts: «Ninguna» as settlement account now saves; returns by 1 month, 6 months, 5 years and
  since the start, matching the chart.
- «Posibles traspasos»: windows of up to 30 years, a notice of older proposals and the range error
  next to the dates. Equal buys with their same-day charges are paired on their own, and units are
  shown.
- Import: a notice when the purchases of a file take their cash from a settlement account.

## 0.1.0.dev6

- Assets and net worth: homes, vehicles and other assets, valued by official index, the tax
  depreciation table, a fixed rate or by hand. Net worth now subtracts debts.
- Loans and mortgages: amortization systems, rate reviews, early repayments, the schedule,
  previews before saving and linking payments to imported charges. Payments appear in the forecast.
- Fund-to-fund transfers from one out to several ins, at import and on «Posibles traspasos»,
  keeping cost and purchase dates.
- Fixes: no more error 500 when an exchange rate is missing; exchange rates for movement
  currencies; .xlsx files from some tools; two-row headers in the profile wizard; rule help on
  accents; a warning when testing an unsaved rule.

## 0.1.0.dev5

- After accepting or choosing a transfer in the import summary, the page stays on «Resumen»
  instead of jumping to «Fichero».

## 0.1.0.dev4

- Fix the import file in Caudal: a new «Fichero» tab in the import preview shows the rows as read,
  and lets you edit cells, copy, paste, delete, insert and add rows, with undo. After each change
  Caudal checks the file again and shows which errors were fixed, which remain and which are new.
- Only the edited draft rows are kept, never the file, and they are deleted when you confirm or
  discard. Re-importing the original file later does not duplicate the rows you corrected.

## 0.1.0.dev3

- Reports: breakdown of income and expenses by category, one category over time with its 3-month
  average, comparison with earlier periods, income-to-expense flow, heatmap and top counterparties;
  each figure opens its movements; CSV and XLSX export.
- Forecast of income and expenses (replaces planned expenses, which are kept): fixed or variable
  items, recurring items proposed from your history, conservative, planned and estimated scenarios,
  and planned against actual each month.
- New views: net worth by type, monthly savings rate, fixed against variable expenses and a
  60-day calendar.

## 0.1.0.dev2

- Transfers between your accounts and bank charges of fund purchases are detected on import and
  proposed for acceptance, without type rules; nothing changes until you accept.
- New "Possible transfers" screen to review existing movements, apply, dismiss or undo matches.
- On mobile the menu opens under the top bar wherever you are on the page.
- Instrument page: value of your holding against money contributed, returns by period,
  unrealised gain and price change over 1 month, 6 months, the year and 1 year.

## 0.1.0.dev1

- Starts on Home Assistant OS: entry point modes set in the image, AppArmor profile that lets
  Python read its files.
- Collapsible menu groups; settings with dropdowns, aligned fields, visible defaults, a help
  button per field and a saved confirmation; default country for new institutions.
- Reconciliation tolerances explained and applied; readable import warnings; profile wizard asks
  for the row order and the opening balance.
- New MQTT sensor: price alert, with rise and fall thresholds.

## 0.1.0.dev0

- First development version of the add-on.
