# Daily use

This chapter describes the routine once the [first load](03-first-load.md) is done. The monthly routine usually
takes half an hour to an hour, depending on the number of accounts and uncategorised movements. An `admin` does
all the steps; a `viewer` can read the screens but cannot change anything.

## What you do each month

1. Download the statements and transaction files from each institution.
2. Import each file with its profile and confirm.
3. Review the transfers and internal charges that are proposed.
4. Categorise the movements without a category.
5. Reconcile against the positions file, if the institution provides one.
6. Review the summary, the budget, the portfolios, income and expenses and net worth.
7. Export the lists you need, and make a backup.

Prices need no action from you: if a provider is active, Caudal downloads them every day at the time you set in
**Settings**.

## Step 1. Download the month's files

Download from each institution the period you want to load. Two practical rules:

- You can overlap periods (for example, a two-month statement when you already imported one of its months).
  Repeated movements are discarded automatically and the preview says so.
- If you have transaction files (purchases and sales of funds or securities) and cash statements, import both.
  Each with its own profile.

A new file from an institution that has no profile is imported after you create one (see
[Import profiles](05-import-profiles.md)). That work is done once.

## Step 2. Import and review the preview

1. Open **Import** (the **Data tools** menu), choose the file and its profile, and generate the preview. If the
   account or the valuation date is required, Caudal asks for it.
2. In the preview, check the **errors** first: you cannot confirm while there are rows with errors
   (`E_BATCH_HAS_ERRORS`). Correct the profile or the row in the **File** tab.
3. Then the **texts without a rule** and the **instruments to resolve**. A text without a rule is not classified
   correctly until you assign it a type.
4. Check the count of duplicates. If it goes above 1 %, the period or the profile may be wrong (see
   [Importing files](04-importing-files.md)).
5. Press **Confirm the import**. Until then, nothing is saved.

The import history is in **Import**. Each import can be reverted if nothing depends on it.

## Step 3. Transfers and internal charges

A transfer between your accounts, or a charge from the bank that paid for a purchase of funds already recorded,
inflates income and expenses if it is not paired. Caudal proposes them in two places:

- **In the preview**, in the section **Transfers and internal charges**, before you confirm.
- **In Possible transfers** (the **Data tools** menu), for movements already stored, for example when the file of
  transactions arrived after the statement.

In **Possible transfers**, review each tab:

- **Proposals**: pairs ready to apply. **Accept** or **Dismiss** them one by one, or **Apply every safe proposal of
  this window**. Doubtful ones ask you to tick the checking box first.
- **Ambiguous**: a leg with several counterparts. Choose the right one with **Choose**, or dismiss the wrong ones.
- **Applied**: what is already paired. **Undo** returns it to its previous state.
- **Dismissed**: what is not proposed again. **Propose again** restores it.

Accepted transfers do not count as income or expenses. If a proposal does not convince you, dismiss it: it will not
come back. Only an administrator makes these decisions.

## Step 4. Categorise the movements

A movement without a category counts by its sign, but it does not tell you where the money goes. To review them each
month:

1. In **Movements**, turn on the filter **Only movements without category** and choose the month.
2. Assign a category to each one. If several look alike, create a rule: the **Create rule** button takes the
   movement to **Categories and rules** with the text already filled in.
3. Press **Test the rule** before saving it. It tells you how many recent movements it matches.
4. When you have several new rules, use **Apply the rules in bulk** over the month's date range. Review the preview
   of the application before you confirm. A category assigned by hand is never changed by a rule.

In **Summary**, the line **N movements without category** of the **Pending** box links to the list of all of them.
With good rules, the monthly review takes a few minutes.

## Step 5. Reconcile

If the institution gives you a positions file with a recent date, upload it as a profile of kind `positions` and
review the reconciliation in **Data tools > Reconciliation**:

- **Matches**: the units and the balance agree with what Caudal calculates.
- **Differs**: there is a difference. Look for the cause before you change anything (a missing file, a reversed sign,
  a price with another date).
- **Reviewed**: you marked the difference as reviewed, for example because it comes from an adjustment by the
  institution that you have not downloaded yet.

For a difference that really is an adjustment, **Settle with an adjustment** creates the movements needed on the date
of the snapshot. For something the institution has already corrected and you have not downloaded, use
**Mark as reviewed**.

Without a file, open each portfolio, press **Check** and type the figures your bank shows (see
[Reconciliation](06-reconciliation.md#checking-with-the-bank)).

## Step 6. Review the results

With the month loaded, these screens answer the usual questions.

### Summary

It is the start page for an `admin` and a `viewer`. It shows the **situation on a date**, the **returns by period**
(this month, this year and since the beginning, with TWR and XIRR) and the **warnings**: old prices, missing exchange
rates, uncategorised movements or transfers without a counterpart. If a warning is unexpected, open the screen it links to.

At the top, the **Pending** box gathers what needs attention, each with its link: uncategorised movements,
possible transfers not matched, accounts with interest of unknown withholding, accounts whose interest and
withholdings do not match, deposit maturities to confirm and portfolios not checked with the bank. It is hidden when there is nothing.

Next to the savings of each month, **Not reliable yet** says how many uncategorised movements and possible
transfers that month has; in the chart those months carry an asterisk.

It also shows the **savings of the previous month**, the **savings of the current month** (partial, up to today) and a
chart of the last 6 months. The **cushion after planned expenses** (your liquid money minus the planned expenses of
the horizon) is in **Budget > Reports > Savings rate**.

### Budget

In **Budget > Month budget** you see how much you will save this month and which categories go over. Before you
look, import your statements: if an account lacks data, the end of the page says so. While there, review **Recurring expenses** and **Advances to
justify** (see [Budget](25-budget.md)).

### Portfolios

**Portfolios** groups the instruments by account, with units, price, value and total. Review:

- The filter by price-source status. **No source**, **Provider disabled**, **Failing** and **Old price** are what to look at.
- **Prices to review**: a price that moves more than 25 % from the previous one is not used until you accept or
  dismiss it.
- **Download all prices**, if you have just imported a new instrument and do not want to wait.

In **My portfolios** you can put positions together and give them targets, and in **Reports** see where the gain
comes from, the costs or the falls (see [Portfolios and reports](26-portfolios-reports.md)).

The page of each portfolio also shows **Invested**, **Market value** and **Unrealised gain**. In **Accounts**,
those of each institution are split into cash accounts and securities accounts, with their subtotals.

### Income and expenses

In **Budget > Income and expenses**, choose the month. The cards give income, expenses, savings and savings rate, with
the comparison against the previous month and the 12-month average. The table by category shows what you spent against
what you planned. **Budget > Reports** shows the same information by period, category, holder or counterparty.

If a month looks odd, check the uncategorised movements and the pending transfers first: they are the most common cause.

### Savings and net worth

In **Budget > Savings and net worth**, the bridge splits the change in wealth into **savings**, **returns** and
**other**. If the **other** part is not close to zero, some movements fit neither: usually an unpaired transfer or an
account set up wrongly.

### Net worth

In **Wealth > Net worth**, financial assets and assets are added up and loans are subtracted. The figures for assets are
estimates, not appraisals (see [Assets, indices and net worth](19-assets-net-worth.md)).

### Loans and deposits

Each month, check two things:

- **Wealth > Payment links**: the instalments of each loan that do not have a linked charge yet. Accept the proposals
  that match.
- **Wealth > Deposits**: the maturities to confirm. A deposit keeps counting in your wealth until you confirm the entry
  of its maturity (see [Deposits and interest](21-deposits.md)).

## Step 7. Export lists

To take data into a spreadsheet, each list has export buttons for **CSV**, **XLSX** and **ODS**:

- **Movements**: **Export what is filtered**. It exports every row that meets the filters and the search, not only the
  visible page (limit of 100 000 rows).
- **Portfolios**, **Deposits**, **Interest**, a loan schedule and the reports, with their own buttons.

For a complete copy of your data, **System > Export** downloads a zip with one CSV per table and a complete JSON file,
and the profiles as YAML. That export contains all your data without protection: keep it with the same care as a backup
(see [Backup and restore](13-backup-restore.md)). Only an `admin` can make it, with a confirmation.

That export cannot be used to restore. For that, use **System > Backup and restore**, which makes an encrypted copy
with a password.

## What Caudal does not do in the routine

- It does not download statements from your bank or connect to it: you download each file and upload it yourself.
- It does not confirm imports or apply transfers on its own: everything waits for your decision.
- It does not change a category you assigned by hand when you apply rules.

## Suggested rhythm

- **Every month**: steps 1 to 6, and a backup when you finish. Look at the budget in the middle of the month too.
- **After a big change** (an import from years back, a new profile, a loan or a deposit): review **Possible transfers**
  and the reconciliation of the affected accounts.
- **Every quarter**: review the category rules, the price providers and the MQTT sensors if you use them.
