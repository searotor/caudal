# Préstamos y enlace de cuotas

En **Patrimonio > Préstamos** das de alta hipotecas y otros préstamos. Caudal calcula el cuadro de amortización a
partir de las condiciones que escribes; **no es el cuadro de tu banco**, y conviene compararlo con él (se exporta a
CSV y XLSX).

## Dar de alta un préstamo

El formulario tiene las condiciones (capital, fecha de firma, primer pago, número de cuotas, periodicidad,
sistema y base de cálculo), el tipo de interés, la cuenta de cargo y los titulares. Sistemas: francés (cuota
constante), alemán (capital constante), americano (solo intereses y capital al final) y los de EE. UU. de tipo fijo
y ARM. El tipo puede ser fijo, variable o mixto, con diferencial, periodicidad de revisión, mínimo y máximo (en los
ARM, sus tres topes).

Si las cuotas vencen el último día de cada mes (28 o 29 de febrero, 31 de marzo, 30 de abril...), marca
**Todas las cuotas el último día del mes**; se propone sola cuando la primera cuota cae en fin de mes. Puedes dar
de alta un préstamo firmado hace años: el cuadro empieza en la firma.

Algunos bancos calculan los intereses de las cuotas solo de intereses por días reales (Real/360) y los de las
cuotas completas con 30/360. Para ese caso, elige **Base de cálculo de las cuotas solo de intereses**. Por defecto
es la misma del préstamo, y puedes cambiarla en un préstamo ya creado sin rehacer disposiciones ni revisiones.

Después, en la ficha, asocia los bienes que paga el préstamo: todos con su porcentaje de la deuda, o ninguno
para repartirla en proporción a su valor.

## Antes de guardar

Al completar el formulario, o con su botón, Caudal calcula sin guardar nada:

- al dar de alta o editar un préstamo, **la primera cuota y el total de intereses**, con la fecha de la última cuota;
- al registrar una revisión, **el tipo resultante** (con los mínimos, máximos o topes que se hayan aplicado) y la
  cuota antes y después;
- al añadir una amortización anticipada, una carencia o un cambio de plazo, **la diferencia de intereses y de
  plazo** frente al cuadro actual. En una amortización ves además el capital que se reduce, los intereses hasta esa
  fecha, el cargo que debería llegarte y la cuota siguiente.

Si el cambio dejara cuotas ya enlazadas sin encajar, el cálculo lo avisa: deshaz antes esos enlaces.

## Revisiones de tipo

En la pestaña **Revisiones** escribes en cada fecha de revisión el valor del índice (Euríbor, SOFR u otro) o el
tipo que te comunica la entidad. Caudal nunca prevé un índice: las revisiones futuras usan el último tipo. Si pasa
una fecha sin valor, se mantiene el tipo y aparece un aviso. Con «avisar antes de una revisión» verás el aviso con
antelación.

## Eventos

En **Eventos** registras amortizaciones anticipadas, periodos de carencia (solo intereses), cambios de plazo y
disposiciones. Una carencia o un cambio de plazo empieza en la fecha de una cuota; una amortización o una disposición
puede ser cualquier día posterior a la firma.

Al dar de alta el préstamo puedes indicar **cuotas solo de intereses al inicio**: es una carencia desde la firma,
que luego aparece en **Eventos** y puedes cambiar allí.

### Amortizaciones anticipadas

Escribe la fecha, el importe, la comisión si la hay y si quieres reducir la cuota o el plazo. Si la fecha cae entre dos
cuotas, elige también cuándo cobra tu banco los **intereses hasta esa fecha**:

- **En la cuota siguiente**: todo el importe reduce la deuda y la cuota siguiente lleva los intereses de los dos tramos.
- **Al momento, descontados de lo aportado**: el importe paga antes los intereses y el resto reduce la deuda.
- **Al momento, en un cargo aparte**: todo el importe reduce la deuda y los intereses llegan en otro cargo.

Para **cancelar** el préstamo pulsa **Todo lo pendiente a esa fecha**. Los intereses se cobran siempre al momento y ya no
hay más cuotas. Durante una carencia puedes cancelar o reducir la cuota, pero no el plazo.

### Préstamos con disposiciones por fases (autoconstrucción)

Una disposición es cada parte del dinero que te entrega el banco. Si llega por fases, pon como capital **el préstamo
entero** y registra cada parte posterior en **Eventos** con el tipo **Disposición**, su fecha (cualquier día) y su
importe. La **disposición inicial**, la de la firma, no se escribe: es el capital menos las disposiciones posteriores.

- Solo se debe lo dispuesto: la deuda sube en la fecha de cada disposición.
- Los intereses de cada disposición se cuentan por días desde su fecha hasta la siguiente cuota.
- Durante una carencia solo se pagan intereses. Fuera de ella, una disposición recalcula la cuota a partir de la
  siguiente y mantiene la fecha de la última cuota (salvo que en esa cuota registres una amortización que
  reduzca el plazo: entonces se reduce el plazo).
- Compara el cuadro con los cargos reales: si no cuadra, corrige la disposición o la fecha, o registra el tipo
  aplicado en **Revisiones**.

### Vincular los movimientos de los eventos

La columna **Movimiento** de **Eventos** dice con qué abonos o cargos de tus cuentas se corresponde cada disposición y
cada amortización:

- **Propuesta**: hay un movimiento que encaja. Pulsa **Aceptar** o **Descartar**. Si hay varias disposiciones propuestas,
  un botón las vincula todas a la vez.
- **Varios posibles**: pulsa **Elegir** y decide tú.
- **Sin vincular**: no se ha encontrado ninguno. No es un error: el dinero pudo ir directo al vendedor. Con **Elegir el
  abono** o **Elegir los cargos** buscas tú entre los movimientos de 60 días antes y después, en cualquier cuenta con la
  divisa del préstamo, y marcas de uno a diez. Mientras marcas ves cuánto llevas y cuánto falta.

Nada se vincula sin que lo aceptes. Una vez vinculado:

- el abono de una **disposición** deja de contar como ingreso, porque es dinero del préstamo. No hace falta que le pongas
  ninguna categoría;
- de los cargos de una **amortización** o de una **cancelación**, solo los intereses y la comisión cuentan como gasto;
- ninguno de ellos, ni las cuotas vinculadas, sale como **Sin categorizar**: en **Movimientos** dice **No hace falta** y por
  qué. Puedes ponerles una categoría si quieres.

**Elegir otros** sustituye los movimientos vinculados y **Deshacer** quita el vínculo de todos los de ese evento. Una disposición
o una amortización vinculada no se puede eliminar sin deshacer antes el vínculo.

## Gastos

En la pestaña **Gastos** reúnes las comisiones y los gastos del préstamo: apertura, tasación, notaría, registro,
gestoría, impuestos, intermediario u otros. La fecha puede ser anterior a la firma, y caben hasta 100. Si al dar de
alta el préstamo escribes la **comisión de apertura**, se crea aquí como el primer gasto; después se cambia en esta lista.
Las comisiones de amortización se quedan en su evento.

En **Cómo se pagó** eliges una de estas dos opciones.

### Con un cargo aparte

Caudal propone el cargo si hay uno solo del mismo importe en la cuenta de cargo, a 7 días o menos. Con **Elegir los
cargos** buscas tú hasta 60 días antes y después, en cualquier cuenta con la divisa del préstamo, y marcas de uno a
diez. También puedes marcar una devolución: se resta de lo pagado.

**Vincularlo no cambia ninguna cifra.** El cargo sigue contando en su categoría, y si no tiene ninguna sigue pendiente
de ponérsela. Si lo pagado no coincide con lo que escribiste, se dice la diferencia y puedes pulsar **Usar lo pagado**.
El movimiento no se bloquea: si lo cambias o lo eliminas, se ve en el gasto.

### Descontado de una disposición

A veces el banco entrega menos dinero porque se queda un gasto. Por ejemplo, de un préstamo de 100.000 llegan 99.000 y
1.000 son la comisión de apertura. Elige entonces **Descontado de la disposición inicial**, o de la que sea: debes los
100.000, y los 1.000 son un gasto.

- Cuenta en **Comisiones bancarias**, en la fecha del abono, cuando vinculas la disposición en **Eventos**. Hasta entonces
  el gasto dice **Aún no cuenta**.
- Caudal busca el abono ya con el descuento. Si el dinero llegó sin la comisión de apertura y la tenías como cargo
  aparte, también lo propone y te lo dice: al aceptar, pasa a descontada.
- Si falta más dinero del que has escrito, **Eventos** dice cuánto queda **por explicar**. No se cuenta como gasto hasta que
  lo añades. Si falta menos, solo cuenta lo que falta.
- Una disposición con gastos descontados no se puede eliminar: cambia o elimina antes esos gastos.

### Cuánto cuesta el préstamo

La tarjeta **Coste del préstamo**, en la ficha, suma los intereses, las comisiones de amortización y estos gastos, y separa
lo de **hasta hoy** de lo **previsto**. De un gasto vinculado con sus cargos se suma lo pagado. Es el coste calculado por Caudal;
**no es la TAE**.

## Enlazar las cuotas

En **Patrimonio > Enlaces de cuotas** Caudal propone qué cargo de la cuenta corresponde a cada cuota (por fecha e
importe). Nada se enlaza sin que lo aceptes. Al enlazar, **solo los intereses y las comisiones cuentan como
gasto**; el capital no es gasto. Si el cargo difiere de lo previsto, Caudal lo marca y puedes registrar la revisión.
Tras confirmar un extracto de la cuenta de cargo, el resultado indica cuántas cuotas hay para
enlazar, y cuántas disposiciones y amortizaciones hay para vincular en **Eventos**: en **Enlaces de cuotas** solo están
las cuotas.

Cuando ya hay cuotas enlazadas, Caudal prefiere los cargos con el mismo concepto que esas cuotas: un pago con
tarjeta o una transferencia de importe parecido ya no deja la cuota en duda. Un cargo del mismo préstamo con otro
concepto, como una comisión, no se prefiere. Por eso conviene enlazar a mano la primera cuota dudosa.

Mientras un movimiento esté enlazado con una cuota o con un evento no puedes cambiar su importe, divisa, cuenta ni tipo; deshaz antes el enlace.
En **Movimientos** aparece una etiqueta que dice si es una cuota, una disposición, una amortización, una cancelación
o un gasto de préstamo. En una disposición se ve también la parte descontada.

## Previsión y sensores

Las cuotas futuras entran en la **Previsión** si el préstamo está incluido; si además tienes una partida prevista
para la misma cuota, **Previsión** avisa para que no se cuente dos veces, y te deja desactivarla o decir que es otro gasto. Una cuota
pagada antes de su fecha deja de estar prevista cuando la enlazas con su movimiento. Los vencimientos de depósitos se muestran en
su mes como dinero propio.

Los sensores MQTT de patrimonio neto, deuda pendiente y días hasta la próxima revisión están desactivados (ver
[Sensores MQTT](12-mqtt.md)).
