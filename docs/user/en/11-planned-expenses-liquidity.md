# Forecast of income and expenses

The **Forecast** screen (**Budget** menu) answers one question: with the money I have and what I expect to
receive and spend, how may my liquidity evolve over the next months? It is a simulation, not a prediction.

## Planned items

In the **Planned items** tab you note the income and expenses you know are coming: your salary, the rent, the
electricity bill, an annual insurance. Each item has:

- **Income or expense** and a **name**.
- An **expected amount**, fixed or variable. A variable item can also have a minimum and a maximum.
- A **currency**, and optionally a **category** (of the same kind), an **account** and a **holder**.
- A **first date** and how it **repeats**: once, monthly, quarterly, every six months, yearly or **chosen
  months** (for example June and December; the first date must fall in one of them).
- **Until** (optional) and whether it is **active**.
- **What it replaces** (optional): something that already repeats and is going to change, such as the salary or the rent.
  Until the first date of the item the one of now still counts; from then on, only the new one, even if someone else pays
  or charges it. Set the **category** too, so that Caudal knows the new ones. If the first one comes more than 10% away
  from what was planned, correct the amount of the item or link it.

Invented example: "Home insurance", fixed expense of 420.00 EUR, first date 15/03/2027, yearly, category
"Housing > Insurance".

Each item is compared with actual figures only from the day it was created (**compared from**). Items that come
from the old list of planned expenses are compared from the day of the update: before it they have nothing to be
compared with, even if their first date is earlier.

### What Caudal already adds by itself

Do not create items for the **payments of your loans** or the **maturities of your deposits**: Caudal already adds them
to the forecast, and they would count twice. If an item looks like the payment of a loan, **Forecast** warns: "In the
forecast, the payment of … appears twice". It only concerns the forecast: your balances and real expenses do not change.
There are two buttons:

- **Deactivate the planned item**, if it is the same payment.
- **They are different expenses**, if it is not: Caudal stops warning about that pair. In **Planned items** you can press
  **Warn again**.

### Already received or already paid

If something planned arrives **before its date** (the salary of the 31st paid on the 26th), the money is already in your
balance. For the forecast not to count it again, it needs to know which movement it is:

- If the amount is similar and it is within 7 days, Caudal proposes it and the **Projection** reminds you with **Link
  them**.
- If not, press **Already received** or **Already paid** in **Planned items**, on the page of the [month budget](25-budget.md) or in
  **Calendar**, and choose the movement. Caudal shows those within 62 days of the date, the closest amounts first.
- If you make a mistake, press **Already received** or **Already paid** again on that date and choose **Undo**. You can also do
  it in **Links with your movements**, on the budget page, **Applied** tab, which includes the dates of the next 62 days. The pair you undo stays in
  **Dismissed**: the Projection does not remind you of it until you press **Propose it again**.

The same goes for a loan payment made ahead of time: once you link it with its movement in the
[payment links](20-loans.md), it is no longer planned.

## Proposals of recurring items

Caudal looks at your history and proposes the income and expenses that seem to repeat, with the movements
that support them. Nothing is created until an administrator presses **Accept** and checks the form. With
**Dismiss** the proposal does not come back; under **Dismissed** you can ask for it to be proposed again.

Caudal groups movements by counterparty (or by category) and, for what that does not find, by the text of the
counterparty or the description without numbers and references ("GYM RECEIPT 1234" and "GYM RECEIPT 987" are the
same). It proposes:

- a **monthly** item if at least 3 of the last 4 complete months have an amount within ±10 % of the usual one;
- a **quarterly** item if there are at least 3 similar charges three months apart and the last one is recent;
- a **yearly** item (or one for two chosen months) if the amount repeats, within the same margin, in the same
  month of 2 consecutive years.

Frequent purchases, with more than 2 movements in a month (the supermarket, for example), are not proposed.

The **category** of a proposal is the one its movements already have. If none has one, Caudal proposes the
[learned suggestion](09-categories-rules.md#category-suggestions), with its percentage; you can change it in the
form before accepting. With suggestions turned off it stays empty.

Dismissals and counterparties are recognised with keys computed from the `secret.key` file of your installation.
If you change it, or restore the data on another installation without it, they are no longer recognised:
dismissed proposals may come back and items lose the link with their counterparty.

## Liquidity and the three scenarios

- **Liquidity now** = cash balance of the accounts that count as liquidity, plus the term deposits that mature
  within the horizon. A negative credit card balance subtracts.
- **Planned expenses in the horizon** = the dates of your expense items between today and the end of the
  horizon (12 months by default; changed in **Settings > Horizon of planned expenses (months)**).
- **Liquidity after planned expenses** = liquidity now − planned expenses in the horizon.

Deposit maturities enter in their month (also in the conservative scenario) and the payments of loans included
in the forecast count as planned expenses (see [Loans](20-loans.md)).

The **Projection** tab draws three lines, month by month:

- **Conservative**: only subtracts the planned expenses, as if nothing came in.
- **Planned**: adds the planned income and subtracts the planned expenses.
- **Estimated**: adds to the planned scenario the usual income and expenses that are not planned. They come from the
  estimate of the budget, worked out by category and month: it takes into account the season of the year, the charges
  that repeat and the whole payment of the loans, without counting twice what a planned item covers. It needs at least
  three full months of movements; with less than 6 the figures are provisional. If there are variable amounts, a range
  is shown too.

Under the chart, **Usual income and expenses that are not planned** says the monthly average that was added and whether
it comes from a [budget](25-budget.md) you accepted or from Caudal's proposal.

If an item changes something that already repeats, say so in **What it replaces**. If you do not, an item without a
counterparty replaces the charge of its category that is most like it, not the whole category. An item that starts later
changes nothing until its first month. A one-off or finished item does not hide the history of its category.

## Planned and actual

The former **Planned against actual** screen is gone: its addresses lead to the [month budget](25-budget.md). There,
**Planned items of the month** shows, for each item, the planned amount, the actual one and the deviation (actual minus
planned), and **Links with your movements** holds the proposals. Each date is compared with **one movement**, the one
you link, not with everything you spend in its category: an item "Household expenses" of 1,700.00 a month is not
compared with the sum of your purchases. What is **Pending** has no deviation until you link it or its date passes
without a movement (**Overdue**), and the totals leave it out too.

Caudal proposes to
link each planned date with a movement that fits by date, amount, currency and, if you gave them, account,
category and counterparty. Nothing is linked unless you accept it; with several candidates you choose. You can
undo a link or dismiss a pair. Linking changes no movement.

If a linked movement is later marked as **internal** or as a transfer between your own accounts, it no longer
counts as actual.

The **average deviation** compares actual with planned over the last 12 full months. With fewer than three
months of data it shows "not enough history".

## Calendar

The next 60 days, day by day, with the planned income and expenses. What you have already
received or paid is marked and does not add up. Loan payments appear as expenses; deposit maturities are totalled apart, because they are your own money. Earlier dates without a linked movement are listed at the top.
