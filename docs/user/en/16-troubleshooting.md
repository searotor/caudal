# Troubleshooting

Start with the symptom. If it does not appear, look at the error code on the screen or in the log and search for
it in the [code table](#error-code-table). Caudal's logs never contain amounts, names or file names: you can share
them when you ask for help without revealing your data, but check any line first.

## Common symptoms

### Install or Update is greyed out in Home Assistant

Home Assistant Core is older than 2026.7.0: update Core first.

### Home Assistant offers no update

If you installed from the local folder, check that `version` in `config.yaml` was raised, then reload the app
store (**Settings > Apps > Install app**, **Menu**, **Check for updates**).

### I see a cover page with no figures

Your level is `guest`. Ask an administrator to give you `viewer` or `admin`. In the add-on, if nobody is an
administrator, everyone sees the cover page with a notice: fill in the add-on `admins` option and restart.
See [Users and levels](02-users-and-levels.md).

### The Home Assistant panel gives a 403 outside the sidebar

Caudal only answers through the panel (Ingress). Do not open the internal address of the add-on or type it
yourself: use the **Caudal** entry in the sidebar or the Home Assistant mobile app.

### The page says TLS must be enabled, or the browser does not accept the cookie

You are entering with a name other than `localhost` in `off` mode. Two options: enter from the machine itself with
`http://localhost:8099`, or set `CAUDAL_TLS=proxy` behind a proxy with TLS, or `cert`/`self-signed`
(see [Installation](01-installation.md#tls-modes)).

### "Host not allowed" or a 400 appears

The name you enter with is not in `CAUDAL_ALLOWED_HOSTS`. Add it (without wildcards) and restart the container.
With `proxy`, also check that the proxy sends the right `Host` and `X-Forwarded-Proto: https`.

### The first-start token does not appear

There is already a user (the token is only generated while there are none), or the log has not been shown again:
look at `docker compose logs caudal` after a restart. The token expires after 24 hours; every start without users
generates a new one.

### "Too many attempts" when signing in

There is a delay after failed sign-ins. Wait a few minutes and try again with the right password. If you have
forgotten it, see [Users and levels](02-users-and-levels.md#recovering-access).

### The import cannot be confirmed

The preview has rows with errors (`E_BATCH_HAS_ERRORS`). Review the errors by row and field, fix the profile or
exclude the rows, and generate the preview again. If the file is not the one you previewed, upload it again
(`E_FILE_HASH_MISMATCH`). If there are no errors, look for something still to decide, such as the **Possible duplicates**.
See [Importing files](04-importing-files.md).

### "The movements changed since the proposal was made" appears when confirming or undoing

One of the movements of an accepted transfer or internal charge has changed (amount, date, account, currency, type or
category) or no longer meets the conditions (`E_MATCH_STALE`, or `E_MATCH_NOT_ELIGIBLE` on the screen). Nothing has been
written. Load the preview again, or reload the **Possible transfers** page, and review the proposals. When undoing, the
same code appears if the absorbed line can no longer return to the statement because an identical movement already
exists: review that movement first. See [Importing files](04-importing-files.md#transfers-and-internal-charges-in-the-preview).

### I cannot change the date, amount or account of a movement

The movement belongs to an applied match and is shown as **Linked** in **Movements** (`E_MOVEMENT_HAS_MATCH`). While it is
linked you cannot change its account, type, date, amount, currency or cash account, nor delete it or unpair it. Undo the
match in **Possible transfers**, **Applied** tab, and then make the change. The other fields can still be edited.

### I cannot revert an import

If `E_BATCH_HAS_MATCHES` appears, a match applied afterwards depends on the movements of that import. Undo that match in
**Possible transfers**, **Applied** tab, and then revert the import again. See
[History and reversal](04-importing-files.md#history-and-reversal).

### The preview proposes no transfer and `W_MATCH_TRUNCATED` appears

There are too many saved movements similar to the rows of the file. For safety, the preview does not propose any pair of
this kind, not even an ambiguous one. This is not a fault in your file: review in **Possible transfers** with a shorter
window. There is no need to import again.

### The "Possible transfers" screen calculates nothing

`W_SCAN_TRUNCATED` appears because the window holds more than 20,000 movements. Narrow the **From** and **To** dates (for
example, one quarter at a time) and press **Search**.

### A price is not updated

Check, in this order:

1. That the provider is enabled in **System > Price providers** and that automatic download is on.
2. That the instrument has an open position or is being watched, and that its source is **confirmed**.
3. On the instrument's screen, the source failures and its last valid price.
4. If the provider says `E_PROVIDER_BUDGET` or `E_PROVIDER_QUOTA`, you have used up the request allowance: wait
   until the next day.
5. If it says `E_PROVIDER_AUTH`, the API key was rejected: enter it again.
6. If the source answers and the price is old, the fund may not have published it yet. **Portfolios** says **Old price**. If
   it stays so, add a second source on the instrument's screen.

### A price shows under "Prices to review"

The new price is more than 25% away from the previous one. Check it with the source, and accept or discard it.
Meanwhile Caudal uses the previous price.

### The reconciliation does not add up

See [Resolving a difference](06-reconciliation.md#resolving-a-difference). The most common cause is a missing
transactions file or a reversed sign in the profile.

## Startup codes

If Caudal does not start, the log shows `STARTUP_REFUSED` with `reason=<code>`. The backup tool
(`dbtool.py`, which the add-on runs at start, and which you run with the commands in
[Backup and restore](13-backup-restore.md)) writes `caudal-dbtool <code>` instead. Codes starting with `W_`
are warnings: Caudal still starts. These are the startup codes:

| Code | Meaning | What to do |
| --- | --- | --- |
| `E_PORT` | `CAUDAL_PORT` is not a port between 1 and 65535. | Correct the value. |
| `E_ADDON_OPTIONS` | The add-on options cannot be read. | Check them in the add-on configuration. |
| `E_INGRESS_NO_OPTIONS` | Add-on mode without valid options. | Reinstall or check the options. |
| `E_TLS_MODE` | `CAUDAL_TLS` has a value that is not allowed. | Use `off`, `proxy`, `cert` or `self-signed`. |
| `E_ALLOWED_HOSTS_WILDCARD` | `CAUDAL_ALLOWED_HOSTS` contains a wildcard. | Write exact names. |
| `E_ALLOWED_HOSTS_INVALID` | A name in `CAUDAL_ALLOWED_HOSTS` is malformed. | Correct the name. |
| `E_TRUSTED_PROXIES_INVALID` | `CAUDAL_TRUSTED_PROXIES` contains something that is not an exact IP. | Use IPs without networks or wildcards. |
| `E_TLS_PROXY_NEEDS_PROXIES` | `CAUDAL_TLS=proxy` without trusted proxies. | Set `CAUDAL_TRUSTED_PROXIES`. |
| `E_TLS_MISSING` | `cert` mode without `cert.pem` or `key.pem` in `/data/tls`. | Copy the files, with mode `0600`. |
| `E_TLS_INVALID` | The certificate or key is not valid or they do not match. | Check the pair of files. |
| `E_TLS_EXPIRED` | The certificate has expired. | Renew it. |
| `E_DB_UNREADABLE` | The database cannot be opened. | Restore a copy. |
| `E_DB_INTEGRITY` | The database fails `integrity_check`. | Restore an earlier copy ([Backup and restore](13-backup-restore.md)). |
| `E_DB_REVISION` | The database is not at the latest schema version. | Check the log and, if it persists, restore a copy. |
| `E_DB_NO_MIGRATIONS` | The installed version has no migrations. | Reinstall the image. |
| `E_DB_CORRUPT` | The database file is damaged or is not a SQLite database. | Restore an earlier copy. |
| `E_DB_MIGRATION` | A schema migration failed at start. | Check the log. If it persists, restore a copy and report it. |
| `E_DB_MISSING` | `/data` has keys or a snapshot but no `caudal.db` (or it is a folder, or `snapshot/` cannot be read): Caudal does not start empty. | See [If the database is missing](13-backup-restore.md#if-the-database-is-missing). |
| `E_KEYS_MISSING` | There is a used database but `secret.key` or `pepper.key` is missing. No new keys are created without permission. | See [If the keys are missing](13-backup-restore.md#if-the-keys-are-missing). |
| `E_KEYS_MISMATCH` | `secret.key` or `pepper.key` is not the one this database was used with. | See [If the keys are missing](13-backup-restore.md#if-the-keys-are-missing). |
| `W_NEW_KEYS_ACCEPTED` | Caudal started with new keys because you asked for it. | Turn the option off and reset the passwords. |
| `W_SESSIONS_REVOKED` | Every session was closed because new keys were accepted. | Sign in again. |
| `W_ACCEPT_NEW_KEYS_ON` | The option to accept new keys is still on. | Turn it off (or remove `CAUDAL_ACCEPT_NEW_KEYS`) and restart. |
| `I_SNAPSHOT_REMOVED` | Information: the add-on deleted an old snapshot in `snapshot/`. | Nothing. |
| `W_SNAPSHOT_LEFTOVER` | The old `snapshot/` folder could not be deleted. | Restart the add-on. If it goes on, make a backup, uninstall the add-on, reinstall it and restore that backup. |
| `I_WIPE_COPIES_REMOVED` | Information: the copy the total deletion could not delete has been removed. | Nothing. |
| `E_PREMIGRATION_SPACE` | There is no room in `/data` for the copy made before upgrading. Nothing was changed. | Free some space (a little more than the size of `caudal.db`) and start again. |
| `E_PREMIGRATION_COPY` | The copy made before upgrading the database could not be written. Nothing was changed. | Check the free space and that `/data/pre-migration` is not a link, and start again. |
| `E_PREMIGRATION_RESTORE` | The upgrade failed and the earlier copy could not be put back. | Delete nothing in `/data`. Follow [Rolling back by hand](13-backup-restore.md#rolling-back-by-hand) or restore a backup. |
| `I_PREMIGRATION_COPY` | Information: the copy before upgrading the database was saved. | Nothing. |
| `I_PREMIGRATION_RESTORED` | The upgrade failed and the earlier database was put back. | Your data is as before. Go back to the earlier version or report it. |
| `E_KEY_INVALID` | `secret.key` or `pepper.key` exists but is not a regular file of 32 bytes, is a link or cannot be read (permissions). | Restore the file from your copy. Do not create it by hand. |
| `E_DATA_SYMLINK` | `caudal.db` or `tmp` in `/data` is a symbolic link. Caudal does not follow links. | Replace the link with the real file or folder. |
| `E_CONFIG` | Caudal refused to start for a reason that has no code of its own. | Check the log lines before it. If it persists, report it. |
| `E_USAGE` | `dbtool.py` was run without one of its commands (`snapshot`, `restore`, `cleanup`). | Use one of the commands in [Backup and restore](13-backup-restore.md). |
| `E_NO_DATABASE` | `dbtool.py snapshot` found no `caudal.db` in `/data`: there is nothing to copy yet. | Start Caudal once, then make the copy. |
| `E_SNAPSHOT_DIR` | The `snapshot` folder in `/data` is a link or does not belong to the Caudal user. | Remove the `snapshot` folder from `/data` and try again. |
| `E_SNAPSHOT_FAILED` | The snapshot could not be written. | Check the free space and the permissions of `/data`, then try again. |
| `E_SNAPSHOT_INTEGRITY` | The new snapshot fails the integrity check. It is not used; the previous snapshot is kept. | Check the live database: if it is damaged, the start shows `E_DB_INTEGRITY`. Then repeat the copy. |
| `E_RESTORE_INTEGRITY` | The snapshot to restore fails the integrity check. Nothing is restored. | Restore an earlier backup ([Backup and restore](13-backup-restore.md)). |
| `E_RESTORE_UNREADABLE` | The snapshot cannot be opened as a database. | Restore an earlier backup. |
| `E_RESTORE_PLACE` | The files of a copy restored from the screen could not be moved. Nothing is lost: they are in `/data/restore`. | Check the free space and the permissions of `/data`, do not delete `/data/restore` and start again: it goes on where it was. |
| `E_UNHANDLED` | Unexpected failure at start. | Start again. If it goes on, open an issue with the lines of the log, which do not carry your data. |
| `RESTORE_UNDONE` | The restored installation did not start (`not_started`), or the system stopped it in three starts in a row (`killed`), and the previous one is back. | Your data is as before. With `not_started`, look at the code of the line above (`STARTUP_REFUSED`). With `killed`, the usual reason is too little memory: give the container more and restore again. |
| `W_RESTORE_START` | Warning: a start of the restored installation could not be noted. | Check that there is free space in `/data`. |
| `RESTORE_DISCARDED` | The restoration was not made: part of the copy was missing (`incomplete`) or someone added data before the restart (`not_empty`). Nothing has been changed. | Restore the copy again in an empty installation. |
| `E_RESTORE_FAILED` | The snapshot could not be copied into `/data`. | Check the free space and the permissions of `/data`, then start again. |
| `I_RESTORED` | Information, not an error: `dbtool.py restore` put the snapshot in place. | Nothing. Check the figures on **Summary**. |
| `W_PERM_DB` | Warning: `caudal.db` is readable by other users. | Set mode `0600`. |
| `W_PERM_DB_WAL` | Warning: the `caudal.db-wal` file is readable by other users. | Set mode `0600`. |
| `W_PERM_DB_SHM` | Warning: the `caudal.db-shm` file is readable by other users. | Set mode `0600`. |
| `W_PERM_SECRET_KEY` | Warning: `secret.key` is readable by other users. | Set mode `0600`. |
| `W_PERM_PEPPER_KEY` | Warning: `pepper.key` is readable by other users. | Set mode `0600`. |
| `W_KEYS_MODE_FIXED` | Warning: other users could read a key file (`secret.key`, `pepper.key` or `provider_keys.json`; the log says which one: `secret`, `pepper` or `providers`); Caudal has made it private again (`0600`). | Nothing. If someone else can get into that machine or its copies, change the key of the provider. |
| `W_PERM_TMP` | Warning: the `tmp` folder is readable by other users. | Set mode `0700`. |
| `W_PERM_TMP_FILE` | Warning: a file in `tmp` is readable by other users. | Set mode `0600`, or remove the file. |
| `E_WIPE_COPIES` | The total deletion removed the data but not a copy in `pre-migration/` or `snapshot/`, or could not empty the database journal. | Restart Caudal (in Home Assistant, the add-on): it tries again at every start and once a day, only with what was there before the deletion. In Docker, if it goes on, check that those folders are not links. |
| `I_PREMIGRATION_EXPIRED` | Information: the copy made before upgrading was deleted, 30 days later. | Nothing. |
| `W_PREMIGRATION_EXPIRE` | Warning: the copy made before upgrading could not be noted or deleted. | Look at `/data/pre-migration`. |
| `W_PERM_PREMIGRATION` | Warning: the `pre-migration` folder is readable by other users or is a link. | Set mode `0700`. |
| `W_PERM_PREMIGRATION_FILE` | Warning: a copy in `pre-migration` is readable by other users. | Set mode `0600`. |
| `W_PERM_SNAPSHOT` | Warning: the `snapshot` folder is readable by other users or is a link. | Set mode `0700`. |
| `W_PERM_SNAPSHOT_FILE` | Warning: a file in `snapshot` is readable by other users. | Set mode `0600`. |
| `W_CACHE_UNUSED` | Warning during use, not at start: one calculation ran without the daily cache. The figures are right, only slower. | Nothing. Report it if it repeats. |

## Error code table

These are the closed codes Caudal shows, with the interface text in English. The `E_*` codes also appear in the
application's responses. A code that is not listed here should not appear; if you see one, report it.

| Code | Text shown by the interface (English) |
| --- | --- |
| `E_FORBIDDEN` | You do not have permission to do this. |
| `E_AUTH_REQUIRED` | Your session has expired. Sign in again. |
| `E_LOGIN` | Wrong username or password. |
| `E_LOGIN_THROTTLED` | Too many attempts. Wait a few minutes and try again. |
| `E_SETUP_TOKEN` | The setup token is not valid. |
| `E_SETUP_CLOSED` | The initial setup is already done. |
| `E_PASSWORD_CURRENT` | The current password is not right. |
| `E_PASSWORD_SHORT` | The password is too short. |
| `E_PASSWORD_LONG` | The password is too long. |
| `E_PASSWORD_COMMON` | That password is too common. |
| `E_PASSWORD_TYPE` | The password is not valid. |
| `E_PASSWORD_CHANGE_REQUIRED` | You must change your password first. |
| `E_CONFIRMATION_REQUIRED` | Type the confirmation word to continue. |
| `E_REAUTH_REQUIRED` | Confirm your password to continue. |
| `E_USER_EXISTS` | That user name already exists. |
| `E_USER_NOT_FOUND` | The user does not exist. |
| `E_USERNAME` | The user name is not valid. |
| `E_SELF_ROLE_CHANGE` | You cannot change your own level. |
| `E_LAST_ADMIN` | At least one administrator must remain. |
| `E_ADMIN_FIXED` | This administrator comes from the add-on options and cannot be demoted here. |
| `E_VALIDATION` | Some values are not valid. Check what you entered. |
| `E_BODY_INVALID` | The request is not valid. |
| `E_NOT_FOUND` | The item does not exist. |
| `E_NAME_CONFLICT` | An item with that name already exists. |
| `E_CONSTRAINT` | The data conflicts with existing data. |
| `E_DUPLICATE` | That item already exists. |
| `E_DATE` | The date is not valid. |
| `E_DATE_FUTURE` | The date is too far in the future. |
| `E_CURRENCY` | The currency is not valid. |
| `E_NUMBER` | A number is not valid. |
| `E_ZERO_AMOUNT` | The amount cannot be zero. |
| `E_SIGN` | The sign of the amount is not valid for this type. |
| `E_SIGN_REQUIRED` | The sign of the amount is not valid for this type. |
| `E_REQUIRED` | A required field is missing. |
| `E_FIELD_NOT_ALLOWED` | A field is not allowed for this type of movement. |
| `E_NEGATIVE_UNITS` | The operation would leave negative units. |
| `E_CALC` | The figures cannot be calculated with the current movements. Check the movements of the account. |
| `E_ACCOUNT_NOT_FOUND` | The account does not exist. |
| `E_INSTRUMENT_UNKNOWN` | The instrument does not exist. |
| `E_INSTRUMENT_EXISTS` | That instrument already exists. |
| `E_INSTRUMENT_FORMAT` | Give an ISIN, a ticker or another code. |
| `E_ISIN` | The ISIN is not valid. |
| `E_HOLDER_NOT_FOUND` | The holder does not exist. |
| `E_CASH_EXTERNAL` | This operation needs an account that tracks cash. |
| `E_CASH_NOT_TRACKED` | The account does not track cash. |
| `E_PAIR_INVALID` | The movements cannot be paired or the change would break a pair. |
| `E_TRIAL_NO_ACCOUNT` | A trial without an account cannot be imported. Choose the account and import the file. |
| `E_PAIR_TYPES` | Pair a withdrawal with a contribution, or an outgoing transfer with an incoming one: one has to leave and the other arrive. To mix them, first change the type of one. |
| `E_PAIR_KIND` | A movement of cash cannot be paired with one of securities. |
| `E_PAIR_UNITS` | In a transfer of securities, units have to leave one account and arrive at the other. |
| `E_PAIR_CURRENCY` | The two movements are in different currencies. |
| `E_PAIR_AMOUNT` | The two movements are not for the same amount. |
| `E_PAIR_DATES` | The dates are too far apart: the entry can be up to 31 days after the exit (comparing also the value dates), or up to 3 days before it. |
| `E_PAIR_SAME_ACCOUNT` | The two movements are in the same account. |
| `E_PAIR_NOT_ELIGIBLE` | One of the movements cannot be part of a transfer: it has an income or expense category set by hand, it is already in a pair, it is a reconciliation adjustment, or its account does not keep its own cash. |
| `E_SPLIT_INVALID` | The split is not valid. |
| `E_SPLIT_RATIO` | The split ratio is not valid. |
| `E_SPLIT_NO_UNITS` | There are no units on that day to split. |
| `E_CATEGORY_NOT_FOUND` | The category does not exist. |
| `E_NOT_CATEGORIZABLE` | That type of movement cannot have a category. |
| `E_SETTING_INVALID` | The setting value is not valid. |
| `E_PROVIDER_ACK_REQUIRED` | Acknowledge the notice before enabling this provider. |
| `E_PROVIDER_NOT_FOUND` | The provider does not exist. |
| `E_KEY_FORMAT` | The key format is not valid. |
| `E_KEY_INVALID` | The key is not valid or cannot be read. |
| `E_EXPORT_TOO_SOON` | Wait a minute before exporting again. |
| `E_EXPORT_NEEDS_CONFIRMATION` | The export contains possible personal data. Confirm to continue. |
| `E_INTERNAL` | Unexpected error. Try again. |
| `E_BATCH_NOT_FOUND` | The import does not exist. |
| `E_BATCH_STATE` | The import is no longer in the state this action needs. |
| `E_BATCH_NOT_READY` | The import is not ready to be confirmed. |
| `E_BATCH_CONFLICT` | The import conflicts with another one. Reload the preview. |
| `E_BATCH_HAS_RECONCILIATION` | This import cannot be reverted because a reconciliation depends on it. |
| `E_BATCH_HAS_MATCHES` | This import cannot be reverted because a match applied afterwards depends on its movements. Undo the match first in Possible transfers, Applied. |
| `E_GRID_BUSY` | This import is being reviewed. Try again in a moment. |
| `E_GRID_CELL_CHARS` | A cell has characters that are not allowed (control characters). Nothing was applied. |
| `E_GRID_LIMIT` | The change is over a limit of the File tab. Nothing was applied; make fewer changes at once. |
| `E_GRID_NOT_EDITABLE` | The file of this import cannot be edited (profile trial, another source or already confirmed). |
| `E_GRID_SOURCE` | This kind of import (Portfolio Performance or price file) cannot be edited here. |
| `E_GRID_CLOSED` | This import is no longer in preview, so its file cannot be edited. |
| `E_GRID_TRIAL` | Imports that test a profile cannot be edited, so the test stays faithful to the file. |
| `E_GRID_LEGACY` | This preview was created before file editing existed. Upload the file again to edit it. |
| `E_GRID_ROW_INVALID` | A change points to a row or column that does not exist. Reload the page. |
| `E_GRID_STALE` | Another tab has changed this import. Reload the page. |
| `E_MOVEMENT_HAS_MATCH` | This movement belongs to an applied match. Undo it first in Possible transfers, Applied. |
| `E_MATCH_STALE` | The movements changed since the proposal was made. Reload the page and review the proposals again. |
| `E_MATCH_NOT_ELIGIBLE` | The movements no longer qualify for this match. Reload the page. |
| `E_MATCH_NOT_FOUND` | The match does not exist. |
| `E_GROUP_NEEDS_ACK` | This proposal is doubtful: confirm it explicitly to accept it. |
| `E_GROUP_INVALID` | These legs cannot form a transfer group (dates, institution, currency or number of legs). |
| `E_GROUP_MISMATCH` | The difference between the two sides is over 10 %. |
| `E_GROUP_EMPTY` | The transfer group is incomplete: one side has no legs or no acquisition lots. |
| `E_GROUP_NO_WEIGHTS` | The legs of this transfer have no value, so its cost cannot be shared out. |
| `E_GROUP_WEIGHT` | A leg of this transfer has no positive value, so its cost cannot be shared out. |
| `E_GROUP_UNITS` | The units of the legs of this transfer do not add up. |
| `W_GROUP_SEARCH_LIMITED` | Too many possible combinations for one transfer: compose it by hand. |
| `W_TRANSFER_GROUP_INVALID` | A transfer group no longer meets its rules and is ignored: undo it and match it again. |
| `E_SCAN_TRUNCATED` | There are too many movements in this window to compare them. Choose a shorter window. |
| `E_SCAN_RANGE` | The window is not valid: the start must not be after the end and it can span at most 30 years. |
| `E_SETTLEMENT_HAS_MATCHES` | The settlement account cannot be removed or changed: some bank charges were ignored because that account already counts them. Undo those matches in Possible transfers > Applied and try again. |
| `W_MATCH_TRUNCATED` | Too many saved movements look similar to the rows of this file, so no transfers or internal charges are proposed here. Use Possible transfers with a shorter window. |
| `W_PRICE_MISMATCH` | The prices in the file do not look like the ones you already have for the same days: check the instrument, the currency and whether they are adjusted for a split. |
| `W_TRIAL_NO_INSTRUMENT` | The file does not say which instrument its prices belong to. The trial reads it; to load it, open the instrument. |
| `W_TRIAL_NO_ACCOUNT` | Trial without an account: the file is read, but it is not compared with your movements, so no duplicates are looked for. |
| `W_SCAN_TRUNCATED` | There are too many movements in this window to compare them. Choose a shorter window. |
| `E_PREVIEW_STALE` | The data changed since the preview. Reload the preview and review it again. |
| `E_FILE_HASH_MISMATCH` | The file is not the one that was previewed. |
| `E_FILE_REQUIRED` | Choose a file first. |
| `E_FILE_TYPE` | The file type is not supported. |
| `E_FILE_ENCODING` | The file encoding could not be read. |
| `E_PROFILE_CHANGED` | The profile changed since you opened this page. Reload it and try again. |
| `E_PROFILE_NO_TYPES` | This profile has no type rules section, so rules cannot be added here. Edit the profile. |
| `E_FILE_PROFILE_TYPE` | The file is not of the type the profile was made for. For example, many banks' `.xls` is a web page, and a profile made from the file converted to `.xlsx` does not read it. Press **Adapt the profile to this file** to make a copy for this type, or create a profile from this file. |
| `E_PROFILE_ADAPT` | The profile could not be adapted to this file: none of its tables has the header of the profile. Create a profile from this file. |
| `E_FILE_LIMIT` | The file is too large or has too many rows or columns. |
| `E_FILE_READER_KILLED` | The file could not be read safely. |
| `E_READER_BUSY` | The file reader is busy. Try again in a moment. |
| `E_PROFILE_NOT_FOUND` | The profile does not exist. |
| `E_PROFILE_UNVERIFIED` | The profile is not verified yet. |
| `E_PROFILE_TRIAL_REQUIRED` | Verify the profile with a trial preview of your own file first. |
| `E_PROFILE_YAML` | The profile text is not valid YAML. |
| `E_PROFILE_VALUE` | A value in the profile is not valid. |
| `E_PROFILE_UNKNOWN_KEY` | The profile has a key that does not exist. |
| `E_PROFILE_INCONSISTENT` | The profile contradicts itself. |
| `E_PROFILE_TOO_LARGE` | The profile is too large. |
| `E_COLUMN_NOT_FOUND` | A column of the profile is not in the file. |
| `E_HEADER_NOT_FOUND` | The header row of the profile was not found in the file. |
| `E_SHEET_NOT_FOUND` | The sheet of the profile is not in the file. |
| `E_CATALOG_NOT_FOUND` | That profile is not in the catalog. |
| `E_CATALOG_IO` | The catalog could not be read. |
| `E_CATALOG_FETCH_BUSY` | The catalog is already being checked. Wait for it to finish. |
| `E_CATALOG_FETCH_NETWORK` | GitHub could not be reached. Check the connection; nothing has changed. |
| `E_CATALOG_FETCH_TIMEOUT` | GitHub took too long. Try again later; nothing has changed. |
| `E_CATALOG_FETCH_HTTP` | GitHub did not give the catalog (error or redirect). Nothing has changed. |
| `E_CATALOG_FETCH_TOO_LARGE` | The published catalog is larger than Caudal accepts. Nothing has changed. |
| `E_CATALOG_INDEX` | The published list of profiles is not valid. Nothing has changed. |
| `E_CATALOG_CACHE` | The downloaded profiles could not be saved or removed. Check the space and permissions of `/data`. |
| `E_COMMUNITY_MANUAL` | The sample of this profile has to be prepared by hand: its structure cannot be reproduced reliably. The screen says why. |
| `E_COMMUNITY_CHECKS` | The generated folder does not pass the catalog checks, so there is no zip. The screen lists them. |
| `E_ACCOUNT_REQUIRED` | Choose the account for this file. |
| `E_AS_OF_REQUIRED` | Enter the valuation date for this file. |
| `E_INSTRUMENT_UNRESOLVED` | Resolve the instruments of the file first. |
| `E_DISCARD_NOT_ALLOWED` | This import cannot be discarded. |
| `E_TOO_MANY_OVERRIDES` | Too many category changes in one go. |
| `E_SNAPSHOT_NOT_FOUND` | The snapshot does not exist. |
| `E_CHECK_EMPTY` | Enter at least one figure. |
| `E_CHECK_DATE` | The date of the figures cannot be in the future. |
| `E_CHECK_INSTRUMENT` | That instrument has no movements in this account. |
| `E_CHECK_CHANGED` | Nothing was saved: on that date Caudal does not compute the units shown on the page. Reload the page or, for an earlier date, type the figures. |
| `E_INTEREST_NOT_FOUND` | That movement is not an interest whose withholding can be chosen. Reload the page. |
| `E_INTEREST_CHARGE` | That charge cannot be the withholding of this interest: it must be of the same account and currency, at most 31 days apart, not larger than the interest and not used by anything else. |
| `E_INTEREST_CHARGE_TAKEN` | That charge was already chosen for another interest. Remove it there first. |
| `E_TAX_COUNTRY` | Choose your country in the general settings first. |
| `E_TAX_BRACKETS` | Give from 1 to 8 brackets: the first one from 0 and each one higher than the previous one. |
| `E_TAX_RULES_MAX` | There are already 200 withholding rules. Delete one you do not need first. |
| `E_BACKUP_OPEN` | The copy could not be opened: the password is not right or the file is damaged. Nothing has been changed. If you have lost the password, make another copy in the original installation. |
| `E_BACKUP_NO_ADMIN` | With this copy nobody could administer Caudal: it has no active administrator, or their initial password has expired or is about to. Make another copy after an administrator has changed their password. |
| `E_BACKUP_NEWER`, `E_BACKUP_NEWER_FORMAT` | The copy is from a later version. Update Caudal and try again. |
| `E_BACKUP_NOT_EMPTY` | There is already data here. Restore in an empty installation, or first delete the data in Settings. |
| `E_BACKUP_SPACE` | There is not enough free space. Twice the size of the database is needed, and four times if the copy is from an earlier version. |
| `E_BACKUP_DATABASE` | The copy could not be made: the database is damaged or is not as Caudal creates it. Restore an earlier backup. |
| `E_BACKUP_BUSY` | Another copy or restoration is in progress. Wait for it to finish. |
| `E_BACKUP_EXPIRED`, `E_BACKUP_CHUNK` | The file did not arrive complete, or an hour has gone by. Choose it again. |
| `E_BACKUP_THROTTLED` | Too many attempts in a row. Wait the seconds that the screen says. |
| `E_BACKUP_LARGE` | The copy is too large. |
| `E_BACKUP_PASSWORD_MATCH` | The two passwords do not match. |
| `E_WIPE_COPIES` | The data was deleted, but a copy of the database could not be removed yet. Restart Caudal (in Home Assistant, restart the add-on): it tries again at every start and once a day. |
| `E_TAX_RULE_NOT_FOUND` | That rule no longer exists. Reload the page. |
| `E_NOTHING_TO_ADJUST` | The account already reconciles; there is nothing to adjust. |
| `E_NOTHING_TO_OPEN` | There is no position to open. |
| `E_OPENING_EXISTS` | The account already has an opening position. |
| `E_OPENING_NOT_MOVABLE` | The account opening balance cannot be moved: a reconciliation or a transfer depends on it. |
| `E_OPENING_EARLIER_MOVEMENTS` | The account has movements before that date, so it cannot be opened there. |
| `E_RECONCILIATION_LOCKED` | Another reconciliation action is in progress. |
| `E_FX_MISSING` | An exchange rate is missing for this adjustment. |
| `E_PROVIDER_DISABLED` | The price provider is disabled. Enable it in Settings. |
| `E_RATE_LIMIT` | Too many requests. Try again in a few minutes. |
| `E_RULE_FIELD` | The rule field is not valid. |
| `E_RULE_OP` | The rule operator is not valid. |
| `E_RULE_SIGN` | The rule sign is not valid. |
| `E_RULE_PRIORITY` | The rule priority is not valid. |
| `E_RULE_VALUE_TOO_LONG` | The rule text is too long. |
| `E_RULES_LIMIT` | There are too many rules. |
| `E_CATEGORY_ARCHIVED` | The category is archived. |
| `E_PLANNED_CATEGORY` | A planned item needs a category of its own kind. |
| `E_REPORT_EXPORT` | This report cannot be exported that way. |
| `E_TEXT_CHARS` | The text has characters that are not allowed (control or invisible direction characters). Type it again. |
| `E_EXPORT_TOO_LARGE` | There are too many rows to export (more than 100 000). Narrow the filters first. |
| `E_EXPORT_BUSY` | Another export is being prepared. Wait a few seconds and try again. |
| `E_REPORT_FILTER` | A filter of the report is not valid. |
| `E_REPORT_RANGE` | The period is too long for this report. |
| `E_REPORT_PERIOD` | The period of the report is not valid. |
| `E_LINK_RANGE` | Choose a period of at most two years. |
| `E_LINK_NOT_ELIGIBLE` | That movement cannot be linked to that planned date. |
| `E_LINK_STALE` | The data changed. Reload the page and try again. |
| `E_PROPOSAL_STALE` | This proposal changed. Reload the page and review it again. |
| `E_LINK_NOT_FOUND` | The link does not exist. |
| `E_PROPOSAL_NOT_FOUND` | That proposal is not in the list any more. |
| `E_PLANNED_DATE` | The dates of the planned item are not valid. |
| `E_PLANNED_ACCOUNT` | Choose an account that records income and expenses. |
| `E_PLANNED_REPLACES` | Choose something that repeats, of the same type and as often as the item: monthly or not. |
| `E_PLANNED_CATEGORY_KIND` | The category does not fit an income or an expense, or it is archived. |
| `E_PLANNED_MONTHS` | Choose the months, including the month of the first date. |
| `E_PLANNED_RANGE` | The minimum and maximum must surround the expected amount, and only variable amounts have them. |
| `E_PLANNED_AMOUNT` | The planned amount must be greater than zero. |
| `E_PLANNED_LIMIT` | There are too many planned items. |
| `E_PLANNED_NOT_FOUND` | The planned item does not exist. |
| `E_ITEM_HAS_LINKS` | An item with linked movements cannot change between income and expense. Undo its links first. |
| `E_BULK_BUSY` | A bulk application is already running. |
| `E_BULK_STALE` | The movements or the rules changed since the preview. Preview again. |
| `E_BULK_TIMEOUT` | The bulk application took too long and nothing was changed. |
| `E_SUGGESTION_STALE` | The suggestion changed. Reload the page and look again. |
| `E_SUGGESTIONS_OFF` | Category suggestions are turned off. |
| `E_RULE_VALUE_PERSONAL` | The rule text looks like a personal number and cannot be saved. |
| `E_RULE_VALUE_EMPTY` | The rule text cannot be empty. |
| `E_RULE_VALUE_CHARS` | The rule text has characters that are not allowed. |
| `E_PROVIDER_UNKNOWN` | The price provider does not exist. |
| `E_PROVIDER_UNSUPPORTED` | The provider cannot look up this kind of instrument. |
| `E_PROVIDER_NO_KEY` | This provider needs an API key. Add it in Settings. |
| `E_PROVIDER_BUDGET` | The daily request budget of this provider is used up. |
| `E_PROVIDER_AUTH` | The provider rejected the API key. |
| `E_PROVIDER_NETWORK` | The provider could not be reached. |
| `E_PROVIDER_QUOTA` | The provider quota is used up. |
| `E_SOURCE_NOT_RESOLVED` | Search the identifier again before confirming it. |
| `E_SOURCE_CURRENCY` | The currency of that identifier differs from the instrument's. |
| `E_SYMBOL_INVALID` | The identifier is not valid. |
| `E_PRIORITY_INVALID` | The priority must be between 1 and 9. |
| `E_PRIORITY_TAKEN` | Another source already has that priority. |
| `E_REFRESH_TOO_SOON` | A download ran a moment ago. Wait five minutes. |
| `E_REFRESH_RUNNING` | A download is already running. |
| `E_PRICE_INVALID` | The price is not valid. |
| `E_PRICE_NOT_POSITIVE` | The price must be greater than zero. |
| `E_MONTH_RANGE` | The month is not valid. |
| `E_BAD_REQUEST` | The request could not be understood. |
| `E_METHOD_NOT_ALLOWED` | That action is not available here. |
| `E_HTTP` | The request failed. |
| `E_BODY_TOO_LARGE` | The request is too large. |
| `E_BODY_TYPE` | The request type is not supported. |
| `E_FILE_TOO_LARGE` | The file is too large. |
| `E_BATCH_TOO_LARGE` | The batch has too many items. |
| `E_BATCH_HAS_ERRORS` | The import still has rows with errors. Fix or exclude them first. |
| `E_BATCH_EMPTY` | There is nothing to apply. |
| `E_CATEGORY_NAME_EXISTS` | A category with that name already exists. |
| `E_CATEGORY_NAME` | The category name is not valid. |
| `E_CATEGORY_HAS_RULES` | The category still has rules. Move or delete them first. |
| `E_CATEGORY_DEPTH` | Categories can only have two levels. |
| `E_CATEGORY_KIND` | The kind of the category does not fit its parent or its movements. |
| `E_CATEGORY_SYSTEM` | An initial category cannot be moved, and an internal one cannot be renamed. Those of income and expenses can be renamed. |
| `E_CATEGORY_PARENT_ARCHIVED` | The parent category is archived. |
| `E_CATEGORY_ID` | The category is not valid. |
| `E_CATEGORY_FACTORY_NAME` | That is the original name of a category you renamed. Use that one, or confirm that you want another. |
| `E_CATEGORY_SIMILAR` | There is already a category with almost that name. Use that one, or confirm that you want another. |
| `E_CATEGORY_IN_USE_BY_CAUDAL` | Caudal uses this category itself (interest, withholdings, loans), so it cannot be archived. You can add subcategories to it. |
| `E_CATEGORY_INITIAL` | An initial category cannot be deleted. You can archive it. |
| `E_CATEGORY_USED` | The category has movements, rules, planned items or subcategories, so it cannot be deleted. You can archive it. |
| `E_PORTFOLIO_NAME` | There is already a portfolio with that name. Choose another one. |
| `E_PORTFOLIO_POSITION` | A position cannot be added: it is in another portfolio, it no longer exists, or this portfolio is archived. Reload the page and choose again. |
| `E_PORTFOLIO_SCOPE_LIMIT` | There are too many positions for one report. Choose a portfolio, a holder or an institution. |
| `E_PORTFOLIO_TARGETS` | The targets must add up to exactly 100, or all be empty. |
| `E_PORTFOLIO_BUY_ACCOUNT` | Choose the account that would receive the instrument you do not hold yet. |
| `E_PORTFOLIO_VALUE` | A value is not valid. Check the name, the dates, the amounts (two decimals at most in a simulation) and the percentages. |
| `E_REFERENCE_NAME` | There is already a reference with that name. Choose another one. |
| `E_REFERENCE_PARTS` | Write either instruments whose weights add up to 100, or a yearly rate. |
| `E_CATEGORY_NEEDS_CHILD` | Choose a subcategory of this category. |
| `E_CATEGORY_NO_CHILDREN` | The category has no subcategories yet: create the first one by hand. |
| `E_COUNTERPARTY_GROUP_NOT_FOUND` | The group does not exist. Reload the page. |
| `E_COUNTERPARTY_TOO_MANY` | A group cannot have more than 200 texts. Make a smaller one. |
| `E_COUNTERPARTY_UNKNOWN` | Some of those texts are not there any more. Reload the page and choose again. |
| `E_CATEGORIES_LIMIT` | There are too many categories. |
| `E_UNKNOWN_CATEGORY` | The category does not exist. |
| `E_UNKNOWN_ACCOUNT` | The account does not exist. |
| `E_RULE_NOT_FOUND` | The rule does not exist. |
| `E_RULE_REORDER` | The new order of the rules is not valid. |
| `E_RULE_VALUE_NOT_NORMALIZED` | The rule text must be lower case and without extra spaces; accents are kept. |
| `E_RULE_DUPLICATE_ID` | A rule with that identifier already exists. |
| `E_RULE_NO_TEXT` | This movement has no text to build a rule from. |
| `E_RULE_ZERO_AMOUNT` | A movement of zero cannot suggest a sign for a rule. |
| `E_MOVEMENT_NOT_FOUND` | The movement does not exist. |
| `E_DUPLICATE_POSITION` | That account already has a position in this instrument. |
| `E_PRICE_CONFLICT` | A different price already exists for that instrument and day. |
| `E_PRICE_INSTRUMENT_REQUIRED` | This file does not say which instrument its prices belong to. Open the instrument and load it from «Past prices from a file». |
| `E_PRICE_PROFILE_REQUIRED` | That profile does not read prices. Choose a price profile. |
| `E_PRICE_NEW_INSTRUMENT` | A new instrument needs its details first. |
| `E_PROJECTION_MONTHS` | The number of months is not valid. |
| `E_PROJECTION_RETURN` | The expected return is not valid. |
| `E_PROJECTION_WINDOW` | The projection window is not valid. |
| `E_PROJECTION_VALUE` | A value of the projection is not valid. |
| `E_ROLLING_WINDOW` | The averaging window is not valid. |
| `E_BRIDGE_PERIOD` | The period of the bridge is not valid. |
| `E_BRIDGE_SCOPE` | The scope of the bridge is not valid. |
| `E_SERIES_RANGE` | The period of the series is out of range. |
| `E_DATE_RANGE` | The date is out of range. |
| `E_RANGE` | A value is out of range. |
| `E_SCALE` | A number has too many decimals. |
| `E_TEXT` | A text is too long or has characters that are not allowed. |
| `E_HA_USER_NOT_FOUND` | That Home Assistant user is not known. |
| `E_HA_USER_SEEN` | That user has already opened Caudal: change their level in the list. |
| `E_HA_GRANT_EXISTS` | That user already has an access given in advance. |
| `E_HA_GRANTS_LIMIT` | There are too many accesses given in advance and not used yet (at most 100). Cancel some first. |
| `E_HA_GRANT_NOT_FOUND` | That access given in advance no longer exists. Reload the page. |
| `E_HA_GRANT_KEY` | Write the Home Assistant user ID (32 characters) or the username. |
| `E_NAME_FORM` | Write the username with letters, digits, spaces and punctuation only, without symbols, emoji, invisible or full-width characters, or use the 32-character user ID. |
| `E_HA_USERS_LIMIT` | There are too many Home Assistant users. Try again later. |
| `E_USERS_LIMIT` | The limit of users has been reached. |
| `E_LOGIN_BUSY` | The server is busy. Try again in a moment. |
| `E_LOCALE` | The language is not supported. |
| `E_PLANNED_CURRENCY` | The currency of the planned item is not valid. |
| `E_PLANNED_RECURRENCE` | The recurrence of the planned item is not valid. |
| `E_PROVIDER_HTTP` | The provider answered with an error. |
| `E_PROVIDER_TIMEOUT` | The provider took too long to answer. |
| `E_PROVIDER_TOO_LARGE` | The provider answer is too large. |
| `E_PROVIDER_FORMAT` | The provider answer could not be understood. |
| `E_PROVIDER_NUMBER` | The provider returned a number that is not valid. |
| `E_PROVIDER_PRICE` | The provider returned a price that is not valid. |
| `E_PROVIDER_DATE` | The provider returned a date that is not valid. |
| `E_PROVIDER_CURRENCY` | The provider returned an unexpected currency. |
| `E_PROVIDER_SYMBOL` | The identifier is not valid for this provider. |
| `E_PROVIDER_PARAM` | A parameter for the provider is not valid. |
| `E_PROVIDER_NO_KEY_NEEDED` | This provider does not use an API key. |
| `E_PROVIDER_HOST` | The provider address is not allowed. |
| `E_PROVIDER_PATH` | The provider request is not allowed. |
| `E_PROVIDER_REDIRECT` | The provider tried to redirect the request. |
| `E_PROVIDER_COOKIE` | The provider answer is not allowed. |
| `E_PROVIDER_INTERNAL` | The provider failed unexpectedly. |
| `E_SOURCE_GONE` | That price source no longer exists. |
| `E_KEYS_SAVE` | The key could not be saved. Check that there is free space and that `provider_keys.json`, in the data folder, is not a folder. |
| `E_KEYS_INVALID` | Caudal cannot use the file of the stored keys. Enter the key again in Settings > Price providers and save it. |
| `E_KEYS_MODE` | Caudal cannot use the file of the stored keys. Enter the key again in Settings > Price providers and save it. |
| `E_KEYS_SYMLINK` | Caudal cannot use the file of the stored keys. Enter the key again in Settings > Price providers and save it. |
| `E_PROFILE_ENCODING` | The profile text has an encoding that is not valid. |
| `E_ENCODING` | The file encoding is not valid. |
| `E_CSV_FORMAT` | The CSV file is not valid. |
| `E_CSV_HEADER` | The CSV header is not valid. |
| `E_ROW_COLUMNS` | The row has the wrong number of columns. |
| `E_COLUMN_AMBIGUOUS` | A column of the profile matches more than one column of the file. |
| `E_DEBIT_CREDIT_BOTH` | A row has both a debit and a credit. |
| `E_INDICATOR` | The debit or credit indicator is not valid. |
| `E_SIGN_MISMATCH` | The sign of the amount does not match its indicator. |
| `E_UNKNOWN_TYPE` | The movement type is not recognised. |
| `E_INSTRUMENT_AMBIGUOUS` | The instrument matches more than one record. |
| `E_INSTRUMENT_CURRENCY` | The currency of the instrument does not match. |
| `E_SNAPSHOT_LINES` | The valuation has no valid lines. |
| `E_BALANCE_MISMATCH` | The balance does not match the movements. |
| `E_ACCOUNT_MISMATCH` | The account does not match. |
| `E_CASH_ACCOUNT` | The account for the cash leg is not valid. |
| `E_TRANSFER_ORDER` | A transfer is out of order. |
| `E_ASSISTANT_FILE` | The sample file could not be used. |
| `E_ASSISTANT_ORDER` | The assistant steps are out of order. |
| `E_METADATA_NOT_FOUND` | The metadata cells were not found in the file. |
| `E_PP_FORMAT` | The file is not a valid Portfolio Performance export. |
| `E_PP_VERSION` | That Portfolio Performance version is not supported. |
| `E_PP_AMOUNT` | An amount of the file is not valid. |
| `E_PP_DATE` | A date of the file is not valid. |
| `E_PP_TYPE` | A transaction type of the file is not supported. |
| `E_PP_REF` | A reference inside the file is broken. |
| `E_PP_SHARES` | A number of shares of the file is not valid. |
| `E_PP_CROSS_ENTRY` | A paired entry of the file is incomplete. |
| `E_PP_DELIVERY_UNDECIDED` | A delivery in the file needs a decision. |
| `E_MAPPING_ACCOUNT` | Assign an account to every account of the file. |
| `E_MAPPING_ACCOUNT_TYPE` | The type of an assigned account does not fit. |
| `E_MAPPING_HOLDERS` | Assign a holder to every account of the file. |
| `E_MAPPING_INSTITUTION` | Assign an institution to every account of the file. |
| `E_MAPPING_SECURITY` | Assign an instrument to every security of the file. |
| `E_UNKNOWN` | The row could not be read. |
| `E_BULK_RANGE` | The range of the bulk change is not valid. |
| `W_PLANNED_FX_MISSING` | Some planned items have a currency without an exchange rate and are left out. |
| `E_ASSET_NOT_FOUND` | The asset does not exist. |
| `E_ASSET_LIMIT` | There are too many assets. |
| `E_ASSET_SUBTYPE` | That subtype does not belong to this kind of asset. |
| `E_ASSET_MODEL` | The valuation model or its settings are not valid for this asset. |
| `E_ASSET_AMOUNT_SCALE` | Amounts of assets take at most two decimals. |
| `E_ASSET_DATE` | A date of the asset is not valid. |
| `E_ASSET_HAS_DEBT` | There is still debt on this asset. Record the repayment first or detach the loans. |
| `E_ASSET_HAS_LOANS` | The asset has loans. Archive it instead of deleting it. |
| `E_VALUATION_NOT_FOUND` | The valuation does not exist. |
| `E_VALUATIONS_LIMIT` | The asset has too many valuations. |
| `E_SERIES_NOT_FOUND` | The index series does not exist. |
| `E_SERIES_LIMIT` | There are too many index series. |
| `E_SERIES_CODE` | The series code is not valid. |
| `E_SERIES_IN_USE` | An asset uses this series. Deactivate it instead. |
| `E_INDEX_DATE` | The date must be the first day of a month or quarter. |
| `E_INDEX_POINTS_LIMIT` | The series has too many points. |
| `E_INDEX_CSV` | The index file has errors and nothing was imported. |
| `E_INDEX_SERIES_GONE` | The source no longer publishes this series. |
| `E_LOAN_NOT_FOUND` | The loan does not exist. |
| `E_LOAN_LIMIT` | There are too many loans. |
| `E_LOAN_AMOUNT_SCALE` | Amounts of loans take at most two decimals. |
| `E_LOAN_FIRST_PAYMENT` | The first payment must be after the signing date and within two periods of it. |
| `E_LOAN_TERM` | The number of payments or the term is not valid (at most 50 years). |
| `E_LOAN_SYSTEM_PARAMS` | Those settings do not fit the repayment system. |
| `E_LOAN_ACCOUNT` | The charge account must track cash and use the currency of the loan. |
| `E_LOAN_RATE_DATE` | That date is not a review or payment date of the schedule. |
| `E_LOAN_RATE_RANGE` | The resulting rate is outside the range from -10 % to 100 %. |
| `E_LOAN_EVENT_DATE` | Interest-only periods and changes of term must start on a payment date. A prepayment must be after the signing. |
| `E_LOAN_PREPAYMENT_TOO_LITTLE` | The amount does not cover the interest up to that date. Enter a larger amount or choose another way of charging the interest. |
| `E_LOAN_PREPAYMENT_TOO_MUCH` | The amount is more than what was owed when the period started. The message says the maximum. |
| `E_LOAN_EVENT_SYSTEM` | That event is not possible with this repayment system. |
| `E_LOAN_DISBURSED_TOO_MUCH` | The disbursements add up to more than the amount of the loan. The amount of the loan is the whole loan, including what is disbursed later. |
| `E_LOAN_MONTH_END` | The payments on the last day of the month need a first payment on the last day of its month. |
| `E_LOAN_DISBURSEMENT_DATE` | A disbursement must be after the signing, and there can be only one a day. What is paid out at the signing is the amount of the loan minus the later disbursements. |
| `E_LOAN_EVENT_CONFLICT` | The event clashes with the term, another event or a full repayment. During an interest-only period you can repay the whole loan or reduce the payment, but not the term. |
| `E_LOAN_ENTRIES_LIMIT` | The loan has too many reviews or events. |
| `E_LOAN_NEGATIVE_AMORTIZATION` | With these conditions the payment would not cover the interest. |
| `E_LOAN_ASSET_SHARES` | Give every asset a percentage adding up to 100, or none. |
| `E_LOAN_HAS_LINKS` | The loan has linked payments. Undo them or archive the loan. |
| `E_LOAN_COST_NOT_FOUND` | The expense does not exist. |
| `E_LOAN_COST_DETAIL` | Write in the detail what the expense is. |
| `E_LOAN_COST_LIMIT` | The loan already has 100 expenses. Delete one you do not need first. |
| `E_LOAN_COST_HAS_MOVEMENTS` | This expense is linked to its charges. Undo the link first to write it down as taken out of a disbursement. |
| `E_LOAN_EVENT_HAS_COSTS` | This disbursement has expenses taken out of it. Change or delete those expenses first. |
| `E_LOAN_LINK_NOT_FOUND` | The link does not exist. |
| `E_LOAN_LINK_STALE` | The data changed. Reload and review the proposal again. |
| `E_LOAN_LINK_NOT_ELIGIBLE` | That movement cannot be linked here. |
| `E_LOAN_LINK_SHORT` | The charges do not cover the principal and the fee of the early repayment. Mark the ones that are missing. |
| `E_LOAN_LINK_OVER` | The movements add up to more than the disbursement. Unmark the ones that are not of it. |
| `E_LOAN_LINK_CONFLICT` | The change leaves linked payments that no longer fit. Undo those links first. |
| `E_LOAN_LINK_RANGE` | The period of the links is not valid (at most 731 days). |
| `E_MOVEMENT_HAS_LOAN_LINK` | This movement is linked to a loan payment. Undo the link to change its amount, currency, account or type. |
| `E_MOVEMENT_HAS_DEPOSIT` | This movement opens or closes a deposit. Undo the deposit to change its amount, date, currency, account or type. |
| `E_ADVANCE_NOT_FOUND` | The advance does not exist. |
| `E_ADVANCE_MOVEMENT` | This movement cannot be in an advance to justify: it is a transfer, a securities operation, part of a loan or of a deposit, it is linked to a planned item, it is in another currency or it is already in another advance. |
| `E_ADVANCE_CLOSED` | The advance is closed. Reopen it to change it. |
| `E_ADVANCE_STALE` | What is pending has changed. Reload the page and close it again. |
| `E_ADVANCE_OWN` | The own part cannot be more than the amount of the movement. |
| `E_BUDGET_ONE_OFF_LIMIT` | There are too many items of a single month. Remove one that you no longer need. |
| `E_BUDGET_ONE_OFF_NAME` | Write a name of up to 60 characters. |
| `E_BUDGET_ONE_OFF_MOVEMENT` | One of those expenses is already in another item, or it no longer counts as an expense. Reload the page and choose again. |
| `E_BUDGET_CATEGORY` | That category cannot have this amount. Reload the page and try again. |
| `E_BUDGET_SPECIAL_NOT_FOUND` | That question is no longer open. Reload the page. |
| `E_RECURRING_NOT_FOUND` | That recurring expense is no longer on the list. Reload the page. |
| `E_OBSERVATION_NOT_FOUND` | That observation is no longer there. Reload the page. |
| `E_DEPOSIT_TAKEN` | That movement already belongs to another deposit or to a loan payment. |
| `E_DEPOSIT_NOT_ELIGIBLE` | That movement cannot be part of this deposit: the deposit opens with a withdrawal of a current or savings account and closes with a later income of the same account, of at least the principal. |
| `E_DEPOSIT_DATES` | The maturity must be after the opening. Give the months or the maturity date. |
| `E_DEPOSIT_RENEWAL` | That deposit cannot be the one this renews: it must be an earlier deposit of the same account that no other one renews. |
| `E_DEPOSIT_NOT_FOUND` | The deposit no longer exists. Reload the page. |
| `E_HOLDER_SHARES` | The holder percentages must add up to 100. |
| `W_ASSET_NO_VALUE` | There is no value for this date: add a valuation or a purchase price. |
| `W_INDEX_MISSING` | The index has no point for this date; the last known value is kept. |
| `W_ASSET_DEBT_OVER_VALUE` | The debt is higher than the estimated value. |
| `W_LOAN_COSTS_CHARGED` | The initial disbursement is no longer there, because the ones you entered are the whole loan. The expenses taken out of it are now written down as paid with a separate charge. |
| `W_LOAN_REVIEW_MISSING` | A rate review has passed without its index value; the previous rate is kept. |
| `W_LOAN_TERM_NOT_REDUCED` | The term could not be reduced, so the payment was recalculated. |
| `W_LOAN_PAYMENT_DIFFERS` | The charge differs from the scheduled payment. |
| `W_LOAN_LINK_TRUNCATED` | There are too many movements to propose links. Choose a shorter period. |
| `W_LOAN_PLANNED_DUPLICATE` | In the forecast, a loan payment appears twice: the loan adds it, and so does one of your planned items. Your balances and real expenses do not change. |
| `W_LOAN_REVIEW_SOON` | A rate review is coming soon. |
| `E_CSV` | The CSV file could not be read. |
| `E_CSV_COLUMNS` | The columns of the CSV file are not the expected ones. |
| `E_INDEX_POINT_NOT_FOUND` | The series has no point on that date. |
| `E_LOAN_SPLIT` | The split of a linked payment does not add up to its amount. |
| `E_VALUE` | A value of the file is not valid. |
