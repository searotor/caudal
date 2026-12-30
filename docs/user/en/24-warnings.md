# Caudal warnings

Caudal warns you when a piece of data is missing, does not match or needs a look. This chapter gathers the warnings
of the interface, with their exact text, and explains where each one appears, what it means and what you can do. It
describes version `1.1.2`. "N" and "…" stand for a number, a name or a date.

A warning does not change your data: Caudal shows it and you decide. There are three kinds:

- **For information.** It explains how something was done. You do not have to do anything.
- **Check.** The figures may not be exact until you look at it.
- **Action needed.** Something only you can provide is missing: until then, a figure is left out or a step cannot be
  finished.

**Errors** (codes that start with `E_`) stop an operation and are not listed here: see the
[table of error codes](16-troubleshooting.md#error-code-table). The warnings of the server start are in
[Startup codes](16-troubleshooting.md#startup-codes).

## Where to start

If several appear at once, this order saves work, because some of them solve others:

1. Missing **exchange rates**: they leave whole accounts out of the figures.
2. **Imports** waiting in preview.
3. Undecided **transfers and charges**: they can count the same money twice.
4. **Differences with the bank**.
5. **Prices** to review or out of date.
6. **Categories** and **interest** questions left unanswered.

## Summary: the "Warnings" box

It only appears when there is something to say. The Summary is recalculated when the data change, so a warning goes away when its cause is solved.

Each warning links to the screen where it is solved. If it is about particular instruments, loans, assets or indices, it names the first three and says how many more there are.

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Some prices are out of date. Values use the last known price." | Summary, **Warnings** box | The last price of a position is older than the business days set in **Settings > Days before a price is considered old** (5 by default). | **Check.** Download the prices in **Portfolios** or type one by hand. It is normal for funds that publish late. |
| "Some exchange rates are out of date or missing." | Summary, **Warnings** box | The exchange rate in use is more than 7 days old, or one is missing for some item. | **Check.** Enable the European Central Bank in **System > Price providers**, or wait for the next download. See [Prices](07-prices.md). |
| "An exchange rate is missing for …, so the accounts that need it are left out of the figures. Enable the exchange rate source or wait for the next download." | Summary, Accounts and the account page | There is no rate for that currency. Net worth and returns leave those accounts out, so they look lower. | **Action needed.** Enable the European Central Bank in **System > Price providers**, or wait for the next download. See [Prices](07-prices.md). |
| "Some positions have no price and are valued at cost or left out." | Summary, **Warnings** box | An open position has no price at all: the one of its last operation or its cost is used and, if there is none, it adds nothing. | **Action needed.** On the instrument page, [link it to a provider](07-prices.md#linking-an-instrument-to-a-provider) or type a price. |
| "There are transfers without a counterpart." | Summary, **Warnings** box | One leg of a transfer between funds has no other half. The other account may still have to be imported. | **Check.** Import the other account and match both sides in [Possible transfers](04-importing-files.md#possible-transfers). |
| "A transfer group no longer meets its rules and is ignored: its legs count as unpaired. Undo it and match it again." (`W_TRANSFER_GROUP_INVALID`) | Summary, **Warnings** box | A transfer made of several parts no longer meets its rules because one of its movements changed. The warning gives their numbers. | **Action needed.** Undo it in **Possible transfers > Applied** and match it again. |
| "N prices are waiting for review." | Summary, **Warnings** box | A new price is more than 25 % away from the previous one. It is not used until you decide. | **Action needed.** Compare it with the source and accept or discard it in **Prices to review**. See [Prices to review](07-prices.md#prices-to-review). |
| "N imports are waiting in preview." | Summary, **Warnings** box | You uploaded a file and neither confirmed nor discarded it. None of its movements has been saved. | **Action needed.** Open it in **Data tools > Import**, in the history, and confirm or discard it. |
| "N price sources are failing." | Summary, **Warnings** box | The last download attempt of that source failed. The last good price is still used. | **Check.** Wait a day. If it goes on, look at the code on the instrument page and see [A price is not updated](16-troubleshooting.md#a-price-is-not-updated). |
| "N instruments are not updated because their price provider is disabled." | Summary, **Warnings** box | They have a source, but its provider is off. | **Action needed.** Enable it in **System > Price providers**, or set another source. |
| "N reconciliations have differences pending." | Summary, **Warnings** box | The last check of an account against the bank does not match. | **Action needed.** Open it in **Data tools > Reconciliation** and follow [Resolving a difference](06-reconciliation.md#resolving-a-difference). |
| "A rate review is coming soon." | Summary, list and page of the loan | The rate review of a loan is closer than the days you set for the reminder. | **For information.** When the lender tells you the rate, record it in the **Rate reviews** tab. |
| "A rate review has passed without its index value; the previous rate is kept." | Summary, list and page of the loan | The review date has passed and you have not recorded the index or the new rate. Payments and debt use the previous one. | **Action needed.** Record the review. See [Rate reviews](20-loans.md#rate-reviews). |
| "The debt on an asset is higher than its value." | Summary, **Warnings** box | The loans linked to an asset add up to more than its estimated value. It may be real or come from an old valuation. | **Check.** Check the valuation of the asset and its linked loans. |
| "N loan payments of the last 60 days are not linked to their charges." | Summary, **Warnings** box | Some payments fell due without the bank charge that pays them. Without the link, the principal counts as an expense. | **Check.** Link them in **Wealth > Payment links**. See [Linking payments](20-loans.md#linking-payments). |
| "N advances that were closed no longer add up to zero." | Summary, **Warnings** box | A movement of a closed advance was deleted or corrected, and the advance is open again. | **Action needed.** Check it and close it. See [Advances](25-budget.md#advances-to-justify). |
| "N index points are waiting for review." | Summary, **Warnings** box | A downloaded point of an index moves more than 25 % and is not used. | **Action needed.** Accept or reject it in **Wealth > Indices**. |

## Summary: the "Pending" box

This is the to-do list. Each line links to the page where it is solved.

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "N movements without category" | Summary, **Pending** box | Those movements count as income or expenses, but without a category. | **Check.** Assign one or create a rule. See [Categories and rules](09-categories-rules.md#uncategorised-movements). |
| "N possible transfers not matched" | Summary, **Pending** box | In the last year some movements look like a transfer between your accounts. Until accepted, they inflate income and expenses. | **Check.** Accept or dismiss each proposal in [Possible transfers](04-importing-files.md#possible-transfers). |
| "N accounts with interest of unknown withholding" | Summary, **Pending** box | Caudal does not know whether the bank pays the interest with the withholding already taken off. | **Action needed.** Answer the question in **Wealth > Interest**. It is asked once per account. |
| "N accounts whose interest and withholdings do not match in …" | Summary, **Pending** box | In an account that charges the withholding apart, what was found is not what its interest should have. There is one line for this year and another for the previous one. | **Check.** The link opens the card with the interest that causes the difference. See [Interest and withholdings that do not match](21-deposits.md#interest-and-withholdings-that-do-not-match). |
| "N deposit maturities to confirm" | Summary, **Pending** box | An entry has arrived that looks like the maturity of a deposit. | **Action needed.** Confirm it in **Wealth > Deposits**. See [The maturity](21-deposits.md#the-maturity). |
| "N portfolios not checked with the bank lately" | Summary, **Pending** box | More than 3 months, or the period you set, have passed since the last check, or you never made one. | **Check.** Press **Check** in the account. The period is in **Settings > Reconciliation tolerances**; 0 turns the reminder off. |
| "Not reliable yet:"<br>"Months marked with * may change:" | Summary, savings of the month and chart of the last 6 months | That month has movements without category or undecided transfers, and its savings may change. | **Check.** Use the link next to it: it opens only the movements of that month. |

## Budget, advances and portfolios

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "With this budget you will spend … of your net worth" or "This month you will spend … of your net worth" | **Month budget** | The expenses of the month are more than your income: the difference comes out of what you had already saved. | **For information.** It may be a dear month. If it is not, lower some amount. |
| "Over by …" | **Month budget**, a category | You have already spent more than its amount. | **For information.** Choose the category to see its expenses or change the amount. |
| "Heading … over" | **Month budget**, a category | At this pace, the category would end the month above its amount. | **For information.** There is still time to slow down. |
| "…: without data since …." | **Month budget**, at the end | An account lacks days, and the month is compared only up to there. | **Check.** Import its statement or select **It is up to date**. |
| "N movement looks like the payment of a loan and is not linked yet. The budget already counts it as one: only the interest is an expense." | **Loans** | A charge looks like a payment that is not linked. | **Check.** Select **Link them**. |
| "Expected and not arrived, so it is no longer counted:" | **Month budget**, when you choose the category | A planned bill has not shown up. | **Check.** Make sure you imported the statement. |
| "The last month is left out of the usual amounts, because an account is not loaded to its end. Import its statement to count it." | **Adjust amounts** | An account only has data up to the middle of a month. | **Check.** Import the statement. |
| "There are too many movements with the same amount to check all of them against your planned items and loans: something may be counted twice. Link them by hand." | **Adjust amounts** | Caudal cannot pair them all by itself. | **Check.** Link them in **Forecast > Planned and actual**. |
| "Provisional" | **Adjust amounts** | There are less than 6 full months of movements. | **For information.** The figures improve with more months. |
| "You were going to cancel …, and it has been charged again: … on …." | **Recurring expenses** | A charge you meant to cancel has arrived. | **Action needed.** Claim it from the company or change your answer. |
| "Old price" | Portfolio, **Money to add** | The price used is not recent. | **Check.** Download the prices before you give the order. |
| "Outside the margin" | Portfolio, **Share-out** | A position is further from its target than the margin. | **For information.** Caudal recommends nothing: you decide. |

## Prices, exchange rates and portfolios

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Old price" | Instrument page | The price in use is older than the days set in Settings. | **Check.** Download the prices or type today's. |
| "No price: valued at the last operation" | Instrument page | There is no price, so the one of your last purchase or sale is used. | **Action needed.** Link a provider or type a price. |
| "Old exchange rate" | Instrument page | The exchange rate is more than 7 days old. | **Check.** Enable the European Central Bank in **System > Price providers**, or wait for the next download. See [Prices](07-prices.md). |
| "Failing"<br>"No source" | Portfolios, **Price source** column | "Failing": every source of the instrument fails. "No source": it has none. | **Check.** Use the filters at the top to list them together. An instrument without a source takes prices by hand or from a CSV file. |
| "Provider disabled"<br>"Old price" | Portfolios, **Price source** column | "Provider disabled": nobody downloads its prices. "Old price": the source answers, but with no recent prices. | **Check.** Enable the provider. If the price is old, wait a few days or add a second source. |
| "Pending confirmation" | Instrument page, **Price sources** | A proposed source is not used until an administrator confirms it. | **Action needed.** Check that it is the same product and currency, and confirm it. |
| "N prices jump more than 25 percent and wait for your review on the page of their instrument." | After downloading prices | Those prices are stored apart and not used. | **Action needed.** Review them on the page of each instrument. |
| "Some providers failed:"<br>"The daily request limit was reached for:" | After downloading prices | The provider did not answer properly, or you reached the daily limit of requests. | **For information.** Try again tomorrow. The limit is in **Price providers**. |
| "No new prices: the providers answered, but they have nothing newer." | After downloading prices | You already have the latest they offer. | **For information.** Nothing. |
| "No price was downloaded: no provider could be asked." | After downloading prices | Below it says why for each provider. | **Check.** See the next three rows. |
| "Not asked because the provider is disabled. Enable it in System > Price providers: …" | After downloading prices | The provider is off, or Caudal turned it off because it rejected the key. | **Action needed.** Enable it; if it rejected the key, enter it again. |
| "Not asked yet for some instruments because it failed several times in a row: …" | After downloading prices | Caudal waits a few days before trying again. | **Check.** Look at the failure on the instrument page. |
| "Not asked again today, to leave requests for the daily download: …" | After downloading prices | Few requests of your plan are left. | **For information.** The daily download will ask. |
| "Nothing to download: an instrument is downloaded only with a confirmed, enabled price source and an open position or a place in the watch list." | After downloading prices | No instrument meets the conditions to be downloaded. | **Check.** Confirm a source, or watch the instrument. |
| "The price download is off. Turn it on in the settings." | After downloading prices | The download is off in Settings. | **Action needed.** Turn it on if you want automatic prices. |
| "Unofficial interface"<br>"No key" | **Price providers** | The provider has no official interface and may stop working, or needs a key you have not entered. | **For information.** Enter the key if you are going to use it. |
| "The splits of an instrument disagree between accounts, so the positions cannot be calculated. The instruments are listed below."<br>"The splits of this instrument disagree between accounts, so the position, the chart and the returns cannot be calculated. Check the splits recorded in each account." | Portfolios and instrument page | The same split is recorded with a different date or ratio in two accounts. | **Action needed.** Correct the wrong split in **Movements**. |
| "Left out for lack of an exchange rate" | Portfolios | Group with the instruments of the accounts that cannot be valued. | **Action needed.** Enable the European Central Bank in **System > Price providers**, or wait for the next download. See [Prices](07-prices.md). |
| "Unreliable" | Summary and instrument, table of returns | On some day of the period the starting value was negative and the percentage is not meaningful. | **Check.** Look for movements missing at the start of the period. Look at the gain as an amount, not at the percentage. |
| "Some positions in transit have no known cost yet: their value is counted, but not their cost or gain." | Portfolios | A transfer has left one fund and has not reached the other yet. | **For information.** Import the incoming side when your institution publishes it. |

## Importing files

They appear in the preview, before anything is saved, next to their code. See [Review the preview](04-importing-files.md#step-2-review-the-preview).

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "This file is not of the type the chosen profile was made for. For example, a bank's .xls is often a web page, and a profile made from the file converted to .xlsx does not read it." | **Data tools > Import**, when choosing the file | The file and the profile are of different types. | **Action needed.** Press **Adapt the profile to this file**: it makes a copy and does not change the original. |
| "The deduplication discards … of the rows (W_DEDUPE_HIGH). This usually means the file overlaps a previous import. Check the counts above before continuing." | Import preview | More than 1 % of the rows were already in Caudal. It is normal when statements overlap; it is not if you uploaded the same file twice. | **Action needed.** Look at how many rows are new and tick **I have seen it and I want to continue**. The repeated ones are not saved again. |
| "This row is identical to another one of the file and was kept as a separate movement." (`W_DEDUPE_ORDINAL`) | Import preview | The file has two identical rows, for example two coffees at the same price on the same day. | **Check.** If the bank repeated it by mistake, exclude one of the two. |
| "The account already has an opening balance from an earlier import, dated after the start of this statement (W_OPENING_MOVABLE). If you do not move it, the opening balance of this file is not created and the balance may not match. If this statement starts at zero, moving it removes it." | Import preview | You are importing an older statement than the first one you loaded. | **Action needed.** Tick **Move the opening balance to the start of this statement**. See [An older statement](04-importing-files.md#an-older-statement-after-a-recent-one). |
| "The opening balance of N account(s) will be moved to the start of this statement when you confirm the import." | Import preview | You ticked the option above. | **For information.** Nothing: it is done when you confirm. |
| "The older opening balance of the account was kept: this file ends before that opening, so moving it would lose the movements between the end of the file and the opening. Import a statement that reaches that date to move it." (`W_OPENING_GAP`) | Import preview | There is a gap without movements between this file and the opening you already had. | **Check.** Import the statement that covers the gap too. |
| "The opening balance that the profile creates from the first row was not created because the account already has movements. Check that the account balance is right." (`W_OPENING_SKIPPED`) | Import preview | The account already had movements, so no other opening is created. | **Check.** Compare the balance with the bank after confirming. |
| "The acquisition cost of this opening position is an estimate." (`W_OPENING_COST_ESTIMATED`) | Import preview | The file gives units and value, but not what you paid. The gain of that position is not reliable. | **Check.** Type the real cost in the movement. See [Estimated costs](06-reconciliation.md#estimated-costs). |
| "Balance check skipped: the profile does not say whether rows are oldest or newest first (table order). Set it in the profile to detect missing or duplicated rows." (`W_BALANCE_CHECK_SKIPPED`) | Import preview | Without it, Caudal cannot check that the balances of the file follow one another. | **Check.** Set the table order in the [profile](05-import-profiles.md). |
| "The price differs a lot from the previous one. Check that it is right." (`W_PRICE_JUMP`)<br>"N prices jump more than 25 % and will be stored for review." | Preview of an import and of prices in CSV | The file has prices far from the previous one. It may be a decimal comma or a currency mistake. | **Check.** Compare them with the source. They are stored but not used until you accept them. |
| "A price already stored for that day was kept instead of the one in the file." (`W_PRICE_KEPT`) | Import preview | There was already a price for that day. | **For information.** Nothing. |
| "The amount was calculated from the units and the price because the file has no amount for this row." (`W_AMOUNT_COMPUTED`) | Import preview | The amount may differ by some cents from what your institution charged, because of rounding or fees. | **Check.** Compare it with the receipt of the operation. |
| "This row was corrected or deleted by hand in an earlier import of this file, so it is not imported again." (`W_ROW_EDITED_EARLIER`) | Import preview | Caudal respects the correction you made last time. | **For information.** Nothing. |
| "This row looks like a movement you already have, written in another way. Say in Possible duplicates whether it is the same one." (`W_POSSIBLE_DUPLICATE`)<br>"N rows to decide before confirming." | Import preview | The account, the dates and the amount are the same, and the text only changes in punctuation, spaces or capitals. | **Action needed.** Say whether it is the same one or they are different. See [Possible duplicates](04-importing-files.md#possible-duplicates). |
| "You have too many movements with the same dates and amounts as the rows of this file, so Caudal does not look for possible duplicates here. Check yourself whether the file overlaps another import." (`W_POSSIBLE_TRUNCATED`) | Import preview | There are more than 20,000 similar movements, and comparing them all would take too long. | **Check.** Compare the dates of the file with those of your earlier imports. Exact duplicates are still found. |
| "N rows are skipped because you already said in an earlier import that they are movements you have." | Import preview | You answered "It is the same" for that text in another import. | **For information.** If that was a mistake, open the list and press **They are different: import it**. See [Possible duplicates](04-importing-files.md#possible-duplicates). |
| "Some decisions of the preview were dropped because their rows changed. Review them again." (`W_DECISION_DROPPED`) | Import preview | You changed rows after deciding about them. | **Action needed.** Go over the decisions of the preview before confirming. |
| "A value was ignored because that field does not apply to this kind of row." (`W_FIELD_IGNORED`)<br>"The cell holds a formula; it is never calculated and its text was read as it is." (`W_FORMULA_NOT_EVALUATED`)<br>"The text had hidden direction-control characters; they were removed." (`W_BIDI_CHARS`)<br>"A text was longer than the field allows and was cut (descriptions to 500 characters, counterparties and names to 120, references to 100). Nothing else is needed unless the cut text matters to you." (`W_TEXT_TRUNCATED`) | Import preview | Caudal cleaned or left out something of the file for safety or because it was not needed. | **For information.** Nothing, unless you miss that data. A cell with a formula can be corrected in the **File** tab. |
| "The file is too large to edit here (more than 50,000 rows or 32 MiB). You can import it as usual." (`W_GRID_UNAVAILABLE`) | Preview, **File** tab | It only affects editing: the import works as usual. | **For information.** If you need to correct rows, download the statement in shorter periods. |
| "It cannot be confirmed yet: fix the errors, resolve the pending items or acknowledge the warnings above." | Preview, step 3 | There is an error, a decision or a box still to deal with. | **Action needed.** Go up the page and solve what is marked. See [The import cannot be confirmed](16-troubleshooting.md#the-import-cannot-be-confirmed). |
| "N loan payments to link." | After importing | Some of the imported charges look like payments of your loans. | **Action needed.** Press **Open the payment links**. |

## Transfers and internal charges

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "N purchases and sales of this file take their cash from this settlement account and their bank charges are not decided yet:" | Preview, step 3 | The purchase already takes the money from the settlement account. If the bank charge is imported too, it is subtracted twice. | **Action needed.** When you confirm, accept the safe proposals the page offers. |
| "Around the dates of this import there are still undecided possible transfers and charges, also between movements that were already stored:" | After importing | There are undecided pairs around those dates. The warning splits them into safe, doubtful and with several candidates. | **Action needed.** Apply the safe ones with the button and review the others one by one. |
| "There are N more undecided proposals before …, outside this window." | **Data tools > Possible transfers** | There are proposals dated before the ones you are looking at. | **Action needed.** Use the link with the dates. |
| "Doubtful"<br>"Doubtful: difference of … % between the two sides." | Preview and **Possible transfers** | The pair is likely, but the amounts do not fully match. | **Check.** Compare dates and amounts. To accept it you must tick the box saying you have checked it. |
| "Too many possible combinations in this window, so no securities transfers are proposed. Choose a shorter window." | **Possible transfers** | There are too many similar movements to propose pairs safely. | **Action needed.** Shorten the **From** and **To** dates. |
| "The window is not valid: the start must not be after the end, and it can span at most 30 years. Change the dates and search again." | **Possible transfers** | The dates are the wrong way round or span too much. | **Action needed.** Correct the dates and search again. |

## Checking with the bank and reconciling

The **Internal review** shows eight lines, each with **Fine** or **Review** and a number. "Fine" means that check found nothing. See [Checking with the bank](06-reconciliation.md#checking-with-the-bank).

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Units below zero" | Account, **Check**, Internal review | More units were sold than recorded: a purchase or the opening position is missing. | **Action needed.** Import the missing history. Solve it first, because it blocks the rest. |
| "Transfers without a matched counterpart" | Account, **Check**, Internal review | This account has undecided transfer proposals or an unmatched transfer. | **Check.** The link opens **Possible transfers**. |
| "Charges that may be counted twice" | Account, **Check**, Internal review | A bank charge and a purchase of securities look like the same money. | **Check.** Accept the internal charge if they are. |
| "Possible duplicate movements from different imports" | Account, **Check**, Internal review | Two different imports brought the same movement. | **Check.** Compare them with the statement and delete the extra one. Two equal charges may also be real. |
| "Instruments without a price"<br>"Instruments with an old price" | Account, **Check**, Internal review | The value of those positions is not up to date. | **Check.** The link opens **Portfolios**, where you can download or type prices. |
| "Differences with the last statement or figures" | Account, **Check**, Internal review | The last saved check has lines that do not match. | **Action needed.** Open it in **Reconciliation**. |
| "Stored daily values that do not agree with the movements" | Account, **Check**, Internal review | The value stored for the charts is not the one the movements give today. | **For information.** The daily job usually corrects it. If it lasts more than a day, report it. |
| "It cannot be reviewed now: an exchange rate is missing." | Account, **Check**, Internal review | The account cannot be calculated without the exchange rate. | **Action needed.** Enable the European Central Bank in **System > Price providers**, or wait for the next download. See [Prices](07-prices.md). |
| "Time to check again" | Account page | The period to compare this account with the bank is over. | **Check.** Press **Check**. |
| "Differs" | Reconciliation and account page | The balance or units of the bank are not the ones Caudal computes. Usually a movement or the opening position is missing. | **Action needed.** Look for what is missing. If the bank is right, use **Settle with an adjustment**. |
| "Missing in Caudal" | Reconciliation detail | The bank has a position Caudal does not know. | **Action needed.** Import its operations or use **Use as the opening position**. |
| "Missing in the file" | Reconciliation detail | Caudal has a position that is not in the file. | **Check.** See whether a sale is missing or the file does not include all your positions. |
| "Value differs" | Reconciliation detail | The units match but the value does not: the bank used another price or date. | **For information.** Nothing, if the units match. |

## Interest and withholdings

Caudal locates what the institution withheld. It does not work out what you owe in your tax return. See [Deposits and interest](21-deposits.md#interest-screen).

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Does this interest arrive already net, with the withholding taken off?" | **Wealth > Interest**, By account | No withholding was found in that account and Caudal does not guess. | **Action needed.** Look at an interest entry at your bank and answer **Yes, net** or **No, gross**. You can change it later. |
| "Interest as the bank entered it: I do not know whether the withholding is already taken off in N accounts." | Summary, Interest earned | It is the same question, counted by account. | **Action needed.** Use **Answer in the interest screen**. |
| "Interest and withholdings that do not match"<br>"Does not match the usual withholding" | **Interest**: card in **Totals** and row in **Each interest and its withholding** | With the percentage in **Settings > Taxes**, the expected withholding is not the one found. It does not appear in accounts marked as net or gross. | **Check.** Press **Review this interest** and choose: **Use this charge**, **This charge is right** or **It had no withholding**. Your decision is kept and it is not listed again. |
| "A charge looks like its withholding, but it is in another category."<br>"It looks like the withholding of an interest, but it is in another category." | **Interest**: next to the interest and in the row of the charge itself | The withholding charge is under «Account interest» and is subtracted from the interest. Caudal does not change it by itself. | **Action needed.** If it is the withholding, press **Put the charge under «Taxes»**, or choose the subcategory if it has any. |
| "Interest returned or corrected" | **Interest**, Each interest and its withholding | There is a charge under «Account interest»: usually interest the bank paid in excess and took back. It is subtracted from the total. | **For information.** Nothing, if that is what it is. Otherwise, change its category in **Movements**. |
| "Unusual withholding" | **Interest**, Each interest and its withholding; and **Deposits** | The withholding is more than 0.02 and more than half a point of the interest away from the usual one. It does not appear on what you chose yourself or where "Does not match the usual withholding" is already shown. | **Check.** Check that the chosen charge is the right one and change it if not. If your percentage is different, set it in **Settings > Taxes**. |
| "No charge found" | **Interest**, Each interest and its withholding | No charge fits that interest. It is normal if it arrives already net. | **Check.** If the bank charges it separately, choose the charge in **Change the withholding**. |
| "Foreign institution: its usual percentage is not known. Add a rule for this account in Settings." | **Interest**, Each interest and its withholding | The institution is in another country, so the percentage of yours is not applied. | **For information.** Add a rule for that account if you want Caudal to check it. |
| "No country is set, so no usual percentage is expected."<br>"Choose your country in the general settings above to use the rules of a country." | **Interest** and **Settings > Taxes** | Without a country, Caudal does not know the usual withholding. | **For information.** Choose your country in **Settings > General**. |

## Deposits

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Maturity entry missing" | **Wealth > Deposits** | The deposit has matured and the entry with the principal and interest is not there. | **Action needed.** Import the statement of that date and confirm the proposed entry. |
| "Several entries fit" | **Deposits**, maturities to confirm | More than one entry could be the maturity. | **Action needed.** Choose the right one by date and amount. |
| "Only the newest withdrawals are shown. Narrow the search to see the rest." | **Mark deposits** | There are more withdrawals than the list can show. | **For information.** Narrow the account or the dates. |

## Loans, assets and indices

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Differs from the schedule"<br>"The charge differs from the scheduled payment." (`W_LOAN_PAYMENT_DIFFERS`) | Loan page and **Payment links** | The bank charged a payment more than one cent away from the calculated one. It usually means a rate review or an early repayment not recorded. | **Check.** Record the missing review or event. |
| "The term could not be reduced, so the payment was recalculated." (`W_LOAN_TERM_NOT_REDUCED`) | Loan page | The early repayment asked for a shorter term and it was not possible. | **Check.** Compare the new payment with the one your lender tells you. |
| "The initial disbursement is no longer there, because the ones you entered are the whole loan. The expenses taken out of it are now written down as paid with a separate charge." (`W_LOAN_COSTS_CHARGED`) | Loan page, when you save the loan or an event | The disbursements you entered add up to the whole loan, so nothing is paid out at the signing. Its expenses are kept, but no longer as taken out of it. | **Check.** If the bank kept them from another disbursement, change **How it was paid**. See [Expenses](20-loans.md#expenses). |
| "There are too many movements to propose links. Choose a shorter period." (`W_LOAN_LINK_TRUNCATED`) | **Payment links** | The period has too many movements. | **Action needed.** Shorten the dates. |
| "Debt above value" | **Net worth** and asset page | The asset has more debt than estimated value. | **Check.** Update the valuation if it is old. |
| "There is no value for this date: add a valuation or a purchase price." (`W_ASSET_NO_VALUE`) | Asset page | The asset adds nothing to the net worth on that date. | **Action needed.** Add a valuation or the purchase price. See [Assets](19-assets-net-worth.md#assets). |
| "The index has no point for this date; the last known value is kept." (`W_INDEX_MISSING`) | Asset page | The asset follows an index that has not published that period yet. | **For information.** Nothing: it is updated when the figure comes out. |
| "Points to review"<br>"To review" | **Wealth > Indices** | A point of the index moves more than 25 % and is not used. | **Action needed.** Accept or reject it on the index page. |

## Categories, forecast and reports

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Uncategorized" | **Movements** | The movement has no category. | **Check.** Assign it in the row itself. |
| "To check" | **Movements** and **Uncategorised movements** | The suggested category has low confidence. | **Check.** Check it before accepting it. See [Suggestions](09-categories-rules.md#category-suggestions). |
| "Still directly in categories that now have subcategories: …" | **Categories and rules** | Those movements, rules or planned items are older than the subcategory. The reports still add them up. | **Check.** Press **Reassign them** and choose their subcategory. See [Categories](09-categories-rules.md#a-category-with-subcategories-is-only-a-total). |
| "Subcategory missing" | **Categories and rules**, on a rule | The rule points to a category that now has subcategories, so it assigns nothing. | **Action needed.** Edit it and choose a subcategory. |
| "In the forecast, the payment of … appears twice: the loan adds it, and so does your planned item …. Your balances and real expenses do not change." (`W_LOAN_PLANNED_DUPLICATE`) | **Forecast**, Projection and Planned items | The payment is already in the forecast and you also have it as a planned item. It does not affect your balances, your expenses or the loan. | **Action needed.** Press **Deactivate the planned item**, or **They are different expenses** if it is not the same payment. |
| "N planned dates have a movement that looks like them. Until you link them, they count twice: in your balance and as planned." | **Forecast**, Projection | Something planned has arrived before its date or on the day, and Caudal does not know yet that it is that movement. | **Action needed.** Press **Link them** and accept the proposal. |
| "Caudal uses the category «…» itself (interest, withholdings, loans or money between your accounts), and it is archived: you cannot choose it for new movements." | **Categories and rules** | You archived it with a version before 1.0.1. They can no longer be archived. | **Check.** Press **Restore**. |
| "Overdue" | **Forecast** | A planned item should have arrived and no movement is linked to it. | **Check.** Import the statement, link the movement or correct the item. |
| "Off schedule" | **Forecast**, applied links | The link belongs to a date no longer in the schedule of the item, because you changed it. | **Check.** Undo the link if it no longer applies. |
| "Some planned items have a currency without an exchange rate and are left out." (`W_PLANNED_FX_MISSING`) | **Forecast** | Those items are not part of the planned figures. | **Action needed.** Enable the European Central Bank in **System > Price providers**, or wait for the next download. See [Prices](07-prices.md). |
| "There is not enough history (three full months) for the estimated scenario." (`W_FORECAST_SHORT_HISTORY`) | **Forecast**, estimated scenario | You have not had data for long. The other scenarios do work. | **For information.** Import more history or wait. |
| "There are too many movements to look for recurring ones." (`W_RECUR_TRUNCATED`)<br>"There are too many movements in this period. Choose a shorter one." (`W_LINK_TRUNCATED`) | **Forecast** | There are more movements than can be compared at once. | **Check.** Shorten the period where you can choose it. You can create the items by hand. |
| "The period has not finished yet: the figures are partial." (`W_REPORT_IN_PROGRESS`) | **Reports** | The month, quarter or year is not over. | **For information.** Do not compare it with complete periods. |
| "Accounts without holders are left out when you filter by holder." (`W_REPORT_UNASSIGNED_ACCOUNTS`) | **Reports**, when filtering by holder | Some account has no holder and is not in the report. | **Check.** Set the holders on the account page. |

## Profiles and catalog

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "Not verified" | **Data tools > Profiles** | The profile comes from outside or was edited, and nobody has checked it with a real file on your installation. | **Action needed.** Verify it with a file of yours. See [Verifying a profile](05-import-profiles.md#verifying-a-profile). |
| "Catalog profiles are contributions without warranty. They are data, not code, and each one is added as not verified: check it with a file of your own before trusting it." | **Profile catalog** | They were written by other users. | **For information.** Review the preview more carefully the first time. |
| "N catalog entries were skipped because they are not valid." | **Profile catalog** | Some downloaded profiles do not follow the rules and are not offered. | **For information.** Nothing. The others can be used. |
| "The check found possible personal data in this profile. Review it before sharing the file." | Profile page | Something looks like an account, an e-mail or a name. | **Action needed.** Remove it before sharing the profile. |
| "Whatever you send to the Caudal project is public from that moment, before anyone reviews it. Check it first." | Sharing a profile | Anyone can see what you send, and it cannot be fully withdrawn. | **Action needed.** Open the files and check that they only hold invented data. |

## Access, users and data

| Warning | Where | What it means | What to do |
| --- | --- | --- | --- |
| "There were N failed sign-in attempts since your last successful sign-in." | Summary or guest home page | Someone, perhaps you, typed your password wrong. | **Check.** If it was not you, change the password and look at **My account > My sessions**. |
| "Your password was reset on … (UTC). If you did not ask for it, tell an administrator."<br>"Your password was changed on … (UTC). If it was not you, change it again and revoke your other sessions." | Summary, **Changes to your credentials** | It records a change of your password. | **Check.** Nothing, if you asked for it. |
| "… has been made an administrator by …." | Summary, **New administrators** | Someone else has every permission. Administrators see it. | **Check.** Press **Dismiss** if it is right; otherwise, change their level. |
| "Caudal is set to accept new keys: if they are lost again it will not stop. Turn off the add-on option «Accept new keys» (in Docker, remove CAUDAL_ACCEPT_NEW_KEYS) and restart." | Every page, administrators only | An option meant only to recover an installation is still on. | **Action needed.** Turn it off and restart. See [Backups](13-backup-restore.md). |
| "Caudal has no administrators: a Home Assistant administrator must enter at least one username in the admins option of the add-on" | **Home Assistant users** | Nobody can set Caudal up. | **Action needed.** Fill in the `admins` option of the add-on and restart. See [Users and levels](02-users-and-levels.md). |
| "Name conflict" | **Home Assistant users** | That person signs in with the same name as an administrator of the `admins` option, or with one that imitates it, but is not the one who used it first. They do not get the level. | **Check.** Check who it is before giving a level. |
| "Must change password"<br>"Disabled" | **Users** | The person has not changed the temporary password yet, or their access is closed. | **For information.** Nothing, if that is what you wanted. |
| "The export contains all your financial data without protection. Keep the file somewhere safe." | **System > Export** | The file has no password. | **Check.** Keep it in an encrypted place and delete the copies you do not use. |
| "Anyone who can see the sensors in Home Assistant, whatever their level and including guests, will see the published values. Turn this on only if every Home Assistant user may see them." | **Settings**, MQTT sensors | The levels of Caudal do not protect what is published in Home Assistant. | **Check.** Leave it off if in doubt. See [MQTT sensors](12-mqtt.md). |
| "This deletes every movement, account, instrument, price and profile. Users, settings (including categories and the withholding rules of a country) and the audit log stay. It cannot be undone; export first if in doubt." | **Settings**, delete the data | It is final. | **Check.** Make a [backup](13-backup-restore.md) first. |
| "Averages are historical data, not a forecast." | **Indices** | The averages describe the past. The savings projection has a similar note: it is a simulation with assumptions you choose. | **For information.** Nothing. |

## Warnings with a code explained in another chapter

These warnings are already in [Troubleshooting](16-troubleshooting.md), with their steps:

- `W_MATCH_TRUNCATED`: [the preview proposes no transfer](16-troubleshooting.md#the-preview-proposes-no-transfer-and-w_match_truncated-appears).
- `W_SCAN_TRUNCATED`: [the "Possible transfers" screen calculates nothing](16-troubleshooting.md#the-possible-transfers-screen-calculates-nothing).
- `W_TRIAL_NO_ACCOUNT`, `W_TRIAL_NO_INSTRUMENT`, `W_PRICE_MISMATCH` and `W_GROUP_SEARCH_LIMITED`: [table of error codes](16-troubleshooting.md#error-code-table).
- `W_PERM_…`, `W_PREMIGRATION_…`, `W_NEW_KEYS_ACCEPTED`, `W_SESSIONS_REVOKED`, `W_ACCEPT_NEW_KEYS_ON`,
  `W_SNAPSHOT_LEFTOVER` and `W_CACHE_UNUSED`: [startup codes](16-troubleshooting.md#startup-codes).

## If there are no warnings

No warnings does not guarantee that everything is right: Caudal only compares what it has. A movement you never
imported produces no warning until you check the account with the bank. That is why it is worth
[checking each account](06-reconciliation.md#checking-with-the-bank) from time to time.
