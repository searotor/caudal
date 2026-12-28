# Caudal: user manual

## Why Caudal exists

I am someone obsessed with data and with keeping control of information, and for that reason I have always wanted
to stay in control of my finances. At first (we are almost talking *prehistory* here) I kept notebooks by hand;
then, some years ago, before AI burst onto the scene, I looked for applications that would let me keep some kind of
control, among them the ones the financial institutions themselves offer, or companies that fetch your data
automatically from the institutions you work with, but they had several drawbacks for me. Among those drawbacks were
the cost of the service, usually tied to a subscription; the technological dependence on a service I did not know
how long would keep working; the lack of features that brought investment tracking together with the household
budget; and, above all, the most important thing for me: losing control of my data and not knowing what would be
done with it. For that reason, for several years I kept a spreadsheet workbook that had grown exponentially, with
more and more tabs, charts and functions added over the years. The problem: I still had to load the information by
hand, deal by hand with the statement formats of each institution, and fight with every formula whenever I had to
make a change, for example opening or closing a bank account. Obviously that is not something you do every day, but
it meant spending time on a task that, honestly, took more and more time that I had to take away from other things I
believe matter more in our lives. That is when I discovered Portfolio Performance
(<https://www.portfolio-performance.info/en/>), and I thought that the spreadsheet together with this application
might be the perfect combo. I spent many hours reloading from scratch every statement and all the information about
my investments, but let's not fool ourselves: now I had two tools with data to update regularly, and I still could
not bring everything together into one whole, with a single view of the family; after all, the day-to-day family
finances and family savings affect each other: that is beyond dispute. Not being able to see my finances as a whole
and, above all, the huge amount of work it took to keep the data up to date in both tools meant that, little by
little, I gave up on keeping track of my finances.

What happened next? AI arrived and, thanks to it, the chance to build tools and software at a speed and with
capabilities that are unthinkable for a single person. Overnight I had a whole development team at my disposal,
able to work for me around the clock. That is when Caudal was born, and it is thanks to this possibility that I am
sharing it, so that anyone can use it, enjoy it and even improve it. Caudal brings together in one place what you
own, what you owe, what you earn and what you spend, with as little work as possible and without your data leaving
home.

### Your part: importing the statements

Let's not fool ourselves: the first time you have to put some time into it. You have to create your accounts, choose
the price sources and tell Caudal how to read each institution's file (and yes, each one does it its own way). From
then on, the routine is much more bearable: you download the statements, import them and confirm what Caudal
proposes.

### Caudal takes care of the rest

- **Prices:** it updates them every day from the sources you enable, together with the European Central Bank
  exchange rates. No more looking them up one by one.
- **Categories:** it suggests them for your income and expenses from your rules and from what you have already
  classified, and it also spots the expenses that repeat.
- **Transfers:** it recognises the ones you make between your accounts and between funds, because moving money from
  one place to another is neither an expense nor an income.
- **The big picture:** it works out each month's savings, the return on your investments and how your net worth
  evolves, with your assets, deposits and loans included; in other words, your finances as a whole.
- **Gains and withholding:** it shows your unrealised gains and the ones you have realised each year, using the FIFO
  method (the oldest units are sold first); in transfers between funds, it keeps the cost and the purchase date. It
  also works out the withholding on interest, using the percentage you set for your country, picks up the
  withholding that appears in your movements, and tells the gross amount apart from the net one.
- **Warnings:** when something does not match your institution's data, or needs you to take a look, it tells you.

### You decide

As I said at the beginning, the most important thing for me is not losing control of my data, and Caudal starts
from that idea: it does not connect to your banks or ask for their passwords, and everything is stored on your own
machine. To get prices it only sends what is strictly necessary, such as the identifier of each product; never your
amounts or your accounts.

Nor does it do anything behind your back: before each import it shows you a preview, if you make a mistake you can
undo it and, when a transfer is doubtful, it asks you before pairing it. The last word is always yours.

## What it is and what it is not

Caudal tracks your household's wealth on your own machine: accounts, funds, ETFs, shares, pension plans, deposits,
loans, assets and portfolios from any institution. Data comes in from files you download by hand from your bank or
broker (CSV, XLS, XLSX or a Portfolio Performance XML file), or that you enter by hand.

Caudal does **not** connect to any bank, broker or aggregator, has no telemetry, and downloads nothing except the
prices of the providers you enable and the European Central Bank exchange rates. It is not an adviser: it does not
recommend investments or predict returns. Its projections are simulations with assumptions that you choose.

This manual describes Caudal 1.1.

## How it is made, and disclaimer

Caudal has been written entirely with artificial intelligence (Claude Code, by Anthropic), directed by the maintainer,
who tested it on their own installation and devices but did not review the code. It is provided "as is", without warranty of any kind; you use it at your own risk, and its figures
are not financial, investment, tax or legal advice. See [How Caudal is made](../../../README.en.md#how-caudal-is-made)
and the [Disclaimer](../../../README.en.md#disclaimer).

Also:

- **It is an informational tool.** It helps me understand what is happening with my finances, and I hope it helps
  you too, but it should be clear what it is not: it is not software approved or certified for accounting or tax
  management, and it does not replace your institutions' documents or the advice of a professional.
- **Check the tax figures.** Gains, withholding and the other figures are calculated from the data you import or
  enter; for that reason, they may be incomplete or contain errors. **Before using them in a tax return or to pay
  taxes, always check them against the tax information from your financial institutions and from the tax
  authority.** Each user is responsible for the data they declare and for the use they make of Caudal.

## Where to start

1. Choose how you will run it: as a **Home Assistant add-on** or as a standalone **Docker image**. [Installation](01-installation.md)
   explains both.
2. Read [Users and levels](02-users-and-levels.md) to know who can see and change what.
3. Do the [First load](03-first-load.md): general settings, institutions, holders, accounts, instruments, history,
   prices and reconciliation, in that order.
4. For day-to-day use, follow [Daily use](22-daily-use.md): the monthly routine of importing, reviewing and
   categorising.

## What you can do

- **Set up your structure**: institutions, holders with their ownership percentage, and accounts of any type
  ([First load](03-first-load.md)).
- **Import statements and transactions**: with profiles that you define, with no bank-specific code. A preview is
  mandatory, duplicates are discarded and an import can be reverted ([Importing files](04-importing-files.md),
  [Import profiles](05-import-profiles.md)).
- **Transfers and internal charges**: Caudal proposes pairing the transfers between your accounts and the charges that
  paid for a purchase already recorded. Nothing changes until you accept ([Importing files](04-importing-files.md#possible-transfers)).
- **Reconcile**: it compares your declared positions with the calculated ones and tells you where to look
  ([Reconciliation](06-reconciliation.md)).
- **Value**: daily prices from public providers (each one can be turned off), manual prices or prices from files
  ([Prices and providers](07-prices.md)).
- **Real return**: TWR, XIRR, FIFO cost, and fund-to-fund transfers that keep the cost and the purchase date
  ([First load](03-first-load.md#reviewing-an-instrument)).
- **Income and expenses**: the month, the savings rate, categories and rules, and the reports
  ([Income and expenses](08-income-expenses.md), [Categories and rules](09-categories-rules.md)).
- **Savings and projection**: the bridge that splits the change in wealth into savings, returns and other, and a
  simulated projection ([Savings and projection](10-savings-projection.md)).
- **Budget of the month**: Caudal proposes it from your movements and you decide; with the recurring expenses and the
  advances to justify, the money of others that goes through your accounts ([Automatic budget](25-budget.md)).
- **Liquidity forecast**: planned items, three scenarios and a calendar
  ([Forecast](11-planned-expenses-liquidity.md)).
- **Your own portfolios and reports**: targets, what to do with money to add or take out, and seven reports on what you
  hold. Caudal works out and compares; it does not recommend ([Portfolios and reports](26-portfolios-reports.md)).
- **Assets and net worth**: houses, vehicles and other assets with estimated valuation models, and net worth
  ([Assets, indices and net worth](19-assets-net-worth.md)).
- **Loans and deposits**: amortisation schedules, rate reviews, phased disbursements and payment links; term deposits
  inside an account and an interest screen ([Loans](20-loans.md), [Deposits](21-deposits.md)).
- **Home Assistant sensors** (add-on only, off by default): totals published over MQTT, visible to every Home
  Assistant user ([MQTT sensors](12-mqtt.md)).
- **Export** lists to CSV, XLSX and ODS, and all your data ([Daily use](22-daily-use.md#step-7-export-lists)).
- **Backups**: the Home Assistant ones, a copy of the data folder, or a file encrypted with a password, which also serves
  to move to another installation ([Backup and restore](13-backup-restore.md)).
- **Security and privacy**: what leaves your machine and how uploaded files are protected
  ([Privacy and security](15-privacy-security.md)).

If something does not work, start with [Troubleshooting](16-troubleshooting.md). Common questions are in the
[FAQ](17-faq.md), and the terms are in the [Glossary](18-glossary.md).

## Index

1. [Installation](01-installation.md): Home Assistant add-on (from the add-on repository, or from a local folder),
   Docker with compose, TLS modes, reverse proxy and first start.
2. [Users and levels](02-users-and-levels.md): `admin`, `viewer` and `guest` levels, Home Assistant users, giving
   access in advance, sessions, passwords and recovery.
3. [First load](03-first-load.md): initial configuration in order, from zero to the complete wealth picture, and
   reviewing an instrument.
4. [Importing files](04-importing-files.md): upload, preview, confirmation and reversal, transfers and internal
   charges, and the Possible transfers screen.
5. [Import profiles](05-import-profiles.md): the wizard, the YAML, the community catalog and how to contribute a
   profile.
6. [Reconciliation](06-reconciliation.md): checking declared positions and using an opening position.
7. [Prices and providers](07-prices.md): what is sent to each provider and how to turn them off.
8. [Income and expenses](08-income-expenses.md): what counts, how a month is calculated, the reports and how accepted
   transfers affect it.
9. [Categories and rules](09-categories-rules.md): category tree, literal rules and bulk application.
10. [Savings and projection](10-savings-projection.md): the wealth bridge and the simulated projection.
11. [Forecast of income and expenses](11-planned-expenses-liquidity.md): planned items, scenarios and
    calendar.
12. [MQTT sensors](12-mqtt.md): what is published to Home Assistant and who can see it.
13. [Backup and restore](13-backup-restore.md): Home Assistant backups, Docker volume copies and the
    encrypted copy from the screen.
14. [Updating](14-updating.md): how to update without losing data.
15. [Privacy and security](15-privacy-security.md): what leaves your machine and how data is protected.
16. [Troubleshooting](16-troubleshooting.md): common symptoms and the table of error codes.
17. [Frequently asked questions](17-faq.md).
18. [Glossary](18-glossary.md).
19. [Assets, indices and net worth](19-assets-net-worth.md): assets, valuation models, house price indices and net
    worth. Estimates are not appraisals.
20. [Loans and payment links](20-loans.md): schedules, reviews, events and linked payments.
21. [Deposits and interest](21-deposits.md): term deposits inside an account and what your accounts earn.
22. [Daily use](22-daily-use.md): the monthly routine, step by step: import, review, categorise, reconcile, check the
    results and export.
23. [Illustrated user manual](23-guided-manual.md): from an empty installation to the monthly routine, with a
    screenshot of every step.
24. [Caudal warnings](24-warnings.md): every warning of the interface, what it means and what to do about it.
25. [Automatic budget](25-budget.md): the month budget, recurring expenses and advances to justify.
26. [Portfolios and reports](26-portfolios-reports.md): your own portfolios with targets, money to add or take out, and
    reports.

## Conventions

- Screen names are those of the interface menu in English. In Spanish they appear translated.
- The menus group the screens: **Summary**, **Accounts**, **Portfolios** and **Movements** are at the top; then
  **Budget**, **Wealth**, **Data tools** (import, reconciliation, possible transfers and profiles), **System**
  (institutions, holders, settings, price providers, users, audit log, export, and backup and restore) and **My account**.
- Examples use invented data (fictitious institutions, invented people, funds with `QZ...` ISINs). Any resemblance
  to real data is coincidental.
- Links to repository files point to the main branch.
