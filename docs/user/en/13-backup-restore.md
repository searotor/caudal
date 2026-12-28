# Backup and restore

There are two ways to keep a copy of Caudal:

- **The encrypted copy from the screen**, a single file with a password. Use it to move to another installation or to
  have a separate copy. It is in **System > Backup and restore**.
- **The copy of the `/data` folder**, where all your data lives: Home Assistant makes it, or you do in Docker. Use it to
  go back on the same machine.

Restoring from the export file is not available.

## Encrypted copy from the screen

Only administrators can make it and restore it.

### Making the copy

1. Open **System > Backup and restore**.
2. Type twice a password of at least 12 characters. **Write it down**: Caudal does not keep it and nobody can open the
   copy without it.
3. Leave the keys of the price providers ticked if you want them inside. If their file is damaged, the copy is made
   without them and the screen says so.
4. In Home Assistant, type `confirm`. In Docker, Caudal may ask again for the password you sign in with.
5. Press **Create the copy** and then **Download**. Keep it outside that machine. Caudal deletes its own copy within an
   hour.

It has all the data, users and settings. It does not have the open sessions, the imports still being reviewed, the
allowed host names, the certificates of `tls/` or the options of the add-on.

![Making an encrypted copy](img/backup/01-crear.png)

### Restoring it

Only in an **empty** installation: without anything that **Settings > Delete all financial data** deletes (accounts, movements,
institutions, holders, import profiles, budget, planned expenses, portfolios, assets, loans...). After that deletion it is
always empty. The users, the settings and the categories do not prevent restoring: those of the copy replace them, and the
screen says so first.

1. In the new installation, open **System > Backup and restore > Restore a copy**.
2. Choose the file, type the password of the copy and press **Check the copy**. Nothing changes yet.
3. Review what it has and who will administer Caudal. In Home Assistant, say whether you will go on using the
   installation it comes from: if you use both, this one will have its own sensors.
4. Type `RESTORE` and confirm. In Docker, Caudal may ask again for the password you sign in with. Caudal changes everything at once and restarts.
5. In Docker, sign in again with a user of the copy. Check the figures in **Summary**.

A copy from an earlier version is brought up to date by itself. One from a later version does not open: update Caudal
first. If the power goes off halfway, the change is finished at the next start. If the restored installation does not
start, the one that was there comes back. If it stops by itself while starting, for example because there is too little
memory, that happens after three attempts: in Docker with automatic restart you do not have to do anything; otherwise,
start it again.

A copy from Home Assistant taken to Docker has no users with a password: the ones of Docker stay. The other way round,
the users with a password of the copy are not used in Home Assistant: everyone enters with their Home Assistant user, and
whoever restores goes on being an administrator.

If you have lost the password of the copy, make another one in the original installation.

## Copy of the `/data` folder

> **Warning: this backup holds your data and your keys in unencrypted form.** The database (`caudal.db`) and the
> keys (`pepper.key`, `secret.key`, `provider_keys.json` and the certificate key in `tls/`) are stored as they
> are, without encryption. Whoever has a copy can read your figures, and with `pepper.key` can try password
> guesses offline. So:
>
> - Keep every copy **encrypted**: an encrypted backup, or an encrypted disk or volume.
> - Give the folders mode `0700` and the files mode `0600`.
> - Do not sync copies to a cloud folder unless it is encrypted end to end.
> - In Home Assistant, use **encrypted backups** (set a password in the backup settings).

## What is in `/data`

| File | What it is for | If you lose it |
| --- | --- | --- |
| `caudal.db` | The whole database: movements, accounts, prices, categories, audit log. | You lose your data. Restore a copy. |
| `pepper.key` | Key that takes part in every password check. | **All passwords stop working.** If the file is missing, Caudal creates a new one at start, but no existing password matches it: every password must be reset (see [Users and levels](02-users-and-levels.md#recovering-access)). Keep it with the database. |
| `secret.key` | Key that signs the tokens of the forms (CSRF). | Forms sent before the loss are refused: send them again. Caudal creates a new one at start. Nothing else is lost. |
| `provider_keys.json` | API keys of the price providers, if you entered any. | You enter them again. |
| `tls/` | Certificates of the `cert` and `self-signed` modes. | `self-signed` creates new ones at start when both files are missing. `cert` does **not**: without `cert.pem` and `key.pem` it does not start (`E_TLS_MISSING`), so restore your files from the copy. |
| `install_id` | Identifier of your MQTT sensors. | The sensors appear as new in Home Assistant. |

The `tmp/` folder is temporary: you do not need to copy it, and Home Assistant backups leave it out.

The data **export** (System > Export: a zip with one CSV per table and a complete JSON file, and the profiles as YAML) lets you take the information to another tool. It is not a
restorable backup.

## Home Assistant add-on

> **Backups made with 1.0.0rc1 or earlier do not contain the database**, neither the live one nor a snapshot: the
> configuration of those versions left out every file of that name. What was in the database cannot be recovered from
> them. **Do not restore one of them**: Home Assistant empties `/data` and puts back that version (the backup of a
> local add-on carries its built image), which starts with no data. Update the add-on and make a new backup.

Home Assistant backups include Caudal. For each backup, Home Assistant **stops the add-on for a moment**, copies the
whole of `/data` (except `tmp/`) and starts it again. If the add-on was stopped, the copy is complete too and it
stays stopped.

### Making a backup

1. **Settings > System > Backups** and create a backup that includes the **Caudal** add-on.
2. Protect backups with a password (see the warning above) and keep the encryption key off that machine.
3. Download a backup from time to time and keep it on another computer.

### Restoring

1. Write down the figures on **Summary** first, if you can still open Caudal.
2. **Settings > System > Backups**, choose the backup and restore only the **Caudal** add-on. Everything in `/data`
   is replaced by what the backup holds: what you saved after it is lost.
3. On start, Caudal checks the integrity of the database and, if the backup comes from an earlier version,
   upgrades it.
4. Check the figures on **Summary** and **Reconciliation**, and that the log shows no `E_` code.

Users, levels, settings, provider keys and MQTT sensors come back with the backup. If the restored database fails the
check, the add-on does not start and the log shows `E_DB_INTEGRITY` (or `E_DB_CORRUPT`): restore an earlier backup.

## Standalone Docker

The example compose file keeps `/data` in the volume `caudal-data`. With the project name `caudal`, the volume
is called `caudal_caudal-data`. There are two ways to make the copy.

### Cold copy

The simplest: stop the service, copy the volume and start it again.

```
docker compose stop caudal
docker run --rm -v caudal_caudal-data:/data:ro -v "$PWD":/backup alpine \
    tar czf /backup/caudal-data.tar.gz -C /data .
docker compose start caudal
```

The example uses the `alpine` image only to copy the volume; pin its version with a *digest* if you do this
seriously. The archive is unencrypted: encrypt it before you store it (see the warning above).

To restore that archive (**this deletes the current volume**; copy it first if you want to keep it):

```
docker compose down
docker volume rm caudal_caudal-data
docker volume create caudal_caudal-data
docker run --rm -v caudal_caudal-data:/data -v "$PWD":/backup:ro alpine sh -c '
    tar xzf /backup/caudal-data.tar.gz -C /data &&
    chown -R 10001:10001 /data &&
    chmod 700 /data'
docker compose up -d
```

### Hot copy with dbtool

With Caudal running, `dbtool` writes a consistent snapshot of the database, even while the application is
writing:

```
docker compose exec caudal python /opt/caudal/dbtool.py snapshot
mkdir -p copy
docker compose cp caudal:/data/snapshot/caudal.db ./copy/caudal.db
docker compose cp caudal:/data/secret.key ./copy/
docker compose cp caudal:/data/pepper.key ./copy/
docker compose exec caudal python /opt/caudal/dbtool.py cleanup
```

Also copy `provider_keys.json`, `install_id` and the `tls/` folder if they exist. The snapshot does **not**
contain the keys: without `pepper.key` the database cannot verify passwords. Keep the folder `copy/` encrypted
and with mode `0700`, as described in the warning.

### Restoring in Docker

The standalone container does **not** restore the snapshot by itself (you run `dbtool.py restore`).

A copy brings back the sessions and passwords as they were when it was made: whoever was signed in then still is
(unless the session has expired). If you restore because you suspect someone else got in, close every session with
`docker compose exec caudal python -m app.cli revoke-sessions` and change the passwords.

There are two
ways to restore, and both need the container stopped or a new, empty volume.

**Way 1: into a new, empty volume (`dbtool.py restore`).** Use this for a clean installation. The restore
only acts when the volume has **no** `caudal.db`: if one exists, the command does nothing.

```
docker volume create caudal_caudal-data
docker run --rm -v caudal_caudal-data:/data -v "$PWD/copy":/copy alpine sh -c '
    mkdir -p /data/snapshot &&
    cp /copy/caudal.db /data/snapshot/caudal.db &&
    cp /copy/pepper.key /copy/secret.key /data/ &&
    chown -R 10001:10001 /data &&
    chmod 700 /data/snapshot &&
    chmod 600 /data/snapshot/caudal.db /data/pepper.key /data/secret.key'
docker run --rm -v caudal_caudal-data:/data caudal:dev python /opt/caudal/dbtool.py restore
docker compose up -d caudal
```

The `restore` command checks the snapshot, puts it in place as `caudal.db` and removes the snapshot folder. It
prints `I_RESTORED` on success: that is information, not an error. Use the image you run in place of
`caudal:dev`. Copy `provider_keys.json` and `tls/` to `/data` too, if you have them.

**Way 2: over the current database (manual).** This **replaces the current database**: if you want to keep it,
make a copy of it first.

```
docker compose stop caudal
docker run --rm -v caudal_caudal-data:/data -v "$PWD/copy":/copy alpine sh -c '
    rm -f /data/caudal.db-wal /data/caudal.db-shm &&
    cp /copy/caudal.db /data/caudal.db &&
    cp /copy/secret.key /copy/pepper.key /data/ &&
    chown 10001:10001 /data/caudal.db /data/secret.key /data/pepper.key &&
    chmod 600 /data/caudal.db /data/secret.key /data/pepper.key'
docker compose start caudal
```

If you had `provider_keys.json` or `tls/`, copy them to `/data` as well. Then look at the log: no `E_`
code should appear (the codes are listed in [Troubleshooting](16-troubleshooting.md#startup-codes)). Check on
**Summary** that the figures match the ones you had.

## The automatic copy before an upgrade

When a new version has to change the database, Caudal first writes a complete copy to
`/data/pre-migration/caudal-<schema version>.db` (only the latest is kept) and checks it. If the database upgrade
fails, it **puts the copy back by itself** and does not start: the log shows `I_PREMIGRATION_RESTORED` and
`E_DB_MIGRATION`. Your data is as before; go back to the earlier version or wait for a fixed one. If there is no room
for the copy (it needs a little more than the size of the database, `E_PREMIGRATION_SPACE`) or it cannot write it
(`E_PREMIGRATION_COPY`), it does not touch the database.

This copy holds all your data of that moment unencrypted, **including what you delete afterwards**. Therefore:

- it is deleted by itself 30 days after the first clean start of the new version;
- it **does not go into Home Assistant backups** (in Docker, you decide whether your own copies include it);
- the total deletion of data removes it, together with the Docker snapshot `snapshot/`.

It does not replace your backups: it is on the same disk.

The total deletion (**Settings > Delete all financial data**) removes the financial data; users, settings (including
categories and the withholding rules of a country) and the audit log stay.

### Rolling back by hand

To return to the earlier version of Caudal with the database as it was (you lose what you saved afterwards):

In **Docker**:

```
docker compose stop caudal
docker run --rm -v caudal_caudal-data:/data alpine sh -c '
    ls /data/pre-migration &&
    rm -f /data/caudal.db-wal /data/caudal.db-shm &&
    cp /data/pre-migration/caudal-0019.db /data/caudal.db &&
    chown 10001:10001 /data/caudal.db &&
    chmod 600 /data/caudal.db'
```

Replace `0019` with the file shown by the listing, set the earlier image in `compose.yaml` and start. If you start the
new version instead, it upgrades the copy again.

In the **add-on**, `/data` can only be reached with administrator access to the host system: this cannot be done from
the interface. To go back, restore a Home Assistant backup made with the earlier version that holds the database.

With the earlier copy (or when you restore an old backup), **the users, passwords, levels and permissions of that
time come back too**: a user you had removed exists again. After going back, review **Users and levels** and change
the passwords.

## If the keys are missing

If there is a database with users (or provider keys) but `secret.key` or `pepper.key` is missing, Caudal **does not
start** (`E_KEYS_MISSING`): creating new keys silently would void every password. Restore the keys from the same
backup the database came from. If you do not have them and want to go on with new keys:

A key that is there but is not the one the database was used with (for example, copied from another installation)
stops the start too (`E_KEYS_MISMATCH`). Caudal keeps a check value of each key in the database, never the key; the
first start after updating only records it. The way out is the same: restore the right keys or accept the new ones.

- In Home Assistant, turn on the add-on option **Accept new keys**, start, and turn it off again.
- In Docker, start once with the variable `CAUDAL_ACCEPT_NEW_KEYS=true` and remove it afterwards.

With new keys the earlier passwords stop working (reset them with the
[command line](02-users-and-levels.md)), Caudal closes every session (noted in the audit log and in the log, `W_SESSIONS_REVOKED`), and proposals and rules based on the counterparty that
depend on the old key may no longer be recognised.

## If the database is missing

If `/data` has the keys (`secret.key`, `pepper.key`) or a snapshot `snapshot/caudal.db`, but no `caudal.db`, Caudal
**does not start** (`E_DB_MISSING`) instead of silently starting empty. This happens, for example, if in Docker you
copy `snapshot/caudal.db` and do not run `dbtool.py restore`. It also stops with this code if `caudal.db` is a folder,
or if `snapshot/` cannot be read (check its owner).

A snapshot never takes the place of the database by itself (it may be old): only `dbtool.py restore` does it, on
purpose. The add-on deletes the `snapshot/` folder left by 1.0.0rc1 as soon as it has started cleanly with its
database, and does not include it in its backups.

- To get your data back, restore a backup that does hold the database.
- To **start afresh on purpose**: in Home Assistant, uninstall the add-on and install it again (this deletes `/data`);
  in Docker, delete the volume (`docker compose down` and `docker volume rm caudal_caudal-data`).

## Check that your copy works

A copy you have never tested is not a copy. From time to time:

1. Restore the copy into a test installation (another volume or another folder).
2. Check that it starts without errors and that **Summary** shows the same figures as the original.

If the copy does not pass the test, use the previous one.
