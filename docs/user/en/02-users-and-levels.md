# Users and levels

Caudal has three access levels. The level decides which screens you see and whether you can change
anything. In the add-on, the users are the Home Assistant users; in Docker, you create them inside
Caudal.

## Access levels

| Level | Can see | Can change | What you see on entry |
| --- | --- | --- | --- |
| `admin` | All screens, including users, audit and export. | Everything: import, edit, configure profiles, prices, categories, levels and users. | The summary and the rest of the application. |
| `viewer` | All data screens: wealth, accounts, portfolios, movements, income and expenses, reconciliation, prices. | Nothing. Any form submission gets a 403. | The summary and the data screens. |
| `guest` | Only the cover page, with no figures, names or activity dates. | Nothing. | The cover page with a message: "You do not have permission to view data. Ask an administrator for access." |

A user without permission gets no hints: the answer is the same whether or not the screen exists.

## Add-on mode (Home Assistant)

### Initial administrators

The add-on `admins` option is the list of Home Assistant user names that become Caudal `admin`.
Only Home Assistant administrators can edit it.
A name in it may hold letters, digits, spaces and punctuation (such as `.`, `-`, `_` or `@`), but no
symbols (such as `+`), emoji or invisible characters. An entry like that makes nobody an
administrator: the add-on starts, ignores it, and records it in its log and in the audit by its
position in the list (`role.admin_name_refused`). Someone who was already an administrator under
that entry before an update stays one. The same characters apply to access given in advance by
username (`E_NAME_FORM`).

- Each name is linked to the internal Home Assistant identifier of the first user who presents it.
  If that user changes their name, they keep the level; if another user starts using the same name,
  they do not receive `admin` and a notice appears.
- The administrators listed in the option are fixed `admin` users: Caudal cannot demote them. To
  remove their level, edit the add-on option and restart.
- If the option is empty, **nobody is an administrator**: everyone sees the cover page with the notice
  "Caudal has no administrators…". Fill in at least one name and restart the add-on.

### Home Assistant users

Every Home Assistant user can open the panel. Their first visit creates a row on the **Home Assistant
users** screen with the `guest` level. A user who has never opened Caudal does not appear in that list
until they do.

To change a level, an `admin` opens **Home Assistant users** and chooses `admin`, `viewer` or `guest`.
The change requires typing the confirmation word (`confirm`, or `confirmar` in Spanish). The rules are:

- Nobody changes their own level.
- An administrator listed in the option cannot be demoted from Caudal.
- The installation cannot be left without any `admin`.
- Every change is recorded in the audit log (ids and levels, never names).

### Giving access in advance

So that someone who has never opened Caudal comes in with the `viewer` level, in **Home Assistant
users > Give access in advance** write their Home Assistant user ID or their username. The ID is
safer, because a username can be renamed: you see it in Home Assistant, in **Settings > People >
Users**, in the details of the user (with advanced mode on). With a username, the access goes to the
first user who enters with it.

- It is applied on their first access and then leaves the list of pending accesses. Before they enter,
  you can **Cancel** it.
- Only `viewer` is given. The `admin` level is never given in advance: give it from the list once they
  have entered. An access given in advance and not used yet does not count as an administrator.
- It does not work for someone who has already entered (`E_HA_USER_SEEN`) nor for the names of the
  `admins` option (`E_ADMIN_FIXED`). At most 100 can be pending at a time.

### Revoking access

In the list, **Revoke access** sets a user back to the `guest` level, which only sees the home page.
It asks for the confirmation word and takes effect on their next page, because the level is read on
every request. The same rules hold: nobody revokes themselves and there is always at least one
`admin`. If two administrators revoke each other at the same time, the changes are applied one after
the other and the second is refused (`E_FORBIDDEN`), because its author is no longer an
administrator.

An administrator of the `admins` option cannot be revoked from Caudal. To remove one, first give the
`admin` level to someone else in the list; then, in Home Assistant, open **Settings > Apps >
Caudal > Configuration**, delete their name from `admins`, save and restart the add-on.

## Standalone mode (Docker)

### First administrator

The first user is created on `/setup` with the first-start token and becomes `admin`
(see [Installation](01-installation.md#first-start)).

### Creating and managing users

Only an `admin` enters **Users**:

- **Create**: enter the user name and the level (default `guest`). Caudal generates a random initial
  password, shown once. It expires after 72 hours and must be changed at the first sign-in.
- **Level**: switch between `admin`, `viewer` and `guest`, with the same rules as the add-on (nobody
  changes their own level; at least one `admin` always remains).
- **Reset password**: generates a new random initial password, forces a change and closes the other
  sessions of that user.
- **Disable**: the user cannot sign in; their sessions are closed.
- **Sessions**: view and close each user's active sessions.

Sensitive actions ask you to confirm your password (re-authentication, valid for 5 minutes).

### Passwords

- Between 12 and 128 characters. There are no rules about uppercase, digits or symbols: a long
  passphrase is better than a short password with symbols.
- Caudal rejects very common passwords, passwords with repeated or sequential characters, and
  passwords that contain your user name.
- You can paste the password and show or hide it. A strength indicator is computed in your browser;
  nothing is sent.
- Changing the password closes your other sessions.

### Sessions and failed sign-ins

- A session expires after **30 minutes without activity** and, in any case, after **12 hours**.
  **My sessions** shows your active sessions (browser, start and last activity) and lets you close the
  others.
- After a failed sign-in, Caudal waits a time that grows with each failed attempt (per account and IP,
  and per account). The longest wait is 15 minutes. It never locks an account permanently: after the
  wait you can try again.
- After too many attempts you will see "Too many attempts. Wait a few minutes and try again."

### Recovering access

If you forget the password of the only administrator, reset it from inside the container. Find the
container name with `docker compose ps` (by default `caudal-caudal-1`) and run:

```
docker exec <container> /opt/caudal/drop.sh python -m app.cli reset-password <username>
```

The command must run as the Caudal user, not as root: the container already runs as that user, and the
command refuses to run as root. For a **disabled** user the reset is refused unless you add `--enable` at
the end of the command, which enables the account again.

The command prints a random temporary password (once, valid for 72 hours) that must be changed at the
first sign-in, and closes that user's sessions. To close every session:

```
docker exec <container> /opt/caudal/drop.sh python -m app.cli revoke-sessions
```

More detail in `docs/OPERATIONS.md`.

In Home Assistant mode there are no local passwords: sign-in is the Home Assistant one. To regain the
administrator level there, a Home Assistant administrator adds your user name to the `admins` option and
restarts the add-on.

Important: the `pepper.key` file, in `/data`, takes part in every password check. Caudal does not recover
it: if it is lost, all passwords stop working and must be reset with the command above. Always keep it
together with your data copy (see [Backup and restore](13-backup-restore.md)).

## No second factor

Caudal has no second authentication factor. In Home Assistant, access is protected by the Home
Assistant sign-in. In standalone mode, your password is protected by the attempt limits and by the
network access you configure.
