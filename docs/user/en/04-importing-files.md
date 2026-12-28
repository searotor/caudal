# Importing files

Importing is the normal way data comes in: you download a file from your institution, upload it to
Caudal, review it in a preview and confirm. Nothing is saved until you confirm. Only an `admin` can
import.

## Supported formats

| Format | Notes |
| --- | --- |
| CSV | Separator, encoding and header are defined by the profile. Caudal detects the encoding; if it cannot read it, it says so (`E_FILE_ENCODING`). |
| XLS | Old binary workbooks and also HTML tables saved with an `.xls` extension, which is what many banks download. Upload it as it is: Caudal detects its encoding. A profile made from the file converted to `.xlsx` does not read it (`E_FILE_PROFILE_TYPE`): press «Adapt the profile to this file»: Caudal makes a copy of the profile for the `.xls`, with the same columns and rules, and shows you a trial preview before importing. |
| XLSX | Excel workbooks. Formulas and macros are never run: the last saved value is used. |
| Portfolio Performance XML | Optional route for the first load (see [First load](03-first-load.md)). |
| Fixed-format price CSV | See [Prices and providers](07-prices.md#price-csv). |

The file type is detected from its content, not from the extension, and it must match the type the
profile declares.

Limits per file (exceeding them stops the reading with an error that shows no file content):

| Limit | Value |
| --- | --- |
| Size | 20 MiB |
| Rows per sheet or table | 100,000 |
| Columns | 200 |
| Sheets or tables | 50 |
| Characters per cell | 4,096 |

## Step 1. Upload the file

1. Go to **Import** and choose the file.
2. Choose the **profile**. Only verified profiles are offered. If Caudal recognises the format it
   proposes a profile, but you accept it: it is never applied on its own.
3. Enter what the profile needs: the **account** (`E_ACCOUNT_REQUIRED`) or the **valuation date** of a
   positions file (`E_AS_OF_REQUIRED`).
4. Generate the preview.

A file that does not fit the profile is rejected before anything else is read: the type does not match
(`E_FILE_TYPE`), the header is not found (`E_HEADER_NOT_FOUND`) or the sheet is missing
(`E_SHEET_NOT_FOUND`). See [Troubleshooting](16-troubleshooting.md).

## Step 2. Review the preview

The preview is mandatory. It shows:

- **Count by status**: `ok` (will be imported), `duplicate` (already there; not imported again),
  `skipped` (skipped by a profile rule), `ignored` (a row that is not a movement, such as a balance or a
  total) and `error` (a row that cannot be interpreted).
- **Totals by currency and type** of movement, and by instrument.
- **Mapping of texts to types**: which movement type each text in the file becomes. A text without a
  rule appears as pending, with a shortcut to add it to the profile.
- **Instruments and accounts to resolve**: if an ISIN or a name matches none of your instruments, you
  pick an existing one or create the new one.
- **Transfers and internal charges** between accounts, or between a charge and a purchase or sale already
  recorded, to accept or dismiss them (see [Transfers and internal charges in the preview](#transfers-and-internal-charges-in-the-preview)).
- **Possible duplicates**: rows that may be a movement you already have, written in another way (see
  [Possible duplicates](#possible-duplicates)).
- **Early reconciliation**, if the file carries positions.
- **A warning** if deduplication discards more than 1% of the rows: it usually means an unexpected
  overlap or a badly configured profile.
- **Errors per row and field**. You cannot confirm while there are rows with errors
  (`E_BATCH_HAS_ERRORS`): fix them in the profile or exclude them.

Previews expire after 24 hours. If the data changes while you review, `E_PREVIEW_STALE` appears: load
the preview again.

### Possible duplicates

Some banks change the punctuation, the spaces or the capitals of the text of a movement from one statement to the next. If
you import two statements that overlap, that movement is not identical to the one you have. When the account, the date, the
value date and the amount are the same, and only that changes in the text, the preview shows both together and highlights
what changes:

- **It is the same: skip it**. The row counts as a duplicate and is not imported. When you confirm, Caudal remembers it, and
  that text does not ask again in another statement.
- **They are different: import it**. It is imported as one more movement.

If there are several, one button answers for all those shown. Until you confirm, **Undo the decision** takes it back. Caudal
does not choose for you, and nothing can be confirmed while one is undecided. Reverting the import forgets what was
remembered. Rows are compared with imported movements, not with those you typed by hand.

The rows skipped because you already answered in another import are listed in **Skipped because you already said they are
the same**. If that was a mistake, open it and press **They are different: import it**: when you confirm, the row is imported
and Caudal forgets the earlier answer.

If you have a huge number of movements with the same dates and amounts, Caudal does not look for possible duplicates in that
file and says so (`W_POSSIBLE_TRUNCATED`).

## The "File" tab: fix rows without touching the file

The preview of a file imported with a profile has two tabs: **Summary** (all of the above) and **File**, with the
rows as they were read. You can correct them there as in a simple spreadsheet; Caudal interprets them again with the
profile. The original file is neither changed nor kept. It is not available in the verification trial of a profile,
for Portfolio Performance files or the fixed-format price CSV, or when the file is over 50,000 rows or 32 MiB
(`W_GRID_UNAVAILABLE`; it is imported as usual).

**Editing**

- Double click a cell, or press Enter or F2; typing a character replaces its text. Enter and Tab keep the change,
  Escape cancels. Delete empties the selected cells (Shift with the arrows or a click extends the selection).
- Copy and paste ranges as tab-separated text, also from a spreadsheet. When you copy, a text that starts with `=`,
  `+`, `@`, or with `-` not followed by a number, gets a leading apostrophe so that the spreadsheet does not run it.
- Insert rows above or below, add rows at the end, delete rows (it asks for confirmation) and use **Find and
  replace** (literal text, upper and lower case are different).
- On a phone, tap a cell and use the field at the bottom; the row operations are in the **Row** menu.

**Applying, undoing and seeing what changed**

Changes are marked **pending** until they are sent: with **Apply changes**, with Ctrl+Enter, or on their own after 3
seconds without typing (you can turn off **Apply automatically**). Pasting a range and replacing are applied at once.
A panel then shows the errors **fixed**, **still wrong**, **new** and the rows removed with their error; each row is a
link. F8 and Shift+F8 jump between rows with problems.

**Undo** and **Redo** (Ctrl+Z, Ctrl+Shift+Z or Ctrl+Y) work until you reload the page. You cannot confirm with pending
changes, and the browser warns before leaving. If another tab changes the same import you will see `E_GRID_STALE`:
press **Reload**.

**Limits**

| Limit | Value |
| --- | --- |
| Characters per typed cell | 500 |
| Rows added at once | 1,000 |
| Operations per request | 5,000 |
| Find and replace operations per request | 20 (at most 64 Mi characters read) |
| Cells written per request | 50,000 |
| Rows created per request | 2,000 |
| Pasted text | 2 MiB, 2,000 lines and 200 columns |

If a change is over a limit (`E_GRID_LIMIT`) or has control characters (`E_GRID_CELL_CHARS`), nothing is applied.

**Importing the original file again**

When you confirm an edited preview, the corrected movements show as **edited** in Movements and the history says how
many rows were edited, inserted and deleted (never their values). If you later upload the original file again for the
same account, the rows you corrected or deleted are recognised as duplicates (`W_ROW_EDITED_EARLIER`) and are not
imported again. Reverting the import forgets that.

This also holds after you delete the corrected movement: the original row still shows as a duplicate, and the preview
offers no way to import it anyway. To bring it back, revert the edited import and import the file again; if the revert
is not possible, add the movement by hand.

**Suggestion to adjust the profile**

If you fix the same kind of error in at least 2 of the last 3 imports with a profile, the tab says so, with a link to
the profile. It changes nothing on its own.

## Transfers and internal charges in the preview

Two cases look like a single event and currently inflate income and expenses:

- **Transfer between accounts**: a debit in one of your accounts and a credit in another, for the same amount and
  a few days apart.
- **Internal charge**: the debit on your current account with which you paid for a fund or securities purchase or
  sale that is already recorded in its account.

Caudal looks for them when it reads the file and shows them in the **Transfers and internal charges** section of
the preview. It proposes a pair only when there is no doubt: each side has a single candidate and so does the other
side.

**What is proposed**

- **Transfer**: two cash legs in different accounts, in the same currency, with the same amount in opposite
  directions, and with the incoming leg on the same day as the outgoing one or up to five days later. The date
  and the value date of each leg are compared: if a bank books the exit a day late but with the right value
  date, it is proposed too. The legs appear as **Outgoing leg** and **Incoming leg**. When you accept it, both stop counting as income or expense, they
  are paired and they have no category. The fixed text shown is "Mark both movements as one transfer between your
  accounts."
- **Internal charge**: the statement line has the same amount and currency as a purchase or sale already recorded,
  up to five days apart. They appear as **Operation** and **Statement line**. There are two possible actions, with
  the text you will see on the screen:
  - "Ignore this line: the operation already records it.": the account's cash already carries the effect of the
    operation, so the statement line would count twice and is not saved. Because that charge was counted twice, the
    account balance goes up by its amount when you accept it. The screen warns you beforehand with "The account
    balance will go up: this charge was counted twice."
  - "Ignore this line and charge the operation to this account.": the purchase had no source of money. When you
    accept it, the operation is charged to the account of the line and the line is not saved.

It also works the other way round: when you import a file of **operations** (purchases and sales of funds or
securities), Caudal looks for the bank charge already saved in a cash account, with the same amount and up to
five days apart. If you accept, the purchase is paid from that account and the saved line no longer counts on its
own. If you undo the import, the line comes back.

**Nothing changes until you accept**

A proposal without a decision changes nothing, not even when you confirm. For each proposal you can:

- **Accept** or **Dismiss**. A dismissed pair is remembered and is not proposed again.
- **Undo the decision**, as long as you have not confirmed the import.
- **Accept all proposals without ambiguity**: a single action that accepts every proposal that is not ambiguous.
  Ambiguous ones are left alone.

Decisions are kept in the preview. Press **Apply my decisions and refresh the preview** so that Caudal recalculates
the preview with them. Only **Confirm the import** writes the accepted matches, together with the rest of the file.
**Discard** writes nothing.

**Ambiguous cases**

If a leg could pair with several counterparts, or could be both a transfer and an internal charge, Caudal proposes
none. It appears in a group named **Leg with several candidates**, with the sentence "These rows have several possible
counterparts, so Caudal does not propose one. Choose the right one or dismiss the wrong ones." For each candidate:

- **Choose** accepts it. Caudal checks that the relation is valid, not that it is the only candidate.
- **Dismiss** removes it from the list. If only one candidate is left, it appears as a proposal in the next preview.

At most five candidates are shown for each leg, sorted by the difference in days.

**What is not detected**

- Transfers with a fee on the same line (different amounts), between different currencies, or of several operations
  at once. Resolve them by hand.
- Dividends or interest credited to the current account and also recorded as a dividend in the securities account.
- Transfers where one side comes from a transactions file that arrives after the statement. Review them in
  [Possible transfers](#possible-transfers), with the movements already saved.

If there are too many saved movements similar to the rows of the file, the preview proposes no transfer or internal
charge and shows `W_MATCH_TRUNCATED`. Then review in [Possible transfers](#possible-transfers) with a shorter
window.

**When you confirm**

Caudal checks each accepted pair again against the database. If any movement has changed since the preview (amount,
date, account, currency, type or category) or no longer meets the conditions, the confirmation is refused with
`E_MATCH_STALE`. Nothing is written: load the preview again and review the proposals.

## Fund-to-fund transfers in the preview

A transfer between funds keeps the cost and the purchase date. In statements it is common for one exit
to be split into **several** entries (in different funds, or several in the same fund), or for several
exits to arrive in a single fund. With an operations profile, Caudal proposes:

- **pairs**: one exit and one entry;
- **groups**: one exit with several entries, or several exits with one entry (up to 12 legs, all of the
  same institution).

**What is compared.** The amount the file shows on each transfer row (the **declared value**), not
units times price. It is not cash: the movement is stored with amount 0. If the file has no amount,
Caudal estimates the value from units and price, and the proposal is doubtful.

**Days and difference allowed.** The entry may arrive up to 10 days after the exit, or whatever the
profile says in `transfers.max_days`. The **order of the rows** in the file settles the case of two exits
on the same day for the same amount.

**Proposals.**

- Normal ones are accepted one by one or with **Accept all unambiguous proposals**.
- Those marked **Doubtful** (a difference in a group, an estimated value, different currencies or a
  group composed by hand) say why, are not part of "Accept all" and ask for explicit confirmation.
- If an exit has several possible combinations, Caudal does not choose: it shows the options and lets
  you **compose by hand** by ticking the legs. By hand, up to a 10 % difference is allowed.

Each proposal is a card with the single leg, the table of the legs of the other side (with their value,
whether it is declared or estimated, and their share of the cost), the sum, the difference and the class:
**Exact**, **Near**, **By the order of the file** or **Doubtful** with its reason. To accept a doubtful one,
tick **I have checked it** first; the same for a group composed by hand that does not match to the cent.

**The difference.** If the sums do not match exactly, the whole cost of the exit is shared among the
entries in proportion to their amounts. No gain is computed and no movement is created for the
difference, which is noted on the group.

Nothing changes without your decision: if you confirm without accepting, the legs are stored unpaired.

## Step 3. Confirm or discard

- **Confirm** writes the movements, prices or positions, applies the matches you accepted and records the import in
  the history.
- **Discard** deletes the preview without changing anything.

If you confirm a file that overlaps one already imported, the repeated rows are discarded
automatically. You can upload overlapping files without fear of duplicates.

## History and reversal

**Import** shows the history of imports. Each one can be **reverted**: the movements and prices it
wrote are deleted and the prices it replaced are restored.

An import cannot be reverted (`E_BATCH_HAS_RECONCILIATION`) if a reconciliation depends on it: first
undo the adjustment or opening that uses it.

An import also cannot be reverted (`E_BATCH_HAS_MATCHES`) if a match applied afterwards depends on its movements:
because it touches a movement of this batch or because it absorbed one of its lines. First undo that match in
[Possible transfers](#possible-transfers), **Applied** tab, and then revert the import again.

When the revert is accepted, this is what happens to the matches of this batch:

- The matches this batch applied are undone. The movements of other batches that it paired go back to their previous
  type, category and rule, and the operation of an internal charge goes back to its previous account.
- The dismissed pairs of this batch are deleted.
- The lines that this file had absorbed are not created again.

Before you revert, bear in mind that the [notes](08-income-expenses.md#notes) written on the movements of the import
are lost. Caudal tells you beforehand how many there are.

Past prices of an instrument from a file are not loaded from this screen but from the instrument itself (see
[Prices](07-prices.md#past-prices-from-a-file)).

## An older statement after a recent one

If the profile creates the opening balance from the first row and the account already has movements,
that balance is not created (`W_OPENING_SKIPPED`), because it would be counted twice. There is one
exception: if the only thing before the new statement is the opening balance an earlier import
created (for example, you imported March and now import January), the preview warns with
`W_OPENING_MOVABLE` and offers the box **Move the opening balance to the start of this statement**.
If you tick it, confirming deletes the old opening balance and creates the one of this file, and the
balance reconciliation matches. If the new statement starts with the account at zero (a complete
statement from the opening of the account), it has no opening balance of its own: ticking the box
only deletes the old one. If you leave it unticked, everything stays as before. Reverting this
import brings the previous opening balance back exactly as it was. It is only offered if the file ends with the balance the old opening declared; if it ends earlier, the opening is kept (`W_OPENING_GAP`), because the movements between the end of the file and that opening would be lost. An opening balance that comes from
a reconciliation or is linked to a transfer cannot be moved (`E_OPENING_NOT_MOVABLE`).

## Portfolio Performance

The Portfolio Performance XML has its own screen. In **Data tools > Import**, press **Import from Portfolio
Performance** (administrators only). It is a first-load route: no calculation depends on it.

1. **Choose the file.** Up to 50 MiB, saved by Portfolio Performance 0.91.0 or an earlier recent version.
   Files protected with a password are not read.
2. **Review the preview.** It shows how many accounts, securities, operations of each type and prices the
   file holds. Say where each account goes (institution, type and, if you like, the share of each holder,
   which must add up to 100) and which instrument each security is: an existing one (preselected when the
   ISIN or ticker matches) or a new one. The accounts of the file are created as new accounts. If there are
   deliveries (securities that move in or out without a payment), choose **Transfer** or **Adjustment** for
   each one.
3. **Confirm the import** or **Discard**. If an operation has an error, it cannot be confirmed.

A confirmed import can be reverted from its result or from the history of **Import**.

## Possible transfers

The **Possible transfers** screen (**Data tools** menu) looks for the same cases among the movements that are already
saved: for example, statements imported before you had the transactions, or a transactions file that arrived after
the statement. Nothing changes until an administrator applies a proposal. A `viewer` sees every section without
buttons, and a `guest` has no access.

**Window and type**

- **From** and **To**: by default, the last year. You can set a window of up to 30 years, for example from your
  first movement; a long window takes a little longer. If the range is not valid, Caudal says so next to the dates.
- If there are undecided proposals **before** the window, a notice says how many and links to those dates. Until
  you decide them, a bank charge may be counted twice in your cash account.
- **Type**: **All**, **Transfers between accounts**, **Internal charges** or **Securities transfers**. **Search**
  applies the filters.

If the window holds more than 20,000 movements, the screen calculates nothing and shows `W_SCAN_TRUNCATED`: narrow the
window (for example, from one year to one quarter).

**Sections**

| Tab | What it contains | Buttons (`admin` only) |
| --- | --- | --- |
| **Proposals** | Pairs that can be applied. | **Apply**, **Dismiss** |
| **Ambiguous** | Legs with several counterparts. | **Choose** on each candidate, **Dismiss** |
| **Applied** | Applied matches, with their origin: "From an import" or "From this screen". | **Undo** |
| **Dismissed** | Pairs that are not proposed. | **Propose again** |

**Apply several at once**

- **Apply every safe proposal of this window** accepts at once every proposal that is not doubtful; the ambiguous
  and doubtful ones are left to you.
- To choose, mark the box of each proposal and press **Apply the marked ones**. If you mark a doubtful one, also
  mark **I have checked the doubtful ones I marked**.
- They are applied all or none. Each one stays in **Applied**, where you can mark several and press **Undo the
  marked ones**.
- **When you confirm an import**, Caudal looks around its dates for the proposals still undecided, also between
  movements you had already stored (the preview only sees the ones that touch a row of the file), and offers to
  apply the safe ones from the same page.

**Apply**

Applying a transfer pairs the two legs, without a category, and takes them out of income and expenses. Applying an
internal charge removes the statement line, which is not saved as a movement, and, if the action is "Ignore this line
and charge the operation to this account", the purchase is charged to that account from then on. Caudal keeps the
data of the line so that it can restore it when you undo. Before you apply a charge with "Ignore this line: the
operation already records it.", the screen asks for confirmation with "The account balance will go up: this charge was
counted twice. Apply?".

**Undo**

Undo asks for confirmation: "Undo this match? The movements go back to how they were and the pair stays in Dismissed."
Each movement recovers its previous type, category and rule, and an absorbed line returns to the statement with its
original identifier. If that line can no longer return because an identical movement already exists, `E_MATCH_STALE`
appears and nothing is changed. The pair stays in **Dismissed**.

**Propose again**

This is how you restore a dismissed pair: it removes the dismissal and the pair goes back to **Proposals** or
**Ambiguous**.

**Securities transfers (one to several)**

With the type **Securities transfers** the screen looks, among the saved fund or securities transfers that have no
partner, for pairs and groups of one exit with several entries or several exits with one entry, in the same four
sections:

- **Proposals**: the normal ones first, then the **Doubtful** ones, which say why and need the confirmation box
  ticked before you apply them.
- **Ambiguous**: the leg, its options and **Compose by hand** (up to 12 legs among the 50 closest ones, of the
  same institution and at most 31 days apart). If there are too many combinations, only composing by hand is left.
- **Applied**: each group with its class and difference, and **Undo**.
- **Dismissed**: **Propose again**.

You can also compose a group from **Movements**, with the **Compose transfer** button of an unpaired securities
transfer.

The cost and the purchase date of the exit go to the entries in proportion to their values. The difference between
the two sides makes no gain and no movement.

**Typing the declared value**

Transfers imported earlier, or added by hand, may lack the amount your statement gives. Edit the movement in
**Movements** and type the **Declared value of the transfer** (without sign, in the currency of the movement). It
moves no money: it only serves to match the legs and to share out the cost. Without it, the value is estimated from
units and price and the proposal is doubtful. It cannot be changed while the movement is in an applied group.

**Linked movements**

While a movement belongs to an applied match (it is shown as **Linked** in **Movements**), you cannot change its account,
type, date, amount, currency, cash account or transfer partner, nor delete it or unpair it: Caudal answers with
`E_MOVEMENT_HAS_MATCH`. You can still edit the other fields. To change those values, first undo the match in the
**Applied** tab.

Each apply, undo, dismiss and restore is recorded in the **Audit log**, with identifiers and counts only, never with
amounts, descriptions or categories.

## Tips for the monthly routine

1. Download the statements and transactions of each institution for the period.
2. Upload each file with its profile, from the oldest to the most recent.
3. In the preview, look at the errors first, then at the texts without a rule and at the transfers.
4. Confirm.
5. Review the [uncategorised movements](08-income-expenses.md) of the month and the
   [reconciliation](06-reconciliation.md).

Caudal keeps the file temporarily in its data folder, with restricted permissions, and deletes it when
it finishes, including after an error. What it keeps is the result: the movements and a fingerprint of
the file to recognise it.
