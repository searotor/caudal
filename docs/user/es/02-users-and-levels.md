# Usuarios y niveles

Caudal tiene tres niveles de acceso. El nivel decide qué pantallas ves y si puedes cambiar algo.
En el add-on, los usuarios son los de Home Assistant; en Docker, los creas tú dentro de Caudal.

## Niveles de acceso

| Nivel | Puede ver | Puede cambiar | Qué ve al entrar |
| --- | --- | --- | --- |
| `admin` | Todas las pantallas, incluidas las de usuarios, auditoría y exportación. | Todo: importar, editar, configurar perfiles, precios, categorías, niveles y usuarios. | El resumen y el resto de la aplicación. |
| `viewer` | Todas las pantallas de datos: patrimonio, cuentas, carteras, movimientos, ingresos y gastos, conciliación, precios. | Nada. Cualquier envío de formulario recibe un 403. | El resumen y las pantallas de datos. |
| `guest` | Solo la portada, sin cifras, nombres ni fechas de actividad. | Nada. | La portada con un mensaje: «No tienes permisos para ver datos. Pide acceso a un administrador.» |

Un usuario sin permiso no recibe pistas: la respuesta es la misma exista o no la pantalla.

## Modo add-on (Home Assistant)

### Administradores iniciales

La opción `admins` del add-on es la lista de nombres de usuario de Home Assistant que serán
`admin` de Caudal. Solo los administradores de Home Assistant pueden editarla.
Un nombre de la lista puede llevar letras, cifras, espacios y signos de puntuación (como `.`, `-`,
`_` o `@`), pero no símbolos (como `+`), emojis ni caracteres invisibles. Una entrada así no hace
administrador a nadie: el add-on arranca, la ignora y la anota en su registro y en la auditoría por su
posición en la lista (`role.admin_name_refused`). Quien ya era administrador con esa entrada antes de
una actualización lo sigue siendo. Los mismos caracteres valen para dar acceso por adelantado con el
nombre de usuario (`E_NAME_FORM`).

- Cada nombre queda ligado al identificador interno de Home Assistant del primer usuario que lo
  presenta. Si ese usuario cambia de nombre, no pierde el nivel; si otro usuario empieza a usar el
  mismo nombre, no recibe `admin` y aparece un aviso.
- Los administradores de la opción son `admin` fijos: Caudal no los puede degradar. Para quitarles
  el nivel, edita la opción del add-on y reinicia.
- Si la opción está vacía, **nadie es administrador**: todos ven la portada con el aviso «Caudal no
  tiene administradores…». Rellena al menos un nombre y reinicia el add-on.

### Usuarios de Home Assistant

Todo usuario de Home Assistant puede abrir el panel. Su primer acceso crea una fila en la pantalla
**Usuarios de Home Assistant** con nivel `guest`. Un usuario que nunca ha abierto Caudal no aparece en esa lista
hasta que lo hace.

Para cambiar un nivel, un `admin` abre **Usuarios de Home Assistant** y elige `admin`, `viewer` o `guest`. El
cambio exige escribir la palabra de confirmación (`confirmar`, o `confirm` en inglés). Las reglas son:

- Nadie cambia su propio nivel.
- Un administrador de la opción `admins` no se puede degradar desde Caudal.
- No se puede dejar la instalación sin ningún `admin`.
- Cada cambio queda en la auditoría (ids y niveles, nunca nombres).

### Dar acceso por adelantado

Para que alguien que nunca ha abierto Caudal entre ya con nivel `viewer`, en **Usuarios de Home
Assistant > Dar acceso por adelantado** escribe su ID de usuario de Home Assistant o su nombre de
usuario. El ID es más seguro, porque el nombre se puede cambiar: lo ves en Home Assistant, en
**Ajustes > Personas > Usuarios**, en la ficha del usuario (con el modo avanzado activado). Con el nombre,
el acceso es para el primer usuario que entre con él.

- Se aplica en su primer acceso y después desaparece de la lista de accesos pendientes. Antes de que
  entre, lo puedes **Anular**.
- Solo se da `viewer`. El nivel `admin` nunca se da por adelantado: dáselo desde la lista cuando ya
  haya entrado. Un acceso por adelantado sin usar no cuenta como administrador.
- No sirve para quien ya ha entrado (`E_HA_USER_SEEN`) ni para los nombres de la opción `admins`
  (`E_ADMIN_FIXED`). Como mucho hay 100 pendientes a la vez.

### Revocar el acceso

En la lista, **Revocar acceso** devuelve a un usuario al nivel `guest`, que solo ve la portada. Pide
la palabra de confirmación y surte efecto en su siguiente página, porque el nivel se lee en cada
petición. Siguen las mismas reglas: nadie se revoca a sí mismo y siempre queda al menos un `admin`.
Si dos administradores se revocan a la vez, los cambios se aplican uno detrás de otro y el segundo
se rechaza (`E_FORBIDDEN`), porque su autor ya no es administrador.

Un administrador de la opción `admins` no se puede revocar desde Caudal. Para quitarlo, da antes el
nivel `admin` a otra persona en la lista; después, en Home Assistant, abre **Ajustes >
Aplicaciones > Caudal > Configuración**, borra su nombre de `admins`, guarda y reinicia el
complemento.

## Modo independiente (Docker)

### Primer administrador

El primer usuario se crea en `/setup` con el token de primer arranque y es `admin`
(ver [Instalación](01-installation.md#primer-arranque)).

### Crear y gestionar usuarios

Solo un `admin` entra en **Usuarios**:

- **Alta**: indicas el nombre de usuario y el nivel (por defecto `guest`). Caudal genera una
  contraseña inicial aleatoria que se muestra una vez. Caduca a las 72 horas y hay que cambiarla en el
  primer acceso.
- **Nivel**: cambia entre `admin`, `viewer` y `guest`, con las mismas reglas que en el add-on
  (nadie cambia su propio nivel; siempre queda al menos un `admin`).
- **Restablecer contraseña**: genera una contraseña inicial nueva, obliga a cambiarla y cierra las
  demás sesiones de ese usuario.
- **Desactivar**: el usuario no puede entrar; sus sesiones se cierran.
- **Sesiones**: ver y cerrar las sesiones activas de cada usuario.

Las acciones sensibles piden que confirmes tu contraseña (reautenticación, válida 5 minutos).

### Contraseñas

- Entre 12 y 128 caracteres. No hay reglas de mayúsculas, números o símbolos: una frase larga es
  mejor que una contraseña corta con símbolos.
- Caudal rechaza contraseñas muy comunes, con caracteres repetidos o en secuencia, y las que
  contienen tu nombre de usuario.
- Puedes pegar la contraseña y mostrarla u ocultarla. Un indicador de fortaleza se calcula en tu
  navegador; no se envía nada.
- Cambiar la contraseña cierra tus otras sesiones.

### Sesiones e intentos fallidos

- Una sesión caduca tras **30 minutos sin actividad** y, en cualquier caso, a las **12 horas**.
  **Mis sesiones** muestra tus sesiones activas (navegador, inicio y última actividad) y permite
  cerrar las demás.
- Tras un fallo de acceso, Caudal espera un tiempo que crece con cada intento fallido (por cuenta e
  IP, y por cuenta). La espera máxima es de 15 minutos. Nunca bloquea una cuenta de forma permanente:
  pasado el tiempo puedes volver a intentarlo.
- Con demasiados intentos verás «Demasiados intentos. Espera unos minutos e inténtalo de nuevo».

### Recuperar el acceso

Si olvidas la contraseña del único administrador, restablécela desde dentro del contenedor. Averigua el
nombre del contenedor con `docker compose ps` (por defecto `caudal-caudal-1`) y ejecuta:

```
docker exec <contenedor> /opt/caudal/drop.sh python -m app.cli reset-password <usuario>
```

El comando tiene que ejecutarse como el usuario de Caudal, no como root: el contenedor ya se ejecuta con ese
usuario, y el comando se niega a ejecutarse como root. Para un usuario **desactivado**, el restablecimiento se
rechaza salvo que añadas `--enable` al final del comando, que además vuelve a activar la cuenta.

El comando escribe una contraseña temporal aleatoria (una sola vez, válida 72 horas) que hay que cambiar en el
primer acceso, y cierra las sesiones de ese usuario. Para cerrar todas las sesiones:

```
docker exec <contenedor> /opt/caudal/drop.sh python -m app.cli revoke-sessions
```

Más detalle en `docs/OPERATIONS.md`.

En el modo Home Assistant no hay contraseñas locales: el acceso lo decide el inicio de sesión de Home Assistant.
Para recuperar el nivel de administrador allí, un administrador de Home Assistant añade tu nombre de usuario a la
opción `admins` y reinicia el add-on.

Importante: la clave `pepper.key`, que está en `/data`, forma parte de cada verificación de contraseña. Caudal no
la recupera: si se pierde, todas las contraseñas dejan de valer y hay que restablecerlas con el comando de
arriba. Guárdala siempre junto a la copia de tus datos (ver [Copias de seguridad](13-backup-restore.md)).

## Sin segundo factor

Caudal no tiene segundo factor de autenticación. En Home Assistant, el acceso lo protege el inicio
de sesión de Home Assistant. En modo independiente, protege tu contraseña el límite de intentos y
el acceso solo desde la red que tú configuras.
