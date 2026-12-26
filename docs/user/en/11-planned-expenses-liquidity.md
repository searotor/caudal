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

Invented example: "Home insurance", fixed expense of 420.00 EUR, first date 15/03/2027, yearly, category
"Housing > Insurance".

Each item is compared with actual figures only from the day it was created (**compared from**). Items that come
from the old list of planned expenses are compared from the day of the update: they have no past in **Planned
against actual**, even if their first date is earlier.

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
- **Estimated**: adds to the planned scenario the monthly average of what is not planned, over the last full
  months (up to 12). What a planned item already covers is not counted twice. It needs at least three full
  months of movements. A one-off or finished item does not hide the history of its category. If there are variable amounts, a range is shown too.

## Planned against actual

Choose a month to see, for each item, the planned amount, the actual one and the deviation. Caudal proposes to
link each planned date with a movement that fits by date, amount, currency and, if you gave them, account,
category and counterparty. Nothing is linked unless you accept it; with several candidates you choose. You can
undo a link or dismiss a pair. Linking changes no movement.

If a linked movement is later marked as **internal** or as a transfer between your own accounts, it no longer
counts as actual.

The **average deviation** compares actual with planned over the last 12 full months. With fewer than three
months of data it shows "not enough history".

## Calendar

The next 60 days, day by day, with the planned income and expenses. Loan payments appear as expenses; deposit maturities are totalled apart, because they are your own money. Earlier dates without a linked movement are listed at the top.
