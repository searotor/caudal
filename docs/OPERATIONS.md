# Operations: keys, passwords and sessions / Operación: claves, contraseñas y sesiones

Operator guide for the standalone image and the add-on shell. It complements
`docs/THREAT_MODEL.md` (ASVS 1.6.3, 2.5.3, 2.5.6) and SPEC decision 22.
Guía para quien administra el servicio; todo se hace con acceso directo al contenedor.

## 1. Key files in `/data` / Ficheros de clave en `/data`

| File | Used for | Rotation |
| --- | --- | --- |
| `secret.key` (32 bytes, `0600`) | HMAC of the CSRF tokens (`app/auth/csrf.py`). Sessions do **not** depend on it: they are random tokens stored hashed (SHA-256) in the database. | Rotatable |
| `pepper.key` (32 bytes, `0600`) | Pepper of the password hashes: `argon2id(HMAC-SHA256(pepper.key, password))`. | **Not rotatable** (decision 22) |

### Rotating `secret.key` / Rotar `secret.key`

1. Stop the container.
2. Delete `/data/secret.key` (Caudal creates a new random one at the next start; it never
   overwrites an existing one).
3. Start the container. Every CSRF token issued before is now invalid: open pages must be
   reloaded (the next form is signed with the new key). Signed-in sessions survive.
4. If you rotate because the key may have leaked and you also want everyone signed out, close
   every session (section 3): `docker exec <container> /opt/caudal/drop.sh python -m app.cli revoke-sessions`.

Test: `tests/api/test_asvs_close.py::test_rotating_secret_key_invalidates_csrf_tokens_but_not_stored_sessions`
and `::test_restart_with_a_new_secret_key_keeps_sessions_and_needs_a_new_csrf_token`.

### `pepper.key`

Never delete or replace it: every stored password hash would stop matching. If it is lost or
leaked, reset every password (section 2) after replacing the file; the users must then change
the initial password at their next sign-in. It protects a database copy that travels without
the key; it does not protect a copy of the whole `/data` (restoring a backup copies both).

## 2. Resetting a password / Restablecer una contraseña

Only with direct access to the container (it opens the database and `pepper.key` itself and
needs no network or session):

```
docker exec -it <container> /opt/caudal/drop.sh python -m app.cli reset-password <username>
```

It prints a random initial password to standard output (once; it is not stored in clear text and
never reaches the logs), valid for 72 hours. The user must change it at the next sign-in, every
session of the user is closed, the audit log gets a `password.reset` row (actor `system`, detail
`via: cli`) and the user sees a notice about the reset on the first page after signing in.
The CLI never operates as root: started as root (the add-on image, `docker exec` without `-u`) it
re-executes itself through `/opt/caudal/drop.sh` (UID 10001, no capabilities) and, if that script
is missing, refuses with `E_CLI_ROOT` (exit 2). Always prefix it with `/opt/caudal/drop.sh`.
Before acting it checks the database; a damaged or not migrated one ends with `E_DB_CORRUPT`,
`E_DB_MIGRATION` or `E_NO_DATABASE` (exit 2, no traceback).

A **disabled** user is refused (`E_USER_DISABLED`, exit 1). To enable and reset in one step add
`--enable`; both changes are audited (`user.disable` with `disabled: false` and
`password.reset`, actor `system`, `via: cli`).

**Home Assistant (Ingress) mode has no local passwords**: users come from Home Assistant, so
`reset-password` does not apply there (manage the user in Home Assistant). `revoke-sessions`
is for standalone mode only too. A standalone administrator can also reset other users from the Users
screen; the CLI is for when no administrator can sign in.

## 3. Closing every session / Cerrar todas las sesiones

```
docker exec -it <container> /opt/caudal/drop.sh python -m app.cli revoke-sessions
```

Prints the number of sessions closed. Everyone has to sign in again.

## 4. Backups contain keys / Las copias contienen claves

A backup of `/data` includes `pepper.key`, `secret.key` and the database: whoever holds it can
test passwords offline and read all the financial data. Store backups as you would the data
itself and read the warning in `docs/BACKUP.md` before copying them anywhere.
