# Prices and providers

Caudal values each position with its price for each day. Prices come in four ways: from a **public
provider** (automatic), from a **file** you upload (CSV, positions or a price profile), **by hand**, or
from the **implicit price** of your own purchases and sales when there is no other. Everything except a
provider works offline.

## How prices are updated

- A **daily task** downloads prices at the time you set in **Settings** (time of the daily price update),
  within a random window. Each run requests each instrument **at most once** from each provider.
- Only instruments with automatic pricing, a confirmed source and an **open position** or marked as
**watched** are queried.
- **Download all prices** (in **Portfolios** and in **System > Price providers**) starts the download of
  every instrument by hand. **Download the prices of this instrument** (on each instrument's screen) downloads
  only that one. Each button can be pressed at most once every 5 minutes, and each instrument's button counts
  on its own, so you can download several funds one after another. The button asks again
  even if today's prices were already asked for, in case they came out later, and it does not cancel the daily
  download. When it asks again, it keeps the requests the daily download needs; with a small plan, the first press of the
  day may spend them. When it ends, Caudal sums up how
  many prices it downloaded and, if it did not ask a provider, why: it is disabled, it failed several times in a row, or
  few requests are left.
- **With a small plan** (for example, 20 requests a day), set that limit on the provider. Caudal asks first for
  the instruments whose last price is oldest, so every one gets its turn, and each request brings every missing
  day since the last price: with 40 funds, each one is updated every two days without losing any daily value.
- If you import movements **older** than the stored prices, the next request for that instrument completes the
  history from the first movement, without spending extra requests.
- **Download the whole history** (in **System > Price providers**) downloads once the whole history of every
  instrument with a confirmed source, **also the ones you sold or transferred** (whole years, from the first to
  the last one with movements, so the provider does not learn when you bought or sold), so that the past evolution is complete. It spends one request per instrument even if the daily
  download already ran today. Do it while your plan allows a long history: for example, before moving to the
  free plan of a provider that only gives one year.
- If a provider fails five times in a row, Caudal warns on the instrument's screen and retries with a
  growing wait. An authentication error (key rejected) turns that provider off until you turn it back on.

## Providers

| Provider | For | Type | Default |
| --- | --- | --- | --- |
| European Central Bank exchange rates | Currencies against the euro. | Official interface, no key. | On. |
| EOD Historical Data (`eodhd`) | Funds (by ISIN), ETFs, ETCs and shares. | Official interface; needs **your** API key. | Off. |
| Yahoo (`yahoo`) | Funds, ETFs, ETCs and shares. | **Unofficial** interface: it can change or stop working, and its terms may limit personal use. | Off. |

An instrument queries **one main provider**, the first active one for its type. Backups (priorities 2 to
9) only exist if an administrator adds them to that instrument.

## What is sent to each provider

Caudal sends **only** what the provider needs to return the price:

| What leaves your machine | When |
| --- | --- |
| The instrument's ISIN or ticker | Whenever it asks for prices of that instrument. |
| The instrument's identifier at that provider | Once the match is confirmed. |
| Currency and requested dates | Always. |
| Your API key | Only if the provider requires it. |

Positions, amounts, accounts, holder names and movements never leave. The ECB exchange rates only receive
currencies and dates. Caudal sends no cookies and does not identify you with an account.

## Turning providers on and off

In **System > Price providers**:

1. **Enable** a provider. If it is unofficial, Caudal shows what is sent and asks you to tick "I
   understand" before continuing. If it needs a key, it asks for it: the key is stored in a file in your data folder with restricted
   permissions, never in the database or in exports, and is never shown again.
2. **Manual only** (only when I ask for it): the provider is not queried by the daily task; only when you
   press **Download all prices** or **Download the prices of this instrument**.
3. **Disable** each provider, or use the general switch for automatic price download.

With every provider disabled, Caudal keeps working with manual prices and files; it simply stops
downloading and warns you about old prices (**Days before a price is considered old**).

An API key can also come from the container's environment (Docker secrets). In that case it cannot be
changed from the screen.

## Linking an instrument to a provider

On an instrument's screen, prices tab:

1. **Search the identifier at a provider**: Caudal searches with the ISIN or ticker and lists the
   **candidates** with their name, currency and last price.
2. **Confirm this match** only when the name, currency and price correspond to your instrument. Until you
   confirm, the source is not used.
3. If you change the identifier, the confirmation is lost and you must confirm again.

Each source has a priority. With several sources, Caudal uses number 1 and only turns to the others for
the dates the main one does not provide. If the main one answers with late prices, Caudal asks the next one for the missing
days, except the last one, because the value of a fund is often published a day or more later. When the main one gives those
days, its price replaces the other.

## Seeing the price source in Portfolios

**Portfolios** shows the state of each instrument's price source and the date of its last price:

- **No source**: automatic price, but no enabled source. Link it to a provider.
- **Provider disabled**: it has a source, but its provider is off. Enable it in **System > Price providers**.
- **Pending**: the source is not confirmed yet or has not answered yet.
- **Failing**: every confirmed source failed at its last request.
- **Old price**: the source answers, but its last price is older than the days set in Settings. On holidays and at the end
  of the year it is common for a fund to take longer to publish.
- **Up to date**: a confirmed source answered at its last request and its price is recent.
- **Manual**: prices are entered or imported by hand.

The buttons above the list filter by state; for example, **No source** shows only the instruments
without a source.

By default, Portfolios groups the instruments **by account**: units, price, value and the total of
each account. A fund you hold in two accounts appears in both. Instruments that are **sold or without
units** and those **without an account** (watched, created by hand or waiting for an import) are kept
apart and stay reachable. If an exchange rate is missing, the accounts that need it are left out of
the figures and their instruments are listed in a group of their own. **Single list** shows every
instrument in one table, as before.

## Prices to review

If a downloaded price is **more than 25%** away from the previous one, Caudal does not use it for
valuation: it appears under **Prices to review**, where you accept or discard it. Meanwhile the previous
price keeps being used, with a warning.

## Manual prices and CSV

- **Manual price**: on the instrument's screen, with a date and a price. A provider never replaces a
  manual price.
- **Prices from a positions file** or from a **price profile** (see [Import profiles](05-import-profiles.md)).

### Past prices from a file

If your provider does not give the oldest prices, download the history from another website and load it from
the screen of the instrument, card **Past prices from a file** (administrators only). Caudal does not connect
to that website.

- The file does not have to say which instrument it is: it is the one of the screen, in its currency.
- Only the days without a price are filled. Tick **Also replace the prices I already have** to replace the
  ones that came from a provider or another file. Prices entered by hand never change.
- The preview compares the days you already have and warns if the prices do not look alike
  (`W_PRICE_MISMATCH`): it may be another instrument or another currency.
- It is read by a **price profile**, recognized by the exact header. The catalog has two for Investing.com
  (Spanish and English website): the first time, Caudal offers to add it and you check it with your own file.
  For another website, create a price profile from the file.
- It can be reverted like any import.

### Price CSV

A fixed-format CSV, with no profile. Upload it from **Data tools > Import**, button **Import prices from a
CSV file**, or from the price screen of an instrument (administrators only). The preview shows the matched
instruments, the dates, how many prices are new, replaced or kept, and the rows not imported with their
number and reason; while a row has an error it cannot be confirmed.

- UTF-8 (with or without BOM), `;` separator, LF or CRLF line endings.
- First row exactly: `instrument;date;price;currency`.
- `instrument` is the ISIN or ticker of an instrument that already exists (it creates no instruments);
  `date` is `YYYY-MM-DD`; `price` uses a decimal point, no thousands separator, and is greater than zero;
  `currency` must match the instrument's.
- Limits: 20 MiB and 100,000 rows. It goes through the same preview as any import and can be reverted.

Invented example:

```
instrument;date;price;currency
QZ0000000017;2026-03-02;10.5000;EUR
QZ0000000017;2026-03-03;10.5400;EUR
```
