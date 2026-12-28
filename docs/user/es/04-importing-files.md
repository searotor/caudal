# Importar ficheros

Importar es el camino normal de los datos: descargas un fichero de tu entidad, lo subes a Caudal, lo
revisas en una vista previa y lo confirmas. Nada se guarda hasta que confirmas. Solo un `admin` puede
importar.

## Formatos admitidos

| Formato | Notas |
| --- | --- |
| CSV | Separador, codificación y cabecera los define el perfil. Caudal detecta la codificación; si no puede leerla, lo indica (`E_FILE_ENCODING`). |
| XLS | Libros binarios antiguos y también tablas HTML guardadas con extensión `.xls`, que es lo que descargan muchos bancos. Súbelo tal cual: Caudal detecta su codificación. Un perfil hecho con el fichero convertido a `.xlsx` no lo lee (`E_FILE_PROFILE_TYPE`): pulsa «Adaptar el perfil a este fichero»: Caudal hace una copia del perfil para el `.xls`, con las mismas columnas y reglas, y te enseña una vista previa de prueba antes de importar. |
| XLSX | Libros de Excel. Las fórmulas y macros nunca se ejecutan: se usa el último valor guardado. |
| XML de Portfolio Performance | Vía opcional de carga inicial (ver [Primera carga](03-first-load.md)). |
| CSV de precios de formato fijo | Ver [Precios y proveedores](07-prices.md#csv-de-precios). |

El tipo del fichero se detecta por su contenido, no por la extensión, y tiene que coincidir con el
tipo que declara el perfil.

Límites por fichero (superarlos detiene la lectura con un error que no muestra contenido):

| Límite | Valor |
| --- | --- |
| Tamaño | 20 MiB |
| Filas por hoja o tabla | 100 000 |
| Columnas | 200 |
| Hojas o tablas | 50 |
| Caracteres por celda | 4 096 |

## Paso 1. Subir el fichero

1. Ve a **Importar** y elige el fichero.
2. Elige el **perfil**. Solo se ofrecen perfiles verificados. Si Caudal reconoce el formato, propone
   un perfil, pero eres tú quien lo acepta: nunca se aplica solo.
3. Indica lo que el perfil necesite: la **cuenta** (`E_ACCOUNT_REQUIRED`) o la **fecha de valoración**
   de un fichero de posiciones (`E_AS_OF_REQUIRED`).
4. Pulsa para generar la vista previa.

Un fichero que no encaja con el perfil se rechaza antes de leer nada más: el tipo no coincide
(`E_FILE_TYPE`), no aparece la cabecera (`E_HEADER_NOT_FOUND`) o no está la hoja (`E_SHEET_NOT_FOUND`).
Ver [Solución de problemas](16-troubleshooting.md).

## Paso 2. Revisar la vista previa

La vista previa es obligatoria. Muestra:

- **Recuento por estado**: `ok` (se importará), `duplicate` (ya estaba; no se vuelve a importar),
  `skipped` (saltada por una regla del perfil), `ignored` (fila que no es un movimiento, como un saldo
  o un total) y `error` (fila que no se puede interpretar).
- **Totales por divisa y tipo** de movimiento, y por instrumento.
- **Mapeo de textos a tipos**: qué tipo de movimiento resulta de cada texto del fichero. Un texto sin
  regla aparece como pendiente, con un atajo para añadirlo al perfil.
- **Instrumentos y cuentas por resolver**: si un ISIN o un nombre no coincide con ninguno de tus
  instrumentos, eliges uno existente o das de alta el nuevo.
- **Traspasos y cargos internos** entre cuentas, o entre un cargo y una compra o venta ya registrada,
  para aceptarlos o descartarlos (ver [Traspasos y cargos internos en la vista previa](#traspasos-y-cargos-internos-en-la-vista-previa)).
- **Posibles duplicados**: filas que pueden ser un movimiento que ya tienes, escrito de otra forma (ver
  [Posibles duplicados](#posibles-duplicados)).
- **Conciliación anticipada**, si el fichero trae posiciones.
- **Aviso** si la deduplicación descarta más del 1 % de las filas: suele indicar un solapamiento
  inesperado o un perfil mal configurado.
- **Errores por fila y campo**. No puedes confirmar mientras haya filas con error
  (`E_BATCH_HAS_ERRORS`): corrígelas en el perfil o exclúyelas.

Las vistas previas caducan a las 24 horas. Si cambian los datos mientras la revisas, aparece
`E_PREVIEW_STALE`: vuelve a cargar la vista previa.

### Posibles duplicados

Algunos bancos cambian la puntuación, los espacios o las mayúsculas del texto de un movimiento de un extracto a otro. Si
importas dos extractos que se solapan, ese movimiento no es idéntico al que ya tienes. Cuando coinciden la cuenta, la
fecha, la fecha valor y el importe, y solo cambia eso en el texto, la vista previa muestra los dos juntos y resalta lo
que cambia:

- **Es el mismo: omitirlo**. La fila cuenta como duplicada y no se importa. Al confirmar, Caudal lo recuerda, y ese texto
  no vuelve a preguntar en otro extracto.
- **Son distintos: importarlo**. Se importa como un movimiento más.

Si hay varios, puedes responder a todos los que se ven con un solo botón. Hasta que confirmes, **Deshacer la decisión** la
retira. Caudal no elige por ti, y no se puede confirmar mientras quede alguno sin decidir. Al revertir la importación, lo
recordado se borra. Se compara con los movimientos importados, no con los que escribiste a mano.

Las filas que se omiten porque ya respondiste en otra importación salen en **Omitidos porque ya dijiste que son el mismo**.
Si te equivocaste, ábrelo y pulsa **Son distintos: importarlo**: al confirmar, la fila se importa y Caudal olvida la
respuesta anterior.

Si tienes muchísimos movimientos con las mismas fechas y los mismos importes, Caudal no busca posibles duplicados en ese
fichero y lo dice (`W_POSSIBLE_TRUNCATED`).

## La pestaña «Fichero»: corregir sin tocar el fichero

La vista previa de un fichero importado con un perfil tiene dos pestañas: **Resumen** (todo lo anterior) y
**Fichero**, con las filas tal como se leyeron. Puedes corregirlas ahí como en una hoja de cálculo sencilla; Caudal
vuelve a interpretarlas con el perfil. El fichero original no se modifica ni se guarda. No está disponible en la
prueba de verificación de un perfil, en los ficheros de Portfolio Performance ni en el CSV de precios de formato
fijo, ni si el fichero supera 50 000 filas o 32 MiB (`W_GRID_UNAVAILABLE`; se importa como siempre).

**Editar**

- Haz doble clic en una celda, o pulsa Intro o F2; escribir un carácter sustituye su texto. Intro y Tab guardan,
  Escape cancela. Supr vacía las celdas seleccionadas (Mayús con las flechas o el clic amplía la selección).
- Copia y pega rangos como texto separado por tabuladores, también desde una hoja de cálculo. Al copiar, un texto
  que empiece por `=`, `+`, `@` o por `-` sin número detrás lleva un apóstrofo delante para que la hoja de cálculo
  no lo ejecute.
- Inserta filas encima o debajo, añade filas al final, elimina filas (pide confirmación) y usa **Buscar y
  reemplazar** (texto literal, distingue mayúsculas).
- En un móvil, toca una celda y usa el campo de abajo; las operaciones de fila están en el menú **Fila**.

**Aplicar, deshacer y ver qué ha cambiado**

Los cambios se marcan como **pendiente** hasta que se envían: con **Aplicar cambios**, con Ctrl+Intro, o solos a los
3 segundos sin teclear (se puede desactivar **Aplicar automáticamente**). Pegar un rango y reemplazar se aplican al
momento. Después aparece un panel con los errores **corregidos**, los que **siguen**, los **nuevos** y las filas
eliminadas con su error; cada fila es un enlace. F8 y Mayús+F8 saltan entre filas con problemas.

**Deshacer** y **Rehacer** (Ctrl+Z, Ctrl+Mayús+Z o Ctrl+Y) funcionan mientras no recargues la página. No se puede
confirmar con cambios pendientes, y el navegador avisa antes de salir. Si otra pestaña cambia la misma importación,
verás `E_GRID_STALE`: pulsa **Recargar**.

**Límites**

| Límite | Valor |
| --- | --- |
| Caracteres por celda escrita | 500 |
| Filas que se añaden de una vez | 1 000 |
| Operaciones por envío | 5 000 |
| Operaciones de buscar y reemplazar por envío | 20 (como mucho 64 Mi de caracteres leídos) |
| Celdas escritas por envío | 50 000 |
| Filas creadas por envío | 2 000 |
| Texto pegado | 2 MiB, 2 000 líneas y 200 columnas |

Si un cambio supera un límite (`E_GRID_LIMIT`) o tiene caracteres de control (`E_GRID_CELL_CHARS`), no se aplica
nada.

**Reimportar el fichero original**

Al confirmar una vista previa editada, los movimientos corregidos aparecen como **editada** en Movimientos y el
historial indica cuántas filas se editaron, insertaron y eliminaron (nunca sus valores). Si más tarde vuelves a
subir el fichero original con la misma cuenta, las filas que corregiste o eliminaste se reconocen como duplicadas
(`W_ROW_EDITED_EARLIER`) y no se importan otra vez. Al revertir la importación, ese recuerdo se borra.

Esto vale también si después borras el movimiento corregido: la fila original sigue saliendo como duplicada y la vista
previa no permite importarla de todos modos. Para recuperarla, revierte la importación editada y vuelve a importar el
fichero; si no se puede revertir, da de alta el movimiento a mano.

**Sugerencia de ajustar el perfil**

Si corriges el mismo tipo de error en al menos 2 de las últimas 3 importaciones con un perfil, la pestaña lo avisa
con un enlace al perfil. No cambia nada por sí sola.

## Traspasos y cargos internos en la vista previa

Hay dos casos que parecen un único hecho y que hoy inflan los ingresos y los gastos:

- **Traspaso entre cuentas**: un cargo en una de tus cuentas y un abono en otra, por el mismo importe y con
  pocos días de diferencia.
- **Cargo interno**: el cargo de tu cuenta corriente con el que pagaste una compra o venta de fondos o valores
  que ya está registrada en su cuenta.

Caudal los busca al leer el fichero y los muestra en la sección **Traspasos y cargos internos** de la vista
previa. Solo propone un par cuando no hay duda: cada lado tiene un único candidato y el otro lado también.

**Qué se propone**

- **Traspaso**: dos patas de efectivo de cuentas distintas, en la misma divisa, con el mismo importe en sentido
  contrario, y con la entrada entre el mismo día que la salida y cinco días después. Se comparan la fecha y
  la fecha valor de cada pata: si un banco anota la salida un día tarde pero con la fecha valor buena, también
  se propone. Las patas aparecen como
  **Pata de salida** y **Pata de entrada**. Al aceptarlo, ambas dejan de contar como ingreso o gasto, quedan
  emparejadas y sin categoría. Se muestra el texto fijo «Marcar los dos movimientos como un traspaso entre tus
  cuentas.»
- **Cargo interno**: la línea del extracto tiene el mismo importe y la misma divisa que una compra o venta ya
  registrada, con hasta cinco días de diferencia. Aparecen como **Operación** y **Línea del extracto**. Hay dos
  acciones posibles, con el texto que verás en la pantalla:
  - «Ignorar esta línea: ya la registra la operación.»: la caja de la cuenta ya tiene el efecto de la operación,
    así que la línea del extracto se duplicaría y no se guarda. Como ese cargo estaba contado dos veces, el
    saldo de la cuenta sube en su importe al aceptarlo. La pantalla lo avisa antes con «El saldo de la cuenta
    subirá: este cargo estaba contado dos veces.»
  - «Ignorar esta línea y cargar la operación en esta cuenta.»: la compra no tenía de dónde salir el dinero.
    Al aceptarlo, la operación se carga en la cuenta de la línea y la línea no se guarda.

También funciona al revés: al importar un fichero de **operaciones** (compras y ventas de fondos o valores),
Caudal busca el cargo del banco ya guardado en una cuenta de efectivo, con el mismo importe y hasta cinco días
de diferencia. Si aceptas, la compra se paga desde esa cuenta y la línea guardada deja de contar por sí sola.
Si deshaces la importación, la línea vuelve.

**Nada cambia hasta que aceptas**

Una propuesta sin decisión no cambia nada, ni siquiera al confirmar. Para cada propuesta puedes:

- **Aceptar** o **Descartar**. Lo descartado se recuerda y no vuelve a proponerse.
- **Deshacer la decisión**, mientras no confirmes la importación.
- **Aceptar todas las propuestas sin ambigüedad**: una sola acción que acepta todas las propuestas que no son
  ambiguas. Las ambiguas no se tocan.

Las decisiones se guardan en la vista previa. Pulsa **Aplicar mis decisiones y actualizar la vista previa** para
que Caudal recalcule la vista previa con ellas. Solo **Confirmar la importación** escribe las correspondencias
aceptadas, junto con el resto del fichero. **Descartar** la importación no escribe nada.

**Casos ambiguos**

Si una pata puede emparejarse con varias contrapartidas, o puede ser a la vez traspaso y cargo interno, Caudal no
propone ninguna. Aparece en un grupo de **Pata con varios candidatos**, con la frase «Estas filas tienen varias
contrapartidas posibles, así que Caudal no propone ninguna. Elige la correcta o descarta las erróneas.» Para
cada candidato:

- **Elegir** lo acepta. Caudal comprueba que la relación es válida, no que sea el único candidato.
- **Descartar** lo quita de la lista. Si solo queda un candidato, en la siguiente vista previa aparece como propuesta.

Se muestran como mucho cinco candidatos por pata, ordenados por la diferencia de días.

**Qué no se detecta**

- Traspasos con una comisión en la misma línea (importes distintos), entre divisas distintas o de varias
  operaciones a la vez. Resuélvelos a mano.
- Dividendos o intereses abonados en la cuenta corriente y registrados también como dividendo en la cuenta de
  valores.
- Traspasos en los que un lado viene de un fichero de operaciones que llega después del extracto. Se revisan en
  [Posibles traspasos](#posibles-traspasos), con los movimientos ya guardados.

Si hay demasiados movimientos guardados parecidos a las filas del fichero, la vista previa no propone ningún
traspaso ni cargo interno y muestra `W_MATCH_TRUNCATED`. Revisa entonces en
[Posibles traspasos](#posibles-traspasos) con una ventana más corta.

**Al confirmar**

Caudal vuelve a comprobar cada par aceptado contra la base de datos. Si algún movimiento ha cambiado desde la vista
previa (importe, fecha, cuenta, divisa, tipo o categoría) o ya no cumple las condiciones, la confirmación se rechaza
con `E_MATCH_STALE`. No se escribe nada: carga de nuevo la vista previa y revisa las propuestas.

## Traspasos entre fondos en la vista previa

Un traspaso entre fondos conserva el coste y la fecha de compra. En los extractos es habitual que una
sola salida se reparta en **varias** entradas (en fondos distintos, o en el mismo fondo partida en
varias), o que varias salidas lleguen a un solo fondo. En un perfil de operaciones, Caudal propone:

- **parejas**: una salida y una entrada;
- **grupos**: una salida con varias entradas, o varias salidas con una entrada (hasta 12 patas, todas de
  la misma entidad).

**Qué se compara.** El importe que trae el fichero en cada fila del traspaso (el **valor declarado**),
no las unidades por el precio. No es efectivo: el movimiento se guarda con importe 0. Si el fichero no
lo trae, Caudal estima el valor con las unidades y el precio, y la propuesta es dudosa.

**Días y diferencia admitidos.** La entrada puede llegar hasta 10 días después de la salida, o los que
indique `transfers.max_days` del perfil. El **orden de las filas** del fichero resuelve el caso de dos
salidas del mismo día por el mismo importe.

**Propuestas.**

- Las normales se aceptan una a una o con **Aceptar todas las propuestas sin ambigüedad**.
- Las marcadas como **Dudosa** (diferencia en un grupo, valor estimado, divisas distintas o grupo
  compuesto a mano) indican el motivo, no entran en «Aceptar todas» y piden confirmación expresa.
- Si una salida tiene varias combinaciones posibles, Caudal no elige: muestra las opciones y permite
  **Componer a mano** marcando las patas. A mano se admite hasta un 10 % de diferencia.

Cada propuesta aparece en una tarjeta con la pata única, la tabla de las patas del otro lado (con su
valor, si es declarado o estimado, y el porcentaje que le toca del coste), la suma, la diferencia y la
clase: **Exacto**, **Cercano**, **Por orden del fichero** o **Dudosa** con su motivo. Para aceptar una
dudosa marca antes la casilla **Lo he comprobado**; en un grupo compuesto a mano que no cuadre al
céntimo, lo mismo.

**La diferencia.** Si las sumas no coinciden exactamente, todo el coste de la salida se reparte entre las
entradas en proporción a sus importes. No se calcula plusvalía ni se crea ningún movimiento por la
diferencia, que queda anotada en el grupo.

Nada cambia sin tu decisión: al confirmar sin aceptar nada, las patas se guardan sin pareja.

## Paso 3. Confirmar o descartar

- **Confirmar** escribe los movimientos, precios o posiciones, aplica las correspondencias que aceptaste y registra
  la importación en el historial.
- **Descartar** borra la vista previa sin tocar nada.

Si confirmas un fichero que solapa con otro ya importado, las filas repetidas se descartan
automáticamente. Puedes subir ficheros que se solapan sin miedo a duplicar.

## Historial y reversión

En **Importar** aparece el historial de importaciones. Cada una puede **revertir**: se borran los
movimientos y precios que escribió y se restauran los precios que sustituyó.

Una importación no se puede revertir (`E_BATCH_HAS_RECONCILIATION`) si una conciliación depende de
ella: primero deshaz el ajuste o la apertura que la usa.

Tampoco se puede revertir una importación (`E_BATCH_HAS_MATCHES`) si una correspondencia aplicada después depende
de sus movimientos: porque toca un movimiento de este lote o porque absorbió una de sus líneas. Deshaz antes esa
correspondencia en [Posibles traspasos](#posibles-traspasos), pestaña **Aplicadas**, y vuelve a revertir la
importación.

Cuando la reversión se acepta, pasa lo siguiente con las correspondencias de este lote:

- Las correspondencias que aplicó este lote se deshacen. Los movimientos de otros lotes que emparejó vuelven a
  su tipo, categoría y regla anteriores, y la operación de un cargo interno vuelve a su cuenta anterior.
- Los pares descartados de este lote se borran.
- Las líneas que este fichero hubiera absorbido no se vuelven a crear.

Antes de revertir, ten en cuenta que se pierden las [observaciones](08-income-expenses.md#observaciones) escritas en los
movimientos de la importación. Caudal te dice antes cuántas son.

Para cargar precios antiguos de un instrumento desde un fichero no se usa esta pantalla, sino la del propio
instrumento (ver [Precios](07-prices.md#precios-antiguos-desde-un-fichero)).

## Un extracto más antiguo después de uno reciente

Si el perfil crea el saldo inicial desde la primera fila y la cuenta ya tiene movimientos, ese saldo
no se crea (`W_OPENING_SKIPPED`), porque se contaría dos veces. Hay una excepción: si lo único
anterior al nuevo extracto es el saldo inicial que creó una importación anterior (por ejemplo,
importaste marzo y ahora importas enero), la vista previa avisa con `W_OPENING_MOVABLE` y ofrece la
casilla **Mover el saldo inicial al principio de este extracto**. Si la marcas, al confirmar se borra
el saldo inicial antiguo y se crea el de este fichero, y la conciliación del saldo cuadra. Si el nuevo
extracto empieza con la cuenta a cero (un extracto completo desde la apertura de la cuenta), no tiene
saldo inicial propio: al marcar la casilla solo se borra el antiguo. Si no la marcas, todo queda como
antes. Al revertir esta importación vuelve el saldo inicial anterior tal como
estaba. Solo se ofrece si el fichero acaba con el saldo que declaraba la apertura antigua; si acaba antes, se mantiene (`W_OPENING_GAP`), porque se perderían los movimientos entre el final del fichero y esa apertura. No se puede mover (`E_OPENING_NOT_MOVABLE`) un saldo inicial que viene de una conciliación o
que está enlazado a un traspaso.

## Portfolio Performance

El XML de Portfolio Performance tiene su propia pantalla. En **Datos > Importar**, pulsa **Importar desde
Portfolio Performance** (solo administradores). Es una vía de carga inicial: ningún cálculo depende de ella.

1. **Elige el fichero.** Hasta 50 MiB, guardado por Portfolio Performance 0.91.0 o una versión anterior
   reciente. Los ficheros protegidos con contraseña no se leen.
2. **Revisa la vista previa.** Muestra cuántas cuentas, valores, operaciones de cada tipo y precios trae el
   fichero. Di dónde va cada cuenta (entidad, tipo y, si quieres, el porcentaje de cada titular, que debe
   sumar 100) y qué instrumento es cada valor: uno que ya existe (se preselecciona si coincide el ISIN o el
   ticker) o uno nuevo. Las cuentas del fichero se crean como cuentas nuevas. Si hay entregas (títulos que
   entran o salen sin pago), elige para cada una **Traspaso** o **Ajuste**.
3. **Confirmar la importación** o **Descartar**. Si alguna operación tiene un error, no se puede confirmar.

Una importación confirmada se puede revertir desde su resultado o desde el historial de **Importar**.

## Posibles traspasos

La pantalla **Posibles traspasos** (menú **Datos**) busca los mismos casos entre los movimientos que ya están
guardados: por ejemplo, extractos importados antes de tener las operaciones, o un fichero de operaciones que llegó
después del extracto. Nada cambia hasta que un administrador aplica una propuesta. Un `viewer` ve todas las
secciones sin botones, y un `guest` no tiene acceso.

**Ventana y tipo**

- **Desde** y **Hasta**: por defecto, el último año. Puedes poner una ventana de hasta 30 años, por ejemplo
  desde tu primer movimiento; una ventana larga tarda algo más. Si el rango no es válido, Caudal lo dice
  junto a las fechas.
- Si hay propuestas sin decidir **anteriores** a la ventana, un aviso dice cuántas son y enlaza a esas fechas.
  Hasta que las decidas, un cargo del banco puede estar contado dos veces en tu cuenta de efectivo.
- **Tipo**: **Todos**, **Traspasos entre cuentas**, **Cargos internos** o **Traspasos de valores**.
  **Buscar** aplica los filtros.

Si la ventana tiene más de 20 000 movimientos, la pantalla no calcula nada y muestra `W_SCAN_TRUNCATED`: reduce la
ventana (por ejemplo, de un año a un trimestre).

**Secciones**

| Pestaña | Qué contiene | Botones (solo `admin`) |
| --- | --- | --- |
| **Propuestas** | Pares que se pueden aplicar. | **Aplicar**, **Descartar** |
| **Ambiguas** | Patas con varias contrapartidas. | **Elegir** en cada candidato, **Descartar** |
| **Aplicadas** | Correspondencias aplicadas, con su origen: «De una importación» o «Desde esta pantalla». | **Deshacer** |
| **Descartadas** | Pares que no se proponen. | **Volver a proponer** |

**Aplicar varias a la vez**

- **Aplicar todas las propuestas seguras de esta ventana** acepta de una vez todas las propuestas que no son
  dudosas; las ambiguas y las dudosas quedan para ti.
- Para elegir, marca la casilla de cada propuesta y pulsa **Aplicar las marcadas**. Si marcas alguna dudosa,
  marca también **He comprobado las dudosas que he marcado**.
- Se aplican todas o ninguna. Cada una queda en **Aplicadas**, donde puedes marcar varias y pulsar **Deshacer los
  marcados**.
- **Al confirmar una importación**, Caudal busca alrededor de sus fechas las propuestas que siguen sin decidir,
  también entre movimientos que ya tenías guardados (la vista previa solo ve las que tocan una fila del fichero), y
  te ofrece aplicar las seguras desde la misma página.

**Aplicar**

Aplicar un traspaso empareja las dos patas, sin categoría, y las saca de ingresos y gastos. Aplicar un cargo interno
quita la línea del extracto, que no se guarda como movimiento, y, si la acción es «cargar la operación en esta
cuenta», la compra pasa a cargarse en esa cuenta. Caudal conserva los datos de la línea para poder restaurarla al
deshacer. Antes de aplicar un cargo con «Ignorar esta línea: ya la registra la operación», la pantalla pide
confirmación con «El saldo de la cuenta subirá: este cargo estaba contado dos veces. ¿Aplicar?».

**Deshacer**

Deshacer pide confirmación: «¿Deshacer esta correspondencia? Los movimientos vuelven a como estaban y el par queda
en Descartadas.» Cada movimiento recupera su tipo, categoría y regla anteriores, y una línea absorbida vuelve al
extracto con su identificador original. Si esa línea ya no puede volver porque hay un movimiento igual, aparece
`E_MATCH_STALE` y no se cambia nada. El par queda en **Descartadas**.

**Volver a proponer**

Es la forma de restaurar un par descartado: quita el descarte y el par vuelve a **Propuestas** o a **Ambiguas**.

**Traspasos de valores (de uno a varios)**

Con el tipo **Traspasos de valores** la pantalla busca, entre los traspasos de fondos o valores ya guardados sin
pareja, parejas y grupos de una salida con varias entradas o de varias salidas con una entrada, con las mismas
cuatro secciones:

- **Propuestas**: primero las normales y después las **Dudosas**, que explican su motivo y exigen marcar la
  casilla de comprobación antes de aplicarlas.
- **Ambiguas**: la pata, sus opciones y **Componer a mano** (hasta 12 patas entre las 50 más cercanas, de la
  misma entidad y en un máximo de 31 días). Si hay demasiadas combinaciones, solo queda componer a mano.
- **Aplicadas**: cada grupo con su clase y su diferencia, y **Deshacer**.
- **Descartadas**: **Volver a proponer**.

También puedes componer un grupo desde **Movimientos**, con el botón **Componer traspaso** de un traspaso de
valores sin pareja.

El coste y la fecha de compra de la salida pasan a las entradas en proporción a sus valores. La diferencia entre
los dos lados no genera plusvalía ni ningún movimiento.

**Teclear el valor declarado**

Los traspasos importados antes, o dados de alta a mano, pueden no tener el importe que declara el extracto. Edita
el movimiento en **Movimientos** y escribe **Valor declarado del traspaso** (sin signo, en la divisa del
movimiento). No mueve dinero: solo sirve para emparejar las patas y repartir el coste. Sin él, el valor se estima
con las unidades y el precio y la propuesta es dudosa. Mientras el movimiento esté en un grupo aplicado no se
puede cambiar.

**Movimientos vinculados**

Mientras un movimiento pertenezca a una correspondencia aplicada (en **Movimientos** aparece como **Vinculado**), no
puedes cambiar su cuenta, tipo, fecha, importe, divisa, cuenta de caja ni su pareja de traspaso, ni borrarlo ni
desemparejarlo: Caudal responde `E_MOVEMENT_HAS_MATCH`. Sí puedes editar el resto de campos. Para cambiar esos
datos, deshaz antes la correspondencia en la pestaña **Aplicadas**.

Cada aplicación, deshacer, descarte y restauración queda en el **Registro de auditoría**, solo con identificadores y
recuentos, nunca con importes, descripciones ni categorías.

## Consejos para el ritual mensual

1. Descarga los extractos y operaciones de cada entidad del periodo.
2. Sube cada fichero con su perfil, de más antiguo a más reciente.
3. En la vista previa, mira primero los errores, después los textos sin regla y los traspasos.
4. Confirma.
5. Revisa los [movimientos sin categoría](08-income-expenses.md) del mes y la
   [conciliación](06-reconciliation.md).

Caudal guarda temporalmente el fichero en su carpeta de datos, con permisos restringidos, y lo borra al
terminar, también si hay un error. Lo que conserva es el resultado: los movimientos y una huella del
fichero para reconocerlo.
