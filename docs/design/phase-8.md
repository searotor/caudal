
# Caudal — Diseño de la fase 8: préstamos, edición al importar e informes
 · 

## Resumen
La fase 8 añade tres bloques que se entregan por separado, cada uno con su versión de prueba para tu Home Assistant: informes y previsión de ingresos y gastos (0.1.0.dev3), edición del fichero al importar (0.1.0.dev4) y préstamos e hipotecas (0.1.0.dev6). El orden va de menor a mayor riesgo: los informes no cambian datos y la previsión solo amplía los gastos previstos, la edición cambia cómo entran, y los préstamos añaden un modelo nuevo de patrimonio.
Bloque
 | Qué resuelve
 | Versión
 | Migración
 | 
Informes y previsión de ingresos y gastos
 | Cuánto gasté en gasolina este mes, reparto por categorías, tendencias
 | 0.1.0.dev3
 | 0009
 | 
Edición del fichero al importar
 | Corregir errores sin salir de Caudal ni tocar el fichero original
 | 0.1.0.dev4
 | 0010
 | 
Préstamos e hipotecas
 | Patrimonio neto real: bienes (vivienda, coche) menos deudas, con revalorización o depreciación, cuadro de amortización, revisiones de tipo
 | 0.1.0.dev6
 | 0011
 | 
Para empezar necesito tu aprobación del documento completo, y tus respuestas a las decisiones marcadas en la última sección. Todo sigue siendo privado y local: ningún bloque añade conexiones a bancos ni salidas de red nuevas.

## Préstamos e hipotecas
Caudal pasará a calcular el patrimonio neto como activos menos deudas: cada bien (vivienda, coche u otro) entra por su valor estimado y el préstamo resta por su capital pendiente, que baja con cada cuota. Todo se da de alta a mano; no hay conexión con el banco.

### Bienes: inmuebles, vehículos y otros
Un bien es cualquier activo no cotizado que forma parte del patrimonio: una vivienda, un local, una plaza de garaje, un terreno, un coche, una moto, una embarcación u otro que defina el usuario.
- Datos: nombre, clase (inmueble, vehículo, otro), subtipo, fecha y precio de adquisición, titulares con su porcentaje y divisa.

- Valoraciones con fecha y origen (tasación, compraventa, estimación propia). En una vivienda hipotecada la primera suele ser la tasación de la hipoteca.

- Entre dos valoraciones, el valor del día lo da el modelo de revalorización o depreciación del bien (siguiente apartado). Una valoración nueva siempre manda sobre la estimación y reinicia el modelo desde esa fecha.

- Gastos asociados (IBI, comunidad, seguro, ITV, mantenimiento) como categorías del presupuesto, no como coste del bien.

- No cuenta como liquidez ni entra en la rentabilidad de la cartera (TWR y XIRR); sí entra en el patrimonio total.

### Revalorización y depreciación de los bienes
Cada bien tiene un modelo que estima su valor entre valoraciones. El valor estimado se muestra siempre como «estimado», con la fuente y la fecha del último dato.
Modelo
 | Fórmula
 | Para qué bienes
 | 
Índice oficial
 | Valor de la última valoración × índice(hoy) / índice(fecha de la valoración)
 | Viviendas
 | 
Tabla de depreciación por antigüedad
 | Precio de referencia × porcentaje según los años de uso
 | Coches y motos
 | 
Tasa anual fija
 | Valor × (1 + t)^años, con t positiva o negativa
 | Cualquier bien; por defecto para «otro»
 | 
Sin modelo
 | Se mantiene la última valoración
 | Cuando no se quiere estimar
 | 
Fuentes oficiales comprobadas para el índice de vivienda (solo se descargan series públicas; a cada fuente se envía únicamente el identificador de la serie):
Fuente
 | Serie
 | Ámbito
 | Frecuencia
 | Acceso
 | 
INE, Índice de Precios de Vivienda
 | Tabla 80270: general, nueva y segunda mano
 | España y comunidades autónomas
 | Trimestral
 | API JSON de servicios.ine.es, sin clave
 | 
Eurostat, House price index
 | prc_hpi_q (2015 = 100)
 | Países de la UE
 | Trimestral, unos 85 días tras el trimestre
 | API de difusión de Eurostat, sin clave
 | 
FHFA House Price Index
 | Master HPI (compra, por estado y área metropolitana)
 | Estados Unidos
 | Mensual y trimestral
 | Fichero CSV público, sin clave
 | 
Para vehículos en España, la referencia oficial es la Orden HAC/1501/2025 de Hacienda (BOE de 23 de diciembre de 2025), que se actualiza cada año. Su anexo IV fija el porcentaje del valor según los años de uso, del 100 % el primer año al 10 % a partir de 12 años, y los porcentajes son los mismos desde 1998. Esa tabla va incluida en Caudal como dato, sin descarga. El precio de referencia de cada modelo de coche lo teclea el usuario desde la orden o desde la factura, porque las tablas de precios por modelo se publican en PDF y no tienen API.
Cómo se elige el modelo:
- Al crear el bien, Caudal propone el modelo de su clase: índice para una vivienda (por país y, en España, por comunidad autónoma, nueva o de segunda mano) y tabla de antigüedad para un vehículo.

- El usuario puede cambiar la serie, pasar a una tasa fija o desactivar la estimación.

- La ficha del bien muestra la tasa anual media de los últimos 5 y 10 años de la serie elegida, como dato histórico y no como previsión.

- Cada fuente se puede desactivar en Ajustes → Proveedores, igual que los proveedores de precios. Sin descarga, el índice se puede introducir a mano o importar con un perfil de precios.

Los tres valores comprobados hasta aquí (endpoint del INE, API de Eurostat y CSV de la FHFA) se volverán a verificar al implementar, porque las URL de descarga pueden cambiar. Las nuevas salidas de red se añaden a la lista blanca de dominios en código.

### Préstamo (pasivo)
- Datos: capital inicial, fecha de firma, primera cuota, plazo, periodicidad (mensual, trimestral, semestral, anual), divisa, titulares con porcentaje, cuenta de cargo y finalidad (hipoteca, préstamo de vehículo, personal, otro).

- Sistema de amortización, elegido por préstamo:

Asociación con un bien:
- Un préstamo se puede asociar a uno o varios bienes: una hipoteca a la vivienda (y a su plaza de garaje, si van juntas), un préstamo de coche al coche. También puede no tener bien, como un préstamo personal.

- Un bien puede tener varios préstamos, por ejemplo una hipoteca y un préstamo para la reforma.

- Si un préstamo cubre varios bienes, su deuda se reparte entre ellos por el porcentaje que indique el usuario (por defecto, en proporción a su valor).

- Para cada bien, Caudal calcula su patrimonio neto: valor estimado menos la deuda asociada pendiente. También muestra el porcentaje de deuda sobre el valor (LTV), que avisa si un coche vale ya menos de lo que se debe por él.

- Vender un bien no cancela su préstamo: Caudal pide registrar la cancelación o dejarlo sin bien asociado.

Sistema
 | Cuota
 | Dónde es habitual
 | 
Francés
 | Constante mientras no cambie el tipo; al principio casi todo es interés
 | Europa, Latinoamérica
 | 
Alemán (capital constante)
 | Decreciente: el capital amortizado es fijo y el interés baja
 | Algunos préstamos personales y empresas
 | 
Americano (bullet)
 | Solo intereses; el capital entero al final
 | Préstamos puente, algunos personales
 | 
EE. UU. tipo fijo (15 o 30 años)
 | Constante, interés mensual sobre el saldo con tipo anual/12
 | Estados Unidos
 | 
EE. UU. ARM (p. ej. 5/1, 7/1)
 | Fija durante el tramo inicial; después se revisa con índice + margen, con límites
 | Estados Unidos
 | 
- Tipo de interés: fijo, variable (índice + diferencial, con el índice tecleado por el usuario en cada revisión; Caudal no descarga Euríbor ni SOFR) o mixto (tramo fijo y luego variable).

- Límites de un ARM: tope de la primera revisión, tope por revisión y tope total sobre el tipo inicial; suelo opcional.

- Base de cálculo del interés: 30/360 (por defecto en cuotas periódicas), Real/365 y Real/360. Redondeo de la cuota a céntimos, con el ajuste del redondeo en la última cuota.

### Revisiones de tipo y amortizaciones anticipadas
- Cada revisión se registra con su fecha y su nuevo tipo (o índice). Caudal recalcula la cuota y el cuadro desde esa fecha con el capital pendiente y los plazos que quedan.

- Amortización anticipada con fecha, importe y comisión opcional, eligiendo reducir cuota o reducir plazo.

- Periodos de carencia (solo intereses durante unos meses) y cambio de plazo por novación.

- Aviso opcional N días antes de la fecha de revisión, también como sensor de Home Assistant.

### Cuadro de amortización
Por cada cuota: fecha, tipo aplicado, cuota, intereses, capital amortizado y capital pendiente, con totales por año (útil para la declaración de la renta). Si el banco da su propio cuadro, se puede importar con un perfil para compararlo con el calculado y ver diferencias de céntimos.
Cuota del sistema francés, con capital pendiente P, tipo por periodo i y n periodos restantes:
Ejemplos a mano que serán tests (100 000 € a 20 años, 3 % nominal anual, cuotas mensuales, i = 0,25 %):
Sistema
 | Primera cuota
 | Intereses
 | Capital
 | Pendiente tras la 1.ª
 | 
Francés
 | 554,60 €
 | 250,00 €
 | 304,60 €
 | 99 695,40 €
 | 
Alemán
 | 666,67 €
 | 250,00 €
 | 416,67 €
 | 99 583,33 €
 | 
Americano
 | 250,00 €
 | 250,00 €
 | 0,00 €
 | 100 000,00 €
 | 

### Enlace de las cuotas con el extracto
- Al importar el extracto de la cuenta de cargo, el cargo de la cuota se propone para enlazar con la cuota prevista del cuadro (mismo mecanismo que los traspasos de la dev2: importe y fecha, siempre a confirmar).

- Al enlazarla, la cuota se divide: el capital deja de ser gasto (es efectivo que pasa a menos deuda) y los intereses cuentan como gasto en la categoría «Intereses de préstamos».

- Si el cargo real difiere del previsto (revisión no registrada, redondeo del banco), Caudal avisa y propone registrar la revisión.

### Patrimonio neto
- Resumen: activos (cuentas, inversiones, inmuebles) menos deudas, con el gráfico de evolución en tres líneas.

- Por bien: valor estimado, deuda asociada y patrimonio neto en él, con el porcentaje amortizado y la evolución de las dos líneas.

- Por titular, según su porcentaje en cada activo y en cada deuda.

- Previstos y liquidez: las cuotas futuras entran en los gastos previstos.

- Sensores MQTT opcionales y desactivados por defecto: deuda pendiente total y días hasta la próxima revisión, con el mismo criterio de agregados de MQT-I1.

## Edición del fichero al importar
La vista previa tendrá una pestaña «Fichero» con las filas tal como se leyeron, editables como una hoja de cálculo sencilla; al aplicar los cambios, Caudal vuelve a interpretar las filas y te dice qué errores se han corregido, cuáles siguen y cuáles son nuevos. El fichero original no se modifica nunca.

### Qué se edita
- Las celdas como texto, después de leer el fichero y antes de aplicar el perfil (fechas, importes y conceptos tal como vienen). Así la corrección pasa por las mismas reglas que una fila del fichero.

- Se marcan las filas con error o aviso, con el texto del problema y la celda afectada resaltada. Un filtro «Solo filas con problemas» salta de una a otra.

- Las filas de cabecera y las ignoradas por el perfil se ven atenuadas y también se pueden editar.

### Operaciones
Operación
 | Cómo
 | 
Editar celda
 | Doble clic, Intro o F2; Escape cancela
 | 
Copiar y pegar
 | Ctrl/Cmd+C y V de un rango, como texto separado por tabuladores; sirve para pegar desde Excel o LibreOffice
 | 
Insertar fila
 | Encima o debajo de la seleccionada
 | 
Añadir filas
 | Al final de la tabla
 | 
Eliminar filas
 | Las seleccionadas, con confirmación
 | 
Deshacer y rehacer
 | Ctrl/Cmd+Z y Ctrl/Cmd+Mayús+Z, durante la sesión de edición
 | 
Buscar y reemplazar
 | En una columna o en todas, solo texto literal
 | 

### Revalidación
- Pulsas «Aplicar cambios» (o se aplica solo tras unos segundos sin teclear).

- Caudal reinterpreta las filas editadas con el perfil, en el mismo proceso aislado que lee los ficheros.

- Recalcula duplicados, categorías, traspasos, conciliación anticipada y totales de la vista previa.

- Muestra el resultado en tres grupos: corregidos, siguen y nuevos, con un enlace a cada fila.

- Confirmar la importación solo se permite si no quedan errores bloqueantes, como hoy.

### Reglas que no cambian
- Las ediciones solo viven en el lote en borrador. Al confirmar, los movimientos guardan que vienen de una fila editada, y el historial de la importación dice cuántas filas se editaron (nunca sus valores).

- Revertir la importación funciona igual; descartar el borrador borra también las ediciones.

- Una fórmula escrita en una celda («=SUMA(…)») es texto: nunca se evalúa.

- Si el mismo fallo se repite en cada extracto, Caudal sugiere ajustar el perfil (por ejemplo, el formato de fecha) en lugar de corregir a mano cada vez.

## Informes de ingresos y gastos
Una pestaña nueva «Informes» responde en dos clics preguntas como cuánto gasté en gasolina en noviembre o cómo se reparten este mes los gastos por categoría. Hoy Caudal ya tiene la vista mensual de ingresos, gastos y ahorro, y el detalle de un mes con los gastos por categoría en tabla; lo que falta es elegir categoría y periodo libremente, ver el reparto en gráfico, los ingresos por categoría y la evolución de una categoría en el tiempo.

### Controles comunes
- Periodo: un mes, un trimestre, un año, los últimos 12 meses o un rango libre, con flechas para avanzar o retroceder.

- Filtros: cuentas, titulares (con su porcentaje) y categorías, con subcategorías plegables.

- Comparar con: el periodo anterior, el mismo periodo del año pasado o la media de los últimos 12 meses.

- Cada cifra lleva a la lista de movimientos que la forman, ya filtrada.

- Exportar la tabla de cada informe a CSV o XLSX, con la protección contra fórmulas que ya existe.

### Informes
Informe
 | Pregunta que responde
 | Gráfico
 | 
Reparto del periodo
 | ¿En qué se fue el dinero este mes? ¿De dónde vinieron los ingresos?
 | Barras horizontales ordenadas, con porcentaje; anillo opcional
 | 
Una categoría en el tiempo
 | ¿Cuánto gasto en gasolina cada mes y cómo evoluciona?
 | Barras por mes con línea de media móvil de 3 meses
 | 
Comparativa
 | ¿Qué categorías han subido o bajado frente al año pasado?
 | Barras de diferencia en torno a cero, ordenadas
 | 
Flujo de ingresos a gastos
 | ¿Qué parte de los ingresos va a cada tipo de gasto y cuánto se ahorra?
 | Diagrama de Sankey: ingresos → categorías de gasto y ahorro
 | 
Mapa de calor
 | ¿Qué meses y qué categorías concentran el gasto?
 | Categorías × meses con intensidad de color
 | 
Contrapartes
 | ¿En qué comercios o con quién gasto más?
 | Ranking de contrapartes del periodo
 | 
El informe «Una categoría en el tiempo» resuelve tu ejemplo de la gasolina: eliges la categoría y ves cada mes, la media, el máximo y el total del año. Los traspasos entre tus cuentas y los cargos internos aceptados en la dev2 no cuentan, igual que en el resto del presupuesto.

## Previsión de ingresos y gastos
Los gastos previstos de hoy pasan a ser una previsión de ingresos y gastos: cada partida prevista es un ingreso o un gasto, y la proyección de liquidez y la de ahorro usan las dos. Hoy la proyección de liquidez es conservadora a propósito (solo resta gastos previstos); con ingresos previstos se puede estimar mejor, siempre mostrando también el escenario conservador.

### Partidas previstas
- Cada partida tiene sentido (ingreso o gasto), nombre, importe, divisa, categoría, cuenta, titular, primera fecha, recurrencia y fecha de fin.

- Recurrencias: única, mensual, trimestral, semestral, anual y meses concretos (por ejemplo, una paga extra en junio y diciembre).

- Importe fijo o variable: en una partida variable (la luz, una comisión por ventas) se indica un importe esperado y, si se quiere, un mínimo y un máximo.

- Las cuotas de los préstamos y los vencimientos de depósitos entran solos como partidas previstas, sin darlos de alta.

- Las partidas actuales de gastos previstos se migran tal cual como gastos; no se pierde nada.

### Detección de partidas recurrentes
Caudal propone partidas a partir del historial: un ingreso o gasto con importe parecido (±10 %) y la misma contraparte o categoría en al menos 3 de los últimos 4 meses, o 2 años seguidos en el mismo mes. Ejemplos: la nómina, el alquiler cobrado, una suscripción o el seguro anual. Como en los traspasos, nada se crea sin que lo aceptes.

### Proyección mes a mes
Escenario
 | Cálculo
 | Para qué
 | 
Conservador
 | Liquidez − gastos previstos (el de hoy)
 | Saber si llegas aunque no entre nada
 | 
Previsto
 | Liquidez + ingresos previstos − gastos previstos
 | Lo comprometido por los dos lados
 | 
Estimado
 | Previsto + media de ingresos y gastos no previstos de los últimos 12 meses
 | La estimación más realista
 | 
- Para no contar dos veces, la media del escenario estimado excluye los movimientos que ya cubre una partida prevista (por su categoría o por haberse enlazado con ella).

- Con partidas variables, el escenario estimado muestra una banda entre los importes mínimo y máximo.

- La proyección de ahorro existente pasa a usar el escenario estimado, con su aviso fijo de simulación.

### Previsto frente a real
- Cuando llega el movimiento real, se propone enlazarlo con la ocurrencia prevista (importe y fecha, como en los traspasos y las cuotas).

- Cada mes muestra lo previsto, lo real y la desviación por partida y en total; las ocurrencias sin movimiento quedan como pendientes o vencidas.

- Con varios meses de historial, Caudal indica la desviación media de la previsión, para saber cuánto fiarse de ella.

El calendario de próximos movimientos (siguiente sección) usa estas partidas: ingresos y gastos de los próximos 60 días en una sola vista.

## Otras vistas sugeridas
Propongo incluir en esta fase las cuatro primeras, que reutilizan cálculos que Caudal ya tiene, y dejar el resto para más adelante. Marca en la tabla las que quieras.
Vista
 | Qué muestra
 | Coste
 | Propuesta
 | 
Patrimonio por tipo de activo
 | Efectivo, fondos, acciones, planes, inmuebles y deudas apilados en el tiempo
 | Bajo
 | En esta fase
 | 
Tasa de ahorro mensual
 | Ahorro / ingresos de cada mes con su media de 12 meses
 | Bajo
 | En esta fase
 | 
Gastos fijos frente a variables
 | Suscripciones, recibos y cuotas detectados por repetición mensual frente al resto
 | Medio
 | En esta fase
 | 
Calendario de próximos movimientos
 | Ingresos y gastos previstos, cuotas de préstamos y vencimientos de depósitos de los próximos 60 días
 | Bajo
 | En esta fase
 | 
Asignación de la cartera
 | Reparto por clase de activo, divisa y entidad frente a un objetivo que fijas tú
 | Medio
 | Más adelante
 | 
Comisiones e impuestos pagados
 | Total anual por instrumento y entidad, y su peso sobre lo invertido
 | Bajo
 | Más adelante
 | 
Ingresos de la cartera
 | Dividendos e intereses por mes y por instrumento
 | Bajo
 | Más adelante
 | 
Meses de colchón
 | Liquidez disponible / gasto medio mensual
 | Bajo
 | Más adelante
 | 
Ninguna de estas vistas es consejo de inversión: muestran tus datos y, como hoy, la proyección lleva su aviso fijo de simulación.

## Modelo de datos, API y pantallas
Hacen falta tres migraciones nuevas. La 0009 convierte los gastos previstos en partidas previstas con sentido (ingreso o gasto), conservando todas las existentes como gastos; la 0010 (edición) y la 0011 (bienes y préstamos) solo añaden tablas. Los informes no tocan la base de datos.

### Tablas nuevas
Tabla
 | Para qué
 | Migración
 | 
import_cell_edit
 | Ediciones del borrador: lote, hoja, fila, columna, valor nuevo; filas insertadas y eliminadas
 | 0010
 | 
property
 | Bien: clase (inmueble, vehículo, otro), subtipo, adquisición, divisa, titulares y modelo de valoración (índice y serie, tabla de antigüedad, tasa fija o ninguno)
 | 0011
 | 
property_valuation
 | Valor con fecha y origen
 | 0011
 | 
loan
 | Capital, firma, plazo, periodicidad, sistema, base de cálculo, cuenta de cargo, finalidad
 | 0011
 | 
loan_rate_period
 | Tipo o índice + diferencial desde una fecha, con límites de ARM
 | 0011
 | 
loan_event
 | Amortización anticipada, carencia, novación
 | 0011
 | 
loan_payment_link
 | Enlace cuota del cuadro ↔ movimiento del extracto, con el reparto capital/intereses
 | 0011
 | 
Como los bienes ya no son solo inmuebles, property y property_valuation se llamarán asset y asset_valuation. La migración 0011 añade además:
Tabla
 | Para qué
 | 
loan_asset
 | Préstamo ↔ bien, con el porcentaje de la deuda que corresponde a cada bien
 | 
value_index
 | Puntos de las series de índices (fuente, serie, fecha, valor), descargados o tecleados
 | 
depreciation_table
 | Porcentajes por años de uso, con su norma y año de vigencia (cargada con el anexo IV de la orden de Hacienda)
 | 
Los titulares de inmuebles y préstamos usan la misma tabla de porcentajes que las cuentas. El cuadro de amortización no se guarda: se calcula al vuelo y se cachea como el valor diario.

### Rutas nuevas
- Informes: GET /reports, /reports/breakdown.json, /reports/category/{id}.json, /reports/compare.json, /reports/flow.json, /reports/heatmap.json, /reports/counterparties.json (nivel lector).

- Edición: GET /import/{id}/grid (páginas de filas) y POST /import/{id}/grid/edits (lote de cambios con su versión) que devuelve el diff de errores (nivel administrador).

- Patrimonio (bienes, valoraciones, índices y préstamos): /properties, /loans, /loans/{id}/schedule.json y las altas de valoraciones, revisiones y eventos (lectura lector, escritura administrador).

### Pantallas
- Menú «Presupuesto»: «Informes» junto a la vista mensual actual.

- Menú «Patrimonio» nuevo: «Inmuebles» y «Préstamos»; ficha de préstamo con cuadro, revisiones y cuotas enlazadas.

- Importación: pestaña «Fichero» en la vista previa.

- Resumen: patrimonio neto con activos y deudas.

Todo con los niveles actuales: el invitado no ve importes ni informes, el lector ve y el administrador cambia.

## Seguridad y privacidad
El riesgo nuevo más importante es la edición del fichero, porque introduce escritura libre del usuario en el flujo de importación; los demás bloques siguen las reglas actuales.
- Edición: límites de tamaño (500 caracteres por celda, 5 000 cambios por lote, mismas filas y columnas máximas que la lectura), validación en el servidor de cada cambio, reinterpretación dentro del proceso aislado, coste acotado de la revalidación (la lección del hallazgo alto de la dev2), y control de versión para que dos pestañas no se pisen.

- Las celdas se pintan con textContent; nada se interpreta como HTML ni como fórmula, tampoco al exportar.

- Auditoría con identificadores y recuentos, nunca valores de celdas, importes ni conceptos.

- Préstamos e inmuebles: cálculos con Decimal, límites de plazo (hasta 50 años) y de tipo (de −10 % a 100 %), con los tipos de referencia (Euríbor, SOFR) tecleados por el usuario. Las únicas salidas de red nuevas son las series públicas de precios de vivienda (INE, Eurostat, FHFA), cada una desactivable, en la lista blanca de dominios del código y sin enviar más que el identificador de la serie.

- MQTT: los sensores nuevos vienen desactivados y solo publican agregados.

- La revisión del agente de seguridad cierra cada bloque antes de entregarte su versión.

## Aceptación y decisiones
Con tu aprobación, paso este diseño a la especificación con criterios numerados y ejemplos calculados a mano, y empiezo por los informes.

### Criterios de aceptación por bloque
- Informes: cada cifra coincide con la suma de sus movimientos (test con el oráculo de la demo); traspasos y cargos internos excluidos; el invitado recibe 403; exportación sin inyección de fórmulas.

- Edición: corregir una fecha mal escrita convierte un error en fila válida y el diff lo lista como corregido; pegar 1 000 filas desde una hoja de cálculo funciona; un cambio que introduce un error aparece como nuevo; el fichero original no cambia; deshacer vuelve al estado anterior.

- Préstamos: los tres ejemplos de la tabla y un ARM con topes coinciden al céntimo; una revisión recalcula desde su fecha; una amortización anticipada reduce cuota o plazo según lo elegido; enlazar una cuota separa capital (no gasto) e intereses (gasto); patrimonio neto = activos − deudas en cada día.

Bienes y su valoración: con una serie de índice inventada, el valor estimado de una vivienda coincide con valoración × índice(hoy) / índice(fecha) al céntimo; un coche de 4 años toma el porcentaje de la tabla de antigüedad; una valoración nueva reinicia la estimación; un préstamo asociado a dos bienes reparte su deuda por el porcentaje indicado; con la descarga desactivada no sale ninguna petición.
Previsión: tras migrar, cada gasto previsto existente sigue igual como gasto; con un ingreso mensual previsto de 2 000 € y un gasto de 800 €, el escenario previsto sube 1 200 € al mes sobre el conservador; un movimiento ya cubierto por una partida no se cuenta otra vez en la media del escenario estimado; la nómina de 3 de los últimos 4 meses se propone como partida recurrente y no se crea sin aceptarla.

### Decisiones para aprobar
- [x] Orden de entrega: informes, edición y préstamos, en tres versiones de prueba.

- [x] Otras vistas: las cuatro marcadas «En esta fase».

- [x] Bienes (inmuebles, vehículos y otros) fuera de la rentabilidad de la cartera (TWR y XIRR), pero dentro del patrimonio.

- [x] Los intereses de los préstamos cuentan como gasto en una categoría propia; el capital no.

- [x] Los índices de referencia (Euríbor, SOFR) se teclean a mano en cada revisión, sin descargarlos.

Decisiones nuevas tras la revisión:
- [x] Modelos de valoración por defecto: índice oficial para viviendas, tabla de antigüedad de Hacienda para vehículos y tasa fija para el resto.

- [x] Descarga automática de las series de INE, Eurostat y FHFA, activable por fuente (desactivada por defecto, como el resto de proveedores nuevos).

- [x] Los gastos previstos pasan a ser una previsión de ingresos y gastos con tres escenarios (conservador, previsto y estimado), y va en la dev3 junto con los informes.

Puedes marcar las casillas, editar el texto o comentar cualquier punto.
