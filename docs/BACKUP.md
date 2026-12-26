# Copia y restauración (imagen independiente) / Backup and restore (standalone image)

Add-on: copia en frío de Home Assistant, ver / cold Home Assistant backup, see
`docs/user/{es,en}/13-backup-restore.md`. `tests/integration/test_backup_restore_data.py`. Copia previa a migrar (`/data/pre-migration/`), vuelta atrás y
`E_DB_MISSING` / pre-migration copy, roll-back and `E_DB_MISSING`: mismo capítulo / same chapter.

## Español

> **ADVERTENCIA: la copia contiene secretos sin cifrar.** Incluye la base de datos (todo el
> patrimonio) sin cifrar, más `pepper.key`, `secret.key`, `provider_keys.json` y la clave privada
> de `tls/`. Quien obtenga la copia obtiene los datos y las claves. Guárdala cifrada, con permisos
> `0600` (ficheros) y `0700` (carpetas), no la sincronices con una nube sin cifrar y, en Home
> Assistant, cifra las copias de seguridad.

Todo está en el volumen `/data` (`caudal.db`, `secret.key`, `pepper.key`, ...). **La copia debe
incluir los ficheros de clave**: sin `pepper.key` los usuarios no podrían iniciar sesión.

Copia en caliente (la aplicación sigue funcionando):

```sh
docker compose exec caudal python /opt/caudal/dbtool.py snapshot   # copia coherente (API de copia de SQLite)
# copia el volumen sin caudal.db*, tmp/ (la copia lleva snapshot/caudal.db) y luego:
docker compose exec caudal python /opt/caudal/dbtool.py cleanup
```

Restauración en una instalación limpia: crea el volumen, pon dentro la copia (propietario UID
10001), ejecuta `docker run --rm -v <volumen>:/data caudal python /opt/caudal/dbtool.py restore`
y arranca. Al arrancar, Caudal comprueba `PRAGMA integrity_check` y la versión del esquema; una
base de datos dañada impide el arranque (error `E_DB_CORRUPT`, `E_DB_INTEGRITY` o
`E_DB_UNREADABLE` en el registro y código de salida 1). La prueba `tests/deploy` ejecuta este
recorrido completo en CI.

## English

> **WARNING: the backup holds unencrypted secrets.** It contains the unencrypted database (your
> whole net worth) plus `pepper.key`, `secret.key`, `provider_keys.json` and the private key under
> `tls/`. Whoever gets the backup gets the data and the keys. Keep it encrypted, with permissions
> `0600` (files) and `0700` (folders), never sync it to an unencrypted cloud, and encrypt your
> Home Assistant backups.

Everything lives in the `/data` volume. **The backup must include the key files** (without
`pepper.key` nobody could log in). Hot backup: `dbtool.py snapshot` inside the running container,
copy the volume without `caudal.db*` and `tmp/` (the copy carries `snapshot/caudal.db`), then
`dbtool.py cleanup`. Restore into a clean volume: put the copy in (owner UID 10001), run
`dbtool.py restore` and start. At start Caudal checks `PRAGMA integrity_check` and the schema
version; a damaged database stops the start with a closed error code (`E_DB_CORRUPT`,
`E_DB_INTEGRITY` or `E_DB_UNREADABLE`) and exit code 1. `tests/deploy` runs the whole path in CI.
