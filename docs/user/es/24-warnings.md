# Avisos de Caudal

Caudal avisa cuando un dato falta, no cuadra o necesita que lo mires. Este capítulo reúne los avisos de la
interfaz, con su texto exacto, y explica dónde sale cada uno, qué significa y qué puedes hacer. Describe la versión
`1.1.2`. Las letras «N» y «…» ocupan el lugar de un número, un nombre o una fecha.

Un aviso no cambia tus datos: Caudal te lo muestra y decides tú. Hay tres clases:

- **Informativo.** Explica cómo se ha hecho algo. No tienes que hacer nada.
- **Revisar.** Las cifras pueden no ser exactas hasta que lo mires.
- **Hay que actuar.** Falta algo que solo puedes dar tú: mientras tanto, una cifra queda fuera o un paso no se puede
  terminar.

Los **errores** (códigos que empiezan por `E_`) impiden una operación y no están aquí: los tienes en la
[tabla de códigos de error](16-troubleshooting.md#tabla-de-códigos-de-error). Los avisos del arranque del servidor
están en [Códigos de arranque](16-troubleshooting.md#códigos-de-arranque).

## Por dónde empezar

Si aparecen varios a la vez, este orden evita trabajo, porque unos arreglan otros:

1. Los **tipos de cambio** que faltan: dejan cuentas enteras fuera de las cifras.
2. Las **importaciones** que esperan en vista previa.
3. Los **traspasos y cargos** sin decidir: pueden contar un dinero dos veces.
4. Las **diferencias con el banco**.
5. Los **precios** por revisar o antiguos.
6. Las **categorías** y los **intereses** sin responder.

## Resumen: el recuadro «Avisos»

Solo aparece cuando hay algo que decir. El Resumen se recalcula al cambiar los datos, así que el aviso desaparece cuando se resuelve la causa.

Cada aviso enlaza con la pantalla donde se resuelve. Si trata de instrumentos, préstamos, bienes o índices concretos, nombra los tres primeros y dice cuántos más hay.

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Algunos precios están desactualizados. Los valores usan el último precio conocido.» | Resumen, recuadro **Avisos** | El último precio de una posición tiene más días hábiles de los fijados en **Ajustes > Días antes de considerar antiguo un precio** (5 de fábrica). | **Revisar.** Descarga los precios en **Carteras** o escribe uno a mano. Es normal en fondos que publican tarde. |
| «Faltan o están desactualizados algunos tipos de cambio.» | Resumen, recuadro **Avisos** | El tipo de cambio usado tiene más de 7 días, o falta el de alguna partida. | **Revisar.** Activa el Banco Central Europeo en **Sistema > Proveedores de precios**, o espera a la siguiente descarga. Ver [Precios](07-prices.md). |
| «Falta un tipo de cambio para …, así que las cuentas que lo necesitan quedan fuera de las cifras. Activa la fuente de tipos de cambio o espera a la siguiente descarga.» | Resumen, Cuentas y ficha de la cuenta | No hay ningún tipo para esa divisa. El patrimonio y las rentabilidades salen sin esas cuentas, es decir, más bajos. | **Hay que actuar.** Activa el Banco Central Europeo en **Sistema > Proveedores de precios**, o espera a la siguiente descarga. Ver [Precios](07-prices.md). |
| «Algunas posiciones no tienen precio y se valoran a coste o se dejan fuera.» | Resumen, recuadro **Avisos** | Hay una posición abierta sin ningún precio: se usa el de su última operación o su coste y, si tampoco hay, no suma. | **Hay que actuar.** En la ficha del instrumento, [asócialo a un proveedor](07-prices.md#asociar-un-instrumento-a-un-proveedor) o escribe un precio. |
| «Hay traspasos sin contrapartida.» | Resumen, recuadro **Avisos** | Hay una salida o una entrada de un traspaso entre fondos sin su otra mitad. Puede que falte por importar la otra cuenta. | **Revisar.** Importa la otra cuenta y empareja los dos lados en [Posibles traspasos](04-importing-files.md#posibles-traspasos). |
| «Un grupo de traspaso ya no cumple sus reglas y se ignora: sus patas cuentan como sin pareja. Deshazlo y emparéjalo de nuevo.» (`W_TRANSFER_GROUP_INVALID`) | Resumen, recuadro **Avisos** | Un traspaso en varias partes dejó de cumplir sus reglas porque cambió uno de sus movimientos. El aviso da los números. | **Hay que actuar.** Deshazlo en **Posibles traspasos > Aplicadas** y vuelve a emparejarlo. |
| «Hay N precios pendientes de revisión.» | Resumen, recuadro **Avisos** | Un precio nuevo se aleja más de un 25 % del anterior. No se usa mientras no decidas. | **Hay que actuar.** Compáralo con la fuente y acéptalo o descártalo en **Precios por revisar**. Ver [Precios en revisión](07-prices.md#precios-en-revisión). |
| «Hay N importaciones esperando en la vista previa.» | Resumen, recuadro **Avisos** | Subiste un fichero y no lo confirmaste ni lo descartaste. No se ha guardado ningún movimiento suyo. | **Hay que actuar.** Ábrelo en **Datos > Importar**, en el historial, y confirma o descarta. |
| «Hay N fuentes de precios con fallos.» | Resumen, recuadro **Avisos** | El último intento de descarga de esa fuente falló. Se sigue usando el último precio bueno. | **Revisar.** Espera un día. Si sigue, mira el código en la ficha del instrumento y consulta [Un precio no se actualiza](16-troubleshooting.md#un-precio-no-se-actualiza). |
| «N instrumentos no se actualizan porque su proveedor de precios está desactivado.» | Resumen, recuadro **Avisos** | Tienen fuente, pero su proveedor está apagado. | **Hay que actuar.** Actívalo en **Sistema > Proveedores de precios**, o pon otra fuente. |
| «Hay N conciliaciones con diferencias pendientes.» | Resumen, recuadro **Avisos** | La última comprobación de una cuenta con el banco no cuadra. | **Hay que actuar.** Ábrela en **Datos > Conciliación** y sigue [Resolver una diferencia](06-reconciliation.md#resolver-una-diferencia). |
| «Se acerca una revisión de tipo.» | Resumen, lista y ficha del préstamo | Faltan menos días de los que pusiste en el préstamo para avisarte de su revisión de tipo. | **Informativo.** Cuando la entidad te comunique el tipo, anótalo en la pestaña **Revisiones**. |
| «Ha pasado una revisión de tipo sin el valor del índice; se mantiene el tipo anterior.» | Resumen, lista y ficha del préstamo | La fecha de la revisión ya pasó y no has escrito el índice ni el tipo nuevo. Las cuotas y la deuda se calculan con el anterior. | **Hay que actuar.** Anota la revisión. Ver [Revisiones de tipo](20-loans.md#revisiones-de-tipo). |
| «La deuda de un bien supera su valor.» | Resumen, recuadro **Avisos** | Los préstamos enlazados a un bien suman más que su valor estimado. Puede ser real o venir de una valoración antigua. | **Revisar.** Comprueba la valoración del bien y sus préstamos enlazados. |
| «N cuotas de préstamo de los últimos 60 días sin enlazar con su cargo.» | Resumen, recuadro **Avisos** | Hay cuotas vencidas sin el cargo del banco que las paga. Sin enlace, el capital amortizado cuenta como gasto. | **Revisar.** Enlázalas en **Patrimonio > Enlaces de cuotas**. Ver [Enlazar las cuotas](20-loans.md#enlazar-las-cuotas). |
| «N anticipos que estaban cerrados ya no suman cero.» | Resumen, recuadro **Avisos** | Se borró o se corrigió un movimiento de un anticipo cerrado, que vuelve a estar abierto. | **Hay que actuar.** Revísalo y ciérralo. Ver [Anticipos](25-budget.md#anticipos-a-justificar). |
| «N puntos de índice pendientes de revisión.» | Resumen, recuadro **Avisos** | Un dato descargado de un índice varía más de un 25 % y no se usa. | **Hay que actuar.** Acéptalo o recházalo en **Patrimonio > Índices**. |

## Resumen: el recuadro «Pendiente»

Es la lista de tareas. Cada línea enlaza con la pantalla donde se resuelve.

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «N movimientos sin categoría» | Resumen, recuadro **Pendiente** | Esos movimientos cuentan como ingreso o gasto, pero sin categoría. | **Revisar.** Asígnala o crea una regla. Ver [Categorías y reglas](09-categories-rules.md#pendientes-de-categoría). |
| «N posibles traspasos sin emparejar» | Resumen, recuadro **Pendiente** | En el último año hay movimientos que parecen un traspaso entre tus cuentas. Sin aceptarlo, inflan los ingresos y los gastos. | **Revisar.** Acepta o descarta cada propuesta en [Posibles traspasos](04-importing-files.md#posibles-traspasos). |
| «N cuentas con intereses de retención desconocida» | Resumen, recuadro **Pendiente** | Caudal no sabe si el banco te abona los intereses ya con la retención descontada. | **Hay que actuar.** Responde a la pregunta en **Patrimonio > Intereses**. Se contesta una vez por cuenta. |
| «N cuentas con intereses y retenciones que no cuadran en …» | Resumen, recuadro **Pendiente** | En una cuenta que cobra la retención aparte, la localizada no es la que corresponde a sus intereses. Hay una línea para este año y otra para el anterior. | **Revisar.** El enlace abre la tarjeta con los intereses que causan la diferencia. Ver [Intereses y retenciones que no cuadran](21-deposits.md#intereses-y-retenciones-que-no-cuadran). |
| «N vencimientos de depósito por confirmar» | Resumen, recuadro **Pendiente** | Ha llegado un ingreso que parece el vencimiento de un depósito. | **Hay que actuar.** Confírmalo en **Patrimonio > Depósitos**. Ver [El vencimiento](21-deposits.md#el-vencimiento). |
| «N carteras sin comprobar con el banco últimamente» | Resumen, recuadro **Pendiente** | Han pasado más de 3 meses, o el plazo que hayas puesto, desde la última comprobación, o nunca la has hecho. | **Revisar.** Pulsa **Comprobar** en la cuenta. El plazo se cambia en **Ajustes > Tolerancias de conciliación**; con 0 no avisa. |
| «Todavía no es fiable:»<br>«Los meses marcados con * pueden cambiar:» | Resumen, ahorro del mes y gráfico de los últimos 6 meses | Ese mes tiene movimientos sin categoría o posibles traspasos sin decidir, y el ahorro puede cambiar. | **Revisar.** Pulsa el enlace que lo acompaña: abre solo los movimientos de ese mes. |

## Presupuesto, anticipos y carteras

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Con este presupuesto gastarás … de tu patrimonio» o «Este mes gastarás … de tu patrimonio» | **Presupuesto del mes** | Los gastos del mes superan tus ingresos: la diferencia sale de lo que ya tenías ahorrado. | **Informativo.** Puede ser un mes caro. Si no lo es, baja algún importe. |
| «Pasado en …» | **Presupuesto del mes**, una categoría | Ya has gastado más que su importe. | **Informativo.** Toca la categoría para ver sus gastos o cambiar el importe. |
| «Te pasarías en …» | **Presupuesto del mes**, una categoría | A este ritmo, la categoría acabaría el mes por encima de su importe. | **Informativo.** Aún estás a tiempo de frenar. |
| «…: sin datos desde el ….» | **Presupuesto del mes**, al final | A una cuenta le faltan días y el mes se compara solo hasta ahí. | **Revisar.** Importa su extracto o pulsa **Está al día**. |
| «N movimiento parece la cuota de un préstamo y aún no está vinculado. El presupuesto ya lo cuenta como tal: solo los intereses son gasto.» | **Préstamos** | Hay un cargo que parece una cuota sin enlazar. | **Revisar.** Pulsa **Enlazar**. |
| «Se esperaba y no ha llegado, así que ya no se cuenta:» | **Presupuesto del mes**, al tocar la categoría | Un recibo previsto no ha aparecido. | **Revisar.** Comprueba que has importado el extracto. |
| «El último mes no entra en lo habitual porque a una cuenta le falta su final. Importa su extracto para contarlo.» | **Ajustar importes** | Una cuenta solo tiene datos hasta mitad de mes. | **Revisar.** Importa el extracto. |
| «Hay demasiados movimientos del mismo importe para compararlos todos con tus partidas y préstamos: algo puede contarse dos veces. Vincúlalos a mano.» | **Ajustar importes** | Caudal no puede emparejarlos todos solo. | **Revisar.** Enlázalos en **Previsión > Previsto y real**. |
| «Provisional» | **Ajustar importes** | Hay menos de 6 meses completos de movimientos. | **Informativo.** Las cifras se afinan con más meses. |
| «Ibas a cancelar … y se ha vuelto a cobrar: … el ….» | **Gastos recurrentes** | Llegó un cargo que habías marcado para cancelar. | **Hay que actuar.** Reclama a la empresa o cambia tu respuesta. |
| «Precio antiguo» | Cartera, **Dinero para aportar** | El precio usado no es reciente. | **Revisar.** Descarga los precios antes de dar la orden. |
| «Fuera del margen» | Cartera, **Reparto** | Una posición se separa de su objetivo más que el margen. | **Informativo.** Caudal no recomienda nada: la decisión es tuya. |

## Precios, tipos de cambio y carteras

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Precio antiguo» | Ficha del instrumento | El precio que se usa supera los días fijados en Ajustes. | **Revisar.** Pulsa la descarga de precios o escribe el de hoy. |
| «Sin precio: valorada con la última operación» | Ficha del instrumento | No hay ningún precio y se usa el de tu última compra o venta. | **Hay que actuar.** Asocia un proveedor o escribe un precio. |
| «Tipo de cambio antiguo» | Ficha del instrumento | El tipo de cambio tiene más de 7 días. | **Revisar.** Activa el Banco Central Europeo en **Sistema > Proveedores de precios**, o espera a la siguiente descarga. Ver [Precios](07-prices.md). |
| «Con fallos»<br>«Sin fuente» | Carteras, columna **Fuente de precios** | «Con fallos»: todas las fuentes del instrumento fallan. «Sin fuente»: no tiene ninguna. | **Revisar.** Usa los filtros de la parte superior para verlos juntos. Un instrumento sin fuente admite precios a mano o por CSV. |
| «Proveedor desactivado»<br>«Precio antiguo» | Carteras, columna **Fuente de precios** | «Proveedor desactivado»: nadie descarga sus precios. «Precio antiguo»: la fuente contesta, pero sin precios recientes. | **Revisar.** Activa el proveedor. Si el precio es antiguo, espera unos días o añade una segunda fuente. |
| «Pendiente de confirmación» | Ficha del instrumento, **Fuentes de precios** | Hay una fuente propuesta que no se usa hasta que un administrador la confirma. | **Hay que actuar.** Comprueba que es el mismo producto y la misma divisa, y confírmala. |
| «N precios saltan más de un 25 por ciento y esperan tu revisión en la página de su instrumento.» | Tras descargar precios | Esos precios se guardan aparte y no se usan. | **Hay que actuar.** Revísalos en la ficha de cada instrumento. |
| «Algunos proveedores han fallado:»<br>«Se alcanzó el límite diario de peticiones de:» | Tras descargar precios | El proveedor no respondió bien, o has llegado al máximo diario de peticiones. | **Informativo.** Vuelve a probar mañana. El límite está en **Proveedores de precios**. |
| «No hay precios nuevos: los proveedores han contestado, pero no tienen nada más reciente.» | Tras descargar precios | Ya tienes lo último que ofrecen. | **Informativo.** Nada. |
| «No se ha descargado ningún precio: no se ha podido preguntar a ningún proveedor.» | Tras descargar precios | Debajo dice el motivo de cada proveedor. | **Revisar.** Mira las tres filas siguientes. |
| «No se ha preguntado porque el proveedor está desactivado. Actívalo en Sistema > Proveedores de precios: …» | Tras descargar precios | El proveedor está apagado, o Caudal lo apagó porque rechazó la clave. | **Hay que actuar.** Actívalo; si rechazó la clave, escríbela otra vez. |
| «Todavía no se pregunta por algunos instrumentos porque ha fallado varias veces seguidas: …» | Tras descargar precios | Caudal espera unos días antes de insistir. | **Revisar.** Mira el fallo en la ficha del instrumento. |
| «No se vuelve a preguntar hoy, para dejar peticiones a la descarga diaria: …» | Tras descargar precios | Quedan pocas peticiones de tu plan. | **Informativo.** La descarga diaria preguntará. |
| «Nada que descargar: un instrumento solo se descarga con una fuente de precios confirmada y activa, y con una posición abierta o en la lista de seguimiento.» | Tras descargar precios | Ningún instrumento cumple las condiciones para descargarse. | **Revisar.** Confirma una fuente, o pon el instrumento en seguimiento. |
| «La descarga de precios está desactivada. Actívala en los ajustes.» | Tras descargar precios | La descarga está apagada en Ajustes. | **Hay que actuar.** Actívala si quieres precios automáticos. |
| «Interfaz no oficial»<br>«Sin clave» | **Proveedores de precios** | El proveedor no ofrece una interfaz oficial y puede dejar de funcionar, o exige una clave que no has puesto. | **Informativo.** Escribe la clave si vas a usarlo. |
| «Los desdoblamientos de un instrumento no coinciden entre cuentas, así que no se pueden calcular las posiciones. Los instrumentos se listan abajo.»<br>«Los desdoblamientos de este instrumento no coinciden entre cuentas, así que no se pueden calcular la posición, el gráfico ni la rentabilidad. Revisa los desdoblamientos de cada cuenta.» | Carteras y ficha del instrumento | El mismo desdoblamiento está anotado con distinta fecha o proporción en dos cuentas. | **Hay que actuar.** Corrige en **Movimientos** el desdoblamiento equivocado. |
| «Fuera de las cifras por falta de un tipo de cambio» | Carteras | Grupo con los instrumentos de las cuentas que no se pueden valorar. | **Hay que actuar.** Activa el Banco Central Europeo en **Sistema > Proveedores de precios**, o espera a la siguiente descarga. Ver [Precios](07-prices.md). |
| «Poco fiable» | Resumen e instrumento, tabla de rentabilidades | Algún día del periodo el valor de partida era negativo y el porcentaje no es representativo. | **Revisar.** Busca movimientos que falten al principio del periodo. Fíjate en la ganancia en euros, no en el porcentaje. |
| «Algunas posiciones en tránsito aún no tienen coste conocido: se cuenta su valor, pero no su coste ni su ganancia.» | Carteras | Un traspaso ha salido de un fondo y aún no ha entrado en el otro. | **Informativo.** Importa la entrada cuando la publique tu entidad. |

## Importar ficheros

Salen en la vista previa, antes de guardar nada, junto a su código. Ver [Revisar la vista previa](04-importing-files.md#paso-2-revisar-la-vista-previa).

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Este fichero no es del tipo para el que se hizo el perfil elegido. Por ejemplo, el .xls de un banco suele ser una página web, y un perfil hecho con el fichero convertido a .xlsx no lo lee.» | **Datos > Importar**, al elegir el fichero | El fichero y el perfil son de tipos distintos. | **Hay que actuar.** Pulsa **Adaptar el perfil a este fichero**: crea una copia y no cambia el original. |
| «La deduplicación descarta el … de las filas (W_DEDUPE_HIGH). Suele significar que el fichero se solapa con una importación anterior. Revisa los recuentos de arriba antes de continuar.» | Vista previa de la importación | Más del 1 % de las filas ya estaba en Caudal. Es normal si los extractos se solapan; no lo es si has subido el mismo fichero dos veces. | **Hay que actuar.** Mira cuántas filas son nuevas y marca **Lo he visto y quiero continuar**. Las repetidas no se guardan otra vez. |
| «Esta fila es idéntica a otra del fichero y se conservó como un movimiento aparte.» (`W_DEDUPE_ORDINAL`) | Vista previa de la importación | El fichero trae dos filas iguales, por ejemplo dos cafés del mismo precio el mismo día. | **Revisar.** Si es una repetición del banco, excluye una de las dos. |
| «La cuenta ya tiene un saldo inicial de una importación anterior, con fecha posterior al inicio de este extracto (W_OPENING_MOVABLE). Si no lo mueves, el saldo inicial de este fichero no se crea y el saldo puede no cuadrar. Si este extracto empieza en cero, moverlo lo quita.» | Vista previa de la importación | Importas un extracto más antiguo que el primero que cargaste. | **Hay que actuar.** Marca **Mover el saldo de apertura al inicio de este extracto**. Ver [Un extracto más antiguo](04-importing-files.md#un-extracto-más-antiguo-después-de-uno-reciente). |
| «El saldo de apertura de N cuenta(s) se moverá al inicio de este extracto al confirmar la importación.» | Vista previa de la importación | Has marcado la opción anterior. | **Informativo.** Nada: se hace al confirmar. |
| «Se mantiene el saldo inicial anterior de la cuenta: este fichero acaba antes de esa apertura, así que moverla perdería los movimientos entre el final del fichero y la apertura. Importa un extracto que llegue hasta esa fecha para moverla.» (`W_OPENING_GAP`) | Vista previa de la importación | Queda un hueco sin movimientos entre este fichero y la apertura que ya tenías. | **Revisar.** Importa también el extracto que cubre ese hueco. |
| «No se creó el saldo inicial que el perfil genera a partir de la primera fila porque la cuenta ya tiene movimientos. Comprueba que el saldo de la cuenta es correcto.» (`W_OPENING_SKIPPED`) | Vista previa de la importación | La cuenta ya tenía movimientos y no se crea otra apertura. | **Revisar.** Compara el saldo con el del banco después de confirmar. |
| «El coste de adquisición de esta posición inicial es una estimación.» (`W_OPENING_COST_ESTIMATED`) | Vista previa de la importación | El fichero da unidades y valor, pero no lo que te costaron. La plusvalía de esa posición no es fiable. | **Revisar.** Escribe el coste real en el movimiento. Ver [Costes estimados](06-reconciliation.md#costes-estimados). |
| «Comprobación de saldo omitida: el perfil no indica si las filas van de la más antigua a la más reciente o al revés (orden de la tabla). Indícalo en el perfil para detectar filas que faltan o están duplicadas.» (`W_BALANCE_CHECK_SKIPPED`) | Vista previa de la importación | Sin ese dato, Caudal no puede comprobar que los saldos del fichero encadenan bien. | **Revisar.** Indica el orden de la tabla en el [perfil](05-import-profiles.md). |
| «El precio difiere mucho del anterior. Comprueba que es correcto.» (`W_PRICE_JUMP`)<br>«N precios varían más de un 25 % y se guardarán para revisarlos.» | Vista previa de la importación y de los precios en CSV | El fichero trae precios muy distintos del anterior. Puede ser un error de coma decimal o de divisa. | **Revisar.** Compáralos con la fuente. Se guardan sin usarse hasta que los aceptes. |
| «Se mantuvo el precio ya guardado para ese día en lugar del que trae el fichero.» (`W_PRICE_KEPT`) | Vista previa de la importación | Ya había un precio para ese día. | **Informativo.** Nada. |
| «El importe se calculó a partir de las unidades y el precio porque el fichero no trae importe en esta fila.» (`W_AMOUNT_COMPUTED`) | Vista previa de la importación | El importe puede diferir en céntimos del que cobró tu entidad, por redondeos o comisiones. | **Revisar.** Compáralo con el justificante de la operación. |
| «Esta fila se corrigió o eliminó a mano en una importación anterior de este fichero, así que no se vuelve a importar.» (`W_ROW_EDITED_EARLIER`) | Vista previa de la importación | Caudal respeta la corrección que hiciste la otra vez. | **Informativo.** Nada. |
| «Esta fila parece un movimiento que ya tienes, escrito de otra forma. Di en Posibles duplicados si es el mismo.» (`W_POSSIBLE_DUPLICATE`)<br>«Quedan N filas por decidir antes de confirmar.» | Vista previa de la importación | Coinciden la cuenta, las fechas y el importe, y el texto solo cambia en la puntuación, los espacios o las mayúsculas. | **Hay que actuar.** Di si es el mismo o si son distintos. Ver [Posibles duplicados](04-importing-files.md#posibles-duplicados). |
| «Tienes demasiados movimientos con las mismas fechas y los mismos importes que las filas de este fichero, así que Caudal no busca aquí posibles duplicados. Comprueba tú si el fichero se solapa con otra importación.» (`W_POSSIBLE_TRUNCATED`) | Vista previa de la importación | Hay más de 20 000 movimientos parecidos, y compararlos todos tardaría demasiado. | **Revisar.** Compara las fechas del fichero con las de tus importaciones anteriores. Los duplicados exactos se siguen detectando. |
| «N filas se omiten porque ya dijiste en una importación anterior que son movimientos que ya tienes.» | Vista previa de la importación | Respondiste «Es el mismo» para ese texto en otra importación. | **Informativo.** Si te equivocaste, abre la lista y pulsa **Son distintos: importarlo**. Ver [Posibles duplicados](04-importing-files.md#posibles-duplicados). |
| «Se han descartado algunas decisiones de la vista previa porque sus filas han cambiado. Revísalas de nuevo.» (`W_DECISION_DROPPED`) | Vista previa de la importación | Has cambiado filas después de decidir sobre ellas. | **Hay que actuar.** Repasa las decisiones de la vista previa antes de confirmar. |
| «Se ignoró un valor porque ese campo no se aplica a este tipo de fila.» (`W_FIELD_IGNORED`)<br>«La celda contiene una fórmula; nunca se calcula y se leyó su texto tal cual.» (`W_FORMULA_NOT_EVALUATED`)<br>«El texto tenía caracteres ocultos de control de dirección; se han eliminado.» (`W_BIDI_CHARS`)<br>«Un texto era más largo de lo que admite el campo y se ha cortado (descripciones a 500 caracteres, contrapartes y nombres a 120, referencias a 100). No hace falta hacer nada salvo que te importe el texto cortado.» (`W_TEXT_TRUNCATED`) | Vista previa de la importación | Caudal ha limpiado o dejado fuera algo del fichero por seguridad o porque no hacía falta. | **Informativo.** Nada, salvo que eches en falta ese dato. Una celda con fórmula se puede corregir en la pestaña **Fichero**. |
| «El fichero es demasiado grande para editarlo aquí (más de 50.000 filas o 32 MiB). Puedes importarlo como siempre.» (`W_GRID_UNAVAILABLE`) | Vista previa, pestaña **Fichero** | Solo afecta a la edición: la importación funciona igual. | **Informativo.** Si necesitas corregir filas, descarga el extracto en periodos más cortos. |
| «Todavía no se puede confirmar: corrige los errores, resuelve los pendientes o reconoce los avisos de arriba.» | Vista previa, paso 3 | Queda algún error, decisión o casilla por marcar. | **Hay que actuar.** Sube por la página y resuelve lo que está señalado. Ver [La importación no se puede confirmar](16-troubleshooting.md#la-importación-no-se-puede-confirmar). |
| «N cuotas de préstamo para enlazar.» | Tras importar | Entre lo importado hay cargos que parecen cuotas de tus préstamos. | **Hay que actuar.** Pulsa **Abrir los enlaces de cuotas**. |

## Traspasos y cargos internos

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «N compras y ventas de este fichero toman su efectivo de esta cuenta de liquidación y sus cargos del banco aún no están decididos:» | Vista previa, paso 3 | La compra ya descuenta el dinero de la cuenta de liquidación. Si el cargo del banco también está importado, se resta dos veces. | **Hay que actuar.** Al confirmar, acepta las propuestas seguras que te ofrece la página. |
| «Alrededor de las fechas de esta importación quedan posibles traspasos y cargos sin decidir, también entre movimientos que ya estaban guardados:» | Tras importar | Hay parejas propuestas sin decidir cerca de esas fechas. El aviso las reparte en seguras, dudosas y con varios candidatos. | **Hay que actuar.** Aplica las seguras con el botón y revisa las demás una a una. |
| «Hay N propuestas más sin decidir antes del …, fuera de esta ventana.» | **Datos > Posibles traspasos** | Quedan propuestas de fechas anteriores a las que estás viendo. | **Hay que actuar.** Pulsa el enlace con las fechas. |
| «Dudosa»<br>«Dudosa: diferencia del … % entre los dos lados.» | Vista previa y **Posibles traspasos** | La pareja es probable, pero los importes no coinciden del todo. | **Revisar.** Compara fechas e importes. Para aceptarla hay que marcar la casilla de que lo has comprobado. |
| «Hay demasiadas combinaciones posibles en esta ventana, así que no se propone ningún traspaso de valores. Elige una ventana más corta.» | **Posibles traspasos** | Hay demasiados movimientos parecidos para proponer parejas con seguridad. | **Hay que actuar.** Acorta las fechas **Desde** y **Hasta**. |
| «La ventana no es válida: el inicio no puede ser posterior al fin, y abarca como máximo 30 años. Cambia las fechas y vuelve a buscar.» | **Posibles traspasos** | Las fechas están al revés o abarcan demasiado. | **Hay que actuar.** Corrige las fechas y busca de nuevo. |

## Comprobar con el banco y conciliar

La **Revisión interna** muestra ocho líneas, cada una con **Correcto** o **Revisar** y un número. «Correcto» significa que esa comprobación no ha encontrado nada. Ver [Comprobar con el banco](06-reconciliation.md#comprobar-con-el-banco).

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Unidades por debajo de cero» | Cuenta, **Comprobar**, Revisión interna | Se vendieron más participaciones de las que constan: falta una compra o la posición inicial. | **Hay que actuar.** Importa el histórico que falta. Es lo primero que hay que arreglar, porque impide el resto. |
| «Traspasos sin contrapartida emparejada» | Cuenta, **Comprobar**, Revisión interna | Hay propuestas de traspaso sin decidir o un traspaso sin pareja en esta cuenta. | **Revisar.** El enlace abre **Posibles traspasos**. |
| «Cargos que pueden estar contados dos veces» | Cuenta, **Comprobar**, Revisión interna | Un cargo del banco y una compra de valores parecen el mismo dinero. | **Revisar.** Acepta el cargo interno si lo son. |
| «Posibles movimientos duplicados de importaciones distintas» | Cuenta, **Comprobar**, Revisión interna | Dos importaciones distintas trajeron un movimiento igual. | **Revisar.** Compáralos con el extracto y borra el que sobre. Dos cargos iguales también pueden ser reales. |
| «Instrumentos sin precio»<br>«Instrumentos con un precio antiguo» | Cuenta, **Comprobar**, Revisión interna | El valor de esas posiciones no está al día. | **Revisar.** El enlace abre **Carteras**, donde puedes descargar o escribir precios. |
| «Diferencias con el último extracto o las últimas cifras» | Cuenta, **Comprobar**, Revisión interna | La última comprobación guardada tiene líneas que no cuadran. | **Hay que actuar.** Ábrela en **Conciliación**. |
| «Valores diarios guardados que no coinciden con los movimientos» | Cuenta, **Comprobar**, Revisión interna | El valor guardado para los gráficos no es el que dan hoy los movimientos. | **Informativo.** Suele corregirse con la tarea diaria. Si dura más de un día, comunícalo. |
| «Ahora no se puede revisar: falta un tipo de cambio.» | Cuenta, **Comprobar**, Revisión interna | Sin el tipo de cambio no se puede calcular la cuenta. | **Hay que actuar.** Activa el Banco Central Europeo en **Sistema > Proveedores de precios**, o espera a la siguiente descarga. Ver [Precios](07-prices.md). |
| «Toca volver a comprobar» | Ficha de la cuenta | Ha vencido el plazo para comparar esta cuenta con el banco. | **Revisar.** Pulsa **Comprobar**. |
| «Difiere» | Conciliación y ficha de la cuenta | El saldo o las unidades del banco no son los que calcula Caudal. Suele faltar un movimiento o la posición inicial. | **Hay que actuar.** Busca lo que falta. Si el banco tiene razón, usa **Saldar con un ajuste**. |
| «Falta en Caudal» | Detalle de la conciliación | El banco tiene una posición que Caudal no conoce. | **Hay que actuar.** Importa sus operaciones o usa **Usar como posición inicial**. |
| «Falta en el fichero» | Detalle de la conciliación | Caudal tiene una posición que no está en el fichero. | **Revisar.** Mira si falta una venta o si el fichero no trae todas tus posiciones. |
| «El valor difiere» | Detalle de la conciliación | Las unidades cuadran, pero el valor no: el banco usó otro precio u otra fecha. | **Informativo.** Nada, si las unidades cuadran. |

## Intereses y retenciones

Caudal localiza las retenciones que aplicó la entidad. No calcula lo que te toca pagar en tu declaración. Ver [Depósitos e intereses](21-deposits.md#pantalla-de-intereses).

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «¿Estos intereses llegan ya netos, con la retención descontada?» | **Patrimonio > Intereses**, Por cuenta | No se ha encontrado ninguna retención en esa cuenta y Caudal no lo adivina. | **Hay que actuar.** Mira un apunte de intereses en tu banco y responde **Sí** o **No, en bruto**. Lo puedes cambiar después. |
| «Intereses tal como los ingresó el banco: no sé si ya llevan la retención en N cuentas.» | Resumen, Intereses cobrados | Es la misma pregunta, contada por cuentas. | **Hay que actuar.** Pulsa **Responder en la pantalla de intereses**. |
| «Intereses y retenciones que no cuadran»<br>«No cuadra con la retención habitual» | **Intereses**: tarjeta de **Totales** y fila de **Cada interés y su retención** | Con el porcentaje de **Ajustes > Impuestos**, la retención esperada no coincide con la localizada. No sale en cuentas marcadas como netas o en bruto. | **Revisar.** Pulsa **Revisar este interés** y elige: **Usar este cargo**, **Este cargo es correcto** o **No llevó retención**. Lo que decidas se guarda y no se vuelve a avisar. |
| «Un cargo parece su retención, pero está en otra categoría.»<br>«Parece la retención de un interés, pero está en otra categoría.» | **Intereses**: en el interés y en la fila del propio cargo | El cargo de la retención está en «Intereses de cuentas» y resta de los intereses. Caudal no lo cambia solo. | **Hay que actuar.** Si lo es, pulsa **Poner el cargo en «Impuestos»**, o elige la subcategoría si las tiene. |
| «Interés devuelto o corregido» | **Intereses**, Cada interés y su retención | Hay un cargo en «Intereses de cuentas»: normalmente, intereses que el banco te abonó de más y ha recuperado. Resta del total. | **Informativo.** Nada, si es eso. Si es otra cosa, cámbiale la categoría en **Movimientos**. |
| «Retención inusual» | **Intereses**, Cada interés y su retención; y **Depósitos** | La retención se aparta de la habitual más de 0,02 y más de medio punto del interés. No sale en lo que has elegido tú ni donde ya aparece «No cuadra con la retención habitual». | **Revisar.** Comprueba que el cargo elegido es el bueno y cámbialo si no lo es. Si tu porcentaje es otro, ponlo en **Ajustes > Impuestos**. |
| «No se ha encontrado cargo» | **Intereses**, Cada interés y su retención | No hay un cargo que encaje con ese interés. Es lo normal si llega ya neto. | **Revisar.** Si el banco la cobra aparte, elige el cargo en **Cambiar la retención**. |
| «Entidad extranjera: no se conoce su porcentaje habitual. Añade una regla para esta cuenta en Ajustes.» | **Intereses**, Cada interés y su retención | La entidad es de otro país y no se le aplica el porcentaje del tuyo. | **Informativo.** Añade una regla de esa cuenta si quieres que Caudal la compruebe. |
| «No hay país indicado, así que no se espera ningún porcentaje habitual.»<br>«Elige tu país en los ajustes generales de arriba para usar las reglas de un país.» | **Intereses** y **Ajustes > Impuestos** | Sin país, Caudal no sabe qué retención es la habitual. | **Informativo.** Elige tu país en **Ajustes > General**. |

## Depósitos

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Falta el ingreso del vencimiento» | **Patrimonio > Depósitos** | El depósito ya venció y no consta el ingreso con el capital y los intereses. | **Hay que actuar.** Importa el extracto de esa fecha y confirma el ingreso propuesto. |
| «Encajan varios ingresos» | **Depósitos**, vencimientos por confirmar | Más de un ingreso podría ser el vencimiento. | **Hay que actuar.** Elige el correcto por fecha e importe. |
| «Solo se muestran las retiradas más recientes. Afina la búsqueda para ver el resto.» | **Marcar depósitos** | Hay más retiradas de las que caben en la lista. | **Informativo.** Limita la cuenta o las fechas. |

## Préstamos, bienes e índices

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Difiere del cuadro»<br>«El cargo difiere de la cuota prevista.» (`W_LOAN_PAYMENT_DIFFERS`) | Ficha del préstamo y **Enlaces de cuotas** | El banco cobró una cuota distinta de la calculada en más de un céntimo. Suele indicar una revisión de tipo o una amortización sin anotar. | **Revisar.** Anota la revisión o el evento que falta. |
| «No se pudo reducir el plazo, así que se ha recalculado la cuota.» (`W_LOAN_TERM_NOT_REDUCED`) | Ficha del préstamo | La amortización anticipada pedía acortar el plazo y no era posible. | **Revisar.** Compara la cuota nueva con la que te comunique la entidad. |
| «La disposición inicial ya no existe, porque las que has registrado suman todo el préstamo. Los gastos que se descontaban de ella han pasado a «con un cargo aparte».» (`W_LOAN_COSTS_CHARGED`) | Ficha del préstamo, al guardar el préstamo o un evento | Las disposiciones que has registrado suman todo el préstamo, así que en la firma no se entrega nada. Sus gastos se conservan, pero ya no como descontados de ella. | **Revisar.** Si el banco los descontó de otra disposición, cambia **Cómo se pagó**. Ver [Gastos](20-loans.md#gastos). |
| «Hay demasiados movimientos para proponer enlaces. Elige un periodo más corto.» (`W_LOAN_LINK_TRUNCATED`) | **Enlaces de cuotas** | El periodo tiene demasiados movimientos. | **Hay que actuar.** Acorta las fechas. |
| «Deuda mayor que el valor» | **Patrimonio neto** y ficha del bien | El bien tiene más deuda que valor estimado. | **Revisar.** Actualiza la valoración si es antigua. |
| «No hay valor para esta fecha: añade una valoración o un precio de adquisición.» (`W_ASSET_NO_VALUE`) | Ficha del bien | El bien no suma en el patrimonio neto en esa fecha. | **Hay que actuar.** Añade una valoración o el precio de adquisición. Ver [Bienes](19-assets-net-worth.md#bienes). |
| «El índice no tiene punto para esta fecha; se mantiene el último valor conocido.» (`W_INDEX_MISSING`) | Ficha del bien | El bien se revaloriza con un índice que aún no ha publicado ese periodo. | **Informativo.** Nada: se actualiza cuando salga el dato. |
| «Puntos en revisión»<br>«Por revisar» | **Patrimonio > Índices** | Un dato del índice varía más de un 25 % y no se usa. | **Hay que actuar.** Acéptalo o recházalo en la ficha del índice. |

## Categorías, previsión e informes

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Sin categorizar» | **Movimientos** | El movimiento no tiene categoría. | **Revisar.** Asígnala en la propia fila. |
| «Revisar» | **Movimientos** y **Pendientes de categoría** | La categoría sugerida tiene poca seguridad. | **Revisar.** Compruébala antes de aceptarla. Ver [Sugerencias](09-categories-rules.md#sugerencias-de-categoría). |
| «Siguen directamente en categorías que ahora tienen subcategorías: …» | **Categorías y reglas** | Esos movimientos, reglas o partidas son de antes de crear la subcategoría. Los informes los suman igual. | **Revisar.** Pulsa **Reasignarlos** y elige su subcategoría. Ver [Categorías](09-categories-rules.md#una-categoría-con-subcategorías-solo-suma). |
| «Falta la subcategoría» | **Categorías y reglas**, en una regla | La regla apunta a una categoría que ahora tiene subcategorías, así que no asigna nada. | **Hay que actuar.** Edítala y elige una subcategoría. |
| «En la previsión, la cuota de … aparece dos veces: la añade el préstamo y también tu partida …. Tus saldos y gastos reales no cambian.» (`W_LOAN_PLANNED_DUPLICATE`) | **Previsión**, Proyección y Partidas | La cuota ya entra sola en la previsión y además la tienes apuntada como partida. No afecta a tus saldos, a tus gastos ni al préstamo. | **Hay que actuar.** Pulsa **Desactivar la partida**, o **Son gastos distintos** si no es la misma cuota. |
| «N fechas previstas tienen un movimiento que parece el suyo. Hasta que los enlaces, cuentan dos veces: en tu saldo y como previstas.» | **Previsión**, Proyección | Algo previsto ha llegado antes de su fecha o en su día, y Caudal aún no sabe que es ese movimiento. | **Hay que actuar.** Pulsa **Enlazar** y acepta la propuesta. |
| «Caudal usa por dentro la categoría «…» (intereses, retenciones, préstamos o dinero entre tus cuentas) y está archivada: no puedes elegirla en movimientos nuevos.» | **Categorías y reglas** | La archivaste con una versión anterior a la 1.0.1. Desde entonces no se pueden archivar. | **Revisar.** Pulsa **Restaurar**. |
| «Vencida» | **Previsión** | Una partida prevista ya debía haber llegado y no hay un movimiento enlazado. | **Revisar.** Importa el extracto, enlaza el movimiento o corrige la partida. |
| «Fuera de calendario» | **Previsión**, enlaces aplicados | El enlace es de una fecha que ya no está en el calendario de la partida, porque la cambiaste. | **Revisar.** Deshaz el enlace si ya no corresponde. |
| «Algunas partidas están en una divisa sin tipo de cambio y quedan fuera.» (`W_PLANNED_FX_MISSING`) | **Previsión** | Esas partidas no suman en las cifras previstas. | **Hay que actuar.** Activa el Banco Central Europeo en **Sistema > Proveedores de precios**, o espera a la siguiente descarga. Ver [Precios](07-prices.md). |
| «No hay historial suficiente (tres meses completos) para el escenario estimado.» (`W_FORECAST_SHORT_HISTORY`) | **Previsión**, escenario estimado | Llevas poco tiempo con datos. Los otros escenarios sí funcionan. | **Informativo.** Importa más histórico o espera. |
| «Hay demasiados movimientos para buscar los recurrentes.» (`W_RECUR_TRUNCATED`)<br>«Hay demasiados movimientos en este periodo. Elige uno más corto.» (`W_LINK_TRUNCATED`) | **Previsión** | Hay más movimientos de los que se pueden comparar a la vez. | **Revisar.** Donde se pueda elegir el periodo, acórtalo. Puedes crear las partidas a mano. |
| «El periodo no ha terminado: las cifras son parciales.» (`W_REPORT_IN_PROGRESS`) | **Informes** | El mes, trimestre o año aún no ha acabado. | **Informativo.** No lo compares con periodos completos. |
| «Al filtrar por titular, las cuentas sin titulares quedan fuera.» (`W_REPORT_UNASSIGNED_ACCOUNTS`) | **Informes**, al filtrar por titular | Alguna cuenta no tiene titular y no entra en el informe. | **Revisar.** Asigna los titulares en la ficha de la cuenta. |

## Perfiles y catálogo

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Sin verificar» | **Datos > Perfiles** | El perfil viene de fuera o se ha editado, y nadie lo ha comprobado con un fichero real en tu instalación. | **Hay que actuar.** Verifícalo con un fichero tuyo. Ver [Verificar un perfil](05-import-profiles.md#verificar-un-perfil). |
| «Los perfiles del catálogo son contribuciones sin garantía. Son datos, no código, y cada uno se añade sin verificar: pruébalo con un fichero tuyo antes de fiarte.» | **Catálogo de perfiles** | Los han escrito otros usuarios. | **Informativo.** Revisa la vista previa con más cuidado la primera vez. |
| «Se omitieron N entradas del catálogo porque no son válidas.» | **Catálogo de perfiles** | Algunos perfiles descargados no cumplen las reglas y no se ofrecen. | **Informativo.** Nada. El resto se puede usar. |
| «La comprobación ha encontrado posibles datos personales en este perfil. Revísalo antes de compartir el fichero.» | Ficha del perfil | Hay algo que parece una cuenta, un correo o un nombre. | **Hay que actuar.** Quítalo antes de compartir el perfil. |
| «Lo que envíes al proyecto Caudal es público desde ese momento, antes de que nadie lo revise. Compruébalo antes.» | Compartir un perfil | Lo que envías lo puede ver cualquiera y no se puede retirar del todo. | **Hay que actuar.** Abre los ficheros y comprueba que solo hay datos inventados. |

## Acceso, usuarios y datos

| Aviso | Dónde sale | Qué significa | Qué hacer |
| --- | --- | --- | --- |
| «Ha habido N intentos fallidos de inicio de sesión desde tu último acceso correcto.» | Resumen o portada de invitado | Alguien, quizá tú, escribió mal tu contraseña. | **Revisar.** Si no fuiste tú, cambia la contraseña y revisa **Mi cuenta > Mis sesiones**. |
| «Tu contraseña se restableció el … (UTC). Si no la pediste, avisa a un administrador.»<br>«Tu contraseña se cambió el … (UTC). Si no fuiste tú, cámbiala de nuevo y revoca tus otras sesiones.» | Resumen, **Cambios en tus credenciales** | Deja constancia de un cambio en tu contraseña. | **Revisar.** Nada, si lo pediste tú. |
| «… ha convertido a … en administrador.» | Resumen, **Nuevos administradores** | Hay otra persona con todos los permisos. Lo ven los administradores. | **Revisar.** Pulsa **Descartar** si es correcto; si no, cámbiale el nivel. |
| «Caudal está configurado para aceptar claves nuevas: si vuelven a perderse, no se detendrá. Desactiva la opción «Aceptar claves nuevas» del add-on (en Docker, quita CAUDAL_ACCEPT_NEW_KEYS) y reinicia.» | Todas las páginas, solo administradores | Quedó puesta una opción que solo sirve para recuperar una instalación. | **Hay que actuar.** Desactívala y reinicia. Ver [Copias de seguridad](13-backup-restore.md). |
| «Caudal no tiene administradores: un administrador de Home Assistant debe escribir al menos un nombre de usuario en la opción admins del add-on» | **Usuarios de Home Assistant** | Nadie puede configurar Caudal. | **Hay que actuar.** Rellena la opción `admins` del add-on y reinicia. Ver [Usuarios y niveles](02-users-and-levels.md). |
| «Conflicto de nombre» | **Usuarios de Home Assistant** | Esa persona entra con el mismo nombre que un administrador de la opción `admins`, o con uno que lo imita, pero no es quien lo usó primero. No recibe el nivel. | **Revisar.** Comprueba quién es antes de darle un nivel. |
| «Debe cambiar la contraseña»<br>«Desactivado» | **Usuarios** | La persona aún no ha cambiado su contraseña provisional, o su acceso está cerrado. | **Informativo.** Nada, si es lo que querías. |
| «La exportación contiene todos tus datos financieros sin protección. Guarda el fichero en un lugar seguro.» | **Sistema > Exportar** | El fichero no lleva contraseña. | **Revisar.** Guárdalo en un sitio cifrado y borra las copias que no uses. |
| «Cualquiera que pueda ver los sensores en Home Assistant, sea cual sea su nivel e incluidos los invitados, verá los valores publicados. Actívalo solo si todos los usuarios de Home Assistant pueden verlos.» | **Ajustes**, sensores MQTT | Los niveles de Caudal no protegen lo que se publica en Home Assistant. | **Revisar.** Déjalo apagado si no lo tienes claro. Ver [Sensores MQTT](12-mqtt.md). |
| «Esto elimina todos los movimientos, cuentas, instrumentos, precios y perfiles. Los usuarios, los ajustes (incluidas las categorías y las reglas de retención de un país) y el registro de auditoría se conservan. No se puede deshacer; si dudas, exporta antes.» | **Ajustes**, borrar los datos | Es una operación definitiva. | **Revisar.** Haz antes una [copia de seguridad](13-backup-restore.md). |
| «Las medias son datos históricos, no una previsión.» | **Índices** | Las medias describen el pasado. La proyección de ahorro lleva una nota parecida: es una simulación con supuestos elegidos por ti. | **Informativo.** Nada. |

## Avisos con código explicados en otro capítulo

Estos avisos ya están en [Solución de problemas](16-troubleshooting.md), con sus pasos:

- `W_MATCH_TRUNCATED`: [la vista previa no propone ningún traspaso](16-troubleshooting.md#la-vista-previa-no-propone-ningún-traspaso-y-aparece-w_match_truncated).
- `W_SCAN_TRUNCATED`: [la pantalla «Posibles traspasos» no calcula nada](16-troubleshooting.md#la-pantalla-posibles-traspasos-no-calcula-nada).
- `W_TRIAL_NO_ACCOUNT`, `W_TRIAL_NO_INSTRUMENT`, `W_PRICE_MISMATCH` y `W_GROUP_SEARCH_LIMITED`: [tabla de códigos de error](16-troubleshooting.md#tabla-de-códigos-de-error).
- `W_PERM_…`, `W_PREMIGRATION_…`, `W_NEW_KEYS_ACCEPTED`, `W_SESSIONS_REVOKED`, `W_ACCEPT_NEW_KEYS_ON`,
  `W_SNAPSHOT_LEFTOVER` y `W_CACHE_UNUSED`: [códigos de arranque](16-troubleshooting.md#códigos-de-arranque).

## Si no hay avisos

Que Caudal no avise no garantiza que todo esté bien: solo compara lo que tiene. Un movimiento que nunca importaste no
produce ningún aviso hasta que compruebas la cuenta con el banco. Por eso conviene
[comprobar cada cuenta](06-reconciliation.md#comprobar-con-el-banco) de vez en cuando.
