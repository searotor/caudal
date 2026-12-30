# Changelog

Todas las versiones notables se documentan aquí. Formato basado en
[Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y versionado semántico.

## [Unreleased]

## [1.1.2] - 2026-12-30

### Added

- Recurring expenses asks «Is it the same monthly bill?» about the exact same amount charged three months in a row with a text
  that changes a little. A «yes» joins the texts, and the next ones are recognised even if the text changes again; a «no» is not
  asked again. Two equal charges in the same month are two bills.
- Possible extraordinary income, next to the possible extraordinary expenses in Reports > Savings rate.
- Portfolio: the states «Provider disabled» and «Old price», and a notice in the Summary for the instruments whose provider is
  disabled.

### Changed

- The download buttons ask again on the same day, as a price may come out later. When they repeat a request, they keep those
  that the daily download still needs. Several failures of a source in a day count as one. The message says why a provider was not asked.
- Income of a changing amount is expected to be the middle one of its last six months, and not the last one.

### Fixed

- Prices that did not come up to date. A first source that answered with late prices kept the second one from being asked, and a
  button pressed in the morning cancelled the daily download of that day. A second source that was late too lost those days.
- Movements linked to a loan were shown and counted as «Uncategorized» in Movements and in the Summary.
- Income marked as extraordinary was counted in what was received and expected in the current month of the budget, and could be
  proposed as recurring income in Forecast.
- Monthly bills whose text changes were asked about as possible yearly expenses.

## [1.1.1] - 2026-12-29

### Changed

- Budget of the month, drawn again. It starts with what will be saved; each day-to-day category is a glass that fills up and
  spills when it goes over; the bills go apart. Choosing a category opens a panel to change its amount, with a slider, that
  says what it does to the savings.
- The amount of a category is now all of a normal month, bills included. It used to be besides the bills. What was accepted
  is converted at the first start and no accepted category changes its amount of any month, not even by a cent.
- A month with something that does not come every month, such as an insurance, has it on top in that month alone, and says so.
- When the budget is more than the income, the page says how much would come out of what was already saved.
- Questions about what comes back every year are now in Recurring expenses. Planned items and their links have a tab of their
  own in Forecast, «Planned and actual». Observations on spending are in Reports > Breakdown and in Recurring expenses.

### Added

- «Adjust amounts»: a normal month on one screen, with a savings goal that spreads the cut over the day-to-day categories.
- An amount for one month alone.
- Items of one month, such as a trip, with their own expenses. In the budget those leave their category; reports do not change.

### Fixed

- Monthly bills whose text carries another number each month, with letters in it, were asked about as possible yearly
  expenses. They are now one monthly bill. Having answered «No» does not prevent it.

### Database

- Migration 0026: two tables for the items of one month and two more kinds of amount.

## [1.1.0] - 2026-12-28

### Added

- Encrypted copy of everything (data, users, settings and keys) in a single file with a password, from System > Backup and
  restore, and its restoration in an empty installation, also from Home Assistant to Docker and back. Everything is checked
  before changing anything, the change survives a power cut, and the previous installation comes back if the restored one
  does not start.
- Category picker with search: the ones you use most, main categories and their subcategories, by keyboard, mouse or touch.
- Movements: a box to select the whole page, and the total of everything filtered (money in, money out and net, per
  currency, with transfers between own accounts told apart).
- Movements: filter by amount, from and to, without minding the sign.
- Notes on movements, up to 500 characters. The search finds them and the exports carry them.
- Extraordinary movements: a mark, a list of possible ones to confirm, and a switch that leaves them out of Income and
  expenses and of five reports, always showing how much was set aside.
- Counterparties: texts that only differ in numbers or references are added together in the report, and a screen proposes
  joining those that look alike. It runs on the user's machine and stores keys, not texts.
- Initial categories: «Taxes» becomes «Taxes and fees», with two subcategories, and «Insurance» gains five. Migration 0023
  adopts the ones the user already has with those names and moves no movement.
- Loans: disbursements and early repayments are linked to their movements on the Events tab, with proposals, several movements
  for one event and choosing by hand. A linked disbursement is not income; of a repayment only the interest and the fee are expense.
- Loans: an early repayment or a full repayment on any day, with the three ways a bank charges the interest up to that day.
- Loans: a list of fees and expenses (appraisal, notary, registry, taxes, opening fee...), linked to their charges or taken
  out of a disbursement, with what the loan costs in total. A linked charge keeps its category; what the bank took out of a
  disbursement counts as an expense.
- Budget of the month: Caudal proposes it from the movements and the user accepts or changes it. It says what is spent, what is
  usual by now, how the month would end and what is still to come, and it only proposes changes, never makes them. It takes the
  place of «Planned against actual», whose addresses lead to it. A planned item without a payer stands for the payment of its
  category that is most like it, not for the whole category. The form of an item has «What it replaces», for a salary or a rent
  that changes from a date on.
- Advances to account for: money of someone else that goes through the accounts of the user. It is left out of income,
  expenses, savings and budget, what is pending is taken from the net worth, and the received, spent and pending amounts are
  always in view. It works the other way round too, when the user pays first.
- Recurring expenses: everything charged again and again, with or without a category, how often, how much a year, price
  changes, and an answer for each one: keep it, cancel it (Caudal warns if it is charged again) or it is not recurring.
- Observations on spending: categories that grow, price rises, double charges, small purchases and bank fees, at most five at a
  time, each with its movements and a way to dismiss it.

- Own portfolios: positions of one or several accounts followed together, with targets over the whole portfolio, and funds
  shown apart from shares and ETFs. Migration 0025 adds the tables and changes nothing that exists.
- Money to add: how to share out an amount so that the portfolio comes nearer to its targets without selling anything.
- Going back to the targets: switches between funds first, for those the user can move without tax; a share or an
  ETF above its target is only shown, kept or reduced side by side, with its gain, the fee of the broker and the estimate of the tax.
- Money to take out: what gain or loss each position would leave, by the order of its account and by that of all the accounts
  of the same holders. The estimate of the tax uses a percentage written by the user, and without it there is no figure.
- Reports of the portfolios: result (how much comes from the instrument and how much from the currency), comparison with a
  mix or a fixed rate, costs, falls and concentration, and a page with the seven answers that can be printed.
- Fee of the broker for each securities account, and yearly cost of each fund or ETF, both written by the user.
- Past prices of an instrument from a file, from its own page: Caudal finds the import profile, shows the prices before it
  stores them and warns when they do not match the ones it has. Two profiles for Investing.com, in Spanish and in English.

### Changed

- A main category with active subcategories can no longer be assigned: it only adds them up. What was already in one stays
  there and is listed under «To be reassigned». A rule that points to one assigns nothing until it has a subcategory.
- «Pending movements» is now «Uncategorised movements», with its number, and its card stays in Movements while there are any.
- Movement lists show one card per movement on narrow screens.
- Savings rate report: the axis goes from −100 % to 100 %, cut bars carry their value and only complete months are shown.
- Accounts, Institutions, the summary, Interest, Reconciliation, the forecast calendar and the list of possible
  transfers read much less from the database and open faster with many years of movements. No figure changes: the
  figures of two invented households, taken with 1.0.2, are now compared by the tests.
- The first visit to the Summary after a change waits much less with many movements: the balances checked against the
  statements and the savings are taken from the calculation that the Summary has just made, instead of reading every
  movement again. No figure changes.
- The second visit after a change no longer waits too: storing the daily values made Caudal throw away the summary that it
  had just computed.
- The Home Assistant sensors use the calculation of the summary, instead of repeating it at the same time that a page is
  opening. What they publish does not change.
- Forecast: the estimated scenario and the estimated monthly savings come from an estimate for each category and month, with
  the season of the year, the recurring charges and the whole payment of the loans. The other scenarios do not change.
  Migration 0024 adds the tables of the budget, the advances and the expenses of the loans; keeps every link of a loan
  payment in a wider table; and turns the opening fee of a loan into the first line of its expenses.
- The add-on is no longer marked as experimental in Home Assistant.
- Spanish comes first in the front page, the page of the add-on and the indices of the manual, and English after it. The
  front page in English is `README.en.md`.
- SQLAlchemy 2.1 and httpx 0.29.
- Internal tidying: unused code removed, repeated code joined and four large files split.

### Fixed

- Income and expenses: in the table of categories of a month, a category with subcategories showed twice its amount, spent
  and planned. The totals of the month and the reports were right.
- Settings: the total deletion of the data failed, and deleted nothing, if an account settled in another one.
- Price providers: if the file of the API keys could be read by other users (a copy or a restore can leave it so), the page did
  not open and the provider stopped working, with `E_KEYS_MODE`. Caudal makes the file private again by itself; and with a file
  it cannot use, the page opens, says it and lets the user write the key again.
- Loans: the payment after a grace period that starts after the signing was not calculated again. No other loan changes.

## [1.0.2] - 2026-12-26

### Added

- Import preview: «Possible duplicates». A row with the account, dates and amount of a movement already imported, whose text
  only changes in punctuation, spaces or case, is shown next to it, and the user says whether it is the same one
  (skipped, and remembered) or a different one (imported). Nothing is confirmed with one undecided. Migration 0022: one
  new table that keeps keys, never texts. No stored fingerprint changes. The rows skipped by an earlier answer are listed,
  and the answer can be corrected there.
- Interest: when «Taxes» has subcategories, a withholding can be put in one of them.
- Creating a category with almost the name of an existing one says which one it is and asks first.
- «Already received» and «Already paid»: the link can be undone in the same screen.

### Changed

- Net worth and Summary: fewer boxes in each row, and all the figures of a group the same size, so that long amounts can
  be read on a computer.
- The front page and the page of the add-on carry the acknowledgement that the license of xlrd asks for.

### Fixed

- Checking an account: «Stored daily values that do not agree with the movements» appeared when a movement had another
  value date, although nothing was wrong.
- A balance typed by hand is right if it agrees by value date or by movement date.
- «Planned against actual» did not list the links of dates more than 7 days ahead.

## [1.0.1] - 2026-12-26

### Added

- «Already received» and «Already paid»: choose the movement of a planned date, so that the forecast stops counting
  it. The projection also says when a movement looks like a planned date and is not linked yet.
- Own categories created by mistake can be deleted if nothing uses them.
- Pending movements: filters «Doubtful suggestions», «A rule fits» and «Without suggestion», each with its number, instead of
  «The others».

### Changed

- **Value date.** The balance, the net worth, the charts, the interest and the Budget count a movement on its value date
  when the institution gives one; the order of the list, the reconciliation and the duplicates keep the movement date.
  A movement at the end of a month may count in another month in the Budget. No stored date changes.
- Category lists show the full name («Housing › Other»).
- The categories that Caudal uses itself are marked and cannot be archived, and creating one with the original name of
  a renamed category asks first.
- A planned item that repeats a loan payment: the notice appears only in the forecast, says which item and which loan,
  and has two buttons to settle it.
- «Planned against actual» explains what it compares and shows no deviation for what is still pending.
- The warnings of the Summary name what they are about (the first three, and how many more) and link to where each one
  is solved.
- The page of the add-on in Home Assistant presents Caudal, in English and Spanish. Sharper logo on GitHub.

### Fixed

- Moving a category inside another was always refused (`E_VALIDATION`).
- A planned income or expense, or a loan payment, received or paid before its date counted twice in the forecast: in
  the balance and as planned.
- The Spanish title of the import profiles.

### Security

- HTML samples of the community catalog: only a plain table is accepted (`E_COM_SAMPLE_HTML`), and a formula split over
  the lines of a cell is refused.
- The tools of the tests use fixed versions of `mcp` and `wcmatch`. They are not part of Caudal.

## [1.0.0] - 2026-12-26

First public release.

### Fixed

- Summary and Interest screen: matching each interest with its withholding took the square of the movements of
  the account, so a file with thousands of interests in a few days made the Summary take several seconds. The
  same charges are matched as before.
- Export screen: the card that downloads the import profiles was titled «Import profiles»; it is now «Export
  profiles» («Exportar perfiles»).
- Large amounts in the boxes of figures no longer leave their box with a wide system font (DejaVu, on some Linux
  desktops) in a tablet or a narrow window.

### Security

- «Prepare for the community» and the checks of the catalog refuse a sample with a formula inside double quotes
  (`"=1+1"`), after `|` or a line break, or after any Unicode space. With a profile whose quote is `'` or none,
  a spreadsheet could have run it. The same for a formula that starts with a figure (`-1,2*A1`), has full-width
  signs or is split over two cells by a loose double quote.

## [1.0.0rc7] - 2026-12-25

### Added

- Interest screen: accounts whose withholding is charged apart and does not match the usual one, with the
  expected one, the one found, the difference and the interests that cause it. Each is settled by choosing its
  charge, putting it under «Taxes», accepting the charge found or saying that it had no withholding, and is not
  listed again. Never in accounts marked as net or gross, nor for the rounding to cents. One
  line in the «Pending» box of the Summary, for this year and the previous one. Nothing new is stored.
- User manual: chapter 24 lists every warning, with its meaning and what to do, and chapter 23 has a short
  section on them, in Spanish and English. A test fails when a warning code is not documented.

### Fixed

- Page of a cash account, «Interest and fees»: interest imported as a contribution in «Account interest» (the
  usual case of a file without a type column) was left out, so the table showed only the matured deposits, and
  the last month could be 0. The table now counts interest, withholdings and fees by category as well as by
  type, the same way as the Interest screen and the Summary. Each movement counts once: the closing entry of a
  deposit (also when it is in «Account interest»), a withholding matched to its interest, the parts of a loan
  payment, internal categories and transfers. Other movements in «Taxes», such as the household's income tax
  paid from the account, are no longer counted as costs of the account. Interest that arrives net, or whose
  withholding is not known, is no longer shown as gross with 0,00 of taxes: those figures show «Not known», with
  the withholding state of the account, as in the Interest screen. Computed when the page is read: no reimport
  needed, and nothing stored changes.
- Interest screen, list of each interest: a charge in «Account interest» (an interest the bank takes back, or a
  withholding filed there by hand) was left out of the list but subtracted from the total, so the rows added up
  to more than the total. It is now a negative row of its own («Interest returned or corrected»), and the list, «By account», the Summary
  and the page of the account add up to the same figures. When such a charge is of the usual withholding of an
  interest of the same account and day still without one, the row says it looks like a withholding and offers to
  put it under «Taxes»; nothing is moved by itself, and until then it lowers the interest as before.
- Interest screen, list: each interest follows the state of its account as in «By account». In an account whose
  withholdings are found apart, an interest without one shows 0,00 instead of «Not known»; in an account that
  arrives gross, the net is «Not known», as in «By account».
- Interest screen: the tables scroll inside their card on a phone instead of leaving the page.
- Movements list: «Is it a deposit?» is no longer offered on a charge in «Taxes» or on a charge taken as the
  withholding of an interest.

## [1.0.0rc6] - 2026-12-25

### Added

- Check of an account: «Accept all the units Caudal calculates» saves the units of that account as the bank's
  with one click. Figures typed by hand are never overwritten, cash is not filled in, and the lines are marked
  as accepted in bulk (migration 0021, audit action `reconciliation.accept`).
- «Prepare for the community» on the page of each import profile (admin only): a zip with the catalog folder,
  built from the profile alone with an invented sample, only when it passes the catalog checks. Profiles whose
  structure cannot be reproduced reliably are refused.
- GitHub issue form to propose a community profile.
- Community catalog: the first six profiles (`es/santander/cuenta-xls`, `es/openbank/cuenta-xlsx`,
  `es/pibank/cuenta-app-xlsx`, `es/myinvestor/cuenta-csv`, `es/inversis/cuenta-xlsx`, `es/inversis/fondos-xlsx`),
  contributed by the maintainer with invented samples.
- «Look for new profiles» on the catalog page (admin only, only when pressed): downloads the public community
  catalog from a fixed GitHub address, checks every entry again and offers it. Nothing is added or replaced by
  itself; a downloaded profile arrives unverified. `profiles/community/index.json` and
  `scripts/build_community_index.py`. The address is still to be confirmed (`docs/RELEASE.md`).

### Security

- A generated or contributed sample with a formula-like cell is refused (`E_COM_SAMPLE_FORMULA`).
- A downloaded profile that would claim the sample of another shipped one, or whose name or institution uses
  look-alike letters, is rejected. The downloaded catalog is validated on first use, not at start-up.
- More common column names count as generic in `match`. The catalog checks run on pull requests.

### Changed

- COM-S1: a community `match` is also specific with 2 distinct headers of which one is not generic, or with 4
  distinct headers at a fixed header row (statements often show the institution only as a logo).
- The figures Caudal computes are shown large next to each field, one row per instrument.
- On securities accounts the check reads «Compare with your bank or broker».
- The XLS and XLSX writers moved from `demo/binfmt.py` to `app/imports/binfmt.py`.

### Fixed

- Numbers typed with thousands separators were misread: «1.234» typed in Spanish was stored as 1.234 (also in
  movements, balances, loans, assets and the other amount, price and unit fields). They are now read as the pages
  write them («1.234,56» in Spanish, «1,234.56» in English), and stored values are shown in those fields the same way.
- An error that said «check the highlighted values» could leave nothing highlighted.
- Narrow screens: the result of a check and the profile catalog show one card per row, so the figures, the state and
  «Add» stay in view. «Add» is hidden for a version already added.
- Check by hand: the explanation no longer speaks of a file, a line you did not type reads «Not compared», there is a
  link back to the account, «units» is the word on both screens and the errors of «Prepare for the community» come
  one per field.
- The community catalog of import profiles was not in the image: the app is installed into the virtual environment
  (`--no-editable`), so `profiles/community` was looked up in the wrong place and the folder was never copied. The
  image now ships it in `/opt/caudal/profiles/community`, read-only, and the local add-on bundle includes it.
- Adding a catalog profile, or importing a profile YAML, whose name was already taken failed with `E_PROFILE_VALUE`
  when the profile had `transfers.amount_tolerance_pct`: the rename went through the canonical YAML wrappers.
- The add-on page in Home Assistant showed the repository README, with a broken logo image and links to files that are
  not in the add-on. The add-on now carries its own short README (English and Spanish), and a test fails if the
  README or DOCS.md of the bundle links to a file it does not contain.

### Security

- Accepting the calculated units checks them again once the write holds the database lock, so an import that
  commits in between cannot leave units marked as accepted that Caudal no longer computes.
- A profile is stored only if its canonical YAML loads again within the loader's limits (before, a large one could
  be saved and then never be read).
- The image build context leaves out spreadsheets, PDFs and dotfiles under `profiles/community`.

## [1.0.0rc4] - 2026-12-25

Visual review approved by the maintainer (31 proposals) and the screens for two imports that only had an API.

### Added

- Screens to import a Portfolio Performance XML file (`/import/pp`) and historical prices from a CSV file
  (`/prices/import`), with a preview, confirm or discard, and the result; linked from Import, First steps and
  each instrument's price page.
- An empty installation shows a notice on the Summary that leads to First steps, and hides the empty charts.

### Changed

- Summary: the totals in two rows at one size; large amounts no longer shrink.
- Cash accounts show a Balance box and no Positions card (unless they hold instruments); the false
  «In transit» label is gone.
- Charts of Income and expenses and Savings and net worth use the shared theme (readable in dark mode);
  legends draw lines as lines and bars as boxes.
- Forms and filters keep fields of a row at one height; checkboxes sit next to their label.
- Months, period buttons and thousands follow the interface language; numbers right-aligned in every table.
- Holders shortened in assets and report filters; internal codes shown with their names.
- Tables of movements, deposits, loans, returns, the profile wizard and doubtful transfers fit or scroll
  inside their card; the loans list shows purpose and status under the name and the rate under the payment.
- In month comparisons an expense that goes up is red and one that goes down is green.
- Heatmap with separate cells and a new colour scale (expenses orange, income teal), legible in light and dark.
- Only one menu item is marked as current.
- New logo: a euro sign over the waves (web header, sign-in screen and the add-on icon and logo).

### Documentation

- «Why Caudal exists», written by the maintainer, opens the user manual (es and en).
- The disclaimer adds that Caudal is an informational tool, not certified for accounting or tax, and that its tax
  figures must be checked against the institutions' and the tax authority's information.

### Fixed

- The same row of a doubtful transfer was numbered differently in two places.
- First steps marked the instruments step as done with no instruments.
- «Default country» no longer offers the Canary Islands (IC) or Ceuta and Melilla (EA): withholding rules are looked
  up by exact code, so Spain's would not apply there; the manual says to choose Spain and to check a reduced rate.
- The help of assets and loans, and the manual, name the internal category as it appears on screen («Between own
  accounts»); the manual uses «Settlement account» and says «Counts for income and expenses» shows when editing.

## [1.0.0rc3] - 2026-12-24

Release candidate with everything planned for 1.0; from here on, fixes only until 1.0.0.

### Added

- Check button on each account: an internal review (units below zero, unmatched transfers, charges counted twice,
  duplicates, missing or old prices, differences with the last statement, stored values) and a comparison with the
  figures typed from the bank, saved as a dated reconciliation. Reminder after 3 months (configurable, 0 = off).
- Summary: a box of pending things with a link each, and a mark on the months whose savings are not reliable yet.
- The page of each portfolio shows invested capital, market value and unrealised gain.
- Accounts and institution pages: cash accounts and securities accounts apart, with subtotals.
- First steps: the opening position is optional and can be marked as not needed.
- «Portfolio» is now «Portfolios»; «Last reconciliation» is now «Checked with the bank».
- Fixed: in Safari, inside Home Assistant, some screens could not be scrolled until the window was resized.

- Pending movements: a list with only the movements without category, filtered by high confidence or not, where the
  category is chosen in the row (suggestion pre-selected) or for several marked rows from a bar that stays in view.
  «Always do this» turns an assignment into a rule without numbers or references, says how many pending movements it
  would fill and applies it; earlier rules keep priority.
- Category suggestions also look at the amount, day of the month, weekday, whether the movement repeats and its
  account and institution, and say why. Settings and the help state which model it is and the memory it uses.
- Category suggestions, learned on your own machine from the movements you or your rules have categorised: in
  Movements, with their confidence, accepted one by one, marked, or all the high confidence ones at once. Rules keep
  priority and nothing changes until you accept. On by default, turned off in Settings (migration 0019, which only
  adds the mark of an accepted suggestion).
- Recurring proposals of the forecast: quarterly charges; charges with the same text but a different number or
  reference each time, with or without counterparty; and a suggested category, with its confidence, when their
  movements have none.
- Summary: savings of the current month (partial) next to the previous month, and a chart of the savings of the last
  6 months.
- Interest: a second tab lists each interest with gross, withholding, net and percentage; the charge can be chosen,
  removed or returned to automatic, choices by hand are never undone, and an unusual withholding is flagged.
- Settings: taxes withheld at source by country and kind of income, with brackets, start date and a rule per account.
  Spain comes filled in (19 % from 2026). Migration 0020.

### Changed

- Faster Summary, Accounts, Movements, Pending movements, portfolio, check and Forecast pages, with the same
  figures: what was computed is kept until the next write and several reads of the whole book are done once.
- Each deposit keeps its own withholding percentage; the setting only fills it in for new ones. Existing deposits
  take the value the setting had on upgrading.
- A charge that agrees with the usual withholding is preferred when matching, and a withdrawal without a category is
  recognised if it agrees.

- The cushion after planned expenses (formerly «Coverage of planned expenses») moves from the Summary to Reports >
  Savings rate, with its parts.
- Account lists show each holder's first name and share; the full name stays for screen readers.

### Fixed

- Check with the bank: the cash Caudal computes was shown empty for an account that holds cash.
- **Home Assistant backups did not contain the database** (1.0.0rc1 and earlier): the add-on's `backup_exclude` also
  matched the snapshot, and a stopped add-on made no snapshot. The add-on now uses a cold backup of the whole of
  `/data` (stopped for a moment). Do not restore a backup made before this version; make a new one after updating.
- `dbtool.py restore` removes a leftover `-wal`/`-shm` of a deleted database.
- Before upgrading an existing database a verified copy is written to `/data/pre-migration/` (only the latest is kept,
  for 30 days), and it is put back if the upgrade fails.
- With the keys present and no database, the application refuses to start (`E_DB_MISSING`) instead of starting empty.
- The Summary and the Interest screen no longer call the interest of an account net without knowing it. A
  withholding is found in the tax field of the interest movement or in a tax charge of the same account (up to seven
  days later, at most half the interest); when none is found, the Interest screen asks whether the interest arrives
  net or gross (migration 0018). The interest export gives gross, withholding, net and state by account.
- At tablet widths, large amounts and tables no longer spill out of their boxes (Summary, Net worth, Reports,
  Forecast, loan, asset and instrument cards, deposit candidates, transfer tabs).

### Security

- The total deletion completes when `/data` is a link or has another owner, and reports a busy database journal.
- The total deletion lists what it keeps; deposits and account withholding rules are deleted explicitly.
- The MQTT Supervisor query has a deadline for the whole call; an unreadable key file and an odd XML encoding give
  closed codes.
- Key check values no longer use the same construction as the password pre-hash.
- The add-on requires Home Assistant Core 2026.7.0; the permissions documentation states its limits.
- Public vulnerability review: the XLSX reader refuses XML with a `DOCTYPE`; the Supervisor MQTT query reads the
  raw answer under its size limit and refuses a compressed one.
- Documentation: up-to-date Home Assistant, only your own backups, and no undeclared proxy in standalone mode.
- A retry of a failed total deletion only deletes copies that were there before the deletion.
- A replaced `secret.key` or `pepper.key` is refused (`E_KEYS_MISMATCH`).
- Copy folders are emptied through a directory descriptor, so a swapped path cannot move the deletion elsewhere.
- `caudal.db` as a folder, or an unreadable `snapshot/`, stops the start with `E_DB_MISSING`.
- A failure emptying the database journal after the total deletion is reported (`E_WIPE_COPIES`) and retried.
- Documentation: backups made with 1.0.0rc1 or earlier hold no database and cannot be recovered.
- A viewer could keep the server busy with the list of each interest: it is faster and kept until data changes.
- Failed sign-ins, sessions and new Home Assistant users no longer empty the computed-figure caches.
- The copy made before an upgrade: only the latest is kept, it leaves Home Assistant backups, it is deleted after
  30 days, and the total deletion of data also removes it and the Docker snapshot. Low disk space has its own code.
- Caudal no longer creates new keys over a used database that lost them (`E_KEYS_MISSING`; option to accept them).
- Figures of the bank entered twice on one day leave the replaced ones in the audit trail.
- Unusual digits, out-of-range amounts, dates and ids are refused (400) instead of failing; at most 200
  withholding rules.
- Permissions of `pre-migration/` and `snapshot/` are checked; whether a suggestion was accepted is decided by the
  server.
- Accepting new keys closes every session, and Caudal says so while the option stays on.
- The add-on no longer puts a snapshot in place by itself, deletes the one left by 1.0.0rc1 and leaves it out of its
  backups.
- The total deletion of data also empties the write-ahead log; a copy it cannot remove is retried.
- Signing in or out no longer empties the computed figures; internal settings stay out of the full export; choosing
  a category in the review list is immediate again.

## [1.0.0rc2] - 2026-12-24

### Fixed
- Home Assistant backups contain the database: the add-on uses a cold backup of the whole of `/data`
  (same code as 1.0.0rc1, add-on configuration only).

## [1.0.0rc1] - 2026-12-24

Release candidate of 1.0: from here on, fixes only until 1.0.0.

### Changed

- User documentation (Spanish and English): the add-on is installed as a local add-on from the folder made by
  `scripts/make_local_addon.sh` while nothing is published; the first-load chapter follows the order of the initial
  configuration; the installation chapter covers both modes; the updating chapter covers the local rebuild; new
  chapter 22, Daily use; the screen and menu names now match the interface (Portfolio, Data tools, System).
- README and add-on store text (`addon/DOCS.md`): description, features, installation, options, first steps, updating
  and backups, with the private pre-release status stated.

## [0.1.0.dev15] - 2026-12-24

### Added

- Export the lists to CSV, XLSX and ODS: Movements (every row that meets the filters and the
  search, up to 100 000), Portfolio, Deposits, Interest, loan schedules and reports. XLSX and ODS
  carry real dates and numbers; the CSV in Spanish uses «;» and the decimal comma.

### Changed

- Faster: the cashflow calculator is reused until the next write (the Income and expenses page
  repeats in about 5 ms instead of about 400 ms with 23 000 invented movements), a faster text
  search (about half the time) and lighter sheet writing (XLSX and ODS peak at about 25 MiB
  instead of 300 to 500 MiB for 100 000 rows). Calculation results do not change.
- Home Assistant users (migration 0017): the name check is stored when the user visits, and only
  names made of letters, digits, spaces and punctuation bind an administrator. Entries of the
  `admins` option that dev14 accepted and are not such names no longer bind anyone new, but do
  not stop the add-on and keep a binding made before the update.

### Security

- Five rounds of a security audit (attacker, expert, developer) against an isolated instance
  with invented data; nothing critical or high was found, and every finding was fixed or is an
  accepted risk (THREAT_MODEL R-19 to R-26, accepted by the maintainer).
- Exports: a shared gate (two at a time, one per user, `E_EXPORT_BUSY`), formula protection that
  also sees invisible prefixes and fullwidth signs, and no cross-site download.
- Standalone: unsafe requests without `Sec-Fetch-Site` need a matching `Origin`.
- Names refuse control, format, invisible and unassigned characters and are stored in NFC;
  movement texts are isolated and their invisible characters marked on every page.
- An app-wide 409 for calculation errors; secrets leave the process environment at startup.
- A regression suite over the whole route table (authorisation, CSRF, Ingress gate, headers,
  formula injection, file names).

## [0.1.0.dev14] - 2026-12-23

### Added

- Home Assistant users: give the «viewer» level in advance to someone who has never opened
  Caudal, by Home Assistant user id or username (`ha_grant`, migration 0016). It is used on the
  first access and can be cancelled before; the administrator level is never given in advance.
- «Revoke access» in the list of Home Assistant users: back to the home page only, from the next
  request.
- Portfolio: invested (cost of what is held), market value and unrealised gain, by securities
  account and in total. The Summary shows the same totals and the net interest of this month and
  this year, accounts and deposits apart.
- The XIRR of less than a year invested is shown over the period; from a year on, per year.

### Fixed

- Deposits: the maturity date showed its markup, and the rate and the yearly return were
  multiplied by 100. The columns now say «Contracted rate (gross)» and «Net yearly return».
- Account returns: the periods that start before the first movement say «Not enough history»
  instead of repeating «since the start».

### Security

- Level changes check inside the write transaction that their author is still an administrator,
  so two administrators revoking each other at once never leave the installation without one.
- The option administrators show on screen how to remove them from the add-on options.

## [0.1.0.dev13] - 2026-12-23

### Added

- Term deposits inside a current or savings account (SPEC 5.14, migration 0015): a `deposit` card
  joined to the withdrawal that opens it and the single entry that closes it. While it lasts the
  principal counts in the net worth as value in transit of the same account («In deposit»), so
  the chart has no step and the cash balance and the reconciliation stay the bank's ones; at the
  close only the net interest is income (`income.interest`), and the withdrawal is not an expense.
- Marking one by one or in bulk, suggestions by the concept of the deposits already marked,
  proposals of the maturity entry (ambiguity aware), chained renewals, undo, and a lock on the
  movements of a deposit (`E_MOVEMENT_HAS_DEPOSIT`).
- Interest screen by year (by month, by account and matured deposits with gross, withholding,
  net and simple yearly return), exported to CSV and XLSX with formula protection; an optional
  withholding percentage in Settings (`deposit_withholding_pct`, 0 by default).
- Open deposits of a liquid account count in the liquidity once they mature within the horizon and
  come back to the cash in the forecast on their maturity.

## [0.1.0.dev12] - 2026-12-23

### Added

- The preview of a securities batch proposes the bank charge of each buy or sell that is already
  stored in a cash account (6.6.3 the other way round): `InvestmentOp` may be a row of the file,
  a charge key needs one stored side, and the accepted pair is applied at the commit on the
  written operation; rolling the batch back restores the absorbed stored line.
- Loans: a day count of its own for the interest-only installments (`loan.grace_day_count`,
  migration 0014, NULL = the loan's), editable on an existing loan; existing loans do not change.
- Loan payment links prefer, among the candidates of a payment, the charges whose concept (folded
  description, else counterparty) is that of an installment of the same loan already linked.

## [0.1.0.dev11] - 2026-12-23

### Added

- Text search in Movements (`search`): concept or counterparty, case and accents folded with a
  deterministic SQLite function (`caudal_fold`), `%` and `_` escaped, every page; an amount in
  the search also matches that amount in either sign. Combined with the other filters; never logged.

### Fixed

- Names with accents of Home Assistant users: the `X-Remote-User-Name` and
  `X-Remote-User-Display-Name` headers are read as UTF-8 (latin-1 only if they are not valid
  UTF-8); migration 0013 repairs the names already stored.

## [0.1.0.dev10] - 2026-12-23

### Added
- Trying a profile no longer needs an account: rows without an account go to a placeholder that is
  never written (`W_TRIAL_NO_ACCOUNT`), and positions without a date use today. The trial lists the
  type texts without a rule, and `POST /profiles/{id}/type-rules` adds `equals` rules from there
  (stale revision `E_PROFILE_CHANGED`; the profile becomes unverified).
- Portfolio grouped by securities account (sold and accountless instruments apart) with an account
  total, plus the state of each price source (none, pending, failing, ok, manual) and a filter.
- `ScopeKind.ACCOUNTS`: returns of a portfolio together with the cash account that pays it (and the
  other portfolios without cash of their own paid from it). Cash accounts show interest, fees and
  taxes in money instead of a percentage.
- Loans paid out in phases: `disbursement` events (any day; debt and interest only on what has been
  disbursed, prorated by days; outside an interest-only period the payment is recalculated keeping
  the end date) and an optional interest-only start in the creation form. Migration 0012 widens the
  checks of `loan_event`; `E_LOAN_DISBURSED_TOO_MUCH`.
- Loans with every payment on the last day of the month (`loan.month_end`, added by migration 0012
  as a plain column; proposed when the first payment falls at the end of a month;
  `E_LOAN_MONTH_END`). The review date explains that a new rate applies from the next payment.
- The initial categories of income and expenses can be renamed (the key, rules and movements stay;
  the catalog name takes them back to the translation). Internal ones still cannot; no initial
  category can be moved, and its edit form no longer offers a parent.
- Pairing two stored movements by hand also takes a withdrawal and a contribution: they become a
  transfer as an applied match that can be undone (`MatchService.pair_cash`).

### Changed
- Cash transfers compare trade and value dates of both legs, in the proposals and by hand. By trade
  date the entry is at most 5 (proposals) or 31 (by hand) days after the exit and at most 3 days
  before it (`CASH_PAIR_EARLY_DAYS`); before it needs a value date that orders them, or a pair by
  hand. The engine keeps such pairs: the destination counts the money from the exit date, so it is
  never counted twice.
- A refused pair says which rule fails: `E_PAIR_TYPES`, `E_PAIR_KIND`, `E_PAIR_UNITS`,
  `E_PAIR_CURRENCY`, `E_PAIR_AMOUNT`, `E_PAIR_DATES`, `E_PAIR_SAME_ACCOUNT`, `E_PAIR_NOT_ELIGIBLE`.

### Fixed
- Importing a full statement that starts at zero before an older opening balance now offers to move
  that opening (it was left in place, so the balance counted it twice).
- The portfolio page opens when an exchange rate is missing.
- Moving an old opening balance is only offered when the file ends with the balance that opening
  declared (`W_OPENING_GAP` otherwise), so no movement between the file and the opening is lost.
- A trial without an account can never be committed (`E_TRIAL_NO_ACCOUNT`), even once the profile is
  verified. Type rules that would make the profile too large to load are refused.
- `ScopeKind.ACCOUNTS` only accepts canonical refs; a cash group of more than 50 accounts is not shown.

## [0.1.0.dev9] - 2026-12-23

### Added
- Bulk decisions in "Possible transfers" (SPEC 6.6.4 bis): `POST /transfers/candidates/apply-many`
  (every safe proposal of the window, or the marked ones; doubtful ones need `ack`; one
  transaction) and `POST /transfers/matches/undo-many`, with marks and buttons on the screen.
- After an import is confirmed, its page loads `GET /transfers/candidates/pending` with the
  proposals still undecided around its dates, stored-only pairs included, and the bulk button.
- «Download the whole history» (`POST /prices/refresh` with `history`): one-off download that
  also asks instruments with movements but no position or watch, from first to last movement.

### Changed
- The daily price download asks first for the instruments whose last price is oldest, then by
  value, so a small daily budget reaches every instrument.
- A source whose oldest price is more than 7 days after the instrument's first movement asks from
  the first movement again (older movements imported after the first download).

### Fixed
- Our scripts and styles carry the version in their URL (`?v=`): after an update the browser no
  longer runs the cached scripts of the previous version for up to an hour (that hid «Adapt the
  profile to this file»).
- Pop-up messages are opaque and readable in both themes; the error code and reference go in a
  separate «Technical details» line with a copy button, and the message can be closed.
- The text of `E_FILE_PROFILE_TYPE` points to «Adapt the profile to this file».
- The settlement notice of an import no longer says to accept the charges "above" when the
  preview of an operations file cannot offer them; it points to the offer after confirming.
- Ignoring a statement line already recorded by its operation says the right direction: the
  balance goes down for a credit (a sale) and up for a charge, with the amount and the account.

## [0.1.0.dev8] - 2026-12-23

### Fixed
- Urgente: tras importar operaciones liquidadas en una cuenta de efectivo con saldo declarado, si
  una cuenta enlazada tenía un movimiento en una divisa sin tipo de cambio, la portada y Cuentas
  daban error 500 (y el navegador descargaba `api.json`). Ahora esa conciliación se marca «Falta un
  tipo de cambio» y el resto sigue; cualquier falta de tipo de cambio da una página de aviso, y un
  error inesperado una página con su referencia y un enlace a Importar para poder revertir. /
  Urgent: after importing operations settled in a cash account with a declared balance, a linked
  account with a movement in a currency without an exchange rate made the summary and Accounts
  fail with a 500 (the browser downloaded `api.json`). That reconciliation is now marked "Exchange
  rate missing" and the rest goes on; a missing rate anywhere gives a notice page, and an
  unexpected fault a page with its reference and a link to Import to revert.
- El aviso de la cuenta de liquidación del paso 3 cuenta solo las compras y ventas cuyo cargo sigue
  sin decidir, y sus fechas ya no muestran código. / The settlement notice of step 3 counts only
  the buys and sells whose charge is still undecided, and its dates no longer show markup.
- Los `.xls` de los bancos que son páginas web en ISO-8859-1 o Windows-1252 se leen sin convertirlos
  (también en UTF-16 o con una cabecera larga), y un perfil de otro tipo da un aviso claro.
  / Bank `.xls` files that are web pages in ISO-8859-1 or Windows-1252 are read without converting
  them (also in UTF-16 or with a long head), and a profile of another type gives a clear message.

### Added
- «Adaptar el perfil a este fichero»: un perfil hecho con otro tipo de fichero del mismo extracto
  (por ejemplo, el `.xlsx` convertido) se copia para el original, con sus columnas y reglas y los
  formatos leídos del fichero, y se prueba con una vista previa antes de importar. / "Adapt the
  profile to this file": a profile made from another file type of the same statement is copied for
  the original, keeping its columns and rules with the formats read from the file, and is checked
  with a trial preview before importing.

## [0.1.0.dev7] - 2026-12-23

### Changed
- La descarga manual de precios se separa en dos botones: «Descargar los precios de este
  instrumento», en su ficha, descarga solo ese; «Descargar todos los precios», en Cartera y en
  Ajustes > Proveedores de precios, descarga todos. Cada uno lleva su propio límite de 5 minutos y
  al terminar resume cuántos precios se descargaron y qué falló. / Manual price download is split
  into two buttons: "Download the prices of this instrument", on its page, downloads only that one;
  "Download all prices", in Portfolio and in Settings > Price providers, downloads them all. Each
  has its own 5-minute limit and sums up what was downloaded and what failed.
- «Posibles traspasos» acepta ventanas de hasta 30 años y avisa, con un enlace, de las propuestas
  sin decidir anteriores a la ventana; una ventana no válida se indica junto a las fechas. / "Possible
  transfers" accepts windows of up to 30 years and warns, with a link, about undecided proposals
  before the window; an invalid window is shown next to the dates.
- La vista previa de una importación avisa de las compras y ventas que pagará la cuenta de
  liquidación, con un enlace a sus cargos internos. / The import preview warns about the buys and
  sells the settlement account will pay, with a link to their internal charges.

- Dos compras iguales de un fondo, cada una con su cargo del banco del mismo día, se proponen solas
  en vez de quedar ambiguas; las ambiguas se agrupan por movimiento y las operaciones muestran sus
  participaciones. / Two equal buys of a fund, each with its bank charge on the same day, are proposed
  instead of left ambiguous; ambiguous rows are grouped by movement and operations show their units.
- La rentabilidad de una cuenta muestra también el último mes, los últimos 6 meses, los últimos 5
  años y desde el inicio, con las mismas fechas que el gráfico. / An account's returns also show the
  last month, 6 months, 5 years and since the start, with the same dates as the chart.
- Las pruebas de GitHub Actions se lanzan a mano. / GitHub Actions checks run by hand.

### Fixed
- Elegir «Ninguna» como cuenta de liquidación (o vaciar los últimos dígitos y las fechas de una
  cuenta) no tenía efecto. Ahora se guarda; si hay cargos del banco emparejados como duplicados que
  dependen de esa cuenta, Caudal pide deshacerlos antes. / Choosing "None" as settlement account
  (or clearing an account's last digits and dates) had no effect. It is now saved; if bank charges
  matched as duplicates depend on that account, Caudal asks to undo them first.

## [0.1.0.dev6] - 2026-12-22

### Added
- Bienes (vivienda, vehículo, otros) con valoración por índice oficial (INE, Eurostat, FHFA;
  descarga desactivada por defecto), tabla de depreciación de Hacienda, tasa fija o valoraciones
  a mano; patrimonio neto = valor financiero + bienes − deudas (migración 0011). / Assets (home,
  vehicle, other) valued by official index (INE, Eurostat, FHFA; download off by default), the
  Spanish tax depreciation table, a fixed rate or manual valuations; net worth = financial value +
  assets − debts (migration 0011).
- Préstamos e hipotecas: sistemas francés, alemán, americano (bullet) y estadounidenses de tipo
  fijo y ajustable (ARM con límites); tipo fijo, variable y mixto con revisiones, suelos y techos; carencias, amortizaciones anticipadas
  (reducir cuota o plazo) y novaciones; cuadro de amortización exportable; vista previa antes de
  guardar; enlace de las cuotas con los cargos importados, que separa capital, intereses y
  comisiones; cuotas y vencimientos de depósitos en la previsión; tres sensores nuevos. / Loans
  and mortgages: French, German, bullet and US fixed-rate and adjustable (ARM with caps) systems;
  fixed, variable and mixed rates with reviews, floors and caps; grace periods, early repayments (lower payment or
  term) and novations; exportable schedule; preview before saving; linking payments to imported
  charges, splitting principal, interest and fees; payments and deposit maturities in the
  forecast; three new sensors.
- Traspasos entre fondos de una salida a varias entradas (y de varias a una), al importar y sobre
  lo ya importado: reparto del coste FIFO conservando las fechas de compra, propuestas exactas y
  «dudosas» que se confirman expresamente, y composición a mano. / Fund-to-fund transfers from one
  out to several ins (and many to one), at import and on already-imported data: FIFO cost split
  keeping purchase dates, exact and "doubtful" proposals confirmed explicitly, and manual
  composition.
- Cargos en otra divisa para compras de fondos, como candidatos dudosos. / Charges in another
  currency for fund purchases, as doubtful candidates.
- Al probar una regla de categoría: desglose de coincidencias y aviso si la regla no está
  guardada. / When testing a category rule: a breakdown of matches and a warning if the rule is
  not saved.

### Changed
- Los lotes recibidos por traspaso se insertan en la cola FIFO por fecha de compra. / Lots
  received by transfer are inserted in the FIFO queue by purchase date.
- Plazo por defecto para emparejar traspasos de valores: 10 días en perfiles nuevos. / Default
  window to pair security transfers: 10 days in new profiles.
- Los movimientos se guardan en el orden de las filas del fichero. / Movements are stored in file
  row order.

### Fixed
- Sin tipo de cambio, el resumen y las cuentas ya no dan error 500: se avisa de la divisa que
  falta. Se descargan los tipos de las divisas de los movimientos, bienes y préstamos, y se
  completan las fechas anteriores. / Without an exchange rate, the summary and accounts no longer
  fail with 500: the missing currency is reported. Rates are downloaded for movement, asset and
  loan currencies, and earlier dates are backfilled.
- Un instrumento nuevo se propone con la divisa de la fila. / A new instrument is proposed with
  the row's currency.
- Se reconocen los .xlsx que guardan «[Content_Types].xml» al final. / .xlsx files that store
  "[Content_Types].xml" at the end are recognised.
- El asistente de perfiles combina las cabeceras de dos filas. / The profile wizard combines
  two-row headers.
- La ayuda de reglas decía que se ignoran las tildes; las reglas las distinguen. / The rules help
  said accents are ignored; rules distinguish them.

## [0.1.0.dev5] - 2026-12-22

### Fixed
- Tras aceptar o elegir un traspaso en el resumen de la importación, la página sigue en
  «Resumen» en lugar de saltar a «Fichero». / After accepting or choosing a transfer in the
  import summary, the page stays on "Summary" instead of jumping to "File".

## [0.1.0.dev4] - 2026-12-22

### Added
- Edición del fichero en la vista previa de la importación (pestaña «Fichero», migración 0010):
  editar celdas, copiar, pegar, borrar, insertar y añadir filas, buscar y reemplazar, deshacer y
  rehacer; revalidación con el mismo perfil que muestra los errores corregidos, los que siguen y los
  nuevos; marca «editada» en los movimientos. / Editing the file in the import preview ("File"
  tab, migration 0010): edit cells, copy, paste, delete, insert and add rows, find and replace,
  undo and redo; revalidation with the same profile showing fixed, remaining and new errors; an
  "edited" mark on movements.
- Reimportar el fichero original tras corregirlo no duplica las filas corregidas (huellas de las
  filas originales, que se borran al revertir el lote). / Re-importing the original file after
  correcting it does not duplicate the corrected rows (fingerprints of the original rows, removed
  when the batch is rolled back).

### Changed
- SQLite con `secure_delete` activado; el WAL se trunca tras confirmar, descartar o caducar una
  importación con edición. / SQLite with `secure_delete` on; the WAL is truncated after confirming,
  discarding or expiring an import with edits.

### Fixed
- Los errores de la vista previa y de la pantalla de perfiles indicaban una fila y una hoja de más.
  / Preview and profile-screen errors showed a row and a sheet one too high.

## [0.1.0.dev3] - 2026-12-22

### Added
- Informes de ingresos y gastos por categoría (reparto, evolución con media de 3 meses,
  comparativa, flujo, mapa de calor y contrapartes), con enlace a los movimientos y exportación
  CSV/XLSX. / Income and expense reports by category (breakdown, trend with a 3-month average,
  comparison, flow, heatmap and counterparties), linked to their movements, with CSV/XLSX export.
- Previsión de ingresos y gastos (migración 0009: los gastos previstos pasan a partidas con
  sentido), partidas recurrentes propuestas, escenarios conservador, previsto y estimado, y
  previsto frente a real. / Income and expense forecast (migration 0009: planned expenses become
  items with a direction), proposed recurring items, conservative, planned and estimated scenarios,
  and planned against actual.
- Vistas de patrimonio por tipo, tasa de ahorro, gastos fijos frente a variables y calendario de
  60 días. / Net worth by type, savings rate, fixed against variable expenses and a 60-day calendar.

### Changed
- Los gastos previstos pasan a ser partidas previstas de ingreso o de gasto (migración 0009); las
  existentes se conservan como gastos y se comparan con lo real desde el día de la migración. El
  `downgrade` de 0009 solo devuelve las partidas de gasto sin meses concretos. / Planned expenses
  become planned income or expense items (migration 0009); existing ones are kept as expenses and
  compared with actuals from the migration day. Downgrading 0009 only restores expense items
  without specific months.
- La proyección de ahorro usa el ahorro mensual del escenario estimado (neto previsto de los
  próximos 12 meses más la media de lo no previsto) en lugar de la media simple. / The savings
  projection uses the estimated scenario's monthly savings (planned net for the next 12 months
  plus the mean of unplanned movements) instead of a plain average.
- `/planned-expenses` y `/liquidity` redirigen (308) a «Previsión»; en la exportación completa,
  `planned_expense.csv` pasa a `planned_item.csv`. / `/planned-expenses` and `/liquidity` redirect
  (308) to "Forecast"; in the full export, `planned_expense.csv` becomes `planned_item.csv`.

### Removed
- Las rutas `POST /planned-expenses*` (ahora 404); las partidas se gestionan en `/forecast/items`.
  / The `POST /planned-expenses*` routes (now 404); items are managed under `/forecast/items`.

## [0.1.0.dev2] y anteriores / and earlier

### Fixed
- En el móvil, el menú se abre bajo la barra superior fija esté donde esté la página, y se cierra
  con Escape. / On mobile, the menu opens under the sticky top bar wherever the page is scrolled,
  and closes with Escape.
- Add-on de Home Assistant: permisos del punto de entrada fijados en la imagen y perfil AppArmor
  que permite las lecturas y niega la escritura de programas y la ejecución de lo escribible. /
  Home Assistant add-on: entry point modes set in the image and an AppArmor profile that allows
  reads and denies writing program trees and executing anything writable.
- Los nombres de los titulares ya no se salen de su recuadro en la ficha de la cuenta. / Holder
  names no longer overflow their box on the account page.

### Added
- Detección de traspasos entre cuentas y de cargos de compras de fondos al importar, sin reglas de
  tipo y siempre como propuesta; pantalla «Posibles traspasos» para revisar lo ya importado
  (aplicar, descartar, deshacer; migración 0008). / Detection of transfers between accounts and of
  fund-purchase charges on import, without type rules and always as a proposal; "Possible
  transfers" screen to review what is already imported (apply, dismiss, undo; migration 0008).
- Ficha del instrumento con evolución de la inversión, rentabilidad por periodo, plusvalía latente
  y variación del precio a 1 mes, 6 meses, el año y 1 año. / Instrument page with the evolution of
  the holding, returns by period, unrealised gain and price change over 1 month, 6 months, the year
  and 1 year.
- Sensor MQTT «Alerta de precio» (`binary_sensor`, desactivado por defecto) que avisa de una
  subida o bajada grande del último precio válido de un instrumento, con umbrales de subida y
  bajada elegibles (0 la desactiva; por defecto 5 %); solo publica el recuento, el sentido y el
  porcentaje entero. / MQTT "Price alert" sensor (`binary_sensor`, off by default) that warns of a
  large rise or fall in an instrument's latest valid price, with selectable rise and fall
  thresholds (0 turns it off; default 5%); it only publishes the count, the direction and the
  whole percentage.
- Ajustes más claros: desplegables de divisa, zona horaria y país por defecto (que rellena las
  entidades nuevas), valores por defecto visibles, ayuda «?» en cada campo, aviso al guardar y
  tolerancias de conciliación descritas con su unidad, ya aplicadas a la conciliación anticipada.
  / Clearer settings: drop-downs for currency, time zone and default country (which prefills new
  institutions), visible defaults, a "?" help on every field, a saved notice and reconciliation
  tolerances described with their unit, now applied to early reconciliation.
- Menú con grupos plegables; formularios de alta tras los botones «Nuevo…». / Collapsible menu
  groups; create forms behind "New…" buttons.
- Asistente de perfiles: ayuda por campo, orden de las filas, saldo de apertura y detección del
  separador y la codificación de los CSV. / Profile wizard: help per field, row order, opening
  balance and detection of the CSV delimiter and encoding.
- Importación: avisos legibles y agrupados, y opción de mover el saldo de apertura al importar un
  extracto anterior a otro ya importado (se deshace al revertir). / Import: readable, grouped
  warnings, and an option to move the opening balance when importing a statement older than one
  already imported (undone on rollback).
- Concepto de los movimientos de hasta 500 caracteres (migración 0007). / Movement descriptions of
  up to 500 characters (migration 0007).
- Fase 6: endurecimiento, pruebas extremo a extremo y documentación. Recorridos con Playwright de
  la carga inicial, el ritual mensual y la revisión de gastos, en modo independiente y en Ingress
  (proxy simulado), con `admin`, `viewer` y `guest`, que cuadran con el oráculo de la demo. ASVS
  nivel 2 cerrado: casilla «mostrar contraseña», avisos de cambio o restablecimiento de
  contraseña, CLI `python -m app.cli reset-password` y `revoke-sessions` (nunca como root),
  JSON como adjunto, rotación de `secret.key` documentada. Arranque con códigos cerrados para una
  base dañada (`E_DB_CORRUPT`) o una migración fallida (`E_DB_MIGRATION`). Tests de despliegue
  (compose endurecido) y de copia en caliente y restauración con resumen idéntico. Flujo de
  publicación solo por etiqueta, multiarquitectura, con Trivy antes de etiquetar, SBOM CycloneDX
  y `SHA256SUMS`; imágenes privadas, y firma y procedencia solo cuando el repositorio sea
  público. Herramientas del CI fijadas por hash, Dependabot con espera de 7 días y análisis
  nocturno. Paquete de add-on local para probar en Home Assistant sin registro. Manual de usuario
  es/en y `docs/OPERATIONS.md`, `docs/BACKUP.md` y `docs/RELEASE.md`. La «Primeros pasos» marca
  cada paso según los datos reales. Revisión de precios: aceptar de una vez una racha retenida.
  Pendiente: la etiqueta 1.0, tras las pruebas del mantenedor en Home Assistant. / Phase 6:
  hardening, end-to-end tests and documentation. Playwright journeys of the first load, the
  monthly ritual and the expense review, in standalone and Ingress mode (simulated proxy), with
  `admin`, `viewer` and `guest`, matching the demo oracle. ASVS level 2 closed: show-password
  control, password change or reset notices, `python -m app.cli reset-password` and
  `revoke-sessions` (never as root), JSON as attachment, documented `secret.key` rotation.
  Startup with closed codes for a damaged database (`E_DB_CORRUPT`) or a failed migration
  (`E_DB_MIGRATION`). Deployment tests (hardened compose) and hot backup and restore with an
  identical summary. Tag-only, multi-arch release workflow with Trivy before tagging, CycloneDX
  SBOMs and `SHA256SUMS`; private images, and signing and provenance only once the repository is
  public. Hash-pinned CI tools, Dependabot with a 7-day cooldown and a nightly scan. Local add-on
  bundle to test on Home Assistant without a registry. User manual in es/en and
  `docs/OPERATIONS.md`, `docs/BACKUP.md` and `docs/RELEASE.md`. "First steps" marks each step from
  the real data. Price review: accept a held run at once. Pending: the 1.0 tag, after the
  maintainer's tests on Home Assistant.
- Fase 5: interfaz web, API HTTP, autenticación, add-on de Home Assistant, imagen Docker, MQTT e
  idiomas. FastAPI con dos modos: Ingress (solo el proxy del Supervisor, niveles `admin`, `viewer`
  y `guest` con la opción `admins`, avisos persistentes de promoción) e independiente (usuarios
  locales con argon2id y pimienta, token de primer arranque, retardos por cuenta+IP, por IP y por
  cuenta sin bloqueo permanente, sesiones con caducidad, reautenticación, modos TLS `off`,
  `proxy`, `cert` y `self-signed` con TLS 1.2 como mínimo). Una capa externa única para Host,
  cabeceras de seguridad exactas, CSP estricta con nonce, límites de cuerpo y errores genéricos;
  CSRF en toda ruta no segura; cada ruta declara su nivel y una matriz de tests lo comprueba en
  los dos modos; las denegaciones se registran sin datos personales. Pantallas de SPEC §10
  (Jinja2, HTMX, Alpine CSP y Chart.js vendorizados con SRI), catálogos es/en completos, tests de
  navegador con Playwright y axe-core sin infracciones graves. Add-on con copia de seguridad en
  caliente, perfil AppArmor y hooks sin root; imagen independiente sin root y de solo lectura;
  sensores MQTT desactivados por defecto que coinciden con el resumen. Caché diaria de valores
  (SPEC 5.9) con invalidación desde la fecha afectada: el resumen sin caché de resultados pasa de
  unos 7 s a 0,34 s (p95) en la demo grande. El CI reparte los tests rápidos en dos trabajos y
  añade la imagen (hadolint, Trivy). Quedan para el mantenedor los criterios manuales 1, 4d y 6
  en HA OS (`docs/addon-checklist.es.md`). / Phase 5: web interface, HTTP API, authentication,
  Home Assistant add-on, Docker image, MQTT and languages. FastAPI in two modes: Ingress (only the
  Supervisor proxy, `admin`, `viewer` and `guest` levels with the `admins` option, persistent
  promotion notices) and standalone (local users with peppered argon2id, first-start token,
  per account+IP, per IP and per account delays without permanent lockout, expiring sessions,
  reauthentication, TLS modes `off`, `proxy`, `cert` and `self-signed` with TLS 1.2 minimum). One
  outer layer for Host checks, exact security headers, strict nonce CSP, body limits and generic
  errors; CSRF on every unsafe route; every route declares its level and a matrix test checks it
  in both modes; denials are logged without personal data. SPEC §10 screens (vendored Jinja2,
  HTMX, Alpine CSP and Chart.js with SRI), complete es/en catalogs, Playwright browser tests and
  axe-core with no serious violations. Add-on with hot backup, AppArmor profile and rootless
  hooks; standalone image without root and read-only; MQTT sensors off by default that match the
  summary. Daily value cache (SPEC 5.9) invalidated from the affected date: the summary without
  its result cache goes from about 7 s to 0.34 s (p95) on the large demo. CI splits the fast tests
  into two jobs and adds the image (hadolint, Trivy). Manual criteria 1, 4d and 6 on HA OS remain
  for the maintainer (`docs/addon-checklist.es.md`).
- Fase 4b: ingresos, gastos y ahorro (`app/cashflow`, sin rutas HTTP: la API es de la fase 5).
  Migración `0005` (`category` con el conjunto inicial es/en, `category_rule`, columnas de categoría
  en `movement`, `account.track_cashflow`, `planned_expense.category_id`); cuentas tipo
  `credit_card` (decisión 28); reglas literales (`equals`, `starts_with`, `contains`) que nunca
  tocan una categoría manual; cálculo puro de ingresos, gastos y ahorro por mes, medias móviles,
  comparaciones, puente de patrimonio ΔV = S + R + X exacto y proyección con aviso fijo de
  simulación; servicios `Categories` (árbol, reglas, asignación manual, aplicación masiva con
  vista previa y huella `E_BULK_STALE`) y `CashflowService`; la vista previa de importación
  propone una categoría por fila (reglas o decisión del usuario), con totales por categoría y
  divisa, y la confirmación se rechaza con `E_PREVIEW_STALE` si las reglas cambiaron desde que se
  vio; demo con tarjeta de crédito, reglas de ejemplo y oráculo mensual independiente. Los
  criterios 8 y 9 (rutas, roles HTTP, tarea de fondo, textos del panel) se cubren a nivel de
  servicio y se completan en la fase 5. Revisión de seguridad y del revisor: aplicación masiva y
  anulaciones lineales (20 000 anulaciones < 2 s), valores de regla sin caracteres de control ni
  IBAN, límites de `reorder_rules`, nombre y `months`, la categoría se borra si el movimiento deja
  de ser categorizable, un gasto previsto sin tipo de cambio ya no rompe el mes
  (`W_PLANNED_FX_MISSING`), suma del puente en contexto exacto, capa `app/cashflow` separada del
  importador con `app/core/roles.py` y `app/db/clock.py`. / Phase 4b: income, expenses and savings
  (`app/cashflow`, no HTTP routes: the API is phase 5). Migration `0005` (`category` with the
  initial es/en set, `category_rule`, category columns on `movement`, `account.track_cashflow`,
  `planned_expense.category_id`); `credit_card` accounts (decision 28); literal rules (`equals`,
  `starts_with`, `contains`) that never touch a manual category; pure calculation of income,
  expenses and savings by month, rolling averages, comparisons, the exact wealth bridge
  ΔV = S + R + X and a projection with a fixed simulation notice; `Categories` service (tree,
  rules, manual assignment, bulk apply with preview and `E_BULK_STALE` fingerprint) and
  `CashflowService`; the import preview proposes a category per row (rules or the user's choice)
  with totals per category and currency, and the commit is refused with `E_PREVIEW_STALE` if the
  rules changed since the user looked; demo with a credit card, example rules and an independent
  monthly oracle. Criteria 8 and 9 (routes, HTTP roles, background job, panel texts) are covered
  at service level and completed in phase 5. Security and reviewer fixes: linear overrides and
  bulk apply (20 000 overrides < 2 s), rule values without control characters or IBANs, bounds on
  `reorder_rules`, names and `months`, the category is cleared when a movement stops being
  categorizable, a planned expense without an exchange rate no longer breaks the month
  (`W_PLANNED_FX_MISSING`), the bridge total is summed in the exact context, and `app/cashflow`
  is a layer apart from the importer with `app/core/roles.py` and `app/db/clock.py`.
- Fase 4: posiciones y conciliación (`app/imports/reconciliation.py`, sin rutas HTTP: la API es de
  la fase 5). Servicio `Reconciler` (`report`, `overview`, `adjust`, `review`, `use_as_opening`,
  `estimated_cost_movements`) con códigos de error cerrados, solo para el administrador, todo o
  nada y con auditoría de ids y recuentos; instantáneas de saldo de los extractos de caja (una por
  lote, borradas al revertirlo); conciliación anticipada en la vista previa (`PreviewReconciliation`
  y `CashBalanceCheck`); posición de apertura por la diferencia declarado − calculado al cierre de
  f₀ (el informe concilia después, también con movimientos de ese día), con aviso permanente
  `W_OPENING_COST_ESTIMATED`; migración `0004` (`reconciliation_kind`, `reconciliation_snapshot_id`,
  `cost_estimated`, índice único parcial `ux_movement_opening`); `BEGIN IMMEDIATE` en las
  transacciones de escritura, con guardas contra sesiones de escritura anidadas y escrituras desde
  sesiones de lectura; ampliaciones de la demo (extractos con saldo, posiciones en varias fechas y
  oráculo de carga inicial). Correcciones de seguridad y revisión: carrera en `use_as_opening` y
  `adjust` (TOCTOU), cuentas de liquidación, procedencia de los movimientos y reversión de lotes
  (`E_BATCH_HAS_RECONCILIATION`), marcas como columnas no editables (`E_RECONCILIATION_LOCKED`,
  también la divisa), un error de saldo en una fila `ignore` ya no se pierde, y la demo no cuenta
  doble. / Phase 4: positions and reconciliation (`app/imports/reconciliation.py`, no HTTP routes:
  the API is phase 5). `Reconciler` service (`report`, `overview`, `adjust`, `review`,
  `use_as_opening`, `estimated_cost_movements`) with closed error codes, admin only, all or nothing
  and audited with ids and counts; balance snapshots of cash statements (one per batch, deleted on
  rollback); anticipated reconciliation in the preview (`PreviewReconciliation`,
  `CashBalanceCheck`); opening position by the declared − computed delta at the close of f₀ (the
  report reconciles afterwards, same-day movements included) with the permanent
  `W_OPENING_COST_ESTIMATED` warning; migration `0004` (`reconciliation_kind`,
  `reconciliation_snapshot_id`, `cost_estimated`, partial unique index `ux_movement_opening`);
  `BEGIN IMMEDIATE` on write transactions with guards against nested write sessions and writes from
  read sessions; demo additions (statements with balance, positions at several dates, initial-load
  oracle). Security and review fixes: TOCTOU race in `use_as_opening` and `adjust`, settlement
  accounts, movement provenance and batch rollback (`E_BATCH_HAS_RECONCILIATION`), markers as
  non-editable columns (`E_RECONCILIATION_LOCKED`, currency included), a balance error on an
  `ignore` row is no longer lost, and the demo no longer double counts.
- Fase 3: importación (`app/imports`). Importador por perfiles YAML declarativos con los cuatro
  `kind` (`transactions`, `positions`, `cash`, `prices`): lectores de CSV, XLS, XLSX y tablas HTML
  guardadas como `.xls` (tipo detectado por contenido, límites de tamaño, filas, columnas y
  descompresión, `defusedxml`, sin fórmulas ni scripts) que corren en un proceso hijo con límites
  de CPU y memoria (`sandbox`); perfiles con `yaml.safe_load` y validación estricta; extracción de
  tablas e interpretación de filas (signos, fechas, números, reglas de tipo, saldos, traspasos
  emparejados); servicio con vista previa, decisiones, confirmación ligada a la huella del fichero,
  reimportación idempotente por `dedupe` y reversión (también de los precios sustituidos);
  alta manual de movimientos con las validaciones de SPEC 4.3; asistente de mapeo que reconstruye
  el mismo YAML canónico; catálogo de perfiles comunitarios (`profiles/community/`) con su CI y
  perfiles añadidos o importados siempre sin verificar hasta una prueba con un fichero; importador
  opcional de Portfolio Performance 0.91.0 (formato 70) con su XML de demostración; tipo de
  movimiento `split` (desdoblamiento y contrasplit: unidades × proporción, coste y fechas
  intactos) y migración `0003` (`movement.split_from/split_to`, `import_batch.state`,
  `price_replaced`); revisión de precios que reescala la referencia con los desdoblamientos y
  marca los conflictos; fuzzing con `hypothesis` de cada lector y del cargador de perfiles, con
  medida de memoria; dependencias nuevas: `pyyaml`, `defusedxml` y `xlrd`. Correcciones de la
  revisión independiente: revertir restaura los precios que el lote sustituyó (en cualquier orden),
  un saldo inicial propuesto no se duplica en una cuenta con movimientos (`W_OPENING_SKIPPED`),
  Portfolio Performance aplica las reglas de precios de los perfiles y borra al revertir las
  cuentas que creó, una sola proporción de `split` para el motor y la revisión de precios. /
  Phase 3: import. Declarative YAML profile importer with the four kinds; CSV, XLS, XLSX and
  HTML-table readers (content-sniffed, size, row, column and decompression limits, `defusedxml`,
  no formulas or scripts) run in a resource-limited child process; strict `yaml.safe_load` profile
  loading; table extraction and row interpretation; a service with preview, decisions, confirmation
  bound to the file hash, idempotent re-import and rollback (which also restores replaced prices);
  manual entry with the SPEC 4.3 checks; a mapping assistant that rebuilds the same canonical YAML;
  a community profile catalog with its CI, where added or imported profiles stay unverified until
  a trial on a file; the optional Portfolio Performance 0.91.0 importer (format 70) with its demo
  XML; the `split` movement type (split and reverse split) and migration `0003`; price review that
  rescales its reference by splits and flags conflicts; `hypothesis` fuzzing of every reader and
  the profile loader with a memory check; new dependencies `pyyaml`, `defusedxml` and `xlrd`.
  Independent-review fixes: rollback restores the prices a batch replaced (in any order), a proposed
  opening balance is not duplicated on an account with movements (`W_OPENING_SKIPPED`), Portfolio
  Performance follows the profile price rules and removes the accounts it created on rollback, and
  one shared `split` proportion for the engine and the price review.
- Demo de la fase 3 (`demo/`): formatos inventados para cada capacidad del criterio 1 de la fase 3:
  CSV con cabecera localizada, CSV sin cabecera con indicador C/D, tabla HTML por bloques, XLSX con
  dos filas fusionadas, XLSX de posiciones con una hoja por cuenta, y un XLS binario BIFF8 escrito a
  mano (`demo/binfmt.py`, sin dependencias) con precios por bloques; siete perfiles en esquema v1
  (`kind` `prices` incluido); contraparte y conceptos de caja para las reglas de categorización;
  desdoblamiento 1:10 y contrasplit 10:1 en el libro; expedientes de importación esperados en
  `expected/imports/`; modo `--large` (10 000 filas); tabla de capacidades en `demo/README.md`
  comprobada por tests. / Phase 3 demo: invented formats covering every capability of criterion 1
  (localized-header CSV, headerless C/D CSV, block HTML table, two-row merged XLSX, one-sheet-per-account
  positions XLSX, hand-written BIFF8 XLS with per-instrument blocks); seven v1 profiles (`prices`
  included); counterparty and cash concepts for categorization rules; a 1:10 split and a 10:1 reverse
  split in the book; expected import results in `expected/imports/`; `--large` mode (10 000 rows);
  capability table in `demo/README.md` checked by tests.
- Fase 2: descarga de precios y tipos de cambio (`app/prices`): `GuardedHttpClient` como única
  salida de red (lista blanca de hosts en código, sin redirecciones, 15 s, 5 MiB, reintentos,
  sin cookies, `User-Agent` genérico, clave de API redactada en logs y excepciones); proveedores
  `ecb` (activo por defecto), `yahoo` (no oficial, con «entiendo») y `eodhd` (API oficial con la
  clave del usuario) en un registro estático; claves en `/data/provider_keys.json` (`0600`);
  resolución y confirmación de fuentes, respaldo explícito, una petición por instrumento,
  proveedor y día con presupuesto diario, desactivación ante 401/403, `needs_review` por saltos
  de más del 25 %; CSV de precios de formato fijo con vista previa y reversión; tarea diaria con
  APScheduler; migración `0002`; reglas semgrep `http-only-in-prices`, `no-dynamic-provider` y
  `no-secret-log`; evaluación de proveedores de fondos con una muestra pública de 60 ISIN
  (`docs/providers/`) y script de cobertura. Una fuente solo se confirma con un candidato
  reciente en la divisa del instrumento; aviso de cuota (402/429) que detiene el proveedor ese día;
  presupuesto diario configurable por debajo del máximo; Yahoo también para fondos y modo
  «solo a mano»; recarga del histórico tras cambiar el símbolo o revertir un CSV; autor real en
  `audit_log`. / Phase 2: price and FX download with a guarded HTTP client, static provider
  registry, API key store, daily job and fixed-format price CSV; sources are confirmed only from
  a recent candidate in the instrument's currency; quota answers stop a provider for the day;
  configurable lower daily budget; Yahoo for funds and a manual-only mode.
- Demo: un ETC y una acción con ticker `QZ` en el escenario solo de libro. / Demo: an ETC and a
  stock with invented `QZ` tickers in the ledger-only scenario.
- Estructura inicial del repositorio, instrucciones para agentes y documentos de la fase 0.
- Fase 0: especificación completa (`docs/SPEC.md`), esquema de perfiles de importación v1
  (`docs/IMPORT_PROFILES.md`), modelo de amenazas con STRIDE y ASVS 4.0.3 nivel 2
  (`docs/THREAT_MODEL.md`) y registro de decisiones.
- Generador determinista de datos de demostración inventados (`demo/generate.py`) con perfiles
  de ejemplo.
- Fase 1: tipos comunes, analizador estricto de números y tipo `DecimalText`; modelos y
  migración Alembic reversible del esquema de la fase 1 con comprobación de integridad y versión
  al arrancar; `audit_log` en cada cambio de datos sin valores; preparación de `/data` con
  permisos `0600`/`0700`; logs JSON sin datos personales ni importes.
- Fase 1: motor de cálculo puro (`app/core/calc`): bolsas y piernas, coste FIFO con traspasos,
  valor diario, TWR, XIRR, ingresos, comisiones e impuestos, conciliación, carga inicial desde
  posiciones y filas de caché; ejemplos de SPEC, propiedades con hypothesis y acuerdo con el
  oráculo independiente con varias semillas.
- CI con acciones fijadas por SHA: ruff, mypy estricto, pytest con cobertura, bandit, semgrep
  (reglas propias y del registro), pip-audit, gitleaks, zizmor y actionlint; configuración de
  gitleaks con reglas de IBAN y DNI/NIE.
- Demo: libro canónico inventado (`ledger/demo-ledger.json`), oráculo independiente
  (`demo/reference.py` → `expected/oracle.json`, sin importar `app/`) y pruebas de reproducibilidad
  (`tests/demo`). / Demo: invented canonical ledger, independent oracle and reproducibility tests.
- Demo: escenario solo de libro, con semilla, para cubrir casos del modelo que los ficheros no
  ejercitan (cuenta sin caja, liquidación, tránsitos, comisiones y ajustes en participaciones,
  entrada sin pareja, instrumento en dólares). El oráculo sigue SPEC 5.6 (Newton y después
  bisección) y se comprueba contra el motor. / Demo: ledger-only seeded scenario covering cases the
  bank files do not reach; the oracle follows SPEC 5.6 (Newton, then bisection) and is checked
  against the engine.
- Decisiones del mantenedor aplicadas a la especificación: control de ingresos y gastos con
  estadísticas de ahorro (fase 4b), obtención automática diaria de precios de fondos, ETF, ETC y
  acciones con proveedores enchufables, niveles `admin`/`viewer`/`guest` con usuarios de Home
  Assistant, importador de Portfolio Performance opcional, `kind: prices` en los perfiles y
  catálogo de perfiles comunitarios. Administradores iniciales de Caudal en la opción `admins`
  del add-on; sin modo HTTP en la red local.

### Changed
- `CLAUDE.md`: qué se envía a los proveedores de precios y catálogo de perfiles comunitarios.
- `CONTRIBUTING.md`: se aceptan perfiles comunitarios de entidades reales, siempre con muestra
  inventada.
- `.gitignore`: `demo/output/` se regenera y no se versiona; ningún fichero de datos de la demo
  queda exceptuado.

### Fixed
- Portada: la XIRR del día, del mes y del año ya no se calcula (solo desde el inicio); flujos del
  mismo día o con valor actual neto nulo ya no dan ≈ +99 999 %; TWR del día exactamente 0 sin
  cambios. / Summary: no XIRR for day, month and year (only since inception); same-day flows or an
  identically zero NPV no longer give ≈ +99,999 %; a day without change has a TWR of exactly 0.
- Motor: el historial de lotes FIFO ya no copia todos los lotes vivos en cada movimiento (unos
  8,8 millones de copias en la demo grande); totales acumulados exactos. / Engine: the FIFO lot
  history no longer copies every live lot at each movement (about 8.8 million copies on the large
  demo); exact running totals.
- Catálogos: la extracción ya incluía solo `N_`; ahora extrae `_()` y `gettext`. / Catalogs:
  extraction only took `N_`; it now extracts `_()` and `gettext`.
- Motor: un ciclo de traspasos emparejados de valores del mismo día (cada `transfer_in` espera a la
  salida de la otra cuenta) ya no deja `E_NEGATIVE_UNITS` cuando otro orden era válido: se elige,
  entre los bloqueados, uno cuya cuenta puede ejecutar el resto del día sin él (fallaba también en
  `main`). / Engine: a same-day cycle of paired securities transfers (each `transfer_in` waiting
  for the other account's outgoing leg) no longer ends in `E_NEGATIVE_UNITS` when another order was
  valid: among the blocked ones the engine picks one whose account can run the rest of the day
  without it (it also failed on `main`).
