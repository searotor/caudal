# Caudal user manual

This manual takes you from an empty installation to the monthly routine: configuring Caudal, loading your data,
checking that it matches and using it.

## 1. Before you start

The first load takes a while and is done only once. After that, the routine is to download the month's statements,
import them and confirm what Caudal proposes.

```mermaid
flowchart TB
  subgraph once["Only once"]
    direction LR
    A["Configure<br>settings and accounts"] --> B["Create profiles<br>one per format"] --> C["Import the history<br>and apply transfers"] --> D["Check<br>with your bank"]
  end
  subgraph month["Every month"]
    direction LR
    E["Import"] --> F["Apply transfers"] --> G["Categorise"] --> H["Check"]
  end
  once --> month
```

### What you need

- **Caudal installed** and your user with the administrator level. See [Installation](01-installation.md).
- **The statements of each account**, as far back as your institution lets you download, in CSV, XLS or XLSX. PDF
  files do not work.
- **The transaction files** of funds and securities, if you have investments.
- **Today's figures** of each account (balance and units), to check at the end that everything matches.

### How the menu is organised

| Menu | What you use it for |
| --- | --- |
| Summary, Accounts, Portfolios, Movements | Seeing what you have and looking at the detail. |
| Budget | Month budget, income and expenses, recurring expenses, advances, savings, reports, forecast and categories. |
| Wealth | Net worth, assets, loans, deposits and interest. |
| Data tools | Import, profiles, possible transfers, reconciliation and **First steps**. |
| System | Institutions, holders, settings, price providers, users, audit, export and backup. |

**Data tools > First steps** is your checklist during the load: it marks what is already done and links to each
screen.

### How to read the pictures

The box with a **solid magenta line** shows where to click. The one with a **dashed orange line** shows where to
type or choose. The numbers follow the order of the steps. The screenshots are from version 1.1.0; those of screens that have not changed may show an earlier version number.

### How to type figures

Type amounts, prices and units the way Caudal shows them. In English, one thousand two hundred and thirty-four with 56
hundredths is `1,234.56`. You can also leave out the thousands comma: `1234.56`.

When the interface is in Spanish, the signs are the other way round: `1.234,56`. There, `1.234` is one thousand two
hundred and thirty-four.

### The example in this manual

Ana and Luis have a current account and a savings account at Example Bank, and a fund at Example Funds. Everything is
shared 50/50. Their three December files are in section 3, and the figures in this manual are the ones Caudal gives
after importing them.

## 2. Configure Caudal

Follow this order, because each step uses what you created in the previous one.

### 2.1. Sign in as an administrator

- **In Home Assistant:** open **Settings > Apps > Caudal > Configuration**, type your Home Assistant username in
  `admins`, save and restart the add-on. If the list is empty, nobody is an administrator and everyone sees a home
  page without figures.
- **In Docker:** open `/setup` and create the first administrator with the code shown in the container log.

### 2.2. General settings

A new installation starts in Spanish. To see it in English, open **Sistema > Ajustes**, choose **English** in **Idioma
predeterminado**, press **Guardar ajustes** and reload the page.

In **System > Settings**, **General** card, fill in these fields and press **Save settings**:

| Field | What to enter |
| --- | --- |
| Base currency | The currency of your totals, usually EUR. Choose it before you import anything. |
| Time zone | Yours. If you do not change it, it is UTC. |
| Default country | Your tax country. It decides which withholdings Caudal expects on interest. |
| Time of the daily price update | 22:30 unless you change it. |
| Days before a price is considered old | 5 unless you change it. |

![Settings screen with the base currency, the time zone, the default country and the Save settings button marked](img/guided-manual/01-ajustes.png)

**If you live in the Canary Islands, Ceuta or Melilla, choose Spain (ES) as the country.** The time of the Canary
Islands is chosen in the time zone: `Atlantic/Canary`. In Ceuta and Melilla you may be entitled to a reduced
withholding. If so, change the percentage in **Taxes withheld at source**.

Further down, on the same screen:

- **Taxes withheld at source** comes with Spain at 19 % from 1 January 2026. If an account has another percentage, add
  a rule just for it.
- **Deposits** stores the withholding proposed for each new deposit.

### 2.3. Institutions and holders

1. In **System > Institutions**, press **New institution** and create each bank, broker or fund manager. Enter the
   country with two letters, for example `ES`.
2. In **System > Holders**, press **New holder** and create each person. A short name is enough.

The percentage of each holder is not entered here, but in each account.

![Creating an institution: Institutions menu, New institution button, name, country and the create button](img/guided-manual/02-entidad.png)

![Creating a holder: Holders menu, New holder button, name and the create button](img/guided-manual/03-titular.png)

### 2.4. Accounts

In **Accounts**, press **New account**. Create the cash accounts first and the investment accounts afterwards, because
the latter need to know which account pays for them.

| Field | What to enter |
| --- | --- |
| Type | Current, savings, credit card, term deposit, brokerage (shares and ETFs), fund account, pension plan or managed portfolio. |
| Currency | The three-letter code, for example `EUR`. |
| Settlement account | Only in investment accounts: the current account that pays for the purchases. |
| Tracks its own cash and Counts as liquidity | Leave them on **Automatic** unless you have a reason to change them. |
| Holders and percentage | They must add up to 100. With three equal parts: 33.3333, 33.3333 and 33.3334. |

The example creates **Current account**, **Savings account** and **Funds**. The last one has **Current account** as
its settlement account.

![Accounts menu and New account button](img/guided-manual/04a-cuenta-nueva.png)

![Form of the Funds account with the institution, the name, the type, the settlement account and the holders at 50 %](img/guided-manual/04b-cuenta-fondos.png)

An account without holders counts in the household total, but it does not appear when you filter by person. Current
accounts, savings accounts and cards count towards income and expenses; you can change that in **Edit account**, on
the page of each account.

### 2.5. Price sources

In **System > Price providers**, only the exchange rates of the European Central Bank are active at first. To value
your investments every day, activate at least one more source:

| Source | What it covers | What it needs |
| --- | --- | --- |
| EODHD | Funds (by ISIN), ETFs, ETCs and shares | Your own API key. The history and the daily requests depend on your plan. |
| Yahoo Finance | Funds, ETFs, ETCs and shares | Nothing, but it is not an official source and it may stop working. |
| No provider | Any instrument | Prices typed by hand or imported from a file. |

Tick **I understand that…** and press **Enable**. If your plan limits the requests, enter the limit in **Maximum
requests per day**. The provider receives the identifier of the instrument, never your amounts or your accounts.

![Price providers: the I understand that box and the Enable button of EODHD](img/guided-manual/05-proveedor.png)

### 2.6. Give access to other people

| Level | What it can do |
| --- | --- |
| `admin` | See and change everything. |
| `viewer` | See all the figures, without changing anything. |
| `guest` | See only the home page, without figures. |

In Home Assistant, each person appears in **System > Home Assistant users** the first time they open Caudal, with the
`guest` level. If you want them to have read access from the start, use **Give access in advance** beforehand. **Revoke
access** takes them back to the home page without figures.

## 3. Load your data

Each file format needs an **import profile**, which tells Caudal what is in each column. You create it once and it
works every month. Two accounts of the same bank with the same format share a profile.

### 3.1. The files of the example

**Current account**, December statement:

| Date | Description | Counterparty | Amount | Balance |
| --- | --- | --- | --- | --- |
| 01/12/2025 | December salary | Example Company | 2.500,00 | 4.500,00 |
| 02/12/2025 | Rent | Example Homes | -800,00 | 3.700,00 |
| 05/12/2025 | Supermarket purchase | Example Market | -320,50 | 3.379,50 |
| 10/12/2025 | Transfer to savings | Example Bank | -300,00 | 3.079,50 |
| 15/12/2025 | Fund subscription | Example Funds | -200,00 | 2.879,50 |

**Savings account**, with the same format:

| Date | Description | Counterparty | Amount | Balance |
| --- | --- | --- | --- | --- |
| 10/12/2025 | Transfer received | Example Bank | 300,00 | 5.300,00 |
| 31/12/2025 | Interest | Example Bank | 1,20 | 5.301,20 |

**Funds**, transactions file:

| Date | Operation | ISIN | Fund | Units | Price | Amount |
| --- | --- | --- | --- | --- | --- | --- |
| 15/12/2025 | SUBSCRIPTION | QZ0000000017 | Example Global Fund | 20,0000 | 10,0000 | 200,00 |

These files write the decimals with a comma, as many European banks do. The profile says so, and Caudal then shows
the amounts in the format of your language.

### 3.2. Create a profile

In **Data tools > Profiles**, press **Create a profile from a file**. The wizard has seven steps. These are the
answers for the two formats of the example:

![Profiles menu and Create a profile from a file button](img/guided-manual/06-perfil-nuevo.png)

| Step | Account statement | Fund transactions |
| --- | --- | --- |
| 1. Sample file | The statement, with the type **Cash account statement** | The file, with the type **Operations** |
| 2. Sheet and table | The one with the movements | The one with the transactions |
| 3. Header rows | Row 1, **Oldest first** | Row 1, **Oldest first** |
| 4. Columns | Date, Description, Counterparty, Amount and Balance. In **Opening balance**, **Create it from the first row** | Date, Type, ISIN, Instrument name, Units, Price and Amount |
| 5. Formats | Date `%d/%m/%Y`, comma for decimals, dot for thousands and **One column with a sign** | The same formats and **Always positive; the type decides the sign** |
| 6. Type rules | No rules. In **A text with no rule**, **Decide by the sign of the amount** | "is exactly" `SUBSCRIPTION` is **Buy** |
| 7. Review and save | Name, **Test on the sample** and **Save the profile** | The same |

This is how each step looks with the **current account statement**. In step 2 you only need to press **Next**.

![Step 1, sample file: choose the file, what it contains and analyse the file](img/guided-manual/07-extracto-1.png)

![Step 3, header rows: row order Oldest first and Next](img/guided-manual/07-extracto-3.png)

![Step 4, columns: a field for each column, opening balance from the first row and Next](img/guided-manual/07-extracto-4.png)

![Step 5, formats: date, separators, one column with a sign and Next](img/guided-manual/07-extracto-5.png)

![Step 6, type rules: decide by the sign of the amount and Next](img/guided-manual/07-extracto-6.png)

![Step 7, review and save: name, Test on the sample and Save the profile](img/guided-manual/07-extracto-7.png)

In the **fund transactions** profile, the main changes are in the columns and the type rules:

![Step 4 of the transactions profile: date, type, ISIN, name, units, price and amount](img/guided-manual/08-operaciones-4.png)

![Step 6 of the transactions profile: SUBSCRIPTION is Buy, add the rule and Next](img/guided-manual/08-operaciones-6.png)

Three answers cause almost all the problems:

- **The order of the rows.** Many banks put the newest first. In that case, choose **Newest first**.
- **The opening balance.** Without it, the account starts at zero and its balance will not match the bank's. Creating
  it requires the balance column and the order of the rows.
- **Accents in the rules.** Upper and lower case make no difference, but "Suscripción" does not match "SUSCRIPCION".
  Copy the text exactly as it appears in the file.

The profile catalog may have one for your institution: see section 3.11. You also have to check it before you use it.

### 3.3. Verify the profile

A profile you have just saved cannot be used yet. On the screen that opens:

1. Choose one of your files and press **Run a trial preview**. It saves nothing.
2. Check that there are no rows with errors and no type texts without a rule.
3. Press **It is right: mark as verified**.

![Verify a profile: choose the file, run the trial preview and mark as verified](img/guided-manual/09-verificar.png)

If you edit the profile later, you will have to verify it again.

### 3.4. Import

Start with the statements of the cash accounts, from the oldest to the newest, and continue with the investment
transactions. In **Data tools > Import**:

1. Choose the file, the profile and the account, and press **Read the file and show the preview**.
2. Look at the **rows with errors** first. While there are any, you cannot confirm. You can correct them in the
   **File** tab without touching the original.
3. If a fund or security appears for the first time, choose **A new instrument** and press **Apply my decisions and
   refresh the preview**.
4. Check that the final balance is the one your bank shows.
5. Press **Confirm the import**. Nothing is saved until then.

![Step 1 of the import: Import menu, file, profile, account and read the file](img/guided-manual/10-importar.png)

If the file brings a new instrument:

![Say that the fund in the file is a new instrument](img/guided-manual/12a-instrumento.png)

![Apply my decisions and refresh the preview button](img/guided-manual/12b-decisiones.png)

When everything is right:

![Confirm the import button](img/guided-manual/11-confirmar.png)

This is what you will see with the example files:

| File | New rows | What they are |
| --- | --- | --- |
| Current account | 6 | The 5 movements and an opening balance of €2,000.00. The final balance is €2,879.50. |
| Savings account | 3 | The 2 movements and an opening balance of €5,000.00. |
| Funds | 1 | The purchase of 20 units. |

You can import files whose dates overlap, because Caudal discards repeated movements. If you choose the wrong file, use
**Revert** in the history on the same screen.

### 3.5. Apply transfers and internal charges

**Do not skip this step.** Some movements appear in two files although the money moved only once: the €300 that go
from the current account to savings, and the €200 of the fund, which are in the statement and in the transactions.
Caudal finds them and waits for you to confirm them.

After confirming an import you can press **Apply the 2 safe proposals** on the result page. You can also do it in
**Data tools > Possible transfers**, with **Apply every safe proposal of this window**. This is how the example changes
when both are applied:

| December figure | Before | After |
| --- | --- | --- |
| Balance of the current account | €2,679.50 | €2,879.50 |
| Income | €2,801.20 | €2,501.20 |
| Expenses | €1,620.50 | €1,120.50 |
| Savings | €1,180.70 | €1,380.70 |
| Savings rate | 42.1 % | 55.2 % |

The screen shows the last year. If you have loaded more history, change **From** to the date of your first movement.
The **Ambiguous** tab has the cases with several possible pairs, and there you choose.

From the result of the import:

![Apply the 2 safe proposals button in the result of the import](img/guided-manual/13-resultado.png)

From the **Data tools** menu:

![Possible transfers menu and Apply every safe proposal of this window button](img/guided-manual/14-traspasos.png)

### 3.6. Transfers between funds

A transfer keeps the cost and the purchase date of the original fund. That is why, in the transactions profile, you
assign the matching texts to **Transfer out** and **Transfer in**, not to sell and buy.

Caudal proposes which outgoing transfer goes with which incoming one, even when one is split among several funds. If it
marks a proposal as **Doubtful**, compare it with your confirmation document before accepting it.

### 3.7. If you do not have the whole history

- **Cash accounts:** the opening balance created from the first row is enough.
- **Funds and securities:** import a positions file with a profile of type **Positions**, open it in **Data tools >
  Reconciliation** and press **Use as the opening position**. It only works if the account has no movements before that
  date.
- **Few transactions:** type them by hand in **Movements > New movement**.

If the positions file does not include the cost, Caudal uses the market value and marks it as estimated. The gains of
that position will be approximate until you edit the movement and enter the real cost.

### 3.8. Activate the price of each instrument

1. In **Portfolios**, open the instrument. In **Search the identifier at a provider**, choose the provider and press
   **Search**.
2. Compare the name, the currency and the latest price, and confirm only if they are those of your instrument.
3. Go back to **Portfolios** and press **Download all prices**.
4. To complete earlier years, press **Download the whole history** in **System > Price providers**.

![Instrument page: choose the provider and press Search](img/guided-manual/19-precio.png)

![Portfolios menu and Download all prices button](img/guided-manual/20-descargar-precios.png)

While there is no price, Caudal values the position with your last transaction and warns you.

### 3.9. Portfolio Performance and prices in CSV

**Portfolio Performance.** It is meant for the first load, because each account in the file is created as a new
account. Do not import the same movements from the statements as well: you would have them twice.

1. In **Data tools > Import**, press **Import from Portfolio Performance**.
2. Choose the XML file and press **Read the file and show the preview**. If it is protected with a password, save it
   without one first.
3. Enter the institution, the type and the holders of each account. The percentages are optional, but if you enter
   them they must add up to 100.
4. Say which instrument each security is: one you already have or a new one.
5. If there are deliveries, which are units that come in or go out without a payment, choose **Transfer** to keep the
   cost and the date, or **Adjustment** to correct only the units.
6. Press **Confirm the import**.

![Import menu and Import from Portfolio Performance button](img/guided-manual/30-abrir-pp.png)

![Choose the XML file and read it](img/guided-manual/31-pp-fichero.png)

![Institution, type and percentages of an account in the file](img/guided-manual/32-pp-cuentas.png)

![Say which instrument each security is](img/guided-manual/33-pp-valores.png)

![Treat a delivery as a transfer and confirm the import](img/guided-manual/34-pp-confirmar.png)

**Prices in CSV.** This is for instruments that already exist and that no provider covers. In **Data tools >
Import**, press **Import prices from a CSV file**. The file is separated by semicolons, with `YYYY-MM-DD` dates and a
decimal point, and the first row must be exactly the one in this example:

```
instrument;date;price;currency
QZ0000000017;2026-01-02;10.1500;EUR
```

![Import menu and Import prices from a CSV file button](img/guided-manual/30-abrir-precios.png)

![Choose the CSV file of prices and read it](img/guided-manual/35-precios-fichero.png)

![Preview with the new prices and Confirm the import button](img/guided-manual/36-precios-confirmar.png)

### 3.10. Deposits, loans and assets

**Term deposits opened from your account.** In **Wealth > Deposits**, press **Find withdrawals to mark**, select the
withdrawal, enter the term and press **Mark the selected ones as deposits**. At maturity, confirm the money received
with **This is the maturity**. Only the interest will count as income.

![Deposits menu and Find withdrawals to mark button](img/guided-manual/21-depositos.png)

![Tick the withdrawal, type the months and press Mark the selected ones as deposits](img/guided-manual/22-depositos-marcar.png)

When you import the statement with the money received at maturity:

![Deposits menu, Maturities to confirm and This is the maturity button](img/guided-manual/42-deposito-vencimiento.png)

**Loans.** In **Wealth > Loans**, press **Add a loan** and enter the conditions of your contract. Compare the payment
schedule with your bank's, because Caudal calculates it. Then, in **Payment links**, accept which charge matches each
payment: only the interest and the fees will count as an expense. If the loan is handed over in several goes or you repay early, note it on the **Events** tab; the appraisal, the
notary and the like, on **Fees** (see [Loans](20-loans.md)).

![Loans menu and Add a loan button](img/guided-manual/23-prestamo.png)

Fill in the conditions with your contract at hand:

![Conditions of the loan: name, purpose, amount, signing date, first payment, number of payments, repayment system and interest rate](img/guided-manual/45-prestamo-condiciones.png)

Then choose the account the payments are charged to and the holders. **Show the first payment and total interest** lets
you check the calculation before saving.

![Charge account, holders, Show the first payment and total interest button and Save button](img/guided-manual/46-prestamo-cuenta.png)

Once you have imported the charges, accept their link. In this picture, only the €300.00 of interest in a payment of
€569.05 count as an expense:

![Payment links menu and Accept button](img/guided-manual/49-prestamo-cuotas.png)

**Assets.** In **Wealth > Assets**, press **Add an asset** and choose how to estimate its value. It is an estimate, not
an appraisal.

![Assets menu and Add an asset button](img/guided-manual/24-bien.png)

![Asset form: name, kind, subtype, purchase date and price, valuation model, holders and Save button](img/guided-manual/43-bien-formulario.png)

If a loan pays for that asset, open the loan and choose the asset in **Assets this loan pays for**. The asset will then
show its debt and what is left after taking it from its value.

![Choose the asset the loan pays for and press Save assets](img/guided-manual/47-prestamo-bien.png)

The money you receive from a loan, or that you move when buying or selling an asset, is neither income nor an expense.
Give it the category **Between own accounts**.

### 3.11. Look for new profiles

The catalog holds profiles for different institutions. Caudal comes with some of them and can look for those published
later. Only an administrator can do this.

1. Open **Data tools > Profile catalog** and press **Look for new profiles**.
2. Find your institution and the document you download from it, and press **Add**.
3. Press **Verify it** and check it with one of your files, as in section 3.3.

![Profile catalog: menu, Look for new profiles button and Add button](img/guided-manual/50-catalogo.png)

Caudal connects to GitHub only when you press that button, and it sends nothing about you or your data. The search
updates the list, but it does not add any profile on its own.

The profiles you add come in as **Not verified**, and none of them replaces the ones you already have. If another version
of a profile you use is published, you can add it separately and try it before you switch.

**Forget downloaded profiles** clears what came from GitHub. The profiles you have already added are kept.

### 3.12. Share a profile with the community

If your profile works well, you can offer it for the catalog. It is optional, and it is also done by an administrator.

1. Open **Data tools > Profiles** and press **Edit** on the profile.
2. Press **Prepare for the community**.
3. Enter the institution, the country, the document the profile reads and the month you tested it.
4. Press **Download the folder (.zip)**.
5. Open the four files in the zip and check that there is nothing personal in them.
6. Attach the zip to the **Community profile** form, in the issues of the Caudal project on GitHub.

![Profile page with the Prepare for the community button](img/guided-manual/51-comunidad-boton.png)

![Prepare for the community form: institution, country, document, month and download button](img/guided-manual/52-comunidad-formulario.png)

The zip contains the profile, its description, an invented sample and the totals of that sample. Caudal builds it from
the profile alone, without using your files or your movements, and does not send it anywhere.

Check above all the name of the profile and the texts of its columns and rules, because you wrote them or they come from
your file. Whatever you submit to the form is public from that moment, before anyone reviews it.

With some formats, Caudal cannot build the sample. This happens, for example, when the header takes more than one row or
the file has several tables one after another. The screen tells you the reason, and the sample then has to be written by
hand, always with invented data, following the catalog guide.

## 4. Check the load

Check each account before you trust the totals. A small error here spreads to every screen.

1. Open the account and press **Check**, in the **Checked with the bank** box. In securities accounts it is called
   **Checked with the bank or broker**.
2. Look at the **internal review**. In the example, everything is **Fine**.
3. In a cash account, go to **Compare with your bank**. Enter the date and the balance shown by your institution, and
   press **Compare and save**.
4. In a securities account, go to **Compare with your bank or broker** and see whether the units Caudal computes, that
   is, your fund units or shares, are the ones your institution shows. If they all match, press **Accept all the units
   Caudal calculates**. If one of them does not, type your institution's figure and press **Compare and save**.
5. Do the same with the other accounts.

![Account page with the Check button](img/guided-manual/15-comprobar.png)

![Compare with your bank: date, balance and Compare and save button](img/guided-manual/16-comparar.png)

![Compare with your bank or broker: date, button to accept all the units, box for a different figure and Compare and save button](img/guided-manual/16b-comparar-fondos.png)

Look at your institution's figures before you accept all the units: Caudal does not know them, and it saves the check at
once. If you had typed a different figure, it is kept. Cash is only compared if you type it. In the result, the figures
you did not type carry the label **Accepted in bulk**.

![Result of the check: the units match and are marked as Accepted in bulk](img/guided-manual/16c-comparar-resultado.png)

If a figure differs, look for the cause in this order:

1. **A charge counted twice.** Look in **Data tools > Possible transfers** and change **From** if you have loaded
   several years.
2. **A missing file.** Compare the dates of your imports and look for gaps.
3. **A wrong sign or type in the profile.** Compare a purchase and a sale with your statement.
4. **A price from another date.** The units match and only the value changes.

If the difference is real and you know where it comes from, in **Data tools > Reconciliation** you can choose between
**Settle with an adjustment** and **Mark as reviewed**. Do not use the adjustment to hide a difference you do not
understand.

The load is finished when:

1. All the accounts have been checked with the bank.
2. **Possible transfers** has no pending proposals in your whole history.
3. Every instrument in **Portfolios** has a price.
4. You have made a backup, as explained in section 7.

## 5. Monthly use

### 5.1. The routine

1. **Download** the month's statements and transactions.
2. **Import** each file with its profile, as in section 3.4.
3. **Apply** the transfers and internal charges that Caudal proposes.
4. **Categorise** the uncategorised movements.
5. **Check** the balances and the units with your bank or broker, as in section 4.
6. **Look at** the Summary. The **Pending** box links to whatever still needs your attention.

Prices are updated every day on their own if you have activated a provider.

![Summary with the Pending box and its link to the movements without category](img/guided-manual/26-resumen.png)

### 5.2. Categorise

In **Movements**, open **Uncategorised movements**. Choose the category in each row and press **Assign**. For several equal
movements, tick them and use **Apply to the selected**.

![Choose the category of a movement and press Assign](img/guided-manual/17-categorizar.png)

For those that repeat every month, press **Always do this** after assigning them. Caudal creates a rule and tells you
first how many movements it affects. A rule never changes a category you have set by hand.

![Always do this button](img/guided-manual/18-siempre-asi.png)

Once there is some history, Caudal also suggests categories based on those you have already assigned. The calculation
is done on your machine. Start with the **High confidence** filter, then review **Doubtful** and finish with **Without suggestion**.

In the example, four movements are left to categorise:

| Movement | Category |
| --- | --- |
| December salary | Salary |
| Rent | Housing / Rent or mortgage |
| Supermarket purchase | Food / Groceries |
| Interest | Account interest |

### 5.3. Where to look for each thing

| You want to know | Screen |
| --- | --- |
| How much we have today | Summary |
| How much we have saved this month | Budget > Income and expenses |
| Whether we are doing well this month | Budget > Month budget |
| What is charged every month or year | Budget > Recurring expenses |
| What money of others goes through our accounts | Budget > Advances to justify |
| How much to add, or what happens if I take money out | Portfolios > Reports |
| Where the money goes | Budget > Reports |
| Whether we grow through savings or the markets | Budget > Savings and net worth |
| Which expenses are coming and how much room is left | Budget > Forecast |
| How a fund or a share is doing | Portfolios and, inside, the instrument |
| How much the accounts have paid and what was withheld | Wealth > Interest |
| How much of the mortgage is left | Wealth > Loans |
| Which part belongs to each person | Summary, in the distribution by holder |

### 5.4. Prepare the expenses you already know about

In **Budget > Forecast**, **Planned items** tab, press **Add a planned item** to note down the insurance, the taxes or
any expense you know is coming. **Proposals** lists the ones Caudal has found to repeat. Planned items show how much
liquidity you will have; they do not move money.

For the current month, open **Month budget**: Caudal proposes the amounts the first time and you select **Save from this
month on**
(see [Budget](25-budget.md)).

![Forecast menu, Planned items tab and Add a planned item button](img/guided-manual/25-partida.png)

### 5.5. Interest and withholdings

The interest of an account appears here when its movement has the category **Account interest**. The interest of
deposits appears when you confirm the maturity.

In **Wealth > Interest**, the **Each interest and its withholding** tab shows which charge each interest has been
matched with. If it is not right, use **Change the withholding**.

![Interest menu, Each interest and its withholding tab, Change the withholding, choose the charge and Use this charge](img/guided-manual/41-intereses-retencion.png)

When Caudal finds no withholding, it asks whether the interest already arrives net. Answer according to what your bank
says. Until you do, you will see **Not known** instead of a figure.

The question is in the **Totals** tab. Press only one of the two answers:

![Question about net interest, with its two answers](img/guided-manual/40-intereses-neto.png)

If your bank takes the withholding in a separate charge, Caudal compares it with the usual one in your country. When
they do not match, you see it in the **Pending** box of the Summary and in the **Totals** tab, in the **Interest and
withholdings that do not match** card. Press **Review this interest**:

![Interest and withholdings that do not match card, with the Review this interest link marked](img/guided-manual/56-retencion-no-cuadra.png)

If Caudal sees a charge that looks like that withholding but is in another category, it tells you. Press **Put the charge
under «Taxes»** and it is matched by itself:

![Interest that does not match the usual withholding and the Put the charge under Taxes button](img/guided-manual/57-retencion-resolver.png)

If it is something else, you have three ways out: choose the charge and press **Use this charge**, confirm a different
amount with **This charge is right**, or say **It had no withholding**. Your decision is kept and it is not listed again.

A negative amount with the text **Interest returned or corrected** is money the bank paid you in excess and took back.
You do not have to do anything.

### 5.6. Take your data to a spreadsheet

Movements, Portfolios, Deposits, Interest and the reports are exported to CSV, XLSX or ODS from their own screen.
**System > Export** downloads all your data together. That file is not encrypted and cannot be used to restore Caudal.

## 6. Understand the figures

| Figure | What it means |
| --- | --- |
| Net worth | What you own, including assets, minus what you owe. |
| Liquidity | The money available in your cash accounts, plus the deposits that mature soon. |
| Savings | Income minus expenses. Transfers between your accounts and fund purchases do not count. |
| Savings rate | Savings divided by income. |
| Invested | What you paid for what you still hold. |
| Unrealised gain | Market value minus the amount invested. It is not money received. |
| TWR | How the investments have done, regardless of when you put money in or took it out. Use it to compare them with an index. |
| XIRR | How you have done, taking into account when each euro came in and went out. |

In the example, December's savings are 2,501.20 − 1,120.50 = **€1,380.70**. The rate is 1,380.70 / 2,501.20 =
**55.2 %**. The €300 moved to the savings account and the €200 of the fund are not expenses, because they still belong
to Ana and Luis.

**What you see while data is missing.** Next to the savings of a month you may see **Not reliable yet**. It means that
there are movements without a category or unmatched transfers, and that the figure may change.

**What these figures are for.** Caudal is an informational tool. It calculates gains in order of purchase (FIFO) and
finds withholdings, but it does not calculate the taxes you have to pay. It is not certified accounting or tax
software. Always check the figures against the documents of your institutions before using them in a tax return or in an
important decision.

## 7. Backups and updates

### 7.1. Make a backup

In Home Assistant, go to **Settings > System > Backups** and create a backup that includes Caudal. Caudal stops for a
few moments while it is made. In Docker, follow the commands in [Backup and restore](13-backup-restore.md).

- **Protect the backup with a password.** It contains your data and your keys, unencrypted.
- **Keep one outside the machine** where Caudal is installed.
- **Make one when you finish the first load**, and then every month and before each update.

You can also make an encrypted copy from Caudal, in **System > Backup and restore**: type the password twice and
select **Create the copy** (see [Encrypted copy](13-backup-restore.md#encrypted-copy-from-the-screen)).

**Do not restore backups of version 1.0.0rc1 or earlier.** They do not contain the database, and restoring them would
lose what you have in Caudal. Those made with 1.0.0rc2 or later do include it.

### 7.2. Update

1. Make a backup.
2. Press **Update** on the add-on page. In Docker, change the image and start the container again.
3. Open Caudal and compare the Summary with the figures you had.

**Do not uninstall the add-on to update it.** Uninstalling deletes its data.

Database changes are applied on their own at the first start. Caudal makes an automatic copy first; if something fails,
it goes back to that copy and does not start. The reason is written in the log.

## 8. When something does not match

### 8.1. Caudal's warnings

Caudal warns you when a piece of data is missing, something does not match or needs a look. A warning does not change
your data: the decision is yours. You will see most of them in the **Summary**, in two boxes:

- **Warnings**: what may affect the figures, such as an old price or a missing exchange rate.
- **Pending**: things to do. Each line is a link to the page where it is solved.

![Summary with the Warnings and Pending boxes, and the link of the interest and withholdings that do not match marked](img/guided-manual/54-avisos-resumen.png)

These are the ones you will see most often:

| Warning | What it means | What to do |
| --- | --- | --- |
| Some prices are out of date | The last known price is used | Download the prices in **Portfolios**. It is normal for funds that publish late. |
| An exchange rate is missing | The accounts in that currency are left out of the figures | Enable the European Central Bank in **Price providers**. |
| There are transfers without a counterpart | The other half of a transfer between funds is missing | Import the other account and apply the proposal in **Possible transfers**. |
| Imports are waiting in preview | You uploaded a file and did not confirm it: nothing has been saved | Open it in **Data tools > Import** and confirm or discard it. |
| Movements without category | They count as income or expenses, but unclassified | Assign one as in section 5.2. |
| Accounts with interest of unknown withholding | Caudal does not know whether the interest arrives already net | Answer the question in section 5.5. |
| Accounts whose interest and withholdings do not match | The withholding found is not the usual one for that interest | Review each interest as in section 5.5. |
| Portfolios not checked with the bank lately | More than three months have passed since the last check | Check them as in section 4. |

When importing, the most common warning is **Many duplicates**. It is normal if the statement overlaps a previous one.
Look at how many rows are new, tick the box and confirm: the repeated ones are not saved again.

![Many duplicates warning in the preview, with the box to continue marked](img/guided-manual/53-aviso-duplicados.png)

If a row looks like a movement you already have, but written in another way, it is listed in **Possible duplicates** with both
texts and what changes highlighted. Say whether it is the same one or they are different.

![Possible duplicates in the preview, with the new text and the one you already have](img/guided-manual/58-posibles-duplicados.png)

To review a whole account, open it and press **Check**. The **Internal review** makes eight checks and says **Fine** or
**Review** for each one. Use the link of those that say **Review**.

![Internal review of an account, with the link of the instruments with an old price marked](img/guided-manual/55-revision-interna.png)

Having no warnings does not guarantee that everything is there: a movement you never imported only shows up when you
compare with the bank.

The full list, with the exact text of each warning and what to do, is in [Caudal warnings](24-warnings.md).

### 8.2. Common problems

| What you see | Most likely cause | What to do |
| --- | --- | --- |
| A home page without figures | Your user has no access | Ask an administrator for the `viewer` level. If nobody is an administrator, fill in `admins` and restart. |
| Your profile does not appear when importing | It has not been verified | Open it in **Data tools > Profiles** and try it with a file. |
| Caudal rejects an `.xls` that you used to convert to `.xlsx` | The profile was made with the converted file | Press **Adapt the profile to this file** and always upload the original. |
| You cannot confirm an import | There are rows with errors | Correct them in the **File** tab, or change the profile. |
| The balance does not follow the amounts of the statement | The order of the rows, the decimals or the signs of the profile | Go over steps 3 and 5 of the wizard. |
| The balance of the account is always off by the same amount | The opening balance is missing or a charge is counted twice | Go over sections 3.2 and 3.5. |
| Income and expenses are too high | Unmatched transfers | Apply the proposals in **Possible transfers** with **From** set to your first movement. |
| A fund has no price | You have not confirmed its source or the provider is off | Go over sections 2.5 and 3.8. |
| A new price is not used | It changed by more than 25 % | Check it and accept or discard it in **Prices to review**. |
| You cannot edit a movement | It is linked to a transfer, a deposit or a loan payment | Undo the link first. |
| You cannot revert an import | Something later depends on it | First undo the match, the adjustment or the opening position. |

If the screen shows a code that starts with `E_` or `W_`, look it up in [Troubleshooting](16-troubleshooting.md).
Caudal's logs contain no amounts or names, so you can show them when you ask for help. Look through them first, just in
case.

To go deeper into any screen, see the other [chapters of the user documentation](README.md). This manual follows the main
path.
