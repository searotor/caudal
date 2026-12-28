# Privacy and security

Caudal is designed so that your financial data does not leave your machine. This page summarises what it does
and what it does not do. The technical detail is in the repository (`docs/THREAT_MODEL.md`).

## What leaves your machine

| Destination | What is sent | When | How to turn it off |
| --- | --- | --- | --- |
| Price providers you enable | The ISIN or ticker, the instrument's identifier at that provider, the currency, the dates and, if it requires it, your API key. | When prices are downloaded. | Disable the provider or the general switch. |
| ECB exchange rates | Currencies and dates. | When exchange rates are downloaded (on by default). | Disable "Exchange rates". |
| GitHub (`raw.githubusercontent.com`), profile catalog | Nothing of yours: only the request for the public files (GitHub sees your IP address). | Only when an administrator presses "Look for new profiles". | Do not press the button. |
| Home Assistant MQTT broker (add-on) | The totals of the sensors you turned on. | Only if you turn the MQTT sensors on. | Turn publication off. |

Never sent: positions, amounts, movements, account names, institutions, holders, categories, descriptions or
counterparties. Caudal **does not connect to banks** or aggregators, has no telemetry and does not check for
updates over the network. The profile catalog ships in the image; new profiles are downloaded only if an
administrator presses "Look for new profiles". What is downloaded is checked, is never added by itself and, if you
add it, stays unverified.

Each price provider you enable may learn which instruments you hold (in practice, the ISINs or tickers you ask
it for). That is why each provider is enabled separately, and unofficial ones require your explicit
confirmation.

## Where your data is

- The database and the keys live in `/data`, with restricted permissions (`0600` for the sensitive files). Anyone
  with access to that folder has access to your data: protect the machine and your copies.
- Passwords are stored with argon2id, with an extra key (`pepper.key`) that is not rotated; passwords are never
  stored in clear or written to logs.
- The [encrypted copy](13-backup-restore.md#encrypted-copy-from-the-screen) holds all your data and, if you want, the
  keys of the providers, protected with your password. Caudal deletes its own copy within an hour; the one you download
  is yours to keep.
- [Counterparties](08-income-expenses.md#reports) are compared on your machine. The amounts you type to simulate money
  to add or to take out are not saved and are not kept in the history of the browser.
- The provider API keys are stored in a separate file, never in the database or in exports, and are never shown
  again.
- The files you upload are temporary: they are kept with restricted permissions and deleted when finished.

## Access

- **Add-on**: only the Home Assistant proxy can reach Caudal. The person who enters is the Home Assistant user,
  and Caudal decides their level ([Users and levels](02-users-and-levels.md)).
- **Docker**: local accounts, passwords of 12 to 128 characters, an attempt limit, sessions that expire after 30
  minutes without activity or after 12 hours, and re-authentication for sensitive actions.
- No second authentication factor.
- Every request that changes something requires a CSRF protection token. Session cookies are `Secure`,
  `HttpOnly` and `SameSite=Strict`.

## Protecting the interface

- A strict content policy: no inline scripts or styles, no third-party resources.
- Texts are escaped in the templates; file data is never executed.
- Formulas, macros and links in spreadsheet files are never evaluated.
- When exporting to CSV, XLSX or ODS, values that start with `=`, `+`, `-` or `@` are written as text, so that a spreadsheet does not run them.
- Requests that come from another website are refused. In the standalone image, a script of your own
  that writes to Caudal (for example with `curl`) must send the `Origin` header with Caudal's address,
  as the browser does.
- Exports are served two at a time and one per user; if another is running, Caudal asks you to retry
  in a few seconds.

## Hostile files

Every uploaded file is treated as potentially malicious: size, row and column limits, a type detected from its
content, reading in an isolated process with memory and time limits, and declarative profiles with no code. A
profile does not accept paths, URLs or expressions.

## Logs and audit

- Logs do not contain amounts, names, descriptions or file names.
- The audit log records who did what and when (for example, a level change or an import), but not the texts.
- Access denials are logged without identity or path.

## What permissions Caudal has

Caudal asks for the minimum it needs, and the add-on package tests check it:

- It only sees its own `/data` folder. It does not mount Home Assistant's `/config`, `/ssl`, `/share`, `/media` or
  `/backup` (empty `map`).
- No access to the Home Assistant, auth or Docker APIs, no `full_access`, no host network and no devices. Its own
  AppArmor profile. From the Supervisor it only asks for the MQTT broker credentials, and only if you turn the sensors
  on.
- It publishes no ports and answers only requests from the address of Home Assistant's Ingress proxy.
- In the add-on the container starts as root only to give `/data` to the application user; after that everything runs
  as an unprivileged user (UID 10001), with no capabilities and `no_new_privs`. In standalone Docker it never runs as
  root, and it is the compose example that drops the capabilities, sets `no_new_privs` and makes the file system
  read-only except `/data` and `/tmp`.

Its permissions give no administrator or root access to Home Assistant or to the machine. A flaw in Caudal could still
expose its own data, reach your local network and, if an MQTT broker is installed, obtain its credentials and publish
to it (even with Caudal's sensors off). With the usual broker add-on those credentials can read and write every topic,
so a flaw could read what your devices report and send commands to them. Flaws in the kernel, Docker or Home Assistant are outside Caudal's control.

## Minimum measures we recommend

- **Do not expose Caudal or Home Assistant directly to the Internet.** Install it on a machine in your local
  network. If you need access from outside, use a VPN (for example WireGuard or Tailscale) instead of opening ports.
- Keep Home Assistant, its operating system and the add-on up to date. Use Home Assistant Core 2026.7.0 or later and
  an up-to-date Supervisor: they fix published flaws, among them ones that let a crafted backup write outside its
  place when it is restored. Home Assistant does not install or update the add-on on an older Core.
- Restore only backups you made yourself.
- In standalone mode, do not put Caudal behind a proxy or any device that changes the address of the client, unless
  it is declared in `CAUDAL_TRUSTED_PROXIES` as explained in [Installation](01-installation.md#reverse-proxy).
  Otherwise everybody appears with the same address and the limits on sign-in attempts stop telling them apart.
- Use strong, unique passwords for Home Assistant (and for Caudal in standalone mode) and, if you can, Home
  Assistant's two-step verification.
- Give the administrator level in Caudal only to those who need it.
- Make encrypted backups and check from time to time that they can be restored.
- Do not install Caudal on a machine shared with people you do not trust: whoever administers the machine can read
  your data.

## Support and maintenance

- Caudal is maintained by a single person in their spare time, and was developed with AI (see [How Caudal is
  made](../../../README.en.md#how-caudal-is-made)). There is no guaranteed support and no deadline for fixing bugs or
  vulnerabilities.
- **There is no guarantee that Caudal will keep starting and working after updates of Home Assistant**, its
  Supervisor or the Python and system base images. A change in them can stop the add-on from building or starting.
  Make a backup before you update Home Assistant.
- The author accepts no liability for security flaws, malfunctions, or loss or leaks of data (see the
  [disclaimer](../../../README.en.md#disclaimer)).

## What Caudal does not protect against

- An attacker with administrator access to the machine or to `/data` can read everything. Caudal does not encrypt
  the database at rest: the protection is the machine, its accounts and your copies.
- An MQTT sensor you turn on is visible to all Home Assistant users; that decision is yours.
- An unofficial provider may stop working or change its format at any time.

## Reporting a vulnerability

Follow the instructions in [SECURITY.md](../../../SECURITY.md). Do not publish a vulnerability in a public issue.
