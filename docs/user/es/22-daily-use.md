# Uso diario

Este capítulo describe la rutina de uso una vez hecha la [primera carga](03-first-load.md). La rutina
mensual suele llevar entre media hora y una hora, según el número de cuentas y de movimientos sin categoría.
Todos los pasos los hace un `admin`; un `viewer` puede leer las pantallas, pero no cambiar nada.

## Qué se hace cada mes

1. Descargar los extractos y las operaciones de cada entidad.
2. Importar cada fichero con su perfil y confirmar.
3. Revisar los traspasos y los cargos internos propuestos.
4. Categorizar los movimientos sin categoría.
5. Conciliar contra el fichero de posiciones, si la entidad lo ofrece.
6. Revisar el resumen, el presupuesto, las carteras, los ingresos y gastos y el patrimonio neto.
7. Exportar las listas que necesites, y hacer una copia de seguridad.

Los precios no necesitan tu intervención: si hay un proveedor activo, Caudal los descarga cada día a la hora que
hayas indicado en **Ajustes**.

## Paso 1. Descargar los ficheros del mes

Descarga de cada entidad el periodo que quieras cargar. Dos reglas prácticas:

- Puedes solapar periodos (por ejemplo, un extracto de dos meses cuando ya importaste uno de ellos). Los
  movimientos repetidos se descartan solos y la vista previa lo indica.
- Si tienes ficheros de operaciones (compras y ventas de fondos o valores) y de extractos de caja, impórtalos
  los dos. Cada uno con su perfil.

Un fichero nuevo de una entidad que no tiene perfil se importa tras crear uno (ver
[Perfiles de importación](05-import-profiles.md)). Ese trabajo se hace una vez.

## Paso 2. Importar y revisar la vista previa

1. Abre **Importar** (menú **Datos**), elige el fichero y su perfil, y genera la vista previa. Si la cuenta o la
   fecha de valoración son obligatorias, Caudal te las pide.
2. En la vista previa, mira primero los **errores**: no puedes confirmar mientras haya filas con error
   (`E_BATCH_HAS_ERRORS`). Corrige el perfil o la fila en la pestaña **Fichero**.
3. Después, los **textos sin regla** y los **instrumentos por resolver**. Un texto sin regla no se clasifica
   bien hasta que le asignas tipo.
4. Revisa el recuento de duplicados. Si pasa del 1 %, el periodo o el perfil pueden estar mal (ver
   [Importar ficheros](04-importing-files.md)).
5. Pulsa **Confirmar la importación**. Hasta ese momento no se guarda nada.

El historial de importaciones queda en **Importar**. Cada importación se puede revertir si nada depende de ella.

## Paso 3. Traspasos y cargos internos

Un traspaso entre tus cuentas, o un cargo del banco con el que pagaste una compra de fondos ya registrada, inflan los
ingresos y los gastos si no se emparejan. Caudal los propone de dos sitios:

- **En la vista previa**, en la sección **Traspasos y cargos internos**, antes de confirmar.
- **En Posibles traspasos** (menú **Datos**), para los movimientos que ya están guardados, por ejemplo cuando el
  fichero de operaciones llegó después del extracto.

En **Posibles traspasos**, revisa cada pestaña:

- **Propuestas**: pares listos para aplicar. **Aceptar** o **Descartar** uno a uno, o **Aplicar todas las propuestas
  seguras de esta ventana**. Las dudosas piden marcar la casilla de comprobación antes.
- **Ambiguas**: una pata con varias contrapartidas. Elige la correcta con **Elegir** o descarta las erróneas.
- **Aplicadas**: lo que ya está emparejado. **Deshacer** lo devuelve a su estado anterior.
- **Descartadas**: lo que no se propone de nuevo. **Volver a proponer** lo restaura.

Los traspasos aceptados no cuentan como ingresos ni gastos. Si una propuesta no te convence, descártala: no vuelve a
aparecer. Las decisiones solo las toma un administrador.

## Paso 4. Categorizar los movimientos

Un movimiento sin categoría cuenta según su signo, pero no te dice en qué se gasta. Para revisarlos cada mes:

1. En **Movimientos**, activa el filtro **Solo movimientos sin categoría** y el mes que quieras.
2. Asigna la categoría a cada uno. Si varios se parecen, crea una regla: el botón **Crear regla** lleva el
   movimiento a **Categorías y reglas** con el texto ya rellenado.
3. Pulsa **Probar la regla** antes de guardarla. Te dice con cuántos movimientos recientes encaja.
4. Cuando tengas varias reglas nuevas, usa **Aplicar las reglas en bloque** sobre el intervalo del mes. Revisa la
   vista previa de la aplicación antes de confirmar. Una categoría asignada a mano nunca la cambia una regla.

En **Resumen**, la línea **N movimientos sin categoría** del recuadro **Pendiente** enlaza con la lista de todos
ellos. Con las reglas bien hechas, la revisión mensual baja de unos minutos.

## Paso 5. Conciliar

Si la entidad te da un fichero de posiciones con fecha reciente, súbelo como perfil de tipo `positions` y revisa la
conciliación en **Datos > Conciliación**:

- **Coincide**: las unidades y el saldo coinciden con lo que calcula Caudal.
- **Difiere**: hay una diferencia. Busca la causa antes de tocar nada (un fichero que falta, un signo al revés, un
  precio de otra fecha).
- **Revisado**: marcaste la diferencia como revisada, por ejemplo porque viene de un ajuste de la entidad que aún no
  has descargado.

Para una diferencia que de verdad sea un ajuste, **Saldar con un ajuste** crea los movimientos necesarios en la fecha
de la instantánea. Para algo que la entidad ya corrigió y tú no has descargado, **Marcar como revisado**.

Sin fichero, abre cada cartera, pulsa **Comprobar** y escribe las cifras que muestra tu banco (ver
[Conciliación](06-reconciliation.md#comprobar-con-el-banco)).

## Paso 6. Revisar los resultados

Con el mes cargado, estas pantallas responden a las preguntas habituales.

### Resumen

Es la portada de un `admin` y de un `viewer`. Muestra la **situación a una fecha**, las **rentabilidades por periodo**
(este mes, este año y desde el inicio, con TWR y XIRR) y los **avisos**: precios antiguos, tipos de cambio que faltan,
movimientos sin categoría o traspasos sin pareja. Si un aviso no esperas, abre la pantalla que enlaza.

Arriba, el recuadro **Pendiente** reúne lo que requiere atención, cada punto con su enlace: movimientos sin
categoría, posibles traspasos sin emparejar, cuentas con intereses de retención desconocida, cuentas con
intereses y retenciones que no cuadran, vencimientos de depósitos por confirmar y carteras sin comprobar con el banco. Si no hay nada, no aparece.

Junto al ahorro de cada mes, **Todavía no es fiable** indica cuántos movimientos sin categoría y posibles traspasos
tiene ese mes; en el gráfico, esos meses llevan un asterisco.

También muestra el **ahorro del mes anterior**, el **ahorro del mes en curso** (parcial, hasta hoy) y un gráfico con
los últimos 6 meses. El **colchón tras los gastos previstos** (tu liquidez menos los gastos previstos del horizonte)
está en **Presupuesto > Informes > Tasa de ahorro**.

### Presupuesto

En **Presupuesto > Presupuesto del mes** ves cuánto ahorrarás este mes y qué categorías se pasan. Antes de mirarlo,
importa tus extractos: si a una cuenta le faltan datos, lo dice al final. De paso, revisa **Gastos recurrentes** y **Anticipos a justificar**
(ver [Presupuesto](25-budget.md)).

### Carteras

**Carteras** agrupa los instrumentos por cuenta, con participaciones, precio, valor y total. Revisa:

- El filtro por estado de la fuente de precios. **Sin fuente**, **Proveedor desactivado**, **Con fallos** y **Precio antiguo** son lo que hay que mirar.
- **Precios por revisar**: un precio que se aleja más de un 25 % del anterior no se usa hasta que lo aceptas o descartas.
- **Descargar todos los precios**, si acabas de importar un instrumento nuevo y no quieres esperar.

En **Mis carteras** puedes juntar posiciones y ponerles objetivos, y en **Informes** ver de dónde viene la ganancia, los
costes o las caídas (ver [Carteras e informes](26-portfolios-reports.md)).

La página de cada cartera muestra también **Invertido**, **Valor de mercado** y **Plusvalía latente**. En
**Cuentas**, las de cada entidad se separan en cuentas de efectivo y cuentas de valores, con sus subtotales.

### Ingresos y gastos

En **Presupuesto > Ingresos y gastos**, elige el mes. Las tarjetas dan ingresos, gastos, ahorro y tasa de ahorro, con
la comparativa frente al mes anterior y a la media de 12 meses. La tabla por categoría enseña lo gastado frente a lo
previsto. **Presupuesto > Informes** permite ver la misma información por periodos, categorías, titulares o
contrapartes.

Si un mes parece raro, mira primero los movimientos sin categoría y los traspasos pendientes: son la causa más habitual.

### Ahorro y patrimonio neto

En **Presupuesto > Ahorro y patrimonio neto**, el puente reparte la variación del patrimonio en **ahorro**,
**rentabilidad** y **otros**. Si la parte de **otros** no es cercana a cero, hay movimientos que no encajan en ninguna de
las dos: suele ser un traspaso sin emparejar o una cuenta mal configurada.

### Patrimonio neto

En **Patrimonio > Patrimonio neto** se suman los activos financieros y los bienes, y se restan los préstamos. Las cifras
de bienes son estimaciones, no tasaciones (ver [Bienes, índices y patrimonio neto](19-assets-net-worth.md)).

### Préstamos y depósitos

Cada mes, revisa dos cosas:

- **Patrimonio > Enlaces de cuotas**: las cuotas de cada préstamo que todavía no tienen cargo enlazado. Acepta las
  propuestas que cuadren.
- **Patrimonio > Depósitos**: los vencimientos por confirmar. Un depósito sigue contando en el patrimonio hasta que
  confirmas el ingreso de su vencimiento (ver [Depósitos e intereses](21-deposits.md)).

## Paso 7. Exportar listas

Para llevar datos a una hoja de cálculo, cada lista tiene sus botones de exportación en **CSV**, **XLSX** y **ODS**:

- **Movimientos**: **Exportar lo filtrado**. Exporta todas las filas que cumplen los filtros y la búsqueda, no solo la
  página visible (tope de 100 000 filas).
- **Carteras**, **Depósitos**, **Intereses**, el cuadro de un préstamo y los informes, con sus propios botones.

Para una copia completa de tus datos, **Sistema > Exportar** descarga un zip con un CSV por tabla y un JSON completo, y
los perfiles en YAML. Esa exportación contiene todos tus datos sin proteger: guárdala con el mismo cuidado que una copia
de seguridad (ver [Copias de seguridad y restauración](13-backup-restore.md)). Solo un `admin` puede hacerla, con
confirmación.

Esa exportación no sirve para restaurar. Para eso, usa **Sistema > Copia y restauración**, que hace una copia cifrada
con contraseña.

## Lo que no hace Caudal en la rutina

- No descarga extractos de tu banco ni se conecta a él: cada fichero lo bajas tú y lo subes tú.
- No confirma importaciones ni aplica traspasos por su cuenta: todo espera tu decisión.
- No cambia una categoría asignada a mano cuando aplicas reglas.

## Ritmo recomendado

- **Cada mes**: los pasos 1 a 6, y una copia de seguridad al terminar. Mira el presupuesto también a mitad de mes.
- **Tras un cambio grande** (una importación de años atrás, un perfil nuevo, un préstamo o un depósito): revisa
  **Posibles traspasos** y la conciliación de las cuentas afectadas.
- **Cada trimestre**: revisa las reglas de categorías, los proveedores de precios y los sensores MQTT si los usas.
