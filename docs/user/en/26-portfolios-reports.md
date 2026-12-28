# Portfolios and reports

A portfolio puts together positions of one or several accounts to follow them as a whole, with targets of their own.
The reports answer questions about what you hold: where the gain comes from, what it costs, how much it can fall.
Caudal works out and compares. It does not recommend what to buy or sell, and it does not work out the tax you have
to pay. You give the orders at your institution.

Everything is in **Portfolios**, with three tabs: **Positions**, **My portfolios** and **Reports**.

## Create a portfolio

You need to be an administrator.

1. Open **Portfolios** and select the tab **My portfolios**.
2. Under **Proposed portfolios** there is one for each securities account without a portfolio. Change the name if you
   like and select **Create this portfolio**.
3. Or select **New portfolio**, type the name and select **Create portfolio**. Then choose its positions under
   **Positions of the portfolio** and select **Save positions**.

Each position of an account is in one portfolio at most. Funds are shown apart from shares and ETFs.

![My portfolios](img/portfolios/01-carteras.png)

## Set targets

The target is the share of the portfolio that you want in each position.

1. Open the portfolio and go down to **Targets**.
2. Type the percentage of each instrument. Leave all empty, or make them add up to exactly 100.
3. Under **More options** you can set the **Minimum amount per order**, the **Account that receives the money** and
   the answer to **Switch without being taxed**.
4. For an instrument you do not have yet, use **Add an instrument you do not hold yet**.
5. Select **Save targets**.

Invented example: 50 in a world fund, 30 in fixed income and 20 in a money market fund add up to 100.

**Settings of the portfolio** has the margin: how far a position may stray before it shows as **Outside the margin**.
It is the smaller of **Margin in points** and **Margin as part of the target (%)**. There you also choose the
**Reference to compare with** and the **Maximum cost to reduce a share or ETF**. Select **Save settings**.
**Archive portfolio** lets its positions go; **Delete portfolio** deletes it, but the movements stay. An archived one comes back with **Restore portfolio**.

![Targets of a portfolio](img/portfolios/02-objetivos.png)

## Money to add

It shares out an amount among the positions to come nearer to the targets, without selling anything.

1. Open the portfolio, tab **Share-out**.
2. Under **Money to add**, type **Amount** and select **Work it out**.
3. Read how much goes to each position, with the units, the **Fee** and the weight before and after.

Invented example: you have 6,000.00 in A and 4,000.00 in B, with targets 50 and 50, and you add 1,000.00. All of it
goes to B, which ends at 5,000.00. A, already above its target, gets 0.00.

The amount is not saved. The figures are approximate: the order will be at another price. **Old price** warns that
you had better update the prices first.

![Money to add](img/portfolios/03-aportar.png)

### Back to the targets

Below, **Back to the targets** says how much you would have to add for everything to be within its margin, and
**Distance from the targets** how far each position is.

- If your country allows switching funds without tax (chosen in **Settings**), **With switches between funds** shows
  from which fund to which one the money would move.
- For what is above its target and is not switched (shares and ETFs), select **Look at reducing what is above its
  target and is not switched**: it compares **Leave it as it is** with **Reduce it**, with the gain, the fee and the
  estimate of the tax. It needs the percentage from **Settings**.

## Reports

The tab **Reports** has seven questions and a summary page. At the top you choose **What to look at** (everything, a
portfolio, an institution or a holder) and, where it makes sense, the **Period**. Select **Show**. No report changes
anything.

| Report | Question |
| --- | --- |
| **Result** | Where has what I gained come from? It separates the instrument from the currency. |
| **Comparison** | How would the same money have done in something simpler? |
| **Share-out** | How much goes to each position to keep my targets? |
| **Sale and switch** | What happens if I take money out? |
| **Costs** | What do I pay each year? |
| **Falls** | How much can I lose? |
| **Concentration** | Do I depend too much on something? |

**Portfolio review** puts the seven answers on one page, with the button **Print**.

![Portfolio review](img/portfolios/05-revision.png)

### Compare with a reference

1. In **My portfolios**, under **References to compare with**, select **New reference**.
2. Choose **Mix of instruments** (with their weights, readjusted each year) or **Fixed yearly rate**, such as the one
   of a deposit.
3. Select **Save reference** and choose it in the **Settings of the portfolio**.

In a mix, use accumulating funds: the price of a distributing fund leaves out its dividends.

### Money to take out

1. Open the report **Sale and switch**.
2. Under **From**, choose where from. Type **Amount** and select **Work it out**.
3. You see the gain or loss that each position would leave, counting the oldest purchases first.

**The estimate of the tax uses the percentage you write in the settings. It is not your tax return.** Without a
percentage there is no figure. Pension plans are left out. A position that is not big enough says **Not enough**.

![Money to take out](img/portfolios/04-sacar.png)

## Data you write yourself

- **Broker fee**: in the securities account, **Broker fee per order**; type the fixed fee, the percentage and the
  minimum, and select **Save fee**.
- **Yearly cost**: on the page of a fund or ETF, **Yearly cost (%)** and **Save yearly cost**.
- **Past prices**: on the page of the instrument, **Past prices from a file** (see [Prices](07-prices.md)).
- **Settings > Portfolios and reports**: percentage to estimate the tax, whether your regime is the common one, months
  around a loss, deposit guarantee, concentration limit and losses of earlier years. Select **Save portfolio
  settings**.

## If something goes wrong

- **«Save targets» is greyed out**: the sum is not 100 or a box has more than two decimals. When you open a portfolio
  that already had targets, the figures may show four decimals: type them again.
- **It says «Not known»**: something is missing (a price, the tax percentage or a reference). The text next to it
  says which.
- **A figure says «Estimated cost»**: part of the position was entered with a cost that is an estimate.
- **A position is not in the portfolio**: it is in another one. Each position can only be in one.
