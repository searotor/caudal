<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/logo-oscuro.png">
    <img src="docs/img/logo-claro.png" alt="Caudal" width="250" height="100">
  </picture>
</p>

<p align="center"><strong>Your household finances, on your own machine.</strong><br>
What you own, what you owe, what you earn and what you spend, in one place and without connecting your banks.</p>

<p align="center">
  <a href="README.md">Español</a> ·
  <a href="docs/user/en/README.md">User manual</a> ·
  <a href="docs/user/en/23-guided-manual.md">Step-by-step guide</a> ·
  <a href="CHANGELOG.md">Changelog</a> ·
  <a href="LICENSE">AGPL-3.0</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/readme/net-worth-en-dark.png">
  <img src="docs/img/readme/net-worth-en-light.png" alt="Net worth screen: assets, debts and how they changed over five years">
</picture>

<sub>Note: The screenshots do not show real data.</sub>

# Caudal

Caudal is a free, open source application for tracking your household's savings and investments. It runs on **Home
Assistant** or with **Docker**. From there, you download the statements from your bank or broker and import them, and
Caudal works out each month's savings, the return on your investments and how your net worth evolves.

> [!IMPORTANT]
> **Caudal has been made entirely with artificial intelligence.** Its maintainer directed and tested it, but did not
> review the code. It comes with no warranty: the maintainer accepts no liability and you use it at your own risk. Read
> [how it is made](#how-caudal-is-made) and the [disclaimer](#disclaimer) before you install it.

## Why it exists

I had kept spreadsheets for years because I could not find an application that handled my household's day-to-day
finances and savings as a whole. Keeping your accounts that way is easy at first, but it ended up as a tedious and
pointless chore once it started to take too much time. If you want to know the whole story, I tell it in [Why Caudal
exists](docs/user/en/README.md#why-caudal-exists).

## What you can do

### Bring all your wealth together

- Current and savings accounts, credit cards, deposits, funds, ETFs, shares, pension plans and managed portfolios, from
  any institution.
- Homes, vehicles and other assets, with an estimated value.
- Loans and mortgages, with their amortisation schedule, rate reviews, early repayments and expenses.
- Several holders, each with their share of each account.

### Know how your investments are doing

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/readme/fund-en-dark.png">
  <img src="docs/img/readme/fund-en-light.png" alt="Page of an invented fund: position, unrealised gain, and value compared with the money contributed">
</picture>

- Time-weighted return (TWR) and return based on your contributions (XIRR).
- Unrealised and realised gains with the FIFO method: the oldest units are sold first.
- Transfers between funds that keep the cost and the purchase date, even when one is split across several funds.
- Daily prices from the sources you enable, and European Central Bank exchange rates.
- Your own portfolios with targets: how to share out new money, what selling or switching would mean, and reports of
  result, costs, falls and concentration.

### Understand your savings

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/readme/savings-en-dark.png">
  <img src="docs/img/readme/savings-en-light.png" alt="Monthly bridge: how much of the change in net worth comes from savings and how much from returns">
</picture>

- Income, expenses and savings rate for each month, with reports by category, holder and counterparty.
- A budget for the month that Caudal proposes from your movements, and the expenses that repeat, with their price rises.
- Categories from your own rules, and suggestions that Caudal learns, with a statistical model and on your machine, from
  what you have already classified.
- How much of the change in your net worth comes from what you save and the interest it may earn, and how much from your
  investments.
- A cash-flow forecast with your planned income and expenses.
- Advances to account for, the money of others that goes through your accounts, do not count as your income or expense.

### Import without fighting your institutions' file formats

- A wizard helps you describe once how to read each institution's file. You then reuse it every month.
- It reads CSV, XLS, XLSX, HTML tables saved as `.xls` and Portfolio Performance XML. Caudal does not read PDF files.
- You see a preview before anything is saved, and you can undo an import.
- It automatically recognises transfers between your accounts and proposes them, so they do not count as an expense or
  an income.
- Caudal compares your figures with your institution's and tells you when they do not match.

The [community catalog](profiles/community/README.md) includes profiles for reading files from Santander, Openbank,
Pibank, MyInvestor and Inversis, and more will be added little by little. Bear in mind that Caudal is not affiliated
with these institutions and that every profile arrives unverified, so before you can use it, Caudal will show you how to
verify it with a file of your own.

## Your data stays with you

- **Caudal does not connect to your banks** or ask for their passwords. It has no telemetry and no cloud account.
  Everything is managed locally and **stored on your machine**, in a folder you control.
- **To get prices**, Caudal sends only the product identifier, the currency, the dates and, if the source requires one,
  your API key so that it can connect. Caudal never sends amounts, positions, accounts or names.
- **Right after installing**, Caudal only downloads the European Central Bank exchange rates, so you enable the other
  sources according to your needs.
- **Look for new profiles** downloads the public list from GitHub only when you ask for it.

You will find more details and information in [Privacy and security](docs/user/en/15-privacy-security.md).

## What Caudal does not do

- **It does not work out the tax you have to pay.** It shows gains and finds withholding, and you must check them.
- **It is not an adviser.** It does not recommend investments or predict returns. Its projections are simulations with
  assumptions that you choose.
- **It does not download movements from your banks.** You have to import the files or enter the movements manually.

## Installation

### On Home Assistant

You need Home Assistant OS with Home Assistant Core 2026.7.0 or later, on an `amd64` or `aarch64` machine.

[![Add the repository to Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fsearotor%2Fcaudal)

1. Press the button above. To do it by hand, go to **Settings > Apps > Install app**, open the menu, choose
   **Repositories** and add `https://github.com/searotor/caudal`.
2. Open **Caudal** in the store and press **Install**.
3. In the **Configuration** tab, enter your Home Assistant user name in `admins` and save. Without this step, every user
   sees only a cover page with no figures.
4. Start Caudal and open it.

Home Assistant now calls "apps" what used to be add-ons.

### With Docker

```sh
mkdir caudal && cd caudal
curl -fsSLo compose.yaml https://raw.githubusercontent.com/searotor/caudal/v1.1.1/docker/compose.example.yaml
docker compose up -d
docker compose logs caudal
```

Open `http://localhost:8099/setup` on that same machine, enter the one-time code shown in the log and create the first
administrator. To reach it from other devices you need HTTPS: see
[Installation](docs/user/en/01-installation.md#tls-modes).

> [!WARNING]
> Do not expose Caudal or Home Assistant directly to the Internet. To reach them from outside, use a VPN.

## First steps

1. Choose the base currency, the time zone and the country in **System > Settings**.
2. Create your institutions, the holders and the accounts.
3. Add a profile from the catalog or create your own in **Data tools > Profiles**, and verify it with a file.
4. Import the statements, review the preview and confirm.
5. Compare the balance and the units with your institution's.

**Data tools > First steps** marks what you have already done. The [step-by-step
guide](docs/user/en/23-guided-manual.md) goes through the whole process with pictures, and [Daily
use](docs/user/en/22-daily-use.md) explains the monthly routine.

## Backups

From **System > Backup and restore** you make an encrypted copy of everything in a single file, protected with your
password. It is restored in an empty installation, also when you move from Home Assistant to Docker or back. Without the
password nobody can open it, and that includes you.

On Home Assistant, its backups include all of Caudal's data. With Docker, copy the data volume. Make a backup before
every update, keep it encrypted, and do not uninstall Caudal to update it. The steps are in [Backup and
restore](docs/user/en/13-backup-restore.md) and [Updating](docs/user/en/14-updating.md).

## Help and contributing

- **Questions:** start with the [FAQ](docs/user/en/17-faq.md) and [Troubleshooting](docs/user/en/16-troubleshooting.md).
- **Bugs and ideas:** open an [issue](https://github.com/searotor/caudal/issues). Never attach statements or screenshots
  with real data.
- **Security flaws:** do not open a public issue. Follow [SECURITY.md](SECURITY.md).
- **Your bank's profile:** on the profile page, **Prepare for the community** builds a package with a sample with
  made-up data. Check it and attach it to the [GitHub
  form](https://github.com/searotor/caudal/issues/new?template=community-profile.yml).
- **Code:** read [CONTRIBUTING.md](CONTRIBUTING.md).

## How Caudal is made

Caudal has been written entirely with artificial intelligence. The code, the tests and the documentation were produced
by an AI coding assistant (Claude Code, by Anthropic), directed by me. Bear in mind that I have not reviewed the code,
but I have tested the application on my own devices, although I cannot guarantee that it is completely free of errors.
Every change goes through automated tests and AI-assisted security reviews, but no human has written or audited the code
line by line. Keep this in mind when you decide whether to use it, and review the code yourself if you need that
assurance. [How Caudal was developed](docs/HISTORY.md) tells the whole process.

## Disclaimer

Caudal is provided **"as is", without warranty of any kind**, express or implied, including but not limited to the
warranties of merchantability, fitness for a particular purpose and non-infringement. In no event shall the authors or
copyright holders be liable for any claim, damages or other liability, whether in an action of contract, tort or
otherwise, arising from, out of or in connection with the software or its use. This restates sections 15 and 16 of the
[AGPL-3.0](LICENSE), which govern.

- **You use it at your own risk.** You are solely responsible for how you install, configure and use Caudal, for the
  data you enter, for keeping your own backups and for any decision you take based on its figures.
- **It is not financial, investment, tax or legal advice.** Its figures (valuations, returns, withholdings, projections,
  suggested categories) are estimates computed from the data you provide and from public prices that may be wrong, late
  or missing. Always check them against your institution's statements and, where it matters, with a qualified
  professional.
- **It is an informational tool:** it helps me understand what is happening with my finances, and I hope it helps you
  too, but it should be clear what it is not: it is not software approved or certified for accounting or tax management,
  and it does not replace your institutions' documents or the advice of a professional.
- **Check the tax figures.** Gains, withholding and the other figures are calculated from the data you import or enter;
  for that reason, they may be incomplete or contain errors. **Before using them in a tax return or to pay taxes, always
  check them against the tax information from your financial institutions and from the tax authority.** Each user is
  responsible for the data they declare and for the use they make of Caudal.
- **No guaranteed support or compatibility.** Bear in mind that, for now, I maintain Caudal without any other help and
  in my spare time. Although developing with AI is much simpler, I cannot guarantee that it will keep improving, or that
  it will keep starting and working after updates of Home Assistant, its Supervisor or the base images of Python and of
  the system where you have installed it.
- **Minimum security.** Do not expose Caudal or Home Assistant directly to the Internet (use at least a VPN to reach it
  from outside), keep everything updated and make encrypted backups. See [Privacy and
  security](docs/user/en/15-privacy-security.md).
- **Third-party services.** The price providers you use (the European Central Bank's exchange rates are on by default;
  the others only if you enable them) have their own terms of use, which apply to their users, not to me.

## License

Caudal is free software under the [AGPL-3.0](LICENSE) license, with an [additional permission](LICENSE-EXCEPTION.md) to
distribute it together with xlrd, the library that reads `.xls` files.

Caudal includes third-party components, each under its own license. They are listed in the [third-party
notices](THIRD_PARTY_NOTICES.md), and the full texts are in [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).

This product includes software developed by David Giffin <david@giffin.org>.
