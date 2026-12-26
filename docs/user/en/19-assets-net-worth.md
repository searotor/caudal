# Assets, indices and net worth

The **Wealth** menu brings together what you own (homes, vehicles and other assets) and what you owe (loans), so
you can see your net worth. **Estimated figures are not appraisals**: they are calculated from what you type.
None of this leaves your machine.

## Assets

Under **Wealth > Assets** an administrator records each asset: name, kind (real estate, vehicle or other),
subtype, currency, acquisition date and price, holders with their percentage and the valuation model. The table
shows for each asset its value, associated debt, equity and **LTV** (debt divided by value). If the debt is
higher than the value, a warning appears.

Assets have no return: TWR and XIRR remain those of your investments only.

## Valuation models

Between two of your valuations, Caudal estimates the value with one of these models and always marks it as
**estimated**, with the basis (origin and date), the model and the date of the latest data:

- **Official index** (real estate): the value follows the change of a house price series.
- **Age table** (vehicles): a percentage of the price when new according to the years of use (the Spanish tax
  table is included). You type the reference price.
- **Fixed yearly rate**: the value rises or falls by the percentage you give each year.
- **No model**: the last valuation is kept.

## Valuations, sale and notes

A **valuation** (appraisal, purchase or sale, or your own estimate) replaces the estimate from its date. When you
**sell** an asset it is worth nothing from the sale date. If there is still debt on it, record the repayment of the
loan first or detach the loan in the same form; selling does not repay the loan.

The charge of a purchase or the credit of a sale in your account is neither expense nor income: give it the
category «Between own accounts» (internal).

## House price indices

Under **Wealth > Indices** you see the series with their latest point and the average yearly change over 5 and 10
years, which is historical data and not a forecast. You can:

- Enable an official source (INE, Eurostat or FHFA) in **Price providers**; they are off. Caudal downloads the
  whole table and filters it on your machine: the source only receives the identifier of the table, and sees your
  IP address. The text you search for is not sent.
- Create your **own series** and type its points, or upload a CSV with the header `series;date;value`.

A downloaded point that changes more than 25 % from the previous one stays **under review** and is not used until
you accept it.

## Net worth

**Wealth > Net worth** adds your financial assets and the value of your assets and subtracts what is outstanding on
your loans. It can be seen by holder, over 1 year, 5 years or all history. Assets or loans without holders count
only in the household total. On the **Summary** page, when there are assets or loans, you see the net worth and the
financial net worth (the usual figure).
