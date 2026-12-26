# Deposits and interest

Many banks let you take a term deposit from the savings account itself, without opening a new account. The
statement only shows two movements: the withdrawal of the money on the day you take it and, at the maturity, a
single entry with the principal plus the net interest. In **Wealth > Deposits** you join those two movements into a
deposit card.

## What changes when you mark a deposit

- **Net worth without a step.** While the deposit lasts, its money still counts in your net worth and in the value
  of the account. The chart does not drop on the day of the withdrawal nor jump on the day of the maturity, except
  for the interest. This also holds for deposits that already matured and that you mark later: Caudal recomputes
  the values from the opening.
- **The balance of the account stays the bank's one.** The deposited money is shown apart (in the holdings of the
  account) and the reconciliation keeps using the real balance, so it matches your statement.
- **Income and expenses.** The withdrawal that opens the deposit no longer counts as an expense. Of the maturity
  entry only the net interest counts, as income in the **Account interest** category; the principal coming back
  does not count. Neither of them shows up in «Uncategorized».
- **Returns.** The interest adds to the return of the account and of the household; neither the withdrawal nor the
  maturity is a contribution.
- **Liquidity and forecast.** The deposited money is not liquid until it matures: it counts in the liquidity when
  the maturity falls inside the horizon, and in the forecast it comes back to the cash on that day.

## Marking a deposit

Press **Find withdrawals to mark**: the withdrawals of the current and savings accounts are listed, and you can
filter them by concept, account and dates. In **Movements**, each withdrawal also has the **Is it a deposit?** link,
which finds it directly. Select one or more, give the term in months or the maturity date and, if you like, the
yearly rate, and press **Mark the selected ones as deposits**. The rate only helps to propose the maturity entry:
the interest always comes from the real entry.

Once you have marked a deposit, the deposits page proposes the other withdrawals with the same concept, to mark
them in one go.

## The maturity

When the maturity comes, Caudal looks in the same account for an entry from a few days before to ten days after,
of at least the principal and at most the principal plus the interest it could have earned (at its rate, or 10 % a
year if you gave none). If only one fits, it shows up in **Maturities to confirm** with the **This is the
maturity** button; if several fit, you choose the right one. Until you confirm it, the deposit keeps counting in the
net worth and is marked **Maturity entry missing** once the date has passed.

If the bank renews the deposit with a new withdrawal around the maturity, marking it joins it to the earlier one as
a renewal; you can change that in **Edit or undo**. If the renewal produces no movements, change the maturity date
of the same deposit.

## Withholding and gross interest

The maturity entry brings the net interest, after the withholding. If you know the gross interest, write it in the
card and Caudal works out the withholding. If not, it uses the **withholding percentage of that deposit**.

Each deposit keeps its own percentage. When you create one, the value of **Settings > Deposits** is filled in, if you
gave one; you can change it then or later under **Edit or undo**. `0` means nothing is withheld. If you leave the box
empty when creating, the rule of the account is used; without one, the value of Settings, and if you never gave one,
the percentage of your country (see below). For a foreign institution without a rule of its own nothing is estimated.
Changing the value in Settings does not alter the deposits already created. On upgrading from an earlier version, the
existing deposits kept the percentage Settings had at that moment.

The withholding of a deposit only changes the interest screen and the breakdown of the returns: income and net worth
always use the real entry.

## Taxes withheld at source

**Settings > Taxes withheld at source** says what the institution withholds when it pays. Caudal does not consider
your tax return.

- The rules are per **country** (that of **Settings > General > Default country**) and per kind of income: interest,
  dividends, gains on fund redemptions and government debt. Spain comes filled in with 19 % from 1 January 2026 on
  interest, dividends and funds; you can change or delete it. Other countries are entered by hand. Today Caudal only
  uses the interest percentage; the others are recorded. In the Canary Islands, Ceuta and Melilla choose Spain as
  the country. In Ceuta and Melilla a reduced percentage may apply to you: if so, change the rule or add a rule for
  the account.
- Each rule has a date **in force from**, can say that the institution **does not withhold** and takes several
  brackets (from an amount, a percentage). With one bracket from 0, that percentage applies to everything. With
  several, each applies to the part inside its bracket, counted **per payment** or **per year and institution** (for
  the yearly tax-free amounts of some countries).
- The rules of a country apply to institutions of that country or with no country. For a foreign institution, or for
  an account with a different rate (a reduction, say), add a rule **of that account**.

## Interest screen

**Wealth > Interest** has two tabs. **Totals** shows, by year, what your accounts and deposits earned: the movements
in «Account interest» plus the net interest of the deposits, by month and by account, and the list of matured deposits
with gross, withholding, net and simple net yearly return (on the net interest and a 365-day year). That is why it is
below the contracted rate, which is gross: a deposit at 3 % with a 20 % withholding returns 2.40 % net. It can be
exported to CSV, XLSX and ODS.

**Each interest and its withholding** lists the interests of the year one by one with date, gross, withholding, net,
percentage and where the withholding comes from, and below them the matured deposits. No need to go to Movements.
Under **Change the withholding** an `admin` can:

- **Use this charge**: pick by hand a charge of the same account and currency, at most 31 days apart and not larger
  than the interest.
- **It has no charge**: remove the charge found.
- **Back to automatic**: forget the choice.
- **Put the charge under «Taxes»**, when the charge found has no category.

What you choose by hand is saved and the automatic matching never changes it. If the withholding found is not the usual
one, a warning is shown: **Does not match the usual withholding** in the accounts of the next section and, in the other
cases, **Unusual withholding** (more than 0.02 or half a point of the interest). What you chose has no warning.

### Interest and withholdings that do not match

In the accounts whose withholding is charged apart, Caudal compares the expected withholding (the percentage in
**Settings > Taxes** on the date of each interest) with the one found. If they do not match, the **Totals** tab shows for
each account the expected one, the one found, the difference and the interests that cause it, and the **Pending** box of
the Summary has a line for this year and another for the previous one. Settle it in **Review this interest**:

- **Use this charge**, if the withholding is there but Caudal did not find it.
- **Put the charge under «Taxes»**, if it is in another category. If "Taxes" has subcategories, you choose which one; the last
  one you used comes chosen.
- **This charge is right**, if the amount is not the usual one but it is the real one.
- **It had no withholding**.

What you decide is saved and that interest does not warn again. There is never a warning in accounts you marked as net
or gross. Nor when no withholding was found in the year (unless a charge looks like a misfiled one), when there is no
usual percentage, when the movement itself carries the tax, when one charge covers the two interests of the same day, or
because of the rounding to cents.

### Is the interest of an account gross or net?

It depends on the bank: some pay the interest gross and charge the withholding as a movement of its own, others pay it
already net. Caudal does not read the descriptions to guess. A withholding is found when:

- the interest movement itself carries the tax in its tax field, or
- the same account has a charge dated from the day of the interest up to seven days later, of no more than half the
  interest. The one that agrees with the usual percentage is looked for first; a withdrawal without a category counts
  if it agrees. If none agrees, a charge of type tax or in the **Taxes** category (or a subcategory) is taken. Each
  charge counts for one interest only.

If none is found in the year, the **By account** table asks: «Does this interest arrive already net, with the
withholding taken off?». Answer **Yes, net** or **No, gross** (`admin` only); you can change it later under
**Change the answer**. Until you answer, the gross, withholding and net of that account show as «Not known», and
neither this screen nor the Summary says the interest is net. A withholding that later shows up in the movements
prevails over the answer.

**Received** is what entered the account less the withholdings charged apart.

## Undoing

In **Edit or undo**, **It is not the maturity** unlinks the entry (it becomes a plain income again) and **It is not
a deposit** deletes the card: its movements count again as plain flows. The movements of a deposit cannot change
their amount, date, currency, account or type while they belong to it (`E_MOVEMENT_HAS_DEPOSIT`); they can be
deleted, and then the deposit goes away (if it was the withdrawal) or becomes open again (if it was the maturity).

The **Term deposit** accounts you may already have keep working as before.
