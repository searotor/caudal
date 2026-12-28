# Automatic budget

The month budget answers three questions: how much you have spent, whether that is usual by now and how the month
would end. Caudal proposes it from your movements. You accept it or change it. Caudal never changes by itself an
amount you accepted: it only proposes the change.

This chapter also covers **recurring expenses** and **advances to justify** (money of someone else that goes
through your accounts). All three are in the **Budget** menu.

## The first time

Before you start, import your statements and [give a category](09-categories-rules.md) to what you can. With less
than 3 full months of movements Caudal only proposes the bills. With less than 6, the amounts are marked
**Provisional**. You need to be an administrator to accept.

1. Open **Budget** and select **Month budget**.
2. Read the proposal. In each category, **Proposed** is the sum of the **Bills of the month** (charges or income
   that repeat, with their date) and of the **Usual amount besides bills**.
3. Change only what you want, in the field **Usual amount besides bills**. You can leave it empty, so that category
   has no budget and you just follow what you spend.
4. Look at **Unexpected expenses each month**: expenses far above the usual are set apart and averaged there, so
   that one of them does not inflate its category.
5. Check the **Total of the month** and select **Accept all**.
6. Select **See how the month is going**.

Invented example: «Food» has no bills and its usual amount is 300.00 EUR. Caudal shows **Proposed: 300.00 EUR**.
If there were also a bill of 30.00 EUR, it would show 330.00 EUR.

The following months are prepared with these amounts. The **principal of loans** is shown apart: it is not an
expense, only the interest and the fees are.

![First budget proposal](img/budget/01-propuesta.png)

## How the month is going

Open **Month budget**. At the top there are four figures:

- **Spent**: what you have spent so far.
- **Budget**: what is planned for the whole month.
- **Usual by now**: what you would normally have spent at this point of the month.
- **Expected at the end of the month**: where the month would end at this pace.

Below, under **Expenses**, each category has a bar. The **bar** is what is spent, the **solid mark** is what is
usual by now and the **dashed mark** is the budget. A category that goes over is marked **Above the budget**. Under
the bar, a sentence says it in figures. Invented example: «Spent 200.00 EUR of 300.00 EUR. By now it is usual to
have spent 180.00 EUR. The month would end at about 320.00 EUR»: it would go over by 20.00 EUR.

Under **Income** you see what you received against what was expected, and under **Still to come** the bills that
have not arrived yet. If one was expected and has not arrived, Caudal says so and stops counting it.

Use **Previous month** and **Next month** to move. A finished month keeps its budget as it was.

![The current month](img/budget/02-mes.png)

### See the detail of a category

1. Under **Expenses**, select the name of the category.
2. You see its **day by day of the month**, its **Subcategories**, its movements (**See all the movements**) and what
   is **Still to come**.
3. To change its amount: type in **Usual amount besides bills** and select **Save amount**. It applies from that
   month; past months do not change.
4. To cap a subcategory: type it in its **Monthly limit** and select **Save limit**. Empty removes the limit.
5. Select **Back to the month**.

To budget a category that is not in the list, at the end of the current month use **Set the usual amount of a
category**: choose the category, type the amount and select **Save amount**.

### What Caudal asks or proposes

- **Your usual amounts have changed**: if what is usual for a category is now different, select **Update to …** or do
  nothing. Nothing changes until you accept it.
- **Does it come back every year?**: if a month had far more spending or income than usual, answer **Yes, every
  year** or **No**. What was seen only one year is not counted until you say it comes back. You can select **Undo**.
- **Movements set apart as unexpected**: if one is in fact normal, select **Return it to its category**.
- **Data by account**: each account is compared only up to its last data, so that a statement not imported yet does
  not look like saving. If an account has nothing newer, select **It is up to date**.
- **Observations**: at most five, such as a category that grows, a price that rises, two equal charges, many small
  purchases or the bank fees of the year. **See the movements** shows where it comes from; **Do not show again**
  removes it.

If a loan payment is not linked yet, a notice with **Link them** appears at the top. The budget already counts it as
a payment, but you had better link it (see [Loans](20-loans.md)).

### A movement that counts for another month

A bill paid on the 30th may belong to the next month. Caudal uses the value date, or the month it recognises. To
change it:

1. In **Movements**, select **Edit** on the movement.
2. In **Counts for the budget of**, choose the month.
3. Select **Save the budget month**.

It only changes the budget, not the reports or the balances.

### Planned items and movements

The month page includes the **Planned items of the month** and the **Links with your movements**. They take the
place of the former **Planned against actual** screen (see
[Forecast](11-planned-expenses-liquidity.md#planned-and-actual)).

The **Summary** has the card **Budget of this month**, with the link **See the budget**.

## Recurring expenses

It lists everything that is charged again and again, with or without a category, ordered by what it costs a year.
A monthly charge is recognised after three months; a yearly one after two years.

1. Open **Budget** and select **Recurring expenses**.
2. Look at each row: **How often**, **Last charge**, cost **A year** and **Next charge**. If the price has changed,
   you see **Before:** with the previous amount.
3. Select **Review** and choose:
   - **I keep it**.
   - **I am going to cancel it**. If it is charged again, Caudal warns you.
   - **It is not recurring**. It leaves the list.
4. If you make a mistake, select **Undo**.

Invented example: a fee of 12.00 EUR a month is 144.00 EUR a year.

Caudal cancels nothing: you do that with the company. The buttons **CSV**, **XLSX** and **ODS** download the list.

![Recurring expenses](img/budget/03-recurrentes.png)

## Advances to justify

They are for money that is not yours: what an association gives you for a trip, or what you pay for a colleague who
pays you back. It counts neither as your income nor as your spending, and what is pending is taken from your net
worth. Each advance is in one currency only.

### Create the advance and assign movements to it

1. In **Movements**, tick the box of the movements of the advance.
2. Select **Assign to an advance**.
3. In **Advance**, choose one you have, or **New advance**. If it is new, type **Name** and, if you like,
   **Entity or person (optional)**.
4. Select **Assign the selected**.

You can also create it empty in **Budget > Advances to justify**, with **New advance** and **Create the advance**.

![Assign movements to an advance](img/budget/04-asignar-anticipo.png)

### Follow it

In **Advances to justify**, select the name. You see **Received**, **Spent** and **Pending**, and whether what is
pending is **Money of others that you hold** or **Owed to you**.

Invented example: the association pays you 1,200.00 EUR and you pay 780.00 EUR for the hotel. 420.00 EUR of others
are left.

- **Own part**: if a receipt includes something of yours, type how much and select **Save**. That part does count as
  your income or spending.
- **Take it out**: removes a movement from the advance, and it counts again as before.
- **Export to justify the expense**: downloads the movements as **CSV**, **XLSX** or **ODS**.

![An advance](img/budget/05-anticipo.png)

### Close it

1. On the **Close** card, if money is left, choose what happens with it:
   - **I will give them back** or **They will be paid to me**: it stays pending and closes by itself when you assign
     the movement that leaves it at zero.
   - **I keep them, as income of mine** or **I take them on, as an expense of mine**: before you confirm, Caudal shows
     which movements change.
2. Select **Close the advance**.

To undo it, select **Reopen the advance**. **Delete the advance** deletes no movements: they count again as before,
and Caudal tells you how much before you confirm.

## If something goes wrong

- **The proposal has hardly any amounts**: months of data or categories are missing. Import more statements and give
  categories.
- **The month looks like saving and it is not**: look at **Data by account**: a statement is still to be imported.
- **A category looks inflated**: look for a one-off expense and mark it as
  [extraordinary](08-income-expenses.md#extraordinary-movements), or put it in an advance if it was not yours.
- **A bill counts twice**: link it to its planned item or its loan in **Links with your movements**.
- **A closed advance is open again**: one of its movements was deleted or corrected and it no longer adds up to zero.
