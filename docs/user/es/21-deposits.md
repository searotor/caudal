# Depósitos e intereses

Muchos bancos permiten contratar un depósito a plazo desde la propia cuenta de ahorro, sin abrir una cuenta nueva.
En el extracto solo se ven dos movimientos: la retirada del dinero el día que lo contratas y, al vencimiento, un
único ingreso con el principal más los intereses netos. En **Patrimonio > Depósitos** unes esos dos movimientos en
una ficha de depósito.

## Qué cambia al marcar un depósito

- **Patrimonio sin escalón.** Mientras el depósito dura, su dinero sigue contando en tu patrimonio y en el valor de
  la cuenta. El gráfico no baja el día de la retirada ni sube el día del vencimiento, salvo por los intereses.
  También vale para depósitos que ya vencieron y marcas después: Caudal recalcula los valores desde la apertura.
- **El saldo de la cuenta sigue siendo el del banco.** Lo depositado se ve aparte (en la cartera de la cuenta) y la
  conciliación sigue usando el saldo real, así que cuadra con tu extracto.
- **Ingresos y gastos.** La retirada que abre el depósito deja de contar como gasto. Del ingreso del vencimiento
  solo cuentan los intereses netos, como ingreso en la categoría **Intereses de cuentas**; el principal que vuelve
  no cuenta. Ninguno de los dos aparece en «Sin categoría».
- **Rentabilidad.** Los intereses suman en la rentabilidad de la cuenta y del hogar; ni la retirada ni el
  vencimiento son aportaciones.
- **Liquidez y previsión.** El dinero depositado no es líquido hasta que vence: cuenta en la liquidez cuando el
  vencimiento cae dentro del horizonte, y en la previsión vuelve a la caja ese día.

## Marcar un depósito

Pulsa **Buscar retiradas para marcar**: aparecen las retiradas de las cuentas corrientes y de ahorro, y puedes
filtrar por concepto, cuenta y fechas. En **Movimientos**, cada retirada tiene además el enlace **¿Es un
depósito?**, que la busca directamente. Selecciona una o varias, indica el plazo en meses o la fecha de vencimiento
y, si quieres, el tipo anual, y pulsa **Marcar los seleccionados como depósitos**. El tipo solo sirve para
proponer mejor el ingreso del vencimiento: los intereses salen siempre del ingreso real.

Cuando ya has marcado un depósito, la página de depósitos propone las demás retiradas con el mismo concepto, para
marcarlas de una vez.

## El vencimiento

Al llegar el vencimiento, Caudal busca en la misma cuenta un ingreso de entre unos días antes y diez días después,
de al menos el principal y como mucho el principal más los intereses que podría haber dado (con su tipo, o un 10 %
anual si no lo indicaste). Si encaja uno solo, aparece en **Vencimientos por confirmar** con el botón **Es el
vencimiento**; si encajan varios, eliges el correcto. Hasta que lo confirmas, el depósito sigue contando en el
patrimonio y se marca como **Falta el ingreso del vencimiento** cuando la fecha ya pasó.

Si el banco renueva el depósito con una nueva retirada en los días del vencimiento, al marcarla queda unida al
anterior como renovación; puedes cambiarlo en **Editar o deshacer**. Si la renovación no genera movimientos,
cambia la fecha de vencimiento del mismo depósito.

## Retención e intereses brutos

El ingreso del vencimiento trae los intereses netos, después de la retención. Si conoces los brutos, escríbelos en
la ficha y Caudal calcula la retención. Si no, usa el **porcentaje de retención de ese depósito**.

Cada depósito guarda su propio porcentaje. Al crearlo aparece relleno el de **Ajustes > Depósitos**, si lo has
indicado; puedes cambiarlo en el momento o después en **Editar o deshacer**. `0` significa que no se retiene nada.
Si dejas la casilla vacía al crear, se toma la regla propia de la cuenta; si no la hay, el valor de Ajustes, y si
nunca lo has indicado, el porcentaje de tu país (ver más abajo). Para una entidad extranjera sin regla propia no se
estima nada. Cambiar el valor de Ajustes no modifica los depósitos ya creados. Al actualizar desde una versión
anterior, los depósitos existentes se quedaron con el porcentaje que hubiera en Ajustes en ese momento.

La retención de un depósito solo cambia la pantalla de intereses y el desglose de la rentabilidad: los ingresos y el
patrimonio usan siempre el ingreso real.

## Impuestos retenidos en origen

En **Ajustes > Impuestos retenidos en origen** se indica qué retiene la entidad al pagar. Caudal no tiene en cuenta
tu declaración de la renta.

- Las reglas son por **país** (el de **Ajustes > General > País por defecto**) y por tipo de ingreso: intereses,
  dividendos, ganancias por reembolso de fondos y deuda pública. España viene rellenada con un 19 % desde el 1 de
  enero de 2026 en intereses, dividendos y fondos; puedes cambiarlo o borrarlo. Los demás países se rellenan a
  mano. Hoy Caudal solo usa el porcentaje de los intereses; los demás quedan anotados. En Canarias, Ceuta y
  Melilla elige España como país. En Ceuta y Melilla puede corresponderte un porcentaje reducido: si es tu caso,
  cambia la regla o añade una regla de la cuenta.
- Cada regla tiene una fecha **desde la que se aplica**, puede decir que la entidad **no retiene** y admite varios
  tramos (desde un importe, un porcentaje). Con un solo tramo desde 0, ese porcentaje vale para todo. Con varios,
  cada porcentaje se aplica a la parte que cae en su tramo, contando **por pago** o **por año y entidad** (para los
  mínimos exentos anuales de algunos países).
- Las reglas de un país se aplican a las entidades de ese país o sin país. Para una entidad extranjera, o para una
  cuenta con un tipo distinto (por ejemplo, una reducción), añade una regla **de esa cuenta**.

## Pantalla de intereses

**Patrimonio > Intereses** tiene dos pestañas. **Totales** muestra, por año, lo que han ganado tus cuentas y
depósitos: los movimientos de «Intereses de cuentas» más los intereses netos de los depósitos, por mes y por cuenta,
y la lista de depósitos vencidos con bruto, retención, neto y rentabilidad anual neta simple (sobre el interés neto y
un año de 365 días). Por eso sale por debajo del tipo contratado, que es bruto: un depósito al 3 % con un 20 % de
retención rinde un 2,40 % neto. Se puede exportar a CSV, XLSX y ODS.

**Cada interés y su retención** lista uno por uno los intereses del año con su fecha, bruto, retención, neto,
porcentaje y de dónde sale la retención, y debajo los depósitos vencidos. No hace falta ir a Movimientos. Un `admin`
puede, en **Cambiar la retención**:

- **Usar este cargo**: elegir a mano un cargo de la misma cuenta y divisa, a 31 días como mucho y no mayor que el
  interés.
- **No tiene cargo**: quitar el cargo encontrado.
- **Volver a automático**: olvidar tu elección.
- **Poner el cargo en «Impuestos»**, cuando el cargo encontrado no tiene categoría.

Lo que eliges a mano se guarda y la búsqueda automática no lo cambia nunca. Si la retención encontrada no coincide con
la habitual, aparece un aviso: **No cuadra con la retención habitual** en las cuentas del apartado siguiente y, en los
demás casos, **Retención inusual** (más de 0,02 o de medio punto del interés). Lo que has elegido tú no lleva aviso.

### Intereses y retenciones que no cuadran

En las cuentas cuya retención se cobra aparte, Caudal compara la retención esperada (el porcentaje de **Ajustes >
Impuestos** en la fecha de cada interés) con la localizada. Si no coinciden, la pestaña **Totales** muestra por cuenta la
esperada, la localizada, la diferencia y los intereses que la causan, y el recuadro **Pendiente** del Resumen lleva una
línea para este año y otra para el anterior. Se resuelve en **Revisar este interés**:

- **Usar este cargo**, si la retención está pero Caudal no la encontró.
- **Poner el cargo en «Impuestos»**, si está en otra categoría. Si «Impuestos» tiene subcategorías, eliges a cuál va; la
  última que usaste viene elegida.
- **Este cargo es correcto**, si el importe es distinto del habitual pero es el real.
- **No llevó retención**.

Lo que decidas se guarda y ese interés no vuelve a avisar. No se avisa nunca en las cuentas que has marcado como netas o en
bruto. Tampoco si no se ha encontrado ninguna retención en el año (salvo que un cargo parezca una retención mal
categorizada), si no hay un porcentaje habitual, si el propio movimiento lleva el impuesto, si un solo cargo cubre los
dos intereses de un mismo día ni por el redondeo a céntimos.

### ¿Los intereses de una cuenta son brutos o netos?

Depende del banco: unos abonan el interés bruto y cargan la retención en un movimiento aparte, otros lo abonan ya
neto. Caudal no lee los conceptos para adivinarlo. Da por localizada una retención cuando:

- el propio movimiento de intereses lleva el impuesto en su campo de impuesto, o
- en la misma cuenta hay un cargo fechado entre el día del interés y siete días después, que no supere la mitad del
  interés. Primero se busca el que coincida con el porcentaje habitual; valen también las retiradas sin categoría si
  coinciden. Si ninguno coincide, se toma un cargo de tipo impuesto o de la categoría **Impuestos** (o una
  subcategoría). Cada cargo cuenta para un solo interés.

Si no localiza ninguna en el año, la tabla **Por cuenta** pregunta: «¿Estos intereses llegan ya netos, con la
retención descontada?». Responde **Sí** o **No, en bruto** (solo un `admin`); puedes cambiarlo después en
**Cambiar**. Mientras no respondas, el bruto, la retención y el neto de esa cuenta aparecen como «No se sabe», y ni
esta pantalla ni el Resumen dicen que los intereses sean netos. Si más adelante aparece una retención en los
movimientos, prevalece sobre la respuesta.

**Cobrado** es lo que entró en la cuenta menos las retenciones cargadas aparte.

## Deshacer

En **Editar o deshacer**, **No es el vencimiento** desvincula el ingreso (vuelve a ser un ingreso normal) y **No es
un depósito** borra la ficha: sus movimientos vuelven a contar como entradas y salidas normales. Los movimientos de
un depósito no se pueden cambiar de importe, fecha, divisa, cuenta o tipo mientras pertenezcan a él
(`E_MOVEMENT_HAS_DEPOSIT`); sí se pueden borrar, y entonces el depósito desaparece (si era la retirada) o vuelve a
quedar abierto (si era el vencimiento).

Las cuentas de tipo **Depósito a plazo** que ya tuvieras siguen funcionando igual.
