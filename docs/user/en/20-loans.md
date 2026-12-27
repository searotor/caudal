# Loans and payment links

Under **Wealth > Loans** you record mortgages and other loans. Caudal calculates the repayment schedule from the
conditions you type; **it is not your bank's schedule**, so compare the two (it can be exported to CSV and XLSX).

## Adding a loan

The form has the conditions (amount, signing date, first payment, number of payments, frequency, system and day
count), the interest rate, the charge account and the holders. Systems: French (constant payment), German
(constant principal), bullet (interest only and principal at the end) and the US fixed and ARM ones. The rate can
be fixed, variable or mixed, with spread, review frequency, minimum and maximum (for ARM, its three caps).

If the payments fall on the last day of each month (28 or 29 February, 31 March, 30 April...), tick **Every
payment on the last day of the month**; it is proposed when the first payment falls at the end of a month. You
can add a loan signed years ago: the schedule starts at the signing.

Some banks count the interest of the interest-only payments by actual days (Actual/360) and that of the full
payments by 30/360. For that case, choose **Day count of the interest-only payments**. By default it is the same
as the loan's, and you can change it on a loan already created without redoing disbursements or reviews.

Then, on the loan page, link the assets the loan pays for: all of them with their share of the debt, or none to
split it in proportion to their value.

## Before saving

When the form is complete, or with its button, Caudal calculates without saving anything:

- for a new or edited loan, **the first payment and the total interest**, with the date of the last payment;
- for a rate review, **the resulting rate** (with any minimum, maximum or cap applied) and the payment before and
  after;
- for an early repayment, an interest-only period or a change of term, **the difference in interest and term**
  against the current schedule. For an early repayment you also see the principal it reduces, the interest up to
  that date, the charge to expect and the next payment.

If the change would leave linked payments that no longer fit, the calculation warns you: undo those links first.

## Rate reviews

On the **Rate reviews** tab you type at each review date the value of the index (Euribor, SOFR or another) or the
rate your bank tells you. Caudal never forecasts an index: future reviews keep the last rate. The new rate counts from that date, so it
applies from the next payment on: if the payment of a date already carries the new rate, enter the date of the
payment before it. On a fixed loan, use **Rate applied** for the changes agreed with the bank. If a date passes
without a value, the rate is kept and a warning appears. With «warn before a review» you are told in advance.

## Events

On **Events** you record early repayments, interest-only periods, changes of term and disbursements. An
interest-only period or a change of term starts on the date of a payment; an early repayment or a disbursement can
be any day after the signing.

When adding the loan you can set **interest-only payments at the start**: an interest-only period from the
signing, which then appears in **Events** and can be changed there.

### Early repayments

Enter the date, the amount, the fee if there is one, and whether to reduce the payment or the term. If the date falls
between two payments, also choose when your bank charges the **interest up to that date**:

- **In the next payment**: the whole amount reduces the debt and the next payment carries the interest of both parts of
  the period.
- **At once, taken from the amount**: the amount pays the interest first and the rest reduces the debt.
- **At once, in a separate charge**: the whole amount reduces the debt and the interest comes in another charge.

To **repay the whole loan**, press **All that is owed on that date**. The interest is always charged at once and there
are no more payments. During an interest-only period you can repay the whole loan or reduce the payment, but not the
term.

### Loans paid out in phases (self-build)

If the bank pays the money out in phases, enter **the whole loan** as the amount and record each later
disbursement in **Events** with the kind **Disbursement**, its date (any day) and its amount. The
**initial disbursement**, the one at the signing, is not entered: it is the amount minus the later disbursements.

- Only what has been disbursed is owed: the debt goes up on the date of each disbursement.
- The interest of each disbursement is counted by days from its date to the next payment.
- During an interest-only period only interest is paid. Outside it, a disbursement recalculates the payment from
  the next one and keeps the date of the last payment (unless you record an early repayment that reduces the
  term at that payment: then the term is reduced).
- Compare the schedule with the real charges: if they do not match, correct the disbursement or its date, or
  record the rate applied in **Reviews**.

### Linking the movements of the events

The **Movement** column of **Events** says which credits or charges of your accounts belong to each disbursement and
each early repayment:

- **Proposed**: one movement matches. Press **Accept** or **Dismiss**. When several disbursements are proposed, one
  button links them all.
- **Several possible**: press **Choose** and decide yourself.
- **Not linked**: none was found. It is not an error: the money may have gone straight to the seller. With **Choose the
  entry** or **Choose the charges** you look among the movements of 60 days before and after, in any account in the
  currency of the loan, and mark from one to ten. While you mark them you see the sum and what is missing.

Nothing is linked until you accept it. Once linked:

- the credit of a **disbursement** no longer counts as income, because it is money of the loan. You do not have to give
  it a category;
- of the charges of an **early repayment**, whole or partial, only the interest and the fee count as expense.

**Choose others** replaces the linked movements and **Undo** removes the link of all those of that event. A linked disbursement
or early repayment cannot be deleted until you undo its link.

## Linking payments

Under **Wealth > Payment links** Caudal proposes which charge of the account matches each payment (by date and
amount). Nothing is linked until you accept it. Once linked, **only the interest and fees count as expense**; the
principal is not an expense. If the charge differs from the schedule, Caudal marks it and you can record the
review. After confirming a statement of the charge account, the result says how many payments can be linked, and
how many disbursements and early repayments can be linked on **Events**: **Payment links** only has the payments.

When some payments are already linked, Caudal prefers the charges with the same concept as those: a card payment
or a transfer of a similar amount no longer leaves the payment in doubt. A charge of the same loan with another
concept, such as a fee, is not preferred. So it helps to link the first doubtful payment by hand.

While a movement is linked you cannot change its amount, currency, account or type; undo the link first. In
**Movements** it carries a label that says whether it is a payment, a disbursement, an early repayment or the
repayment of the whole loan.

## Forecast and sensors

Future payments are part of the **Forecast** if the loan is included; if you also have a planned item for the same
payment, **Forecast** warns you so that it is not counted twice, and lets you deactivate it or say that it is another
expense. A payment made before its date is no longer planned once you link it with its movement. Deposit maturities are shown in their month as your
own money.

The MQTT sensors for net worth, outstanding debt and days to the next review are off (see
[MQTT sensors](12-mqtt.md)).
