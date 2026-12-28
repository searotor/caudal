# Savings and projection

The **Savings and net worth** screen answers one question: how much your wealth grew each month, how much
of that is due to what you save and how much to the return of your investments. It also includes a
projection, which is a **simulation** with assumptions that you choose.

## The wealth bridge

Each month, the change in household wealth (`ΔV`) is split into three parts:

- **Savings (S)**: what comes in minus what goes out in income and expenses (see
  [Income and expenses](08-income-expenses.md)).
- **Returns (R)**: the gain of your investments in the month, not counting the interest and fees that are
  already in savings.
- **Other (X)**: movements that are neither savings nor returns: internal categories, adjustments, unpaired
  transfers and contributions from accounts without cash-flow tracking. If everything is recorded properly,
  it is usually close to zero. If not, it is the hint to review.

The identity is exact: **ΔV = S + R + X**. The screen shows the three parts as stacked bars per month and
the sum of the last 12 months. It shows no "growth percentages" when wealth did not rise.

### Invented example

In one month, wealth goes from 50,000.00 to 51,600.00 (ΔV = 1,600.00). The parts are:

| Part | Amount | Origin |
| --- | --- | --- |
| Savings (S) | 1,246.20 | Income 2,501.20 minus expenses 1,255.00. |
| Returns (R) | 353.80 | The gain of the month (350.00) plus 3.80, which is the account results (interest minus fees) already included in savings. |
| Other (X) | 0.00 | An internal transfer of 300.00 and its fund purchase cancel out. |

Check: 1,246.20 + 353.80 + 0.00 = 1,600.00.

## The projection (simulation)

The projection extends your current wealth with a constant monthly saving and an annual return that you
decide. Starting from the wealth at the close of the last complete month:

- Each month, wealth grows at the equivalent monthly return (the annual rate spread over months,
  compounded) and the monthly saving is added.
- The **monthly saving** comes from the estimated scenario of the
  [forecast](11-planned-expenses-liquidity.md): the monthly average of what your planned items leave over in the next
  12 months (income minus expenses), plus the monthly average of what is usual and not planned, which comes from the
  estimate of the [budget](25-budget.md), with the whole payment of the loans. On the screen you choose a window of
  **3 or 12 months** for that average. If there is not enough history for the chosen window, there is no projection.
- The **assumed annual return** is 3.00% by default, between −20% and 20%.
- The **horizon** goes from 12 to 600 months (120 by default).
- The chart always draws the same series with a 0% return next to it, so you can see how much the return
  contributes and how much the saving does.

With a starting wealth of 10,000.00, a monthly saving of 500.00 and a return of 1% a month, wealth after
three months is 11,818.06. Without return it would be 11,500.00.

Next to the chart this text is always shown:

> Simulation with constant assumptions chosen by you. It is not a forecast or investment advice; the actual
> return varies and can be negative.

The projection is not a forecast, nor advice, nor a guarantee. Markets do not return a constant rate. Use it
to compare scenarios, not to decide on your own.

## Adjusting the assumptions

The projection controls (average saving, return and horizon) can be changed on the screen without saving
anything. To keep them, save them in **Settings > Savings projection**, where the default horizon and savings
window also are.
