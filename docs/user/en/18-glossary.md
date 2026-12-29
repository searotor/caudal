# Glossary

## Household data

| Term | Meaning |
| --- | --- |
| **Institution** | Bank, broker, fund manager or platform where you have accounts or positions. |
| **Holder** | Person who owns a share of an account. Has a display name (alias) and a percentage per account. |
| **Account** | Place where cash and positions are kept: current, savings, credit card, term deposit, brokerage, fund account, pension plan or managed portfolio. |
| **Fund account** | Account that holds fund units but has no cash of its own. |
| **Instrument** | Fund, ETF, ETC, share, bond, plan or other asset that is valued. Identified by ISIN, ticker or another code. |
| **ISIN** | International 12-character code that identifies a security. Caudal checks its check digit. |
| **Ticker** | Short trading code of a security on a market. |
| **Movement** | A recorded operation: purchase, sale, contribution, withdrawal, dividend, interest, fee, tax, transfer or adjustment. |
| **Transfer** | A movement that leaves one account and enters another. Caudal pairs it with its counterpart. |
| **Linked transfer** | A transfer between your accounts, or an internal charge, that you accepted in an import or in Possible transfers. Its movements are shown as "Linked": you cannot change their account, type, date, amount, currency or cash account until you undo it. |
| **Internal charge** | A debit on your current account with which you paid for a fund or securities purchase or sale that is already recorded from its account. If you accept it, its statement line is not saved as a movement, so that the money is not counted twice. |
| **Category** | Classification of an income or expense, in two levels. |
| **Rule** | Text condition that assigns a category to the movements that match it. |
| **Planned item** | An income or expense you know is coming, with a date and a recurrence. |
| **Month budget** | What you expect to receive and spend in a month: one amount for each category, bills included. Caudal proposes it and you accept it. |
| **Item of a month** | An expense of one month alone, such as a trip, that you add to the budget with its amount. |
| **Recurring expense** | A charge that repeats every month, quarter or year. |
| **Unexpected expense** | An expense far above the usual. The budget sets it apart and averages it. |
| **Extraordinary** | A movement you mark as a one-off; some reports can leave it out. |
| **Advance to justify** | Money of another person or body that goes through your accounts, or that you pay for them. |
| **Disbursement** | A part of the money of a loan that the bank hands over, sometimes in several goes. |
| **Encrypted copy** | A single file with all your data, protected by a password, that Caudal creates and restores. |

## Import

| Term | Meaning |
| --- | --- |
| **Import profile** | Data description of how to read a type of file. No code. |
| **Verified / unverified profile** | Verified: can be used. Unverified: not applied until you check it with your file. |
| **Community catalog** | Profiles contributed by the community, always added as unverified. |
| **Preview** | The result of reading a file before saving anything. Expires after 24 hours. |
| **Import batch** | Each confirmed import. It can be reverted if nothing depends on it. |
| **Deduplication** | Automatic discarding of rows that were already imported. |
| **Snapshot** | A picture of an account's positions and balance at a date, used for reconciliation. |
| **Opening position** | Starting point of an account when the history does not reach back far enough. |
| **Reconciliation** | Comparison of a snapshot with what Caudal calculates. |

## Calculations

| Term | Meaning |
| --- | --- |
| **Net worth** | Value of all your positions and balances, in the base currency. |
| **Base currency** | Currency in which totals are shown. |
| **FIFO cost** | Cost method: the first units bought are the first sold. |
| **Unrealised gain** | Gain or loss on what you still hold, compared with its cost. |
| **Realised gain** | Gain or loss on what you have already sold. |
| **TWR** | Time-weighted return: measures the investment without counting when you contributed. |
| **XIRR** | Return that takes into account when and how much you contributed or withdrew. With less than a year invested it is shown over the period («in the period»); from a year on, per year («per year»). |
| **Unrealised gain** | Market value of what you still hold minus what it cost (FIFO cost). It is not the gain of the period, which uses the net flows: they differ once you have sold something. |
| **Not enough history** | The period starts before the first operation of the account, so its figures would be those of «Since the start». |
| **Liquidity** | Cash available in the accounts that count as liquidity, plus the deposits that mature within the horizon. |
| **Savings rate** | Savings of the month divided by its income. |
| **Wealth bridge** | Split of the change in net worth into savings, returns and other. |
| **Projection** | Simulation of net worth with constant savings and return that you choose. |
| **Portfolio** | Positions of one or several accounts followed together, with targets of their own. |
| **Target and margin** | The share of the portfolio you want in each position, and how far it may stray. |
| **Reference** | A mix of instruments or a fixed rate that you compare a portfolio with. |

## Access and add-on

| Term | Meaning |
| --- | --- |
| **Level** | What you can do in Caudal: `admin`, `viewer` or `guest`. |
| **Cover page with no data** | The `guest` page, with no figures or names. |
| **First-start token** | Single-use code that creates the first administrator in Docker. Expires after 24 hours. |
| **Session** | Active access after signing in. Expires after 30 minutes without activity or after 12 hours. |
| **Add-on** | Home Assistant add-on that runs Caudal. |
| **Ingress** | Home Assistant mechanism that serves an add-on's panel through its own proxy. |
| **Supervisor** | Home Assistant component that manages add-ons and, in this case, the MQTT broker credentials. |
| **MQTT** | Messaging protocol used by a broker to publish and read values, such as Home Assistant sensors. |
| **TLS** | Encryption of HTTP traffic (HTTPS). |
| **Reverse proxy** | Server that receives the browser's connections, applies TLS and forwards them to Caudal. |
| **Hot / cold copy** | Copy made with Caudal running (with a consistent snapshot) or with the service stopped. |
