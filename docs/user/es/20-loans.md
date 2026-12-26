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
es la misma del préstamo, y puedes cambiarla en un préstamo ya creado sin rehacer entregas ni revisiones.

Después, en la ficha, asocia los bienes que paga el préstamo: todos con su porcentaje de la deuda, o ninguno
para repartirla en proporción a su valor.

## Antes de guardar

Al completar el formulario, o con su botón, Caudal calcula sin guardar nada:

- al dar de alta o editar un préstamo, **la primera cuota y el total de intereses**, con la fecha de la última cuota;
- al registrar una revisión, **el tipo resultante** (con los mínimos, máximos o topes que se hayan aplicado) y la
  cuota antes y después;
- al añadir una amortización anticipada, una carencia o un cambio de plazo, **la diferencia de intereses y de
  plazo** frente al cuadro actual.

Si el cambio dejara cuotas ya enlazadas sin encajar, el cálculo lo avisa: deshaz antes esos enlaces.

## Revisiones de tipo

En la pestaña **Revisiones** escribes en cada fecha de revisión el valor del índice (Euríbor, SOFR u otro) o el
tipo que te comunica la entidad. Caudal nunca prevé un índice: las revisiones futuras usan el último tipo. Si pasa
una fecha sin valor, se mantiene el tipo y aparece un aviso. Con «avisar antes de una revisión» verás el aviso con
antelación.

## Eventos

En **Eventos** registras amortizaciones anticipadas (reduciendo cuota o plazo, con comisión opcional), periodos de
carencia (solo intereses) y cambios de plazo. Su fecha debe ser la de una cuota.

Al dar de alta el préstamo puedes indicar **cuotas solo de intereses al inicio**: es una carencia desde la firma,
que luego aparece en **Eventos** y puedes cambiar allí.

### Préstamos con entregas por fases (autoconstrucción)

Si el banco entrega el dinero por fases, pon como capital **el préstamo entero** y registra cada entrega
posterior en **Eventos** con el tipo **Entrega**, su fecha (cualquier día) y su importe. Lo que se entrega en la
firma es el capital menos la suma de las entregas posteriores.

- Solo se debe lo entregado: la deuda sube en la fecha de cada entrega.
- Los intereses de cada entrega se cuentan por días desde su fecha hasta la siguiente cuota.
- Durante una carencia solo se pagan intereses. Fuera de ella, una entrega recalcula la cuota a partir de la
  siguiente y mantiene la fecha de la última cuota (salvo que en esa cuota registres una amortización que
  reduzca el plazo: entonces se reduce el plazo).
- Compara el cuadro con los cargos reales: si no cuadra, corrige la entrega o la fecha, o registra el tipo
  aplicado en **Revisiones**.

El abono de una entrega en tu cuenta no es un ingreso: es dinero del préstamo. Para que no cuente como ingreso,
ponle la categoría **Entre cuentas propias** (o una regla que la asigne).

## Enlazar las cuotas

En **Patrimonio > Enlaces de cuotas** Caudal propone qué cargo de la cuenta corresponde a cada cuota (por fecha e
importe). Nada se enlaza sin que lo aceptes. Al enlazar, **solo los intereses y las comisiones cuentan como
gasto**; el capital no es gasto. Si el cargo difiere de lo previsto, Caudal lo marca y puedes registrar la revisión.
Tras confirmar un extracto de la cuenta de cargo, el resultado indica cuántas cuotas hay para enlazar.

Cuando ya hay cuotas enlazadas, Caudal prefiere los cargos con el mismo concepto que esas cuotas: un pago con
tarjeta o una transferencia de importe parecido ya no deja la cuota en duda. Un cargo del mismo préstamo con otro
concepto, como una comisión, no se prefiere. Por eso conviene enlazar a mano la primera cuota dudosa.

Mientras un movimiento esté enlazado no puedes cambiar su importe, divisa, cuenta ni tipo; deshaz antes el enlace.
En **Movimientos** aparece la etiqueta «cuota de préstamo».

## Previsión y sensores

Las cuotas futuras entran en la **Previsión** si el préstamo está incluido; si además tienes una partida prevista
para la misma cuota, **Previsión** avisa para que no se cuente dos veces, y te deja desactivarla o decir que es otro gasto. Una cuota
pagada antes de su fecha deja de estar prevista cuando la enlazas con su movimiento. Los vencimientos de depósitos se muestran en
su mes como dinero propio.

Los sensores MQTT de patrimonio neto, deuda pendiente y días hasta la próxima revisión están desactivados (ver
[Sensores MQTT](12-mqtt.md)).
