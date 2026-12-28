# Presupuesto automático

El presupuesto del mes responde a tres preguntas: cuánto llevas gastado, si eso es normal a estas alturas y cómo
acabaría el mes. Caudal lo propone a partir de tus movimientos. Tú lo aceptas o lo cambias. Caudal nunca cambia
por su cuenta un importe que hayas aceptado: solo te propone el cambio.

En este capítulo están también los **gastos recurrentes** y los **anticipos a justificar** (dinero de otra persona
que pasa por tus cuentas). Los tres están en el menú **Presupuesto**.

## La primera vez

Antes de empezar, importa tus extractos y [pon categoría](09-categories-rules.md) a lo que puedas. Con menos de 3
meses completos de movimientos, Caudal solo propone los recibos. Con menos de 6, los importes llevan la marca
**Provisional**. Hace falta ser administrador para aceptar.

1. Abre **Presupuesto** y pulsa **Presupuesto del mes**.
2. Lee la propuesta. En cada categoría, **Propuesto** es la suma de los **Recibos del mes** (cargos o ingresos que
   se repiten, con su fecha) y del **Importe habitual aparte de los recibos**.
3. Cambia solo lo que quieras, en el campo **Importe habitual aparte de los recibos**. Puedes dejarlo vacío para
   no presupuestar esa categoría y solo seguir lo que gastas.
4. Mira **Imprevistos cada mes**: los gastos muy por encima de lo habitual se apartan y se promedian ahí, para que
   uno solo no infle su categoría.
5. Comprueba el **Total del mes** y pulsa **Aceptar todo**.
6. Pulsa **Ver cómo va el mes**.

Ejemplo inventado: en «Alimentación» no hay recibos y el importe habitual es 300,00 EUR. Caudal muestra
**Propuesto: 300,00 EUR**. Si hubiera además un recibo de 30,00 EUR, mostraría 330,00 EUR.

Los meses siguientes se preparan solos con estos importes. El **capital de los préstamos** aparece aparte: no es un
gasto, solo lo son los intereses y las comisiones.

![Primera propuesta del presupuesto](img/budget/01-propuesta.png)

## Cómo va el mes

Abre **Presupuesto del mes**. Arriba hay cuatro cifras:

- **Gastado**: lo que llevas.
- **Presupuesto**: lo previsto para el mes entero.
- **Habitual a estas alturas**: lo que normalmente llevarías a esta altura del mes.
- **Cierre previsto**: en cuánto acabaría el mes a este ritmo.

Debajo, en **Gastos**, cada categoría tiene una barra. La **barra** es lo gastado, la **marca continua** es lo
habitual a estas alturas y la **marca discontinua** es el presupuesto. Si una categoría se pasa, lleva el aviso
**Por encima del presupuesto**. Debajo de la barra, una frase lo dice con cifras. Ejemplo inventado: «Gastado
200,00 EUR de 300,00 EUR. A estas alturas lo habitual es llevar 180,00 EUR. El mes acabaría en unos 320,00 EUR»:
se pasaría en 20,00 EUR.

En **Ingresos** ves lo cobrado frente a lo esperado, y en **Pendiente de llegar** los recibos que aún no han
entrado ni salido. Si uno se esperaba y no ha llegado, Caudal lo dice y deja de contarlo.

Con **Mes anterior** y **Mes siguiente** cambias de mes. Un mes terminado conserva su presupuesto tal como estaba.

![El mes en curso](img/budget/02-mes.png)

### Ver el detalle de una categoría

1. En **Gastos**, pulsa el nombre de la categoría.
2. Verás el recorrido **día a día del mes**, sus **Subcategorías**, sus movimientos (**Ver todos los movimientos**) y
   lo **Pendiente de llegar**.
3. Para cambiar su importe: escribe en **Importe habitual aparte de los recibos** y pulsa **Guardar importe**. Vale
   desde ese mes; los meses pasados no cambian.
4. Para ponerle un tope a una subcategoría: escríbelo en su **Límite mensual** y pulsa **Guardar límite**. Vacío
   quita el límite.
5. Pulsa **Volver al mes**.

Para presupuestar una categoría que no está en la lista, al final del mes en curso usa **Poner el importe habitual
de una categoría**, elige la categoría, escribe el importe y pulsa **Guardar importe**.

### Lo que Caudal te pregunta o te propone

- **Tus importes habituales han cambiado**: si lo habitual de una categoría es ya otro, pulsa **Actualizar a …** o no
  hagas nada. Nada cambia hasta que lo aceptes.
- **¿Se repite cada año?**: si un mes tuvo mucho más gasto o ingreso de lo habitual, contesta **Sí, cada año** o
  **No**. Lo visto un solo año no se cuenta hasta que digas que se repite. Puedes pulsar **Deshacer**.
- **Movimientos apartados como imprevistos**: si uno sí es normal, pulsa **Devolverlo a su categoría**.
- **Datos por cuenta**: cada cuenta se compara solo hasta su último dato, para que un extracto sin importar no
  parezca ahorro. Si una cuenta no tiene nada más reciente, pulsa **Está al día**.
- **Observaciones**: cinco como mucho, como una categoría que crece, un precio que sube, dos cargos iguales, muchas
  compras pequeñas o las comisiones del año. **Ver los movimientos** enseña de dónde sale; **No volver a mostrar** la
  quita.

Si una cuota de préstamo aún no está enlazada, arriba aparece un aviso con **Enlazar**. El presupuesto ya la cuenta
como cuota, pero conviene enlazarla (ver [Préstamos](20-loans.md)).

### Un movimiento que cuenta en otro mes

Un recibo pagado el día 30 puede ser del mes siguiente. Caudal usa la fecha valor, o el mes que reconoce. Para
cambiarlo:

1. En **Movimientos**, pulsa **Editar** en el movimiento.
2. En **Cuenta para el presupuesto de**, elige el mes.
3. Pulsa **Guardar el mes del presupuesto**.

Solo cambia el presupuesto, no los informes ni los saldos.

### Partidas previstas y movimientos

La página del mes incluye las **Partidas previstas del mes** y los **Enlaces con tus movimientos**. Sustituyen a la
antigua pantalla **Previsto frente a real** (ver
[Previsión](11-planned-expenses-liquidity.md#lo-previsto-y-lo-real)).

El **Resumen** tiene la tarjeta **Presupuesto de este mes**, con el enlace **Ver el presupuesto**.

## Gastos recurrentes

Es la lista de todo lo que se cobra de forma repetida, con categoría o sin ella, ordenada por lo que cuesta al año.
Un cargo mensual se reconoce a los tres meses; uno anual, a los dos años.

1. Abre **Presupuesto** y pulsa **Gastos recurrentes**.
2. Mira cada fila: **Periodicidad**, **Último cobro**, coste **Al año** y **Próximo cobro**. Si el precio ha cambiado,
   verás **Antes:** con el importe anterior.
3. Pulsa **Revisar** y elige:
   - **La mantengo**.
   - **Voy a cancelarla**. Si se vuelve a cobrar, Caudal te avisa.
   - **No es recurrente**. Sale de la lista.
4. Si te equivocas, pulsa **Deshacer**.

Ejemplo inventado: una cuota de 12,00 EUR al mes son 144,00 EUR al año.

Caudal no cancela nada: eso lo haces tú con la empresa. Los botones **CSV**, **XLSX** y **ODS** descargan la lista.

![Gastos recurrentes](img/budget/03-recurrentes.png)

## Anticipos a justificar

Sirve para dinero que no es tuyo: el que te da una asociación para un viaje, o el que pagas tú por un compañero y
luego te devuelven. No cuenta como ingreso ni como gasto tuyo, y lo pendiente se descuenta de tu patrimonio. Cada
anticipo es de una sola divisa.

### Crear el anticipo y asignarle movimientos

1. En **Movimientos**, marca la casilla de los movimientos del anticipo.
2. Pulsa **Asignar a un anticipo**.
3. En **Anticipo**, elige uno que ya tengas, o **Anticipo nuevo**. Si es nuevo, escribe **Nombre** y, si quieres,
   **Entidad o persona (opcional)**.
4. Pulsa **Asignar los seleccionados**.

También puedes crearlo vacío en **Presupuesto > Anticipos a justificar**, con **Anticipo nuevo** y **Crear el
anticipo**.

![Asignar movimientos a un anticipo](img/budget/04-asignar-anticipo.png)

### Seguirlo

En **Anticipos a justificar**, pulsa el nombre. Verás **Cobrado**, **Gastado** y **Pendiente**, y si el dinero
pendiente es **Dinero de otros que tienes tú** o **Te lo deben**.

Ejemplo inventado: la asociación te ingresa 1.200,00 EUR y pagas 780,00 EUR de hotel. Quedan 420,00 EUR de otros.

- **Parte propia**: si en un recibo hay algo tuyo, escribe cuánto y pulsa **Guardar**. Esa parte sí cuenta como tu
  ingreso o gasto.
- **Quitar**: saca un movimiento del anticipo, que vuelve a contar como antes.
- **Exportar para justificar el gasto**: descarga los movimientos en **CSV**, **XLSX** u **ODS**.

![Un anticipo](img/budget/05-anticipo.png)

### Cerrarlo

1. En la tarjeta **Cerrar**, si queda dinero, elige qué pasa con él:
   - **Los devolveré** o **Me los pagarán**: sigue pendiente y se cierra solo cuando asignes el movimiento que lo
     deje a cero.
   - **Me los quedo, como ingreso mío** o **Los asumo, como gasto mío**: antes de confirmar, Caudal enseña qué
     movimientos cambian.
2. Pulsa **Cerrar el anticipo**.

Para deshacerlo, pulsa **Reabrir el anticipo**. **Borrar el anticipo** no borra movimientos: vuelven a contar como
antes, y Caudal te dice cuánto antes de confirmar.

## Si algo no sale

- **La propuesta casi no tiene importes**: faltan meses de datos o categorías. Importa más extractos y pon
  categoría.
- **El mes parece ahorro y no lo es**: mira **Datos por cuenta**: falta importar un extracto.
- **Una categoría sale inflada**: busca un gasto puntual y márcalo como
  [extraordinario](08-income-expenses.md#movimientos-extraordinarios), o mételo en un anticipo si no era tuyo.
- **Un recibo cuenta dos veces**: enlázalo con su partida o su préstamo en **Enlaces con tus movimientos**.
- **Un anticipo cerrado vuelve a estar abierto**: se borró o corrigió un movimiento suyo y ya no suma cero.
