# Frequently asked questions

## Does Caudal connect to my bank?

No. Caudal has no connection to banks, brokers or aggregators. Data comes in through files you download yourself
or through entries you type by hand. The only outgoing connections to the Internet are the price providers you
enable and the ECB exchange rates ([Privacy and security](15-privacy-security.md)).

## Do I need Portfolio Performance?

No. It is an optional route for the first load. No Caudal calculation depends on it.

## Does it work without Internet?

Yes. Manual prices, positions files, price CSV files and price profiles need no connection. With no providers
enabled, Caudal warns you about old prices.

## Which file formats can I import?

CSV, XLS (including HTML tables saved as `.xls`), XLSX and, as an optional route, the Portfolio Performance XML. What
the **import profile** defines is what matters: if your institution uses a format that does not fit, you create a new
profile rather than changing the program ([Import profiles](05-import-profiles.md)).

## Why do "duplicate" movements appear in the preview?

Because they are already imported: you uploaded a file that overlaps another one. Caudal marks them as `duplicate` and
does not write them again. If the warning says more than 1% are duplicates, check the profile and the period of the
file.

## Why does my savings rate say "not calculable"?

Because the month has no income (the rate is savings divided by income). The same happens in comparisons when the
reference value is zero ([Income and expenses](08-income-expenses.md)).

## Why do my managed portfolio and its cash account show odd returns on their own?

Because the portfolio is paid from the cash account and its fees are charged there. On their own, the
portfolio does not see its fees and the cash account, almost empty once the money is invested, shows a
large loss even if it only paid a few euros. On the page of either one, **Returns together with the cash
account** measures them together (with every portfolio paid from that account): it is the return of the
money you put in. Cash accounts (current, savings, deposit) show **Interest and fees** in money, what
they earned and what they cost, instead of a percentage.

## Why is the "Other" part of the wealth bridge not zero?

Because there are movements that are neither savings nor returns: internal categories, adjustments, unpaired transfers
or contributions from accounts without cash-flow tracking. Review them; they usually point to an unpaired transfer or a
badly configured account ([Savings and projection](10-savings-projection.md)).

## Why is a transfer between my accounts not proposed?

Each bank books its side with its own date. Caudal proposes the transfer if the entry arrives on the same day as
the exit or up to five days later, comparing the date and the value date of both movements. If the entry appears
before the exit and no value date settles it, it is not proposed, but you can pair them by hand in **Movements**:
tick the withdrawal and the contribution and press **Pair the selected movements**. They become a transfer
without changing their dates, and you can undo it in **Possible transfers**. By hand, the entry can be up to 3
days before the exit. If it is not possible, the message says why: type, amount, currency, dates or an income or
expense category set by hand.

## Is the projection a forecast?

No. It is a simulation with a constant saving and a constant return that you choose. The actual return varies and can
be negative. The screen always says so.

## Can I see my data in another application?

Yes, with the full export (a zip with one CSV per table and a JSON file) (`admin` only, with confirmation). Restoring from that export is not
available in 1.0: restoring means restoring the copy of `/data` ([Backup and restore](13-backup-restore.md)).

## Is there two-factor authentication?

No. In Home Assistant, the Home Assistant sign-in protects it; in Docker, the password and the attempt limit do.

## Are the MQTT sensors private?

They are not meant to be. Every Home Assistant user and every broker client can see them. Turn them on only if that is
acceptable to you ([MQTT sensors](12-mqtt.md)).

## Which languages does it have?

Spanish and English. In the add-on, the **Default language** setting in **Settings** applies to everyone, whatever
language Home Assistant uses. In Docker, each user has their own language, set in **Users**.

## Can I have more than one base currency?

Not in 1.0. Each account can have its cash currency and each instrument its own, but amounts are shown in a single base
currency.

## What licence does it have?

Caudal is free software under AGPL-3.0 ([LICENSE](../../../LICENSE)), with an additional permission to combine it
with xlrd, the library that reads `.xls` files ([LICENSE-EXCEPTION.md](../../../LICENSE-EXCEPTION.md)).

## Can I export the lists?

Yes, in CSV, XLSX and ODS:

- **Movements:** exports every row that meets the filters and the search, not only the visible
  page. There is a cap of 100 000 rows.
- **Portfolios, Deposits, Interest, the schedule of a loan and the reports:** each has its own export
  buttons.

In XLSX and ODS the dates and the amounts are real values, so they can be sorted and added up. With
the Spanish language the CSV uses «;» and the decimal comma, as a spreadsheet in Spanish expects.
Texts that start like a formula (`=`, `+`, `-`, `@`) get an apostrophe in front, so the sheet does
not run them. Every export is recorded in the audit log with the format and the number of rows,
never the data.

## Where do I report a bug?

In the project repository, in the issues section. If the bug is a security issue, follow [SECURITY.md](../../../SECURITY.md)
instead of opening a public issue.
