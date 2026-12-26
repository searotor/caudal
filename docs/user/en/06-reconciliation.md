# Reconciliation

Reconciliation compares what your institution says with what Caudal calculates from your movements. If
the two agree, your data is complete. If not, the difference tells you where to look: a missing
movement, a reversed sign or a price dated differently.

## What it compares

Each positions file (a **snapshot**) fixes, for an account and a date, what you hold in each instrument
and in cash. Caudal compares:

- **Units**: for each declared instrument, the declared units against the ones calculated at that date.
  It matches if the difference is equal to or less than the units tolerance (default 0.001).
- **Cash**: the declared balance against the calculated one. It matches if the difference is equal to or
  less than the cash tolerance (default 0.01).
- **Value** (informative only): declared units times price. A warning appears if the difference exceeds
  1.00, because it usually points to a price with another date.
- **Missing lines**: in Caudal but not in the file, or in the file but not in Caudal. The second one is
  only checked when the snapshot is **complete** (the file lists every position of the account). A
  **partial** snapshot only compares the lines it contains.

Tolerances are changed in **Settings > Reconciliation tolerances**.

## Where to see it

**Reconciliation** shows the latest cut-off of each account, with its state (matches, differs or
reviewed). Opening an account shows the differences by instrument and by cash, with the declared and
calculated values.

## Checking with the bank

The page of each account has the box **Checked with the bank**: the date of the last check and its result
(**Matches**, or the difference), or **Not yet**. On a securities account the box is called **Checked with the bank or
broker**. The **Check** button opens two things:

1. **Internal review**, without the bank: units below zero, unmatched transfers, charges that may be counted twice,
   possible duplicates from different imports, instruments without a price or with an old one, differences with the
   last statement and stored values that do not agree with the movements.
2. **Compare with your bank**: type the balance and the units (fund units, shares) your bank shows. Caudal compares them with its own and
   stores the check with its date. What you leave empty is not compared. Saving again on the same day replaces the
   figures. Only an `admin` can save.

The balance you type is right if it agrees with either of these two: the one by **value date**, which is the one the account
shows, or the one by **movement date**. Each bank shows one or the other. If they differ today, the screen shows both.
Imported statements are compared by movement date only.

On a securities account the box is called **Compare with your bank or broker**. Next to each field, the figure
Caudal computes is shown large.

### Accepting all the units at once

If the units Caudal computes are the ones your bank or broker shows, you do not need to type them one by one:
**Accept all the units Caudal calculates** saves the check of that account with one click.

- It only fills in units. The cash balance is compared only if you type it (before you press the button).
- It does not overwrite what you typed. If a figure of yours, now or saved earlier the same day, differs from
  Caudal's, yours stays and the reconciliation says how many were left that way.
- The check is saved with the date given, and the lines are marked **Accepted in bulk**, so that they can be told
  apart from the ones typed one by one.
- It accepts the figures on the page, which are today's. If you pick an earlier date on which Caudal computed
  others, nothing is saved and you are told: type the figures by hand then.
- Pressing **Compare and save** later the same day replaces the figures, as always.

### How to type the figures

Thousands can be typed as Caudal shows them: `1,234.56` in English, `1.234,56` in Spanish. Without a thousands
separator is fine too (`1234.56`). In English, `1,234` is one thousand two hundred and thirty-four. This holds in
every field of Caudal for amounts, prices and units; percentages have no thousands.

The result of a check typed by hand has the **Back to the account** link, and a line you did not type is shown
as **Not compared**.

No file is needed. The comparison appears in **Reconciliation** like the one of a file, with the same ways of
resolving a difference.

When the last check is more than 3 months old, the page of the account and the Summary say so. Change the period in
**Settings > Reconciliation tolerances**; 0 turns the reminder off.

## Resolving a difference

### Finding the cause

Before you adjust, find the origin. The usual causes are:

- A transactions file for some period is missing: import it and look again.
- A movement has its sign or currency reversed: review the import profile.
- The price used for valuation is from another day: review **Prices**.

### Settling with an adjustment

**Settle with an adjustment** creates adjustment movements dated on the snapshot, so that Caudal matches
the declared position. The adjustment covers the **whole** snapshot at once. In version 1.0 a single line
cannot be adjusted on its own: correct it by hand with a manual movement.

### Marking as reviewed

**Mark as reviewed** leaves the differences as they are and records that you have looked at them. It is
useful when the difference comes from the institution (an adjustment of theirs that you have not
downloaded yet, for example).

### Using as the opening position

For an account with no history before the file date, **Use as the opening position** turns the snapshot
into the starting point of the account. It is explained in [First load](03-first-load.md#step-7-opening-position).

## Cash statements

An account statement with a balance is checked before it is confirmed: in chronological order, each
balance must be the previous one plus the amount of the row (within the cash tolerance). If not, the
import stops. This usually means reversed signs, a badly configured decimal separator or rows missing from
the file.

## Estimated costs

An opening position without a cost in the file uses the market value and marks it as **estimated cost**
(`W_OPENING_COST_ESTIMATED`). The warning stays until you edit the cost of the movement. Until then, the
capital gains of that position are approximate.
