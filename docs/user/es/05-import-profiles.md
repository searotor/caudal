# Perfiles de importación

Un perfil de importación indica a Caudal cómo leer un tipo de fichero: en qué columna está cada dato,
cómo se escriben los números y las fechas, qué textos son compras, ventas o comisiones. Un perfil es
**datos**, no código: Caudal no contiene ningún lector específico de ninguna entidad. Cada entidad o
gestora necesita su perfil, y lo creas tú con el asistente, lo escribes en YAML o lo tomas del catálogo
comunitario.

Hay cuatro tipos (`kind`):

| Tipo | Qué produce |
| --- | --- |
| `transactions` | Movimientos: compras, ventas, aportaciones, dividendos, comisiones, traspasos. |
| `positions` | Una foto de las posiciones de una cuenta a una fecha (para conciliar). |
| `cash` | Líneas de un extracto de cuenta con saldo (caja y conciliación de caja). |
| `prices` | Una serie de precios de un fichero (no crea instrumentos). |

## Crear un perfil con el asistente

Ve a **Datos > Perfiles** y pulsa **Crear un perfil a partir de un fichero** (asistente). Los pasos son:

1. Sube un fichero de ejemplo de la entidad.
2. Elige la hoja o la tabla.
3. Marca las filas de cabecera: la fila donde empiezan y cuántas son. Con dos o más, el nombre de
   cada columna une los títulos de arriba abajo con « / » (por ejemplo, «Movimiento / Cargo»); un
   título de una fila superior se extiende a las celdas vacías de su derecha.
4. Asigna cada columna a un campo (fecha, importe, descripción, instrumento…).
5. Indica los formatos de número y fecha.
6. Define las reglas de tipo: qué texto del fichero es una compra, una comisión, etc. No importan
   las mayúsculas ni las minúsculas, pero las tildes sí: «Suscripción» no coincide con
   «SUSCRIPCION».
7. Revisa el perfil, pruébalo con el fichero de ejemplo y guarda.

Al guardar, el perfil queda **sin verificar** y se abre su pantalla de verificación (ver
[Verificar un perfil](#verificar-un-perfil)). No se puede usar para importar hasta que lo
verifiques. Caudal también
propone perfiles con `match` (cabeceras y celdas que reconoce en un fichero), pero tú confirmas siempre
cuál aplicar.

## Editar el YAML

En **Datos > Perfiles**, abre un perfil y su editor YAML para cambiarlo a mano. El editor valida el texto al
guardar: un error indica la clave o el valor que no es válido (`E_PROFILE_UNKNOWN_KEY`,
`E_PROFILE_VALUE`, `E_PROFILE_YAML`).

El YAML tiene que seguir el esquema vigente. La referencia completa, con todas las claves, los signos
de los importes y las cantidades, las reglas de deduplicación y los ejemplos, está en
[IMPORT_PROFILES.md](../../IMPORT_PROFILES.md). Para empezar, copia un perfil existente y cambia
solo lo necesario.

Un perfil escrito o editado como YAML queda **sin verificar** (`unverified`).

## Verificar un perfil

Un perfil sin verificar **nunca se aplica solo**: no se propone y no se puede elegir para importar.
Para verificarlo:

1. Abre **Verificar un perfil**. Ahí ves el mapeo de columnas, las reglas de tipo con el tipo de
   movimiento que resulta, los modos de signo y las filas ignoradas y duplicadas.
2. Haz una **prueba con un fichero tuyo**: una vista previa de prueba (`E_PROFILE_TRIAL_REQUIRED` si
   falta). No se guarda nada. La **cuenta** y la **fecha de valoración** son opcionales: sin cuenta, el
   fichero se lee igual, pero no se buscan duplicados (`W_TRIAL_NO_ACCOUNT`).
   - El resultado muestra cuántas filas se leen bien, cuántas son duplicadas, ignoradas o con errores, y
     qué textos de tipo se han reconocido.
   - En **Textos de tipo sin regla**, elige el tipo de cada texto y pulsa **Añadir estas reglas al
     perfil**. Caudal las guarda en el perfil y puedes repetir la prueba sin ir al editor.
3. Si todo cuadra, márcalo como verificado. Cualquier edición posterior lo devuelve a «sin verificar».

## Exportar e importar perfiles

**Exportar** descarga el perfil como YAML canónico (claves ordenadas, sin comentarios). Antes, Caudal
busca datos personales en el texto del perfil: IBAN, secuencias largas de números, NIF, correos o los
nombres de tus titulares. Si encuentra alguno, te los muestra y exige confirmación explícita para
descargar. Un perfil no debe contener números de cuenta, nombres ni importes.

**Importar** un YAML lo añade como perfil **sin verificar**.

## El catálogo comunitario

En **Datos > Catálogo de perfiles** aparecen perfiles aportados por la comunidad para entidades
reales, agrupados por país y entidad. Cada entrada muestra el documento que cubre, la fecha de la
última prueba, el tipo, el origen («comunitario») y la huella SHA-256 del perfil.

- **Añadir** copia el perfil a tus perfiles como **sin verificar**. El botón desaparece cuando esa versión ya
  está añadida. Verifícalo con tu propio fichero
  antes de usarlo.
- Si después aparece una versión nueva del perfil, Caudal la ofrece como otro perfil sin verificar,
  con la lista de claves que cambian. No sustituye el que ya tienes.
- Son aportaciones sin garantía. Caudal no las descarga de Internet: solo están en la imagen de la
  versión instalada.

Caudal 1.0 trae perfiles de unas pocas entidades españolas; el catálogo crece con las aportaciones.

### Buscar perfiles nuevos

El catálogo trae los perfiles **incluidos en Caudal**. Para ver si hay otros publicados después, un
administrador puede pulsar **Buscar perfiles nuevos**. Solo entonces Caudal se conecta a GitHub y descarga
la lista pública y los perfiles (nunca las muestras). No envía nada sobre ti ni tus datos; GitHub ve tu
dirección IP.

- La página indica la hora de la última comprobación y cuántos perfiles son **nuevos**, **actualizados** y
  **rechazados**. Los rechazados no han pasado las comprobaciones de Caudal y no se ofrecen.
- Cada perfil muestra su origen: **Incluido en Caudal** o **Descargado de GitHub**. Si hay dos versiones del
  mismo perfil, salen en filas separadas.
- Nada se añade ni se sustituye solo. Pulsa **Añadir** en el que quieras: entra **sin verificar** y no se
  propone hasta que lo verifiques con un fichero tuyo. Revisa la vista previa (signos, tipos y totales):
  un perfil descargado es una aportación de terceros sin garantía.
- **Olvidar los perfiles descargados** borra la lista descargada. Los que ya añadiste se quedan.
- Si algo falla (sin conexión, GitHub no responde), aparece el motivo y no cambia nada. Tras publicarse un
  cambio, GitHub puede tardar unos minutos en servirlo.

## Aportar un perfil

Puedes compartir un perfil de tu entidad con la comunidad, siempre con una **muestra inventada**. No
envíes nunca un extracto real, ni siquiera «anonimizado».

**Preparar para la comunidad.** En la página de tu perfil, pulsa **Preparar para la comunidad** (solo
administradores). Indica la entidad, el país, qué documento cubre la descarga y el mes en que probaste
el perfil con un fichero real. Caudal genera un zip con la carpeta del catálogo (`profile.yaml`,
`meta.yaml`, una muestra inventada y `expected.json`) solo a partir del perfil: no toma nada de tus
ficheros ni de tus movimientos, y no envía nada. Solo hay zip si la carpeta supera las comprobaciones
del catálogo; si no, la pantalla dice qué falla, con una línea por campo y el código como detalle.

Para proponerlo, abre en GitHub una incidencia con el formulario **Community profile / Perfil
comunitario** y adjunta el zip. **Todo lo que adjuntes es público desde ese momento, antes de cualquier
revisión**: abre antes los cuatro ficheros. Una comprobación automática revisa la carpeta en GitHub y
después el mantenedor la acepta o la rechaza.

Si el perfil tiene una estructura que Caudal no puede reproducir (tablas en bloques, filas de sección,
valores de celdas fuera de la tabla, celdas ancla, fin de tabla o filas de pie, filas ignoradas por
condición, todas las hojas o cabeceras de varias filas, entre otras), verás «La muestra de este perfil
hay que prepararla a mano». En ese caso:

1. Exporta el perfil desde Caudal y revisa que el detector de datos personales no marca nada. Quita
   cualquier comentario YAML (el CI los rechaza).
2. Crea una muestra **inventada** con el mismo formato: `sample.csv` (CSV), `sample.html` (tabla HTML) o
   `sample.txt` (para XLS y XLSX, una especificación de celdas en texto). Máximo 64 KiB y 50 filas. Usa
   ISIN con el prefijo `QZ` y un dígito de control válido, pero ficticio. No pongas IBAN válidos.
3. Escribe `expected.json` con los recuentos y totales que produce la muestra, y `meta.yaml` con la
   entidad, el país, el documento que cubre la descarga, la fecha de contribución y el mes en que lo
   probaste con un fichero real tuyo.
4. Colócalo en `profiles/community/<país>/<entidad>/<perfil>/` con exactamente esos cuatro ficheros.
5. Comprueba en local con `uv run python scripts/check_community_profiles.py <carpeta>`.
6. Firma cada commit (`git commit -s`, DCO) y abre un pull request con la plantilla de perfil
   comunitario.

El CI valida el esquema, rechaza comentarios YAML, busca datos personales en modo estricto, exige un
`match` lo bastante propio (por ejemplo, tres cabeceras no genéricas, cuatro cabeceras en una fila fija
o una celda ancla), comprueba que la muestra produce lo que dice
`expected.json` y que el perfil no se propone para las muestras de otros perfiles. Después el
mantenedor la acepta o la rechaza. Detalles en [CONTRIBUTING.md](../../../CONTRIBUTING.md) y en
[profiles/community/README.md](../../../profiles/community/README.md).
