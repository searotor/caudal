# Precios y proveedores

Caudal valora cada posición con su precio de cada día. Los precios llegan de cuatro maneras: de un
**proveedor público** (automático), de un **fichero** que subes (CSV, posiciones o perfil de precios),
a **mano**, o del **precio implícito** de tus propias compras y ventas cuando no hay otro. Todo lo que
no sea un proveedor funciona sin conexión.

## Cómo se actualizan

- Una **tarea diaria** descarga los precios a la hora que indiques en **Ajustes** (hora de la
  actualización diaria), dentro de una ventana aleatoria. Cada tarea pide cada instrumento como mucho **una
  vez** a cada proveedor.
- Solo se consultan los instrumentos con precio automático, fuente confirmada y **posición abierta** o marcados
como **seguimiento**.
- **Descargar todos los precios** (en **Carteras** y en **Sistema > Proveedores de precios**) lanza a mano la
  descarga de todos los instrumentos. **Descargar los precios de este instrumento** (en la pantalla de cada
  instrumento) descarga solo ese. Cada botón se puede pulsar como mucho una vez cada 5 minutos, y el de cada
  instrumento cuenta aparte, así que puedes descargar varios fondos seguidos. El botón vuelve a preguntar aunque ya
  se preguntara hoy, por si el precio se ha publicado después, y no quita la descarga diaria. Al repetir, guarda las
  peticiones que necesita la descarga diaria; con un plan pequeño, la primera pulsación del día sí puede gastarlas. Al terminar, Caudal resume cuántos precios ha descargado y, si no
  ha preguntado a un proveedor, por qué: está desactivado, ha fallado varias veces seguidas o quedan pocas peticiones.
- **Con un plan pequeño** (por ejemplo, 20 peticiones al día), indica ese límite en el proveedor. Caudal pide
  primero los instrumentos cuyo último precio es más antiguo, así que todos tienen su turno, y cada petición trae
  todos los días que faltaban desde el último precio: si tienes 40 fondos, cada uno se actualiza cada dos días
  sin perder ningún valor diario.
- Si importas movimientos **más antiguos** que los precios guardados, la siguiente consulta de ese
  instrumento completa el histórico desde el primer movimiento, sin gastar peticiones de más.
- **Descargar todo el histórico** (en **Sistema > Proveedores de precios**) descarga una vez el histórico
  completo de todos los instrumentos con fuente confirmada, **también los que ya vendiste o traspasaste** (años
  completos, del primero al último en que tuviste movimientos, para que el proveedor no sepa cuándo compraste ni
  vendiste), para que la evolución pasada esté completa. Gasta una petición por
  instrumento aunque la descarga diaria ya se haya hecho hoy. Hazlo mientras tu plan permita un histórico largo:
  por ejemplo, antes de pasar al plan gratuito de un proveedor que solo da un año.
- Si un proveedor falla cinco veces seguidas, Caudal avisa en la pantalla del instrumento y reintenta con
  espera creciente. Un error de autenticación (clave rechazada) desactiva ese proveedor hasta que lo
  reactives.

## Proveedores

| Proveedor | Para qué | Tipo | Por defecto |
| --- | --- | --- | --- |
| Tipos de cambio del BCE | Divisas frente al euro. | Interfaz oficial, sin clave. | Activado. |
| EOD Historical Data (`eodhd`) | Fondos (por ISIN), ETF, ETC y acciones. | Interfaz oficial; necesita **tu** clave de API. | Desactivado. |
| Yahoo (`yahoo`) | Fondos, ETF, ETC y acciones. | Interfaz **no oficial**: puede cambiar o dejar de funcionar y sus condiciones pueden limitar el uso personal. | Desactivado. |

Un instrumento consulta **un proveedor principal**, el primero activo de su tipo. Los respaldos
(prioridades 2 a 9) solo existen si un administrador los añade a ese instrumento.

## Qué se envía a cada proveedor

Caudal envía **solo** lo que el proveedor necesita para devolverte el precio:

| Qué sale de tu equipo | Cuándo |
| --- | --- |
| ISIN o ticker del instrumento | Siempre que consulta precios de ese instrumento. |
| El identificador del instrumento en ese proveedor | Una vez confirmado el emparejamiento. |
| Divisa y fechas pedidas | Siempre. |
| Tu clave de API | Solo si el proveedor la exige. |

Nunca salen posiciones, importes, cuentas, nombres de titulares ni movimientos. Al tipo de cambio del BCE
solo le llegan divisas y fechas. Caudal no envía cookies ni se identifica con tu cuenta.

## Activar y desactivar proveedores

En **Sistema > Proveedores de precios**:

1. **Activar** un proveedor. Si es no oficial, Caudal muestra qué se envía y te pide marcar «Entiendo»
   antes de continuar. Si necesita clave, te la pide: se guarda en un fichero de tu carpeta de datos con permisos
   restringidos, nunca en la base de datos ni en las exportaciones, y no se vuelve a mostrar.
2. **Solo cuando yo lo pida** (solo manual): el proveedor no se consulta en la tarea diaria; solo cuando
   pulsas **Descargar todos los precios** o **Descargar los precios de este instrumento**.
3. **Desactivar** cada proveedor, o el interruptor general de descarga automática de precios.

Con todos los proveedores desactivados, Caudal sigue funcionando con precios manuales y ficheros; solo
dejará de descargar y te avisará de los precios antiguos (**Días antes de considerar antiguo un precio**).

Una clave de API también puede venir del entorno del contenedor (secretos de Docker). En ese caso no se
puede cambiar desde la pantalla.

## Asociar un instrumento a un proveedor

En la pantalla de un instrumento, pestaña de precios:

1. **Buscar el identificador en un proveedor**: Caudal busca con el ISIN o el ticker y muestra los
   **candidatos** con su nombre, divisa y último precio.
2. **Confirmar esta coincidencia** solo cuando el nombre, la divisa y el precio corresponden a tu
   instrumento. Sin confirmar, la fuente no se usa.
3. Si cambias el identificador, la confirmación se pierde y hay que volver a confirmar.

Cada fuente tiene una prioridad. Con varias fuentes, Caudal usa la 1 y solo recurre a las demás para
las fechas que la principal no da. Si la principal contesta con precios atrasados, Caudal pide a la siguiente los días que
faltan, salvo el último, porque el valor de un fondo suele publicarse un día o más después. Cuando la principal da esos
días, su precio sustituye al otro.

## Ver la fuente de precios en Carteras

**Carteras** indica en cada instrumento el estado de su fuente de precios y la fecha del último precio:

- **Sin fuente**: precio automático, pero ninguna fuente activa. Asóciale un proveedor.
- **Proveedor desactivado**: tiene fuente, pero su proveedor está apagado. Actívalo en **Sistema > Proveedores de precios**.
- **Pendiente**: la fuente aún no está confirmada o todavía no ha respondido.
- **Con fallos**: todas las fuentes confirmadas fallaron en su última consulta.
- **Precio antiguo**: la fuente responde, pero su último precio tiene más días que los que indicas en Ajustes. En festivos
  y a final de año es habitual que un fondo tarde más en publicar.
- **Al día**: una fuente confirmada respondió en su última consulta y su precio es reciente.
- **Manual**: los precios se introducen o importan a mano.

Los botones de encima de la lista filtran por estado; por ejemplo, **Sin fuente** muestra solo los
que no tienen fuente.

Por defecto, Carteras agrupa los instrumentos **por cuenta**: participaciones, precio, valor y el total
de cada cuenta. Un fondo que tienes en dos cuentas aparece en las dos. Aparte quedan los
instrumentos **vendidos o sin participaciones** y los que están **sin cuenta** (vigilados, creados a
mano o pendientes de una importación), que siguen accesibles. Si falta un tipo de cambio, las cuentas
que lo necesitan quedan fuera de las cifras y sus instrumentos se listan en un grupo propio.
**Lista única** muestra todos los instrumentos en una sola tabla, como antes.

## Precios en revisión

Si un precio descargado se aleja **más de un 25 %** del anterior, Caudal no lo usa para valorar: aparece
en **Precios por revisar**, donde lo aceptas o lo descartas. Mientras tanto se sigue usando el precio
anterior, con un aviso.

## Precios manuales y CSV

- **Precio manual**: en la pantalla del instrumento, con fecha y precio. Un precio manual nunca lo
  sustituye un proveedor.
- **Precios de un fichero de posiciones** o de un **perfil de precios** (ver
  [Perfiles de importación](05-import-profiles.md)).

### Precios antiguos desde un fichero

Si tu proveedor no da los precios más antiguos, descarga el histórico de otra web y cárgalo desde la pantalla
del instrumento, tarjeta **Precios antiguos desde un fichero** (solo administradores). Caudal no se conecta a
esa web.

- No hace falta que el fichero diga de qué instrumento es: es el de la pantalla, en su divisa.
- Solo se rellenan los días sin precio. Marca **Sustituir también los precios que ya tengo** para cambiar los
  que vinieron de un proveedor o de otro fichero. Los que pusiste a mano no cambian nunca.
- La vista previa compara los días que ya tienes y avisa si los precios no se parecen (`W_PRICE_MISMATCH`):
  puede ser otro instrumento u otra divisa.
- Lo lee un **perfil de precios**, que se reconoce por la cabecera exacta. El catálogo trae dos de
  Investing.com (web en español y en inglés): la primera vez, Caudal ofrece añadirlo y lo compruebas con tu
  propio fichero. Para otra web, crea un perfil de precios a partir del fichero.
- Se puede revertir como cualquier importación.

### CSV de precios

Un CSV de formato fijo, sin perfil. Se sube en **Datos > Importar**, botón **Importar precios de un CSV**, o
desde la pantalla de precios de un instrumento (solo administradores). La vista previa muestra los
instrumentos reconocidos, las fechas, cuántos precios son nuevos, sustituidos o conservados y las filas no
importadas con su número y motivo; con alguna fila errónea no se puede confirmar.

- UTF-8 (con o sin BOM), separador `;`, fin de línea LF o CRLF.
- Primera fila exactamente: `instrument;date;price;currency`.
- `instrument` es un ISIN o ticker de un instrumento que ya existe (no crea instrumentos); `date` es
  `AAAA-MM-DD`; `price` usa punto decimal, sin separador de miles, y es mayor que cero; `currency` debe
  coincidir con la del instrumento.
- Límites: 20 MiB y 100 000 filas. Pasa por la misma vista previa que cualquier importación y se puede
  revertir.

Ejemplo inventado:

```
instrument;date;price;currency
QZ0000000017;2026-03-02;10.5000;EUR
QZ0000000017;2026-03-03;10.5400;EUR
```
