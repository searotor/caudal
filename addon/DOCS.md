# Caudal

*In English, further down.*

Seguimiento local del ahorro y las inversiones de un hogar: cuentas, fondos, ETF, acciones, planes de pensiones,
depósitos, préstamos, bienes y carteras de cualquier entidad. Funciona en tu máquina de Home Assistant y no se
conecta a bancos. Los datos entran al importar los ficheros que descargas de tu banco o bróker, o al darlos de alta
a mano.

> **Estado: 1.1.** Añade el repositorio `https://github.com/searotor/caudal` en Home Assistant e instala Caudal desde
> la tienda (ver Instalación más abajo).

> **Hecho con IA, sin garantía.** Caudal se ha escrito enteramente con un asistente de programación con IA, dirigido
> por el mantenedor, que lo ha probado pero no ha revisado el código. Se ofrece «tal cual», sin garantía de ningún
> tipo, y sus cifras no son asesoramiento financiero, de inversión, fiscal ni jurídico: lo usas bajo tu propia
> responsabilidad (AGPL-3.0, secciones 15 y 16).
>
> No expongas Home Assistant ni Caudal directamente a Internet; usa una VPN para entrar desde fuera. No hay soporte
> garantizado, y no se puede garantizar que Caudal siga funcionando tras las actualizaciones de Home Assistant: haz
> una copia de seguridad antes de actualizar. Mantén al día Home Assistant Core (2026.7.0 o posterior) y el
> Supervisor, y restaura solo copias que hayas hecho tú.

## Qué hace

- Importa CSV, XLS, XLSX y tablas HTML guardadas como `.xls` mediante perfiles de importación que defines tú. Cada
  fichero se muestra en una vista previa antes de guardar nada, y una importación se puede revertir.
- Empareja los traspasos entre tus cuentas y los cargos internos, y te los propone para aceptarlos o descartarlos.
- Valora cada posición cada día con precios públicos de los proveedores que elijas (cada uno se puede desactivar). Los
  precios también se pueden introducir a mano o tomar de ficheros.
- Muestra la rentabilidad real: TWR y XIRR, coste FIFO y traspasos entre fondos que conservan el coste y la fecha de
  compra.
- Concilia tus extractos con tus registros.
- Ingresos y gastos por mes, categorías y reglas, ahorro y una proyección simulada, previsión de liquidez, bienes y
  patrimonio neto, préstamos y depósitos a plazo.
- Un presupuesto del mes propuesto a partir de tus movimientos, los gastos que se repiten y los anticipos a justificar.
- Carteras propias con objetivos y sus informes. Compara y calcula; no recomienda.
- Hace una copia cifrada de todo, que se restaura en otra instalación.
- Exporta las listas a CSV, XLSX y ODS.
- Interfaz en español e inglés.

## Niveles de acceso

Todos los usuarios de Home Assistant pueden abrir el panel, pero Caudal decide qué ve cada uno:

- `admin`: todo, incluidos los ajustes, las importaciones y los niveles de los usuarios.
- `viewer`: lee todas las pantallas de datos; no puede cambiar nada.
- `guest` (el de todo usuario nuevo): solo una portada sin cifras.

## Instalación

> Home Assistant 2026.2 cambió el nombre de los add-ons por **aplicaciones**. Caudal conserva el nombre *add-on* para su
> paquete, pero los menús de aquí son los que usa Home Assistant ahora.

1. En **Ajustes > Aplicaciones > Instalar aplicación**, abre el **Menú** y elige **Repositorios**. Añade
   `https://github.com/searotor/caudal`.
2. Abre **Caudal** en la tienda y pulsa **Instalar**. Home Assistant descarga la imagen; tarda varios minutos en
   equipos lentos.
3. Abre la pestaña **Configuración** y rellena `admins` con tu nombre de usuario de Home Assistant (ver Opciones).
   Guarda.
4. Pulsa **Iniciar** y revisa la pestaña **Registro**: el arranque no debe mostrar errores.
5. Abre **Caudal** desde la barra lateral. Activa **Mostrar en la barra lateral** en la pestaña **Información** si lo
   quieres ahí.

### Desde una copia del repositorio (desarrolladores)

Para probar cambios que no están en la versión publicada: en un equipo con el repositorio, guarda tus cambios y ejecuta
`scripts/make_local_addon.sh /ruta/salida/caudal`. Copia la carpeta generada a `/addons/caudal` de Home Assistant (por el
recurso compartido **Samba**, carpeta `addons`, o con el add-on **SSH / Terminal**; si tu Home Assistant muestra esa
carpeta como `local_apps`, usa esa). Después instálala desde **Aplicaciones locales** en **Ajustes > Aplicaciones >
Instalar aplicación**, tras **Menú > Buscar actualizaciones**.

## Primeros pasos tras el primer arranque

1. Abre **Caudal**. Si tu usuario está en `admins`, eres administrador; si no, solo ves la portada hasta que un
   administrador te dé nivel.
2. Abre **Datos > Primeros pasos**. Lista los pasos para cargar tus datos y enlaza cada uno con su pantalla.
3. En **Ajustes** (menú **Sistema**), revisa la divisa base, la zona horaria y la hora de la descarga diaria de precios.
4. Da de alta las entidades, los titulares con su porcentaje de titularidad y las cuentas. Después importa tus ficheros
   o introduce los movimientos a mano. La guía completa, paso a paso, está en el manual de usuario (ver Documentación
   más abajo).
5. En **Sistema > Proveedores de precios**, revisa qué proveedores están activos. Tras instalar, solo están activos
   los tipos de cambio del Banco Central Europeo.

## Actualizar

Cuando hay una versión nueva, Home Assistant lo muestra en la página del add-on. Haz antes una copia de seguridad y
después:

- Pulsa **Actualizar** cuando Home Assistant ofrezca la versión nueva y espera a que el add-on arranque.
- Si instalaste desde una copia del repositorio: copia la carpeta nueva sobre `/addons/caudal` (o genérala de nuevo con
  el script), busca actualizaciones en **Ajustes > Aplicaciones > Instalar aplicación**, **Menú**, **Buscar
  actualizaciones**, y pulsa **Reconstruir** en **Aplicaciones locales** si Home Assistant no detecta el cambio. No lo
  desinstales nunca: borraría tus datos.

Tus datos se quedan donde están: la base de datos se migra al arrancar. No hace falta borrar el add-on ni sus datos.

## Opciones

| Opción | Valor por defecto | Significado |
| --- | --- | --- |
| `admins` | Lista vacía | Nombres de usuario de Home Assistant que pasan a ser `admin` la primera vez que abren Caudal. Vacía por defecto: nadie es administrador y todos ven solo la portada, con un aviso. Solo los administradores de Home Assistant pueden editar las opciones del add-on. |
| `log_level` | `info` | Detalle del registro: `debug`, `info`, `warning` o `error`. Los registros nunca contienen importes, nombres ni nombres de fichero. |

Escribe cada nombre de `admins` exactamente como lo muestra Home Assistant (Ajustes > Personas > Usuarios). Los nombres
con símbolos que Caudal no acepta se ignoran y se anotan en el registro. Tras cambiar una opción, reinicia el add-on:
Home Assistant no lo reinicia por ti.

## Acceso por adelantado

Un administrador puede dar el nivel `viewer` a alguien que nunca ha abierto Caudal, en **Usuarios de Home Assistant >
Dar acceso por adelantado**, con su ID de usuario de Home Assistant (preferible) o su nombre de usuario. El nivel se
aplica en su primera visita. Los detalles están en el manual de usuario, capítulo Usuarios y niveles.

## Copias de seguridad

Desde **Sistema > Copia y restauración** haces una copia cifrada con contraseña, en un solo fichero, que se restaura en
una instalación vacía, también en Docker. Sirve para cambiar de equipo o guardar una copia aparte. Lo que sigue trata de
las copias de Home Assistant.

Las copias de Home Assistant incluyen todos los datos de Caudal. Para cada copia, Home Assistant para el add-on unos
instantes, copia `/data` y lo vuelve a arrancar. Para restaurar, restaura el add-on desde la copia: sustituye todo lo
que haya en `/data`. Después comprueba las cifras en el **Resumen** y en **Conciliación**. Una base de datos que no
pasa su comprobación de integridad impide el arranque, con un error claro en el registro.

**Las copias hechas con 1.0.0rc1 o anteriores no contienen la base de datos** (ni siquiera una instantánea): de
ellas no se pueden recuperar tus datos. No las restaures: Home Assistant vacía `/data` y vuelve a poner aquella
versión, que arranca sin datos. Actualiza y haz una nueva.

Antes de que una actualización cambie la base de datos, Caudal guarda una copia en `/data/pre-migration/` y la vuelve
a poner si el cambio falla. Necesita sitio libre (`E_PREMIGRATION_SPACE`). Solo se guarda la última, no entra en las
copias de Home Assistant y se borra 30 días después de que la versión nueva arranque bien (o con el borrado total de
datos). Una carpeta `snapshot/` que quedara de 1.0.0rc1 nunca se restaura sola y se borra tras un arranque correcto.
Si el borrado total no puede eliminar una copia (`E_WIPE_COPIES`), reinicia el add-on: lo reintenta. Aceptar claves
nuevas cierra todas las sesiones. Si `/data` tiene sus claves pero no la base de datos, el add-on no arranca (`E_DB_MISSING`); para empezar de
cero a propósito, desinstálalo e instálalo de nuevo. Si tiene base de datos pero falta una clave, tampoco arranca
(`E_KEYS_MISSING`; `E_KEYS_MISMATCH` si una clave no es la que se usó con esa base): restaura una copia, o activa la opción **Aceptar claves nuevas**, arranca y vuelve a desactivarla
(las contraseñas del modo independiente dejan de valer).

Al restaurar una copia antigua vuelven también los usuarios, niveles y permisos de entonces: revisa después
**Usuarios y niveles** y cambia las contraseñas donde las haya.

Usa copias cifradas en Home Assistant: una copia contiene tus datos y tus claves sin más cifrado.

## Qué sale de la máquina

- Precios públicos: a los proveedores que actives solo se envía el ISIN o el ticker (y el identificador propio del
  proveedor, o tu clave de API si la exige). Nunca posiciones, importes ni datos personales. Tras instalar solo están
  activos los tipos de cambio del BCE.
- Perfiles de importación: solo si un administrador pulsa «Buscar perfiles nuevos» en el catálogo, Caudal descarga de
  GitHub la lista pública de perfiles. No envía datos tuyos (GitHub ve tu dirección IP) y no añade nada solo.
- Sensores MQTT (desactivados por defecto). Al activarlos en los ajustes de Caudal, este pide al Supervisor las
  credenciales del broker MQTT y publica **solo agregados**: patrimonio total, patrimonio por titular (desactivado por
  defecto), rentabilidad del año, ganancia del año, liquidez, gastos previstos, fecha del último precio y de la última
  importación y, desactivados por defecto, el ahorro del último mes y la tasa de ahorro de 12 meses. **Todo usuario de Home Assistant, incluso los que Caudal solo muestra la portada, y todo cliente del broker verán esos valores.** Nunca
  movimientos ni posiciones. Al desactivar un sensor o MQTT, Caudal lo retira del broker.

## Notas de seguridad

No se publica ningún puerto y Caudal solo responde a las peticiones que llegan desde la dirección del proxy Ingress del
Supervisor. El add-on no usa la API de Home Assistant ni tiene carpetas montadas; al Supervisor solo le pide las
credenciales MQTT, si activas los sensores. Arranca como root solo para dar `/data` a un usuario sin privilegios, y
después baja a ese usuario sin capacidades. Sus permisos no dan acceso de administrador ni de root a Home Assistant; un
fallo sí podría exponer los datos de Caudal, llegar a tu red local o, si tienes un broker MQTT, obtener sus
credenciales y publicar en él, aunque los sensores de Caudal estén desactivados; con el add-on de broker habitual, eso
significa leer todos los temas y enviar órdenes a tus dispositivos. Necesita Home Assistant Core
2026.7.0 o posterior.

## Documentación

El manual de usuario (en español e inglés) está en el repositorio, en `docs/user/`. Empieza por
`docs/user/es/01-installation.md` o `docs/user/en/01-installation.md`.

---

# Caudal (English)

Local tracking of the savings and investments of a household: accounts, funds, ETFs, shares, pension plans,
deposits, loans, assets and portfolios of any institution. It runs on your Home Assistant machine and has no
connection to banks. You bring the data in by importing the files you download from your bank or broker, or by
entering it by hand.

> **Status: 1.1.** Add the repository `https://github.com/searotor/caudal` in Home Assistant and install Caudal
> from the store (see Installation below).

> **Made with AI, no warranty.** Caudal has been written entirely with an AI coding assistant, directed by the
> maintainer, who tested it but did not review the code. It is provided "as is", without warranty of any kind, and
> its figures are not financial, investment, tax or legal advice: you use it at your own risk (AGPL-3.0, sections 15
> and 16).
>
> Do not expose Home Assistant or Caudal directly to the Internet; use a VPN to reach them from outside. There is no
> guaranteed support, and Caudal cannot be guaranteed to keep working after Home Assistant updates: make a backup
> before updating. Keep Home Assistant Core (2026.7.0 or later) and the Supervisor up to date, and restore only
> backups you made yourself.

## What it does

- Imports CSV, XLS, XLSX and HTML tables saved as `.xls` through import profiles that you define. Each file is shown
  in a preview before anything is saved, and an import can be reverted.
- Pairs transfers between your accounts and internal charges, and proposes them for you to accept or dismiss.
- Values each position every day with public prices from providers you choose (each one can be turned off). Prices
  can also be entered by hand or taken from files.
- Shows the real return: TWR and XIRR, FIFO cost, and fund-to-fund transfers that keep the cost and the purchase date.
- Reconciles your statements against your records.
- Income and expenses by month, categories and rules, savings and a simulated projection, liquidity forecast, assets
  and net worth, loans and term deposits.
- A budget for the month proposed from your movements, recurring expenses, and advances to account for.
- Your own portfolios with targets, and their reports. It compares and calculates; it does not recommend.
- Makes an encrypted copy of everything, which is restored in another installation.
- Exports lists to CSV, XLSX and ODS.
- Interface in Spanish and English.

## Access levels

Every Home Assistant user can open the panel, but Caudal decides what each one sees:

- `admin`: everything, including settings, imports and user levels.
- `viewer`: reads every data screen; cannot change anything.
- `guest` (default for every new user): only a cover page with no figures.

## Installation

> Home Assistant 2026.2 renamed add-ons to **apps** («aplicaciones»). Caudal keeps the name *add-on* for its package,
> but the menus here are the ones Home Assistant uses now.

1. In **Settings > Apps > Install app**, open the **Menu** and choose **Repositories**. Add
   `https://github.com/searotor/caudal`.
2. Open **Caudal** in the store and press **Install**. Home Assistant downloads the image; this takes several minutes
   on slow hardware.
3. Open the **Configuration** tab and fill in `admins` with your Home Assistant user name (see Options). Save.
4. Press **Start** and check the **Log** tab: the start should show no errors.
5. Open **Caudal** from the sidebar. Turn on **Show in sidebar** in the **Info** tab if you want it there.

### From a copy of the repository (developers)

To test changes that are not in the published version: on a computer with the repository, save your changes and run
`scripts/make_local_addon.sh /path/to/output/caudal`. Copy the generated folder to `/addons/caudal` on Home Assistant
(through the **Samba** share, the `addons` folder, or the **SSH / Terminal** add-on; if your Home Assistant shows that
folder as `local_apps`, use that one). Then install it from **Local apps** in **Settings > Apps > Install app**, after
**Menu > Check for updates**.

## First steps after the first start

1. Open **Caudal**. If your user is in `admins`, you are an administrator; otherwise you see only the cover page
   until an administrator gives you a level.
2. Open **Data tools > First steps**. It lists the steps to load your data and links each one to its screen.
3. In **Settings** (menu **System**), check the base currency, the time zone and the time of the daily price download.
4. Add the institutions, the holders with their ownership percentages, and the accounts. Then import your files or
   enter the movements by hand. The complete guide, step by step, is in the user manual (see Documentation below).
5. In **System > Price providers**, check which providers are on. Only the European Central Bank exchange rates are on
   after installing.

## Updating

When a new version is available, Home Assistant shows it on the add-on page. Make a backup first, then:

- Press **Update** when Home Assistant offers the new version, and wait for the add-on to start.
- If you installed from a copy of the repository: copy the new folder over `/addons/caudal` (or generate it again
  with the script), check for updates in **Settings > Apps > Install app**, **Menu**, **Check for updates**, and press
  **Rebuild** in **Local apps** if Home Assistant does not notice the change. Never uninstall: that would delete your
  data.

Your data stays in place: the database is migrated on start. You do not need to delete the add-on or its data.

## Options

| Option | Default | Meaning |
| --- | --- | --- |
| `admins` | Empty list | Home Assistant user names that become `admin` in Caudal the first time they open it. Empty by default: nobody is an administrator and everyone sees only the cover page, with a notice. Only Home Assistant administrators can edit the add-on options. |
| `log_level` | `info` | Log detail: `debug`, `info`, `warning` or `error`. Logs never contain amounts, names or file names. |

Enter each name in `admins` exactly as Home Assistant shows the user name (Settings > People > Users). Names with
symbols that Caudal does not accept are ignored and noted in the log. After you change an option, restart the add-on:
Home Assistant does not restart it for you.

## Access by name in advance

An administrator can give the `viewer` level to someone who has never opened Caudal, in **Home Assistant users >
Give access in advance**, using their Home Assistant user ID (preferred) or user name. The level applies on their
first visit. Details are in the user manual, chapter Users and levels.

## Backups

From **System > Backup and restore** you make an encrypted copy with a password, in a single file, which is restored in
an empty installation, also on Docker. Use it to change machine or to keep a copy elsewhere. What follows is about the
backups of Home Assistant.

Home Assistant backups include all of Caudal's data. For each backup Home Assistant stops the add-on for a moment,
copies `/data` and starts it again. To restore, restore the add-on from the backup: it replaces everything in `/data`.
Then check the figures on the **Summary** and in **Reconciliation**. A database that fails its integrity check prevents
the start, with a clear error in the log.

**Backups made with 1.0.0rc1 or earlier do not contain the database** (not even a snapshot): your data cannot be
recovered from them. Do not restore them: Home Assistant empties `/data` and puts back that version, which starts with
no data. Update and make a new one.

Before an update changes the database, Caudal saves a copy inside `/data/pre-migration/` and puts it back if the
change fails. It needs free space (`E_PREMIGRATION_SPACE`). Only the latest copy is kept, it is not part of Home
Assistant backups and it is deleted 30 days after the new version has started cleanly (or by the total deletion of
data). A `snapshot/` folder left by 1.0.0rc1 is never restored by itself and is deleted after a clean start. If the
total deletion of data cannot remove a copy (`E_WIPE_COPIES`), restart the add-on: it tries again. Accepting new keys
closes every session. If `/data` has its keys but no database, the add-on does not start (`E_DB_MISSING`); to start afresh on
purpose, uninstall and install it again. If it has a database but a key is missing, it does not start either
(`E_KEYS_MISSING`; `E_KEYS_MISMATCH` if a key is not the one that database was used with): restore a backup, or turn on the option **Accept new keys**, start and turn it off again
(passwords of the standalone kind stop working).

Restoring an old backup also brings back the users, levels and permissions of that time: review **Users and levels**
afterwards, and change passwords where there are any.

Use encrypted backups in Home Assistant, because a backup holds your data and your keys without encryption on top.

## What leaves the machine

- Public prices: only the ISIN or ticker (and the provider's own identifier, or your API key if the provider requires
  one) is sent to the price providers you enable. Never positions, amounts or personal data. Only the ECB exchange
  rates are enabled after installing.
- Import profiles: only if an administrator presses "Look for new profiles" in the catalog, Caudal downloads the public
  list of profiles from GitHub. It sends none of your data (GitHub sees your IP address) and adds nothing by itself.
- MQTT sensors (off by default). When you turn them on in Caudal's settings, Caudal asks the Supervisor for the MQTT
  broker credentials and publishes **aggregates only**: total net worth, net worth per holder (off by default), return
  of the year, gain of the year, liquidity, planned expenses, the date of the last price and of the last import, and
  (off by default) last month's savings and the 12-month savings rate. **Every Home Assistant user, including those
  Caudal shows only the cover page, and every client of the broker can see those values.** Never movements or
  positions. When you turn a sensor or MQTT off, Caudal removes it from the broker.

## Security notes

No ports are published, and Caudal answers only requests from the address of the Supervisor's Ingress proxy. The
add-on does not use the Home Assistant API and has no folder mapped; from the Supervisor it only asks for the MQTT
credentials, if you turn the sensors on. It starts as root only to give `/data` to a non-root user, then drops to that
user with no capabilities. Its permissions give no administrator or root access to Home Assistant; a flaw could still
expose Caudal's data, reach your local network or, if an MQTT broker is installed, obtain its credentials and publish
to it, even with Caudal's sensors off; with the usual broker add-on, that means reading every topic and sending
commands to your devices. It needs Home Assistant Core 2026.7.0 or later.

## Documentation

The user manual (Spanish and English) is in the repository, under `docs/user/`. Start with `docs/user/en/01-installation.md`
or `docs/user/es/01-installation.md`.
