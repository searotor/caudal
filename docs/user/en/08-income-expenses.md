# Income and expenses

The **Income and expenses** screen answers three questions each month: how much comes in, how much goes
out and how much is left. It is fed by your current, savings and credit card accounts, and by the
categories you assign to their movements (see [Categories and rules](09-categories-rules.md)).

To know whether you are doing well in the middle of a month, use the [budget](25-budget.md).

## Which movements count

A movement counts as income or expense if the three conditions hold:

1. Its account has **cash-flow tracking** (`track_cashflow`). It is on for current, savings and credit
   card accounts by default; you change it in the account form.
2. It has no instrument: it is not a purchase, sale, dividend or fee of a fund, ETF or share.
3. It is a contribution, a withdrawal, an interest payment, a fee or a tax.

The following are **always excluded**: transfers between accounts (those without a counterpart appear as
a warning), investment operations, adjustments and opening balances, movements of accounts without
cash-flow tracking, and movements in the **internal** category (for example, moving money to a fund
account). The monthly settlement of a card from your current account is a paired transfer: it is not an
expense; the card purchases are.

## Movement date and value date

Some institutions give two dates: that of the movement (when they book it) and the value date (when the money takes
effect). A card payment made on a Saturday may arrive with Saturday as its value date and Monday as its date. Caudal
stores both and uses each one for its own purpose:

| For | Date used |
| --- | --- |
| Balance, net worth, charts and the starting point of the forecast | Value date |
| Interest and deposits | Value date |
| Budget and reports: the month in which an income or an expense counts | Value date |
| Order of the list of movements and its **From** and **To** filters | Movement date |
| Reconciling with the statement, finding duplicates and checking with the bank | Movement date |
| Buying and selling funds, ETFs and shares | Movement date |

Without a value date, or if it is more than a year away, the movement date counts. When they differ, the list of movements shows both. A movement at the end
of a month may therefore count in a month other than that of its date. The value date also counts when it is later: until
that day, the movement is not in the balance.

## Accepted transfers and internal charges

The transfers between your accounts that you accept in [Importing files](04-importing-files.md#transfers-and-internal-charges-in-the-preview)
or in [Possible transfers](04-importing-files.md#possible-transfers) do not count as income or expenses: the two legs
are paired and have no category. An accepted internal charge does not count either: its statement line is not saved as
a movement, because the purchase or sale already recorded is what holds that money. If the line was an uncategorised
expense, the expenses of the month go down by its amount.

Invented example: on 3 March 1,000.00 leaves your current account and 1,000.00 enters your savings account, with no
category. Before you accept it, each movement counts: one expense and one income of 1,000.00. When you accept it, neither
counts. The month's savings do not change, but the savings rate does, because the income changes.

An internal charge with the action "Ignore this line: the operation already records it." has a different effect on the
balance: the account stops counting that charge twice, and its balance goes up by its amount. It does not appear as income
or expense.

## Searching movements

In **Movements**, the **Search** field finds the text in the concept or the counterparty, on every page, without
minding capitals or accents ("farmacia" finds "FARMÁCIA"). If you type an amount ("25.50", "1,234.56" or
"1234,56") it also finds the movements of that amount, in or out. With **Amount
from** and **Amount to** you see those between two figures, in and out; you can fill in just one. It combines with the other filters. What you
search for is not kept in Caudal's logs, but it stays in the browser history, because it goes in the page address.

### The total of what you search for

Above the list, Caudal adds up **all** the movements of the filter, not only those of the page: money in, money out and
net, with one line per currency. Search for a shop, for example, to see how much you have spent there, with refunds
taken off. If there are transfers between your own accounts it says how many and how much, because they are not spending.

### Notes

You can write a note of up to 500 characters on each movement. The search finds it and it is in the export of movements.
It never changes a category, a rule or a figure. If you undo an import, the notes on its movements are lost, and Caudal
tells you first how many there are. If you match a charge with its operation, the line of the charge and its note are no
longer shown; they come back if you undo the match.

### Choose several at once

1. In **Movements**, tick the box of each movement, or **Select the whole page** in the header.
2. Choose what to do: **Apply to the selected** (category), **Mark as extraordinary**, **Remove the extraordinary
   mark** or **Assign to an advance**.

Money of someone else that goes through your accounts is neither your income nor your spending: assign it to an
[advance to justify](25-budget.md#advances-to-justify).

## Extraordinary movements

An expense that does not repeat, such as building work or a trip, distorts the month and the average. Mark it as
**Extraordinary** in **Movements**, one or several at a time.

- **Without extraordinary movements**, in **Income and expenses** and in the breakdown, category, comparison, savings rate
  and fixed and variable reports, sets them aside. The screen always says how much has been set aside.
- **Possible extraordinary expenses**: Caudal proposes the expenses that are, on their own, over 150 and over what their
  category usually spends in a month, going by the 12 months before that expense. With less than 3 months of data it proposes nothing, and neither does it propose what repeats every month for a similar amount, such as a rent that goes up. None is set aside until you
  say so; with **It is not** it stops proposing it.
- **Possible extraordinary income**, on the same **Savings rate** tab: the same for money coming in, such as a prize or an
  inheritance. It does not propose what someone who pays you every month pays, nor what comes back every six months or every
  year, such as an extra pay.
- Income with the mark **does not count in the budget**: neither in what is expected this month nor in the next ones. The
  page of the month tells it apart.
- The mark does not change balances or net worth.

## Assigning categories

Each movement that counts can get a category in two ways:

- **Manual**: an administrator sets it on the movement. A manual category is never changed by a rule.
- **By rule**: Caudal assigns it when importing or when rules are applied in bulk.

A movement without a category counts according to its sign: an uncategorised income adds to income and an
uncategorised expense adds to expenses, but it appears in the warning about uncategorised movements.

## The Income and expenses screen

- **Month selector**: the calendar month of the value date (or of the movement date, without one), in the time zone of your
  settings.
- **Cards**: income, expenses, savings and savings rate, with the comparison against the previous month,
  the same month of last year and the 12-month average.
- **12-month chart**: bars for income, expenses and savings, with 3- and 12-month moving averages.
- **Expenses by category table**: two levels, collapsible, with what is planned in the
  [forecast items](11-planned-expenses-liquidity.md) of each category next to what was spent.
- **Link to the uncategorised movements** of the month, to review them.

Amounts are shown in the base currency of your settings. If a movement is in another currency, it is
converted with the ECB exchange rate for its date (or with the amount the file carries).

## Reports

**Budget > Reports** shows the same data from several angles. At the top you choose the period (month,
quarter, year, last 12 months or between two dates), the accounts, holders, categories and what to compare
with.

- **Breakdown**: how much, and what share, each category takes.
- **One category**: its amount month by month, with the 3-month average, highest, lowest and year to date.
- **Comparison**: the difference against the previous period, the year before or the 12-month average.
- **Flow**: where the income comes from and where it goes.
- **Heat map**: categories by months; the darker the cell, the larger the amount.
- **Counterparties**: who you pay most and who pays you most. Texts that only differ in numbers or references are added
  together; **See the exact texts** separates them. In **Manage counterparties**, Caudal proposes joining those that look
  alike ("Acme Supermarket" and "Acme Supermarkets"): join them, say they are not the same, or change the name. In **Join by
  hand** you search for and tick the ones you want. Undoing a join gives back the texts and groups there were. The comparison runs on your machine and changes no category or rule.
- **Net worth by type**, **savings rate** and **fixed and variable expenses**. The savings rate chart goes from −100 % to
  100 %: a bar that goes beyond is cut and carries its value. Only complete months are shown.

The 12-month average of the reports compares the period with the 12 months **before** it. The one on the
**Income and expenses** card is different: it includes the month itself.

Every figure links to the movements that make it, and every table can be downloaded as CSV or XLSX (except
net worth by type). With a holder filter the report counts the ownership share of each account; the movement
list shows the full amounts.

## How it is calculated

- **Income** = sum of the movements in an income category + the positive uncategorised ones.
- **Expenses** = sum of the movements in an expense category with their sign (a credit, such as a refund,
  reduces the expense) + the negative uncategorised ones.
- **Savings** = income − expenses.
- **Savings rate** = savings / income. If the month has no income, it shows "not calculable".
- **3- and 12-month averages**: the savings of the last n months added up and divided by n. The rate for
  the period is the accumulated savings divided by the accumulated income, not the average of the rates.
- **Comparisons**: difference in amount and in percentage, relative to the reference value. If the
  reference is zero, it shows "not calculable".

### Invented example

March, with a current account and a savings account that track cash flow:

| Movement | Amount | Category | Effect |
| --- | --- | --- | --- |
| Salary "ACME PAYROLL MAR" | +2,500.00 | Income: salary | Income |
| Rent "RENT FLAT 3B" | −800.00 | Expense: housing | Expenses |
| Supermarket "QZ MARKET 0412" | −320.50 | Expense: food | Expenses |
| Refund "QZ MARKET REFUND" | +20.50 | Expense: food | Reduces expenses |
| Interest on the savings account | +1.20 | Income: interest | Income |
| Bank fee | −5.00 | Expense: bank fees | Expenses |
| Cash withdrawal "ATM 1234" | −150.00 | Uncategorised | Expenses |
| Transfer to the fund account | −300.00 | Internal | Excluded |

If your bank charges the withholding on interest as a movement of its own, the interest screen recognises it when
it agrees with the usual percentage, or if you give it the tax type or the **Taxes** category; you can also pick the
charge by hand (see [Deposits and interest](21-deposits.md)).

Result: income 2,501.20; expenses 1,255.00; savings 1,246.20; savings rate 49.82%.

## Uncategorised movements

The summary warns you of the number of uncategorised movements of the last month. To review them:

1. Open the link from **Income and expenses**, or go to **Movements** and, on the card **Uncategorised movements**,
   select **Review them**.
2. Assign a category to each one, or create a rule from the movement (see
   [Categories and rules](09-categories-rules.md)).
3. Repeat every month: the review usually takes under five minutes.
