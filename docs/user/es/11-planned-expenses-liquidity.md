# Previsión de ingresos y gastos

La pantalla **Previsión** (menú **Presupuesto**) responde a una pregunta: con el dinero que tengo y con lo
que espero ingresar y gastar, ¿cómo puede evolucionar mi liquidez en los próximos meses? Es una simulación,
no una predicción.

## Partidas previstas

En la pestaña **Partidas** apuntas los ingresos y gastos que sabes que llegan: la nómina, el alquiler, el
recibo de la luz, un seguro anual. Cada partida tiene:

- **Ingreso o gasto** y **nombre**.
- **Importe esperado**, fijo o variable. En una partida variable puedes dar además un mínimo y un máximo.
- **Divisa**, y opcionalmente **categoría** (del mismo tipo), **cuenta** y **titular**.
- **Primera fecha** y **repetición**: una vez, mensual, trimestral, semestral, anual o **meses concretos**
  (por ejemplo, junio y diciembre; la primera fecha debe caer en uno de ellos).
- **Hasta** (opcional) y si está **activa**.
- **A qué sustituye** (opcional): algo que ya se repite y va a cambiar, como el sueldo o el alquiler. Hasta la primera fecha
  de la partida se sigue contando el de ahora y, desde entonces, solo el nuevo, aunque lo pague o lo cobre otro. Pon
  también la **categoría**, para que Caudal reconozca los nuevos. Si el primero llega con más de un 10 % de diferencia
  sobre lo previsto, corrige el importe de la partida o enlázalo.

Ejemplo inventado: «Seguro del hogar», gasto fijo de 420,00 EUR, primera fecha 15/03/2027, anual, categoría
«Vivienda > Seguros».

Cada partida se compara con lo real solo a partir del día en que se creó (**comparada desde**). Las partidas que
vienen de la antigua lista de gastos previstos se comparan desde el día de la actualización: antes no tienen con qué
compararse, aunque su primera fecha sea anterior.

### Lo que Caudal ya añade solo

No crees partidas para las **cuotas de tus préstamos** ni para los **vencimientos de tus depósitos**: Caudal ya los
añade a la previsión, y contarían dos veces. Si una partida se parece a la cuota de un préstamo, **Previsión** avisa: «En
la previsión, la cuota de … aparece dos veces». Solo atañe a la previsión: tus saldos y tus gastos reales no cambian.
Tienes dos botones:

- **Desactivar la partida**, si es la misma cuota.
- **Son gastos distintos**, si no lo es: Caudal deja de avisar de esa pareja. En **Partidas** puedes pulsar **Volver a
  avisar**.

### Ya cobrado o ya pagado

Si algo previsto llega **antes de su fecha** (la nómina del 31 ingresada el 26), el dinero ya está en tu saldo. Para que
la previsión no lo cuente otra vez, tiene que saber qué movimiento es:

- Si se parece en importe y está a 7 días o menos, Caudal lo propone y la **Proyección** te lo recuerda con el enlace
  **Enlazar**.
- Si no, pulsa **Ya cobrado** o **Ya pagado** en **Partidas**, en la página del [presupuesto del mes](25-budget.md) o en **Calendario**, y elige el
  movimiento. Caudal muestra los que están a 62 días o menos de la fecha, primero los de importe más parecido.
- Si te equivocas, vuelve a pulsar **Ya cobrado** o **Ya pagado** en esa fecha y elige **Deshacer**. También puedes hacerlo en
  **Enlaces con tus movimientos**, en la página del presupuesto, pestaña **Aplicadas**, que incluye las fechas de los próximos 62 días. La pareja deshecha
  queda en **Descartadas**: la Proyección no te la vuelve a recordar hasta que pulses **Volver a proponer**.

Lo mismo vale para una cuota de préstamo pagada antes de tiempo: al enlazarla con su movimiento en los
[enlaces de cuotas](20-loans.md), deja de estar prevista.

## Propuestas de partidas recurrentes

Caudal revisa tu historial y propone los ingresos y gastos que parecen repetirse, con los movimientos que
los justifican. No se crea nada hasta que un administrador pulsa **Aceptar** y revisa el formulario. Con
**Descartar**, la propuesta no vuelve a aparecer; en **Descartadas** puedes pedir que se proponga de nuevo.

Caudal agrupa los movimientos por contraparte (o por categoría) y, para lo que así no se detecta, por el texto de la
contraparte o de la descripción sin números ni referencias («RECIBO GIMNASIO 1234» y «RECIBO GIMNASIO 987» son el
mismo). Propone:

- una partida **mensual** si en al menos 3 de los últimos 4 meses completos hay un importe que no se aparta más
  de un ±10 % del habitual;
- una partida **trimestral** si hay al menos 3 cargos parecidos separados por tres meses y el último es reciente;
- una partida **anual** (o de dos meses concretos) si el importe se repite, con ese mismo margen, en el mismo mes
  de 2 años consecutivos.

Las compras frecuentes, con más de 2 movimientos en un mes (el supermercado, por ejemplo), no se proponen.

La **categoría** de la propuesta es la que ya tienen sus movimientos. Si ninguno la tiene, Caudal propone la
[sugerencia aprendida](09-categories-rules.md#sugerencias-de-categoría), con su porcentaje; puedes cambiarla en el
formulario antes de aceptar. Si las sugerencias están desactivadas, queda vacía.

Los descartes y las contrapartes se reconocen con claves calculadas a partir del fichero `secret.key` de tu
instalación. Si lo cambias o restauras los datos en otra instalación sin él, dejan de reconocerse: las propuestas
descartadas pueden volver a aparecer y las partidas pierden la relación con su contraparte.

## Liquidez y los tres escenarios

- **Liquidez actual** = saldo de caja de las cuentas que cuentan como liquidez, más los depósitos a plazo que
  vencen dentro del horizonte. El saldo negativo de una tarjeta de crédito resta.
- **Gastos previstos en el horizonte** = las fechas de tus partidas de gasto entre hoy y el final del
  horizonte (12 meses por defecto; se cambia en **Ajustes > Horizonte de los gastos previstos (meses)**).
- **Liquidez tras los gastos previstos** = liquidez actual − gastos previstos en el horizonte.

Los vencimientos de depósitos entran en su mes (también en el escenario conservador) y las cuotas de los
préstamos incluidos en la previsión cuentan como gasto previsto (ver [Préstamos](20-loans.md)).

La pestaña **Proyección** dibuja tres líneas, mes a mes:

- **Conservador**: solo resta los gastos previstos, como si no entrara nada.
- **Previsto**: suma los ingresos previstos y resta los gastos previstos.
- **Estimado**: al escenario previsto le añade los ingresos y gastos habituales que no están previstos. Salen de la
  estimación del presupuesto, calculada por categoría y mes: tiene en cuenta la época del año, los cargos que se
  repiten y la cuota completa de los préstamos, sin contar dos veces lo que ya cubre una partida. Hacen falta al menos
  tres meses completos de movimientos; con menos de 6, las cifras son provisionales. Si hay importes variables, se
  muestra además una banda.

Debajo de la gráfica, **Ingresos y gastos habituales no previstos** dice la media mensual que se ha sumado y si sale
de un [presupuesto](25-budget.md) que has aceptado o de la propuesta de Caudal.

Si una partida cambia algo que ya se repite, dilo en **A qué sustituye**. Si no lo dices, una partida sin contraparte
sustituye al cargo de su categoría que más se le parece, no a toda la categoría. Una partida que empieza más adelante
no cambia nada hasta su primer mes. Una partida puntual o ya terminada no oculta el historial de su categoría.

## Lo previsto y lo real

La antigua pantalla **Previsto frente a real** ya no existe: sus direcciones llevan al
[presupuesto del mes](25-budget.md). Allí, **Partidas previstas del mes** enseña, por partida, lo previsto, lo real y
la desviación (lo real menos lo previsto), y **Enlaces con tus movimientos** reúne las propuestas. Cada fecha se
compara con **un solo movimiento**, el que enlazas, no con todo lo que gastas en su categoría: una partida «Gastos
familiares» de 1.700,00 al mes no se compara con la suma de tus compras. Lo que está **Pendiente** no tiene desviación
hasta que lo enlazas o pasa su fecha sin movimiento (**Vencida**), y los totales tampoco la cuentan.

Caudal propone enlazar cada fecha
prevista con un movimiento que encaje por fecha, importe, divisa y, si los indicaste, cuenta, categoría y
contraparte. Nada se enlaza sin que lo aceptes; si hay varios candidatos, eliges tú. Puedes deshacer un
enlace o descartar una pareja. Enlazar no modifica ningún movimiento.

Si más tarde un movimiento enlazado se marca como **interno** o como traspaso entre tus cuentas, deja de contar
como real.

La **desviación media** compara lo real con lo previsto en los últimos 12 meses completos. Con menos de tres
meses con datos aparece «sin historial suficiente».

## Calendario

Los próximos 60 días, día a día, con los ingresos y gastos previstos. Lo que ya has cobrado o pagado lleva su marca y no suma. Las
cuotas de préstamo aparecen como gasto;
los vencimientos de depósitos se totalizan aparte, porque son dinero tuyo. Arriba figuran las fechas anteriores sin movimiento enlazado.
