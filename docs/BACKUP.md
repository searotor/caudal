# Copia y restauración / Backup and restore

Dos caminos: la **copia cifrada desde la pantalla** (Sistema > Copia y restauración; las dos
instalaciones) y la **copia del volumen** `/data` (imagen independiente). / Two ways: the **encrypted
copy from the screen** (System > Backup and restore; both installations) and the **copy of the volume**
`/data` (standalone image).

Add-on: copia en frío de Home Assistant, ver / cold Home Assistant backup, see
`docs/user/{es,en}/13-backup-restore.md`. `tests/integration/test_backup_restore_data.py`. Copia previa a migrar (`/data/pre-migration/`), vuelta atrás y
`E_DB_MISSING` / pre-migration copy, roll-back and `E_DB_MISSING`: mismo capítulo / same chapter.

## Español

### Copia cifrada desde la pantalla

Un solo fichero, `caudal-AAAA-MM-DD.caudal`, cifrado con una contraseña que Caudal no guarda. Lo hacen y lo
restauran solo los administradores. Se puede llevar de un complemento de Home Assistant a Docker y al revés.

**Qué lleva.** La base de datos, `secret.key`, `pepper.key`, las claves de los proveedores (si se marcan y su
fichero no está dañado) y el identificador de los sensores. **Qué no lleva:** sesiones abiertas, contadores de
intentos, avisos, importaciones a medio revisar, los nombres de host permitidos, los certificados de `tls/` y las
opciones del complemento.

**Formato, versión 1.**

| Parte | Contenido |
| --- | --- |
| Cabecera, 35 bytes en claro | `CAUDALBK`, versión del formato, parámetros de Argon2id, sal de 16 bytes. Los parámetros solo se aceptan entre 3 y 6 pasadas, 64 y 128 MiB y de 1 a 4 hilos. |
| Bloques de 1 MiB | AES-256-GCM, cada uno con su etiqueta. El nonce es el número del bloque y una marca en el último; la cabecera es dato autenticado. No se puede cambiar, quitar, repetir, mover ni cortar un bloque. |
| Contenido cifrado | Un índice JSON (versión de Caudal, revisión del esquema y nombre, tamaño y SHA-256 de cada fichero) y los ficheros seguidos. Los nombres son una lista cerrada de cinco. |

La clave sale de la contraseña (NFKC) con Argon2id: 3 pasadas, 64 MiB y 4 hilos. Cada copia tiene otra sal y, por
tanto, otra clave.

**Restaurar.** Solo donde no hay nada de lo que borra el borrado total de Ajustes (`app/db/user_data.py`); los tipos de
cambio descargados no cuentan. Todo se comprueba en
`/data/tmp` antes de pedir la confirmación: contraseña, bloques, resúmenes, esquema idéntico al que crean las
migraciones de Caudal en esa revisión (ni una tabla, vista, índice o disparador de más), `integrity_check`,
claves ajenas, valores y un administrador que pueda entrar (a su contraseña inicial, si no la ha cambiado, le ha de
quedar más de una hora; se mira otra vez al confirmar). Una copia anterior se pone al día ahí mismo; una
posterior se rechaza.

**El cambio.** Lo confirmado queda en `/data/restore` y la aplicación se reinicia dentro del mismo contenedor. Al
arrancar, antes de abrir nada, mueve los ficheros viejos a `restore/old` y pone los nuevos, uno a uno, con un
diario. Un corte en cualquier punto sigue en el arranque siguiente. Si la instalación restaurada no arranca, vuelve
sola la de antes; también si el sistema mata el proceso al arrancar (por ejemplo, por falta de memoria): tras tres arranques
sin llegar a atender peticiones, el siguiente vuelve atrás. Uno o dos cortes de luz siguen adelante.
Los ficheros viejos se borran cuando la nueva ya atiende peticiones. No toques `/data/restore`.
La base de datos y las claves quedan con permisos `0600`.

**Límites.** Base de datos de 4 GiB. La copia creada y la recibida se borran al cabo de una hora. Hace falta sitio
libre para dos veces el tamaño de la base de datos (cuatro si la copia es de una versión anterior). La base recibida se
comprueba en un proceso aparte con 768 MiB de memoria y media hora como máximo; si no le basta, la copia se rechaza.

### Copia del volumen (imagen independiente)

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

### Encrypted copy from the screen

A single file, `caudal-YYYY-MM-DD.caudal`, encrypted with a password that Caudal does not keep. Only administrators
make it and restore it. It can go from an add-on to Docker and back.

**What it has.** The database, `secret.key`, `pepper.key`, the keys of the providers (if ticked and their file is
not damaged) and the identifier of the sensors. **What it does not have:** open sessions, attempt counters, notices,
imports still being reviewed, the allowed host names, the certificates of `tls/` and the options of the add-on.

**Format, version 1.**

| Part | Content |
| --- | --- |
| Header, 35 bytes in clear | `CAUDALBK`, version of the format, Argon2id parameters, 16-byte salt. The parameters are only accepted between 3 and 6 passes, 64 and 128 MiB, and 1 to 4 lanes. |
| Blocks of 1 MiB | AES-256-GCM, each with its tag. The nonce is the number of the block and a mark in the last one; the header is authenticated data. A block cannot be changed, removed, repeated, moved or cut. |
| Encrypted content | A JSON index (version of Caudal, schema revision and the name, size and SHA-256 of each file) and the files one after another. The names are a closed list of five. |

The key comes from the password (NFKC) with Argon2id: 3 passes, 64 MiB and 4 lanes. Each copy has another salt and so
another key.

**Restoring.** Only where there is nothing of what the total deletion of Settings deletes (`app/db/user_data.py`);
downloaded exchange rates do not count. Everything is checked in
`/data/tmp` before asking for the confirmation: password, blocks, digests, a schema identical to the one the
migrations of Caudal make at that revision (not one table, view, index or trigger more), `integrity_check`, foreign
keys, values and an administrator who can sign in (their initial password, if not changed yet, has to last more than an
hour; this is looked at again when confirming). An earlier copy is brought up to date there; a later one is refused.

**The change.** What was confirmed waits in `/data/restore` and the application starts again inside the same
container. At the start, before opening anything, it moves the old files to `restore/old` and puts the new ones in
place, one by one, with a journal. A cut at any point goes on at the next start. If the restored installation does not
start, the previous one comes back by itself; also if the system kills the process while it starts (too little memory, for
example): after three starts that did not get to serve, the next one goes back. One or two power cuts go on.
The old files are deleted once the new one is serving. Do not touch
`/data/restore`. The database and the keys end up with permissions `0600`.

**Limits.** A database of 4 GiB. The copy made and the one received are deleted after an hour. Free space for twice the
size of the database is needed (four times if the copy is of an earlier version). The database received is checked
in a process of its own with 768 MiB of memory and half an hour at most; if that is not enough, the copy is refused.

### Copy of the volume (standalone image)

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
