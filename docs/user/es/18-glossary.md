# Glosario

## Datos del hogar

| Término | Significado |
| --- | --- |
| **Entidad** | Banco, bróker, gestora o plataforma donde tienes cuentas o posiciones. |
| **Titular** | Persona que posee una parte de una cuenta. Tiene un nombre visible (alias) y un porcentaje por cuenta. |
| **Cuenta** | Lugar donde se guardan el efectivo y las posiciones: corriente, ahorro, tarjeta, depósito, valores, cuenta de fondos, plan de pensiones o cartera gestionada. |
| **Cuenta de fondos** | Cuenta que tiene participaciones pero no caja propia. |
| **Instrumento** | Fondo, ETF, ETC, acción, bono, plan u otro activo que se valora. Se identifica por ISIN, ticker u otro código. |
| **ISIN** | Código internacional de 12 caracteres que identifica un valor. Caudal comprueba su dígito de control. |
| **Ticker** | Código corto de cotización de un valor en un mercado. |
| **Movimiento** | Operación registrada: compra, venta, aportación, retirada, dividendo, interés, comisión, impuesto, traspaso o ajuste. |
| **Traspaso** | Movimiento que sale de una cuenta y entra en otra. Caudal lo empareja con su pareja. |
| **Traspaso vinculado** | Traspaso entre tus cuentas, o cargo interno, que aceptaste en una importación o en Posibles traspasos. Sus movimientos aparecen como «Vinculado»: no puedes cambiar su cuenta, tipo, fecha, importe, divisa ni cuenta de caja hasta deshacerlo. |
| **Cargo interno** | Cargo de tu cuenta corriente con el que pagaste una compra o venta de fondos o valores que ya está registrada desde su cuenta. Si lo aceptas, su línea del extracto no se guarda como movimiento, para no contar el dinero dos veces. |
| **Categoría** | Clasificación de un ingreso o gasto, en dos niveles. |
| **Regla** | Condición de texto que asigna una categoría a los movimientos que la cumplen. |
| **Partida prevista** | Ingreso o gasto que sabes que llegará, con fecha y repetición. |
| **Presupuesto del mes** | Lo que esperas ingresar y gastar en un mes: un importe por categoría, recibos incluidos. Caudal lo propone y tú lo aceptas. |
| **Partida de un mes** | Gasto de un solo mes, como un viaje, que añades al presupuesto con su importe. |
| **Gasto recurrente** | Cargo que se repite cada mes, cada trimestre o cada año. |
| **Imprevisto** | Gasto muy por encima de lo habitual. El presupuesto lo aparta y promedia. |
| **Extraordinario** | Movimiento que tú marcas como irrepetible; algunos informes pueden apartarlo. |
| **Anticipo a justificar** | Dinero de otra persona o entidad que pasa por tus cuentas, o que tú pagas por ella. |
| **Disposición** | Parte del dinero de un préstamo que el banco entrega, a veces en varias veces. |
| **Copia cifrada** | Fichero único con todos tus datos, protegido con contraseña, que Caudal crea y restaura. |

## Importación

| Término | Significado |
| --- | --- |
| **Perfil de importación** | Descripción, en datos, de cómo leer un tipo de fichero. Sin código. |
| **Perfil verificado / sin verificar** | Verificado: puede usarse. Sin verificar: no se aplica hasta que lo compruebes con tu fichero. |
| **Catálogo comunitario** | Perfiles aportados por la comunidad, que se añaden siempre sin verificar. |
| **Vista previa** | Resultado de leer un fichero antes de guardar nada. Caduca a las 24 horas. |
| **Lote de importación** | Cada importación confirmada. Se puede revertir si nada depende de ella. |
| **Deduplicación** | Descarte automático de las filas que ya estaban importadas. |
| **Instantánea** | Foto de las posiciones y del saldo de una cuenta a una fecha, que sirve para conciliar. |
| **Posición de apertura** | Punto de partida de una cuenta cuando el histórico no llega. |
| **Conciliación** | Comparación de una instantánea con lo que Caudal calcula. |

## Cálculos

| Término | Significado |
| --- | --- |
| **Patrimonio** | Valor de todas tus posiciones y saldos, en la divisa base. |
| **Divisa base** | Moneda en la que se muestran los totales. |
| **Coste FIFO** | Método de coste: las primeras participaciones compradas son las primeras vendidas. |
| **Plusvalía latente** | Ganancia o pérdida de lo que aún tienes, respecto a su coste. |
| **Plusvalía realizada** | Ganancia o pérdida de lo que ya has vendido. |
| **TWR** | Rentabilidad ponderada por tiempo: mide la inversión sin contar cuándo aportaste. |
| **XIRR** | Rentabilidad que tiene en cuenta cuándo y cuánto aportaste o retiraste. Si el dinero lleva invertido menos de un año se muestra la del periodo («en el periodo»); desde un año, la anual («al año»). |
| **Ganancia latente** | Valor de mercado de lo que sigues teniendo menos lo que te costó (coste FIFO). No es lo mismo que la ganancia del periodo, que usa los flujos netos: difieren si has vendido algo. |
| **No hay historial suficiente** | El periodo empieza antes de la primera operación de la cuenta, así que sus cifras serían las de «Desde el inicio». |
| **Liquidez** | Efectivo disponible en las cuentas que cuentan como liquidez, más los depósitos que vencen en el horizonte. |
| **Tasa de ahorro** | Ahorro del mes dividido entre sus ingresos. |
| **Puente del patrimonio** | Reparto de la variación del patrimonio en ahorro, rentabilidad y otros. |
| **Proyección** | Simulación del patrimonio con ahorro y rentabilidad constantes que tú eliges. |

## Acceso y add-on

| Término | Significado |
| --- | --- |
| **Nivel** | Lo que puedes hacer en Caudal: `admin`, `viewer` o `guest`. |
| **Portada sin datos** | Página de `guest`, sin cifras ni nombres. |
| **Token de primer arranque** | Código de un solo uso que crea el primer administrador en Docker. Caduca a las 24 horas. |
| **Sesión** | Acceso activo tras iniciar sesión. Caduca a los 30 minutos sin actividad o a las 12 horas. |
| **Add-on** | Complemento de Home Assistant que ejecuta Caudal. |
| **Ingress** | Mecanismo de Home Assistant que sirve el panel de un add-on a través de su propio proxy. |
| **Supervisor** | Componente de Home Assistant que gestiona los add-ons y, en este caso, las credenciales del broker MQTT. |
| **MQTT** | Protocolo de mensajes que usa un broker para publicar y leer valores, como los sensores de Home Assistant. |
| **TLS** | Cifrado del tráfico HTTP (HTTPS). |
| **Proxy inverso** | Servidor que recibe las conexiones del navegador, les pone TLS y las reenvía a Caudal. |
| **Copia en caliente / en frío** | Copia hecha con Caudal en marcha (con instantánea coherente) o con el servicio parado. |
