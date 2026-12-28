# Updating

Caudal keeps all its data in `/data`, and on start it **migrates the database** to the new version automatically.
You do not have to run anything by hand. Before you update, make a copy ([Backup and restore](13-backup-restore.md)).

To update you do not need to delete the add-on or the data folder: the update replaces the program and keeps
your data.

## From 1.0.2 to 1.1.0

You update **without uninstalling**, with a copy made beforehand. Your data is kept: the database is brought up to date
by itself. Then it is worth reviewing:

- **Categories and rules**: there are new initial categories (**Taxes and fees** and more subcategories of
  **Insurance**). A category with subcategories can no longer be assigned, and a rule that points to it assigns nothing
  until you choose a subcategory (see [Categories](09-categories-rules.md#a-category-with-subcategories-is-only-a-total)).
- **Uncategorised movements**: the new name of the former list of pending movements.
- **Month budget**: it takes the place of **Planned against actual** (see [Budget](25-budget.md)).
- **Forecast**: the **Estimated** line is worked out differently and may give other figures.

## Home Assistant add-on

> **If you come from 1.0.0rc1 or earlier:** your Home Assistant backups from those versions do not contain the
> database, and your data cannot be recovered from them. Do not restore any of them. Right after updating, make a
> new backup ([Backup and restore](13-backup-restore.md)).

**If Install or Update is greyed out**, Home Assistant Core is older than 2026.7.0: update Core first. **If no update
is offered at all** with the local folder, check that `version` in `config.yaml` was raised.

### With the published repository

1. When a new version is available, Home Assistant tells you in **Settings > Apps > Caudal**.
2. Make a Home Assistant backup (or at least of the Caudal add-on).
3. Press **Update** and wait for the add-on to start.
4. Open Caudal and check the **Summary** and the log.

### With the local folder

If you installed from the folder generated with `scripts/make_local_addon.sh` (see [Installation](01-installation.md)):

1. Make a Home Assistant backup (or at least of the Caudal add-on).
2. On the computer with the repository, save your changes and generate a new folder with the script, in a path that
   does not exist yet.
3. Replace the contents of `/addons/caudal` with the new folder (through Samba or SSH). Keep `config.yaml` and
   `Dockerfile` at the root.
4. In **Settings > Apps > Install app**, **Menu**, **Check for updates**. Open **Caudal** in **Local apps**
   and press **Rebuild**, or raise the `version` number in `config.yaml` if Home Assistant does not notice the change.
   The build takes several minutes.
5. Start the add-on if it does not start by itself, open Caudal and check the **Summary** and the log.

## Standalone Docker

1. Make a cold or hot copy ([Backup and restore](13-backup-restore.md)).
2. With a published image, change the image in `compose.yaml` to the new version, preferably pinned by *digest*, and
   pull and start:

   ```
   docker compose pull
   docker compose up -d
   ```

   With the local image, update the repository code, build the image again and start:

   ```
   docker build -f docker/Dockerfile --target standalone -t caudal:dev .
   docker compose up -d
   ```

3. Check the log with `docker compose logs caudal`. If the start is refused, a code appears (see
   [Troubleshooting](16-troubleshooting.md#startup-codes)).
4. Check the **Summary** and **Reconciliation**.

## What happens during the migration

- The database is checked (`integrity_check`) and brought to the latest version of the schema.
- Saved import profiles are migrated to the current schema. An older version of Caudal cannot read a profile from a
  newer one: that is why you should not run two versions at once on the same data.
- Before it changes the database, Caudal saves a copy in `/data/pre-migration/` (it needs free space) and deletes it
  30 days after the new version has started cleanly.
- If the migration fails, Caudal puts that copy back and the start stops
  ([Backup and restore](13-backup-restore.md#the-automatic-copy-before-an-upgrade)).

## Going back

Caudal has no automatic way back. To return to an earlier version, restore the copy you made before updating, with
that version of the program.

## Notes

- The application versions are those of the image or of the add-on.
- The notes of each version are in the `CHANGELOG.md` file of the repository.
