# Instalación

Caudal se puede instalar de dos formas:

- Como **add-on de Home Assistant**. El panel aparece en la barra lateral y se abre por Ingress.
- Como **imagen Docker independiente**, con sus propios usuarios, en tu equipo o en tu servidor.

Las dos formas tienen los mismos datos, las mismas pantallas y los mismos niveles de acceso. Lo que
cambia es quién gestiona los usuarios y cómo llegas a la aplicación. Elige una y sigue su apartado.

> **Distribución.** Caudal 1.0 está publicado. Añade el repositorio `https://github.com/searotor/caudal` a Home
> Assistant para el add-on, o descarga la imagen Docker `ghcr.io/searotor/caudal`.

## Requisitos

- **Add-on**: Home Assistant Core 2026.7.0 o posterior en Home Assistant OS o Supervised, con arquitectura `amd64` o `aarch64`. Para
  instalar desde una copia del repositorio (ver la alternativa de la opción A), también acceso a la carpeta
  `/addons` (con el add-on Samba o el add-on SSH).
- **Docker**: Docker Engine con Docker Compose v2 y un navegador moderno. Para construir la imagen local,
  también el repositorio de Caudal.
- Un equipo con `git` y `uv` si vas a generar la carpeta del add-on (ver la alternativa de la opción A).
- Espacio libre para la base de datos, que crece con tus movimientos y tus precios.
- No hace falta instalar Python ni Node para usar Caudal: la imagen lo trae todo.

## Opción A. Add-on de Home Assistant

> Home Assistant 2026.2 cambió el nombre de los add-ons por **aplicaciones**. Caudal conserva el nombre *add-on*
> para su paquete, pero los menús de este apartado son los que usa Home Assistant ahora.

### Paso 1. Añadir el repositorio de Caudal

1. En Home Assistant, ve a **Ajustes > Aplicaciones > Instalar aplicación**.
2. Abre el **Menú** y elige **Repositorios**.
3. Añade `https://github.com/searotor/caudal` y confirma.

### Paso 2. Instalar el add-on

1. En **Ajustes > Aplicaciones > Instalar aplicación**, busca **Caudal** y ábrelo.
2. Pulsa **Instalar**. Home Assistant descarga la imagen; en equipos lentos tarda varios minutos.

### Paso 3. Configurar las opciones

Antes de iniciar el add-on, abre su pestaña **Configuración** y rellena la opción `admins` con tu nombre de
usuario de Home Assistant (ver [Opciones del add-on](#opciones-del-add-on)). Guarda los cambios.

### Paso 4. Iniciar y revisar el registro

1. Pulsa **Iniciar**.
2. Abre la pestaña **Registro**. Debe aparecer el arranque sin errores. Si aparece un código de error,
   búscalo en [Solución de problemas](16-troubleshooting.md#códigos-de-arranque).
3. Opcional: activa **Mostrar en la barra lateral** en la pestaña **Información**.

### Paso 5. Abrir el panel

Abre **Caudal** desde la barra lateral de Home Assistant. También funciona desde la aplicación móvil de Home
Assistant. Si tu usuario está en `admins`, entras como administrador; si no, verás solo la portada hasta que un
administrador te dé nivel (ver [Usuarios y niveles](02-users-and-levels.md)).

### Alternativa: desde una copia del repositorio

Úsala para probar cambios que no están en la versión publicada. El add-on se construye en tu propio Home Assistant
a partir de una carpeta autocontenida:

1. Abre una terminal en una copia del repositorio de Caudal con los cambios guardados en `git`.
2. Ejecuta el script indicando una carpeta de salida que no exista o esté vacía:

   ```
   scripts/make_local_addon.sh /ruta/salida/caudal
   ```

3. Comprueba que la carpeta contiene `config.yaml` y `Dockerfile` en la raíz. El script solo usa los ficheros que Git
   tiene registrados y se niega a continuar si hay cambios sin guardar (salvo que añadas `--allow-dirty`). No copies
   directamente la carpeta `addon/` del repositorio: su `config.yaml` apunta a la imagen publicada y Home Assistant
   intentaría descargarla en lugar de construirla.
4. Copia la carpeta a `/addons/caudal` de Home Assistant, por el recurso compartido **Samba** (carpeta `addons`) o
   con el add-on **SSH / Terminal**. Si tu Home Assistant muestra esa carpeta como `local_apps`, usa esa en su lugar.
5. Instálala como en el paso 2, desde la sección **Aplicaciones locales**. Si no aparece, pulsa **Menú** y después
   **Buscar actualizaciones**.

### Opciones del add-on

| Opción | Valor por defecto | Qué hace |
| --- | --- | --- |
| `admins` | Lista vacía | Nombres de usuario de Home Assistant que serán `admin` de Caudal la primera vez que entren. Con la lista vacía, nadie es administrador y todos ven solo la portada con un aviso. Solo los administradores de Home Assistant pueden cambiarla. |
| `log_level` | `info` | Detalle del registro: `debug`, `info`, `warning` o `error`. Los registros nunca contienen importes, nombres ni nombres de fichero, en ningún nivel. |

Tras cambiar una opción, reinicia el add-on: Home Assistant no lo hace por ti. Para quitar el nivel de
administrador a un usuario que está en `admins`, borra su nombre de la lista, guarda y reinicia (ver
[Usuarios y niveles](02-users-and-levels.md#revocar-el-acceso)).

### Notas del add-on

- No publica ningún puerto. Solo el proxy Ingress de Home Assistant puede llegar a Caudal; cualquier otra
  conexión recibe un 403.
- No necesita certificados: el acceso remoto va por el HTTPS de Home Assistant o de Nabu Casa.
- No usa la API de Home Assistant ni monta carpetas del sistema.
- Los sensores MQTT son opcionales y están desactivados (ver [Sensores MQTT](12-mqtt.md)).

## Opción B. Docker independiente

### Paso 1. Construir la imagen

Con la copia del repositorio en tu equipo, desde su carpeta raíz:

```
docker build -f docker/Dockerfile --target standalone -t caudal:dev .
```

La imagen también está publicada como `ghcr.io/searotor/caudal`. Puedes descargarla en lugar de construirla, con
`docker pull ghcr.io/searotor/caudal:1.0.0`, y entonces omite este paso. Constrúyela tú para probar cambios.

### Paso 2. Preparar el fichero compose

1. Copia `docker/compose.example.yaml` del repositorio a un fichero `compose.yaml` en una carpeta tuya.
2. Cambia la línea `image:` por `caudal:dev`.
3. Si vas a usar la red de tu casa, ajusta las variables de la sección siguiente. Con la configuración por
   defecto, solo puedes entrar desde este mismo equipo.

El ejemplo endurece el contenedor: se ejecuta como usuario `10001`, el sistema de ficheros es de solo lectura
salvo `/data` (tus datos) y `/tmp` (en memoria), no tiene capacidades de Linux y publica el puerto solo en
`127.0.0.1`.

### Paso 3. Arrancar

```
docker compose up -d
docker compose ps
```

Tras unos segundos, el contenedor debe aparecer como `healthy`.

### Paso 4. Crear el primer administrador

1. Lee el token de primer arranque en el registro:

   ```
   docker compose logs caudal
   ```

2. Abre `http://localhost:8099/setup` en el mismo equipo.
3. Introduce el token, el nombre del administrador y una contraseña de al menos 12 caracteres.
4. Al terminar, vuelves a la pantalla de acceso y entras con ese usuario.

Detalles del token en [Primer arranque](#primer-arranque).

### Variables de entorno

| Variable | Por defecto | Qué hace |
| --- | --- | --- |
| `CAUDAL_TLS` | `off` | Modo de TLS: `off`, `proxy`, `cert` o `self-signed` (ver abajo). |
| `CAUDAL_ALLOWED_HOSTS` | `localhost,127.0.0.1` | Nombres (o IP) con los que se puede llegar a Caudal, separados por comas. Sin comodines. |
| `CAUDAL_TRUSTED_PROXIES` | vacío | IP de los proxies de confianza. Obligatorio con `proxy`. |
| `CAUDAL_SETUP_TOKEN` | vacío | Token de primer arranque fijado por ti (24 a 128 caracteres alfanuméricos). |
| `CAUDAL_PORT` | `8099` | Puerto interno de la aplicación. |
| `CAUDAL_HOST` | `0.0.0.0` | Dirección en la que escucha la aplicación dentro del contenedor. Déjala así: el ejemplo publica el puerto solo en el loopback del equipo. |
| `CAUDAL_DATA_DIR` | `/data` | Carpeta de datos. No la cambies en el compose de ejemplo. |

Caudal no arranca si la configuración no es válida; el motivo aparece en el registro
(ver [Solución de problemas](16-troubleshooting.md#códigos-de-arranque)).

### Modos TLS

| Modo | Cuándo usarlo | Comportamiento |
| --- | --- | --- |
| `off` (por defecto) | Solo en este equipo. | HTTP sin TLS. Solo atiende peticiones a `localhost`, `127.0.0.1` o `[::1]`. Con cualquier otro nombre muestra una página que explica cómo activar TLS, sin formulario de acceso. |
| `proxy` (recomendado en red) | Acceso desde otros equipos, detrás de un proxy con TLS. | Caudal confía en el esquema `https` solo si el proxy (de `CAUDAL_TRUSTED_PROXIES`) lo indica con `X-Forwarded-Proto: https`. Si no, se trata como `off`. |
| `cert` | Tienes tu propio certificado. | Caudal sirve TLS 1.2 o superior con `/data/tls/cert.pem` y `/data/tls/key.pem` (permisos `0600`, propiedad del usuario 10001). No arranca si faltan o no son válidos. |
| `self-signed` | Red local sin certificado propio. | Caudal genera al primer arranque un certificado autofirmado en `/data/tls/` válido 397 días, con los nombres de `CAUDAL_ALLOWED_HOSTS`. Escribe su huella SHA-256 en el registro: compárala en el navegador antes de aceptar la excepción. |

No existe un modo HTTP para la red local: el navegador no aceptaría la cookie de sesión segura y la contraseña
viajaría sin cifrar. Con `cert` y `self-signed`, Caudal emite HSTS; con `proxy`, lo debe emitir el proxy.

### Proxy inverso

Con `CAUDAL_TLS=proxy`, el proxy termina el TLS y reenvía a Caudal. Requisitos:

- El proxy envía `Host` con el nombre que usas en el navegador, y ese nombre está en `CAUDAL_ALLOWED_HOSTS`.
- El proxy envía `X-Forwarded-Proto: https` y `X-Forwarded-For` con la IP del cliente.
- La IP del proxy, tal y como la ve Caudal, está en `CAUDAL_TRUSTED_PROXIES`. Si el proxy y Caudal están en la
  misma red de Docker, esa IP suele ser la pasarela de la red (por ejemplo, `172.18.0.1`); compruébala con
  `docker network inspect`.
- No pongas comodines en `CAUDAL_ALLOWED_HOSTS` ni en `CAUDAL_TRUSTED_PROXIES`; Caudal no los acepta.

Ejemplo de configuración de nginx con nombres inventados:

```
server {
    listen 443 ssl;
    server_name caudal.example.home;
    # ssl_certificate y ssl_certificate_key: los de tu red

    location / {
        proxy_pass http://127.0.0.1:8099;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        add_header Strict-Transport-Security "max-age=31536000" always;
    }
}
```

Y en el compose: `CAUDAL_TLS: "proxy"`, `CAUDAL_TRUSTED_PROXIES: "172.18.0.1"` (la IP de tu caso) y
`CAUDAL_ALLOWED_HOSTS: "caudal.example.home"`.

Si entras por un nombre que no está en la lista, o desde un proxy que no es de confianza, Caudal rechaza la
petición o solo muestra la página explicativa.

## Primer arranque

En el modo independiente, la primera vez que arranca Caudal sin usuarios:

1. Caudal escribe un **token de primer arranque** en el registro (`docker compose logs caudal`). Es de un solo
   uso, vale 24 horas y se sustituye en cada arranque mientras no exista ningún usuario. Solo se guarda su
   huella, así que no puedes recuperarlo: si caduca, reinicia el contenedor para obtener uno nuevo.
2. Si prefieres fijarlo tú, define `CAUDAL_SETUP_TOKEN` en el compose (24 a 128 caracteres alfanuméricos). Con
   esa variable, el token no cambia entre arranques, pero sigue caducando a las 24 horas desde la primera vez
   que se guardó.
3. Abre `/setup` en la dirección de Caudal (mientras no haya usuarios, esa es la página de arranque). Introduce
   el token, el nombre del administrador y una contraseña de al menos 12 caracteres.
4. Al terminar, `/setup` deja de existir y vuelves a la pantalla de acceso.

En el add-on no hay token: el primer acceso lo decide la opción `admins` (ver
[Usuarios y niveles](02-users-and-levels.md)).

## Comprobar la instalación

- En el add-on, la portada se abre desde la barra lateral. Como administrador, el **Resumen** aparece vacío
  hasta que importes datos.
- En Docker, el contenedor debe figurar como `healthy` en `docker compose ps` después de unos segundos.
- Si algo falla, el motivo aparece en el registro con un código corto. La tabla de códigos está en
  [Solución de problemas](16-troubleshooting.md).
- Siguiente paso: [Primera carga](03-first-load.md), que explica la configuración inicial en orden.
