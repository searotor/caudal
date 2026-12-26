# First load

The first load puts your wealth and its history into Caudal. You do it once; afterwards the monthly routine
only adds the new files. The **First steps** screen (`admin` only) lists the steps, marks the ones already
done and links each one to its screen.

The steps go in this order, because each one uses data from the previous one: first the general settings,
then the structure (institutions, holders and accounts), then the instruments and the history, and finally
the prices and the reconciliation.

## Before you start

- Sign in as `admin`. Without that level you cannot create anything or import.
- For each account, collect the statements and transaction files your institution lets you download. If the
  institution offers a recent positions file, even better.
- Decide the base currency of the totals (usually the currency of your main account). Choose it before the
  first load.

## Step 1. General settings

In **Settings**, card **General**:

1. **Base currency**: the currency in which totals, returns and charts are shown. Amounts in other currencies
   are converted with the European Central Bank exchange rates.
2. **Time zone**: used for dates and for the time of the daily price download. Pick the city that matches yours.
3. **Default language**: in the add-on, the language of the interface for everyone. In Docker, the language of the sign-in page; each user then sees the language set for them in **Users**.
4. **Default country**: pre-fills the country of new institutions. You can change it in each one.
5. **Time of the daily price update** and **Days before a price is considered old**. The default values are fine
   to start with.

Press **Save settings**.

If you have interest-bearing accounts or deposits, look also at the card **Taxes withheld at source** (Spain comes
filled in; the rules use the default country) and at the card **Deposits**, with the withholding filled in on new
deposits (see [Deposits and interest](21-deposits.md)).

## Step 2. Institutions

In **System > Institutions** (the **System** menu), add each bank, broker or fund manager:

1. Press **New institution**.
2. Enter the **name** and the **country** (two-letter code).
3. Save. An institution can be archived when it has no more accounts, without losing its history.

Any name works: Caudal has no built-in list of institutions.

## Step 3. Holders

In **System > Holders**, add each person who owns part of the accounts:

1. Press **New holder**.
2. Enter the **name**. It is an alias for the screens and for the Home Assistant sensors.
3. Optional: **Sensor name (optional)**, with lower-case letters, digits and underscores only. It is used only if
   you turn on the MQTT sensors (see [MQTT sensors](12-mqtt.md)).

The ownership percentages are not set here but in each account (next step).

## Step 4. Accounts

In **Accounts**, press **New account** and fill in:

- **Name** and **Institution**.
- **Type**:
  - `Current account` (`current`).
  - `Savings` (`savings`).
  - `Credit card` (`credit_card`).
  - `Term deposit` (`term_deposit`), with its maturity date.
  - `Brokerage` (`brokerage`), for securities.
  - `Fund account` (`fund_account`).
  - `Pension plan` (`pension_plan`).
  - `Managed portfolio` (`managed_portfolio`).
- **Currency** (ISO code, for example `EUR`).
- **Settlement account**: for a securities or fund account, the current account that pays for the buys and
  sales. Leave it empty if the account holds its own cash.
- **Last digits (optional)**: only to tell similar accounts apart.
- **Opened on**: the opening date, if you know it.
- **Counts as liquidity**. Later, when you edit the account, **Counts for income and expenses** appears too: it is
  on for current, savings and credit card accounts; for securities or fund accounts, leave it off.
- **Holders and ownership percentage**: add each holder with their percentage. The percentages of each account
  must add up to exactly 100.0000. With three holders sharing equally: 33.3333, 33.3333 and 33.3334.

An account without holders belongs to the household, but it does not appear in the views by holder.

## Step 5. Instruments

An instrument is a fund, an ETF, a share or another asset that is valued. You can create them in two ways:

- **By hand**: in **Portfolios**, press **New instrument** and enter the **ISIN or ticker**, the **name**, the
  **currency**, the **kind** and the **asset class**. Press **Create instrument**.
- **When importing**: instruments that appear for the first time in a preview are created automatically, with
  their ISIN or ticker, and get automatic pricing. Confirm their price source afterwards (step 8).

If you only want to follow the price of an asset you do not hold, use **Watch the price without holding it**.

## Step 6. Movement history

There are two ways to load movements. You can combine them.

### With files from your institution

1. Create an **import profile** for each file layout. In **Data tools > Profiles**, press **Create a profile from a
   file** (the wizard reads a sample and proposes the columns), or take one from the community **Profile
   catalog** with **Add**.
2. Verify the profile with a file of yours, in **Verify a profile**. An unverified profile cannot be used to
   import (see [Import profiles](05-import-profiles.md)).
3. Import each statement and transaction file of each account, **from the oldest to the most recent**, from
   **Import** (the **Data tools** menu). Files may overlap: repeated movements are discarded, and the preview says so.
4. Review the preview and press **Confirm the import**. The full process is in [Importing files](04-importing-files.md).

### By hand

For single movements, or for an account without files, open **Movements**, press **New movement** and fill in
the date, account, type, amount and, for a securities operation, the instrument, the units and the price. When you
save, the movement goes into the account history. A movement entered by hand can be edited or deleted as long as
it is not linked to a transfer, a deposit or a loan payment.

If the institution does not let you download the full history, continue with step 7.

## Step 7. Opening position

When the history does not reach back to a starting date, use a positions file dated `f₀` (the cut-off date):

1. Create a profile of kind `positions` and import the file. It becomes a snapshot of the account at `f₀`.
2. Open the snapshot in **Reconciliation** and press **Use as the opening position**.

For the accounts **with no movements before `f₀`** only, Caudal creates one adjustment per instrument dated `f₀`,
described as "opening position". If the file carries a cost, Caudal uses it; otherwise it uses the market value
spread over the units and marks the cost as **estimated** (warning `W_OPENING_COST_ESTIMATED`) until you correct it
by editing the movement. The cash difference is recorded as a cash adjustment.

The operation is refused if the account has movements before `f₀` (`E_OPENING_EARLIER_MOVEMENTS`) or if the
account already has an opening (`E_OPENING_EXISTS`).

This step is optional. If your history already reaches the beginning, press **Not needed** in **First steps**.

## Step 8. Prices

Caudal values each position with its price for each day. Prices come from a **public provider** (automatic), from
a **file** you upload, **by hand**, or from the **implicit price** of your purchases and sales.

1. In **System > Price providers**, review the providers. Only the **European Central Bank exchange rates** are on
   after installing. The others (EODHD and Yahoo) are off; if you turn one on, it asks for confirmation and, if it
   requires one, your API key. See [Prices and providers](07-prices.md).
2. In **Portfolios**, open each instrument and, in its prices tab, press **Search the identifier at a provider**.
   Caudal shows the candidates with name, currency and last price.
3. **Confirm** the match only when the name, the currency and the price correspond to your instrument. Without a
   confirmation the source is not used, and nothing is downloaded.
4. Press **Download all prices** in **Portfolios** so you do not have to wait for the daily download.

Gaps the provider does not cover are filled with the prices in your positions files, a price CSV or a price profile,
or with the implicit price of your purchases and sales.

## Reviewing an instrument

To check the result of steps 6 to 8, open **Portfolios** and click an instrument's name (you can also click it in
**Movements**). The page shows the instrument across all your accounts, in the base currency, except the price
change, which is in the instrument's currency.

- **Position**: units, **Value**, **Cost** and **Unrealised gain** (value minus cost). If you hold no units in any
  account, the block says "No open position." and shows no figures. The notices "No price: valued at the last
  operation", "Old price" and "Old exchange rate" explain where the value comes from.
- **Evolution**: a chart of "Value of the instrument compared with the money contributed", with the periods 1M, 6M,
  YTD, 1Y, 5Y and ALL. Without operations it says "No operations." The chart of the price with purchases and sales
  is separate.
- **Returns by period**: for "This year", "Last 12 months" and "Since the beginning", with **Value at start**,
  **Net flows**, **Gain**, **Realised gain**, **Net income**, **TWR** and **XIRR**. The TWR is annualised if the
  period lasts a year or more. The XIRR shows "Not computable" if it has no solution. A period without a starting
  value and without flows shows "—".
- **Price change**: for 1 month, 6 months, this year and 1 year, with the reference price, the last price and its
  date, and the change. It is shown even if you hold no position. "No data" means a price is missing for that
  period. "adjusted for a split" means the change already takes a split into account.

If the instrument is in another currency, the page says so: the value and the returns include the effect of the
exchange rate. If an exchange rate is missing, the value, the chart and the returns cannot be calculated and the
page says so; the price change is still shown.

## Step 9. Reconciliation

Upload a recent positions file for each account and check in **Reconciliation** that everything adds up (see
[Reconciliation](06-reconciliation.md)). If there are differences, review them before you continue: they usually
point to a missing movement, a reversed sign or a price dated differently.

## Step 10. Categories (optional)

To see where money goes and how much you save, create the categories and rules in **Categories and rules** (the
**Budget** menu) and apply them in bulk to the history (see [Categories and rules](09-categories-rules.md)). You can
do it later; it does not affect wealth or return.

## Alternative: Portfolio Performance

If you use Portfolio Performance, you can import its XML file instead of steps 2, 3, 4 and the price history of
step 6. It is an optional route: no Caudal calculation depends on it. Then continue with steps 5, 8, 9 and 10.

## What to check at the end

- On **First steps**, all the required steps show as done.
- In **Reconciliation**, the most recent snapshots are "correct" or reviewed.
- In **Accounts**, the value of each account matches what your institution shows, with the date of the last
  imported file.
- On the **Summary**, there are no warnings about old prices or unmatched transfers that you did not expect.
- Next step: [Daily use](22-daily-use.md), the monthly routine.
