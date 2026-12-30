# Ingresos y gastos

La pantalla **Ingresos y gastos** responde a tres preguntas cada mes: cuánto entra, cuánto sale y cuánto
queda. Para saber si vas bien a mitad de mes, usa el [presupuesto](25-budget.md). Se alimenta de tus cuentas corrientes, de ahorro y de tarjetas de crédito, y de las categorías que
asignas a sus movimientos (ver [Categorías y reglas](09-categories-rules.md)).

## Qué movimientos cuentan

Un movimiento cuenta en ingresos y gastos si se cumplen las tres condiciones:

1. Su cuenta tiene **seguimiento de flujos** (`track_cashflow`). Viene activado en cuentas corrientes,
   de ahorro y tarjetas de crédito; se cambia en el formulario de la cuenta.
2. No tiene instrumento: no es una compra, venta, dividendo o comisión de un fondo, ETF o acción.
3. Es una aportación, una retirada, un interés, una comisión o un impuesto.

Quedan **fuera** siempre: las transferencias entre cuentas (las que no tienen pareja aparecen como aviso),
las operaciones de inversión, los ajustes y saldos iniciales, los movimientos de cuentas sin seguimiento
de flujos y los movimientos en la categoría **interna** (por ejemplo, un traspaso de dinero a una cuenta de
fondos). La liquidación mensual de una tarjeta desde tu cuenta corriente es una transferencia emparejada:
no cuenta como gasto; cuentan las compras con la tarjeta.

## Fecha del movimiento y fecha valor

Algunas entidades dan dos fechas: la del movimiento (la contable, cuando lo anotan) y la fecha valor (cuando el dinero
surte efecto). Un pago con tarjeta de un sábado puede llegar con fecha valor del sábado y fecha del lunes. Caudal guarda
las dos y usa cada una para lo suyo:

| Para | Qué fecha usa |
| --- | --- |
| Saldo, patrimonio, gráficas y punto de partida de la previsión | Fecha valor |
| Intereses y depósitos | Fecha valor |
| Presupuesto e informes: el mes en que cuenta un ingreso o un gasto | Fecha valor |
| Orden de la lista de movimientos y sus filtros **Desde** y **Hasta** | Fecha del movimiento |
| Conciliar con el extracto, detectar duplicados y comprobar con el banco | Fecha del movimiento |
| Compras y ventas de fondos, ETF y acciones | Fecha del movimiento |

Sin fecha valor, o si dista más de un año, cuenta la del movimiento. Si son distintas, la lista de movimientos muestra las dos. Un movimiento de
fin de mes puede contar así en un mes distinto del de su fecha. La fecha valor cuenta también si es posterior: hasta
ese día, el movimiento no entra en el saldo.

## Traspasos y cargos internos aceptados

Los traspasos entre tus cuentas que aceptas en [Importar ficheros](04-importing-files.md#traspasos-y-cargos-internos-en-la-vista-previa)
o en [Posibles traspasos](04-importing-files.md#posibles-traspasos) no cuentan como ingresos ni gastos: las dos patas
quedan emparejadas y sin categoría. Un cargo interno aceptado tampoco cuenta: su línea del extracto no se guarda como
movimiento, porque la compra o venta ya registrada es la que recoge ese dinero. Si la línea era un gasto sin categoría,
el gasto del mes baja en su importe.

Ejemplo inventado: el 3 de marzo sale 1 000,00 de tu cuenta corriente y entra 1 000,00 en tu cuenta de ahorro, sin
categoría. Antes de aceptarlo, cada movimiento cuenta: un gasto y un ingreso de 1 000,00. Al aceptarlo, ninguno cuenta.
El ahorro del mes no cambia, pero la tasa de ahorro sí, porque cambian los ingresos.

Un cargo interno con la acción «Ignorar esta línea: ya la registra la operación» tiene un efecto distinto en el saldo:
la cuenta deja de contar dos veces ese cargo, y su saldo sube en su importe. No aparece como ingreso ni como gasto.

## Buscar movimientos

En **Movimientos**, el campo **Buscar** encuentra el texto en el concepto o en la contrapartida, en todas las
páginas, sin importar mayúsculas ni tildes («farmacia» encuentra «FARMÁCIA»). Si escribes un importe («25,50»,
«1.234,56» o «1234.56») encuentra también los movimientos de ese importe, de entrada o de salida. Con **Importe
desde** e **Importe hasta** ves los que están entre dos cantidades, de entrada y de salida; puedes rellenar solo una. Se combina con
los demás filtros. Lo que buscas no se guarda en los registros de Caudal, pero sí queda en el historial del navegador, porque va en la dirección de la página.

### El total de lo que buscas

Encima de la lista, Caudal suma **todos** los movimientos del filtro, no solo los de la página: entradas, salidas y neto,
con una línea por divisa. Por ejemplo, al buscar una tienda ves cuánto has gastado en ella, con las devoluciones
restadas. Si hay traspasos entre tus cuentas, dice cuántos son y cuánto suman, porque no son gasto.

### Observaciones

En cada movimiento puedes escribir una observación de hasta 500 caracteres. El buscador la encuentra y sale en la
exportación de movimientos. Nunca cambia una categoría, una regla ni una cifra. Si deshaces una importación, se pierden las
observaciones de sus movimientos, y Caudal te dice antes cuántas son. Si emparejas un cargo con su operación, la línea del cargo y su
observación dejan de verse; vuelven si deshaces el emparejamiento.

### Elegir varios a la vez

1. En **Movimientos**, marca la casilla de cada movimiento, o **Seleccionar toda la página** en la cabecera.
2. Elige qué hacer: **Aplicar a los seleccionados** (categoría), **Marcar como extraordinarios**, **Quitar la marca**
   o **Asignar a un anticipo**.

El dinero de otra persona que pasa por tus cuentas no es ingreso ni gasto tuyo: asígnalo a un
[anticipo a justificar](25-budget.md#anticipos-a-justificar).

## Movimientos extraordinarios

Un gasto que no se repite, como una reforma o un viaje, deforma el mes y la media. Márcalo como **Extraordinario** en
**Movimientos**, uno o varios a la vez.

- **Sin extraordinarios**, en **Ingresos y gastos** y en los informes de reparto, categoría, comparativa, tasa de ahorro
  y gastos fijos y variables, los aparta. La pantalla dice siempre cuánto se ha apartado.
- **Posibles gastos extraordinarios**: Caudal propone los gastos que superan ellos solos 150 y lo que su categoría suele
  gastar en un mes, según los 12 meses anteriores a ese gasto. Con menos de 3 meses de datos no propone nada, y tampoco propone lo que se repite cada mes con un importe parecido, como un alquiler que sube. No aparta ninguno hasta que lo digas; con **No lo
  es** deja de proponerlo.
- **Posibles ingresos extraordinarios**, en la misma pestaña de **Tasa de ahorro**: lo mismo con lo que entra, como un premio
  o una herencia. No propone lo que paga quien te ingresa cada mes, ni lo que vuelve cada medio año o cada año, como una
  paga extra.
- Un ingreso marcado **no cuenta en el presupuesto**: ni en lo que se espera este mes ni en los siguientes. La página del mes
  lo dice aparte.
- La marca no cambia los saldos ni el patrimonio.

## Asignar categorías

Cada movimiento que cuenta puede tener una categoría de dos formas:

- **Manual**: un administrador la fija en el movimiento. Una categoría manual nunca la cambia una regla.
- **Por regla**: Caudal la asigna al importar o al aplicar las reglas en lote.

Un movimiento sin categoría cuenta igual según su signo: un ingreso sin categoría suma a ingresos y un gasto
sin categoría suma a gastos, pero aparece en el aviso de movimientos sin categoría.

## La pantalla Ingresos y gastos

- **Selector de mes**: el mes natural de la fecha valor (o de la fecha del movimiento, si no la tiene), en la zona horaria de tu configuración.
- **Tarjetas**: ingresos, gastos, ahorro y tasa de ahorro, con la comparativa frente al mes anterior, el mismo
  mes del año anterior y la media de los últimos 12 meses.
- **Gráfico de 12 meses**: barras de ingresos, gastos y ahorro, con medias móviles de 3 y 12 meses.
- **Tabla de gasto por categoría**: dos niveles, plegable, con lo previsto en las
  [partidas de la previsión](11-planned-expenses-liquidity.md) de cada categoría junto a lo gastado.
- **Enlace a los movimientos sin categoría** del mes, para revisarlos.

Los importes se muestran en la divisa base de tu configuración. Si un movimiento está en otra divisa, se
convierte con el tipo de cambio del BCE de su fecha (o con el importe que trae el fichero).

## Informes

**Presupuesto > Informes** enseña los mismos datos desde varios ángulos. Arriba eliges el periodo (mes,
trimestre, año, últimos 12 meses o entre dos fechas), las cuentas, los titulares, las categorías y con qué
comparar.

- **Reparto**: cuánto y qué porcentaje supone cada categoría.
- **Una categoría**: su importe mes a mes, con la media de 3 meses, el máximo, el mínimo y el acumulado.
- **Comparativa**: la diferencia frente al periodo anterior, el año anterior o la media de 12 meses.
- **Flujo**: de dónde vienen los ingresos y a dónde van.
- **Mapa de calor**: categorías por meses; cuanto más oscura la celda, mayor el importe.
- **Contrapartes**: a quién pagas más y quién te paga más. Los textos que solo cambian en números o referencias se suman
  juntos; **Ver los textos exactos** los separa. En **Gestionar contrapartes**, Caudal propone juntar los que se parecen
  («Supermercado Acme» y «Supermercados Acme»): los juntas, dices que no son lo mismo o cambias el nombre. En **Juntar a
  mano** buscas y marcas tú los que quieras. Al deshacer una unión vuelven los textos y los grupos que había. La comparación se hace en tu equipo y no cambia categorías ni reglas.
- **Patrimonio por tipo**, **tasa de ahorro** y **gastos fijos y variables**. La gráfica de la tasa de ahorro va de −100 %
  a 100 %: una barra que se sale se corta y lleva escrito su valor. Solo salen meses completos.

La media de 12 meses de los informes compara el periodo con los 12 meses **anteriores** a él. La de la tarjeta de
**Ingresos y gastos** es distinta: incluye el propio mes.

Cada cifra enlaza con los movimientos que la forman, y cada tabla se puede descargar en CSV o XLSX (salvo el
patrimonio por tipo). Con un filtro de titulares, el informe cuenta de cada cuenta su porcentaje de
titularidad; la lista de movimientos muestra los importes completos.

## Cómo se calcula

- **Ingresos** = suma de los movimientos de la categoría de ingreso + los positivos sin categoría.
- **Gastos** = suma de los movimientos de la categoría de gasto con su signo (un abono, como una devolución,
  reduce el gasto) + los negativos sin categoría.
- **Ahorro** = ingresos − gastos.
- **Tasa de ahorro** = ahorro / ingresos. Si el mes no tiene ingresos, aparece «no calculable».
- **Medias de 3 y 12 meses**: la suma del ahorro de los últimos n meses dividida entre n. La tasa del periodo
  es el ahorro acumulado dividido entre los ingresos acumulados, no la media de tasas.
- **Comparativas**: diferencia en importe y en porcentaje, sobre el valor de referencia. Si la referencia es
  cero, aparece «no calculable».

### Ejemplo inventado

Mes de marzo, con una cuenta corriente y una de ahorro con seguimiento de flujos:

| Movimiento | Importe | Categoría | Efecto |
| --- | --- | --- | --- |
| Nómina «ACME PAYROLL MAR» | +2 500,00 | Ingreso: salario | Ingresos |
| Alquiler «RENT FLAT 3B» | −800,00 | Gasto: vivienda | Gastos |
| Supermercado «QZ MARKET 0412» | −320,50 | Gasto: alimentación | Gastos |
| Devolución «QZ MARKET REFUND» | +20,50 | Gasto: alimentación | Reduce gastos |
| Intereses de la cuenta de ahorro | +1,20 | Ingreso: intereses | Ingresos |
| Comisión bancaria | −5,00 | Gasto: comisiones | Gastos |
| Cajero «ATM 1234» | −150,00 | Sin categoría | Gastos |
| Traspaso a la cuenta de fondos | −300,00 | Interna | Fuera |

Si tu banco carga la retención de los intereses en un movimiento aparte, la pantalla de intereses la reconoce
cuando coincide con el porcentaje habitual, o si le pones el tipo impuesto o la categoría **Impuestos**; también
puedes elegir el cargo a mano (ver [Depósitos e intereses](21-deposits.md)).

Resultado: ingresos 2 501,20; gastos 1 255,00; ahorro 1 246,20; tasa de ahorro 49,82 %.

## Movimientos sin categoría

El resumen avisa del número de movimientos sin categoría del último mes. Para revisarlos:

1. Abre el enlace desde **Ingresos y gastos**, o entra en **Movimientos** y, en la tarjeta **Pendientes de categoría**,
   pulsa **Revisarlos**.
2. Asigna categoría a cada uno o crea una regla desde el movimiento (ver
   [Categorías y reglas](09-categories-rules.md)).
3. Repite cada mes: la revisión suele llevar menos de cinco minutos.
