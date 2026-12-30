# Registro de decisiones

Cada decisión de arquitectura o de producto se registra aquí con fecha, contexto y
consecuencias. Las más recientes, arriba.

## 2026-12-22 — 0.1.0.dev6: decisiones de la implementación

- **Todo en una versión.** El mantenedor eligió publicar bienes, préstamos, traspasos 1 a N y las
  correcciones de la dev5 juntos en la 0.1.0.dev6, sin versión previa.
- **Orden de los lotes.** Los lotes recibidos por traspaso (pares 1:1 incluidos) se insertan en la
  cola FIFO por fecha de compra. Solo cambia el resultado si el fondo destino ya tenía lotes más
  recientes; los datos de demostración no cambian.
- **Orden de las filas.** Los movimientos se insertan en el orden del fichero (antes, con
  `table.order: descending`, los id iban al revés). La prueba dorada de la dev3 compara ahora el
  contenido sin los id.
- **Grupos compuestos a mano.** Siguen §6.8.9: clase `manual` y confirmación (`ack`) obligatoria
  si no es `exact`. En la vista previa, `composed_group` marca las claves compuestas a mano; en la
  pantalla, una aplicación sin la `signature` de una propuesta cuenta como compuesta a mano.
- **Vistas previas de préstamos.** Devuelven JSON también con `HX-Request`; la interfaz lo pinta con
  `textContent` (§9 actualizado).
- **Índice del INE.** Tabla 80270 (la 76201 de la especificación inicial ya no existe).
- **Tipos de cambio.** Se descargan también las divisas de movimientos, bienes y préstamos, con
  relleno hacia atrás; sin tipo, las cuentas afectadas se excluyen con aviso en lugar de fallar.

## 2026-12-22 — Bloque T: traspasos de valores de 1 a N y de N a 1 (agente `arquitecto`)

Detalle en SPEC 6.8 (autocontenido), con remisiones en 4.2, 4.3, 5.4, 9, 13 (fila 8c-T) y 14.1
(amenazas 27 y 28). Aprobado por el mantenedor como añadido a la 0.1.0.dev6; puede publicarse
antes, en su propia versión. Las formas de los extractos reales se describen solo en abstracto;
todos los ejemplos son inventados.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Alcance | Grupos 1 a N (una salida, de 1 a 12 entradas) y N a 1 (de 2 a 12 salidas, una entrada); N a M queda fuera | Es lo observado; N a 1 cuesta lo mismo con el mismo algoritmo; N a M multiplica la búsqueda y la ambigüedad |
| Mismo fondo | Varias entradas del **mismo** instrumento y cuenta forman un grupo válido (salida partida por lotes) | En los extractos, las entradas de una salida suelen ir a un solo fondo al mismo precio |
| Valor que se compara | Columna nueva `movement.transfer_value`: el importe del fichero, sin signo, para los traspasos de valores (el `amount` del perfil, que hasta ahora se perdía); unidades × precio solo como valor **estimado** | Unidades × precio se desvía hasta ~4 % por el redondeo de unidades; el importe declarado cuadra al céntimo en casi todos los grupos |
| Datos ya importados | Sin `transfer_value`: se usa el valor estimado y el grupo solo puede ser «dudoso»; el usuario puede teclear el valor | No hay de dónde recuperarlo (reimportar lo descarta la deduplicación) |
| Clases y propuestas | `exact` (un céntimo por pata) → normal; `near` (≤ τ del perfil) → normal en pares y **dudosa** con 2 o más patas; `estimated` y `cross` (≤ max(τ, 5 %)) → dudosas; `manual` hasta 10 % | Con muchas patas, una banda aproximada produce coincidencias ajenas (una tolerancia global del 3,5 % hizo ambiguas dos salidas del mismo día); los pares conservan la regla aprobada en la fase 3 |
| Dudosas | Etiqueta y motivo en texto; fuera de «Aceptar todas»; aceptar exige `ack` explícito | Una agrupación equivocada cambia el coste fiscal (amenaza 28) |
| Tolerancia por defecto | τ sigue en 0,5 %; cada perfil puede declarar otra (por ejemplo 2) | Una global ancha empeora la ambigüedad sin ganar casos que no cubran ya las dudosas |
| Ventana | El valor por defecto de `transfers.max_days` pasa de **5 a 10** en perfiles `transactions`; en la pantalla, el `max_days` del perfil del lote que importó la pata única, o 10 si no hay; tope 31; `cash` y 6.6 siguen con 5 | Cubre los 0–7 días observados más fin de semana y festivo; 7 no deja margen. La ventana no toca los presupuestos |
| Búsqueda | Bloque contiguo por orden de fila (O(filas)) → pares (lineal) → subconjuntos por profundidad con poda, de 2 a 12 patas entre 24 candidatos, por bandas, con presupuestos de 20 000 nodos por pata y 200 000 por llamada; al superar el global no se propone nada | Coste acotado y determinista (las revisiones anteriores encontraron un coste cuadrático en el detector de pares); el bloque resuelve casi todos los grupos reales sin buscar |
| Desempate | El orden del fichero desempata entre soluciones de la misma clase; una elegida por orden de fila solo cede ante otra elegida; el resto exige unicidad mutua | Es la señal más fiable cuando varias salidas comparten fechas y sumas; lo demás queda al usuario |
| Misma entidad | Grupos de 2 o más patas solo dentro de una entidad; los pares, como hoy, entre cualquiera | Reduce candidatos y falsos positivos; los traspasos entre gestoras con varias patas quedan abiertos |
| Reparto del coste | Todo el coste FIFO de la salida se reparte entre las entradas por los pesos (su valor de comparación, congelado al aceptar), fragmento a fragmento con redondeo acumulado a 4 decimales; las unidades, con la regla de 5.4 por entrada; en N a 1, primero unidades por pesos y después por fragmento | Conserva coste y fecha de adquisición lote a lote; Σ exacta; no depende de precios posteriores |
| Residuo | Δ = Σ entradas − salida **no** realiza plusvalía ni crea movimiento; se guarda como `residual` informativo y en la rentabilidad es resultado de la posición destino (regla existente de tránsito) | El traspaso es fiscalmente neutro; la diferencia es de valoración o redondeo, no un flujo de caja; inventar una comisión falsearía caja y flujos |
| Orden de lotes en el destino | Los lotes recibidos se insertan en la cola FIFO por fecha de adquisición (estable), también en los pares 1 a 1 | Con varias entradas en el mismo fondo, añadir por entrada rompería el FIFO por antigüedad; en los pares solo cambia si el destino ya tenía lotes más recientes, y entonces es lo correcto |
| Rentabilidad | Las piernas reparten el valor de mercado de la salida por los mismos pesos; interno al ámbito, f = 0 | Mismo tratamiento que un par: ni TWR ni XIRR ven un flujo falso |
| Datos | `movement_match` admite `kind = 'security_transfer'` con `shape`, `quality`, `compare_currency`, `residual` y `legs_key`; tabla nueva `movement_match_leg` (pesos congelados, `UNIQUE (movement_id)`, FK `RESTRICT`); descartes solo con `legs_key` | Reutiliza el flujo de «Posibles traspasos» (aceptar, descartar, deshacer, volver a proponer, protección y auditoría); la unicidad pasa a SQL |
| Pares | En la importación, un par aceptado sigue con `transfer_peer_id`; en la pantalla, todo (también un par) es `security_transfer` | Sin regresión en la importación; en la pantalla, una sola regla de deshacer |
| Migración | Bloque T en la 0011 si sale con la 0.1.0.dev6; si sale antes, es la 0011 y bienes y préstamos pasa a 0012. `downgrade` con pérdida (grupos y valores declarados), restaurando `cost_override` | La 0.1.0.dev6 no está publicada; el bloque debe poder salir solo |

**Abierto**: grupos N a M; grupos de varias patas entre entidades; recuperar `transfer_value` de
datos antiguos sin teclearlo; otro criterio de reparto (lotes enteros por entrada); actualizar
IMPORT_PROFILES § 15 (valor por defecto de `max_days` y uso del `amount` en traspasos de valores),
que esta especificación no ha editado. **[V]**: que el importador escribe los movimientos en el
orden de las filas y cómo trata hoy el `amount` de un traspaso de valores.

## 2026-12-22 — Vistas previas de préstamos y tabla del INE (agente `arquitecto`)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Vistas previas de 10.3 | Tres rutas sin escritura: `POST /loans/preview`, `/loans/{id}/rates/preview` y `/loans/{id}/events/preview`, con la misma validación que su guardado, nivel V y CSRF; son la única excepción a «`viewer` recibe 403 en todo `POST`» | 10.3 pedía cifras antes de guardar sin ruta en §9. `POST` y no `GET` porque el cuerpo lleva importes, que no pueden ir en la consulta (registros de acceso) |
| Tabla del INE | La SPEC cita la tabla 80270 (trimestral, por comunidad autónoma) en lugar de la 76201 | La 76201 responde 404; el backend ya usa la 80270 |

## 2026-12-22 — Fase 8c: especificación de la 0.1.0.dev6, bienes y préstamos (agente `arquitecto`)

Detalle en SPEC 4.1, 4.2 (tablas de la 0011), 5.8.5, 5.10, 5.12, 5.13, 7.6, 8.4 quater, 8.5, 9,
10.3, 11, 13 (fila 8c), 14.1 (amenazas 21–26) y 15.2. Parte del diseño aprobado el 2026-12-22
(`docs/design/phase-8.md`, «Préstamos e hipotecas») y cierra las cuatro decisiones abiertas del
esbozo. Pendiente de la aprobación del mantenedor antes de empezar.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Capital de la cuota y motor de bolsas (abierta 1) | Opción (b): bienes y préstamos **fuera del motor**; PN(d) = V_hogar(d) + Σ bienes − Σ deudas, calculado aparte. El cargo sigue siendo un `withdrawal`; enlazado, sus intereses son gasto y su capital va a X en 5.10 | No toca TWR, XIRR, las cachés ni el `Ledger`; `ΔV = S + R + X` sigue exacta porque V no incluye la deuda; los bienes ya estaban aprobados fuera de TWR/XIRR. La opción (a) obligaba a bolsas de valor negativo con reglas propias de ámbito y a invalidar la caché por cada revisión |
| Carencia y novación (abierta 2) | Eventos (`loan_event`) junto a las amortizaciones anticipadas; `loan_rate_period` solo guarda tipos (índice tecleado o tipo directo) | Cambian el calendario del capital, no el tipo; separarlos deja una sola regla de orden en cada frontera |
| Cuadro del banco (abierta 3) | Fuera de la 0.1.0.dev6; en su lugar, exportación del cuadro calculado a CSV/XLSX | Exige un `kind` nuevo en IMPORT_PROFILES y una pantalla de comparación; el cálculo se verifica con ejemplos a mano |
| Aviso de revisión (abierta 4) | Un sensor agregado `days_to_rate_review` (mínimo entre préstamos), desactivado por defecto; por préstamo, solo en la interfaz | Un sensor por préstamo publicaría su existencia y su nombre en MQTT, contra MQT-I1 |
| Fechas del cuadro | d_k = `add_months(first_payment_on, (k−1)s)`; todo cambio (revisión, evento) ocurre en una **frontera** de cuota | Una sola rejilla de fechas hace el cálculo determinista y comprobable a mano; las amortizaciones en otra fecha quedan abiertas |
| Intereses y redondeo | I_k = q(B × r × f), f = s/12 en `30_360` (convención periódica) o días/365 y días/360; céntimos con `ROUND_HALF_EVEN`, como el resto de Caudal; la última cuota absorbe el redondeo; primer periodo irregular con intereses de ajuste en la cuota 1 sin cambiar su capital | Reproduce los ejemplos del diseño (554,60, 666,67, 250,00) y deja el resto del cuadro igual que el de un periodo regular |
| Cuota constante con días reales | En `act_365`/`act_360` la cuota francesa es constante (calculada con r × s/12) y el capital absorbe la diferencia de días | Es lo que espera el usuario de «cuota constante» |
| Sistemas de EE. UU. | `us_fixed` y `us_arm` son el francés con restricciones (`monthly`, `30_360`) y, en ARM, topes de primera revisión, periódico y total más suelo opcional | Un solo motor; el usuario ve los cinco sistemas del diseño |
| Índices de referencia | Se teclean en cada frontera de revisión; las futuras usan el último tipo; nunca se prevé un índice | Decisión aprobada en el diseño; evita una salida de red y una previsión |
| Reducir plazo | Se mantiene la cuota y se busca el menor número de cuotas restantes que cubre el pendiente (bucle acotado por las cuotas restantes) | Exacto sin logaritmos decimales; si el tipo subió y no hay solución, se recalcula la cuota con aviso |
| Deuda en una fecha | Solo capital pendiente según el cuadro (no los cargos); sin intereses devengados | Simple y verificable; el enlace con el extracto no cambia la deuda |
| Valoración de bienes | Una fórmula común V = base × F(base, d), con base = la valoración más reciente (o el precio de referencia o la adquisición) y F según el modelo (índice, tabla de antigüedad, tasa fija, ninguno) | «Una valoración nueva manda y reinicia el modelo» se cumple igual en los cuatro modelos |
| Tabla de antigüedad | Datos en `depreciation_table` (anexo IV de la Orden HAC/1501/2025, `valid_from_year` 2026, porcentajes [V]); «más de k años» por aniversarios; embarcaciones con tasa fija | Los porcentajes no cambian desde 1998 y se publican en el BOE sin API; la orden tiene otra tabla para embarcaciones |
| Series de índice | Tabla `value_series` además de los puntos (`value_index`); solo se guardan las series que un administrador confirma | Un bien referencia una serie con FK; la confirmación evita usar una serie equivocada (como PRE-T4) |
| Descarga de índices | Se descarga la **tabla completa** (INE 80270, Eurostat `prc_hpi_q`, fichero maestro de la FHFA) y se filtra en local; la búsqueda de series es local | La petición no revela país, región ni tipo de vivienda: menos de lo que preveía el diseño («solo el identificador de la serie») |
| Importar índices | CSV de formato fijo (`series;date;value`) para series propias, en lugar de un perfil `kind: prices` | Un perfil de precios identifica instrumentos, no series; ampliarlo exige cambiar IMPORT_PROFILES (queda abierto) |
| Reparto de la deuda entre bienes | Todas las filas con porcentaje o ninguna (en proporción al valor del día); el último bien recibe el resto | Lo pide el diseño; el reparto no pierde céntimos |
| Enlace de cuotas | Mismo enfoque que 5.8.4 (unicidad mutua, ±7 días, coste acotado), tolerancia de importe 15 % con aviso si difiere más de 0,01; reparto guardado: capital del cuadro y el resto como intereses | Una revisión no registrada cambia la cuota más que un 1 %; guardar el reparto hace que 5.10 no dependa del cuadro y que capital + intereses sumen siempre el cargo |
| Reparto en ingresos y gastos | El enlace no cambia el movimiento: su aportación se sustituye por intereses (`expense.loan_interest`, categoría de sistema nueva de primer nivel) y comisión (`expense.bank_fees`) | Como `planned_link`, sin `original` que deshacer; una sola categoría nueva |
| Protección del movimiento enlazado | No se puede cambiar su importe, divisa, cuenta ni tipo (`E_MOVEMENT_HAS_LOAN_LINK`) | El reparto guardado dejaría de sumar el importe y rompería la identidad de 5.10 |
| Enlaces en la importación | Tras confirmar el lote, aviso con el número de cuotas por enlazar y acceso a la pantalla; no en la vista previa | El diseño pide proponerlas al importar; hacerlo en la vista previa obligaría a ampliar el estado de 6.6.3. Con el aviso, el usuario las enlaza en un clic con el mismo cálculo acotado |
| Compras, ventas y desembolsos | Se marcan con la categoría existente `internal.own_assets` | No hace falta un tipo de enlace nuevo; el mecanismo ya existe (decisión 27) |
| Liquidez y depósitos | La cifra L no cambia (resumen, cobertura, sensor); la proyección parte de L sin depósitos y suma cada vencimiento en su mes, también en el conservador | Evita contarlos dos veces sin cambiar ninguna cifra ya publicada; un depósito que vence es dinero propio, no un ingreso previsto |
| Cuotas en la previsión | Fuente `loan` con la cuota completa; entran en «gastos previstos del horizonte» y en el sensor `planned_expenses`; aviso si una partida parece duplicarla; `include_in_forecast` por préstamo | Lo pide el diseño; sin préstamos ninguna cifra cambia |
| Patrimonio por tipo | Grupos `asset_real_estate`, `asset_vehicle`, `asset_other` y `debt` (negativo); Σ grupos = PN | Lo pide el diseño; la identidad se prueba igual |
| Sensor `net_worth` | No cambia de significado (patrimonio financiero); nuevos `net_worth_total` y `loans_outstanding`, desactivados por defecto | El mismo criterio que la dev3: no cambiar el significado de un sensor publicado (sus estadísticas en HA) |
| Caché del cuadro | No se guarda ni se cachea en base de datos: se calcula al vuelo | ≤ 600 cuotas por préstamo y ≤ 50 préstamos cuestan milisegundos; una caché añadiría invalidaciones sin beneficio medible (el diseño preveía cachearlo) |
| Rutas | `/assets` (no `/properties`), `/indices`, `/loans`, `/loans/links`, `/networth` | Los bienes no son solo inmuebles |

**Abierto** (dev6): importar el cuadro del banco (perfil nuevo); importar índices con un perfil;
amortizaciones anticipadas fuera de fecha de cuota; redondeo del tipo ARM a 1/8; divisas sin
céntimos en el cuadro; seguros y comisiones periódicas dentro de la cuota; titularidad variable;
tabla de embarcaciones de la orden de Hacienda; catálogo estático de series del INE y de Eurostat
(hoy se buscan en la tabla descargada). **[V] a verificar al implementar**: rutas, parámetros y
formatos de las tres fuentes de índices (7.6), tamaño de sus respuestas, que la tabla 80270 sea la
del índice, y los porcentajes y la vigencia del anexo IV de la Orden HAC/1501/2025.

## 2026-12-22 — 0.1.0.dev5: corrección de la dev4 y renumeración

La 0.1.0.dev5 es una corrección de la dev4 (tras una decisión en «Resumen», la recarga volvía a
la pestaña «Fichero»: la dirección de la página ahora sigue a la pestaña visible). Como el
add-on necesita una versión mayor para actualizarse, los bienes y préstamos (fase 8c) pasan a la
0.1.0.dev6, sin otro cambio.

## 2026-12-22 — Fase 8b: cambios de la implementación de la 0.1.0.dev4 (revisión de cierre)

Cambios respecto a la especificación inicial, ya reflejados en SPEC 6.7, 9, 10.2 y 13 (fila 8b).

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Tope de la rejilla editable (F10-M2) | 50 000 filas en total (todas las hojas); el lector sigue admitiendo 100 000 | Con 100 000 filas una edición retenía el bloqueo de escritura demasiado; con 50 000, ~1 s como máximo |
| Ensamblado y escritura | El ensamblado se calcula en una sesión de solo lectura; después, una transacción de escritura corta revalida `grid_version`, estado del lote y estado guardado y escribe (si algo cambió, 409 `E_GRID_STALE`) | No se mantiene abierta una transacción de escritura mientras se trabaja; el control optimista sigue siendo atómico |
| `replace` acotado (F10-M1) | ≤ 20 operaciones `replace` y ≤ 64 Mi caracteres recorridos por petición (`E_GRID_LIMIT`) | Cada `replace` recorre toda la rejilla: sin tope, una petición pequeña podía costar minutos |
| Protección al copiar (F10-M3, F10-B4) | La regla se aplica tras `lstrip` (los espacios iniciales no esquivan el prefijo); un `-` inicial queda sin prefijo solo si todo el texto es un número | Los espacios delante de `=` y textos como `-1+1` o `-x` se evaluaban al pegar en una hoja de cálculo |
| Borrado seguro (F10-B3) | `PRAGMA secure_delete = ON` y truncado del WAL tras borrar el borrador | Las celdas del fichero no quedan en páginas libres ni en el WAL (cierra ese punto abierto de la entrada siguiente) |
| U+007F | Se rechaza en las celdas escritas (`E_GRID_CELL_CHARS`), como el resto de controles | Coherencia con la regla de caracteres de 6.7.2 |
| Numeración de la vista previa | Corregido un desfase de +1 en los números de fila y de hoja mostrados | Los números deben coincidir con los del fichero y con `row_key` |
| Lápidas (F10-I1) | Una lápida sobrevive al borrado del movimiento corregido; solo se libera revirtiendo el lote | Si no, borrar el movimiento corregido y reimportar el original volvería a importar la versión sin corregir |
| Cuerpo no JSON | `Content-Type` distinto de JSON en `grid/edits` → 400 `E_BODY_INVALID` | Un código cerrado ya existente; nunca se intenta leer otro formato |
| Posiciones y precios | No dejan lápidas | Ya estaba decidido en la especificación (fila «Reimportar el original» de la entrada siguiente); la implementación lo cumple |

**Abierto**: los códigos específicos de motivo para «no editable» (hoy `W_GRID_UNAVAILABLE` y
`E_GRID_NOT_EDITABLE` con los motivos internos `source`, `status`, `trial` y `legacy`) se listarán
en SPEC 9 cuando el backend los añada a `app/api/errors.py`.

## 2026-12-22 — Fase 8b: especificación de la 0.1.0.dev4, edición del fichero en la vista previa (agente `arquitecto`)

Detalle en SPEC 4.2 (`import_grid_row`, `import_edit_tombstone`, columnas nuevas de
`import_batch`, `import_row` y `movement`), 6 (pasos 7b, 8 y 9), 6.7, 8.2, 9, 10, 10.2, 13 (fila
8b), 14.1 (amenazas 17–20) y 15.1. Parte del diseño aprobado el 2026-12-22
(`docs/design/phase-8.md`, «Edición del fichero al importar») y cierra las cuatro decisiones
abiertas del esbozo. El diseño de la fase 8 lo aprobó el mantenedor el 2026-12-22 y la 0.1.0.dev4
está implementada (cambios de la implementación en la entrada siguiente).

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Dónde viven las celdas (abierta 1) | Opción (a): tabla del borrador `import_grid_row`, una fila por fila leída o insertada, con `orig_cells` (lo leído) y `cells` (lo actual, NULL si no cambia), en JSON con etiquetas de tipo; migración 0010; se borra al confirmar, descartar o caducar. El fichero no se guarda ni se vuelve a abrir | No se vuelve a abrir un fichero hostil; permite paginar, comparar y deshacer; el criterio «/data/tmp vacío» de la fase 3 sigue igual; los conceptos ya pasan 24 h en `import_row` |
| Estado neto en lugar de registro de operaciones | Se sustituye la tabla `import_cell_edit` del diseño (operaciones en orden) por el estado neto por fila | El coste de revalidar y el recuento de filas editadas no dependen de la historia; deshacer va en el navegador, así que el servidor no necesita la lista |
| Deshacer y rehacer (abierta 2) | En el navegador (pila de 100 peticiones, en memoria). El servidor calcula y devuelve en cada respuesta las operaciones inversas y de repetición; deshacer y rehacer son peticiones de edición normales con la versión actual; las inversas solo usan `set_cells` (con `null` = volver al original), `delete_rows` y `restore_rows` | El servidor es el único que conoce los valores anteriores (también de celdas no cargadas en la página); así el cliente no guarda datos y las inversas siempre caben en los límites |
| Identidad de fila | `row_key` estable (número de fila del fichero; las insertadas, máx + 1, sin reutilizar) separado del orden (`position` con huecos de 1 024); `SourceRef.row` = `row_key`; eliminar es una marca (`deleted`) para poder restaurar con la misma identidad | El diff por fila, las decisiones de la vista previa y deshacer necesitan una identidad que no cambie al insertar o eliminar; sin ediciones coincide con el número de fila actual y nada cambia |
| Tipo de una celda editada | Texto, salvo que sea la forma canónica del tipo nativo de la celda de referencia (la original o, si estaba vacía o la fila es nueva, la de la fila visible anterior en la misma columna) | Editar una fecha o un número nativo de un XLSX con lo que se ve en pantalla no debe cambiar cómo lo lee el perfil; en CSV y HTML no aplica |
| Revalidación | Extracción e interpretación en el **proceso hijo aislado** del lector (como pide el diseño), con la rejilla como entrada y JSON con etiquetas como salida; ensamblado en el proceso principal; atómica con control optimista (`grid_version`, 409 `E_GRID_STALE`); sin transacción de escritura abierta mientras trabaja el hijo; un cerrojo por lote | Es la única vía por la que el usuario puede meter texto arbitrario y repetido en el flujo: el hijo da un tope duro de CPU y memoria; la atomicidad evita estados a medias; la lección del hallazgo alto de la 0.1.0.dev2 pide coste acotado |
| Límites | Los del lector para la lectura (100 000 filas, sin cambios); la rejilla editable, como mucho 50 000 filas en total (F10-M2; por encima, `W_GRID_UNAVAILABLE` y se importa sin edición); columnas (200), celdas leídas (4 096) y hojas (50); además 32 MiB de rejilla, 500 caracteres por celda escrita, 5 000 operaciones, 50 000 celdas, 2 000 filas creadas y 4 MiB de cuerpo por petición, pegado de 2 MiB y 2 000 líneas | Los del diseño (500 caracteres, 5 000 cambios) más los necesarios para acotar memoria y tiempo; 50 000 celdas permiten pegar 1 000 filas de hasta 50 columnas en una petición |
| Diff | Por identidad de fila con un error por fila: Corregidas, Siguen (con `changed` si cambia el error), Nuevas y Eliminadas; errores de lote por (código, campo); avisos solo contados; frente a la versión anterior | Es lo que pide el diseño, con un caso que el diseño no cubría (la fila eliminada); comparar con la versión anterior hace que deshacer muestre lo contrario de lo que se hizo |
| Deduplicación | La clave de un movimiento se calcula con los valores editados y el ordinal sobre las filas no eliminadas en orden de `position` | Una fila corregida debe deduplicarse como si el fichero hubiera traído ese valor |
| Reimportar el original | Lápidas (`import_edit_tombstone`) por fila de datos cuyo registro cambió o que se eliminó, con la huella del registro original, su ordinal y la cuenta del lote; en toda vista previa `transactions`/`cash`, una fila con lápida pasa a `duplicate` (`W_ROW_EDITED_EARLIER`) y no cuenta para los ordinales; revertir borra las lápidas. `positions` y `prices` no las usan | Sin lápidas, reimportar el original volvería a importar con otra clave la versión sin corregir de una fila válida editada, o una operación que el usuario eliminó; excluirlas de los ordinales hace que las demás filas reciban exactamente la clave con la que se confirmaron (propiedad «0 movimientos nuevos») |
| Registro como base de la marca y de las lápidas | Se compara el `RawRecord` (campos y metadatos tras `sections` y `fill_down`), no las celdas | Una fila sin tocar puede cambiar por `fill_down` o por un metadato editado; una celda de una columna que el perfil no usa no debe marcar nada |
| Marca de fila editada (abierta 3) | `movement.edited_row` (0/1) más `import_batch.edit_counts` (recuentos y `fixed` por `código:campo`, sin valores); posiciones y precios, solo el recuento del lote | Una columna booleana es lo más simple de filtrar y mostrar; el recuento del lote cubre el historial y la sugerencia de perfil sin guardar valores |
| Sugerencia de perfil (abierta 4) | Si el error actual `código:campo` se corrigió a mano en al menos 2 de los 3 últimos lotes confirmados del mismo perfil | Dos repeticiones distinguen un patrón de un fallo aislado; mirar solo 3 lotes evita avisos por fallos antiguos ya corregidos en el perfil |
| Decisiones de la vista previa | Se conservan por `row_key`; se descartan (y se cuentan, `W_DECISION_DROPPED`) las de filas eliminadas o cuyo resultado interpretado cambia | El usuario decidió sobre otros valores; los alias por texto no dependen de la fila |
| Lotes no editables | Prueba de verificación de perfiles (`trial`), Portfolio Performance y CSV de precios | Verificar un perfil sobre un fichero corregido a mano anularía la verificación; los otros dos formatos no pasan por perfiles |
| Perfil cambiado durante la vista previa | 409 `E_PREVIEW_STALE`: hay que volver a subir el fichero | Es la regla actual; reinterpretar la rejilla con otra versión del perfil queda abierto |
| Copiar | Prefijo `'` en las celdas de texto que empiezan por `=`, `+`, `@`, tabulador, CR, LF o `-` no seguido de dígito, `.` o `,` | Pegar en una hoja de cálculo ejecutaría la fórmula; la excepción del `-` no estropea los importes negativos |
| Interfaz | Rejilla con `role="grid"`, foco itinerante y atajos de hoja de cálculo; componente Alpine en un fichero JS propio con `fetch` y textos por `textContent`; páginas de 200 filas y ≤ 1 000 en el DOM; en móvil, campo de edición inferior y menú «Fila» | Accesible con teclado y lector de pantalla dentro de la CSP actual, sin dependencias nuevas |

**Abierto** (dev4): descargar el fichero corregido; reinterpretar la rejilla con una versión nueva
del perfil sin volver a subir el fichero; buscar sin distinguir mayúsculas; deshacer tras recargar
la página; marca propia en `declared_position` y `price`. (Resuelto en la implementación:
`PRAGMA secure_delete = ON` con truncado del WAL, F10-B3.) Los avisos nuevos (`W_GRID_UNAVAILABLE`,
`W_ROW_EDITED_EARLIER`, `W_DECISION_DROPPED`) se añadirán a IMPORT_PROFILES 20 al implementar.

## 2026-12-22 — Aclaraciones de la revisión de cierre de la 0.1.0.dev3 (agente `arquitecto`)

Precisiones de SPEC 5.8.2, 5.8.3, 5.8.4, 5.10, 5.11.2, 5.12, 8.4 ter, 9 y 13 (fila 8a, criterios 4,
6, 7 y 9). Ninguna cambia una cifra de los ejemplos a mano.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Aceptar una propuesta | `rule` obligatorio (`monthly:`, `yearly:` o `months:M,M`, el texto de `rule_text`), igual al de la propuesta mostrada; falta o mal formado → 400; distinto de la regla actual del grupo → 409 `E_PROPOSAL_STALE`. `GET /forecast/proposals` devuelve `rule` y `currency` | Sin la regla, el servidor no puede saber si lo que el administrador vio sigue siendo lo que propone (un grupo puede pasar de anual a mensual entre la vista y el envío) |
| Divisa de la detección | Un grupo de una sola divisa se evalúa (A_g, mediana, tolerancia) y se propone en esa divisa; uno de varias, en base. Orden por el equivalente en base | La condición 2 de 5.8.4 exige `m.currency = p.currency`: una partida propuesta en base nunca se enlazaría con sus propios movimientos en otra divisa; evaluar en la divisa original evita además falsos «variables» por el tipo de cambio |
| Qué partidas cubren su categoría en ū | Solo las recurrentes que no terminaron antes de la ventana (`until` vacío o ≥ su inicio) o las que tienen alguna ocurrencia en la ventana o el horizonte; la propiedad «activar no aumenta ū» se limita a categorías con valor neto ≥ 0 en la ventana | Una partida puntual pasada o terminada borraba todo el historial de su categoría; con devoluciones netas, cubrir la categoría puede subir ū legítimamente |
| Enlaces que dejan de contar | Un enlace `applied` cuyo movimiento deja de ser contado (pasa a `internal` o a un traspaso aceptado de 6.6) se conserva pero se ignora para el real, la desviación media y la cobertura; la ocurrencia vuelve a `pending`/`overdue` | El enlace no modifica el movimiento (sin protección de 6.6.5); ignorarlo mantiene coherentes previsión e informes sin borrar nada que el usuario pueda querer recuperar |
| Primer mes con datos | Se calcula sobre el conjunto contado: un movimiento `internal` o un traspaso aceptado no lo adelanta (5.10, 5.8.2, 5.11, 5.12) | Si no, un movimiento que no cuenta cambiaría cifras de los informes (MA3, `avg12`, tasas de 12 meses) contra el criterio 9 |
| Cambio de sentido | Cambiar `direction` de una partida con enlaces `applied` → 409 `E_ITEM_HAS_LINKS` (código nuevo; no existía en `app/api/errors.py`) | Los enlaces dejarían de cumplir la condición de signo; deshacerlos antes es explícito y no pierde datos en silencio |
| Ventana de enlaces | Días contados con los dos extremos: to − from + 1 ≤ 731 (`LINK_MAX_SPAN_DAYS`), la misma cuenta que `range` de los informes | Una sola convención de rangos en la aplicación; el test fija 731 aceptado y 732 rechazado |

**Abierto**: la pantalla de enlaces no marca de forma especial los enlaces aplicados no efectivos
(se ven en «Aplicados» y se pueden deshacer); si hace falta, se añade una marca en una versión
posterior.

## 2026-12-22 — Fase 8: especificación de la 0.1.0.dev3 y esbozo de la dev4 y la dev5 (agente `arquitecto`)

El mantenedor aprobó el 2026-12-22 el diseño completo de la fase 8 (`docs/design/phase-8.md`) con
todas sus casillas: orden de entrega dev3 (informes y previsión), dev4 (edición del fichero), dev5
(bienes y préstamos); las cuatro vistas «En esta fase»; bienes fuera de TWR/XIRR y dentro del
patrimonio; intereses como gasto y capital no; índices de referencia tecleados; modelos de
valoración por defecto; descargas de índices por fuente, desactivadas por defecto; previsión de
ingresos y gastos con tres escenarios en la dev3. Especificación en SPEC 3, 4.2, 5.8, 5.10, 5.11,
5.12, 8.4 ter, 9, 10, 11, 13 (filas 8a, 8b y 8c), 14.1 (amenazas 13–16) y 15 (esbozos).

| Tema | Decisión | Motivo |
| --- | --- | --- |
| `planned_expense` → `planned_item` (migración 0009) | Tabla nueva con `direction`, `amount_kind`, `amount_min`, `amount_max`, `months`, `account_id`, `tracked_from`, `counterparty_key` y `origin`; copia de cada fila con el **mismo id** como gasto fijo; se borra la tabla antigua; `downgrade` con pérdida (solo vuelven los gastos sin `months`), probado | Una sola tabla para ingresos y gastos evita duplicar ocurrencias, formularios y rutas; conservar los ids mantiene válidos los enlaces y la auditoría |
| Recurrencia `months` | Lista canónica `6,12` en una columna con CHECK; el mes de `first_due` debe estar en la lista; día ajustado a fin de mes | Cubre pagas extra y pagos semestrales irregulares sin una tabla hija |
| Importe fijo o variable | Esperado obligatorio; mínimo y máximo opcionales solo en variables; la banda del escenario estimado usa mínimos y máximos | Lo pide el diseño; dos columnas nulas son más simples que una tabla de escenarios |
| Tres escenarios | Conservador = L − gastos (el de la dev2); previsto = L + ingresos − gastos; estimado = previsto + parte del mes por vivir × (ū_inc − ū_exp). Ventanas mensuales iguales a la proyección de la dev2 | Mantiene la cifra prudente y añade la realista sin cambiar las que ya se ven en el resumen y en MQTT |
| No contar dos veces | ū se calcula sin los movimientos cubiertos: enlazados a una partida activa o con la categoría (o una hija) de una partida activa. Ventana de 12 meses completos, mínimo 3 | Es la regla del diseño («por su categoría o por haberse enlazado»); exigir partida activa hace que desactivarla devuelva sus movimientos a la media |
| Proyección de ahorro (5.10) | `s` = `s_est` = media de ingresos − gastos previstos de los 12 meses siguientes + ū; sin partidas activas coincide con el ahorro medio anterior | El diseño pide usar el escenario estimado; la coincidencia sin partidas evita un cambio de cifras para quien no use la previsión |
| Gancho para la dev5 | `ForecastSource` con `Occurrence.source`; en la dev3 solo `planned`. Cuotas (`loan`) y vencimientos (`deposit`) llegan en la dev5; hasta entonces los depósitos siguen en L y el calendario los muestra como informativos | El encargo deja la inclusión automática para la dev5; así la dev3 no cambia la liquidez actual |
| Detección de recurrentes | Grupo = sentido + clave de contraparte o, sin contraparte, categoría; un mes cuenta con 1 o 2 movimientos; regla mensual: ≥ 3 de los últimos 4 meses dentro de ±10 % de la mediana; anual: mismo mes 2 años seguidos con el grupo en ≤ 2 meses del último año (1 mes → `yearly`, 2 → `months`); importe = mediana; al vuelo, sin guardar propuestas; descartes en `forecast_dismissal` | La mediana resiste un mes atípico; el máximo de 2 movimientos por mes evita proponer compras frecuentes (supermercado) que el diseño no busca; los dos límites del año evitan proponer como anual algo mensual con importes dispersos |
| Clave de contraparte | HMAC-SHA256 con `secret.key` del texto normalizado, en hex; prefijos distintos para contraparte y concepto | Permite agrupar, filtrar la lista de movimientos y recordar la contraparte de una partida sin poner textos en URLs, logs ni en `planned_item` (WEB-I2) |
| Previsto frente a real | Enlaces en `planned_link` (aplicados y descartados), unicidad mutua de 6.6.2, ±7 días, ±1 % en fijas, mínimo–máximo o ±10 % en variables, misma cuenta si la partida la tiene; coste acotado (`LINK_SCAN_MAX`, `MATCH_PAIR_BUDGET`, ventana ≤ 731 días); sin protección del movimiento (CASCADE) | Reutiliza el enfoque de la dev2 y su lección de coste; el enlace no modifica el movimiento, así que no hace falta el `original` ni la protección de 6.6.5 |
| Desviación de la previsión | WAPE: Σ \|real − previsto\| / Σ previsto de las ocurrencias de los 12 meses completos anteriores ya vencidas (las no enlazadas cuentan con real 0), con ≥ 3 meses; `tracked_from` evita contar como vencidas las ocurrencias anteriores a la creación | Una sola cifra comprensible, ponderada por importe, que no compensa errores de signo contrario |
| Informes | Mismas reglas que 5.10 (movimientos contados, signos, devoluciones); filtro de titulares por peso `share_pct`; cifras sin cuantizar hasta presentar; `avg12` = media de los 12 meses **anteriores** al periodo × meses del periodo, solo en periodos de meses completos | Una cifra de un informe nunca contradice la de «Ingresos y gastos»; comparar con una media que incluye el propio periodo diluiría la diferencia (se deja dicho que difiere de la tarjeta de 5.10) |
| Sankey | Categorías de primer nivel; las de saldo neto negativo cambian de lado; nodo «Ahorro» o «Déficit»; ≤ 12 nodos por lado; SVG dibujado en el servidor con atributos de presentación y tabla equivalente | Garantiza Σ izquierda = Σ derecha; sin dependencias JS nuevas y compatible con la CSP sin `style=` |
| Mapa de calor | Tabla HTML con clases `heat-0`…`heat-9`, k = ⌈9 × v / máx⌉ | Sin JavaScript ni estilos en línea; fácil de probar |
| Contrapartes | Agrupación por clave de contraparte y, si falta, de concepto; 20 + «Otras» | Muchos extractos no traen contraparte; el concepto es lo único disponible |
| Exportación de informes | `GET /reports/export` nivel V, auditada con `report.export`; protección de fórmulas común; XLSX con un generador propio mínimo | El `viewer` ya ve esos datos; un generador de una hoja sin fórmulas evita una dependencia nueva y se comprueba con el lector propio |
| Patrimonio por tipo | Agrupación por `instrument.kind` (o por clase de activo) con `cash` para cajas y R_a; Σ grupos = valor del hogar | Es lo que enumera el diseño (efectivo, fondos, acciones, planes); la identidad se prueba igual que la caché |
| Fijos y variables | Fijo = grupo que cumple la regla mensual en su mes o movimiento enlazado a una partida recurrente | Reutiliza la detección; no hace falta marcar nada a mano |
| Rutas | `/forecast*` y `/reports*`; `/planned-expenses*` y `/liquidity` redirigen (308) con nivel V; los `POST` antiguos desaparecen | Un nombre acorde con ingresos y gastos sin romper marcadores |
| MQTT | `planned_expenses` sigue siendo solo gastos; la dev3 no añade sensores | Evita cambiar el significado de un sensor ya publicado |

**Abierto** (dev3): el informe «Una categoría en el tiempo» no admite «sin categoría»; la detección
no agrupa conceptos variables sin contraparte ni categoría; los enlaces previsto ↔ real no se
proponen en la vista previa de importación (solo en la pantalla); no hay estado «no ocurrió» para
una ocurrencia (cuenta como vencida con real 0).

**Abierto** (dev4 y dev5, SPEC 15): dónde viven las celdas en bruto del borrador (recomendado:
tabla del borrador en lugar de conservar el fichero), deshacer en el navegador o en el servidor,
marca de fila editada, umbral de sugerencia de perfil; representación del pago de capital en el
motor de bolsas (recomendado provisionalmente: préstamos fuera del motor y patrimonio neto aparte),
carencia y novación, importación del cuadro del banco, forma del aviso de revisión; URLs y formatos
de INE, Eurostat y FHFA y porcentajes del anexo IV de la Orden HAC/1501/2025, a verificar al
implementar.

**Corrección de redacción del diseño.** El criterio «el escenario previsto sube 1 200 € al mes
sobre el conservador» se precisa en SPEC 5.8.2: con un ingreso de 2 000 € y un gasto de 800 €
mensuales, el previsto sube 1 200 € al mes y su distancia con el conservador crece 2 000 € al mes.

## 2026-12-22 — Mejoras 0.1.0.dev2: traspasos y cargos internos, página de instrumento (fase 7, agente `arquitecto`)

El mantenedor aprobó el 2026-12-22 el paquete de mejoras de la 0.1.0.dev2. Especificación en SPEC
4.2 (`movement_match`), 5.10, 6.6, 8.2, 8.4, 9, 10, 10.1, 13 (fase 7) y 14 (decisión 27 revisada).

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Decisión 27 revisada | Se añade un detector que **solo propone**; nada cambia sin que un administrador acepte cada propuesta (o pulse «Aceptar todas las propuestas sin ambigüedad»), todo lo aceptado se puede deshacer y lo descartado no vuelve | Lo pidió el mantenedor tras la primera prueba en HA; la aceptación explícita y el deshacer acotan el riesgo de falsos positivos que motivó la decisión original |
| Importes exactos | Traspaso: `in = −out` exacto; cargo: importe de la línea = importe de la operación exacto; misma divisa | 4.2 ya exige `amount_out = −amount_in` en las transferencias de efectivo (la tolerancia de § 15 es solo para valores); en un cargo, una diferencia dejaría la caja descuadrada frente al extracto |
| Ventana | `MATCH_MAX_DAYS = 5`, el `max_days` por defecto de los perfiles `cash`. Traspaso: entrada entre 0 y 5 días después de la salida (4.2). Cargo: ±5 días | Reutiliza el valor existente; la entrada nunca antecede a la salida en una pareja válida |
| Qué filas participan en la importación | Solo filas de perfiles `cash` clasificadas por el signo (`ParsedCashLine.by_sign`); las de una regla explícita de `types` y las de perfiles `transactions`, no | El problema aparece precisamente cuando el perfil no sabe qué es la línea; si el perfil lo dice, se respeta |
| Elegibilidad | Patas: sin instrumento, caja propia (sin liquidación ni `cash_account_id`), cuenta sin archivar, sin pareja, no de conciliación, y sin categoría **manual** de ingreso o gasto. Operaciones: `buy`/`sell` cuya caja es la de la cuenta de la línea (`ignore`) o EXTERIOR (`link`); si su caja es otra cuenta, no se propone | Una categoría manual es una decisión del usuario; cambiar de dónde sale el dinero de una operación que ya lo dice sería alterar un hecho registrado |
| Ambigüedad | Solo se propone un par si cada lado es el único candidato del otro (como § 15); el resto se lista como ambiguo con ≤ 5 candidatos y el usuario elige. En la vista previa, el universo incluye los candidatos de los candidatos (ventana doble) | Evita dar por única una pareja que no lo es; mismo criterio que el emparejamiento existente |
| Límites | Vista previa: consultas por importe canónico (texto de 4.1) en tandas de 500, máximo 5 000 filas por consulta; si se llega, ninguna propuesta y `W_MATCH_TRUNCATED`. Pantalla: ventana ≤ 731 días, ≤ 20 000 movimientos (si no, `W_SCAN_TRUNCATED`), cálculo en memoria y página de 50 | Truncar y aun así proponer podría crear unicidades falsas; la comparación por texto canónico es exacta porque los importes se guardan cuantizados |
| Cargo de una compra sin caja: `link` | Se fija `cash_account_id` de la operación a la cuenta de la línea y la línea se absorbe, en lugar de dejarla con la categoría `internal` | Es el uso previsto de `cash_account_id` (4.3) y lo que la decisión 27 ya llamaba preferible; con `internal` quedan dos flujos externos que se compensan en fechas distintas y mueven el patrimonio y el denominador del TWR del hogar; con `link`, f = 0 y X no lleva nada |
| Almacenamiento: tabla `movement_match` (migración 0008) | Una tabla para aplicadas y descartadas, con `original` (JSON validado con pydantic) para deshacer, y columnas de «lápida» de la línea absorbida | Las conversiones desde la pantalla no tienen lote, así que `import_batch.state` (precedente del saldo inicial movido) no basta; una sola tabla da auditoría, deshacer, reversión y deduplicación con índices |
| Línea absorbida | No existe como movimiento (en la importación no se escribe; desde la pantalla se borra y se guarda entera en `original.absorbed`); su `(cuenta, dedupe_key)` queda como lápida y una fila igual en una reimportación es `duplicate`; deshacer la reinserta con el mismo id (`AUTOINCREMENT`) | Ningún tipo de movimiento expresa «línea ya registrada por otra»; sin lápida, reimportar el extracto la volvería a meter |
| Reversión de lotes | El lote que creó una correspondencia la deshace al revertirse y restaura exactamente las patas de otros lotes; si una correspondencia ajena depende de sus movimientos, `E_BATCH_HAS_MATCHES` | Mismo patrón que `E_BATCH_HAS_RECONCILIATION`: explícito y comprobable, sin deshacer en cascada lo que decidió otro |
| Protección | Mientras un movimiento está en una correspondencia aplicada no se borra, no se desempareja y no cambian cuenta, tipo, fecha, importe, divisa, `cash_account_id` ni `transfer_peer_id` (`E_MOVEMENT_HAS_MATCH`) | Mantiene válido el `original` para deshacer |
| Deshacer deja descartado | Deshacer desde la pantalla crea un descarte del mismo par; «Volver a proponer» lo quita | Si no, la propuesta reaparecería al instante |
| Auditoría | Acciones `match.apply`, `match.undo`, `match.dismiss`, `match.restore` con ids, tipo, acción, origen y lote; nunca importes ni textos; `movement_match` entra en `AUDITED_TABLES`, la exportación completa y el borrado total | LCE-I1, INC-I1 |
| Página de instrumento | Posición agregada (Σ de `holdings` del ámbito instrumento), gráfico existente `/charts/instrument/{id}/series.json`, rentabilidades YTD, 1 año y desde el inicio, y variación de precio 1m/6m/YTD/1a desde los precios guardados aunque no haya posición. Una sola definición de periodos (`period_start`), la de los gráficos; la referencia de la variación es el cierre de la víspera del periodo, ajustada por desdoblamientos, en divisa del instrumento, «sin datos» si la referencia falta o tiene más de 7 días | Consistencia con la cuenta y con el TWR (la variación coincide con el TWR de una posición mantenida sin flujos); el instrumento en seguimiento también interesa sin posición |
| Esquema de perfiles | Sin cambios (sigue v1); nota en IMPORT_PROFILES § 15 | Las propuestas no dependen de nada declarado en el perfil |

**Abierto** (SPEC 6.6.8): traspasos con comisión en la misma línea, entre divisas o n:m;
dividendos e intereses abonados en la cuenta corriente y registrados también en la de valores;
propuestas en la importación de un fichero de operaciones posterior al extracto (hoy, solo en la
pantalla); constantes no configurables.

## 2026-12-21 — Publicación privada, pruebas de extremo a extremo y revisión de documentación (fase 6)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Firma y procedencia mientras el repositorio es privado (1.14.2, 10.3.1) | En `.github/workflows/release.yml` la firma `cosign` keyless, la atestación del SBOM y la de procedencia de GitHub solo se ejecutan con `if: !github.event.repository.private`. Las imágenes van a GHCR como paquetes privados. Al hacer público el repositorio, la firma se activa sola | Esas atestaciones escriben la identidad del repositorio en el registro público Rekor; con el repositorio privado no hay nada que publicar. Test `tests/packaging/test_release_workflow.py::test_release_signs_attests_and_never_publishes` |
| Criterio 7 de la fase 6 (etiqueta 1.0) aplazado | La etiqueta 1.0 no se crea hasta que el mantenedor pase la lista de comprobación del add-on en su Home Assistant (`docs/addon-checklist.es.md`). Los criterios 1 a 6 se verifican sin ella | El CI no tiene Home Assistant real ni Ingress del Supervisor; solo el mantenedor puede probar en su instalación |
| Recorridos extremo a extremo (criterio 1) | `tests/e2e` sirve la aplicación detrás de `IngressProxy`, una capa ASGI que imita al proxy del Supervisor (prefijo de Ingress, cabeceras `X-Ingress-Path` y de identidad). Los perfiles de la demo (`demo/profiles/*.yaml`) se instalan directamente en la base de datos, con la misma validación que un fichero de perfil; solo el perfil que recorre la propia interfaz se crea con clics | Un clic por perfil y por recorrido haría la suite lenta y frágil. Límite: no prueba el Supervisor real ni la aplicación móvil de Home Assistant, que quedan en la lista manual |
| Escaneo nocturno (14.2.1) | `.github/workflows/nightly.yml` repite cada noche pip-audit y Trivy sobre las imágenes reconstruidas sin caché. Solo lee y falla con hallazgos; no publica nada | Un CI verde no ve avisos nuevos sobre dependencias ya fijadas |
| Dependabot con enfriamiento de 7 días (1.14.3, 14.2.1) | `.github/dependabot.yml`: una actualización semanal y agrupada por ecosistema (acciones, Docker, uv y herramientas de CI), con `cooldown.default-days: 7`. Se ejecuta dentro de GitHub con `GITHUB_TOKEN`, sin servicio externo | Una versión publicada por error o comprometida suele retirarse en pocos días; el enfriamiento espera a que ocurra antes de proponerla. Límite: no lee las bases de imagen declaradas con `ARG`; las revisa el Trivy nocturno |
| Add-on local (criterio 1 de la lista manual) | `scripts/make_local_addon.sh` monta una carpeta autocontenida: `Dockerfile` con la etapa `addon`, `app/`, `docker/`, `pyproject.toml`, `uv.lock` y un `config.yaml` **sin `image:`**, para que Home Assistant construya la imagen en la propia máquina | Mientras el repositorio y las imágenes son privados, ni la tienda de repositorios ni GHCR sirven. La documentación de usuario avisa de que la instalación desde la tienda y desde la imagen publicada no está disponible todavía |

## 2026-12-21 — Correcciones de la revisión de la fase 5 (agente `revisor`)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Liquidez y gastos previstos (I1) | Una sola definición de SPEC 5.8 en `app/core/calc/liquidity.py` (`liquidity_figures`): caja de las cuentas `counts_as_liquidity` más los depósitos que vencen dentro del horizonte; gastos previstos con `planned_in_base_lenient`. Lo usan `SummaryService`, `/liquidity` y `app/mqtt/snapshot.py`. El ahorro del último mes (`app/cashflow/headline.py`) es `None` si no hay datos. Los titulares archivados no entran en el resumen ni en los sensores. Un cambio sin tipo de cambio se omite y se avisa (`stale_fx`) | El resumen y el sensor divergían (criterio 6) |
| «Sin categoría» (I2) | `is_categorizable` (SPEC 5.10) tiene una forma SQL, `uncategorized_condition()` en `app/db/repository.py`, que usan el aviso del resumen y el filtro `uncategorized=true` de `/movements`; cada fila de `/movements` lleva `categorizable`. `dividend` ya no cuenta (lleva instrumento) | Tres listas distintas |
| `/liquidity` (I3) | Usa `liquidity_horizon_months` (`SummaryService.liquidity_projection`), sin acceso privado ni `except` desnudo | Estaba fijo a 12 |
| Rendimiento del resumen (I4) | Perfilado (cProfile) del cálculo real sobre la demo completa más el fichero `--large`: de los ≈ 6,4 s, ≈ 6 s eran la copia de todos los lotes vivos de cada posición en cada movimiento (`_Position.record`, cuadrático: 8,8 millones de lotes copiados) y la suma de unidades de la cola en cada consumo; el resto, cargar los movimientos como objetos ORM (dos veces: resumen y ahorro) y valorar cada bolsa cada día para el TWR. Cambios: (1) la cola FIFO es una ventana de una lista de lotes solo de añadido (cabeza parcial guardada aparte; un desdoblamiento reinicia la ventana) con totales acumulados, así que cada cierre se guarda en O(1); los totales son exactos porque en `CALC_CONTEXT` no se redondea a estas escalas; (2) los movimientos se leen como columnas, no como objetos ORM; (3) el ahorro del resumen reutiliza el libro mayor ya cargado, cortado en el fin de mes (mismo resultado: precios y cambios solo se consultan en fechas ≤ ese día); (4) SPEC 5.9: `daily_account_value` y `daily_flow` se llenan (`app/db/value_cache.py`) de forma perezosa al construir el `Calculator` del resumen y en la tarea diaria, en una transacción de escritura que lee el libro mayor en esa misma transacción; `Calculator.use_daily_values` sirve con esas filas la serie diaria de los ámbitos por cuenta (TWR del resumen, de las cuentas y gráficos), mientras que los valores puntuales (patrimonio, posiciones, valor inicial y final de un periodo) y los flujos se siguen calculando desde el libro mayor, exactos. Filas incompletas o no contiguas se rechazan y se reconstruyen; cualquier fallo al llenar devuelve el cálculo sin caché. Invalidación (por cuenta desde la fecha más antigua, SPEC 4.2): además de los ganchos existentes, `invalidate_cache` incluye las cuentas que tienen el instrumento de un movimiento cambiado (precio implícito y desdoblamientos son del instrumento) e `instrument_ids` para los movimientos borrados (borrado y edición manual, revertir un lote o un fichero de Portfolio Performance); revertir un lote incluye las cuentas de caja de sus movimientos; el importador de Portfolio Performance invalida también por sus precios; cambiar `settlement_account_id` invalida las tres cuentas desde el principio; cambiar `base_currency` o `stale_price_days` vacía la caché; el borrado total la vacía. Cuando un nuevo «hoy» trae un `transfer_in` emparejado con un `transfer_out` ya cacheado, se recalcula desde la salida. **Medido (portátil de referencia del mantenedor, Apple Silicon): ≈ 0,28–0,31 s** por cálculo (p95 de 20 con la caché del resultado invalidada; 0,8 s la primera vez, que llena la caché). El test ya no es `xfail`. Exactitud: todas las cifras del resumen son idénticas con y sin caché salvo el TWR, porque las filas guardan los valores diarios a 4 decimales (SPEC 4.1); en la demo la mayor diferencia es ≈ 9·10⁻⁹ (TWR desde el inicio, 9·10⁻⁷ puntos porcentuales); los tests la acotan (propiedad con la cota de primer orden del redondeo; 10⁻⁶ en la demo). Con un denominador de Dietz casi nulo (valores de céntimos o menos) el redondeo a 4 decimales podría cambiar un rendimiento diario de forma apreciable: es inherente a guardar la caché a la escala de SPEC 4.1 | Criterio 7 solo se cumplía con el resultado cacheado |
| Retardo de inicio de sesión (I6) | Ver la fila de la sección «Decisiones de la fase 5»: capa lenta persistente por cuenta desde el fallo 21 (máximo 15 min), sin bloqueo permanente | AUT-S1 pedía retardo por cuenta; el diseño por (cuenta, IP) lo dejaba solo en memoria |
| Sensores de titulares archivados (I8) | `AggregateSnapshot.archived_holder_slugs`: el publicador retira siempre los sensores de los titulares archivados (también tras un reinicio, cuando ya no recuerda lo publicado); archivar un titular llama a `MqttService.remove_holder` | Quedaban sensores huérfanos en el broker |
| Errores HTML (m3) | Una navegación del navegador (`Accept: text/html`, sin HTMX ni `.json`) que acaba en 400, 403, 404 o 409 recibe `error.html` (contexto `status`, `code`, `message`); si no se puede renderizar, JSON. El 403 es idéntico para ids existentes e inexistentes | Antes el usuario veía JSON |
| `GET /planned-expenses/{id}` (m2) | La variante HTML responde 303 a `/planned-expenses#planned-{id}` (no hay página de detalle); el JSON no cambia | Sin plantilla propia |
| Cuerpos JSON (m5) | `json.loads(parse_float=Decimal)`; `NaN` e `Infinity` se rechazan (400) | Un `float` perdía precisión antes de validar |
| MQTT (m10) | `publish_now` calcula la instantánea fuera del cerrojo y publica dentro; `notify_change` no espera al cálculo | Bloqueaba al hilo que notifica |
| Registro de denegaciones (ASVS 7.1.3, 7.2.2) | `ACCESS_DENIED reason=gate|csrf|level` sin identidad, ruta ni dirección; como máximo 10 líneas por motivo y minuto y una línea `ACCESS_DENIED_SUPPRESSED` con el recuento | Las denegaciones no quedaban en el log |
| TLS mínimo (ASVS 9.1.3) | `enforce_min_tls_version()` fija `minimum_version = TLSv1_2` en el contexto que construye uvicorn (no ofrece opción) | No dependía de la configuración de OpenSSL del sistema |
| `/data/tmp` (ASVS 8.1.2) | `TmpFiles.purge()` al arrancar, antes de atender peticiones | Restos tras una caída |

## 2026-12-21 — Decisiones de la fase 5: add-on, Docker, MQTT e i18n

| Tema | Decisión |
| --- | --- |
| `panel_admin` | `false`, como fija SPEC 11 y D-11 (los niveles los aplica Caudal; con `true` solo los administradores de HA verían el panel y `viewer` y `guest` quedarían fuera). Un test (`tests/packaging/test_addon.py`) lo fija. |
| Opciones del add-on | `admins` (lista de nombres, vacía) y `log_level`. No hay opciones de MQTT: SPEC 11 y 4.2 las dejan en Ajustes (`mqtt_enabled`, `mqtt_sensors`, `mqtt_rounding`) y las credenciales vienen de Supervisor (`services: mqtt:want`); duplicarlas en el add-on abriría dos fuentes de verdad. |
| Imagen del add-on | Una sola imagen multiarquitectura (`ghcr.io/searotor/caudal-addon`, sin `{arch}`) construida desde `docker/Dockerfile` (objetivo `addon`); el add-on no lleva Dockerfile propio porque el contexto de construcción del Supervisor no vería `app/`. La publicación y la firma son de la fase 6. `init: false`: el punto de entrada es PID 1. |
| Copia en caliente (4d; **sustituida en 1.0.0rc2**, ver «Copia en frío») | `backup: hot` con `backup_pre` = instantánea con la API de copia en línea de SQLite (`docker/dbtool.py snapshot`, coherente aunque haya escritores), `backup_post` la borra y `backup_exclude` deja **fuera** `caudal.db`, `-wal` y `-shm` y `tmp/*`: la copia lleva solo la instantánea. Al arrancar, el punto de entrada (`dbtool.py restore`) pone la instantánea como `caudal.db` solo si no hay base viva y pasa `integrity_check`. Se descartó el simple `wal_checkpoint(TRUNCATE)`: una copia fichero a fichero con la aplicación escribiendo puede salir rota. Supuesto: el Supervisor vacía `/data` al restaurar (a comprobar en la lista manual, punto 7). |
| Usuario sin root | Imagen independiente: `USER 10001`. Add-on (D-04): arranca como root solo para `dbtool restore` y `chown -hR` de `/data`, y baja con `setpriv --reuid/--regid=10001 --clear-groups --inh-caps=-all --bounding-set=-all --no-new-privs`. El Supervisor no permite sistema de ficheros de solo lectura ni `tmpfs` en un add-on; la aplicación solo escribe en `/data`. |
| Imagen | Varias etapas; bases fijadas por resumen (`python:3.12-slim-bookworm`, `uv` 0.14.0 desde su imagen oficial); `uv sync --locked --no-dev` (hashes de `uv.lock`); sin `curl` en la imagen y con `pip`, `setuptools`, `wheel`, `apt` y `dpkg` desinstalados de la etapa final (la base `slim` los trae; se conserva la base de datos de `dpkg` para los escáneres); `HEALTHCHECK` por conexión TCP (no HTTP: en Ingress todo lo que no venga del proxy da 403). `.dockerignore` por lista blanca (nunca entra `private/`). Los resúmenes se renuevan a mano o con Dependabot. |
| CI de contenedor | Trabajo nuevo `container` (sin tocar los existentes): hadolint y Trivy como binarios fijados por SHA-256, construcción de los dos objetivos, arranque en solo lectura sin capacidades como UID 10001 con espera al `HEALTHCHECK`, `trivy config` y `trivy image` (HIGH/CRITICAL corregibles). Requiere que la aplicación arranque con `python -m app` (punto de integración con la API). |
| MQTT: dónde vive | `app/mqtt/` (no `app/ha/` como decía SPEC 8.5): cliente `paho-mqtt` solo en `paho_transport.py` y consulta a Supervisor solo en `supervisor.py`. La regla de semgrep `caudal.http-only-in-prices` excluye `supervisor.py`; las reglas nuevas `caudal.supervisor-only-literal` y `caudal.supervisor-literal-url` fijan SUP-1 (token y URL solo ahí, ninguna URL de `/core`, solo `GET` a la constante). `SupervisorClient.mqtt_credentials` es síncrono (se llama desde un hilo). |
| MQTT: contenido | `AggregateSnapshot` (SPEC 8.5) se calcula con el motor (`Calculator.value/summary`, ámbito titular con ponderación) y `CashflowService` (ahorro del último mes completo y tasa de 12 meses: `unknown` si no hay 12 meses de datos). Liquidez según 5.8 (caja de las cuentas con `counts_as_liquidity` más depósitos que vencen dentro del horizonte; un fallo de tipo de cambio da 0, no rompe). Rentabilidad del año: TWR de 1 de enero a hoy, `unknown` si no hay valor ni flujos o es `unreliable`. Redondeo: múltiplos de 1/10/100/1 000 con medio hacia arriba; sin redondeo, 2 decimales con redondeo bancario. Nombres traducidos con `default_locale`. |
| MQTT: retención | `retain` solo en los mensajes de configuración (y en los vacíos que retiran un sensor). La disponibilidad (`status`) y su última voluntad **no** se retienen, para cumplir «retain solo en configuración» al pie de la letra; el descubrimiento y la disponibilidad se republican en cada conexión y cuando llega `online` de `homeassistant/status`. Al republicar se retiran los sensores del catálogo y los titulares que no estén activos (así un cambio hecho mientras Caudal estaba parado no deja restos). Al borrar un titular, el servicio expone `remove_holder(slug)`. |
| MQTT: frecuencia | `MqttService.notify_change()` agrupa en 60 s y nunca publica más de una vez por minuto; `online` de HA reprograma como mucho una vez por minuto; sin sondeo. Solo modo add-on y solo con `mqtt_enabled`: en modo independiente o desactivado no se consulta a Supervisor ni se conecta (test). El `install_id` (16 hex aleatorios) vive en `/data/install_id` (`0600`), no en `setting`, porque SPEC lo llama «generado al instalar» y la lista de claves de `setting` es cerrada. |
| i18n | Catálogos `.po` en `app/i18n/locale/{es,en}/LC_MESSAGES/messages.po` más `messages.pot` (únicos ficheros versionados; `.mo` en `.gitignore`: el catálogo se compila en memoria con Babel al primer uso, sin paso de construcción). Marcadores `N_` y `N_c` (`babel.cfg`); `scripts/update_catalogs.py` extrae sin fechas ni ubicaciones, conserva las traducciones y `--check` falla si el `.pot` está desfasado. Un mensaje sin traducción cae al msgid (inglés). `negotiate_locale` elige entre `es` y `en` por la opción guardada o `Accept-Language`. Los textos de la interfaz los añade quien escriba las plantillas con `_()`; el test del `.pot` obliga a pasar por el script. |
| Categorías (9-5c) | Los nombres salen de `app/db/category_catalog.py` y están en los catálogos con contexto `category` y la clave del sistema como msgid; `seed_name`, `SEED_CATEGORIES` y `CATALOG_LOCALES` conservan su API (un `system_key` desconocido sigue dando `KeyError`). La migración 0005 no cambia. |
| Extensiones versionadas | `.po` y `.pot` no están en `FORBIDDEN_SUFFIXES`: no hace falta ampliar la lista blanca de `scripts/check_versioned_extensions.py` (un test lo fija). |
| Dependencias | `paho-mqtt` 2.x y `babel` 2.x con `uv add` (hashes en `uv.lock`). |

## 2026-12-21 — Decisiones de la fase 5: API HTTP, autenticación y niveles

| Tema | Decisión |
| --- | --- |
| Dependencias | `fastapi`, `uvicorn`, `jinja2`, `argon2-cffi`, `python-multipart` y `cryptography` (certificado autofirmado) con `uv add` (hashes en `uv.lock`); `pip-audit` limpio. APScheduler ya estaba. |
| Capas | `app/auth` (modos, TLS, contraseñas, sesiones, retardos, CSRF, token de primer arranque, niveles de HA, usuarios locales) y `app/api` (fábrica, borde ASGI, dependencia de nivel, registro de rutas, cuerpos, render, resumen, trabajos y `routes/*`). Los servicios existentes no cambian; las rutas son adaptadores finos (el nivel lo vuelven a comprobar los servicios). |
| Borde ASGI único | `EdgeMiddleware` (ASGI puro, el más externo): id de correlación, nonce, puerta de Ingress (par TCP `172.30.32.2` y `X-Remote-User-Id` válido `^[0-9a-f]{32}$`, 403 sin cuerpo; las cabeceras de identidad se leen solo después), comprobación de `Host`, modo TLS efectivo, IP de cliente (`X-Forwarded-For` solo de `CAUDAL_TRUSTED_PROXIES`), límite de cuerpo por ruta (2 MiB; 21 MiB subidas; 51 MiB Portfolio Performance), cabeceras de THREAT_MODEL 6 por modo y un 500 genérico con id de correlación. Va fuera de todo para que también las respuestas de las puertas y de los errores lleven cabeceras. `/healthz` solo desde loopback o el proxy. |
| `/healthz` en Ingress | Se admite desde loopback y desde el proxy sin cabeceras de identidad (la vigilancia del Supervisor y el `HEALTHCHECK` no las llevan); cualquier otro par recibe 403. |
| Registro de rutas | Una ruta solo existe con `@route(método, ruta, acceso)` (`app/api/routing.py`), sin nivel por defecto. `build_router(modo)` omite las rutas «solo SA» o «solo HA» (404 natural en el otro modo). La regla semgrep `caudal.require-level` prohíbe los decoradores de FastAPI y `add_api_route` fuera de ese módulo y un test recorre `app.routes`. Los ids numéricos usan el convertidor `{id:int}` (sin 422; un id no numérico no coincide con ninguna ruta). |
| Orden de comprobaciones | Identidad (BD) → nivel → CSRF → confirmación escrita o reautenticación; todo **antes** de cargar ningún objeto, así el 403 de `guest` y `viewer` es idéntico exista o no el id (cuerpo `{"error":"E_FORBIDDEN"}` fijo, sin id de correlación en el cuerpo; el id va en la cabecera). Sin identidad en modo independiente: 401 (303 a `/login` si es una navegación HTML). |
| Confirmación escrita | Campo `confirmation` del cuerpo con la palabra `confirmar` o `confirm` (sin distinguir mayúsculas). En Ingress: A+R (exportar, claves de API, borrar todo) y A+C (niveles de HA); en modo independiente solo A+C, que además exige reautenticación en las A+R. `A+R` y `A+C` solo se exigen en métodos no seguros. El borrado total exige las dos cosas (`ARC`). |
| CSRF | Token sin estado `HMAC-SHA256(secret.key, id\|caducidad)` (12 h) en `X-CSRF-Token` o en el campo `csrf_token`; identidad = `public_id` de la sesión, `X-Remote-User-Id` o, antes de iniciar sesión (`/login`, `/setup`), la constante `anonymous` (no hay cookie a la que atarlo; lo compensan `SameSite=Strict` y la comprobación `Sec-Fetch-Site`, que rechaza todo `POST` cuyo valor no sea `same-origin`). Un token de otro usuario no vale. |
| HSTS en `proxy` | THREAT_MODEL 6.2 pide que Caudal lo emita también con `proxy`; SPEC 9.2 y el criterio 2c dicen «solo con `cert` y `self-signed`». Se sigue SPEC y el criterio (la pone el proxy); `upgrade-insecure-requests` sí se emite con `proxy` HTTPS efectivo. Con `proxy`, una petición que no viene de un proxy de confianza con `X-Forwarded-Proto: https` se trata como `off`: solo `Host` de loopback; otro `Host` recibe la página explicativa (400), no un error mudo. |
| `off` y `Host` | Con `CAUDAL_TLS=off` (y con `proxy` degradado) cualquier `Host` que no sea `localhost`, `127.0.0.1` o `[::1]` recibe 400 con una página estática bilingüe sin formularios; el resto de modos, un 400 de texto. `allowed_hosts` (variable `CAUDAL_ALLOWED_HOSTS` o la clave `allowed_hosts`) con comodín, nombre mal formado o `*` impide arrancar (también si el comodín está en la base de datos). No se editan desde la interfaz: cambiarlos reinicia. |
| TLS | `cert`: `/data/tls/{cert,key}.pem` obligatorios, `0600`, par coherente y no caducado, si no `TlsError` y no arranca. `self-signed`: ECDSA P-256, 397 días, SAN con los nombres de `allowed_hosts`, directorio `0700`, ficheros `0600` (`O_EXCL`), huella SHA-256 en el log por `log_for_operator` (nuevo en `app/logging.py`: único camino para valores pensados para el operador, alfabeto restringido; lo usa también el token de primer arranque). `uvicorn` con las suites «intermediate» de Mozilla, sin `proxy_headers` y con `forwarded_allow_ips` vacío (`python -m app`). |
| Contraseñas | `argon2id(HMAC-SHA256(pepper.key, contraseña))` con `t=3, m=64 MiB, p=4`; 12–128 caracteres sin reglas de composición; lista local de contraseñas comunes en código (`app/auth/passwords.py`; solo cuentan las de ≥ 12 caracteres) y rechazo de caracteres repetidos y del propio usuario; verificación contra un hash ficticio si el usuario no existe. Contraseña inicial o restablecida: aleatoria, cambio obligatorio (la sesión solo llega a `/me/password` y `/logout`: `E_PASSWORD_CHANGE_REQUIRED`), caduca a las 72 h. |
| Retardo de inicio de sesión | Dos capas, nunca bloqueo permanente. **Rápida (memoria):** exponencial `2^(n−1)` s con tope de 15 min por par cuenta+IP y por IP, olvidada a los 30 min. **Lenta (persistente):** por cuenta, sea cual sea la IP, desde el fallo 21 desde el último acceso correcto (`app_user.failed_logins` > 20): espera `2^(n−21)` s, tope 15 min, en `app_user.next_attempt_at`; un acceso correcto, el fin de la espera o un restablecimiento por un administrador la borran. Una cuenta inexistente pasa por una copia en memoria de la misma regla (olvidada a las 24 h), así que el 429 y el `Retry-After` son idénticos. Durante el retardo hasta la contraseña correcta recibe 429 con `Retry-After`. `login.fail` en `audit_log` solo con el id si existe. Al iniciar sesión se devuelve `previous_failed_logins` (ASVS 2.2.3). |
| Sesiones | Token de 256 bits, solo su SHA-256 en BD; cookie `__Host-caudal_session; Path=/; Secure; HttpOnly; SameSite=Strict` sin `Max-Age`; caducidad por inactividad de 30 min y absoluta de 12 h (`last_seen_at` se escribe como mucho cada 60 s); el token se regenera al iniciar sesión (la sesión presentada se cierra: sin fijación) y al reautenticar (mismo `public_id`, así el token CSRF sigue valiendo); `Clear-Site-Data` al cerrar; cambiar la contraseña, restablecerla o desactivar al usuario cierra sus otras sesiones. La reautenticación vale 5 min. |
| `/setup` | Existe solo mientras no haya usuarios (404 después); token de 128 bits que se escribe en el log en cada arranque sin usuarios (el anterior se sustituye: solo se guarda su hash) o `CAUDAL_SETUP_TOKEN` (24–128 alfanuméricos); caduca a las 24 h y se consume en la misma transacción que crea al administrador. |
| Niveles de HA | `HaRoles.resolve` lee la BD en cada petición (lectura sin bloqueo de escritura en el caso habitual; escribe solo al crear la fila, cambiar nombre, ligar un nombre o cada 60 s para `last_seen_at`). La opción `admins` se normaliza (NFKC + casefold) y se liga al primer `X-Remote-User-Id` que presenta el nombre; otro id con ese nombre queda como no administrador y `role.admin_name_conflict` se registra una vez por usuario y proceso (aviso en `/ha-users`: `name_conflict`). Opción vacía: todos `guest` con el aviso fijo, aunque tengan nivel asignado. Sin ningún administrador efectivo: todos ven el aviso. `assign` rechaza el cambio propio (`E_SELF_ROLE_CHANGE`), el de un administrador de la opción (`E_ADMIN_FIXED`) y dejar la instalación sin administrador (`E_LAST_ADMIN`), y escribe `role.change` (ids y niveles, nunca nombres). En modo independiente `UserService.set_role` aplica las mismas reglas. No existe ruta de reclamación. |
| Portada de `guest` | `guest_home_context` recibe solo primitivos y devuelve la lista cerrada `GUEST_HOME_FIELDS` (nombre y versión, nombre visible, idioma, mensaje fijo). Los dos mensajes fijos están en `app/api/guest.py` (el aviso de `admins` sin las comillas inversas de SPEC); el agente de interfaz puede moverlos al catálogo manteniendo el texto. |
| Mapeo de errores | `app/api/errors.py` (SPEC 8.4 bis): `E_FORBIDDEN` 403 idéntico, `*_NOT_FOUND` 404, `CashflowParamError` y el resto 400, conflictos 409 (`E_BULK_BUSY`, `E_BULK_STALE`, `E_CATEGORY_NAME_EXISTS`, `E_CATEGORY_HAS_RULES`, `E_PREVIEW_STALE`, `E_BATCH_CONFLICT`, `E_LAST_ADMIN`…), 413/415 de ficheros, 429 (`E_REFRESH_TOO_SOON`, `E_LOGIN_THROTTLED`), 502/504 de proveedores. Errores de validación: 400 `E_VALIDATION` con solo los nombres de campo (modelos pydantic `extra="forbid"`, `hide_input_in_errors`). `IntegrityError`: 409 (único) o 400, sin texto. |
| Cuerpos | Cada ruta de escritura lee JSON o formulario una vez (`read_body`) y valida con un modelo estricto; los campos de formulario vacíos cuentan como «no dados»; `csrf_token` y `confirmation` no pasan a los modelos. Los parámetros de consulta son ids, fechas, tipos y números acotados. Las subidas se leen con el límite del lector y se pasan al importador en bytes; el análisis del contenido sigue siendo del importador. `tempfile.tempdir = /data/tmp` en `python -m app`. |
| Resumen | `SummaryService` calcula con el motor una vez y guarda el resultado y el `Calculator` hasta que una escritura lo invalida (todo `POST` con éxito y todo trabajo llaman a `Services.data_changed`, cuya primera función es `summary.invalidate`; el publicador MQTT se añade en la misma lista). Criterio 7: p95 de 20 peticiones con la caché caliente < 1 s en la demo (prueba incluida); en frío se calcula una vez. Las pantallas de cuenta e instrumento reutilizan el mismo `Calculator`. |
| Trabajos | `AsyncIOScheduler` arrancado en el `lifespan`: la tarea diaria (`Maintenance`: precios con `DailyJob`, caducidad de vistas previas, purga de sesiones y retención de `audit_log`, ganchos de cambio) a la hora de `daily_job_time`, y la aplicación en lote de categorías como un único trabajo (`BulkJobs`, `max_instances=1`, `E_BULK_BUSY` si ya hay uno, 90 s como máximo sobre los 60 s del servicio) que la interfaz sondea en `GET /categories/rules/apply/status/{job_id}` (ruta añadida, nivel A). `apply/confirm` devuelve 202 con el id. MQTT arranca y se detiene en el mismo `lifespan` (solo add-on). |
| Rutas añadidas a la tabla de SPEC 9 | `GET /instruments` y `GET /categories/rules/apply/status/{job_id}` (necesarias para los selectores y el sondeo). `POST /import/{id}/confirm` sirve también a Portfolio Performance (cuerpo `pp_accounts`, `pp_securities`, `pp_deliveries`) y a los CSV de precios, según el origen del lote. |
| Asistente de perfiles | `POST /profiles/new` es una observación sin estado (hoja, tipos, formatos propuestos por `ProfileAssistant.propose`); el cliente construye el YAML paso a paso y lo guarda con `POST /profiles`, que siempre queda `unverified` (también una edición `POST /profiles/{id}`). La reproducción de pasos en el servidor queda para la pantalla. |
| Exportaciones | `POST /export/data`: ZIP con un CSV por tabla (texto con prefijo `'` si empieza por `=`, `+`, `-`, `@`, tabulador o salto; números como números) y `data.json`; sin usuarios, sesiones, `ha_user`, claves ni el token de primer arranque; una por minuto; `export.data` en `audit_log` solo con el tamaño. `POST /export/profiles`: YAML multidocumento con el análisis de datos personales de la fase 3 (409 `E_EXPORT_NEEDS_CONFIRMATION` hasta `confirm_personal`). |
| Borrado total | Borra datos financieros y perfiles (no usuarios, ajustes, categorías ni auditoría) en una transacción y deja `data.wipe`. |
| Cadenas fijas | `E_*` en la API; las cadenas visibles las pone el agente de interfaz con los catálogos. `translations(locale)` de `app/i18n` está enlazado en el entorno de Jinja (`gettext`, `ngettext`, `_`). |

## 2026-12-20 — Cierre de la fase 4b: correcciones de seguridad y de la revisión

| Tema | Decisión |
| --- | --- |
| F4b-M1 Anulaciones | `category_overrides` se rechaza si tiene más de `MAX_OVERRIDES` (20 000) entradas **antes** de tocar nada; las anulaciones se fusionan en un diccionario una sola vez por `resolve` (`merge_overrides`, O(n)) y las categorías se validan con una sola consulta `IN`. Test de tiempo con 20 000 anulaciones (< 2 s × `CAUDAL_PERF_SLACK`). |
| F4b-B1 Registros | Eventos con su código real (`category.create`, `category_rule.update`...) y `category_id=` / `rule_id=` directos, sin alias; la regla `caudal.no-sensitive-log` exime literales y nombres `*_id(s)` pero detecta alias. |
| F4b-B2/B3 Valores de regla | Un valor con caracteres Unicode `Cc` o `Cf` se rechaza con `E_RULE_VALUE_CHARS` (el valor `\x00` llegaba a un CHECK de la base de datos) y uno que contiene un IBAN (`iban_spans`, el mismo detector que las vistas de importación) con `E_RULE_VALUE_PERSONAL`. La comprobación del IBAN vive en el servicio `app/cashflow`, que usa `app.imports.personal` solo como detector. |
| F4b-B4 Cálculo dentro del bloqueo | `bulk_confirm` calcula dentro de la transacción de escritura. Se acepta porque está acotado por los límites (500 reglas, tamaño del libro, presupuesto de 60 s con `E_BULK_TIMEOUT`, una tarea a la vez). **Nota para la fase 5**: reintento con espera exponencial en la tarea de precios y en las rutas cuando la base de datos devuelve «locked» mientras corre un lote, en lugar de fallar la tarea. |
| F4b-B5 Vista previa obsoleta | El estado del lote guarda `category_fp`, una huella SHA-256 de las categorías propuestas (fila, categoría, origen y regla; sin textos ni importes) en cada vista previa y respuesta. `commit` la recalcula y, si cambió (se editaron reglas o categorías desde entonces), se rechaza con `E_PREVIEW_STALE` sin escribir nada: coherente con `E_BULK_STALE`. Una huella vacía (lote anterior a este cambio) no se comprueba. |
| F4b-I1 Edición manual | `ManualMovements.update` borra la categoría (origen y regla) si el movimiento deja de ser categorizable (cuenta sin `track_cashflow`, con instrumento o de otro tipo). |
| F4b-I2 Límites | `reorder_rules` rechaza más de 500 ids; el nombre de categoría, más de 240 caracteres antes de normalizar; `series(months=)` y `bridge_series` exigen un `int` (`E_SERIES_RANGE`). `propose_rule` con importe 0 da `E_RULE_ZERO_AMOUNT`. |
| S1 Puente | La suma del total de `bridge_series` se hace dentro de `exact_context()`; test con cifras de 34 dígitos. |
| S3 Demo | La tarjeta de crédito cuenta como liquidez (`counts_as_liquidity` sale de `CASHFLOW_TYPES`, decisión 28 y 4.2); expectativas de la demo regeneradas. |
| S4 Gasto previsto en otra divisa | `planned_in_base_lenient` deja fuera (y cuenta) el gasto previsto cuya divisa no tiene tipo de cambio; `MonthReport.warnings` lleva `W_PLANNED_FX_MISSING`. Antes un solo gasto así hacía fallar todos los meses. |
| S5 Totales de la vista previa | `category_totals` se indexa por (categoría, divisa de la fila) y usa el importe de la fila, nunca el `amount_base` mezclado con otra divisa; no se suman divisas distintas (SPEC 8.2). |
| S6 Capas | `app/cashflow/` (categorías, servicio, `CashflowDomainError` como base de errores) sale de `app/imports`; `require_admin` y `require_viewer` viven en `app/core/roles.py` y `local_today_factory`/`zone` en `app/db/clock.py`; `app.prices.settings` los reexporta. `categorize_rows.py` se queda en `app/imports` (es propio de la vista previa). |
| S7 Páginas de la vista previa | `Importer.preview_rows` guarda las filas ensambladas por (lote, texto del estado) en una caché de 3 lotes y solo la usa si coinciden con las categorías que vio el usuario (`category_fp`); las páginas siguientes no vuelven a ensamblar el lote. |
| Un solo cálculo del importe en base | `app.core.calc.amounts.movement_amount_base` es la única regla (`amount_base` o importe × tipo, cuantizado) para el motor y para el flujo de caja. |

## 2026-12-20 — Decisiones de la fase 4b: servicios, importación y lote (agente `importacion`)

Módulos `app/cashflow/categories.py` (`Categories`), `app/cashflow/service.py` (`CashflowService`, errores en `app/cashflow/errors.py`) y
`app/imports/categorize_rows.py` (categorías de la vista previa, propio de la importación). Sin rutas HTTP (fase 5): el
servicio devuelve códigos cerrados y levanta `PermissionError("E_FORBIDDEN")` para el nivel.

| Tema | Decisión |
| --- | --- |
| Niveles | `guest`: `E_FORBIDDEN` en todos los métodos de categorías y de flujo de caja (lecturas incluidas). `viewer`: lee (árbol, reglas con sus valores, estadísticas); `admin`: todo. Las comprobaciones son de servicio y cuentan como el criterio 8 de la fase 4b a ese nivel; la prueba por rutas, fragmentos HTMX y `.json` queda para la fase 5. |
| Categorías propias | Dos niveles como máximo, mismo tipo que el padre, nombre único por padre sin distinguir mayúsculas y también frente al nombre traducido (es y en) de las categorías iniciales hermanas; 1–60 caracteres, sin caracteres de control; como mucho 500 categorías (`E_CATEGORIES_LIMIT`). Una categoría sin hijos puede cambiar de padre; con hijos no (`E_CATEGORY_DEPTH`). |
| Categorías iniciales | Las de `system_key` conservan su nombre traducido, su padre y su tipo (`E_CATEGORY_SYSTEM` al renombrar o mover); sí se pueden **archivar** y reordenar. **Nada se borra**: una categoría puede estar en movimientos, reglas y gastos previstos, así que la baja es archivar (la API de 9 no tiene `delete`). Archivar archiva también las hijas y se rechaza mientras una regla apunte a la categoría o a una hija (`E_CATEGORY_HAS_RULES`); una archivada no se puede asignar ni usar en una regla nueva, pero sigue clasificando los movimientos que ya tenía. |
| Reglas | Valor normalizado (IMPORT_PROFILES § 2) de 1 a 100 caracteres, literal (los caracteres de expresión regular no tienen significado; test), prioridad 1–100 000 (por defecto, la última + 10), cuenta opcional, signo. **500 reglas en total** (activas o no): la 501 da `E_RULES_LIMIT`. La validación reutiliza `CategoryRuleSpec`: sus códigos pasan tal cual. Borrar una regla deja la categoría en los movimientos que asignó (`category_rule_id` pasa a NULL por la clave foránea). `reorder_rules` exige una permutación de todos los ids y reasigna 10, 20, 30... |
| Asignación manual | `set_category` fija `category_source = 'manual'` y borra `category_rule_id`; con `None` **quita la categoría y la deja manual** (las reglas no vuelven a tocarla: es la lectura de 5.10 «quitar la categoría manual» que ya usa `apply_rules`). `release_to_rules` es la vuelta a automático: quita la marca y aplica las reglas en el momento. Solo movimientos categorizables y todo o nada; lote de 1 a 500 ids (los repetidos cuentan una vez). Los cambios van por el ORM, así que `audit_log` lleva una fila `movement.update` por movimiento con los nombres de las columnas, nunca valores. |
| Crear regla desde un movimiento | `propose_rule` no escribe nada: devuelve `equals` sobre la contraparte normalizada (o el concepto, si no hay contraparte o se pide), con el signo del importe y la cuenta del movimiento; un texto de más de 100 caracteres se propone como `starts_with` de los 100 primeros. El usuario elige categoría y puede acortarla; entonces llama a `create_rule`. |
| Vista previa de importación | `ImportPreview.category_totals` (suma de importes por (categoría propuesta, divisa de la fila); `None` = sin categoría), `categorizable` y `uncategorized` (campos nuevos). El detalle por fila es `Importer.preview_rows(batch_id, actor, offset, limit)` (≤ 1 000 por página), solo `admin`: una vista previa de 10 000 filas no cabe en un objeto de respuesta y las descripciones solo las ve quien importa. Se proponen solo las filas «ok» de lotes `transactions` y `cash` con cuenta `track_cashflow`, sin instrumento y de tipo categorizable (una liquidación de tarjeta es una transferencia: sin categoría). Un cambio manual (`category_overrides`) gana a las reglas, se guarda como `manual` (con `None`: sin categoría y manual), uno posterior de la misma fila sustituye al anterior (como mucho 20 000 por lote, `E_TOO_MANY_OVERRIDES`), se valida al recibirlo (`E_CATEGORY_NOT_FOUND`, `E_CATEGORY_ARCHIVED`) y se ignora en una fila que no es categorizable. Si la categoría se archiva entre el cambio y la confirmación, la confirmación falla (`E_CATEGORY_ARCHIVED`) sin escribir. La propuesta se recalcula en cada derivación y en la confirmación, que escribe `category_id`, `category_source` y `category_rule_id` tal como la mostró la vista previa; los lotes anteriores a las reglas no se tocan hasta un lote manual. |
| Aplicación en lote | `bulk_preview` (solo lectura) devuelve recuentos y una huella (SHA-256 de opciones y cambios: ids, categoría, origen y regla); `bulk_confirm(preview)` vuelve a calcular dentro de una transacción de escritura y si la huella difiere no escribe nada (`E_BULK_STALE`): lo aplicado es exactamente lo mostrado. Opciones: intervalo de fechas (inclusivo) y «solo sin categoría» (por defecto) o «también las asignadas por reglas» (reevalúa y quita la categoría de regla que ya no encaja). Las manuales ni se tocan ni se cuentan como revisadas. **Una tarea a la vez** por proceso (cerrojo no bloqueante: la segunda recibe `E_BULK_BUSY`, también la vista previa) y **60 s** (`time_budget`, reloj inyectable en las pruebas; al pasarse, `E_BULK_TIMEOUT` y reversión completa). La ejecución en segundo plano (APScheduler) es de la fase 5; el servicio es síncrono. Una fila `category.bulk_apply` en `audit_log` con `scanned`, `changed`, `categories` y `only_uncategorized`. Las actualizaciones usan `UPDATE` por clave primaria en bloques de 1 000. Rendimiento medido: 500 reglas × 10 000 movimientos, vista previa completa en ~0,2 s (criterio 5: < 2 s). |
| Flujo de caja | `CashflowService` carga el libro del hogar, las categorías y los gastos previstos y delega en `CashflowCalculator`. Estadísticas de un mes (con medias 3 y 12 y comparativas), serie de N meses (≤ 120), puente ΔV = S + R + X con `PerformanceSummary` del motor y su serie con la suma, y proyección. El «mes actual» es el de la zona horaria configurada. Una divisa sin cambio da `E_FX_MISSING`. |
| Proyección | Parámetros `return_pct` (−20 a 20, número o texto decimal sencillo de hasta 3 enteros y 6 decimales, sin exponente), `savings_window` (3 o 12) y `horizon_months` (12–600); por defecto, los ajustes `projection_*` (valores almacenados fuera de rango caen al valor por defecto de SPEC). Fuera de rango, un tipo no numérico, `NaN` o infinito: `CashflowParamError` (la fase 5 lo traduce a 400) con `E_PROJECTION_RETURN`, `E_PROJECTION_WINDOW` o `E_PROJECTION_MONTHS`. Nunca se guardan. Parte del último mes completo; si el ahorro medio de la ventana no es calculable, `points` queda vacío. El texto fijo es la constante `SIMULATION_TEXT` (es/en) y `Projection.text(locale)`; la plantilla de la fase 5 solo debe imprimirlo. |
| Minimización (5b) | Los textos de las reglas y de las categorías no entran en errores (códigos cerrados), logs (`log_event` solo con ids y recuentos) ni `audit_log` (solo ids, nombres de columna y recuentos); el IBAN en contraparte o concepto se enmascara al importar (`mask_ibans`) y las reglas ven el texto ya enmascarado. Pruebas con centinelas en servicio e importación, y una prueba que recategoriza todos los movimientos de la demo y comprueba que no cambia ninguna cifra de FIFO, TWR ni XIRR. |
| Perfiles `cash` y `transfers` | Un perfil `kind: cash` sigue sin admitir `transfers` (`E_PROFILE_INCONSISTENT`) y **no se amplía el esquema**: sus filas `transfer_in` y `transfer_out` se emparejan con los valores por defecto (`pair_by: amount`, 5 días, 0,5 %) contra los traspasos sin pareja ya guardados. La demo lo comprueba: las 59 liquidaciones de la tarjeta se emparejan con la cuenta corriente (`test_demo_imports`, 130 + 59 parejas), con el extracto de la cuenta corriente importado antes. Un criterio distinto (`transfer_ref`) en efectivo sería un `schema: 2`; no hace falta ahora. |
| Pruebas de integración de la demo | El extracto de la tarjeta (cuenta 6) entra en `FILES` de `test_demo_imports`, en `OPERATIONS` y `BANK_STATEMENTS` de `recon_world`, y `ACCOUNTS` pasa a 1–6 (el libro tiene seis cuentas con caja que concilian; la 7 y la 11 son del escenario solo de libro). En la carga inicial recortada la tarjeta es elegible y no tiene nada que abrir (como DP01: `E_NOTHING_TO_OPEN`). `_structure` crea las cuentas con `track_cashflow` del libro. |

## 2026-12-20 — Decisiones de la fase 4b: cálculos (agente `calculo-financiero`)

Módulos puros `app/core/categorize.py` (categorizable, reglas) y `app/core/calc/cashflow.py`
(estadísticas, puente y proyección); tipos en `app/core/calc/model.py`. Sin base de datos ni red.

| Tema | Decisión |
| --- | --- |
| Normalización en el núcleo | `app/core` no puede depender de `app/imports`, así que `app/core/textnorm.py` es una copia de `normalize_text` (IMPORT_PROFILES § 2) y un test de propiedades (1 000 casos) comprueba que las dos dan lo mismo para cualquier texto. Cuando convenga, `app/imports/textnorm.py` puede reexportar la del núcleo (no se ha tocado en esta fase). |
| `AccountInfo.track_cashflow` | Campo nuevo al final de `AccountInfo`, con valor por defecto `False` para no romper la construcción posicional de 8.4. `default_track_cashflow(tipo)` da el valor por defecto de 4.2 (`current`, `savings`, `credit_card`). `is_categorizable` mira solo `track_cashflow`, sin instrumento y tipo en `contribution`, `withdrawal`, `interest`, `fee`, `tax`; la base de datos garantiza que `track_cashflow` exige caja propia. Una tarjeta de crédito (decisión 28) no tiene trato especial: es una cuenta con `track_cashflow = 1`. |
| Validación de reglas | `CategoryRuleSpec` se valida al construirse (códigos cerrados, sin el valor en el mensaje): `E_RULE_VALUE_EMPTY`, `E_RULE_VALUE_TOO_LONG` (> 100 caracteres **después** de normalizar), `E_RULE_VALUE_NOT_NORMALIZED` (el valor debe venir ya normalizado; `normalize_rule_value` lo hace y rechaza entradas crudas de más de 1 000 caracteres antes de normalizar), `E_RULE_PRIORITY`, `E_RULE_FIELD`, `E_RULE_OP`, `E_RULE_SIGN`. Más de 500 reglas: `E_RULES_LIMIT`; ids repetidos: `E_RULE_DUPLICATE_ID`. |
| Coincidencia | `match_rule` es la referencia lineal de 8.4 bis (reglas ya ordenadas). Los servicios usan `RuleMatcher`, que da el mismo resultado (test de propiedades contra la referencia) con índices: `equals` por diccionario, `starts_with` por diccionario y una consulta por longitud de prefijo distinta, `contains` recorrido en orden que se corta en la mejor regla encontrada. Un campo ausente (`None`) no encaja con ninguna regla; el signo `any` admite importe 0, `positive` y `negative` no. 500 reglas × 10 000 filas sin coincidencias (peor caso): ≈ 0,3 s en local (límite 2 s × `CAUDAL_PERF_SLACK`). |
| Aplicación (`apply_rules`) | Devuelve solo los cambios reales (`CategoryChange`) y nunca toca un movimiento con `category_source = 'manual'`, **tampoco si la categoría manual es nula** (un administrador que quita la categoría a mano la deja sin categoría y las reglas lo respetan). Modo «solo sin categoría» (`only_uncategorized=True`): solo rellena los que no tienen categoría. Modo «también las asignadas por reglas»: cada movimiento no manual toma el resultado de las reglas y, si ninguna encaja ya, **pierde** la categoría que le puso una regla. Así aplicar dos veces da lo mismo (propiedad). `changes_by_category` da el recuento por categoría de la vista previa del lote. El llamador solo pasa movimientos categorizables. |
| Filas en divisa base | `cashflow_rows(movimientos, cuentas, base_currency, fx, category_of)` y `cashflow_rows_from_ledger(ledger, category_of)` filtran con `is_categorizable` (una categoría en un movimiento no categorizable se ignora) y convierten con `amount_base` o con el cambio de `trade_date` del `FxSeries` cuantizado a 4 decimales, igual que el motor, para que el puente vea el mismo importe. `FxMissing` con código cerrado `E_FX_MISSING`. |
| Categorías | El calculador valida el árbol (`E_CATEGORY_ID`, `E_UNKNOWN_CATEGORY`, `E_CATEGORY_DEPTH`, `E_CATEGORY_KIND`: el hijo con el mismo `kind` que el padre) y rechaza una fila con una categoría desconocida (`E_UNKNOWN_CATEGORY`) o de un tipo no categorizable (`E_NOT_CATEGORIZABLE`): el servicio debe pasar también las categorías archivadas. `expense_by_category` e `income_by_category` llevan la hoja y el primer nivel (que suma hijas y asignaciones directas) más `None` (sin categoría): la suma del primer nivel y `None` es el total. |
| Gastos previstos (5.8) | `planned_occurrences`: la ocurrencia k es `first_due` + k × paso meses (1, 3, 6, 12) calculada **siempre desde `first_due`**, con el día recortado al final de mes (un 31 vuelve a ser 31 en los meses que lo tienen); `until` incluido; `none` = una sola. `planned_in_base` convierte con el último cambio disponible en la fecha que indique el servicio (sin cuantizar); el calculador exige importes ya en divisa base (`E_PLANNED_CURRENCY` si se le pasa `base_currency`) y categoría de tipo `expense` (`E_PLANNED_CATEGORY`). `planned_by_category` suma también al primer nivel. Con filtro por cuenta no hay previstos (son del hogar, no de una cuenta). |
| Medias y comparativa | Sin cuantizar (se cuantiza al presentar). `rolling(m, n)` es calculable si el primer mes con datos (el del movimiento categorizable más antiguo, del hogar o de la cuenta filtrada, incluidas las categorías `internal`) no es posterior al primer mes de la ventana; los meses sin movimientos dentro de la ventana cuentan como 0. Además de lo que pide 8.4 bis, `RollingStats` lleva las medias por categoría. `compare(m)` devuelve, para `income`, `expense` y `savings`, la diferencia (clave = métrica) y el porcentaje como fracción (`_pct`, `None` si la referencia es 0), más `savings_rate` (diferencia de tasas). Una referencia anterior al primer mes con datos da `None` en todo; la media de 12 meses de la comparativa es la que **termina en m** (la que se muestra). `rolling` y `compare` admiten un filtro opcional por cuenta. |
| Puente del patrimonio | `wealth_bridge(stats, perf)` exige el resumen del hogar del mes natural exacto (`E_BRIDGE_PERIOD`) y estadísticas sin filtro de cuenta (`E_BRIDGE_SCOPE`). Calcula `R = (V_fin − V_inicio − net_flows) − S_results` y `X = net_flows − S_flows` en un contexto **exacto** (200 dígitos con `Inexact` atrapado), en lugar de usar `perf.gain`, que el motor redondea a 34 dígitos: con libros generados, `gain` redondeado más `net_flows` difería de ΔV en el dígito 34 y la identidad no era exacta. Ahora `ΔV = S + R + X` se cumple dígito a dígito (propiedad con 1 000 libros), y R difiere de `perf.gain − S_results` en menos de 10⁻²⁰. La propiedad comprueba además que cada aportación o retirada contada es un flujo externo del motor por su importe exacto y que intereses, comisiones e impuestos sin instrumento no lo son. |
| Proyección | `project(p0, s, r, meses, inicio)` con `r` como fracción (0,03) e `i = (1 + r)^(1/12) − 1` en contexto de 34 dígitos (`monthly_rate`; r = 0 da i = 0 exacto); `project_monthly` recibe `i` directamente (el test de 5.10 fija i = 0,01). El punto k se fecha el día 1 del k-ésimo mes después del de P₀. Sin cuantizar. Límites puros: 0–600 meses (`E_PROJECTION_MONTHS`), `r > −1` y finito (`E_PROJECTION_RETURN`), valores finitos (`E_PROJECTION_VALUE`); el rango de pantalla (−20 % a 20 %, 12–600 meses) lo valida la ruta. |
| Ciclos de traspasos del mismo día (motor) | Corrección del motor encontrada por la propiedad `test_transfer_between_scope_accounts_keeps_flows` con un ejemplo guardado en la base de ejemplos de hypothesis (fallaba también en `main`; no lo causaba ningún cambio de la fase 4b). Cuando dos traspasos emparejados del mismo día forman un ciclo (cada `transfer_in` espera a la salida de la otra cuenta), el motor movía al final del día el `transfer_in` bloqueado más antiguo, aunque el resto de su día necesitara esas participaciones; así dejaba `E_NEGATIVE_UNITS` cuando otro orden sí era válido. Ahora mira por adelantado y elige, entre los bloqueados, uno cuya cuenta puede ejecutar el resto del día sin él (participaciones ≥ 0, parando en un desdoblamiento o en otro `transfer_in` en espera); si no hay ninguno, sigue la regla anterior. Test de regresión calculado a mano en `tests/calc/test_engine.py`; el oráculo de la demo y sus 5 semillas siguen cuadrando. |
| Importación del módulo | `app.core.calc.cashflow` no se reexporta desde `app.core.calc` (importa `app.core.categorize`, que importa `app.core.calc.model`; reexportarlo crearía un ciclo). |

## 2026-12-20 — Decisiones de la fase 4b: persistencia y categorías (agente `backend`)

Migración `0005` (`category`, `category_rule`, `account.track_cashflow`, columnas de categoría de
`movement` y `planned_expense.category_id`).

| Tema | Decisión |
| --- | --- |
| `account.track_cashflow` | `ALTER TABLE ADD COLUMN` con CHECK en línea (`0/1` y `track_cashflow = 0 OR cash_tracking = 1`), sin reconstruir `account`: lo referencian con `RESTRICT` casi todas las tablas (misma razón que `import_batch.state` en 0003). Relleno: 1 en `current`, `savings` y `credit_card` **con caja propia**; 0 en el resto. El valor por defecto de una cuenta nueva sale del tipo (modelo) y es 0 si la cuenta no tiene caja propia. |
| `movement` | Se reconstruye (modo batch) conservando parejas de traspaso y el máximo de `AUTOINCREMENT`, como 0003 y 0004. Hallazgo: la reconstrucción **no refleja los índices de expresión**, así que `ux_movement_opening` se borra antes y se recrea después, en `upgrade` y en `downgrade`. CHECK añadidos: `category_source` en (`manual`, `rule`); `category_source` obligatorio con `category_id`; `category_rule_id` solo con `category_source = 'rule'` (defensa en profundidad; el servicio lo borra al fijar una categoría manual). «Solo categorizable» sigue siendo regla de aplicación (depende de la cuenta y del tipo). |
| Reglas | CHECK de longitud del valor (1–100) y de prioridad (1–100 000). El límite de **500 reglas** es del servicio (`app.core.categorize.MAX_RULES`), no de la base de datos. |
| Conjunto inicial | 30 categorías sembradas por `upgrade` con `system_key` y sin `name`, tal como lista SPEC 4.2 (6 de ingresos, 23 de gastos entre primer y segundo nivel, 1 `internal`). Los padres de segundo nivel son `expense.housing`, `expense.food`, `expense.transport` y `expense.leisure`; no hay categorías raíz `income` ni `expense`. La migración lleva su propia copia congelada de las claves (un test comprueba que coincide con `app/db/category_catalog.py`). `downgrade` borra las categorías (hijas primero: `parent_id` es `RESTRICT`). |
| Catálogo de traducciones | Todavía no hay infraestructura gettext (la interfaz llega en la fase 5), así que los nombres es/en de las categorías iniciales viven en un **mapa tipado** (`app/db/category_catalog.py`: `seed_name`, `category_display_name`), con un test de 0 cadenas sin traducir para cada clave y cada idioma. Al llegar la fase 5 se vuelcan a `.po` (msgid = `system_key`) y el test pasa a `msgfmt --statistics`. No se añaden ficheros `.po`/`.mo` ahora (el comprobador de extensiones versionadas no cambia). |
| Auditoría | `category` y `category_rule` entran en `AUDITED_TABLES` (acciones `category.*` y `category_rule.*`, solo nombres de columna, nunca valores). `category.bulk_apply` ya existía. |
| Minimización (criterio 5b) | El enmascarado de IBAN (`…` + 4 últimos caracteres) ya existe en `app/imports/values.py::mask_ibans` y se aplica a `description` y `counterparty` en el importador de perfiles (`parse.py`) y en el alta manual (`manual.py`); se añade un test con IBAN inventados construidos en ejecución. |
| Carga | `SqlLedgerRepository.load_categories`, `load_category_rules` (solo activas, por prioridad e id) y `load_planned_expenses`; `AccountInfo.track_cashflow` se rellena desde la base de datos. |

## 2026-12-20 — Correcciones de la revisión de la fase 4 (agente `importacion`)

Cierre de los hallazgos F4-A1 a F4-B5 de THREAT_MODEL 8.4 y de un hallazgo de integración (la demo
contaba dos veces). Sustituye a las filas «Aviso `W_OPENING_COST_ESTIMATED`» e «Idempotencia de la
apertura» de la sección siguiente. Migración `0004`.

| Tema | Decisión |
| --- | --- |
| Rendimiento en el CI (criterio 7 de la fase 3) | El límite de 5 s para 10 000 filas se refiere al equipo de referencia. En los ejecutores compartidos de GitHub la misma prueba dio 5,29 s tras fusionar el PR 4, por ruido de la máquina y no por una regresión (en local, 2,4 s). Los tests de tiempo del criterio 7 (`test_demo_imports` y `test_pipeline_fuzz`) multiplican el límite por `CAUDAL_PERF_SLACK` (1 por defecto) y los dos trabajos de tests del CI lo fijan en 2 (en el principal, además, la medición de cobertura ralentiza la ejecución: 3,4 s frente a 2,5 s). En local la exigencia sigue siendo 5 s. |
| Transacciones (F4-A1) | `app/db/engine.py`: en cada conexión `isolation_level = None` y, en el evento `begin`, el `BEGIN` lo emite el motor: `BEGIN IMMEDIATE` en las transacciones de escritura y `BEGIN` diferido en las de lectura (receta de SQLAlchemy para pysqlite). Toda transacción **de escritura** (la de una sesión abierta con `factory.begin()`, el idioma de todos los servicios que escriben) toma el bloqueo de escritura al empezar, así que las comprobaciones de `use_as_opening`, `adjust`, `Importer.commit` y `rollback`, `ManualMovements`, catálogo y precios se leen bajo ese bloqueo; el segundo escritor espera (`busy_timeout` 5 s) y ve el estado ya escrito. **Lecturas con `BEGIN` diferido**: una sesión de lectura (`factory()`) y las conexiones sueltas abren con `BEGIN` normal, así que un lector no bloquea a un escritor y una sesión de lectura olvidada o anidada no puede dejar un interbloqueo; si una de ellas escribiera sobre una instantánea caducada, SQLite lo rechaza (`SQLITE_BUSY_SNAPSHOT`) en lugar de dejar que sobrescriba. Dos guardas lo refuerzan (`app/db/engine.py`): abrir una sesión de escritura mientras otra del mismo motor sigue abierta en el mismo hilo falla al instante con `NestedWriteSessionError` (en vez de esperar 5 s a «database is locked»), y una sesión que no se abrió con `begin()` no puede escribir (`before_flush` lanza `ReadOnlySessionError` ante objetos nuevos, modificados o borrados). Consecuencia: una sesión de escritura abierta y sin cerrar bloquea a los escritores hasta el tiempo de espera; las sesiones se usan siempre con `with`. |
| Defensa en profundidad (F4-B2) | Índice único parcial `ux_movement_opening (account_id, ifnull(instrument_id, 0), currency) WHERE reconciliation_kind = 'opening'`: una línea de apertura por cuenta, instrumento y divisa. |
| Procedencia (F4-M2) | `movement.reconciliation_snapshot_id` (FK → `position_snapshot`, `ON DELETE RESTRICT`, NULL en las filas anteriores a la migración). `Importer.rollback` de un lote cuyas instantáneas originaron movimientos de conciliación se rechaza con `E_BATCH_HAS_RECONCILIATION` antes de escribir nada; hay que borrar antes esos movimientos. `RESTRICT` y no `SET NULL`: no se pierde la procedencia en silencio. |
| Marcas como columnas (F4-B2) | `movement.reconciliation_kind` (`adjust` / `opening`, CHECK, solo con `origin = 'reconciliation'`) sustituye a la descripción «posición de apertura»; `movement.cost_estimated` (0/1, solo con kind) sustituye a `external_id = 'W_OPENING_COST_ESTIMATED'`. El código del aviso que expone el servicio sigue siendo `W_OPENING_COST_ESTIMATED`; el aviso se apaga si se edita el coste. La migración rellena las columnas desde las marcas antiguas y la bajada las restituye. `ManualMovements.update` rechaza con `E_RECONCILIATION_LOCKED` cambiar cuenta, fecha, tipo o instrumento de un movimiento `origin = 'reconciliation'`. |
| Apertura (F4-M1, F4-B4) | «Toca la cuenta» incluye los movimientos de las cuentas con `settlement_account_id` en ella (también en `same_day_movements`). Una apertura previa (cualquier fecha) o un `adjust` con fecha ≤ `as_of` da `E_OPENING_EXISTS`. |
| Cierre de la fase 4 (S1) | `use_as_opening` abre por la diferencia declarado − calculado al cierre de f₀, no por lo declarado (véase «Posición de apertura»). |
| Ajuste por instantánea (N6) | `adjust` salda **toda** la instantánea en la 1.0; SPEC 5.7 ya no dice «una diferencia». El ajuste por línea queda para la fase 5 si la pantalla de conciliación lo necesita. |
| Filas `ignore` con error (cierre) | Un `E_BALANCE_MISMATCH` en una fila clasificada `ignore` (los extractos de la demo solo tienen filas así) se perdía: la fila se guardaba como `ignored`. Ahora queda `error` y detiene la importación. Las filas `ignore` llevan además la divisa del perfil (columna o constante) para el último saldo (N5); sin columna de divisa, `""` = la de la cuenta. |
| Migración 0004 (N3) | El índice `ux_movement_opening` se crea **después** del relleno de columnas (un 0003 con varias líneas de apertura del mismo instrumento no debe romper la subida). Bajada: la marca `external_id` del 0003 solo se restituye si `external_id` está vacío; un movimiento con aviso de coste estimado y un `external_id` propio lo conserva y pierde el aviso. |
| `E_RECONCILIATION_LOCKED` (N4) | También protege la divisa del movimiento de conciliación. |
| Líneas negativas (F4-B1) | El lector de `positions` rechaza valor o coste negativos en líneas de instrumento con `E_SIGN` (la línea de caja puede ser negativa); `_from_rows` lo comprueba también y responde `E_SIGN`. |
| Límites (F4-B3) | Máximo de 5 000 líneas por instantánea (cuenta y fecha): `E_SNAPSHOT_LINES` en la vista previa y la confirmación no se permite (`E_BATCH_NOT_READY`, `snapshot_lines`). `_from_rows` indexa por `(instrumento, divisa)`. `overview` sigue cargando un libro por cuenta (aceptado). |
| Último saldo (F4-B5) | `LastBalance` lleva la posición de la fila y `_cash_balances` desempata por `(fecha, posición)`. La instantánea de un extracto se guarda siempre por lote, aunque haya otra idéntica de otro lote: revertir el primero ya no borra la única. Reimportar el mismo extracto deja dos instantáneas idénticas; la vigente es la de `(as_of, id)` mayor. |
| Extractos que solo traen saldo | Un lote `kind: cash` sin filas `ok` pero con saldo se puede confirmar: guarda solo la instantánea (`ImportResult.movements == 0`). La cuenta del saldo se pregunta en la vista previa si no está resuelta (`unresolved_accounts`). |
| Demo sin doble recuento | La clave de deduplicación incluye el tipo de lote (`[kind, cuenta, ...]`), así que un lote `cash` no reconoce los movimientos de un lote `transactions`. Los tres extractos de la demo (`fondos_gestora_efectivo`, `operaciones_broker_efectivo`, `extracto_deposito_efectivo`) marcan **todas** sus filas como `ignore` (comisiones, devoluciones, constitución e intereses incluidos): los movimientos llegan solo por los ficheros de operaciones. El generador espera `ok = 0`; los tests importan la demo como una persona y ya no borran movimientos después. |

## 2026-12-20 — Decisiones de la fase 4: posiciones y conciliación (agente `importacion`)

Servicio `Reconciler` en `app/imports/reconciliation.py` (sin rutas HTTP: la API es de la fase 5).

| Tema | Decisión |
| --- | --- |
| Alcance de `report` | Carga el libro de la cuenta y de las enlazadas (liquidación, `cash_account_id`, parejas de traspaso) hasta `as_of` con `SqlLedgerRepository.load` (nuevos parámetros `session` y `extra_instruments`, para ver los instrumentos declarados que ningún movimiento usa) y ejecuta `reconcile` con las tolerancias de 5.7 (0,001 unidades, 0,01 caja, 1,00 valor informativo). |
| Estado por cuenta | `overview()` devuelve la última instantánea de cada cuenta (por `as_of`, luego `id`) con estado `ok`, `reviewed` (hay diferencias y `reviewed_at` está puesto) o `diff`. «Revisado» no oculta las diferencias: `report` sigue sin ser `ok`. |
| `adjust` | Un `adjustment` (`origin = 'reconciliation'`, fecha `as_of`, descripción «ajuste de conciliación») por línea que no sea `ok`: unidades con el delta declarado − calculado (positivo: `cost_override` = coste declarado prorrateado, o valor declarado prorrateado, o unidades × precio; negativo: sin coste, retira lotes FIFO sin plusvalía) y caja con el delta como `amount`; cubre `missing_in_ledger` y `missing_in_file`. Todo o nada. Si la instantánea ya concilia, `E_NOTHING_TO_ADJUST`. Un delta de caja en una cuenta cuya caja no es propia (sin `cash_tracking` o con cuenta de liquidación) da `E_CASH_NOT_TRACKED`. |
| Aviso `W_OPENING_COST_ESTIMATED` | No hay columna de avisos en `movement` y se evita una migración: un ajuste de unidades positivo creado sin coste declarado lleva `external_id = 'W_OPENING_COST_ESTIMATED'` (marca de sistema, no un identificador de fichero). `Reconciler.estimated_cost_movements(cuenta)` los lista; el aviso es permanente (desaparece solo si el administrador edita el movimiento). Lo usan tanto la posición de apertura como `adjust`. **Sustituido por la migración 0004 (columnas `reconciliation_kind` y `cost_estimated`); véase la sección anterior.** |
| Posición de apertura | `use_as_opening` exige que la cuenta no tenga movimientos **estrictamente anteriores** a `as_of` (propios o con `cash_account_id` en ella; **ampliado por F4-M1** a los de las cuentas que liquidan en ella, véase la sección anterior): si los tiene, `E_OPENING_EARLIER_MOVEMENTS` sin escribir nada. Los movimientos fechados **en** `as_of` no bloquean: la posición declarada es la del cierre de f₀, así que la apertura es la **diferencia declarado − calculado al cierre de f₀** (misma lógica que `adjust`: `_settle` con coste prorrateado), y `report` es `ok` después de abrir (cierre de la fase 4, S1: antes la apertura se sumaba a esos movimientos y contaba doble). El resultado informa de cuántos hay (`same_day_movements`). Una línea que ya concilia no abre nada; si ninguna abre algo, `E_NOTHING_TO_OPEN`. Las líneas de solo valor (sin unidades), con unidades 0 o de caja 0 no abren nada y se cuentan en `skipped_lines`. |
| Idempotencia de la apertura | Una cuenta con un ajuste `origin = 'reconciliation'` y descripción «posición de apertura» rechaza otra apertura con `E_OPENING_EXISTS`, sea cual sea la fecha de la nueva instantánea. **Sustituido por la migración 0004 (columnas `reconciliation_kind` y `cost_estimated`); véase la sección anterior.** |
| Extractos con saldo | El último saldo del fichero (fecha más reciente; con empate, la fila posterior; cuenta con `table.order` conocido y contando las filas `ignore`) se guarda en `import_batch.state` en la vista previa (`balances`) y, al confirmar, como `position_snapshot` (`complete = 0`, `import_batch_id` = lote) con una línea de caja por divisa. Una instantánea idéntica ya guardada (misma cuenta, fecha y líneas de caja) no se repite, así que reimportar el mismo extracto deja una. La reversión del lote la borra con sus líneas (`ON DELETE CASCADE`, con test). `ImportResult.cash_snapshots` cuenta las escritas. **Sustituido en parte por la revisión de la fase 4: se guarda una instantánea por lote, aunque exista otra idéntica de otro lote (revertir el primero no debe borrar la única); véase la sección anterior.** |
| Conciliación anticipada | `ImportPreview.reconciliation` es `PreviewReconciliation` (en `app/imports/types.py`, cálculo en `app/imports/anticipate.py`). `positions`: un `ReconciliationReport` por instantánea contra el libro actual; las líneas de instrumentos aún por crear no se pueden comparar y se cuentan en `unresolved_lines`. `cash` con saldo: el último saldo frente a la caja calculada tras aplicar en memoria las filas `ok` de la vista previa. Una diferencia es informativa y no impide confirmar. |
| Auditoría | Nuevas acciones `reconciliation.adjust`, `reconciliation.review` y `reconciliation.opening` con solo recuentos (`movements`, `estimated`) más la auditoría mecánica de `movement` y `position_snapshot` (ids y nombres de columna). Los registros solo llevan códigos e ids. |
| Límite de la detección (criterio 2) | La conciliación compara unidades y caja: un traspaso al que le falta una pierna (la entrada borrada o no importada) se detecta como diferencia en la cuenta afectada; un traspaso con las dos piernas pero sin emparejar mueve las mismas unidades y el mismo saldo, y lo señala el motor con la marca `unpaired_transfer`, no la conciliación. En un `sell` el motor usa el valor absoluto de las unidades, así que un signo invertido en las unidades de una venta no se ve en las unidades (la validación de 4.3 lo rechaza al importar con `E_SIGN`). |

## 2026-12-20 — Decisiones de la fase 3 confirmadas por el mantenedor

| Tema | Decisión |
| --- | --- |
| Saldo inicial | Solo se propone si la cuenta no tiene ningún movimiento (`W_OPENING_SKIPPED` si lo tiene) |
| Desdoblamientos | En v1 se dan de alta a mano o llegan por Portfolio Performance; los perfiles no producen `split` |
| XML de Portfolio Performance | Se mantiene el límite de profundidad 64 (la demo llega a 16); se revisará si un fichero real lo supera |
| Tarea 15 (formatos reales) | Extracto XLSX del primer banco del mantenedor: **cabe** (comprobado en local con `scripts/check_profile_fit.py`; hizo falta redondear los `<v>` de XLSX a 15 cifras). Quedan sus demás formatos |

## 2026-12-20 — Decisiones de la fase 3: números de XLSX con artefactos de coma flotante

| Tema | Decisión | Motivo |
| --- | --- | --- |
| `<v>` numérico de XLSX | Se redondea a 15 cifras significativas sobre el texto (sin `float`), igual que en XLS | Excel guarda `double` y algunas celdas llegan como `1234.5600000000001`, que daban `E_NUMBER` en importes y saldos de un extracto real (comprobación local del mantenedor, tarea 15; solo se conocieron el código de error y el tipo de celda). Excel solo trabaja con 15 cifras |

## 2026-12-20 — Revisión independiente de la fase 3: correcciones

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Revertir un lote restaura los precios que sustituyó | Tabla nueva `price_replaced` (migración `0003`, `CREATE TABLE`; no se reconstruye `price`): al sustituir un precio, `write_price` guarda el anterior (fuente, proveedor, valor, `needs_review`, `fetched_at` y el lote que lo escribió). `rollback_batch_prices` (`app/prices/store.py`) borra los precios del lote y repone los guardados; lo usan los perfiles, el CSV de precios y Portfolio Performance. En cualquier orden de reversión no resucita nada: si otro lote sustituyó después el precio de este, hereda lo que este había sustituido (al revertir aquel vuelve el original, no el precio de un lote ya revertido); un precio que este lote añadió y otro sustituyó desaparece con los dos; un precio puesto a mano encima se respeta. Tabla fuera de la auditoría, como `import_row` (es contabilidad interna del lote) | Revertir borraba el precio de proveedor sustituido y el hueco no se recuperaba hasta la siguiente descarga; la reconstrucción de `price` con `ON DELETE CASCADE` desde `import_batch` habría borrado datos (ver la advertencia de la migración `0003`) |
| Saldo inicial propuesto | `cash.opening_balance: from_first_row` solo propone el `adjustment` si la cuenta no tiene **ningún** movimiento en la base (antes: ninguno con fecha igual o anterior). Si lo tiene, la fila queda `skipped` con el aviso `W_OPENING_SKIPPED`. **Confirmada por el mantenedor (2026-12-20)** | Importar un extracto antiguo después de uno reciente duplicaba el saldo de partida (el saldo del extracto antiguo ya está dentro de los movimientos posteriores) |
| Proporción de un desdoblamiento | Una sola función, `split_proportions` (`app/core/types.py`), da la proporción de los `split` de un instrumento en una fecha a partir de las filas de todas las cuentas: misma proporción (1:10 y 2:20) = un evento; distintas = conflicto. El motor da `E_SPLIT_INVALID` en todas las filas del día en conflicto y no reescala precios con él; la revisión de precios (`app/prices/store.py`, el CSV de precios y el ensamblado) marca `needs_review` cuando un `split` en conflicto queda entre la referencia y el precio nuevo (`SplitConflict`) | Antes `min(split_from)` y `min(split_to)` salían de filas distintas y podían inventar una proporción que ninguna cuenta había registrado |
| Alta manual: unidades de un `split` | La comprobación de unidades cuantiza a 8 decimales tras cada `split`, como el motor, y rechaza (`E_SPLIT_NO_UNITS`) también una venta, salida o comisión que deje sin unidades a un `split` posterior | La validación manual era más permisiva que el motor |
| Portfolio Performance como los perfiles | Los precios usan `write_price` (`import` sustituye a `provider`, `manual` se conserva, `needs_review` por saltos > 25 % con el ajuste por desdoblamientos); «hoy» es el de la instalación; `commit(..., expected_sha256=None)` liga la confirmación a la huella; `rollback` borra también las cuentas e instituciones que creó el lote (se anotan en `import_batch.state` al confirmar) si quedan sin movimientos, posiciones ni referencias, para poder reimportar el fichero (los instrumentos se conservan: el nuevo mapeo los asocia). Esto sustituye a «cuentas, instituciones e instrumentos se conservan» de la sección de Portfolio Performance | Coherencia con SPEC 6 y para que un lote revertido sea reimportable |
| Verificar un perfil importado exige una prueba | `import_profile_yaml` valida y guarda siempre `origin='user'`, `status='unverified'`. `Importer.preview(..., trial=True)` es la prueba sobre un fichero de la pantalla de verificación: usa el perfil `unverified`, pero ese lote no se puede confirmar mientras el perfil siga sin verificar (`E_PROFILE_UNVERIFIED`). `verify_profile(..., preview_batch_id=...)` exige una vista previa de ese perfil y esa huella, sin errores de fila, de una persona (la vista previa es solo de administrador) y sin caducar (`E_PROFILE_TRIAL_REQUIRED`) | IMPORT_PROFILES 17 bis (criterio 10) |
| Transacciones del catálogo | `catalog.py` sigue recibiendo la sesión del llamante (que confirma), como pide SPEC 8.2; `import_profile_yaml` admite sesión o `sessionmaker`. No se unifica con `Importer` (que abre su propia transacción): cambiaría la firma pública | Cambio sin ventaja para los llamantes |
| `split` en los perfiles | En v1 los perfiles **no producen `split`**: los desdoblamientos se dan de alta a mano o llegan por Portfolio Performance, que reescribe el histórico. Confirmado por el mantenedor (2026-12-20); un `schema: 2` con columnas de proporción queda para cuando un formato real lo necesite | Ningún extracto inventado de la demo trae el factor en columnas; evita inventar una capacidad sin formato real |
| `OPENING_DESCRIPTION` | «saldo inicial» (`app/imports/batch.py`) es **texto de datos** (la descripción que se guarda en el movimiento, como en SPEC 4.3), no de interfaz: no se traduce, como los demás textos que vienen de ficheros o de la base | Aclaración; la interfaz traducible no lo usa |

## 2026-12-20 — Decisiones de la fase 3: integración con la demo

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Validación de saltos de precio y `split` | Los precios se guardan sin ajustar (SPEC 5.3), así que un `split` registrado del instrumento cambia la escala de las cotizaciones en su fecha. La referencia del salto > 25 % (`app/prices/store.py`: `reference_price`, `nearest_other_price`; `assemble._reference` del importador; el CSV de precios) se **reescala** por `split_from / split_to` de cada `split` del instrumento con fecha en (fecha de la referencia, fecha del precio] (o al revés, si la referencia es posterior). Un salto que el factor explica no se marca `needs_review`; uno que no explica (otro factor, otra fecha, sin `split`) se marca como siempre | Con el desdoblamiento 1:10 y el contrasplit 10:1 de la demo, la validación marcaba como dudoso el día del cambio de escala y los precios quedaban fuera de la valoración. Un `split` por (instrumento, fecha), aunque lo registren varias cuentas |
| Demo: saldo inicial en los recuentos | En un extracto de caja con `opening_balance: from_first_row`, el `adjustment` propuesto cuenta como una fila `ok` más en la vista previa (ya lo fijaban los tests de la fase 3); `expected/imports/*.json` cuenta solo filas del fichero, así que el test de integración resta 1 y comprueba el `adjustment` aparte contra `opening_balance` | La propuesta no es una fila del fichero pero sí una fila de la vista previa |
| Demo: `fee_refund` | `expected` agrupa por el tipo del perfil (`fee_refund` aparte); la base guarda la devolución como `fee` positivo (IMPORT_PROFILES 12), así que el test suma ambos bajo `fee` | Alias de importación, no tipo de movimiento |
| Demo: precios tras posiciones | Si el fichero de posiciones se importó antes, sus 8 precios de 2025-12-31 (mismo valor, origen `import`) cuentan como `kept` en el de precios; las cifras de `expected` son las de una base vacía | `expected` describe la primera importación en una base vacía |
| Tiempo de 10 000 filas | `test_large_file_imports_in_under_five_seconds` (marcado `slow`: tarda ~2,4 s con el sandbox real) mide vista previa + decisiones + confirmación | Criterio 7 |

## 2026-12-20 — Decisiones de la fase 3: importador de Portfolio Performance

Versión fijada: **Portfolio Performance 0.91.0** (etiqueta `0.91.0`, 2026-12-06, commit
`d4981d7ede7466f6bf6384e4b857e1a8e6f7025b`), formato de fichero 70. Cada [V] de SPEC 6.1 se
resolvió contra su código fuente público y quedó escrito en SPEC 6.1 con la ruta del fichero
(`Client.java`, `ClientFactory.java`, `Transaction.java`, `AccountTransaction.java`,
`PortfolioTransaction.java`, `*Entry.java`, `CostMethod.java`, `util/XStream*Converter.java`). Los
ficheros de prueba de su repositorio se leyeron solo para conocer la forma del XML; nada de
ellos entra en este repositorio.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Intervalo de versiones | Se aceptan las versiones de formato **56 a 70**; fuera, `E_PP_VERSION`. La tabla de factores (`format.factors_for`) cubre todas las versiones (participaciones: ≤ 25 → 10⁵, 26–48 → 10⁶, ≥ 49 → 10⁸; cotizaciones: ≤ 28 → 10², 29–48 → 10⁴, ≥ 49 → 10⁸), pero solo se importa desde la 56 | Es la primera tras `fixGrossValueUnits` (caso 55); a partir de ahí todas las transacciones usadas existen y los factores son 10⁸. Un fichero antiguo se actualiza abriéndolo y guardándolo con Portfolio Performance; así no hay caminos sin ficheros de prueba |
| Lectura en el sandbox | `readers.read_workbook` despacha `FileType.PP_XML` a `pp.reader`, que aplana el grafo en cinco tablas tipadas (`meta`, `accounts`, `securities`, `prices`, `transactions`) y las devuelve como `Workbook`. El padre las revalida (`pp.model`); el sandbox no cambia | Reutiliza el proceso hijo, los límites, el entorno filtrado y el formato de resultado sin `pickle` |
| Límites del XML | `defusedxml.iterparse(forbid_dtd=True)` con recuento de elementos (2 000 000) y profundidad (64) mientras se lee. Los `<price>` de cada valor se sacan del árbol al cerrarse y las secciones ignoradas se vacían tras contarlas; así el árbol retenido es proporcional a lo que se importa | Ficheros de 50 MiB dentro de `RLIMIT_AS` |
| Resolvedor de referencias | `pp.refs.RefResolver` interpreta solo la gramática de rutas de XStream (`..`, `.`, `nombre`, `nombre[n]`), nunca XPath con datos; cadena de referencias ≤ 64 (`ref_depth`), ciclos y autorreferencias (`ref_cycle`), ruta ≤ 128 segmentos (`ref_path`), sin salir del documento (`ref_unresolved`); modo id con ids numéricos duplicados rechazados | SUB-D4 |
| Objetos inline | Las listas `accounts`, `portfolios`, `securities` y `transactions` se recorren desentendiéndose del nombre del elemento: XStream escribe el objeto donde lo encuentra primero, con el nombre del campo (`portfolioTo`, `transactionFrom`), y la lista solo lo referencia. Cada objeto cuenta una vez (por identidad del destino) | Forma real del XML; sin esto fallaría con cualquier fichero con transferencias |
| Profundidad de la serialización | Es una propiedad de la serialización XStream observada en el código fuente público de Portfolio Performance y en el XML de la demo (no se ha usado ningún fichero real): cada cuenta o cartera que se enlaza por primera vez desde una operación añade unos 5 niveles de anidamiento; el límite de 64 admite unas doce cuentas encadenadas así. La demo (13 cuentas y carteras) llega a 16 | Aviso al arquitecto: si un hogar real supera el límite, el error es `E_FILE_LIMIT` (`depth`) y habría que subirlo (por ejemplo a 256) con una nueva medida de memoria |
| Claves internas | `account:N`, `portfolio:N`, `security:N` y `tx:N`, por orden de documento; no se usa el `uuid` (puede faltar o repetirse). `SourceRef(4, N)` es la fila `N` de la tabla de transacciones; el `uuid` válido de cada transacción alimenta `dedupe_key` | Estable dentro del fichero; `PpMapping` y las entregas se identifican con ellas |
| Cuenta del movimiento | Compra/venta: la cartera. Dividendos, intereses, comisiones e impuestos que nombran un valor: la cartera que lo tiene y cuya referencia es la cuenta donde se anotan, si es una sola; si no, la cuenta de efectivo. Los demás movimientos de efectivo, en la cuenta de efectivo | La renta pertenece a la cartera (rentabilidad por cuenta) sin inventar una atribución cuando hay varias |
| Entradas cruzadas inconsistentes | Compra o venta sin lado de efectivo o con otro importe, divisa o fecha, transferencias sin pareja o con valor distinto: error de fila `E_PP_CROSS_ENTRY` | En Portfolio Performance los dos lados van sincronizados; si no, no hay un movimiento único correcto |
| Errores de fila | `E_PP_TYPE`, `E_PP_AMOUNT`, `E_PP_REF`, `E_PP_DATE`, `E_PP_SHARES`, `E_PP_CROSS_ENTRY`, siempre con fila (`SourceRef(4, N)`) y campo; ningún texto del fichero en logs. Importes cero se omiten (`skipped`). Todo o nada | SPEC 6 paso 8 |
| Entregas | La vista previa las lista (`PpPreview.deliveries`); `commit` exige una decisión por cada una (`E_PP_DELIVERY_UNDECIDED`): `transfer` (entrada o salida sin pareja; la entrada con `cost_override` = importe) o `adjustment` (con descripción «Portfolio Performance») | SPEC 6.1 |
| Alta de cuentas | `commit` crea cuentas y carteras nuevas (nunca las funde con existentes): tipo e institución de `PpAccountMapping`; el nombre en conflicto con una cuenta de la misma entidad da `E_NAME_CONFLICT` sin escribir nada. Importar el mismo fichero dos veces falla por eso. Valores: existentes (`int`) o nuevos; ISIN ya existente en uno nuevo, `E_INSTRUMENT_EXISTS`; divisa distinta, `E_INSTRUMENT_CURRENCY` | Evita duplicar patrimonio; la idempotencia es por nombre de cuenta |
| Precios | `price` con `source = 'import'` y `import_batch_id`, por inserción en bloque (con la auditoría explícita de `import.commit`); un precio ya existente en esa fecha (manual o de proveedor) no se sustituye; los de fechas futuras o no positivos se omiten | Los precios manuales mandan (SPEC 7) |
| Deshacer | `rollback` borra movimientos y precios del lote (y restaura los sustituidos); los instrumentos se conservan y las cuentas e instituciones creadas se borran si quedan vacías (ver la revisión independiente de la fase 3) | Coherente con SPEC 6 paso 9 |
| Demo: qué se proyecta | `demo/ppxml.py` proyecta el libro a lo que Portfolio Performance expresa (cuenta sin caja y sus fondos, comisión en participaciones, traspaso entre fondos distintos, entrada sin pareja con coste propio y ajuste de participaciones quedan fuera), aplica los desdoblamientos a las unidades y cotizaciones anteriores (unidades × `split_to`/`split_from`, cotizaciones × `split_from`/`split_to`), convierte los saldos iniciales en aportaciones y añade un traspaso entre dos carteras. El oráculo independiente calcula el libro proyectado (`expected/pp_oracle.json`); el test compara además los saldos de caja con `oracle.json` | La comparación sigue siendo válida: las posiciones, el coste y el valor de cada día son los del oráculo y el cálculo no lo hace el importador |
| Demo: forma del XML | El generador emula la serialización de XStream (primera aparición inline, después `reference`), con las rutas relativas calculadas, y puede escribir el modo `id`; los tests comprueban que ambos modos dan las mismas tablas | Ejercita el resolvedor con la forma real |

## 2026-12-20 — Decisiones de la fase 3: servicio de importación y alta manual

Código en `app/imports/service.py` (`Importer`), `assemble.py`, `resolve.py`, `store.py`, `rules.py`,
`match.py` y `manual.py` (`ManualMovements`). Tests en `tests/imports/test_service*.py` y
`test_manual.py`. Cambio de esquema: solo `import_batch.state` (migración 0003).

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Vista previa derivada | `import_row` guarda lo **interpretado** (payload JSON sin floats, `pe` = error del intérprete, `pd` = duplicado del propio fichero) y `import_batch.state` guarda las **decisiones** del usuario y las opciones del perfil (`opts`). Cuentas, instrumentos, duplicados, traspasos y precios se **derivan** de ambos con `assemble` en cada `preview`, `resolve`, `get_preview` y, otra vez dentro de la transacción, en `commit`. Los estados de `import_row` se reescriben con el resultado | La vista previa sobrevive a recargas, cambia al resolver (la cuenta cambia la clave de duplicados) y el commit nunca confía en un cálculo antiguo (otro lote puede haber escrito entre medias) |
| `import_batch.state` | Columna `TEXT NOT NULL DEFAULT '{}'` añadida con `ADD COLUMN` y revertida con `DROP COLUMN` nativo, sin CHECK `json_valid` (se valida en la aplicación). No se reconstruye la tabla: `import_batch` es el destino de `ON DELETE CASCADE` de `import_row`, `price` y `position_snapshot` y el `DROP TABLE` implícito los borraría (mismo aviso que `movement`). Test con datos en `tests/db/test_migrations.py` | Evita el problema de la migración 0003 |
| Datos del fichero en reposo | `state` y `import_row.payload` contienen textos del fichero (conceptos, nombres, textos de tipo sin regla). Al confirmar, descartar o caducar se borran las filas y `state` vuelve a `{}`. La caducidad (24 h) la ejecuta `Importer.expire_previews()`, que el planificador de la fase 5 debe llamar | SUB-I1: minimizar lo que queda en disco |
| Perfil verificado | `preview` acepta un `id` de `import_profile` o un `ImportProfile` (se busca por `sha256` entre los no archivados). Solo `status = verified`; además se reparsea el YAML y se compara su huella con `import_profile.sha256`: un YAML tocado sin pasar por la verificación se trata como `unverified` (`E_PROFILE_UNVERIFIED`). Las opciones que el lote necesita después (`transfers`, `positions`, `prices`, `table.order`) se copian a `state.opts`, así que editar el perfil no cambia un lote en curso | PER-S1, criterio 10 |
| Propuesta de perfiles | `Importer.propose_profiles(data, actor)` lee el fichero una vez por cada juego distinto de opciones de lectura de los perfiles candidatos (verificados, no archivados, mismo tipo detectado, con `match`) y evalúa `profile_matches` (`app/imports/match.py`; añade `extract.detect_header_names`). Un perfil sin `match` nunca se propone; `match` solo propone | IMPORT_PROFILES 4 |
| Cuenta | Con cuenta elegida al subir, todas las filas van a ella (también si el fichero trae `account_ref`). Sin ella, `account_ref` se resuelve con `account_alias` (el del perfil gana al global) y, si no, se pide en la vista previa (`unresolved_accounts`). Sin cuenta ni `account_ref` mapeado: `E_ACCOUNT_REQUIRED`; en `positions` sin fecha: `E_AS_OF_REQUIRED`. Divisa vacía: la de la cuenta | SPEC 6 paso 5 |
| Instrumento | ISIN → ticker → `other_code` → `instrument_alias` (nombre normalizado y, si no, los otros identificadores). Un candidato con otro ISIN que el de la clave nunca se acepta, y un ticker compartido por dos instrumentos es ambiguo (sin resolver). Las respuestas del usuario (existente o `NewInstrument`) se validan como las restricciones de `instrument` (`E_ISIN`, `E_RANGE`, `E_CURRENCY`, `E_REQUIRED`, `E_INSTRUMENT_EXISTS`, con el campo en el detalle) y al confirmar se guardan como `account_alias` / `instrument_alias` del perfil, para no volver a preguntar. En `prices` no se crean instrumentos (`E_PRICE_NEW_INSTRUMENT`); las filas sin resolver se descartan con `discard_instruments` o impiden confirmar (`E_INSTRUMENT_UNRESOLVED`) | SPEC 6.4 |
| Confirmar (`can_commit`) | Sin filas `error`, sin cuentas ni instrumentos pendientes, `W_DEDUPE_HIGH` reconocido y alguna fila de datos (`ok`, `duplicate` o `error`). Un fichero que ya estaba entero en la base permite confirmar tras reconocer el aviso y escribe 0 movimientos (criterio 3). `commit(..., expected_sha256=)` liga la confirmación al fichero visto. Un lote ya no `preview` da `E_BATCH_STATE`; si otro lote escribió las mismas claves, `E_BATCH_CONFLICT` | SPEC 6 paso 8 |
| Estados de fila | `skipped` también recoge el saldo inicial propuesto que se descarta (`W_OPENING_SKIPPED`) porque la cuenta ya tiene movimientos; `ignored` suma las filas `ignore` de `types` y las de `ignore_rows`; `W_DEDUPE_HIGH` cuenta `duplicate / (ok + duplicate)` de movimientos, extractos y posiciones (no los duplicados de precios del propio fichero) | IMPORT_PROFILES 14 y 16 |
| Traspasos | Las propuestas incluyen los traspasos sin pareja ya guardados (como `int`, el id del movimiento) en una ventana de `max_days`; varios candidatos: ninguna propuesta y las patas van a `ambiguous_transfers`. Se aceptan con `PreviewDecisions.accepted_transfer_pairs` (se validan con las mismas reglas que el alta manual: tipos, mismo tipo de bolsa, efectivo igual y de signo contrario, entrada entre 0 y 31 días después, una pata en una sola pareja, al menos una pata del fichero) y se retiran con `revoked_transfer_pairs`. Al confirmar solo se emparejan las aceptadas; nunca por sí solo | IMPORT_PROFILES 15 |
| Movimientos | Se escriben con `INSERT` en bloque (no con el ORM) para cumplir 10 000 filas en < 5 s (medido: vista previa ≈ 0,9 s y confirmación ≈ 0,6 s con 10 000 filas); por eso la auditoría mecánica no escribe una fila por movimiento y `import.commit` (recuentos, nunca importes ni textos) es la constancia (SUB-R1). `seq` es la posición en el orden cronológico del fichero (`table.order`); `origin = profile`, `import_batch_id`, clave final de `finalize_dedupe`. Se aplican las reglas de SPEC 4.3 de forma (`rules.check_movement`) con el `cash_external` de la cuenta: una `contribution` en una cuenta sin caja es `E_CASH_EXTERNAL`. **No** se comprueba el signo de las posiciones al importar (un fichero puede empezar a mitad de historia; lo señala el motor y la conciliación de la fase 4) | Rendimiento y criterio 7; ver SPEC 4.3 |
| Posiciones | Una instantánea por (cuenta, fecha) del lote con `complete` del perfil y una línea por fila (la caja, sin instrumento, con su divisa). Dos líneas del mismo instrumento (o dos de caja de la misma divisa) en la misma instantánea son `E_DUPLICATE_POSITION`. Una fila es `duplicate` si la cuenta ya tiene en esa fecha una línea idéntica (instrumento, unidades, valor, coste, precio y fecha de precio). Con `prices: store` el precio de la línea se guarda como precio `import` (solo si la divisa de la línea coincide con la del instrumento) y se cuenta en `price_counts` | PER-S1 pide que la vista previa muestre estos precios |
| Precios | Plan en la vista previa y escritura con `write_price` (precedencia de 4.2): `new`, `replaced`, `kept`. Se conserva (`kept`) el manual (con `W_PRICE_KEPT`), el `csv`/`import` de igual valor (para que revertir este lote no borre un precio que ya existía de otro) y todo precio con `on_conflict: keep`. Saltos > 25 % frente al último precio aceptado (también los de la propia carga, por orden de fecha) o, sin él, al último precio declarado: `W_PRICE_JUMP` y `needs_review`. Divisa del fichero distinta de la del instrumento: `E_CURRENCY`. Mismo instrumento y fecha repetidos tras resolver nombres distintos: `E_PRICE_CONFLICT` | IMPORT_PROFILES 16, PRE-T5, criterio 14 |
| Reversión | Borra por `import_batch_id` movimientos, instantáneas (sus líneas por `CASCADE`) y precios, devuelve el lote a `rolled_back` y adelanta `reload_from` de las fuentes de los instrumentos cuyos precios se borraron (como el CSV de precios). **No** borra instrumentos ni alias creados por el lote (otros datos pueden usarlos). Un movimiento del lote emparejado con otro de fuera deja a este sin pareja (FK `SET NULL`) | Reversión «entera» sin dejar huérfanos |
| Caché | Tras confirmar y revertir se llama a `SqlLedgerRepository.invalidate_cache` con las cuentas de los movimientos y las que tienen movimientos de los instrumentos con precios nuevos, desde la fecha más antigua. Es una transacción aparte, como en el CSV de precios (si el proceso muere entre las dos, la caché queda vieja hasta la siguiente invalidación) | La caché se abre con su propia sesión; no puede ir dentro de la transacción de escritura |
| Categorías | `proposed_category_id` queda en `None`; `service.categorize_hook` es el punto de extensión del paso 6b y `PreviewDecisions.category_overrides` se guarda en `state` sin efecto hasta la fase 4b. `ImportPreview.reconciliation` y `category_totals` van vacíos hasta las fases 4 y 4b | Fuera de alcance |
| Roles y logs | Todo método que escribe exige `admin` (`PermissionError`), también el alta manual. Los logs llevan solo `batch_id`, recuentos y códigos (`log_event`); los textos del fichero (tipos sin regla, claves de instrumento, mapeo de tipos) solo viajan en el `ImportPreview` | SPEC 9.1, THREAT_MODEL LCE-I1 |
| Alta manual | `ManualMovements.create` / `create_transfer` / `update` / `delete` / `pair` / `unpair`; entrada con signo canónico (SPEC 4.3) y errores `MovementError(code, field)`. Códigos: `E_REQUIRED`, `E_FIELD_NOT_ALLOWED`, `E_SIGN`, `E_ZERO_AMOUNT`, `E_RANGE`, `E_SCALE`, `E_NUMBER`, `E_DATE`, `E_DATE_RANGE`, `E_CURRENCY`, `E_TEXT`, `E_NOT_FOUND`, `E_CASH_ACCOUNT`, `E_CASH_EXTERNAL`, `E_NEGATIVE_UNITS`, `E_SPLIT_RATIO`, `E_SPLIT_NO_UNITS`, `E_PAIR_INVALID`. Las reglas de forma son las mismas que usa el importador (`rules.py`). `trade_date` hasta hoy + 7 días y `value_date` hasta hoy + 1 año; los textos se limpian y los IBAN se enmascaran, y uno demasiado largo se rechaza (`E_RANGE`) en vez de recortarse. `seq` = siguiente número del día en la cuenta (orden de alta) | Criterio 8 |
| Unidades negativas en el alta | Se simula la línea de unidades de (cuenta, instrumento) en el orden del día de SPEC 4.3 con el cambio y se rechaza solo lo **nuevo** (`E_NEGATIVE_UNITS`): un historial que ya salía negativo (fichero parcial) no bloquea otras altas. Un `split` necesita unidades > 0 justo antes de su día (`E_SPLIT_NO_UNITS`) y aplica su proporción a las posteriores. Borrar o reducir una compra que sostiene ventas posteriores **no** se bloquea (lo señala el motor) | Equilibrio entre rigor y poder corregir datos en cualquier orden |
| Edición y borrado | `update` sustituye todos los valores (también de movimientos importados; conservan `origin`, lote y clave de duplicados, así que reimportar no los recrea) y se niega a dejar inválida una pareja existente (`E_PAIR_INVALID`: desemparejar antes). `delete` deja a la pareja sin emparejar. Borrar un movimiento importado libera su clave: reimportar el fichero lo vuelve a crear | Sencillo y predecible |
| Auditoría del alta | La del listener mecánico (`movement.create/update/delete`: ids y nombres de columna) bajo `acting_as(actor)`; el alta manual necesita que la fábrica de sesiones lleve `install_audit` (la de `make_session_factory` lo lleva) | LCE-R1 |

## 2026-12-20 — Decisiones de la fase 3: catálogo comunitario y asistente de mapeo

Código en `app/imports/catalog.py`, `catalog_ci.py`, `matching.py`, `sample_spec.py` y
`assistant.py`; CI en `scripts/check_community_profiles.py` y `.github/workflows/community-profiles.yml`.
Ninguna decisión cambia el esquema v1.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Índice del catálogo (COM-T3) | `ProfileCatalog` recorre el árbol una sola vez al crearse y construye un diccionario `ref` → contenido; `get(ref)` valida `ref` con `[a-z]{2}/[a-z0-9_-]{1,40}/[a-z0-9_-]{1,40}` (`fullmatch`, ASCII) y solo consulta el diccionario: nunca compone una ruta con él. Carpetas con enlaces simbólicos, fuera de la raíz o que no validan se omiten (`skipped`, código en el log). `CatalogNotFound` (`E_CATALOG_NOT_FOUND`) es el error que la API mapea a 404 | Es lo que pide COM-T3 («nunca se compone una ruta con él»); recorrer el árbol al arrancar evita además leer disco en cada petición |
| Añadir desde el catálogo (COM-T2) | `add_to_installation(session, ref, actor)` solo para `admin` (`PermissionError`). Inserta `origin=community`, `catalog_ref`, `catalog_sha256` = SHA-256 del YAML canónico y `status=unverified`. Misma huella ya instalada (y no archivada): no hace nada y devuelve el mismo id (`created=False`). Otra huella: **no toca** la instalada; inserta la nueva `unverified` y devuelve `ProfileDiff` (rutas de clave añadidas, quitadas y cambiadas, nunca valores) frente a la última instalada. Si el nombre ya existe (p. ej. la versión anterior), la nueva se llama `<nombre> [<sha8>]` y el YAML guardado lleva ese nombre (por eso `sha256` ≠ `catalog_sha256`) | `import_profile.name` es único; el diff por rutas basta para ver qué cambia sin volcar contenido |
| Verificar | `verify_profile(session, id, actor)` (solo `admin`): revalida el YAML y su `sha256`, pasa a `verified` y rellena `verified_at`/`verified_by`. Es solo el cambio de estado; la pantalla de verificación y la prueba sobre un fichero son del servicio de importación. La auditoría la escribe el listener de `import_profile` bajo `acting_as(actor)` | Una sola vía de verificación; sin lógica duplicada |
| `match` evaluado | La evaluación contra un fichero la hace `app/imports/match.py` (servicio). `matching.py` solo guarda la regla de **especificidad** del catálogo | Evita dos implementaciones de `match` |
| Especificidad de `match` (COM-S1) | ≥ 3 cabeceras distintas (normalizadas) que no estén en una lista fija es/en de ~110 cabeceras genéricas (`fecha`, `importe`, `concepto`, `date`, `amount`, `isin`, `units`…), o 1 celda ancla (`match.cells`) cuyo texto normalizado tenga ≥ 4 caracteres y no sea genérico. Sin `match` no es específico. Además el perfil debe proponerse para su propia muestra (`E_COM_MATCH_SELF`) | La spec no fija «texto distintivo»; 4 caracteres descarta anclas triviales («ES», «1»). Un `match` que no encaja con la muestra es inútil |
| Cruce de muestras | Para cada carpeta comprobada, su perfil se evalúa contra la muestra de **cada otra** del catálogo y cada otro perfil contra la suya (los dos sentidos), leyendo la muestra ajena con las opciones de **fichero del perfil evaluado** (delimitador, codificación) y solo si el tipo detectado por contenido coincide con `file.type`. Con carpetas indicadas, el cruce usa igualmente todo el catálogo. Nombres de perfil duplicados fallan (`E_COM_NAME_DUPLICATE`) | Un PR nuevo puede «robar» ficheros de un perfil existente; así se detecta aunque el CI solo mire la carpeta tocada |
| Comentarios YAML | `has_yaml_comment`: un `#` al principio de línea o tras un espacio, fuera de comillas, es comentario; las comillas solo abren donde puede empezar un escalar. Los bloques `\|` y `>` no se tratan aparte (un `#` dentro se marca: conservador; los perfiles canónicos no los usan). Se aplica a `profile.yaml` y `meta.yaml` | El cargador de PyYAML descarta los comentarios, así que hay que mirar el texto (COM-I1) |
| `meta.yaml` | Modelo pydantic estricto: `institution` (1–80), `country` (2 letras; debe coincidir con la carpeta), `document` (1–200), `contributed` (fecha ISO) y `tested_with` (`AAAA-MM`). `contributed` y `tested_with` **van entre comillas**: el cargador de perfiles rechaza las marcas de tiempo YAML. `institution` y `document` pasan por el detector estricto | Mismas garantías que el perfil; fecha como texto para no abrir el cargador a tipos YAML |
| Detector estricto sobre la muestra | Línea a línea, sobre el texto de la muestra (con el CSV o el HTML tal cual, UTF-8), tras **enmascarar los ISIN `QZ` con dígito de control válido** (llevan 8 o más dígitos seguidos, p. ej. `QZ0000000017`, y el detector los marcaría). Todo token con forma de ISIN (`[A-Z]{2}[A-Z0-9]{9}[0-9]`) que no sea `QZ` + dígito válido falla (`E_COM_SAMPLE_ISIN`). Un IBAN válido da `E_COM_SAMPLE_IBAN`. Sigue sin excepciones para el resto: **una fecha compacta `AAAAMMDD` (8 dígitos) en la muestra falla** | Sin el enmascarado ningún ISIN `QZ0000…` podría usarse, y IMPORT_PROFILES lo exige en las muestras. La fecha compacta es una limitación conocida del detector: se propone al arquitecto una excepción acotada si se necesita (los perfiles con `%Y%m%d` no pueden aportarse hoy al catálogo) |
| Límites de la muestra | Texto UTF-8 sin caracteres de control (salvo tab, LF y CR) ni de formato; ≤ 64 KiB; ≤ 50 filas (CSV: líneas; HTML: etiquetas `<tr`; `sample.txt`: filas de la especificación). `sample.csv` ↔ `csv`, `sample.html` ↔ `html_table`, `sample.txt` ↔ `xls`/`xlsx`. La muestra se re-codifica a la codificación del perfil en memoria; el tipo se vuelve a detectar por contenido | El repositorio solo guarda texto UTF-8 revisable; el perfil puede leer cp1252 o UTF-16 |
| Muestras binarias (D-21) | `sample.txt` es una especificación de celdas (`app/imports/sample_spec.py`, formato en `profiles/community/README.md`); el script la convierte en un XLS o XLSX en memoria con `demo/binfmt.py` (escritores a mano, sin metadatos). `app.imports.catalog_ci` recibe el escritor por parámetro (la app no importa `demo/`) | Los binarios no entran en el repositorio y el CI no necesita dependencias nuevas |
| Lectura de la muestra en el CI | En el propio proceso, con límites estrictos (`Limits` de 1 MiB, 500 filas, 100 columnas) y no en el sandbox: el trabajo corre con `contents: read`, sin secretos y sin `pull_request_target` (COM-E1) | Un proceso hijo por carpeta y por cruce multiplicaría el tiempo del CI |
| `expected.json` | Exactamente `{"counts": {rows, ignored, skipped, ignored_by_type, duplicates, warnings, opening}, "totals": {<divisa>: {<tipo>: {"count": n, "amount": "<decimal>"}}}}`; sin números en coma flotante; divisa vacía = `-`; `positions` usa el tipo `position` (valor) y `prices` el tipo `price`. Los importes se comparan como `Decimal`. El script indica la ruta de lo que difiere (`totals.EUR.withdrawal`), no los valores; `--print-expected CARPETA` imprime el resumen para que el contribuidor lo revise | «Recuentos por estado y totales por divisa y tipo» sin más definición en SPEC 6.5 |
| Mensajes del CI | `ref: CODIGO (ubicación)` con fichero, ruta de clave, `fichero:línea` o hoja/fila/campo; nunca valores. Salida distinta de 0 si hay algún hallazgo | CLAUDE.md: filas sin contenido en los logs |
| Flujo de GitHub | `community-profiles.yml`: `permissions: contents: read`, sin `pull_request_target`, acciones fijadas por SHA como en `ci.yml`, gitleaks (`dir`) sobre `profiles/community`, el script sobre todo el catálogo (las carpetas tocadas ya están dentro) y comprobación DCO de cada commit del PR. Plantilla `PULL_REQUEST_TEMPLATE/community_profile.md` | SPEC 6.5, COM-E1, COM-R1 |
| `.gitignore` | `!profiles/community/**/sample.csv` (el resto de muestras son `.html` y `.txt`, que no están ignorados) | `*.csv` está ignorado por REP-I2; esta es la única excepción (COM-I2) |
| Exportación (PER-I1) | `export_profile(profile, holder_names, confirm=False)` devuelve `(yaml_canónico, hallazgos)`; con hallazgos y sin `confirm` lanza `ExportNeedsConfirmation(hits)` (rutas y tipos, nunca valores). `scan_for_export` da solo los hallazgos para la pantalla previa | La descarga exige confirmación explícita (criterio 11) |
| Asistente: alcance | `ProfileAssistant` cubre tablas planas: `kind`, nombre, `file` (codificación, delimitador, comillas, hojas), `table` (fila de cabecera, `find`, sin cabecera, varias filas, orden, final), columnas por cabecera, `occurrence`, `header_starts_with`, índice, `const` o `join`, `formats`, `amount`/`units` (los cuatro modos), reglas de tipo, `ignore_rows`, `dedupe`, `skip_if_empty`, `fill_down`, `transfers`, opciones por `kind` y `match`. `metadata`, `blocks` y `sections` solo por YAML a mano (el perfil queda `unverified`) | Criterio 2 pide que un perfil equivalente a uno de los ejemplos se cree solo con el asistente; lo avanzado se amplía en la fase 5 con la interfaz |
| Asistente: validación por paso | Cada respuesta se valida con los modelos reales del perfil (misma ruta de error, sin valores); además comprueba contra el fichero que la cabecera existe y es única (`E_COLUMN_NOT_FOUND`, `E_COLUMN_AMBIGUOUS`) y el orden (`kind` → `table` → columnas; `AssistantOrderError`). `build()` valida el perfil completo con `ImportProfile.from_mapping` y devuelve perfil, YAML canónico y SHA-256 | La interfaz de la fase 5 solo encadena llamadas |
| Asistente: propuestas | `propose()` no decide: fila de cabecera (primera fila solo de texto seguida de una con número o fecha), tipo de dato por columna (dominante ≥ 70 %, para tolerar una fila de totales), campos candidatos (vocabulario genérico es/en + tipo de dato), formatos de fecha (cobertura mínima con los formatos candidatos y los lectores reales), separadores decimal y de miles (el primero de una lista de combinaciones con el que se leen **todas** las celdas de texto con número), negativos observados y pista de delimitador si un CSV quedó en una sola columna | Se reutilizan `read_date` y `read_number`: lo que se propone es lo que el importador sabrá leer |

## 2026-12-20 — Decisiones de la fase 3: modelo de perfiles y detector de datos personales

Ambigüedades de `IMPORT_PROFILES.md` resueltas por el lado conservador (`app/imports/profile.py`,
`personal.py`, `textnorm.py`). Ninguna cambia el esquema v1; si el arquitecto prefiere otra lectura, se
ajusta el validador sin migración.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| YAML canónico | Claves ordenadas, sin nulos, **con** los valores por defecto explícitos (`formats`, `file.sheets`, `table.end`, `header.rows`…); la forma corta `"Nombre"` de una columna se escribe `{header: Nombre}`; `metadata.label` completa `take: right`, `distance: 1`, `within_rows: 50`; `join` completa `separator: " "`. Los decimales (`amount_tolerance_pct`) se escriben como `0.5`/`1.0` | Dos perfiles equivalentes dan la misma huella (criterio 5 y prueba del asistente) |
| Cargador YAML | Además de anclas, alias, etiquetas, `<<` y claves duplicadas, rechaza `null`, marcas de tiempo, binarios y claves que no sean texto. La profundidad cuenta colecciones (la raíz es 1; 10 admitidas, la 11 se rechaza); los 2 000 escalares incluyen las claves. Todo fallo del cargador es `E_PROFILE_YAML` sin ruta y sin citar el fichero | Un `null` o una fecha YAML nunca tienen sentido en v1; los mensajes de PyYAML citan el origen |
| Textos | NFC al validar; se rechazan las categorías Unicode `Cc`, `Cf` (incluye bidi, BOM y ancho cero), `Cs`, `Co`, `Cn`, `Zl` y `Zp` | La exportación YAML es estable y la interfaz no muestra caracteres engañosos |
| Fechas | Cada formato debe llevar exactamente un día, un mes (`%m`, `%b` o `%B`) y un año (`%Y` o `%y`), sin directivas repetidas ni formatos duplicados en la lista | Evita fechas parciales o ambiguas |
| `match` | Un `match` vacío se rechaza; `match.headers` con `header: none` se rechaza; `match.cells` solo admite `equals`/`starts_with` | Un `match` vacío propondría el perfil para cualquier fichero (PER-S1) |
| Cabecera | `header: none` con `blocks` se rechaza (`header_offset` no tendría sentido); con `header: none` solo valen `index`, `const` y `join` de índices, también en `indicator.column` y `ignore_rows.column` | Sin cabecera no hay nombres que buscar |
| Localizadores | En `join` solo caben partes `header`/`header_starts_with`/`index` (ni `const` ni `join` anidados ni `extract`); `const` de divisa debe ser ISO en mayúsculas (3 letras) o `€`, `$`, `£`; `extract: isin` solo en `isin`; `occurrence` solo con `header`; `take: same` exige `starts_with` y no admite `distance` | Formas sin ambigüedad |
| Hojas | `sheets.index` ≤ 50; en `csv` solo `index: 1` o `all`; `name`/`name_starts_with` solo en `xls`/`xlsx` (en HTML solo `index` y `all`, § 5) | Coherente con los límites de § 18 |
| Importes | `amount.mode: by_type` en `cash` exige `types`; `types.otherwise: by_sign` es incompatible con `by_type`; sin `amount`, `transactions` exige `units` y `price` (nota 6 de § 9) y `cash` exige `amount` o `debit`+`credit`; `indicator.positive` y `negative` no pueden coincidir tras normalizar | El signo y el tipo no pueden venir de dos fuentes a la vez |
| Campos con origen | `dedupe`, `skip_if_empty`, `fill_down`, `ignore_rows.field` y `positions.cash_rows.field` admiten campos de `columns`, `metadata`, `blocks.capture` o `sections`; `fill_down` solo campos de texto o fecha; las listas no admiten repetidos; `dedupe` no puede estar vacío | «Mapeados» según § 17 |
| `sections` | El campo de sección no puede estar también en `columns`; en `cash` solo `account_ref` y `description`; en `prices` solo `isin` y `name` | Evita dos fuentes del mismo campo |
| `transfers` | Solo en `transactions` (§ 3), aunque `cash` admita traspasos de efectivo: en `cash` se emparejan con los valores por defecto de § 15 | Se sigue la tabla de § 3 literalmente |
| Tipo `split` | No forma parte de los tipos de `types` de v1 (la lista de § 12 son los once de `SPEC.md` 4.3 más `fee_refund` y `tax_refund`); añadirlo requeriría `schema: 2` | `split` lo especifica el arquitecto en la fase 3 y aún no hay clave de factor en el esquema |
| `schema` | Ausente: `E_PROFILE_VALUE`; no entero, booleano o mayor que 1: `E_SCHEMA_FUTURE`; menor que 1: `E_SCHEMA_MIGRATION` | PER-T3 |
| Detector de datos personales | IBAN: prefijo de país con su longitud exacta y módulo 97, con o sin espacios o guiones; NIF/NIE: letra de control; correo: `@` con parte local y dominio con punto; ≥ 8 dígitos seguidos no se cuentan si ya forman parte de un IBAN, NIF/NIE o correo; alias de titular: ≥ 3 caracteres, palabra completa, sin distinguir acentos. Un hallazgo por clave y tipo. El modo estricto añade teléfonos (≥ 9 dígitos con separadores, tipo `digits`) y una lista fija de nombres de pila muy comunes (tipo `holder_alias`) sin ampliar `PersonalDataHit.kind`. `scan_text` aplica lo mismo a texto libre (`meta.yaml`, muestras, comentarios YAML) | PER-I1, COM-I1; coste lineal |
| Rutas del detector | Las rutas se dan sobre la forma canónica: una columna escrita como `"Nombre"` se señala como `columns.<campo>.header` | La forma corta no existe tras validar |

## 2026-12-20 — Decisiones de la fase 3: lectores y sandbox

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Lectores: índice de hoja | `SheetSelector.index` es base 0 en `FileOptions` (el índice base 1 del perfil se convierte al construir `FileOptions`); sin coincidencia, `E_SHEET_NOT_FOUND` | El valor por defecto de `types.py` ya es `index=0` |
| Lectores: celdas | CSV: campo vacío → `None`, el resto texto; XLSX/XLS: celdas de error (`#N/A`) → `None`; fechas por formato numérico de fecha (fracción cero → `date`, si no `datetime` al segundo); un número con formato de fecha fuera de rango o solo hora queda como `Decimal`; números XLSX con exponente absurdo o `NaN`/`Inf` quedan como texto; las filas se recortan por la derecha | Sin `float`; el extractor decide qué es error |
| Lectores: fórmulas | Una sola advertencia `W_FORMULA_NOT_EVALUATED` por libro, tanto si hay valor guardado como si no (no se usa `W_FORMULA_NO_VALUE`) | Pedido de la tarea; XLS no expone fórmulas |
| Lectores: HTML | Cada `<table>` (también las anidadas, por orden de apertura) es una hoja `table_N`; `colspan` > máximo de columnas es `E_FILE_LIMIT`; `rowspan` se recorta a la última fila | Sin truncados silenciosos de columnas |
| Lectores: XLSX | `max_xml_elements` limita también el número de cadenas compartidas; una cadena compartida > 4 096 caracteres aborta aunque no se use | Evita agotar memoria con 100 MiB de `<si>` |
| Sandbox: entorno | El filtrado (nombres con TOKEN, KEY, SECRET, PASSWORD, PASSWD, CREDENTIAL o SUPERVISOR) se hace en el padre alrededor de `Process.start()`, con un cerrojo, porque `spawn` hereda `os.environ`; el hijo lo repite | Único modo con `multiprocessing` de que el hijo no reciba el secreto |
| Sandbox: macOS | `RLIMIT_AS` no se aplica en macOS (el SO no lo respeta y un valor bajo puede romper el intérprete); `RLIMIT_CPU` y el temporizador de pared sí; en Linux (imagen y add-on) se aplican los tres | Limitación del SO; la CI y la producción son Linux |
| Sandbox: exclusión | Un solo lector por instalación mediante `flock` en `<data>/reader.lock` (fuera de `tmp/`, para que `tmp/` quede vacío); espera hasta 30 s y después `E_READER_BUSY` | Vale entre hilos y entre procesos |
| Sandbox: resultado | JSON con `Decimal`/`date`/`datetime` etiquetados (`["D", ...]`, `["d", ...]`, `["t", ...]`), reconstruido y validado en el padre; cualquier forma inesperada es `ReaderKilled`; tope de 256 MiB | `pickle` prohibido; el hijo no es de fiar |
| Sandbox: gancho de pruebas | `ReaderSandbox(reader_factory=<función>)` recibe una **función de módulo** (no un nombre): `spawn` la serializa por referencia y el hijo la usa; el código de `app/` no resuelve nombres ni importa módulos (la regla `caudal.no-dynamic-provider` no se relaja) y ninguna entrada, ajuste ni petición puede elegirla; producción nunca la pasa | Probar cuelgues, memoria y entorno sin código de producción específico ni carga dinámica |
| Ficheros temporales | `TmpFiles` (`app/imports/tmpfiles.py`): token `secrets.token_hex(16)`, `0600`, límite durante la escritura, SHA-256, `scoped`/`managed` que borran siempre y `purge` para el barrido de arranque | Criterio 12 |

## 2026-12-20 — Decisiones de la fase 3: extracción e interpretación

Módulos puros (`extract.py`, `parse.py`, `batch.py`, `values.py`, `cells.py` en `app/imports/`),
sin base de datos ni red. Ninguna cambia el esquema v1.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Errores de fichero y de fila | Los de fichero (`E_HEADER_NOT_FOUND`, `E_COLUMN_NOT_FOUND`, `E_COLUMN_AMBIGUOUS`, `E_METADATA_NOT_FOUND`, `E_FILE_LIMIT` por más de 500 bloques) se lanzan como `ImportError_` con detalle `sheet N: ruta.de.la.clave`, al consumir el iterador (es perezoso). Los de fila son `RowIssue` (código, hoja, fila, campo) y nunca llevan el contenido | Criterio 4 y SUB-I*: los mensajes no citan celdas |
| Referencias | `SourceRef.sheet` y `.row` son la posición base 1 de la hoja en el libro extraído y la fila física base 1 | Mensajes «hoja 2, fila 17» como en el perfil |
| Selección de hojas | La hace el lector con `file_options(profile)` (índice del perfil base 1 → `SheetSelector.index` base 0). El extractor recorre todas las hojas del libro; si recibe un libro de varias hojas y el perfil no pide `all`, aplica `select_profile_sheets` (idempotente) | Un único punto de verdad y tests sin lector |
| Recuentos | `extract(wb, profile, stats)` rellena `ExtractStats` (`ignored`, `skipped`, `sections`, `blocks`, `records`) | `extract` devuelve solo registros; la vista previa necesita los recuentos de § 13 |
| Valores vacíos | Una celda en blanco o igual a `empty_values` es `None` en el registro, también para `skip_if_empty`, `fill_down` y `ignore_rows` (`empty: true`) | El ejemplo 21.6 salta las filas con `-` |
| Orden de § 13 | fin de tabla → filas de sección → `ignore_rows` → `fill_down` → `skip_if_empty`. Las filas saltadas por `skip_if_empty` alimentan antes a `fill_down`; las ignoradas no. `fill_down` y la sección se reinician en cada hoja y cada bloque | «fila de datos anterior del mismo bloque y hoja» |
| Fin de tabla con bloques | `end.before`, `end.at` y `skip_footer_rows` se aplican **por bloque**, y un bloque termina en el siguiente inicio. Las filas finales vacías se recortan antes de `skip_footer_rows` solo si no hay `end.before` | En 21.4 la fila de totales sigue al último bloque; por bloque sirve también a los subtotales |
| Campos extra del registro | `amount_indicator` y `units_indicator` (celda de `*.indicator.column`) y `cash_row: True` (fila que cumple `positions.cash_rows`) | La columna del indicador no es un campo canónico y `cash_rows` admite `column:` |
| `extract: isin` y `strip_*` | Se aplican en el extractor: el campo trae el ISIN válido encontrado (o `None`, sin error: p. ej. la fila de caja) o el texto sin prefijo ni sufijo. El ISIN se busca como 12 caracteres delimitados por no alfanuméricos | Función fija del código |
| Sección y metadatos | El valor de sección va a `fields` (prevalece sobre `metadata`); la captura de bloque va a `metadata` y pisa al metadato de hoja del mismo campo. Con `take: same` se quita la etiqueta comparando normalizado | Lo más específico gana |
| Tipos desconocidos | `E_UNKNOWN_TYPE` es un `TypeIssue` (subclase de `RowIssue`) con el texto en `text` (`repr=False`); `unknown_type_texts()` los junta para la vista previa. Un texto de tipo vacío con `otherwise: error` da `E_REQUIRED` | El texto solo llega a la pantalla; nada se registra |
| Filas `ignore` por `types` | `RowParser.parse` puede devolver `ParsedIgnored` (ref, cuenta, fecha, importe y saldo en `cash`) además de las cuatro filas y `RowIssue`. El importe y el saldo se guardan para la comprobación de saldos | § 16: las filas `ignore` mueven el saldo del extracto |
| Avisos | `RowParser.parse_row` devuelve `ParseOutcome(row, warnings)` (`W_FIELD_IGNORED`, `W_AMOUNT_COMPUTED`, `W_TEXT_TRUNCATED`, `W_BIDI_CHARS`); `parse` devuelve solo la fila | `ParsedMovement` no tiene lugar para avisos |
| Texto | NFC, saltos de línea → espacio (en vez de eliminarlos, para no unir palabras), resto de controles C0/C1 eliminados salvo tabulador, bidi conservados y avisados, IBAN → `…` + 4 últimos (descripción y contraparte), recorte a 200/120/100/120 (nombre) con aviso; `ticker` y `other_code` de más de 20 caracteres dan `E_RANGE` (no se recortan: son identidad) | § 9; los CHECK de `movement` |
| Divisa | Tres letras ASCII o `€ $ £`; no hay aún lista cerrada ISO 4217 en código, así que `E_CURRENCY` solo detecta la forma. Sin divisa en el fichero, `currency = ""` (el importador usa la de la cuenta). `price_currency` se valida pero no se guarda | `ParsedMovement` no tiene `price_currency`; la lista cerrada de 4.1 está pendiente |
| Importes | `debit`/`credit` negativos dan `E_SIGN` (§ 11 los define como valores absolutos). `fee`, `tax` y `amount_base` se guardan en valor absoluto; `amount_base` toma el signo de `amount`. Un traspaso de valores guarda `amount = 0` y `price` (o `|importe| / |unidades|` a 8 decimales) | § 9 notas 6; evita doble signo |
| Signos por tipo | `E_ZERO_AMOUNT` si un tipo que exige signo trae 0; `fee`/`tax` con signo explícito: negativo = cargo, positivo = devolución, y con unidades `amount ≤ 0`; `adjustment` exige `description` y modo con signo | SPEC 4.3 |
| Fechas | Analizador propio (sin `strptime`): `%d %m %H %M %S` de 1–2 dígitos (2 si van pegados a otra directiva), `%Y` 4, `%y` 2, `%b`/`%B` de tablas es/en (admite `sept`), espacios y NBSP colapsados. Rango 1900-01-01 a hoy + 1 año; `date`/`as_of` hasta hoy + 7 días; en `prices` hasta hoy. «Hoy» lo da el constructor de `RowParser(today=)` | § 10 y SPEC 4.1 |
| Clave de duplicados | `dedupe_key` de la fila es una **huella** (SHA-256 del JSON canónico `[kind, *valores]`, valores normalizados: fechas ISO, números a su escala, texto § 2, `type` ya resuelto, `amount` y `units` con su signo final). La clave final es `final_dedupe_key(kind, account_id, huella, ordinal)`; `finalize_dedupe` asigna el ordinal y emite `W_DEDUPE_ORDINAL`. Por defecto: `external_id` si está mapeado y la fila lo trae; si no, los campos por defecto de § 14 | La cuenta destino y el ordinal solo los conoce el importador |
| Comprobación de saldos | Por (hoja, cuenta), en orden cronológico (`descending` invierte cada hoja), igualdad exacta `saldo anterior + importe = saldo`; la fila errónea rompe la cadena (no hay cascada); sin `table.order` conocido, `W_BALANCE_CHECK_SKIPPED` | § 16 |
| Saldo inicial | `opening_adjustments`: una propuesta por cuenta, de la fila cronológicamente primera (fecha mínima), con fecha del día anterior, importe `saldo − importe` y descripción «saldo inicial»; nada si falta saldo o el importe sería 0. El importador la descarta (`W_OPENING_SKIPPED`) si la cuenta ya tiene cualquier movimiento (revisión de la fase 3) | SPEC 4.3 |
| Emparejamiento | `propose_transfer_pairs`: por `amount` (valor de mercado `|unidades| × precio` con tolerancia en valores; **igualdad exacta** en traspasos de efectivo) o `transfer_ref`; entrada entre la fecha de la salida y `max_days` después; solo se propone si cada pata es la única candidata de la otra, si no ambas van a `ambiguous`. No mezcla valores con efectivo. Se emparejan también los `ParsedCashLine` | § 15 «varios candidatos: no se propone ninguna» |
| Precios del fichero | `resolve_price_duplicates`: mismo instrumento y fecha con igual precio → duplicado; distinto → `E_PRICE_CONFLICT` en todas las filas | § 16 |
| Rendimiento | 10 000 filas CSV (lectura + extracción + interpretación) en ≈ 0,4 s en el portátil de desarrollo | Criterio 7 (< 5 s) |

## 2026-12-20 — Fase 3

Interpretaciones y diseño tomados al implementar la fase 3. Varios agentes añaden filas a esta
tabla.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Desdoblamientos: cómo se guarda la proporción (criterio 17, decisión 8) | Dos columnas `movement.split_from` y `movement.split_to`, `INTEGER` de 1 a 1 000 000, distintas y no nulas si y solo si `type = 'split'` (migración `0003`). 1:10 (desdoblamiento) = 1 → 10; 10:1 (contrasplit) = 10 → 1. El `split` no lleva `units`, `price`, caja, `fee`, `tax`, `cost_override` ni pareja; `amount` = 0 | Descartadas: `units` = nuevas − antiguas (depende del saldo previo, que cambia al corregir movimientos anteriores, y no dice nada por lote); un factor decimal de escala 8 (`split_factor` o reutilizar `price`) no representa 1/3 ni 2/3 y un contrasplit 3:1 de 300 u daría 99,99999999 u; reutilizar `price` además rompe su CHECK > 0 como precio y el precio implícito (5.3). Dos enteros representan exactamente cualquier proporción y los CHECK de SQL la validan |
| Desdoblamientos: redondeo de las unidades por lote | Redondeo **acumulado**: lote k = `q(C_k × b / a, 8) − q(C_{k−1} × b / a, 8)`, con C_k las unidades acumuladas en orden FIFO (SPEC 5.4) | Σ unidades = `q(U × b / a, 8)` exactamente, como pide el criterio; a diferencia de «el último lote absorbe la diferencia», ningún lote puede quedar negativo (con muchos lotes y un contrasplit grande el último podría tener menos unidades que el error acumulado). Con un factor entero el resultado es exacto lote a lote |
| Desdoblamientos: orden dentro del día | `split` es el **primer** tipo del día (antes de `contribution`) | El desdoblamiento tiene efecto a la apertura de su fecha ex: las compras y ventas de ese día ya vienen en unidades nuevas en los extractos |
| Desdoblamientos: precio | Los precios se guardan sin ajustar; al valorar el día d con un precio de fecha d' < d, se multiplica por `a / b` de cada `split` del instrumento con fecha en (d', d] (una vez por instrumento y fecha aunque lo registren varias cuentas) | El valor no salta el día del desdoblamiento aunque falte el precio de ese día (fondos con valor liquidativo con retraso, festivos); así el `split` no altera TWR, XIRR ni valor |
| Desdoblamientos: errores | Posición sin unidades: `E_SPLIT_NO_UNITS`; proporción o forma no válidas que lleguen al motor: `E_SPLIT_INVALID`. Ambos detienen el cálculo de (cuenta, instrumento) como `E_NEGATIVE_UNITS` | Un desdoblamiento sin unidades indica un movimiento que falta o una cuenta equivocada; seguir callado escondería el error |
| Migración `0003` y `transfer_peer_id` | Reconstruir `movement` con `batch_alter_table` y `PRAGMA foreign_keys=ON` (no se puede desactivar dentro de la transacción de Alembic) borraba las parejas de traspasos: el `DROP TABLE` implícito dispara el `ON DELETE SET NULL` autorreferente sobre la copia. La migración lee las parejas antes y las reescribe después, conserva `AUTOINCREMENT` (`table_kwargs`) y el máximo de `sqlite_sequence`. Test con datos en `tests/db/test_migrations.py` | Cualquier migración futura que reconstruya una tabla referenciada por otra con `ON DELETE SET NULL` o `CASCADE` debe hacer lo mismo |

## 2026-12-20 — Evaluación de proveedores de fondos (SPEC 7.3, criterio 0 de la fase 2)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Proveedor de fondos adoptado | **`eodhd`**, con la clave del usuario, como fuente principal por defecto de los fondos (`provider_priority_default`: `fund: [eodhd, yahoo]`). Medido por el mantenedor con la muestra pública de 60 ISIN (`docs/providers/funds_sample_60.csv`): pidiendo `ISIN.EUFUND`, 100 % resueltos, 98 % con precio en uno de los dos últimos días hábiles y 100 % con un año de histórico; con búsqueda (como al dar de alta una fuente), 97 %, 95 % y 97 %; sin errores. El mantenedor confirmó que ningún ISIN de la muestra es de sus fondos | Supera el umbral del 80 % de 7.3; es la única fuente candidata cuyas condiciones permiten el uso automatizado privado |
| Plan gratuito | Funciona, con límites que la interfaz explicará: 20 llamadas al día (compartidas con cualquier otro programa que use la misma clave; se fija con `provider_daily_budget`) y un año de histórico; lo anterior se carga con el CSV de precios | Primera medida con el plan gratuito: cortada por cuota tras 6 ISIN, 83 % resueltos |
| Yahoo para fondos | Disponible como fuente no oficial, desactivada y con «entiendo», que el administrador puede poner como principal o respaldo; con opción «solo a mano» | Petición del mantenedor; sus condiciones prohíben el acceso automatizado (ver `docs/providers/README.md`) |
| Estabilidad de 14 días | Pendiente: 7.3 pide 14 ejecuciones diarias seguidas. Se puede medir con el plan gratuito (`--direct --limit 15`, antes de abrir otro programa que use la clave) | El plan de pago es temporal |

## 2026-12-20 — Implementación de la fase 2 (orquestador, agentes `backend`, `apoyo` y `seguridad`)

Interpretaciones de SPEC 7 tomadas al implementar los proveedores de precios. Ninguna cambia el
objetivo del producto.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Proveedores registrados | `ecb` (tipos de cambio, oficial, activo por defecto), `yahoo` (fondos, ETF, ETC y acciones; no oficial; desactivado; exige «entiendo») y `eodhd` (fondos, ETF, ETC y acciones; API oficial con la clave del usuario; desactivado). Yahoo admite fondos a petición del mantenedor (2026-12-20), como principal o respaldo que elige el administrador | SPEC 7.2; evaluación de 7.3 en la sección anterior y en `docs/providers/README.md` |
| Una petición por instrumento, proveedor y día | Columna nueva `instrument_price_source.last_attempt_on` y tabla `provider_usage (provider, on_date, requests)` para el presupuesto diario (migración `0002`); la reserva se confirma antes de enviar la petición | Criterio 1d debe valer también entre reinicios; `provider_usage` es telemetría (ids y recuentos), no se audita |
| Interruptor global | Clave nueva `prices_auto` en `setting` (por defecto `true`; con solo `ecb` activo no se envía nada salvo tipos de cambio si hay otra divisa) | SPEC 7.1 pide un interruptor global y la lista cerrada de claves no tenía ninguna |
| Redirecciones | Nunca se siguen, ni dentro de la lista blanca: una respuesta 3xx es un fallo del proveedor (`E_PROVIDER_REDIRECT`) | Más simple y más estricto que «no seguir fuera de la lista» |
| `User-Agent` | `Mozilla/5.0`, sin nombre ni versión de Caudal | «Genérico sin versión» (SPEC 7.1): no identifica la aplicación |
| Respuesta con un precio no válido | Se rechaza la respuesta entera (ninguna fecha se guarda) y cuenta como fallo de la fuente | THREAT_MODEL PRE-T3: una respuesta manipulada no aporta precios «aproximados» |
| Números de los proveedores | JSON con `Decimal` exacto; sin exponentes, `NaN` ni `Infinity`; precios a escala 8. Yahoo publica valores `float32` con ruido binario (62,664100646972656): se recupera el decimal más corto que da el mismo `float32` (62,6641) | Exactitud sin `float` en el cálculo; la conversión solo vive en `app/prices/validate.py` |
| Divisa al confirmar una fuente | Solo se confirma un símbolo devuelto por `resolve_source` para ese instrumento y proveedor en la última hora (`E_SOURCE_NOT_RESOLVED`) y con la divisa del instrumento (`E_SOURCE_CURRENCY`). Un candidato sin divisa solo vale si el proveedor comprueba la divisa de cada cotización (`checks_currency`: Yahoo sí; EODHD no, porque su endpoint de cierres no la repite) | Sin esto, una serie en USD podía guardarse como EUR (revisión independiente H1; PRE-T4) |
| Revisión > 25 % | Cada precio nuevo se compara con el último precio aceptado anterior (o, sin él, con el último precio de un fichero de posiciones); los siguientes del mismo salto también quedan en `needs_review` hasta aceptarlos. La primera descarga de una fuente nueva se compara además con el precio aceptado de otra fuente más cercano (antes o después); si se desvía, todo su histórico queda en revisión. `accept_review(..., through=)` acepta de una vez un tramo de días | Un cambio de nivel manipulado no puede colarse tras un único día marcado, ni una fuente nueva cuyo histórico empieza antes de cualquier precio conocido (revisión de seguridad M4) |
| Fecha de los cierres de Yahoo | La marca de tiempo se pasa a fecha con el `gmtoffset` del mercado | Evita desplazar un día los cierres europeos |
| Respaldo | Solo con fuentes de prioridad > 1 añadidas por un administrador; solo rellena fechas que faltan (`fill_only`). Si la principal respondió, los días posteriores a su última cotización no son huecos todavía (el valor liquidativo llega al día siguiente); si falló, sí (cambiado en la 1.1.2). Un día que el respaldo ya no tenía al consultarlo (un festivo) no se le vuelve a pedir | Criterio 1c, D-19 y PRE-D2: evita consultar el respaldo casi a diario (revisión independiente M4) |
| Cuota del proveedor | Una respuesta 402 o 429 es `E_PROVIDER_QUOTA`: no se envía nada más a ese proveedor hasta el día siguiente. El presupuesto diario es el del código o uno menor que fija el administrador (`provider_daily_budget`, para planes gratuitos con la clave compartida con otro programa). `resolve` reserva todas las peticiones que puede enviar (Yahoo, 4) y los reintentos se cargan al presupuesto | Criterio 1d con planes pequeños (EODHD gratuito: 20 llamadas al día) |
| Proveedor solo a mano | Clave `providers_manual_only`: la tarea diaria no consulta esos proveedores; solo el botón «Actualizar ahora» (una vez cada 5 minutos, sin solaparse con la tarea) | Petición del mantenedor (2026-12-20) para usar Yahoo con muchas menos peticiones; no cambia lo que dicen sus condiciones |
| Recarga de histórico | Cambiar el símbolo de una fuente borra los precios de ese proveedor para el instrumento: el símbolo nuevo es una fuente nueva, se descarga desde el primer movimiento y pasa la comprobación de fuente nueva. Columna `instrument_price_source.reload_from`: la fija la reversión de un CSV de precios (desde la primera fecha borrada, y permite una petición ese mismo día); se vacía tras una descarga correcta. Crear y confirmar una fuente va en una sola transacción | Revertir un CSV ya no deja huecos permanentes; un símbolo erróneo no cambia la valoración sin revisión (revisión independiente M5 y L7; segunda revisión de seguridad N1 y N3) |
| Autor en la auditoría | Las operaciones de precios y ajustes ejecutan sus cambios con `acting_as(actor)`: el autor en `audit_log` es el administrador, no `system` | LCE-R1 (revisión independiente M1) |
| Prioridad de una fuente | Si no se indica, es la posición del proveedor en `provider_priority_default` para el tipo de instrumento, o la primera libre; una prioridad ocupada da `E_PRIORITY_TAKEN` | SPEC 7.2 (revisión independiente M7) |
| Fecha de «hoy» | La de la zona horaria configurada, también para «una petición al día», el presupuesto y «sin precios futuros» | Coherencia con la tarea diaria (revisión independiente L2) |
| A+R al dar de alta una clave | `FileProviderKeyStore.set` exige un actor `admin`; la reautenticación (A+R) la aplica la capa de API en la fase 5, que es la que tiene sesiones | La fase 2 no tiene rutas HTTP |
| Arranque sin red | No hay aplicación web hasta la fase 5: el criterio 5 se comprueba con la tarea diaria y el planificador sin red (no fallan ni lanzan peticiones al arrancar) y con el aviso `STALE_PRICE` del motor | El aviso en pantalla llega con la interfaz |
| CSV de precios de formato fijo | Importador propio (`app/prices/price_csv.py`) con vista previa, confirmación, descarte y reversión sobre `import_batch`/`import_row`; un ISIN con forma válida y dígito de control erróneo es error de fila, no un ticker; fechas de 1900-01-01 a hoy (`E_DATE_RANGE`); un ticker compartido por dos instrumentos es `E_INSTRUMENT_AMBIGUOUS` | SPEC 7.4 y 4.1; el importador general por perfiles llega en la fase 3 |
| Prueba de cobertura | `scripts/eval_fund_providers.py` usa los proveedores y el `GuardedHttpClient` de la aplicación e imprime solo porcentajes; la clave se lee de `CAUDAL_<PROVEEDOR>_KEY`; se detiene ante `E_PROVIDER_QUOTA` o `E_PROVIDER_AUTH` e indica cuántos ISIN probó del total | El mantenedor puede repetirla con sus ISIN e informar solo del porcentaje (SPEC 7.3) |
| Límites conocidos | El orden por valor de la tarea diaria usa unidades × precio en la divisa del instrumento, sin convertir a la base (solo decide el orden ante un presupuesto agotado). Yahoo publica en peniques (`GBp`) los valores de Londres: se rechazan por divisa y no tienen precio desde Yahoo | Revisión independiente L1 y L9; se revisarán si el mantenedor los necesita |

## 2026-12-20 — Implementación de la fase 1 (orquestador, agentes `calculo-financiero`, `backend` y `apoyo`)

Interpretaciones de SPEC tomadas al implementar la fase 1. Ninguna cambia el objetivo del
producto. El mantenedor confirmó el 2026-12-20 las tres que se le consultaron.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Tipo de cambio ausente (**confirmada por el mantenedor, 2026-12-20**) | Si falta un tipo de cambio en una fecha necesaria, el cálculo lanza `FxMissing` (`E_FX_MISSING` con la fecha) y no calcula nada. El mantenedor añade que **debe poder introducirse a mano** el tipo que falta: `fx_rate.source = 'manual'` ya existe en el esquema; el alta manual (API e interfaz) entra con la fase 5 y la pantalla indicará qué tipo falta para darlo de alta. Descartado: marcar la bolsa como «no calculable» | SPEC no lo define; fallar claro evita cifras falsas. En la demo (solo EUR) no ocurre; el BCE cubre las divisas habituales desde la fase 2 |
| Comisión o interés sin instrumento en una cuenta con cuenta de liquidación (**confirmada por el mantenedor, 2026-12-20**) | Se imputa a la caja de la cuenta de liquidación (lectura literal de 4.3 y 5.2), así que la rentabilidad de la cuenta de valores no la ve | Alternativa: imputarla a R_a de la cuenta de valores |
| TWR anualizado con TWR = −100 % (**confirmada por el mantenedor, 2026-12-20**) | El motor devuelve `twr_annualized = None` si 1 + TWR ≤ 0; la fórmula literal de 5.5 daría −100 %. Caso límite (p. ej. un cargo externo en una cuenta vacía da r_d = −1); la demo no lo contiene | Una potencia de base 0 o negativa no tiene sentido como tasa anual |
| `E_NEGATIVE_UNITS` | La posición se congela desde el movimiento erróneo, se marca `unreliable` (bit 32 de `flags`, añadido a los de 4.2) y ni ese movimiento ni los posteriores de esa posición tienen efecto en caja; el resto del libro se sigue calculando | Evita contar dos veces el importe de una venta imposible |
| Emparejamiento | Un par solo es válido si ambos movimientos se apuntan mutuamente, son de tipos opuestos y de la misma clase de bolsa, la entrada no es anterior a la salida y los signos son correctos; si no, ambos se tratan como no emparejados con aviso | Datos incoherentes no deben mover coste en silencio |
| Traspasos el mismo día | El `transfer_in` emparejado espera a su `transfer_out` aunque el orden de 4.3 ponga la entrada antes | El orden de 4.3 es para la caja; los lotes necesitan la salida primero |
| Valor de traspaso sin precio | Si no hay precio de ningún tipo, m = 0 y la posición origen, la destino y el valor en tránsito llevan `unpriced` | Que no desaparezca valor sin aviso |
| Precio implícito | `|amount| / |units|` del último movimiento con unidades (comisiones incluidas, como dice 5.3); si el importe es 0, `price`; si no, `cost_override / units` | 5.3 |
| `amount_base` calculado | Se cuantiza a 4 decimales, como la columna; `fee`, `tax` y bruto se convierten con la proporción `amount_base / amount` del movimiento | Lotes a la escala de importes |
| Avisos de antigüedad | `stale_price`: más de `stale_price_days` días de lunes a viernes, sin festivos; `stale_fx`: más de 7 días naturales | 5.3 y 4.2 |
| Ámbito titular | `holdings()` y `realized()` escalan unidades e importes por `share_pct / 100`, para que sumen lo mismo que el resumen | Coherencia entre pantallas |
| `DeclaredLine.cost` | Campo añadido a 8.4 para la carga inicial (6.3) | 6.3 necesita el coste declarado |
| Caché | Las filas empiezan en la primera actividad de la cuenta; falta de fila = 0; los flujos dentro de la misma cuenta no se guardan. La igualdad caché = al vuelo se prueba con tolerancia 10⁻²⁰ (mismo resultado salvo el orden de las sumas a 34 dígitos) | 5.9 |
| Auditoría | Un escuchador de la sesión escribe una fila por objeto insertado, modificado o borrado, con solo nombres de columnas en `detail`. No cubren filas sueltas: los borrados en cascada (se audita el padre), las sentencias masivas (solo cachés) ni los cambios que solo tocan columnas de telemetría (`last_seen_at`, `failed_logins`…; en la fase 5 `login.fail` se escribe explícito). Excluidas: `import_row`, `user_session`, `audit_log` y las cachés | LCE-R1 sin una fila por petición |
| `load(until, account_ids)` | Carga también las cuentas enlazadas (liquidación, `cash_account_id`, parejas de traspaso) | Los lotes y la caja de un ámbito parcial serían erróneos sin ellas |
| Ruta del libro y del oráculo | Se escriben en `--out` del generador (`ledger/` y `expected/`, por defecto bajo `demo/output/`, sin versionar), no en `demo/ledger/` literal | `.gitignore` y THREAT_MODEL REP-I2: los ficheros de la demo se regeneran |
| Oráculo independiente | `demo/reference.py`, solo biblioteca estándar, sin importar `app/`; XIRR por bisección (el motor usa Newton y bisección) | Criterio 4 de la fase 1 |
| Decisión 23 | El XML de Portfolio Performance de la demo se genera al empezar la fase 3, con el importador (M-4) | Corrige el texto que decía «fase 1» |

## 2026-12-20 — Segunda ronda de respuestas del mantenedor (cierre de SPEC § 14)

Origen: respuestas del mantenedor transmitidas por el orquestador el 2026-12-20. Las filas M-10 a
M-14 están **aprobadas por el mantenedor**; las filas «por defecto» recogen las decisiones que el
mantenedor no comentó: **aceptada la recomendación por defecto** (el mantenedor indicó seguir
las recomendaciones si no decía otra cosa). Con esto no queda ninguna decisión abierta en SPEC
§ 14.

| # | Tema | Decisión | Motivo | Sustituye |
| --- | --- | --- | --- | --- |
| M-10 | Administradores en HA (SPEC 14.25, THREAT_MODEL D-15) | «Listar los usuarios, y el administrador asigna roles a cada uno de ellos. En el arranque inicial se tendrá que indicar quién o quiénes son los administradores.» Diseño (SPEC 9.1): administradores iniciales en la opción del add-on `admins` (nombres de usuario de HA, ligados al id en el primer acceso, no degradables desde Caudal); fila `ha_user` como `guest` en el primer acceso de cada usuario (un usuario de HA que nunca ha abierto Caudal no aparece); un `admin` asigna `admin`, `viewer` o `guest` a cada uno, incluido promover a `admin`; siempre ≥ 1 `admin`; nadie cambia su propio nivel. Con la opción `admins` vacía, nadie es `admin` y todos ven la portada con un aviso fijo de configurarla | Sin permisos nuevos para el add-on y con un paso explícito de un administrador de HA | Las opciones de reclamación por token y de consulta de la API de HA (`/claim-admin`, `ha_claim_token_*`, `ha_is_admin`, `homeassistant_api: true`), eliminadas |
| M-11 | Lo que sale por la red (SPEC 14.32, 7.1) | A los proveedores se envían el ISIN o el ticker, el identificador del instrumento en el proveedor y, si el proveedor lo exige, la clave de API del usuario; nada más (ni posiciones, ni importes, ni datos personales). `CLAUDE.md` lo actualiza el orquestador | Algunos proveedores necesitan su identificador y una clave | «Solo se envía el ISIN o el ticker» |
| M-12 | Origen de los perfiles | `CLAUDE.md` se matiza para incluir el catálogo comunitario (lo edita el orquestador): un perfil lo crea el usuario con el asistente o lo añade desde el catálogo | Coherencia con D-09 | «Cada perfil lo crea el usuario desde la interfaz» |
| M-13 | HTTP en la LAN (SPEC 14.31, THREAT_MODEL D-14) | Sin modo HTTP en la LAN **y sin alternativa**: `off` = solo loopback; en red, `proxy`, `cert` o `self-signed` | Cookies `Secure` y contraseña nunca en claro | La alternativa `CAUDAL_INSECURE_HTTP` (D-14 b), descartada |
| M-14 | Perfiles reales del mantenedor | **No se admiten en el repositorio** (nada derivado de `private/`), aunque el catálogo comunitario acepte perfiles de otros contribuidores; los agentes no escriben perfiles comunitarios | Privacidad del mantenedor | — |
| 8 | Desdoblamientos | Por defecto: tipo `split` en la migración de la fase 3 (criterio 17); el resto, `adjustment` | — | — |
| 9 | Traspasos n:m | Por defecto: 1:1 en la 1.0 | — | — |
| 11 | Sensores activos al activar MQTT | Por defecto: solo los agregados del hogar; por titular y de ahorro, uno a uno | — | — |
| 12 | Equipo de referencia | Por defecto: el de SPEC 12; aarch64 hasta el doble de tiempo | — | — |
| 13 | Tolerancias | Por defecto: caja 0,01; participaciones 0,001; valor 1,00 informativo | — | — |
| 14 | FIFO | Por defecto: por cuenta en la 1.0 | — | — |
| 15 | Validación con formatos reales | Por defecto: procedimiento aceptado; queda como **tarea** de la fase 3 («cabe» / «no cabe: falta X», sin detalles) | — | — |
| 16 | Hora de la tarea diaria | Por defecto: 22:30 y recarga de 5 días hábiles | — | — |
| 17 | Retención | Por defecto: 730 días de auditoría, 24 h de vistas previas | — | — |
| 18 | Planes de pensiones | Por defecto: `other_code` o alias; precio manual o del fichero | — | — |
| 22 | Pepper de contraseñas | Por defecto: `pepper.key` en `/data`, no rotable | — | — |
| 23 | Cambios de la revisión de la fase 0 | Por defecto: aceptados (sección «Cambios tras la revisión de la fase 0») | — | — |
| 24 | Presupuestos | Por defecto: fuera de la 1.0 | — | — |
| 26 | Portada de `guest` | Por defecto: la mínima de SPEC 9.1 (WEB-I4) | — | — |
| 27 | Movimientos internos sin pareja | Por defecto: categoría `internal`, sin detector automático | — | — |
| 28 | Tarjetas de crédito | Por defecto: `account.type = 'credit_card'`, ya en SPEC 4.2 y criterio 10 de la fase 4b; préstamos fuera de la 1.0 | — | — |
| 29 | Rentabilidad supuesta | Por defecto: 3,00 % anual, siempre junto a la serie con 0 % | — | — |
| 30 | Licencia del catálogo | Por defecto: AGPL-3.0 con DCO | — | — |

Las propuestas del arquitecto de las secciones siguientes marcadas «propuesta, pendiente de
aprobación» quedan **aceptadas por defecto** por la misma indicación del mantenedor, en su
versión alineada con THREAT_MODEL.

## 2026-12-20 — Respuestas del mantenedor a las decisiones abiertas

Origen: respuestas del mantenedor a SPEC § 14 y THREAT_MODEL § 8.1, transmitidas por el
orquestador el 2026-12-20. Estado de todas las filas de esta tabla: **aprobada por el
mantenedor**. Sustituyen a lo que se decía antes sobre el mismo tema (se indica en «Sustituye»).
Detalle en `docs/SPEC.md` (secciones citadas) y `docs/IMPORT_PROFILES.md`.

| # | Tema | Decisión | Motivo | Sustituye |
| --- | --- | --- | --- | --- |
| M-1 | Alcance | Patrimonio y, además, en la 1.0, control de ingresos y gastos con estadísticas mensuales de capacidad de ahorro y su relación con el crecimiento del patrimonio (SPEC 5.10, fase 4b). Presupuestos por categoría: fuera de la 1.0 (SPEC 14.24, por defecto) | El usuario quiere saber en qué y cómo gasta y cómo aumentar su patrimonio con el ahorro mensual | SPEC 14.1 («solo patrimonio») |
| M-2 | Precios de fondos | Precio manual, CSV o del fichero de posiciones, **y además** obtención automática diaria para fondos (ISIN), ETF, ETC y acciones con varios proveedores enchufables (SPEC 7.2). La elección concreta de proveedores de fondos es tarea de la fase 2 (SPEC 7.3) | Seguir las carteras sin introducir precios a mano | SPEC 14.2 («ningún proveedor de fondos en la 1.0») |
| M-3 | Fuente no oficial de ETF y acciones | Sí, desactivada por defecto y con aviso | Coincide con D-08 | — |
| M-4 | Portfolio Performance | Importador **opcional** (fase 3); la carga inicial normal es desde extractos, posiciones y precios automáticos (SPEC 6.3); los criterios de cálculo no dependen de Portfolio Performance | No todo el mundo lo usa | SPEC 14.4 y el criterio 1.4 anterior |
| M-5 | Divisas, titularidad, traspasos | Una divisa base con los tipos del BCE; titularidad fija; traspasos 1:1 | Aprobado como estaba | — |
| M-6 | Niveles de acceso | Tres niveles: `admin`, `viewer` y `guest` (solo portada, sin datos de cuentas y carteras), en ambos modos. En HA, cualquier usuario de HA accede, con los mismos usuarios de HA; los administradores de HA son administradores de Caudal y a los demás les asigna nivel un administrador (por defecto, `guest`). `panel_admin: false` | Que todos los usuarios de HA puedan entrar, pero no todos con el mismo nivel | Roles `admin`/`viewer` y «en Ingress todo usuario admitido es `admin`»; `setting.ha_allowed_user_ids` |
| M-7 | MQTT | Solo en el add-on y desactivado por defecto | Aprobado como estaba (D-05) | — |
| M-8 | Perfil de precios | `kind: prices` entra en el esquema v1; el CSV de precios de formato fijo se mantiene como formato nativo | Importar históricos de precios de cualquier formato tabular | SPEC 14.19 |
| M-9 | Restauración | Fuera de la 1.0; se restaura copiando `/data` | Aprobado como estaba | — |
| D-01 | Cifrado de la base de datos | Sin cifrado en la aplicación; lo cubre el cifrado de disco | Aprobado | — |
| D-02 | Segundo factor | **No** hay TOTP (ni en la fase 6). En HA, el segundo factor lo aporta HA. El agente `seguridad` documenta la desviación de ASVS | Decisión del mantenedor | Propuesta «TOTP opcional en la fase 6» |
| D-03 | Exportaciones cifradas | **No**: exportación completa con aviso previo, A+R (confirmación escrita en Ingress), límite de frecuencia y nombre fijo; nunca incluye claves de API, `secret.key`, `pepper.key` ni hashes | Decisión del mantenedor | Propuesta de exportación cifrada por defecto |
| D-04 | Contenedor sin root | Sí: arranca como root solo para ajustar `/data` y baja a UID 10001 | Aprobado | — |
| D-06 | TLS | Add-on sin certificados (el acceso remoto ya va por HTTPS de HA o Nabu Casa). Modo independiente con certificados **opcionales**: `CAUDAL_TLS` = `off` (solo `localhost`), `proxy`, `cert` o `self-signed` (SPEC 9.2) | La conexión con certificados debe ser opcional; la cookie `Secure` obliga a que el HTTP sin TLS sea solo local | Propuesta D-06 de seguridad (en lo que respecta a certificados obligatorios) |
| D-09 | Perfiles de entidades reales | **Se aceptan en el repositorio**, en el catálogo `profiles/community/` con muestra inventada, CI estricto y revisión; en la aplicación, siempre `unverified` (SPEC 6.5). `demo/profiles/` sigue siendo solo de formatos inventados | Facilitar el alta de entidades a otros usuarios | «Ningún perfil específico en el repositorio» (decisiones de la fase 0) y la propuesta de seguridad (prohibirlos) |
| D-11 | Usuarios de HA no administradores | Según M-6; la autorización la aplica siempre Caudal en cada ruta | `panel_admin` no protege la URL de Ingress (informe del foro de HA, a verificar) | `ha_allowed_user_ids` |

### Decisiones del arquitecto derivadas de las respuestas (propuestas)

Estado: **propuesta, pendiente de aprobación del mantenedor** salvo que se indique otra cosa.
Alineadas el 2026-12-20 con THREAT_MODEL (D-14 a D-19 y amenazas nuevas): cuando un límite de
SPEC y uno de THREAT_MODEL difieren, se aplica el más restrictivo. Nombres fijados con el
orquestador: nivel `guest`, tabla `ha_user`, fichero `/data/provider_keys.json`.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Fase de ingresos y gastos | Fase nueva **4b**, entre la 4 y la 5 | Necesita los extractos importados y conciliados (fases 3 y 4) y debe estar antes de la interfaz final y los sensores (fase 5). Se numera 4b para no renumerar las fases 5 y 6, a las que remiten THREAT_MODEL y la lista ASVS |
| Movimiento categorizable | Solo `contribution`, `withdrawal`, `interest`, `fee` y `tax` **sin instrumento** en cuentas con `track_cashflow = 1` (por defecto, corrientes y de ahorro). Fuera: transferencias de efectivo, operaciones con instrumento, `adjustment` | Regla simple y comprobable; excluye por construcción las transferencias entre cuentas propias y las inversiones |
| Categorías | Tabla `category` de dos niveles con `kind` `income`/`expense`/`internal`; conjunto inicial con `system_key` traducido por gettext; renombrar guarda `name` | Editable sin perder la traducción de las no editadas; `internal` cubre los movimientos propios que no se pudieron emparejar |
| Reglas | `category_rule` con `equals`/`starts_with`/`contains` sobre `description` o `counterparty`, `sign` y `account_id` opcionales, prioridad; **≤ 500 reglas y patrones ≤ 100** (THREAT_MODEL INC-D1, más restrictivo que mi borrador de 2 000); solo `admin`; no forman parte de los perfiles; nunca sobrescriben una categoría manual; se aplican al importar y en lote con vista previa, como tarea única con tiempo máximo y `audit_log` | Literal y acotado (sin regex, como los perfiles); predecible |
| Contraparte y concepto | Columna `movement.counterparty` (≤ 120) y campo canónico `counterparty` en `transactions` y `cash`; `description` ≤ 200 (más restrictivo que el ≤ 512 de THREAT_MODEL D-18); cualquier IBAN en ambos se guarda como `…` + 4 últimos caracteres; `viewer` los ve, `guest` no; nunca en logs, MQTT ni auditoría; las categorías no afectan a FIFO, TWR ni XIRR | Muchos extractos separan concepto y ordenante; minimización de datos (INC-I1, INC-I2) |
| Signo en categorías | La categoría manda: un abono en una categoría de gasto reduce el gasto (devolución); sin categoría, el signo decide | Las devoluciones no inflan los ingresos |
| Puente del patrimonio | ΔV = S + R + X, con `R = gain − S_results` y `X = net_flows − S_flows`; identidad exacta probada | Separa ahorro y rentabilidad sin contar dos veces intereses y comisiones de las cuentas |
| Proyección | `P_k = P_{k−1}(1+i) + s`, `i = (1+r)^(1/12) − 1`, junto a la serie con r = 0 y con texto fijo de simulación | Simple, verificable a mano y sin apariencia de consejo |
| Gastos previstos | `planned_expense.category_id` para comparar previsto y gastado; la proyección de liquidez de 5.8 sigue sin sumar ahorro | Integra lo que ya existe; sumar el ahorro medio contaría dos veces los gastos recurrentes |
| Fuentes de precio | Tabla `instrument_price_source` (proveedor, identificador `^[A-Za-z0-9._-]{1,40}$`, prioridad, `confirmed_at`); se elimina `instrument.price_provider`; `instrument.pricing` por defecto `auto` si hay ISIN o ticker; nueva columna `instrument.watch` | Resolución guardada por instrumento |
| Registro de proveedores | Estático en código (`app/prices/registry.py`), sin `entry_points` ni importación dinámica; presupuesto diario de peticiones por proveedor en código | THREAT_MODEL PRE-E2, PRE-D2 |
| Resolución de identificadores | `resolve()` solo en el proveedor de esa fuente; **el administrador confirma siempre** el primer emparejamiento ISIN → identificador, aunque haya una sola coincidencia; cambiar el identificador anula la confirmación; primer precio con > 25 % de diferencia → `needs_review` | THREAT_MODEL PRE-T4; sustituye a mi propuesta de resolución automática con una coincidencia |
| Respaldo | Un proveedor principal por instrumento; otros solo como **respaldo explícito** configurado por el administrador, y solo para huecos; un proveedor no sustituye el precio de otro de mayor prioridad | THREAT_MODEL D-19; sustituye a «todas las fuentes activas por prioridad» |
| Tarea diaria | Solo instrumentos con posición abierta o `watch = 1`; una petición por instrumento, proveedor y día; ventana aleatoria; un 401/403 desactiva el proveedor (`provider.disabled_auth`) | Minimiza lo que sale por la red (PRE-I3) y evita bloqueos |
| Claves de API | Fichero `/data/provider_keys.json` (`0600`) o, en modo independiente, secreto de Docker `/run/secrets/caudal_<proveedor>` con prioridad; fuera de la base de datos y de **toda** exportación; campo de solo escritura (la interfaz solo dice «configurada»); fijar o cambiar es `A+R`; `audit_log` `provider_secret.set/delete`; loggers `httpx`/`httpcore` en `WARNING` y URL redactada | THREAT_MODEL D-16, PRE-I2; CLAUDE.md: secretos nunca en logs |
| Lo que sale por la red | Además de ISIN, ticker, divisa y fechas: el identificador del proveedor (derivado de ellos) y, si el proveedor lo exige, la clave de API del usuario | Necesario para proveedores con clave; **aprobado por el mantenedor** (M-11) |
| Evaluación de proveedores de fondos | Muestra pública de 60 ISIN sin relación con las carteras del mantenedor; umbral: cobertura ≥ 80 %, condiciones compatibles, 14 días sin fallos (SPEC 7.3) | Criterio medible sin usar datos de `private/` |
| ETC | Nuevo `instrument.kind = 'etc'` con clase `commodity` por defecto | Pedido por el mantenedor |
| Oráculo de cálculo | El generador escribe el libro en el modelo canónico (`demo/ledger/demo-ledger.json`) y un oráculo con una implementación de referencia propia, sin reutilizar `app/core/calc`; la fase 1 se valida con él y con los casos a mano | Sustituye a Portfolio Performance como referencia; la fase 1 ya no necesita importadores |
| Posición de apertura | Desde una instantánea de posiciones, `adjustment` por línea (con coste declarado o, si falta, valor de mercado con aviso), solo en cuentas sin movimientos anteriores | Carga inicial sin Portfolio Performance cuando el histórico de la entidad no llega al origen |
| Detección de administradores de HA | Sustituida por M-10 (opción `admins`, aprobada por el mantenedor) | — |
| Niveles en rutas | `require_level(...)` obligatorio en cada ruta, sin valor por defecto, nivel leído de la BD en cada petición; fragmentos HTMX y `.json` con el nivel de su página; fila `ha_user` como `guest` en el primer acceso; 403 genérico idéntico | THREAT_MODEL WEB-E2, WEB-I4 |
| Cambios de nivel | Nadie cambia su propio nivel; los administradores de la opción `admins` son `admin` fijos; siempre ≥ 1 `admin`; confirmación escrita en Ingress (reautenticación en modo independiente); `audit_log` `role.change` | THREAT_MODEL WEB-E3, ING-E3 |
| Portada de `guest` | Solo nombre y versión de Caudal, nombre visible del usuario, idioma y un mensaje fijo; sin importes, nombres, recuentos, fechas de actividad, estado de tareas ni menú | THREAT_MODEL WEB-I4 (más restrictivo que mi propuesta anterior, que mostraba fechas y estado de la tarea); aceptada por defecto (SPEC 14.26) |
| TLS | `off` = solo loopback (con otro `Host`, solo una página que explica cómo activar TLS); `proxy`, `cert` y `self-signed` con el certificado en `/data/tls/`; HSTS solo con `cert` y `self-signed`; `allowed_hosts` sin comodines; no hay modo HTTP en la LAN ni alternativa (M-13) | Los navegadores aceptan la cookie `Secure` en `http://localhost`, pero no en la LAN |
| Exportación completa y borrado total | Aviso previo; `A+R` y confirmación escrita en Ingress; límite de frecuencia; nunca claves, `secret.key`, `pepper.key` ni hashes | THREAT_MODEL ING-E3, LCE-I4 |
| Catálogo comunitario | Carpeta por perfil con `profile.yaml`, muestra **solo de texto** (≤ 64 KiB, ≤ 50 filas), `expected.json` y `meta.yaml`; perfil sin comentarios YAML; `match` con ≥ 3 cabeceras no genéricas o una celda ancla y comprobación cruzada con las demás muestras; CI con `contents: read`, sin `pull_request_target`, detector estricto, ISIN solo `QZ`; la imagen lleva el catálogo y no se descarga por red; el perfil se identifica por SHA-256 y se muestra como «comunitario»; una versión nueva se ofrece como `unverified`, sin sustituir | D-09 aprobado con controles verificables; THREAT_MODEL COM-*, D-17 |
| `kind: prices` | Solo columnas (sin proveedor, host, URL ni identificador remoto); sin crear instrumentos; `on_conflict: keep/replace` respecto a precios de proveedor; los manuales nunca se sustituyen; saltos > 25 % en `needs_review`; solo `admin` | THREAT_MODEL PER-T4, PRE-T5 (sustituye a mi propuesta de solo avisar en la vista previa) |
| Sensores de ahorro | `last_month_savings` y `savings_rate_12m`, desactivados por defecto | Útiles en HA, pero visibles para todos sus usuarios |

## 2026-12-19 — Cambios tras la revisión de la fase 0 (agente `arquitecto`)

Origen: hallazgos del agente `revisor`. Todas son **propuestas, pendientes de aprobación del
mantenedor**. Las que cambian el alcance del producto también están en SPEC § 14.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Flujos internos (B1) | Los flujos de un ámbito se calculan por transferencia: `f = (w(destino) − w(origen)) × valor`; una transferencia interna da 0. La caché guarda los flujos por contrapartida (`daily_flow`: día, cuenta origen, cuenta destino, valor) en vez de entradas y salidas por cuenta. Ejemplo a mano en SPEC 5.2 | Sumar por separado la salida de una cuenta y la entrada de otra inflaba el denominador del TWR en cada compra liquidada desde otra cuenta propia (0,67 % en vez de 1,00 % en el ejemplo). Portfolio Performance no lo trata como flujo |
| Transferencias de efectivo (B1) | `transfer_out`/`transfer_in` sin instrumento = transferencia entre cajas propias, emparejada con `transfer_peer_id`, `amount_out = −amount_in`; el valor en tránsito se atribuye al destino desde la salida. Sustituye a «retirada en una + aportación en otra» (también en el importador de Portfolio Performance y en los perfiles `cash`) | Patas en días distintos ya no crean flujos falsos; no hace falta un tipo nuevo |
| Devoluciones (B2) | `fee`/`tax` con importe positivo = devolución, que es resultado; en perfiles, alias `fee_refund` y `tax_refund`. Sustituye a «devolución como `adjustment`» | Un `adjustment` es un flujo externo y falseaba la rentabilidad; así se alinea con `FEES_REFUND`/`TAX_REFUND` de Portfolio Performance |
| Bolsa de resultados R_a | Cada cuenta tiene una bolsa de valor siempre 0 que recibe los resultados sin instrumento cuando la caja es EXTERIOR | Una comisión o un interés sin instrumento en una cuenta sin caja desaparecía del rendimiento |
| Cuenta de efectivo por movimiento (B3) | `movement.cash_account_id` opcional que sustituye a la cuenta de liquidación en ese movimiento | Portfolio Performance carga cada compra a cualquier cuenta de efectivo; con una cuenta de liquidación fija no se podía reproducir. Alternativa descartada: una cartera de Caudal por cada pareja cartera-cuenta (multiplica las cuentas) |
| Portfolio Performance (B3) | Formato especificado con lo que se sabe [S] y lo que hay que verificar [V] contra el código de la versión fijada; `kind` y `asset_class` se piden en la vista previa con `other` por defecto; hora descartada con el orden conservado en `seq`; límite propio de 50 MiB en la subida | Hace implementable la fase 1 sin inventar detalles del formato |
| Referencia de Portfolio Performance (B3) | El generador de `demo/` produce el XML de la demo al **empezar la fase 3** (tarea de `apoyo`; antes «fase 1», trasladado con M-4 al pasar el importador a la fase 3); el mantenedor lo abre en la versión fijada y anota las cifras en `demo/expected/pp_reference.json` (versión, huella del XML, cifras por año y ámbito) | El formato hay que verificarlo a la vez que se escribe el importador; y THREAT_MODEL REP-I2 exige que los ficheros de `demo/` los regenere el generador |
| Tipos de la fase 1 (B3) | Definidos en SPEC 8: `FileOptions`, `SheetSelector`, `TmpFile`, `RawRecord`, `NewInstrument`, `NewInstitution`, `ImportResult`, `PpPreview`, `PpMapping`, `AccountInfo`, `InstrumentInfo`, `MovementRow`, `PriceSeries`, `FxSeries`, `DeclaredSnapshot`, `RefreshReport`, más las interfaces de `app/auth` y `app/api` | Contratos completos entre módulos |
| Números de XLSX y XLS | XLSX: texto literal de `<v>` → `Decimal`, sin `float`. XLS: `float` redondeado a 15 cifras significativas antes de comprobar la escala | Evita errores de escala falsos y la pérdida de exactitud |
| Campos no admitidos | Un campo con valor que el tipo de movimiento no admite se descarta con `W_FIELD_IGNORED` y no se resuelve | Evita crear instrumentos o asignar unidades por error |
| Signo en traspasos | En traspasos de valores, el importe del fichero es valor de mercado sin signo (se guarda `amount = 0`, sin `E_SIGN_MISMATCH`); en los de efectivo, el signo se comprueba | Las gestoras publican el valor del traspaso en positivo en ambos lados |
| Saldo inicial | `adjustment` de caja (flujo externo) el día anterior al primer movimiento; opción `cash.opening_balance: from_first_row` | Un saldo de partida es dinero que entra en el ámbito, no rentabilidad |
| Ingresos y comisiones | `PerformanceSummary` con `income_gross`, `taxes`, `fees`, `income_net` y `trading_costs`, con ejemplo a mano (SPEC 5.4 bis) | Definición verificable del bruto, el neto y las retenciones |
| Supervisor | `GET http://supervisor/services/mqtt` como excepción cerrada en `app/ha` (URL literal, solo modo add-on) | Única forma de obtener las credenciales de MQTT; THREAT_MODEL SUP-1 |
| Fechas futuras manuales | Vencimientos y gastos previstos hasta hoy + 50 años; el límite de hoy + 1 año es solo para fechas de ficheros | El límite de seguridad impedía registrar un depósito a 2 años |
| Una importación a la vez | Se limita solo el proceso lector; varias vistas previas pueden coexistir | Precisión del requisito SUB-D3 |
| Unicidad con NULL | Índices únicos parciales en `instrument` (ticker, MIC), `position_snapshot` y `declared_position` | En SQLite los NULL no colisionan en un UNIQUE |
| Precios importados | `price.import_batch_id`; revertir la importación borra sus precios | Reversión completa |
| Titularidad a tres partes | Suma exacta 100,0000 con el resto en el último titular (33,3333 + 33,3333 + 33,3334) | Escala 4 fija |
| Contraseñas | Pepper (`pepper.key` propio, no rotable) antes de argon2id (ASVS 2.4.5); contraseña inicial con caducidad de 72 h (ASVS 2.3.1); indicador de fortaleza y mostrar contraseña (ASVS 2.1.8 y 2.1.12) | ASVS nivel 2. El pepper protege si se filtra solo la base de datos, no si se filtra todo `/data` |
| Restauración | En la 1.0, restauración de la copia de `/data` con comprobación de integridad al arrancar; restaurar desde la exportación CSV/JSON, después de la 1.0 (SPEC 14.21) | Cambia el criterio 6.5, que no estaba especificado |
| Contenedor | Solo lectura salvo `/data` y `/tmp` (tmpfs `noexec,nosuid`, 64 MiB) | Python y `multiprocessing` necesitan `/tmp`; THREAT_MODEL CON-E2 |
| Demo | Lista exacta de capacidades de perfiles que la demo debe ejercitar; extractos con saldo y posiciones con caja; modo `--large`; precios de fondos por CSV y de ETF por respuestas sintéticas grabadas; lista de cambios de los perfiles de `demo/` para pasar a v1 (SPEC 6.2) | Criterios de las fases 2 a 4 alcanzables con datos inventados |

## 2026-12-19 — Requisitos de seguridad incorporados a SPEC e IMPORT_PROFILES (agente `arquitecto`)

Origen: `docs/THREAT_MODEL.md` (agente `seguridad`). Se adoptan como requisitos de la
especificación. Las decisiones D-01 a D-13 de THREAT_MODEL § 8.1 se registran en la tabla
siguiente a esta.

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Límites de perfiles | YAML ≤ 64 KiB, sin anclas, alias ni claves duplicadas, profundidad ≤ 10; cadenas ≤ 256 (con límites menores donde se indica), listas ≤ 200, `types.rules` ≤ 500; `schema` obligatorio y versiones desconocidas rechazadas | PER-D1, PER-T1, PER-T3. **Cambia** lo que había decidido (profundidad 8, cadenas 200, reglas 200) para alinearlo con THREAT_MODEL |
| Formatos y patrones | Formatos de fecha solo con directivas de una lista blanca, nunca como plantilla (`str.format`); sin expresiones regulares en v1 (si algún día las hay, solo RE2) | PER-D2, PER-T1 |
| Perfiles no verificados | Un perfil importado o editado como YAML queda `unverified` y nunca se aplica hasta que un administrador lo verifica; `match` solo propone | PER-S1 |
| Vista previa | Obligatoria, con totales por divisa y tipo, filas ignoradas, saltadas y duplicadas, mapeo de tipos aplicado y aviso destacado si la deduplicación descarta más del 1 % | SUB-T7, PER-S1 |
| Exportación de perfiles | Detector de datos personales (IBAN, ≥ 8 dígitos seguidos, NIF/NIE, correos, alias de titulares) con aviso y confirmación | PER-I1 |
| Ficheros | Tipo por los bytes iniciales, que debe coincidir con `file.type`; XLSX ≤ 1 000 entradas, ≤ 100 MiB descomprimidos y relación ≤ 100; celdas ≤ 4 096 caracteres; ≤ 50 hojas; temporales en `/data/tmp` con `0600` y nombre aleatorio | SUB-S1, SUB-D1, SUB-D2, SUB-T4. **Cambia** mis límites (celda 1 000, XLSX 200 MB sin límite de entradas) |
| Números de entrada | ≤ 18 dígitos enteros y ≤ 12 decimales, sin exponente, `NaN` ni `Inf`; después, rango de dominio (\|x\| < 10¹⁵) y escala de la columna | SUB-T5. Compatible con mi decisión: el límite de seguridad se aplica primero y el de dominio después |
| Fechas de entrada | 1900-01-01 a hoy + 1 año para las fechas de ficheros; las de operación, además, ≤ hoy + 7 días; vencimientos y gastos previstos introducidos a mano, hasta hoy + 50 años (precisado tras la revisión) | SUB-T6. **Cambia** mi límite inferior (1950) y el de `value_date` (hoy + 10 años) |
| Portfolio Performance | ≤ 50 MiB, ≤ 2 000 000 elementos, profundidad ≤ 64, resolvedor propio de referencias XStream con detección de ciclos | SUB-D4 |
| Lectores aislados | Proceso hijo con 1 GiB de memoria, 60 s de CPU y temporizador de pared; un proceso lector a la vez (las vistas previas pueden coexistir; precisado tras la revisión) | SUB-D3 / D-12 (propuesta de seguridad, que adopto como requisito provisional) |
| Modo independiente | Inactividad 30 min y caducidad absoluta 12 h (ya coincidía); pantalla de sesiones activas; reautenticación (≤ 5 min) para operaciones sensibles; primer administrador con token de un solo uso escrito en el log; `TrustedHostMiddleware`; `/docs` y `/openapi.json` desactivados; retardo exponencial (≤ 15 min) en lugar de bloqueo tras N intentos | AUT-S1, AUT-S2, AUT-S4, AUT-S5, AUT-E2, ASVS 14.2.2. **Cambia** la columna `locked_until` por `next_attempt_at` y el criterio «bloqueo tras 5 intentos» de la fase 5 |
| CSRF | Token HMAC-SHA256 con `secret.key`, ligado a la identidad (sesión o usuario de HA), sin cookie, en ambos modos | WEB-S1, § 6.3. **Cambia** la columna `csrf_secret` de `user_session`, que desaparece |
| Ingress | IP de origen `172.30.32.2` fijada en código; uvicorn sin `--proxy-headers`; `X-Remote-User-*` solo tras esa comprobación; sin cookies propias; sin HSTS, `Clear-Site-Data` ni COOP | ING-S1, ING-S2, ING-D1, D-10 (coincide con mi propuesta) |
| Roles | `admin` y `viewer` (los mantengo); la alternativa `admin`/`editor`/`viewer` de seguridad queda en las decisiones abiertas de SPEC (punto 7) | Dos roles bastan para un hogar y reducen las combinaciones que hay que probar en cada ruta (AUT-E1); añadir un rol después es una migración sencilla |
| Precios | ISIN con dígito de control; ticker `^[A-Z0-9.^=-]{1,20}$`; respuestas ≤ 5 MiB y ≤ 15 s; variación > 25 % en `needs_review` (no valora hasta aceptarse); `User-Agent` genérico; cada proveedor desactivable y un interruptor global | PRE-T2, PRE-T3, PRE-I1. **Cambia** mi tiempo máximo (10 s) y mi umbral de revisión (50 %, que además no bloqueaba la valoración) |
| MQTT | Desactivado por defecto; cada sensor activable por separado (los de titular, desactivados); redondeo opcional; sin suscripción a temas de comando (solo `homeassistant/status`); `retain` solo en el descubrimiento; solo en modo add-on; credenciales del Supervisor solo en memoria | MQT-I1, MQT-I2, MQT-S1, MQT-T1, D-05. **Cambia** mi propuesta de sensores por titular activos por defecto y de estados retenidos |
| Copias | `backup_pre` con `wal_checkpoint(TRUNCATE)` o `VACUUM INTO` (o `backup: cold`); `backup_exclude: ["tmp/*"]` | CON-D1, SUB-I1 |
| Frontend | Alpine build CSP sin `x-html`; HTMX con `allowEval:false`, `allowScriptTags:false`, `includeIndicatorStyles:false`, `selfRequestsOnly:true`, `historyCacheSize:0`; ningún `style=` en plantillas; CSP con nonce | WEB-T1, WEB-E1, § 6.2 |
| Exportaciones de datos | Por `POST` y con reautenticación, nombre de fichero fijo; neutralización de fórmulas ampliada al salto de línea y con prefijo `'` | LCE-I3, LCE-T2 |
| Logs | Solo ids, recuentos, códigos y duraciones; `hide_input_in_errors=True` | LCE-I1 |

Contradicciones con THREAT_MODEL señaladas por el arquitecto. **Resueltas**: el agente
`seguridad` las corrigió en THREAT_MODEL (comprobado el 2026-12-19).

- ~~Nombres de tabla del borrador y rutas de módulos distintas de SPEC~~: THREAT_MODEL usa ahora
  `audit_log`, `import_batch` y las rutas `app/imports`, `app/core/calc`, `app/db`, `app/ha`,
  `app/api` y `app/auth` (cabecera, SUB-R1, LCE-R1, SUM-R1, § 5.4).
- ~~`ignore_rows` solo con «`equals`/`prefix`»~~: PER-D2 recoge `equals`, `starts_with`,
  `contains` y `empty`.
- ~~`formats.date` como una sola cadena~~: PER-T1 lo trata como una lista de 1 a 4 formatos.

### Decisiones de seguridad D-01 a D-13 (THREAT_MODEL § 8.1)

| Id | Tema | Recomendación de seguridad | Estado |
| --- | --- | --- | --- |
| D-01 | Cifrado de la base de datos en reposo | Sin cifrado en la aplicación en la 1.0; cifrado de disco del anfitrión y de las copias | **Aprobada por el mantenedor** (2026-12-20) |
| D-02 | MFA en modo independiente | TOTP opcional en la fase 6 | **Rechazada por el mantenedor** (2026-12-20): sin TOTP |
| D-03 | Cifrado de copias y exportaciones | Copias de HA cifradas y exportación completa cifrada por defecto | **Rechazada por el mantenedor** (2026-12-20): exportación sin cifrar, con A+R y aviso |
| D-04 | Usuario no root en el add-on | Arrancar como root, ajustar el propietario de `/data` y bajar a UID 10001 | **Aprobada por el mantenedor** (2026-12-20) |
| D-05 | MQTT en modo independiente | Solo en el add-on en la 1.0 | **Coincide** con la decisión del arquitecto (SPEC 11 y 14.10) |
| D-06 | TLS en modo independiente | Proxy inverso como vía principal; certificado autofirmado como opción; HTTP solo en `localhost` | **Resuelta por el mantenedor** (2026-12-20): add-on sin certificados; en modo independiente, certificados opcionales (SPEC 9.2) |
| D-07 | Modelo de autorización | Un hogar con datos compartidos; roles `admin`/`editor`/`lector` | **Resuelta por el mantenedor** (2026-12-20): hogar único con datos compartidos y niveles `admin`, `viewer` y `guest` (sin `editor`) |
| D-08 | Fuentes de precio no oficiales | Permitidas, desactivadas por defecto y con aviso | **Aprobada por el mantenedor** (2026-12-20) |
| D-09 | Perfiles de entidades reales aportados por la comunidad | Prohibirlos en el repositorio o llevarlos a un catálogo aparte; corregir CONTRIBUTING.md | **Resuelta por el mantenedor** (2026-12-20): se aceptan en `profiles/community/` (SPEC 6.5). `CONTRIBUTING.md` ya actualizado por el orquestador |
| D-10 | Validación del proxy Ingress | IP de origen `172.30.32.2` en código | **Coincide** con la decisión del arquitecto |
| D-11 | Usuarios de HA no administradores | Verificar `panel_admin`; si solo oculta el panel, lista de ids permitidos | **Resuelta por el mantenedor** (2026-12-20): todos los usuarios de HA entran con niveles (SPEC 9.1); administradores iniciales en la opción `admins` y niveles asignados desde Caudal (M-10) |
| D-12 | Lectores en proceso aislado | Sí | **Aceptada por defecto** (2026-12-20; el mantenedor indicó seguir las recomendaciones) |
| D-13 | Conservar el fichero importado | No; solo la huella y los metadatos | **Coincide** con la decisión del arquitecto |

## 2026-12-19 — Arquitectura de la fase 0 (agente `arquitecto`)

Detalle en `docs/SPEC.md` y `docs/IMPORT_PROFILES.md`. Lo que sigue abierto está en la sección
14 de SPEC.

### Modelo de datos

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Nombres de tablas | En inglés (`institution`, `holder`, `account`, `account_holder`, `instrument`, `price`, `movement`, `position_snapshot` + `declared_position`, `import_batch` + `import_row`, `import_profile`, `planned_expense`, `app_user` + `user_session`, `audit_log`), más `fx_rate`, `account_alias`, `instrument_alias`, `setting` y `daily_account_value` | Convención del proyecto (identificadores en inglés); las tablas nuevas cubren tipos de cambio, resolución de nombres, ajustes y caché |
| Decimales en SQLite | `TEXT` con escala fija mediante un `TypeDecorator` (importes 4, participaciones 8, precios 8, cambios 10, porcentajes 4), `ROUND_HALF_EVEN` | La afinidad `NUMERIC` de SQLite convierte los no enteros a `REAL` y pierde exactitud; `TEXT` es exacto y legible. Los enteros escalados se descartaron porque, con escalas distintas por columna, es fácil equivocarse. Las sumas se hacen en Python, aceptable para el volumen de un hogar |
| Valores importados con más decimales que la escala | Se rechazan (`E_SCALE`), no se redondean | Casi siempre indican un separador decimal mal configurado; el redondeo silencioso lo ocultaría |
| Claves | `INTEGER` autoincremental; `AUTOINCREMENT` en tablas con borrado | Simple; no hay datos de varios hogares que aislar por id |
| Signo de los movimientos | `units` y `amount` con signo, como efecto en la cuenta; `fee` y `tax` como desglose incluido en `amount` | Una única regla de signo por tipo, validable; las sumas de caja y participaciones son directas |
| Tipos de movimiento | Los 11 del borrador, en inglés. ~~Las devoluciones de comisión o retención son `adjustment`~~: sustituido tras la revisión (devoluciones como `fee`/`tax` con importe positivo; ver arriba) | Menos tipos |
| Caja de las cuentas | `cash_tracking` y `settlement_account_id` por cuenta; si no hay caja, la bolsa de caja es EXTERIOR | Modela cuentas de valores ligadas a una cuenta corriente y cuentas de fondos sin caja, sin movimientos inventados |
| Posiciones declaradas | Cabecera `position_snapshot` (cuenta, fecha, `complete`) y líneas `declared_position`; la caja es una línea sin instrumento | Permite conciliar por instantánea y detectar lo que falta solo si el fichero es completo |
| Traspasos | `transfer_peer_id` simétrico 1:1 entre `transfer_out` y `transfer_in`, ≤ 31 días | Simple y suficiente para los casos habituales; n:m queda abierto |
| Fichero original | No se guarda; solo su SHA-256, el nombre saneado y el tamaño | Minimiza datos sensibles en reposo |
| Vista previa | Filas preparadas en `import_row`, borradas al confirmar o descartar, o a las 24 h | La vista previa sobrevive a recargas sin conservar datos de más |
| Caché | `daily_account_value` derivada e invalidada por cuenta desde la fecha afectada. Revisado: los flujos pasan a `daily_flow` por contrapartida (ver arriba) | El resumen en < 1 s sin convertir la caché en fuente de verdad |
| Titularidad | `share_pct` fijo, suma 100 por cuenta | Simple; la titularidad variable queda abierta |
| Datos de cuentas | Solo `number_hint` (≤ 8 caracteres), nunca el número completo | Minimización de datos |
| Sesiones | Tabla `user_session` con la huella del token, caducidad por inactividad (30 min) y absoluta (12 h) | El token no se guarda en claro; se pueden revocar sesiones |
| Auditoría | `audit_log` sin importes ni nombres, 730 días por defecto | Trazabilidad sin exponer datos financieros |

### Cálculos

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Contexto `Decimal` | Precisión 34, `ROUND_HALF_EVEN` y trampas activas; redondeo solo al guardar y al presentar; semgrep prohíbe `float` en el motor | Exactitud verificable |
| Flujos externos | Modelo de bolsas y piernas: un flujo es una transferencia de valor que cruza la frontera del ámbito; los resultados (dividendos, intereses, comisiones) nunca son flujos | Una sola regla para cuenta, titular, entidad, clase de activo, instrumento y hogar; las transferencias internas se anulan solas |
| Valor diario | Último precio ≤ d; si no hay, el precio implícito del último movimiento (`unpriced`); cambio del BCE ≤ d con aviso si tiene más de 7 días | Siempre hay un valor, con avisos explícitos cuando es aproximado |
| FIFO | Por (cuenta, instrumento); los consumos parciales reparten el coste proporcionalmente sin perder céntimos (el resto se queda en el lote) | Exactitud y totales que cuadran |
| Traspasos | La salida consume FIFO (los parciales salen de los lotes más antiguos); la entrada reparte las unidades nuevas en proporción a las unidades tomadas de cada lote y conserva coste y fecha de adquisición; el valor en tránsito se atribuye al destino | Conserva coste y antigüedad, como exige el principio del producto |
| TWR | Dietz modificado con subperiodos diarios, entradas al inicio del día y salidas al final; se anualiza solo con ≥ 365 días | Coincide con la convención de Portfolio Performance, necesaria para el criterio de la fase 1 |
| XIRR | Actual/365; Newton desde 0,1 y bisección en [−0,9999; 1 000] como respaldo; sin solución, error y «no calculable» en pantalla | Robusto y nunca muestra una cifra falsa |
| Tolerancias | Participaciones 0,001, caja 0,01 y valor 1,00 (solo informativo). Cambia el borrador (caja 1 unidad) | La fase 4 exige conciliar al céntimo; el valor depende de la fecha del precio |
| Coherencia de saldos | Los extractos con saldo se comprueban fila a fila antes de confirmar | Detecta signos invertidos y separadores mal configurados |
| Importación | Todo o nada: con una sola fila con error no se puede confirmar; una importación confirmada se puede revertir entera | Evita estados a medias difíciles de conciliar |

### Interfaces, API y Home Assistant

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Motor de cálculo | `Calculator` puro sobre un `Ledger` inmutable, sin base de datos ni red | Testeable con casos hechos a mano y con propiedades |
| Salida de red | Un único `GuardedHttpClient` con lista blanca de hosts declarada por cada proveedor en código; solo se envían ISIN, ticker, divisa y fechas | Un punto que auditar y probar |
| Proveedores | `ecb` activo por defecto; la fuente no oficial de ETF y acciones, desactivada y con aviso; valor liquidativo de fondos abierto | Privacidad por defecto |
| Precedencia de precios | manual > CSV o importado > proveedor | El usuario manda sobre las fuentes automáticas |
| API | HTML del servidor con fragmentos HTMX; todas las modificaciones por `POST` con CSRF; roles `admin` y `viewer` en modo independiente; ~~en HA, todo usuario admitido es `admin` (`panel_admin: true`)~~ **sustituido el 2026-12-20 por M-6** (tres niveles, `panel_admin: false`) | Protección uniforme y superficie pequeña |
| Sensores MQTT | 8 claves agregadas, más una por titular; estado plano sin atributos; se publican al arrancar, tras la tarea diaria y tras los cambios, como mucho una vez por minuto. Revisado con seguridad (ver abajo): MQTT desactivado por defecto, cada sensor activable por separado y `retain` solo en el descubrimiento | Solo agregados, como exige el principio del producto |
| MQTT en modo independiente | No en la 1.0 (aprobado; SPEC 14.10) | Un broker configurable sería un destino de red configurable |
| Rendimiento | Medido en un equipo de referencia definido (x86-64 de 4 núcleos de bajo consumo, 8 GB) | Criterios medibles |

### Perfiles de importación (esquema v1)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Tipos de perfil | `transactions`, `positions` y `cash`, con campos canónicos y obligatoriedad por tipo | Cubre operaciones, posiciones y extractos |
| Localización de la tabla | Cabecera por fila fija, por búsqueda de contenido o sin cabecera; final por fila vacía, por fila de corte o por filas de pie; bloques repetidos con captura de la fila de inicio | Cubre bloques de metadatos de longitud variable y varias tablas en una hoja sin expresiones regulares |
| Cabeceras de varias filas | 1–4 filas; las celdas vacías de las filas superiores heredan el valor de su izquierda y los nombres se unen con `" / "` | Representa las celdas combinadas de forma determinista |
| Columnas | Por nombre, n-ésima aparición, prefijo de nombre, índice, constante o unión de textos; extractor fijo `extract: isin` | Sin patrones del usuario; el ISIN se valida con su dígito de control |
| Signos | `amount.mode` y `units.mode`: `signed` (con `invert`), `debit_credit`, `indicator` o `by_type`; el signo se valida frente al tipo | Cubre debe y haber, columna indicador y ficheros con importes absolutos |
| Tipos | Reglas ordenadas `equals`, `starts_with` o `contains` sobre el tipo o el concepto; `otherwise: error/ignore/by_sign/<tipo>` | Comparación literal y acotada, sin ReDoS |
| Números y fechas | Separadores en listas cerradas; miles validados en grupos de 3; formatos de fecha con directivas en lista blanca y nombres de mes en tablas propias | Detecta configuraciones erróneas y no depende de la configuración regional |
| Varias hojas | `sheets`: índice, nombre, prefijo de nombre o todas; `sheet_name` como metadato | Ficheros con una hoja por cartera |
| Deduplicación | SHA-256 de los campos normalizados más un ordinal de aparición en el fichero | Idempotente incluso con operaciones idénticas el mismo día |
| Cambios respecto al borrador | `operation_id` → `external_id`; `header_row` → `table.header.row`; `skip_footer_rows` → `table.end.skip_footer_rows`; `formats.sign` → `amount.mode`; el mapa `types` pasa a `types.rules`; `transfer_pairing` → `transfers`; fechas en lista | Más expresivo sin perder la forma declarativa |
| YAML | `safe_load`, ≤ 64 KiB, sin anclas, alias, etiquetas ni claves duplicadas, profundidad ≤ 10 (antes 8; ajustado a THREAT_MODEL PER-D1) | Evita expansiones y ambigüedades |
| Versionado | `schema` entero que sube con cualquier cambio; migraciones puras encadenadas; los perfiles guardados se migran al actualizar; la exportación usa siempre la versión actual | Con `extra="forbid"`, un perfil nuevo se rechaza claramente en una versión antigua |
| Validación con formatos reales | Pendiente: `private/` no estaba disponible en la fase 0; la hará el mantenedor en local informando solo de «cabe» o «no cabe» | Regla de privacidad del repositorio |

## 2026-12-19 — Decisiones de la fase 0

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Nombre | Caudal | Corto, con sentido financiero; sin proyectos similares con ese nombre |
| Licencia | AGPL-3.0 | Mantiene abiertas las versiones ofrecidas como servicio; la misma que otros gestores de carteras libres |
| Conexión con bancos | Ninguna (ni PSD2 ni agregadores) | Sin dependencia ni envío de datos a terceros |
| Entrada de datos | Importación manual de ficheros por perfiles y alta manual | Funciona con cualquier entidad y formato |
| Formatos de entidades | Perfiles YAML declarativos creados por el usuario; ninguno específico en el repositorio | Genérico y seguro; los formatos reales del mantenedor son privados |
| Posiciones | Importación de ficheros de posición por cartera y fondo para conciliar | Detecta errores y movimientos que falten |
| Carteras gestionadas | Detalle por fondo | Permite valorar y conciliar cada fondo |
| Alcance de entidades | Cualquier cartera de cualquier entidad | Uso por otras personas |
| Despliegue | Add-on de Home Assistant y Docker independiente | Acceso desde cualquier dispositivo sin nube propia |
| Repositorio | GitHub público; sin datos personales, claves ni nada derivado de ficheros reales | Privacidad del mantenedor |

## Pendiente

**Ninguna decisión abierta** tras la segunda ronda de respuestas del 2026-12-20 (SPEC § 14).
Quedan solo tareas con fase asignada: validar el esquema con formatos reales en local (fase 3),
evaluar y elegir proveedores de fondos (fase 2, SPEC 7.3), resolver las verificaciones marcadas [V] en su fase. Pendiente fuera de
`docs/`: el orquestador actualiza `CLAUDE.md` (M-11, M-12) y aprueba la SPEC con el mantenedor
antes de la fase 1.

- **Tarea 15 (fase 3): validación con formatos reales.** El mantenedor comprueba en local cada
  formato real contra el esquema de perfiles e informa solo de «cabe» o «no cabe: falta la
  capacidad X», sin copiar cabeceras, valores ni estructura (IMPORT_PROFILES, nota inicial). Lo
  que no quepa se añade como capacidad genérica con un ejemplo inventado. Sin hacer.
- **Perfiles `schema: 2` con columnas de proporción** para producir `split` desde un extracto:
  el mantenedor confirmó (2026-12-20) que en v1 no hacen falta; se añadirán cuando un formato real
  los traiga.

## 2026-12-21 — Correcciones de la revisión de seguridad de la fase 5 (§ 8.6 de THREAT_MODEL)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Retardo de inicio de sesión (F5-M1, F5-B7) | El intento se **reserva** antes de verificar: se cuenta como fallo dentro de un cerrojo (tablas en memoria por IP y por par cuenta+IP) y se devuelve si acierta (o si el servidor estaba ocupado). El retardo ya no es por cuenta sola: un tercero no puede mantener bloqueada una cuenta desde otra IP, y cuentas existentes e inexistentes pasan por la misma tabla (mismo `Retry-After`). `app_user.failed_logins` es el contador persistente (aviso de ASVS 2.2.3 y umbral de la capa lenta por cuenta); `next_attempt_at` vuelve a usarse solo para esa capa (decisión de la revisión de la fase 5, I6). Argon2 con un semáforo global de 2 operaciones y espera de 2 s; sin hueco, `503 E_LOGIN_BUSY` con `Retry-After: 1` | Con la comprobación y el recuento separados, 30 intentos simultáneos se verificaban los 30 y la memoria de argon2 (64 MiB por intento) no tenía techo. Coste: tras un reinicio los retardos por IP se olvidan (el atacante no puede reiniciar el proceso); un ataque distribuido contra una cuenta lo frena la capa lenta persistente (a partir del fallo 21, un intento cada 15 min como mucho), el coste de argon2 y la política de 12 caracteres |
| `/setup` (F5-M1) | Se comprueba el token (solo lectura) antes de calcular el hash y otra vez en la transacción que escribe | Una petición anónima sin token ya no cuesta 64 MiB |
| Root en el add-on (F5-M2) | Root solo ejecuta `chown -hR` sobre `/data`; la restauración, los ganchos de copia (`backup_pre`/`backup_post`, que el Supervisor lanza como root dentro del contenedor) y la aplicación pasan por `docker/drop.sh` (`setpriv` a 10001, sin capacidades, `no_new_privs`). `dbtool.py` crea los destinos con `O_EXCL\|O_NOFOLLOW` y comprueba con `lstat` que `snapshot/` es un directorio propio | Un compromiso de la aplicación (10001) ya no puede plantar enlaces que root siga |
| Contraseñas (F5-B5) | Sin lista de 10 000 entradas: los 10 000 más comunes de las listas públicas con licencia abierta casi no tienen entradas de 12 o más caracteres, así que filtrarlas aporta poco y obligaba a incorporar un fichero de terceros. En su lugar, comprobación local más fuerte: longitud ≥ 12, la lista existente, parecido al nombre de usuario (igual, invertido, sin dígitos, contenido con poco más), repetición de un bloque, secuencias (`abcdefgh`, `98765432`) y filas de teclado | Cubre lo que ASVS 2.1.7 busca (contraseñas previsibles) sin dependencias ni licencias nuevas |
| Avisos de promoción (F5-B4) | Fila `setting.admin_promotion_notices` (JSON, ≤ 20, con etiquetas ya saneadas y la lista de administradores que lo descartaron); excluida de la exportación. `POST /notices/{id}/dismiss` (A). Clave `notices` en los datos de la portada (WEB_FOUNDATION) | ING-E4 (1) sin migración |
| Niveles de HA sin administrador (F5-I1) | Se sigue SPEC 9.1: con la opción `admins` no vacía pero sin ningún administrador efectivo, todos ven solo la portada, también los asignados `viewer`. Quitar un nombre de `admins` devuelve al usuario a su nivel asignado (normalmente `guest`); ING-E3 se corrige | El código era más permisivo que la SPEC |
| Exportación CSV (F5-B12) | UTF-8 con BOM, `QUOTE_NONNUMERIC` (todo texto entre comillas, los números sin ellas) y el prefijo `'` se decide tras quitar los espacios iniciales | LCE-T2 |
| Token de arranque del entorno (F5-B13) | El de `CAUDAL_SETUP_TOKEN` conserva su caducidad de 24 h desde la primera vez que se guarda: reiniciar no la renueva (para otro intento hay que cambiar el valor); el aleatorio sigue siendo nuevo en cada arranque | El mismo secreto en la configuración del contenedor no debe valer indefinidamente |
| Errores (F5-I2) | `PermissionError` con `errno` (del sistema de ficheros) es 500, no 403; los avisos de MQTT son códigos cerrados (`MQTT_*`); `/reauth` es accesible con la contraseña pendiente de cambio (`G_PENDING`) | Un fallo de permisos del disco no es «sin permiso»; el usuario con contraseña inicial podía quedar atascado pasados 5 min |
| AppArmor (F5-B9) | `addon/apparmor.txt`: perfil `caudal` mínimo (Python, `/data` escritura, TCP y UDP para DNS, `deny` del resto); verificación en HA OS añadida a la lista de comprobación | CON-E3 |

## Cache refill without a long write lock; login delay window (2026-12-21)

- The daily-value cache is computed in a read snapshot and written in batches of 2000 rows, each
  after checking the movement count/highest id and a process-wide invalidation generation
  (`bump_cache_generation`, bumped around every `invalidate_cache`). Changed ledger: rows are
  discarded and the request is served uncached. A request computes at most 100 000 rows; the daily
  job completes the rest. Rejected: holding `BEGIN IMMEDIATE` while computing (blocks writers past
  `busy_timeout`).
- Migration 0006 adds `app_user.slow_failures` and `last_failed_at` so the persistent login delay
  counts only the last 24 h, like the in-memory copy of unknown accounts; `failed_logins` is kept
  for the ASVS 2.2.3 notice.
- JSON bodies: numbers over 40 characters or magnitude over 10^30 and duplicate keys are 400.

## 2026-12-21 — Cierre de ASVS L2 (fase 6, criterio 2)

| Tema | Decisión | Motivo |
| --- | --- | --- |
| Avisos de credenciales (2.2.3, 2.5.5) | Un cambio o restablecimiento de contraseña guarda una fila `setting` `credential_notices.<id>` (JSON: tipo y hora UTC, máximo 5, sin datos del actor); se muestra una vez en la primera página de la sesión siguiente (portada o portada de `guest`) y se borra. El cambio forzado tras un restablecimiento no añade un segundo aviso. Sin migración | No hay correo con el que avisar (D-02); la fila no contiene secretos y se borra al mostrarse |
| CLI del contenedor (SPEC n.º 22; 2.5.3, 2.5.6) | `python -m app.cli reset-password <usuario>` (contraseña aleatoria a la salida estándar, 72 h, cambio obligatorio, sesiones cerradas, `audit_log` con actor `system` y `via: cli`) y `revoke-sessions`. Abre la base de datos y `pepper.key` directamente: solo con acceso al contenedor; los registros van a la salida de error | Un administrador único que olvida la contraseña, o la pérdida de `pepper.key` |
| Rotación de `secret.key` (1.6.3) | Se rota borrando el fichero y reiniciando; solo invalida los tokens CSRF (las sesiones son filas hasheadas de la BD). Para cerrar todas las sesiones, `revoke-sessions`. `pepper.key` no se rota. Guía en `docs/OPERATIONS.md` | Documentar lo que hace el código en vez de acoplar las sesiones a `secret.key` |
| Mostrar contraseña (2.1.12) | Casilla nativa creada por `auth.js` (sin script en línea), con `aria-controls`, deshecha al enviar y al ocultar la página; el token de instalación (`autocomplete="off"`) no la lleva | CSP estricta; accesible sin ARIA adicional |
| JSON como adjunto (14.4.2) | `EdgeMiddleware` añade `Content-Disposition: attachment; filename="api.json"` a toda respuesta `application/json` que no lo traiga. `fetch` y HTMX no se ven afectados; un navegador que navegue a una ruta JSON la descarga | Cumple el requisito sin tocar cada ruta |
| Revocación de certificados (9.2.4) | Desviación: sin OCSP ni CRL en las salidas a proveedores (`httpx`/OpenSSL no los comprueban). Compensación: solo se envía un ISIN o ticker públicos; verificación de certificado y nombre. Registrada en THREAT_MODEL §7.1 y R-18. **Aprobada por el mantenedor (2026-12-21)** | Añadirla exigiría un componente propio sin beneficio proporcionado |

## Mover el saldo inicial al importar un extracto más antiguo

| Tema | Decisión |
|---|---|
| Alcance | Si la cuenta solo tiene, antes de la primera fila del nuevo extracto, el saldo inicial que escribió una importación (origen `profile`, `adjustment` sin instrumento, descripción «saldo inicial», `dedupe_key` igual a la derivada de su fecha e importe), el administrador puede aceptar moverlo (`PreviewDecisions.move_opening`, `BatchState.move_opening`). Sin aceptación, igual que antes (`W_OPENING_SKIPPED`), más el aviso `W_OPENING_MOVABLE` |
| Escritura | El commit borra el saldo antiguo y escribe el nuevo en la misma transacción; la caché se invalida desde la fecha más temprana del lote (el nuevo saldo es anterior al antiguo) |
| Reversión | Sin migración: las filas retiradas quedan en `import_batch.state` (`moved_openings`) del lote confirmado, y `rollback` las reinserta con el mismo id, importe, fecha y enlaces si el lote que las escribió sigue confirmado. La auditoría lleva solo recuentos |
| Rechazo | `E_OPENING_NOT_MOVABLE` si el saldo viene de una conciliación (`reconciliation_kind`), tiene enlace de traspaso o cambió desde la vista previa; bloquea el commit (`E_BATCH_NOT_READY: opening`) |

## 2026-12-23 — Descarga manual de precios: por instrumento y de todos

- El botón de la ficha de un instrumento descargaba todos los instrumentos, y no había un botón
  claro para descargarlos todos. `POST /prices/refresh` admite ahora `instrument_id`: con él
  consulta solo ese instrumento, sin tipos de cambio (pulsar varios seguidos agotaría el presupuesto
  diario del BCE); sin él, todos y los tipos de cambio. El botón de todos está en
  Cartera y en Ajustes > Proveedores de precios.
- El límite de 5 minutos entre pulsaciones se lleva por separado para «todos» y para cada
  instrumento, para poder descargar varios fondos seguidos tras confirmar sus fuentes. No abre la
  puerta a más peticiones: la regla de una petición por instrumento, proveedor y día y el
  presupuesto diario se siguen aplicando a cada pulsación (PRE-D2; la primera, solo a la tarea
  desde la 1.1.2). Descartado: un único límite
  común, que obligaba a esperar 5 minutos entre fondo y fondo.
- El informe incluye `instruments` (cuántos eran consultables) para que la interfaz distinga
  «nada que descargar» de «sin precios nuevos» sin revelar nada al proveedor.

## 2026-12-23 — Cuenta de liquidación y «Posibles traspasos» más allá del último año

- `POST /accounts/{id}`: un `null` enviado vacía `settlement_account_id`, `number_hint`,
  `opened_on`, `closed_on` y `maturity_on` (antes se ignoraba y «Ninguna» no tenía efecto); un campo
  que no se envía conserva su valor. El formulario envía `null` en esos campos vacíos.
- Cambiar o quitar la cuenta de liquidación con cargos `ignore` aplicados sobre operaciones de la
  cuenta da 409 `E_SETTLEMENT_HAS_MATCHES` (con el número). Esos cargos borraron la línea del banco
  porque la caja de la operación ya estaba en la cuenta de liquidación; con otra o ninguna, el saldo
  subiría de más. Descartado: convertirlos en `link` automáticamente, que cambia correspondencias que
  el usuario aplicó sin que lo vea; queda como mejora si hace falta.
- «Posibles traspasos» abre con el último año, pero avisa del número de propuestas sin decidir
  anteriores con un enlace a esa ventana, y acepta ventanas de hasta unos 30 años, calculadas en
  tramos de 731 días. Descartado: abrir siempre desde el movimiento más antiguo (más lento en cada
  visita) y mantener el tope de 731 días (obligaba a buscar a mano por tramos).
- Una ventana no válida en la página es un aviso junto a las fechas; en JSON sigue siendo 400.
- La vista previa de una importación avisa, por cuenta, de cuántas compras y ventas pagará su cuenta
  de liquidación, con un enlace a «Posibles traspasos», cargos internos, en las fechas del lote.

## 2026-12-23 — Pruebas de GitHub Actions solo a mano

- El mantenedor decide pasar las pruebas de GitHub solo en los cambios mayores: los minutos de
  Actions de un repositorio privado se agotaron. `ci.yml`, `community-profiles.yml` y `nightly.yml`
  pasan a `workflow_dispatch` (se lanzan con `gh workflow run <fichero> --ref <rama>`); `release.yml`
  sigue con las etiquetas `v*`. Las comprobaciones locales de cada cambio no cambian (ruff, mypy,
  pytest por carpetas, bandit, semgrep, catálogos y gitleaks).
- Consecuencia de seguridad aceptada: el pip-audit y el Trivy nocturnos (ASVS 1.14.3 y 14.2.1) dejan
  de ejecutarse solos. Mientras tanto, pip-audit se pasa en local antes de cada entrega y el flujo
  nocturno se lanza a mano en los cambios mayores. Para volver atrás basta con restaurar `schedule`.
- No cambia ningún ajuste del repositorio en GitHub.

## 2026-12-23 — Ambiguas del mismo día y coste de las propuestas anteriores

- `find_matches` propone los pares a 0 días cuando toda la componente de candidatos se empareja así
  de forma única (SPEC 6.6.2). Descartado: proponer el único par del mismo día de cualquier pata,
  porque una salida con seis entradas iguales, una del mismo día, no da certeza.
- Revisión de seguridad: `older` se guarda en memoria por (tipo, fecha) mientras no cambien los
  movimientos ni las correspondencias (generación de la caché y recuentos), 10 minutos como mucho,
  y se corta a los 3 s (el aviso sale sin número). La pantalla ya no recalcula 30 años en cada visita.

## 2026-12-23 — Depósitos a plazo dentro de una cuenta e intereses

- Un depósito contratado desde la cuenta de ahorro es una ficha unida a la retirada que lo abre y
  al ingreso que lo cierra (SPEC 5.14), no una cuenta nueva: el extracto del banco no tiene otra.
- Tres decisiones aprobadas por el mantenedor, fáciles de cambiar: (1) mientras dura cuenta solo
  el principal, sin devengar intereses (el motor lo trata como un tránsito); (2) el neto cuenta
  como ingreso en la categoría inicial `income.interest`, reutilizada; (3) la retención es
  opcional: brutos escritos en la ficha o un porcentaje de los ajustes, vacío por defecto.
- El saldo de la cuenta sigue siendo el del banco y la conciliación usa el saldo real; lo
  depositado se ve aparte como «En depósito».
- El cierre reutiliza el reparto de las cuotas enlazadas (`LoanSplit.interest_category`) para que
  todos los consumidores de ingresos y gastos cuenten igual sin otra ruta.
- Descartado: una regla persistente de marcado por concepto al importar. Se sugieren las retiradas
  con el concepto de un depósito ya marcado, que el usuario confirma.

## 2026-12-24 — Acceso por adelantado, TIR del periodo y totales de inversiones (0.1.0.dev14)

- Acceso por adelantado (opción A elegida por el mantenedor): un administrador escribe el ID o el
  nombre de usuario de Home Assistant de quien nunca ha entrado. Solo da `viewer`, nunca `admin`,
  y se consume en el primer acceso. Caudal sigue sin leer la lista de usuarios de HA, que exigiría
  el rol `admin` del Supervisor (descartado por riesgo). La concesión por nombre es riesgo aceptado
  (THREAT_MODEL ING-E5); se recomienda el ID.
- «Revocar acceso» baja a `guest` desde una cuenta de administrador, con las reglas de `assign`.
  Siempre queda al menos un administrador, también con revocaciones simultáneas.
- La TIR (XIRR) de menos de un año invertido se muestra la del periodo, (1 + r)^(días / 365) − 1,
  con los días desde el primer flujo; desde un año, la anual. Confirmado por el mantenedor. El
  valor anual del motor no cambia.
- La ganancia latente usa el coste FIFO de lo que sigue en cartera, no los flujos netos. Una sola
  función (`investment_totals`) para Cartera y Resumen.
- Los periodos que empiezan antes de la primera operación no repiten «desde el inicio».

## 2026-12-24: entradas de `admins` que no son nombres corrientes (auditoría de seguridad H4-3)

- Solo liga un administrador nuevo una entrada con letras, cifras, espacios y puntuación.
- Una entrada que 0.1.0.dev14 aceptaba y no cumple esa regla **no impide arrancar**: no liga a
  nadie y queda en el log y en la auditoría por su posición (`role.admin_name_refused`), sin el
  nombre. Un enlace hecho antes de actualizar (`bound_admin_name`) sigue valiendo mientras la
  entrada esté en la opción: una actualización no deja sin acceso a un administrador.
- Lo que dev14 ya rechazaba (vacío, más de 64 caracteres o caracteres de control o formato) sigue
  impidiendo el arranque (`E_ADDON_OPTIONS`).

## 2026-12-24 — Exportar listados, optimización y auditoría en bucle (0.1.0.dev15)

- Exportar: el CSV en español usa «;» y la coma decimal (lo que espera Excel en español); en
  inglés, «,» y fechas ISO. XLSX y ODS llevan fechas y números de verdad. Movimientos exporta todas
  las filas filtradas, con tope de 100 000 (`E_EXPORT_TOO_LARGE`). Cada exportación se audita con
  el formato y el número de filas, nunca con los datos.
- Optimización medida con un hogar inventado (23 000 movimientos, 24 fondos, 5 años de precios):
  la caché de la calculadora del flujo de caja va por fecha de corte y por una generación de
  escrituras de todo el proceso (`write_generation`), así una escritura, también en la misma
  petición, la invalida. Los resultados no cambian (suite completa en verde).
- Auditoría en cinco rondas con tres papeles separados (atacante, experto, desarrollador) contra
  una instancia aislada con datos inventados, hasta una ronda de confirmación sin nada por encima
  de los riesgos aceptados. Los detalles quedan fuera del repositorio; los riesgos aceptados son
  R-19 a R-26 de THREAT_MODEL.

## 2026-12-24 — 1.0.0rc1 privada

- Candidata de 1.0 solo para el mantenedor (elegido por él): desde aquí solo correcciones hasta la
  1.0.0. Nada se publica: ni repositorio, ni imágenes, ni etiqueta.
- La actualización 0.1.0.dev15 → 1.0.0rc1 → 1.0.0 la ofrece el Supervisor: un add-on necesita
  actualizarse cuando su versión instalada es distinta de la del repositorio (`need_update` en
  `supervisor/apps/app.py`), y las tres versiones además van en orden con AwesomeVersion (PEP 440).

## 2026-12-24 — Sugerencias de categoría aprendidas en el propio equipo (1.0.0rc1, aprobado por el mantenedor)

- Modelo propio en Python puro (`app/core/suggest.py`): Bayes multinomial sobre palabras y 4-gramas de la
  descripción y la contraparte, uno por signo del importe. Sin dependencias nuevas, sin listas de comercios y
  sin red. Confianza = margen entre categorías por la fracción del texto que la ganadora ya conoce. Se muestra
  desde 0,60 y se acepta en bloque desde 0,90; mínimo 3 ejemplos por categoría y signo.
- Se entrena con las categorías puestas a mano o por regla (las 50 000 más recientes) y se guarda en memoria
  hasta que se escribe algo de lo que depende (movimientos, categorías, reglas, cuentas, depósitos, cuotas o
  su ajuste): una sesión o un precio no la rehacen.
- Memoria y tiempo acotados ante textos hostiles (vienen de ficheros): rasgos en una tabla hash de tamaño
  fijo, como mucho 150 por texto y 2 millones entre los textos distintos; si no caben, mandan los más recientes.
- Aceptar es una decisión del usuario: la categoría queda `manual` (las reglas no la tocan y sirve de ejemplo)
  con la marca `movement.category_suggested` (migración 0019). No se añade un tercer `category_source`: cambiar
  su CHECK obliga a reconstruir `movement`, a la que hacen referencia muchas tablas.

## 2026-12-24 — Retención de los intereses (1.0.0rc1)

- Los intereses de una cuenta solo se llaman netos si se localiza la retención o el usuario lo dice
  (`account.interest_withholding`: `unknown`, `net`, `gross`; migración 0018).
- Retención localizada: el campo `tax` del movimiento de intereses, o un cargo de la misma cuenta de tipo impuesto
  o de `expense.taxes` (o una subcategoría), sin instrumento, del día del interés a 7 días después, que no supere
  la mitad del interés (para no tomar otro impuesto pagado desde la cuenta). Cada cargo cuenta para un solo interés.
  No se leen los conceptos. Lo localizado prevalece sobre la respuesta; se mira año a año.
- Los depósitos no cambian: su ingreso de vencimiento sigue siendo neto y sus cifras salen de `figures()`.

## Withholding at source (1.0.0rc3, migration 0020)

- Each deposit stores its percentage; the setting is only the default of new ones. The migration copies the setting
  into existing deposits (none if empty or 0), so their figures do not change.
- Rules live in `withholding_rule` (country or account, kind, start date, brackets, per payment or per year and
  institution). Spain is seeded from 2026-01-01 and can be edited or deleted. Brackets are marginal.
- Default of a new deposit: typed value, rule of the account, nothing if the institution is foreign, the setting, the
  country rule (only with a single bracket).
- A usual withholding is within 0.02 or half a point of the income. Choices by hand (`interest_link`) are excluded
  from the automatic matching.

## 2026-12-24 — Sugerencias con más variables y lista de pendientes (1.0.0rc3)

- El modelo sigue siendo Bayes ingenuo en Python puro. A los rasgos del texto se suman hechos del movimiento:
  importe (medias octavas), tramo de cinco días del mes, día de la semana, recurrencia, cuenta y entidad, cada uno
  con su peso. Deciden entre categorías que comparten texto; no sugieren nada por sí solos (la familiaridad mira
  solo el texto).
- Recurrencia: `recurring_movements` (`app/core/calc/recurring.py`) aplica las reglas mensual, trimestral y anual a
  toda la historia, agrupando por contraparte o concepto sin números, signo y tramo de importe (tolerancia del
  10 %), para hallar una cuota fija entre pagos puntuales al mismo destinatario. No mira la categoría.
- La explicación son recuentos y sí/no del modelo; no muestra textos de otros movimientos.
- «Pendiente» es sin categoría y sin decisión: una categoría quitada a mano no vuelve a la lista.
- La regla de «Hacer siempre así» usa el tramo de palabras sin números más largo (comparación literal), sin filtrar
  por cuenta salvo que se elija, va la última y solo rellena pendientes. La propuesta y el recuento van por POST
  para que el texto no quede en ninguna URL.

## 2026-12-24 — Copia en frío del add-on (1.0.0rc2)

- **Fallo:** el Supervisor aplica `backup_exclude` con `PurePath.match` sobre la ruta completa, que casa por la
  derecha: `caudal.db` excluía también `snapshot/caudal.db` y las copias de HA no llevaban base de datos. Además,
  con el add-on parado no se ejecuta `backup_pre`, así que tampoco había instantánea.
- **Decisión:** `backup: cold` y `backup_exclude: ["tmp/*"]` (SPEC 11 lo permite). El Supervisor para el add-on y
  copia `/data` entero; si el proceso murió sin cerrar, el `-wal` va en la copia. Precio: unos segundos sin servicio
  en cada copia. Se descartó seguir en caliente renombrando la instantánea: seguía sin cubrir el add-on parado.
- `dbtool.py` se mantiene para la copia en caliente de la imagen independiente; `restore` borra además el `-wal` y
  `-shm` huérfanos de una base borrada.
- **Copia previa a migrar** (`app/db/premigrate.py`): cada revisión de Alembic se confirma por separado (medido: un
  fallo en 0020 deshace su DDL, pero deja 0019 aplicada). Con migraciones pendientes se escribe
  `pre-migration/caudal-<rev>.db` (API de copia, `integrity_check`, se guardan 2) y, si algo falla, se repone con la
  misma API (una transacción, incluido el WAL) y no se arranca. Entra en las copias de HA; el borrado total la elimina.
- **Base perdida:** con `secret.key` o `pepper.key` y sin `caudal.db` no se arranca (`E_DB_MISSING`); la base se crea
  antes que las claves para que un primer arranque interrumpido no quede bloqueado. Empezar de cero: reinstalar el
  add-on o borrar el volumen (no se añade ninguna opción).

## RC2: comprobación con el banco, pendientes y desplazamiento en Safari

- Las cifras tecleadas del banco se guardan como una instantánea de posiciones manual (`import_batch_id` nulo),
  parcial, una por cuenta y día; no hay tabla ni migración nueva y se resuelven como las de un fichero.
- El aviso de comprobación (ajuste `bank_check_months`, 3 por defecto, 0 = sin aviso) y «No hace falta» de la
  posición de apertura (`opening_step_skipped`) son ajustes.
- La bandeja de pendientes se calcula con el resumen en caché (`app/wealth/attention.py`); en la demo grande añade
  unos 20 ms de mediana.
- Safari dentro de un marco (Ingress) dejaba a veces sin desplazamiento una página larga hasta redimensionar;
  reproducido con el WebKit del sistema, relacionado con `container-type` en `.stat`. Se corrige con
  `html { overflow-y: scroll; }`, que conserva el ajuste de las cifras largas.

## Rendimiento de rc3 sin cambiar cifras

- Lo que se repetía entre peticiones (estado de las conciliaciones, informe de una instantánea, libro y calculador
  de la página de comprobación, escenarios de la previsión) se guarda en `app/db/generation_cache.py` hasta la
  siguiente escritura de este proceso (`write_generation`), como ya hacía el resumen. Las cifras de cada periodo de
  una cuenta se guardan junto al calculador del resumen y se descartan con él.
- Las instantáneas con la misma fecha y las mismas cuentas enlazadas comparten libro y calculador.
- No hace falta migración ni índice nuevo: el coste estaba en releer y recalcular, no en una consulta lenta.
- Los digests de `tests/core/test_suggest_golden.py` se calcularon con el código anterior: el clasificador y la
  detección de recurrencias dan las mismas respuestas.

## 2026-12-24 — 1.0.0rc3, primera ronda de auditoría

- **Generación de escritura:** solo cuenta lo que escribe datos; quedan fuera `app_user`, `user_session`, `ha_user`,
  `ha_grant`, `audit_log`, `provider_usage` y las claves de `setting` de acceso (`app/db/engine.py`). Es una lista de
  exclusión a propósito: una tabla nueva invalida por defecto.
- **Copia previa a migrar:** solo la última (antes 2), fuera de las copias de HA, borrada 30 días después del primer
  arranque correcto (anotado en `setting.premigration_clean_start` con la fecha de modificación de la copia).
- **Claves perdidas:** «usuarios» incluye `app_user` y `ha_user`; también cuenta `provider_keys.json`.
- **Reglas de retención:** el límite de 200 cuenta calendarios (ámbito, tipo y fecha), incluidos los de la migración.

## 2026-12-24 — 1.0.0rc3, segunda ronda de auditoría

- **Instantáneas (sustituye la restauración automática de F5-M2):** el punto de entrada del add-on ya no ejecuta
  `dbtool.py restore`: ninguna copia del add-on llegó a llevar la base de datos en `snapshot/`, así que una encontrada
  allí es antigua. Sin `caudal.db` y con `snapshot/caudal.db` no se arranca (`E_DB_MISSING`), en los dos modos;
  restaurarla es siempre un acto explícito. El add-on borra la heredada tras un arranque correcto.
- **Exención de `setting`:** por la forma de la sentencia (una clave), no por los parámetros.
- **Rutas `writes=False`:** las que no cambian ninguna cifra (acceso, usuarios, exportaciones, vistas previas).
- **«Sugerida»:** se puntúa solo el movimiento asignado con el modelo ya entrenado, aunque haya cambios posteriores.

## 2026-12-24 — 1.0.0rc3, tercera ronda de auditoría

- **Reintento del borrado de copias:** la marca guarda la hora del borrado y las carpetas que faltan; solo se borra lo
  escrito hasta esa hora. No se usa `ctime`: el add-on hace `chown -R` de `/data` en cada arranque. Residual: un
  salto del reloj hacia atrás después del borrado podría borrar una copia posterior.
- **Claves sustituidas:** (la construcción queda sustituida en la cuarta ronda) `key_check.secret` y `key_check.pepper` en `setting` (HMAC-SHA256 de un texto fijo). Son
  ajustes internos: no se exportan ni invalidan cachés. El primer arranque tras actualizar solo los anota; como con
  las claves ausentes, una base sin usuarios ni claves de proveedor acepta otras sin preguntar.
- **Copias de 1.0.0rc1:** se comprobó en el Supervisor que el patrón `caudal.db` excluía también
  `snapshot/caudal.db`. No hay nada que recuperar y la documentación no sugiere restaurarlas.

## 2026-12-24 — 1.0.0rc3, cuarta ronda de auditoría

- **Valores de comprobación de claves:** `key_check2.*` = SHA-256 de `caudal-key-check\0` seguido de la clave. Con
  HMAC, el valor de `pepper.key` era el prehash de una contraseña concreta, y las contraseñas admiten cualquier
  carácter, también NUL. Las filas `key_check.*` de las compilaciones de prueba se borran al arrancar sin compararlas.
- **Borrado total:** `WIPE_KEPT` enumera lo que se conserva. Las reglas de retención de un país son ajustes y se
  quedan; las de una cuenta se borran.
- **Residuales del reintento:** además del salto del reloj hacia atrás, un reloj adelantado cuando se escribió una copia
  (placas sin reloj antes de NTP) y corregido antes del borrado la deja si no se pudo anotar; una instantánea de
  `dbtool.py` en curso durante el borrado puede terminar después con datos anteriores.
- **Versión mínima de Home Assistant:** `homeassistant: "2026.7.0"` en el add-on; en Core anteriores no se instala ni
  se actualiza.

## 2026-12-24 — 1.0.0rc3, quinta ronda de auditoría

- **Versión:** rc3 no se ha entregado; lo corregido en las auditorías se funde en su entrada del CHANGELOG.
- **Consulta al Supervisor:** `asyncio.run` con `asyncio.timeout` sobre toda la llamada (se llama siempre desde hilos).
  La cancelación cierra la conexión. Se descartó un hilo auxiliar, que quedaría vivo leyendo.

## 2026-12-25 — 1.0.0rc6: aceptar en bloque las participaciones calculadas

- `declared_position.accepted_bulk` (migración 0021, con vuelta atrás) distingue las líneas aceptadas de las
  escritas. La marca va por línea: una misma comprobación puede tener de las dos.
- El botón no pregunta ni pisa: una cifra escrita (ahora o guardada el mismo día) se conserva y se cuenta.
- La petición lleva las cifras que se veían; si en la fecha indicada Caudal calcula otras, no se escribe nada
  (`E_CHECK_CHANGED`). Así nadie acepta una cifra que no ha visto.
- El efectivo no se rellena: se pidió solo para las participaciones.

## 2026-12-25 — 1.0.0rc6: perfiles del mantenedor en el catálogo y especificidad de `match`

- **Perfiles del mantenedor (decisión del mantenedor del 2026-12-25):** el catálogo admite los perfiles que el propio
  mantenedor usa con sus entidades. Los entrega él, sin datos personales; un agente solo prepara la carpeta (nombre,
  `meta.yaml`, muestra inventada y `expected.json`) y no mira `private/`. El hook de `private/denylist.txt` sigue
  activo: si bloquea un commit, decide el mantenedor. Sustituye lo dicho en D-17 y COM-I3 el 2026-12-20.
- **Especificidad de `match` (COM-S1, aceptada por el mantenedor el mismo día):** además de 3 cabeceras no
  genéricas o una celda ancla, vale con 2 cabeceras distintas con una no genérica, o con 4 cabeceras distintas en
  una fila de cabecera fija. Los extractos suelen llevar el nombre de la entidad solo como imagen, así que no hay
  celda propia que exigir. El riesgo es bajo: los perfiles del catálogo se añaden a mano, entran `unverified` y no se
  proponen hasta verificarlos, y la vista previa es obligatoria. Si dos perfiles encajan, el usuario elige.
- **Cruce de muestras:** sigue rechazando (no solo avisa) que un perfil se proponga para la muestra de otro. Los seis
  perfiles iniciales no se cruzan; si llega un banco con cabeceras, fila y tipo idénticos a otro, se revisará entonces.

## 2026-12-25 - «Preparar para la comunidad» (1.0.0rc6)

- La carpeta del catálogo se genera solo a partir del perfil (`app/imports/community.py`), nunca de ficheros
  ni movimientos, y solo se entrega si `check_folder` (el mismo de CI) no encuentra nada. Es una descarga:
  la aplicación no envía nada.
- Una estructura que no se puede reproducir con garantías se rechaza; no hay zip parcial.
- Los escritores XLS/XLSX pasan de `demo/binfmt.py` a `app/imports/binfmt.py`, porque la imagen solo lleva
  `app/`. Sustituye a la nota de D-21 sobre que la app no los usa.

## 2026-12-25 - «Buscar perfiles nuevos» (1.0.0rc6): autenticidad por HTTPS a una dirección fija

- **Opción A, elegida por el mantenedor:** se confía en GitHub por HTTPS a una dirección fija en el
  código, sin clave de firma. Condiciones del mantenedor: que colar un perfil sea lo más difícil
  posible y que sea imposible inyectar código con un perfil.
- Consecuencias: quien controle la cuenta de GitHub controla lo que se ofrece (no lo que se instala:
  todo entra a mano y `unverified`). La cuenta necesita 2FA y el repositorio los ajustes de
  `docs/RELEASE.md`. Una firma sin conexión se podrá añadir después sin cambiar el formato del índice.
- La caché es un único fichero JSON, para que ningún nombre venido de la red forme parte de una ruta.
- El `sha256` es obligatorio al añadir un perfil descargado: se añade lo que se vio.
- Pendiente: confirmar `CATALOG_SOURCE` al crear el repositorio público.

## 2026-12-25 - 1.0.0rc6: correcciones de la revisión de seguridad del catálogo

- **Fórmulas en la muestra:** no se pueden neutralizar con un apóstrofo (dejaría de casar con su perfil), así que
  se rechazan. Es fórmula lo que empieza por TAB, CR, `=` o `@`, o por `+` o `-` sin ser una cifra con signo
  (se admite `-` solo, la marca de «sin valor»). Se mira también tras `;`, `,` y tabulador dentro de la celda,
  porque una hoja de cálculo con otro separador la parte ahí.
- **Cruce de lo descargado:** Caudal compara cada perfil descargado con las muestras de la imagen. No se hace lo
  inverso: no se descargan muestras.
- **Caché perezosa:** se valida al usarla por primera vez, en un hilo, y no al arrancar. Se descartó bajar los
  límites (no quita la espera) y validar en segundo plano (añade un estado intermedio).
- **Textos parecidos:** en lo descargado se rechaza lo que no es estable en NFKC (salvo º, ª y …) o mezcla latino
  con cirílico o griego.
- **CI:** `community-profiles` vuelve a ejecutarse en los PR que tocan el catálogo, sin secretos y con
  `contents: read`. Es la excepción a lanzar las pruebas de GitHub a mano.

## 2026-12-25 - 1.0.0: pruebas de GitHub al ser público

- En un repositorio público los ejecutores estándar no gastan minutos, que era el motivo de la decisión del
  2026-12-23. `ci.yml` vuelve a ejecutarse en cada PR y `nightly.yml` cada noche; los dos siguen pudiendo lanzarse a
  mano. Sin esto, un PR de fuera solo pasaría la comprobación de perfiles.

## 2026-12-25 - 1.0.0: coste del emparejador de retenciones

- `match_withholdings` se calcula también al abrir el Resumen y comparaba cada interés con todos los cargos de la
  cuenta: con 3.000 intereses y 3.000 cargos en un solo día, 16 s. Ahora busca el cargo más parecido en una lista
  ordenada por importe de cada día, y el más antiguo en un árbol de mínimos por fecha: menos de 1 s.
- La regla no cambia. Una prueba con datos al azar compara el resultado con la regla escrita de forma directa.
- No se pone un tope de candidatos: dejaría sin emparejar cargos correctos sin decirlo.

## 2026-12-25 - 1.0.0rc7: aviso de intereses y retenciones que no cuadran

- **Dónde:** solo en cuentas con la retención cobrada aparte (alguna localizada en el año) o, si no hay ninguna, por un
  interés con un cargo que parece su retención en otra categoría. Nunca en las que el usuario ha respondido «neto» o
  «en bruto», aunque aparezca una retención: en las cifras prevalece la retención, en el aviso la respuesta.
- **Tolerancia:** medio céntimo sobre la retención exacta sin redondear, para que el redondeo del banco, hacia arriba
  o hacia abajo, no avise. Es más estricta que la de «Retención inusual» (0,02 o medio punto), que sirve para
  reconocer cargos. Se compara en la divisa de la cuenta: el cambio de otro día no es un descuadre.
- **Un solo cargo para dos intereses** del mismo día: cuadran juntos si la suma cuadra, con medio céntimo por interés.
- **Resuelto:** lo que el usuario decide en `interest_link` (un cargo, o ninguno) no vuelve a avisar. No hace falta
  migración. El impuesto escrito en el propio movimiento se da por bueno. Lo resuelto suma igual en lo esperado y en
  lo localizado, para que la diferencia de la cuenta sea la de los intereses que se listan.
- **Resumen:** este año y el anterior; los más antiguos solo se ven en la pantalla de intereses. Si falta un
  tipo de cambio, el Resumen se abre sin esta línea; el tipo que falta tiene su propio aviso.
- **Cargos de tipo impuesto o comisión** elegidos o emparejados: en la ficha de la cuenta cuentan como impuesto en la
  fecha de su interés, igual que en la pantalla de intereses.
- **Límites conocidos:** un cargo para tres o más intereses del mismo día no se empareja (supera la mitad de cada uno,
  regla de la 0.1.0.dev15) y avisa; «¿Es un depósito?» solo descarta retenciones emparejadas de los cuatro años más
  recientes de cada página de movimientos; la lista de cargos que se pueden elegir (solo en la lista de cada interés)
  crece con el cuadrado de los movimientos de un mismo mes, sin efecto con volúmenes de un hogar. Un
  interés de tipo `interest` con comisión propia sale en la ficha sin restarla del bruto, y uno sin categoría sale en
  la ficha y no en la pantalla de intereses.

## 2026-12-26 - 1.0.1: fecha valor

- **Criterio del mantenedor:** la fecha contable sirve para el orden del extracto, la conciliación y el control; la
  fecha valor, para el saldo efectivo, los intereses y el Presupuesto. Vale también si es posterior a la contable. Sin
  fecha valor, la del movimiento. También si las dos distan más de un año (366 días): es un error del fichero, y
  empezaría el histórico de la cuenta en esa fecha.
- **Una sola definición** (`balance_date()`), en la carga del libro y no en cada cálculo, para que cuenta, Resumen,
  gráfica y previsión no puedan discrepar. No cambia ninguna fecha guardada ni la huella de duplicados.
- **Solo efectivo:** las compras y ventas de valores siguen en su fecha de operación, que es la del precio y la del
  coste FIFO.
- **Sin migración de esquema.** La caché diaria se calculó con el criterio anterior: se vacía una vez al arrancar, con
  una versión guardada en `setting`. Es un dato derivado; los movimientos no se tocan.
- **Efecto visible:** algún movimiento de fin de mes puede cambiar de mes en el Presupuesto. Va en las notas.

## 2026-12-26 - 1.0.1: lo previsto que llega antes de su fecha

- Un movimiento enlazado y ya en el saldo **liquida** su fecha. Se decide al leer, a partir de los enlaces que ya
  existían, así que los enlaces hechos con la 1.0.0 se corrigen solos al actualizar.
- Sin enlace, Caudal no puede saberlo: la Proyección avisa y enlaza la propuesta. No se enlaza nada solo.
- **«Ya cobrado / Ya pagado»** relaja las condiciones del enlace, porque elige una persona: solo exige el sentido y 62
  días. La ventana de las propuestas automáticas sigue en 7 días.
- **Partida que repite una cuota:** el aviso solo sale en Previsión, porque solo le atañe a ella. «Son gastos
  distintos» se guarda en `setting` como pares de identificadores; no exige migración y se puede deshacer.

## 2026-12-26 - 1.0.1: categorías

- **Protegidas:** las que el código busca por su clave (`expense.taxes`, `expense.bank_fees`, `expense.loan_interest`,
  `income.interest`, `internal.own_assets`) no se pueden archivar. Renombrarlas no afecta, porque se buscan por la clave.
- **Borrar** solo las propias y sin ningún uso, comprobado en la misma transacción que borra. SQLite podría volver a dar
  el id de la última borrada: se evita con el máximo del registro de auditoría, para que un enlace guardado no apunte a
  otra categoría.

## 2026-12-26 - 1.0.1: semgrep con dependencias propias

- semgrep 1.190 fija `mcp` 1.29.0 y `wcmatch` 8.x, con avisos de seguridad publicados. Se sustituyen con
  `.github/tools/overrides-semgrep.in` (`mcp` 1.30, `wcmatch` 13). Solo es una herramienta de las pruebas: no va en
  Caudal. Quitar el fichero cuando semgrep los actualice.

## 2026-12-26 - 1.0.2: posibles duplicados

- **Preguntar, no decidir.** Un banco puede cambiar la puntuación del texto entre dos extractos. Quitarla de la huella
  cambiaría las guardadas y uniría sin avisar movimientos que son distintos. Se compara aparte y decide el usuario.
- **Memoria por huellas, no por textos** (`import_same_row`): no añade datos personales en reposo. Remite a la huella del
  movimiento y no a su id, porque una correspondencia puede retirarlo y devolverlo con otro. Si el movimiento ya no está, la
  memoria no cuenta: nunca se pierde una fila nueva por una respuesta antigua.
- **Fuera:** los movimientos escritos a mano no tienen huella, y tampoco los detectan los duplicados exactos.

## 2026-12-26 - 1.0.2: comprobar una cuenta con dos fechas

- El saldo escrito vale por fecha valor o por fecha del movimiento, porque cada banco enseña uno. Un extracto importado
  sigue solo por la fecha del movimiento, que es el criterio de la conciliación.

## 2026-12-26 - 1.0.2: nombres de categoría parecidos

- Solo al crear, y solo pregunta. Se compara sin acentos, plurales ni palabras pequeñas, con una errata (dos en nombres
  largos), o cuando un nombre es el principio del otro y sigue «y». Las cifras distintas son nombres distintos. Una
  subcategoría se compara con sus hermanas, porque «Otros» se repite en cada categoría.

## 2026-12-27 - 1.1, etapa 1: foto de cifras y pantallas lentas

- **Foto de cifras.** `tests/golden` guarda lo que calculaba la 1.0.2 con dos hogares inventados. La cambia solo
  `scripts/update_figures.py`, y solo cuando una etapa declara qué cifra cambia y por qué. El hogar de diez años va en las
  pruebas lentas. Los dos ficheros de la foto son una excepción de `check_versioned_extensions.py`.
- **Resumen en frío.** Con diez años y 40.000 movimientos, la primera visita a `/` después de escribir un dato sigue por
  encima de 3 s (de 4,5 a 6 s en la máquina de trabajo; las siguientes, menos de 0,1 s). Reúne en una visita el libro entero,
  los valores diarios, la conciliación de cada cuenta y el ahorro. Bajar más pide conservar resultados parciales entre
  escrituras, con el riesgo de enseñar una cifra anticuada, y se deja así. Las otras tres pantallas lentas ya no lo son.
- **SQLAlchemy 2.1** ya no instala `greenlet`, que Caudal no usa: sale de los avisos de licencias.
- **Pruebas en GitHub.** Las de `tests/api` pasan a un trabajo propio, sin medir cobertura: el principal llegaba a 78 de sus
  90 minutos. El mínimo de cobertura de `app/core/calc` lo siguen midiendo las demás.

## 2026-12-27 - 1.1, etapa 2: movimientos y categorías

- **Foto de cifras.** Con la migración 0023 cambian textos y ninguna cifra: `expense.taxes` se llama «Impuestos y tasas» y
  las listas de categorías traen las siete nuevas. Comprobado al rehacer la foto con el nombre anterior: los informes y las
  propuestas del hogar de diez años salieron idénticos a los de la 1.0.2.
- **Vuelta atrás de la 0023.** Una subcategoría de fábrica nueva que tenga nombre propio o algo asignado se queda como
  propia; las demás se borran. Así bajar de versión no deja movimientos sin categoría.
- **Auditoría de contrapartes.** Se audita el grupo y cada unión, separación o descarte como una sola acción. Las claves de
  texto no van en el registro.
- **Primera subcategoría.** Si quien llama no dice qué hacer con lo que ya tiene la principal, no se mueve nada
  (`later`). La pantalla pregunta siempre que haya algo que mover.
- **Reglas sin subcategoría.** Una regla que apunta a una principal con subcategorías sigue ganando y no asigna nada: lo que
  encaja queda pendiente y no pasa a la regla siguiente, para que el orden de las reglas no cambie de significado.
- **Intereses con subcategorías.** Las subcategorías de «Intereses de cuentas» cuentan como interés en la pantalla
  Intereses.
- **Grupos dentro de grupos.** Al juntar dos grupos, los dos quedan guardados dentro del nuevo (`parent_id`), para que
  deshacer la unión devuelva exactamente lo que había. Solo cuenta el de fuera.
- **Extraordinarios.** Cada gasto se compara con los 12 meses completos anteriores a su propio mes, y no con los de hoy: si
  no, al ver tres años, un alquiler de hace dos parecería extraordinario. Un mes sin gasto cuenta como cero desde el primer mes con datos. Lo habitual se calcula con todas
  las cuentas seguidas. Sin categoría no se propone nada. La lista enseña como mucho 50. Con el filtro puesto, qué gasto es
  fijo se sigue decidiendo con todos los movimientos y solo cambian las sumas.
- **Tasa de ahorro.** El informe acaba en el último mes completo, también en JSON y en la exportación.
- **Parecido de contrapartes.** Umbral de 0,75: en el juego de textos inventados, las parejas que deben unirse puntúan 0,79
  o más y las que no, 0,67 o menos. Topes: 5.000 textos, 500.000 comparaciones, 200 textos por grupo y 30 propuestas en
  pantalla. En un libro con muy pocos textos una pareja corta puede quedarse por debajo y no proponerse; se junta a mano en la
  misma pantalla.
- **Total de lo filtrado.** Lo clasificado en una categoría interna cuenta como traspaso entre cuentas propias. Se suma en `Decimal` y no en SQL, por exactitud. Con 40.000 movimientos y sin filtro, la lista
  pasa de 0,06 a 0,3 segundos.
- **Observaciones y marcas al deshacer.** Un emparejamiento o un saldo inicial movido que se deshace devuelve la
  observación y la marca que tenía la línea.

## 2026-12-27 - 1.1: primera visita al Resumen, parte 1

- **Una sola lectura de los movimientos.** Corrige la decisión anterior sobre el «Resumen en frío»: buena parte de la espera
  no pedía guardar resultados entre escrituras, porque dentro de una misma visita se leían los mismos movimientos varias
  veces. Las conciliaciones y el ahorro usan ahora el cálculo de hoy del propio Resumen, sin ninguna caché nueva.
- **Las conciliaciones van por fecha del movimiento** y el Resumen por fecha valor. El libro por fecha del movimiento se
  obtiene del otro leyendo solo los movimientos con las dos fechas distintas (`by_movement_date`). Si al hogar le falta un
  tipo de cambio, o la fecha pedida es posterior a hoy, se calcula cuenta a cuenta, como antes.
- **Dos excepciones, que se leen como antes.** Una pareja de cuentas que anota de distinta forma la división de un mismo
  valor, y un traspaso en grupo con movimientos antes y después del día comprobado. En ellas, lo de otras cuentas o lo
  posterior sí cambia las participaciones de ese día. Las encontró la revisión, no la primera prueba al azar, que no tenía
  divisiones ni grupos; ahora sí los tiene.
- **Se pide el cálculo sin tener abierta una conexión.** Quien espera con una puede dejar sin ninguna a quien calcula.
- **Se comprueba contra el camino antiguo**, que sigue en el código: `tests/imports/test_household_books.py` genera hogares al
  azar y exige el mismo resultado por los dos.
- **Descartado:** sumar en SQL (los importes son texto y SQLite los pasaría a coma flotante) y añadir índices (sin mejora
  medible).

## 2026-12-27 - 1.1: primera visita al Resumen, parte 2

- **Rellenar los valores diarios no es un cambio de datos.** Guarda lo que el cálculo en curso acaba de dar, y contaba como
  escritura: descartaba ese mismo cálculo y la segunda visita volvía a esperar. Ahora no cuenta.
- **La marca va en cada sentencia del relleno (`DERIVED_ROWS`), no en las tablas.** Vaciar esos valores (`invalidate_cache`,
  `clear_cache`) sigue descartando lo calculado, porque entonces sí ha cambiado un dato. Sin eso, un cálculo hecho entre
  guardar un movimiento y vaciar sus valores se quedaría con cifras antiguas. Hay una prueba de cada caso.
- **Un relleno a medias sí cuenta.** Si hay tantos días que una visita no los completa, la siguiente sigue, como hasta ahora.
- **Recolector de basura de Python.** `app/__main__.py` sube sus umbrales: con los de fábrica gastaba cerca de 0,8 s de cada
  cálculo grande buscando ciclos entre objetos que siguen en uso. La memoria máxima medida no sube.

## 2026-12-27 - 1.1: primera visita al Resumen, parte 3

- **Los sensores usan el cálculo del Resumen.** Un minuto después de cada cambio, MQTT volvía a leer y calcular todo por su
  cuenta. Ahora pide el mismo cálculo; si falta un tipo de cambio lo hace aparte, como antes.
- **Si dos lo piden a la vez, calcula uno y el otro espera** (`SummaryService._building`). Lo que se escriba mientras tanto
  sigue descartando ese cálculo.
- **Rentabilidad del año.** El Resumen la obtiene de los valores diarios guardados, con cuatro decimales, y el sensor ahora
  también: cambia en la octava cifra y se publica con dos. Los demás datos son exactamente los mismos.

## 2026-12-27 - 1.1, etapa 3: presupuesto, anticipos y préstamos

- **`loan.opening_fee` se queda, siempre vacía.** La comisión de apertura pasa a la lista de gastos del préstamo. Quitar la
  columna obligaría a rehacer `loan`, y al borrar la tabla antigua SQLite dispararía los borrados en cascada de eventos,
  tipos y vínculos. Una columna sin uso es mejor que ese riesgo.
- **Los vínculos de amortizaciones guardan el evento** y no el número de la cuota anterior, porque puede haber varias entre
  dos cuotas. `loan_event` pasa a AUTOINCREMENT para que un vínculo no apunte nunca a otro evento.
- **Vuelta atrás de la 0024.** Se niega antes de tocar nada si la versión anterior no puede guardar lo que hay:
  amortizaciones entre cuotas o con varios cargos, y gastos que no son la comisión de apertura. Los anticipos y el
  presupuesto se pierden, porque antes no existían.
- **Carencia posterior a la firma (cambia cifras).** Hasta la 1.0.2, al terminar una carencia que no empezaba en la firma la
  cuota no se recalculaba, contra 5.13.4, y la última acumulaba lo que faltaba. Se corrige por decisión del mantenedor. Es el
  único cambio en préstamos ya creados; los demás son idénticos, comprobado con 600 préstamos al azar.
- **Anticipos: lo que sigue como lo tiene el banco.** El patrimonio financiero y su gráfico, el reparto por clase y por
  entidad y las rentabilidades no descuentan el dinero ajeno; el patrimonio neto, su reparto por titular y la liquidez de la
  Previsión, sí. En MQTT pasa lo mismo: `net_worth` es el financiero y `net_worth_total` lo descuenta. La rentabilidad (TWR)
  pondera toda entrada y salida de una cuenta, también la de un anticipo, y puede moverse algunas milésimas.
- **Anticipo que deja de sumar cero.** Se enseña abierto y con aviso desde ese momento, y se guarda como abierto en el
  siguiente cambio: una lectura no escribe.
- **Estimación: qué es especial.** El importe es lo que pasa de la media de los demás meses. Un mes que se ha visto dos años y solo
  uno es alto no es especial; una paga extra sí se pregunta si la última lo fue. Los de una categoría piden 12 meses de
  historial; los de un pagador, no. Lo que se repite dos años no es extraordinario.
- **Contestar «no se repite»** devuelve el gasto a lo habitual o a Imprevistos. Una paga extra rechazada queda fuera. Lo
  extraordinario del mes en curso va a la línea de Imprevistos, y el especial pendiente baja con la curva y con lo gastado por
  encima de lo habitual.
- **Nada se cuenta dos veces.** Una partida se reconoce por su enlace, por su contraparte o porque Previsión propondría enlazarla;
  si no tiene enlace ni contraparte, ver el punto siguiente. Un cargo sin enlazar como la cuota (1 %, día parecido)
  es el pago del préstamo.
- **Una partida sin contraparte ya no cubre toda su categoría** (cambia la regla de 5.8.2, solo en la estimación). Una paga extra
  anual en «Nómina» borraba el sueldo, y un gimnasio de 60 € borraba 200 € de ocio. Ahora sustituye al cargo repetido que más
  se le parece y, si es mensual y no hay ninguno, resta su importe de lo habitual de la categoría. Lo que se pierde: si es un
  gasto nuevo de verdad, el primer año la estimación se queda corta en su importe; con la contraparte puesta no pasa.
- **Aceptado y además planificado.** De un mes especial aceptado se descuenta lo que después tiene fecha propia. Lo que ya estaba
  aparte al contestar no se descuenta, salvo que su importe sea casi el mismo.
- **Un habitual aceptado que luego es un recibo** se cuenta dos veces hasta aceptar la propuesta de cambio, que solo aparece si
  pasa de 20 €. Se deja así: lo aceptado no lo cambia Caudal.
- **Un solo análisis por cambio de datos.** La estimación, el ritmo de cada mes y la lista de repetidos lo comparten, y si dos lo
  piden a la vez calcula uno y el otro espera. Lo que recorre partidas y cargos usa índices por fecha e importe, con un tope de
  parejas: con 100.000 movimientos inventados el peor caso queda en unos 10 s.
- **Series.** El mes en curso no crea ni rompe ninguna, y no terminan mientras su cuenta no esté cargada. «Voy a cancelarla»
  sigue contando hasta que deja de cobrarse.
- **Previsión** toma del ritmo solo lo que queda del mes en curso. Más allá de 12 meses, partidas y préstamos siguen su propio
  calendario. Lo habitual nunca baja de 0, y una cuenta archivada cuenta como cargada.
- **Suelo de 150 € en los meses especiales de categoría**, el mismo que en extraordinarios y pagas (hay que pasar de 150, no
  llegar). El «Posible anual» sigue en 50 €.
- **Último mes sin cargar.** No entra en la ventana: un mes a medias bajaría lo habitual. Como mucho dos meses, para que una cuenta
  abandonada no pare la estimación, y nunca dejando menos de tres, porque entonces no habría ninguna. «Sin cargar» es un hueco
  mayor que el más largo de esa cuenta en 12 meses: exigir datos hasta el último día apartaba sin motivo un mes de cada tres.
- **Se avisa a partir de un 5 % sobre el presupuesto.** Sin margen, casi 3 de cada 10 meses que acababan bien daban un aviso
  falso el día 10; con él, 1 de cada 10 (hogares inventados).
- **Lo que una partida prevista tapa.** Ante la duda, se prefiere sumar de más a quitar un sueldo o un alquiler entero: por
  eso una partida solo sustituye a lo de su clase, desde su primera fecha, y sin contraparte solo con un 10 % de diferencia.
  Un sueldo o un alquiler que cambia más se elige en el formulario, en «A qué sustituye»: es mejor preguntarlo que adivinarlo.
- **Límites que se aceptan en el presupuesto.** Dos ingresos o dos gastos de la misma categoría con menos de un 10 % de
  diferencia (y, si son anuales, a menos de 45 días), sin contraparte ni enlace, se toman por el mismo. Una partida anual
  pagada el mes anterior al suyo vuelve a salir en su mes hasta enlazarla. En un préstamo fuera de la previsión y sin enlazar,
  un cargo casi igual y más cercano a la fecha se toma por la cuota. Una partida mensual pagada con un importe fuera de su margen (60 previstos, 75
  cobrados) sigue pendiente hasta enlazarla. De una amortización anticipada con capital y comisión ya cargados, los
  intereses que falten no se esperan. Con un presupuesto aceptado, una partida mensual nueva se suma entera a su categoría
  hasta que se acepta la propuesta de cambio, que llega el primer mes de la partida y lo corrige. Si la partida ya existía al
  aceptar, no pasa; pero si después se borra o se retrasa, falta su importe hasta que llega el mes en que empezaba. Dos cobros
  al mes con el mismo texto se sustituyen juntos. Una partida anual pagada antes de su mes sigue en ese mes en Presupuesto y Previsión
  no la vuelve a restar: es la excepción a que entre ambos solo haya la diferencia del capital de préstamos y depósitos.

## 2026-12-28 — Etapa 4 de la 1.1: carteras

- **Una posición está en una cartera como mucho.** La clave de `portfolio_position` es la cuenta y el instrumento: así las carteras
  no se solapan y la suma de todas no cuenta nada dos veces.
- **El motor no conoce las carteras.** Recibe las posiciones y su peso en la referencia del ámbito, y con eso salen solas las
  entradas y las salidas. Un traspaso entre dos fondos de la misma cartera no es ni una cosa ni la otra.
- **Los objetivos no se guardan a medias:** o todos vacíos o suman 100. Un instrumento con objetivo, o en una referencia, no se
  puede borrar sin quitarlo antes de ahí.
- **Las simulaciones van por `POST` y no escriben.** Llevan importes, y un importe en una dirección queda en el historial y en los
  registros.
- **OpenFIGI, fuera.** Se estudió para buscar instrumentos por ISIN; no aporta nada a lo que ya hay.
- **Históricos de precios desde un fichero.** Un perfil de precios puede no decir el instrumento: lo pone la pantalla desde la que
  se carga. Los dos perfiles de Investing.com los pidió el mantenedor, que aportó los ficheros; la muestra es inventada y de
  aquellos solo queda la cabecera, que es pública. Como los demás del catálogo, entran sin verificar.
- **«Revisión» no calcula ni elige por su cuenta.** Dice la misma cifra y la misma posición que el informe al que enlaza: en la
  venta, la del orden de cada cuenta; en el resultado, la posición de mayor peso sea ganancia o pérdida.
- **Una aportación mayor que la cartera no se propone.** Deja de ser «la próxima aportación»: no se da la cifra y se enseñan los
  traspasos.

## 2026-12-28 — Etapa 5 de la 1.1: copia cifrada y restauración

- **Formato propio y pequeño** (`docs/BACKUP.md`), con las primitivas que ya trae `cryptography`: ni ZIP ni TAR, que
  tienen nombres, rutas y tamaños que comprobar. Sin dependencias nuevas.
- **El cambio se hace al arrancar**, no con la aplicación en marcha. Un renombrado decide y un diario permite seguir. La
  aplicación se reinicia con `exec` en el mismo proceso, porque el Supervisor no vuelve a arrancar un add-on que termina.
- **Si la instalación restaurada no arranca, vuelve la anterior.** Los ficheros viejos se borran cuando la nueva ya
  atiende peticiones, y con ellos las copias previas a migrar.
- **El esquema se compara con el que crean las migraciones** en esa revisión, por elementos y sin mirar el orden de las
  restricciones, que cambia entre una base nueva y una actualizada.
- **«Vacía»** es sin ninguna fila de las tablas que elimina el borrado total (`app/db/user_data.py`, una sola lista para las
  dos cosas), también entidades, titulares y perfiles: tras borrar siempre queda vacía. No cuentan los tipos de cambio que
  Caudal descarga solo. Usuarios, ajustes y categorías se sustituyen, y la pantalla lo dice.
- **Home Assistant:** siguen administrando los de la opción que ya habían entrado y quien restaura. **De Home Assistant a
  Docker** se quedan los usuarios de Docker y su `pepper.key`.
- **No viajan** las sesiones, los contadores de intentos, los avisos, las importaciones a medias, los host permitidos ni
  `tls/`.
- **Un fichero de claves de proveedores dañado no impide la copia:** queda fuera y la pantalla lo dice.
- **Un solo mensaje** para contraseña incorrecta y fichero dañado; el motivo solo va al registro.
- **Tres arranques sin llegar a atender peticiones y vuelve la anterior.** Si el sistema mata el proceso por memoria nadie puede
  anotarlo y parece un corte de luz: sin contar, Docker reiniciaría sin fin. Se cuenta en `restore/starts` antes de abrir la
  base. Son tres para que uno o dos cortes de luz sigan adelante. Si no se puede anotar (disco lleno), se sigue como antes.
- **Ningún valor de la copia es más largo que los que escribe Caudal**, en todas las columnas de todas las tablas: 4096 bytes, con
  excepciones en `app/backup/database.py`. `test_lengths.py` recorre los modelos y obliga a mirar cada texto nuevo sin límite.
- **La base de datos recibida se abre en un proceso aparte**, con el mecanismo de los lectores de ficheros: 768 MiB en total y
  256 MiB para SQLite. Contar en Python no basta, porque SQLite lee el esquema entero al abrir. Los límites dejan sitio a la
  aplicación dentro de los 1536 MB del ejemplo de compose.
- **La auditoría dice quién restauró.** Si los usuarios que llegan son otros, su número es el de la instalación sustituida y la
  entrada lo dice (`actor_of=previous_installation`): buscar a alguien con el mismo nombre señalaría a otra persona.

## 2026-12-28 — 1.1.1: presupuesto por importe total y recibos con letras

- **El importe de una categoría incluye sus recibos.** La 1.1.0 pedía lo que quedaba aparte de ellos, y nadie piensa así su
  gasto. Lo que un mes tiene de más (un seguro, un mes caro) se suma solo, y solo ese mes.
- **Primero el ahorro, no «te queda».** Enseñar lo que queda por gastar invita a gastarlo.
- **Vasos dibujados con SVG, sin estilos en línea.** La política de contenidos no cambia: la plantilla escribe atributos y el
  servidor hace las cuentas (`app/budget/drawing.py`, puro).
- **Presupuesto y lo que se espera son dos cosas.** El usuario puede poner menos que sus recibos; el cierre y Previsión siguen
  contando con ellos.
- **La conversión va en el arranque y no en la migración**, porque necesita el cálculo. Guarda primero los totales mes a mes en
  la misma transacción que las claves: un corte a medias deja las mismas cifras. Si falla, Caudal arranca y lo intenta otra vez.
- **`text_key` cambia.** Es la única forma de que dos recibos con otro número sean el mismo cargo. Lo guardado con la clave
  vieja se traslada; «No es recurrente» no, porque se dijo de un cargo que parecía único.
- **No se adivina la empresa** si el texto empieza por el número del recibo: juntar dos empresas distintas es peor que preguntar
  de más.
- **Una partida de un mes no cambia los informes.** Sacar un gasto de su categoría vale solo para el presupuesto.

## 2026-12-30 — 1.1.2: precios que no se actualizaban, recibos parecidos e ingresos extraordinarios

- **Un botón vuelve a preguntar.** La regla de una petición al día por instrumento y proveedor es ahora de la tarea diaria.
  Pulsar por la mañana anulaba la descarga de la noche y dejaba sin efecto las demás pulsaciones. El presupuesto del proveedor
  sigue siendo el tope, y al repetir se guardan las peticiones que la tarea necesita. La primera pulsación del día no guarda
  nada: con un plan pequeño, guardar dejaría el botón sin efecto. Lo que ha pedido la tarea se recuerda en memoria: tras un
  reinicio, como mucho, una petición más por instrumento. Si ya ha corrido lo dice entonces su hora, con 30 minutos de margen.
- **Una fuente principal atrasada no impide el respaldo.** Cambia lo decidido en la fase 2: ahora solo se espera al último día
  hábil, que es lo que tarda un fondo en publicar.
- **«Al día» mira la fecha del precio**, y un proveedor desactivado se dice. Que la última petición no fallara no bastaba.
- **Recibos con texto cambiante: preguntar, no adivinar.** El mantenedor pide que Caudal aprenda de cada usuario y no se ajuste a
  un banco. La señal es el importe exacto repetido; las palabras solo descartan. Se descartó un modelo que ajuste sus pesos con las
  respuestas: con pocas respuestas por usuario no se puede comprobar ni explicar.
- **Preguntar pide menos que unir.** La mitad de las palabras basta para una pregunta. Para unir sin preguntar hacen falta todas las
  comunes del grupo, porque un error ahí se guarda solo.
- **Dos cargos iguales en un mes son dos recibos** (criterio del mantenedor).
- **Los ingresos extraordinarios salen del mes en curso**, también del cierre. Se dicen aparte para que el mes cuadre con el banco.
- **Un ingreso variable espera la mediana de 6 meses.** El último podía llevar la paga extra y repetirse todo el año.
- **Lo vinculado a un préstamo no está «sin categorizar»** en ninguna pantalla: una sola condición (`uncategorized_condition`).
