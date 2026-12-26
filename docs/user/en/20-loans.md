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
  against the current schedule.

If the change would leave linked payments that no longer fit, the calculation warns you: undo those links first.

## Rate reviews

On the **Rate reviews** tab you type at each review date the value of the index (Euribor, SOFR or another) or the
rate your bank tells you. Caudal never forecasts an index: future reviews keep the last rate. The new rate counts from that date, so it
applies from the next payment on: if the payment of a date already carries the new rate, enter the date of the
payment before it. On a fixed loan, use **Rate applied** for the changes agreed with the bank. If a date passes
without a value, the rate is kept and a warning appears. With «warn before a review» you are told in advance.

## Events

On **Events** you record early repayments (reducing the payment or the term, with an optional fee), interest-only
periods and changes of term. Their date must be that of a payment.

When adding the loan you can set **interest-only payments at the start**: an interest-only period from the
signing, which then appears in **Events** and can be changed there.

### Loans paid out in phases (self-build)

If the bank pays the money out in phases, enter **the whole loan** as the amount and record each later
disbursement in **Events** with the kind **Disbursement**, its date (any day) and its amount. What is paid out at
the signing is the amount minus the later disbursements.

- Only what has been disbursed is owed: the debt goes up on the date of each disbursement.
- The interest of each disbursement is counted by days from its date to the next payment.
- During an interest-only period only interest is paid. Outside it, a disbursement recalculates the payment from
  the next one and keeps the date of the last payment (unless you record an early repayment that reduces the
  term at that payment: then the term is reduced).
- Compare the schedule with the real charges: if they do not match, correct the disbursement or its date, or
  record the rate applied in **Reviews**.

The credit of a disbursement in your account is not income: it is money of the loan. So that it is not counted
as income, give it the category **Between own accounts** (or a rule that sets it).

## Linking payments

Under **Wealth > Payment links** Caudal proposes which charge of the account matches each payment (by date and
amount). Nothing is linked until you accept it. Once linked, **only the interest and fees count as expense**; the
principal is not an expense. If the charge differs from the schedule, Caudal marks it and you can record the
review. After confirming a statement of the charge account, the result says how many payments can be linked.

When some payments are already linked, Caudal prefers the charges with the same concept as those: a card payment
or a transfer of a similar amount no longer leaves the payment in doubt. A charge of the same loan with another
concept, such as a fee, is not preferred. So it helps to link the first doubtful payment by hand.

While a movement is linked you cannot change its amount, currency, account or type; undo the link first. In
**Movements** it carries the «loan payment» label.

## Forecast and sensors

Future payments are part of the **Forecast** if the loan is included; if you also have a planned item for the same
payment, **Forecast** warns you so that it is not counted twice, and lets you deactivate it or say that it is another
expense. A payment made before its date is no longer planned once you link it with its movement. Deposit maturities are shown in their month as your
own money.

The MQTT sensors for net worth, outstanding debt and days to the next review are off (see
[MQTT sensors](12-mqtt.md)).
