# Copias de seguridad y restauración

Hay dos formas de guardar una copia de Caudal:

- **La copia cifrada desde la pantalla**, en un solo fichero con contraseña. Sirve para pasar a otra instalación o
  para tener una copia aparte. Está en **Sistema > Copia y restauración**.
- **La copia de la carpeta `/data`**, donde viven todos tus datos: la hace Home Assistant, o tú en Docker. Sirve para
  volver atrás en el mismo equipo.

Restaurar desde el fichero de exportación no está disponible.

## Copia cifrada desde la pantalla

Solo la hacen y la restauran los administradores.

### Hacer la copia

1. Abre **Sistema > Copia y restauración**.
2. Escribe dos veces una contraseña de 12 caracteres como mínimo. **Apúntala**: Caudal no la guarda y sin ella nadie
   puede abrir la copia.
3. Deja marcadas las claves de los proveedores de precios si quieres que vayan dentro. Si su fichero está dañado, la
   copia se hace sin ellas y la pantalla lo dice.
4. En Home Assistant, escribe `confirmar`. En Docker, Caudal puede pedirte otra vez la contraseña con la que entras.
5. Pulsa **Crear copia** y después **Descargar**. Guárdala fuera de ese equipo. Caudal borra su copia dentro de una hora.

Lleva todos los datos, usuarios y ajustes. No lleva las sesiones abiertas, las importaciones a medio revisar, los
nombres de host permitidos, los certificados de `tls/` ni las opciones del complemento.

![Hacer una copia cifrada](img/backup/01-crear.png)

### Restaurarla

Solo se puede en una instalación **vacía**: sin nada de lo que borra **Ajustes > Eliminar todos los datos financieros**
(cuentas, movimientos, entidades, titulares, perfiles de importación, presupuesto, gastos previstos, carteras, bienes, préstamos...).
Tras ese borrado siempre está vacía. Los usuarios, los ajustes y las categorías no impiden restaurar: se sustituyen por
los de la copia, y la pantalla lo dice antes.

1. En la instalación nueva, abre **Sistema > Copia y restauración > Restaurar una copia**.
2. Elige el fichero, escribe la contraseña de la copia y pulsa **Comprobar la copia**. Todavía no se cambia nada.
3. Revisa lo que hay dentro y quién administrará Caudal. En Home Assistant, di si seguirás usando la instalación de la
   que viene: si usas las dos, esta tendrá sus propios sensores.
4. Escribe `RESTAURAR` y confirma. En Docker, Caudal puede pedirte otra vez la contraseña con la que entras. Caudal cambia todo de una vez y se reinicia.
5. En Docker, entra de nuevo con un usuario de la copia. Comprueba las cifras en **Resumen**.

Una copia de una versión anterior se pone al día sola. Una de una versión posterior no se abre: actualiza antes Caudal.
Si se va la luz a medias, al arrancar termina el cambio. Si la instalación restaurada no arranca, vuelve la que había. Si se
para sola al arrancar, por ejemplo por falta de memoria, eso ocurre después de tres intentos: en Docker con reinicio
automático no tienes que hacer nada; si no, vuelve a arrancarla.

Una copia de Home Assistant llevada a Docker no tiene usuarios con contraseña: se quedan los de Docker. Al revés, los
usuarios con contraseña de la copia no se usan en Home Assistant: cada uno entra con su usuario de Home Assistant, y quien
restaura sigue siendo administrador.

Si has perdido la contraseña de la copia, haz otra en la instalación original.

## Copia de la carpeta `/data`

> **Aviso: esta copia contiene tus datos y tus claves sin cifrar.** La base de datos (`caudal.db`) y las claves
> (`pepper.key`, `secret.key`, `provider_keys.json` y la clave del certificado en `tls/`) se guardan tal cual, sin
> cifrar. Quien tenga una copia puede leer tus cifras y, con `pepper.key`, probar contraseñas sin conexión. Por
> tanto:
>
> - Guarda **siempre cifradas** las copias: una copia de seguridad cifrada, o un disco o volumen cifrado.
> - Carpetas con permisos `0700` y ficheros con `0600`.
> - No sincronices las copias con una carpeta en la nube, salvo que esté cifrada de extremo a extremo.
> - En Home Assistant, usa **copias cifradas** (pon una contraseña en la configuración de copias).

## Qué contiene `/data`

| Fichero | Para qué sirve | Si lo pierdes |
| --- | --- | --- |
| `caudal.db` | Toda la base de datos: movimientos, cuentas, precios, categorías, auditoría. | Pierdes tus datos. Restaura una copia. |
| `pepper.key` | Clave que forma parte de cada verificación de contraseña. | **Todas las contraseñas dejan de valer.** Si falta, Caudal crea una nueva al arrancar, pero ninguna contraseña existente le corresponde: hay que restablecer todas (ver [Usuarios y niveles](02-users-and-levels.md#recuperar-el-acceso)). Guárdala con la base de datos. |
| `secret.key` | Clave que firma los tokens de los formularios (CSRF). | Los formularios enviados antes de la pérdida se rechazan: envíalos de nuevo. Caudal crea una nueva al arrancar. No se pierde nada más. |
| `provider_keys.json` | Claves de API de los proveedores de precios, si las has puesto. | Las vuelves a introducir. |
| `tls/` | Certificados de los modos `cert` y `self-signed`. | `self-signed` crea otros al arrancar si faltan los dos ficheros. `cert` **no**: sin `cert.pem` y `key.pem` no arranca (`E_TLS_MISSING`), así que repón tus ficheros desde la copia. |
| `install_id` | Identificador de tus sensores MQTT. | Los sensores aparecen como nuevos en Home Assistant. |

La carpeta `tmp/` es temporal: no hace falta copiarla y las copias de Home Assistant la excluyen.

La **exportación** de datos (Sistema > Exportar: un zip con un CSV por tabla y un JSON completo, y los perfiles en YAML) sirve para llevarte la información a otra herramienta.
No es una copia restaurable.

## Add-on de Home Assistant

> **Las copias hechas con 1.0.0rc1 o anteriores no contienen la base de datos**, ni la viva ni una instantánea: la
> configuración de esas versiones dejaba fuera todos los ficheros con ese nombre. Lo que había en la base de datos no
> se puede recuperar de ellas. **No restaures ninguna**: Home Assistant vacía `/data` y vuelve a poner aquella versión
> (la copia de un add-on local lleva su imagen ya construida), que arranca sin datos. Actualiza el add-on y haz una
> copia nueva.

Las copias de Home Assistant incluyen Caudal. Para cada copia, Home Assistant **para el add-on unos instantes**,
copia `/data` entero (menos `tmp/`) y lo vuelve a arrancar. Si el add-on estaba parado, la copia también está
completa y sigue parado.

### Hacer una copia

1. **Ajustes > Sistema > Copias de seguridad** y crea una copia que incluya el add-on **Caudal**.
2. Pon contraseña a las copias (ver el aviso de arriba) y guarda la clave de cifrado fuera de esa máquina.
3. Descarga de vez en cuando una copia y guárdala en otro equipo.

### Restaurar

1. Apunta antes las cifras de **Resumen**, si todavía puedes abrir Caudal.
2. **Ajustes > Sistema > Copias de seguridad**, elige la copia y restaura solo el add-on **Caudal**. Todo lo que
   haya en `/data` se sustituye por lo de la copia: lo que hayas guardado después de ella se pierde.
3. Al arrancar, Caudal comprueba la integridad de la base de datos y, si la copia es de una versión anterior, la
   actualiza.
4. Comprueba las cifras en **Resumen** y en **Conciliación**, y mira que el registro no muestre ningún código `E_`.

Los usuarios, los niveles, los ajustes, las claves de los proveedores y los sensores MQTT vuelven con la copia. Si la
base de datos restaurada no pasa la comprobación, el add-on no arranca y el registro muestra `E_DB_INTEGRITY` (o
`E_DB_CORRUPT`): restaura una copia anterior.

## Docker independiente

El ejemplo de compose guarda `/data` en el volumen `caudal-data`. Con el nombre de proyecto `caudal`, el volumen
se llama `caudal_caudal-data`. Dos formas de hacer la copia.

### Copia en frío

La más sencilla: para el servicio, copia el volumen y arráncalo de nuevo.

```
docker compose stop caudal
docker run --rm -v caudal_caudal-data:/data:ro -v "$PWD":/backup alpine \
    tar czf /backup/caudal-data.tar.gz -C /data .
docker compose start caudal
```

El ejemplo usa la imagen `alpine` solo para copiar el volumen; fija su versión con un *digest* si lo haces en
serio. El fichero comprimido no va cifrado: cífralo antes de guardarlo (ver el aviso de arriba).

Para restaurar ese fichero (**borra el volumen actual**; si lo quieres conservar, cópialo antes):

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

### Copia en caliente con dbtool

Con Caudal en marcha, `dbtool` escribe una instantánea coherente de la base de datos, aunque la aplicación esté
escribiendo:

```
docker compose exec caudal python /opt/caudal/dbtool.py snapshot
mkdir -p copia
docker compose cp caudal:/data/snapshot/caudal.db ./copia/caudal.db
docker compose cp caudal:/data/secret.key ./copia/
docker compose cp caudal:/data/pepper.key ./copia/
docker compose exec caudal python /opt/caudal/dbtool.py cleanup
```

Copia también `provider_keys.json`, `install_id` y la carpeta `tls/` si existen. La instantánea **no** contiene las
claves: sin `pepper.key` la base de datos no sirve para verificar contraseñas. Guarda la carpeta `copia/` cifrada
y con permisos `0700`, como indica el aviso.

### Restaurar en Docker

El contenedor independiente **no** restaura la instantánea por sí mismo (hay que ejecutar `dbtool.py restore`).

Una copia devuelve las sesiones y las contraseñas tal como estaban al hacerla: quien tenía la sesión abierta entonces
la sigue teniendo (si no ha caducado). Si restauras porque sospechas de un acceso ajeno, cierra todas las sesiones con
`docker compose exec caudal python -m app.cli revoke-sessions` y cambia las contraseñas.

Hay dos
formas de restaurar; las dos necesitan el contenedor parado o un volumen nuevo y vacío.

**Forma 1: en un volumen nuevo y vacío (`dbtool.py restore`).** Úsala para una instalación limpia. La
restauración solo actúa si el volumen **no** tiene `caudal.db`: si existe, el comando no hace nada.

```
docker volume create caudal_caudal-data
docker run --rm -v caudal_caudal-data:/data -v "$PWD/copia":/copia alpine sh -c '
    mkdir -p /data/snapshot &&
    cp /copia/caudal.db /data/snapshot/caudal.db &&
    cp /copia/pepper.key /copia/secret.key /data/ &&
    chown -R 10001:10001 /data &&
    chmod 700 /data/snapshot &&
    chmod 600 /data/snapshot/caudal.db /data/pepper.key /data/secret.key'
docker run --rm -v caudal_caudal-data:/data caudal:dev python /opt/caudal/dbtool.py restore
docker compose up -d caudal
```

El comando `restore` comprueba la instantánea, la pone como `caudal.db` y borra la carpeta de la instantánea. Al
terminar escribe `I_RESTORED`: es información, no un error. Usa la imagen que ejecutas en lugar de `caudal:dev`.
Copia también `provider_keys.json` y `tls/` a `/data`, si los tienes.

**Forma 2: sobre la base de datos actual (manual).** Esto **sustituye la base de datos actual**: si la quieres
conservar, haz antes una copia de ella.

```
docker compose stop caudal
docker run --rm -v caudal_caudal-data:/data -v "$PWD/copia":/copia alpine sh -c '
    rm -f /data/caudal.db-wal /data/caudal.db-shm &&
    cp /copia/caudal.db /data/caudal.db &&
    cp /copia/secret.key /copia/pepper.key /data/ &&
    chown 10001:10001 /data/caudal.db /data/secret.key /data/pepper.key &&
    chmod 600 /data/caudal.db /data/secret.key /data/pepper.key'
docker compose start caudal
```

Si tenías `provider_keys.json` o `tls/`, cópialos también a `/data`. Después, mira el registro: no debe aparecer
ningún código `E_` (los códigos están en [Solución de problemas](16-troubleshooting.md#códigos-de-arranque)).
Comprueba en **Resumen** que las cifras coinciden con las que tenías.

## La copia automática antes de actualizar

Cuando una versión nueva tiene que cambiar la base de datos, Caudal escribe antes una copia completa en
`/data/pre-migration/caudal-<versión del esquema>.db` (guarda solo la última) y la comprueba. Si la actualización de
la base de datos falla, **la vuelve a poner él solo** y no arranca: el registro muestra `I_PREMIGRATION_RESTORED` y
`E_DB_MIGRATION`. Tus datos quedan como antes; vuelve a la versión anterior o espera una corregida. Si no hay sitio
para la copia (hace falta algo más de lo que ocupa la base de datos, `E_PREMIGRATION_SPACE`) o no puede escribirla
(`E_PREMIGRATION_COPY`), no toca la base de datos.

Esta copia contiene sin cifrar todos tus datos de ese momento, **también lo que borres después**. Por eso:

- se borra sola 30 días después del primer arranque correcto de la versión nueva;
- **no entra en las copias de Home Assistant** (en Docker, decide tú si la incluyes en las tuyas);
- el borrado total de datos la elimina, junto con la instantánea `snapshot/` de Docker.

No sustituye a tus copias: está en el mismo disco.

El borrado total (**Ajustes > Borrar todos los datos financieros**) elimina los datos financieros; los usuarios, los
ajustes (incluidas las categorías y las reglas de retención de un país) y la auditoría se conservan.

### Volver atrás a mano

Para volver a la versión anterior de Caudal con la base de datos de antes (pierdes lo que hayas guardado después):

En **Docker**:

```
docker compose stop caudal
docker run --rm -v caudal_caudal-data:/data alpine sh -c '
    ls /data/pre-migration &&
    rm -f /data/caudal.db-wal /data/caudal.db-shm &&
    cp /data/pre-migration/caudal-0019.db /data/caudal.db &&
    chown 10001:10001 /data/caudal.db &&
    chmod 600 /data/caudal.db'
```

Sustituye `0019` por el fichero que muestre la lista, pon en `compose.yaml` la imagen anterior y arranca. Si arrancas
con la versión nueva, volverá a actualizar la copia.

En el **add-on**, `/data` solo es accesible con acceso de administrador al sistema anfitrión: no se puede hacer desde
la interfaz. Para volver atrás, restaura una copia de seguridad de Home Assistant hecha con la versión anterior que
contenga la base de datos.

Con la copia anterior (o al restaurar una copia de seguridad antigua) **vuelven también los usuarios, las
contraseñas, los niveles y los permisos de entonces**: un usuario que eliminaste vuelve a existir. Después de volver
atrás, revisa **Usuarios y niveles** y cambia las contraseñas.

## Si faltan las claves

Si hay una base de datos con usuarios (o claves de proveedores) pero falta `secret.key` o `pepper.key`, Caudal **no
arranca** (`E_KEYS_MISSING`): crear claves nuevas sin avisar dejaría sin efecto todas las contraseñas. Restaura las
claves desde la copia de donde salió la base de datos. Si no las tienes y quieres seguir con claves nuevas:

Una clave que está pero no es la que se usó con la base de datos (por ejemplo, copiada de otra instalación) también
impide el arranque (`E_KEYS_MISMATCH`). Caudal guarda en la base un valor de comprobación de cada clave, nunca la
clave; el primer arranque tras actualizar solo lo anota. La salida es la misma: restaurar las claves correctas o
aceptar las nuevas.

- En Home Assistant, activa la opción **Aceptar claves nuevas** del add-on, arranca y vuelve a desactivarla.
- En Docker, arranca una vez con la variable `CAUDAL_ACCEPT_NEW_KEYS=true` y quítala después.

Con claves nuevas las contraseñas anteriores dejan de valer (restablécelas con la
[línea de comandos](02-users-and-levels.md)), Caudal cierra todas las sesiones (queda en la auditoría y en el registro, `W_SESSIONS_REVOKED`) y las propuestas y reglas basadas en la
contraparte que dependen de la clave anterior pueden no reconocerse.

## Si falta la base de datos

Si `/data` tiene las claves (`secret.key`, `pepper.key`) o una instantánea `snapshot/caudal.db`, pero no `caudal.db`,
Caudal **no arranca** (`E_DB_MISSING`) en lugar de empezar vacío sin avisar. Pasa, por ejemplo, si en Docker copias
`snapshot/caudal.db` y no ejecutas `dbtool.py restore`. También se para con este código si `caudal.db` es una carpeta
o si no se puede leer `snapshot/` (revisa su propietario).

Una instantánea nunca se pone sola en el sitio de la base de datos (puede ser antigua): solo `dbtool.py restore`, a
propósito. El add-on borra la carpeta `snapshot/` que quedara de 1.0.0rc1 en cuanto arranca bien con su base de datos,
y no la incluye en sus copias.

- Para recuperar tus datos, restaura una copia que sí contenga la base de datos.
- Para **empezar de cero a propósito**: en Home Assistant, desinstala el add-on e instálalo de nuevo (borra `/data`);
  en Docker, borra el volumen (`docker compose down` y `docker volume rm caudal_caudal-data`).

## Comprobar que tu copia sirve

Una copia que no has probado no es una copia. Cada cierto tiempo:

1. Restaura la copia en una instalación de prueba (otro volumen u otra carpeta).
2. Comprueba que arranca sin errores y que el **Resumen** muestra las mismas cifras que la original.

Si la copia no pasa la prueba, usa la anterior.
