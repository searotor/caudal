# Solución de problemas

Empieza por el síntoma. Si no aparece, mira el código de error de la pantalla o del registro y búscalo en la
[tabla de códigos](#tabla-de-códigos-de-error). Los registros de Caudal nunca contienen importes, nombres ni
nombres de fichero: puedes compartirlos al pedir ayuda sin revelar tus datos, pero revisa antes cualquier línea.

## Síntomas frecuentes

### Instalar o Actualizar aparece en gris en Home Assistant

Home Assistant Core es anterior a 2026.7.0: actualiza Core primero.

### Home Assistant no ofrece ninguna actualización

Si instalaste desde la carpeta local, comprueba que se ha subido `version` en `config.yaml` y vuelve a cargar la
tienda de aplicaciones (**Ajustes > Aplicaciones > Instalar aplicación**, **Menú**, **Buscar actualizaciones**).

### Veo una portada sin cifras

Tu nivel es `guest`. Pide a un administrador que te asigne `viewer` o `admin`. En el add-on, si nadie es
administrador, todos ven la portada con un aviso: rellena la opción `admins` del add-on y reinicia.
Ver [Usuarios y niveles](02-users-and-levels.md).

### El panel de Home Assistant da 403 fuera de la barra lateral

Caudal solo atiende a través del panel (Ingress). No abras la dirección interna del add-on ni la pongas a mano:
usa la entrada **Caudal** de la barra lateral o la aplicación móvil de Home Assistant.

### La página dice que hay que activar TLS, o el navegador no acepta la cookie

Entras con un nombre distinto de `localhost` en modo `off`. Dos opciones: entra desde el propio equipo con
`http://localhost:8099`, o configura `CAUDAL_TLS=proxy` detrás de un proxy con TLS, o `cert`/`self-signed`
(ver [Instalación](01-installation.md#modos-tls)).

### Aparece «Host no permitido» o un 400

El nombre con el que entras no está en `CAUDAL_ALLOWED_HOSTS`. Añádelo (sin comodines) y reinicia el contenedor.
Con `proxy`, comprueba también que el proxy envía el `Host` correcto y `X-Forwarded-Proto: https`.

### No aparece el token de primer arranque

Ya hay un usuario (el token solo se genera mientras no hay ninguno) o el registro no se ha vuelto a mostrar: mira
`docker compose logs caudal` después de reiniciar. El token caduca a las 24 horas; cada arranque sin usuarios genera
uno nuevo.

### «Demasiados intentos» al entrar

Hay un retardo tras los fallos de acceso. Espera unos minutos y vuelve a intentarlo, con la contraseña correcta.
Si has olvidado la contraseña, ver [Usuarios y niveles](02-users-and-levels.md#recuperar-el-acceso).

### La importación no se puede confirmar

La vista previa tiene filas con error (`E_BATCH_HAS_ERRORS`). Revisa los errores por fila y campo, corrige el
perfil o excluye las filas, y vuelve a generar la vista previa. Si el fichero no es el que previsualizaste, sube el
fichero otra vez (`E_FILE_HASH_MISMATCH`). Si no hay errores, mira si queda algo por decidir, como los **Posibles
duplicados**. Ver [Importar ficheros](04-importing-files.md).

### Al confirmar o deshacer aparece «Los movimientos han cambiado desde que se hizo la propuesta»

Uno de los movimientos de un traspaso o cargo interno aceptado ha cambiado (importe, fecha, cuenta, divisa, tipo o
categoría) o ya no cumple las condiciones (`E_MATCH_STALE`, o `E_MATCH_NOT_ELIGIBLE` en la pantalla). Nada se ha escrito.
Carga de nuevo la vista previa, o recarga la página de **Posibles traspasos**, y revisa las propuestas. Al deshacer, el
mismo código aparece si la línea absorbida ya no puede volver al extracto porque ya hay un movimiento igual: revisa ese
movimiento primero. Ver [Importar ficheros](04-importing-files.md#traspasos-y-cargos-internos-en-la-vista-previa).

### No puedo cambiar la fecha, el importe o la cuenta de un movimiento

El movimiento pertenece a una correspondencia aplicada y aparece como **Vinculado** en **Movimientos**
(`E_MOVEMENT_HAS_MATCH`). Mientras esté vinculado no puedes cambiar su cuenta, tipo, fecha, importe, divisa ni cuenta de
caja, ni borrarlo ni desemparejarlo. Deshaz la correspondencia en **Posibles traspasos**, pestaña **Aplicadas**, y
después haz el cambio. Los demás campos sí se pueden editar.

### No puedo revertir una importación

Si aparece `E_BATCH_HAS_MATCHES`, una correspondencia aplicada después depende de los movimientos de esa importación.
Deshaz esa correspondencia en **Posibles traspasos**, pestaña **Aplicadas**, y vuelve a revertir la importación. Ver
[Historial y reversión](04-importing-files.md#historial-y-reversión).

### La vista previa no propone ningún traspaso y aparece `W_MATCH_TRUNCATED`

Hay demasiados movimientos guardados parecidos a las filas del fichero. Por seguridad, la vista previa no propone
ninguna pareja de este tipo, ni siquiera ambigua. No es un fallo de tu fichero: revisa en **Posibles traspasos** con
una ventana más corta. No hace falta reimportar.

### La pantalla «Posibles traspasos» no calcula nada

Aparece `W_SCAN_TRUNCATED` porque la ventana tiene más de 20 000 movimientos. Reduce las fechas **Desde** y **Hasta**
(por ejemplo, un trimestre cada vez) y pulsa **Buscar**.

### Un precio no se actualiza

Comprueba, en orden:

1. Que el proveedor está activado en **Sistema > Proveedores de precios** y que la descarga automática está encendida.
2. Que el instrumento tiene posición abierta o está en seguimiento, y que su fuente está **confirmada**.
3. En la pantalla del instrumento, los fallos de la fuente y su último precio válido.
4. Si el proveedor dice `E_PROVIDER_BUDGET` o `E_PROVIDER_QUOTA`, has agotado el cupo de peticiones: espera al día
   siguiente.
5. Si dice `E_PROVIDER_AUTH`, la clave de API ha sido rechazada: vuelve a introducirla.
6. Si la fuente contesta y el precio es antiguo, es posible que el fondo aún no lo haya publicado. En **Carteras** dice
   **Precio antiguo**. Si se queda así, añade una segunda fuente en la ficha del instrumento.

### Un precio aparece en «Precios por revisar»

El nuevo precio se aleja más de un 25 % del anterior. Compruébalo con la fuente, y acéptalo o descártalo. Mientras
tanto, Caudal usa el precio anterior.

### La conciliación no cuadra

Mira la sección [Resolver una diferencia](06-reconciliation.md#resolver-una-diferencia). Lo más habitual es un
fichero de operaciones que falta o un signo invertido en el perfil.

## Códigos de arranque

Si Caudal no arranca, el registro muestra `STARTUP_REFUSED` con `reason=<código>`. La herramienta de copias
(`dbtool.py`, que el add-on ejecuta al arrancar, y que tú ejecutas con los comandos de
[Copias de seguridad](13-backup-restore.md)) escribe `caudal-dbtool <código>` en su lugar. Los códigos que empiezan
por `W_` son avisos: Caudal arranca igual. Estos son los códigos de arranque:

| Código | Qué significa | Qué hacer |
| --- | --- | --- |
| `E_PORT` | `CAUDAL_PORT` no es un puerto entre 1 y 65535. | Corrige el valor. |
| `E_ADDON_OPTIONS` | Las opciones del add-on no se pueden leer. | Revísalas en la configuración del add-on. |
| `E_INGRESS_NO_OPTIONS` | Modo add-on sin opciones válidas. | Reinstala o revisa las opciones. |
| `E_TLS_MODE` | `CAUDAL_TLS` tiene un valor no admitido. | Usa `off`, `proxy`, `cert` o `self-signed`. |
| `E_ALLOWED_HOSTS_WILDCARD` | `CAUDAL_ALLOWED_HOSTS` contiene un comodín. | Escribe nombres exactos. |
| `E_ALLOWED_HOSTS_INVALID` | Un nombre de `CAUDAL_ALLOWED_HOSTS` está mal formado. | Corrige el nombre. |
| `E_TRUSTED_PROXIES_INVALID` | `CAUDAL_TRUSTED_PROXIES` contiene algo que no es una IP exacta. | Usa IP sin redes ni comodines. |
| `E_TLS_PROXY_NEEDS_PROXIES` | `CAUDAL_TLS=proxy` sin proxies de confianza. | Define `CAUDAL_TRUSTED_PROXIES`. |
| `E_TLS_MISSING` | Modo `cert` sin `cert.pem` o `key.pem` en `/data/tls`. | Copia los ficheros, con permisos `0600`. |
| `E_TLS_INVALID` | El certificado o la clave no son válidos o no casan. | Revisa el par de ficheros. |
| `E_TLS_EXPIRED` | El certificado ha caducado. | Renuévalo. |
| `E_DB_UNREADABLE` | La base de datos no se puede abrir. | Restaura una copia. |
| `E_DB_INTEGRITY` | La base de datos no pasa `integrity_check`. | Restaura una copia anterior ([Copias de seguridad](13-backup-restore.md)). |
| `E_DB_REVISION` | La base de datos no quedó en la última versión del esquema. | Revisa el registro y, si persiste, restaura una copia. |
| `E_DB_NO_MIGRATIONS` | La versión instalada no tiene migraciones. | Reinstala la imagen. |
| `E_DB_CORRUPT` | El fichero de la base de datos está dañado o no es una base de datos SQLite. | Restaura una copia anterior. |
| `E_DB_MIGRATION` | Falló una migración del esquema al arrancar. | Revisa el registro. Si persiste, restaura una copia y repórtalo. |
| `E_DB_MISSING` | Hay claves o una instantánea en `/data` pero no `caudal.db` (o es una carpeta, o no se puede leer `snapshot/`): Caudal no empieza vacío. | Ver [Si falta la base de datos](13-backup-restore.md#si-falta-la-base-de-datos). |
| `E_KEYS_MISSING` | Hay una base de datos usada pero falta `secret.key` o `pepper.key`. No se crean claves nuevas sin permiso. | Ver [Si faltan las claves](13-backup-restore.md#si-faltan-las-claves). |
| `E_KEYS_MISMATCH` | `secret.key` o `pepper.key` no es la que se usó con esta base de datos. | Ver [Si faltan las claves](13-backup-restore.md#si-faltan-las-claves). |
| `W_NEW_KEYS_ACCEPTED` | Se arrancó con claves nuevas porque lo pediste. | Desactiva la opción y restablece las contraseñas. |
| `W_SESSIONS_REVOKED` | Al aceptar claves nuevas se cerraron todas las sesiones. | Vuelve a iniciar sesión. |
| `W_ACCEPT_NEW_KEYS_ON` | La opción de aceptar claves nuevas sigue activada. | Desactívala (o quita `CAUDAL_ACCEPT_NEW_KEYS`) y reinicia. |
| `I_SNAPSHOT_REMOVED` | Información: el add-on borró una instantánea antigua de `snapshot/`. | Nada. |
| `W_SNAPSHOT_LEFTOVER` | No se pudo borrar la carpeta `snapshot/` antigua. | Reinicia el add-on. Si sigue, haz una copia de seguridad, desinstala el add-on, instala de nuevo y restaura esa copia. |
| `I_WIPE_COPIES_REMOVED` | Información: se eliminó la copia que el borrado total no había podido borrar. | Nada. |
| `E_PREMIGRATION_SPACE` | No hay sitio en `/data` para la copia previa a actualizar. No se ha cambiado nada. | Libera espacio (hace falta algo más que el tamaño de `caudal.db`) y vuelve a arrancar. |
| `E_PREMIGRATION_COPY` | No se pudo escribir la copia previa a actualizar la base de datos. No se ha cambiado nada. | Revisa el espacio libre y que `/data/pre-migration` no sea un enlace, y vuelve a arrancar. |
| `E_PREMIGRATION_RESTORE` | Falló la actualización y no se pudo volver a poner la copia previa. | No borres nada de `/data`. Sigue [Volver atrás a mano](13-backup-restore.md#volver-atrás-a-mano) o restaura una copia. |
| `I_PREMIGRATION_COPY` | Información: se guardó la copia previa a actualizar la base de datos. | Nada. |
| `I_PREMIGRATION_RESTORED` | La actualización falló y se volvió a poner la base de datos anterior. | Tus datos están como antes. Vuelve a la versión anterior o repórtalo. |
| `E_KEY_INVALID` | `secret.key` o `pepper.key` existe, pero no es un fichero normal de 32 bytes, es un enlace o no se puede leer (permisos). | Restaura el fichero desde tu copia. No lo crees a mano. |
| `E_DATA_SYMLINK` | `caudal.db` o `tmp` en `/data` es un enlace simbólico. Caudal no sigue enlaces. | Sustituye el enlace por el fichero o la carpeta reales. |
| `E_CONFIG` | Caudal no arrancó por un motivo que no tiene código propio. | Revisa las líneas del registro anteriores. Si persiste, repórtalo. |
| `E_USAGE` | `dbtool.py` se ejecutó sin uno de sus comandos (`snapshot`, `restore`, `cleanup`). | Usa uno de los comandos de [Copias de seguridad](13-backup-restore.md). |
| `E_NO_DATABASE` | `dbtool.py snapshot` no encontró `caudal.db` en `/data`: todavía no hay nada que copiar. | Arranca Caudal una vez y haz después la copia. |
| `E_SNAPSHOT_DIR` | La carpeta `snapshot` de `/data` es un enlace o no pertenece al usuario de Caudal. | Borra la carpeta `snapshot` de `/data` y vuelve a intentarlo. |
| `E_SNAPSHOT_FAILED` | No se pudo escribir la instantánea. | Revisa el espacio libre y los permisos de `/data`, y vuelve a intentarlo. |
| `E_SNAPSHOT_INTEGRITY` | La nueva instantánea no pasa la comprobación de integridad. No se usa; se conserva la anterior. | Revisa la base de datos viva: si está dañada, al arrancar aparece `E_DB_INTEGRITY`. Después repite la copia. |
| `E_RESTORE_INTEGRITY` | La instantánea que se iba a restaurar no pasa la comprobación de integridad. No se restaura nada. | Restaura una copia anterior ([Copias de seguridad](13-backup-restore.md)). |
| `E_RESTORE_UNREADABLE` | La instantánea no se puede abrir como base de datos. | Restaura una copia anterior. |
| `E_RESTORE_PLACE` | No se pudieron mover los ficheros de una copia restaurada desde la pantalla. No se pierde nada: están en `/data/restore`. | Revisa el espacio libre y los permisos de `/data`, no borres `/data/restore` y vuelve a arrancar: sigue donde se quedó. |
| `E_UNHANDLED` | Fallo no previsto al arrancar. | Vuelve a arrancar. Si se repite, abre una incidencia con las líneas del registro, que no llevan tus datos. |
| `RESTORE_UNDONE` | La instalación restaurada no arrancó (`not_started`), o el sistema la paró en tres arranques seguidos (`killed`), y ha vuelto la que había. | Tus datos están como antes. Con `not_started`, mira el código de la línea anterior (`STARTUP_REFUSED`). Con `killed`, lo normal es que falte memoria: dale más al contenedor y restaura otra vez. |
| `W_RESTORE_START` | Aviso: no se pudo anotar un arranque de la instalación restaurada. | Comprueba que hay espacio libre en `/data`. |
| `RESTORE_DISCARDED` | No se hizo la restauración: faltaba parte de la copia (`incomplete`) o alguien añadió datos antes del reinicio (`not_empty`). No se ha cambiado nada. | Vuelve a restaurar la copia en una instalación vacía. |
| `E_RESTORE_FAILED` | No se pudo copiar la instantánea a `/data`. | Revisa el espacio libre y los permisos de `/data`, y vuelve a arrancar. |
| `I_RESTORED` | Información, no un error: `dbtool.py restore` puso la instantánea en su sitio. | Nada. Comprueba las cifras en **Resumen**. |
| `W_PERM_DB` | Aviso: `caudal.db` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_PERM_DB_WAL` | Aviso: el fichero `caudal.db-wal` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_PERM_DB_SHM` | Aviso: el fichero `caudal.db-shm` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_PERM_SECRET_KEY` | Aviso: `secret.key` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_PERM_PEPPER_KEY` | Aviso: `pepper.key` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_KEYS_MODE_FIXED` | Aviso: otros usuarios podían leer un fichero de claves (`secret.key`, `pepper.key` o `provider_keys.json`; el registro dice cuál: `secret`, `pepper` o `providers`); Caudal lo ha vuelto a hacer privado (`0600`). | Nada. Si otra persona puede entrar en ese equipo o en sus copias, cambia la clave en el proveedor. |
| `W_PERM_TMP` | Aviso: la carpeta `tmp` es legible por otros usuarios. | Pon permisos `0700`. |
| `W_PERM_TMP_FILE` | Aviso: un fichero de `tmp` es legible por otros usuarios. | Pon permisos `0600`, o borra el fichero. |
| `E_WIPE_COPIES` | El borrado total eliminó los datos, pero no una copia de `pre-migration/` o `snapshot/`, o no pudo vaciar el diario de la base de datos. | Reinicia Caudal (en Home Assistant, el add-on): lo reintenta en cada arranque y una vez al día, solo con lo que había antes del borrado. En Docker, si sigue, revisa que esas carpetas no sean enlaces. |
| `I_PREMIGRATION_EXPIRED` | Información: se borró la copia previa a actualizar, 30 días después. | Nada. |
| `W_PREMIGRATION_EXPIRE` | Aviso: no se pudo anotar o borrar la copia previa a actualizar. | Revisa `/data/pre-migration`. |
| `W_PERM_PREMIGRATION` | Aviso: la carpeta `pre-migration` es legible por otros usuarios o es un enlace. | Pon permisos `0700`. |
| `W_PERM_PREMIGRATION_FILE` | Aviso: una copia de `pre-migration` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_PERM_SNAPSHOT` | Aviso: la carpeta `snapshot` es legible por otros usuarios o es un enlace. | Pon permisos `0700`. |
| `W_PERM_SNAPSHOT_FILE` | Aviso: un fichero de `snapshot` es legible por otros usuarios. | Pon permisos `0600`. |
| `W_CACHE_UNUSED` | Aviso durante el uso, no al arrancar: un cálculo se hizo sin la caché diaria. Las cifras son correctas, solo más lentas. | Nada. Repórtalo si se repite. |

## Tabla de códigos de error

Estos son los códigos cerrados que muestra Caudal, con el texto de la interfaz en español. Los códigos `E_*`
también aparecen en las respuestas de la aplicación. Un código que no esté aquí no debería aparecer; si lo ves,
repórtalo.

| Código | Texto que muestra la interfaz (español) |
| --- | --- |
| `E_FORBIDDEN` | No tienes permiso para hacer esto. |
| `E_AUTH_REQUIRED` | Tu sesión ha caducado. Inicia sesión de nuevo. |
| `E_LOGIN` | Usuario o contraseña incorrectos. |
| `E_LOGIN_THROTTLED` | Demasiados intentos. Espera unos minutos e inténtalo de nuevo. |
| `E_SETUP_TOKEN` | El token de configuración no es válido. |
| `E_SETUP_CLOSED` | La configuración inicial ya está hecha. |
| `E_PASSWORD_CURRENT` | La contraseña actual no es correcta. |
| `E_PASSWORD_SHORT` | La contraseña es demasiado corta. |
| `E_PASSWORD_LONG` | La contraseña es demasiado larga. |
| `E_PASSWORD_COMMON` | Esa contraseña es demasiado común. |
| `E_PASSWORD_TYPE` | La contraseña no es válida. |
| `E_PASSWORD_CHANGE_REQUIRED` | Primero debes cambiar tu contraseña. |
| `E_CONFIRMATION_REQUIRED` | Escribe la palabra de confirmación para continuar. |
| `E_REAUTH_REQUIRED` | Confirma tu contraseña para continuar. |
| `E_USER_EXISTS` | Ese nombre de usuario ya existe. |
| `E_USER_NOT_FOUND` | El usuario no existe. |
| `E_USERNAME` | El nombre de usuario no es válido. |
| `E_SELF_ROLE_CHANGE` | No puedes cambiar tu propio nivel. |
| `E_LAST_ADMIN` | Debe quedar al menos un administrador. |
| `E_ADMIN_FIXED` | Este administrador procede de las opciones del add-on y no se le puede degradar aquí. |
| `E_VALIDATION` | Hay valores que no son válidos. Revisa lo que has escrito. |
| `E_BODY_INVALID` | La petición no es válida. |
| `E_NOT_FOUND` | El elemento no existe. |
| `E_NAME_CONFLICT` | Ya existe un elemento con ese nombre. |
| `E_CONSTRAINT` | Los datos entran en conflicto con datos existentes. |
| `E_DUPLICATE` | Ese elemento ya existe. |
| `E_DATE` | La fecha no es válida. |
| `E_DATE_FUTURE` | La fecha es demasiado lejana en el futuro. |
| `E_CURRENCY` | La divisa no es válida. |
| `E_NUMBER` | Un número no es válido. |
| `E_ZERO_AMOUNT` | El importe no puede ser cero. |
| `E_SIGN` | El signo del importe no es válido para este tipo. |
| `E_SIGN_REQUIRED` | El signo del importe no es válido para este tipo. |
| `E_REQUIRED` | Falta un campo obligatorio. |
| `E_FIELD_NOT_ALLOWED` | Un campo no está permitido para este tipo de movimiento. |
| `E_NEGATIVE_UNITS` | La operación dejaría unidades negativas. |
| `E_CALC` | No se pueden calcular las cifras con los movimientos actuales. Revisa los movimientos de la cuenta. |
| `E_ACCOUNT_NOT_FOUND` | La cuenta no existe. |
| `E_INSTRUMENT_UNKNOWN` | El instrumento no existe. |
| `E_INSTRUMENT_EXISTS` | Ese instrumento ya existe. |
| `E_INSTRUMENT_FORMAT` | Indica un ISIN, un ticker u otro código. |
| `E_ISIN` | El ISIN no es válido. |
| `E_HOLDER_NOT_FOUND` | El titular no existe. |
| `E_CASH_EXTERNAL` | Esta operación necesita una cuenta que lleve el efectivo. |
| `E_CASH_NOT_TRACKED` | La cuenta no lleva el efectivo. |
| `E_PAIR_INVALID` | Los movimientos no se pueden emparejar o el cambio rompería una pareja. |
| `E_TRIAL_NO_ACCOUNT` | Una prueba sin cuenta no se puede importar. Elige la cuenta e importa el fichero. |
| `E_PAIR_TYPES` | Empareja una retirada con una aportación, o un traspaso de salida con uno de entrada: uno tiene que salir y el otro entrar. Para mezclarlos, cambia antes el tipo de uno. |
| `E_PAIR_KIND` | Un movimiento de efectivo no se puede emparejar con uno de valores. |
| `E_PAIR_UNITS` | En un traspaso de valores, las participaciones tienen que salir de una cuenta y llegar a la otra. |
| `E_PAIR_CURRENCY` | Los dos movimientos están en divisas distintas. |
| `E_PAIR_AMOUNT` | Los dos movimientos no son del mismo importe. |
| `E_PAIR_DATES` | Las fechas están demasiado lejos: la entrada puede ser hasta 31 días posterior a la salida (comparando también las fechas valor) o hasta 3 días anterior. |
| `E_PAIR_SAME_ACCOUNT` | Los dos movimientos están en la misma cuenta. |
| `E_PAIR_NOT_ELIGIBLE` | Uno de los movimientos no puede formar parte de un traspaso: tiene una categoría de ingreso o gasto puesta a mano, ya está en una pareja, es un ajuste de conciliación o su cuenta no lleva efectivo propio. |
| `E_SPLIT_INVALID` | El desdoblamiento no es válido. |
| `E_SPLIT_RATIO` | La proporción del desdoblamiento no es válida. |
| `E_SPLIT_NO_UNITS` | Ese día no hay unidades que desdoblar. |
| `E_CATEGORY_NOT_FOUND` | La categoría no existe. |
| `E_NOT_CATEGORIZABLE` | Ese tipo de movimiento no puede tener categoría. |
| `E_SETTING_INVALID` | El valor del ajuste no es válido. |
| `E_PROVIDER_ACK_REQUIRED` | Confirma el aviso antes de activar este proveedor. |
| `E_PROVIDER_NOT_FOUND` | El proveedor no existe. |
| `E_KEY_FORMAT` | El formato de la clave no es válido. |
| `E_KEY_INVALID` | La clave no es válida o no se puede leer. |
| `E_EXPORT_TOO_SOON` | Espera un minuto antes de volver a exportar. |
| `E_EXPORT_NEEDS_CONFIRMATION` | La exportación contiene posibles datos personales. Confirma para continuar. |
| `E_INTERNAL` | Error inesperado. Inténtalo de nuevo. |
| `E_BATCH_NOT_FOUND` | La importación no existe. |
| `E_BATCH_STATE` | La importación ya no está en el estado que necesita esta acción. |
| `E_BATCH_NOT_READY` | La importación no está lista para confirmarse. |
| `E_BATCH_CONFLICT` | La importación entra en conflicto con otra. Recarga la vista previa. |
| `E_BATCH_HAS_RECONCILIATION` | Esta importación no se puede revertir porque depende de ella una conciliación. |
| `E_BATCH_HAS_MATCHES` | Esta importación no se puede revertir porque una correspondencia aplicada después depende de sus movimientos. Deshaz antes la correspondencia en Posibles traspasos, Aplicadas. |
| `E_GRID_BUSY` | Esta importación se está revisando. Vuelve a intentarlo en un momento. |
| `E_GRID_CELL_CHARS` | Una celda tiene caracteres no admitidos (de control). No se ha aplicado nada. |
| `E_GRID_LIMIT` | El cambio supera un límite de la pestaña Fichero. No se ha aplicado nada; haz menos cambios de una vez. |
| `E_GRID_NOT_EDITABLE` | El fichero de esta importación no se puede editar (prueba de perfil, otra fuente o ya confirmada). |
| `E_GRID_SOURCE` | Este tipo de importación (Portfolio Performance o fichero de precios) no se puede editar aquí. |
| `E_GRID_CLOSED` | Esta importación ya no está en vista previa, así que su fichero no se puede editar. |
| `E_GRID_TRIAL` | Las importaciones de prueba de un perfil no se pueden editar, para que la prueba refleje el fichero. |
| `E_GRID_LEGACY` | Esta vista previa se creó antes de poder editar el fichero. Vuelve a subirlo para editarlo. |
| `E_GRID_ROW_INVALID` | Un cambio apunta a una fila o columna que no existe. Recarga la página. |
| `E_GRID_STALE` | Otra pestaña ha cambiado esta importación. Recarga la página. |
| `E_MOVEMENT_HAS_MATCH` | Este movimiento pertenece a una correspondencia aplicada. Deshazla antes en Posibles traspasos, Aplicadas. |
| `E_MATCH_STALE` | Los movimientos han cambiado desde que se hizo la propuesta. Recarga la página y revisa las propuestas de nuevo. |
| `E_MATCH_NOT_ELIGIBLE` | Los movimientos ya no cumplen las condiciones de esta correspondencia. Recarga la página. |
| `E_MATCH_NOT_FOUND` | La correspondencia no existe. |
| `E_GROUP_NEEDS_ACK` | Esta propuesta es dudosa: confírmala expresamente para aceptarla. |
| `E_GROUP_INVALID` | Estas patas no pueden formar un traspaso (fechas, entidad, divisa o número de patas). |
| `E_GROUP_MISMATCH` | La diferencia entre los dos lados supera el 10 %. |
| `E_GROUP_EMPTY` | El grupo de traspaso está incompleto: un lado no tiene patas o no tiene lotes de compra. |
| `E_GROUP_NO_WEIGHTS` | Las patas de este traspaso no tienen valor, así que su coste no se puede repartir. |
| `E_GROUP_WEIGHT` | Una pata de este traspaso no tiene un valor positivo, así que su coste no se puede repartir. |
| `E_GROUP_UNITS` | Las unidades de las patas de este traspaso no cuadran. |
| `W_GROUP_SEARCH_LIMITED` | Demasiadas combinaciones posibles para un traspaso: compónlo a mano. |
| `W_TRANSFER_GROUP_INVALID` | Un grupo de traspaso ya no cumple sus reglas y se ignora: deshazlo y emparéjalo de nuevo. |
| `E_SCAN_TRUNCATED` | Hay demasiados movimientos en esta ventana para compararlos. Elige una ventana más corta. |
| `E_SCAN_RANGE` | La ventana no es válida: el inicio no puede ser posterior al fin y abarca como máximo 30 años. |
| `E_SETTLEMENT_HAS_MATCHES` | No se puede quitar ni cambiar la cuenta de liquidación: hay cargos del banco ignorados porque ya los cuenta esa cuenta. Deshaz esas correspondencias en Posibles traspasos > Aplicadas y vuelve a intentarlo. |
| `W_MATCH_TRUNCATED` | Hay demasiados movimientos guardados parecidos a las filas de este fichero, así que aquí no se propone ningún traspaso ni cargo interno. Usa Posibles traspasos con una ventana más corta. |
| `W_PRICE_MISMATCH` | Los precios del fichero no se parecen a los que ya tienes en los mismos días: comprueba el instrumento, la divisa y si están ajustados por un desdoblamiento. |
| `W_TRIAL_NO_INSTRUMENT` | El fichero no dice de qué instrumento son los precios. La prueba lo lee; para cargarlo, abre el instrumento. |
| `W_TRIAL_NO_ACCOUNT` | Prueba sin cuenta: el fichero se lee, pero no se compara con tus movimientos, así que no se buscan duplicados. |
| `W_SCAN_TRUNCATED` | Hay demasiados movimientos en esta ventana para compararlos. Elige una ventana más corta. |
| `E_PREVIEW_STALE` | Los datos han cambiado desde la vista previa. Recarga la vista previa y revísala de nuevo. |
| `E_FILE_HASH_MISMATCH` | El fichero no es el que se previsualizó. |
| `E_FILE_REQUIRED` | Elige primero un fichero. |
| `E_FILE_TYPE` | El tipo de fichero no es compatible. |
| `E_FILE_ENCODING` | No se pudo leer la codificación del fichero. |
| `E_PROFILE_CHANGED` | El perfil ha cambiado desde que abriste esta página. Recárgala y vuelve a intentarlo. |
| `E_PROFILE_NO_TYPES` | Este perfil no tiene sección de reglas de tipo, así que no se pueden añadir aquí. Edita el perfil. |
| `E_FILE_PROFILE_TYPE` | El fichero no es del tipo para el que se hizo el perfil. Por ejemplo, el `.xls` de muchos bancos es una página web, y un perfil hecho con el fichero convertido a `.xlsx` no lo lee. Pulsa **Adaptar el perfil a este fichero** para hacer una copia para este tipo, o crea un perfil desde este fichero. |
| `E_PROFILE_ADAPT` | No se pudo adaptar el perfil a este fichero: ninguna tabla tiene la cabecera del perfil. Crea un perfil desde este fichero. |
| `E_FILE_LIMIT` | El fichero es demasiado grande o tiene demasiadas filas o columnas. |
| `E_FILE_READER_KILLED` | No se pudo leer el fichero de forma segura. |
| `E_READER_BUSY` | El lector de ficheros está ocupado. Inténtalo de nuevo en un momento. |
| `E_PROFILE_NOT_FOUND` | El perfil no existe. |
| `E_PROFILE_UNVERIFIED` | El perfil todavía no está verificado. |
| `E_PROFILE_TRIAL_REQUIRED` | Verifica primero el perfil con una vista previa de prueba de tu propio fichero. |
| `E_PROFILE_YAML` | El texto del perfil no es YAML válido. |
| `E_PROFILE_VALUE` | Un valor del perfil no es válido. |
| `E_PROFILE_UNKNOWN_KEY` | El perfil tiene una clave que no existe. |
| `E_PROFILE_INCONSISTENT` | El perfil se contradice. |
| `E_PROFILE_TOO_LARGE` | El perfil es demasiado grande. |
| `E_COLUMN_NOT_FOUND` | Una columna del perfil no está en el fichero. |
| `E_HEADER_NOT_FOUND` | No se encontró en el fichero la fila de cabecera del perfil. |
| `E_SHEET_NOT_FOUND` | La hoja del perfil no está en el fichero. |
| `E_CATALOG_NOT_FOUND` | Ese perfil no está en el catálogo. |
| `E_CATALOG_IO` | No se pudo leer el catálogo. |
| `E_CATALOG_FETCH_BUSY` | Ya se está comprobando el catálogo. Espera a que termine. |
| `E_CATALOG_FETCH_NETWORK` | No se ha podido conectar con GitHub. Revisa la conexión; no ha cambiado nada. |
| `E_CATALOG_FETCH_TIMEOUT` | GitHub ha tardado demasiado. Vuelve a intentarlo más tarde; no ha cambiado nada. |
| `E_CATALOG_FETCH_HTTP` | GitHub no ha entregado el catálogo (error o redirección). No ha cambiado nada. |
| `E_CATALOG_FETCH_TOO_LARGE` | El catálogo publicado es mayor de lo que Caudal admite. No ha cambiado nada. |
| `E_CATALOG_INDEX` | La lista de perfiles publicada no es válida. No ha cambiado nada. |
| `E_CATALOG_CACHE` | No se han podido guardar o borrar los perfiles descargados. Revisa el espacio y los permisos de `/data`. |
| `E_COMMUNITY_MANUAL` | La muestra de este perfil hay que prepararla a mano: su estructura no se puede reproducir con garantías. La pantalla dice por qué. |
| `E_COMMUNITY_CHECKS` | La carpeta generada no supera las comprobaciones del catálogo, así que no hay zip. La pantalla dice cuáles. |
| `E_ACCOUNT_REQUIRED` | Elige la cuenta de este fichero. |
| `E_AS_OF_REQUIRED` | Introduce la fecha de valoración de este fichero. |
| `E_INSTRUMENT_UNRESOLVED` | Resuelve primero los instrumentos del fichero. |
| `E_DISCARD_NOT_ALLOWED` | Esta importación no se puede descartar. |
| `E_TOO_MANY_OVERRIDES` | Demasiados cambios de categoría de una vez. |
| `E_SNAPSHOT_NOT_FOUND` | El corte de posiciones no existe. |
| `E_CHECK_EMPTY` | Escribe al menos una cifra. |
| `E_CHECK_DATE` | La fecha de las cifras no puede ser futura. |
| `E_CHECK_INSTRUMENT` | Ese instrumento no tiene movimientos en esta cuenta. |
| `E_CHECK_CHANGED` | No se ha guardado nada: en esa fecha Caudal no calcula las unidades que muestra la página. Recarga la página o, para una fecha anterior, escribe las cifras. |
| `E_INTEREST_NOT_FOUND` | Ese movimiento no es un interés cuya retención se pueda elegir. Recarga la página. |
| `E_INTEREST_CHARGE` | Ese cargo no puede ser la retención de este interés: debe ser de la misma cuenta y divisa, a 31 días como mucho, no mayor que el interés y sin otro uso. |
| `E_INTEREST_CHARGE_TAKEN` | Ese cargo ya está elegido para otro interés. Quítalo allí primero. |
| `E_TAX_COUNTRY` | Elige antes tu país en los ajustes generales. |
| `E_TAX_BRACKETS` | Pon de 1 a 8 tramos: el primero desde 0 y cada uno mayor que el anterior. |
| `E_TAX_RULES_MAX` | Ya hay 200 reglas de retención. Borra antes una que no necesites. |
| `E_BACKUP_OPEN` | No se ha podido abrir la copia: la contraseña no es correcta o el fichero está dañado. No se ha cambiado nada. Si has perdido la contraseña, haz otra copia en la instalación original. |
| `E_BACKUP_NO_ADMIN` | Con esta copia nadie podría administrar Caudal: no tiene un administrador activo, o su contraseña inicial ha caducado o está a punto. Haz otra copia después de que un administrador haya cambiado su contraseña. |
| `E_BACKUP_NEWER`, `E_BACKUP_NEWER_FORMAT` | La copia es de una versión posterior. Actualiza Caudal y vuelve a intentarlo. |
| `E_BACKUP_NOT_EMPTY` | Aquí ya hay datos. Restaura en una instalación vacía o borra antes los datos en Ajustes. |
| `E_BACKUP_SPACE` | No hay espacio libre suficiente. Hace falta dos veces el tamaño de la base de datos, y cuatro si la copia es de una versión anterior. |
| `E_BACKUP_DATABASE` | No se ha podido hacer la copia: la base de datos está dañada o no es como la crea Caudal. Restaura una copia anterior. |
| `E_BACKUP_BUSY` | Ya hay otra copia o restauración en marcha. Espera a que termine. |
| `E_BACKUP_EXPIRED`, `E_BACKUP_CHUNK` | El fichero no llegó completo o ha pasado una hora. Vuelve a elegirlo. |
| `E_BACKUP_THROTTLED` | Demasiados intentos seguidos. Espera los segundos que dice la pantalla. |
| `E_BACKUP_LARGE` | La copia es demasiado grande. |
| `E_BACKUP_PASSWORD_MATCH` | Las dos contraseñas no coinciden. |
| `E_WIPE_COPIES` | Los datos se han borrado, pero todavía no se ha podido eliminar una copia de la base de datos. Reinicia Caudal (en Home Assistant, reinicia el add-on): lo reintenta en cada arranque y una vez al día. |
| `E_TAX_RULE_NOT_FOUND` | Esa regla ya no existe. Recarga la página. |
| `E_NOTHING_TO_ADJUST` | La cuenta ya está conciliada; no hay nada que ajustar. |
| `E_NOTHING_TO_OPEN` | No hay ninguna posición que abrir. |
| `E_OPENING_EXISTS` | La cuenta ya tiene una posición inicial. |
| `E_OPENING_NOT_MOVABLE` | El saldo inicial de la cuenta no se puede mover: depende de él una conciliación o un traspaso. |
| `E_OPENING_EARLIER_MOVEMENTS` | La cuenta tiene movimientos anteriores a esa fecha, así que no se puede abrir en ella. |
| `E_RECONCILIATION_LOCKED` | Hay otra acción de conciliación en curso. |
| `E_FX_MISSING` | Falta un tipo de cambio para este ajuste. |
| `E_PROVIDER_DISABLED` | El proveedor de precios está desactivado. Actívalo en Ajustes. |
| `E_RATE_LIMIT` | Demasiadas peticiones. Inténtalo de nuevo en unos minutos. |
| `E_RULE_FIELD` | El campo de la regla no es válido. |
| `E_RULE_OP` | El operador de la regla no es válido. |
| `E_RULE_SIGN` | El signo de la regla no es válido. |
| `E_RULE_PRIORITY` | La prioridad de la regla no es válida. |
| `E_RULE_VALUE_TOO_LONG` | El texto de la regla es demasiado largo. |
| `E_RULES_LIMIT` | Hay demasiadas reglas. |
| `E_CATEGORY_ARCHIVED` | La categoría está archivada. |
| `E_PLANNED_CATEGORY` | Una partida necesita una categoría de su mismo tipo. |
| `E_REPORT_EXPORT` | Este informe no se puede exportar así. |
| `E_TEXT_CHARS` | El texto tiene caracteres no permitidos (de control o invisibles que cambian la dirección). Escríbelo de nuevo. |
| `E_EXPORT_TOO_LARGE` | Hay demasiadas filas para exportar (más de 100 000). Acota antes los filtros. |
| `E_EXPORT_BUSY` | Se está preparando otra exportación. Espera unos segundos y vuelve a intentarlo. |
| `E_REPORT_FILTER` | Un filtro del informe no es válido. |
| `E_REPORT_RANGE` | El periodo es demasiado largo para este informe. |
| `E_REPORT_PERIOD` | El periodo del informe no es válido. |
| `E_LINK_RANGE` | Elige un periodo de dos años como máximo. |
| `E_LINK_NOT_ELIGIBLE` | Ese movimiento no se puede enlazar con esa fecha prevista. |
| `E_LINK_STALE` | Los datos han cambiado. Recarga la página y vuelve a intentarlo. |
| `E_PROPOSAL_STALE` | Esta propuesta ha cambiado. Recarga la página y revísala de nuevo. |
| `E_LINK_NOT_FOUND` | El enlace no existe. |
| `E_PROPOSAL_NOT_FOUND` | Esa propuesta ya no está en la lista. |
| `E_PLANNED_DATE` | Las fechas de la partida no son válidas. |
| `E_PLANNED_ACCOUNT` | Elige una cuenta que registre ingresos y gastos. |
| `E_PLANNED_REPLACES` | Elige algo que se repita, del mismo tipo y con la misma frecuencia que la partida: mensual o no. |
| `E_PLANNED_CATEGORY_KIND` | La categoría no corresponde a un ingreso o un gasto, o está archivada. |
| `E_PLANNED_MONTHS` | Elige los meses, incluido el de la primera fecha. |
| `E_PLANNED_RANGE` | El importe esperado debe estar entre el mínimo y el máximo, y solo los importes variables los tienen. |
| `E_PLANNED_AMOUNT` | El importe previsto debe ser mayor que cero. |
| `E_PLANNED_LIMIT` | Hay demasiadas partidas. |
| `E_PLANNED_NOT_FOUND` | La partida no existe. |
| `E_ITEM_HAS_LINKS` | Una partida con movimientos enlazados no puede cambiar entre ingreso y gasto. Deshaz antes sus enlaces. |
| `E_BULK_BUSY` | Ya hay una aplicación masiva en curso. |
| `E_BULK_STALE` | Los movimientos o las reglas han cambiado desde la vista previa. Previsualiza de nuevo. |
| `E_BULK_TIMEOUT` | La aplicación masiva tardó demasiado y no se cambió nada. |
| `E_SUGGESTION_STALE` | La sugerencia ha cambiado. Recarga la página y vuelve a mirar. |
| `E_SUGGESTIONS_OFF` | Las sugerencias de categoría están desactivadas. |
| `E_RULE_VALUE_PERSONAL` | El texto de la regla parece un número personal y no se puede guardar. |
| `E_RULE_VALUE_EMPTY` | El texto de la regla no puede estar vacío. |
| `E_RULE_VALUE_CHARS` | El texto de la regla contiene caracteres no permitidos. |
| `E_PROVIDER_UNKNOWN` | El proveedor de precios no existe. |
| `E_PROVIDER_UNSUPPORTED` | El proveedor no puede buscar este tipo de instrumento. |
| `E_PROVIDER_NO_KEY` | Este proveedor necesita una clave de API. Añádela en Ajustes. |
| `E_PROVIDER_BUDGET` | Se ha agotado el límite diario de peticiones de este proveedor. |
| `E_PROVIDER_AUTH` | El proveedor ha rechazado la clave de API. |
| `E_PROVIDER_NETWORK` | No se pudo contactar con el proveedor. |
| `E_PROVIDER_QUOTA` | Se ha agotado la cuota del proveedor. |
| `E_SOURCE_NOT_RESOLVED` | Busca de nuevo el identificador antes de confirmarlo. |
| `E_SOURCE_CURRENCY` | La divisa de ese identificador difiere de la del instrumento. |
| `E_SYMBOL_INVALID` | El identificador no es válido. |
| `E_PRIORITY_INVALID` | La prioridad debe estar entre 1 y 9. |
| `E_PRIORITY_TAKEN` | Otra fuente ya tiene esa prioridad. |
| `E_REFRESH_TOO_SOON` | Hace un momento se hizo una descarga. Espera cinco minutos. |
| `E_REFRESH_RUNNING` | Ya hay una descarga en curso. |
| `E_PRICE_INVALID` | El precio no es válido. |
| `E_PRICE_NOT_POSITIVE` | El precio debe ser mayor que cero. |
| `E_MONTH_RANGE` | El mes no es válido. |
| `E_BAD_REQUEST` | No se pudo entender la petición. |
| `E_METHOD_NOT_ALLOWED` | Esa acción no está disponible aquí. |
| `E_HTTP` | La petición falló. |
| `E_BODY_TOO_LARGE` | La petición es demasiado grande. |
| `E_BODY_TYPE` | El tipo de petición no está admitido. |
| `E_FILE_TOO_LARGE` | El fichero es demasiado grande. |
| `E_BATCH_TOO_LARGE` | El lote tiene demasiados elementos. |
| `E_BATCH_HAS_ERRORS` | La importación aún tiene filas con errores. Corrígelas o exclúyelas primero. |
| `E_BATCH_EMPTY` | No hay nada que aplicar. |
| `E_CATEGORY_NAME_EXISTS` | Ya existe una categoría con ese nombre. |
| `E_CATEGORY_NAME` | El nombre de la categoría no es válido. |
| `E_CATEGORY_HAS_RULES` | La categoría aún tiene reglas. Muévelas o elimínalas primero. |
| `E_CATEGORY_DEPTH` | Las categorías solo pueden tener dos niveles. |
| `E_CATEGORY_KIND` | El tipo de la categoría no encaja con su categoría superior ni con sus movimientos. |
| `E_CATEGORY_SYSTEM` | Una categoría inicial no se puede mover, y una interna no se puede renombrar. Las de ingresos y gastos sí se pueden renombrar. |
| `E_CATEGORY_PARENT_ARCHIVED` | La categoría superior está archivada. |
| `E_CATEGORY_ID` | La categoría no es válida. |
| `E_CATEGORY_FACTORY_NAME` | Ese es el nombre original de una categoría a la que cambiaste el nombre. Usa esa, o confirma que quieres otra. |
| `E_CATEGORY_SIMILAR` | Ya hay una categoría con un nombre casi igual. Usa esa, o confirma que quieres otra. |
| `E_CATEGORY_IN_USE_BY_CAUDAL` | Caudal usa por dentro esta categoría (intereses, retenciones, préstamos), así que no se puede archivar. Puedes añadirle subcategorías. |
| `E_CATEGORY_INITIAL` | Una categoría inicial no se puede eliminar. Puedes archivarla. |
| `E_CATEGORY_USED` | La categoría tiene movimientos, reglas, partidas previstas o subcategorías, así que no se puede eliminar. Puedes archivarla. |
| `E_PORTFOLIO_NAME` | Ya hay una cartera con ese nombre. Elige otro. |
| `E_PORTFOLIO_POSITION` | No se puede añadir una posición: está en otra cartera, ya no existe o esta cartera está archivada. Recarga la página y vuelve a elegir. |
| `E_PORTFOLIO_SCOPE_LIMIT` | Hay demasiadas posiciones para un solo informe. Elige una cartera, un titular o una entidad. |
| `E_PORTFOLIO_TARGETS` | Los objetivos deben sumar exactamente 100 o quedar todos vacíos. |
| `E_PORTFOLIO_BUY_ACCOUNT` | Elige la cuenta que recibiría el instrumento que aún no tienes. |
| `E_PORTFOLIO_VALUE` | Hay un dato no válido. Revisa el nombre, las fechas, los importes (dos decimales como mucho en una simulación) y los porcentajes. |
| `E_REFERENCE_NAME` | Ya hay una referencia con ese nombre. Elige otro. |
| `E_REFERENCE_PARTS` | Escribe instrumentos con pesos que sumen 100, o bien un tipo anual. |
| `E_CATEGORY_NEEDS_CHILD` | Elige una subcategoría de esta categoría. |
| `E_CATEGORY_NO_CHILDREN` | La categoría aún no tiene subcategorías: crea la primera a mano. |
| `E_COUNTERPARTY_GROUP_NOT_FOUND` | El grupo no existe. Recarga la página. |
| `E_COUNTERPARTY_TOO_MANY` | Un grupo no puede tener más de 200 textos. Haz uno más pequeño. |
| `E_COUNTERPARTY_UNKNOWN` | Alguno de esos textos ya no está. Recarga la página y elige de nuevo. |
| `E_CATEGORIES_LIMIT` | Hay demasiadas categorías. |
| `E_UNKNOWN_CATEGORY` | La categoría no existe. |
| `E_UNKNOWN_ACCOUNT` | La cuenta no existe. |
| `E_RULE_NOT_FOUND` | La regla no existe. |
| `E_RULE_REORDER` | El nuevo orden de las reglas no es válido. |
| `E_RULE_VALUE_NOT_NORMALIZED` | El texto de la regla debe estar en minúsculas y sin espacios sobrantes; las tildes se conservan. |
| `E_RULE_DUPLICATE_ID` | Ya existe una regla con ese identificador. |
| `E_RULE_NO_TEXT` | Este movimiento no tiene texto con el que crear una regla. |
| `E_RULE_ZERO_AMOUNT` | Un movimiento de importe cero no puede sugerir un signo para una regla. |
| `E_MOVEMENT_NOT_FOUND` | El movimiento no existe. |
| `E_DUPLICATE_POSITION` | Esa cuenta ya tiene una posición en este instrumento. |
| `E_PRICE_CONFLICT` | Ya existe un precio distinto para ese instrumento y día. |
| `E_PRICE_INSTRUMENT_REQUIRED` | Este fichero no dice de qué instrumento son los precios. Abre el instrumento y cárgalo desde «Precios antiguos desde un fichero». |
| `E_PRICE_PROFILE_REQUIRED` | Ese perfil no lee precios. Elige un perfil de precios. |
| `E_PRICE_NEW_INSTRUMENT` | Un instrumento nuevo necesita primero sus datos. |
| `E_PROJECTION_MONTHS` | El número de meses no es válido. |
| `E_PROJECTION_RETURN` | La rentabilidad esperada no es válida. |
| `E_PROJECTION_WINDOW` | La ventana de la proyección no es válida. |
| `E_PROJECTION_VALUE` | Un valor de la proyección no es válido. |
| `E_ROLLING_WINDOW` | La ventana del promedio no es válida. |
| `E_BRIDGE_PERIOD` | El periodo del puente no es válido. |
| `E_BRIDGE_SCOPE` | El ámbito del puente no es válido. |
| `E_SERIES_RANGE` | El periodo de la serie está fuera de rango. |
| `E_DATE_RANGE` | La fecha está fuera de rango. |
| `E_RANGE` | Un valor está fuera de rango. |
| `E_SCALE` | Un número tiene demasiados decimales. |
| `E_TEXT` | Un texto es demasiado largo o tiene caracteres no permitidos. |
| `E_HA_USER_NOT_FOUND` | Ese usuario de Home Assistant no se conoce. |
| `E_HA_USER_SEEN` | Ese usuario ya ha abierto Caudal: cámbiale el nivel en la lista. |
| `E_HA_GRANT_EXISTS` | Ese usuario ya tiene un acceso dado por adelantado. |
| `E_HA_GRANTS_LIMIT` | Hay demasiados accesos por adelantado sin usar (100 como mucho). Anula alguno antes. |
| `E_HA_GRANT_NOT_FOUND` | Ese acceso por adelantado ya no existe. Recarga la página. |
| `E_HA_GRANT_KEY` | Escribe el ID de usuario de Home Assistant (32 caracteres) o el nombre de usuario. |
| `E_NAME_FORM` | Escribe el nombre de usuario solo con letras, cifras, espacios y signos de puntuación, sin símbolos, emojis ni caracteres invisibles o de ancho completo, o usa el ID de usuario de 32 caracteres. |
| `E_HA_USERS_LIMIT` | Hay demasiados usuarios de Home Assistant. Inténtalo más tarde. |
| `E_USERS_LIMIT` | Se ha alcanzado el límite de usuarios. |
| `E_LOGIN_BUSY` | El servidor está ocupado. Inténtalo de nuevo en un momento. |
| `E_LOCALE` | El idioma no está admitido. |
| `E_PLANNED_CURRENCY` | La divisa de la partida no es válida. |
| `E_PLANNED_RECURRENCE` | La periodicidad de la partida no es válida. |
| `E_PROVIDER_HTTP` | El proveedor respondió con un error. |
| `E_PROVIDER_TIMEOUT` | El proveedor tardó demasiado en responder. |
| `E_PROVIDER_TOO_LARGE` | La respuesta del proveedor es demasiado grande. |
| `E_PROVIDER_FORMAT` | No se pudo entender la respuesta del proveedor. |
| `E_PROVIDER_NUMBER` | El proveedor devolvió un número no válido. |
| `E_PROVIDER_PRICE` | El proveedor devolvió un precio no válido. |
| `E_PROVIDER_DATE` | El proveedor devolvió una fecha no válida. |
| `E_PROVIDER_CURRENCY` | El proveedor devolvió una divisa inesperada. |
| `E_PROVIDER_SYMBOL` | El identificador no es válido para este proveedor. |
| `E_PROVIDER_PARAM` | Un parámetro para el proveedor no es válido. |
| `E_PROVIDER_NO_KEY_NEEDED` | Este proveedor no usa clave de API. |
| `E_PROVIDER_HOST` | La dirección del proveedor no está permitida. |
| `E_PROVIDER_PATH` | La petición al proveedor no está permitida. |
| `E_PROVIDER_REDIRECT` | El proveedor intentó redirigir la petición. |
| `E_PROVIDER_COOKIE` | La respuesta del proveedor no está permitida. |
| `E_PROVIDER_INTERNAL` | El proveedor falló de forma inesperada. |
| `E_SOURCE_GONE` | Esa fuente de precios ya no existe. |
| `E_KEYS_SAVE` | No se ha podido guardar la clave. Comprueba que hay espacio libre y que `provider_keys.json`, en la carpeta de datos, no es una carpeta. |
| `E_KEYS_INVALID` | Caudal no puede usar el fichero de las claves guardadas. Vuelve a escribir la clave en Ajustes > Proveedores de precios y guárdala. |
| `E_KEYS_MODE` | Caudal no puede usar el fichero de las claves guardadas. Vuelve a escribir la clave en Ajustes > Proveedores de precios y guárdala. |
| `E_KEYS_SYMLINK` | Caudal no puede usar el fichero de las claves guardadas. Vuelve a escribir la clave en Ajustes > Proveedores de precios y guárdala. |
| `E_PROFILE_ENCODING` | El texto del perfil tiene una codificación no válida. |
| `E_ENCODING` | La codificación del fichero no es válida. |
| `E_CSV_FORMAT` | El fichero CSV no es válido. |
| `E_CSV_HEADER` | La cabecera del CSV no es válida. |
| `E_ROW_COLUMNS` | La fila tiene un número de columnas incorrecto. |
| `E_COLUMN_AMBIGUOUS` | Una columna del perfil coincide con más de una columna del fichero. |
| `E_DEBIT_CREDIT_BOTH` | Una fila tiene a la vez cargo y abono. |
| `E_INDICATOR` | El indicador de cargo o abono no es válido. |
| `E_SIGN_MISMATCH` | El signo del importe no coincide con su indicador. |
| `E_UNKNOWN_TYPE` | El tipo de movimiento no se reconoce. |
| `E_INSTRUMENT_AMBIGUOUS` | El instrumento coincide con más de un registro. |
| `E_INSTRUMENT_CURRENCY` | La divisa del instrumento no coincide. |
| `E_SNAPSHOT_LINES` | La valoración no tiene líneas válidas. |
| `E_BALANCE_MISMATCH` | El saldo no coincide con los movimientos. |
| `E_ACCOUNT_MISMATCH` | La cuenta no coincide. |
| `E_CASH_ACCOUNT` | La cuenta de la parte en efectivo no es válida. |
| `E_TRANSFER_ORDER` | Un traspaso está fuera de orden. |
| `E_ASSISTANT_FILE` | No se pudo usar el fichero de muestra. |
| `E_ASSISTANT_ORDER` | Los pasos del asistente están fuera de orden. |
| `E_METADATA_NOT_FOUND` | No se encontraron las celdas de metadatos en el fichero. |
| `E_PP_FORMAT` | El fichero no es una exportación válida de Portfolio Performance. |
| `E_PP_VERSION` | Esa versión de Portfolio Performance no está admitida. |
| `E_PP_AMOUNT` | Un importe del fichero no es válido. |
| `E_PP_DATE` | Una fecha del fichero no es válida. |
| `E_PP_TYPE` | Un tipo de operación del fichero no está admitido. |
| `E_PP_REF` | Una referencia dentro del fichero está rota. |
| `E_PP_SHARES` | Un número de participaciones del fichero no es válido. |
| `E_PP_CROSS_ENTRY` | Un apunte emparejado del fichero está incompleto. |
| `E_PP_DELIVERY_UNDECIDED` | Una entrega del fichero necesita una decisión. |
| `E_MAPPING_ACCOUNT` | Asigna una cuenta de Caudal a cada cuenta del fichero. |
| `E_MAPPING_ACCOUNT_TYPE` | El tipo de una cuenta asignada no encaja. |
| `E_MAPPING_HOLDERS` | Asigna un titular a cada cuenta del fichero. |
| `E_MAPPING_INSTITUTION` | Asigna una entidad a cada cuenta del fichero. |
| `E_MAPPING_SECURITY` | Asigna un instrumento a cada valor del fichero. |
| `E_UNKNOWN` | No se pudo leer la fila. |
| `E_BULK_RANGE` | El rango del cambio masivo no es válido. |
| `W_PLANNED_FX_MISSING` | Algunas partidas están en una divisa sin tipo de cambio y quedan fuera. |
| `E_ASSET_NOT_FOUND` | El bien no existe. |
| `E_ASSET_LIMIT` | Hay demasiados bienes. |
| `E_ASSET_SUBTYPE` | Ese subtipo no corresponde a esta clase de bien. |
| `E_ASSET_MODEL` | El modelo de valoración o sus datos no son válidos para este bien. |
| `E_ASSET_AMOUNT_SCALE` | Los importes de los bienes admiten como mucho dos decimales. |
| `E_ASSET_DATE` | Una fecha del bien no es válida. |
| `E_ASSET_HAS_DEBT` | Este bien todavía tiene deuda. Registra antes la cancelación o desasocia los préstamos. |
| `E_ASSET_HAS_LOANS` | El bien tiene préstamos. Archívalo en lugar de borrarlo. |
| `E_VALUATION_NOT_FOUND` | La valoración no existe. |
| `E_VALUATIONS_LIMIT` | El bien tiene demasiadas valoraciones. |
| `E_SERIES_NOT_FOUND` | La serie de índice no existe. |
| `E_SERIES_LIMIT` | Hay demasiadas series de índice. |
| `E_SERIES_CODE` | El código de la serie no es válido. |
| `E_SERIES_IN_USE` | Un bien usa esta serie. Desactívala en su lugar. |
| `E_INDEX_DATE` | La fecha debe ser el primer día de un mes o trimestre. |
| `E_INDEX_POINTS_LIMIT` | La serie tiene demasiados puntos. |
| `E_INDEX_CSV` | El fichero de índices tiene errores y no se ha importado nada. |
| `E_INDEX_SERIES_GONE` | La fuente ya no publica esta serie. |
| `E_LOAN_NOT_FOUND` | El préstamo no existe. |
| `E_LOAN_LIMIT` | Hay demasiados préstamos. |
| `E_LOAN_AMOUNT_SCALE` | Los importes de los préstamos admiten como mucho dos decimales. |
| `E_LOAN_FIRST_PAYMENT` | El primer pago debe ser posterior a la firma y no más de dos periodos después. |
| `E_LOAN_TERM` | El número de cuotas o el plazo no es válido (como mucho 50 años). |
| `E_LOAN_SYSTEM_PARAMS` | Esos datos no encajan con el sistema de amortización. |
| `E_LOAN_ACCOUNT` | La cuenta de cargo debe llevar saldo y usar la divisa del préstamo. |
| `E_LOAN_RATE_DATE` | Esa fecha no es una revisión ni una cuota del cuadro. |
| `E_LOAN_RATE_RANGE` | El tipo resultante queda fuera del rango de -10 % a 100 %. |
| `E_LOAN_EVENT_DATE` | Las carencias y los cambios de plazo empiezan en la fecha de una cuota. Una amortización tiene que ser posterior a la firma. |
| `E_LOAN_PREPAYMENT_TOO_LITTLE` | El importe no cubre los intereses hasta esa fecha. Escribe uno mayor o elige otra forma de cobrar los intereses. |
| `E_LOAN_PREPAYMENT_TOO_MUCH` | El importe es mayor que lo que se debía al empezar el periodo. El mensaje dice el máximo. |
| `E_LOAN_EVENT_SYSTEM` | Ese evento no es posible con este sistema de amortización. |
| `E_LOAN_DISBURSED_TOO_MUCH` | Las disposiciones suman más que el importe del préstamo. El importe del préstamo es el préstamo entero, incluido lo que se dispone después. |
| `E_LOAN_MONTH_END` | Las cuotas a fin de mes necesitan que la primera cuota sea el último día de su mes. |
| `E_LOAN_DISBURSEMENT_DATE` | Una disposición tiene que ser posterior a la firma, y solo puede haber una por día. La disposición inicial es el importe del préstamo menos las disposiciones posteriores. |
| `E_LOAN_EVENT_CONFLICT` | El evento choca con el plazo, con otro evento o con una cancelación total. Durante una carencia se puede cancelar o reducir la cuota, pero no el plazo. |
| `E_LOAN_ENTRIES_LIMIT` | El préstamo tiene demasiadas revisiones o eventos. |
| `E_LOAN_NEGATIVE_AMORTIZATION` | Con estas condiciones la cuota no cubriría los intereses. |
| `E_LOAN_ASSET_SHARES` | Da a todos los bienes un porcentaje que sume 100, o a ninguno. |
| `E_LOAN_HAS_LINKS` | El préstamo tiene cuotas enlazadas. Deshazlas o archiva el préstamo. |
| `E_LOAN_COST_NOT_FOUND` | El gasto no existe. |
| `E_LOAN_COST_DETAIL` | Escribe en el detalle qué gasto es. |
| `E_LOAN_COST_LIMIT` | El préstamo ya tiene 100 gastos. Elimina antes uno que no necesites. |
| `E_LOAN_COST_HAS_MOVEMENTS` | Este gasto está vinculado con sus cargos. Deshaz antes el vínculo para apuntarlo como descontado de una disposición. |
| `E_LOAN_EVENT_HAS_COSTS` | Esta disposición tiene gastos descontados. Cambia o elimina antes esos gastos. |
| `E_LOAN_LINK_NOT_FOUND` | El enlace no existe. |
| `E_LOAN_LINK_STALE` | Los datos han cambiado. Recarga y revisa la propuesta. |
| `E_LOAN_LINK_NOT_ELIGIBLE` | Ese movimiento no se puede enlazar aquí. |
| `E_LOAN_LINK_SHORT` | Los cargos no cubren el capital y la comisión de la amortización. Marca los que faltan. |
| `E_LOAN_LINK_OVER` | Los movimientos suman más que la disposición. Desmarca los que no son de ella. |
| `E_LOAN_LINK_CONFLICT` | El cambio deja cuotas enlazadas que ya no encajan. Deshaz antes esos enlaces. |
| `E_LOAN_LINK_RANGE` | El periodo de los enlaces no es válido (como mucho 731 días). |
| `E_MOVEMENT_HAS_LOAN_LINK` | Este movimiento está enlazado con una cuota de préstamo. Deshaz el enlace para cambiar su importe, divisa, cuenta o tipo. |
| `E_MOVEMENT_HAS_DEPOSIT` | Este movimiento abre o cierra un depósito. Deshaz el depósito para cambiar su importe, fecha, divisa, cuenta o tipo. |
| `E_ADVANCE_NOT_FOUND` | El anticipo no existe. |
| `E_ADVANCE_MOVEMENT` | Este movimiento no puede estar en un anticipo a justificar: es un traspaso, una operación de valores, parte de un préstamo o de un depósito, está enlazado a una partida, es de otra divisa o ya está en otro anticipo. |
| `E_ADVANCE_CLOSED` | El anticipo está cerrado. Reábrelo para cambiarlo. |
| `E_ADVANCE_STALE` | Lo pendiente ha cambiado. Recarga la página y vuelve a cerrarlo. |
| `E_ADVANCE_OWN` | La parte propia no puede ser mayor que el importe del movimiento. |
| `E_BUDGET_ONE_OFF_LIMIT` | Hay demasiadas partidas de un solo mes. Quita una que ya no necesites. |
| `E_BUDGET_ONE_OFF_NAME` | Escribe un nombre de hasta 60 caracteres. |
| `E_BUDGET_ONE_OFF_MOVEMENT` | Uno de esos gastos ya está en otra partida o ha dejado de contar como gasto. Recarga la página y vuelve a elegir. |
| `E_BUDGET_CATEGORY` | Esa categoría no admite este importe. Recarga la página y vuelve a probar. |
| `E_BUDGET_SPECIAL_NOT_FOUND` | Esa pregunta ya no está pendiente. Recarga la página. |
| `E_RECURRING_NOT_FOUND` | Ese gasto recurrente ya no está en la lista. Recarga la página. |
| `E_OBSERVATION_NOT_FOUND` | Esa observación ya no está. Recarga la página. |
| `E_DEPOSIT_TAKEN` | Ese movimiento ya pertenece a otro depósito o a una cuota de préstamo. |
| `E_DEPOSIT_NOT_ELIGIBLE` | Ese movimiento no puede formar parte de este depósito: el depósito se abre con una retirada de una cuenta corriente o de ahorro y se cierra con un ingreso posterior de la misma cuenta, de al menos el principal. |
| `E_DEPOSIT_DATES` | El vencimiento debe ser posterior a la apertura. Indica los meses o la fecha de vencimiento. |
| `E_DEPOSIT_RENEWAL` | Ese depósito no puede ser el que este renueva: debe ser un depósito anterior de la misma cuenta que ningún otro renueve. |
| `E_DEPOSIT_NOT_FOUND` | El depósito ya no existe. Recarga la página. |
| `E_HOLDER_SHARES` | Los porcentajes de los titulares deben sumar 100. |
| `W_ASSET_NO_VALUE` | No hay valor para esta fecha: añade una valoración o un precio de adquisición. |
| `W_INDEX_MISSING` | El índice no tiene punto para esta fecha; se mantiene el último valor conocido. |
| `W_ASSET_DEBT_OVER_VALUE` | La deuda supera el valor estimado. |
| `W_LOAN_COSTS_CHARGED` | La disposición inicial ya no existe, porque las que has registrado suman todo el préstamo. Los gastos que se descontaban de ella han pasado a «con un cargo aparte». |
| `W_LOAN_REVIEW_MISSING` | Ha pasado una revisión de tipo sin el valor del índice; se mantiene el tipo anterior. |
| `W_LOAN_TERM_NOT_REDUCED` | No se pudo reducir el plazo, así que se ha recalculado la cuota. |
| `W_LOAN_PAYMENT_DIFFERS` | El cargo difiere de la cuota prevista. |
| `W_LOAN_LINK_TRUNCATED` | Hay demasiados movimientos para proponer enlaces. Elige un periodo más corto. |
| `W_LOAN_PLANNED_DUPLICATE` | En la previsión, una cuota aparece dos veces: la añade el préstamo y también una de tus partidas. Tus saldos y gastos reales no cambian. |
| `W_LOAN_REVIEW_SOON` | Se acerca una revisión de tipo. |
| `E_CSV` | No se pudo leer el fichero CSV. |
| `E_CSV_COLUMNS` | Las columnas del fichero CSV no son las esperadas. |
| `E_INDEX_POINT_NOT_FOUND` | La serie no tiene ningún punto en esa fecha. |
| `E_LOAN_SPLIT` | El reparto de una cuota enlazada no suma su importe. |
| `E_VALUE` | Un valor del fichero no es válido. |
