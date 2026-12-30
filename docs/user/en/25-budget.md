# Automatic budget

The budget of the month answers two questions: how much you will save this month and where the money goes. Caudal
proposes an amount for each category from your movements. You accept it or change it. Caudal never changes on its own an
amount you have accepted.

This chapter also covers **recurring expenses** and **advances to justify** (someone else's money that goes through
your accounts). All three are in the **Budget** menu.

## The first time

Before you start, import your statements and [set a category](09-categories-rules.md) on what you can. With less than 3
full months of movements, Caudal only proposes the bills. With less than 6, the amounts carry the **Provisional** mark.
You have to be an administrator to save.

1. Open **Budget** and choose **Month budget**. You will see **Your budget is ready**, with what you would save each
   month.
2. Change only what you want. Each amount is **all** you want to spend in that category in a normal month, bills
   included.
3. If you have a goal, write it in **I want to save** and select **Spread the cut**. Caudal lowers the **Day to day**
   categories in proportion and leaves the fixed expenses alone. **Back to the usual** undoes it.
4. Select **Save from this month on**.

The next months are prepared with these amounts. To come back to this screen, select **Adjust amounts** on the page of
the month.

![First proposal of the budget](img/budget/01-propuesta.png)

## How the month is going

Open **Month budget**. Savings come first: **At this pace you will save …**, and whether that is more or less than your
budget worked out. The bar shares your income among **Spent**, **Still to spend** and **Savings**.

Below it, **Savings of each month** compares the last months. Those that hang below the line are months in which you
spent more than you earned.

![The current month](img/budget/02-mes.png)

### The day-to-day glasses

Each **Day to day** category is a glass. The more you spend, the fuller it gets:

- The **dashed line** is what you usually have spent by this day of the month.
- **Heading … over** says that, at this pace, the month would end above the amount.
- When the glass spills, you have already spent more than you wanted: **Over by …**.
- In the next months, **… more than usual** points out a dear month for a reason Caudal knows, such as an insurance or the
  Christmases of other years.

Invented example: you have set 300.00 EUR for «Food» and have spent 200.00 EUR by the 18th. The glass is two thirds
full. If you usually end at 320.00 EUR, it will say «Heading 20.00 EUR over».

**Unexpected expenses** is one more glass: the same amount every month for expenses far above the usual, which are set
apart from their category so that they do not inflate it. Caudal proposes the average of the last 12 months. What you do
not use stays as savings.

**Fixed expenses** holds the categories that are almost all bills, with what is paid and what is still to come. The
**principal of the loans** is told apart: it is not an expense, only the interest and the fees are.

### Changing an amount

1. Choose the category.
2. Move the slider, write the amount or pick one of the suggestions, such as **Usual** or **10 % less**. Caudal tells you
   at once how much more or less you would save, and how many of the last months went over that amount.
3. Select **Save from this month on** to use it in the next months too, or **Only this month**.

Past months do not change. The same panel has the **Latest expenses** and what is **Still to come**.

![Changing the amount of a category](img/budget/06-importe.png)

### Dear months

When a month also has something that does not come every month, Caudal adds it in that month alone. In the next months it
says so at the top, with the categories; in the current one you will see it when you select the category. Invented example: 40.00 EUR a month in «Insurance» and a premium of 380.00 EUR in November. November
will have 420.00 EUR and December will go back to 40.00 EUR. If you disagree, change the amount with **Only this month**.
With **Save from this month on**, an amount between that of a normal month and that of this one only takes from this month;
the others stay as they were.

### When the budget is more than your income

Caudal says it at the top, in red: **With this budget you will spend … of your net worth**. It is not an error: some
months are like that. It means that the difference comes out of what you had already saved.

### An expense of a single month: a trip

1. Select **Add an item**.
2. Write the **Name**, the amount and the **Month**, and select **Add**.
3. When the expenses arrive, open the item, mark its own in **Expenses of this item** and select **Save**. They no longer
   count in their category of the budget, so that they are not counted twice. In the reports they stay where they were.

The expenses you can mark are those of its month, those of the current one and the largest of the six months before, in
case you paid something in advance. When its month is over the item can no longer be changed, only removed.

**Remove the item** deletes it, and its expenses go back to their category.

![An item of a single month](img/budget/07-partida.png)

### Other months

**Previous month** and **Next month** change the month. A month that is over keeps its budget as it was. You can already
prepare the amounts of the next ones.

### When a statement is missing

Each account is compared only up to its latest data, so that a statement not imported yet does not look like savings.
When one lacks days, the end of the page says which. Select **Import** or, if it has nothing newer, **It is up to date**.

### The detail of a category

1. Choose the category and, in the panel, **See everything: movements, subcategories and limits**.
2. You will see the **Day by day of the month**, its **Subcategories** and its **Movements**.
3. To put a cap on a subcategory, write it in its **Monthly limit** and select **Save limit**. Empty removes the limit.
4. If an expense set apart as unexpected is a normal one, select **Return it to its category**.

### A movement that counts in another month

A bill paid on the 30th may belong to the next month. Caudal uses the value date, or the month it recognises. To change
it:

1. In **Movements**, select **Edit** on the movement.
2. In **Counts for the budget of**, choose the month.
3. Select **Save the budget month**.

It only changes the budget, not the reports or the balances.

### Where the rest is

- **What comes back every year, and the questions**: in [Recurring expenses](#recurring-expenses).
- **Which movement paid each planned item**: in **Forecast**, tab **Planned and actual** (see
  [Forecast](11-planned-expenses-liquidity.md#planned-and-actual)).
- **Categories that grow and small purchases**: in **Reports**, tab **Breakdown**.
- **Payments of a loan not linked**: in **Loans**.
- The **Summary** has the card **Budget of this month**, with the link **See the budget**.

### If you come from 1.1.0

The amount of a category used to be besides the bills. Now it includes them. When you update, Caudal converts what you
accepted so that none of those categories changes its total. Invented example: 800.00 EUR of rent and 40.00 EUR besides
become 840.00 EUR. The months that are over do not change.

If you had bills that Caudal took for possible yearly expenses, it now knows that they are monthly, but it leaves your amount
alone: that category may fall short. Choose it and select **Usual**.

## Recurring expenses

It lists everything that is charged again and again, with or without a category, ordered by what it costs a year.
A monthly charge is recognised after three months; a yearly one after two years. The
bills of a company go together even if the bank changes their number every month.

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

**Does it come back every year?** If a month had much more spending or income than usual, answer **Yes, every year** or
**No**. What was seen in one year only is not counted until you say that it comes back. You can select **Undo**.

**Is it the same monthly bill?** If the exact same amount comes back three months in a row or more, on similar days and with
a text that changes a little, Caudal asks. **See the texts** shows the charges.

- **Yes, it is monthly**: joins those texts and recognises the next ones by itself, even if the text changes again or the
  amount goes up a little (up to 10%), if the text repeats at least two words, such
  as the full name of the company. With only one, the amount has to be the same.
- **No**: it does not ask again.

Two equal charges in the same month are two different bills: Caudal does not join them. You can change the join in **Reports >
Counterparties > Manage counterparties**. Invented example: 61.20 EUR on the 6th of January, February and March, with «Seguros
Quimera ABKQ», «Seguros Quimera TRMN» and «Seguros Quimera PLOW».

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
- **The month looks like saving and it is not**: look at the end of the page to see whether an account lacks data, and
  import its statement.
- **A category looks inflated**: look for a one-off expense and mark it as
  [extraordinary](08-income-expenses.md#extraordinary-movements), or put it in an advance if it was not yours.
- **A bill counts twice**: link it to its planned item in **Forecast**, tab **Planned and actual**, or to its loan.
- **A fixed expense shows in Day to day**: Caudal decides from your bills; with more months of movements it moves by itself.
- **A closed advance is open again**: one of its movements was deleted or corrected and it no longer adds up to zero.
