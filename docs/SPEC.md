# Especificación de Caudal

> Versión de la fase 0, redactada por el agente `arquitecto` el 2026-12-19 y revisada el
> 2026-12-20 con las respuestas del mantenedor a las decisiones abiertas (alcance de ingresos y
> gastos, precios automáticos, Portfolio Performance opcional, roles con usuarios de Home
> Assistant, seguridad D-01 a D-11), alineada con THREAT_MODEL y cerrada el mismo día con la
> segunda ronda de respuestas (decisiones 25, 31 y 32; el resto, recomendación por defecto). El
> mantenedor tiene que aprobarla antes de empezar la fase 1. Las decisiones están en
> `docs/DECISIONS.md`; la sección 14 las resume y no queda ninguna abierta. Los identificadores (tablas, columnas, tipos, rutas) van en inglés y la
> prosa, en español.
>
> **Fase 8** (diseño aprobado por el mantenedor el 2026-12-22, `docs/design/phase-8.md`): la
> versión 0.1.0.dev3 (informes, previsión de ingresos y gastos y cuatro vistas nuevas) está
> detallada en 4.2, 5.8, 5.10, 5.11, 5.12, 8.4 ter, 9, 10, 11, 13 (fase 8a) y 14.1; la versión
> 0.1.0.dev4 (edición del fichero en la vista previa) está detallada en 4.2, 6.7, 8.2, 9, 10.2,
> 13 (fase 8b) y 14.1 (amenazas 17–20), dentro del diseño aprobado el 2026-12-22 e
> implementada; la 0.1.0.dev6 (bienes y préstamos) está detallada en 4.1, 4.2, 5.8.5, 5.10, 5.12,
> 5.13, 7.6, 8.4 quater, 8.5, 9, 10.3, 11, 13 (fase 8c), 14.1 (amenazas 21–26) y 15.2, pendiente de
> la aprobación del mantenedor antes de empezarla.

## 1. Objetivo

Seguir el patrimonio de un hogar (cuentas, inversiones, depósitos) de cualquier entidad, con
valoración diaria y rentabilidad real, a partir de ficheros que el usuario importa a mano, y
**controlar los ingresos y los gastos** para saber en qué se gasta, cuánto se ahorra cada mes y
cuánto del crecimiento del patrimonio viene del ahorro y cuánto de la rentabilidad. Ejecución
local; sin conexión con bancos ni servicios de terceros (la única salida de red es la descarga de
precios públicos y tipos de cambio, desactivable).

## 2. Usuarios y escenarios

- **Usuario principal**: una persona o pareja con varias entidades, cuentas conjuntas y
  privativas, fondos indexados y carteras gestionadas.
- **Ritual mensual (≤ 10 min)**: descargar ficheros de cada entidad → subirlos → revisar la
  vista previa y la conciliación → confirmar.
- **Alta de una entidad nueva**: crear un perfil con el asistente sin tocar código, o añadir uno
  del catálogo comunitario (6.5) y verificarlo.
- **Carga inicial** (6.3): importar los extractos y ficheros de operaciones históricos que tenga
  cada entidad, completar con un fichero de posiciones como posición de apertura donde el
  histórico no llegue, y dejar que los proveedores de precios rellenen la serie histórica. Quien
  use Portfolio Performance puede, opcionalmente, partir de su XML.
- **Revisión mensual de gastos (≤ 5 min)**: tras importar los extractos, revisar los movimientos
  sin categoría, ajustar alguna regla y consultar el ahorro del mes.

## 3. Alcance

Incluido en 1.0:

- Entidades, titulares con porcentaje, cuentas (vista, ahorro, depósito, valores, plan de
  pensiones, cartera gestionada, cuenta de fondos), instrumentos (fondos, ETF, ETC, acciones,
  bonos, planes) por ISIN, ticker o código.
- Importación por perfiles (CSV, XLS, XLSX, tablas HTML `.xls`) de operaciones, posiciones,
  extractos y precios, y alta manual. Catálogo de perfiles comunitarios (6.5).
- Importación de ficheros de posición y de extractos de cuenta para conciliar.
- Precios diarios **automáticos** de fondos (por ISIN), ETF, ETC y acciones mediante proveedores
  enchufables con respaldo entre ellos (7), además de precios manuales, por CSV o del fichero de
  posiciones.
- Cálculos: valor, coste FIFO, plusvalía latente y realizada, TWR, XIRR, por cuenta, titular,
  entidad, clase de activo e instrumento; liquidez frente a gastos previstos.
- **Ingresos y gastos** (5.10): categorías de dos niveles, reglas de categorización literales,
  estadísticas mensuales de ingresos, gastos y ahorro, relación del ahorro con el crecimiento del
  patrimonio y una proyección simple presentada como simulación.
- Tres niveles de acceso (`admin`, `viewer`, `guest`) en ambos modos; en Home Assistant, con los
  propios usuarios de HA (9).
- Interfaz web es/en; add-on de Home Assistant (Ingress + MQTT) e imagen Docker independiente.
- Importador de Portfolio Performance como **vía opcional** de carga inicial (6.1); ningún
  criterio de cálculo depende de él.
- Exportación completa de datos (CSV/JSON, con aviso previo; D-03) y de perfiles (YAML). La
  restauración, en la 1.0, es la de la copia de `/data`; restaurar desde la exportación queda
  fuera de la 1.0 (aprobado).
- **Fase 8** (aprobada el 2026-12-22): informes de ingresos y gastos (5.11), previsión de
  ingresos y gastos con tres escenarios (5.8) y vistas de patrimonio por tipo, tasa de ahorro,
  gastos fijos y variables y calendario (5.12) en la 0.1.0.dev3; edición del fichero en la vista
  previa en la 0.1.0.dev4 (6.7) y bienes (inmuebles, vehículos y otros) y préstamos en la 0.1.0.dev6
  (sección 15). Los préstamos dejan de estar «fuera de 1.0» (decisión 28) desde la 0.1.0.dev6.

Fuera de 1.0 (revisar después): PDF, presupuestos por categoría (decisión 24), reparto
de un movimiento entre varias categorías, estadísticas de gasto por titular, fiscalidad (modelos,
FIFO fiscal entre cuentas), varias divisas base, operaciones societarias distintas del
desdoblamiento (ver 14), aplicaciones móviles nativas. **Segundo factor de autenticación: no**
(decisión del mantenedor, D-02; en Home Assistant lo aporta HA).

## 4. Modelo de datos

### 4.1 Convenciones de almacenamiento

| Aspecto | Decisión |
| --- | --- |
| Motor | SQLite 3 en `/data/caudal.db`, modo WAL, `PRAGMA foreign_keys=ON`, `PRAGMA busy_timeout=5000`. |
| Claves | `id INTEGER PRIMARY KEY` (rowid), sin reutilizar (`AUTOINCREMENT` en las tablas con borrado: `movement`, `price`, `audit_log`). |
| Importes y cantidades | **`TEXT` con escala fija**, mediante un `TypeDecorator` de SQLAlchemy (`DecimalText(scale)`). Al escribir: `Decimal` finito, cuantizado a la escala con `ROUND_HALF_EVEN` y serializado como `format(q, "f")` (p. ej. `-1234.5000`). Al leer: `Decimal(texto)`. Se rechazan `NaN`, `Infinity` y valores con \|x\| ≥ 10¹⁵. |
| Entrada de números (límite de seguridad) | Todo número que llega de un fichero, de un formulario o de un proveedor se lee con un analizador propio: ≤ 18 dígitos enteros y ≤ 12 decimales, sin exponente, sin `NaN`, `Inf` ni `sNaN`, con `localcontext` y trampas activas (THREAT_MODEL SUB-T5). Después se aplican el rango de dominio (\|x\| < 10¹⁵) y la escala de la columna. |
| Por qué TEXT | La afinidad `NUMERIC` de SQLite guarda los no enteros como `REAL` (coma flotante de 8 bytes) y pierde exactitud; `TEXT` conserva el valor decimal exacto y es legible en exportaciones. Coste: no se suma ni se ordena por importe en SQL; las agregaciones se hacen en Python con `Decimal` (volúmenes de un hogar: < 100 000 movimientos). |
| Comprobaciones de signo | `CHECK` con `CAST(col AS REAL)` solo para el signo (`> 0`, `>= 0`), que la conversión a coma flotante conserva. Las reglas de detalle se validan en pydantic. |
| Fechas | `DATE` de SQLAlchemy (texto ISO `YYYY-MM-DD`). Son fechas locales de la zona horaria configurada, sin hora. Rango admitido en las fechas que llegan de **ficheros** (perfiles, Portfolio Performance, CSV de precios) y en las de operación del alta manual: 1900-01-01 a hoy + 1 año (THREAT_MODEL SUB-T6); las fechas de operación, además, ≤ hoy + 7 días. Las fechas futuras que introduce el usuario a mano (`account.maturity_on`, `planned_item.first_due` y `until`; antes de la migración 0009, `planned_expense`) admiten hasta hoy + 50 años. Fase 8c: `loan.signed_on` y `asset.acquired_on` van de 1900-01-01 a hoy + 1 año; `loan.first_payment_on` y las fechas de `loan_event` y `loan_rate_period`, hasta hoy + 50 años (y siempre fronteras del cuadro, 5.13); `asset_valuation.on_date` y `asset.sold_on`, ≤ hoy; las cuotas calculadas pueden llegar hasta la firma + 50 años. |
| Ficheros en `/data` | `umask 077`; `caudal.db` y `secret.key` con permisos `0600`; `/data/tmp` con `0700` y ficheros `0600`. Se comprueba al arrancar y, si no se cumple, se avisa. |
| Marcas de tiempo | `TEXT` ISO 8601 en UTC con `Z` (`created_at`, `updated_at`, etc.). |
| Enumeraciones | `TEXT` con `CHECK (col IN (...))` y `StrEnum` en Python. |
| Booleanos | `INTEGER` 0/1 con `CHECK (col IN (0,1))`. |
| Divisas | `TEXT` de 3 letras mayúsculas (ISO 4217), validado contra una lista cerrada en código. |
| Borrado | `ON DELETE RESTRICT` por defecto; las entidades maestras (entidad, cuenta, instrumento, titular) se archivan (`archived_at`) en lugar de borrarse si tienen movimientos. |
| Migraciones | Alembic, una revisión por cambio, reversibles (`downgrade` probado en CI). |

Escalas fijas:

| Magnitud | Escala | Tipo lógico |
| --- | --- | --- |
| Importe en divisa (`amount`, `fee`, `tax`, `cost`, `balance`, `value`) | 4 | `Money` |
| Participaciones (`units`) | 8 | `Units` |
| Precio (`price`) | 8 | `Price` |
| Tipo de cambio (`rate`) | 10 | `Rate` |
| Porcentaje de titularidad (`share_pct`, 0–100) | 4 | `Pct` |
| Tipos de interés, diferenciales, topes e índices tecleados (`*_pct`, `value_pct`; fase 8c) | 4 | `Pct` |
| Punto de una serie de índice (`value_index.value`; fase 8c) | 6 | `IndexValue` |

Los importes de préstamos (principal, amortizaciones, comisiones) y de bienes se guardan con la
escala 4, pero se exigen a céntimos (`E_LOAN_AMOUNT_SCALE`, `E_ASSET_AMOUNT_SCALE` con más de 2
decimales), porque el cuadro se calcula en céntimos (5.13).

Un valor importado con más decimales que la escala **no se redondea**: la fila se rechaza
(`E_SCALE`), porque suele indicar un separador decimal mal configurado. Los valores calculados
(conversión de divisa, reparto de coste) se cuantizan con `ROUND_HALF_EVEN`.

### 4.2 Tablas

Correspondencia con los nombres del borrador: entidad → `institution`, titular → `holder`,
cuenta → `account`, cuenta_titular → `account_holder`, instrumento → `instrument`, precio →
`price`, movimiento → `movement`, posicion_declarada → `position_snapshot` + `declared_position`,
importacion → `import_batch` (+ `import_row`), perfil_importacion → `import_profile`,
gasto_previsto → `planned_expense` (desde la fase 8a, `planned_item`), usuario → `app_user` (+ `user_session`), auditoria →
`audit_log`. Además: `fx_rate`, `account_alias`, `instrument_alias`, `setting`, las cachés
derivadas `daily_account_value` y `daily_flow`, y (revisión del 2026-12-20) `category` y
`category_rule` (ingresos y gastos), `instrument_price_source` (fuentes de precio por
instrumento) y `ha_user` (niveles de acceso de los usuarios de Home Assistant). En la versión
0.1.0.dev2 (fase 7, migración 0008): `movement_match` (traspasos y cargos internos aceptados o
descartados, 6.6). En la versión 0.1.0.dev3 (fase 8a, migración 0009): `planned_item` sustituye a
`planned_expense` (gasto_previsto → partida prevista, de ingreso o de gasto), y se añaden
`planned_link` (enlace de una ocurrencia prevista con su movimiento real) y `forecast_dismissal`
(propuestas de partidas recurrentes descartadas). En la versión 0.1.0.dev4 (fase 8b, migración
0010): `import_grid_row` (celdas leídas y editadas de un lote en vista previa) e
`import_edit_tombstone` (huellas de las filas del fichero corregidas o eliminadas, para que
reimportar el fichero original no duplique nada), más columnas nuevas en `import_batch`,
`import_row` y `movement` (6.7). En la versión 0.1.0.dev6 (fase 8c, migración 0011, **solo añade
tablas** y una categoría): `value_series` y `value_index` (series de índices y sus puntos),
`depreciation_table` (tabla de antigüedad de vehículos), `asset`, `asset_holder` y
`asset_valuation` (bienes), `loan`, `loan_holder`, `loan_asset`, `loan_rate_period`, `loan_event` y
`loan_payment_link` (préstamos), con las reglas de 5.13. El bloque T de la misma versión
(traspasos de valores de 1 a N, 6.8) **sí modifica** tablas existentes: añade
`movement.transfer_value`, amplía `movement_match` y crea `movement_match_leg` (6.8.10). El diseño llamaba `property` y
`property_valuation` a los bienes; pasan a `asset` y `asset_valuation` porque no son solo inmuebles.

Todas las tablas maestras llevan `created_at` y `updated_at` (TEXT UTC, NOT NULL); no se repiten
abajo.

#### `institution` (entidad)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| name | TEXT | NOT NULL, 1–80 caracteres, UNIQUE (sin distinguir mayúsculas: índice sobre `lower(name)`) |
| country | TEXT | NULL, ISO 3166-1 alfa-2 |
| notes | TEXT | NULL, ≤ 500 |
| archived_at | TEXT | NULL |

#### `holder` (titular)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| display_name | TEXT | NOT NULL, 1–40, UNIQUE. Es un alias elegido por el usuario; también se usa en los sensores. |
| sensor_slug | TEXT | NOT NULL, UNIQUE, `[a-z0-9_]{1,32}` (generado a partir del alias y editable) |
| archived_at | TEXT | NULL |

#### `account` (cuenta)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| institution_id | INTEGER | NOT NULL, FK → institution |
| name | TEXT | NOT NULL, 1–80; UNIQUE (institution_id, name) |
| type | TEXT | NOT NULL, CHECK IN (`current`, `savings`, `credit_card`, `term_deposit`, `brokerage`, `fund_account`, `pension_plan`, `managed_portfolio`). `credit_card` (decisión 28): caja propia con saldo normalmente negativo, sin aviso `negative_cash`; las compras son `withdrawal` categorizables y la liquidación mensual desde la cuenta corriente es una transferencia de efectivo emparejada, que no cuenta como gasto. |
| currency | TEXT | NOT NULL, ISO 4217; divisa principal de la caja |
| cash_tracking | INTEGER | NOT NULL, 0/1. 1 = la cuenta tiene caja propia. |
| settlement_account_id | INTEGER | NULL, FK → account; CHECK (settlement_account_id <> id). Si existe, el efecto en caja de los movimientos se apunta en esa cuenta (cuenta de valores asociada a una cuenta corriente). |
| counts_as_liquidity | INTEGER | NOT NULL, 0/1; por defecto 1 en `current`, `savings` y `credit_card`, 0 en el resto |
| track_cashflow | INTEGER | NOT NULL, 0/1; por defecto 1 en `current`, `savings` y `credit_card`, 0 en el resto. 1 = sus movimientos de caja cuentan en ingresos y gastos (5.10). Exige caja propia. |
| number_hint | TEXT | NULL, ≤ 8 caracteres (p. ej. los 4 últimos dígitos); nunca el número completo |
| opened_on | DATE | NULL |
| closed_on | DATE | NULL; CHECK (closed_on >= opened_on) |
| maturity_on | DATE | NULL; solo `term_deposit` |
| archived_at | TEXT | NULL |

Índices: `ix_account_institution (institution_id)`.

Regla: `cash_tracking = 0` y `settlement_account_id` no nulo son incompatibles con
`type IN ('current','savings','term_deposit')`, que siempre tienen caja propia.
`track_cashflow = 1` exige `cash_tracking = 1`.

#### `account_holder` (cuenta_titular)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| account_id | INTEGER | PK compuesta, FK → account ON DELETE CASCADE |
| holder_id | INTEGER | PK compuesta, FK → holder |
| share_pct | TEXT(4) | NOT NULL, CHECK 0 < x ≤ 100 |

Regla de aplicación (no expresable en SQL): la suma de `share_pct` de cada cuenta es exactamente
100,0000. Un reparto que no es exacto a 4 decimales lo decide el usuario explícitamente (p. ej. a
tres partes: 33,3333 + 33,3333 + 33,3334); el formulario propone esa forma, con el resto en el
último titular. Si no se ha asignado ningún titular, la cuenta pertenece al hogar sin reparto y no aparece en
las vistas por titular (se muestra un aviso). En la 1.0 la titularidad no varía con el tiempo (ver 14).

#### `instrument` (instrumento)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| isin | TEXT | NULL, UNIQUE, 12 caracteres con dígito de control válido |
| ticker | TEXT | NULL; validado con `^[A-Z0-9.^=-]{1,20}$` (regla fija en código, no configurable) |
| exchange_mic | TEXT | NULL, 4 caracteres (ISO 10383). Unicidad con índices parciales, porque en SQLite los NULL no colisionan en un UNIQUE: `UNIQUE (ticker, exchange_mic) WHERE ticker IS NOT NULL AND exchange_mic IS NOT NULL` y `UNIQUE (ticker) WHERE ticker IS NOT NULL AND exchange_mic IS NULL` |
| other_code | TEXT | NULL, ≤ 20 (códigos nacionales, p. ej. de planes de pensiones) |
| name | TEXT | NOT NULL, 1–120 |
| kind | TEXT | NOT NULL, CHECK IN (`fund`, `etf`, `etc`, `stock`, `bond`, `pension_plan`, `other`). `etc` = materia prima cotizada (ETC/ETN); su clase de activo por defecto es `commodity`. |
| asset_class | TEXT | NOT NULL, CHECK IN (`equity`, `fixed_income`, `money_market`, `mixed`, `real_estate`, `commodity`, `other`) |
| currency | TEXT | NOT NULL; divisa de cotización |
| pricing | TEXT | NOT NULL, CHECK IN (`auto`, `manual`), por defecto `auto` si hay ISIN o ticker y `manual` en otro caso. `auto` = la tarea diaria lo consulta con sus fuentes confirmadas de `instrument_price_source` (7), solo si tiene posición abierta o `watch = 1`. |
| watch | INTEGER | NOT NULL, 0/1, por defecto 0. 1 = «en seguimiento»: se descargan sus precios aunque no haya posición abierta. |
| archived_at | TEXT | NULL |

CHECK: `isin IS NOT NULL OR ticker IS NOT NULL OR other_code IS NOT NULL OR kind = 'other'`.
La caja no es un instrumento: su clase de activo es `cash`, implícita. (La columna
`price_provider` del borrador desaparece: la sustituye `instrument_price_source`.)

#### `instrument_price_source` (fuentes de precio de un instrumento)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| instrument_id | INTEGER | PK compuesta, FK → instrument ON DELETE CASCADE |
| provider | TEXT | PK compuesta; id de un proveedor registrado en código (7) |
| provider_symbol | TEXT | NOT NULL, 1–40; identificador del instrumento en ese proveedor, validado con la regla fija `^[A-Za-z0-9._-]{1,40}$` y con la regla propia del proveedor, más estricta si la tiene (en código; THREAT_MODEL PRE-T4). Nunca es una URL. |
| priority | INTEGER | NOT NULL, 1–9 (1 = fuente principal); UNIQUE (instrument_id, priority). Las fuentes con prioridad > 1 son respaldos **añadidos explícitamente** por un administrador (THREAT_MODEL D-19). |
| confirmed_at | TEXT | NULL. Fecha en que un administrador confirmó el emparejamiento viendo nombre, divisa y último precio devueltos por el proveedor. **Una fuente sin confirmar nunca se usa**; cambiar `provider_symbol` vuelve a dejarla sin confirmar (PRE-T4). |
| confirmed_by | TEXT | NULL (actor) |
| enabled | INTEGER | NOT NULL, 0/1 |
| last_ok_on | DATE | NULL; fecha del último precio válido recibido |
| last_error | TEXT | NULL; código de error cerrado (`E_PROVIDER_*`), nunca texto del proveedor |
| consecutive_failures | INTEGER | NOT NULL, ≥ 0 |
| last_attempt_on | DATE | NULL; día de la última petición al proveedor para esta fuente: como mucho una por día (7.5; THREAT_MODEL PRE-D2). Telemetría: no se audita. |
| reload_from | DATE | NULL; fecha desde la que la próxima descarga vuelve a pedir el histórico aunque ya haya precios del proveedor. La fija la reversión de un CSV de precios (desde la primera fecha borrada); se vacía tras una descarga correcta. Cambiar `provider_symbol` borra los precios de ese proveedor para el instrumento (la fuente vuelve a ser nueva). Telemetría: no se audita. |

Índice `(provider)`. Una fila solo se usa si el proveedor está activo en `providers_enabled`.

`provider_usage` (presupuesto diario de peticiones; telemetría, sin auditoría):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| provider | TEXT | PK compuesta |
| on_date | DATE | PK compuesta |
| requests | INTEGER | NOT NULL, ≥ 0; peticiones reservadas ese día (se reservan antes de enviarlas) |

#### `instrument_alias` y `account_alias`

Sirven para resolver nombres o referencias de un fichero sin ISIN ni cuenta explícita.

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| instrument_id / account_id | INTEGER | NOT NULL, FK ON DELETE CASCADE |
| alias | TEXT | NOT NULL, 1–200, normalizado (ver IMPORT_PROFILES, «Normalización») |
| profile_id | INTEGER | NULL, FK → import_profile ON DELETE CASCADE (NULL = vale para todos los perfiles) |

UNIQUE (alias, profile_id). En SQLite los NULL de una restricción UNIQUE no colisionan, así que se
añade un índice único parcial `WHERE profile_id IS NULL`.

#### `price` (precio)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK AUTOINCREMENT |
| instrument_id | INTEGER | NOT NULL, FK → instrument ON DELETE CASCADE |
| on_date | DATE | NOT NULL |
| price | TEXT(8) | NOT NULL, CHECK > 0 |
| currency | TEXT | NOT NULL; debe coincidir con `instrument.currency` (si no, el precio se rechaza) |
| source | TEXT | NOT NULL, CHECK IN (`manual`, `csv`, `import`, `provider`) |
| provider | TEXT | NULL; id del proveedor si `source = 'provider'` |
| needs_review | INTEGER | NOT NULL, 0/1, por defecto 0. Variación > 25 % pendiente de aceptar (sección 7); no se usa para valorar mientras valga 1. |
| import_batch_id | INTEGER | NULL, FK → import_batch ON DELETE CASCADE. Precios de una importación (`csv`, `import` o Portfolio Performance); revertir la importación los borra. |
| fetched_at | TEXT | NOT NULL |

UNIQUE (instrument_id, on_date), que además sirve de índice para «último precio ≤ d».
Precedencia al escribir: `manual` > `csv` = `import` > `provider`. Un proveedor nunca sobrescribe
un precio manual, CSV o importado. Entre proveedores, un precio solo se sustituye por el de una
fuente de **mayor prioridad** del mismo instrumento (`instrument_price_source.priority` menor);
las de menor prioridad solo rellenan fechas sin precio (7).

#### `fx_rate` (tipo de cambio)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| currency | TEXT | PK compuesta |
| on_date | DATE | PK compuesta |
| per_eur | TEXT(10) | NOT NULL, CHECK > 0. Unidades de `currency` por 1 EUR (convención del BCE). |
| source | TEXT | NOT NULL, CHECK IN (`ecb`, `manual`) |

El cambio de X a la divisa base B en la fecha d es `per_eur(B, d') / per_eur(X, d')`, donde d' es
la última fecha ≤ d con dato para ambas (el BCE no publica en festivos ni fines de semana);
`per_eur(EUR) = 1`. Si d − d' > 7 días, la valoración se marca como `stale_fx`. Si no hay ningún dato ≤ d para alguna de las dos divisas, el cálculo se detiene con `E_FX_MISSING` y la fecha, y el administrador puede dar de alta a mano el tipo que falta (`source = 'manual'`; alta manual en la fase 5). Decisión del mantenedor del 2026-12-20.

**Degradación cuando falta un tipo** (`app/core/calc/fx_gaps.py`, puro). En lugar de detener
todas las cifras, se calcula el conjunto de cuentas **afectadas**: las que necesitan un tipo que
falta (un movimiento, una posición o una caja en otra divisa sin dato ≤ d) más, por cierre
transitivo, las ligadas a ellas por una caja (`cash_account_id`, `settlement_account_id`) o por un
traspaso (`transfer_peer_id`; con el bloque T, también las patas de un grupo de 6.8). Efecto:

- las cuentas afectadas quedan **fuera** de las cifras agregadas (hogar, titular, entidad, clase);
  el resto se calcula normalmente;
- las páginas `/`, `/accounts` y `/accounts/{id}` muestran un aviso que **nombra la divisa** que
  falta (y la fecha), con el enlace al alta manual del tipo;
- la página de instrumento muestra `fx_error` (10.1);
- los sensores MQTT de dinero publican `unknown` (no un valor parcial);
- el puente de ingresos y gastos y la proyección (5.10) devuelven `E_FX_MISSING`;
- la previsión (5.8) y los informes de patrimonio (5.12, 5.13.6) se degradan con un aviso y las
  cifras sin las cuentas afectadas;
- ninguna página responde 500.

#### `movement` (movimiento)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK AUTOINCREMENT |
| account_id | INTEGER | NOT NULL, FK → account |
| instrument_id | INTEGER | NULL, FK → instrument. Obligatorio según el tipo (ver 4.3). |
| type | TEXT | NOT NULL, CHECK IN (ver 4.3) |
| trade_date | DATE | NOT NULL |
| value_date | DATE | NULL. Fecha en que surte efecto: rige el saldo, los intereses y el Presupuesto (5.8.0, 1.0.1) |
| seq | INTEGER | NOT NULL, por defecto 0. Orden dentro del día (orden en el fichero o de alta). |
| units | TEXT(8) | NULL. Con signo: efecto en las participaciones de la cuenta. |
| price | TEXT(8) | NULL, CHECK > 0. Informativo, en la divisa del instrumento. |
| amount | TEXT(4) | NOT NULL. Con signo: efecto en la caja (en `currency`); 0 si no hay efecto. |
| currency | TEXT | NOT NULL |
| amount_base | TEXT(4) | NULL. El importe en divisa base, si el fichero lo trae; si no, se calcula al vuelo. |
| cash_account_id | INTEGER | NULL, FK → account. Sustituye, para este movimiento, a la bolsa de caja por defecto de la cuenta (4.3): la caja de `cash_account_id`, que tiene que tener `cash_tracking = 1`. Lo usan el importador de Portfolio Performance (que carga cada compra en la cuenta de efectivo que indica la operación) y el alta manual. |
| fee | TEXT(4) | NULL, CHECK ≥ 0. Desglose informativo **incluido** en `amount`. |
| tax | TEXT(4) | NULL, CHECK ≥ 0. Desglose informativo **incluido** en `amount`. |
| cost_override | TEXT(4) | NULL, CHECK ≥ 0. Solo para `adjustment` con unidades positivas y `transfer_in` sin emparejar (ver 5.4). |
| description | TEXT | NULL, ≤ 500 (normalizada; más restrictivo que el máximo de 512 de THREAT_MODEL INC-D1) |
| counterparty | TEXT | NULL, ≤ 120. Contraparte (ordenante o beneficiario) si el fichero la trae; solo para categorizar y mostrar. **Minimización** (THREAT_MODEL D-18): al importar o dar de alta, toda secuencia con forma de IBAN en `counterparty` y en `description` se sustituye por `…` + sus 4 últimos caracteres (detector fijo en código). |
| category_id | INTEGER | NULL, FK → category ON DELETE SET NULL. Solo en movimientos categorizables (5.10); en el resto, CHECK de aplicación: NULL. |
| category_source | TEXT | NULL, CHECK IN (`manual`, `rule`); NOT NULL si `category_id` no es NULL |
| category_rule_id | INTEGER | NULL, FK → category_rule ON DELETE SET NULL; regla que la asignó |
| external_id | TEXT | NULL, ≤ 100 (referencia de la entidad) |
| dedupe_key | TEXT | NULL, 64 hex (SHA-256, ver IMPORT_PROFILES) |
| transfer_peer_id | INTEGER | NULL, FK → movement ON DELETE SET NULL, UNIQUE |
| transfer_value | TEXT(4) | NULL, CHECK > 0 (bloque T, 6.8.2). Importe sin signo que declara el fichero para un traspaso de valores; solo en `transfer_out`/`transfer_in` con instrumento. Sin efecto en caja, coste ni valor: solo para emparejar y repartir. |
| import_batch_id | INTEGER | NULL, FK → import_batch ON DELETE RESTRICT (NULL = alta manual) |
| origin | TEXT | NOT NULL, CHECK IN (`manual`, `profile`, `portfolio_performance`, `reconciliation`) |
| split_from | INTEGER | NULL, CHECK entero entre 1 y 1 000 000. Solo en `split`: participaciones antiguas de la proporción (fase 3, migración 0003). |
| split_to | INTEGER | NULL, CHECK entero entre 1 y 1 000 000. Solo en `split`: participaciones nuevas de la proporción. CHECK: ambas no nulas si y solo si `type = 'split'`, y `split_from ≠ split_to`. |
| reconciliation_kind | TEXT | NULL, CHECK IN (`adjust`, `opening`); no nulo solo si `origin = 'reconciliation'` (fase 4, migración 0004). Lo escribe el servicio de conciliación; la edición manual no lo cambia. |
| reconciliation_snapshot_id | INTEGER | NULL, FK → position_snapshot ON DELETE RESTRICT (migración 0004). La instantánea que originó el ajuste o la apertura: no se puede borrar mientras existan los movimientos, y revertir el lote que la creó se rechaza con `E_BATCH_HAS_RECONCILIATION`. |
| cost_estimated | INTEGER | NOT NULL, por defecto 0, CHECK IN (0, 1); 1 solo con `reconciliation_kind` no nulo (migración 0004). Es el aviso permanente `W_OPENING_COST_ESTIMATED`: se apaga cuando se edita el coste del movimiento. |
| edited_row | INTEGER | NOT NULL, por defecto 0, CHECK IN (0, 1) (fase 8b, migración 0010). 1 = el movimiento sale de una fila editada en la vista previa: una fila insertada o una fila del fichero cuyo **registro** (6.7.1) cambió respecto de la lectura original. CHECK: 1 solo con `import_batch_id` no nulo. Solo informativo (marca «editada» en la lista y en el detalle); ningún cálculo la usa, y editar el movimiento después no la cambia. |

Índices:
- `ix_movement_account_date (account_id, trade_date, seq)`
- `ix_movement_instrument_date (instrument_id, trade_date)`
- `ix_movement_batch (import_batch_id)`
- `ux_movement_dedupe UNIQUE (account_id, dedupe_key) WHERE dedupe_key IS NOT NULL`
- `ix_movement_recon_snapshot (reconciliation_snapshot_id)`
- `ux_movement_opening UNIQUE (account_id, ifnull(instrument_id, 0), currency) WHERE reconciliation_kind = 'opening'`: una línea de apertura por cuenta, instrumento y divisa (defensa en profundidad de la comprobación del servicio).
- `ix_movement_category_date (category_id, trade_date)`

Reglas de emparejamiento: `transfer_peer_id` es simétrico (A→B y B→A) y solo une un
`transfer_out` con un `transfer_in` del mismo tipo de bolsa: dos traspasos de valores (con
instrumento) o dos **transferencias de efectivo** (sin instrumento, ver 4.3); en las de efectivo,
además, `amount_out = −amount_in` en la misma divisa. La fecha del `transfer_in` es ≥ la del
`transfer_out` y la diferencia no pasa de 31 días. En las de efectivo (0.1.0.dev10) se comparan
también las fechas valor (basta con que una fecha de la salida y una de la entrada cumplan la regla),
pero por fecha contable la entrada nunca es más de 31 días posterior ni más de
`CASH_PAIR_EARLY_DAYS` = 3 días anterior a la salida, porque cada banco anota su lado. Sin una fecha
valor que las ordene, una entrada anterior solo se admite emparejada a mano. El motor acepta esos
pares: no hay valor en tránsito y el efectivo llega al destino en la fecha de la salida, así que el
saldo diario del destino va por detrás del extracto esos días. Un rechazo dice la regla incumplida
(`E_PAIR_TYPES`, `E_PAIR_KIND`, `E_PAIR_UNITS`, `E_PAIR_CURRENCY`, `E_PAIR_AMOUNT`, `E_PAIR_DATES`).
Emparejar a mano una `withdrawal` y una `contribution` las convierte en traspaso como un
`movement_match` aplicado (6.6.4), que se puede deshacer (`E_PAIR_SAME_ACCOUNT`,
`E_PAIR_NOT_ELIGIBLE`). Un traspaso de valores de una salida a varias
entradas (o de varias salidas a una entrada) no usa `transfer_peer_id`: es un grupo de
`movement_match` con sus patas en `movement_match_leg` (bloque T, 6.8).

#### `movement_match` (correspondencia interna; fase 7, migración 0008)

> Desde el bloque T (6.8.10), `kind` admite también `security_transfer` (traspaso de valores de 1 a
> N o de N a 1), con las columnas nuevas `shape`, `quality`, `compare_currency`, `residual` y
> `legs_key` y la tabla hija `movement_match_leg`. Lo que sigue describe `transfer` y `charge`.

Registro de cada **traspaso interno** (pareja `contribution`/`withdrawal` convertida en
transferencia de efectivo) y de cada **cargo de inversión** (línea de un extracto absorbida por una
compra o venta ya registrada) que un administrador **aceptó**, con lo necesario para deshacerlo, y
de cada propuesta que **descartó**, para que no vuelva a aparecer (6.6).

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK AUTOINCREMENT |
| kind | TEXT | NOT NULL, CHECK IN (`transfer`, `charge`) |
| status | TEXT | NOT NULL, CHECK IN (`applied`, `dismissed`) |
| action | TEXT | NULL, CHECK IN (`ignore`, `link`). CHECK: no nulo si y solo si `kind = 'charge' AND status = 'applied'`. |
| first_id | INTEGER | NOT NULL, FK → movement ON DELETE CASCADE. `transfer`: la pata de salida (importe < 0). `charge`: la operación (`buy` o `sell`). |
| second_id | INTEGER | NULL, FK → movement ON DELETE CASCADE. `transfer`: la pata de entrada (NOT NULL). `charge` descartado: la línea del extracto. `charge` aplicado: NULL (la línea ya no existe como movimiento). CHECK: `kind = 'transfer'` ⇒ `second_id IS NOT NULL`; `kind = 'charge' AND status = 'dismissed'` ⇒ `second_id IS NOT NULL`; `kind = 'charge' AND status = 'applied'` ⇒ `second_id IS NULL`. |
| original | TEXT | NULL, JSON ≤ 8 KiB validado con el modelo pydantic `MatchOriginal` (`extra="forbid"`, 8.2). NOT NULL si y solo si `status = 'applied'`. Valores anteriores a la conversión, para deshacerla. |
| absorbed_account_id | INTEGER | NULL, FK → account ON DELETE CASCADE. Solo `charge` aplicado: cuenta de la línea absorbida. |
| absorbed_dedupe_key | TEXT | NULL, 64 hex. Solo `charge` aplicado: `dedupe_key` de la línea absorbida (NULL si la línea no tenía, p. ej. alta manual). Hace de «lápida» para la deduplicación (6.6). |
| absorbed_batch_id | INTEGER | NULL, FK → import_batch. Lote del que venía la línea absorbida, si venía de uno. |
| import_batch_id | INTEGER | NULL, FK → import_batch. Lote cuya confirmación creó la fila; NULL = creada desde la pantalla «Posibles traspasos». |
| created_at | TEXT | NOT NULL (UTC) |
| created_by | TEXT | NOT NULL, actor (ver `audit_log`) |

Índices:
- `ux_match_dismissed UNIQUE (kind, first_id, second_id) WHERE status = 'dismissed'`
- `ux_match_charge_applied UNIQUE (first_id) WHERE kind = 'charge' AND status = 'applied'` (una
  operación absorbe como mucho una línea)
- `ix_match_second (second_id)`, `ix_match_batch (import_batch_id)`,
  `ix_match_absorbed_batch (absorbed_batch_id)`
- `ix_match_tombstone (absorbed_account_id, absorbed_dedupe_key) WHERE absorbed_dedupe_key IS NOT NULL`

Reglas de aplicación (no expresables en SQL): un movimiento está como mucho en una fila
`applied`; las dos patas de un `transfer` aplicado están emparejadas entre sí
(`transfer_peer_id`). La tabla entra en la auditoría automática por tabla (`AUDITED_TABLES`), en la
exportación completa (con `original` tal cual) y en el borrado total. El `ON DELETE CASCADE` hace
que un descarte desaparezca con sus movimientos; los movimientos de una fila `applied` no se
pueden borrar por las vías normales (6.6, «Protección»).

#### `position_snapshot` y `declared_position` (posicion_declarada)

`position_snapshot`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| account_id | INTEGER | NOT NULL, FK → account |
| as_of | DATE | NOT NULL |
| complete | INTEGER | NOT NULL, 0/1. 1 = el fichero enumera todas las posiciones de la cuenta. |
| import_batch_id | INTEGER | NULL, FK → import_batch ON DELETE CASCADE |
| reviewed_at | TEXT | NULL |

Unicidad con índices parciales (en SQLite los NULL no colisionan en un UNIQUE):
`UNIQUE (account_id, as_of, import_batch_id) WHERE import_batch_id IS NOT NULL` y
`UNIQUE (account_id, as_of) WHERE import_batch_id IS NULL` (una sola instantánea manual por cuenta
y fecha). Índice `(account_id, as_of)`.

`declared_position`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| snapshot_id | INTEGER | NOT NULL, FK → position_snapshot ON DELETE CASCADE |
| instrument_id | INTEGER | NULL, FK → instrument. NULL = línea de caja. |
| units | TEXT(8) | NULL, CHECK ≥ 0 |
| price | TEXT(8) | NULL |
| price_date | DATE | NULL |
| value | TEXT(4) | NULL |
| cost | TEXT(4) | NULL |
| currency | TEXT | NOT NULL |

CHECK: `units IS NOT NULL OR value IS NOT NULL`. Índices parciales:
`UNIQUE (snapshot_id, instrument_id) WHERE instrument_id IS NOT NULL` y
`UNIQUE (snapshot_id, currency) WHERE instrument_id IS NULL` (una línea de caja por divisa).

#### `import_profile` (perfil_importacion)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| name | TEXT | NOT NULL, 1–80, UNIQUE |
| kind | TEXT | NOT NULL, CHECK IN (`transactions`, `positions`, `cash`, `prices`) |
| schema_version | INTEGER | NOT NULL (la versión del esquema tras migrar) |
| origin | TEXT | NOT NULL, CHECK IN (`user`, `community`), por defecto `user`. `community` = añadido desde el catálogo comunitario (6.5). |
| catalog_ref | TEXT | NULL, ≤ 120; ruta lógica dentro del catálogo (`<país>/<entidad>/<perfil>`, validada con `^[a-z0-9_-]{1,40}(/[a-z0-9_-]{1,40}){2}$`); nunca se usa como ruta de fichero con datos del usuario |
| catalog_sha256 | TEXT | NULL; huella del YAML del catálogo del que se copió |
| revision | INTEGER | NOT NULL, ≥ 1; aumenta con cada edición |
| yaml | TEXT | NOT NULL, ≤ 64 KiB; YAML canónico validado |
| sha256 | TEXT | NOT NULL, 64 hex del YAML canónico |
| status | TEXT | NOT NULL, CHECK IN (`unverified`, `verified`). Un perfil importado desde YAML o editado como YAML queda `unverified`; un perfil creado con el asistente queda `verified`. |
| verified_at | TEXT | NULL |
| verified_by | TEXT | NULL (actor) |
| archived_at | TEXT | NULL |

Un perfil `unverified` **nunca se aplica**: ni se propone por `match` ni se puede elegir para
importar hasta que un administrador revisa su pantalla de verificación (mapeo de columnas, reglas
de tipo con el tipo de movimiento resultante, modos de signo y prueba sobre un fichero) y lo marca
como verificado (THREAT_MODEL PER-S1). Cualquier edición posterior lo devuelve a `unverified`,
salvo las hechas con el asistente. Los perfiles del catálogo comunitario entran siempre como
`unverified` (6.5).

#### `import_batch` (importacion) e `import_row`

`import_batch`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| created_at | TEXT | NOT NULL (UTC) |
| source | TEXT | NOT NULL, CHECK IN (`profile`, `portfolio_performance`, `price_csv`) |
| profile_id | INTEGER | NULL, FK → import_profile ON DELETE SET NULL |
| profile_sha256 | TEXT | NULL; huella del perfil exacto que se usó |
| kind | TEXT | NOT NULL, CHECK IN (`transactions`, `positions`, `cash`, `portfolio`, `prices`) |
| account_id | INTEGER | NULL, FK → account (cuenta elegida al subir, si la hay) |
| file_sha256 | TEXT | NOT NULL |
| file_name | TEXT | NOT NULL, ≤ 255, saneado (sin rutas ni caracteres de control) |
| file_size | INTEGER | NOT NULL |
| status | TEXT | NOT NULL, CHECK IN (`preview`, `committed`, `discarded`, `rolled_back`, `expired`) |
| counts | TEXT | NOT NULL, JSON `{"ok":n,"duplicate":n,"skipped":n,"ignored":n,"error":n}` |
| created_by | TEXT | NOT NULL, actor (ver `audit_log`) |
| committed_at | TEXT | NULL |
| state | TEXT | NOT NULL, por defecto `{}`; JSON con las decisiones de la vista previa y los avisos del lote (migración 0003) |
| grid_status | TEXT | NOT NULL, por defecto `none`, CHECK IN (`none`, `available`, `unavailable`) (fase 8b, migración 0010). `available`: el lote tiene rejilla editable en `import_grid_row`; `unavailable`: la lectura superó los límites de la rejilla (6.7.2, `W_GRID_UNAVAILABLE`); `none`: lote anterior a la 0010 o de otra fuente (Portfolio Performance, CSV de precios). |
| grid_version | INTEGER | NOT NULL, por defecto 0, CHECK ≥ 0 (migración 0010). Aumenta en 1 con cada petición de edición aplicada; control de concurrencia optimista (409 `E_GRID_STALE`). |
| edit_counts | TEXT | NULL, JSON ≤ 2 KiB (migración 0010), validado con el modelo pydantic `EditCounts` (`extra="forbid"`): `{"edited":n,"inserted":n,"deleted":n,"requests":n,"tombstones":n,"fixed":{"<código>:<campo>":n}}`. Se escribe al confirmar un lote con `grid_version > 0` (NULL en el resto). Solo recuentos y códigos de una lista cerrada; **nunca valores de celdas**. |

Índices: `(status, created_at)` y `(file_sha256)`; desde la 0010, `(profile_id, committed_at)` para
la sugerencia de ajustar el perfil (6.7.6). **El fichero original no se guarda**; solo su huella y,
mientras el lote está en vista previa, sus celdas leídas (`import_grid_row`).

`import_row` (filas preparadas para la vista previa; se borran al confirmar, descartar o caducar a
las 24 h):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| batch_id | INTEGER | PK compuesta, FK ON DELETE CASCADE |
| sheet_index | INTEGER | PK compuesta |
| row_number | INTEGER | PK compuesta (fila de origen, base 1) |
| status | TEXT | NOT NULL, CHECK IN (`ok`, `duplicate`, `skipped`, `ignored`, `error`) |
| payload | TEXT | NULL, JSON con los valores ya normalizados (sin celdas en bruto) |
| error_code | TEXT | NULL |
| error_field | TEXT | NULL |
| position | INTEGER | NULL (fase 8b, migración 0010). Orden de la fila en la rejilla (`import_grid_row.position`) cuando el lote tiene rejilla; NULL en los lotes anteriores, que se ordenan por `row_number`. El orden de las filas en todo el proceso (ordinales de deduplicación, `movement.seq`, saldos) es `(sheet_index, coalesce(position, row_number))`. |
| record_sha | TEXT | NULL, 64 hex (migración 0010). Huella del registro de la fila (6.7.1) en la última lectura o revalidación; NULL en las filas sintéticas (apertura). Se calcula en todos los lotes de perfil (tengan o no rejilla), porque la usa la comprobación de lápidas (6.7.5). |
| record_ord | INTEGER | NULL, ≥ 1 (migración 0010). Ordinal de `record_sha` entre los registros del lote en orden (hoja, posición). CHECK: nulo si y solo si `record_sha` es nulo. |

Desde la fase 8b, `row_number` es la **clave estable de la fila** (`row_key` de 6.7.1): coincide con
el número de fila del fichero en las filas leídas y es mayor que todas ellas en las insertadas.

#### `import_grid_row` (rejilla del borrador; fase 8b, migración 0010)

Una fila por cada fila leída del fichero (de las hojas que entrega el lector) y por cada fila
insertada en la vista previa. Es lo único que se edita; **el fichero original no se guarda nunca**.
Se borra con el lote en borrador: al confirmar, descartar o caducar (24 h), por `ON DELETE CASCADE`
o borrado explícito en la misma transacción que cambia el estado del lote.

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| batch_id | INTEGER | PK compuesta, FK → import_batch ON DELETE CASCADE |
| sheet_index | INTEGER | PK compuesta, 1–50 (índice de la hoja en el `Workbook`, base 1) |
| row_key | INTEGER | PK compuesta, ≥ 1. Fila del fichero: su número (base 1). Insertada: `max(row_key de la hoja) + 1` en el momento de insertarla; nunca se reutiliza |
| position | INTEGER | NOT NULL. Orden actual dentro de la hoja; inicial `row_key × 1024`. UNIQUE `(batch_id, sheet_index, position)` |
| origin | TEXT | NOT NULL, CHECK IN (`file`, `inserted`) |
| deleted | INTEGER | NOT NULL, por defecto 0, CHECK IN (0, 1). Las filas eliminadas se conservan (para restaurarlas al deshacer) y no entran en la revalidación |
| orig_cells | TEXT | NULL. Celdas tal como se leyeron (formato de 6.7.1). CHECK: NOT NULL si y solo si `origin = 'file'` |
| cells | TEXT | NULL. Celdas actuales si difieren de `orig_cells`; NULL = sin cambios. CHECK: `origin = 'inserted'` ⇒ NOT NULL |
| record_sha | TEXT | NULL, 64 hex. Huella del registro de la fila en la **lectura original** (6.7.1); NULL si la fila no era una fila de datos o es insertada |
| record_ord | INTEGER | NULL, ≥ 1. Ordinal de esa huella entre las filas del fichero original. CHECK: `record_sha` y `record_ord` nulos o no nulos a la vez |

Índices: `ux_grid_position UNIQUE (batch_id, sheet_index, position)`. CHECK `json_valid` en
`cells` y `orig_cells`; los tamaños se limitan en código (6.7.2). No entra en `AUDITED_TABLES` (la
auditoría de la edición es por petición, 6.7.6), ni en la exportación completa (es un borrador),
pero sí en el borrado total.

#### `import_edit_tombstone` (lápidas de filas editadas; fase 8b, migración 0010)

Al confirmar un lote editado de tipo `transactions` o `cash`, una fila por cada fila de datos del
fichero original que no entró tal cual: su registro cambió o se eliminó (6.7.5). Hace que una
reimportación del fichero original reconozca esas filas como ya importadas.

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| batch_id | INTEGER | NOT NULL, FK → import_batch ON DELETE CASCADE (lote confirmado que la creó) |
| kind | TEXT | NOT NULL, CHECK IN (`transactions`, `cash`) |
| fp | TEXT | NOT NULL, 64 hex: SHA-256 del JSON canónico `["edit", kind, account_id del lote o 0, record_sha, record_ord]` |
| reason | TEXT | NOT NULL, CHECK IN (`edited`, `deleted`) |
| created_at | TEXT | NOT NULL (UTC) |

Índices: `ix_tombstone_fp (kind, fp)`, `ix_tombstone_batch (batch_id)`. Revertir el lote borra sus
lápidas en la misma transacción. Entra en la exportación completa (solo huellas) y en el borrado
total.

#### `import_same_row` (filas que son un movimiento ya guardado; 1.0.2, migración 0022)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| batch_id | INTEGER | NOT NULL, FK → import_batch ON DELETE CASCADE (lote confirmado que la creó) |
| account_id | INTEGER | NOT NULL, FK → account ON DELETE CASCADE |
| dedupe_key | TEXT | NOT NULL, 64 hex: huella final de la fila omitida |
| kept_key | TEXT | NOT NULL, 64 hex, distinta de `dedupe_key`: huella del movimiento que es |
| created_at | TEXT | NOT NULL (UTC) |

Índices: `ux_same_row_key (dedupe_key, account_id)` único, `ix_same_row_batch (batch_id)`. No guarda textos ni importes.
Revertir el lote borra las suyas. Entra en la exportación completa y en el borrado total (6.6.9).

#### Columnas y tablas de la migración 0023 (1.1.0, sección 16.2)

`movement` gana dos columnas, añadidas sin reconstruir la tabla:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| note | TEXT | NULL o de 1 a 500 caracteres. Observación del usuario |
| extraordinary | TEXT | NULL (sin decidir), `yes` (apartado) o `no` (el usuario dijo que no lo es) |

`counterparty_group` (textos que son la misma contraparte): `id` PK; `name` TEXT NOT NULL, de 1 a
120 caracteres; `created_at` TEXT NOT NULL (UTC); `parent_id` INTEGER NULL, FK → counterparty_group ON DELETE
SET NULL, distinto de `id`, con índice: el grupo en el que se juntó. Solo cuenta el grupo sin `parent_id`.

`counterparty_group_key`: `text_key` TEXT PK, 64 hex (la clave del texto recortado, nunca el texto);
`group_id` INTEGER NOT NULL, FK → counterparty_group ON DELETE CASCADE. Índice por `group_id`.

`counterparty_dismissal` (uniones descartadas): `key_a` y `key_b` TEXT, 64 hex, PK los dos,
CHECK `key_a < key_b`; `created_at` TEXT NOT NULL (UTC).

Las tres entran en la exportación completa y en el borrado total. Categorías de fábrica nuevas:
`expense.taxes.taxes`, `expense.taxes.admin_fees` y `expense.insurance.home`, `.vehicle`, `.health`,
`.life` y `.other`, con las reglas de adopción de 16.2.1.

#### `planned_item` (partida prevista; fase 8a, migración 0009)

Sustituye a `planned_expense` (gasto_previsto), que hasta la 0.1.0.dev2 tenía las columnas `id`,
`name`, `amount`, `currency`, `first_due`, `recurrence` (`none`, `monthly`, `quarterly`,
`semiannual`, `yearly`), `until`, `holder_id`, `category_id` (solo `expense`) y `active`. Cada
partida es un ingreso o un gasto previsto (5.8).

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK. La migración conserva el id de la fila de `planned_expense` de la que procede. |
| direction | TEXT | NOT NULL, CHECK IN (`income`, `expense`) |
| name | TEXT | NOT NULL, 1–80 |
| amount | TEXT(4) | NOT NULL, CHECK > 0. Importe **esperado** de cada ocurrencia, en `currency`. |
| amount_kind | TEXT | NOT NULL, CHECK IN (`fixed`, `variable`), por defecto `fixed` |
| amount_min | TEXT(4) | NULL, CHECK ≥ 0. Solo en `variable`: importe mínimo de una ocurrencia. |
| amount_max | TEXT(4) | NULL, CHECK > 0. Solo en `variable`: importe máximo. CHECK: `amount_kind = 'fixed'` ⇒ `amount_min IS NULL AND amount_max IS NULL`. Regla de aplicación (pydantic, `E_PLANNED_RANGE`): `amount_min ≤ amount ≤ amount_max` cuando existen; se pueden dar los dos, uno o ninguno. |
| currency | TEXT | NOT NULL |
| category_id | INTEGER | NULL, FK → category ON DELETE SET NULL. Regla de aplicación (`E_PLANNED_CATEGORY_KIND`): la categoría tiene `kind` = `direction` y no está archivada al guardar. |
| account_id | INTEGER | NULL, FK → account ON DELETE SET NULL. Cuenta prevista del cargo o abono; si existe, solo se proponen enlaces con movimientos de esa cuenta (5.8.4). Regla de aplicación: la cuenta tiene `track_cashflow = 1`. |
| holder_id | INTEGER | NULL, FK → holder |
| first_due | DATE | NOT NULL; hasta hoy + 50 años (4.1) |
| recurrence | TEXT | NOT NULL, CHECK IN (`none`, `monthly`, `quarterly`, `semiannual`, `yearly`, `months`) |
| months | TEXT | NULL. Solo con `recurrence = 'months'`: meses del año en forma canónica (enteros 1–12 ascendentes, sin repetir, separados por comas, p. ej. `6,12`), validada con pydantic (`E_PLANNED_MONTHS`). CHECK `(recurrence = 'months') = (months IS NOT NULL)` y `months IS NULL OR length(months) BETWEEN 1 AND 26`. Regla de aplicación: el mes de `first_due` está en la lista. |
| until | DATE | NULL, CHECK ≥ first_due |
| tracked_from | DATE | NOT NULL. Primera fecha cuyas ocurrencias se comparan con lo real (5.8.4). Al crear la partida, la fecha local de hoy; en la migración, la fecha UTC del día en que se ejecuta. No se edita. |
| counterparty_key | TEXT | NULL, 64 hex. Clave de contraparte (5.11, «Clave de contraparte») de la propuesta recurrente aceptada de la que procede, o de lo elegido en «A qué sustituye» (16.3.2). **Nunca el texto de la contraparte.** |
| origin | TEXT | NOT NULL, CHECK IN (`manual`, `detected`), por defecto `manual`. `detected` = creada al aceptar una propuesta (5.8.3). |
| active | INTEGER | NOT NULL, 0/1. Una partida inactiva no tiene ocurrencias ni cubre movimientos (5.8.2). |

Índices: `ix_planned_item_active (active, direction)`, `ix_planned_item_category (category_id)` y
`ix_planned_item_cp (counterparty_key) WHERE counterparty_key IS NOT NULL`. Máximo **500 partidas**
por instalación (`E_PLANNED_LIMIT`). Entra en `AUDITED_TABLES`, en la exportación completa (el
fichero `planned_expense.csv` pasa a llamarse `planned_item.csv`) y en el borrado total. Las filas
de `audit_log` anteriores con `object_type = 'planned_expense'` no se reescriben.

**Migración 0009** (una revisión de Alembic, reversible):

1. crea `planned_item`, `planned_link` y `forecast_dismissal` con sus índices;
2. copia cada fila de `planned_expense` a `planned_item` con el **mismo id** y los mismos `name`,
   `amount`, `currency`, `first_due`, `recurrence`, `until`, `holder_id`, `category_id`, `active`,
   `created_at` y `updated_at`, y además `direction = 'expense'`, `amount_kind = 'fixed'`,
   `amount_min`, `amount_max`, `months`, `account_id` y `counterparty_key` a NULL,
   `origin = 'manual'` y `tracked_from` = fecha UTC de la migración;
3. borra `planned_expense`.

`downgrade`: recrea `planned_expense` con las filas de `planned_item` que tienen
`direction = 'expense'` y `recurrence <> 'months'` (mismo id y columnas originales; `amount` = el
esperado) y borra las tres tablas nuevas. **Es con pérdida** (ingresos previstos, mínimos y
máximos, meses concretos, enlaces y descartes); el test de CI comprueba que las filas de gasto
originales vuelven idénticas.

#### `planned_link` (previsto frente a real; fase 8a, migración 0009)

Enlace aceptado o descartado entre una **ocurrencia** de una partida (partida + fecha prevista) y
un movimiento real (5.8.4). No cambia ningún movimiento: solo informa la vista «Previsto frente a
real», la regla de no contar dos veces (5.8.2) y los gastos fijos (5.12).

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK AUTOINCREMENT |
| item_id | INTEGER | NOT NULL, FK → planned_item ON DELETE CASCADE |
| due_on | DATE | NOT NULL; fecha de la ocurrencia tal como la calculó 5.8.1 al enlazar |
| movement_id | INTEGER | NOT NULL, FK → movement ON DELETE CASCADE |
| status | TEXT | NOT NULL, CHECK IN (`applied`, `dismissed`) |
| created_at | TEXT | NOT NULL (UTC) |
| created_by | TEXT | NOT NULL, actor |

Índices: `ux_plink_movement UNIQUE (movement_id) WHERE status = 'applied'` (un movimiento, una
ocurrencia), `ux_plink_occurrence UNIQUE (item_id, due_on) WHERE status = 'applied'` (una
ocurrencia, un movimiento), `ux_plink_dismissed UNIQUE (item_id, due_on, movement_id) WHERE
status = 'dismissed'` e `ix_plink_movement (movement_id)`. Si se cambia la recurrencia o
`first_due` de la partida, los enlaces existentes se conservan con su `due_on` y la vista los
muestra como «fuera de calendario». Borrar o revertir el movimiento borra el enlace (CASCADE); no
hay protección de 6.6.5 porque el enlace no altera el movimiento. Entra en `AUDITED_TABLES`, la
exportación completa y el borrado total.

#### `forecast_dismissal` (propuestas recurrentes descartadas; fase 8a, migración 0009)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| direction | TEXT | NOT NULL, CHECK IN (`income`, `expense`) |
| group_kind | TEXT | NOT NULL, CHECK IN (`counterparty`, `category`) |
| group_key | TEXT | NOT NULL. `counterparty`: clave de contraparte (64 hex); `category`: id de la categoría en decimal (≤ 20 caracteres). CHECK `length(group_key) BETWEEN 1 AND 64`. |
| created_at | TEXT | NOT NULL (UTC) |
| created_by | TEXT | NOT NULL, actor |

`UNIQUE (direction, group_kind, group_key)`. Un grupo descartado no se vuelve a proponer hasta que
un administrador lo restaura (borra la fila). Entra en `AUDITED_TABLES`, la exportación completa y
el borrado total.

#### Bienes y préstamos (fase 8c, migración 0011)

Reglas comunes de estas tablas: las de 4.1; nombres escapados al pintar y **nunca** en logs,
`audit_log` ni MQTT (pueden contener una dirección); salvo que se diga otra cosa, entran en
`AUDITED_TABLES`, en la exportación completa (un CSV por tabla con el mismo nombre) y en el borrado
total. Los límites de cantidad (`ASSET_LIMIT`, `LOAN_LIMIT`, `VALUATIONS_MAX`, `LOAN_ENTRIES_MAX`,
`INDEX_SERIES_MAX`, `INDEX_POINTS_MAX`; 5.13) se comprueban en el servicio con códigos
`E_*_LIMIT`.

`value_series` (serie de índice; solo las que un administrador ha confirmado o creado):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| source | TEXT | NOT NULL, CHECK IN (`ine`, `eurostat`, `fhfa`, `manual`) |
| code | TEXT | NOT NULL, 1–60. Regla fija por fuente en código (7.6); `manual`: `^[a-z0-9_-]{1,40}$`. UNIQUE (source, code) |
| name | TEXT | NOT NULL, 1–200. De la fuente (texto no confiable: sin caracteres de control, recortado a 200) o del usuario en `manual` |
| frequency | TEXT | NOT NULL, CHECK IN (`monthly`, `quarterly`) |
| active | INTEGER | NOT NULL, 0/1, por defecto 1. 0 = se conserva con sus puntos, pero la descarga ya no la actualiza |
| confirmed_at | TEXT | NOT NULL (UTC); confirmación del administrador (7.6) o alta manual |
| confirmed_by | TEXT | NOT NULL, actor |
| last_ok_on | DATE | NULL; última descarga correcta que la incluyó |
| last_error | TEXT | NULL; código cerrado (`E_PROVIDER_*`, `E_INDEX_SERIES_GONE`), nunca texto de la fuente |

Índice `(source, active)`. Una serie usada por un bien no se borra (`E_SERIES_IN_USE`); se desactiva.

`value_index` (puntos de una serie):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| series_id | INTEGER | PK compuesta, FK → value_series ON DELETE CASCADE |
| on_date | DATE | PK compuesta. Inicio del periodo: día 1 del mes (mensual) o del trimestre (trimestral). CHECK `strftime('%d', on_date) = '01'`; regla de aplicación: el mes es 1, 4, 7 o 10 en las trimestrales |
| value | TEXT(6) | NOT NULL, CHECK > 0 |
| origin | TEXT | NOT NULL, CHECK IN (`download`, `manual`, `csv`) |
| needs_review | INTEGER | NOT NULL, 0/1, por defecto 0. Punto descargado con variación > `INDEX_REVIEW_JUMP` respecto del anterior: no se usa (5.13.1) hasta que un administrador lo acepta |
| fetched_at | TEXT | NOT NULL (UTC) |

Precedencia al escribir: `manual` > `csv` > `download`; una descarga sustituye un punto descargado
de la misma fecha (las estadísticas se revisan) y nunca uno `manual` o `csv`. **No** entra en
`AUDITED_TABLES` (como `price`); las altas y borrados manuales dejan `index.point_set` /
`index.point_delete` con ids y fechas, sin valores.

`depreciation_table` (datos de referencia incluidos en Caudal; solo lectura en la interfaz):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| table_key | TEXT | NOT NULL, `^[a-z0-9_]{1,40}$` |
| norm | TEXT | NOT NULL, ≤ 120 (p. ej. «Orden HAC/1501/2025, anexo IV») |
| valid_from_year | INTEGER | NOT NULL, 1990–2100 |
| min_years | INTEGER | NOT NULL, 0–50 (fila «más de k años»; k = 0 es «hasta 1 año») |
| pct | TEXT(4) | NOT NULL, CHECK > 0 y ≤ 100 |

UNIQUE (table_key, valid_from_year, min_years). La migración 0011 la carga con
`es_vehicle_age` (5.13.1); las versiones nuevas llegan con migraciones de datos. No es dato del
usuario: ni `AUDITED_TABLES`, ni exportación, ni borrado total.

`asset` (bien):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| name | TEXT | NOT NULL, 1–80; UNIQUE sobre `lower(name)` |
| asset_class | TEXT | NOT NULL, CHECK IN (`real_estate`, `vehicle`, `other`) |
| subtype | TEXT | NOT NULL, CHECK IN (`home`, `second_home`, `commercial`, `garage`, `storage`, `land`, `car`, `motorcycle`, `boat`, `other`). Regla de aplicación (`E_ASSET_SUBTYPE`): `real_estate` → `home`, `second_home`, `commercial`, `garage`, `storage`, `land`, `other`; `vehicle` → `car`, `motorcycle`, `boat`, `other`; `other` → `other` |
| currency | TEXT | NOT NULL, ISO 4217 |
| acquired_on | DATE | NOT NULL |
| acquisition_price | TEXT(4) | NULL, CHECK > 0 (a céntimos) |
| model | TEXT | NOT NULL, CHECK IN (`index`, `age_table`, `fixed_rate`, `none`) |
| series_id | INTEGER | NULL, FK → value_series ON DELETE RESTRICT. CHECK: no nulo si y solo si `model = 'index'`. Regla: serie activa al guardar |
| table_key | TEXT | NULL. CHECK: no nulo si y solo si `model = 'age_table'`. Regla: existe en `depreciation_table` |
| use_start_on | DATE | NULL; solo `age_table`: inicio del uso (primera matriculación); NULL = `acquired_on`. Regla: ≤ `acquired_on` |
| reference_price | TEXT(4) | NULL, CHECK > 0; solo `age_table` |
| annual_rate_pct | TEXT(4) | NULL. CHECK: no nulo si y solo si `model = 'fixed_rate'`; regla −100 < x ≤ 100 |
| sold_on | DATE | NULL; CHECK ≥ `acquired_on` |
| sale_price | TEXT(4) | NULL, CHECK > 0; solo con `sold_on` (informativo) |
| archived_at | TEXT | NULL |

Modelo propuesto al crear (editable): `real_estate` → `index` si hay alguna serie activa, si no
`none` con la invitación a elegir o crear una; `vehicle` salvo `boat` → `age_table` con
`es_vehicle_age`; `boat` y `other` → `fixed_rate` sin tasa por defecto (el usuario la escribe). Un
bien sin filas en `loan_asset` se puede borrar (con sus valoraciones y titulares, CASCADE); si no,
se archiva.

`asset_holder` y `loan_holder`: como `account_holder` (PK compuesta `(asset_id | loan_id,
holder_id)`, FK ON DELETE CASCADE al bien o préstamo, `share_pct` 0 < x ≤ 100, suma exactamente
100,0000 o sin filas).

`asset_valuation`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| asset_id | INTEGER | NOT NULL, FK → asset ON DELETE CASCADE |
| on_date | DATE | NOT NULL; regla: `acquired_on` ≤ x ≤ hoy |
| value | TEXT(4) | NOT NULL, CHECK > 0 (a céntimos) |
| origin | TEXT | NOT NULL, CHECK IN (`appraisal`, `transaction`, `own_estimate`) |

UNIQUE (asset_id, on_date).

`loan` (préstamo):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| name | TEXT | NOT NULL, 1–80; UNIQUE sobre `lower(name)` |
| purpose | TEXT | NOT NULL, CHECK IN (`mortgage`, `vehicle`, `personal`, `other`) |
| currency | TEXT | NOT NULL, ISO 4217 |
| principal | TEXT(4) | NOT NULL, CHECK > 0 (a céntimos) |
| signed_on | DATE | NOT NULL |
| first_payment_on | DATE | NOT NULL; regla (`E_LOAN_FIRST_PAYMENT`): `signed_on` < x ≤ `add_months(signed_on, 2 s)` |
| n_payments | INTEGER | NOT NULL, CHECK 1–600; regla: n × s ≤ 600 |
| frequency | TEXT | NOT NULL, CHECK IN (`monthly`, `quarterly`, `semiannual`, `annual`) |
| system | TEXT | NOT NULL, CHECK IN (`french`, `german`, `bullet`, `us_fixed`, `us_arm`) |
| day_count | TEXT | NOT NULL, CHECK IN (`30_360`, `act_365`, `act_360`), por defecto `30_360` |
| rate_type | TEXT | NOT NULL, CHECK IN (`fixed`, `variable`, `mixed`) |
| initial_rate_pct | TEXT(4) | NOT NULL; regla −10 ≤ x ≤ 100 |
| spread_pct | TEXT(4) | NULL. CHECK: no nulo si y solo si `rate_type <> 'fixed'` |
| fixed_months | INTEGER | NULL. CHECK: no nulo si y solo si `rate_type <> 'fixed'`; `variable` ≥ 0, `mixed` > 0; regla: múltiplo de s y < n × s |
| review_months | INTEGER | NULL. CHECK: no nulo si y solo si `rate_type <> 'fixed'`, 1–120; regla: múltiplo de s |
| floor_pct, cap_pct | TEXT(4) | NULL; solo con `rate_type <> 'fixed'`; regla `floor_pct ≤ cap_pct`; `cap_pct` no se admite en `us_arm` |
| arm_initial_cap_pct, arm_periodic_cap_pct, arm_lifetime_cap_pct | TEXT(4) | NULL. CHECK: los tres no nulos si y solo si `system = 'us_arm'`; regla 0 ≤ x ≤ 20 |
| charge_account_id | INTEGER | NULL, FK → account ON DELETE RESTRICT. Regla: `cash_tracking = 1` y misma divisa que el préstamo (`E_LOAN_ACCOUNT`) |
| opening_fee | TEXT(4) | NULL, CHECK ≥ 0. Desde la migración 0024, siempre NULL: está en `loan_cost` (16.3.13) |
| review_notice_days | INTEGER | NULL, CHECK 1–90; aviso de revisión (5.13.3) |
| include_in_forecast | INTEGER | NOT NULL, 0/1, por defecto 1 (5.8.5) |
| archived_at | TEXT | NULL; un préstamo archivado no se proyecta ni propone enlaces, pero su deuda sigue contando mientras no esté amortizado |

Las reglas de sistema de 5.13.3 (`us_fixed`, `us_arm`) dan `E_LOAN_SYSTEM_PARAMS`. Al guardar, el
servicio calcula el cuadro completo y rechaza lo que no se puede calcular (`E_LOAN_*` de 5.13). Un
préstamo sin enlaces `applied` se puede borrar (CASCADE a sus tablas hijas); si no, 409
`E_LOAN_HAS_LINKS` y se archiva.

`loan_asset` (reparto de la deuda entre bienes):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| loan_id | INTEGER | PK compuesta, FK → loan ON DELETE CASCADE |
| asset_id | INTEGER | PK compuesta, FK → asset ON DELETE RESTRICT |
| share_pct | TEXT(4) | NULL, CHECK 0 < x ≤ 100. Regla (`E_LOAN_ASSET_SHARES`): en un préstamo, todas NULL (en proporción al valor, 5.13.6) o todas no nulas y sumando exactamente 100,0000 |

Índice `(asset_id)`. Se reemplaza entero en cada guardado (lista de bienes del préstamo).

`loan_rate_period` (revisiones y tipos nuevos):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| loan_id | INTEGER | NOT NULL, FK → loan ON DELETE CASCADE |
| effective_from | DATE | NOT NULL; una frontera del cuadro (5.13.3, `E_LOAN_RATE_DATE`). UNIQUE (loan_id, effective_from) |
| kind | TEXT | NOT NULL, CHECK IN (`index`, `rate`). `index` solo con `rate_type <> 'fixed'` |
| value_pct | TEXT(4) | NOT NULL; regla −10 ≤ x ≤ 100. `index`: el índice tecleado (sin diferencial); `rate`: el tipo aplicado |

`loan_event` (amortizaciones anticipadas, carencias y novaciones):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| loan_id | INTEGER | NOT NULL, FK → loan ON DELETE CASCADE |
| kind | TEXT | NOT NULL, CHECK IN (`prepayment`, `grace`, `novation`, `disbursement`) |
| on_date | DATE | NOT NULL; una frontera del cuadro (`E_LOAN_EVENT_DATE`), salvo en las disposiciones y las amortizaciones anticipadas: cualquier día posterior a la firma. UNIQUE (loan_id, on_date, kind) |
| amount | TEXT(4) | NULL, CHECK > 0. CHECK: no nulo si y solo si `kind IN ('prepayment','disbursement')` |
| fee | TEXT(4) | NULL, CHECK ≥ 0; solo `prepayment` |
| mode | TEXT | NULL, CHECK IN (`reduce_term`, `reduce_payment`). CHECK: no nulo si y solo si `kind = 'prepayment'` |
| interest_charge | TEXT | NULL, CHECK IN (`next_installment`, `deducted`, `separate`). CHECK: no nulo si y solo si `kind = 'prepayment'` (migración 0024, 16.3.12) |
| periods | INTEGER | NULL. CHECK: no nulo si y solo si `kind IN ('grace','novation')`; `grace` 1–120, `novation` 1–600 |

`loan_payment_link` (cuota del cuadro ↔ cargo; aplicados y descartados):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK AUTOINCREMENT |
| loan_id | INTEGER | NOT NULL, FK → loan ON DELETE CASCADE |
| kind | TEXT | NOT NULL, CHECK IN (`installment`, `prepayment`, `disbursement`) |
| seq | INTEGER | NOT NULL, ≥ 0. `installment`: número de cuota k; los demás, el `id` de su evento (0: la disposición inicial) |
| due_on | DATE | NOT NULL; fecha del vencimiento según el cuadro vigente (se actualiza con él, 5.13.7) |
| movement_id | INTEGER | NOT NULL, FK → movement ON DELETE CASCADE |
| status | TEXT | NOT NULL, CHECK IN (`applied`, `dismissed`) |
| principal, interest, fee | TEXT(4) | NULL, CHECK ≥ 0. CHECK: los tres no nulos si y solo si `status = 'applied'`. Regla: suman \|`amount`\| del movimiento |
| created_at | TEXT | NOT NULL (UTC) |
| created_by | TEXT | NOT NULL, actor |

Índices: `ux_llink_movement UNIQUE (movement_id) WHERE status = 'applied'`, `ux_llink_due UNIQUE
(loan_id, kind, seq) WHERE status = 'applied' AND kind = 'installment'`, `ux_llink_dismissed UNIQUE (loan_id, kind, seq,
movement_id) WHERE status = 'dismissed'`, `ix_llink_movement (movement_id)`. Regla de aplicación: un
movimiento no tiene a la vez enlace `applied` aquí y en `planned_link`, ni está en un
`movement_match` aplicado. **Protección mínima**: cambiar el importe, la divisa, la cuenta o el
tipo de un movimiento con enlace `applied` da 409 `E_MOVEMENT_HAS_LOAN_LINK` (hay que deshacer
antes el enlace), porque el reparto guardado dejaría de sumar su importe; la fecha, la descripción y
la categoría sí se pueden cambiar. Borrar el movimiento o revertir su lote borra el enlace
(CASCADE).

**Migración 0011** (una revisión de Alembic, reversible): crea, por este orden, `value_series`,
`value_index`, `depreciation_table` (con las 13 filas de `es_vehicle_age`), `asset`,
`asset_holder`, `asset_valuation`, `loan`, `loan_holder`, `loan_asset`, `loan_rate_period`,
`loan_event` y `loan_payment_link` con sus índices, e inserta la categoría de primer nivel
`expense.loan_interest` (`kind = 'expense'`, `name` NULL, `sort_order` tras las existentes). Esta
parte no modifica ninguna tabla existente; si el bloque T (6.8.10) sale con la 0.1.0.dev6, la misma
revisión añade además `movement.transfer_value`, reconstruye `movement_match` y crea
`movement_match_leg`, y su `downgrade` es el de 6.8.10. `downgrade`: borra las tablas en orden inverso, borra las reglas
de categorización que apunten a `expense.loan_interest` y la categoría (los movimientos que la
tuvieran como categoría manual quedan sin categoría, `ON DELETE SET NULL`). **Es con pérdida**
(bienes, préstamos, índices y esas reglas); el test de CI comprueba que el resto de tablas vuelve
idéntico.

#### `category` (categoría de ingresos y gastos)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| parent_id | INTEGER | NULL, FK → category ON DELETE RESTRICT. NULL = categoría de primer nivel. Regla de aplicación: el padre tiene `parent_id IS NULL` (**dos niveles como máximo**) y el mismo `kind`. |
| kind | TEXT | NOT NULL, CHECK IN (`income`, `expense`, `internal`). `internal` = movimiento entre el patrimonio propio que no se ha podido registrar como transferencia emparejada (p. ej. un cargo en la cuenta corriente para comprar un fondo de una cuenta sin caja); no cuenta ni como ingreso ni como gasto (5.10). |
| system_key | TEXT | NULL, UNIQUE, `[a-z0-9_.]{1,40}`. Clave de las categorías del conjunto inicial; su nombre sale del catálogo de traducciones (gettext) mientras `name` sea NULL. |
| name | TEXT | NULL, 1–60. Nombre propio; si una categoría inicial se renombra, este nombre sustituye a la traducción. CHECK (`name IS NOT NULL OR system_key IS NOT NULL`). Unicidad: índice único sobre `(coalesce(parent_id, 0), lower(name))` donde `name IS NOT NULL`. |
| sort_order | INTEGER | NOT NULL, por defecto 0 |
| archived_at | TEXT | NULL. Una categoría con movimientos o reglas se archiva en lugar de borrarse. |

Conjunto inicial (se crea en la migración; editable, archivable y traducido es/en). Claves de
primer nivel y, entre paréntesis, las de segundo nivel:

- `income`: `income.salary` (nómina), `income.self_employment` (actividad profesional),
  `income.pension_benefits` (prestaciones y pensiones), `income.interest` (intereses de cuentas),
  `income.refunds` (devoluciones de impuestos y reembolsos), `income.other`.
- `expense`: `expense.housing` (`.rent_mortgage`, `.utilities`, `.community_fees`,
  `.maintenance`), `expense.food` (`.groceries`, `.restaurants`), `expense.transport` (`.fuel`,
  `.public_transport`, `.vehicle`), `expense.health`, `expense.education`, `expense.leisure`
  (`.subscriptions`, `.travel`), `expense.shopping`, `expense.insurance`, `expense.taxes`,
  `expense.bank_fees`, `expense.gifts_donations`, `expense.other` y, desde la migración 0011,
  `expense.loan_interest` (intereses de préstamos; la usan las cuotas enlazadas, 5.10). Desde la
  migración 0023, `expense.taxes` («Impuestos y tasas») tiene `.taxes` y `.admin_fees`, y
  `expense.insurance` tiene `.home`, `.vehicle`, `.health`, `.life` y `.other` (16.2.1).
- `internal`: `internal.own_assets` (movimiento entre cuentas o inversiones propias).

#### `category_rule` (regla de categorización)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| priority | INTEGER | NOT NULL, 1–100 000; se evalúan en orden ascendente y, a igualdad, por `id`. Gana la primera que encaja. |
| field | TEXT | NOT NULL, CHECK IN (`description`, `counterparty`) |
| op | TEXT | NOT NULL, CHECK IN (`equals`, `starts_with`, `contains`) |
| value | TEXT | NOT NULL, 1–100; se guarda normalizado como en IMPORT_PROFILES § 2. **Literal**: sin comodines ni expresiones regulares. |
| sign | TEXT | NOT NULL, CHECK IN (`any`, `positive`, `negative`), por defecto `any`; restringe por el signo de `amount` |
| account_id | INTEGER | NULL, FK → account ON DELETE CASCADE; NULL = todas las cuentas con `track_cashflow = 1` |
| category_id | INTEGER | NOT NULL, FK → category ON DELETE RESTRICT |
| active | INTEGER | NOT NULL, 0/1 |

Índice `(active, priority, id)`. Máximo **500 reglas** por instalación (límite de aplicación,
THREAT_MODEL INC-D1). Solo las crea, edita y aplica un `admin`. Las reglas **no** forman parte de
los perfiles de importación (PER-T4); no hay exportación de reglas aparte en la 1.0 y, si se
añade, pasará por el detector de datos personales con confirmación (INC-I2). Las categorías no
alteran FIFO, TWR, XIRR ni ningún cálculo de patrimonio: solo las estadísticas de 5.10.

#### `app_user` y `user_session` (solo en modo independiente)

`app_user`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| username | TEXT | NOT NULL, 3–64, UNIQUE sobre la forma normalizada (NFKC + casefold) |
| password_hash | TEXT | NOT NULL, argon2id (formato PHC; `t=3`, `m=65536 KiB`, `p=4`) sobre `HMAC-SHA256(pepper.key, contraseña)`. `pepper.key` es un fichero propio en `/data` (32 bytes, `0600`) distinto de `secret.key` y que no se rota (ASVS 2.4.5; propuesta, ver DECISIONS). |
| initial_password_expires_at | TEXT | NULL. Contraseña inicial o restablecida por un administrador: aleatoria, de cambio obligatorio en el primer acceso, caduca a las 72 h (ASVS 2.3.1). |
| role | TEXT | NOT NULL, CHECK IN (`admin`, `viewer`, `guest`), por defecto `guest` (niveles en 9.1) |
| locale | TEXT | NOT NULL, CHECK IN (`es`, `en`) |
| failed_logins | INTEGER | NOT NULL, ≥ 0 |
| next_attempt_at | TEXT | NULL. Fin del retardo **por cuenta**, persistente e independiente de la IP: desde el fallo 21 desde el último acceso correcto (`failed_logins` > 20) la cuenta espera `2^(n−21)` s, máximo 15 min; sin bloqueo permanente (THREAT_MODEL AUT-S1). Un acceso correcto, el fin de la espera o el restablecimiento de la contraseña por un administrador lo borran. Los retardos por IP y por par cuenta+IP se llevan en memoria. |
| must_change_password | INTEGER | NOT NULL, 0/1 |
| disabled | INTEGER | NOT NULL, 0/1 |
| last_login_at | TEXT | NULL |
| password_changed_at | TEXT | NOT NULL |

`user_session`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| token_sha256 | TEXT | PK; huella del token aleatorio de 256 bits (el token solo existe en la cookie) |
| public_id | TEXT | NOT NULL, UNIQUE, 16 bytes aleatorios en hex; identifica la sesión en la pantalla de sesiones activas sin exponer el token |
| user_id | INTEGER | NOT NULL, FK ON DELETE CASCADE |
| created_at | TEXT | NOT NULL |
| last_seen_at | TEXT | NOT NULL |
| reauth_at | TEXT | NULL. Última reautenticación; las operaciones sensibles exigen que tenga menos de 5 min. |
| idle_expires_at | TEXT | NOT NULL (por defecto + 30 min de inactividad) |
| absolute_expires_at | TEXT | NOT NULL (por defecto + 12 h) |
| user_agent_family | TEXT | NULL, ≤ 40 (solo la familia del navegador, para reconocer la sesión en la lista) |

Índices: `(user_id)` y `(absolute_expires_at)` para la purga. El token se regenera al autenticar;
al cambiar la contraseña se cierran las demás sesiones del usuario.

**Token CSRF** (ambos modos, sin cookie): `HMAC-SHA256(secret.key, identidad ‖ caducidad)`,
donde la identidad es el `public_id` de la sesión (modo independiente) o el `X-Remote-User-Id`
validado (modo Ingress). Caduca a las 12 h, viaja en un campo de formulario o en la cabecera
`X-CSRF-Token` y se compara en tiempo constante. `secret.key` (32 bytes) se genera en el primer
arranque en `/data` con permisos `0600`.

**Primer administrador** (modo independiente): sin usuarios, `/setup` exige un token de un solo
uso de 128 bits que se escribe en el log del contenedor en el primer arranque (o que se pasa por
variable de entorno), caduca a las 24 h y solo se guarda su huella en `setting`
(`setup_token_sha256`, `setup_token_expires_at`). No hay cuentas por defecto.

#### `ha_user` (solo en modo add-on)

Nivel de acceso de cada usuario de Home Assistant que ha entrado en Caudal (9.1). La identidad la
da Ingress; aquí solo se guarda lo mínimo para asignar el nivel. **La fila se crea con nivel
`guest` en el primer acceso**, para que un `admin` vea al usuario en la lista. Caudal no consulta
la lista de usuarios de HA: un usuario de HA que **nunca ha abierto Caudal no aparece** hasta su
primer acceso.

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK (id interno; es lo único que va a logs y `audit_log`, THREAT_MODEL ING-I1) |
| ha_user_id | TEXT | NOT NULL, UNIQUE; valor de `X-Remote-User-Id` validado con `^[0-9a-f]{32}$` [V: formato del id de usuario de HA; si no es hexadecimal de 32, se ajusta la regla en la fase 5]. El nivel se asocia **siempre** a este id, nunca al nombre. |
| ha_username | TEXT | NULL, ≤ 64; de `X-Remote-User-Name`, saneado. Solo para la pantalla de niveles y para la opción `admins` (9.1). |
| looks_like | TEXT | NULL, ≤ 64. A qué nombre se parece el de la última visita (sin invisibles, formas Unicode plegadas y solo caracteres de un nombre corriente), calculado de la cabecera completa. Solo para detectar imitaciones de la opción `admins` (auditoría de seguridad H4-1). |
| plain | BOOLEAN | NOT NULL, por defecto 0. El nombre de la última visita es corriente (letras, cifras, espacios y puntuación) y puede ligar un administrador o usar una concesión. |
| display_name | TEXT | NULL, ≤ 64; de `X-Remote-User-Display-Name`, saneado; solo para la pantalla de niveles. Nunca en logs ni en `audit_log`. |
| assigned_role | TEXT | NOT NULL, CHECK IN (`admin`, `viewer`, `guest`), por defecto `guest`. Nivel que asigna un administrador de Caudal. |
| bound_admin_name | TEXT | NULL, UNIQUE. Nombre de la opción `admins` del add-on ligado a este id en su primer acceso (9.1). Si después otro id presenta ese nombre, no recibe `admin`, se avisa en la pantalla de niveles y queda en `audit_log` (`role.admin_name_conflict`). Una entrada de la opción que no es un nombre corriente no liga a nadie (`role.admin_name_refused`), pero un enlace hecho antes se mantiene mientras la entrada siga en la opción. |
| first_seen_at | TEXT | NOT NULL |
| last_seen_at | TEXT | NOT NULL |

Nivel efectivo (leído de la base de datos **en cada petición**, THREAT_MODEL WEB-E2) = `admin` si
`bound_admin_name` está en la opción `admins` vigente (administrador inicial, no degradable desde
Caudal); si no, `assigned_role`. Los cambios de nivel se registran en `audit_log` (`role.change`,
con actor, objetivo, nivel anterior y nuevo, por id interno).

#### `ha_grant` (solo en modo add-on, 0.1.0.dev14)

Nivel dado **por adelantado** a un usuario de Home Assistant que nunca ha abierto Caudal. Caudal
sigue sin consultar la lista de usuarios de HA: el administrador escribe el id o el nombre.

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK autoincremental |
| ha_user_id | TEXT | NULL, UNIQUE, `^[0-9a-f]{32}$` |
| ha_username | TEXT | NULL, UNIQUE, 1–64, normalizado como la opción `admins` (como compara HA: sin espacios en los extremos y casefold; solo nombres corrientes) |
| role | TEXT | NOT NULL, CHECK `viewer`: **nunca `admin` por adelantado** |
| created_at, created_by | TEXT | NOT NULL |

Exactamente una de las dos claves (CHECK). En el primer acceso de un id sin fila en `ha_user`, se
busca una concesión por id y, si no hay, por el nombre presentado; la fila nace con ese nivel, la
concesión se borra en la misma transacción y queda `role.grant_used`. No se admite para un id o
nombre que ya tiene fila (`E_HA_USER_SEEN`) ni para un nombre de la opción `admins`
(`E_ADMIN_FIXED`); como mucho 100 pendientes. Una concesión sin usar no cuenta como administrador.

**Revocar acceso** (`POST /ha-users/{id}/revoke`) es `assign` a `guest`, con sus mismas reglas
(confirmación escrita, no a uno mismo, no a los administradores de la opción, `E_LAST_ADMIN`).
`assign`, `revoke` y `grant` comprueban dentro de la transacción de escritura (`BEGIN IMMEDIATE`)
que su autor **sigue siendo** administrador efectivo: dos administradores que se revocan a la vez
se serializan y el segundo recibe `E_FORBIDDEN`, así que nunca quedan los dos sin nivel.

#### `audit_log` (auditoria)

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK AUTOINCREMENT |
| at | TEXT | NOT NULL |
| actor_kind | TEXT | NOT NULL, CHECK IN (`user`, `ha`, `system`) |
| actor_id | TEXT | NULL, ≤ 64 (id de `app_user`, id interno de `ha_user` —nunca el nombre— o nombre de la tarea) |
| action | TEXT | NOT NULL, ≤ 64, de una lista cerrada en código (`login.ok`, `login.fail`, `import.commit`, `movement.update`, `export.data`, `role.change`, `role.admin_name_conflict`, `provider_secret.set`, `provider_secret.delete`, `provider.disabled_auth`, `category.bulk_apply`, `data.wipe`…) |
| object_type | TEXT | NULL |
| object_id | INTEGER | NULL |
| outcome | TEXT | NOT NULL, CHECK IN (`ok`, `denied`, `error`) |
| detail | TEXT | NULL, JSON ≤ 2 KiB **sin importes, nombres, alias ni contenido de ficheros** |

Índice `(at)`. Retención por defecto: 730 días (se purga en la tarea diaria).

#### `setting`

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| key | TEXT | PK, de una lista cerrada en código |
| value | TEXT | NOT NULL, JSON validado con el modelo pydantic de esa clave |

Claves de la 1.0: `base_currency` (por defecto `EUR`), `timezone` (IANA, por defecto la del
sistema o la de HA), `default_locale`, `daily_job_time` (`HH:MM`, por defecto `22:30`),
`providers_enabled` (lista de ids; por defecto solo `ecb`), `prices_auto` (interruptor global de la descarga automática, `true`/`false`; por defecto `true`),
`providers_manual_only` (lista de ids que la tarea diaria no consulta, solo «Actualizar ahora»; por
defecto vacía), `provider_daily_budget` (peticiones al día por proveedor, solo por debajo del máximo
en código, para planes pequeños; por defecto el máximo), `tolerance_units` (`0.001`),
`tolerance_cash` (`0.01`), `tolerance_value` (`1.00`), `stale_price_days` (`5`),
`mqtt_enabled` (`false`), `mqtt_sensors` (lista de claves activas de la sección 11; por defecto
todas las agregadas sin las de titular, las de ahorro ni las tres de la fase 8c), `mqtt_rounding` (`none`, `1`, `10`, `100` o `1000`
unidades de divisa; por defecto `none`), `audit_retention_days` (`730`),
`liquidity_horizon_months` (`12`), `allowed_hosts` (solo modo independiente, para
`TrustedHostMiddleware`; por defecto `["localhost", "127.0.0.1"]`),
`provider_priority_default` (orden por defecto de los proveedores por clase de instrumento al
crear fuentes; 7), `projection_return_pct` (rentabilidad anual supuesta de la proyección, por
defecto `3.00`, rango −20 a 20), `projection_horizon_months` (`120`, rango 12–600),
`projection_savings_window` (`12` o `3` meses; por defecto `12`), `setup_token_sha256` y
`setup_token_expires_at` (internas). La clave `ha_allowed_user_ids` del
borrador desaparece: la sustituyen los niveles de `ha_user` (todo usuario de HA entra, como
`guest` si nadie le asigna otro nivel). `allowed_hosts` no admite comodines.

**Claves de API de los proveedores de precios** (7; THREAT_MODEL D-16): no están en `setting` ni
en la base de datos. Se guardan en `/data/provider_keys.json` (`0600`, escritura atómica), un
objeto `{id_proveedor: clave}` validado con pydantic (clave de 8 a 128 caracteres imprimibles
ASCII). En modo independiente, si existe el secreto de Docker `/run/secrets/caudal_<proveedor>`,
tiene prioridad y la interfaz lo muestra como «gestionada fuera». Nunca entran en ninguna
exportación (completa ni de perfiles), en los logs, en `audit_log` (solo `provider_secret.set` y
`provider_secret.delete`, sin el valor) ni en ninguna respuesta HTTP: el campo es de solo
escritura y muestra solo «configurada» con la fecha. Darla de alta o cambiarla es una acción
`A+R`. Así, una copia suelta de la base de datos no las contiene.

#### `daily_account_value` y `daily_flow` (caché derivada)

No son fuente de verdad; se pueden borrar y reconstruir en cualquier momento.

`daily_account_value`:

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| account_id | INTEGER | PK compuesta, FK ON DELETE CASCADE |
| on_date | DATE | PK compuesta |
| value_base | TEXT(4) | NOT NULL; valor al cierre de las bolsas de la cuenta (posiciones, caja propia y valor en tránsito hacia ella) |
| cost_base | TEXT(4) | NOT NULL |
| flags | INTEGER | NOT NULL; máscara de bits: `stale_price`, `stale_fx`, `unpriced`, `negative_cash`, `unpaired_transfer` |

`daily_flow`: transferencias de valor **entre cuentas** o con EXTERIOR, agregadas por día y por
contrapartida (5.2). Las transferencias entre bolsas de la misma cuenta no se guardan.

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| id | INTEGER | PK |
| on_date | DATE | NOT NULL |
| from_account_id | INTEGER | NULL = EXTERIOR; FK ON DELETE CASCADE |
| to_account_id | INTEGER | NULL = EXTERIOR; FK ON DELETE CASCADE |
| value_base | TEXT(4) | NOT NULL, CHECK > 0 |

CHECK: `from_account_id IS NOT NULL OR to_account_id IS NOT NULL` y
`from_account_id IS NOT to_account_id`. Índice único
`(on_date, coalesce(from_account_id, 0), coalesce(to_account_id, 0))`.

**Los flujos de un ámbito no se obtienen sumando entradas y salidas por cuenta**, porque una
transferencia interna aparecería como entrada en una cuenta y salida en otra e inflaría el
denominador del TWR. Se calculan por contrapartida (5.2): con w(x) el peso de la cuenta x en el
ámbito (0 para EXTERIOR y para las cuentas fuera del ámbito), cada fila aporta un flujo neto
`(w(to) − w(from)) × value_base`; `I_d` es la suma de los netos positivos y `O_d`, la de los
negativos.

La invalidación es por cuenta desde la fecha más antigua afectada: cualquier cambio en
movimientos, precios, tipos de cambio, `settlement_account_id` o `cash_account_id` borra las filas
de las cuentas afectadas (y sus contrapartidas) con `on_date ≥` esa fecha. Se reconstruye al
consultar o en la tarea diaria.

### 4.3 Tipos de movimiento y sus efectos

Correspondencia con el borrador: aportación → `contribution`, retirada → `withdrawal`, compra →
`buy`, venta → `sell`, traspaso_entrada → `transfer_in`, traspaso_salida → `transfer_out`,
dividendo → `dividend`, interés → `interest`, comisión → `fee`, retención → `tax`, ajuste →
`adjustment`; desdoblamiento y contrasplit → `split` (fase 3, decisión 8).

**Bolsa de caja de un movimiento**: si el movimiento tiene `cash_account_id`, es la caja de esa
cuenta; si no y la cuenta tiene `settlement_account_id`, es la caja de la cuenta de liquidación;
si no y `cash_tracking = 1`, es la caja propia en `currency`; si no, es **EXTERIOR** (el dinero
viene de fuera del sistema o sale fuera).

**Bolsa de resultados de la cuenta** (R_a): cada cuenta tiene una bolsa de valor siempre 0, de
clase `cash`, a la que se imputan los resultados sin instrumento (comisiones, impuestos e
intereses de la cuenta) cuando la bolsa de caja es EXTERIOR. Así no desaparecen del rendimiento
de la cuenta (5.2).

| Tipo | instrument | units | amount (caja) | Coste FIFO | Validación |
| --- | --- | --- | --- | --- | --- |
| `contribution` | NULL | NULL | > 0 | — | La bolsa de caja no puede ser EXTERIOR |
| `withdrawal` | NULL | NULL | < 0 | — | Ídem |
| `buy` | obligatorio | > 0 | ≤ 0 | Crea un lote: unidades, coste = \|amount_base\|, fecha = trade_date | — |
| `sell` | obligatorio | < 0 | ≥ 0 | Consume lotes FIFO; plusvalía realizada = amount_base − coste consumido | No puede dejar unidades negativas |
| `transfer_out` de valores | obligatorio | < 0 | 0 | Consume lotes FIFO y los traslada a la pareja o a las entradas de su grupo (6.8.6) | `amount` debe ser 0; el valor de mercado va en `price` o se calcula con el precio del día; el importe del fichero va en `transfer_value` (6.8.2) |
| `transfer_in` de valores | obligatorio | > 0 | 0 | Recibe los lotes de la pareja (o su parte de los del grupo) con coste y fecha originales (5.4, 6.8.6) | Sin pareja ni grupo: lote con `cost_override` o valor de mercado y aviso |
| `transfer_out` de efectivo | NULL | NULL | < 0 | — | Transferencia entre cajas propias; la bolsa de caja no puede ser EXTERIOR; sin pareja, aviso `unpaired_transfer` |
| `transfer_in` de efectivo | NULL | NULL | > 0 | — | Ídem |
| `dividend` | obligatorio | NULL | > 0 | — | `tax` y `fee` desglosan la retención y los gastos (amount = bruto − tax − fee) |
| `interest` | NULL o instrumento | NULL | > 0 | — | Ídem |
| `fee` | NULL o instrumento | NULL o < 0 | ≠ 0 si no hay units | Con unidades: consume lotes FIFO (comisión cobrada en participaciones) | `amount` > 0 = **devolución** de comisión; con unidades, `amount ≤ 0` |
| `tax` | NULL o instrumento | NULL o < 0 | ≠ 0 si no hay units | Igual que `fee` | `amount` > 0 = **devolución** de impuesto |
| `adjustment` | NULL o instrumento | ≠ 0 o NULL | cualquiera | Unidades > 0: lote con `cost_override` (o valor de mercado del día); < 0: consume FIFO y retira el coste sin realizar plusvalía («coste retirado») | Requiere `description` |
| `split` | obligatorio | NULL | 0 | Cada lote vivo de (cuenta, instrumento): unidades × `split_to` / `split_from`; coste y fecha de adquisición intactos (5.4) | `split_from` y `split_to` enteros de 1 a 1 000 000 y distintos; `price`, `amount_base` (NULL o 0), `fee`, `tax`, `cost_override`, `cash_account_id` y `transfer_peer_id` vacíos; la posición tiene que tener unidades > 0 ese día |

Notas:

- `amount` siempre incluye comisiones e impuestos de la operación: en una compra es el cargo
  total y en una venta, el abono neto. `fee` y `tax` solo lo desglosan.
- Una **devolución** de comisión o de impuesto es un `fee` o `tax` con `amount > 0`: es resultado
  (positivo), no un flujo externo, igual que `FEES_REFUND` y `TAX_REFUND` en Portfolio
  Performance. `adjustment` queda para correcciones de datos y saldos iniciales, que sí son
  flujos externos.
- **Saldo inicial**: cuando el histórico de una cuenta empieza con saldo, se registra un
  `adjustment` de caja (o de unidades, con `cost_override`) con fecha del día anterior al primer
  movimiento y descripción «saldo inicial». Es un flujo externo de entrada, igual que una
  aportación. Se crea a mano o con la opción `cash.opening_balance: from_first_row` del perfil
  (IMPORT_PROFILES § 16), que lo calcula como `saldo de la primera fila − importe de la primera
  fila`. El perfil solo lo propone si la cuenta **no tiene ningún movimiento** (anterior o
  posterior): con movimientos, la fila queda `skipped` con el aviso `W_OPENING_SKIPPED`, para que
  un extracto antiguo importado después de uno reciente no duplique el saldo.
- **Desdoblamiento y contrasplit** (`split`, fase 3): `split_from` participaciones antiguas pasan
  a ser `split_to` nuevas. Un desdoblamiento 1:10 es `split_from = 1`, `split_to = 10` (factor
  10); un contrasplit 10:1 es `split_from = 10`, `split_to = 1` (factor 0,1). Se guarda la
  proporción como dos enteros y no un factor decimal para que cualquier proporción (3:1, 2:3) sea
  exacta (decisión del 2026-12-20 en DECISIONS, «Fase 3»). No es un flujo ni un resultado: no
  tiene piernas (5.2), no mueve caja y no cambia el coste; el valor no cambia porque el precio
  se ajusta en la proporción inversa (5.3). Las demás operaciones societarias (fusiones,
  escisiones, canjes) se registran como `adjustment`. **En v1 los perfiles de importación no
  producen `split`**: los desdoblamientos se dan de alta a mano (alta manual, `ManualMovements` en 8.2) o llegan por el
  importador de Portfolio Performance, que reescribe el histórico y no necesita el tipo. Un
  `schema: 2` con columnas de proporción para los extractos queda pendiente de decisión del
  mantenedor (DECISIONS, «Pendiente»).
- **Orden dentro del día** (para FIFO y saldos): `trade_date`, después prioridad por tipo
  (`split`, `contribution`, `transfer_in`, `buy`, `dividend`, `interest`, `adjustment`, `sell`,
  `transfer_out`, `fee`, `tax`, `withdrawal`), después `seq` y por último `id`.

## 5. Cálculos

### 5.1 Contexto numérico

- `decimal.Context(prec=34, rounding=ROUND_HALF_EVEN, traps=[InvalidOperation, DivisionByZero, Overflow])`,
  fijado explícitamente en cada función pública del motor (`localcontext`).
- Nada de `float` en `app/core/calc`; una regla de semgrep lo hace cumplir.
- Redondeo solo al persistir (escalas de 4.1) y al presentar (2 decimales en importes y
  porcentajes; 4 en participaciones en pantalla).
- Los resultados intermedios (TWR diario, XIRR) se mantienen con 34 dígitos.

### 5.2 Bolsas, valor y flujos

El motor trabaja con **bolsas**: cada posición (cuenta, instrumento), cada caja (cuenta, divisa) y
una bolsa EXTERIOR. Un **ámbito** S es un conjunto ponderado de bolsas:

| Ámbito | Bolsas (peso) |
| --- | --- |
| Hogar | Todas las posiciones, cajas y bolsas de resultados (1) |
| Cuenta *a* | Posiciones de *a*, caja de *a* y R_a (1). La caja de la cuenta de liquidación **no** forma parte de *a*. |
| Titular *h* | Todas las bolsas de las cuentas de *h* (`share_pct`/100) |
| Entidad *e* | Bolsas de las cuentas de *e* (1) |
| Clase de activo *c* | Posiciones cuyo instrumento es de clase *c*; la clase `cash` = todas las cajas y bolsas R_a (1) |
| Instrumento *i* | Posiciones de *i* en todas las cuentas (1) |

Cada movimiento se descompone en **piernas**: transferencias de valor entre bolsas y
resultados (ingreso o gasto) imputados a una bolsa. Un **flujo externo** de S es una
transferencia que cruza la frontera de S. Los resultados nunca son flujos.

| Tipo | Piernas (valores en divisa base) |
| --- | --- |
| `contribution` a | EXTERIOR → caja: a |
| `withdrawal` a | caja → EXTERIOR: \|a\| |
| `buy` | caja → posición: \|amount_base\| |
| `sell` | posición → caja: amount_base |
| `transfer_out` / `transfer_in` de valores, emparejados | posición origen → posición destino: m (valor de mercado del origen en la fecha de salida), con fecha de la salida. Entre ambas fechas, el valor m se atribuye a la posición destino («en tránsito»); la diferencia entre m y el valor de llegada es resultado del destino. |
| `transfer_out` / `transfer_in` de efectivo, emparejados | caja origen → caja destino: \|a\|, con fecha de la salida; en tránsito hasta la llegada, igual que los valores |
| `transfer_out` sin pareja (valores o efectivo) | bolsa → EXTERIOR: m o \|a\| (con aviso `unpaired_transfer`) |
| `transfer_in` sin pareja | EXTERIOR → bolsa: m o a (con aviso) |
| `dividend` a (bruto g = a + tax + fee) | resultado +g en la posición; resultado −(tax + fee) en la posición; posición → caja: a |
| `interest` a | igual que `dividend`, en el instrumento si lo hay; si no, resultado en la caja (o en R_a si la caja es EXTERIOR, con R_a → EXTERIOR: a) |
| `fee` / `tax` en caja, importe a (negativo = cargo, positivo = devolución) | resultado a en el instrumento, con transferencia caja → instrumento −a (o instrumento → caja si es devolución); sin instrumento, resultado en la caja (o en R_a, con transferencia EXTERIOR ↔ R_a, si la caja es EXTERIOR) |
| `fee` / `tax` en unidades | resultado −(valor de las unidades) en la posición; sin transferencias |
| `adjustment` | EXTERIOR ↔ posición o caja por el valor de mercado (o `amount`) |
| `split` | ninguna (ni transferencias ni resultados) |

Si la bolsa de caja es EXTERIOR, las transferencias con «caja» lo son con EXTERIOR. Ejemplo: en
una cuenta de fondos sin caja, una compra es una entrada externa de la cuenta, un dividendo pagado
fuera es una salida externa y una comisión de custodia cobrada fuera entra como flujo y se pierde
como resultado en R_a (rentabilidad negativa, como corresponde).

**Flujos de un ámbito.** Para cada transferencia t de valor v entre las bolsas x → y, con w(·) el
peso de la bolsa en S (0 si no pertenece a S; EXTERIOR siempre 0), el flujo neto es
`f_t = (w(y) − w(x)) × v`. En el día d, `I_d = Σ f_t positivos` y `O_d = Σ f_t negativos`. Una
transferencia interna a S (w(x) = w(y)) da f_t = 0: **no aumenta el denominador del TWR**. Con
patas en días distintos (traspasos y transferencias de efectivo) el valor en tránsito pertenece a
la bolsa destino desde el día de salida, así que tampoco se crean flujos falsos. Para los ámbitos
formados por cuentas (cuenta, titular, entidad y hogar), estos flujos se obtienen de `daily_flow`
(4.2); para los de clase de activo e instrumento, de las piernas calculadas al vuelo.

**Ejemplo (a mano): compra desde la cuenta de liquidación.** Cuenta corriente C (caja propia) y
cuenta de valores S con `settlement_account_id = C`, ambas del hogar. Al cierre del día 0: C =
1 000,00 y S = 0. El día 1 se compran en S 10 u de un ETF a 50,00 (amount = −500,00, con cargo a
la caja de C); el ETF cierra el día 1 a 51,00. Transferencia: C → S, v = 500,00.

| Ámbito | w(C) | w(S) | f | V_0 | V_1 | r_1 |
| --- | --- | --- | --- | --- | --- | --- |
| Hogar | 1 | 1 | (1 − 1) × 500 = 0 | 1 000,00 | 500,00 + 510,00 = 1 010,00 | (1 010 − 1 000) / 1 000 = **1,00 %** |
| Cuenta S | 0 | 1 | (1 − 0) × 500 = +500 (I_1) | 0 | 510,00 | (510 − 0 − 500) / (0 + 500) = **2,00 %** |
| Cuenta C | 1 | 0 | (0 − 1) × 500 = −500 (O_1) | 1 000,00 | 500,00 | (500 − 1 000 + 500) / 1 000 = **0,00 %** |

Si en el hogar se sumaran por separado la entrada de S (+500) y la salida de C (−500), saldría
r_1 = (1 010 − 1 000 − 500 + 500) / (1 000 + 500) = 0,67 %, que es incorrecto. Portfolio
Performance tampoco trata como flujo una compra liquidada en una cuenta propia.

### 5.3 Valor diario

Para cada día d (fecha local) y cada bolsa:

- Posición: `V = units(d) × P(d) × FX(instrument.currency → base, d)`, donde `units(d)` son las
  participaciones al cierre de d y `P(d)` el precio con fecha ≤ d más reciente que no tenga
  `needs_review = 1`. Si no hay ningún
  precio ≤ d, se usa el precio implícito del último movimiento con unidades (`|amount| / |units|`,
  convertido a la divisa del instrumento) y se marca `unpriced`. Si el precio tiene más de
  `stale_price_days` días hábiles, se marca `stale_price`.
- Desdoblamientos: los precios se guardan tal como cotizaban en su fecha (sin ajustar). Si entre
  la fecha del precio usado (real o implícito) y d hay desdoblamientos del instrumento (fechas en
  (fecha del precio, d]), `P(d)` se multiplica por `split_from / split_to` de cada uno. Un
  precio con la misma fecha que el desdoblamiento ya es posterior a él (el `split` es el primer
  movimiento del día). Cada (instrumento, fecha) cuenta una vez aunque varias cuentas registren
  el mismo desdoblamiento. Así `V` no salta el día del desdoblamiento aunque falte el precio de
  ese día. Una serie de precios ajustada hacia atrás (como la que dan algunos proveedores) no
  es compatible con esta regla: falsearía el valor anterior al desdoblamiento.
- Caja: `V = saldo(d) × FX(divisa → base, d)`.
- Valor en tránsito: m (constante) desde la salida hasta el día anterior a la llegada.
- `V_S(d) = Σ peso × V`.

### 5.4 Coste FIFO y traspasos

- Los lotes se llevan por (cuenta, instrumento). Cada lote tiene `units`, `cost_base` y
  `acquired_on`.
- `buy`: lote nuevo (units, |amount_base|, trade_date).
- `sell`, `fee`/`tax` en unidades y `adjustment` negativo consumen lotes del más antiguo al más
  reciente. Si se consume parte de un lote, el coste consumido es
  `q(cost × tomadas / units_lote, 4)` y el lote conserva `cost − consumido` (el reparto no pierde
  céntimos).
- Plusvalía realizada de `sell` = `amount_base − coste consumido`. En `fee`/`tax` en unidades es
  `valor de mercado − coste consumido`. Un `adjustment` negativo retira el coste sin realizar
  plusvalía.
- `transfer_out` de u_out unidades consume lotes FIFO igual que una venta (**los traspasos
  parciales salen de los lotes más antiguos**) y genera una lista de fragmentos
  `(unidades tomadas, coste, acquired_on)`.
- `transfer_in` de u_in unidades, emparejado: por cada fragmento k crea un lote con
  `units_k = q(u_in × tomadas_k / u_out, 8)` (el último recibe `u_in − Σ anteriores`), el
  `coste_k` del fragmento y su `acquired_on`. **El coste total y las fechas se conservan**; solo
  cambia el número de participaciones, en proporción a las del origen.
- `transfer_in` sin emparejar: un lote con `cost_override` si se indicó o, si no, con el valor de
  mercado, fecha = trade_date y aviso permanente hasta que se empareje.
- Traspasos de una salida a varias entradas o de varias salidas a una entrada (grupos del bloque
  T): reparto del coste por pesos con redondeo acumulado y lotes insertados por fecha de
  adquisición, en 6.8.6. Desde el bloque T, también los lotes de un par se insertan en la cola por
  fecha de adquisición (6.8.6); en el ejemplo siguiente no cambia nada.
- Vender más unidades de las que hay es un error de datos: el cálculo de esa cuenta e instrumento
  se detiene con `E_NEGATIVE_UNITS` (fecha y movimiento) y la pantalla lo muestra.
- Plusvalía latente = `V − Σ cost_base` de los lotes vivos.
- `split` (desdoblamiento o contrasplit, proporción a:b con a = `split_from` y b = `split_to`)
  sobre los lotes vivos de (cuenta, instrumento) al empezar el día del `split` (va el primero
  del día, 4.3), en orden FIFO L_1 … L_n con unidades u_1 … u_n:
  - Error de datos si la posición no tiene unidades (U = Σ u_k = 0): el cálculo de esa cuenta e
    instrumento se detiene con `E_SPLIT_NO_UNITS`, igual que con `E_NEGATIVE_UNITS`. Una
    proporción no válida (fuera de 1 … 1 000 000, a = b, o con unidades, precio, caja o pareja)
    se rechaza al importar o dar de alta y, si llega al motor, lo detiene con `E_SPLIT_INVALID`.
  - Unidades: con `C_k = u_1 + … + u_k` (C_0 = 0), el lote k pasa a tener
    `q(C_k × b / a, 8) − q(C_{k−1} × b / a, 8)` (redondeo acumulado, ROUND_HALF_EVEN; se
    multiplica antes de dividir). Así Σ unidades nuevas = `q(U × b / a, 8)` exactamente y
    ningún lote queda negativo. Con un factor entero (1:10) cada lote es exactamente u_k × 10; en
    un contrasplit cada lote es exacto si u_k × b / a cabe en 8 decimales.
  - `cost_base` y `acquired_on` de cada lote no cambian: Σ coste y las fechas se conservan, y la
    identidad de coste no tiene término nuevo. No hay plusvalía realizada.
  - Un lote que un contrasplit deja con 0 unidades (solo posible con lotes de menos de
    a / b × 10⁻⁸ unidades) conserva su coste y su fecha; la siguiente salida FIFO que llega a él
    lo consume entero (fragmento de 0 unidades con su coste), y si la salida deja la posición
    sin unidades, consume también los lotes de 0 unidades que queden.
  - Ejemplo (a mano, inventado): lotes 100 u / 1 000,00 / 2024-01-10 y 50 u / 600,00 /
    2024-06-10; `split` 1:10 el 2024-09-02 → 1 000 u / 1 000,00 / 2024-01-10 y 500 u / 600,00
    / 2024-06-10; una venta de 1 200 u consume 1 000 u (1 000,00) y 200 u del segundo lote
    (600 × 200 / 500 = 240,00). Un contrasplit 10:1 de 1 000 u y 500 u da 100 u y 50 u.

**Ejemplo FIFO + traspaso (calculado a mano; divisa base EUR; instrumentos inventados)**

Fondo A (`QZ0000000017`), fondo B (`QZ0000000025`):

| # | Fecha | Operación | Cálculo | Lotes resultantes |
| --- | --- | --- | --- | --- |
| 1 | 2024-01-10 | buy A 100 u a 10,00 | coste 1 000,00 | A: L1 100 u / 1 000,00 / 2024-01-10 |
| 2 | 2024-06-10 | buy A 50 u a 12,00 | coste 600,00 | A: L1; L2 50 u / 600,00 / 2024-06-10 |
| 3 | 2025-02-03 | sell A 30 u a 15,00 = 450,00 | consume 30 u de L1: coste 1 000 × 30/100 = 300,00; plusvalía 150,00 | A: L1 70 u / 700,00; L2 50 u / 600,00 |
| 4 | 2025-03-03 | transfer_out A 90 u (valor 1 440,00) | consume L1 entero (70 u / 700,00 / 2024-01-10) y 20 u de L2 (600 × 20/50 = 240,00 / 2024-06-10) | A: L2 30 u / 360,00 |
| 5 | 2025-03-05 | transfer_in B 144 u (emparejado con 4) | 144 × 70/90 = 112 u con 700,00; último: 144 − 112 = 32 u con 240,00 | B: L1' 112 u / 700,00 / 2024-01-10; L2' 32 u / 240,00 / 2024-06-10 |
| 6 | 2025-05-02 | sell B 120 u a 11,00 = 1 320,00 | 112 u de L1' (700,00) + 8 u de L2' (240 × 8/32 = 60,00) = 760,00; plusvalía 560,00 | B: L2' 24 u / 180,00 / 2024-06-10 |

Comprobación: coste aportado 1 600,00 = realizado (300,00 + 760,00) + vivo (360,00 + 180,00).
El traspaso no realiza plusvalía y los lotes de B conservan las fechas de 2024.

**Identidad de coste** (propiedad que se prueba en la fase 1): Σ coste de los lotes creados por
`buy`, `adjustment` positivo y `transfer_in` sin pareja = Σ **coste realizado** (consumido por
`sell` y por `fee`/`tax` en unidades) + Σ **coste retirado** (consumido por `adjustment`
negativo y por `transfer_out` sin pareja) + Σ **coste vivo**. Los traspasos emparejados no
cambian ningún término.

### 5.4 bis Ingresos, comisiones e impuestos

`PerformanceSummary` (8.4) desglosa en el periodo, en divisa base:

- `income_gross` = Σ de `dividend` e `interest` de (`amount + tax + fee`), es decir, el bruto.
- `taxes` = Σ `tax` de `dividend` e `interest` (retenciones) + Σ (−`amount`) de los movimientos
  `tax` sin unidades (las devoluciones restan) + valor de las unidades de `tax` en unidades.
- `fees` = Σ `fee` de `dividend` e `interest` + Σ (−`amount`) de los movimientos `fee` sin
  unidades (las devoluciones restan) + valor de las unidades de `fee` en unidades. Las comisiones
  y los impuestos incluidos en `buy` y `sell` **no** se suman aquí: forman parte del coste o del
  importe neto y ya están en la plusvalía. Se muestran aparte, como informativos, en
  `trading_costs` = Σ `fee` + `tax` de `buy` y `sell`.
- `income_net` = `income_gross − taxes − fees`.

Ejemplo (a mano): un dividendo bruto de 100,00 con una retención de 19,00 (amount = 81,00,
tax = 19,00), una comisión de custodia de −5,00 y una devolución de comisión de +2,00, y una
compra con amount = −1 001,50 y fee = 1,50. Resultado: `income_gross` = 100,00; `taxes` = 19,00;
`fees` = 5,00 − 2,00 = 3,00; `income_net` = 100,00 − 19,00 − 3,00 = 78,00; `trading_costs` = 1,50.

### 5.5 TWR (Dietz modificado con subperiodos diarios)

- Subperiodo = un día natural. Para un subperiodo, la fórmula de Dietz modificado es
  `r = (V1 − V0 − ΣF) / (V0 + Σ w·F)`, donde w es la fracción del subperiodo que el flujo
  permanece invertido. Con subperiodos de un día se fija la convención **entradas al inicio del
  día (w = 1) y salidas al final (w = 0)**, la misma que usa Portfolio Performance, así que
  `r_d = (V_d − V_{d−1} − I_d − O_d) / (V_{d−1} + I_d)`.
- Si `V_{d−1} + I_d = 0`, entonces `r_d = 0` (no hay nada invertido). Si es < 0 (caja negativa),
  `r_d = 0` y el resultado se marca `unreliable`.
- TWR del periodo [s, e] (ambos incluidos) = `Π_{d=s..e} (1 + r_d) − 1`, con
  `V_{s−1}` = valor al cierre del día anterior a s.
- Anualizado solo si e − s + 1 ≥ 365 días: `(1 + TWR)^(365 / (e − s + 1)) − 1`.
- «Rentabilidad del año» = TWR del 1 de enero (o de la primera fecha con valor) a hoy, sin anualizar.

**Ejemplo TWR (a mano)**

| Día | V_{d−1} | I_d | O_d | V_d | r_d |
| --- | --- | --- | --- | --- | --- |
| 1 | 1 000,00 | 500,00 | 0 | 1 560,00 | (1 560 − 1 000 − 500) / 1 500 = 0,04 |
| 2 | 1 560,00 | 0 | −200,00 | 1 340,00 | (1 340 − 1 560 + 200) / 1 560 = −0,0128205128… |

TWR = 1,04 × (1 540 / 1 560) − 1 = 1 601,6 / 1 560 − 1 = **0,0266666667 (2,67 %)**.

### 5.6 XIRR

- Flujos desde el punto de vista del inversor en [s, e]: `(s, −V_{s−1})` si no es 0; por cada
  día d con flujos, `(d, −(I_d + O_d))`; y `(e, +V_e)`.
- `t_i = (d_i − s) / 365` días naturales (actual/365, igual que Portfolio Performance).
- Se resuelve `NPV(x) = Σ c_i (1 + x)^(−t_i) = 0` con x > −1.
- Newton desde x₀ = 0,1, `x ← x − NPV/NPV'`; converge si |Δx| < 10⁻¹² y |NPV| < 10⁻⁶ × Σ|c_i|;
  máximo 50 iteraciones.
- Si Newton no converge, sale de (−0,9999; 1 000) o la derivada es 0, se aplica bisección en
  [−0,9999; 1 000] si NPV cambia de signo en los extremos (tolerancia 10⁻¹⁰, máximo 300
  iteraciones). Si no cambia de signo, error `XirrNoSolution`; la interfaz muestra «no
  calculable», nunca un número.
- Sin flujos de signo contrario (todo positivo o todo negativo): `XirrNoSolution`.

**Ejemplo XIRR (a mano)**: −1 000,00 el 2025-01-01, −1 000,00 el 2026-01-01 (365 días) y
+2 310,00 el 2027-01-01 (730 días). Con v = 1/(1+x): 2 310 v² − 1 000 v − 1 000 = 0 →
v = (1 000 + √(1 000 000 + 9 240 000)) / 4 620 = 4 200 / 4 620 = 1/1,1 → **x = 0,10 (10 %)**.
Comprobación: 1 000 × 1,1² + 1 000 × 1,1 = 1 210 + 1 100 = 2 310.

### 5.7 Conciliación

Sobre cada `position_snapshot` (cuenta *a*, fecha f):

- Participaciones: para cada instrumento declarado, `Δu = declarado − calculado al cierre de f`.
  Correcto si `|Δu| ≤ tolerance_units` (por defecto 0,001).
- Caja: `Δc = saldo declarado − saldo calculado`. Correcto si `|Δc| ≤ tolerance_cash` (por
  defecto 0,01).
- Valor (informativo, no bloquea): `declarado − unidades declaradas × P(f)`. Se avisa si supera
  `tolerance_value` (1,00), porque suele indicar un precio con otra fecha.
- `missing_in_ledger`: declarado y sin posición calculada. `missing_in_file`: con posición
  calculada distinta de 0 y no declarado; solo si `complete = 1`.
- Desde la pantalla, las diferencias de una instantánea se saldan con `adjustment` (`origin =
  'reconciliation'`) o se dejan anotadas como revisadas. En la versión 1.0 el ajuste salda
  **toda** la instantánea (una línea suelta, en su caso, se corrige a mano con un movimiento
  manual); el ajuste por línea queda para la fase 5 si la pantalla lo necesita (DECISIONS).

Extractos de cuenta (`kind: cash`) con columna de saldo:

- Coherencia interna: en orden cronológico, `saldo_i − saldo_{i−1} = importe_i` (con
  `tolerance_cash`). Si falla, la importación se detiene antes de confirmar: detecta signos
  invertidos, separadores mal configurados y filas perdidas.
- Último saldo del fichero frente al saldo calculado de la caja en esa fecha; el resultado se
  guarda como `position_snapshot` con una línea de caja.

### 5.8 Liquidez y previsión de ingresos y gastos

Reescrita en la fase 8a (0.1.0.dev3). Hasta la 0.1.0.dev2 solo había gastos previstos y una
proyección conservadora; ahora cada partida prevista es un ingreso o un gasto y la proyección
tiene tres escenarios. Lo que no cambia: la definición de liquidez, la cifra «gastos previstos del
horizonte» del resumen y del sensor `planned_expenses` (solo partidas de gasto) y la cobertura.

- **Liquidez** L = Σ saldo de caja (en divisa base) de las cuentas con `counts_as_liquidity = 1`,
  más los depósitos (`term_deposit`) cuyo `maturity_on` cae dentro del horizonte (sin cambios).
- **Gastos previstos del horizonte** (`liquidity_horizon_months`, 12 por defecto; sin cambios):
  Σ del importe esperado de las ocurrencias de las partidas activas de **gasto** entre hoy y
  `add_months(hoy, H)`, convertidas a la divisa base con el último cambio disponible.
- **Cobertura** = L − gastos previstos del horizonte (sin cambios).

Constantes fijas en código (`app/core/calc/forecast.py`; no son ajustes):

| Constante | Valor | Uso |
| --- | --- | --- |
| `UNPLANNED_WINDOW` | 12 | Meses completos anteriores en los que una partida puede cubrir su categoría (5.8.3) |
| `RECUR_TOLERANCE` | 0,10 | Tolerancia relativa de la detección de recurrentes (5.8.3) |
| `RECUR_MAX_PER_MONTH` | 2 | Máximo de movimientos de un grupo en un mes para que el mes cuente (5.8.3) |
| `RECUR_SCAN_MAX` | 20 000 | Máximo de movimientos que lee la detección (5.8.3) |
| `LINK_MAX_DAYS` | 7 | Ventana de fechas del enlace previsto ↔ real (5.8.4) |
| `LINK_FIXED_TOL` | 0,01 | Tolerancia relativa de importe en partidas fijas (5.8.4) |
| `LINK_VARIABLE_TOL` | 0,10 | Tolerancia relativa en partidas variables sin mínimo ni máximo (5.8.4) |
| `LINK_SCAN_MAX` | 20 000 | Máximo de movimientos que lee la pantalla de enlaces (5.8.4) |
| `LINK_MAX_SPAN_DAYS` | 731 | Ventana máxima de la pantalla de enlaces |
| `CALENDAR_DAYS` | 60 | Días del calendario de próximos movimientos (5.12) |

#### 5.8.0 Fecha valor (1.0.1)

`balance_date()` (`app/db/repository.py`) es la única definición: en un movimiento de efectivo (sin instrumento),
`COALESCE(value_date, trade_date)`; en una operación de valores, `trade_date`. El libro que usan los cálculos se carga
con esa fecha (`load(..., dates="value")`, por defecto): saldo, patrimonio, gráficas, liquidez, intereses, meses del
Presupuesto y de los informes (y los parámetros `from`/`to` de `GET /movements`, que son los de sus enlaces). La
conciliación, los saldos iniciales y ajustes, la comprobación con el banco, la huella de duplicados, el orden de la
lista y sus filtros `date_from`/`date_to` usan `trade_date` (`dates="movement"`). Nada de lo guardado cambia. La caché
diaria (5.9) lleva la versión de su cálculo en `setting.daily_values_version`: al arrancar con otra se vacía y se
recalcula.

#### 5.8.1 Partidas previstas y ocurrencias

Cada `planned_item` (4.2) tiene sentido (`income` o `expense`), importe esperado y, si es
variable, mínimo y máximo opcionales. **Ocurrencias** de una partida activa en [a, b] (ambos
incluidos), siempre calculadas desde `first_due` y sin pasar de `until`:

- `none`: solo `first_due`.
- `monthly`, `quarterly`, `semiannual`, `yearly`: `add_months(first_due, k × paso)` con paso 1, 3,
  6 o 12 y k = 0, 1, 2…; el día se ajusta al último del mes si no existe (un 31 sigue siendo 31
  donde el mes lo tiene). Es el comportamiento de la 0.1.0.dev2, sin cambios.
- `months`: para cada año y ≥ año de `first_due` y cada mes k de `months` en orden,
  `date(y, k, min(día de first_due, último día de k))`, solo si es ≥ `first_due`.

**Ocurrencias cobradas o pagadas (1.0.1).** Una ocurrencia con enlace efectivo (5.8.4) cuyo movimiento ya está en el
saldo de hoy está **liquidada**: no entra en la proyección, ni en los gastos previstos del horizonte, ni en los totales
del calendario (donde se muestra marcada). Sí sigue en el plan del mes y en el ahorro medio previsto. Igual para una
cuota o amortización de préstamo con enlace `applied` (5.8.5).

Importes de cada ocurrencia, en divisa base con el último cambio ≤ hoy (si la divisa no tiene
cambio, la partida queda fuera y se avisa con `W_PLANNED_FX_MISSING`, como hoy): `expected` =
`amount`; `low` = `amount_min` si existe, si no `amount`; `high` = `amount_max` si existe, si no
`amount`. En una partida fija, `low = high = expected`.

Ejemplos (a mano): `first_due` 2025-06-30, `months` = `6,12` → 2025-06-30, 2025-12-30,
2026-06-30, 2026-12-30…; `first_due` 2025-08-31, `months` = `2,8` → 2025-08-31, 2026-02-28,
2026-08-31; la misma con `until` 2026-03-01 → 2025-08-31 y 2026-02-28.

**Fuentes de ocurrencias (gancho para la 0.1.0.dev6).** La previsión no lee `planned_item`
directamente: recibe una lista de fuentes `ForecastSource` (8.4 ter) que producen `Occurrence`
con su origen (`source`). En la 0.1.0.dev3 solo existe la fuente `planned` (las partidas). En la
0.1.0.dev6 se añaden, **sin filas en `planned_item`**, las cuotas de los préstamos (`loan`, gasto)
y los vencimientos de depósitos (`deposit`, ingreso por el valor estimado al vencimiento), con las
reglas de 5.8.5: la cifra L no cambia, pero la proyección parte de la liquidez sin depósitos y suma
cada vencimiento en su mes, para no contarlo dos veces.

#### 5.8.2 Proyección mes a mes: tres escenarios

Con hoy = t y H = `liquidity_horizon_months`, los meses son k = 0…H−1, M_k =
`add_months(month_start(t), k)` y la ventana del mes k es [max(M_k, t), último día de M_k] (como la
proyección de la 0.1.0.dev2). Para cada k:

- I_k = Σ `expected` de las ocurrencias de ingreso de la ventana; E_k, igual con las de gasto;
  I_k^low, I_k^high, E_k^low y E_k^high, igual con `low` y `high`.
- N_k: lo que el presupuesto espera que entre menos lo que espera que salga en el mes k (abajo).

| Escenario | Saldo al final del mes k | Para qué |
| --- | --- | --- |
| Conservador | C_k = L − Σ_{j≤k} E_j | Saber si se llega aunque no entre nada (el de la 0.1.0.dev2) |
| Previsto | P_k = L + Σ_{j≤k} (I_j − E_j) | Lo comprometido por los dos lados |
| Estimado | S_k = L + Σ_{j≤k} N_j | La estimación más realista |

Banda del escenario estimado: S_k^low = S_k + Σ_{j≤k} (I_j^low − E_j^high) − Σ_{j≤k} (I_j − E_j) y
S_k^high = S_k + Σ_{j≤k} (I_j^high − E_j^low) − Σ_{j≤k} (I_j − E_j): es la de las partidas. Solo se
muestra si alguna ocurrencia del horizonte tiene `low ≠ high`. Todo con `Decimal` de 34 dígitos
(5.1); se cuantiza a 2 decimales solo al presentar.

**Lo que espera el presupuesto (desde la 1.1; 16.3.2 y 16.3.8).** Previsión y Presupuesto leen la
misma estimación, que ya no cuenta dos veces lo que es partida, préstamo o cargo repetido:

- En un mes que no ha empezado, N_k = ingresos estimados − gastos estimados (con Imprevistos) −
  capital de los préstamos.
- En el mes en curso, y en uno futuro con algo ya cobrado o pagado, N_k es solo lo que falta: cierre
  menos lo ya ingresado o gastado (16.3.4), también en el capital.
- Los importes que el usuario ha aceptado sustituyen a los propuestos.
- Con menos de 3 meses en la ventana de 16.3.2 no hay escenario estimado (S_k = null y aviso
  `W_FORECAST_SHORT_HISTORY`).

**Categoría cubierta por una partida** (la usa 5.8.3; en la estimación manda 16.3.2). Una partida activa
cubre su categoría y sus hijas si es recurrente y no ha terminado antes de los 12 meses completos
anteriores (`UNPLANNED_WINDOW`), o si tiene alguna ocurrencia en ellos o en el horizonte H. Una puntual
anterior, o una recurrente terminada antes, no borra el historial de su categoría.

**Primer mes con datos**: el del movimiento **contado** (5.10) más antiguo; un movimiento `internal` o
un traspaso aceptado no lo adelantan. Lo usan también 5.8.3, 5.11 y 5.12.

**Lo no previsto** que enseña la pantalla: media de los 12 primeros meses de la estimación, sin las
partidas ni los préstamos. Es informativo; no entra en ninguna otra cifra.

**Ahorro mensual estimado** (lo usa la proyección de ahorro de 5.10): s_est = (Σ_{k=1..12} N_k) / 12,
con los 12 meses naturales siguientes al actual y la ventana `projection_savings_window` (3 o 12) en
lugar de 12. Si no hay datos en todos los meses de esa ventana, no hay proyección. Un mes apartado por
no estar cargado (16.3.2) cuenta como mes con datos.

**Ejemplo (a mano; divisa base EUR; textos inventados).** t = 2025-04-01, L = 10 000,00, H = 3 (el test
fija el horizonte). Partidas activas:

| Partida | Sentido | Importe | Recurrencia | Categoría |
| --- | --- | --- | --- | --- |
| Nómina | ingreso | 2 000,00 fijo | mensual desde 2025-04-28 | `income.salary` |
| Alquiler | gasto | 800,00 fijo | mensual desde 2025-04-01 | `expense.housing.rent_mortgage` |
| Luz | gasto | 100,00 variable, mín. 80,00, máx. 130,00 | mensual desde 2025-04-15 | `expense.housing.utilities` |
| Seguro | gasto | 300,00 fijo | anual desde 2025-05-20 | `expense.insurance` |

Además, lo habitual son 50,00 de otros ingresos y 600,00 de otros gastos al mes, sin extraordinarios,
y las cuentas están cargadas hasta el 31 de marzo: queda todo abril. Por tanto N_0 = 2 000 − 900 + 50 − 600 = 550,00; N_1 = 250,00 (con el seguro), y N_2 = 550,00.

| k | Mes | I_k | E_k (low–high) | Conservador | Previsto | Estimado | Banda |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 2025-04 | 2 000,00 | 900,00 (880,00–930,00) | 9 100,00 | 11 100,00 | 10 550,00 | 10 520,00–10 570,00 |
| 1 | 2025-05 | 2 000,00 | 1 200,00 (1 180,00–1 230,00) | 7 900,00 | 11 900,00 | 10 800,00 | 10 740,00–10 840,00 |
| 2 | 2025-06 | 2 000,00 | 900,00 (880,00–930,00) | 7 000,00 | 13 000,00 | 11 350,00 | 11 260,00–11 410,00 |

Banda baja: cada mes la luz a 130,00 (−30,00 acumulados por mes); alta: a 80,00 (+20,00 por mes).
Ahorro mensual estimado (meses 2025-05 a 2026-04): (11 × 550,00 + 250,00) / 12 = **525,00**.

Caso mínimo (criterio del diseño): con solo un ingreso mensual de 2 000,00 y un gasto mensual de
800,00, P_k − P_{k−1} = +1 200,00 y C_k − C_{k−1} = −800,00, así que la distancia entre el
previsto y el conservador crece 2 000,00 cada mes (P_k − C_k = 2 000,00 × (k + 1)).

#### 5.8.3 Detección de partidas recurrentes

Caudal **propone** partidas a partir del historial; **nada se crea sin que un administrador
acepte** la propuesta (con el formulario de la partida ya relleno y editable). Las propuestas se
calculan al vuelo, no se guardan; los descartes sí (`forecast_dismissal`).

- **Mes de referencia** r = el último mes completo. **Filas**: los movimientos contados (5.10) con
  `trade_date` en los 24 meses completos que terminan en r (r−23 … r). Si son más de
  `RECUR_SCAN_MAX`, no se propone nada y se avisa con `W_RECUR_TRUNCATED`.
- **Grupo** de un movimiento: sentido `income` si `amount > 0` y `expense` si `amount < 0`, y
  clave: si tiene contraparte, `("counterparty", clave de contraparte)` (5.11); si no y tiene
  categoría, `("category", id)`; si no tiene ninguna de las dos, no se agrupa.
- **Divisa del grupo**: si todos los movimientos del grupo en las filas tienen la misma divisa, el
  grupo se evalúa **en esa divisa** (importes `amount`); si mezcla divisas, en la divisa base
  (`amount_base`).
- Para cada grupo g y mes m: A_g(m) = Σ |importe en la divisa del grupo| de sus movimientos del
  mes y N_g(m) = su número. La tolerancia, la mediana y los importes de la propuesta se calculan
  en esa misma divisa. El mes **cuenta** si 1 ≤ N_g(m) ≤ `RECUR_MAX_PER_MONTH` (así no se
  proponen compras repetidas como la de un supermercado varias veces al mes).
- **Mediana** de una lista: el valor central de la lista ordenada o, con un número par, la media de
  los dos centrales. Un importe a está **dentro** de la referencia a* si |a − a*| ≤
  `RECUR_TOLERANCE` × a*.
- **Regla mensual**: W = {r−3, …, r}; Q = meses de W que cuentan. Si |Q| ≥ 3: a* = mediana de
  {A_g(m) : m ∈ Q}; D = meses de Q con A_g(m) dentro de a*. Si |D| ≥ 3, propuesta `monthly`.
- **Regla anual** (solo si la mensual no propone nada): Y = {r−11, …, r}. El grupo tiene
  movimientos en **como mucho 2** meses de Y. Para cada mes m de Y que cuenta y cuyo m−12 también
  cuenta, el par {A_g(m), A_g(m−12)} pasa si los dos están dentro de su mediana. K = los meses del
  año de los pares que pasan. Si |K| = 1, propuesta `yearly`; si |K| = 2, propuesta `months` con
  esos dos meses.
- **Regla trimestral** (después de la mensual y antes de la anual): P = meses de {r−11, …, r} en
  los que el grupo tiene movimientos, todos separados por múltiplos de tres meses, |P| ≥ 3; de
  los que cuentan, al menos 3 dentro de su mediana y el último no anterior a r−2: propuesta
  `quarterly`, con `first_due` en uno de sus meses de trimestre.
- **Grupo por texto** (segunda pasada, sobre los movimientos que ninguna propuesta anterior ni
  exclusión recoge): clave = HMAC del texto de la contraparte, o si no de la descripción, sin
  números ni referencias (`text_key`, campo `text`). Se guarda como `group_kind`
  `counterparty` y sirve igual para descartar, enlazar (5.8.4) y filtrar la lista (`cp`).
- **Categoría sin unanimidad**: si ningún movimiento del grupo está categorizado, se propone la
  sugerencia aprendida para el último (con su porcentaje), si las sugerencias están activadas y
  la categoría es del mismo sentido; el usuario la cambia antes de aceptar.
- **Importes de la propuesta**: a* (la mediana de la regla que propone; en la anual, de todos los
  importes de los pares que pasan), cuantizada a 2 decimales con `ROUND_HALF_EVEN`, como importe
  esperado; mínimo y máximo = el menor y el mayor de esos importes (los de D en la mensual); `fixed`
  si son todos iguales y `variable` en otro caso. **Divisa de la propuesta**: la del grupo (la
  partida aceptada la conserva con su importe, así sus ocurrencias se enlazan con esos
  movimientos por la condición 2 de 5.8.4); en un grupo de varias divisas, la divisa base.
- **Fecha**: día = día del mes del último movimiento del grupo en el último mes que pasa;
  `first_due` = la primera fecha ≥ t + 1 día con ese día (ajustado al fin de mes) y, en la regla
  anual, en un mes de K.
- **Categoría propuesta**: en un grupo de categoría, esa categoría; en uno de contraparte, la
  categoría común de todos sus movimientos de D (o de los pares), si la hay. **Nombre propuesto**:
  el texto de la contraparte (la primera forma original por fecha e id) o el nombre de la
  categoría; se muestra escapado y el usuario lo cambia antes de aceptar.
- **Exclusiones**: grupos descartados (`forecast_dismissal` con el mismo sentido, `group_kind` y
  `group_key`) y grupos **ya cubiertos**: alguno de sus movimientos de las filas tiene un enlace
  `applied` efectivo con una partida activa; o es un grupo de categoría cuya categoría está
  cubierta por una partida activa del mismo sentido (5.8.2, incluida la condición de
  ocurrencias); o es un grupo de contraparte y una partida activa del mismo sentido tiene esa
  `counterparty_key`.
- **Orden**: ingresos antes que gastos; después el equivalente en base del importe esperado,
  descendente (= el importe esperado si el grupo ya está en base; si no, importe esperado ×
  Σ |`amount_base`| / Σ |`amount`| de los movimientos que justifican la propuesta), y clave
  ascendente. El resultado no depende del orden de las filas.
- **Regla de la propuesta** (`rule`, texto): `monthly:`, `quarterly:`, `yearly:` o `months:M,M` (los dos meses
  de K en orden ascendente, sin ceros a la izquierda; p. ej. `months:6,12`). La devuelve
  `GET /forecast/proposals` con cada propuesta, junto con su `currency`.
- **Enlace de una propuesta** a la lista de movimientos: abarca desde la fecha del primer
  movimiento que la justifica hasta la del último, así que puede incluir movimientos del grupo de
  otros meses (los que no cuentan o no pasan); la lista exacta es el campo `movements` de la
  propuesta.
- **Aceptar** crea la partida con `origin = 'detected'`, `tracked_from` = t y, en un grupo de
  contraparte, `counterparty_key`; la petición lleva la `rule` de la propuesta mostrada y se
  revalida que el grupo siga proponiéndose con exactamente esa regla (si no se propone o la regla
  actual es otra, 409 `E_PROPOSAL_STALE`). **Descartar** inserta en `forecast_dismissal`; **volver a
  proponer** borra la fila.

**Ejemplo (a mano; libro P inventado; t = 2025-04-10, r = 2025-03).** Importes por mes y grupo,
con el número de movimientos entre paréntesis cuando no es 1:

| Grupo | Sentido y clave | Datos | Resultado |
| --- | --- | --- | --- |
| G1 | ingreso, contraparte «ACME PAYROLL» | 2024-12 a 2025-03: 2 500,00 cada mes, el día 28 | `monthly`, fija 2 500,00, `first_due` 2025-04-28 |
| G2 | gasto, contraparte «QZ STREAM» | 2024-12 12,99; 2025-01 12,99; 2025-02 —; 2025-03 13,99 (día 3) | Q = 3 meses; a* = 12,99; \|13,99 − 12,99\| = 1,00 ≤ 1,299 → `monthly`, variable 12,99 (12,99–13,99), `first_due` 2025-05-03 |
| G3 | gasto, contraparte «QZ POWER» | 90,00; 120,00; 100,00; 80,00 | a* = (90 + 100) / 2 = 95,00; dentro: 90,00 y 100,00 → 2 < 3: nada |
| G4 | gasto, categoría `expense.housing.community_fees`, sin contraparte | 60,00 cada mes, el día 5 | `monthly`, fija 60,00, `first_due` 2025-05-05 |
| G5 | gasto, contraparte «QZ MARKET» | 410,00 (6); 400,00 (5); 405,00 (6); 415,00 (6) | ningún mes cuenta (N > 2): nada |
| G6 | gasto, contraparte «QZ INSURE» | 2024-03 300,00; 2025-03 315,00 (día 20); ningún otro mes | regla anual: 1 mes en Y; par (315,00; 300,00), mediana 307,50, diferencias 7,50 ≤ 30,75 → `yearly`, variable 307,50 (300,00–315,00), `first_due` 2026-03-20 |
| G7 | ingreso, contraparte «ACME BONUS» | 2023-06 1 000,00; 2023-12 1 000,00; 2024-06 1 050,00 (día 30); 2024-12 1 000,00 (día 20) | 2 meses en Y; junio: mediana 1 025,00, diferencias 25,00 ≤ 102,50; diciembre: iguales → `months` `6,12`; mediana de {1 000, 1 050, 1 000, 1 000} = 1 000,00; variable (1 000,00–1 050,00); día 20 (último par que pasa: diciembre) → `first_due` 2025-06-20 |
| G8 | gasto, contraparte «QZ GYM» | 30,00 cada mes | ya cubierto (hay una partida activa de gasto con su `counterparty_key`): nada |

Orden de las propuestas: G1, G7, G6, G4, G2. Descartar G1 lo quita de la lista y no reaparece al
recargar; «Volver a proponer» lo devuelve. Aceptar G4 crea una partida de gasto con categoría
`community_fees`, `origin = 'detected'` y sin `counterparty_key`; después G4 ya no se propone
(cubierto por categoría).

#### 5.8.4 Previsto frente a real

**Enlace propuesto** entre una ocurrencia o = (partida p, fecha d) con d ≥ `p.tracked_from` y un
movimiento m, si se cumple todo:

1. m es un movimiento contado (5.10), sin enlace `applied`, y su signo es el del sentido de p
   (`amount > 0` en un ingreso, `< 0` en un gasto);
2. `m.currency = p.currency` y, si `p.account_id` existe, `m.account_id = p.account_id`;
3. |`m.trade_date` − d| ≤ `LINK_MAX_DAYS`;
4. importe, con a = |`m.amount`|: partida fija, |a − `amount`| ≤ `LINK_FIXED_TOL` × `amount`;
   variable con mínimo o máximo, `amount_min` ≤ a ≤ `amount_max` (el que falte no limita);
   variable sin ninguno, |a − `amount`| ≤ `LINK_VARIABLE_TOL` × `amount`;
5. si p tiene categoría c y m tiene categoría, la de m es c o una hija de c; si p tiene
   `counterparty_key` y m tiene contraparte, sus claves coinciden.

Se aplica la regla de **unicidad mutua** de 6.6.2: una propuesta solo si la ocurrencia es el único
candidato del movimiento y el movimiento el único de la ocurrencia, sin los pares descartados
(`planned_link` `dismissed`) ni las ocurrencias o movimientos ya enlazados; el resto se lista como
ambiguo con como mucho `AMBIGUOUS_SHOWN` candidatos, ordenados por |Δ días|, después por |a −
`amount`| y después por id, y el administrador puede **elegir** uno (se valida la relación, no la
unicidad). Con «Ya cobrado» o «Ya pagado» (1.0.1) el administrador elige cualquier movimiento contado del mismo sentido,
sin enlazar y a `SETTLE_MAX_DAYS` (62) días o menos de la fecha, sin tolerancia de importe ni las demás condiciones. Nada se enlaza sin aceptación (una a una o «Aceptar todas las propuestas sin
ambigüedad», ≤ 500 por petición).

**Coste acotado** (la lección del hallazgo alto de la 0.1.0.dev2): la pantalla trabaja sobre una
ventana [from, to] con `from ≤ to` y como mucho `LINK_MAX_SPAN_DAYS` días contados con los dos
extremos incluidos (to − from + 1 ≤ 731, la misma cuenta que `range` de 5.11; si no, 400
`E_LINK_RANGE`), con las
ocurrencias de esa ventana y los movimientos contados de [from − 2 × `LINK_MAX_DAYS`, to + 2 ×
`LINK_MAX_DAYS`]. Si son más de `LINK_SCAN_MAX` movimientos, o si los pares evaluados superan
`MATCH_PAIR_BUDGET` (6.6.1), no se propone nada y se avisa con `W_LINK_TRUNCATED`. El cálculo
agrupa por (sentido, divisa) y recorre las fechas ordenadas (O(n log n)), en memoria, sin tabla
de candidatos.

**Estados de una ocurrencia** (con d ≥ `tracked_from` y d ≤ hoy + `LINK_MAX_DAYS`): `linked`
(tiene enlace `applied` efectivo, abajo), `pending` (sin enlace efectivo y d ≥ hoy −
`LINK_MAX_DAYS`) y `overdue` (sin enlace efectivo y d < hoy − `LINK_MAX_DAYS`).

**Enlaces efectivos.** Un enlace `applied` es **efectivo** mientras su movimiento sea contado
(5.10). Si el movimiento deja de serlo (pasa a una categoría `internal` o queda en un traspaso o
cargo aceptado de 6.6), el enlace se conserva en la tabla, pero se **ignora** para el real de la
vista del mes, para la desviación media y para la cobertura de 5.8.2 y 5.8.3; su ocurrencia vuelve
a `pending` u `overdue` según su fecha (el movimiento, al no ser contado, no se propone para
ninguna ocurrencia). Si el movimiento vuelve a contar, el enlace vuelve a ser efectivo. Al aplicar
otro enlace sobre la misma ocurrencia o el mismo movimiento, el enlace no efectivo se borra (lo
exigen los índices únicos de `planned_link`).

**Cambio de sentido.** Cambiar `direction` de una partida que tiene enlaces `applied` se rechaza
con 409 `E_ITEM_HAS_LINKS` (el signo de los movimientos enlazados dejaría de cumplir la condición
1); hay que deshacer antes los enlaces. Los demás campos se pueden cambiar.

**Vista del mes m** (el mes en curso y los 12 anteriores): por ocurrencia, previsto (`expected`, en
base con el último cambio ≤ d), real (|importe en base| del movimiento enlazado, 0 si no hay) y
desviación = real − previsto (positiva = entró o salió más de lo previsto; `null` si está `pending`, 1.0.1); totales de
ingresos, de gastos y neto (ingresos − gastos) previstos y reales, y su desviación sin contar lo pendiente.

**Desviación media de la previsión** (WAPE): sobre las ocurrencias con d en los 12 meses completos
anteriores al actual y d < hoy − `LINK_MAX_DAYS` (las `overdue` cuentan con real = 0),
`error = Σ |real − previsto| / Σ previsto`. Solo se muestra si esas ocurrencias caen en al menos 3
meses distintos; si no, «sin historial suficiente». Se presenta como porcentaje con 2 decimales.

**Ejemplo de enlaces (a mano; t = 2025-04-01; cuentas C y T; `tracked_from` = 2025-01-01 en las
tres partidas).** Partidas: alquiler (gasto, fijo
800,00, mensual, día 1, cuenta C); luz (gasto, variable 100,00 con mínimo 80,00 y máximo 130,00,
mensual, día 15, sin cuenta); nómina (ingreso, fija 2 000,00, mensual, día 28, sin cuenta).

| Ocurrencia | Movimientos candidatos | Resultado |
| --- | --- | --- |
| alquiler 2025-03-01 | C 2025-03-02 −800,00; T 2025-03-03 −800,00 | **propuesta** con el de C (el de T es de otra cuenta) |
| luz 2025-03-15 | 2025-03-14 −95,00; 2025-03-17 −110,00 | **ambigua** [−95,00 (1 día), −110,00 (2 días)]; descartar (luz 03-15, −95,00) la convierte en propuesta con −110,00 |
| nómina 2025-03-28 | 2025-03-27 +2 030,00 | nada: 30,00 > 1 % de 2 000,00 = 20,00 |
| nómina 2025-02-28 | 2025-02-27 +2 015,00 | **propuesta**: 15,00 ≤ 20,00 |

**Ejemplo de desviación (a mano).** Ocurrencias de 2025-01 a 2025-03 (t = 2025-04-10, así que
t − 7 = 2025-04-03 y entran todas las de marzo; `tracked_from` = 2025-01-01): nómina
2 000,00 con real 2 000,00, 2 000,00 y 2 050,00; alquiler 800,00 con real 800,00 los tres meses;
luz 100,00 con real 90,00, 120,00 y sin enlace en marzo (`overdue`, real 0). Σ |real − previsto| =
(0 + 0 + 10) + (0 + 0 + 20) + (50 + 0 + 100) = 180,00; Σ previsto = 3 × 2 900,00 = 8 700,00;
error = 180 / 8 700 = 0,020689… → **2,07 %**. Con ocurrencias solo en dos meses: «sin historial
suficiente».

#### 5.8.5 Cuotas de préstamos y vencimientos de depósitos (fase 8c, 0.1.0.dev6)

- **Fuente `loan`** (`LoanSource`, 8.4 quater): por cada préstamo sin archivar con
  `include_in_forecast = 1`, una ocurrencia de **gasto** por cada cuota k con d_k en [a, b] (la
  cuota completa del cuadro de 5.13.4, porque sale entera de la caja) y por cada amortización
  anticipada registrada con fecha futura (X + F). `ref` = id del préstamo; `expected` = `low` =
  `high` = el importe convertido a base con el último cambio ≤ hoy (sin cambio: fuera y
  `W_PLANNED_FX_MISSING`, como las partidas). Las cuotas posteriores a una revisión futura usan el
  último tipo conocido (5.13.3).
- **Fuente `deposit`** (`DepositSource`): por cada cuenta `term_deposit` sin archivar con
  `maturity_on` en [t, `add_months(t, H)`], una ocurrencia de **ingreso** en `maturity_on` por su
  valor actual V_a(t) en base (Caudal no conoce el tipo del depósito); `ref` = id de la cuenta.
- **Liquidez sin cambio de cifra**: L = L_caja + L_dep, con L_dep = Σ V_a(t) de esos depósitos (la
  definición de siempre; el resumen, la cobertura y el sensor `liquidity` no cambian). Los tres
  escenarios de 5.8.2 parten de **L_caja** en lugar de L, y las ocurrencias `deposit` entran en los
  tres, **también en el conservador** (son dinero propio con fecha cierta, no un ingreso previsto):
  C_k = L_caja − Σ_{j≤k} E_j + Σ_{j≤k} Dep_j; en el previsto y el estimado, Dep_j forma parte de
  I_j. Al final del horizonte, C_{H−1} = L − Σ E (la cifra de cobertura de siempre).
- **Gastos previstos del horizonte** (resumen, cobertura y sensor `planned_expenses`) = Σ de las
  ocurrencias de gasto de las fuentes `planned` **y `loan`**. Sin préstamos, la cifra no cambia.
- **No contar dos veces**: un movimiento con enlace `applied` de `loan_payment_link` está
  **cubierto** en la estimación (5.8.2), que cuenta la cuota del cuadro, y no entra en las filas de la detección de
  recurrentes (5.8.3). Si existe una partida activa de gasto con recurrencia mensual (o del paso del
  préstamo), sin cuenta o con la cuenta de cargo, y |`amount` − cuota| ≤ 1 % de la cuota, la
  previsión avisa con `W_LOAN_PLANNED_DUPLICATE` y dice qué partida y qué préstamo (`loan_duplicates`;
  no se desactiva nada solo). Desde la 1.0.1 el préstamo no avisa, y el administrador puede desactivar la
  partida o marcar la pareja como gastos distintos (`setting.loan_planned_distinct`, pares de ids). Las cuotas anteriores a dar de alta el préstamo que no se enlacen siguen en la media como
  cualquier gasto: la pantalla de enlaces (5.13.7) permite enlazarlas de una vez.
- **Calendario** (5.12): las ocurrencias `loan` (`kind = loan_payment`) suman al total de gastos;
  las `deposit` (`kind = deposit_maturity`) se totalizan aparte (`totals.deposits`).

**Ejemplo (a mano; t = 2025-04-01, H = 3, sin partidas).** L_caja = 10 000,00; depósito D de
5 000,00 con vencimiento 2025-05-15; préstamo con cuotas de 554,60 los días 10 (2025-04-10, 05-10,
06-10; la de 07-10 queda fuera de [t, 2025-07-01]). L = 15 000,00; gastos previstos del horizonte
3 × 554,60 = **1 663,80**; cobertura **13 336,20**. Conservador: abril 10 000,00 − 554,60 =
**9 445,40**; mayo 9 445,40 − 554,60 + 5 000,00 = **13 890,80**; junio **13 336,20** (= cobertura).
Previsto = conservador (no hay otros ingresos).

### 5.9 Caché y rendimiento

- `daily_account_value` guarda por cuenta el valor y el coste diarios, y `daily_flow` las
  transferencias entre cuentas o con EXTERIOR. Los ámbitos por cuenta, titular, entidad y hogar
  suman el valor como Σ peso × valor y obtienen los flujos por contrapartida
  (`(w(to) − w(from)) × value_base`, 5.2), nunca sumando entradas y salidas por cuenta. Los de
  clase de activo e instrumento se calculan al vuelo desde movimientos y precios.
- Un test de propiedades comprueba que, para cualquier ámbito, los flujos y el valor obtenidos de
  la caché coinciden con los calculados al vuelo desde las piernas.
- Objetivo: el resumen se calcula a partir de la caché en < 1 s con 10 años × 30 instrumentos.

### 5.10 Ingresos, gastos y ahorro

**Movimiento categorizable.** Un movimiento es categorizable si y solo si:

1. su cuenta tiene `track_cashflow = 1` (por defecto, cuentas corrientes, de ahorro y tarjetas de crédito);
2. no tiene instrumento (`instrument_id IS NULL`), y
3. su tipo es `contribution`, `withdrawal`, `interest`, `fee` o `tax`.

Quedan **fuera** del cómputo, siempre: las transferencias de efectivo (`transfer_in` y
`transfer_out`, emparejadas o no; las no emparejadas ya generan el aviso `unpaired_transfer`), las
operaciones de inversión (todo movimiento con instrumento: compras, ventas, traspasos,
dividendos, comisiones e impuestos de un instrumento), los `adjustment` (saldos iniciales y
correcciones) y los movimientos de cuentas con `track_cashflow = 0`. Un movimiento categorizable
con categoría de tipo `internal` tampoco cuenta como ingreso ni como gasto.

**Traspasos y cargos internos detectados (6.6, fase 7).** Una pareja aceptada como traspaso
interno pasa a ser `transfer_out`/`transfer_in` de efectivo emparejados, pierde la categoría y deja
de contar como ingreso y como gasto (sale de `S_flows` y no entra en X, porque es interna al
hogar). Una línea absorbida por una compra o venta (`charge`) **no existe como movimiento**: no
cuenta en ingresos, gastos ni X; si la acción fue `link`, la compra pasa a cargarse en la caja de
esa cuenta y deja de ser un flujo externo del hogar. Ninguna de las dos cambia el patrimonio del
hogar fuera del intervalo entre las fechas de las dos patas (salvo `ignore`, que elimina un cargo
contado dos veces) y la identidad `ΔV = S + R + X` se sigue cumpliendo. Ejemplos numéricos en
6.6.6.

**Cuotas de préstamo enlazadas (fase 8c, 0.1.0.dev6).** Un movimiento categorizable con un enlace
`applied` de `loan_payment_link` (5.13.7), con reparto capital p, intereses i y comisión f (p + i +
f = a = |`amount`|), sigue siendo **contado**, pero su aportación no depende de su categoría: cuenta
como gasto **i_base** en la categoría de sistema `expense.loan_interest` y, si f > 0, como gasto
**f_base** en `expense.bank_fees`; el capital **no** es gasto. Con b = |`amount_base`|:
i_base = q4(b × i / a), f_base = q4(b × f / a) y p_base = b − i_base − f_base (en divisa base
coinciden con i, f y p). En el puente, i_base y f_base están en S_flows (es un `withdrawal`) y
p_base en **X**, con su línea propia «Capital de préstamos» en el desglose; la identidad
`ΔV = S + R + X` no cambia, porque el motor no cambia. La función pura
`apply_loan_splits` (8.4 quater) sustituye la fila del movimiento por sus partes antes de calcular
5.10, 5.11 y 5.12. Si la cuenta tiene `track_cashflow = 0`, el enlace no afecta a ingresos ni
gastos. Ejemplo en 5.13.7.

**Asignación de categoría.**

- Manual: un administrador fija la categoría de un movimiento (`category_source = 'manual'`) o la
  quita. Las reglas **nunca** sobrescriben una categoría manual.
- Por reglas (`category_rule`): para cada movimiento categorizable sin categoría manual, se
  normalizan `description` y `counterparty` (IMPORT_PROFILES § 2) y se evalúan las reglas activas
  por `priority` ascendente (y por `id` a igualdad); gana la primera cuyo `field`, `op`, `value`,
  `sign` y `account_id` encajan. Comparación literal (igualdad, prefijo o subcadena), sin
  expresiones regulares; patrones ≤ 100 caracteres; coste acotado por 500 reglas × 2 campos ×
  200 caracteres.
- Momento: al **importar** (la vista previa muestra la categoría propuesta por fila, los totales
  por categoría y el número de filas sin categoría; se guarda al confirmar) y **en lote** desde la
  pantalla de reglas, sobre un intervalo de fechas y con la opción «solo sin categoría» o «también
  las asignadas por reglas». El lote muestra antes cuántos movimientos cambiarían, por categoría,
  y pide confirmación; se ejecuta como tarea en segundo plano, una a la vez y con tiempo máximo
  (60 s); queda en `audit_log` (`category.bulk_apply`) con el recuento, sin textos.
- Visibilidad: `viewer` y `admin` ven descripciones, contrapartes y categorías; `guest`, nada.
  Descripciones, contrapartes, categorías asignadas y reglas nunca van a logs, MQTT ni
  `audit_log` (THREAT_MODEL LCE-I4, INC-I1).
- Desde la lista de movimientos, «crear regla a partir de este movimiento» propone una regla
  `equals` sobre la contraparte (o el concepto) normalizada, que el usuario puede acortar a
  `starts_with` o `contains`.

**Estadísticas mensuales** (mes natural de la fecha valor, 5.8.0, en la zona configurada; ámbito hogar, con
filtro opcional por cuenta; importes en divisa base con `amount_base` o con el cambio del BCE de
`trade_date`, 4.2):

- `income_m` = Σ `amount` de los movimientos con categoría `income` + Σ `amount` de los **sin
  categoría con amount > 0**.
- `expense_m` = −Σ `amount` de los movimientos con categoría `expense` − Σ `amount` de los **sin
  categoría con amount < 0**. Un abono en una categoría de gasto (una devolución) **reduce** el
  gasto de esa categoría; un cargo en una categoría de ingreso reduce el ingreso.
- `savings_m` = `income_m − expense_m`.
- `savings_rate_m` = `savings_m / income_m` si `income_m > 0`; si no, «no calculable».
- Gasto por categoría: por categoría de segundo nivel y por la de primer nivel (que suma sus
  hijas y los movimientos asignados directamente a ella), más «sin categoría».
- Medias móviles de 3 y 12 meses que terminan en m: `avg_n(savings) = Σ savings / n` (igual para
  ingresos, gastos y cada categoría) y **tasa del periodo** `Σ savings / Σ income` (no la media de
  las tasas). Solo se calcula si hay datos en los n meses (el primer mes con datos es el del
  movimiento **contado** más antiguo: categorizable y sin categoría `internal`, desde la
  0.1.0.dev3; un movimiento `internal` o un traspaso aceptado de 6.6 no lo adelantan); si no, «no
  calculable».
- Comparativa: frente al mes anterior y frente al mismo mes del año anterior, diferencia en
  importe y en % (`(x − x_ref) / |x_ref|`, «no calculable» si `x_ref = 0`), y frente a la media de
  12 meses.
- Previsto: en las categorías con partidas previstas (`planned_item`, de gasto o de ingreso desde
  la fase 8a), lo previsto del mes (importe esperado de las ocurrencias de 5.8.1 que caen en el
  mes, sumado a la categoría de la partida y a su padre) junto a lo gastado o ingresado.

**Relación con el patrimonio.** Para el mes m y el ámbito hogar, con `ΔV_m = V_fin − V_inicio`,
`net_flows_m` y `gain_m` de `PerformanceSummary` (8.4):

- `S_m` = `savings_m`, que se reparte en `S_flows` (la parte que procede de `contribution` y
  `withdrawal`, que son flujos externos) y `S_results` (la que procede de `interest`, `fee` y
  `tax` sin instrumento, que son resultados).
- `R_m` (rentabilidad) = `gain_m − S_results`.
- `X_m` (otros movimientos) = `net_flows_m − S_flows`: categorías `internal`, ajustes,
  transferencias sin pareja y aportaciones o retiradas de cuentas con `track_cashflow = 0`. Si
  todo está bien registrado, suele estar cerca de 0; se muestra con su desglose.
- **Identidad** (exacta, se prueba): `ΔV_m = S_m + R_m + X_m`.

La pantalla muestra las tres partes por mes (gráfico de barras apiladas) y la suma de los
últimos 12 meses; no muestra porcentajes «del crecimiento» cuando `ΔV_m ≤ 0`.

**Proyección (simulación).** Con `P_0` = patrimonio del hogar al cierre del último mes completo,
`s` = ahorro mensual estimado `s_est` de 5.8.2 (desde la 1.1, el del presupuesto, con la ventana
`projection_savings_window` y la cuota completa de los préstamos; editable en pantalla sin guardar), `r` =
`projection_return_pct` / 100 (editable) y `i = (1 + r)^(1/12) − 1` (potencia decimal con
`localcontext`, 34 dígitos):

`P_k = P_{k−1} × (1 + i) + s`, para k = 1…`projection_horizon_months`, cuantizado a 2 decimales
solo al presentar. Se dibuja junto a la misma serie con r = 0. La pantalla lleva siempre el texto
fijo «Simulación con supuestos constantes elegidos por ti. No es una previsión ni un consejo de
inversión; la rentabilidad real varía y puede ser negativa.» (es/en). Si `s` no es calculable, no
hay proyección.

**Ejemplo (a mano; divisa base EUR; textos inventados).** Mes 2025-03, cuenta corriente C y
cuenta de ahorro A (`track_cashflow = 1`), cuenta de fondos F sin caja (`track_cashflow = 0`).
Reglas: `contains "acme payroll"` → `income.salary`; `starts_with "rent "` →
`expense.housing.rent_mortgage`; `contains "qz market"` → `expense.food.groceries`;
`contains "to fund"` → `internal.own_assets`.

| # | Cuenta | Movimiento | amount | Categoría | Cuenta en |
| --- | --- | --- | --- | --- | --- |
| 1 | C | `contribution` «ACME PAYROLL MAR» | +2 500,00 | `income.salary` (regla) | ingresos (flujo) |
| 2 | C | `withdrawal` «RENT FLAT 3B» | −800,00 | `expense.housing.rent_mortgage` | gastos (flujo) |
| 3 | C | `withdrawal` «QZ MARKET 0412» | −320,50 | `expense.food.groceries` | gastos (flujo) |
| 4 | C | `contribution` «QZ MARKET REFUND» | +20,50 | `expense.food.groceries` | reduce gastos (flujo) |
| 5 | C | `withdrawal` «TRANSFER TO FUND» | −300,00 | `internal.own_assets` | fuera (X) |
| 6 | F | `buy` de un fondo (caja EXTERIOR) | −300,00 | — (inversión) | fuera |
| 7 | C → A | `transfer_out`/`transfer_in` de efectivo emparejados | −1 000,00 / +1 000,00 | — | fuera |
| 8 | C | `fee` sin instrumento | −5,00 | `expense.bank_fees` (manual) | gastos (resultado) |
| 9 | A | `interest` sin instrumento | +1,20 | `income.interest` (manual) | ingresos (resultado) |
| 10 | C | `withdrawal` «ATM 1234» | −150,00 | sin categoría | gastos (flujo) |

- `income_m` = 2 500,00 + 1,20 = **2 501,20**.
- `expense_m` = 800,00 + (320,50 − 20,50) + 5,00 + 150,00 = **1 255,00**
  (vivienda 800,00; alimentación 300,00; comisiones 5,00; sin categoría 150,00).
- `savings_m` = **1 246,20**; `savings_rate_m` = 1 246,20 / 2 501,20 = 0,498240844… → **49,82 %**.
- Patrimonio del hogar: `V_inicio` = 50 000,00 y `V_fin` = 51 600,00, así que `ΔV` = 1 600,00.
  Flujos externos del hogar: +2 500,00 + 20,50 − 800,00 − 320,50 − 300,00 − 150,00 (movimientos 1
  a 5 y 10) + 300,00 (la compra 6 entra desde EXTERIOR en F) = **1 250,00**; la transferencia 7
  es interna (0). `gain` = 1 600,00 − 1 250,00 = **350,00**.
- `S_flows` = 2 500,00 + 20,50 − 800,00 − 320,50 − 150,00 = 1 250,00; `S_results` = 1,20 − 5,00 =
  −3,80; `S` = 1 246,20.
- `X` = 1 250,00 − 1 250,00 = **0,00** (el −300,00 interno y el +300,00 de la compra se anulan).
- `R` = 350,00 − (−3,80) = **353,80**.
- Comprobación: 1 246,20 + 353,80 + 0,00 = 1 600,00 = ΔV.

Medias (con los dos meses anteriores inventados: ahorro 1 000,00 y 1 400,00; ingresos 2 400,00 y
2 600,00): `avg_3(savings)` = 3 646,20 / 3 = **1 215,40**; tasa de 3 meses = 3 646,20 / 7 501,20 =
0,486082… → **48,61 %**. Frente al mes anterior: 1 246,20 − 1 400,00 = −153,80, es decir
−153,80 / 1 400,00 = **−10,99 %**.

Proyección con `P_0` = 10 000,00, `s` = 500,00 e `i` = 0,01 exacto (r = 1,01¹² − 1 ≈ 12,68 %; el
test fija `i` directamente): `P_1` = 10 000,00 × 1,01 + 500 = 10 600,00; `P_2` = 11 206,00;
`P_3` = 11 318,06 + 500 = **11 818,06**. Comprobación con la fórmula cerrada
`P_0 (1+i)^n + s ((1+i)^n − 1) / i` = 10 303,01 + 500 × 3,0301 = 10 303,01 + 1 515,05 = 11 818,06.
Con r = 0: `P_3` = 11 500,00.

### 5.11 Informes de ingresos y gastos (fase 8a, 0.1.0.dev3)

Seis informes de solo lectura sobre los mismos datos que 5.10. **No tocan la base de datos** (solo
leen) ni tienen ajustes. Código puro en `app/core/calc/reports.py` (8.4 ter); servicio en
`app/reports/service.py`.

**Movimientos que cuentan.** Los movimientos **contados** de 5.10: categorizables (cuenta con
`track_cashflow = 1`, sin instrumento, tipo `contribution`, `withdrawal`, `interest`, `fee` o
`tax`) y sin categoría `internal`. Quedan fuera, por tanto, las transferencias de efectivo
(también los traspasos aceptados en 6.6), las líneas absorbidas por un cargo (que no existen como
movimiento), las operaciones de inversión, los `adjustment` y los cargos internos. Importes en
divisa base como en 5.10.

**Aportación de un movimiento** (lado y valor), coherente con `income_m` y `expense_m` de 5.10:

| Movimiento | Lado | Valor |
| --- | --- | --- |
| Categoría de tipo `income` | `income` | `amount_base` (un cargo en una categoría de ingreso resta) |
| Categoría de tipo `expense` | `expense` | −`amount_base` (una devolución resta) |
| Sin categoría, `amount > 0` | `income`, «sin categoría» | `amount_base` |
| Sin categoría, `amount < 0` | `expense`, «sin categoría» | −`amount_base` |

Una categoría de primer nivel suma sus hijas y los movimientos asignados directamente a ella.

**Clave de contraparte.** `cp_key(texto) = HMAC-SHA256(secret.key, "cp\x00" + normalizado(texto))`
en hexadecimal (64 caracteres), con la normalización de IMPORT_PROFILES § 2. La clave de un
movimiento es la de su `counterparty`; si no tiene, la de su `description` (prefijo `"desc\x00"` en
lugar de `"cp\x00"`, para que no se mezclen); si no tiene ninguna, no tiene clave. Sirve para
agrupar (contrapartes, detección de 5.8.3), para `planned_item.counterparty_key` y para el filtro
`cp` de la lista de movimientos **sin poner nunca el texto en una URL, un log ni la tabla de
partidas** (THREAT_MODEL WEB-I2). En la detección de 5.8.3 solo se usa la clave de `counterparty`
(un movimiento sin contraparte se agrupa por categoría). Función en `app/cashflow/keys.py`.

**Filtros comunes** (todos los informes salvo los de 5.12 que digan otra cosa):

| Filtro | Parámetros | Regla |
| --- | --- | --- |
| Periodo | `period` ∈ {`month`, `quarter`, `year`, `last12`, `range`}; `ref` (`month` y `last12`: `yyyy-mm`; `quarter`: `yyyy-qN`; `year`: `yyyy`); `from`, `to` (solo `range`) | [inicio, fin], ambos incluidos. `last12` = los 12 meses naturales que terminan en `ref` (por defecto, el último mes completo). `range`: `from ≤ to`, como mucho 3 660 días (si no, 400 `E_REPORT_RANGE`). Por defecto, `month` con el mes en curso. Las flechas desplazan el periodo uno de su mismo tipo (en `range`, su número de días). Si el fin es posterior a hoy, el informe lleva la marca «en curso» (`W_REPORT_IN_PROGRESS`); las cifras no se prorratean. |
| Cuentas | `account` (repetible, ≤ 50 ids) | Subconjunto de las cuentas con `track_cashflow = 1` (también archivadas). Por defecto, todas. Un id que no es de una cuenta así: 400 `E_REPORT_FILTER`. |
| Titulares | `holder` (repetible, ≤ 20 ids) | Peso de cada cuenta w(a) = Σ_{h elegido} `share_pct(a, h)` / 100. Las cuentas sin titulares tienen peso 0 con este filtro y se avisa con `W_REPORT_UNASSIGNED_ACCOUNTS` (con el recuento). Sin filtro, w = 1. El valor de cada movimiento se multiplica por w de su cuenta, sin cuantizar. |
| Categorías | `category` (repetible, ≤ 200 ids) y `uncat` ∈ {0, 1} | Solo esas categorías (una de primer nivel incluye sus hijas) y, con `uncat = 1`, los sin categoría. Por defecto, todas y los sin categoría. |
| Comparar con | `compare` ∈ {`none`, `prev`, `prev_year`, `avg12`} | Ver «Comparativa». |

Cada cifra es Σ w × valor de los movimientos de su celda, con 34 dígitos, y se cuantiza a 2
decimales (`ROUND_HALF_EVEN`) solo al presentar y al exportar. Un porcentaje de reparto es valor /
total de su lado (2 decimales; «no calculable» si el total ≤ 0); los porcentajes se redondean uno a
uno y su suma puede no dar 100,00.

**Enlace a los movimientos (drill-down).** Cada cifra lleva un enlace, generado en el servidor, a
`/movements` con los filtros que la forman (9): `from`, `to`, `account`, `holder`, `counted=1`
y, según la celda, `category` + `children=1`, `uncategorized=income|expense`, `cp` +
`side=income|expense`. Solo ids, fechas, enumeraciones y claves de 64 hex. Con el filtro de
titulares, la lista muestra los importes completos con la nota fija «El informe aplica el
porcentaje de titularidad de cada cuenta».

**Exportación.** La tabla de cada informe se descarga en CSV o XLSX (9, `GET /reports/export`) con
las mismas columnas que la tabla de la pantalla, importes con 2 decimales como números y textos
protegidos contra inyección de fórmulas con la regla común de 9 (prefijo `'` si empiezan por `=`,
`+`, `-`, `@`, tabulador, CR o LF), en CSV y en XLSX. El XLSX lo escribe un generador propio
mínimo (`app/reports/xlsx_writer.py`: una hoja, cadenas en línea, números, **sin fórmulas, estilos
calculados ni relaciones externas**), sin dependencias nuevas. Nombre de fichero fijo:
`caudal-<informe>-<aaaammdd>.<csv|xlsx>`. Cada exportación deja `report.export` en `audit_log`
con `{"report", "format", "rows"}` (nunca importes ni nombres).

#### 5.11.1 Los seis informes

| Informe | Ruta de datos | Contenido |
| --- | --- | --- |
| Reparto del periodo | `/reports/breakdown.json` | Por lado: total, y por categoría (árbol de dos niveles, más «sin categoría») valor y porcentaje del lado, ordenado por valor descendente (y por id a igualdad); `savings` = ingresos − gastos y tasa (5.10). Con `compare` ≠ `none`, la referencia y las diferencias de cada fila. Gráfico de barras horizontales; anillo opcional. |
| Una categoría en el tiempo | `/reports/category/{id}.json` | Serie mensual del valor de la categoría (con sus hijas si es de primer nivel) en los meses del periodo; si el periodo es de un solo mes, los 12 meses que terminan en él. Como mucho 120 meses (`E_REPORT_RANGE`). Por mes: valor y media móvil de 3 meses MA3_m = (v_m + v_{m−1} + v_{m−2}) / 3, que puede usar meses anteriores al periodo y es «no calculable» si alguno es anterior al primer mes con datos. Resumen: total, media mensual (total / meses de la serie), máximo y mínimo con su mes, y acumulado del año natural del último mes (de enero a ese mes). |
| Comparativa | `/reports/compare.json` | Por categoría de primer nivel y lado: valor, referencia, diferencia y diferencia en %; ordenado por diferencia descendente (y id). Barras de diferencia en torno a cero. |
| Flujo de ingresos a gastos | `/reports/flow.json` | Nodos y enlaces del diagrama de Sankey (abajo). |
| Mapa de calor | `/reports/heatmap.json` | Filas: categorías de primer nivel del lado `side` (`expense` por defecto, o `income`) más «sin categoría»; columnas: los meses del periodo (si es de un mes, los 12 que terminan en él; como mucho 24, si no 400 `E_REPORT_RANGE`). Celda: valor, clase de intensidad y enlace. Totales por fila, por columna y general. |
| Contrapartes | `/reports/counterparties.json` | Por lado `side`: grupos por clave de contraparte (con la descripción si no hay contraparte; «sin contraparte» si no hay ninguna); por grupo, el texto mostrado (la primera forma original por fecha e id), número de movimientos, valor neto y porcentaje del lado. Solo grupos con valor > 0, ordenados por valor descendente y clave; los 20 primeros y el resto sumado en «Otras». |

**Comparativa** (también en el reparto). Periodo de referencia:

- `prev`: el periodo anterior del mismo tipo (mes, trimestre, año, los 12 meses anteriores o, en
  `range`, los mismos días inmediatamente antes);
- `prev_year`: el mismo periodo un año antes (en `range`, ambas fechas menos un año; un 29 de
  febrero pasa a 28);
- `avg12`: solo en periodos de meses completos (`month`, `quarter`, `year`, `last12`): la media
  mensual de los **12 meses completos anteriores al inicio del periodo**, multiplicada por el número
  de meses del periodo. «No calculable» si alguno de esos 12 meses es anterior al primer mes con
  datos, y en `range`. (Difiere a propósito de la tarjeta de 5.10, cuya media de 12 meses incluye
  el propio mes: aquí se compara un periodo con lo que había antes de él.)

Diferencia = x − x_ref; diferencia en % = (x − x_ref) / |x_ref|, «no calculable» si x_ref = 0.

**Sankey.** Con los valores por categoría de primer nivel del periodo (más «sin categoría»):

- izquierda: las categorías de ingreso con valor > 0 y, como «reembolso neto», las de gasto con
  valor < 0 (por su valor absoluto);
- derecha: las categorías de gasto con valor > 0 y las de ingreso con valor < 0 (por su valor
  absoluto);
- un nodo central «Ingresos del periodo» por el que pasan todos los enlaces;
- S = ingresos − gastos (5.10): si S > 0, nodo derecho «Ahorro» = S; si S < 0, nodo izquierdo
  «Déficit (del patrimonio)» = |S|.

Así Σ izquierda = Σ derecha siempre (se prueba). Como mucho 12 nodos por lado ordenados por valor
(los demás se suman en «Otras»). El servidor calcula la geometría (`app/reports/layout.py`, con
`Decimal`) y la plantilla la dibuja como **SVG en el HTML** (rectángulos y trayectos con atributos
de presentación y clases, sin `style=` ni scripts), con una tabla equivalente debajo para lectores
de pantalla.

**Mapa de calor.** Con M = el mayor valor de la matriz: clase `heat-0` si v ≤ 0; si no,
`heat-k` con k = ⌈9 × v / M⌉ (1 a 9). Es una tabla HTML con clases de CSS, sin JavaScript.

#### 5.11.2 Ejemplo (a mano; libro R inventado; divisa base EUR)

Cuentas: C (`current`, titulares H1 50 % y H2 50 %) y T (`credit_card`, H1 100 %), las dos con
`track_cashflow = 1`; F (`fund_account`). Primer movimiento contado: 2024-03-05. Movimientos
de 2025-03:

| # | Cuenta | Tipo | Contraparte (o concepto) | Importe | Categoría | Cuenta en |
| --- | --- | --- | --- | --- | --- | --- |
| r1 | C | `contribution` | ACME PAYROLL | +2 500,00 | `income.salary` | ingresos |
| r2 | C | `contribution` | QZ TAX OFFICE | +100,00 | `income.refunds` | ingresos |
| r3 | C | `withdrawal` | QZ LANDLORD | −800,00 | `expense.housing.rent_mortgage` | gastos |
| r4 | C | `withdrawal` | QZ MARKET | −300,00 | `expense.food.groceries` | gastos |
| r5 | T | `withdrawal` | QZ MARKET | −120,00 | `expense.food.groceries` | gastos |
| r6 | T | `contribution` | QZ MARKET | +20,00 | `expense.food.groceries` | resta gastos |
| r7 | T | `withdrawal` | QZ BISTRO | −64,00 | `expense.food.restaurants` | gastos |
| r8 | C | `withdrawal` | QZ FUEL | −55,00 | `expense.transport.fuel` | gastos |
| r9 | T | `withdrawal` | QZ FUEL | −35,00 | `expense.transport.fuel` | gastos |
| r10 | C | `withdrawal` | (concepto «ATM 1234») | −150,00 | sin categoría | gastos |
| r11 | C → T | `transfer_out`/`transfer_in` emparejados | — | −155,00 / +155,00 | — | fuera |
| r12 | C | `withdrawal` | TO FUND | −200,00 | `internal.own_assets` | fuera |
| r13 | F | `buy` | — | −200,00 | — (inversión) | fuera |

Valores del hogar por mes (categorías de primer nivel; `food` = `groceries` + `restaurants`):

| Mes | Nómina | Devoluciones | Vivienda | Alimentación | Transporte (= gasolina) | Sin categoría | Ingresos | Gastos | Ahorro |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2024-03 | 2 500,00 | 0 | 800,00 | 440,00 | 50,00 | 0 | 2 500,00 | 1 290,00 | 1 210,00 |
| 2024-04 a 2024-12 (cada mes) | 2 500,00 | 0 | 800,00 | 440,00 | 60,00 | 0 | 2 500,00 | 1 300,00 | 1 200,00 |
| 2025-01 | 2 500,00 | 0 | 800,00 | 410,00 | 70,00 | 0 | 2 500,00 | 1 280,00 | 1 220,00 |
| 2025-02 | 2 500,00 | 0 | 800,00 | 430,00 | 80,00 | 0 | 2 500,00 | 1 310,00 | 1 190,00 |
| 2025-03 | 2 500,00 | 100,00 | 800,00 | 464,00 | 90,00 | 150,00 | 2 600,00 | 1 504,00 | 1 096,00 |

**Reparto de 2025-03** (hogar): ingresos **2 600,00** (nómina 2 500,00 → 96,15 %; devoluciones
100,00 → 3,85 %); gastos **1 504,00**: vivienda 800,00 (53,19 %), alimentación 464,00 (30,85 %;
`groceries` 300 + 120 − 20 = 400,00 → 26,60 %, `restaurants` 64,00 → 4,26 %), sin categoría
150,00 (9,97 %) y transporte 90,00 (5,98 %), en orden de valor (suma de porcentajes 99,99).
Ahorro **1 096,00**; tasa 1 096 / 2 600 = 0,421538… → **42,15 %**. r11, r12 y r13 no aparecen
en ninguna cifra.

- Titular H1 (w(C) = 0,5, w(T) = 1): ingresos 1 300,00; gastos 400,00 + (150,00 + 120,00 − 20,00
  + 64,00) + (27,50 + 35,00) + 75,00 = **851,50**; ahorro 448,50; tasa **34,50 %**.
- Titular H2 (w(C) = 0,5, w(T) = 0): ingresos 1 300,00; gastos 400,00 + 150,00 + 27,50 + 75,00 =
  **652,50**; ahorro 647,50; tasa 0,498076… → **49,81 %**. H1 + H2 = hogar (851,50 + 652,50 =
  1 504,00).
- Cuenta T sola: gastos 164,00 + 35,00 = **199,00**, ingresos 0, ahorro −199,00, tasa «no
  calculable».
- Trimestre 2025-Q1: ingresos 7 600,00, gastos 4 094,00, ahorro 3 506,00, tasa 0,461315… →
  **46,13 %**; frente a `prev` (2024-Q4: gastos 3 900,00) +194,00 → **+4,97 %**; `avg12` «no
  calculable» (2024-01 y 2024-02 son anteriores al primer mes con datos).

**Comparativa de 2025-03, gastos totales**: `prev` 1 310,00 → +194,00 y 194 / 1 310 = 0,148091…
→ **+14,81 %**; `prev_year` 1 290,00 → +214,00 → **+16,59 %**; `avg12` = (1 290,00 + 9 × 1 300,00 +
1 280,00 + 1 310,00) / 12 = 15 580,00 / 12 = 1 298,333… → +205,67 → 205,666… / 1 298,333… =
0,158408… → **+15,84 %**. Por categoría frente a `prev`, en orden: sin categoría +150,00 (% no
calculable), alimentación +34,00 (+7,91 %), transporte +10,00 (+12,50 %), vivienda 0,00 (0,00 %);
ingresos: devoluciones +100,00 (no calculable), nómina 0,00.

**Una categoría en el tiempo: gasolina, periodo `month` 2025-03** (serie 2024-04 a 2025-03): valores
60,00 × 9, 70,00, 80,00, 90,00; total **780,00**; media 780 / 12 = **65,00**; máximo 90,00
(2025-03); mínimo 60,00; acumulado de 2025 = 70 + 80 + 90 = **240,00**. MA3: 2024-04 «no
calculable» (necesita 2024-02); 2024-05 = (60 + 60 + 50) / 3 = **56,67**; 2025-01 = (70 + 60 + 60)
/ 3 = **63,33**; 2025-02 = **70,00**; 2025-03 = **80,00**. Comparativa de la gasolina en 2025-03:
`prev` +10,00 (+12,50 %); `prev_year` (50,00) +40,00 (+80,00 %); `avg12` = (50 + 9 × 60 + 70 + 80) /
12 = 61,666… → +28,33 (+45,95 %). En 2025-02, `avg12` es «no calculable» (necesitaría 2024-02).

**Sankey de 2025-03** (hogar): izquierda nómina 2 500,00 y devoluciones 100,00; derecha vivienda
800,00, alimentación 464,00, sin categoría 150,00, transporte 90,00 (en orden de valor; «sin
categoría» se ordena como una categoría más) y Ahorro 1 096,00; Σ = 2 600,00 en los dos lados.
Con la cuenta T sola: izquierda «Déficit» 199,00; derecha alimentación 164,00 y transporte 35,00.
Caso con reembolso neto (inventado): nómina 1 000,00, vivienda 500,00 y alimentación −30,00 (más
devoluciones que compras) → izquierda nómina 1 000,00 y alimentación (reembolso neto) 30,00;
derecha vivienda 500,00 y Ahorro 530,00 (S = 1 000 − 470 = 530); Σ = 1 030,00.

**Mapa de calor 2025-Q1, gastos** (M = 800,00):

| Categoría | 2025-01 | 2025-02 | 2025-03 | Total |
| --- | --- | --- | --- | --- |
| Vivienda | 800,00 (`heat-9`) | 800,00 (9) | 800,00 (9) | 2 400,00 |
| Alimentación | 410,00 (⌈4,6125⌉ = 5) | 430,00 (⌈4,8375⌉ = 5) | 464,00 (⌈5,22⌉ = 6) | 1 304,00 |
| Transporte | 70,00 (⌈0,7875⌉ = 1) | 80,00 (⌈0,9⌉ = 1) | 90,00 (⌈1,0125⌉ = 2) | 240,00 |
| Sin categoría | 0 (`heat-0`) | 0 (0) | 150,00 (⌈1,6875⌉ = 2) | 150,00 |
| Total | 1 280,00 | 1 310,00 | 1 504,00 | 4 094,00 |

**Contrapartes de 2025-03, gastos**: QZ LANDLORD 800,00 (1 movimiento, 53,19 %), QZ MARKET 400,00
(3, 26,60 %), ATM 1234 (por concepto) 150,00 (1, 9,97 %), QZ FUEL 90,00 (2, 5,98 %), QZ BISTRO
64,00 (1, 4,26 %). Ingresos: ACME PAYROLL 2 500,00 (96,15 %), QZ TAX OFFICE 100,00 (3,85 %).

### 5.12 Vistas adicionales (fase 8a, 0.1.0.dev3)

Las cuatro vistas aprobadas «en esta fase». Ninguna es consejo de inversión; la previsión lleva su
aviso fijo de simulación.

**Patrimonio por tipo de activo** (`/reports/networth.json`). Puntos al cierre de cada mes del
rango (`range` ∈ {`1y`, `5y`, `all`}, `period_start` de 8.4; como mucho 400 puntos) y hoy como
último punto. En cada fecha d, el valor del hogar (5.3) repartido por grupo (`group` ∈ {`kind`,
`asset_class`}; por defecto `kind`): con `kind`, cada posición va al `instrument.kind` de su
instrumento (`fund`, `etf`, `etc`, `stock`, `bond`, `pension_plan`, `other`) y las cajas y bolsas
R_a a `cash`; con `asset_class`, a la clase de activo (5.2). El valor en tránsito va al grupo de la
bolsa destino (5.3). **Identidad que se prueba: Σ grupos = valor del hogar en cada fecha.** Las
cajas negativas (tarjetas) restan dentro de `cash`. Áreas apiladas. **Desde la 0.1.0.dev6**, con
los dos agrupamientos, se añaden los grupos `asset_real_estate`, `asset_vehicle` y `asset_other`
(Σ V_a de los bienes de esa clase, 5.13.1) y el grupo negativo `debt` (−Σ D_l, 5.13.4), que se
dibuja por debajo de cero; `total` pasa a ser el patrimonio neto PN(d) de 5.13.6 y la identidad
que se prueba es **Σ grupos = PN(d)** (sin bienes ni préstamos, PN = valor del hogar y nada
cambia). Los grupos sin valor en todo el rango no se devuelven. Ejemplo con el de 5.13.6 en una
fecha: grupos financieros 50 000,00, `asset_real_estate` 300 000,00, `asset_vehicle` 14 100,00,
`debt` −218 000,00; total 146 100,00. Ejemplo (a mano): al cierre de
2025-03-31, caja C 3 000,00 y T −120,00, fondo A (`fund`, `equity`) 10 000,00 y ETF E (`etf`,
`equity`) 2 500,00 → `kind`: `cash` 2 880,00, `fund` 10 000,00, `etf` 2 500,00; `asset_class`:
`cash` 2 880,00, `equity` 12 500,00; total 15 380,00 en los dos. Esta vista **no tiene
exportación**: `GET /reports/export` con `report=networth` da 400 `E_REPORT_EXPORT`.

**Tasa de ahorro mensual** (`/reports/savings-rate.json`; `end` = `yyyy-mm`, por defecto el último
mes completo; `months` ∈ {12, 24, 36}). Por mes, `savings_rate_m` de 5.10 y la tasa del periodo de
12 meses que termina en él (Σ ahorro / Σ ingresos, regla de 5.10: «no calculable» si alguno de los
12 meses es anterior al primer mes con datos). Barras y línea. Acepta los filtros de cuentas y
titulares. Donde la interfaz dice «tasa de ahorro con su media de 12 meses» se refiere a esta tasa
de 12 meses, Σ ahorro / Σ ingresos de los 12 meses, **no** a la media aritmética de las 12 tasas
mensuales. Ejemplo con el libro R: 2025-01 1 220 / 2 500 = **48,80 %**; 2025-02 1 190 / 2 500 =
**47,60 %**; 2025-03 **42,15 %**; tasa de 12 meses en 2025-03 (2024-04 a 2025-03) = (9 × 1 200 +
1 220 + 1 190 + 1 096) / (11 × 2 500 + 2 600) = 14 306 / 30 100 = 0,475282… → **47,53 %**; en
2025-02 (2024-03 a 2025-02) = 14 420 / 30 000 → **48,07 %**; en 2025-01, «no calculable».

**Gastos fijos frente a variables** (`/reports/fixed-variable.json`; `end`, `months` como la
anterior). Un movimiento de gasto contado del mes m es **fijo** si (a) su grupo de 5.8.3 cumple la
**regla mensual** evaluada con W = {m−3, …, m} (mismas constantes, sin exclusiones por descarte ni
por cobertura), o (b) tiene un enlace `applied` con una partida de gasto de recurrencia distinta de
`none`. El resto es **variable**. Fijo_m + variable_m = `expense_m` de 5.10 (las devoluciones de
un grupo fijo restan del fijo). Barras apiladas por mes y, para el último mes, la lista de grupos
fijos (texto de la contraparte o nombre de la categoría, escapados) con su importe. Ejemplo con el
libro P de 5.8.3 en 2025-03 (gastos: G2 13,99, G3 80,00, G4 60,00, G5 415,00, G6 315,00 y G8
30,00): fijos G2, G4 y G8 = **103,99**; variables G3, G5 y G6 = **810,00**; total 913,99. Si se
acepta la propuesta de G6 y se enlaza su movimiento de marzo: fijos **418,99**, variables
**495,00**.

**Calendario de próximos movimientos** (`/forecast/calendar` y `.json`). Días [t, t + 59]
(`CALENDAR_DAYS`). Eventos, agrupados por día: cada ocurrencia de 5.8.1 (nombre, sentido, esperado
y, si es variable, mínimo–máximo, cuenta) y cada vencimiento de depósito (`term_deposit` sin
archivar con `maturity_on` en el intervalo; valor actual de la cuenta, **solo informativo** en la
0.1.0.dev3, 5.8.1). Totales de ingresos y gastos previstos del intervalo. Arriba, las ocurrencias
sin enlace con fecha en [t − 31, t − 1] y d ≥ `tracked_from`, con su estado `overdue` o `pending`
(5.8.4). Ejemplo (a mano; t = 2025-04-10, partidas del ejemplo de 5.8.2 con `tracked_from`
2025-04-01 y un depósito D con vencimiento 2025-05-15): intervalo hasta 2025-06-08; luz 04-15 y
05-15, nómina 04-28 y 05-28, alquiler 05-01 y 06-01, seguro 05-20 y el vencimiento de D el 05-15;
ingresos 4 000,00; gastos 1 600,00 + 200,00 + 300,00 = **2 100,00**; arriba, el alquiler del
2025-04-01 como `overdue` si no tiene enlace (2025-04-01 < t − 7 = 2025-04-03).

Desde la 0.1.0.dev6 (5.8.5) el calendario añade las cuotas de préstamo (`kind = loan_payment`, que
**sí** suman al total de gastos) y los vencimientos de depósitos pasan a ser ocurrencias de la
fuente `deposit` con su valor; siguen **fuera** del total de ingresos y se totalizan aparte en
`totals.deposits`, así que las cifras del ejemplo anterior no cambian (`deposits` = valor de D).

### 5.13 Bienes, préstamos y patrimonio neto (fase 8c, 0.1.0.dev6)

Código puro en `app/core/calc/assets.py`, `loans.py`, `loan_links.py` y `networth.py` (8.4
quater), con el contexto de 5.1; servicios con sesión en `app/wealth`. **Los bienes y los
préstamos no son bolsas del motor** (decisión 1 de 15.2): no tienen movimientos, no entran en
`Ledger`, `Calculator`, `daily_account_value`, `daily_flow`, TWR, XIRR ni en la liquidez, y solo
tocan los ingresos y gastos a través del enlace de cuotas (5.13.7 y 5.10). El patrimonio neto se
calcula aparte (5.13.6).

Constantes fijas en código (no son ajustes):

| Constante | Valor | Uso |
| --- | --- | --- |
| `LOAN_MAX_PAYMENTS` | 600 | Cuotas de un préstamo; además n × s ≤ 600 meses (50 años) |
| `LOAN_RATE_MIN`, `LOAN_RATE_MAX` | −10, 100 | Tipo anual en %, tecleado o calculado |
| `LOAN_QUANTUM` | 0,01 | Céntimo: cuotas, intereses y capital se cuantizan a 2 decimales (`ROUND_HALF_EVEN`) |
| `LOAN_LIMIT`, `ASSET_LIMIT` | 50, 200 | Préstamos y bienes por instalación, archivados incluidos |
| `VALUATIONS_MAX` | 1 000 | Valoraciones por bien |
| `LOAN_ENTRIES_MAX` | 600 | Revisiones de tipo por préstamo, y eventos por préstamo |
| `LOAN_LINK_MAX_DAYS` | 7 | Ventana de fechas del enlace cuota ↔ cargo |
| `LOAN_LINK_TOL` | 0,15 | Tolerancia relativa del importe del enlace |
| `LOAN_LINK_SCAN_MAX` | 20 000 | Movimientos que lee la pantalla de enlaces |
| `INDEX_SERIES_MAX`, `INDEX_POINTS_MAX` | 500, 5 000 | Series de índice por instalación; puntos por serie |
| `INDEX_REVIEW_JUMP` | 0,25 | Variación entre puntos consecutivos que deja un punto descargado en revisión |
| `INDEX_REFRESH_DAYS` | 7 | Días entre descargas automáticas de una fuente (7.6) |

#### 5.13.1 Valor de un bien

**Base.** Para un bien y una fecha d, la base (b_on, b_value) es, entre estas candidatas con fecha
≤ d, la de fecha más reciente; a igualdad de fecha manda la primera de la lista:

1. una valoración de `asset_valuation` (tasación, compraventa o estimación propia);
2. solo en el modelo `age_table`: el precio de referencia (`reference_price`) con fecha
   `use_start_on` (o `acquired_on` si es NULL): el valor «como nuevo» de la orden o de la factura;
3. la adquisición (`acquired_on`, `acquisition_price`), si tiene precio.

**Valor.** `V(d) = q(b_value × F(b_on, d))`, con q = cuantizar a 0,01 y F según el modelo:

| Modelo (`asset.model`) | F(b_on, d) | Por defecto en |
| --- | --- | --- |
| `index` (índice oficial) | I(d) / I(b_on), con I(x) = valor del último punto de la serie con fecha ≤ x y `needs_review = 0` | Inmuebles |
| `age_table` (tabla de antigüedad) | pct(d) / pct(b_on) (abajo) | Vehículos, salvo embarcaciones |
| `fixed_rate` (tasa anual fija) | (1 + t)^((d − b_on) / 365), con t = `annual_rate_pct` / 100, −1 < t ≤ 1 y días naturales | Embarcaciones y «otro» |
| `none` | 1 | — |

- Antes de `acquired_on` y desde `sold_on` (incluido) el valor es 0. Sin ninguna base ≤ d, el
  valor es 0 con el aviso `W_ASSET_NO_VALUE`.
- `index` sin punto ≤ b_on o ≤ d: V = b_value con `W_INDEX_MISSING`.
- **pct(x)** de la tabla `table_key` (`depreciation_table`): se usa el conjunto de filas con el
  mayor `valid_from_year` ≤ año de x (si no hay, el menor). Con u = `use_start_on` (o
  `acquired_on`), pct(x) es el `pct` de la fila de mayor `min_years` = k ≥ 1 con
  x > `add_months(u, 12 k)` («más de k años»); si no hay ninguna, la fila k = 0 (100 %).
- La potencia de `fixed_rate` se calcula con `Decimal` (34 dígitos, 5.1); el exponente está
  acotado porque d − b_on ≤ 200 años.
- **Estimado.** El valor es «estimado» si el modelo no es `none` y d > b_on; la pantalla muestra
  siempre la base (origen y fecha), el modelo y la fecha del último dato (el punto I(d), la norma
  de la tabla o b_on).
- **Tasa media histórica de la serie** (ficha del bien y de la serie): con el último punto p_L de
  fecha L y el punto p_0 de fecha exactamente `add_months(L, −12 a)`, a ∈ {5, 10}:
  `(p_L / p_0)^(1/a) − 1`, con 2 decimales en %; «no calculable» si falta p_0. Dato histórico,
  nunca previsión.

**Tabla de antigüedad incluida** (`table_key = es_vehicle_age`; Orden HAC/1501/2025, BOE de 23 de
diciembre de 2025, anexo IV; `valid_from_year = 2026`; porcentajes **[V] a verificar contra el BOE
al implementar**): k = 0 → 100; 1 → 84; 2 → 67; 3 → 56; 4 → 47; 5 → 39; 6 → 34; 7 → 28; 8 → 24;
9 → 19; 10 → 17; 11 → 13; 12 → 10. Se aplica a turismos y motos; las embarcaciones tienen otra
tabla en la orden, que no se incluye (su modelo por defecto es `fixed_rate`). Cada versión anual
nueva de la orden se añade con una migración de datos (nunca se descarga).

**Ejemplos (a mano; bienes y series inventados; divisa base EUR).**

- *Índice*: vivienda con adquisición 2024-05-10 por 250 000,00; serie trimestral con puntos
  2024-01-01 150,0; 2024-04-01 160,0; 2024-07-01 170,0; 2025-01-01 176,0. El 2024-06-30: I = 160 →
  **250 000,00**; el 2024-08-01: 250 000 × 170 / 160 = **265 625,00**; el 2025-03-01:
  250 000 × 176 / 160 = **275 000,00** (estimado; último dato 2025-01-01). Una tasación del
  2025-02-01 de 270 000,00 pasa a ser la base: el 2025-03-01, 270 000 × 176 / 176 = **270 000,00**.
  Sin el punto 2024-04-01, I(2024-05-10) = 150,0 y el 2025-03-01 da 250 000 × 176 / 150 =
  293 333,333… → **293 333,33**.
- *Tabla de antigüedad*: coche con `use_start_on` 2021-03-10, `reference_price` 30 000,00 y
  adquisición el mismo día por 31 500,00 (a igualdad de fecha manda la referencia). El 2025-03-10
  (no es «más de 4 años»): 56 % → **16 800,00**; el 2025-06-01: 47 % → **14 100,00**. Con una
  estimación propia del 2025-07-01 de 15 000,00, el 2026-04-01 (más de 5 años): 15 000 × 39 / 47 =
  12 446,808… → **12 446,81**.
- *Tasa fija*: bien «otro» adquirido el 2025-01-01 por 20 000,00 con t = −15 %: el 2026-01-01
  (365 días) **17 000,00**; el 2027-01-01 (730 días) 20 000 × 0,85² = **14 450,00**.

#### 5.13.2 Cuadro de amortización: fechas, tipo por periodo e intereses

Notación: s = meses por periodo (`monthly` 1, `quarterly` 3, `semiannual` 6, `annual` 12); n =
`n_payments`; P₀ = `principal`; d₀ = `signed_on`; **fecha de la cuota k** d_k =
`add_months(first_payment_on, (k − 1) × s)` para k ≥ 1, con el día ajustado al fin de mes como en
5.8.1 (siempre desde `first_payment_on`). Se exige d₀ < d₁ ≤ `add_months(d₀, 2 s)`. La **frontera
j** es la fecha d_j (j = 0 es la firma): lo que ocurre en ella se aplica después de la cuota j y
antes de la j + 1.

- **Tipo de la cuota k**, r_k (fracción = %/100): 5.13.3. **Tipo nominal por periodo**
  i_k = r_k × s / 12.
- **Fracción de periodo** f_k de la cuota k según `day_count`:
  - `30_360` (por defecto): f_k = s / 12 en todas las cuotas k ≥ 2 y en la 1 si
    d₁ = `add_months(d₀, s)`. Es la convención periódica: cada periodo regular vale s × 30 días.
  - `act_365` y `act_360`: f_k = (d_k − d_{k−1}) / 365 (o / 360) en días naturales, con
    d_{k−1} = d₀ en la cuota 1 si d₁ = `add_months(d₀, s)`.
- **Intereses**: `I_k = q(B_{k−1} × r_k × f_k)`, con B_{k−1} el capital pendiente tras la cuota
  anterior y q = cuantizar a `LOAN_QUANTUM` con `ROUND_HALF_EVEN`. Se multiplica antes de cuantizar;
  los intermedios llevan 34 dígitos.
- **Primer periodo irregular** (d₁ ≠ `add_months(d₀, s)`): la cuota 1 se calcula como si el
  periodo fuera regular (f₁ de [`add_months(d₁, −s)`, d₁]) y se le suman los **intereses de
  ajuste** X₁ = q(P₀ × r₁ × f(d₀, d₁)) − q(P₀ × r₁ × f₁), positivos o negativos, como intereses y
  como cuota; el capital de la cuota 1 no cambia. En `30_360`, f(d₀, d₁) = días 30E/360 / 360, con
  días 30E/360 = 360 (a₂ − a₁) + 30 (m₂ − m₁) + (min(D₂, 30) − min(D₁, 30)).

Ejemplos de intereses (a mano): B = 10 000,00, r = 12 %, periodo mensual del 2025-01-01 al
2025-02-01 (31 días): `30_360` 100,00; `act_365` q(10 000 × 0,12 × 31 / 365) = q(101,917…) =
**101,92**; `act_360` q(103,333…) = **103,33**.

#### 5.13.3 Tipos: fijo, variable, mixto y ARM

- `rate_type = fixed`: r = `initial_rate_pct` en todas las cuotas, salvo las filas de
  `loan_rate_period` de tipo `rate` (un tipo nuevo pactado), que se aplican desde la frontera de su
  fecha.
- `variable` y `mixed` (el motor los trata igual; `mixed` exige `fixed_months` > 0): las cuotas
  hasta la primera revisión llevan `initial_rate_pct`. **Fronteras de revisión**: las j con
  1 ≤ j ≤ N − 1 y j × s = `fixed_months` + t × `review_months`, t = 0, 1, 2… (N = última cuota
  vigente, 5.13.4). En cada una:
  - con una fila `index` de esa fecha (el Euríbor, SOFR u otro índice tecleado por el usuario):
    objetivo = índice + `spread_pct`; r = min(max(objetivo, `floor_pct`), `cap_pct`) (los que
    falten no limitan);
  - con una fila `rate`: r = su valor, sin suelo ni techo (tipo comunicado por la entidad);
  - sin fila: se mantiene el tipo anterior y, si d_j ≤ hoy, aviso `W_LOAN_REVIEW_MISSING` con la
    fecha (las revisiones futuras se proyectan con el último tipo: **Caudal nunca prevé un
    índice**).
- `us_arm`: como `mixed`, pero en lugar de suelo y techo aplica los topes de ARM. Con el tipo
  anterior r_prev y c = `arm_initial_cap_pct` en la primera frontera de revisión y
  `arm_periodic_cap_pct` en las siguientes: r = min(max(objetivo, r_prev − c), r_prev + c); después
  r = min(r, `initial_rate_pct` + `arm_lifetime_cap_pct`); después, si hay `floor_pct`,
  r = max(r, `floor_pct`). Una fila `rate` sustituye al resultado.
- `us_fixed` exige `monthly`, `30_360` y `fixed`; `us_arm` exige `monthly`, `30_360`, `mixed` y los
  tres topes (`E_LOAN_SYSTEM_PARAMS`): son el sistema francés con i = tipo anual / 12, la
  convención de los préstamos hipotecarios de EE. UU.
- Validación (`E_LOAN_RATE_DATE`): una fila `index` solo en una frontera de revisión; una `rate`,
  en cualquier frontera j ≥ 1; una por fecha. Todo tipo resultante debe quedar en
  [`LOAN_RATE_MIN`, `LOAN_RATE_MAX`] (`E_LOAN_RATE_RANGE`, la fila no se guarda).
- **Próxima revisión** = la primera frontera de revisión con d_j > hoy; días = d_j − hoy. El aviso
  de la pantalla aparece si los días ≤ `review_notice_days`.

#### 5.13.4 Sistemas, recálculos y eventos

Estado del cálculo: capital pendiente B, última cuota vigente N (inicialmente n), cuota constante A
(francés) o capital constante C (alemán), y si la cuota es de carencia.

| Sistema | Capital de la cuota k | Cuota |
| --- | --- | --- |
| `french`, `us_fixed`, `us_arm` | C_k = A − I_k, con A = `annuity(B, i, m)` = q(B × i / (1 − (1 + i)^(−m))) (q(B / m) si i = 0) | A (+ X₁ en la cuota 1) |
| `german` | C = q(B / m) | C + I_k |
| `bullet` | 0 | I_k |

- **Última cuota** (k = N o, en el francés, A − I_k ≥ B_{k−1}; en el alemán, C ≥ B_{k−1}): C_k =
  B_{k−1} y cuota = B_{k−1} + I_k. Es el ajuste del redondeo; el cuadro termina con B = 0.
- **Cuota de carencia**: C_k = 0 y cuota = I_k (en cualquier sistema salvo `bullet`).
- Si C_k < 0 (intereses mayores que la cuota, solo posible con tipos y plazos extremos), el
  préstamo, la revisión o el evento se rechazan con `E_LOAN_NEGATIVE_AMORTIZATION`.
- **Recálculo** en la frontera j con m = N − j cuotas restantes (sin contar las de una carencia que
  empieza en ella): A = `annuity(B_j, i_{j+1}, m)` en el francés; C = q(B_j / m) en el alemán. Se
  recalcula en d₀ y en cada frontera en la que cambie el tipo respecto de la cuota anterior (solo
  francés), haya una amortización anticipada con `reduce_payment`, una novación o termine una
  carencia. Una revisión no cambia C en el alemán.

**Eventos** (`loan_event`; su fecha debe ser una frontera d_j del cuadro, `E_LOAN_EVENT_DATE`, salvo
las disposiciones y, desde la 1.1.0, las amortizaciones anticipadas, que admiten cualquier día). En
una misma frontera se aplican en este orden: amortización anticipada → novación → inicio de carencia
→ tipo de la cuota j + 1 → un único recálculo.

- **Amortización anticipada** (`prepayment`, 1 ≤ j ≤ N − 1): importe X con 0 < X ≤ B_j, comisión F
  opcional (informativa en el cuadro; se enlaza con el cargo, 5.13.7). B_j ← B_j − X. Si X = B_j
  es la **cancelación**: N ← j y el préstamo queda cancelado en d_j.
  - `reduce_payment`: recálculo con m = N − j.
  - `reduce_term` (no en `bullet`, `E_LOAN_EVENT_SYSTEM`): se mantiene A (o C) y N ← j + m*, con m*
    el menor m ≥ 1 tal que A × (1 − (1 + i)^(−m)) / i ≥ B_j (A × m si i = 0), buscado de 1 a N − j
    con i = i_{j+1}; en el alemán, m* = ⌈B_j / C⌉. Si en la misma frontera cambia el tipo, m* se
    calcula con el tipo nuevo y A no se recalcula. Si ningún m ≤ N − j cumple (el tipo subió), N
    no cambia, se recalcula como `reduce_payment` y se avisa con `W_LOAN_TERM_NOT_REDUCED`.
- **Amortización entre dos cuotas** (1.1.0; reglas y ejemplo en 16.3.12), d_{k−1} < t < d_k: después de
  todo lo de la frontera k − 1 y antes de la cuota k. Con B lo que se debía al empezar el periodo:
  - intereses hasta la fecha, I = q(B × r_k × días(d_{k−1}, t)); intereses del periodo,
    P = q((B − X) × r_k × f_k) + q(X × r_k × días(d_{k−1}, t)), con la base de cálculo de la cuota k y
    los días 30E/360 en `30_360`. Un primer periodo irregular se mide entero, de d₀ a d₁;
  - según `interest_charge`, X = E y la cuota k paga P (`next_installment`), X = E − I (`deducted`) o
    X = E con I en un cargo aparte (`separate`); en las dos últimas la cuota k paga P − I. El cargo
    esperado es X + I cobrados con ella + F. Si E es todo el pendiente es la cancelación: X = E, I
    siempre en el acto y no hay cuota k (puede no haber ninguna);
  - el capital de la cuota k es el de haber pagado X en d_{k−1}; `reduce_payment` y `reduce_term`,
    como arriba, contando la k. La deuda baja el día t;
  - varias en un periodo, por fecha: I cuenta la deuda de cada tramo y resta lo ya cobrado. I no
    pasa de P (en una cancelación, del periodo completo sobre B), y ni I ni los intereses de la cuota k
    cambian de signo respecto del tipo;
  - una disposición del mismo día va antes. Errores: `E_LOAN_PREPAYMENT_TOO_LITTLE` (E ≤ I con
    `deducted`), `E_LOAN_PREPAYMENT_TOO_MUCH` (X > B, con el máximo) y `E_LOAN_EVENT_CONFLICT` si
    `reduce_term` deja en la última cuota una disposición de ese periodo.
- **Novación** (`novation`, 1 ≤ j ≤ N − 1): número de cuotas restantes p (1 ≤ p y j + p ≤ 600 /
  s); N ← j + p y recálculo. Un tipo nuevo de la novación es una fila `rate` de la misma fecha.
- **Carencia** (`grace`, 0 ≤ j ≤ N − 2): g cuotas (1 ≤ g ≤ N − j − 1) de solo intereses, de la
  j + 1 a la j + g, dentro del plazo (N no cambia); al terminar, recálculo con m = N − j − g. No en
  `bullet`. Una carencia desde la firma es un evento con fecha d₀. Hasta la 1.0.2 ese recálculo faltaba cuando la
  carencia empezaba después de la firma.
- Conflictos (`E_LOAN_EVENT_CONFLICT`): un evento posterior a la última cuota, una novación o una
  amortización anticipada con `reduce_term` dentro de una carencia, cualquier evento tras una
  cancelación. Como mucho un evento de cada tipo por fecha. Desde la 1.1.0, dentro de una carencia se
  puede cancelar y amortizar con `reduce_payment` (se recalcula al terminar), en cualquier fecha.

**Capital pendiente en una fecha** (deuda): D(d) = 0 si d < d₀; P₀ en [d₀, d₁); B_k desde d_k
(incluida), ya restada la amortización anticipada de esa frontera, y la de entre dos cuotas desde su
fecha; 0 desde d_N. Es solo capital: los
intereses devengados entre cuotas no se suman. **Porcentaje amortizado** = 1 − D / P₀.

**Totales por año** (para la declaración de la renta): por año natural de la fecha de cuota, Σ
cuotas, Σ intereses (con X₁ y los cobrados con las amortizaciones entre cuotas), Σ capital y, aparte,
Σ amortizaciones anticipadas y Σ comisiones de esos eventos.

#### 5.13.5 Ejemplos del cuadro (a mano; préstamos inventados; serán tests)

**A. Los tres sistemas del diseño**: 100 000,00 a 240 cuotas mensuales, 3 % fijo, `30_360`, primer
pago un mes después de la firma (i = 0,0025). (1,0025)^240 ≈ 1,82075 y (1,0025)^(−240) ≈
0,54922, así que A = 250 / 0,45078 ≈ 554,598 → **554,60**.

| Sistema | Primera cuota | Intereses | Capital | Pendiente tras la 1.ª | Última cuota |
| --- | --- | --- | --- | --- | --- |
| Francés | 554,60 | 250,00 | 304,60 | 99 695,40 | ajuste del redondeo (propiedad: B₂₄₀ = 0) |
| Alemán | 666,67 | 250,00 | 416,67 (q(100 000 / 240)) | 99 583,33 | capital 100 000 − 239 × 416,67 = **415,87** más sus intereses |
| Americano | 250,00 | 250,00 | 0,00 | 100 000,00 | **100 250,00** |

Cuotas 2 y 3 del francés: I₂ = q(99 695,40 × 0,0025) = q(249,2385) = **249,24**, C₂ = **305,36**,
B₂ = **99 390,04**; I₃ = q(248,4751) = **248,48**, C₃ = **306,12**, B₃ = **99 083,92**.

**B. Préstamo corto de referencia** (se reutiliza en C–E): 10 000,00, 6 cuotas mensuales, 12 %
fijo (i = 0,01), `30_360`, francés. a₆ = Σ 1,01^(−k) = 5,7954764745…, A = 10 000 / a₆ = 1 725,4837…
→ **1 725,48**.

| k | I_k | C_k | B_k |
| --- | --- | --- | --- |
| 1 | 100,00 | 1 625,48 | 8 374,52 |
| 2 | q(83,7452) = 83,75 | 1 641,73 | 6 732,79 |

Con primer pago irregular (firma 2025-01-15, primer pago 2025-03-01, cuotas el día 1): días 30E/360
= 60 − 14 = 46; X₁ = q(10 000 × 0,12 × 46 / 360) − 100,00 = 153,33 − 100,00 = **53,33**; cuota 1 =
**1 778,81**, intereses **153,33**, capital **1 625,48** (el resto del cuadro no cambia).

**C. Amortización anticipada** en la frontera 2 del préstamo B: X = 2 732,79 (B₂ queda en
4 000,00), comisión 27,33.

- `reduce_payment`: a₄ = 3,9019655517…, A = q(4 000 / a₄) = q(1 025,124…) = **1 025,12**. Cuotas:
  3) I 40,00, C 985,12, B 3 014,88; 4) I q(30,1488) = 30,15, C 994,97, B 2 019,91; 5) I 20,20,
  C 1 004,92, B 1 014,99; 6) I q(10,1499) = 10,15, C 1 014,99, **cuota 1 025,14** (ajuste de la
  última).
- `reduce_term`: A = 1 725,48; 1 725,48 × a₂ = 3 399,87… < 4 000 ≤ 1 725,48 × a₃ = 5 074,6… → m* = 3,
  N = 5. Cuotas: 3) I 40,00, C 1 685,48, B 2 314,52; 4) I q(23,1452) = 23,15, C 1 702,33,
  B 612,19; 5) I q(6,1219) = 6,12, C 612,19, **cuota 618,31**. El préstamo termina en la cuota 5.

**D. Novación y carencia** sobre el préstamo B: novación en la frontera 2 a p = 6 cuotas
restantes (N = 8): A = q(6 732,79 / a₆) = q(1 161,7336…) = **1 161,73**; cuota 3: I q(67,3279) =
67,33, C 1 094,40. Carencia de g = 2 desde la firma (fecha d₀): cuotas 1 y 2 de **100,00** (solo
intereses); en la frontera 2, A = q(10 000 / a₄) = q(2 562,8109…) = **2 562,81**; cuota 3: I 100,00,
C 2 462,81, B 7 537,19.

**E. ARM con topes** (`us_arm`, de juguete para que se calcule a mano): 10 000,00, 6 cuotas
mensuales, tipo inicial 12,00 %, `fixed_months` = 2, `review_months` = 2, `spread_pct` (margen)
2,00, topes 1,20 (primera revisión), 1,20 (periódico) y 1,80 (total), `floor_pct` 9,00. Cuotas 1 y 2
como en B (B₂ = 6 732,79).

| Frontera | Índice tecleado | Objetivo | Topes | Tipo | Cuota recalculada |
| --- | --- | --- | --- | --- | --- |
| 2 (primera revisión) | 11,50 | 13,50 | [10,80; 13,20]; total ≤ 13,80 | **13,20** (i = 0,011) | 6 732,79 × 0,011 × 1,011⁴ / (1,011⁴ − 1) = 1 729,7386… → **1 729,74** |
| 4 | 12,40 | 14,40 | [12,00; 14,40]; total ≤ 13,80 | **13,80** (i = 0,0115) | B (1 + i)² / (2 + i) = 3 403,22 × 1,02313225 / 2,0115 = 1 731,0187… → **1 731,02** |

Cuotas: 3) I q(74,06069) = 74,06, C 1 655,68, B 5 077,11; 4) I q(55,84821) = 55,85, C 1 673,89,
B 3 403,22; 5) I q(39,13703) = 39,14, C 1 691,88, B 1 711,34; 6) I q(19,68041) = 19,68, C 1 711,34,
cuota 1 731,02. Totales: intereses **372,48**, cuotas **10 372,48**. Variante: con índice 5,00 en la
frontera 4, objetivo 7,00 → tope periódico 13,20 − 1,20 = **12,00** (el suelo 9,00 no actúa); sin
fila en la frontera 4 y con hoy posterior a d₄, el tipo sigue en 13,20 con
`W_LOAN_REVIEW_MISSING`.

**F. Variable europeo** (solo el camino del tipo): `spread_pct` 0,50, `floor_pct` 1,00, `cap_pct`
6,00; índice −0,30 → objetivo 0,20 → **1,00** (suelo); índice 3,10 → **3,60**; índice 7,00 →
**6,00** (techo); una fila `rate` de 2,25 → **2,25**.

#### 5.13.6 Asociación con bienes y patrimonio neto

- **Reparto de la deuda** de un préstamo l entre sus bienes (`loan_asset`): si todas sus filas
  tienen `share_pct`, w_a = `share_pct` / 100 (suman 100); si ninguna lo tiene, **en proporción al
  valor**: w_a = V_a(d) / Σ V_b(d) (partes iguales si Σ = 0). En la divisa del préstamo,
  deuda_{l,a} = q(D_l(d) × w_a) para cada bien salvo el último por id, que recibe D_l(d) − Σ del
  resto (el reparto no pierde céntimos).
- **Por bien**: valor V_a, deuda asociada Σ_l deuda_{l,a}, patrimonio neto en el bien = V_a − deuda
  y LTV = deuda / V_a (2 decimales en %; «no calculable» si V_a = 0; aviso
  `W_ASSET_DEBT_OVER_VALUE` si LTV > 100 %).
- **Patrimonio neto del hogar** en divisa base, con el cambio de 4.2 en d:
  PN(d) = V_hogar(d) (5.3) + Σ_a V_a(d) − Σ_l D_l(d). Los bienes no tienen flujos ni rentabilidad;
  TWR y XIRR siguen siendo los de V_hogar.
- **Por titular** h: V_h(d) (5.2) + Σ_a `share_pct`(a, h)/100 × V_a(d) − Σ_l `share_pct`(l, h)/100 ×
  D_l(d). Un bien o préstamo sin titulares cuenta solo en el hogar (aviso, como las cuentas).
- **Venta de un bien** (`sold_on`): su valor es 0 desde esa fecha. Si algún préstamo asociado tiene
  deuda > 0 en `sold_on`, la venta se rechaza con 409 `E_ASSET_HAS_DEBT` salvo que la petición pida
  desasociarlo (`unlink`: borra sus filas de `loan_asset`); la alternativa es registrar antes la
  cancelación (amortización anticipada por todo el pendiente). Vender **no** cancela el préstamo.
- **Compra, venta y desembolso en la cuenta**: el cargo de la compra de un bien, el abono de su
  venta o el abono del principal de un préstamo personal en la cuenta son cambios de patrimonio,
  no ingresos ni gastos. Se marcan con la categoría existente `internal.own_assets` (5.10); las
  pantallas del bien y del préstamo lo explican y enlazan con la lista de movimientos de la cuenta.

**Ejemplo (a mano; divisa base EUR).** V_hogar = 50 000,00. Vivienda H 270 000,00 y garaje G
30 000,00; hipoteca M con D = 180 000,00 asociada a H y G en proporción al valor (w_H = 0,9) →
**162 000,00** a H y **18 000,00** a G; préstamo de reforma R, D = 20 000,00, solo a H; coche K
14 100,00 con préstamo de coche D = 15 000,00; préstamo personal sin bien, D = 3 000,00. PN = 50 000 +
270 000 + 30 000 + 14 100 − 180 000 − 20 000 − 15 000 − 3 000 = **146 100,00**. H: neto
**88 000,00**, LTV 182 000 / 270 000 = **67,41 %**; G: neto 12 000,00, LTV **60,00 %**; K: neto
**−900,00**, LTV 15 000 / 14 100 = 1,063829… → **106,38 %** con `W_ASSET_DEBT_OVER_VALUE`. Con M en
70/30 fijo: 126 000,00 a H y 54 000,00 a G (G: neto −24 000,00, LTV 180,00 %); PN no cambia.

#### 5.13.7 Enlace de las cuotas con los cargos

**Vencimientos enlazables** de un préstamo con `charge_account_id`: cada cuota k (fecha d_k, cuota
p_k, capital C_k) y cada amortización anticipada (su fecha, capital X, comisión F y cargo esperado
X + I + F, con I los intereses cobrados con ella: 0 en la fecha de una cuota).

**Movimiento elegible** m: tipo `withdrawal`, sin instrumento, de la cuenta de cargo y en la divisa
del préstamo; no está en ninguna fila `applied` de `movement_match`, ni tiene enlace `applied` de
`planned_link` ni de `loan_payment_link`; no tiene categoría manual de tipo `income`.

**Relación** con un vencimiento, con a = |`m.amount`|: |`m.trade_date` − fecha| ≤
`LOAN_LINK_MAX_DAYS` y, en una cuota, |a − p_k| ≤ `LOAN_LINK_TOL` × p_k y a ≥ C_k; en una
amortización anticipada, |a − (X + I + F)| ≤ `LOAN_LINK_TOL` × (X + I + F) y a ≥ X + F.

**Propuestas, ambiguas y coste**: exactamente como 5.8.4 (unicidad mutua de 6.6.2, sin los pares
descartados ni los ya enlazados, `AMBIGUOUS_SHOWN` candidatos ordenados por |Δ días|, |a − p| e id;
ventana [from, to] de como mucho 731 días contados con los dos extremos, `E_LOAN_LINK_RANGE`;
movimientos de [from − 2 × `LOAN_LINK_MAX_DAYS`, to + 2 × `LOAN_LINK_MAX_DAYS`]; con más de
`LOAN_LINK_SCAN_MAX` movimientos o más de `MATCH_PAIR_BUDGET` pares, nada y
`W_LOAN_LINK_TRUNCATED`). Nada se enlaza sin aceptación (una a una o «Aceptar todas las propuestas
sin ambigüedad», ≤ 500 por petición).

**Reparto guardado** en el enlace (`principal`, `interest`, `fee`, que suman a): cuota → capital C_k,
comisión 0, intereses a − C_k; amortización anticipada → capital X, comisión F, intereses a − X − F.
Si |a − importe previsto| > 0,01, el enlace (propuesto y aplicado) lleva `W_LOAN_PAYMENT_DIFFERS` y
la pantalla ofrece «Registrar revisión» (formulario de `loan_rate_period` en la última frontera de
revisión ≤ la fecha). **La deuda sale del cuadro, no de los cargos**: enlazar no cambia D(d).

**Cambios del préstamo**: en la misma transacción que cambia condiciones, revisiones o eventos, cada
enlace `applied` se recalcula con el cuadro nuevo (mismo tipo y número de vencimiento, fecha
actualizada, reparto nuevo). Si un vencimiento enlazado ya no existe o a deja de cubrir su capital
(más comisión), el cambio se rechaza con 409 `E_LOAN_LINK_CONFLICT` y la lista de enlaces que hay que
deshacer; no se escribe nada.

**Amortizaciones y disposiciones** (1.1.0; reglas en 16.3.11 y 16.3.12). Se buscan aparte de las
cuotas, 7 días alrededor de cada evento y sin ventana máxima, con los mismos límites de filas y pares
(cada combinación de cargos cuenta como un par). Pueden tener hasta 10 movimientos.

- **Amortización**: una opción es un cargo con la relación de arriba, o dos o tres que coinciden al
  céntimo con una forma de repartir X, I y F. Una combinación así gana a un cargo suelto que ella ya
  incluye; otra combinación exacta, o un cargo suelto que no está en ella, son otra opción. Es
  propuesta si hay una sola opción y ninguno de sus cargos sirve para otra cuota o amortización; si
  no, ambigua. Una opción con un cargo descartado para
  ese evento no se ofrece.
- **Disposición** (las registradas y la inicial, `seq` 0, por lo que falte del principal; no son
  vencimientos): un abono en la cuenta de cargo por el importe buscado, ± 0,01.
- **A mano**: cualquier cuenta de la divisa del préstamo, a 60 días o menos. Los cargos de una
  amortización suman al menos X + F; los abonos de una disposición no pasan de su importe en más de
  0,01.
- **Reparto** de varios cargos: uno de exactamente F es la comisión (el de fecha más próxima, después el
  de menor id); los demás, de mayor a menor, cubren X, lo que falte de F y los intereses. En cada uno,
  las partes suman su importe. Un abono es todo capital.

**Efecto**: el movimiento no cambia (ni su categoría). Mientras el enlace esté aplicado, su
aportación a ingresos y gastos es la de 5.10 («Cuotas de préstamo enlazadas»), no se suma otra vez en
la estimación (5.8.2), queda fuera de la detección de recurrentes (5.8.3) y es fijo en 5.12.
Deshacer deja el par descartado (como 5.8.4); borrar o revertir el movimiento borra el enlace
(CASCADE).

**Tras una importación**: si la cuenta del lote confirmado es la cuenta de cargo de algún préstamo
activo, el resultado muestra «N cuotas de préstamo para enlazar» (las propuestas de la ventana de
fechas del lote, recortada a 731 días) con un enlace a la pantalla de enlaces. Las propuestas no se
calculan en la vista previa (decisión en DECISIONS).

**Ejemplo (a mano; préstamo A francés, cuotas el día 1, cuenta de cargo C).**

| Vencimiento | Movimientos de C | Resultado |
| --- | --- | --- |
| cuota 1, 2025-02-01, 554,60 (C₁ 304,60) | 2025-02-03 −554,60 | **propuesta**; reparto 304,60 / 250,00 / 0 |
| cuota 2, 2025-03-01, 554,60 (C₂ 305,36) | 2025-03-03 −560,10; 2025-03-05 −20,00 | **propuesta** con −560,10 (5,50 ≤ 83,19) y `W_LOAN_PAYMENT_DIFFERS`; reparto 305,36 / 254,74 / 0; −20,00 no cumple el importe |
| cuota 3, 2025-04-01, 554,60 | 2025-03-31 −554,60; 2025-04-02 −554,60 | **ambigua**; descartar la del 2025-03-31 convierte la otra en propuesta |

En marzo de 2025 (5.10), el cargo enlazado de −560,10 aporta un gasto de **254,74** en
`expense.loan_interest`, S_flows −254,74 y X −305,36; ΔV de la caja = −560,10 = S + X. La deuda baja
el 2025-03-01 a 99 390,04 y el patrimonio neto cambia en −560,10 + 305,36 = −254,74, los intereses.

#### 5.13.8 Fuera de alcance (abierto)

Importar el cuadro del banco para compararlo (decisión 3 de 15.2); amortizaciones anticipadas en
fechas que no son de cuota (hoy se registran en la frontera siguiente); redondeo del tipo de un ARM
a 1/8 de punto; divisas sin céntimos (el cuadro cuantiza siempre a 0,01); intereses devengados en la
deuda; comisiones periódicas dentro de la cuota (cuentan como intereses); seguros vinculados;
titularidad variable; reparto de la deuda por tramos de fechas; previsión de índices.

### 5.14 Depósitos a plazo dentro de una cuenta (0.1.0.dev13, migración 0015)

Un depósito contratado desde una cuenta corriente o de ahorro es una ficha `deposit` unida a dos
movimientos reales de esa cuenta: la retirada (`withdrawal`, sin instrumento, importe = −principal)
que lo abre (`open_movement_id`, único, ON DELETE CASCADE) y, al vencimiento, el único ingreso
(`contribution`, misma cuenta y divisa, posterior, importe ≥ principal) que lo cierra
(`close_movement_id`, único, ON DELETE SET NULL). Guarda divisa, principal, apertura,
vencimiento pactado (`matures_on > opened_on`), tipo y brutos opcionales y `renewed_from_id`
(renovación encadenada, única). Ninguna operación cambia los movimientos.

- **Motor (5.2).** La retirada y el cierre no son flujos. Desde la apertura hasta el día anterior al
  cierre (o hasta el final del libro si no hay cierre) el principal queda en tránsito en la bolsa de
  caja de la misma cuenta (`Transit(deposit=True)`, `Holding.deposit`): el valor del hogar y de la
  cuenta no cambia y el saldo de caja es el real, así que la conciliación (6.3) no cambia. En el
  cierre, lo que pasa del principal es `income_gross` y la retención es `taxes`
  (bruto = neto + retención). Un depósito cuyos movimientos ya no encajan se ignora. Marcar,
  cerrar, editar o deshacer invalida la caché (5.9) desde la apertura.
- **Ingresos y gastos (5.10).** La retirada no es categorizable (`categorizable_condition`). El
  cierre se reparte como una cuota enlazada (`LoanSplit` con `interest_category`): el principal
  no cuenta y el neto cuenta como ingreso en `income.interest` sea cual sea su categoría; no aparece
  sin categorizar. Los consumidores que buscan cuotas de préstamo usan `Splits.loans`.
- **Retención.** `gross_interest − neto` si se conoce (nunca negativa); si no, el porcentaje del
  ajuste `deposit_withholding_pct` (vacío o 0 = ninguna): retención = neto × p / (100 − p).
- **Liquidez (5.8).** El principal de un depósito abierto de una cuenta líquida suma en la liquidez
  si vence dentro del horizonte (o ya venció sin ingreso) y en la previsión vuelve a la caja el día
  del vencimiento, como una cuenta `term_deposit`.
- **Propuesta del cierre.** Ingresos de la misma cuenta y divisa entre 3 días antes y 10 después
  del vencimiento, de al menos el principal y como mucho principal × (1 + r × días / 365) + 1,00
  (r = su tipo, o 10 % sin tipo). Uno solo y para un solo depósito: propuesta; si no, ambigua.
  Nunca se aplica sin aceptarla.
- **Marcado.** Uno a uno o en bloque (200 como mucho) con plazo en meses o fecha. Se sugieren las
  retiradas cuyo concepto plegado (`search_fold`) es el de un depósito ya marcado. Una apertura a
  3 días o menos del cierre de un único depósito de la misma cuenta aún no renovado lo renueva.
- **Edición de movimientos.** Cambiar importe, fecha, divisa, cuenta, tipo o instrumento de un
  movimiento de un depósito da `E_MOVEMENT_HAS_DEPOSIT`; borrarlo está permitido.
- **Intereses.** Pantalla por año: movimientos contados en `income.interest` (incluido el neto de
  los depósitos) por mes y por cuenta, y depósitos vencidos con bruto, retención, neto, días y
  rentabilidad simple neta sobre 365 días. Exportación CSV/XLSX con `export_table` (protección
  de fórmulas), auditada solo con el año.

Las cuentas `term_deposit` existentes no cambian.

## 6. Importación

El esquema de perfiles está en `docs/IMPORT_PROFILES.md` (versión 1, cerrada en la fase 0).

Flujo de una importación por perfil:

1. **Subida**: el límite del cuerpo HTTP (20 MiB, ajustable solo a la baja) se aplica en
   streaming antes de escribir en disco. El fichero va a `/data/tmp` con un nombre aleatorio
   (`secrets.token_hex`) y permisos `0600`, y se borra al terminar, también si hay error. El
   nombre original nunca se usa como ruta. El tipo se detecta por los bytes iniciales (XLSX:
   `PK\x03\x04` y `[Content_Types].xml`; XLS: firma OLE2 `D0 CF 11 E0 A1 B1 1A E1`; HTML: `<`
   tras el BOM (también UTF-16) o espacios y con `<table` al principio o `</table>` al final; XML
   de Portfolio Performance: raíz `<client>`; CSV: texto decodificable) y tiene que coincidir con
   `file.type` del perfil (si no, `E_FILE_PROFILE_TYPE`). Una tabla HTML sin `file.encoding` se
   decodifica con su BOM, el `charset` declarado en los primeros 4 KiB si el fichero entero lo
   admite, UTF-8, Windows-1252 o ISO-8859-1, por este orden. Solo se puede elegir un
   perfil `verified`; si no se elige ninguno, se **proponen** los verificados que cumplen `match`
   y el usuario decide. **Solo hay un proceso lector a la vez** por instalación (la lectura del
   paso 2); si hay otro en marcha, la subida espera o se rechaza con un mensaje para reintentar.
   Pueden coexistir varias importaciones en vista previa.
2. **Lectura**: el lector se ejecuta en un **proceso hijo** (`multiprocessing` con `spawn`) con
   `RLIMIT_AS` de 1 GiB, `RLIMIT_CPU` de 60 s y un temporizador de pared; si se supera algo, el
   proceso muere y la importación termina con error (THREAT_MODEL SUB-D3, D-12). El hijo arranca
   con un entorno filtrado, sin `SUPERVISOR_TOKEN` ni otros secretos (THREAT_MODEL SUP-2). Devuelve un
   `Workbook` de celdas tipadas, con los límites de IMPORT_PROFILES § 18: XLSX con ≤ 1 000
   entradas, ≤ 100 MiB descomprimidos y relación ≤ 100 por entrada, sin ZIP cifrados ni nombres
   con `..` o absolutos; ≤ 4 096 caracteres por celda (`csv.field_size_limit(32768)`); ≤ 50
   hojas. Las fórmulas, macros, enlaces externos y objetos OLE nunca se evalúan; el HTML se
   recorre con un analizador sin ejecución ni red y solo se extrae el texto de `<table>`.
   **Números sin coma flotante**: en XLSX, el lector toma el texto literal del elemento `<v>` de
   la celda y lo convierte directamente a `Decimal`, sin pasar por `float` (si la biblioteca de
   lectura no lo permite, el lector analiza el XML de la hoja con `defusedxml`). Como `<v>` es la
   serialización de un `double` (a veces con 17 cifras, p. ej. `1234.5600000000001`), el valor se
   redondea a 15 cifras significativas sobre el propio texto, igual que en XLS y que Excel. En XLS (binario
   BIFF), la biblioteca solo da `float`: el valor se redondea a 15 cifras significativas
   (`Decimal(repr(x))` y cuantización a 15 dígitos significativos) **antes** de comprobar la
   escala, para que un 0,1 almacenado como 0,1000000000000000055… no dé `E_SCALE`.
3. **Extracción**: localización de la tabla o tablas, cabeceras, metadatos y columnas.
4. **Interpretación**: números, fechas, signos y tipos; un error por fila con código, fila y
   campo, nunca con el contenido de la celda en los logs.
5. **Resolución**: cuentas (selección al subir o `account_alias`) e instrumentos (ISIN → ticker →
   `other_code` → `instrument_alias`); los no resueltos se piden en la vista previa, con la
   opción de crear el instrumento. El instrumento nuevo se propone con la **divisa de la fila**
   (la del movimiento que lo trae), no con la de la cuenta ni con la base; el usuario puede
   cambiarla antes de crearlo.
6. **Deduplicación** con `dedupe_key` (y con las «lápidas» de `movement_match`, 6.6); propuestas
   de emparejamiento de traspasos; en extractos de cuenta, propuestas de traspasos y cargos
   internos para las filas clasificadas solo por el signo (6.6, fase 7).
6b. **Categorización** (solo filas categorizables, 5.10): se aplican las reglas activas de
   `category_rule` y se guarda la categoría propuesta en `import_row.payload`. En perfiles
   `prices` y `positions` no se aplica.
7. **Vista previa obligatoria** (`import_batch.status = 'preview'`, filas en `import_row`):
   recuentos por estado (`ok`, `duplicate`, `ignored`, `skipped`, `error`); **totales** de importe
   por divisa y tipo, y de participaciones por instrumento; tabla del mapeo texto de tipo → tipo
   de movimiento aplicado; errores y avisos; en posiciones y extractos, la conciliación anticipada;
   en filas categorizables, la categoría propuesta por fila (editable antes de confirmar, lo que la
   guarda como `manual`), los totales por categoría y el número de filas sin categoría; en
   perfiles `prices`, el número de precios nuevos, sustituidos y conservados por precedencia.
   Si la deduplicación descarta más del 1 % de las filas, aviso destacado (`W_DEDUPE_HIGH`) que hay
   que reconocer antes de confirmar. Los textos del fichero se muestran escapados, con los
   caracteres de control eliminados y los bidireccionales marcados.
7b. **Edición del fichero** (fase 8b, 0.1.0.dev4; 6.7): en perfiles, las celdas leídas se guardan
   en la rejilla del borrador (`import_grid_row`); el administrador las corrige en la pestaña
   «Fichero» y cada petición de edición repite los pasos 3 a 7 sobre la rejilla editada.
8. **Confirmación** explícita, ligada al `batch_id` y a la huella del fichero (y, desde la fase 8b,
   a `grid_version`): una sola
   transacción de base de datos; invalida la caché; registra en `audit_log`. Si hay alguna fila
   `error`, no se puede confirmar (decisión: todo o nada).
9. **Deshacer**: una importación confirmada se puede revertir entera (`rolled_back`), lo que borra
   sus movimientos, posiciones declaradas y precios (`price.import_batch_id`). Desde la fase 7,
   además, deshace las correspondencias internas que creó y restaura los movimientos de otros lotes
   que modificó; si otra correspondencia aplicada depende de sus movimientos, se rechaza con
   `E_BATCH_HAS_MATCHES` (6.6). Desde la fase 8b, borra también sus lápidas de edición
   (`import_edit_tombstone`, 6.7.5).

### 6.1 Importador de Portfolio Performance (opcional, fase 3)

**Papel.** Es una **vía opcional** de carga inicial para quien ya usa Portfolio Performance
(decisión del mantenedor del 2026-12-20: no todo el mundo lo tiene). La vía normal es la carga
inicial de 6.3. Se implementa en la fase 3, después del importador por perfiles; **ningún
criterio de aceptación del motor de cálculo depende de él**: el cálculo se valida en la fase 1 con
casos hechos a mano y con el oráculo independiente del generador (13, fase 1). La comparación con
las cifras que muestra Portfolio Performance es una verificación adicional y opcional.

**Seguridad y límites.** La ruta `POST /import/pp/upload` tiene su propio límite de cuerpo HTTP,
**50 MiB** (el general es de 20 MiB). El XML se lee con `defusedxml` (sin DTD ni entidades), en el
mismo proceso hijo con límites, con ≤ 2 000 000 elementos y profundidad ≤ 64. Las referencias
internas de XStream se resuelven con un resolvedor propio y acotado, que **detecta ciclos**,
limita la profundidad de resolución a 64, nunca sigue referencias externas y no usa XPath con
datos (THREAT_MODEL SUB-D4). Pasa por la misma vista previa obligatoria.

**Formato (verificado en la fase 3).** Versión fijada: **Portfolio Performance 0.91.0**
(etiqueta `0.91.0`, publicada el 2026-12-06, última estable al implementar; commit
`d4981d7ede7466f6bf6384e4b857e1a8e6f7025b`), cuyo formato de fichero es la versión **70**. Todo lo
que sigue se comprobó contra su código fuente público (`github.com/portfolio-performance/portfolio`,
rutas bajo `name.abuchen.portfolio/src/name/abuchen/portfolio/`); nada de ello viene de ficheros
reales. Constantes en `app/imports/pp/format.py`. Ya no queda ningún dato sin verificar.

| Aspecto | Especificación (con la ruta del fuente que la respalda) |
| --- | --- |
| Raíz y versión | Raíz `<client>` con un hijo `<version>` entero (`model/Client.java`: `CURRENT_VERSION = 70`; `ClientFactory.XmlSerialization.load` rechaza una versión mayor). El importador acepta las versiones **56 a 70**; fuera de ellas, `E_PP_VERSION` (un fichero anterior se actualiza abriéndolo y guardándolo con Portfolio Performance). 56 es la primera posterior a `fixGrossValueUnits` (caso 55 de `ClientFactory.upgradeModel`), con todos los tipos de transacción usados aquí y los factores 10⁸. |
| Contenedores | `ClientFactory.getFlags/getFlagsByContent`: XML plano (empieza por `<`), ZIP (`PK\x03\x04`, con `data.xml` o `data.portfolio`, este último protobuf) y cifrado (firma `PORTFOLIO` de 9 bytes). Solo se admite el XML plano; los demás dan `E_PP_FORMAT` (`encrypted`, `zip`, `not_pp`). |
| Referencias | `ClientFactory.XmlSerialization.makeXStream`: `XStream.ID_REFERENCES` si la raíz es `<client id="1">` (la misma comprobación que `getFlags`: `<client id=` en los primeros 100 bytes) y `XPATH_RELATIVE_REFERENCES` si no. Modo relativo: `reference="../../../securities/security[2]"`, la ruta parte del elemento que lleva el atributo (el primer `..` es su padre), un nombre sin `[n]` es el primer hijo con ese nombre. Modo id: `id="7"` en el destino y `reference="7"`. XStream escribe cada objeto **en su primera aparición** (por ejemplo, una cartera entera dentro del `crossEntry` de la primera operación que la usa, con el nombre del campo —`portfolioTo`, `transactionFrom`— y no el de la lista) y las demás veces una referencia; también hay referencias a elementos simples (`<date reference="…"/>`). El resolvedor propio (`refs.py`) cubre ambos modos, sin XPath con datos. |
| Importes | Enteros largos en centésimas de la divisa (`Values.Amount` y `Values.Money`, factor 100). `Money` se guarda con atributos: `<amount currency="EUR" amount="100"/>`; el `<amount>` de una transacción es texto. |
| Participaciones | `Values.Share` tiene 8 decimales. Migraciones de `upgradeModel`: caso 25 añadió el 6.º decimal (versiones ≤ 25: 10⁵), caso 48 (`incrementSharesPrecisionFromSixToEightDigitsAfterDecimalSign`) pasó de 6 a 8. Factor por versión: ≤ 25: 10⁵; 26–48: 10⁶; **≥ 49: 10⁸**. |
| Cotizaciones | `Values.Quote` tiene 8 decimales. Caso 29 (`addDecimalPlacesToQuotes`, ×100: de 2 a 4 decimales) y caso 48 (dos veces ×100: de 4 a 8). Factor por versión: ≤ 28: 10²; 29–48: 10⁴; **≥ 49: 10⁸**. Forma: `<price t="2021-01-04" v="1001000000"/>` (`util/XStreamSecurityPriceConverter.java`). La tabla está en `format.factors_for` y la cubren los tests. |
| Fechas | `Transaction.date` es `LocalDateTime` desde la versión 36 (caso 36: «converted from LocalDate to LocalDateTime»). `util/XStreamLocalDateTimeConverter.java` lee `2021-01-04T10:15` (`LocalDateTime.toString` omite los segundos si son 0 y puede traer fracciones) y, por compatibilidad, `2021-01-04`; los precios usan solo fecha. **La hora se descarta**, pero el orden se conserva: dentro de cada cuenta y día, `seq` = orden por fecha y hora y, en caso de empate, por orden en el documento. |
| Divisas | `Transaction.Unit` (`model/Transaction.java`): `<units><unit type="GROSS_VALUE\|TAX\|FEE">` con `amount` (en la divisa de la transacción) y, solo si la unidad se registró en otra divisa, `forex` (importe en divisa extranjera) y `exchangeRate` (BigDecimal en texto); `GROSS_VALUE` exige `forex`. Caudal guarda `amount` en la divisa de la cuenta de efectivo, `price` en la divisa del valor (importe bruto en divisa extranjera / participaciones, o bruto / participaciones si coinciden) y, si la divisa del movimiento es la base, `amount_base = amount`; si no, se calcula con el BCE (5.3). Comisiones e impuestos: unidades `FEE` y `TAX` → `fee` y `tax` (los campos `fees`/`taxes` de versiones < 28 quedan fuera del intervalo admitido). |
| Tipos | `AccountTransaction.Type`: `DEPOSIT`, `REMOVAL`, `INTEREST`, `INTEREST_CHARGE`, `DIVIDENDS`, `FEES`, `FEES_REFUND`, `TAXES`, `TAX_REFUND`, `BUY`, `SELL`, `TRANSFER_IN`, `TRANSFER_OUT`. `PortfolioTransaction.Type`: `BUY`, `SELL`, `TRANSFER_IN`, `TRANSFER_OUT`, `DELIVERY_INBOUND`, `DELIVERY_OUTBOUND`. En un dividendo, `amount` es el neto: bruto − `FEE` − `TAX` (`AccountTransaction.getGrossValueAmount`); en una compra, `amount` = bruto + comisiones e impuestos; en una venta, bruto − comisiones e impuestos. |
| Entradas cruzadas | Alias de `xstreamFactory`: `buysell` (`BuySellEntry`: `portfolio`, `portfolioTransaction`, `account`, `accountTransaction`), `account-transfer` (`AccountTransferEntry`: `accountFrom`, `transactionFrom`, `accountTo`, `transactionTo`) y `portfolio-transfer` (`PortfolioTransferEntry`: `portfolioFrom`, `transactionFrom`, `portfolioTo`, `transactionTo`). Cada pata es una transacción con su propia fecha. Las entregas (`DELIVERY_*`) no tienen entrada cruzada. Las cuentas son `account` y las carteras `portfolio` (con `referenceAccount`); los valores, `security` (`name`, `isin`, `tickerSymbol`, `currencyCode`, `prices`). |
| Coste | `model/CostMethod.java`: Portfolio Performance ofrece **FIFO** y media móvil como método de coste del «valor de compra». La comparación opcional con sus cifras no incluye el coste (solo participaciones, valor de mercado, saldos, TTWROR e IRR); si el mantenedor compara el coste, ha de elegir FIFO. |

**Límite de profundidad.** Como XStream anida en la primera aparición, la profundidad de un fichero
real crece con las cuentas y carteras enlazadas por operaciones (unos 5 niveles por salto). El
límite de 64 (THREAT_MODEL SUB-D4) admite del orden de una docena de saltos encadenados; si un
fichero real lo supera, se avisa con `E_FILE_LIMIT` (`depth`) y se decide subir el límite
(DECISIONS, fase 3).

**Mapeo.**

- Valores → `instrument` (nombre, ISIN, ticker, divisa) y sus precios históricos → `price`
  (`source = 'import'`, con `import_batch_id`). `kind` y `asset_class` no existen en Portfolio
  Performance: la vista previa los pide por instrumento, con `other` por defecto.
- Cuentas de efectivo → `account` con `cash_tracking = 1`. Carteras → `account` de tipo
  `brokerage` con `cash_tracking = 0` y `settlement_account_id` = su cuenta de referencia.
- Compras y ventas (entrada cruzada cartera ↔ cuenta) → un solo `buy`/`sell` en la cartera; si
  los dos lados no reflejan el mismo importe, divisa y fecha, error de fila. Si la
  cuenta de efectivo de la operación no es la de referencia, se rellena `cash_account_id`
  (el movimiento puede cargarse a cualquier cuenta de efectivo, como en Portfolio Performance;
  ver DECISIONS).
- Depósitos → `contribution`; retiradas → `withdrawal`; intereses → `interest`; cargos por
  intereses → `fee`; dividendos → `dividend` (con `tax` y `fee` de sus unidades); comisiones →
  `fee`; impuestos → `tax`; devoluciones de comisiones e impuestos → `fee`/`tax` con importe
  positivo. Los movimientos de efectivo que nombran un valor (dividendos, intereses, comisiones
  e impuestos) van a la cartera que tiene ese valor y cuya cuenta de referencia es la cuenta
  donde se anotan, si es una sola; si no, a la cuenta de efectivo. Importes a cero se omiten
  (recuento `skipped`).
- Transferencias entre cuentas de efectivo → `transfer_out`/`transfer_in` **de efectivo**
  emparejados. Traspasos entre carteras → `transfer_out`/`transfer_in` de valores emparejados.
- Entregas de entrada y salida → `transfer_in`/`transfer_out` sin pareja o `adjustment`, a elegir
  en la vista previa.
- Se ignoran, con recuento en la vista previa: taxonomías, planes de ahorro, listas de
  seguimiento, atributos, marcadores, cuadros de mando y configuración.
- Las entidades y los titulares no existen en ese formato: se asignan en la vista previa
  (`PpMapping`).

**Verificación del importador (fase 3).**

1. El XML de demostración (`pp/demo-portfolio.xml` bajo `--out`) **lo produce el generador de
   `demo/`** de forma determinista (`demo/ppxml.py`), a partir del **mismo libro inventado** que
   el oráculo, con el formato de la versión fijada (70). Portfolio Performance no puede expresar
   todo el libro: no tiene cajas sin efectivo (toda cartera lleva cuenta de referencia), ni
   comisiones cobradas en participaciones, ni traspasos entre fondos distintos que conserven
   coste y fecha, ni entradas sin pareja con coste propio, ni ajustes de participaciones, ni
   desdoblamientos (reescribe el histórico). El generador **proyecta** el libro a lo que sí
   expresa: excluye esas operaciones y las cuentas e instrumentos que solo existen por ellas
   (la cuenta sin caja y sus fondos), aplica cada desdoblamiento a las participaciones y
   cotizaciones anteriores (como hace Portfolio Performance), convierte los saldos iniciales en
   aportaciones y añade un traspaso entre dos carteras (el caso que sí expresa). La proyección es
   de nuevo un libro canónico (`pp/demo-ledger-pp.json`) y el mismo oráculo independiente
   (`demo/reference.py`) calcula sus resultados (`expected/pp_oracle.json`).
2. Criterio obligatorio: importar ese XML da los mismos movimientos, participaciones, costes
   FIFO, saldos y cifras de rentabilidad que `expected/pp_oracle.json` (tolerancias del criterio
   de la fase 1: participaciones exactas, importes ±0,01, TWR e XIRR ±0,0001), y los saldos de
   caja coinciden además con los de `expected/oracle.json`. No hace falta tener Portfolio
   Performance.
3. Verificación opcional (no bloquea): si el mantenedor abre el XML en la versión fijada y anota
   las cifras en `demo/expected/pp_reference.json` (`pp_version`, `xml_sha256` y, por año natural
   y para el periodo completo, valor al cierre, TTWROR e IRR del conjunto; por valor,
   participaciones y valor de mercado al cierre; por cuenta, saldo o valor al cierre), un test
   las compara con las de Caudal con participaciones exactas, importes ±0,01 y TWR e IRR ±0,01
   puntos. Si el fichero no existe, el test se omite con un aviso. El coste («valor de compra»)
   no se compara; Portfolio Performance ofrece FIFO o media móvil (`model/CostMethod.java`).
4. El procedimiento paso a paso queda en `demo/README.md` (agente `apoyo`).

Perfiles: al exportar un perfil (YAML), un detector revisa todas sus cadenas en busca de datos
personales: IBAN, secuencias de 8 o más dígitos seguidos, NIF/NIE, direcciones de correo y los
`display_name` de los titulares de la instalación. Si encuentra algo, muestra qué claves están
afectadas (sin repetir el valor en logs) y exige una confirmación explícita antes de descargar
(THREAT_MODEL PER-I1).

### 6.2 Perfiles de demostración

Los ficheros `demo/profiles/*.yaml` ya declaran `schema: 1` y el agente `apoyo` los ha reescrito
con el esquema v1 (comprobación formal con el validador en la fase 3, criterio 3.13). Tras la
revisión del 2026-12-20, el generador debe añadir, con formatos inventados:

- un perfil `kind: prices` con su fichero (IMPORT_PROFILES § 16, «`prices`»); el CSV de precios
  de formato fijo de la sección 7 se mantiene además como formato nativo, sin perfil;
- en al menos un extracto `cash`, una columna de contraparte mapeada a `counterparty`, y
  conceptos inventados suficientes para ejercitar las reglas de categorización de 5.10 (nómina,
  alquiler, supermercado con una devolución, cargo para comprar un fondo, comisión, intereses y
  un movimiento sin regla);
- un oráculo de ingresos y gastos por mes (`demo/expected/cashflow_monthly.json`) con las reglas
  de ejemplo de `demo/` (13, fase 4b).

### 6.3 Carga inicial

Objetivo: tener el patrimonio y su histórico sin Portfolio Performance y sin teclear precios.
Pasos (la pantalla «Primeros pasos» los guía y marca cuáles están hechos):

1. **Estructura**: entidades, titulares con porcentaje y cuentas.
2. **Histórico de movimientos**: para cada cuenta, importar con su perfil todos los extractos y
   ficheros de operaciones que la entidad permita descargar, del más antiguo al más reciente. La
   deduplicación (IMPORT_PROFILES § 14) permite solapar ficheros.
3. **Posición de apertura** donde el histórico no llegue: se importa un fichero de posiciones
   (`kind: positions`) con fecha f₀ y, desde la pantalla de conciliación de esa instantánea,
   «Usar como posición de apertura» crea, **solo para las cuentas sin movimientos anteriores a
   f₀**, un `adjustment` por línea con fecha f₀, `origin = 'reconciliation'` y descripción «posición
   de apertura»: la posición declarada es la del **cierre de f₀**, así que cada línea
   abre la **diferencia declarado − calculado al cierre de f₀** (si hay movimientos fechados en f₀,
   cuentan; sin ellos, la diferencia es lo declarado), y `report` es `ok` después: unidades con
   `cost_override` = coste declarado prorrateado a la diferencia si el fichero lo trae o, si no,
   valor de mercado declarado (o unidades × precio) prorrateado, con el aviso permanente
   `W_OPENING_COST_ESTIMATED` (`cost_estimated = 1`); y la diferencia de caja como `adjustment` de
   caja. Los movimientos llevan `reconciliation_kind = 'opening'` y la instantánea que los originó.
   Se rechaza con `E_OPENING_EARLIER_MOVEMENTS` si algún movimiento anterior a f₀ toca la cuenta
   (propio, con `cash_account_id` en ella o de una cuenta que liquida en ella) y con
   `E_OPENING_EXISTS` si ya hay una apertura o un ajuste de conciliación con fecha ≤ f₀. Las
   comprobaciones y la escritura van bajo el bloqueo de escritura (el motor abre con
   `BEGIN IMMEDIATE` cada transacción de escritura, la de una sesión abierta con `factory.begin()`;
   las sesiones de lectura usan un `BEGIN` diferido), de modo que dos peticiones simultáneas no duplican la apertura. Son
   flujos externos de entrada, como un saldo inicial (4.3). Los extractos con saldo pueden usar, en su lugar,
   `cash.opening_balance: from_first_row` (solo en una cuenta sin movimientos; si ya los tiene, el
   saldo inicial no se propone y la vista previa avisa con `W_OPENING_SKIPPED`).
4. **Instrumentos y fuentes de precio**: los instrumentos creados en la vista previa (con ISIN o
   ticker) quedan con `pricing = 'auto'`; con algún proveedor activo, Caudal busca su
   identificador en el proveedor principal de su clase (7), el administrador **confirma** cada
   emparejamiento (en una sola pantalla para todos los instrumentos nuevos) y, desde ese momento,
   Caudal **descarga el histórico** desde la fecha del primer movimiento o de la posición de
   apertura (hasta donde llegue el proveedor). Los huecos anteriores se cubren con los
   precios de los ficheros de posiciones, el CSV o el perfil de precios, o el precio implícito de
   los movimientos (`unpriced`, 5.3).
5. **Conciliación**: un fichero de posiciones reciente comprueba que todo cuadra (5.7).
6. Opcional: categorías y reglas de ingresos y gastos, y aplicación en lote al histórico (5.10).

Alternativa: importar el XML de Portfolio Performance (6.1) cubre los pasos 1 (en parte), 2 y 4
(precios históricos) y después se siguen los pasos 4 (fuentes automáticas para el futuro), 5 y 6.

### 6.4 Perfiles de precios

`kind: prices` (IMPORT_PROFILES § 16) importa series de precios de un fichero tabular cualquiera
(por ejemplo, un histórico descargado de la web de una gestora). Las filas resuelven el
instrumento como cualquier perfil, pero **no crean instrumentos**: los no resueltos se asocian a
uno existente en la vista previa o la fila se descarta. Se guardan con `source = 'import'` y
`import_batch_id`, respetan la precedencia de 4.2 y se pueden revertir. Solo un `admin` los
importa; la vista previa marca los saltos de más del 25 % y esos precios se guardan con
`needs_review = 1` (THREAT_MODEL PRE-T5). Un perfil `prices` solo describe columnas del fichero:
no admite proveedor, host, URL, clave ni identificador remoto (PER-T4).

### 6.5 Catálogo comunitario de perfiles

Decisión del mantenedor (D-09, 2026-12-20): **se aceptan en el repositorio perfiles de entidades
reales** aportados por la comunidad. Siguen siendo datos declarativos: ningún perfil contiene
código y el código de la aplicación no tiene lectores específicos de ninguna entidad. **Los
perfiles de los formatos reales del mantenedor no se admiten** (decisión del mantenedor,
2026-12-20): nada derivado de `private/` entra en el repositorio, tampoco por el catálogo.

- **Dónde**: `profiles/community/<país>/<entidad>/<perfil>/`, separado de `demo/profiles/`, que
  sigue siendo **solo de formatos inventados**. `<país>` es ISO 3166-1 alfa-2 en minúsculas;
  `<entidad>` y `<perfil>`, `[a-z0-9_-]{1,40}`. Cada carpeta contiene exactamente:
  `profile.yaml` (esquema vigente, **sin comentarios YAML**), una muestra **inventada** y **solo de
  texto** (`sample.csv`, `sample.html` o `sample.txt`; ≤ 64 KiB y ≤ 50 filas; THREAT_MODEL
  COM-I2), `expected.json` (recuentos por estado y totales por divisa y tipo que produce la
  muestra) y `meta.yaml` (`institution`, `country`, `document` —qué descarga de la entidad
  cubre, texto ≤ 200—, `contributed` —fecha—, `tested_with` —mes y año en que el autor lo probó
  con un fichero real suyo—). Si el formato real es binario (XLS, XLSX), la muestra es un
  fichero de texto con la especificación de las celdas y un script de CI genera el binario en
  tiempo de test, como hace `demo/`; los binarios no entran en el repositorio. Sin datos de
  quien contribuye más allá de lo que muestre Git (DCO con `Signed-off-by`).
- **Cómo se incluyen**: solo por PR, con la plantilla de PR que declara que la muestra es
  inventada. El CI (además de gitleaks, con `permissions: contents: read` y sin
  `pull_request_target`) ejecuta, sobre cada carpeta tocada: validación estricta del perfil y de
  `meta.yaml`; rechazo de comentarios YAML; **detector de datos personales en modo estricto**
  (6.1 ampliado según THREAT_MODEL COM-I1; cualquier hallazgo falla el CI, sin confirmación ni
  excepciones) sobre el texto del perfil, `meta.yaml` y la muestra; todo ISIN de la muestra con
  el prefijo ficticio `QZ` (y dígito de control válido) y ningún IBAN válido; extensiones y
  límites de tamaño; **especificidad de `match`** (COM-S1, ampliada en 1.0.0rc6): al menos 3
  cabeceras no genéricas, o 2 cabeceras distintas con una no genérica, o 4 cabeceras distintas en
  una fila de cabecera fija, o 1 celda ancla no genérica (una lista fija de cabeceras genéricas,
  como «fecha» o «importe», no cuenta como no genérica); ninguna celda de la muestra que una hoja de
  cálculo ejecutaría como fórmula (`E_COM_SAMPLE_FORMULA`) y, en `sample.html`, solo una tabla sencilla (`E_COM_SAMPLE_HTML`); importación de la muestra con 0 errores y resultado igual a `expected.json`; y cruce
  con las muestras de **todos** los demás perfiles comunitarios: falla si el perfil se propone
  para alguna muestra ajena. Revisión humana obligatoria de CODEOWNERS y del agente `seguridad`.
  Los agentes de este proyecto no redactan perfiles comunitarios por su cuenta ni a partir de
  `private/` (COM-I3). Desde 1.0.0rc6 el mantenedor puede aportar los perfiles que usa: los entrega
  él, sin datos personales, y un agente solo prepara la carpeta (nombre, `meta.yaml`, muestra
  inventada y `expected.json`), sin mirar `private/`.
- **Cómo los usa la aplicación**: la imagen incluye el catálogo (solo lectura; THREAT_MODEL
  D-17). La pantalla «Catálogo» lo lista por país y entidad; «Añadir» copia el perfil a
  `import_profile` con `origin = 'community'`, `catalog_ref`, `catalog_sha256` y **`status =
  'unverified'`**: no se propone ni se usa hasta que un administrador lo verifica con su propio
  fichero (17 bis de IMPORT_PROFILES). El perfil se identifica por su SHA-256, y la interfaz
  muestra siempre el origen «comunitario» y la huella. Si una versión posterior de Caudal trae
  otro contenido (otra huella), el perfil instalado **no se sustituye**: se ofrece la versión nueva
  como `unverified`, con el diff de claves (COM-T2).
- **«Preparar para la comunidad»** (desde 1.0.0rc6; THREAT_MODEL COM-P1): un `admin` descarga un zip
  con la carpeta del catálogo generada solo a partir del perfil, con una muestra inventada, y solo si
  pasa el control de CI. Si la estructura no se puede reproducir, o una celda de la muestra sería una
  fórmula, se explica y se prepara a mano. No se envía nada.
- **«Buscar perfiles nuevos»** (desde 1.0.0rc6; THREAT_MODEL COM-D1 a COM-D7): solo cuando un `admin`
  pulsa el botón. Origen fijo en código (`app/community/fetch.py`, `CATALOG_SOURCE`, **por confirmar
  al crear el repositorio público**). Se descarga `index.json` (≤ 256 KiB, ≤ 500 entradas: `ref`,
  SHA-256 y tamaño de `profile.yaml` y `meta.yaml`; lo genera `scripts/build_community_index.py` y el
  control del catálogo falla si no está al día) y, por entrada, esos dos ficheros (≤ 64 KiB y ≤ 4 KiB,
  16 MiB en total), nunca las muestras. Cada entrada se valida dentro de Caudal (SHA-256, cargador y
  esquema, sin comentarios, `match` específico, detector de datos personales en modo estricto, textos
  visibles sin letras que imiten otras, sin proponerse para la muestra de otro `ref` de la imagen,
  nombre que no choque); la que no pasa se cuenta y no se ofrece. Lo aceptado se guarda en
  `/data/catalog-cache/` (sustitución atómica) y se lista junto al catálogo de la imagen: con el mismo
  SHA-256 manda el de la imagen; con otro, se ofrece aparte y añadirlo exige ese SHA-256. Origen
  «Incluido en Caudal» o «Descargado de GitHub». Nada se añade, sustituye ni verifica solo. La caché se
  puede borrar. Un fallo no cambia nada y da un código cerrado.

### 6.6 Detección de traspasos y cargos internos (fase 7, versión 0.1.0.dev2)

Aprobado por el mantenedor el 2026-12-22. Sustituye la parte «sin detector automático» de la
decisión 27 (14). Cubre dos casos que hoy hinchan los ingresos y los gastos y, a veces, el saldo:

- **Traspaso interno**: una transferencia entre dos cuentas propias que los extractos traen como
  un cargo en una y un abono en la otra, clasificados solo por el signo (`withdrawal` y
  `contribution`).
- **Cargo de inversión**: el cargo en una cuenta corriente de una compra (o el abono de una venta)
  que ya está registrada como `buy` (o `sell`) en una cuenta de fondos o de valores.

**Principio: el detector solo propone.** Nada cambia en la base de datos hasta que un
administrador acepta la propuesta (una a una o con «Aceptar todas las propuestas sin ambigüedad»,
que es también una acción explícita). Todo lo aceptado queda en `movement_match` (4.2) y se puede
deshacer. Lo descartado se recuerda y no vuelve a proponerse. No hay ningún criterio propio de
una entidad: solo importes, fechas, divisas, tipos de movimiento y la configuración de las cuentas.

#### 6.6.1 Definiciones

Constantes fijas en código (`app/imports/matching.py`; no son ajustes):

| Constante | Valor | Uso |
| --- | --- | --- |
| `MATCH_MAX_DAYS` | 5 | Ventana de fechas. Es el `max_days` por defecto de IMPORT_PROFILES § 15, el que ya usan los perfiles `cash`. |
| `MATCH_DATE_SLACK` | 7 | Días que se añaden a la búsqueda para que cuente la fecha valor de una pata alejada de su fecha (0.1.0.dev10). En un traspaso se comparan las fechas y las fechas valor de las dos patas (4.2); una propuesta solo toma una entrada con fecha anterior a su salida si una fecha valor las pone en orden. |
| `MATCH_LOOKUP_MAX` | 5 000 | Máximo de movimientos guardados que lee una vista previa **en total** (6.6.3). |
| `MATCH_PAIR_BUDGET` | 200 000 | Máximo de pares que evalúa `find_matches`; si se supera, no propone nada (`W_MATCH_TRUNCATED` / `W_SCAN_TRUNCATED`). Por elemento se guardan como mucho `AMBIGUOUS_SHOWN` + 1 candidatos, los de fecha más cercana. |
| `SCAN_MAX` | 20 000 | Máximo de movimientos que lee la pantalla «Posibles traspasos» (6.6.4). |
| `SCAN_MAX_SPAN_DAYS` | 731 | Tramo máximo de un cálculo de la pantalla; una ventana mayor se recorre en tramos. |
| `SCAN_TOTAL_MAX_DAYS` | 15 × 731 | Ventana máxima de la pantalla (unos 30 años). |
| `AMBIGUOUS_SHOWN` | 5 | Candidatos que se muestran por cada pata ambigua. |

**Pata de efectivo elegible** (ℓ): un movimiento guardado o una fila de la vista previa que cumple
todo esto:

1. tipo `contribution` o `withdrawal`, sin instrumento, importe ≠ 0;
2. su cuenta tiene `cash_tracking = 1`, `settlement_account_id IS NULL` y `archived_at IS NULL`,
   y el movimiento no tiene `cash_account_id` (su bolsa de caja es la caja propia de la cuenta);
3. no tiene categoría **manual** de tipo `income` o `expense` (el usuario ya dijo que es un
   ingreso o un gasto real). Una categoría asignada por regla, o una manual de tipo `internal`, no
   lo impide;
4. si es un movimiento guardado: `transfer_peer_id IS NULL`, `origin <> 'reconciliation'` y no
   está en ninguna fila `applied` de `movement_match`;
5. si es una fila de la vista previa: estado `ok`, **clasificada solo por el signo** (6.6.3) y sin
   otra propuesta o decisión de emparejamiento de traspasos (IMPORT_PROFILES § 15).

**Operación elegible** (o): un movimiento **guardado** de tipo `buy` (importe < 0) o `sell`
(importe > 0), con instrumento, que no está en ninguna fila `applied` de `movement_match`. Su
bolsa de caja P(o) es la de 4.3: la caja de `cash_account_id`; si no, la de
`settlement_account_id` de su cuenta; si no y la cuenta tiene caja propia, la caja propia; si no,
EXTERIOR.

**Relación de traspaso** T(ℓ₁, ℓ₂), simétrica. Con `out` la pata de importe negativo e `in` la de
importe positivo:

- cuentas distintas y misma divisa;
- `in.amount = −out.amount` **exactamente** (a la escala de 4 decimales);
- `0 ≤ in.trade_date − out.trade_date ≤ MATCH_MAX_DAYS` (la entrada nunca es anterior a la
  salida, regla de emparejamiento de 4.2).

**Relación de cargo** C(o, ℓ):

- `ℓ.currency = o.currency` y `ℓ.amount = o.amount` **exactamente** (una compra con un cargo, los
  dos negativos; una venta con un abono, los dos positivos);
- `|ℓ.trade_date − o.trade_date| ≤ MATCH_MAX_DAYS` (el cargo puede ir antes o después de la fecha
  de la operación);
- y una de estas dos situaciones, que fija la **acción**:
  - `ignore`: P(o) es la caja de la cuenta de ℓ. El efecto en caja de la operación ya está en esa
    cuenta; la línea del extracto lo **duplica** y sobra.
  - `link`: P(o) es EXTERIOR, es decir, `o.cash_account_id IS NULL` y la cuenta de o tiene
    `cash_tracking = 0` y `settlement_account_id IS NULL`. El dinero de la operación no estaba
    registrado en ninguna caja; la línea del extracto dice de dónde salió.
  - Si P(o) es la caja de **otra** cuenta, no hay relación (la operación ya dice de dónde sale el
    dinero y no se cambia un hecho registrado).

**Relación de cargo dudosa** C?(o, ℓ) (divisas distintas): si `ℓ.currency ≠ o.currency`, la
relación es **dudosa** cuando se cumplen la ventana de fechas y la acción de arriba y además:

- `ℓ.amount` tiene el mismo signo que `o.amount`;
- con a' = `o.amount` convertido a `ℓ.currency` con el tipo del BCE de `o.trade_date` (regla de
  4.2: último dato d' ≤ `o.trade_date` para las dos divisas, con `o.trade_date − d' ≤ 7` días; si
  no lo hay, no hay relación), `|ℓ.amount − a'| ≤ 2 % × |a'|`.

Solo se considera entre elementos que **no tienen ningún candidato exacto** (T o C): si o o ℓ
tienen alguno, la relación dudosa se ignora para ese par. Una relación dudosa nunca se propone
(6.6.2).

**Por qué importes exactos.** La tolerancia `amount_tolerance_pct` de IMPORT_PROFILES § 15 solo se
aplica a los traspasos **de valores**; los de efectivo ya exigen hoy importes iguales, porque 4.2
exige `amount_out = −amount_in`. En un cargo, absorber o enlazar una línea de importe distinto
dejaría la caja de la cuenta descuadrada frente al saldo del extracto (5.7). Se reutiliza, por
tanto, la tolerancia de las transferencias de efectivo, que es cero, y su ventana de fechas.

**Por qué `link` y no la categoría `internal`** (A2, cuando la compra no tiene caja): con
`link` se fija `o.cash_account_id` = la cuenta de ℓ y la línea se absorbe. Es exactamente para lo
que existe `cash_account_id` (4.2, 4.3) y lo que la decisión 27 ya señalaba como preferible.
Comparado con dejar la línea como `withdrawal` con categoría `internal`:

- con `internal`, el hogar ve dos flujos externos que se compensan en fechas que pueden ser
  distintas (caja → EXTERIOR el día del cargo, EXTERIOR → fondo el día de la compra): entre ambas
  fechas el patrimonio baja y el denominador del TWR del hogar cambia; con `link` la compra es una
  transferencia interna (caja de la cuenta → posición), f = 0 (5.2);
- el saldo de la cuenta y el valor y el TWR de la cuenta de fondos no cambian con ninguna de las
  dos (la compra sigue siendo una entrada de la cuenta de fondos);
- con `link` no hace falta ninguna categoría ni regla, y X (5.10) no lleva ese movimiento.

#### 6.6.2 Candidatos, propuestas y ambigüedad

Sobre un **universo** de patas y operaciones (6.6.3 y 6.6.4 dicen cuál), cada elemento x tiene un
conjunto de candidatos N(x) = { y : T(x, y) o C(x, y) o C(y, x) }, del que se quitan los pares
descartados (`movement_match` con `status = 'dismissed'` y los mismos `kind`, `first_id` y
`second_id`) y los elementos ya usados en una decisión aceptada.

- **Propuesta**: el par {x, y} se propone si y solo si N(x) = {y} y N(y) = {x} (cada uno es el
  único candidato del otro), igual que los traspasos de IMPORT_PROFILES § 15. En un par T, `first`
  es la pata de salida; en un par C, `first` es la operación.
- **Propuesta del mismo día** (2026-12-23): sea Z(x) = { y ∈ N(x) : |Δ días| = 0, relación no
  dudosa }. En una componente conexa del grafo de candidatos donde cada elemento x tiene Z(x) = {y}
  con Z(y) = {x}, cada uno de esos pares se propone aunque N tenga varios elementos (por ejemplo,
  dos compras iguales de un fondo en días seguidos, cada una con su cargo del mismo día). Si un solo
  elemento de la componente se queda sin su par del mismo día, toda la componente sigue ambigua.
- **Ambigua**: si N(x) tiene más de un elemento (o x está en el N de otro elemento que tiene
  varios), x no recibe propuesta. Se lista como ambigua con sus candidatos (como mucho
  `AMBIGUOUS_SHOWN`, ordenados por |Δ días| y después por id o por fila; en la pantalla, agrupados
  por pata, `leg`, y con las participaciones de la operación), y el administrador puede
  **elegir** uno: se valida solo la relación (T o C), no la unicidad. Una pata que puede ser a la
  vez traspaso y cargo es siempre ambigua.
- Tras cada decisión (aceptar, descartar, revocar) los conjuntos se recalculan: descartar un
  candidato puede dejar al otro como único y convertirlo en propuesta.
- Cada elemento entra como mucho en una decisión aceptada.
- **Relación dudosa** (C? de 6.6.1, divisas distintas): **nunca** es una propuesta, aunque sea el
  único candidato de los dos. Se lista en `ambiguous`, bajo su línea ℓ, con la marca «Dudosa:
  divisa distinta» y la diferencia en %, y el administrador tiene que **elegirla** expresamente; no
  entra en «Aceptar todas las propuestas sin ambigüedad».

#### 6.6.3 En la importación (A1 y A2)

**Filas consideradas.** Solo las de perfiles `kind: cash` cuya clasificación sale **del signo**:
`types.otherwise: by_sign` o un perfil `cash` sin `types` (IMPORT_PROFILES § 12). El intérprete marca
esas filas (`ParsedCashLine.by_sign = True`, 8.2); una fila clasificada por una regla explícita de
`types` (aunque dé `contribution` o `withdrawal`) **no** se considera: el perfil ya dice qué es. Los
perfiles `transactions` no participan (sus traspasos se emparejan como hasta ahora, § 15). No cambia
el esquema de perfiles.

**Lotes de operaciones (0.1.0.dev12).** En un lote `transactions`, las compras y ventas «ok» del
fichero (con instrumento e importe distinto de cero) son operaciones de C (6.6.1) cuyo bolsillo sale
de su cuenta (liquidación, caja propia o EXTERIOR enlazable). El universo son las patas guardadas
elegibles con el importe de alguna operación (o su importe convertido), en la ventana de
`MATCH_MAX_DAYS + MATCH_DATE_SLACK`, y las operaciones guardadas con el importe de esas patas, para que
una duda siga siendo duda. Solo cargos: `charge:r<hoja>.<fila>:m<id>`. Aceptar no cambia ninguna fila
del fichero; al confirmar, la pareja se aplica sobre la operación ya escrita (la línea guardada se
absorbe como en 6.6.4) y deshacer el lote (6.6.5) vuelve a insertar la línea absorbida.

**Momento.** Paso 6c del flujo de 6, después de la deduplicación (6) y de la categorización (6b),
porque la condición 3 de 6.6.1 depende de la categoría de la fila (también la cambiada a mano en la
vista previa). Se recalcula en cada `resolve`.

**Universo.** Las filas consideradas del propio fichero (pares fila–fila, también entre cuentas
distintas del mismo fichero) más los movimientos **guardados** elegibles que cumplen:

- patas: importe ∈ {a, −a : a importe de alguna fila considerada}, y
- operaciones: importe ∈ {a : a importe de alguna fila considerada},

con `trade_date` en [fecha mínima de las filas − 2 × `MATCH_MAX_DAYS`, fecha máxima + 2 ×
`MATCH_MAX_DAYS`] (el doble, para ver también los candidatos de los candidatos y no dar por única
una pareja que no lo es). La consulta compara el texto canónico del importe (4.1), en tandas de
≤ 500 valores, y lee como mucho `MATCH_LOOKUP_MAX` filas entre todas las consultas. **Si se llega al
máximo**, la vista previa no hace **ninguna** propuesta de 6.6 (ni ambiguas), muestra el aviso
`W_MATCH_TRUNCATED` y remite a la pantalla «Posibles traspasos» con una ventana menor. Al menos un
lado de cada par es una fila del fichero; los pares entre dos movimientos guardados solo se
proponen en la pantalla (6.6.4), pero sí cuentan para decidir si algo es ambiguo.

**Vista previa.** Sección «Traspasos y cargos internos» (10) con las propuestas, las ambiguas y sus
candidatos, y para cada par: las dos patas (fecha, cuenta, importe, divisa, descripción, tipo
actual → tipo resultante y categoría actual) y, en un cargo, la operación (fecha, cuenta,
instrumento, tipo, importe) y la acción en texto fijo: `ignore` = «Ignorar esta línea: ya la
registra la operación»; `link` = «Ignorar esta línea y cargar la operación en esta cuenta». Las
decisiones son `accept`, `dismiss` y `revoke` (deshacer una aceptación o un descarte antes de
confirmar), y «Aceptar todas las propuestas sin ambigüedad» (una sola petición, ≤ 500 pares). Una
propuesta sin decisión **no cambia nada** al confirmar.

**Confirmación.** En la misma transacción que el resto del lote:

1. se revalida cada par aceptado contra la base de datos (las patas y operaciones guardadas siguen
   elegibles y con los mismos importe, fecha, cuenta, divisa, tipo y categoría que en la vista
   previa); si alguno ya no lo es, la confirmación se rechaza con `E_MATCH_STALE` (409), no se
   escribe nada y la vista previa se recalcula;
2. traspaso: las filas del fichero se escriben ya como `transfer_out`/`transfer_in`, sin
   categoría; una pata guardada se **modifica** (tipo, categoría a NULL y `transfer_peer_id`); el
   par queda emparejado con las reglas de 4.2;
3. cargo: la fila **no se escribe** (estado `ignored`, motivo `match`; sigue contando en
   `balance_check`, IMPORT_PROFILES § 16, porque mueve el saldo del extracto); con `link`, además,
   `o.cash_account_id` = la cuenta de la fila;
4. por cada par aceptado, una fila `movement_match` `applied` con `import_batch_id` = el lote y
   `original` (6.6.5); por cada par descartado cuyos dos lados existen como movimientos tras
   confirmar, una fila `dismissed` (los descartes de pares con una fila absorbida no se guardan);
5. invalidación de la caché desde la fecha más antigua de los movimientos tocados, en sus cuentas
   y en la cuenta de la caja nueva (4.2); `ImportResult` cuenta `matches_applied` y
   `matches_dismissed`.

La **conciliación anticipada** (5.7) de la vista previa se calcula con las decisiones aceptadas ya
aplicadas: en un cargo, la caja calculada lleva el efecto de la operación (que ya estaba con
`ignore` y se añade con `link`) en lugar de la línea, así que el último saldo cuadra igual, salvo que el extracto termine
entre la fecha de la línea y la de la operación (6.6.6).

**Lápidas.** Una fila cuyo `(cuenta, dedupe_key)` coincide con `(absorbed_account_id,
absorbed_dedupe_key)` de un `charge` aplicado se marca `duplicate`: reimportar el mismo extracto no
vuelve a meter la línea absorbida.

#### 6.6.4 Pantalla «Posibles traspasos» (A3)

Busca lo mismo entre movimientos **ya guardados** (por ejemplo, extractos importados antes de la
fase 7, o un fichero de operaciones importado después del extracto de la cuenta corriente).

- **Ventana**: parámetros `from` y `to` (fechas; por defecto `to` = hoy y `from` = hoy − 365 días;
  `from ≤ to` y `to − from ≤ SCAN_TOTAL_MAX_DAYS`, si no, 400 `E_SCAN_RANGE` en JSON y, en la
  página, un aviso junto a las fechas que conserva el formulario). Un par se lista si la fecha de su
  `first` está en [from, to]; los candidatos se buscan en [from − 2 × `MATCH_MAX_DAYS`,
  to + 2 × `MATCH_MAX_DAYS`]. Antes del movimiento más antiguo no se lee nada. Una ventana de más de
  `SCAN_MAX_SPAN_DAYS` se calcula en tramos de ese tamaño, del más reciente al más antiguo, cada uno
  con sus márgenes: un par entre dos tramos lo encuentra el tramo de su `first`; cada tramo cuenta
  para `SCAN_MAX` por separado. Como cada tramo resuelve sus conflictos por su cuenta, un movimiento
  junto a la frontera puede salir en dos propuestas; aplicar una deja la otra `E_MATCH_STALE`.
- **Propuestas anteriores** (`older`, en Propuestas y Ambiguas): desde el movimiento más antiguo
  (como mucho `SCAN_TOTAL_MAX_DAYS`) hasta el día antes de `from`, el número de propuestas y
  ambiguas sin decidir, con un enlace a esa ventana (`count` nulo si ese tramo pasa de `SCAN_MAX`).
  Así no quedan cargos contados dos veces detrás del año por defecto.
- **Universo**: todas las patas y operaciones elegibles **guardadas** de esa ventana ampliada (para
  las patas guardadas no se exige la clasificación por signo, que no se guarda; la condición 3 de
  6.6.1 sí). Si son más de `SCAN_MAX`, no se calcula nada y se muestra `W_SCAN_TRUNCATED` con la
  invitación a reducir la ventana.
- **Cálculo** en memoria, sin tabla de candidatos: se agrupan por (divisa, |importe|) y se aplica
  6.6.2. Objetivo: < 2 s con 10 000 movimientos en la ventana en el equipo de referencia (12).
- **Secciones** (parámetro `section`): `proposals` (propuestas), `ambiguous` (patas con varios
  candidatos), `applied` (correspondencias aplicadas, de importación o de esta pantalla, por
  `created_at` descendente) y `dismissed` (descartadas). Filtro `kind` = `all` | `transfer` |
  `charge`. Paginación de 50 (parámetro `page`), por fecha del `first` descendente y después por
  `first_id` descendente; `applied` y `dismissed` se paginan en SQL.
- **Acciones** (solo `admin`, `POST` con CSRF): aplicar un par (`kind`, `first_id`, `second_id` y
  la acción que vio el usuario en un cargo; si la acción calculada en el servidor es otra, 409
  `E_MATCH_STALE`); descartar un par; deshacer una correspondencia aplicada; volver a proponer una
  descartada (borra la fila `dismissed`). Cada acción es una transacción `BEGIN IMMEDIATE` que
  revalida la elegibilidad y la relación (`E_MATCH_NOT_ELIGIBLE`, 409, si ya no se cumple).
- Aplicar un cargo sobre una línea **guardada** ℓ: ℓ se **borra** y se guarda entera en
  `original.absorbed` (6.6.5), con `absorbed_account_id`, `absorbed_dedupe_key` y
  `absorbed_batch_id` = `ℓ.import_batch_id`; con `link`, además, `o.cash_account_id` = la cuenta
  de ℓ. Con `ignore` el saldo de la cuenta **cambia**: desaparece un cargo que estaba contado dos
  veces (es la corrección buscada; la pantalla lo dice antes de aplicar).
- `viewer` ve todas las secciones sin botones; `guest` recibe el 403 genérico (también en
  fragmentos HTMX).

#### 6.6.4 bis Decisiones en bloque (0.1.0.dev9)

- `POST /transfers/candidates/apply-many` (administrador), cuerpo `{from, to, kind, all_safe,
  keys[], groups[], ack}`: con `all_safe`, acepta **todas las propuestas no dudosas** de la ventana
  (pares y grupos de valores; nunca las ambiguas ni las dudosas); sin él, las **marcadas** (`keys`
  de pares y `groups` de grupos, en su forma de texto de 8.2), y si alguna es dudosa hace falta
  `ack` (`E_GROUP_NEEDS_ACK`). Las propuestas se calculan otra vez en el servidor con la misma
  ventana: una marcada que ya no se propone se **salta** y se cuenta (`skipped`); la acción de un
  cargo es la calculada. Todo en **una transacción**: si una falla, no se aplica ninguna. Como
  mucho `BULK_MAX` = 500 por llamada (`E_RANGE`); ventana truncada → `E_SCAN_TRUNCATED`. Responde
  `{applied, skipped}` y registra `match.apply_many` con los dos números. Cada correspondencia queda
  en **Aplicadas** como si se hubiera aplicado sola, con su auditoría propia.
- `POST /transfers/matches/undo-many` (administrador), `{ids[]}` (1 a 500): comprueba antes que
  todas existen y están aplicadas (si no, `E_MATCH_NOT_FOUND` y no deshace ninguna) y después
  deshace cada una como `undo`, una tras otra.
- En la pantalla: en **Propuestas**, «Aplicar todas las propuestas seguras de esta ventana» (con
  confirmación) y una casilla por propuesta con «Aplicar las marcadas» y «He comprobado las dudosas
  que he marcado»; en **Aplicadas**, casillas y «Deshacer los marcados».
- **Al confirmar una importación**, la página del lote carga `GET /transfers/candidates/pending`
  (lector; `{from, to}` = fechas de los movimientos del lote ± 2 × `MATCH_MAX_DAYS`, sin pasar de
  hoy; como mucho `PENDING_MAX_DAYS` = 1096 días, los más recientes; más largo → `E_SCAN_RANGE`) con cuántas propuestas siguen sin decidir alrededor de esas fechas —seguras,
  dudosas y patas ambiguas—, **también entre movimientos que ya estaban guardados** (la vista previa
  solo ve los pares con una fila del fichero), y el botón de aceptar las seguras de esa ventana.
  Se calcula después de confirmar, no en la vista previa: aceptar antes pares guardados podría dejar
  obsoleta una propuesta ya aceptada en la vista previa.

#### 6.6.5 Aplicar, deshacer, revertir y proteger

**`original`** (`MatchOriginal`, JSON validado, `extra="forbid"`):

```text
legs:            lista de 0 o 2 elementos {id, type, category_id, category_source, category_rule_id}
                 (transfer: los valores de cada pata antes de convertirla; en una fila del fichero,
                 los que habría tenido sin la conversión; `id` = el del movimiento escrito)
cash_account_id: valor anterior de `first.cash_account_id` (charge con link; siempre null hoy)
absorbed:        null o la línea absorbida con todas las columnas de `movement` de una línea sin
                 instrumento (lista cerrada: id, account_id, type, trade_date, value_date, seq,
                 amount, currency, amount_base, fee, tax, description, counterparty, category_id,
                 category_source, category_rule_id, external_id, dedupe_key, import_batch_id,
                 origin); `id` null si era una fila del fichero
restated:        null o {amount, currency, fee, tax}: valores anteriores de la operación `first`
                 cuando se aplicó un cargo **dudoso** (divisas distintas, 6.6.1)
```

**Aplicar un cargo dudoso** (C?, elegido a mano): además de lo de un cargo normal, la operación
`first` se **reexpresa** en la divisa de la línea: su `amount`, `currency`, `fee` y `tax` pasan a
ser los de la línea ℓ, y los valores anteriores quedan en `original.restated`. Así la caja de la
cuenta de ℓ cuadra con el extracto (5.7). Las unidades, el instrumento y la fecha no cambian.

**Deshacer** (`undo`, desde la pantalla; también lo usa la reversión de lotes):

- `transfer`: se quita el emparejamiento de las dos patas y cada una recupera `type`,
  `category_id`, `category_source` y `category_rule_id` de `original.legs`. Si la categoría o la
  regla ya no existen, se restauran a NULL (y `category_source` a NULL si no hay categoría).
- `charge`: `first.cash_account_id` vuelve a `original.cash_account_id`; si `absorbed` no es null,
  la línea se vuelve a insertar con todas sus columnas y **el mismo id** si lo tenía (`movement`
  es `AUTOINCREMENT`, así que el id no se ha reutilizado; precedente: el saldo inicial movido); si
  era una fila del fichero, con un id nuevo y el `import_batch_id` del lote, de modo que revertir
  ese lote la borra. Si la inserción choca con `ux_movement_dedupe`, `E_MATCH_STALE`. Si
  `original.restated` no es null, `first` recupera exactamente esos `amount`, `currency`, `fee` y
  `tax`.
- La fila `applied` se borra y, desde la pantalla, se crea una fila `dismissed` con el mismo par
  (para que no vuelva a proponerse de inmediato; «Volver a proponer» la quita).
- Propiedad que se prueba: aplicar y deshacer deja `movement` igual columna a columna (salvo
  `updated_at`) que antes de aplicar.

**Revertir un lote X** (`Importer.rollback`), además de lo de 6:

1. Se rechaza con `E_BATCH_HAS_MATCHES` (409) si hay alguna fila `applied` **no creada por X**
   cuyo `first_id` o `second_id` es un movimiento de X, o cuyo `absorbed_batch_id` es X. El
   administrador la deshace antes desde la pantalla (mismo patrón que
   `E_BATCH_HAS_RECONCILIATION`).
2. Cada fila `applied` con `import_batch_id` = X se deshace solo en lo que no es de X: las patas
   guardadas de otros lotes recuperan exactamente su tipo, categoría y `transfer_peer_id` NULL; la
   operación de un `link` recupera `cash_account_id`. Las líneas absorbidas que venían del fichero
   de X no se reinsertan. Esas filas se borran, sin crear descartes.
3. Se borran los movimientos de X (los descartes que apuntan a ellos caen por `ON DELETE CASCADE`)
   y las filas `dismissed` con `import_batch_id` = X.
4. La auditoría de `import.rollback` añade el recuento `matches_undone`.

**Protección.** Mientras un movimiento esté en una fila `applied`:
`ManualMovements.delete`, `ManualMovements.unpair` (y `POST /transfers/{id}/unpair`) y los
cambios de `account_id`, `type`, `trade_date`, `amount`, `currency`, `cash_account_id` o
`transfer_peer_id` en `ManualMovements.update` se rechazan con `E_MOVEMENT_HAS_MATCH` (409, el
mensaje remite a «Posibles traspasos → Aplicadas»). Se pueden editar los demás campos. La lista de
movimientos marca esos movimientos con la etiqueta «vinculado».

**Auditoría y registros.** Acciones nuevas de la lista cerrada: `match.apply`, `match.undo`,
`match.dismiss` y `match.restore`, con `object_type = 'movement_match'` y `detail` =
`{"kind", "action", "movement_ids", "origin": "import" | "screen", "batch_id"}`: solo ids,
enumeraciones y recuentos, **nunca importes, descripciones, contrapartes ni categorías**. Los
cambios de `movement` y `movement_match` dejan además sus filas automáticas por tabla. Los logs,
igual (THREAT_MODEL LCE-I1).

#### 6.6.6 Efecto en ingresos, gastos y patrimonio (5.10)

- Traspaso aceptado: las dos patas dejan de ser categorizables. Si las dos cuentas tienen
  `track_cashflow = 1` y las dos patas caen en el mismo mes, `income_m` y `expense_m` bajan los
  dos en |a| y `savings_m` no cambia, pero sí la tasa de ahorro (si caen en meses distintos, el
  ahorro de cada mes cambia en ±|a|). Los flujos externos del hogar pierden −|a| el día de la salida y +|a|
  el de la entrada; el importe pasa a estar en tránsito (5.2), así que el patrimonio del hogar solo
  cambia entre la salida y la víspera de la entrada (sube en |a|, que es lo correcto: antes el
  dinero «salía» del hogar unos días).
- Cargo `link`: la línea desaparece y la operación deja de ser un flujo externo del hogar. El
  efecto en la caja de la cuenta pasa de la fecha de la línea a la fecha de la operación: el saldo
  de la cuenta y el patrimonio del hogar solo cambian entre esas dos fechas (la más temprana
  incluida, la más tardía no). Si el extracto termina justo en ese intervalo, la comparación del
  último saldo (5.7) muestra esa diferencia temporal, que desaparece con el siguiente extracto.
- Cargo `ignore`: la línea desaparece; el saldo de la cuenta deja de contar el cargo dos veces:
  sube en |a| desde la fecha de la línea (el efecto de la operación, en su fecha, ya estaba).

**Ejemplo (a mano), sobre el ejemplo de 5.10** (mes 2025-03, C y A con `track_cashflow = 1`, F
sin caja):

1. Traspaso. Se añaden al mes un `withdrawal` en C de −1 000,00 y un `contribution` en A de
   +1 000,00 sin categoría. Antes de aceptar: `income_m` = 2 501,20 + 1 000,00 = **3 501,20**;
   `expense_m` = 1 255,00 + 1 000,00 = **2 255,00**; `savings_m` = **1 246,20**; tasa =
   1 246,20 / 3 501,20 = 0,355935… → **35,59 %**. Tras aceptar el traspaso: 2 501,20, 1 255,00,
   1 246,20 y **49,82 %** (las cifras de 5.10). `ΔV`, `gain` y X no cambian.
2. Cargo `link`. Supóngase que el movimiento 5 de 5.10 («TRANSFER TO FUND», −300,00) **no**
   tiene categoría. Antes de aceptar: `expense_m` = 1 255,00 + 300,00 = **1 555,00**; `savings_m`
   = 2 501,20 − 1 555,00 = **946,20**; `S_flows` = 1 250,00 − 300,00 = 950,00; flujos externos del
   hogar = 1 250,00 (el −300,00 de C y el +300,00 de la compra 6 de F); X = 1 250,00 − 950,00 =
   **300,00**; R = 353,80; comprobación 946,20 + 353,80 + 300,00 = 1 600,00 = ΔV. Tras aceptar
   `link` (la compra 6 pasa a tener `cash_account_id` = C y la línea 5 desaparece): flujos
   externos = 2 500,00 + 20,50 − 800,00 − 320,50 − 150,00 = 1 250,00; `expense_m` = **1 255,00**;
   `savings_m` = **1 246,20**; X = 1 250,00 − 1 250,00 = **0,00**; R = 353,80; 1 246,20 + 353,80
   + 0,00 = 1 600,00. El saldo de C a fin de mes es el mismo (−300,00 de la compra en lugar de
   −300,00 de la línea).

#### 6.6.7 Ejemplo de detección (a mano, para los tests)

Divisa EUR en todo. Cuentas inventadas: C (`current`, caja propia), A (`savings`, caja propia), F
(`fund_account`, `cash_tracking = 0`, sin liquidación) y S (`brokerage`, `cash_tracking = 0`,
`settlement_account_id` = C).

Movimientos guardados:

| Id | Cuenta | Tipo | Fecha | Importe | Nota |
| --- | --- | --- | --- | --- | --- |
| m1 | A | `contribution` | 2025-03-04 | +1 000,00 | sin categoría |
| m2 | A | `contribution` | 2025-03-12 | +250,00 | |
| m3 | A | `contribution` | 2025-03-14 | +250,00 | |
| m4 | A | `withdrawal` | 2025-03-21 | −80,00 | |
| m5 | A | `contribution` | 2025-03-25 | +100,00 | |
| m6 | A | `contribution` | 2025-04-04 | +500,00 | |
| m7 | A | `contribution` | 2025-03-29 | +40,00 | categoría **manual** `income.refunds` |
| m8 | F | `buy` | 2025-03-07 | −300,00 | P = EXTERIOR |
| m9 | S | `buy` | 2025-03-12 | −500,00 | P = caja de C (liquidación) |
| m10 | F | `buy` | 2025-03-18 | −700,00 | P = EXTERIOR |
| m12 | A | `contribution` | 2025-03-19 | +700,00 | |

Extracto de C con `otherwise: by_sign` (filas sin categoría):

| Fila | Fecha | Importe | Resultado esperado | Cálculo |
| --- | --- | --- | --- | --- |
| r1 | 2025-03-03 | −1 000,00 | **propuesta** `transfer` (first = r1, second = m1) | m1 − r1 = 1 día; único candidato en los dos sentidos |
| r2 | 2025-03-10 | −250,00 | **ambigua**, candidatos [m2, m3] | 2 y 4 días; dos candidatos. Si se descarta (r2, m3), pasa a propuesta (r2, m2) |
| r3 | 2025-03-20 | +80,00 | nada | salida = m4 (03-21), entrada = r3 (03-20): −1 día < 0 |
| r4 | 2025-03-25 | −99,99 | nada | 99,99 ≠ 100,00 (importe exacto) |
| r5 | 2025-03-28 | −500,00 | nada | m6: 7 días > 5; m9: P = C, pero \|Δ\| = 16 días > 5 |
| r6 | 2025-03-29 | −40,00 | nada | m7 tiene categoría manual de ingreso: no es elegible |
| r7 | 2025-03-05 | −300,00 | **propuesta** `charge` `link` (first = m8, second = r7) | \|Δ\| = 2 días; F sin caja ni liquidación |
| r8 | 2025-03-12 | −500,00 | **propuesta** `charge` `ignore` (first = m9, second = r8) | 0 días; P(m9) = caja de C, la cuenta de r8. m6 queda a 23 días |
| r9 | 2025-03-17 | −700,00 | **ambigua**, candidatos [m10 (`charge` `link`), m12 (`transfer`)] | 1 y 2 días; traspaso y cargo a la vez |

Al aceptar r1, r7 y r8 y confirmar: se escriben r1 (`transfer_out`, −1 000,00, emparejado con m1),
r2 a r6 y r9 como `withdrawal`/`contribution`; m1 pasa a `transfer_in` sin categoría; r7 y r8 no se
escriben (`ignored`, motivo `match`); m8 pasa a `cash_account_id` = C; hay 3 filas `applied`. El
`balance_check` del extracto pasa (r7 y r8 cuentan). Al cierre del 2025-03-29, la caja de C lleva
−300,00 de m8 (por `link`) y −500,00 de m9 (por la liquidación) en lugar de r7 y r8: −800,00,
igual que el extracto. Si se hubieran importado r7 y r8 sin aceptar nada, llevaría −300,00 (r7)
− 500,00 (r8) − 500,00 (m9) = −1 300,00, es decir, 500,00 por debajo del extracto (el cargo de m9
contado dos veces). Revertir el lote: m1 vuelve a `contribution` sin categoría
ni pareja, m8 a `cash_account_id` NULL, y no queda ninguna fila en `movement_match`. Reimportar el
extracto con r7 y r8 aceptados marca r1 a r9 como `duplicate` (r7 y r8 por lápida).

**Variante de traspaso con cuenta de entrada posterior** (pantalla): si el extracto de C se
importa sin aceptar nada, la pantalla «Posibles traspasos» con la ventana [2025-03-01, 2025-03-31]
lista las mismas tres propuestas (ahora entre movimientos guardados) y las mismas dos ambiguas.

#### 6.6.8 Fuera de alcance (abierto)

- Traspasos con comisión cobrada en la misma línea (importes distintos) o n:m (un cargo por dos
  compras), y **traspasos de efectivo** en divisas distintas: no se detectan; se siguen resolviendo
  a mano o con la categoría `internal`. Los **cargos** en otra divisa sí se detectan, como
  relación dudosa (6.6.1, 6.6.2, 6.6.5).
- Dividendos o intereses abonados en la cuenta corriente y registrados también como `dividend`
  en la cuenta de valores: no se detectan en esta versión.
- En la importación solo participan los extractos de cuenta (`cash`) con filas por signo; un
  fichero de operaciones importado después del extracto se revisa en la pantalla.
- Las constantes de 6.6.1 no son configurables; si el uso muestra que hace falta otra ventana, se
  propondrá un ajuste acotado.

#### 6.6.9 Posibles duplicados (1.0.2)

La huella de una fila incluye su texto, así que el mismo movimiento escrito de otra forma por el banco no es un duplicado
exacto. En `transactions` y `cash`, una fila `ok` y un movimiento importado forman una pareja si coinciden cuenta, fecha,
fecha valor, importe (cuatro decimales), divisa, instrumento y participaciones, y sus textos son distintos pero tienen las mismas letras y
cifras en el mismo orden, sin contar mayúsculas (los acentos sí cuentan). No la forman si los dos llevan `external_id` y es
distinto. También se compara con las líneas que conserva una correspondencia aplicada (6.6.5).

- **Uno a uno.** Un movimiento que ya es otra fila del fichero, exacta, no se empareja: dos filas de un extracto son dos
  movimientos para el banco. Si una fila no es ese movimiento (`distinct`), se pregunta por otra fila del fichero sin pareja.
- **Decide el usuario**, sin nada preseleccionado: `same_rows` (la fila pasa a `duplicate`), `distinct_rows` (sigue `ok`) o
  `reset_rows`, con claves `<huella de la fila>:<huella del movimiento>` (≤ 500 por petición). Una pareja que la vista
  previa no muestra es 409 `E_PREVIEW_STALE`. Cada pareja sin decidir da `W_POSSIBLE_DUPLICATE` e impide confirmar
  (`E_BATCH_NOT_READY`). Lo que decide el usuario no cuenta para `W_DEDUPE_HIGH`.
- **Memoria.** Al confirmar, cada «es el mismo» deja una fila en `import_same_row`. En otra importación esa huella es
  `duplicate` sin preguntar, solo mientras exista el movimiento al que remite y ninguna otra fila del fichero lo sea; si
  no, la fila es nueva o se vuelve a preguntar. «Son distintos» no necesita memoria: el movimiento tiene su propia huella.
  La vista previa lista esas filas (`remembered`) y admite `distinct_rows`: la fila se importa y la memoria se borra al
  confirmar. Lo respondido en una vista previa manda sobre lo recordado, aunque se haya recordado después en otra.
- **Límites** (SUB-D6). Coste lineal: cada movimiento sale una vez de su casilla. Se leen como mucho 200 000 movimientos y
  20 000 que coincidan en todo menos en el texto; por encima no se busca y sale `W_POSSIBLE_TRUNCATED`. La página recibe
  hasta 200 parejas sin decidir, 200 decididas y 200 recordadas.

### 6.7 Edición del fichero en la vista previa (fase 8b, versión 0.1.0.dev4)

Diseño aprobado por el mantenedor el 2026-12-22 (`docs/design/phase-8.md`, «Edición del fichero
al importar»). La vista previa de un lote de **perfil** tiene una pestaña «Fichero» con las filas
tal como las leyó el lector, antes de aplicar el perfil, editables como una hoja de cálculo
sencilla. Al aplicar los cambios, Caudal repite la extracción y la interpretación del perfil
(pasos 3 a 7 de 6) sobre la rejilla editada y dice, por fila, qué errores se han corregido, cuáles
siguen y cuáles son nuevos. **El fichero original no se modifica ni se guarda nunca**: lo que se
edita es la copia de las celdas leídas que el borrador guarda hasta confirmar, descartar o caducar.

Ámbito: lotes con `source = 'profile'` de los cuatro `kind`, en `status = 'preview'`, sin
`trial` (la prueba de verificación de un perfil se hace sobre el fichero tal cual: 409
`E_GRID_NOT_EDITABLE`). No se editan los lotes de Portfolio Performance ni del CSV de precios.
Nivel A en todo.

#### 6.7.1 Rejilla, identidad de fila y registro

**Rejilla.** Al crear la vista previa (paso 2 de 6), además de lo de siempre, el servicio guarda en
`import_grid_row` cada fila de cada hoja del `Workbook` que devolvió el lector (solo las hojas que
selecciona el perfil, porque el lector ya las filtra), si la rejilla cabe en los límites de 6.7.2;
si no cabe, no se guarda nada, `grid_status = 'unavailable'` y la vista previa muestra
`W_GRID_UNAVAILABLE` (la importación sigue igual, sin pestaña editable).

**Formato de las celdas** (`orig_cells` y `cells`): array JSON de como mucho 200 elementos, sin
nulos al final. Cada elemento es `null` (celda vacía), una cadena (celda de texto) o un par
`[etiqueta, texto]` para las celdas nativas de XLS/XLSX: `["n", "-61.2"]` (número, el `Decimal`
con `format(x, "f")`), `["d", "2025-01-07"]` (fecha), `["t", "2025-01-07T10:30:00"]` (fecha y
hora) y `["b", "true"]` (booleano). Se reconstruye el `CellValue` exacto (8.2): nunca pasa por
`float`. La rejilla muestra cada celda con `cell_text` (el número sin exponente, la fecha en ISO).

**Identidad de fila (`row_key`).** Cada fila tiene una clave estable dentro de su hoja: las filas
del fichero, su número de fila (base 1); las insertadas, `max(row_key de la hoja) + 1` en el
momento de insertarlas, sin reutilizarse nunca (tampoco tras eliminar). El **orden** es otra
columna, `position` (enteros con huecos; inicial `row_key × 1024`; al insertar n filas entre dos
posiciones consecutivas p < q —contando también las filas eliminadas, que conservan la suya— se
usan `p + k × ⌊(q − p)/(n + 1)⌋`, k = 1…n; al final de la hoja, `p + k × 1024`; si el hueco no
alcanza, se renumeran todas las filas de la hoja, eliminadas incluidas, a `rango × 1024` en la
misma petición). Desde la 0.1.0.dev4:

- `SourceRef.row` es el `row_key` (en un lote sin ediciones coincide con el número de fila de
  hoy, así que nada cambia para los lotes sin editar).
- `Sheet` lleva `row_keys` opcionales (8.2): el extractor recorre las filas en orden de
  `position` y pone en cada `SourceRef` la clave de la fila, no su índice.
- Los localizadores del perfil (`header`, `metadata.cell`, `skip_footer_rows`, `end`…) trabajan
  sobre el orden actual, como si el fichero se hubiera editado en una hoja de cálculo: eliminar
  una fila por encima de una celda `B3` hace que `B3` sea la fila siguiente.
- Las decisiones de la vista previa que se guardan por `SourceRef` (categoría manual, parejas de
  traspaso aceptadas, decisiones de 6.6.3) siguen ligadas a su fila aunque se inserten o eliminen
  otras. Una decisión cuya fila se elimina, o cuyo resultado interpretado cambia (otro `status` o
  `payload` en `import_row`) en una petición, se descarta y la respuesta la cuenta
  (`decisions_dropped`, aviso `W_DECISION_DROPPED`); los alias de cuenta e instrumento (por
  texto) se conservan.
- La pantalla muestra el número de fila del fichero en las filas leídas y «nueva k» (k = orden de
  inserción dentro de la hoja) en las insertadas.

**Tipo de una celda editada.** Lo que escribe el usuario es texto. Para no cambiar el significado
de las celdas nativas, un texto se guarda con el tipo nativo T (número, fecha o booleano) si y
solo si (1) es la **forma canónica** de T (número: `^-?[0-9]{1,18}(\.[0-9]{1,12})?$`; fecha:
`AAAA-MM-DD` válida; booleano: `true` o `false`) y (2) la **celda de referencia** es de tipo T. La
celda de referencia es la celda original de la fila del fichero si no estaba vacía; si no (celda
vacía o fila insertada), la celda de la misma columna en la fila visible inmediatamente anterior
(en el estado de ese momento, aplicando las operaciones en orden). Una fecha y hora original
(`t`) se compara como fecha: un texto canónico de fecha la convierte en `d`. Cualquier otro texto
queda como texto y lo interpreta el perfil con sus `formats` (IMPORT_PROFILES 10), igual que una
celda de texto del fichero. En CSV y HTML todas las celdas son texto y esta regla nunca aplica.

**Registro y su huella.** El *registro* de una fila de datos es el `RawRecord` que produce el
extractor (8.2): campos canónicos y metadatos, ya con `sections` y `fill_down`. Su huella es
`record_sha` = SHA-256 del JSON canónico `["record", [[campo, texto], …], [[metadato, texto], …]]`,
con las listas ordenadas por nombre y `texto` = `cell_text` de la celda tras la normalización de
IMPORT_PROFILES 2 (vacía = `""`). `record_ord` es el ordinal (1, 2, …) de esa huella entre los
registros del fichero en orden (hoja, posición). Se calculan donde están los registros (en el
proceso principal en la lectura original, en el hijo en cada revalidación) y se guardan en
`import_row.record_sha` y `record_ord` en **todos** los lotes de perfil; en la lectura original se
copian además a `import_grid_row`, donde no cambian.
Un registro **cambia** si su `record_sha` actual difiere del original o si la fila ya no produce
registro (eliminada, convertida en cabecera o saltada antes de la extracción). Editar una celda
de una columna que el perfil no usa no cambia el registro.

#### 6.7.2 Operaciones y límites

El navegador acumula las operaciones del usuario y las envía en una **petición de edición**
(`POST /import/{id}/grid/edits`, 9) con la versión que conoce. El servidor no guarda una lista de
operaciones: guarda el estado neto de cada fila (`cells` frente a `orig_cells`). Operaciones
(modelos pydantic con `extra="forbid"`, unión discriminada por `op`; 8.2):

| Operación | Campos | Efecto |
| --- | --- | --- |
| `set_cells` | `sheet`, `cells`: lista de `[fila, columna, valor]` | Escribe cada celda. `valor` es texto (≤ 500 caracteres; `""` deja la celda vacía) o `null` = **volver al valor original** (en una fila insertada, vacía). Una celda que vuelve a ser igual a la original deja de contar como editada; una fila con todas sus celdas iguales a las originales vuelve a `cells = NULL`. |
| `paste` | `sheet`, `row`, `col`, `text` | Pega texto separado por tabuladores (el formato de copiar en Excel y LibreOffice) desde la celda ancla, hacia la derecha y hacia abajo por filas visibles; si faltan filas al final de la hoja, se añaden. Análisis en el servidor: líneas separadas por `\r\n`, `\n` o `\r`; celdas por `\t`; una celda que empieza por `"` va entre comillas con `""` como comilla literal y puede contener tabuladores y saltos de línea; la última línea vacía se ignora; una línea más corta solo escribe sus celdas. |
| `insert_rows` | `sheet`, exactamente uno de `before` o `after` (fila), `count` 1–1 000 | Inserta filas vacías. |
| `append_rows` | `sheet`, `count` 1–1 000 | Añade filas vacías al final de la hoja. |
| `delete_rows` | `sheet`, `rows` (1–5 000) | Marca las filas como eliminadas (`deleted = 1`); la pantalla pide confirmación antes de enviarla. |
| `restore_rows` | `sheet`, `rows` (1–5 000, solo `row_key` numéricos) | Quita la marca (lo usan deshacer y rehacer); la fila vuelve a su `position`. |
| `replace` | `sheet`, `col` (o `null` = todas), `find` (1–100), `replace` (0–500) | Buscar y reemplazar **texto literal**, distinguiendo mayúsculas, en todas las apariciones de las celdas visibles de la hoja (o de la columna); sobre el texto mostrado de las celdas nativas, con la regla de tipo de 6.7.1. |

Una `fila` es un `row_key` (entero) o `"+k"`: la k-ésima fila creada por `insert_rows`,
`append_rows` o `paste` **en la misma petición** (así una petición puede insertar una fila y
rellenarla). Las operaciones se aplican en orden y la petición es **atómica**: si una falla (fila
inexistente o eliminada, columna fuera de rango, límite superado), no se aplica ninguna (400 con
el código y el índice de la operación, sin valores).

**Texto de una celda editada.** Se rechaza (`E_GRID_CELL_CHARS`) un texto con caracteres de
control C0 o C1 o `U+007F` distintos de tabulador, retorno de carro y salto de línea, con sustitutos
(*surrogates*) sueltos o con `U+2028`/`U+2029`; el tabulador y los saltos de línea se convierten
en un espacio. Los caracteres bidireccionales se admiten y se marcan igual que los del fichero
(`W_BIDI_CHARS`). Nada más se transforma: un texto que empieza por `=`, `+`, `-` o `@` es texto
(IMPORT_PROFILES 18) y nunca se evalúa.

**Límites** (constantes en `app/imports/grid.py`; los de filas, columnas y caracteres coinciden
con los del lector, IMPORT_PROFILES 18):

| Límite | Valor | Código si se supera |
| --- | --- | --- |
| Filas de la rejilla (todas las hojas, incluidas las insertadas y las eliminadas) | 50 000 (`max_rows`; por encima se importa sin edición: así ninguna edición retiene el bloqueo de escritura más de ~1 s) | `W_GRID_UNAVAILABLE` al leer; `E_GRID_LIMIT` (`rows`) al insertar |
| Tamaño de la rejilla (Σ de la longitud del JSON de `orig_cells` y `cells`) | 32 MiB | Igual que el anterior (`bytes`) |
| Columnas por fila | 200 (`max_columns`) | `E_GRID_LIMIT` (`columns`) |
| Caracteres por celda leída | 4 096 (`max_cell_chars`; ya lo aplica el lector) | — |
| Caracteres por celda escrita en una edición | 500 | `E_GRID_LIMIT` (`cell`) |
| Hojas | 50 (`max_sheets`) | — |
| Operaciones por petición | 5 000 | `E_GRID_LIMIT` (`ops`) |
| Celdas escritas por petición (Σ de todas las operaciones) | 50 000 | `E_GRID_LIMIT` (`cells`) |
| Filas creadas por petición | 2 000 | `E_GRID_LIMIT` (`rows`) |
| Operaciones `replace` por petición | 20 | `E_GRID_LIMIT` (`ops`) |
| Caracteres recorridos por `replace` en una petición | 64 Mi | `E_GRID_LIMIT` (`cells`) |
| Operaciones de deshacer o de rehacer codificadas | Caben en el cuerpo de una petición (4 MiB) | 400 `E_GRID_LIMIT` (`body`) |
| `paste`: texto, líneas y columnas | 2 MiB, 2 000 líneas, 200 columnas | `E_GRID_LIMIT` (`paste`) |
| Cuerpo HTTP de la petición | 4 MiB, en streaming | 413 `E_GRID_LIMIT` (`body`) |
| Filas por página al leer la rejilla | 1–200 | 400 `E_RANGE` |
| Pila de deshacer del navegador | 100 peticiones | (la más antigua se olvida) |

**Códigos nuevos** (lista cerrada; `app/api/errors.py`): `E_GRID_STALE`, `E_GRID_BUSY` y
`E_GRID_NOT_EDITABLE` → 409; `E_GRID_LIMIT` → 400 (413 solo si el cuerpo HTTP recibido pasa de 4 MiB; un deshacer o rehacer que no cabe es 400 `body`), con el detalle `rows`,
`bytes`, `columns`, `cell`, `ops`, `cells`, `paste` o `body`; `E_GRID_CELL_CHARS` y
`E_GRID_ROW_INVALID` (fila inexistente, eliminada o de otra hoja; `"+k"` sin fila creada; columna
fuera de rango) → 400, ambos con el índice de la operación. Se reutilizan `E_PREVIEW_STALE` (409),
`E_FILE_READER_KILLED` (422) y `E_READER_BUSY` (503). Avisos nuevos: `W_GRID_UNAVAILABLE`,
`W_ROW_EDITED_EARLIER`, `W_DECISION_DROPPED` (los añade el agente `importacion` a
IMPORT_PROFILES 20 al implementar).

**Deshacer y rehacer** (decisión: en el navegador). Cada respuesta incluye las operaciones
**inversas** (`undo`) y las de **repetición** (`redo`) de la petición aplicada, calculadas por el
servidor, que conoce los valores anteriores: `set_cells` con `null` cuando el valor anterior era el
original y con el texto anterior en otro caso (un valor anterior editado siempre tiene ≤ 500
caracteres, así que el inverso cabe en los límites), `delete_rows` de las filas creadas y
`restore_rows` de las eliminadas, en orden inverso. Rehacer una inserción es `restore_rows` de las
mismas claves (la fila conserva su identidad). El navegador guarda la pila durante la sesión de
edición (en memoria, nunca en `localStorage`); deshacer o rehacer es otra petición de edición con
la versión actual. Un 409 `E_GRID_STALE` (otra pestaña cambió el lote) vacía la pila. Recargar la
página la pierde (abierto: deshacer tras recargar).

#### 6.7.3 Revalidación

Cada petición de edición aplicada repite la extracción y la interpretación sobre la rejilla, en el
mismo **proceso hijo aislado** que lee los ficheros (6, paso 2: `spawn`, entorno sin secretos,
`RLIMIT_AS` 1 GiB, `RLIMIT_CPU` 60 s, temporizador de pared y un solo proceso lector por
instalación), y después los pasos de base de datos en el proceso principal. Pasos:

1. Validar el cuerpo (modelos estrictos y límites de 6.7.2) sin tocar nada.
2. Cargar el lote: `status = 'preview'`, `source = 'profile'`, sin `trial`, `grid_status =
   'available'`; si no, 409 `E_GRID_NOT_EDITABLE`. El perfil del lote (`profile_id`) tiene que
   seguir `verified` y con la misma huella (`profile_sha256`); si cambió, 409 `E_PREVIEW_STALE`
   (hay que volver a subir el fichero; abierto: reinterpretar la rejilla con la versión nueva del
   perfil). `version` del cuerpo = `grid_version`; si no, 409 `E_GRID_STALE`.
3. Tomar el cerrojo del lote (uno por lote en el proceso; si está ocupado, 409 `E_GRID_BUSY`).
4. Leer la rejilla y los errores actuales (`import_row` y avisos del estado) y aplicar las
   operaciones **en memoria** (`apply_ops`, puro), con sus inversas. Si el estado neto no cambia
   (p. ej. escribir el mismo valor), se responde sin revalidar, sin subir la versión y sin
   auditoría.
5. Construir el `Workbook` de la rejilla (filas no eliminadas en orden de `position`, con sus
   `row_keys`) y ejecutar en el hijo `TableExtractor.extract` + `parse_records` con el YAML del
   perfil (validado de nuevo en el hijo con `ImportProfile.from_yaml`), `today` y `as_of` del lote.
   El hijo devuelve, como JSON con etiquetas (sin `pickle`, como el lector), las filas para
   `import_row` (con `position` y `record_sha`), los avisos, los datos del estado (mapeo de tipos,
   saldos, recuentos `ignored` y `skipped`, textos de tipo sin regla) y, por hoja, las columnas de
   cada campo canónico (`field_columns`, para resaltar la celda del error). El padre lo valida con
   modelos `extra="forbid"` y los límites de tamaño del sandbox. Si el hijo muere o supera un
   límite: 422 `E_FILE_READER_KILLED` y **no se guarda nada** (las ediciones tampoco).
6. En **una** transacción de escritura: `UPDATE import_batch SET grid_version = v + 1 WHERE id = ?
   AND grid_version = v` (si no cambia ninguna fila, 409 `E_GRID_STALE` y no se escribe nada);
   escribir las filas de la rejilla que cambian; sustituir las `import_row` del lote; actualizar el
   estado conservando las decisiones (con las descartadas de 6.7.1); repetir el ensamblado de
   siempre (resolución, deduplicación con lápidas, categorías, propuestas de 6.6.3, conciliación
   anticipada, totales); calcular el diff (6.7.4); escribir `import.grid_edit` en `audit_log`.
7. Responder con la versión nueva, el diff, los recuentos, `can_commit` y las operaciones de
   deshacer y rehacer. La pantalla recarga después las secciones de la vista previa.

Ninguna transacción de escritura queda abierta mientras trabaja el hijo. El navegador envía la
petición al pulsar «Aplicar cambios» o, si la aplicación automática está activa (por defecto),
tras 3 s sin teclear y nunca con otra en curso. **Coste acotado**: la rejilla está limitada en
filas y bytes (6.7.2); la extracción y la interpretación corren con los límites del hijo; el
ensamblado conserva sus presupuestos (`MATCH_LOOKUP_MAX` y los de 6.6); hay una sola revalidación
por lote a la vez y un solo proceso hijo por instalación (con otro en marcha: 503
`E_READER_BUSY`). Objetivos en el equipo de referencia: < 2 s para 1 000 filas y < 5 s para
10 000 filas (petición completa).

La confirmación queda ligada a la versión: `confirm` lleva `grid_version` y, si el lote tiene
`grid_version > 0` y no coincide, 409 `E_GRID_STALE` sin escribir nada. Con operaciones sin
enviar en el navegador, el botón Confirmar está desactivado.

#### 6.7.4 Diff de errores por fila

En cada petición se comparan los errores (severidad `error`) de antes (versión v) y de después
(v + 1) por **identidad de fila** (`sheet`, `row_key`); cada fila tiene como mucho un error
(`import_row.error_code`, `error_field`). Para cada fila con error antes o después:

| Antes | Después | Grupo |
| --- | --- | --- |
| error | la fila se eliminó en esta petición | **Eliminadas** (el error se va con la fila) |
| error | sin error | **Corregidas** |
| error (c, f) | error (c, f) | **Siguen** |
| error (c, f) | error (c′, f′) distinto | **Siguen**, con `changed = true` y el error nuevo |
| sin error (o la fila no existía) | error | **Nuevas** |

Los errores de lote (sin fila, p. ej. `E_HEADER_NOT_FOUND`) se comparan como conjuntos de
(código, campo) en los mismos grupos. Cada grupo lista como mucho 500 entradas (el resto,
contado) con hoja, `row_key`, etiqueta de fila, código, campo, columnas resaltadas y el mensaje
traducido; **sin valores de celdas**. Los avisos solo se cuentan (antes y después). La rejilla
marca cada fila con el grupo de la última petición y, además, el estado actual de todas
(con error, con aviso, ignorada, saltada, duplicada, fuera de la tabla).

#### 6.7.5 Deduplicación y reimportación

- **Huella de las filas editadas.** La deduplicación (IMPORT_PROFILES 14) se calcula sobre los
  valores **editados**, como si el fichero hubiera traído esos valores: `dedupe_key` del
  movimiento = clave de la fila tal como se confirmó, y el ordinal cuenta las filas no eliminadas
  en orden de `position`.
- **Lápidas.** Al confirmar un lote editado de tipo `transactions` o `cash`, cada fila del
  fichero con `record_sha` original cuyo registro cambió o que se eliminó deja una lápida
  (`import_edit_tombstone`) con `fp` = SHA-256 de `["edit", kind, account_id del lote o 0,
  record_sha, record_ord]` y motivo `edited` o `deleted`. Las filas insertadas no dejan lápida.
- **Reimportar el fichero original.** En toda vista previa de `transactions` o `cash`, antes de
  asignar los ordinales de deduplicación, se calcula la misma `fp` de cada registro (con la cuenta
  elegida al subir); una fila cuya `fp` tiene lápida pasa a `duplicate` con el aviso
  `W_ROW_EDITED_EARLIER` (aunque su interpretación dé error) y **no cuenta** para los ordinales
  de las demás. Resultado: reimportar el fichero original después de confirmar su versión
  editada añade **0 movimientos** (criterio 7 de la fila 8b): las filas editadas o eliminadas se
  reconocen por la lápida, y las demás obtienen la misma clave que al confirmar porque los
  ordinales se cuentan sobre el mismo subconjunto. Revertir el lote editado borra sus lápidas y
  la reimportación vuelve a comportarse como la de un fichero nuevo.
- La huella depende del mapeo del perfil (como `dedupe_key`), no de sus `formats`: corregir el
  formato de fecha del perfil y reimportar el original sigue reconociendo las filas editadas. Si
  cambia el mapeo de columnas, las lápidas dejan de coincidir (igual que las claves de
  deduplicación).
- `positions` y `prices` no dejan lápidas: una instantánea o un precio reimportados se rigen por
  sus reglas de siempre (instantánea por lote, precedencia de precios), y las filas que se
  corrigieron vuelven a dar su error original.
- Editar una cabecera del fichero (p. ej. para que el perfil la encuentre) no deja lápida; la
  reimportación del original vuelve a fallar en la cabecera, y es el caso típico de la sugerencia
  de ajustar el perfil (6.7.6).

#### 6.7.6 Confirmar, descartar, revertir, historial, sugerencia de perfil y auditoría

- **Confirmar** (misma transacción que hoy): los movimientos de filas insertadas o con registro
  cambiado llevan `movement.edited_row = 1` (las líneas sintéticas de apertura heredan la marca de
  la fila de la que salen); se escriben las lápidas; se guarda `import_batch.edit_counts`; se
  borran `import_row` e `import_grid_row` del lote. Las instantáneas de posiciones y los precios no
  llevan marca propia: el lote la tiene en `edit_counts`.
- **Recuentos** (`edit_counts`): `edited` = filas del fichero no eliminadas con alguna celda
  distinta de la original; `inserted` = filas insertadas no eliminadas; `deleted` = filas del
  fichero eliminadas; `requests` = peticiones aplicadas (`grid_version`); `tombstones`;
  `fixed` = por `código:campo`, cuántos errores de la lectura original ya no están al confirmar
  (máx(0, n_original − n_final)); los recuentos originales por `código:campo` se guardan en el
  estado del lote en la primera petición. El historial de importaciones muestra «N filas
  editadas, M insertadas, K eliminadas» (nunca valores).
- **Descartar o caducar** (24 h, `expire_previews`) borra la rejilla con el lote; **revertir**
  funciona igual que hoy y además borra las lápidas.
- **Sugerencia de ajustar el perfil** (decisión: umbral 2 de 3). Si la vista previa actual tiene
  un error `código:campo` que aparece en `edit_counts.fixed` de **al menos 2 de los 3 últimos
  lotes confirmados** con el mismo `profile_id`, la pestaña «Fichero» muestra un aviso fijo («En
  las últimas importaciones con este perfil corregiste a mano errores de *campo* (*mensaje del
  código*): quizá conviene ajustar el perfil») con enlace al perfil. No cambia nada por sí sola.
- **Auditoría** (acciones nuevas en la lista cerrada): `import.grid_edit` por cada petición
  aplicada, con `object_id` = lote y `detail` = `{"version", "ops", "cells", "rows_inserted",
  "rows_deleted", "rows_restored", "errors_before", "errors_after", "fixed", "persisting", "new",
  "removed", "decisions_dropped"}`; `import.grid_edit` con `outcome = 'denied'` y solo el código
  para un 409 o un límite superado; `import.commit` añade `edit_counts` sin `fixed`. **Nunca**
  valores de celdas, texto pegado, textos de búsqueda ni nombres. Logs: solo `batch_id`, versión,
  recuentos y códigos; los errores de validación del cuerpo se registran sin el campo `input` de
  pydantic.

#### 6.7.7 Seguridad

Es el riesgo nuevo más alto de la fase 8: escritura libre del usuario dentro del flujo de
importación (amenazas 17–20 de 14.1).

- **Celdas hostiles**: el texto de una celda nunca se evalúa (ni fórmula, ni plantilla, ni
  expresión regular, ni ruta, ni HTML); se pinta siempre con `textContent` desde el componente (equivalente a `x-text`),
  con los caracteres de control visibles como símbolos y los bidireccionales marcados.
- **Límites** de 6.7.2 validados en el servidor antes de aplicar nada; cada `row_key`, hoja y
  columna se comprueba contra el lote; los ids de la ruta, numéricos.
- **Coste acotado** (6.7.3) y atómico; sin transacción abierta durante la revalidación.
- **Nivel A**, CSRF en la cabecera de todas las peticiones de edición (también las de `fetch`),
  `Content-Type: application/json` obligatorio, `Cache-Control: no-store`.
- **Concurrencia** optimista por versión (`E_GRID_STALE`): dos pestañas no se pisan.
- **Privacidad**: la rejilla guarda también filas de cabecera y metadatos (pueden contener números
  de cuenta o nombres) durante la vida del borrador (≤ 24 h), igual que `import_row` guarda los
  conceptos; se borra al confirmar, descartar o caducar, no entra en la exportación completa y sí
  en el borrado total. Riesgo residual (como hoy con `import_row`): las páginas libres de SQLite
  conservarían datos borrados, así que la base usa `PRAGMA secure_delete=ON` y, tras confirmar,
  descartar o caducar, `PRAGMA wal_checkpoint(TRUNCATE)`.
- **Copiar** al portapapeles (en el navegador): se copian con el prefijo `'`, para que la hoja de
  cálculo de destino no las ejecute, las celdas de texto que empiezan por tabulador, retorno de
  carro o salto de línea, o que, **sin los espacios iniciales**, empiezan por `=`, `+` o `@`, o
  por `-` sin ser enteras un número (`^-[0-9][0-9.,]*$` o `^-[.,][0-9][0-9.,]*$`). Así `-1,5` y
  `-.5` no se tocan y `-1+1` sí se protege (mismo criterio que las exportaciones de 9, sin
  estropear los importes negativos). En la 0.1.0.dev4 no
  hay descarga del fichero corregido; si se añade, usará la protección común de 9.

#### 6.7.8 Ejemplos (a mano, para los tests)

Perfil inventado de tipo `cash`: CSV con `;`, una fila de cabecera `fecha;concepto;importe`,
`formats.date: ["%d/%m/%Y"]`, `decimal: ","`, `thousands: none`, `amount.mode: signed`,
`types.otherwise: by_sign`; cuenta de destino elegida al subir: id 7. Fichero inventado (hoja 1):

| row_key | fecha | concepto | importe | Resultado de la lectura |
| --- | --- | --- | --- | --- |
| 1 | fecha | concepto | importe | cabecera |
| 2 | 03/01/2025 | Panadería Ejemplo | -4,50 | ok |
| 3 | 32/01/2025 | Nómina Ejemplo | 1500,00 | `E_DATE` (`date`) |
| 4 | 05/01/2025 | Gimnasio Ejemplo | -29,9O | `E_NUMBER` (`amount`; la última es la letra O) |
| 5 | 07/01/2025 | Luz Ejemplo | -61,20 | ok |
| 6 | 10/01/2025 | Transferencia Ejemplo | 12.000,00 | `E_NUMBER` (`amount`; sin separador de miles) |

**Ejemplo A: diff de tres peticiones.**

| Versión | Operaciones | Corregidas | Siguen | Nuevas | Eliminadas | `can_commit` |
| --- | --- | --- | --- | --- | --- | --- |
| 0 → 1 | `set_cells` [3, 1, `31/01/2025`], [4, 3, `-29,90`], [5, 1, `07/13/2025`]; `insert_rows` after 5, count 1 (clave 7, posición 5 632); `set_cells` [`+1`, 1, `09/01/2025`], [`+1`, 2, `Ajuste`] | fila 3 (`E_DATE`), fila 4 (`E_NUMBER`) | fila 6 (`E_NUMBER`) | fila 5 (`E_DATE`, mes 13), nueva 1 = clave 7 (`E_REQUIRED`, `amount`) | — | no |
| 1 → 2 | `set_cells` [5, 1, `null`] (deshacer solo ese cambio); `delete_rows` [7] | fila 5 (`E_DATE`) | fila 6 | — | clave 7 (`E_REQUIRED`) | no |
| 2 → 3 | `set_cells` [6, 3, `12000,00`] | fila 6 (`E_NUMBER`) | — | — | — | sí |

Las operaciones de deshacer que devuelve la petición 0 → 1 son, en orden: `delete_rows` [7] y
`set_cells` [5, 1, `null`], [4, 3, `null`], [3, 1, `null`]; las de rehacer: `restore_rows` [7],
`set_cells` [3, 1, `31/01/2025`], [4, 3, `-29,90`], [5, 1, `07/13/2025`], [7, 1, `09/01/2025`],
[7, 2, `Ajuste`]. Aplicar las de deshacer tras la versión 1 deja la rejilla (texto de cada
celda, filas visibles y su orden) y los errores iguales que en la versión 0 (con la clave 7
eliminada, no visible).

Al confirmar la versión 3: 5 movimientos (filas 2 a 6), `edited_row = 1` en los de las filas 3, 4
y 6; `edit_counts` = `{"edited":3, "inserted":0, "deleted":0, "requests":3, "tombstones":3,
"fixed":{"E_DATE:date":1, "E_NUMBER:amount":2}}` (la fila 5 volvió al original y no cuenta; la
clave 7 se insertó y se eliminó); 3 lápidas `edited` (filas 3, 4 y 6).

**Ejemplo B: reimportar el original.** El mismo fichero de arriba, sin editar, con el mismo perfil
y la cuenta 7: filas 3, 4 y 6 → `duplicate` con `W_ROW_EDITED_EARLIER` (sus errores ya no
bloquean); filas 2 y 5 → `duplicate` por su `dedupe_key`. Recuentos: `ok` 0, `duplicate` 5,
`error` 0; 0 movimientos nuevos (con `W_DEDUPE_HIGH`, como cualquier reimportación). Con la cuenta
8 en lugar de la 7, las lápidas no coinciden y las filas 3, 4 y 6 vuelven a dar error.

**Ejemplo C: filas idénticas y ordinales.** Fichero de 3 filas: cabecera y dos filas idénticas
`04/02/2025;Café Ejemplo;-2,00` (claves 2 y 3; mismo registro R, `record_ord` 1 y 2). El usuario
elimina la fila 2. Al confirmar: la fila 3 es la única de su huella F → ordinal 1 → clave
K(F, 1); lápida `deleted` con (R, 1). Reimportar el original: la fila 2 tiene `fp`(R, 1) con
lápida → `duplicate`, y no cuenta para los ordinales; la fila 3 (R, 2) no tiene lápida, su
ordinal entre las filas sin lápida es 1 → K(F, 1), que existe → `duplicate`. 0 movimientos nuevos.
(Sin la regla de excluir las filas con lápida antes de los ordinales, la fila 3 tendría K(F, 2) y
se importaría la operación que el usuario eliminó.)

**Ejemplo D: tipo de las celdas nativas** (XLSX inventado con fecha nativa en la columna A e
importe nativo en la C, perfil sin `formats.date` propio). Fila 5: A = fecha 2025-01-07
(mostrada `2025-01-07`), C = número −61,2 (mostrado `-61.2`).

| Operación | Se guarda | Por qué |
| --- | --- | --- |
| C5 ← `-61.20` | `["n", "-61.20"]` | Forma canónica y la original es número |
| C5 ← `-61,20` | `"-61,20"` (texto) | No es canónica: lo interpreta el perfil con `formats.decimal` |
| A5 ← `2025-01-08` | `["d", "2025-01-08"]` | Forma canónica y la original es fecha |
| A5 ← `08/01/2025` | `"08/01/2025"` (texto) | No canónica; con el formato por defecto `%Y-%m-%d` da `E_DATE` |
| Fila insertada debajo de la 5, A ← `2025-01-09` | `["d", "2025-01-09"]` | Celda de referencia: A5 de la fila visible anterior, fecha |
| Fila insertada debajo de la 5, B ← `2025-01-09` | `"2025-01-09"` (texto) | B5 es texto |

#### 6.7.9 Fuera de alcance (abierto)

- Descargar el fichero corregido (CSV o XLSX).
- Reinterpretar la rejilla con una versión nueva del perfil sin volver a subir el fichero.
- Buscar sin distinguir mayúsculas o por palabra completa.
- Deshacer después de recargar la página (la pila vive en la memoria de la pestaña).
- Marca de «editada» en `declared_position` y `price` (solo el recuento del lote).
- Editar lotes de Portfolio Performance y del CSV de precios de formato fijo.

### 6.8 Traspasos de valores de 1 a N y de N a 1 (bloque T)

Aprobado por el mantenedor el 2026-12-22 como parte de la 0.1.0.dev6. **Bloque autocontenido**:
todo lo que necesita (datos, migración, cálculo, interfaces, rutas, pantallas, amenazas y criterios)
está en este apartado, para poder publicarlo **antes** que los bienes y préstamos en una versión
propia. Si se publica con la 0.1.0.dev6, su esquema va en la migración 0011; si sale antes, es la
revisión 0011 y la de bienes y préstamos pasa a ser la 0012 con el mismo contenido (6.8.10). Las
demás secciones solo remiten aquí.

**Qué resuelve.** Hoy un `transfer_out` de valores se empareja con **un** `transfer_in`
(`transfer_peer_id`, 4.2) y un `transfer_in` sin pareja toma el valor de mercado como coste (5.4).
En España los traspasos entre fondos no tributan y conservan coste y antigüedad, y es frecuente que
**una** salida se reparta en **varias** entradas: en fondos distintos, o en el **mismo** fondo
partida en varias entradas (una por lote de compra, todas al mismo precio). Sin este bloque, cada
entrada de más queda sin pareja, con un coste falso (su valor de mercado) y una fecha de
adquisición falsa (la del traspaso). Por simetría, y porque cuesta lo mismo, se cubre también el
caso **N a 1** (varias salidas que llegan a un solo fondo). Los «switch» (alta y baja de un cambio
de fondo) son el mismo concepto: el perfil los clasifica como `transfer_in` y `transfer_out`
(IMPORT_PROFILES § 12); no hay nada propio de una entidad.

**Forma observada en extractos reales** (descrita en abstracto; los ejemplos son inventados): las
filas no vienen ordenadas por fecha; cada salida suele ir justo después de sus entradas; un grupo
tiene de 1 a una decena de entradas; varias salidas pueden compartir fechas de operación y de
liquidación y sus entradas compartir otra fecha, de modo que las sumas pueden coincidir entre
grupos; la liquidación puede ser anterior a la fecha de operación; entre la salida y sus entradas
hay de 0 a 7 días; casi todos los grupos cuadran al céntimo con el importe que declara el fichero,
pero algunos difieren de ~0,5 % a ~3,5 %, y hay salidas en una divisa con entradas en otra.
Calcular el valor como unidades × precio se desvía hasta ~4 % por el redondeo de las unidades,
así que **se compara el importe que declara el fichero**.

**Principios.** El detector solo propone; nada cambia sin una decisión explícita del administrador;
todo lo aceptado se puede deshacer y lo descartado no vuelve a proponerse (como 6.6). El coste de
la búsqueda está acotado en número de patas, candidatos y nodos, y el resultado es determinista.
Sin `float`: todo es `Decimal` con las escalas de 4.1.

#### 6.8.1 Definiciones

Constantes fijas en código (`app/imports/transfer_groups.py`; no son ajustes):

| Constante | Valor | Uso |
| --- | --- | --- |
| `GROUP_MAX_LEGS` | 12 | Máximo de patas del lado múltiple de un grupo (de 2 a 12; con 1 es un par). |
| `GROUP_CANDIDATES_MAX` | 24 | Candidatos por pata única que entran en la búsqueda de subconjuntos: los primeros según el orden de 6.8.4. |
| `GROUP_NODE_BUDGET_LEG` | 20 000 | Nodos de búsqueda por pata única; si se superan, la pata queda con «búsqueda limitada». |
| `GROUP_NODE_BUDGET` | 200 000 | Nodos en total por llamada (vista previa o pantalla); si se superan, no se propone ningún traspaso de valores (`W_MATCH_TRUNCATED` / `W_SCAN_TRUNCATED`). |
| `GROUP_DEFAULT_DAYS` | 10 | Ventana por defecto (6.8.5). |
| `GROUP_WIDE_PCT` | 5 | Banda máxima de los grupos con valor estimado o con divisas distintas (6.8.3). Es el máximo de `amount_tolerance_pct` en IMPORT_PROFILES § 15. |
| `GROUP_MANUAL_MAX_PCT` | 10 | Diferencia relativa máxima de un grupo compuesto a mano. |
| `GROUP_MANUAL_CANDIDATES` | 50 | Candidatos que ofrece la composición manual. |
| `GROUP_DEFAULT_TOLERANCE_PCT` | 0,5 | τ cuando no hay perfil del que tomarla (6.8.5); es el valor por defecto de `amount_tolerance_pct`. |
| `GROUP_SOLUTIONS_MAX` | 6 | Soluciones que guarda la búsqueda por pata y banda (`AMBIGUOUS_SHOWN` + 1). |

**Pata de valores elegible** (g): un movimiento guardado o una fila de la vista previa de tipo
`transfer_out` (unidades < 0) o `transfer_in` (unidades > 0) **con instrumento**, que cumple:

1. si es un movimiento guardado: `transfer_peer_id IS NULL`, no está en ninguna fila `applied` de
   `movement_match` (tampoco en `movement_match_leg`), `origin <> 'reconciliation'` y su cuenta no
   está archivada;
2. si es una fila de la vista previa: estado `ok` y sin otra decisión de emparejamiento aceptada;
3. tiene **valor** (6.8.2).

**Grupo** G = (s, M): una **pata única** s y un conjunto M de 1 a `GROUP_MAX_LEGS` patas del tipo
contrario, sin repetidos. **Forma** `one_to_many` si s es la salida (1 a N; con |M| = 1 es un par)
y `many_to_one` si s es la entrada (N a 1, solo con |M| ≥ 2). Un movimiento entra como mucho en un
grupo aceptado. Las combinaciones N a M con N, M ≥ 2 quedan fuera (6.8.16).

**Relación de grupo** R(s, M): se cumple si

- cada par (salida, entrada) del grupo cumple las reglas de emparejamiento de 4.2 sobre
  `trade_date`: la entrada no es anterior a la salida y la diferencia no pasa de **D** días
  (6.8.5; D ≤ 31). `value_date` no cuenta aquí (puede ser anterior a la fecha de
  operación);
- con |M| ≥ 2, todas las patas son de cuentas de la **misma entidad** (`account.institution_id`);
  un par (|M| = 1) puede ser entre entidades, como hoy;
- y la diferencia de valores cae en la banda de alguna **clase** de 6.8.3.

No se exige que las entradas sean de instrumentos distintos: varias entradas del **mismo**
instrumento y la misma cuenta son un grupo válido (un fondo que recibe la salida partida por lotes).

#### 6.8.2 Valor declarado y valor de comparación

**Columna nueva** `movement.transfer_value` (TEXT(4), NULL, CHECK > 0; 6.8.10): **importe que
declara el fichero** para un traspaso de valores, sin signo, en la divisa del movimiento. Solo en
`transfer_out` y `transfer_in` con instrumento (CHECK de aplicación: NULL en el resto). No tiene
efecto en caja (`amount` sigue siendo 0, 4.3), en el coste ni en el valor diario: solo sirve para
emparejar y como peso del reparto (6.8.6).

- **Importación**: en una fila de un perfil `transactions` que da un traspaso de valores, el
  importe que lee el campo `amount` del perfil se guarda, **en valor absoluto**, en
  `transfer_value`, y `amount` se escribe 0 (los extractos suelen traer el importe sin signo; el
  sentido lo da el tipo). Un importe 0 o vacío deja `transfer_value` NULL. No cambia el esquema de
  perfiles: se reutiliza el campo `amount` que ya existe. **[V]** Comprobar al implementar cómo
  trata hoy el lector el `amount` de esas filas y sustituirlo por esta regla.
- **Alta y edición manual**: `ManualMovements` acepta `transfer_value` (de 0,01 a 10¹²) en esos dos
  tipos; no se puede cambiar mientras el movimiento esté en un grupo aplicado (6.8.13).
- **Datos ya importados**: los traspasos importados antes no tienen `transfer_value` (NULL) y no se
  recupera de ningún sitio (reimportar no sirve: la deduplicación descarta la fila). El usuario puede
  teclearlo en el movimiento; mientras tanto se usa el valor estimado y el grupo solo puede ser
  «dudoso» (6.8.3).

**Valor de una pata** v(g), en la divisa del movimiento:

- **declarado**: `transfer_value` si no es NULL;
- si no, **estimado**: `q(|units| × price, 2)` si hay `price`; si no, `q(|units| × P(d), 2)` con el
  precio del instrumento de 5.3 en `trade_date` (sin precio implícito, sin precios en revisión y con
  ≤ 7 días de antigüedad);
- si no hay ninguno, la pata no es elegible para grupos (la vista previa la cuenta como «sin
  valor»).

**Valor de comparación.** Si todas las patas del grupo tienen la misma divisa, se comparan en esa
divisa. Si no, cada valor se pasa a la divisa base con el tipo de cambio de su `trade_date` (regla
de 4.2: último dato ≤ d con los dos tipos) y `q(·, 2)`; si falta algún tipo, no hay relación. La
divisa en la que se comparó queda en el grupo (`compare_currency`) junto con los pesos.

**Diferencia** Δ = Σ v(m), m ∈ M − v(s), y **diferencia relativa** ρ = |Δ| / v(s), ambas en la
divisa de comparación.

#### 6.8.3 Clases de grupo, propuestas normales y «dudosas»

τ = la tolerancia de 6.8.5 (en %, de 0 a 5). La clase de un grupo que cumple las reglas de fechas
y de entidad es la **primera** que se cumple:

| Clase | Condición | Cómo se propone |
| --- | --- | --- |
| `exact` | todas las patas con valor declarado, misma divisa y \|Δ\| ≤ 0,01 × \|M\| (un céntimo por pata del lado múltiple) | **normal** |
| `near` | todas con valor declarado, misma divisa y ρ ≤ τ / 100 | **normal** si \|M\| = 1 (la regla de pares de hoy, IMPORT_PROFILES § 15); **dudosa** si \|M\| ≥ 2 |
| `estimated` | alguna pata con valor estimado, misma divisa y ρ ≤ max(τ, `GROUP_WIDE_PCT`) / 100 | **dudosa** |
| `cross` | divisas distintas (comparación en base) y ρ ≤ max(τ, `GROUP_WIDE_PCT`) / 100 | **dudosa** |
| `manual` | compuesto a mano (6.8.8, 6.8.9) y ρ ≤ `GROUP_MANUAL_MAX_PCT` / 100 | no se propone; lo crea el usuario |

Orden de preferencia entre clases: `exact` > `near` > `estimated` > `cross`.

- Una propuesta **normal** se acepta con un clic y entra en «Aceptar todas las propuestas sin
  ambigüedad».
- Una propuesta **dudosa** se muestra con la etiqueta «Dudosa» y su motivo en texto fijo
  («diferencia de x %», «valor estimado: el fichero no traía importe», «divisas distintas,
  comparado en <base> con el tipo de cada fecha»); **no** entra en «Aceptar todas» y aceptarla
  exige la confirmación explícita `ack` en la misma petición (sin ella, 400 `E_GROUP_NEEDS_ACK`).
- Por qué no se propone como normal una suma aproximada con N ≥ 2: con muchas patas, la
  probabilidad de que un subconjunto ajeno caiga dentro de una banda del 0,5 % al 5 % es alta (en un
  extracto real, una tolerancia global del 3,5 % hizo ambiguas dos salidas del mismo día). Los pares
  conservan la regla aprobada en la fase 3 para no cambiar lo que ya funciona.

**Residuo.** Cuando Δ ≠ 0, el coste que se traslada es **todo** el coste FIFO de la salida (o de las
salidas), repartido en proporción a los pesos (6.8.6): **no se realiza plusvalía ni minusvalía**
por la diferencia. Δ se guarda en el grupo (`residual`, informativo, en la divisa de comparación) y
se muestra en la pantalla; no crea ningún movimiento (ni comisión ni redondeo). Motivo: el traspaso
es fiscalmente neutro y la diferencia es una diferencia de valoración (valores liquidativos de
fechas distintas, redondeo de unidades o un gasto que el fichero no desglosa), no dinero que entra
o sale; inventar un movimiento de comisión cambiaría la caja y los flujos sin dato que lo respalde.
En la rentabilidad, la diferencia entre el valor de salida y el de llegada ya es resultado de la
posición destino (5.2, 6.8.7).

#### 6.8.4 Búsqueda acotada y orden del fichero

**Orden de fila** o(g): en la vista previa, (hoja, fila) del fichero; en un movimiento guardado,
(lote, posición), con posición = el puesto del `id` entre los movimientos de su lote. La
confirmación escribe los movimientos de un lote en el **orden de sus filas** (requisito para el
importador; **[V]** comprobar que ya es así), de modo que el orden de los `id` dentro de un lote es
el del fichero. Un alta manual o un movimiento de Portfolio Performance no tiene orden de fila.

**Bloque contiguo** B(s) de una pata única s con orden de fila: las filas del **mismo** fichero (o
lote) y la misma hoja **inmediatamente anteriores** a s, recorridas hacia atrás mientras cada una es
una pata elegible del tipo contrario que cumple las reglas de fechas con s; se detiene en la
primera que no lo es (otra salida, otro tipo de movimiento, una fila ignorada o duplicada). Si no hay
ninguna anterior, se usan las **inmediatamente posteriores**, con la misma regla. Si el bloque pasa
de `GROUP_MAX_LEGS` filas, no hay bloque. Coste O(número de filas).

**Candidatos** C(s): las patas elegibles del tipo contrario que cumplen las reglas de fechas con s,
ordenadas por (distancia de fila a s si los dos tienen orden en el mismo lote, después |Δ días|,
después orden de fila o `id`), sin las ya tomadas por una decisión aceptada. Para |M| ≥ 2 solo
cuentan las de la misma entidad y, de ellas, las `GROUP_CANDIDATES_MAX` primeras.

**Búsqueda para una pata única s** (cada paso se detiene en cuanto decide):

1. **Bloque**: si B(s) existe y (s, B(s)) es de clase `exact`, es la **elegida** «por orden del
   fichero» y no se busca más.
2. **Pares**: cada c ∈ C(s) se prueba como M = {c} (lineal).
3. **Subconjuntos** de 2 a `GROUP_MAX_LEGS` patas de los candidatos de la misma divisa, por
   búsqueda en profundidad con poda, primero en la banda `exact`; si no hay ninguna solución
   `exact` (en 2 o 3), en la banda `near`; si tampoco, en la banda ancha (`estimated`). Si no hay
   ninguna solución en la misma divisa, una última pasada con todos los candidatos y valores en base
   (`cross`). Orden de exploración fijo: candidatos por valor descendente y después por el orden de
   C(s); poda cuando la suma parcial supera el extremo superior de la banda, cuando la suma parcial
   más la de todos los que quedan no llega al inferior (los valores son positivos) y al alcanzar
   `GROUP_MAX_LEGS`. Cada nodo visitado cuenta para `GROUP_NODE_BUDGET_LEG` y
   `GROUP_NODE_BUDGET`. Cada pasada se detiene al encontrar `GROUP_SOLUTIONS_MAX` soluciones. Se
   quitan las soluciones cuyo `legs_key` está descartado (6.8.10).
4. **Decisión**: con la mejor clase encontrada (orden de 6.8.3), si tiene **una** solución, es la
   elegida; si tiene varias y una es B(s), la elegida es B(s) «por orden del fichero»; si no, s es
   **ambigua** y muestra hasta `AMBIGUOUS_SHOWN` opciones (primero B(s) si es solución, después
   por clase, |Δ| y orden de C(s)). Si B(s) es solución pero de una clase peor que la mejor, s es
   ambigua con las dos. Si s agotó `GROUP_NODE_BUDGET_LEG`: si B(s) es solución, es la elegida (con
   su clase); si no, s es ambigua con la marca «búsqueda limitada» y sin opciones (queda la
   composición manual).

**Orden global y conflictos.**

- Primero se recorren las salidas (forma `one_to_many`) por (fecha, orden de fila, `id`); después,
  las entradas que no han quedado en ninguna elegida ni en ninguna opción de una salida, con
  |M| ≥ 2 (forma `many_to_one`; los pares ya se vieron desde la salida). En N a 1 el bloque contiguo
  son las salidas adyacentes a la entrada.
- Una pata que está en las elegidas de dos patas únicas hace **ambiguas** a las dos.
- Una elegida que **no** es «por orden del fichero» solo se propone si ninguna de sus patas está
  en una opción de otra pata única ni en los candidatos de una pata con «búsqueda limitada»
  (unicidad mutua de 6.6.2). Una elegida «por orden del fichero» solo cede ante otra elegida: el
  orden del fichero es el desempate aprobado.
- Si se supera `GROUP_NODE_BUDGET`, no se propone ningún traspaso de valores (ni ambiguos) y sale
  `W_MATCH_TRUNCATED` (vista previa) o `W_SCAN_TRUNCATED` (pantalla). Los pares de **efectivo** no
  cambian y siguen con su algoritmo (IMPORT_PROFILES § 15, 6.6).
- Tras cada decisión (aceptar, descartar, revocar) se recalcula todo: aceptar un grupo puede dejar
  a otro con una sola solución.
- Determinismo: el resultado solo depende de los datos (valores, fechas, órdenes de fila, ids), no
  del orden en que llegan las patas (propiedad que se prueba).

**Coste.** O(n log n) para ordenar y agrupar, O(filas) para los bloques y como mucho
`GROUP_NODE_BUDGET` nodos de búsqueda; ninguna estructura crece más que el universo ya acotado por
`MAX_PAIR_LOOKUP` (vista previa) o `SCAN_MAX` (pantalla). Objetivo: < 1 s con 2 000 patas en la
vista previa y < 2 s en la pantalla con 10 000 movimientos en la ventana (equipo de referencia).

#### 6.8.5 Ventana de días y tolerancia

- **Importación**: D = `transfers.max_days` del perfil y τ = `transfers.amount_tolerance_pct`.
  **El valor por defecto de `max_days` pasa de 5 a 10** para los perfiles `transactions` (cubre los
  0–7 días observados más un fin de semana y un festivo); un perfil que declara otro valor (por
  ejemplo 15) lo conserva. El de τ sigue en 0,5: no se sube, porque una banda ancha global hace
  ambiguas salidas del mismo día; un perfil puede declarar otra (por ejemplo 2). Los perfiles `cash`
  y la detección de 6.6 no cambian (5 días e importes exactos). El cambio de valor por defecto debe
  reflejarse en IMPORT_PROFILES § 15 (6.8.16).
- **Pantalla** (movimientos guardados): para cada pata única s, D y τ son los del perfil del lote
  que importó s (`import_batch.profile_id` → la versión actual de ese perfil), si existe y es un
  perfil `transactions`; si no (alta manual, Portfolio Performance, perfil borrado o `cash`),
  D = `GROUP_DEFAULT_DAYS` y τ = `GROUP_DEFAULT_TOLERANCE_PCT`. Las patas del lado múltiple pueden
  venir de cualquier lote: manda la ventana de s.
- D nunca pasa de 31 (regla de 4.2). La ventana **no** cambia los topes de coste: los candidatos se
  limitan a `GROUP_CANDIDATES_MAX` y los nodos a los presupuestos, sea cual sea D; el universo de la
  pantalla se lee en [from − 31, to + 31] y sigue limitado por `SCAN_MAX`.

#### 6.8.6 Coste FIFO, fechas de adquisición y lotes

Sustituye, para los grupos, las reglas de `transfer_in` emparejado de 5.4; los pares por
`transfer_peer_id` siguen como están salvo el orden de inserción (más abajo).

**Pesos.** Cada pata del lado múltiple lleva un **peso** w = su valor de comparación (6.8.2), que se
**congela** al aceptar el grupo (`movement_match_leg.weight`): un cambio posterior de precios no
cambia el reparto. W = Σ w; C_i = w_1 + … + w_i (C_0 = 0), en el orden `ordinal` del grupo (orden
de C(s) en la propuesta; en un grupo manual, el que eligió el usuario).

**1 a N.** La salida de u_out unidades consume lotes FIFO como una venta (5.4) y da los fragmentos
F_j = (t_j unidades, c_j coste, d_j fecha), j = 1 … n. Para cada entrada i (u_i unidades):

- coste: `c_ij = q(c_j × C_i / W, 4) − q(c_j × C_{i−1} / W, 4)` (redondeo acumulado,
  ROUND_HALF_EVEN, se multiplica antes de dividir): Σ_i c_ij = c_j exactamente y la última entrada
  recibe el resto;
- unidades: `units_ij = q(u_i × t_j / u_out, 8)` y el último fragmento recibe `u_i − Σ anteriores`
  (la regla de 5.4 para cada entrada);
- fecha: d_j.

**N a 1.** Cada salida o (u_o unidades, fragmentos F_oj) y la entrada de u unidades. Primero se
reparten las unidades entre salidas por los pesos, con redondeo acumulado:
`u'_o = q(u × C_o / W, 8) − q(u × C_{o−1} / W, 8)`; después, dentro de cada salida,
`units_oj = q(u'_o × t_oj / u_o, 8)` con el resto en el último fragmento. Cada fragmento conserva su
coste c_oj y su fecha (no se reparte coste: hay una sola entrada).

**Orden de los lotes en la posición destino.** Los lotes que crea una entrada se insertan en la cola
FIFO de su posición **ordenados por fecha de adquisición**: cada lote nuevo va detrás de los lotes
vivos con fecha ≤ la suya y delante del primero con fecha posterior (estable: a igual fecha, por
`ordinal` de la entrada y orden de fragmento). Así, cuando varias entradas del grupo caen en el
**mismo** fondo, la cola queda por antigüedad y no por entrada. **Se aplica también a los pares
1 a 1** (hoy se añaden al final): con un destino sin lotes previos o con lotes más antiguos que los
recibidos, el resultado no cambia (el ejemplo de 5.4 da lo mismo); solo cambia cuando el destino ya
tenía lotes más recientes que los recibidos, y entonces es lo correcto (las participaciones
traspasadas conservan su antigüedad).

**Identidad de coste** (5.4): Σ coste de los lotes de las entradas = Σ coste consumido por las
salidas, exacto a 4 decimales; los grupos no cambian ningún término. No hay plusvalía realizada. Un
`transfer_in` de un grupo no usa `cost_override` (al aceptar se guarda en `original` y se pone a
NULL; deshacer lo restaura).

**Motor.** El `Ledger` recibe los grupos aplicados (`TransferGroup`, 6.8.11) además de
`transfer_peer_id`. Una entrada espera a que **todas** las salidas de su grupo hayan producido sus
fragmentos (generalización de la espera actual). Si una salida del grupo falla
(`E_NEGATIVE_UNITS`), sus entradas heredan el error, como hoy. Un grupo que deja de cumplir las
reglas (tipos o signos cambiados, fechas fuera de la ventana de 4.2, una pata con
`transfer_peer_id`) se ignora con el aviso `W_TRANSFER_GROUP_INVALID` y sus patas se tratan como
sin pareja; no detiene el cálculo.

**Ejemplo T-A: 1 a 3 en fondos distintos, con lotes parciales** (a mano; divisa base EUR; fondos
inventados A, B, C y D en la misma entidad; serán tests).

Lotes de A antes del traspaso: L1 40 u / 400,00 / 2023-02-01; L2 60 u / 900,00 / 2023-09-01; L3
50 u / 800,00 / 2024-03-01. El 2025-04-07 sale de A un traspaso de 120 u con valor declarado
2 160,00. Consume L1 entero, L2 entero y 20 u de L3 (800 × 20 / 50 = 320,00); A conserva 30 u /
480,00 / 2024-03-01. Fragmentos: F1 (40 u, 400,00, 2023-02-01), F2 (60 u, 900,00, 2023-09-01), F3
(20 u, 320,00, 2024-03-01); coste trasladado 1 620,00.

Entradas el 2025-04-08 y el 2025-04-09: B 60 u (declarado 1 080,00), C 30 u (630,00), D 45 u
(450,00). Σ = 2 160,00, Δ = 0: clase `exact`. W = 2 160; C_1 = 1 080, C_2 = 1 710, C_3 = 2 160.

| Fragmento | B: q(c × 1 080 / 2 160, 4) | C: q(c × 1 710 / 2 160, 4) − B | D: c − q(c × 1 710 / 2 160, 4) |
| --- | --- | --- | --- |
| F1 (400,00) | 200,0000 | 316,6667 − 200,0000 = 116,6667 | 400 − 316,6667 = 83,3333 |
| F2 (900,00) | 450,0000 | 712,5000 − 450,0000 = 262,5000 | 900 − 712,5000 = 187,5000 |
| F3 (320,00) | 160,0000 | 253,3333 − 160,0000 = 93,3333 | 320 − 253,3333 = 66,6667 |
| Total | 810,0000 | 472,5000 | 337,5000 |

Unidades (u_out = 120): B 60 × 40/120 = 20, 60 × 60/120 = 30 y el resto 10; C 10, 15 y 5; D 15,
22,5 y 7,5. Lotes resultantes: B 20 u / 200,0000 / 2023-02-01, 30 u / 450,0000 / 2023-09-01 y
10 u / 160,0000 / 2024-03-01; C 10 u / 116,6667, 15 u / 262,5000 y 5 u / 93,3333; D 15 u /
83,3333, 22,5 u / 187,5000 y 7,5 u / 66,6667 (con las mismas tres fechas). Comprobación: 810,0000 +
472,5000 + 337,5000 = 1 620,00 = coste consumido; plusvalía realizada 0; cada total es
1 620 × w_i / W.

**Ejemplo T-B: 1 a 3 en el mismo fondo (la salida partida por lotes).** La misma salida de A
(fragmentos F1–F3) llega a un solo fondo B, en la misma cuenta, como tres entradas al mismo precio
de 18,00: i1 50 u (900,00), i2 40 u (720,00), i3 30 u (540,00); Σ = 2 160,00, `exact`. C_1 = 900,
C_2 = 1 620.

| Fragmento | i1: q(c × 900 / 2 160, 4) | i2: q(c × 1 620 / 2 160, 4) − i1 | i3: resto |
| --- | --- | --- | --- |
| F1 (400,00) | 166,6667 | 300,0000 − 166,6667 = 133,3333 | 100,0000 |
| F2 (900,00) | 375,0000 | 675,0000 − 375,0000 = 300,0000 | 225,0000 |
| F3 (320,00) | 133,3333 | 240,0000 − 133,3333 = 106,6667 | 80,0000 |

Unidades: i1 16,66666667 / 25 / 8,33333333 (el último, 50 − 41,66666667); i2 13,33333333 / 20 /
6,66666667; i3 10 / 15 / 5. Cola FIFO de B (ordenada por fecha): 2023-02-01 → 16,66666667 u /
166,6667, 13,33333333 u / 133,3333 y 10 u / 100,0000 (Σ 40 u / 400,00); 2023-09-01 → 25 u /
375,0000, 20 u / 300,0000 y 15 u / 225,0000 (Σ 60 u / 900,00); 2024-03-01 → 8,33333333 u /
133,3333, 6,66666667 u / 106,6667 y 5 u / 80,0000 (Σ 20 u / 320,00). Por fecha, B recibe
exactamente los lotes de A. Una venta posterior de 50 u de B consume los tres lotes de 2023-02-01
(40 u, 400,00) y 10 u del primero de 2023-09-01 (375 × 10 / 25 = 150,00): coste 550,00. Si los lotes
se añadieran por entrada (la regla anterior), consumiría los tres de i1 (675,00): por eso el orden
por fecha.

**Ejemplo T-C: N a 1.** Fondo P: 10 u / 100,00 / 2022-05-02; sale entero (declarado 150,00). Fondo
Q: 4 u / 300,00 / 2021-01-04 y 6 u / 480,00 / 2023-07-03; salen 5 u (declarado 450,00), que
consumen 4 u (300,00) y 1 u (480 × 1/6 = 80,00); Q conserva 5 u / 400,00. Entra en R una sola fila de
30 u (declarado 600,00): Σ salidas = 600,00, `exact`, W = 600 (P 150, Q 450). Unidades por salida:
u'_P = q(30 × 150 / 600, 8) = 7,5; u'_Q = 30 − 7,5 = 22,5. Dentro de Q: q(22,5 × 4/5, 8) = 18 y el
resto 4,5. Lotes de R, por fecha: 18 u / 300,00 / 2021-01-04; 7,5 u / 100,00 / 2022-05-02; 4,5 u /
80,00 / 2023-07-03. Coste recibido 480,00 = 100,00 + 380,00.

**Ejemplo T-E: residuo y divisas distintas.** Salida de un fondo en USD con valor declarado
1 100,00 USD el 2025-09-01; tipo del BCE `per_eur(USD)` = 1,1000 → 1 000,00 EUR. Dos entradas en EUR
el 2025-09-03: 600,00 y 395,00 → Σ 995,00 EUR; Δ = −5,00 EUR, ρ = 0,50 % ≤ 5 %: clase `cross`
(dudosa). Pesos en EUR: 600,00 y 395,00. Con un coste trasladado de 900,00 EUR: primera entrada
q(900 × 600 / 995, 4) = 542,7136; segunda 900 − 542,7136 = 357,2864. `residual` = −5,00 EUR; no se
realiza nada.

#### 6.8.7 Rentabilidad, valor y patrimonio

- **Piernas** (5.2): en 1 a N, de la salida a cada entrada i, valor m_i = reparto de m (valor de
  mercado del origen en la fecha de salida, como hoy) por los pesos con redondeo acumulado,
  `m_i = q(m × C_i / W, 4) − q(m × C_{i−1} / W, 4)`; en N a 1, de cada salida o a la entrada, su m_o.
  Fecha de la salida; el valor está **en tránsito** en la posición destino hasta la víspera de cada
  llegada, y la diferencia entre m_i y el valor de llegada es resultado del destino (como hoy).
  Ejemplo T-A con un precio de A de 18,00 el 2025-04-07: m = 2 160,00; m_B = 1 080,00, m_C = 630,00,
  m_D = 450,00.
- **TWR y XIRR**: con todas las patas dentro del ámbito, f = 0 (5.2): el traspaso no es un flujo ni
  cambia el denominador. En un ámbito que solo contiene parte de las patas (cuenta, instrumento,
  clase), las piernas que cruzan la frontera son flujos, igual que en un par.
- **Plusvalías**: ninguna realización. La página de instrumento y la lista de lotes muestran las
  fechas de adquisición originales.
- **Ingresos y gastos (5.10)**: los traspasos de valores no son categorizables; nada cambia.
- **Caché**: aceptar, deshacer o revertir invalida `daily_account_value` y `daily_flow` desde la
  fecha más antigua de las patas, en todas sus cuentas.

#### 6.8.8 En la importación

**Momento.** En el paso de traspasos de la vista previa (el que hoy propone pares, IMPORT_PROFILES
§ 15), que pasa a usar `find_transfer_groups` (6.8.11) para las patas **de valores**; las de
efectivo siguen con `propose_transfer_pairs`. Se recalcula en cada `resolve`.

**Universo.** Las filas de valores elegibles del fichero más los movimientos guardados elegibles
con `trade_date` en [fecha mínima − 2 × D, fecha máxima + 2 × D] (el doble, para ver los candidatos
de los candidatos), con el tope `MAX_PAIR_LOOKUP` que ya existe; al llegar al tope, sin propuestas de
valores y con `W_MATCH_TRUNCATED`. Al menos una pata de cada grupo es una fila del fichero; los
grupos solo de movimientos guardados se proponen en la pantalla (6.8.9), pero cuentan para decidir
la ambigüedad.

**Vista previa** (sección «Traspasos», 10): cada grupo como una tarjeta: la pata única (fecha,
cuenta, instrumento, unidades, valor y si es declarado o estimado) y la tabla de las patas del lado
múltiple (las mismas columnas y el peso en %), la suma, Δ y ρ, la clase en texto («Exacto», «Por
orden del fichero», «Dudosa: …») y los botones. Decisiones nuevas de `resolve`: `accept_group`,
`dismiss_group` y `revoke_group` (listas de `GroupKey`, ≤ 100 por petición) y `ack_group` (las de
`accept_group` dudosas que el usuario confirmó). «Aceptar todas las propuestas sin ambigüedad»
acepta las normales (pares y grupos) y nunca las dudosas. Una pata ambigua ofrece «Elegir» entre
sus opciones y **«Componer a mano»**: lista los `GROUP_MANUAL_CANDIDATES` candidatos más cercanos
de C(s) (misma entidad, ventana de 31 días de 4.2, sin el filtro de banda), con casillas para elegir
de 1 a `GROUP_MAX_LEGS`; la suma y la diferencia se recalculan al marcar; aceptar valida R con la
clase `manual` y exige `ack` si no es `exact`. Una propuesta sin decisión no cambia nada al
confirmar.

**Confirmación**, en la misma transacción que el lote:

1. se revalida cada grupo aceptado (patas guardadas aún elegibles, con las mismas unidades,
   valor, fecha, cuenta, instrumento y divisa que en la vista previa; clase igual o mejor); si no,
   409 `E_MATCH_STALE`, no se escribe nada y la vista previa se recalcula;
2. un **par** (|M| = 1) aceptado, de cualquier clase, se escribe como hoy, con `transfer_peer_id`
   (sin fila en `movement_match`);
3. un **grupo** (|M| ≥ 2) se escribe con sus filas ya como `transfer_out`/`transfer_in` y
   `transfer_peer_id` NULL, una fila `movement_match` `applied` de `kind = 'security_transfer'` con
   `import_batch_id` = el lote, sus filas de `movement_match_leg` con los pesos congelados y
   `original` (6.8.13); una pata guardada que tenía `cost_override` lo pierde (queda en `original`);
4. por cada grupo descartado cuyas patas existen tras confirmar, una fila `dismissed` con su
   `legs_key`;
5. invalidación de la caché (6.8.7); `ImportResult` cuenta `groups_applied` y `groups_dismissed`.

#### 6.8.9 Pantalla «Posibles traspasos»

La pantalla de 6.6.4 añade el tipo **`security`** (filtro `kind` = `all` | `transfer` | `charge` |
`security`) con las mismas secciones:

- **Universo**: las patas de valores elegibles guardadas con `trade_date` en [from − 31, to + 31];
  se cuentan con las demás para `SCAN_MAX`. Un grupo se lista si la fecha de su pata única está en
  [from, to]. Ventana y tolerancia de cada pata única según 6.8.5.
- **Secciones**: `proposals` (normales y dudosas, estas con su etiqueta y después de las normales),
  `ambiguous` (cada pata única con sus opciones, «búsqueda limitada» si procede, y «Componer a
  mano»), `applied` (grupos aplicados, de importación o de la pantalla, con su clase, Δ y el enlace a
  los lotes resultantes en la página de cada instrumento destino) y `dismissed`.
- **Acciones** (solo `admin`, `POST` con CSRF, `BEGIN IMMEDIATE` que revalida): aplicar un grupo
  (`GroupKey` y `ack`; si la clase o los valores calculados en el servidor difieren de los que vio
  el usuario, 409 `E_MATCH_STALE`), descartar, deshacer y volver a proponer. Aquí **todo**,
  también un par (|M| = 1), se guarda como `security_transfer` con sus patas, para deshacerlo con la
  misma regla; el motor trata igual un par por `transfer_peer_id` y un grupo de una pata.
- **Componer a mano** desde cualquier traspaso de valores sin pareja (también desde la ficha del
  movimiento): los `GROUP_MANUAL_CANDIDATES` candidatos más cercanos (misma entidad, ventana de 31
  días), selección de 1 a `GROUP_MAX_LEGS`, clase `manual`, `ack` obligatorio si no es `exact`.
- `viewer` ve todo sin botones; `guest` recibe el 403 genérico.

#### 6.8.10 Datos y migración

**`movement`**: columna nueva `transfer_value` (6.8.2).

**`movement_match`** (4.2) se amplía:

| Columna | Cambio |
| --- | --- |
| kind | CHECK IN (`transfer`, `charge`, `security_transfer`) |
| shape | nueva: TEXT NULL, CHECK IN (`one_to_many`, `many_to_one`) |
| quality | nueva: TEXT NULL, CHECK IN (`exact`, `near`, `estimated`, `cross`, `manual`): la clase con la que se aceptó o descartó |
| compare_currency | nueva: TEXT NULL, ISO 4217 |
| residual | nueva: TEXT(4) NULL: Δ en `compare_currency` (6.8.3), informativo |
| legs_key | nueva: TEXT NULL, 64 hex: SHA-256 de `"security_transfer:"` + los ids de todas las patas, de menor a mayor, separados por comas |

CHECK nuevos: `kind = 'security_transfer'` ⇔ (`shape`, `quality` y `legs_key` NOT NULL);
`kind = 'security_transfer'` ⇒ `second_id IS NULL AND action IS NULL`; `kind =
'security_transfer' AND status = 'applied'` ⇒ `compare_currency`, `residual` y `original` NOT NULL.
En un `security_transfer`, `first_id` es la pata única. Índices nuevos: `ux_match_group_applied
UNIQUE (first_id) WHERE kind = 'security_transfer' AND status = 'applied'` y
`ux_match_group_dismissed UNIQUE (first_id, legs_key) WHERE kind = 'security_transfer' AND status
= 'dismissed'`. Un descarte guarda solo `legs_key` (sin filas de patas): si una de sus patas
desaparece, deja de coincidir con nada y cae con su `first_id` (CASCADE).

**`movement_match_leg`** (nueva; solo para `security_transfer` aplicados):

| Columna | Tipo | Restricciones |
| --- | --- | --- |
| match_id | INTEGER | NOT NULL, FK → movement_match ON DELETE CASCADE |
| movement_id | INTEGER | NOT NULL, FK → movement ON DELETE RESTRICT (hay que deshacer o revertir antes; 6.8.13) |
| role | TEXT | NOT NULL, CHECK IN (`out`, `in`) |
| ordinal | INTEGER | NOT NULL, CHECK 0–12. 0 = la pata única; 1 … N, el orden del reparto (6.8.6) |
| weight | TEXT(4) | NOT NULL, CHECK > 0. Valor de comparación congelado (en la pata única, su propio valor, informativo) |
| value_source | TEXT | NOT NULL, CHECK IN (`declared`, `estimated`) |

Clave primaria (match_id, movement_id); `UNIQUE (match_id, ordinal)`; `ux_match_leg_movement
UNIQUE (movement_id)` (un movimiento está como mucho en un grupo aplicado, ahora también en SQL).
Reglas de aplicación: las patas cumplen R (6.8.1); `role` coherente con `shape` (ordinal 0 es `out`
en `one_to_many` e `in` en `many_to_one`; las demás, la contraria); un movimiento con
`transfer_peer_id` no está en `movement_match_leg`. Las dos tablas entran en `AUDITED_TABLES`, en la
exportación completa y en el borrado total.

**Migración** (bloque T; en la 0011 con la 0.1.0.dev6, o revisión propia si sale antes):
`ALTER TABLE movement ADD COLUMN transfer_value`; `movement_match` se reconstruye con
`batch_alter_table` (SQLite no cambia un CHECK en sitio) **conservando todas sus filas e ids**, con
las columnas, CHECK e índices nuevos; crea `movement_match_leg`. `downgrade`: por cada
`security_transfer` aplicado, restaura `cost_override` de las patas desde `original`; borra
`movement_match_leg`, las filas `security_transfer` y la columna `transfer_value`, y reconstruye
`movement_match` con el CHECK anterior. **Con pérdida**: los grupos vuelven a ser traspasos sin
pareja y se pierde el valor declarado; el test de CI comprueba que las filas `transfer` y `charge`
vuelven idénticas.

#### 6.8.11 Interfaces

Núcleo puro en `app/imports/transfer_groups.py` (sin base de datos; lo usan la vista previa y la
pantalla) y reparto de coste en `app/core/calc/transfers.py` (puro):

```python
GroupShape = Literal["one_to_many", "many_to_one"]
GroupQuality = Literal["exact", "near", "estimated", "cross", "manual"]
ValueSource = Literal["declared", "estimated"]


@dataclass(frozen=True)
class SecurityLeg:  # pata de valores elegible (6.8.1), ya filtrada
    ref: MatchSideRef
    out: bool
    account_id: int
    institution_id: int
    instrument_id: int | None  # None: fila de la vista previa con instrumento aún sin resolver
    trade_date: date
    units: Units  # con signo
    value: Money
    value_source: ValueSource
    currency: str
    value_base: Money | None  # q(·, 2) con el FX de trade_date; None si falta
    order: tuple[int, int, int] | None  # (lote o fichero, hoja, posición); None = sin orden de fila
    max_days: int
    tolerance_pct: Decimal  # D y τ de 6.8.5 (solo cuentan los de la pata única)


@dataclass(frozen=True)
class GroupKey:  # identifica un grupo en un lote o en la pantalla
    shape: GroupShape
    single: MatchSideRef
    many: tuple[MatchSideRef, ...]  # 1–12, en orden


@dataclass(frozen=True)
class GroupProposal:
    key: GroupKey
    quality: GroupQuality
    doubtful: bool
    by_row_order: bool
    compare_currency: str
    weights: tuple[Money, ...]  # en el orden de key.many
    residual: Money
    residual_pct: Decimal
    days: int  # Δ, ρ en %, máx. |Δ días|


@dataclass(frozen=True)
class AmbiguousSingle:
    single: MatchSideRef
    options: Sequence[GroupProposal]  # ≤ AMBIGUOUS_SHOWN
    limited: bool  # agotó GROUP_NODE_BUDGET_LEG


@dataclass(frozen=True)
class GroupResult:
    proposals: Sequence[GroupProposal]
    ambiguous: Sequence[AmbiguousSingle]
    truncated: bool
    nodes: int  # truncated: se superó GROUP_NODE_BUDGET; nada propuesto


def find_transfer_groups(
    legs: Sequence[SecurityLeg],
    *,
    dismissed: AbstractSet[str] = frozenset(),  # legs_key descartados
    dismissed_keys: AbstractSet[GroupKey] = frozenset(),  # descartes del lote
    taken: AbstractSet[MatchSideRef] = frozenset(),
    require_file_side: bool = False,
) -> GroupResult:
    ...
    # pura y determinista; sin float; respeta todos los presupuestos de 6.8.1


def group_relation(
    single: SecurityLeg, many: Sequence[SecurityLeg], *, manual: bool = False
) -> GroupProposal | str: ...  # str = código de error
def legs_key(movement_ids: Iterable[int]) -> str: ...
def candidates_for(
    single: SecurityLeg, legs: Sequence[SecurityLeg], *, limit: int = GROUP_MANUAL_CANDIDATES
) -> Sequence[SecurityLeg]: ...


# app/core/calc/transfers.py
@dataclass(frozen=True)
class TransferGroup:  # grupo aplicado, tal como lo lee el Ledger
    match_id: int
    shape: GroupShape
    single_id: int
    many: tuple[tuple[int, Money], ...]  # (movement_id, weight) por ordinal


def split_one_to_many(
    fragments: Sequence[Fragment],
    ins: Sequence[tuple[Units, Money]],  # (u_i, w_i) por ordinal
    units_out: Units,
) -> list[list[tuple[Units, Money, date]]]: ...
def merge_many_to_one(
    outs: Sequence[tuple[Units, Money, Sequence[Fragment]]],  # (u_o, w_o, F_o)
    units_in: Units,
) -> list[tuple[Units, Money, date]]: ...  # ordenados por fecha
def split_by_weights(total: Money, weights: Sequence[Money], scale: int = 4) -> list[Money]:
    ...
    # redondeo acumulado; Σ = total exacto


def insert_by_date(queue: list[Lot], new: Sequence[Lot]) -> None: ...  # inserción estable, 6.8.6


class MatchOriginalGroupLeg(BaseModel):  # pydantic, extra="forbid"
    id: int
    cost_override: Money | None


# MatchOriginal (8.2) gana: group: list[MatchOriginalGroupLeg] = []   # 0 o 2–13 elementos
# MatchService (8.2) gana: apply_group(key, ack, actor), dismiss_group(key, actor),
#   compose_candidates(single_id) -> Sequence[MatchSideView]; undo y restore sirven para los tres kind.
# MatchError gana: E_GROUP_NEEDS_ACK, E_GROUP_INVALID (relación no cumplida, más de 12 patas,
#   otra entidad o divisa sin tipo), E_GROUP_MISMATCH (ρ > GROUP_MANUAL_MAX_PCT en un grupo manual).
```

Avisos y códigos: `W_TRANSFER_GROUP_INVALID` (6.8.6), `W_GROUP_SEARCH_LIMITED` (una pata con
«búsqueda limitada»), `W_MATCH_TRUNCATED` y `W_SCAN_TRUNCATED` (ya existen), `E_GROUP_NEEDS_ACK`
(400), `E_GROUP_INVALID` (409), `E_GROUP_MISMATCH` (409), `E_MATCH_STALE` y `E_MATCH_NOT_ELIGIBLE`
(409, ya existen).

#### 6.8.12 Rutas

| Método | Ruta | Uso | Nivel |
| --- | --- | --- | --- |
| POST | `/import/{batch_id}/resolve` | Gana `accept_group`, `dismiss_group`, `revoke_group`, `ack_group` y `composed_group` (las de `accept_group` compuestas a mano, clase `manual`, 6.8.9) (listas de `GroupKey` serializado, ≤ 100); `accept_all_matches` no incluye dudosas | A |
| GET | `/import/{batch_id}/groups/compose` | Fragmento HTMX de «Componer a mano». Consulta: `single` (referencia de fila o id) | A |
| GET | `/transfers/candidates` | `kind` gana `security` | V |
| POST | `/transfers/groups/apply` · `/transfers/groups/dismiss` | Cuerpo: `key` (`GroupKey`) y, en `apply`, `ack` (0/1). 400 `E_GROUP_NEEDS_ACK`; 409 `E_MATCH_STALE`, `E_MATCH_NOT_ELIGIBLE`, `E_GROUP_INVALID`, `E_GROUP_MISMATCH` | A |
| GET | `/transfers/groups/compose` | Fragmento de «Componer a mano». Consulta: `single` (id de movimiento) | A |
| POST | `/transfers/matches/{id}/undo` · `/restore` | Ya existen; sirven también para `security_transfer` | A |

`GroupKey` serializado: `<shape>:<single>:<m1>,<m2>,…`, con cada referencia como id decimal o
`s<hoja>r<fila>`; ≤ 400 caracteres, de 1 a 12 referencias en `many`, sin repetidos; si no, 400
`E_BODY_INVALID` sin eco. Las rutas de alta y edición de movimientos aceptan `transfer_value`.

#### 6.8.13 Aplicar, deshacer, revertir, proteger y auditar

- **`original`** de un `security_transfer`: `group` = cada pata con su `id` y el `cost_override`
  que tenía (NULL casi siempre); `legs` vacío.
- **Deshacer**: borra las filas de `movement_match_leg` y la de `movement_match`, restaura los
  `cost_override` y, desde la pantalla, crea un descarte con el mismo `legs_key`. Propiedad que se
  prueba: aplicar y deshacer deja `movement` igual columna a columna (salvo `updated_at`).
- **Revertir un lote X**: además de 6.6.5, `E_BATCH_HAS_MATCHES` si un `security_transfer` aplicado
  no creado por X tiene alguna pata de X; los creados por X se deshacen (las patas de otros lotes
  recuperan su `cost_override`) y se borran sin dejar descartes, antes de borrar los movimientos de
  X (la FK `RESTRICT` de `movement_match_leg` lo exige).
- **Protección**: mientras un movimiento esté en un grupo aplicado, `ManualMovements.delete`, el
  emparejamiento manual y los cambios de `account_id`, `instrument_id`, `type`, `trade_date`,
  `units`, `currency`, `transfer_value`, `cost_override` o `transfer_peer_id` dan 409
  `E_MOVEMENT_HAS_MATCH`; el precio, la descripción y la fecha valor se pueden cambiar (el peso está
  congelado). La lista de movimientos los marca con la etiqueta «vinculado».
- **Auditoría**: `match.apply`, `match.undo`, `match.dismiss` y `match.restore` con
  `detail` = `{"kind": "security_transfer", "shape", "quality", "legs": <número>, "movement_ids",
  "origin", "batch_id"}`: solo ids, enumeraciones y recuentos, **nunca** valores, pesos, residuos,
  unidades ni nombres. Los logs, igual.

#### 6.8.14 Ejemplo de detección (a mano; fichero inventado; será test)

Perfil `transactions` con τ = 0,5 y D = 10; una cuenta de fondos de una entidad; todos los valores
declarados y en EUR. Filas del fichero, en este orden:

| Fila | Tipo | Fondo | Fecha | Valor declarado |
| --- | --- | --- | --- | --- |
| r1 | `transfer_in` | F | 2025-06-11 | 1 000,00 |
| r2 | `transfer_in` | G | 2025-06-11 | 500,00 |
| r3 | `transfer_out` | E | 2025-06-09 | 1 500,00 |
| r4 | `transfer_in` | F | 2025-06-11 | 1 000,00 |
| r5 | `transfer_in` | H | 2025-06-11 | 500,00 |
| r6 | `transfer_out` | K | 2025-06-09 | 1 500,00 |

1. **Con orden de fila**: B(r3) = {r1, r2} (se detiene al principio del fichero), Σ 1 500,00,
   `exact` → elegida por orden del fichero. B(r6) = {r4, r5} (se detiene en r3), `exact` → elegida.
   No se solapan: **dos propuestas normales** «por orden del fichero».
2. **Sin orden de fila** (los mismos datos como altas manuales, en la pantalla): r3 tiene cuatro
   soluciones `exact` de dos patas ({r1, r2}, {r1, r5}, {r4, r2}, {r4, r5}) y ningún bloque →
   **ambigua** con 4 opciones; r6, igual. Aceptar {r1, r2} para r3 y recalcular deja a r6 con una
   sola solución, {r4, r5} → propuesta normal.
3. **Variante con diferencia**: r5 declara 492,50. Con orden de fila, B(r3) sigue `exact` y se
   propone. B(r6) = {r4, r5} suma 1 492,50: Δ = −7,50, ρ = 0,50 % ≤ τ → `near`, no `exact`, así que
   se busca: hay soluciones `exact` ({r1, r2} y {r4, r2}) → r6 **ambigua** con esas dos y el
   bloque. Tras aceptar r3 = {r1, r2}, r6 solo tiene {r4, r5}, `near` con dos patas → propuesta
   **dudosa** («diferencia de 0,50 %»), que exige `ack`.
4. **Valor estimado**: un par guardado antes de esta versión, sin `transfer_value`: salida 10 u ×
   98,70 = 987,00 y entrada 20 u × 49,90 = 998,00; Δ = 11,00, ρ = 1,11 % ≤ 5 % → `estimated`,
   **dudosa**. Con esos mismos importes como valores declarados y τ = 0,5 no habría propuesta.
5. **Divisas distintas**: el ejemplo T-E → `cross`, dudosa.
6. **Límites**: con ρ exactamente 5,00 % en `estimated` hay propuesta y con 5,01 % no; con 13
   entradas que solo cuadran todas juntas no hay solución (más de `GROUP_MAX_LEGS`); una entrada
   11 días después de la salida con D = 10 no es candidata.

#### 6.8.15 Criterios de aceptación del bloque T

Se cumplen todos antes de publicar el bloque, vaya con la 0.1.0.dev6 o antes (fila 8c-T de 13):

- T1) **Migración**: `upgrade` y `downgrade` sin errores sobre una base vacía y sobre la de la demo;
  tras `upgrade`, todas las filas de `movement_match` siguen con el mismo id y contenido; los CHECK
  rechazan un `security_transfer` sin `shape`, `quality` o `legs_key`, uno con `second_id` o
  `action`, un `transfer_value` ≤ 0, una pata con `ordinal` 13 y un movimiento en dos grupos
  aplicados; `downgrade` deja `transfer` y `charge` idénticos y restaura `cost_override`.
- T2) **Valor declarado**: un fichero `transactions` inventado con traspasos de valores con importe
  sin signo guarda `transfer_value` en valor absoluto y `amount` = 0; sin importe, NULL; las demás
  filas no cambian (comparación columna a columna con la 0.1.0.dev5 para cada perfil de
  `demo/profiles/`).
- T3) **Reparto de coste**: los ejemplos T-A, T-B, T-C y T-E pasan con igualdad exacta (cada lote,
  unidades a 8 decimales y coste a 4) y la venta de 50 u de T-B da 550,00; propiedades (hypothesis,
  ≥ 1 000 casos con lotes, grupos de 2 a 12 patas y pesos generados): Σ coste recibido = Σ coste
  consumido, exacto; Σ unidades de los lotes de cada entrada = sus unidades; por fecha de
  adquisición, Σ coste recibido = Σ coste de los fragmentos de esa fecha; ninguna plusvalía
  realizada; la cola de cada posición queda ordenada por fecha; el ejemplo de 5.4 da lo mismo que
  antes.
- T4) **Rentabilidad**: con todas las patas en el hogar, el grupo no crea flujos externos del hogar
  (I_d y O_d no cambian al aplicarlo frente a no tener esos movimientos) y el valor del hogar solo
  cambia, frente a esa referencia, por el valor en tránsito entre la salida y las llegadas;
  `ΔV = S + R + X` exacto en todos los meses; el valor en tránsito de T-A es 1 080,00 / 630,00 /
  450,00.
- T5) **Detección**: `find_transfer_groups` reproduce exactamente los seis casos de 6.8.14; tests
  unitarios de cada regla por separado (entrada un día antes de la salida, D y D + 1 días, entidad
  distinta con dos patas y par entre entidades, divisa sin tipo de cambio, un céntimo por pata
  frente a dos, τ y τ + 0,01 %, `GROUP_MAX_LEGS` y uno más, pata con `transfer_peer_id`, en un grupo
  aplicado o de conciliación, `legs_key` descartado). Propiedades (≥ 1 000 casos): cada propuesta
  cumple R y su clase; cada pata está en como mucho una propuesta; el resultado no depende del orden
  de entrada de las patas; con orden de fila y bloques exactos sin solaparse, cada salida recibe su
  bloque.
- T6) **Presupuesto**: con 2 000 patas generadas (incluidos casos adversos: 24 candidatos de valores
  iguales, potencias de dos, todos en la misma fecha) la búsqueda nunca visita más de
  `GROUP_NODE_BUDGET` nodos (contador `GroupResult.nodes`), termina en < 1 s en el equipo de
  referencia y, si se supera el presupuesto, no propone nada y da `W_MATCH_TRUNCATED`; una pata que
  agota `GROUP_NODE_BUDGET_LEG` sale con «búsqueda limitada».
- T7) **Ventana**: en la importación, un perfil sin `max_days` usa 10 y uno con 15 usa 15; en la
  pantalla, una pata de un lote cuyo perfil tiene 15 encuentra una entrada a 12 días y un alta
  manual no (usa 10); la detección de efectivo de 6.6 sigue con 5 días (los criterios de la fase 7
  siguen pasando).
- T8) **Vista previa**: con el fichero de 6.8.14 se ven las dos tarjetas «por orden del fichero»;
  «Aceptar todas» acepta las normales y no las dudosas; aceptar una dudosa sin `ack` da 400
  `E_GROUP_NEEDS_ACK`; «Componer a mano» ofrece como mucho 50 candidatos de la misma entidad y
  rechaza 13 patas y un ρ de 10,01 % (`E_GROUP_MISMATCH`); confirmar sin aceptar nada deja los
  movimientos idénticos a los de la 0.1.0.dev5 salvo `transfer_value`; aceptar y confirmar escribe
  un `security_transfer` con sus patas, pesos y `residual`, y los pares siguen con
  `transfer_peer_id`; una pata guardada modificada entre la vista previa y la confirmación da
  `E_MATCH_STALE` sin escribir nada.
- T9) **Pantalla**: con los datos de 6.8.14 importados sin aceptar nada, `kind=security` lista lo
  mismo; aplicar, descartar (no reaparece al recargar), deshacer (queda descartado) y volver a
  proponer funcionan; un par aplicado desde la pantalla es un `security_transfer` de una pata y da
  las mismas cifras que el mismo par con `transfer_peer_id`.
- T10) **Revertir y proteger**: revertir el lote que creó un grupo deja las patas de otros lotes como
  estaban (incluido `cost_override`) y ninguna fila en `movement_match_leg`; revertir un lote con
  una pata en un grupo creado desde la pantalla da `E_BATCH_HAS_MATCHES`; borrar o cambiar unidades,
  fecha, tipo, instrumento, cuenta, divisa o `transfer_value` de una pata da `E_MOVEMENT_HAS_MATCH`;
  cambiar su precio o su descripción funciona y no cambia el reparto.
- T11) **Datos ya importados**: un traspaso sin `transfer_value` solo aparece en propuestas dudosas
  `estimated`; al teclear su `transfer_value`, la misma pareja pasa a `exact` o `near`.
- T12) **Niveles y peticiones**: el test parametrizado de §9 incluye las rutas nuevas; `guest`
  recibe el 403 genérico en todas (también fragmentos); `viewer` ve sin botones y recibe 403 en los
  `POST`; todo `POST` sin CSRF recibe 403; un `GroupKey` mal formado, con más de 12 patas, con
  repetidos o de más de 400 caracteres da 400 sin eco.
- T13) **Privacidad**: con valores centinela en unidades, valores declarados, residuos y nombres de
  fondos, nada aparece en logs, `audit_log`, mensajes de error ni MQTT; cada acción deja su fila
  `match.*` con exactamente las claves de 6.8.13.
- T14) **Frontend**: ninguna plantilla nueva contiene `style=`, `x-html` ni `hx-on`; la CSP no
  cambia; las dudosas llevan la etiqueta de texto «Dudosa» y su motivo (no solo color); axe-core
  sin infracciones graves ni críticas en la vista previa con grupos, «Componer a mano» y «Posibles
  traspasos»; catálogos es/en con 0 cadenas sin traducir; la documentación de usuario (es/en)
  explica los traspasos 1 a N, las dudosas, el residuo y cómo teclear el valor declarado.
- T15) Revisión del agente `seguridad` (amenazas 27 y 28 de 14.1) y del agente `revisor`; entrada en
  `CHANGELOG.md` en la versión en que salga.

#### 6.8.16 Fuera de alcance y pendiente (abierto)

- Grupos N a M (varias salidas con varias entradas a la vez) y grupos de más de una pata entre
  entidades distintas (un par entre entidades sí se admite).
- Recuperar el valor declarado de traspasos ya importados sin teclearlo (reimportar no sirve por la
  deduplicación; una «actualización de campos desde el fichero» sería otra función).
- Repartir el coste con otro criterio (por ejemplo, lotes enteros a cada entrada cuando las unidades
  coinciden con los lotes de origen): por fecha, el resultado agregado es el mismo.
- **IMPORT_PROFILES § 15**: actualizar el valor por defecto de `max_days` (5 → 10, solo
  `transactions`) y decir que el `amount` de un traspaso de valores se guarda como valor declarado.
  Ese documento no se ha editado en esta especificación.
- **[V]** que el importador escribe los movimientos en el orden de las filas y cómo trata hoy el
  `amount` de un traspaso de valores (6.8.2, 6.8.4).

## 7. Precios

### 7.1 Cliente de red

Además del cliente de precios hay un destino aparte, **solo a petición de un administrador**: la
descarga del catálogo de perfiles (6.5, «Buscar perfiles nuevos»), con su propio `GuardedHttpClient`
cuya lista blanca es únicamente `raw.githubusercontent.com` y las mismas garantías. No se programa ni
se hace al arrancar, y no envía más que el `GET`.

- Cada proveedor implementa `PriceProvider` (ver 8.3) y declara en código sus hosts permitidos.
  Un cliente HTTP común (`httpx` con transporte propio, `trust_env=False`, certificados
  verificados) aplica la lista blanca (esquema `https`, host exacto, puerto 443, sin seguir
  redirecciones fuera de la lista), un tiempo máximo de 15 s por petición, 3 reintentos con
  espera exponencial, un retardo aleatorio entre consultas y un tamaño de respuesta máximo de
  5 MiB. Envía un `User-Agent` genérico sin versión y no guarda cookies ni identificadores.
  **Solo envía ISIN, ticker, el identificador del instrumento en ese proveedor
  (`provider_symbol`, que deriva de ellos), divisa, fechas y, si el proveedor la exige, la clave
  de API del usuario en el parámetro o cabecera que el proveedor declara en código; nada más:
  ni posiciones, ni importes, ni datos personales** (decisión 32, aprobada por el mantenedor;
  `CLAUDE.md` se actualiza en ese sentido). Antes de
  enviarlos, el ISIN se valida con su dígito de control (ISO 6166), el ticker con
  `^[A-Z0-9.^=-]{1,20}$` y `provider_symbol` con `^[A-Za-z0-9._-]{1,40}$` (va como segmento de
  ruta codificado); los parámetros los codifica `httpx`, nunca se concatenan. La clave de API se
  marca como secreto en el cliente: se envía preferentemente en cabecera; si el proveedor la
  exige en la consulta, el cliente la añade al final y **redacta** URL y cabeceras antes de
  cualquier registro; nunca forma parte de la ruta. Los loggers `httpx` y `httpcore` se fijan en
  `WARNING` (en `INFO`, `httpx` registra la URL completa). Los cuerpos de error del proveedor no se
  registran ni se muestran. Ningún otro módulo
  puede abrir conexiones de red (regla de semgrep), con las excepciones cerradas de `app/ha` (solo
  en modo add-on): la conexión MQTT al broker que indica el Supervisor, la petición
  `GET http://supervisor/services/mqtt` con `SUPERVISOR_TOKEN` para obtener sus credenciales
  (Caudal no consulta la API de HA; 9.1). Esas URL son constantes literales en código, el host es solo `supervisor` y no pasan por
  `GuardedHttpClient` (THREAT_MODEL SUP-1).
- Cada proveedor se puede desactivar por separado y hay un interruptor global.

### 7.2 Proveedores, resolución y respaldo

Decisión del mantenedor (2026-12-20): la obtención **automática y diaria** de precios debe ser
posible para fondos (por ISIN), ETF, ETC y acciones, sin introducir precios a mano.

- **Varios proveedores enchufables** tras `PriceProvider`, en un **registro estático** en código
  (`PROVIDERS: tuple[type[PriceProvider], ...]` en `app/prices/registry.py`; prohibidos
  `importlib`, `entry_points`, `__import__` y cualquier carga desde `/data`; THREAT_MODEL PRE-E2).
  Cada uno declara su id, sus hosts, las clases de instrumento que cubre (`kinds`), si es oficial
  (API documentada con condiciones de uso que permiten este uso) o no, si exige clave de API, su
  **presupuesto de peticiones por día** y cuánto histórico ofrece. **Ninguna URL es
  configurable**; añadir un proveedor es un PR revisado por el agente `seguridad`.
- **Activación**: todos desactivados por defecto salvo `ecb`. Activar uno no oficial muestra un
  aviso (qué se envía, que puede dejar de funcionar y que el usuario es responsable de respetar
  sus condiciones de uso) y exige marcar «entiendo». Activar uno con clave avisa de que «este
  proveedor sabrá qué instrumentos tienes y lo asociará a tu cuenta» y pide la clave. Hay un
  interruptor global.
- **Un proveedor principal por instrumento** (THREAT_MODEL D-19, PRE-I3): cada instrumento
  consulta solo su fuente de prioridad 1, que se elige con el primer proveedor activo de su `kind`
  en `provider_priority_default` (o el que escoja el administrador). Los respaldos (prioridad
  2–9) son **opcionales y explícitos**: solo existen si un administrador los añade a ese
  instrumento. Así ningún proveedor aprende la cartera completa sin que el usuario lo decida.
- **Resolución ISIN → identificador del proveedor**, guardada en `instrument_price_source`: al
  crear un instrumento con `pricing = 'auto'`, al añadir una fuente o a petición, Caudal llama a
  `resolve()` **solo del proveedor de esa fuente** (envía solo el ISIN o el ticker). Los
  candidatos se muestran al administrador con nombre, divisa y último precio devueltos (texto no
  confiable, escapado), y **el administrador confirma siempre el primer emparejamiento**
  (`confirmed_at`), aunque haya una sola coincidencia; un cambio posterior del identificador lo
  vuelve a pedir (PRE-T4). El primer precio de una fuente nueva se compara además con el último
  conocido de otra fuente o del fichero de posiciones: si difiere más de un 25 %, queda en
  `needs_review`.
- **Respaldo**: para cada fecha se usa la fuente principal; un respaldo explícito solo se
  consulta para las fechas que la principal no da o si falla. Tras 5 fallos seguidos, la fuente
  se marca con aviso en la pantalla del instrumento y se reintenta con espera exponencial entre
  días. Un **401 o 403** del proveedor **desactiva ese proveedor** (`provider.disabled_auth` en
  `audit_log`) y avisa en la interfaz, sin reintentar en bucle (PRE-S1).
- **Clave de API** opcional del usuario por proveedor, guardada como secreto en
  `/data/provider_keys.json` (4.2, `setting`): nunca en la base de datos, ninguna exportación, los
  logs, `audit_log` ni las respuestas HTTP; campo de solo escritura; alta y cambio con `A+R`;
  sustituirla sobrescribe sin historial y prueba la conexión.
- **Proveedores de la 1.0**: `ecb` (tipos de cambio; oficial; activo por defecto), `yahoo` (fondos,
  ETF, ETC y acciones; no oficial; desactivado por defecto; da poco histórico en algunos
  instrumentos [V]; puede quedar «solo a mano» con `providers_manual_only`) y `eodhd` (EOD
  Historical Data: API oficial con la clave del usuario; fondos como `ISIN.EUFUND`, ETF, ETC y
  acciones; desactivado por defecto; adoptado para fondos tras la evaluación de 7.3, con un
  100 % de la muestra resuelto: `docs/providers/README.md` y DECISIONS). **Los proveedores concretos para fondos por ISIN se eligen en la
  fase 2** con el procedimiento de 7.3; el diseño admite tanto proveedores con clave de API del
  usuario y plan gratuito como fuentes no oficiales de webs públicas.
- **Siempre disponibles**, con o sin proveedores: precio manual, precio de los ficheros de
  posiciones (`positions.prices: store`), perfiles `kind: prices` (6.4) y el CSV de formato fijo.

### 7.3 Elección de proveedores para fondos (tarea de la fase 2)

Antes de implementar un proveedor de fondos, el agente `backend` (con `seguridad`) prepara una
evaluación que queda en `docs/DECISIONS.md`:

1. **Candidatos**: al menos tres, de clases distintas (API con clave del usuario y plan gratuito
   —p. ej. EOD Historical Data, sin verificar—, fuente no oficial de una web pública, feed
   comunitario regional).
2. **Cobertura**: con una **muestra pública** de 60 ISIN de fondos UCITS de distintas gestoras,
   países de registro y clases (renta variable, fija, monetarios, mixtos), elegida de listados
   públicos y **sin relación con las carteras del mantenedor**: porcentaje de ISIN resueltos, con
   precio de ayer o anteayer y con ≥ 1 año de histórico. La muestra se versiona en
   `docs/` (son identificadores públicos). El mantenedor puede repetir la prueba en local con sus
   ISIN e informar solo del porcentaje.
3. **Condiciones de uso**: permiten el uso personal automatizado (cita del apartado y fecha de
   consulta); cuota diaria compatible con 100 instrumentos.
4. **Estabilidad**: API documentada o versionada; para fuentes no oficiales, formato de respuesta
   estructurado (JSON o CSV, nunca análisis de HTML con selectores frágiles si hay alternativa);
   prueba de 14 días seguidos sin fallos.
5. **Privacidad**: solo se envían los datos de 7.1; sin cookies ni registro obligatorio (salvo la
   clave de API).

Umbral para adoptar un proveedor de fondos: cobertura ≥ 80 % de la muestra, condiciones
compatibles y 14 días sin fallos. Se pueden adoptar varios (uno con clave y otro no oficial como
respaldo). Si ninguno llega al umbral, se adopta el mejor con aviso de cobertura y se mantiene la
vía de los ficheros de posiciones y los perfiles de precios.

### 7.4 CSV de precios de formato fijo y validación

- **CSV de precios de formato fijo** (`source = 'csv'`; formato nativo, sin perfil):
  - UTF-8 (con o sin BOM), separador `;`, comillas `"` opcionales y salto de línea LF o CRLF.
  - Primera fila de cabecera exactamente `instrument;date;price;currency`.
  - `instrument`: ISIN (con dígito de control válido) o ticker (`^[A-Z0-9.^=-]{1,20}$`) de un
    instrumento existente; si no existe, error de fila (no se crean instrumentos desde este
    fichero).
  - `date`: `AAAA-MM-DD`; `price`: punto decimal, sin separador de miles y > 0, con el analizador
    de 4.1; `currency`: ISO 4217, igual a la del instrumento.
  - Límites: 20 MiB y 100 000 filas. Pasa por la misma vista previa y se puede revertir
    (`price.import_batch_id`). La precedencia de 4.2 se mantiene: no sobrescribe precios
    manuales.
- Validación de respuestas: esquema estricto, precio > 0 y finito (con el analizador de números
  de 4.1), fechas dentro del rango pedido y no futuras, y divisa igual a la del instrumento. Una
  variación de más del **25 %** respecto al precio anterior se guarda marcada `needs_review`: no
  se usa para valorar hasta que el usuario la acepta y, mientras tanto, se sigue usando el precio
  anterior con el aviso `stale_price` (THREAT_MODEL PRE-T3; columna `price.needs_review`).

### 7.5 Tarea diaria

- APScheduler, `daily_job_time` en la zona configurada, con una ventana aleatoria y tiempo máximo
  total, fuera del hilo de peticiones: tipos de cambio → precios de los instrumentos con
  `pricing = 'auto'`, fuente confirmada y **posición abierta o `watch = 1`** (PRE-I3), por su
  fuente principal y, solo para huecos, sus respaldos explícitos (descarga incremental, recarga
  de los 5 últimos días hábiles para recoger correcciones y, en las fuentes nuevas, descarga del
  histórico hasta la fecha del primer movimiento; si después se importan movimientos más antiguos
  y el precio más antiguo de esa fuente queda a más de 7 días del primer movimiento, la misma
  petición del día pide desde el primer movimiento, 0.1.0.dev9). **Tipos de cambio**: las divisas que se
  descargan son las de los instrumentos y las cuentas **y además** las de los movimientos, los
  bienes y los préstamos (distintas de EUR). El histórico se rellena desde la fecha más antigua
  entre el primer movimiento, la adquisición de un bien y la firma de un préstamo, **10 días antes**
  (para tener un dato ≤ d en festivos y fines de semana, 4.2) y nunca antes del 1999-01-04 (primer
  dato del BCE); todo dentro del mismo presupuesto del proveedor `ecb`. La tarea hace como máximo **una petición por instrumento,
  proveedor y día** (más los reintentos; lo que haya pedido un botón no cuenta, 1.1.2) y sin superar el presupuesto diario del proveedor
  (PRE-D2); si no alcanza, van primero los instrumentos con el **último precio más antiguo** (los
  que nunca tuvieron precio, antes) y, a igualdad, los de más valor, sin revelarlo al proveedor:
  con un plan pequeño (p. ej. 20 peticiones al día) todos acaban teniendo su turno y, como cada
  petición trae todo el rango desde el último precio, no se pierde ningún día (0.1.0.dev9)
  → reconstrucción de la caché → publicación MQTT → purgas
  (`import_row` caducadas, sesiones, auditoría). Es idempotente; un fallo de red no detiene el
  resto y queda en el estado de la tarea (`RefreshReport`).
- Botones de descarga manual (`POST /prices/refresh`, administrador) con la misma lógica, también
  los proveedores «solo manual»: «Descargar todos los precios» (cuerpo vacío; en Cartera y en
  Ajustes > Proveedores de precios) consulta todos los instrumentos; «Descargar los precios de este
  instrumento» (`{"instrument_id": n}`, en la ficha del instrumento; 404 si no existe) consulta solo
  ese, sin los tipos de cambio (los traen el botón de todos y la tarea diaria). Cada botón, como mucho una vez cada 5 minutos (`E_REFRESH_TOO_SOON`,
  429): un límite para el de todos y otro por instrumento. Desde la 1.1.2 un botón vuelve a
  preguntar lo ya preguntado hoy, porque el precio puede haberse publicado después; en ese caso deja sin gastar las
  peticiones que la tarea diaria necesita todavía, también la del BCE, si la tarea de hoy no ha corrido ya (tras un
  reinicio lo dice su hora). La primera petición del día de un instrumento no tiene reserva: con un plan pequeño, un
  «Descargar todos» por la mañana puede gastar lo de la tarea. Varios fallos de una fuente en un día cuentan como uno. El presupuesto diario del proveedor y la espera tras varios fallos se
  aplican igual. `RefreshReport.asked` cuenta las peticiones y `not_asked` dice, por proveedor, por qué no se le preguntó:
  `disabled`, `waiting` (espera tras fallos) o `kept` (reservado para la tarea). El `RefreshReport` añade
  `instruments` (instrumentos consultables: precio automático, fuente confirmada y activa, posición
  abierta o seguimiento) para que la interfaz explique una descarga vacía.
- «Descargar todo el histórico» (`{"history": true}`, sin `instrument_id`: 400 si van juntos; en
  Ajustes > Proveedores de precios; 0.1.0.dev9): una descarga puntual pedida por el administrador
  que, además de los instrumentos de siempre, consulta los que ya **no tienen posición ni
  seguimiento pero sí movimientos**, en **años naturales completos** (del 1 de enero del año del
  primer movimiento al 31 de diciembre del año del último, sin pasar de hoy), para que la evolución
  pasada sea completa sin que el proveedor sepa cuándo se compró ni cuándo se vendió; un rango vacío
  (ya descargado, o fuera del histórico del plan) no gasta petición. Es la única excepción a PRE-I3 y solo ocurre al pulsarla. No
  aplica la regla de una petición por instrumento y día (gasta una más si la tarea ya corrió hoy),
  pero sí el presupuesto diario y el límite de 5 minutos del botón de todos. Pensada para hacerla
  mientras el plan del proveedor permita un histórico largo.
- **Huecos para el respaldo** (1.1.2): si la principal responde, son huecos los días hábiles hasta el anterior a hoy que no ha
  dado. Antes no lo era ninguno posterior a su última cotización, y una principal atrasada dejaba el instrumento sin precios.
  Cuando la principal los da, su precio sustituye al del respaldo. Los días posteriores al último precio de cualquier
  fuente se vuelven a pedir al respaldo cada día, porque también puede ir atrasado; de los anteriores, lo que no tenía es un
  festivo y no se pide más.
- **Estado en Carteras** (`app/prices/state.py`): `none`, `off` (el proveedor de todas sus fuentes confirmadas está
  desactivado), `pending`, `failing`, `late` (responde, pero el último precio pasa de `stale_price_days`), `ok` y `manual`. El
  Resumen avisa de los instrumentos con posición en `off`.
- Sin red o con todos los proveedores desactivados, la aplicación funciona igual con precios
  manuales y avisos de precio antiguo.

### 7.6 Índices de precios de vivienda (fase 8c, 0.1.0.dev6)

Tres fuentes oficiales de series públicas, implementadas como `IndexProvider` (8.4 quater) en un
**registro estático** propio (`INDEX_PROVIDERS` en `app/prices/indices/registry.py`, con las mismas
prohibiciones de carga dinámica que 7.2), detrás del mismo `GuardedHttpClient` (7.1: lista blanca,
`https`, puerto 443, sin redirecciones fuera de la lista, 15 s, 3 reintentos, `User-Agent` genérico,
sin cookies). **Todas desactivadas por defecto**; se activan una a una en Ajustes → Proveedores
(entran en `providers_enabled`) y respetan el interruptor global `prices_auto`. Son oficiales y sin
clave: al activar se muestra qué se envía y que la fuente verá la IP.

**Qué se envía: solo el identificador de la tabla o del conjunto de datos y parámetros de formato
fijos en código.** Caudal descarga la tabla completa y filtra en local las series que usa, así que
ninguna petición lleva país, región, tipo de vivienda ni identificador de serie (mejora sobre el
diseño, que preveía enviar el de la serie; DECISIONS). URL, rutas y formatos son constantes; ninguno
es configurable.

| Fuente (`id`) | Host (lista blanca) | Petición (constante) | Formato | Código de serie en Caudal | Respuesta máx. |
| --- | --- | --- | --- | --- | --- |
| INE, Índice de Precios de Vivienda (`ine_hpi`) | `servicios.ine.es` | `GET /wstempus/js/ES/DATOS_TABLA/80270` con `nult` fijo (últimos 120 periodos) | JSON: lista de series con `COD`, `Nombre` y `Data` (`Anyo`, `FK_Periodo`, `Valor`) | `COD` de la serie, `^[A-Z0-9]{1,20}$` | 16 MiB |
| Eurostat, House price index (`eurostat_hpi`) | `ec.europa.eu` | `GET /eurostat/api/dissemination/statistics/1.0/data/prc_hpi_q` con `format=JSON`, `unit=I15_Q` y `lang=EN` | JSON-stat 2.0 (dimensiones `freq`, `purchase`, `unit`, `geo`, `time`) | `<geo>.<purchase>`, geo `^[A-Z0-9_]{2,12}$`, purchase ∈ {`TOTAL`, `DW_NEW`, `DW_EXST`} | 16 MiB |
| FHFA House Price Index (`fhfa_hpi`) | `www.fhfa.gov` | `GET` del fichero maestro `HPI_master.csv` (ruta exacta en código) | CSV: `hpi_type`, `hpi_flavor`, `frequency`, `level`, `place_name`, `place_id`, `yr`, `period`, `index_nsa`, `index_sa` | `<frequency>.<flavor>.<place_id>`, frequency ∈ {`monthly`, `quarterly`}, flavor ∈ {`purchase-only`, `all-transactions`}, place_id `^[A-Za-z0-9]{1,12}$`; valor `index_nsa` | 64 MiB, leído en streaming |

**[V] a verificar al implementar**: las tres rutas, los parámetros y los nombres de campo de la
tabla anterior, la regla de `COD` del INE, la correspondencia de `FK_Periodo` con el trimestre, el
tamaño real de cada respuesta y que la tabla 80270 (trimestral, por comunidad autónoma) siga siendo la del índice (no solo tasas). Si una
ruta cambia, se corrige en código con revisión del agente `seguridad`; nunca se hace configurable.

- **Conversión a puntos**: el valor se lee como `Decimal` (JSON con `parse_float=Decimal`; CSV con
  el analizador de 4.1), > 0 y finito, cuantizado a 6 decimales (`ROUND_HALF_EVEN`); la fecha es el
  primer día del periodo (trimestre `2024-Q3` → 2024-07-01; mes 2024-03 → 2024-03-01), entre
  1900-01-01 y hoy + 1 año. Se descartan los valores no numéricos o vacíos. Más de 5 000 series o
  de `INDEX_POINTS_MAX` puntos por serie, JSON con más de 20 niveles o una respuesta mayor que su
  tope: `E_PROVIDER_FORMAT` o `E_PROVIDER_TOO_LARGE` y no se escribe nada.
- **Elegir una serie** (resolución con confirmación, como PRE-T4): el administrador elige la fuente
  y escribe un texto de búsqueda que **no se envía**: Caudal descarga la tabla (una petición del
  presupuesto), filtra en local por el nombre y muestra como mucho 50 candidatas con nombre
  (escapado), código, frecuencia y último punto. Confirmar una crea la fila de `value_series` y
  guarda sus puntos. Nada se usa sin confirmar.
- **Actualización**: en la tarea diaria (7.5), después de los precios, una petición por fuente
  activa que tenga alguna serie activa y cuya última petición (según `provider_usage`) tenga
  `INDEX_REFRESH_DAYS` días o más; el botón «Actualizar índices» (`POST /indices/refresh`, como
  mucho una vez cada 5 min) no espera esos días. Presupuesto en código: 4 peticiones por fuente y día
  (`daily_request_budget`). Una serie que ya no aparece en la tabla queda con
  `last_error = E_INDEX_SERIES_GONE` y conserva sus puntos. Un 401 o 403 desactiva la fuente
  (`provider.disabled_auth`, 7.2).
- **Revisión**: un punto descargado cuya variación frente al punto anterior de la serie supera
  `INDEX_REVIEW_JUMP` se guarda con `needs_review = 1` y no se usa hasta que un administrador lo
  acepta (como PRE-T3).
- **Sin descarga** (siempre disponible): series `manual` con puntos tecleados uno a uno o subidos
  con el **CSV de índices de formato fijo** (`POST /indices/upload`): UTF-8 (con o sin BOM),
  separador `;`, cabecera exactamente `series;date;value`; `series` = código de una serie `manual`
  existente; `date` `AAAA-MM-DD` con día 1 (`E_INDEX_DATE`); `value` con punto decimal, > 0 y como
  mucho 6 decimales (analizador de 4.1, `E_SCALE`); ≤ 1 MiB y ≤ 10 000 filas. Todo o nada: con
  errores, 400 con hasta 20 `{fila, código}` sin eco de valores; si no, escribe con
  `origin = 'csv'` (sin sustituir puntos `manual`) y deja `index.csv_import` con recuentos. El
  diseño preveía importar los índices con un perfil de precios; un perfil `kind: prices` identifica
  instrumentos, no series, así que se usa este formato fijo y la ampliación del esquema queda
  abierta (DECISIONS).

## 8. Interfaces internas

Pseudocódigo Python 3.12 tipado. Reparto de módulos por agente (coincide con
`.claude/agents/`):

| Módulo | Contenido | Agente |
| --- | --- | --- |
| `app/core/types.py` | Tipos comunes (8.1) | `calculo-financiero` (dueño) |
| `app/core/calc` | Motor de cálculo puro (8.4), incluidas las estadísticas de ingresos y gastos y la proyección (8.4 bis) | `calculo-financiero` |
| `app/core/categorize.py` | Evaluación pura de reglas de categorización (8.4 bis) | `backend` |
| `app/cashflow` | Servicios de categorías, reglas y aplicación masiva (`categories.py`) y de ingresos, gastos y ahorro (`service.py`); errores con base propia `CashflowDomainError` (8.4 bis) | `backend` |
| `app/core/roles.py`, `app/db/clock.py` | Comprobación de nivel (`require_admin`, `require_viewer`) y fecha local del hogar, comunes a todos los servicios | `backend` |
| `app/imports` | Lectores, perfiles, importador, Portfolio Performance, alta manual (8.2) | `importacion` |
| `app/db` | Modelos SQLAlchemy, migraciones, repositorios, caché (8.5) | `backend` |
| `app/api` | Rutas FastAPI, modelos de petición pydantic, dependencias de rol y CSRF (8.6) | `backend` |
| `app/auth` | Modos (Ingress o independiente), sesiones, contraseñas, CSRF, primer arranque (8.6) | `backend` |
| `app/prices` | Proveedores, `GuardedHttpClient`, tarea diaria (8.3); desde la fase 8c, `app/prices/indices` (fuentes de índices de vivienda, 7.6) | `backend` |
| `app/wealth` | Fase 8c: servicios de bienes, índices, préstamos, enlaces de cuotas y patrimonio neto (8.4 quater) | `backend` |
| `app/web` | Plantillas, estáticos, traducciones | `frontend-ha` |
| `app/ha` | Publicador MQTT y cliente del Supervisor (8.5) | `frontend-ha` |
| `addon/`, `docker/` | Add-on e imagen independiente | `frontend-ha` |

### 8.1 Tipos comunes (`app/core/types.py`)

```python
Money = Decimal
Units = Decimal
Price = Decimal
Rate = Decimal
Pct = Decimal


class MovementType(StrEnum):
    CONTRIBUTION = "contribution"
    WITHDRAWAL = "withdrawal"
    BUY = "buy"
    SELL = "sell"
    TRANSFER_IN = "transfer_in"
    TRANSFER_OUT = "transfer_out"
    DIVIDEND = "dividend"
    INTEREST = "interest"
    FEE = "fee"
    TAX = "tax"
    ADJUSTMENT = "adjustment"


class ScopeKind(StrEnum):
    HOUSEHOLD = "household"
    ACCOUNT = "account"
    HOLDER = "holder"
    INSTITUTION = "institution"
    ASSET_CLASS = "asset_class"
    INSTRUMENT = "instrument"


@dataclass(frozen=True, slots=True)
class Scope:
    kind: ScopeKind
    ref: int | str | None = None  # id; asset_class como str; None solo para HOUSEHOLD


class Role(StrEnum):
    ADMIN = "admin"
    VIEWER = "viewer"
    GUEST = "guest"  # orden: admin > viewer > guest


@dataclass(frozen=True, slots=True)
class Actor:
    kind: Literal["user", "ha", "system"]
    id: str | None
    role: Role


AssetClass = Literal[
    "equity", "fixed_income", "money_market", "mixed", "real_estate", "commodity", "other", "cash"
]
InstrumentKind = Literal["fund", "etf", "etc", "stock", "bond", "pension_plan", "other"]
CategoryKind = Literal["income", "expense", "internal"]
```

### 8.2 Importación (`app/imports`)

```python
class ImportProfile(BaseModel):          # pydantic v2, ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = Field(alias="schema")
    name: str                            # ver IMPORT_PROFILES para el resto de campos
    kind: Literal["transactions", "positions", "cash", "prices"]
    # match, file, table, metadata, columns, formats, amount, units, types,
    # ignore_rows, skip_if_empty, fill_down, sections, dedupe, transfers, positions, cash, prices

    @classmethod
    def from_yaml(cls, text: str) -> "ImportProfile": ...
        # tamaño ≤ 64 KiB → yaml.safe_load sin anclas/alias/etiquetas ni claves duplicadas
        # → migrate_profile → model_validate; lanza ProfileError(code, path)
    def to_yaml(self) -> str: ...       # YAML canónico (claves ordenadas), versión actual

def migrate_profile(data: Mapping[str, object]) -> dict[str, object]: ...  # vN → actual, puro

class FileType(StrEnum): CSV = "csv"; XLS = "xls"; XLSX = "xlsx"; HTML_TABLE = "html_table"
CellValue = str | Decimal | date | datetime | bool | None

@dataclass(frozen=True)
class Sheet:
    name: str
    rows: Sequence[Sequence[CellValue]]
    row_keys: Sequence[int] | None = None   # fase 8b: clave estable de cada fila (6.7.1); None = 1..n

@dataclass(frozen=True)
class Workbook:
    file_type: FileType
    sheets: Sequence[Sheet]              # en HTML, una «hoja» por <table>

@dataclass(frozen=True)
class Limits:
    max_bytes: int = 20 * 2**20; max_rows: int = 100_000; max_columns: int = 200
    max_cell_chars: int = 4_096; max_sheets: int = 50
    max_zip_entries: int = 1_000
    max_uncompressed_bytes: int = 100 * 2**20; max_compression_ratio: int = 100
    max_xml_elements: int = 2_000_000; max_xml_depth: int = 64    # Portfolio Performance
    rlimit_as_bytes: int = 2**30; rlimit_cpu_seconds: int = 60

def sniff(head: bytes) -> FileType: ...  # por los bytes iniciales; UnsupportedFile si no encaja

class ReaderSandbox(Protocol):           # ejecuta un FileReader en un proceso hijo con límites
    def run(self, tmp_path: TmpFile, file_type: FileType, options: FileOptions,
            limits: Limits) -> Workbook: ...      # ReaderKilled / FileLimitExceeded

def scan_personal_data(profile: ImportProfile, holder_names: Sequence[str]
                       ) -> list[PersonalDataHit]: ...   # (ruta de clave, tipo); sin el valor
    # El CI del catálogo comunitario (6.5) usa la misma función en modo estricto:
    # cualquier hallazgo es un fallo.

@dataclass(frozen=True)
class CatalogEntry:                      # un perfil de profiles/community (6.5), solo lectura
    ref: str; country: str; institution: str; document: str
    kind: str; sha256: str; tested_with: str

@dataclass(frozen=True)
class AddResult:                         # resultado de añadir un perfil del catálogo
    profile_id: int
    created: bool                        # False: esa misma versión (misma huella del catálogo) ya estaba
    diff: ProfileDiff | None             # claves que cambian respecto de la versión instalada del mismo ref
    previous_id: int | None              # la versión instalada que NO se sustituye

class ProfileCatalog:                    # app/imports/catalog.py; lectura de profiles/community
    def __init__(self, root: Path | None = None) -> None: ...   # indexa una vez; las carpetas inválidas se omiten (`skipped`)
    def list(self) -> Sequence[CatalogEntry]: ...
    def get(self, ref: str) -> CatalogItem: ...      # CatalogNotFound si el ref no es válido o no está
    def add_to_installation(self, session: Session, ref: str, actor: Actor) -> AddResult: ...
        # origin='community', status='unverified'; una versión nueva no sustituye a la instalada;
        # el llamante confirma la transacción. Solo administrador.

def import_profile_yaml(target: Session | sessionmaker[Session], text: str, actor: Actor) -> int: ...
    # YAML importado o editado a mano: valida con ImportProfile.from_yaml e inserta siempre
    # origin='user', status='unverified' (id del perfil). Solo administrador.
def verify_profile(session: Session, profile_id: int, actor: Actor, *, preview_batch_id: int
                   ) -> Literal["verified"]: ...
    # Exige la vista previa de prueba (Importer.preview(..., trial=True)) de ESE perfil y esa huella,
    # hecha por una persona, sin errores de fila y sin caducar (E_PROFILE_TRIAL_REQUIRED si no).

class FileReader(Protocol):
    file_type: ClassVar[FileType]
    def read(self, data: bytes, options: FileOptions, limits: Limits) -> Workbook: ...
    # XLSX: el texto literal de <v> pasa directamente a Decimal (nunca float).
    # XLS: float → Decimal(repr(x)) redondeado a 15 cifras significativas (sección 6, paso 2).
    # Nunca se evalúan fórmulas (se usa el valor guardado o la celda queda vacía, con aviso).

@dataclass(frozen=True)
class SheetSelector:                     # exactamente uno de los campos
    index: int | None = None; name: str | None = None
    name_starts_with: str | None = None; all: bool = False

@dataclass(frozen=True)
class NewInstitution:
    name: str; country: str | None = None

@dataclass(frozen=True)
class FileOptions:                       # derivado de profile.file, sin rutas
    encoding: str | None; delimiter: str | None; quote: str | None
    sheets: SheetSelector                # index | name | name_starts_with | all

@dataclass(frozen=True)
class TmpFile:                           # fichero en /data/tmp con nombre aleatorio y 0600
    token: str                           # el nombre aleatorio; nunca el nombre original
    size: int; sha256: str

@dataclass(frozen=True)
class RawRecord:                         # una fila de datos ya localizada, antes de interpretar
    ref: SourceRef
    fields: Mapping[str, CellValue]      # campo canónico → celda (tras sections y fill_down)
    metadata: Mapping[str, CellValue]    # as_of, account_ref, currency… de metadata/blocks

@dataclass(frozen=True)
class PersonalDataHit:
    key_path: str                        # p. ej. "types.rules[3].equals"
    kind: Literal["iban", "digits", "nif_nie", "email", "holder_alias"]

@dataclass(frozen=True)
class NewInstrument:                     # instrumento que se crea al confirmar
    name: str; isin: str | None; ticker: str | None; other_code: str | None
    currency: str; kind: InstrumentKind = "other"; asset_class: AssetClass = "other"

@dataclass(frozen=True)
class ImportResult:
    batch_id: int; status: Literal["committed"]
    movements: int; positions: int; prices: int
    created_instruments: int; paired_transfers: int
    affected_accounts: frozenset[int]; earliest_date: date | None   # para invalidar la caché
    matches_applied: int = 0; matches_dismissed: int = 0            # fase 7 (6.6.3)

@dataclass(frozen=True)
class SourceRef:
    sheet: int; row: int; column: int | None

@dataclass(frozen=True)
class RowIssue:
    ref: SourceRef; code: str; field: str | None; severity: Literal["error", "warning"]

@dataclass(frozen=True)
class ParsedMovement:
    ref: SourceRef; account_ref: str | None; type: MovementType
    trade_date: date; value_date: date | None
    instrument: InstrumentKey | None; units: Units | None; price: Price | None
    amount: Money; currency: str; amount_base: Money | None
    fee: Money | None; tax: Money | None
    description: str | None; counterparty: str | None
    external_id: str | None; transfer_ref: str | None
    dedupe_key: str
    proposed_category_id: int | None = None   # 5.10, solo filas categorizables

@dataclass(frozen=True)
class ParsedPrice:                       # kind: prices
    ref: SourceRef; instrument: InstrumentKey; on: date; price: Price; currency: str | None

@dataclass(frozen=True)
class ParsedPosition:
    ref: SourceRef; account_ref: str | None; as_of: date
    instrument: InstrumentKey | None     # None = caja
    units: Units | None; price: Price | None; price_date: date | None
    value: Money | None; cost: Money | None; currency: str

@dataclass(frozen=True)
class ParsedCashLine:
    ref: SourceRef; account_ref: str | None; type: MovementType
    trade_date: date; value_date: date | None; amount: Money; currency: str
    balance: Money | None; description: str | None; counterparty: str | None
    external_id: str | None; dedupe_key: str
    proposed_category_id: int | None = None   # 5.10
    by_sign: bool = False                     # fase 7: tipo decidido solo por el signo (6.6.3)

@dataclass(frozen=True)
class ParsedIgnored:                     # fila que `types` clasifica como `ignore`
    ref: SourceRef; account_ref: str | None = None; trade_date: date | None = None
    amount: Money | None = None; balance: Money | None = None   # solo para comprobar saldos

@dataclass(frozen=True)
class InstrumentKey:
    isin: str | None; ticker: str | None; other_code: str | None; name: str | None

class TableExtractor:                    # sin estado
    def extract(self, wb: Workbook, profile: ImportProfile, stats: ExtractStats | None = None
                ) -> Iterator[RawRecord | RowIssue]: ...    # perezoso; los errores de fichero salen al consumirlo

class RowParser:
    def parse(self, record: RawRecord, profile: ImportProfile) -> ParseOutcome: ...
        # ParsedMovement | ParsedPosition | ParsedCashLine | ParsedPrice | ParsedIgnored | RowIssue

@dataclass(frozen=True)
class ImportTarget:
    account_id: int | None               # obligatorio si el perfil no mapea account_ref
    as_of: date | None                   # obligatorio en positions si no sale del fichero

@dataclass(frozen=True)
class ImportPreview:
    batch_id: int; kind: str; counts: Mapping[str, int]   # ok, duplicate, skipped, ignored, error
    issues: Sequence[RowIssue]           # máximo 500, errores primero; el resto, contado
    issues_omitted: int
    unknown_type_texts: Sequence[str]    # textos de tipo sin regla (se muestran al usuario, no se registran en logs)
    unresolved_accounts: Sequence[str]; unresolved_instruments: Sequence[InstrumentKey]
    transfer_proposals: Sequence[tuple[SourceRef | int, SourceRef | int]]
    reconciliation: PreviewReconciliation | None  # fase 4: positions y cash con saldo; None en el resto
    totals: Mapping[str, Decimal]        # "amount:<DIVISA>:<tipo>" y "units:<instrumento>"
    type_mapping: Sequence[tuple[str, MovementType | Literal["ignore"]]]
    dedupe_ratio: Decimal                # duplicados / (ok + duplicados); > 0.01 → W_DEDUPE_HIGH, requiere reconocimiento
    category_totals: Mapping[tuple[int | None, str], Money]   # 5.10: Σ importe de las filas «ok» categorizables por (categoría propuesta o None = sin categoría, divisa de la fila); nunca se suman divisas distintas
    price_counts: Mapping[str, int] | None        # new / replaced / kept (prices y positions con precios)
    can_commit: bool
    ambiguous_transfers: Sequence[SourceRef | int] = ()   # varios candidatos: elige el usuario
    accepted_transfer_pairs: Sequence[tuple[SourceRef | int, SourceRef | int]] = ()
    needs_dedupe_ack: bool = False       # W_DEDUPE_HIGH sin reconocer
    flagged_prices: int = 0              # precios que se guardarán con needs_review (salto > 25 %)
    profile_id: int | None = None; file_sha256: str = ""
    categorizable: int = 0               # filas «ok» que pueden llevar categoría (5.10, fase 4b)
    uncategorized: int = 0               # de ellas, las que quedan sin categoría tras reglas y cambios
    internal_matches: Sequence[MatchProposal] = ()      # fase 7 (6.6.3): propuestas únicas
    ambiguous_matches: Sequence[AmbiguousLeg] = ()      # fase 7: patas con varios candidatos
    match_decisions: Mapping[MatchKey, Literal["accept", "dismiss"]] = {}   # fase 7
    match_truncated: bool = False        # W_MATCH_TRUNCATED: no hay propuestas de 6.6
    grid_status: Literal["none", "available", "unavailable"] = "none"   # fase 8b (6.7)
    grid_version: int = 0
    edits: EditCounts | None = None      # recuentos en vivo (sin `fixed` hasta confirmar)
    profile_hint: tuple[str, str] | None = None   # (código, campo) de la sugerencia de 6.7.6

@dataclass(frozen=True)
class RowCategory:                       # fase 4b
    category_id: int | None; source: Literal["manual", "rule"] | None = None; rule_id: int | None = None

@dataclass(frozen=True)
class PreviewRow:                        # una fila categorizable de la vista previa
    ref: SourceRef; trade_date: date; amount: Money; currency: str
    description: str | None; counterparty: str | None; category: RowCategory

@dataclass(frozen=True)
class PreviewDecisions:                  # cada llamada se suma a las decisiones guardadas
    account_aliases: Mapping[str, int] = {}
    instrument_aliases: Mapping[InstrumentKey, int | NewInstrument] = {}   # en prices, solo int
    accepted_transfer_pairs: Sequence[tuple[SourceRef | int, SourceRef | int]] = ()
    category_overrides: Mapping[SourceRef, int | None] = {}   # fase 4b: fija (o con None, quita) la categoría de una fila; se guarda como `manual`
    discard_instruments: Sequence[InstrumentKey] = ()         # solo prices: descarta sus filas
    revoked_transfer_pairs: Sequence[tuple[SourceRef | int, SourceRef | int]] = ()
    acknowledge_dedupe: bool = False
    accept_matches: Sequence[MatchKey] = ()    # fase 7 (6.6.3); ≤ 500 por llamada
    dismiss_matches: Sequence[MatchKey] = ()
    revoke_matches: Sequence[MatchKey] = ()    # quita una aceptación o un descarte previos
    accept_all_matches: bool = False           # acepta todas las `internal_matches` vigentes

@dataclass(frozen=True)
class ProposedProfile:                   # perfil verificado cuyo `match` encaja con el fichero
    profile_id: int; name: str; kind: str; sha256: str

class Importer:                          # app/imports/service.py
    def __init__(self, factory: sessionmaker[Session], tmp: TmpFiles, sandbox: Sandbox, *,
                 today: Callable[[], date] | None = None, limits: Limits | None = None) -> None: ...
    def propose_profiles(self, data: bytes | TmpFile, actor: Actor) -> list[ProposedProfile]: ...
    def preview(self, data: bytes | TmpFile, profile: ImportProfile | int, target: ImportTarget,
                actor: Actor, *, file_name: str = "import", trial: bool = False) -> ImportPreview: ...
        # solo perfiles `verified`; `trial=True` es la prueba de la pantalla de verificación de
        # uno `unverified`: ese lote no se puede confirmar mientras el perfil siga sin verificar.
        # Borra siempre el fichero temporal.
    def get_preview(self, batch_id: int, actor: Actor) -> ImportPreview: ...
    def resolve(self, batch_id: int, decisions: PreviewDecisions, actor: Actor) -> ImportPreview: ...
    def preview_rows(self, batch_id: int, actor: Actor, *, offset: int = 0, limit: int = 200
                     ) -> list[PreviewRow]: ...   # fase 4b: categoría propuesta por fila, paginada (límite ≤ 1 000), solo `admin`
    def commit(self, batch_id: int, actor: Actor, *, expected_sha256: str | None = None,
               expected_grid_version: int | None = None
               ) -> ImportResult: ...      # expected_sha256 liga la confirmación al fichero visto;
        # fase 8b: con grid_version > 0, expected_grid_version obligatorio e igual (E_GRID_STALE)
    def discard(self, batch_id: int, actor: Actor) -> None: ...
    def rollback(self, batch_id: int, actor: Actor) -> None: ...
        # borra lo que escribió el lote y restaura los precios que sustituyó (tabla `price_replaced`,
        # en cualquier orden de reversión); los instrumentos creados y los alias se conservan
    def expire_previews(self, older_than: timedelta = PREVIEW_TTL) -> int: ...

class ProfileAssistant:                  # app/imports/assistant.py (criterio 2)
    def __init__(self, workbook: Workbook, *, sheet: int = 1, today: date | None = None) -> None: ...
    def propose(self, kind: Kind = "transactions") -> Proposal: ...   # cabecera, formatos y campos sugeridos
    def set_kind / set_name / set_description / set_file / set_table / map_column / set_formats /
        set_amount / set_units / add_type_rule / set_types / add_ignore_row / set_dedupe /
        set_transfers / set_options / set_match(...) -> None         # un paso cada uno, validado
    def build(self) -> BuiltProfile: ...   # perfil, YAML canónico (to_yaml) y sha256

@dataclass(frozen=True)
class MovementInput:                     # app/imports/manual.py; valores tal como los guarda 4.2
    account_id: int; type: MovementType; trade_date: date; amount: Decimal = 0
    currency: str | None = None; instrument_id: int | None = None
    units: Decimal | None = None; price: Decimal | None = None
    value_date: date | None = None; amount_base: Decimal | None = None
    cash_account_id: int | None = None; fee: Decimal | None = None; tax: Decimal | None = None
    cost_override: Decimal | None = None; description: str | None = None
    counterparty: str | None = None; external_id: str | None = None
    split_from: int | None = None; split_to: int | None = None

class ManualMovements:                   # alta manual con las validaciones de 4.3 (solo administrador)
    def __init__(self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None) -> None: ...
    def create(self, data: MovementInput, actor: Actor) -> int: ...
    def create_transfer(self, ...) -> tuple[int, int]: ...        # los dos lados, emparejados
    def update(self, movement_id: int, data: MovementInput, actor: Actor) -> None: ...
    def delete(self, movement_id: int, actor: Actor) -> None: ...
    def pair(self, first_id: int, second_id: int, actor: Actor) -> None: ...
    def unpair(self, movement_id: int, actor: Actor) -> None: ...

@dataclass(frozen=True)
class PpAccountRef:                      # cuenta o cartera tal como viene en el XML
    pp_key: str                          # identificador interno estable dentro del fichero
    kind: Literal["cash", "portfolio"]; name: str; currency: str
    reference_account_key: str | None    # carteras: su cuenta de referencia

@dataclass(frozen=True)
class PpSecurityRef:
    pp_key: str; name: str; isin: str | None; ticker: str | None; currency: str
    price_count: int

@dataclass(frozen=True)
class PpPreview:
    batch_id: int; format_version: int
    accounts: Sequence[PpAccountRef]; securities: Sequence[PpSecurityRef]
    counts: Mapping[str, int]            # por tipo de movimiento, más los elementos ignorados
    deliveries: Sequence[SourceRef]      # entregas que hay que clasificar
    issues: Sequence[RowIssue]; can_commit: bool

@dataclass(frozen=True)
class PpAccountMapping:
    institution_id: int | NewInstitution
    account_type: str                    # valor de account.type
    holders: Mapping[int, Pct]           # holder_id → share_pct (suma 100) o vacío

@dataclass(frozen=True)
class PpMapping:
    accounts: Mapping[str, PpAccountMapping]                  # pp_key → mapeo
    securities: Mapping[str, int | NewInstrument]             # pp_key → existente o nuevo
    deliveries: Mapping[SourceRef, Literal["transfer", "adjustment"]]

class PortfolioPerformanceImporter:      # app/imports/pp/importer.py
    def __init__(self, factory: sessionmaker[Session], tmp: TmpFiles, sandbox: Sandbox, *,
                 today: Callable[[], date] | None = None, limits: Limits = PP_LIMITS) -> None: ...
    def preview(self, tmp: TmpFile, actor: Actor) -> PpPreview: ...    # borra siempre el temporal
    def commit(self, batch_id: int, mapping: PpMapping, actor: Actor, *,
               expected_sha256: str | None = None) -> ImportResult: ...
        # precios con las mismas reglas que los perfiles (write_price: import > provider, el manual
        # se conserva, salto > 25 % a needs_review) y `today` de la instalación
    def discard(self, batch_id: int, actor: Actor) -> None: ...
    def rollback(self, batch_id: int, actor: Actor) -> None: ...
        # borra movimientos y precios del lote (restaura los sustituidos) y las cuentas e
        # instituciones que creó si siguen vacías; los instrumentos se conservan
```

**Conciliación (fase 4)**, `app/imports/reconciliation.py`. El servicio `Reconciler` trabaja sobre
`position_snapshot` guardados; no tiene rutas HTTP (la API y las pantallas son de la fase 5):

```python
@dataclass(frozen=True)
class CashBalanceCheck:  # último saldo del extracto frente a la caja calculada (5.7)
    account_id: int
    currency: str
    as_of: date
    declared: Money
    computed: Money
    ok: bool


@dataclass(frozen=True)
class PreviewReconciliation:  # conciliación anticipada de la vista previa (fase 4)
    kind: Literal["positions", "cash"]
    reports: Sequence[ReconciliationReport] = ()  # positions: una por instantánea (cuenta, fecha)
    balances: Sequence[CashBalanceCheck] = ()  # cash: una por cuenta y divisa
    unresolved_lines: int = 0  # líneas de instrumentos aún sin crear, no comparables
    # propiedad ok: todos los informes y saldos cuadran


@dataclass(frozen=True)
class SnapshotStatus:  # última instantánea de una cuenta y su estado
    snapshot_id: int
    account_id: int
    as_of: date
    complete: bool
    from_cash_statement: bool
    reviewed_at: str | None
    status: Literal["ok", "reviewed", "diff"]
    diff_lines: int


@dataclass(frozen=True)
class AdjustResult:
    snapshot_id: int
    account_id: int
    as_of: date
    movements: int
    estimated_cost: int  # ajustes de unidades con W_OPENING_COST_ESTIMATED


@dataclass(frozen=True)
class OpeningResult:
    snapshot_id: int
    account_id: int
    as_of: date
    movements: int
    estimated_cost: int
    skipped_lines: int  # sin unidades, solo valor o caja 0: no abren nada
    same_day_movements: int  # movimientos fechados en f₀ (la apertura es el resto)


class ReconciliationError(ImportError_): ...  # `code` es uno de los E_* de abajo


class Reconciler:
    def __init__(self, factory: sessionmaker[Session]) -> None: ...
    def report(self, snapshot_id: int) -> ReconciliationReport: ...  # 5.7, al cierre de f
    def overview(self, account_ids: Sequence[int] | None = None) -> list[SnapshotStatus]: ...
    def adjust(self, snapshot_id: int, actor: Actor) -> AdjustResult: ...  # admin
    def review(self, snapshot_id: int, actor: Actor) -> None: ...  # admin; idempotente
    def use_as_opening(self, snapshot_id: int, actor: Actor) -> OpeningResult: ...  # admin; 6.3
    def estimated_cost_movements(
        self, account_id: int
    ) -> list[int]: ...  # W_OPENING_COST_ESTIMATED
```

- `report` compara lo declarado con lo calculado al cierre de f (5.7); `overview` da, por cuenta,
  la última instantánea (por fecha y después id) con estado `ok`, `reviewed` (hay diferencias y
  `reviewed_at` puesto; las diferencias siguen a la vista) o `diff`.
- `adjust` salda **toda** la instantánea (5.7): un `adjustment` por línea que no esté `ok`, con
  fecha f, `origin = 'reconciliation'` y `reconciliation_kind = 'adjust'`; `report` es `ok` después.
- `use_as_opening` abre por la **diferencia declarado − calculado al cierre de f₀** (6.3), de modo
  que `report` es `ok` después aunque haya movimientos fechados en f₀.
- Todas las escrituras son una transacción (todo o nada), solo para `admin`, con auditoría de ids y
  recuentos (nunca importes ni nombres) e invalidan la caché desde f. Un rechazo no escribe nada.
- Códigos de error (`ReconciliationError.code`, lista cerrada): `E_SNAPSHOT_NOT_FOUND`;
  `E_NOTHING_TO_ADJUST` (la instantánea ya concilia); `E_CASH_NOT_TRACKED` (diferencia de caja en
  una cuenta cuya caja no es propia: sin `cash_tracking` o con cuenta de liquidación);
  `E_FX_MISSING` (línea en otra divisa sin tipo de cambio); `E_OPENING_EARLIER_MOVEMENTS`;
  `E_OPENING_EXISTS`; `E_NOTHING_TO_OPEN`; `E_SIGN` (línea de instrumento con valor o coste
  negativo). Del mismo ámbito: `E_BATCH_HAS_RECONCILIATION` (`Importer.rollback` de un lote cuyas
  instantáneas originaron movimientos de conciliación), `E_RECONCILIATION_LOCKED`
  (`ManualMovements.update` no cambia cuenta, fecha, tipo, instrumento ni divisa de un movimiento
  de conciliación) y `E_SNAPSHOT_LINES` (un fichero de posiciones supera el máximo de líneas por
  instantánea).

**Traspasos y cargos internos (fase 7, 6.6)**. Núcleo puro en `app/imports/matching.py` (sin base
de datos: lo usan la vista previa y la pantalla) y servicio en `app/imports/matches.py`:

```python
MatchKind = Literal["transfer", "charge"]
ChargeAction = Literal["ignore", "link"]
MatchSideRef = SourceRef | int  # fila de la vista previa o id de movimiento guardado


@dataclass(frozen=True)
class MatchKey:  # identifica un par dentro de un lote o en la pantalla
    kind: MatchKind
    first: MatchSideRef
    second: MatchSideRef


@dataclass(frozen=True)
class CashLeg:  # pata de efectivo elegible (6.6.1), ya filtrada
    ref: MatchSideRef
    account_id: int
    trade_date: date
    amount: Money
    currency: str  # amount ≠ 0


@dataclass(frozen=True)
class InvestmentOp:  # operación elegible (6.6.1), ya filtrada
    movement_id: int
    account_id: int
    trade_date: date
    amount: Money
    currency: str
    pocket_account_id: int | None  # P(o): id de la cuenta cuya caja usa; None = EXTERIOR
    linkable: bool  # P(o) = EXTERIOR con cash_account_id NULL, sin caja ni liquidación


@dataclass(frozen=True)
class MatchProposal:
    key: MatchKey
    action: ChargeAction | None  # action solo en charge
    days: int  # |Δ días| entre las dos patas


@dataclass(frozen=True)
class AmbiguousLeg:
    ref: MatchSideRef
    candidates: Sequence[MatchProposal]  # ≤ AMBIGUOUS_SHOWN, ordenados


@dataclass(frozen=True)
class MatchResult:
    proposals: Sequence[MatchProposal]  # orden: fecha del first descendente, después id/fila
    ambiguous: Sequence[AmbiguousLeg]


def find_matches(
    legs: Sequence[CashLeg],
    ops: Sequence[InvestmentOp],
    *,
    dismissed: AbstractSet[MatchKey] = frozenset(),
    taken: AbstractSet[MatchSideRef] = frozenset(),
    require_file_side: bool = False,  # True en la vista previa (6.6.3)
    max_days: int = MATCH_MAX_DAYS,
) -> MatchResult:
    ...
    # pura y determinista; O(n log n) agrupando por (divisa, |importe|); sin float


def relation(
    a: CashLeg | InvestmentOp, b: CashLeg | InvestmentOp, *, max_days: int = MATCH_MAX_DAYS
) -> MatchProposal | None: ...  # T o C de 6.6.1


class MatchOriginalLeg(BaseModel):  # pydantic, extra="forbid"
    id: int | None
    type: MovementType
    category_id: int | None
    category_source: Literal["manual", "rule"] | None
    category_rule_id: int | None


class AbsorbedLine(BaseModel):  # pydantic, extra="forbid"; columnas de 6.6.5
    id: int | None
    account_id: int
    type: MovementType
    trade_date: date
    value_date: date | None
    seq: int
    amount: Money
    currency: str
    amount_base: Money | None
    fee: Money | None
    tax: Money | None
    description: str | None
    counterparty: str | None
    category_id: int | None
    category_source: Literal["manual", "rule"] | None
    category_rule_id: int | None
    external_id: str | None
    dedupe_key: str | None
    import_batch_id: int | None
    origin: Literal["manual", "profile", "portfolio_performance"]


class MatchOriginal(BaseModel):  # movement_match.original (≤ 8 KiB serializado)
    legs: list[MatchOriginalLeg] = []  # 0 o 2
    cash_account_id: int | None = None
    absorbed: AbsorbedLine | None = None
    restated: RestatedOp | None = None  # cargo dudoso aplicado (6.6.5)


class RestatedOp(BaseModel):  # pydantic, extra="forbid"; valores previos de la operación
    amount: Money
    currency: str
    fee: Money | None
    tax: Money | None


@dataclass(frozen=True)
class MatchSideView:  # para pantallas: una pata o la operación
    movement_id: int | None
    ref: SourceRef | None
    account_id: int
    trade_date: date
    type: MovementType
    amount: Money
    currency: str
    description: str | None
    instrument_id: int | None
    category_id: int | None


@dataclass(frozen=True)
class MatchRow:  # una línea de la pantalla «Posibles traspasos»
    key: MatchKey
    action: ChargeAction | None
    days: int
    first: MatchSideView
    second: MatchSideView
    match_id: int | None = None  # en applied y dismissed
    created_at: str | None = None
    origin: Literal["import", "screen"] | None = None


@dataclass(frozen=True)
class MatchPage:
    section: Literal["proposals", "ambiguous", "applied", "dismissed"]
    rows: Sequence[MatchRow]  # en ambiguous: una MatchRow por candidato, agrupadas por pata
    page: int
    pages: int
    total: int
    truncated: bool  # W_SCAN_TRUNCATED: no se ha calculado nada


class MatchError(ImportError_):
    ...  # code: E_MATCH_STALE, E_MATCH_NOT_ELIGIBLE,
    # E_MATCH_NOT_FOUND, E_SCAN_RANGE, E_MOVEMENT_HAS_MATCH,
    # E_BATCH_HAS_MATCHES


class MatchService:  # app/imports/matches.py
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None: ...
    def page(
        self,
        actor: Actor,
        *,
        start: date | None,
        end: date | None,
        section: str = "proposals",
        kind: Literal["all", "transfer", "charge"] = "all",
        page: int = 1,
    ) -> MatchPage: ...  # viewer o admin
    def apply(
        self, key: MatchKey, actor: Actor, *, expected_action: ChargeAction | None = None
    ) -> int: ...  # admin; id de la fila
    def dismiss(self, key: MatchKey, actor: Actor) -> int: ...  # admin; idempotente
    def undo(self, match_id: int, actor: Actor) -> int: ...  # admin; id del descarte
    def restore(self, match_id: int, actor: Actor) -> None: ...  # admin; borra un descarte
    # usadas por Importer (misma sesión y transacción que la confirmación o la reversión):
    def apply_in(
        self,
        session: Session,
        key: MatchKey,
        *,
        batch_id: int | None,
        written: Mapping[SourceRef, int],
        actor: Actor,
    ) -> int: ...
    def undo_for_rollback(self, session: Session, batch_id: int) -> int: ...  # 6.6.5, pasos 1–2
    def tombstones(
        self, session: Session, account_ids: AbstractSet[int]
    ) -> set[tuple[int, str]]: ...  # (cuenta, dedupe_key)
    def guard(self, session: Session, movement_id: int) -> None: ...  # E_MOVEMENT_HAS_MATCH
```

- `MatchKey` se serializa en formularios como `"<kind>:<lado>:<lado>"`, con cada lado `m<id>` o
  `r<hoja>.<fila>`; el analizador valida la forma con una regla fija y rechaza (400) todo lo demás.
- `ManualMovements.update`, `delete` y `unpair` llaman a `MatchService.guard` (6.6.5,
  «Protección»).
- `Importer.preview`/`resolve` construyen el universo de 6.6.3 y llaman a `find_matches` con
  `require_file_side=True`; las decisiones se guardan en `BatchState` (`match_accepted`,
  `match_dismissed`) como las de traspasos; `commit` llama a `apply_in` por cada par aceptado
  tras escribir las filas (`written` = fila → id) y comprueba las lápidas en la deduplicación;
  `rollback` llama a `undo_for_rollback` antes de borrar.

La **proporción de un desdoblamiento** se calcula en un solo sitio, `split_proportions` (`app/core/types.py`),
a partir de las filas `split` de todas las cuentas del instrumento: las filas del mismo día con la misma
proporción (1:10 y 2:20) son un solo evento; si difieren, el día es un **conflicto**: el motor da
`E_SPLIT_INVALID` en todas esas filas y la revisión de precios (`needs_review`, 7.4) lo trata como una
escala desconocida. Lo usan el motor (`app/core/calc/engine.py`) y `app/prices/store.py`.

**Edición del fichero (fase 8b, 6.7).** Núcleo puro en `app/imports/grid.py` (sin base de datos,
red ni logs con valores; probado con hypothesis) y servicio en `app/imports/grid_service.py`:

```python
GridCellJSON = None | str | tuple[Literal["n", "d", "t", "b"], str]  # formato de 6.7.1
RowRef = int | Annotated[str, StringConstraints(pattern=r"^\+[0-9]{1,4}$")]  # row_key o "+k"


class _Op(BaseModel):  # ConfigDict(extra="forbid", frozen=True)
    sheet: Annotated[int, Field(ge=1, le=50)]


class SetCells(_Op):
    op: Literal["set_cells"]
    cells: list[
        tuple[
            RowRef,
            Annotated[int, Field(ge=1, le=200)],
            Annotated[str, Field(max_length=500)] | None,
        ]
    ]


class Paste(_Op):
    op: Literal["paste"]
    row: RowRef
    col: Annotated[int, Field(ge=1, le=200)]
    text: Annotated[str, Field(max_length=2 * 2**20)]


class InsertRows(_Op):
    op: Literal["insert_rows"]
    before: RowRef | None = None
    after: RowRef | None = None
    count: Annotated[int, Field(ge=1, le=1000)]  # exactamente uno de before/after


class AppendRows(_Op):
    op: Literal["append_rows"]
    count: Annotated[int, Field(ge=1, le=1000)]


class DeleteRows(_Op):
    op: Literal["delete_rows"]
    rows: Annotated[list[RowRef], Field(min_length=1, max_length=5000)]


class RestoreRows(_Op):
    op: Literal["restore_rows"]
    rows: Annotated[list[int], Field(min_length=1, max_length=5000)]


class Replace(_Op):
    op: Literal["replace"]
    col: Annotated[int, Field(ge=1, le=200)] | None
    find: Annotated[str, Field(min_length=1, max_length=100)]
    replace: Annotated[str, Field(max_length=500)]


GridOp = Annotated[
    SetCells | Paste | InsertRows | AppendRows | DeleteRows | RestoreRows | Replace,
    Field(discriminator="op"),
]


class GridEditRequest(BaseModel):  # extra="forbid"; límites agregados validados en el modelo
    version: Annotated[int, Field(ge=0)]
    ops: Annotated[list[GridOp], Field(min_length=1, max_length=5000)]


@dataclass(frozen=True)
class GridRowState:  # una fila de import_grid_row en memoria
    sheet: int
    row_key: int
    position: int
    origin: Literal["file", "inserted"]
    deleted: bool
    orig: tuple[CellValue, ...] | None
    cells: tuple[CellValue, ...] | None


@dataclass(frozen=True)
class AppliedOps:
    rows: Sequence[GridRowState]  # solo las filas que cambian (estado nuevo)
    created: Sequence[tuple[int, int]]  # (hoja, row_key) en orden de creación ("+k" → k-ésima)
    undo: Sequence[GridOp]
    redo: Sequence[GridOp]
    cells_written: int
    rows_deleted: int
    rows_restored: int
    changed: bool  # False: el estado neto no cambia (6.7.3, paso 4)


def apply_ops(
    state: Sequence[GridRowState], ops: Sequence[GridOp], limits: GridLimits
) -> AppliedOps: ...  # GridOpError(code, op_index, reason) sin valores
def parse_tsv(text: str, limits: GridLimits) -> list[list[str]]: ...  # 6.7.2, paste
def clean_edit_text(text: str) -> str: ...  # E_GRID_CELL_CHARS; \t \r \n → espacio
def retype(text: str, reference: CellValue) -> CellValue: ...  # regla de tipo de 6.7.1
def to_workbook(
    file_type: FileType, sheets: Sequence[tuple[str, Sequence[GridRowState]]]
) -> Workbook: ...  # filas no eliminadas por position, con row_keys
def record_sha(record: RawRecord) -> str: ...  # 6.7.1
def record_ordinals(records: Iterable[RawRecord]) -> dict[SourceRef, tuple[str, int]]: ...
def tombstone_fp(kind: str, account_id: int | None, sha: str, ordinal: int) -> str: ...
def copy_guard(
    text: str,
) -> str: ...  # prefijo ' de 6.7.7 (la misma regla en grid.js; test cruzado)


@dataclass(frozen=True)
class GridDiffItem:
    sheet: int
    row_key: int | None  # None = error de lote
    label: str  # número de fila del fichero o «nueva k»
    code: str
    field: str | None
    columns: tuple[int, ...]
    changed: bool = False
    new_code: str | None = None
    new_field: str | None = None


@dataclass(frozen=True)
class GridDiff:
    fixed: Sequence[GridDiffItem]
    persisting: Sequence[GridDiffItem]
    new: Sequence[GridDiffItem]
    removed: Sequence[GridDiffItem]
    omitted: Mapping[str, int]  # por grupo, más allá de 500
    warnings_before: int
    warnings_after: int


def diff_errors(
    before: Mapping[tuple[int, int], tuple[str, str | None]],
    after: Mapping[tuple[int, int], tuple[str, str | None]],
    deleted: AbstractSet[tuple[int, int]],
    batch_before: AbstractSet[tuple[str, str | None]],
    batch_after: AbstractSet[tuple[str, str | None]],
) -> GridDiff: ...  # tabla de 6.7.4


class EditCounts(BaseModel):  # extra="forbid"; JSON ≤ 2 KiB (import_batch.edit_counts)
    edited: int
    inserted: int
    deleted: int
    requests: int
    tombstones: int = 0
    fixed: dict[
        Annotated[str, StringConstraints(pattern=r"^E_[A-Z0-9_]{1,40}:[a-z_]{0,40}$")], int
    ] = {}


@dataclass(frozen=True)
class GridCellView:
    text: str
    kind: Literal["s", "n", "d", "t", "b"] | None
    edited: bool
    bidi: bool


@dataclass(frozen=True)
class GridRowView:
    row_key: int
    label: str
    ordinal: int  # ordinal visible (1…) en la hoja
    origin: Literal["file", "inserted"]
    edited: bool
    status: Literal["ok", "duplicate", "skipped", "ignored", "error", "outside"]
    cells: Sequence[GridCellView]
    issues: Sequence[tuple[str, str | None, Literal["error", "warning"], tuple[int, ...]]]
    last_diff: Literal["fixed", "persisting", "new"] | None


@dataclass(frozen=True)
class GridPage:
    batch_id: int
    version: int
    sheet: int
    sheets: Sequence[tuple[int, str, int, int]]  # (índice, nombre, filas visibles, columnas)
    offset: int
    total: int
    rows: Sequence[GridRowView]
    counts: Mapping[str, int]  # errors, warnings, edited, inserted, deleted
    profile_hint: tuple[str, str] | None


@dataclass(frozen=True)
class GridEditResult:
    version: int
    changed: bool
    created: Sequence[tuple[int, int]]
    diff: GridDiff
    counts: Mapping[str, int]
    can_commit: bool
    undo: Sequence[GridOp]
    redo: Sequence[GridOp]
    decisions_dropped: int


class GridService:  # app/imports/grid_service.py; solo `admin`
    def __init__(
        self,
        factory: sessionmaker[Session],
        sandbox: Sandbox,
        *,
        today: Callable[[], date] | None = None,
        limits: GridLimits | None = None,
    ) -> None: ...
    def store_initial(
        self, session: Session, batch: ImportBatch, wb: Workbook, records: Sequence[RawRecord]
    ) -> Literal["available", "unavailable"]:
        ...
        # la llama Importer._preview en la misma transacción que crea el lote

    def page(
        self,
        batch_id: int,
        actor: Actor,
        *,
        sheet: int = 1,
        offset: int = 0,
        limit: int = 200,
        problems: bool = False,
    ) -> GridPage: ...
    def edit(self, batch_id: int, request: GridEditRequest, actor: Actor) -> GridEditResult:
        ...
        # pasos de 6.7.3: E_GRID_NOT_EDITABLE, E_PREVIEW_STALE, E_GRID_STALE, E_GRID_BUSY,
        # E_GRID_LIMIT, E_GRID_CELL_CHARS, E_GRID_ROW_INVALID, E_FILE_READER_KILLED, E_READER_BUSY


class Sandbox(Protocol):  # se amplía el de 6 (paso 2)
    def run_grid(self, job: GridJob, limits: Limits) -> GridParseResult:
        ...
        # GridJob: profile_yaml, kind, file_type, sheets (JSON de 6.7.1 con row_keys y position),
        # today, as_of. GridParseResult (pydantic, extra="forbid"): filas de import_row con
        # position y record_sha, avisos, datos del estado y field_columns por hoja.
```

Reglas: `apply_ops` es determinista (mismo estado y operaciones → mismo resultado) y aplicar
`undo` sobre el resultado devuelve el estado anterior (propiedad con hypothesis); `parse_tsv`
nunca lanza otra excepción que `GridOpError` (fuzzing); el ensamblado (`assemble`) ordena por
`(sheet_index, coalesce(position, row_number))` y excluye de los ordinales las filas con lápida
(6.7.5); la caché de filas de `preview_rows` usa como clave `(batch_id, state, grid_version)`.

### 8.3 Precios (`app/prices`)

```python
@dataclass(frozen=True)
class InstrumentRef:  # lo único del instrumento que sale de la máquina
    isin: str | None
    ticker: str | None
    exchange_mic: str | None
    currency: str
    kind: InstrumentKind


@dataclass(frozen=True)
class SymbolCandidate:  # resultado de resolve(); el administrador lo confirma
    provider_symbol: str  # validado con ^[A-Za-z0-9._-]{1,40}$
    name: str | None
    exchange: str | None
    currency: str | None  # texto saneado, ≤ 120
    last_price: PriceQuote | None  # para que el administrador compruebe el emparejamiento


@dataclass(frozen=True)
class PriceQuote:
    on: date
    price: Price
    currency: str


@dataclass(frozen=True)
class FxQuote:
    on: date
    currency: str
    per_eur: Rate


@dataclass(frozen=True)
class ApiKey:  # secreto; repr() y str() devuelven "***"
    value: str


class PriceProvider(Protocol):
    id: ClassVar[str]  # "yahoo", …; registro cerrado en código
    official: ClassVar[bool]
    kinds: ClassVar[frozenset[InstrumentKind]]
    hosts: ClassVar[frozenset[str]]  # lista blanca; solo en código
    needs_api_key: ClassVar[bool]
    api_key_param: ClassVar[tuple[Literal["query", "header"], str] | None]
    daily_request_budget: ClassVar[int]  # presupuesto de peticiones por día, en código (PRE-D2)
    max_history_days: ClassVar[int | None]

    # Registro estático: PROVIDERS: tuple[type[PriceProvider], ...] en app/prices/registry.py
    def supports(self, ref: InstrumentRef) -> bool: ...
    async def resolve(
        self, ref: InstrumentRef, key: ApiKey | None
    ) -> Sequence[SymbolCandidate]: ...  # solo envía ISIN o ticker
    async def fetch(
        self, symbol: str, currency: str, start: date, end: date, key: ApiKey | None
    ) -> list[PriceQuote]: ...


class FxProvider(Protocol):
    id: ClassVar[str]
    hosts: ClassVar[frozenset[str]]

    async def fetch(self, currencies: frozenset[str], start: date, end: date) -> list[FxQuote]: ...


class GuardedHttpClient(Protocol):  # única vía de salida de red de la aplicación
    async def get(
        self,
        provider: str,
        host: str,
        path: str,
        params: Mapping[str, str],
        *,
        secret: tuple[Literal["query", "header"], str, ApiKey] | None = None,
        accept: Literal["json", "csv"] = "json",
    ) -> object | str:
        ...
        # path: constante del proveedor con, como mucho, provider_symbol codificado como
        # segmento; host ∈ provider.hosts; el secreto nunca aparece en logs ni excepciones


class ProviderKeyStore(Protocol):  # /data/provider_keys.json, 0600
    def get(self, provider: str) -> ApiKey | None: ...
    def set(self, provider: str, key: ApiKey | None, actor: Actor) -> None: ...  # None = borrar
    def is_set(self, provider: str) -> tuple[bool, datetime | None]: ...


@dataclass(frozen=True)
class RefreshReport:
    started_at: datetime
    finished_at: datetime
    fetched: Mapping[str, int]  # proveedor → precios nuevos
    fallbacks: int  # fechas cubiertas por un respaldo explícito
    flagged_for_review: int
    failures: Mapping[str, str]  # proveedor → código de error
    budget_exhausted: frozenset[str]
    disabled_by_auth: frozenset[str]  # 401/403


class PriceService(Protocol):
    async def refresh(
        self, until: date, *, instrument_ids: frozenset[int] | None = None
    ) -> RefreshReport: ...
    async def resolve_source(
        self, instrument_id: int, provider: str, actor: Actor
    ) -> Sequence[SymbolCandidate]: ...  # solo ese proveedor (D-19)
    def confirm_source(
        self, instrument_id: int, provider: str, symbol: str, priority: int, actor: Actor
    ) -> None: ...  # fija confirmed_at (PRE-T4)
    def set_manual(self, instrument_id: int, on: date, price: Price, actor: Actor) -> None: ...
    def import_csv(self, data: bytes, actor: Actor) -> ImportPreview: ...
```

### 8.4 Cálculo (`app/core/calc`, puro: sin base de datos ni red)

```python
@dataclass(frozen=True)
class AccountInfo:
    id: int
    institution_id: int
    type: str
    currency: str
    cash_tracking: bool
    settlement_account_id: int | None
    shares: Mapping[int, Pct]  # holder_id → share_pct
    counts_as_liquidity: bool
    maturity_on: date | None


@dataclass(frozen=True)
class InstrumentInfo:
    id: int
    currency: str
    kind: InstrumentKind
    asset_class: AssetClass


@dataclass(frozen=True)
class MovementRow:  # copia inmutable de una fila de movement
    id: int
    account_id: int
    instrument_id: int | None
    type: MovementType
    trade_date: date
    seq: int
    units: Units | None
    price: Price | None
    amount: Money
    currency: str
    amount_base: Money | None
    fee: Money | None
    tax: Money | None
    cost_override: Money | None
    cash_account_id: int | None
    transfer_peer_id: int | None


class PriceSeries(Protocol):
    def last_on_or_before(self, instrument_id: int, d: date) -> tuple[date, Price] | None: ...


class FxSeries(Protocol):
    def to_base(self, currency: str, d: date) -> tuple[date, Rate]: ...  # FxMissing si no hay


@dataclass(frozen=True)
class Ledger:  # instantánea inmutable construida por app/db
    base_currency: str
    accounts: Mapping[int, AccountInfo]
    instruments: Mapping[int, InstrumentInfo]
    movements: Sequence[MovementRow]  # ya en el orden de 4.3
    prices: PriceSeries  # sin los precios needs_review
    fx: FxSeries


@dataclass(frozen=True)
class DeclaredLine:
    instrument_id: int | None
    units: Units | None
    price: Price | None
    price_date: date | None
    value: Money | None
    currency: str


@dataclass(frozen=True)
class DeclaredSnapshot:  # position_snapshot + sus declared_position
    snapshot_id: int
    account_id: int
    as_of: date
    complete: bool
    lines: Sequence[DeclaredLine]


@dataclass(frozen=True)
class Lot:
    units: Units
    cost_base: Money
    acquired_on: date


@dataclass(frozen=True)
class Holding:
    account_id: int
    instrument_id: int | None  # None = caja
    units: Units | None
    price: Price | None
    price_date: date | None
    value_base: Money
    cost_base: Money | None
    unrealized_base: Money | None
    flags: int


@dataclass(frozen=True)
class DailyPoint:
    on: date
    value: Money
    inflow: Money
    outflow: Money
    cost: Money
    flags: int


@dataclass(frozen=True)
class RealizedGain:
    on: date
    account_id: int
    instrument_id: int
    units: Units
    proceeds_base: Money
    cost_base: Money
    gain_base: Money
    acquired_on: date


@dataclass(frozen=True)
class PerformanceSummary:
    start: date
    end: date
    value_start: Money
    value_end: Money
    net_flows: Money
    gain: Money  # value_end − value_start − net_flows
    twr: Decimal
    twr_annualized: Decimal | None
    xirr: Decimal | None  # None = no calculable
    income_gross: Money
    taxes: Money
    fees: Money
    income_net: Money  # 5.4 bis
    trading_costs: Money  # informativo, ya incluido en coste e importes
    realized: Money
    unrealized: Money
    flags: int


class Calculator:
    def __init__(self, ledger: Ledger) -> None: ...
    def lots(self, account_id: int, instrument_id: int, on: date) -> list[Lot]: ...
    def holdings(self, scope: Scope, on: date) -> list[Holding]: ...
    def daily(self, scope: Scope, start: date, end: date) -> list[DailyPoint]: ...
    def realized(self, scope: Scope, start: date, end: date) -> list[RealizedGain]: ...
    def summary(self, scope: Scope, start: date, end: date) -> PerformanceSummary: ...


def twr(points: Sequence[DailyPoint], v_before: Money) -> Decimal: ...
def xirr(flows: Sequence[tuple[date, Money]]) -> Decimal: ...  # lanza XirrNoSolution


@dataclass(frozen=True)
class Tolerances:
    units: Units = Decimal("0.001")
    cash: Money = Decimal("0.01")
    value: Money = Decimal("1.00")


@dataclass(frozen=True)
class ReconciliationLine:
    instrument_id: int | None
    currency: str
    declared_units: Units | None
    computed_units: Units | None
    declared_cash: Money | None
    computed_cash: Money | None
    status: Literal["ok", "diff", "missing_in_ledger", "missing_in_file"]
    value_warning: bool


@dataclass(frozen=True)
class ReconciliationReport:
    account_id: int
    as_of: date
    lines: Sequence[ReconciliationLine]
    ok: bool


def reconcile(
    snapshot: DeclaredSnapshot,
    calc: Calculator,
    tol: Tolerances,
    instrument_currencies: dict[int, str] | None = None,
) -> ReconciliationReport:
    ...
    # instrument_currencies: divisa de cada instrumento (el aviso de valor, informativo, se omite en
    # una línea declarada en otra divisa; las líneas missing_in_file llevan la divisa del instrumento)


def opening_from_snapshot(
    snapshot: DeclaredSnapshot,
    prices: PriceSeries,
    *,
    base_currency: str | None = None,
    fx: FxSeries | None = None,
) -> list[MovementRow]: ...  # 6.3 paso 3; adjustments sin id; lanza FxMissing
```

**Periodos y variación de precio (fase 7; `app/core/calc/periods.py` y
`app/core/calc/price_change.py`, puros).** Una sola definición de los periodos para los gráficos
(`/charts/.../series.json`), la página de instrumento y la variación de precio, igual a la que ya
usan los gráficos:

```python
Period = Literal["1m", "6m", "ytd", "1y", "5y", "all"]

def period_start(period: Period, today: date, *, first_activity: date | None = None) -> date:
    # 1m: today − 30 días; 6m: today − 182; ytd: 1 de enero de today.year; 1y: today − 364;
    # 5y: today − 1 825; all: first_activity (o today si es None). El periodo es [start, today].

PriceChangePeriod = Literal["1m", "6m", "ytd", "1y"]

@dataclass(frozen=True)
class PriceChange:
    period: PriceChangePeriod
    reference_on: date | None; reference_price: Price | None   # último precio ≤ start − 1 día
    end_on: date | None; end_price: Price | None               # último precio ≤ today
    split_factor: Decimal                # Π split_from / split_to en (reference_on, end_on]; 1 si no hay
    change: Decimal | None               # end_price / (reference_price × split_factor) − 1; None = sin datos
    reason: Literal["no_price", "no_reference", "reference_too_old", "split_conflict"] | None
    stale_end: bool                      # end_on con más de stale_price_days días hábiles (5.3)

def price_changes(prices: PriceSeries, splits: Sequence[tuple[date, int, int]],
                  instrument_id: int, today: date, *, stale_price_days: int = 5,
                  max_reference_gap_days: int = 7,
                  split_conflicts: Sequence[date] = ()) -> list[PriceChange]: ...
    # splits: (fecha, split_from, split_to) de split_proportions (8.2), sin conflictos;
    # split_conflicts: fechas en conflicto; un periodo que contiene una da `change` None y `split_conflict`
```

Reglas: la referencia es el cierre de la víspera del periodo (`period_start − 1 día`), como
`V_{s−1}` en el TWR (5.5), de modo que, para una posición mantenida sin flujos ni rendimientos, la
variación de precio coincide con el TWR del instrumento en divisa del instrumento. `PriceSeries` ya
excluye los precios `needs_review`. Sin ningún precio ≤ hoy: `no_price`. Sin precio ≤ la fecha de
referencia: `no_reference`. Si el precio de referencia es de más de `max_reference_gap_days` días
naturales antes de la fecha de referencia: `reference_too_old`. En esos tres casos `change` es
`None` («sin datos»). La variación es **en la divisa del instrumento**, sin tipo de cambio; se
presenta con 2 decimales y se calcula con `CALC_CONTEXT` (5.1).

**Ejemplo (a mano; instrumento inventado; hoy = 2026-06-22).** Precios: 2025-06-20 8,00;
2025-12-19 9,00; 2025-12-31 10,00; 2026-05-22 11,50; 2026-06-22 12,00. Fechas de referencia:
1m → 2026-05-22 (hoy − 31); 6m → 2025-12-21 (hoy − 183; último precio ≤: 2025-12-19, 2 días antes);
ytd → 2025-12-31; 1y → 2025-06-22 (hoy − 365; último precio ≤: 2025-06-20). Resultado:
1m = 12,00 / 11,50 − 1 = 0,0434782… → **4,35 %**; 6m = 12,00 / 9,00 − 1 = **33,33 %**; ytd =
12,00 / 10,00 − 1 = **20,00 %**; 1y = 12,00 / 8,00 − 1 = **50,00 %**.

Variante con un desdoblamiento 1:2 el 2026-03-02 (los precios posteriores cotizan a la mitad:
2026-05-22 5,75 y 2026-06-22 6,00; los anteriores no cambian): 1m = 6,00 / 5,75 − 1 = **4,35 %**
(factor 1: el desdoblamiento no está en (2026-05-22, 2026-06-22]); 6m = 6,00 / (9,00 × 0,5) − 1 =
**33,33 %**; ytd = 6,00 / (10,00 × 0,5) − 1 = **20,00 %**; 1y = 6,00 / (8,00 × 0,5) − 1 =
**50,00 %**: las mismas cifras que sin desdoblamiento. Variante sin el precio del 2025-06-20 y con
el anterior el 2025-06-10: 1y es `reference_too_old` (12 días > 7) y `change` es `None`.

### 8.4 bis Ingresos, gastos y ahorro (`app/core/categorize.py`, `app/core/calc`)

```python
# Fase 8a: PlannedExpenseInfo desaparece; lo sustituye PlannedItemInfo (8.4 ter). Los parámetros
# `planned` de abajo pasan a ser Sequence[PlannedItemInfo]; MonthStats.planned_by_category sigue
# siendo de gasto y se añade planned_income_by_category (5.10, «Previsto»).


@dataclass(frozen=True)
class CategoryInfo:
    id: int
    parent_id: int | None
    kind: CategoryKind


@dataclass(frozen=True)
class CategoryRuleSpec:
    id: int
    priority: int
    field: Literal["description", "counterparty"]
    op: Literal["equals", "starts_with", "contains"]
    value: str  # ya normalizado
    sign: Literal["any", "positive", "negative"]
    account_id: int | None
    category_id: int


@dataclass(frozen=True)
class CategorizableRow:  # vista mínima de un movimiento o de una fila importada
    account_id: int
    amount: Money
    description: str | None
    counterparty: str | None


def is_categorizable(m: MovementRow, account: AccountInfo) -> bool: ...  # 5.10
def match_rule(
    row: CategorizableRow, rules: Sequence[CategoryRuleSpec]
) -> CategoryRuleSpec | None: ...  # puro; reglas ya ordenadas (priority, id)


@dataclass(frozen=True)
class CashflowRow:  # movimiento categorizable ya convertido a divisa base
    on: date
    account_id: int
    type: MovementType
    amount_base: Money
    category_id: int | None


@dataclass(frozen=True)
class MonthStats:
    month: date  # día 1 del mes
    income: Money
    expense: Money
    savings: Money
    savings_rate: Decimal | None  # None = no calculable
    expense_by_category: Mapping[int | None, Money]  # hoja y primer nivel; None = sin categoría
    income_by_category: Mapping[int | None, Money]
    planned_by_category: Mapping[int, Money]
    s_flows: Money
    s_results: Money  # partes de savings (5.10)


@dataclass(frozen=True)
class RollingStats:
    months: int  # 3 o 12
    avg_income: Money | None
    avg_expense: Money | None
    avg_savings: Money | None
    period_rate: Decimal | None  # Σ savings / Σ income


@dataclass(frozen=True)
class WealthBridge:  # ΔV = S + R + X (identidad exacta)
    month: date
    delta_value: Money
    savings: Money
    returns: Money
    other: Money


@dataclass(frozen=True)
class ProjectionPoint:
    month: date
    value: Money
    value_zero_return: Money


class CashflowCalculator:
    def __init__(
        self,
        rows: Sequence[CashflowRow],
        categories: Mapping[int, CategoryInfo],
        planned: Sequence[PlannedItemInfo],
    ) -> None: ...
    def month(self, month: date, account_id: int | None = None) -> MonthStats: ...
    def rolling(self, end_month: date, months: Literal[3, 12]) -> RollingStats: ...
    def compare(
        self, month: date
    ) -> Mapping[Literal["prev", "prev_year", "avg12"], Mapping[str, Decimal | None]]: ...


def wealth_bridge(stats: MonthStats, perf: PerformanceSummary) -> WealthBridge: ...
def project(
    p0: Money, monthly_savings: Money, annual_return: Decimal, months: int, start: date
) -> list[ProjectionPoint]: ...  # 5.10; i = (1+r)^(1/12) − 1
```

**Servicios (fase 4b, `app/cashflow/categories.py` y `app/cashflow/service.py`).** Sin rutas HTTP
todavía (la fase 5 las monta y traduce los códigos cerrados a estados). Niveles a nivel de servicio:
`guest` recibe `PermissionError("E_FORBIDDEN")` en **todos** los métodos; `viewer` solo lee (con
descripciones y contrapartes); solo `admin` escribe. Ningún error, log ni fila de `audit_log` lleva
descripciones, contrapartes, nombres de categoría ni valores de regla.

```python
class Categories:  # app/cashflow/categories.py
    def __init__(self, factory, *, clock=time.monotonic, time_budget: float = 60.0) -> None: ...
    # lectura (V)
    def tree(
        self, actor, locale="es", *, include_archived=False
    ) -> list[CategoryView]: ...  # en profundidad
    def rules(self, actor) -> list[RuleView]: ...  # por (priority, id)
    # categorías (A): dos niveles, mismo tipo que el padre, nombre único por padre (propio o traducido)
    def create_category(self, name, actor, *, parent_id=None, kind=None) -> int: ...
    def update_category(
        self, category_id, actor, *, name=None, parent_id=UNSET, sort_order=None
    ) -> None: ...
    def archive_category(self, category_id, actor, *, archived=True) -> None: ...  # no se borra
    # reglas (A): como mucho 500 en total; valor normalizado de 1 a 100 caracteres, literal
    def create_rule(self, data: RuleInput, actor) -> int: ...
    def update_rule(self, rule_id, data: RuleInput, actor) -> None: ...
    def delete_rule(self, rule_id, actor) -> None: ...
    def reorder_rules(self, ordered_ids, actor) -> None: ...  # prioridades 10, 20, 30...
    def propose_rule(
        self, movement_id, actor, *, field="counterparty"
    ) -> RuleProposal: ...  # no escribe
    # asignación manual (A): lote de ≤ 500 ids, todo o nada, solo movimientos categorizables
    def set_category(
        self, movement_ids, category_id: int | None, actor
    ) -> int: ...  # `manual`; None = quitar
    def release_to_rules(
        self, movement_ids, actor
    ) -> int: ...  # quita la marca manual y aplica las reglas
    # lote (A): una tarea a la vez, 60 s como máximo, `category.bulk_apply` en audit_log (solo recuentos)
    def bulk_preview(self, options: BulkOptions, actor) -> BulkPreview: ...
    def bulk_confirm(
        self, preview: BulkPreview, actor
    ) -> BulkResult: ...  # exactamente lo que mostró la vista previa


class CashflowService:  # app/cashflow/service.py (solo lectura, V)
    def __init__(self, factory, *, today=None) -> None: ...
    def month(
        self, month, actor, *, account_id=None
    ) -> MonthReport: ...  # mes + medias 3/12 + comparativa
    def series(self, actor, *, end_month=None, months=12, account_id=None) -> list[MonthStats]: ...
    def bridge(self, month, actor) -> WealthBridge: ...  # ΔV = S + R + X, hogar
    def bridge_series(self, actor, *, end_month=None, months=12) -> BridgeSeries: ...
    def projection(
        self, actor, *, return_pct=None, savings_window=None, horizon_months=None
    ) -> Projection: ...
    def projection_defaults(
        self, actor
    ) -> tuple[Decimal, int, int]: ...  # de los ajustes `projection_*`


SIMULATION_TEXT: Mapping[str, str]  # texto fijo es/en; `Projection.text(locale)` lo devuelve
```

Códigos cerrados (el mapeo HTTP de la fase 5: `*_NOT_FOUND` 404, `E_BULK_BUSY`, `E_BULK_STALE`,
`E_CATEGORY_NAME_EXISTS`, `E_CATEGORY_HAS_RULES` 409, `CashflowParamError` 400, `E_FORBIDDEN` 403, el
resto 400): `E_CATEGORY_NOT_FOUND`, `E_CATEGORY_NAME`, `E_CATEGORY_NAME_EXISTS`, `E_CATEGORY_KIND`,
`E_CATEGORY_DEPTH`, `E_CATEGORY_SYSTEM`, `E_CATEGORY_ARCHIVED`, `E_CATEGORY_PARENT_ARCHIVED`,
`E_CATEGORY_HAS_RULES`, `E_CATEGORIES_LIMIT`, `E_RULE_NOT_FOUND`, `E_RULES_LIMIT`, `E_RULE_VALUE_EMPTY`,
`E_RULE_VALUE_TOO_LONG`, `E_RULE_FIELD`, `E_RULE_OP`, `E_RULE_SIGN`, `E_RULE_PRIORITY`,
`E_RULE_NO_TEXT`, `E_RULE_REORDER`, `E_RULE_VALUE_CHARS` (carácter de control o de formato), `E_RULE_VALUE_PERSONAL` (el valor contiene un IBAN), `E_RULE_ZERO_AMOUNT` (propuesta de regla desde un importe 0), `E_ACCOUNT_NOT_FOUND`, `E_MOVEMENT_NOT_FOUND`,
`E_NOT_CATEGORIZABLE`, `E_BATCH_TOO_LARGE`, `E_BATCH_EMPTY`, `E_BULK_BUSY`, `E_BULK_TIMEOUT`,
`E_BULK_STALE`, `E_BULK_RANGE`, `E_PROJECTION_RETURN`, `E_PROJECTION_WINDOW`,
`E_PROJECTION_MONTHS`, `E_MONTH_RANGE`, `E_SERIES_RANGE`, `E_FX_MISSING`, `E_LOCALE`, y en la
importación `E_CATEGORY_NOT_FOUND`, `E_CATEGORY_ARCHIVED`, `E_TOO_MANY_OVERRIDES` y `E_PREVIEW_STALE` (las reglas o categorías cambiaron desde la vista previa de modo que las categorías propuestas ya no son las que vio el usuario: se vuelve a la vista previa).

Los errores de estos servicios heredan de `CashflowDomainError` (con `code`), no de `ImportError_`; las comprobaciones de nivel y la fecha local salen de `app.core.roles` y `app.db.clock` (`app.prices.settings` los reexporta). `MonthReport.warnings` lleva avisos cerrados, p. ej. `W_PLANNED_FX_MISSING` (un gasto previsto en una divisa sin tipo de cambio queda fuera de los importes previstos en lugar de romper el mes).

### 8.4 ter Previsión e informes (fase 8a, 0.1.0.dev3)

Funciones puras (sin base de datos, red ni `float`; `localcontext` de 5.1) en `app/core/calc`;
servicios con sesión en `app/forecast` y `app/reports`. Las firmas son el contrato entre agentes;
los nombres privados son libres.

```python
# app/core/calc/model.py
Direction = Literal["income", "expense"]
Recurrence = Literal["none", "monthly", "quarterly", "semiannual", "yearly", "months"]
GroupKey = tuple[Literal["counterparty", "category"], str]  # (tipo, clave 64 hex o id decimal)


@dataclass(frozen=True)
class PlannedItemInfo:  # sustituye a PlannedExpenseInfo
    id: int
    direction: Direction
    amount: Money
    amount_min: Money | None
    amount_max: Money | None
    fixed: bool
    currency: str
    first_due: date
    recurrence: Recurrence
    months: frozenset[int]
    until: date | None
    tracked_from: date
    category_id: int | None
    account_id: int | None
    counterparty_key: str | None
    active: bool


# app/core/calc/cashflow.py (se amplía la función existente)
def planned_occurrences(p: PlannedItemInfo, start: date, end: date) -> list[date]: ...  # 5.8.1
def planned_in_base_lenient(
    items: Iterable[PlannedItemInfo], base_currency: str, fx: FxSeries, on: date
) -> tuple[list[PlannedItemInfo], int]: ...  # convierte amount, min y max


# app/core/calc/forecast.py
OccurrenceSource = Literal["planned"]  # la 0.1.0.dev6 añade "loan" y "deposit" (15.2)


@dataclass(frozen=True)
class Occurrence:
    source: OccurrenceSource
    ref: int  # ref = planned_item.id (o el id del préstamo o cuenta)
    due: date
    direction: Direction
    expected: Money
    low: Money
    high: Money  # ya en divisa base


class ForecastSource(Protocol):
    def occurrences(self, start: date, end: date) -> Iterable[Occurrence]: ...


class PlannedItemsSource:  # ForecastSource sobre partidas ya convertidas a base
    def __init__(self, items: Sequence[PlannedItemInfo]) -> None: ...
    def occurrences(self, start: date, end: date) -> Iterable[Occurrence]: ...


@dataclass(frozen=True)
class CountedRow:  # movimiento contado (5.10) con su aportación (5.11)
    movement_id: int
    on: date
    account_id: int
    currency: str
    amount: Money
    amount_base: Money  # con signo, como en movement
    category_id: int | None
    side: Direction
    value: Money
    cp_key: str | None  # clave de `counterparty` (5.11); None si no tiene
    desc_key: str | None  # clave de `description` (solo para el ranking)


@dataclass(frozen=True)
class ScenarioPoint:
    month: date
    income: Money
    expense: Money
    income_low: Money
    income_high: Money
    expense_low: Money
    expense_high: Money
    conservative: Money
    planned: Money
    estimated: Money | None
    estimated_low: Money | None
    estimated_high: Money | None


def project_scenarios(
    liquidity: Money,
    sources: Sequence[ForecastSource],
    expected: Sequence[Money] | None,  # N_k de cada mes (monthly_net, 16.3.9); None: sin estimado
    today: date,
    horizon_months: int,
    *,
    liquidity_cash: Money | None = None,  # L sin los depósitos a plazo (5.8.5)
) -> list[ScenarioPoint]: ...  # 5.8.2


# app/core/calc/recurring.py
@dataclass(frozen=True)
class RecurringProposal:
    direction: Direction
    group: GroupKey
    recurrence: Literal["monthly", "yearly", "months"]
    months: frozenset[int]
    expected: Money
    amount_min: Money
    amount_max: Money
    fixed: bool
    first_due: date
    category_id: int | None
    movement_ids: tuple[int, ...]  # los que la justifican (para mostrarlos)
    currency: str | None = None  # divisa del grupo; None = varias (importes en base)


def rule_text(
    p: RecurringProposal,
) -> str: ...  # "monthly:", "yearly:" o "months:6,12" (5.8.3; app/forecast/service.py)
def group_of(row: CountedRow) -> tuple[Direction, GroupKey] | None: ...  # 5.8.3
def covered_groups(
    rows: Sequence[CountedRow],
    items: Sequence[PlannedItemInfo],
    linked: Mapping[int, int],
    categories: Mapping[int, CategoryInfo],
    today: date,
    horizon_months: int,
) -> frozenset[tuple[Direction, GroupKey]]: ...  # exclusiones «ya cubiertos» (5.8.3)
def detect_recurring(
    rows: Sequence[CountedRow],
    ref_month: date,
    today: date,
    *,
    excluded: AbstractSet[tuple[Direction, GroupKey]],
) -> list[RecurringProposal]: ...  # orden de 5.8.3; independiente del orden de entrada


class MonthlyGroups:  # regla mensual (5.12), agrupando las filas una sola vez
    def __init__(self, rows: Sequence[CountedRow]) -> None: ...
    def at(
        self, month: date, among: AbstractSet[tuple[Direction, GroupKey]] | None = None
    ) -> frozenset[tuple[Direction, GroupKey]]: ...


# app/core/calc/planned_links.py
@dataclass(frozen=True)
class OccurrenceRef:
    item_id: int
    due: date


@dataclass(frozen=True)
class LinkProposal:
    occurrence: OccurrenceRef
    movement_id: int
    days: int


@dataclass(frozen=True)
class AmbiguousOccurrence:
    occurrence: OccurrenceRef
    candidates: Sequence[LinkProposal]  # ≤ AMBIGUOUS_SHOWN


@dataclass(frozen=True)
class LinkResult:
    proposals: Sequence[LinkProposal]
    ambiguous: Sequence[AmbiguousOccurrence]
    truncated: bool


def link_relation(
    item: PlannedItemInfo, due: date, row: CountedRow, categories: Mapping[int, CategoryInfo]
) -> LinkProposal | None: ...  # 5.8.4, 1–5
def find_planned_links(
    items: Sequence[PlannedItemInfo],
    occurrences: Sequence[OccurrenceRef],
    rows: Sequence[CountedRow],
    categories: Mapping[int, CategoryInfo],
    *,
    dismissed: AbstractSet[tuple[OccurrenceRef, int]] = frozenset(),
    linked_occurrences: AbstractSet[OccurrenceRef] = frozenset(),
    linked_movements: AbstractSet[int] = frozenset(),
    pair_budget: int = MATCH_PAIR_BUDGET,
) -> LinkResult: ...


@dataclass(frozen=True)
class ActualLine:
    occurrence: OccurrenceRef
    direction: Direction
    planned: Money
    actual: Money
    status: Literal["linked", "pending", "overdue"]


def forecast_error(
    lines: Sequence[ActualLine], today: date
) -> Decimal | None: ...  # WAPE; None = sin historial


# app/core/calc/reports.py
@dataclass(frozen=True)
class ReportFilter:
    start: date
    end: date
    weights: Mapping[int, Decimal]  # account_id → w (5.11); las cuentas ausentes no cuentan
    categories: frozenset[int] | None  # None = todas; ya expandidas con sus hijas
    include_uncategorized: bool


CompareMode = Literal["none", "prev", "prev_year", "avg12"]
PeriodKind = Literal["month", "quarter", "year", "last12", "range"]


def period_bounds(
    kind: PeriodKind, ref: str | None, start: date | None, end: date | None, today: date
) -> tuple[date, date]: ...  # E_REPORT_PERIOD / RANGE
def reference_period(
    kind: PeriodKind, start: date, end: date, mode: CompareMode
) -> tuple[date, date, int] | None: ...  # (inicio, fin, factor avg12)


class ReportCalculator:
    def __init__(
        self,
        rows: Sequence[CountedRow],
        categories: Mapping[int, CategoryInfo],
        first_month: date | None,
    ) -> None: ...
    def breakdown(
        self, f: ReportFilter, *, compare: CompareMode = "none", kind: PeriodKind = "month"
    ) -> Breakdown: ...
    def category_series(self, f: ReportFilter, category_id: int) -> CategorySeries: ...
    def compare(self, f: ReportFilter, mode: CompareMode, kind: PeriodKind) -> Comparison: ...
    def flow(self, f: ReportFilter) -> Flow: ...  # Σ izquierda = Σ derecha
    def heatmap(self, f: ReportFilter, side: Direction) -> Heatmap: ...
    def counterparties(self, f: ReportFilter, side: Direction, *, limit: int = 20) -> Ranking: ...
    def savings_rate(self, f: ReportFilter, end_month: date, months: int) -> list[RatePoint]: ...
    def fixed_variable(
        self, f: ReportFilter, end_month: date, months: int, *, linked_recurring: AbstractSet[int]
    ) -> list[FixedVariablePoint]: ...


def value_by_group(
    calc: Calculator, on: date, group: Literal["kind", "asset_class"]
) -> Mapping[str, Money]: ...  # 5.12; Σ = valor del hogar (se prueba)
def heat_class(value: Money, max_value: Money) -> int: ...  # 0–9 (5.11)
```

`Breakdown`, `CategorySeries`, `Comparison`, `Flow`, `Heatmap`, `Ranking`, `RatePoint` y
`FixedVariablePoint` son `dataclass(frozen=True)` con exactamente los campos de 5.11 y 5.12 (sin
textos: categorías por id y grupos por clave; el servicio añade nombres y enlaces).

```python
# app/cashflow/keys.py
def cp_key(secret: bytes, text: str, *, field: Literal["cp", "desc"] = "cp") -> str: ...  # 5.11


# app/reports/layout.py (puro, Decimal)
def sankey_layout(
    flow: Flow, width: int, height: int
) -> SankeyGeometry: ...  # rectángulos y trayectos SVG
# app/reports/xlsx_writer.py
def write_xlsx(header: Sequence[str], rows: Sequence[Sequence[str | Decimal]]) -> bytes: ...
# app/reports/export.py
def export_table(
    report: str, table: ReportTable, fmt: Literal["csv", "xlsx"]
) -> tuple[bytes, str]: ...


class ReportsService:  # app/reports/service.py; solo lectura (V)
    def __init__(self, factory, *, secret: bytes, today=None) -> None: ...
    def breakdown(
        self, actor, q: ReportQuery
    ) -> dict: ...  # el mismo dict para la página y el .json
    def category(self, actor, category_id: int, q: ReportQuery) -> dict: ...
    def compare(self, actor, q: ReportQuery) -> dict: ...
    def flow(self, actor, q: ReportQuery) -> dict: ...
    def heatmap(self, actor, q: ReportQuery, side: Direction) -> dict: ...
    def counterparties(self, actor, q: ReportQuery, side: Direction) -> dict: ...
    def networth(self, actor, span: Period, group: str) -> dict: ...
    def savings_rate(self, actor, q: SeriesQuery) -> dict: ...
    def fixed_variable(self, actor, q: SeriesQuery) -> dict: ...
    def export(
        self, actor, report: str, q: ReportQuery, fmt: str
    ) -> tuple[bytes, str]: ...  # audita report.export


class ForecastService:  # app/forecast/service.py
    def __init__(self, factory, *, secret: bytes, today=None) -> None: ...
    # lectura (V)
    def items(self, actor) -> list[PlannedItemView]: ...
    def scenarios(self, actor) -> dict: ...  # 5.8.2 + liquidez y cobertura
    def calendar(self, actor) -> dict: ...  # 5.12
    def proposals(self, actor, section: Literal["proposals", "dismissed"]) -> dict: ...
    def actual(self, actor, month: date) -> dict: ...  # 5.8.4, vista del mes y WAPE
    def links(
        self,
        actor,
        start: date,
        end: date,
        section: Literal["proposals", "ambiguous", "applied", "dismissed"],
        page: int,
    ) -> dict: ...
    # escritura (A); cada una en una transacción BEGIN IMMEDIATE que revalida
    def create_item(self, data: PlannedItemInput, actor) -> int: ...
    def update_item(self, item_id: int, data: PlannedItemInput, actor) -> None: ...
    def delete_item(self, item_id: int, actor) -> None: ...  # borra sus enlaces (CASCADE)
    def accept_proposal(
        self,
        group: tuple[Direction, GroupKey],
        rule: str,  # rule_text de 5.8.3
        data: PlannedItemInput,
        actor,
    ) -> int: ...
    def dismiss_proposal(self, group: tuple[Direction, GroupKey], actor) -> None: ...  # idempotente
    def restore_proposal(self, dismissal_id: int, actor) -> None: ...
    def apply_links(self, keys: Sequence[tuple[OccurrenceRef, int]], actor) -> int: ...  # ≤ 500
    def dismiss_link(self, key: tuple[OccurrenceRef, int], actor) -> None: ...
    def undo_link(self, link_id: int, actor) -> None: ...  # borra el applied y deja un dismissed
    def restore_link(self, link_id: int, actor) -> None: ...  # borra el dismissed
```

`PlannedItemInput` es un modelo pydantic (`extra="forbid"`, `hide_input_in_errors=True`) con las
columnas editables de `planned_item` (no `tracked_from`, `origin` ni `counterparty_key`, que pone el
servicio; la última, desde `replaces`). Niveles como 8.4 bis: `guest` → `E_FORBIDDEN` en todos los métodos; `viewer` solo lee.

Códigos cerrados nuevos (mapeo HTTP: `*_NOT_FOUND` 404; `E_PROPOSAL_STALE`, `E_LINK_STALE`,
`E_LINK_NOT_ELIGIBLE` y `E_ITEM_HAS_LINKS` 409; `E_FORBIDDEN` 403; el resto 400):
`E_ITEM_HAS_LINKS`, `E_PLANNED_NOT_FOUND`,
`E_PLANNED_LIMIT`, `E_PLANNED_AMOUNT`, `E_PLANNED_RANGE`, `E_PLANNED_MONTHS`,
`E_PLANNED_RECURRENCE`, `E_PLANNED_REPLACES`, `E_PLANNED_CATEGORY_KIND`, `E_PLANNED_ACCOUNT`, `E_PLANNED_DATE`,
`E_PROPOSAL_NOT_FOUND`, `E_PROPOSAL_STALE`, `E_LINK_NOT_FOUND`, `E_LINK_STALE`,
`E_LINK_NOT_ELIGIBLE`, `E_LINK_RANGE`, `E_REPORT_PERIOD`, `E_REPORT_RANGE`, `E_REPORT_FILTER`,
`E_REPORT_EXPORT`. Avisos: `W_PLANNED_FX_MISSING`, `W_FORECAST_SHORT_HISTORY`,
`W_RECUR_TRUNCATED`, `W_LINK_TRUNCATED`, `W_REPORT_IN_PROGRESS`, `W_REPORT_UNASSIGNED_ACCOUNTS`.
Acciones nuevas de `audit_log`: `forecast.proposal_accept`, `forecast.proposal_dismiss`,
`forecast.proposal_restore`, `forecast.link_apply`, `forecast.link_dismiss`,
`forecast.link_undo`, `forecast.link_restore` y `report.export`, con ids, enumeraciones y
recuentos; nunca importes, nombres de partidas, contrapartes, claves de contraparte ni categorías.

### 8.4 quater Bienes, préstamos y patrimonio neto (fase 8c, 0.1.0.dev6)

Funciones puras en `app/core/calc` (sin base de datos, red ni `float`; `localcontext` de 5.1;
dueño `calculo-financiero`); servicios con sesión en `app/wealth` y fuentes de índices en
`app/prices/indices` (dueño `backend`). Las firmas son el contrato entre agentes.

```python
# app/core/calc/model.py (se amplía)
OccurrenceSource = Literal["planned", "loan", "deposit"]      # sustituye a la de 8.4 ter
AssetClassW = Literal["real_estate", "vehicle", "other"]
ValuationModel = Literal["index", "age_table", "fixed_rate", "none"]
Frequency = Literal["monthly", "quarterly", "semiannual", "annual"]   # s = 1, 3, 6, 12
AmortSystem = Literal["french", "german", "bullet", "us_fixed", "us_arm"]
DayCount = Literal["30_360", "act_365", "act_360"]
RateType = Literal["fixed", "variable", "mixed"]

class LoanError(ValueError):             # code: E_LOAN_* de 5.13 (y no lleva importes ni nombres)
    code: str; detail: Mapping[str, int | str]   # p. ej. {"seq": 12} o {"date": "2026-01-01"}

# app/core/calc/assets.py
@dataclass(frozen=True)
class AssetInfo:
    id: int; asset_class: AssetClassW; currency: str
    acquired_on: date; acquisition_price: Money | None; sold_on: date | None
    model: ValuationModel; series_id: int | None; table_key: str | None
    use_start_on: date | None; reference_price: Money | None; annual_rate: Pct | None   # en %
    shares: Mapping[int, Pct]            # holder_id → share_pct (vacío = sin titulares)

@dataclass(frozen=True)
class ValuationRow:
    on: date; value: Money; origin: Literal["appraisal", "transaction", "own_estimate"]

class IndexSeriesView(Protocol):         # sin los puntos needs_review
    def last_on_or_before(self, series_id: int, d: date) -> tuple[date, Decimal] | None: ...
    def points(self, series_id: int) -> Sequence[tuple[date, Decimal]]: ...

@dataclass(frozen=True)
class DepreciationRow:
    table_key: str; valid_from_year: int; min_years: int; pct: Pct

@dataclass(frozen=True)
class AssetValue:
    on: date; value: Money                # en la divisa del bien, a céntimos
    estimated: bool
    basis: Literal["valuation", "reference", "acquisition"] | None; basis_on: date | None
    data_on: date | None                  # punto I(d) usado, si el modelo es index
    warning: Literal["W_ASSET_NO_VALUE", "W_INDEX_MISSING"] | None

def depreciation_pct(rows: Sequence[DepreciationRow], table_key: str, use_start: date,
                     on: date) -> Pct: ...                                        # 5.13.1
def asset_value(asset: AssetInfo, valuations: Sequence[ValuationRow], index: IndexSeriesView,
                tables: Sequence[DepreciationRow], on: date) -> AssetValue: ...   # 5.13.1
def series_cagr(points: Sequence[tuple[date, Decimal]], years: Literal[5, 10]
                ) -> Decimal | None: ...                                          # tasa media

# app/core/calc/loans.py
@dataclass(frozen=True)
class LoanTerms:
    id: int; currency: str; principal: Money
    signed_on: date; first_payment_on: date; n_payments: int; frequency: Frequency
    system: AmortSystem; day_count: DayCount; rate_type: RateType
    initial_rate: Pct; spread: Pct | None; fixed_months: int | None; review_months: int | None
    floor: Pct | None; cap: Pct | None
    arm_initial_cap: Pct | None; arm_periodic_cap: Pct | None; arm_lifetime_cap: Pct | None

@dataclass(frozen=True)
class RateEntry:
    effective_from: date; kind: Literal["index", "rate"]; value: Pct

@dataclass(frozen=True)
class LoanEventRow:
    id: int; kind: Literal["prepayment", "grace", "novation"]; on: date
    amount: Money | None; fee: Money | None
    mode: Literal["reduce_term", "reduce_payment"] | None; periods: int | None

@dataclass(frozen=True)
class Installment:
    seq: int; due: date; rate: Pct                  # tipo anual aplicado, en %
    payment: Money; interest: Money; principal: Money; balance_after: Money
    grace: bool
    rate_source: Literal["initial", "index", "rate", "held"]

@dataclass(frozen=True)
class AppliedEvent:
    event_id: int; after_seq: int; on: date; kind: str
    principal: Money; fee: Money; balance_after: Money   # 0 en grace y novation

@dataclass(frozen=True)
class ReviewPoint:
    after_seq: int; on: date; status: Literal["entered", "missing", "future"]; rate: Pct

@dataclass(frozen=True)
class YearTotals:
    year: int; payments: Money; interest: Money; principal: Money
    prepaid: Money; prepayment_fees: Money

@dataclass(frozen=True)
class Schedule:
    terms: LoanTerms; installments: Sequence[Installment]; events: Sequence[AppliedEvent]
    reviews: Sequence[ReviewPoint]; years: Sequence[YearTotals]
    warnings: Sequence[str]              # W_LOAN_REVIEW_MISSING, W_LOAN_TERM_NOT_REDUCED

def installment_dates(terms: LoanTerms, count: int) -> list[date]: ...           # d_1…d_count
def period_fraction(day_count: DayCount, start: date, end: date, step_months: int, *,
                    regular: bool) -> Decimal: ...                              # 5.13.2
def annuity(balance: Money, i: Decimal, m: int) -> Money: ...                   # q2
def review_boundaries(terms: LoanTerms, last_seq: int) -> list[int]: ...        # 5.13.3
def build_schedule(terms: LoanTerms, rates: Sequence[RateEntry],
                   events: Sequence[LoanEventRow], today: date) -> Schedule: ...  # lanza LoanError
def outstanding(schedule: Schedule, on: date) -> Money: ...                     # D(d), 5.13.4
def next_review(schedule: Schedule, today: date) -> ReviewPoint | None: ...

# app/core/calc/networth.py
@dataclass(frozen=True)
class LoanAssetShare:
    loan_id: int; asset_id: int; share: Pct | None   # None = en proporción al valor

def allocate_debt(debt: Money, shares: Sequence[LoanAssetShare],
                  values: Mapping[int, Money]) -> Mapping[int, Money]: ...      # 5.13.6; Σ = debt

@dataclass(frozen=True)
class AssetPosition:
    asset_id: int; value_base: Money; debt_base: Money; equity_base: Money
    ltv: Decimal | None; over_value: bool

@dataclass(frozen=True)
class NetWorthPoint:
    on: date; financial: Money                       # V_hogar (5.3)
    assets_by_class: Mapping[AssetClassW, Money]; debts: Money   # debts ≥ 0
    net: Money                                       # financial + Σ assets − debts

def net_worth(on: date, financial: Money, asset_values: Mapping[int, tuple[AssetInfo, Money]],
              loan_debts: Mapping[int, tuple[str, Money]],   # loan_id → (divisa, D)
              base_currency: str, fx: FxSeries) -> NetWorthPoint: ...           # lanza FxMissing
def holder_net_worth(on: date, holder_id: int, financial_h: Money, ...) -> Money: ...
def asset_positions(on: date, ..., shares: Sequence[LoanAssetShare]) -> list[AssetPosition]: ...

# app/core/calc/loan_links.py
@dataclass(frozen=True)
class LoanDue:
    loan_id: int; kind: Literal["installment", "prepayment"]; seq: int; due: date
    expected: Money; principal: Money; fee: Money; account_id: int; currency: str

@dataclass(frozen=True)
class LoanLinkProposal:
    due: LoanDue; movement_id: int; days: int; differs: bool   # W_LOAN_PAYMENT_DIFFERS

@dataclass(frozen=True)
class LoanSplit:
    principal: Money; interest: Money; fee: Money             # suman |amount|

def loan_dues(schedule: Schedule, account_id: int, start: date, end: date) -> list[LoanDue]: ...
def loan_link_relation(due: LoanDue, row: MovementRow) -> LoanLinkProposal | None: ...  # 5.13.7
def split_payment(due: LoanDue, amount_abs: Money) -> LoanSplit | None: ...
def find_loan_links(dues: Sequence[LoanDue], rows: Sequence[MovementRow], *,
                    dismissed: AbstractSet[tuple[tuple[int, str, int], int]] = frozenset(),
                    linked_dues: AbstractSet[tuple[int, str, int]] = frozenset(),
                    linked_movements: AbstractSet[int] = frozenset(),
                    pair_budget: int = MATCH_PAIR_BUDGET
                    ) -> LoanLinkResult: ...   # propuestas, ambiguas (≤ AMBIGUOUS_SHOWN), truncated

# app/core/calc/cashflow.py y forecast.py (se amplían)
def apply_loan_splits(rows: Sequence[CashflowRow], splits: Mapping[int, LoanSplit],
                      movement_amounts: Mapping[int, Money],
                      loan_interest_id: int, bank_fees_id: int) -> list[CashflowRow]: ...  # 5.10
    # CashflowRow y CountedRow ganan `movement_id` (ya lo tiene CountedRow) y `part`:
    # Literal["whole", "interest", "fee", "principal"]; las filas "principal" no son contadas
class LoanSource:                        # ForecastSource, 5.8.5
    def __init__(self, schedules: Sequence[Schedule], base_currency: str, fx: FxSeries,
                 today: date) -> None: ...
class DepositSource:                     # ForecastSource, 5.8.5
    def __init__(self, deposits: Sequence[tuple[int, date, Money]]) -> None: ...  # (cuenta, vencimiento, V base)
# project_scenarios(...) gana `liquidity_cash: Money` (L_caja) y separa las ocurrencias "deposit"
def value_by_group(calc: Calculator, on: date, group: Literal["kind", "asset_class"], *,
                   wealth: NetWorthPoint | None = None) -> Mapping[str, Money]: ...  # 5.12; Σ = PN

# app/prices/indices
@dataclass(frozen=True)
class IndexSeriesData:
    code: str; name: str; frequency: Literal["monthly", "quarterly"]
    points: Sequence[tuple[date, Decimal]]

class IndexProvider(Protocol):
    id: ClassVar[str]                    # "ine_hpi", "eurostat_hpi", "fhfa_hpi"
    hosts: ClassVar[frozenset[str]]; official: ClassVar[bool]
    daily_request_budget: ClassVar[int]; max_response_bytes: ClassVar[int]
    code_pattern: ClassVar[str]          # regla fija del código de serie (7.6)
    async def fetch_table(self, http: GuardedHttpClient) -> Sequence[IndexSeriesData]: ...
        # una petición, sin parámetros variables; valida y convierte (7.6)
# GuardedHttpClient.get gana `max_bytes: int` (por defecto 5 MiB, 7.1) y `stream: bool`

# app/wealth (servicios; escritura en BEGIN IMMEDIATE que revalida; niveles como 8.4 bis)
class AssetsService:
    def list(self, actor, *, on: date | None = None) -> list[AssetView]: ...       # V
    def detail(self, actor, asset_id: int) -> dict: ...                            # V
    def series(self, actor, asset_id: int, span: Period) -> dict: ...              # V
    def create(self, data: AssetInput, actor) -> int: ...                          # A
    def update(self, asset_id: int, data: AssetInput, actor) -> None: ...          # A
    def sell(self, asset_id: int, sold_on: date, sale_price: Money | None, *,
             unlink: bool, actor) -> None: ...                                     # A; E_ASSET_HAS_DEBT
    def archive(self, asset_id: int, actor) -> None: ...; def delete(self, asset_id: int, actor) -> None: ...
    def set_valuation(self, asset_id: int, data: ValuationInput, actor) -> int: ...
    def delete_valuation(self, asset_id: int, valuation_id: int, actor) -> None: ...
class IndicesService:
    def list(self, actor) -> list[SeriesView]: ...; def detail(self, actor, series_id: int) -> dict: ...
    async def search(self, source: str, text: str, actor) -> list[SeriesCandidate]: ...  # A; texto no sale
    def confirm(self, source: str, code: str, actor) -> int: ...                   # A
    def create_manual(self, data: ManualSeriesInput, actor) -> int: ...            # A
    def set_point(self, series_id: int, on: date, value: Decimal, actor) -> None: ...
    def delete_point(self, series_id: int, on: date, actor) -> None: ...
    def review_point(self, series_id: int, on: date, accept: bool, actor) -> None: ...
    def import_csv(self, data: bytes, actor) -> IndexCsvResult: ...               # todo o nada
    async def refresh(self, actor, *, force: bool) -> IndexRefreshReport: ...      # 7.6
class LoansService:
    def list(self, actor) -> list[LoanView]: ...; def detail(self, actor, loan_id: int) -> dict: ...
    def schedule(self, actor, loan_id: int) -> dict: ...                           # V
    def export_schedule(self, actor, loan_id: int, fmt: Literal["csv", "xlsx"]) -> tuple[bytes, str]: ...
    def create(self, data: LoanInput, actor) -> int: ...; def update(self, loan_id: int, data: LoanInput, actor) -> None: ...
    def set_assets(self, loan_id: int, shares: Sequence[tuple[int, Pct | None]], actor) -> None: ...
    def set_rate(self, loan_id: int, data: RateInput, actor) -> int: ...; def delete_rate(self, loan_id: int, rate_id: int, actor) -> None: ...
    def set_event(self, loan_id: int, data: EventInput, actor) -> int: ...; def delete_event(self, loan_id: int, event_id: int, actor) -> None: ...
    def archive(self, loan_id: int, actor) -> None: ...; def delete(self, loan_id: int, actor) -> None: ...
    # cada escritura recalcula el cuadro y los repartos de los enlaces (5.13.7) en la misma transacción
class LoanLinksService:
    def links(self, actor, start: date, end: date, section: str, page: int, *,
              loan_id: int | None = None) -> dict: ...                             # V
    def pending_for_batch(self, actor, batch_id: int) -> int: ...                  # aviso tras importar
    def apply(self, keys: Sequence[tuple[int, str, int, int]], actor) -> int: ...  # ≤ 500; (loan, kind, seq, movement)
    def dismiss(self, key: tuple[int, str, int, int], actor) -> None: ...
    def undo(self, link_id: int, actor) -> None: ...; def restore(self, link_id: int, actor) -> None: ...
class NetWorthService:
    def today(self, actor) -> dict: ...                                            # resumen
    def series(self, actor, span: Period, *, holder_id: int | None = None) -> dict: ...
```

`AssetInput`, `ValuationInput`, `LoanInput`, `RateInput`, `EventInput`, `ManualSeriesInput` son
modelos pydantic (`extra="forbid"`, `hide_input_in_errors=True`) con las columnas editables de 4.2
(y la lista de titulares con su porcentaje). Niveles como 8.4 bis: `guest` → `E_FORBIDDEN` en todos
los métodos; `viewer` solo lee.

Códigos cerrados nuevos (mapeo HTTP: `*_NOT_FOUND` 404; `E_ASSET_HAS_DEBT`, `E_LOAN_HAS_LINKS`,
`E_LOAN_LINK_CONFLICT`, `E_LOAN_LINK_STALE`, `E_LOAN_LINK_NOT_ELIGIBLE`, `E_MOVEMENT_HAS_LOAN_LINK`,
`E_SERIES_IN_USE` 409; `E_FORBIDDEN` 403; el resto 400): `E_ASSET_NOT_FOUND`, `E_ASSET_LIMIT`,
`E_ASSET_SUBTYPE`, `E_ASSET_MODEL`, `E_ASSET_AMOUNT_SCALE`, `E_ASSET_DATE`, `E_ASSET_HAS_DEBT`,
`E_VALUATION_NOT_FOUND`, `E_VALUATIONS_LIMIT`, `E_SERIES_NOT_FOUND`, `E_SERIES_LIMIT`,
`E_SERIES_CODE`, `E_SERIES_IN_USE`, `E_INDEX_DATE`, `E_INDEX_POINTS_LIMIT`, `E_INDEX_CSV`,
`E_LOAN_NOT_FOUND`, `E_LOAN_LIMIT`, `E_LOAN_AMOUNT_SCALE`, `E_LOAN_FIRST_PAYMENT`, `E_LOAN_TERM`,
`E_LOAN_SYSTEM_PARAMS`, `E_LOAN_ACCOUNT`, `E_LOAN_RATE_DATE`, `E_LOAN_RATE_RANGE`,
`E_LOAN_EVENT_DATE`, `E_LOAN_EVENT_SYSTEM`, `E_LOAN_EVENT_CONFLICT`, `E_LOAN_ENTRIES_LIMIT`,
`E_LOAN_NEGATIVE_AMORTIZATION`, `E_LOAN_ASSET_SHARES`, `E_LOAN_HAS_LINKS`, `E_LOAN_LINK_NOT_FOUND`,
`E_LOAN_LINK_STALE`, `E_LOAN_LINK_NOT_ELIGIBLE`, `E_LOAN_LINK_CONFLICT`, `E_LOAN_LINK_RANGE`,
`E_LOAN_LINK_SHORT`, `E_LOAN_LINK_OVER`, `E_LOAN_PREPAYMENT_TOO_LITTLE`, `E_LOAN_PREPAYMENT_TOO_MUCH`,
`E_MOVEMENT_HAS_LOAN_LINK`, `E_HOLDER_SHARES`. Avisos: `W_ASSET_NO_VALUE`, `W_INDEX_MISSING`,
`W_ASSET_DEBT_OVER_VALUE`, `W_LOAN_REVIEW_MISSING`, `W_LOAN_TERM_NOT_REDUCED`,
`W_LOAN_PAYMENT_DIFFERS`, `W_LOAN_LINK_TRUNCATED`, `W_LOAN_PLANNED_DUPLICATE`,
`W_LOAN_REVIEW_SOON`. Acciones nuevas de `audit_log` (además de la auditoría por tabla):
`asset.sell`, `loan.link_apply`, `loan.link_dismiss`, `loan.link_undo`, `loan.link_restore`,
`loan.schedule_export`, `index.confirm`, `index.refresh`, `index.csv_import`, `index.point_set`,
`index.point_delete`, `index.point_review`, con ids, enumeraciones, fechas y recuentos; nunca
importes, nombres de bienes, préstamos o series, ni textos de búsqueda.

### 8.5 Persistencia y Home Assistant

```python
class LedgerRepository(Protocol):  # app/db
    def load(self, until: date, account_ids: frozenset[int] | None = None) -> Ledger: ...
    def invalidate_cache(self, account_ids: frozenset[int], from_date: date) -> None: ...


@dataclass(frozen=True)
class AggregateSnapshot:  # lo único que sale hacia MQTT
    as_of: date
    currency: str
    net_worth: Money
    net_worth_by_holder: Mapping[str, Money]  # clave = sensor_slug
    ytd_twr_pct: Decimal | None
    ytd_gain: Money
    liquidity: Money
    planned_expenses_horizon: Money
    last_month_savings: Money | None
    savings_rate_12m: Decimal | None  # 5.10
    last_price_date: date | None
    last_import_at: datetime | None
    net_worth_total: Money  # fase 8c: PN de 5.13.6 (= net_worth sin bienes ni préstamos)
    loans_outstanding: Money  # Σ D_l(hoy) en base
    days_to_rate_review: (
        int | None
    )  # mínimo entre préstamos activos; None si no hay revisión futura


class SensorPublisher(Protocol):  # app/ha
    def publish_discovery(self, snapshot: AggregateSnapshot) -> None: ...
    def publish_state(self, snapshot: AggregateSnapshot) -> None: ...
    def remove(self, sensor_keys: Iterable[str]) -> None: ...


@dataclass(frozen=True)
class MqttCredentials:  # solo en memoria; nunca en /data ni en logs
    host: str
    port: int
    username: str
    password: str
    ssl: bool


class SupervisorClient(Protocol):  # app/ha; única excepción HTTP fuera de app/prices
    async def mqtt_credentials(self) -> MqttCredentials | None: ...

    # GET http://supervisor/services/mqtt (URL literal) con SUPERVISOR_TOKEN; solo modo add-on
    # Caudal no consulta la API de HA (homeassistant_api no se usa; 9.1)
```

### 8.6 Autenticación y API (`app/auth`, `app/api`)

```python
class Mode(StrEnum):
    INGRESS = "ingress"
    STANDALONE = "standalone"


def detect_mode(env: Mapping[str, str], addon_options: AddonOptions | None) -> Mode:
    ...
    # INGRESS solo si existen SUPERVISOR_TOKEN y las opciones del add-on; no hay modo sin auth


class IngressGuard(Protocol):  # middleware ASGI, solo en modo INGRESS
    PROXY_IP: ClassVar[str] = "172.30.32.2"

    async def __call__(self, scope: Scope_, receive: Receive, send: Send) -> None: ...

    # 403 sin cuerpo si scope["client"][0] != PROXY_IP o falta X-Remote-User-Id;
    # las cabeceras X-Remote-User-* solo se leen tras esa comprobación


class IdentityResolver(Protocol):
    def resolve(self, request: Request) -> Actor | None: ...  # sesión o cabeceras de Ingress


@dataclass(frozen=True)
class AddonOptions:  # /data/options.json del add-on; solo lo editan admins de HA
    admins: tuple[str, ...]  # administradores iniciales: nombres de usuario de HA (9.1)


class HaRoleResolver(Protocol):  # modo INGRESS (9.1)
    async def effective_role(
        self, ha_user_id: str, ha_username: str | None, display_name: str | None
    ) -> Role:
        ...
        # crea la fila de ha_user como guest en el primer acceso; nivel leído de BD en cada
        # petición; ligado nombre→id de la opción admins (conflicto → sin admin y aviso)

    def assign(
        self, target_ha_user_pk: int, role: Role, by: Actor, typed_confirmation: str
    ) -> None:
        ...
        # solo admin; permite promover a admin; nadie cambia su propio nivel; los de la opción
        # admins no se pueden degradar; nunca deja la instalación sin admin; confirmación
        # escrita; audit role.change


def require_level(
    level: Role, *, reauth: bool = False, typed_confirmation: bool = False
) -> Callable[..., Actor]:
    ...
    # dependencia obligatoria en toda ruta (sin valor por defecto; semgrep caudal.require-level);
    # el nivel se lee de la BD en cada petición, nunca del token CSRF, de una cookie ni de caché


class TlsMode(StrEnum):  # modo independiente (9.2); variable CAUDAL_TLS
    # «off» = solo loopback; no existe ningún modo HTTP en la red local (decisión 31)
    OFF = "off"
    PROXY = "proxy"
    CERT = "cert"
    SELF_SIGNED = "self-signed"


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...  # argon2id(HMAC(pepper, pw))
    def verify(self, stored: str, password: str) -> bool: ...  # tiempo constante; hash ficticio
    def needs_rehash(self, stored: str) -> bool: ...


class SessionStore(Protocol):
    def create(self, user_id: int, user_agent_family: str | None) -> tuple[str, Session]:
        ...
        # devuelve el token (solo para la cookie) y la sesión; guarda SHA-256 del token

    def get(self, token: str) -> Session | None: ...  # aplica caducidades
    def touch(self, session: Session) -> None: ...
    def mark_reauth(self, session: Session) -> None: ...
    def revoke(self, public_id: str, by: Actor) -> None: ...
    def revoke_all_except(self, user_id: int, keep_public_id: str | None) -> None: ...


class LoginThrottle(Protocol):
    def check(self, username_norm: str, client_ip: str) -> timedelta | None: ...  # espera pendiente
    def record_failure(self, username_norm: str, client_ip: str) -> None: ...
    def record_success(self, username_norm: str, client_ip: str) -> None: ...


class CsrfTokens(Protocol):
    def issue(self, identity: str) -> str: ...  # HMAC-SHA256(secret.key, id‖exp)
    def verify(self, identity: str, token: str) -> bool: ...  # compare_digest; caduca a 12 h


class SetupToken(Protocol):  # primer administrador, modo independiente
    def ensure(self) -> str | None: ...  # genera y escribe en el log si no hay usuarios
    def consume(self, token: str) -> bool: ...


# app/api: dependencias FastAPI que toda ruta declara (un test lo comprueba)
#   require_level(...) (arriba): nivel mínimo (guest < viewer < admin); CSRF obligatorio en
#   métodos no seguros; reauth=True → A+R en modo independiente; typed_confirmation=True →
#   confirmación escrita en Ingress (cambios de nivel, exportación completa, borrado total)
```

## 9. API HTTP

La interfaz se renderiza en el servidor (Jinja2 + HTMX). Si la petición lleva `HX-Request`, la
misma ruta devuelve un fragmento; si no, la página completa. **Todas las modificaciones van por
`POST` con token CSRF** (no se usan `PUT` ni `DELETE`, para que la protección sea uniforme). Las
rutas son relativas a la raíz de Ingress o del servicio.

Autenticación y modo:
- El modo add-on se activa solo si existen `SUPERVISOR_TOKEN` y la opción del add-on; no existe
  ningún modo sin autenticación (THREAT_MODEL ING-T1).
- **HA** (Ingress): un middleware ASGI rechaza con 403, sin cuerpo, toda conexión cuyo par TCP
  (`scope["client"]`) no sea `172.30.32.2`, una constante en código. uvicorn se arranca **sin**
  `--proxy-headers` y con `forwarded_allow_ips` vacío, para que `X-Forwarded-For` no cambie la IP.
  Las cabeceras `X-Remote-User-Id`, `X-Remote-User-Name`, `X-Remote-User-Display-Name` e
  `X-Ingress-Path` **solo se leen después** de esa comprobación; si falta `X-Remote-User-Id`,
  403. `X-Ingress-Path` se valida con `^/api/hassio_ingress/[A-Za-z0-9_-]{1,128}$` (regla fija)
  antes de usarse en enlaces. Caudal no fija cookies en este modo. El CSRF usa el token HMAC
  ligado al `X-Remote-User-Id` (4.2). No se emiten `Strict-Transport-Security`,
  `Clear-Site-Data` ni `Cross-Origin-Opener-Policy`. **Todo usuario de HA entra**, con el nivel
  efectivo de `ha_user` (9.1); la autorización la aplica **siempre** Caudal en cada ruta, porque
  `panel_admin` no protege la URL de Ingress (se ha informado de que un usuario normal accede por
  la URL aunque el panel esté oculto [V]).
- **SA** (independiente): sesión con la cookie `__Host-caudal_session` (`Secure`, `HttpOnly`,
  `SameSite=Strict`, `Path=/`, sin `Max-Age`); caducidad por inactividad (30 min) y absoluta
  (12 h) en servidor; `TrustedHostMiddleware` con `allowed_hosts` (un `Host` no permitido da
  400); `X-Forwarded-For` y `X-Forwarded-Proto` solo se tienen en cuenta si vienen de proxies
  configurados explícitamente (vacío por defecto); Inicio de sesión: el intento se reserva antes de verificar la contraseña y se frena con retardos exponenciales `2^(n−1)` s (máximo 15 min, olvidados a los 30 min) por par cuenta+IP y por IP, en memoria; además, desde el fallo 21 desde el último acceso correcto la cuenta espera `2^(n−21)` s (máximo 15 min) **sea cual sea la IP**, de forma persistente (`app_user.next_attempt_at`), con la misma respuesta y el mismo `Retry-After` para cuentas inexistentes; nunca hay bloqueo permanente. TLS según 9.2. Los mismos tres niveles con
  usuarios locales.
- Columna **Nivel** (nivel mínimo; orden `guest` < `viewer` < `admin`): **P** = pública;
  **G** = `guest` o superior; **V** = `viewer` o superior; **A** = `admin`; **A+R** = `admin` con
  reautenticación en los últimos 5 minutos en modo independiente y **confirmación escrita** en
  Ingress (donde no hay contraseña que pedir; THREAT_MODEL ING-E3); **A+C** = `admin` con
  confirmación escrita en ambos modos.
- Cada ruta declara su nivel con `require_level(...)` (8.6), sin valor por defecto: una ruta sin
  declaración no arranca (test que recorre `app.routes` y regla semgrep `caudal.require-level`).
  El nivel se lee de la base de datos **en cada petición**. **Los fragmentos HTMX y las rutas
  `.json` exigen el mismo nivel que la página a la que pertenecen.** Un test parametrizado prueba
  cada ruta de esta tabla con los tres niveles y sin identidad (THREAT_MODEL WEB-E2).
- En ambos modos, FastAPI se crea con `docs_url=None`, `redoc_url=None` y `openapi_url=None`,
  `debug=False`; uvicorn con `--no-server-header`.
- Cabeceras de seguridad, CSP con nonce y cookies: exactamente las de THREAT_MODEL § 6, por modo.

| Método | Ruta | Propósito | Nivel |
| --- | --- | --- | --- |
| GET | `/healthz` | `ok` sin datos (solo desde loopback o el proxy) | P |
| GET, POST | `/setup` | Alta del primer administrador con el token de un solo uso; solo existe mientras no haya usuarios | P (solo SA) |
| GET | `/login` · POST `/login` | Formulario y alta de sesión (retardo exponencial por par cuenta+IP y por IP, y retardo persistente por cuenta tras 20 fallos) | P (solo SA) |
| POST | `/logout` | Cierra la sesión en servidor y envía `Clear-Site-Data` | G (solo SA) |
| GET, POST | `/reauth` | Reautenticación con contraseña (fija `reauth_at`); `next` solo admite rutas internas | G (solo SA) |
| GET, POST | `/me/password` | Cambio de contraseña propia (pide la actual; cierra las demás sesiones) | G+R (solo SA) |
| GET | `/me/sessions` · POST `/me/sessions/{public_id}/revoke` | Sesiones activas propias y cierre de las demás | G (solo SA) |
| GET | `/` | Portada sin datos para `guest` (9.1); resumen para `viewer` y `admin` | G |
| GET | `/welcome` | Primeros pasos de la carga inicial (6.3) | A |
| GET | `/accounts` | Lista de cuentas agrupadas por entidad | V |
| GET | `/accounts/{id}` | Detalle de una cuenta: posiciones, caja, gráfico, rentabilidad | V |
| POST | `/accounts` · `/accounts/{id}` · `/accounts/{id}/archive` | Alta, edición y archivo | A |
| GET, POST | `/institutions`, `/institutions/{id}` | Lista, alta y edición de entidades | V / A |
| GET, POST | `/holders`, `/holders/{id}` | Lista, alta y edición de titulares | V / A |
| GET | `/instruments/{id}` | Instrumento: precios, posiciones, lotes, operaciones; desde la fase 7, también valor, coste y plusvalía latente agregados, rentabilidades por periodo y variación de precio (10). El gráfico de valor frente a aportado usa `/charts/instrument/{id}/series.json` | V |
| POST | `/instruments` · `/instruments/{id}` | Alta y edición | A |
| GET | `/movements` | Lista filtrable (cuenta, instrumento, tipo, fechas, importación), paginada. Desde la fase 8a, filtros del enlace de los informes (5.11): `from`, `to`, `account` y `holder` (repetibles), `category` (repetible) con `children=1`, `uncategorized` ∈ {`income`, `expense`}, `counted=1` (solo movimientos contados de 5.10), `cp` (64 hex) con `side` ∈ {`income`, `expense`} y `planned_item` (id: movimientos enlazados a esa partida). `cp` se resuelve en el servidor calculando la clave de los movimientos del intervalo, que es obligatorio con `cp` (como mucho 3 660 días) | V |
| POST | `/movements` · `/movements/{id}` · `/movements/{id}/delete` | Alta manual, edición y borrado | A |
| POST | `/movements/{id}/category` · `/movements/category` (lote de ids, ≤ 500) | Fijar o quitar la categoría manual | A |
| POST | `/movements/{id}/category/release` · `/movements/category/release` (lote de ids, ≤ 500) | Quitar la marca manual y aplicar las reglas (`release_to_rules`) | A |
| POST | `/movements/suggestions/accept` (lote `movimiento:categoría`, ≤ 500) · `/movements/suggestions/accept-all` | Aceptar sugerencias de categoría aprendidas del propio libro | A |
| GET | `/movements/review` | Pendientes de categoría (sin categoría ni decisión); `show` ∈ {`all`, `confident`, `doubtful`, `rule`, `none`}, `page`; `counts` por filtro | V |
| POST | `/movements/review/{id}/category` | Fijar la categoría en la fila (con HTMX devuelve la fila) | A |
| POST | `/movements/review/{id}/rule` · `/movements/review/rule` | «Hacer siempre así»: propone la regla y cuenta (no escribe); la crea y la aplica a los pendientes | A |
| GET | `/cashflow` · `/cashflow/{yyyy-mm}` | Ingresos, gastos y ahorro: resumen de 12 meses y detalle de un mes (filtro opcional `account_id`) | V |
| GET | `/cashflow/series.json` · `/cashflow/bridge.json` | Series para Chart.js: ingresos, gastos y ahorro por mes; puente ΔV = S + R + X. Sin nombres de categorías propias en la URL | V |
| GET | `/cashflow/projection` · `/cashflow/projection.json` | Proyección (parámetros `r`, `s_window`, `months` solo numéricos y acotados; no se guardan) | V |
| GET | `/categories` | Árbol de categorías | V |
| POST | `/categories` · `/categories/{id}` · `/categories/{id}/archive` | Alta, edición (nombre, padre, orden) y archivo. Las que Caudal usa no se archivan (409 `E_CATEGORY_IN_USE_BY_CAUDAL`); el nombre de fábrica de una renombrada pide `allow_factory_name` (409 `E_CATEGORY_FACTORY_NAME`); en el alta, un nombre casi igual al de otra pide `allow_similar` (409 `E_CATEGORY_SIMILAR` con `detail.category_id`) | A |
| POST | `/categories/{id}/delete` | Borrar una categoría propia sin movimientos, reglas, partidas ni subcategorías (409 `E_CATEGORY_USED`, `E_CATEGORY_INITIAL`). Su id no se reutiliza | A |
| GET | `/categories/rules` | Reglas ordenadas por prioridad | V |
| POST | `/categories/rules` · `/categories/rules/{id}` · `/categories/rules/{id}/delete` · `/categories/rules/reorder` | Alta, edición, borrado y reordenación | A |
| POST | `/categories/rules/from-movement/{movement_id}` | Propone una regla a partir de un movimiento (5.10) | A |
| POST | `/categories/rules/apply/preview` · `/categories/rules/apply/confirm` | Aplicación en lote: recuento de cambios por categoría y confirmación | A |
| POST | `/transfers/pair` · `/transfers/{id}/unpair` | Emparejar y desemparejar traspasos (`unpair` de un par de `movement_match` aplicado: 409 `E_MOVEMENT_HAS_MATCH`) | A |
| GET | `/transfers/candidates` | Pantalla «Posibles traspasos» (6.6.4). Consulta: `from`, `to` (fechas; `E_SCAN_RANGE` → 400), `section` ∈ {`proposals`, `ambiguous`, `applied`, `dismissed`}, `kind` ∈ {`all`, `transfer`, `charge`}, `page` (1–10 000). Con `HX-Request`, solo la tabla de la sección | V |
| POST | `/transfers/candidates/apply` | Aplica un par. Cuerpo: `key` (forma de `MatchKey`, 8.2) y `action` (`ignore` \| `link`, obligatorio en `charge`). 409 `E_MATCH_STALE` o `E_MATCH_NOT_ELIGIBLE` | A |
| POST | `/transfers/candidates/dismiss` | Descarta un par (`key`); idempotente | A |
| POST | `/transfers/matches/{id}/undo` | Deshace una correspondencia aplicada y la deja descartada (6.6.5); 404 si no existe o no está `applied` | A |
| POST | `/transfers/matches/{id}/restore` | Vuelve a proponer una descartada (borra la fila `dismissed`); 404 si no existe o no está `dismissed` | A |
| GET, POST | `/transfers/groups/apply` · `/transfers/groups/dismiss` · `/transfers/groups/compose` · `/import/{batch_id}/groups/compose` | Traspasos de valores de 1 a N (bloque T): rutas, cuerpos, códigos y niveles en 6.8.12; `GET /transfers/candidates` gana `kind=security` y `resolve` gana `accept_group`, `dismiss_group`, `revoke_group` y `ack_group` | A (V en `candidates`) |
| GET | `/import` | Subida y lista de importaciones | A |
| GET | `/import/pp` | Elegir el XML de Portfolio Performance; su vista previa (mapeo de cuentas, valores y entregas) y su resultado son `GET /import/{batch_id}` | A |
| GET | `/prices/import` | Elegir el CSV de precios; su vista previa y su resultado son `GET /import/{batch_id}` | A |
| POST | `/import/upload` | Sube un fichero con perfil y destino → vista previa | A |
| POST | `/import/pp/upload` | Sube un XML de Portfolio Performance → vista previa. Límite de cuerpo propio de 50 MiB (6.1) | A |
| GET | `/import/{batch_id}` | Vista previa o resultado | A |
| POST | `/import/{batch_id}/resolve` · `/confirm` · `/discard` · `/rollback` | Decisiones, confirmación, descarte y reversión. Desde la fase 7, `resolve` admite `accept_match`, `dismiss_match` y `revoke_match` (listas de `MatchKey`, ≤ 500) y `accept_all_matches`; desde la 1.0.2, `same_rows`, `distinct_rows` y `reset_rows` (6.6.9); `confirm` puede dar 409 `E_MATCH_STALE` y `rollback` 409 `E_BATCH_HAS_MATCHES` (6.6). Desde la fase 8b, `confirm` lleva `grid_version` (entero; obligatorio si el lote tiene ediciones) y puede dar 409 `E_GRID_STALE` | A |
| GET | `/import/{batch_id}/grid` | Pestaña «Fichero» de la vista previa (6.7, 10.2): barra de herramientas y rejilla vacía con su configuración en un `<script type="application/json">` (`tojson`: id del lote, versión, hojas, límites, textos traducidos de los códigos); con `HX-Request`, solo la pestaña. Si el lote no admite edición, la pestaña dice por qué sin rejilla, con `grid.reason`: `W_GRID_UNAVAILABLE` (rejilla de más de 50 000 filas o 32 MiB), `E_GRID_SOURCE` (el lote no viene de un perfil, como Portfolio Performance o el CSV de precios), `E_GRID_CLOSED` (ya no está en vista previa), `E_GRID_TRIAL` (prueba de perfil) o `E_GRID_LEGACY` (sin rejilla guardada, como las vistas previas anteriores a la 0.1.0.dev4); `grid.json` y `grid/edits` responden 409 `E_GRID_NOT_EDITABLE` a todos ellos. La pestaña se abre con una carga de página completa: htmx elimina el `<script>` de configuración del contenido que intercambia (`allowScriptTags: false`) | A |
| GET | `/import/{batch_id}/grid.json` | Una página de filas (`GridPage`, 8.2). Consulta: `sheet` (1–50), `offset` (≥ 0), `limit` (1–200), `problems` ∈ {0, 1} (solo filas con error o aviso), `around` (opcional, `row_key` de 1 a 10 000 000: devuelve la página que contiene esa fila y su `offset`; si la fila no está en la hoja o el filtro, se usa `offset`). Respuesta `{batch_id, version, sheet, sheets: [{index, name, rows, columns}], field_columns: {"<hoja>": {campo: [columnas]}}, offset, total, rows: [{key, label, ordinal, origin, edited, status, last_diff, cells: [{t, k, e, b}], issues: [{code, field, severity, columns, message}]}], counts: {errors, warnings, edited, inserted, deleted}, profile_hint: {code, field, message} \| null}`; `t` es el texto de la celda (se pinta con `textContent`) | A |
| POST | `/import/{batch_id}/grid/edits` | Petición de edición (`GridEditRequest`, 8.2): cuerpo JSON `{version, ops}` (`Content-Type: application/json` obligatorio; ≤ 4 MiB en streaming; CSRF en la cabecera). Aplica, revalida y responde `{version, changed, created: [[sheet, key]], diff: {fixed, persisting, new, removed, omitted}, counts, can_commit, undo, redo, decisions_dropped}`; cada entrada del diff `{sheet, key, label, code, field, columns, changed, new_code, new_field, message}`, sin valores de celdas. Errores: 400 `E_GRID_LIMIT`, `E_GRID_CELL_CHARS`, `E_GRID_ROW_INVALID` (con `op_index`), y 400 `E_GRID_LIMIT` (`body`) si las operaciones de deshacer o rehacer no caben en una petición; 400 `E_BODY_INVALID` si el `Content-Type` no es JSON o el cuerpo no es válido; 409 `E_GRID_STALE`, `E_GRID_BUSY`, `E_GRID_NOT_EDITABLE`, `E_PREVIEW_STALE`; 413 `E_GRID_LIMIT` (`body`) **solo** cuando el cuerpo HTTP recibido pasa de 4 MiB; 422 `E_FILE_READER_KILLED`; 503 `E_READER_BUSY` | A |
| GET | `/profiles` · `/profiles/{id}` | Lista y detalle de perfiles | A |
| GET, POST | `/profiles/new` (asistente por pasos: `?step=`) | Crear un perfil desde un fichero de ejemplo | A |
| GET, POST | `/profiles/{id}/community` | «Preparar para la comunidad» (6.5): el formulario y la descarga del zip; no envía ni guarda nada | A |
| POST | `/profiles` · `/profiles/{id}` · `/profiles/{id}/archive` | Guardar, editar y archivar | A |
| POST | `/profiles/test` | Prueba un perfil sobre un fichero sin guardar nada | A |
| GET | `/profiles/{id}/verify` · POST `/profiles/{id}/verify` | Revisión de un perfil `unverified` y marca de verificado | A |
| POST | `/profiles/{id}/export` | Análisis de datos personales; si hay hallazgos, pide confirmación; después, descarga el YAML | A |
| POST | `/profiles/import` | Sube un YAML (validación estricta); queda `unverified` | A |
| GET | `/profiles/catalog` | Catálogo comunitario (6.5), por país y entidad | A |
| POST | `/profiles/catalog/add` | Copia un perfil del catálogo (`ref` validado contra la lista del catálogo, nunca como ruta; `sha256` obligatorio si es descargado) a la instalación, `unverified` | A |
| POST | `/profiles/catalog/check` | «Buscar perfiles nuevos»: descarga el catálogo público (6.5); sin parámetros | A |
| POST | `/profiles/catalog/clear` | Borra los perfiles descargados (no los ya añadidos) | A |
| GET | `/reconciliation` · `/reconciliation/{snapshot_id}` | Estado por cuenta y detalle | V |
| POST | `/reconciliation/{snapshot_id}/adjust` · `/review` · `/opening` | Saldar con un ajuste, marcar como revisado o usar como posición de apertura (6.3) | A |
| GET | `/prices/{instrument_id}` | Serie de precios y fuentes del instrumento | V |
| POST | `/prices/manual` · `/prices/upload` · `/prices/refresh` | Precio manual, CSV y descarga inmediata (como mucho una vez cada 5 min) | A |
| POST | `/prices/{instrument_id}/resolve` · `/prices/{instrument_id}/sources` · `/prices/{instrument_id}/sources/confirm` | Buscar el identificador en el proveedor de una fuente; confirmar el emparejamiento; añadir respaldos, ordenar o desactivar fuentes | A |
| POST | `/instruments/{id}/watch` | Marcar o desmarcar «en seguimiento» | A |
| POST | `/prices/review/{price_id}/accept` · `/reject` | Aceptar o descartar un precio en `needs_review` | A |
| GET | `/settings/providers` | Proveedores: estado, avisos, cuota, clave configurada o no (nunca el valor) | A |
| POST | `/settings/providers/{id}` | Activar o desactivar (con «entiendo» en los no oficiales y aviso en los que tienen clave) | A |
| POST | `/settings/providers/{id}/key` · `/settings/providers/{id}/key/delete` | Fijar, sustituir (prueba la conexión) o borrar la clave de API; campo de solo escritura | A+R |
| GET | `/planned-expenses`, `/planned-expenses/{id}` · `/liquidity` | Desde la fase 8a, redirección 308 a `/forecast/items` (con el ancla `#planned-{id}`) y a `/forecast`. Los `POST /planned-expenses*` dejan de existir (404) | V |
| GET | `/forecast` | Previsión: liquidez, cobertura, tabla y gráfico de los tres escenarios con su banda (5.8.2), media de lo no previsto y aviso fijo de simulación | V |
| GET | `/forecast/scenarios.json` | `{currency, liquidity, planned_expenses_horizon, coverage, horizon_months, unplanned: {months, income, expense} \| null, points: [{month, income, expense, income_low, income_high, expense_low, expense_high, conservative, planned, estimated, estimated_low, estimated_high}], band: bool, warnings}` | V |
| GET | `/forecast/calendar` · `/forecast/calendar.json` | Calendario de 60 días (5.12): `{currency, start, end, past: [...], days: [{date, events: [{source, ref, kind ∈ {income, expense, deposit_maturity}, name, expected, low, high, account_id}]}], totals: {income, expense}}` | V |
| GET | `/forecast/items` | Lista de partidas (ingresos y gastos) con sentido, importe (y mínimo–máximo), recurrencia, próxima ocurrencia, categoría, cuenta, titular, origen y estado | V |
| POST | `/forecast/items` · `/forecast/items/{id}` · `/forecast/items/{id}/delete` | Alta, edición (incluido activar o desactivar) y borrado de una partida (`PlannedItemInput`). Cambiar `direction` con enlaces `applied`: 409 `E_ITEM_HAS_LINKS` (5.8.4) | A |
| GET | `/forecast/proposals` | Propuestas de partidas recurrentes (5.8.3). Consulta: `section` ∈ {`proposals`, `dismissed`}. Cada propuesta lleva su `rule` y su `currency` (5.8.3). Con `HX-Request`, solo la tabla | V |
| POST | `/forecast/proposals/accept` · `/forecast/proposals/dismiss` · `/forecast/proposals/{dismissal_id}/restore` | Aceptar (grupo `direction`, `group_kind`, `group_key`; `rule` **obligatorio**, con el patrón `^(monthly:\|yearly:\|months:[0-9]{1,2},[0-9]{1,2})$` y el valor de la `rule` de la propuesta mostrada —si falta o no cumple el patrón, 400—; y los campos de `PlannedItemInput`; si el grupo ya no se propone o su regla actual es otra, 409 `E_PROPOSAL_STALE`), descartar (idempotente) y volver a proponer | A |
| GET | `/forecast/links` | «Previsto y real» (1.1.1): partidas del mes, desviación y enlaces (16.3.14) | V |
| GET | `/forecast/actual` | Redirige (303) a `/forecast/links` | V |
| GET | `/forecast/settle` | Redirige (303) a `/forecast/links` con «Ya cobrado / Ya pagado» abierto (`item_id`, `due`) | A |
| POST | `/forecast/settle` | Enlazar la fecha con el movimiento elegido (`{item_id, due, movement_id}`; 409 `E_LINK_NOT_ELIGIBLE`, `E_LINK_STALE`) | A |
| POST | `/forecast/items/{id}/deactivate` · `/forecast/loan-duplicates/distinct` · `/forecast/loan-duplicates/restore` | Resolver el aviso de partida que repite una cuota: desactivarla, o recordar (u olvidar) que son gastos distintos (`{loan_id, item_id}`) | A |
| POST | `/forecast/links/apply` · `/forecast/links/dismiss` · `/forecast/links/{id}/undo` · `/forecast/links/{id}/restore` | Aplicar enlaces (lista de `{item_id, due, movement_id}`, ≤ 500, o `all=1` para las propuestas sin ambigüedad de la ventana), descartar un par, deshacer (deja descartado) y volver a proponer. 409 `E_LINK_STALE` o `E_LINK_NOT_ELIGIBLE` | A |
| GET | `/reports` | Pantalla «Informes» con los filtros comunes de 5.11 y pestañas (`tab` ∈ {`breakdown`, `category`, `compare`, `flow`, `heatmap`, `counterparties`, `networth`, `savings_rate`, `fixed_variable`}); con `HX-Request`, solo la pestaña | V |
| GET | `/reports/breakdown.json` | Reparto (5.11.1): `{currency, period: {kind, start, end, in_progress}, income: {total, rows}, expense: {total, rows}, savings, savings_rate, compare: {mode, start, end} \| null, warnings}`; cada fila `{category_id \| null, level, value, pct, ref, diff, diff_pct, href, children: [...]}` | V |
| GET | `/reports/category/{id}.json` | Una categoría en el tiempo: `{category_id, side, points: [{month, value, ma3, href}], total, mean, max: {month, value}, min: {month, value}, ytd}`; 404 si la categoría no existe; `internal` → 400 `E_REPORT_FILTER` | V |
| GET | `/reports/compare.json` | Comparativa (`compare` obligatorio y ≠ `none`): `{mode, ref_start, ref_end, income: [...], expense: [...], totals}` con `{category_id, value, ref, diff, diff_pct}` | V |
| GET | `/reports/flow.json` | Sankey: `{left: [{key, label_kind, category_id, value}], right: [...], total}` con `label_kind` ∈ {`category`, `uncategorized`, `refund`, `savings`, `deficit`, `others`} | V |
| GET | `/reports/heatmap.json` | `side` ∈ {`expense`, `income`}: `{months, rows: [{category_id \| null, cells: [{value, heat, href}], total}], col_totals, total}` | V |
| GET | `/reports/counterparties.json` | `side`: `{rows: [{key, label, count, value, pct, href}], others: {count, value, pct}, total}`; `label` es el texto de la contraparte (escapado al pintar) y `key` su clave de 64 hex | V |
| GET | `/reports/networth.json` | `range` ∈ {`1y`, `5y`, `all`}, `group` ∈ {`kind`, `asset_class`}: `{groups, points: [{date, values: {grupo: importe}, total}]}` (5.12) | V |
| GET | `/reports/savings-rate.json` · `/reports/fixed-variable.json` | `end` (`yyyy-mm`), `months` ∈ {12, 24, 36}, `account`, `holder` (5.12) | V |
| GET | `/reports/export` | `report` ∈ {`breakdown`, `category`, `compare`, `flow`, `heatmap`, `counterparties`, `savings_rate`, `fixed_variable`} (`networth` no se exporta: 400 `E_REPORT_EXPORT`), `format` ∈ {`csv`, `xlsx`} y los mismos parámetros del informe; `Content-Disposition: attachment` con el nombre fijo de 5.11; `report.export` en `audit_log` | V |
| GET | `/assets` | Bienes (fase 8c): por clase, valor (estimado o no, con base y fecha del último dato), deuda asociada, neto, LTV y avisos; filtro `class`, `archived` ∈ {0, 1} | V |
| GET | `/assets/{id}` · `/assets/{id}/series.json` | Ficha del bien: datos, titulares, modelo, valoraciones, préstamos asociados con su parte de deuda, neto y LTV, tasa media de la serie (5 y 10 años); serie `{currency, points: [{date, value, debt, equity, estimated}]}` con `range` ∈ {`1y`, `5y`, `all`} (puntos a fin de mes, como mucho 400) | V |
| POST | `/assets` · `/assets/{id}` · `/assets/{id}/archive` · `/assets/{id}/delete` | Alta, edición (`AssetInput`), archivo y borrado (solo sin préstamos asociados) | A |
| POST | `/assets/{id}/sell` | Venta: `sold_on`, `sale_price` opcional y `unlink` ∈ {0, 1}; 409 `E_ASSET_HAS_DEBT` si queda deuda asociada y `unlink = 0` | A |
| POST | `/assets/{id}/valuations` · `/assets/{id}/valuations/{vid}` · `/assets/{id}/valuations/{vid}/delete` | Alta, edición y borrado de valoraciones | A |
| GET | `/indices` · `/indices/{id}` | Series de índice: fuente, código, nombre (escapado), frecuencia, estado de la descarga, último punto, tasa media de 5 y 10 años, bienes que la usan; detalle con los puntos (paginados por 200) y los que están en revisión | V |
| POST | `/indices/search` | Busca series en la tabla descargada de una fuente activa (`source`, `q` de 1–60 caracteres que **no** se envía a la fuente); devuelve ≤ 50 candidatas (7.6). Consume una petición del presupuesto | A |
| POST | `/indices/confirm` · `/indices` · `/indices/{id}` · `/indices/{id}/delete` | Confirmar una candidata (`source`, `code`), crear una serie `manual`, editar (nombre en `manual`, `active`) y borrar (409 `E_SERIES_IN_USE` si un bien la usa) | A |
| POST | `/indices/{id}/points` · `/indices/{id}/points/delete` · `/indices/{id}/points/review` | Alta o cambio de un punto (`date`, `value`), borrado (`date`) y aceptar o descartar un punto en revisión (`date`, `accept`) | A |
| POST | `/indices/upload` · `/indices/refresh` | CSV de índices de formato fijo (7.6; todo o nada) y descarga inmediata de las fuentes activas (como mucho una vez cada 5 min) | A |
| GET | `/loans` | Préstamos: finalidad, divisa, capital inicial, pendiente, % amortizado, cuota actual, tipo vigente, próxima revisión (con aviso `W_LOAN_REVIEW_SOON` dentro de `review_notice_days`), bienes asociados, estado (activo, amortizado, archivado) | V |
| GET | `/loans/{id}` | Ficha del préstamo (10.3) | V |
| GET | `/loans/{id}/schedule.json` | Cuadro: `{currency, installments: [{seq, due, rate, payment, interest, principal, balance_after, grace, rate_source, link: {id, movement_id, differs} \| null}], events: [...], reviews: [{after_seq, date, status, rate}], years: [{year, payments, interest, principal, prepaid, prepayment_fees}], totals, warnings}` | V |
| GET | `/loans/{id}/schedule/export` | Cuadro en CSV o XLSX (`format`), con las columnas de `installments` y los totales por año; protección contra fórmulas común; nombre fijo `caudal-prestamo-<id>-<aaaammdd>.<csv\|xlsx>`; `loan.schedule_export` en `audit_log` | V |
| POST | `/loans` · `/loans/{id}` · `/loans/{id}/archive` · `/loans/{id}/delete` | Alta y edición (`LoanInput`; recalcula el cuadro y los repartos, 409 `E_LOAN_LINK_CONFLICT`), archivo y borrado (409 `E_LOAN_HAS_LINKS`) | A |
| POST | `/loans/preview` | **Vista previa del alta o la edición** (10.3; no escribe nada; regla común de vistas previas más abajo). Cuerpo: los campos de `LoanInput` y, al editar, `loan_id`. Misma validación que `POST /loans` (mismos 400 `E_LOAN_*`, `E_LOAN_SYSTEM_PARAMS`, `E_LOAN_AMOUNT_SCALE`, …). Respuesta `{currency, rate_pct, first: {seq, due, payment, interest, principal, balance_after}, installments, last_due, total_interest, total_payments, warnings: [códigos, p. ej. W_LOAN_PLANNED_DUPLICATE], link_conflicts: [ids de enlaces que el guardado rechazaría con E_LOAN_LINK_CONFLICT]}` | V |
| POST | `/loans/{id}/rates/preview` | **Tipo resultante de una revisión** antes de guardarla (no escribe nada). Cuerpo: `effective_from`, `kind`, `value_pct` y, al editar, `rid`. Misma validación que `POST /loans/{id}/rates` (400 `E_LOAN_RATE_DATE`, `E_LOAN_RATE_RANGE`). Respuesta `{effective_from, after_seq, kind, index_pct, spread_pct, raw_rate_pct, rate_pct, caps_applied: [floor \| ceiling \| initial_cap \| periodic_cap \| lifetime_cap], payment_before, payment_after, total_interest_before, total_interest_after, warnings, link_conflicts}` (`raw_rate_pct` = índice + diferencial antes de suelos, techos y topes; `rate_pct` = el que se aplicará) | V |
| POST | `/loans/{id}/events/preview` | **Diferencia de una amortización anticipada** (y de carencias y novaciones) antes de guardarla (no escribe nada). Cuerpo: los campos de `EventInput` y, al editar, `eid`. Misma validación que `POST /loans/{id}/events`. Respuesta `{kind, date, after_seq, amount, fee, mode, prepayment: {principal, accrued, interest, fee, charge, cancels, on_payment_date, next: {due, payment, interest, parts} \| null} \| null, before: {payment, installments, last_due, interest_remaining}, after: {payment, installments, last_due, interest_remaining}, diff: {payment, installments, months, interest}, warnings, link_conflicts}` (`diff` = after − before; en `reduce_term`, `installments` < 0 y `payment` 0; en `reduce_payment`, al revés) | V |
| POST | `/loans/{id}/assets` | Lista de bienes asociados con su `share_pct` (todos o ninguno) | A |
| POST | `/loans/{id}/rates` · `/loans/{id}/rates/{rid}` · `/loans/{id}/rates/{rid}/delete` | Revisiones (`effective_from`, `kind`, `value_pct`); 400 `E_LOAN_RATE_DATE`/`E_LOAN_RATE_RANGE`; 409 `E_LOAN_LINK_CONFLICT` | A |
| POST | `/loans/{id}/events` · `/loans/{id}/events/{eid}` · `/loans/{id}/events/{eid}/delete` | Amortizaciones anticipadas, carencias, novaciones y disposiciones (`EventInput`); mismos errores | A |
| GET | `/loans/{id}/events.json` | Eventos con sus movimientos vinculados, propuestos o posibles (16.3.11 y 16.3.12) | V |
| GET | `/loans/{id}/events/day.json` | Lo pendiente en una fecha y si es la de una cuota (`date`), para el formulario de amortización | V |
| GET | `/loans/{id}/events/{eid}/movements` | Elegir a mano los movimientos de un evento (`eid` 0: la disposición inicial) | A |
| POST | `/loans/{id}/events/{eid}/link` · `/loans/{id}/events/{eid}/dismiss` | Vincular o descartar de 1 a 10 movimientos (`movement_ids`); 409 `E_LOAN_LINK_STALE`, `E_LOAN_LINK_NOT_ELIGIBLE`; 400 `E_LOAN_LINK_SHORT`, `E_LOAN_LINK_OVER` | A |
| POST | `/loans/{id}/disbursements/link` | Vincular todas las disposiciones propuestas del préstamo | A |
| GET | `/loans/links` | Pantalla de enlaces de cuotas (5.13.7): `from`, `to` (`E_LOAN_LINK_RANGE` → 400), `loan` (opcional), `section` ∈ {`proposals`, `ambiguous`, `applied`, `dismissed`}, `page`; con `HX-Request`, solo la tabla | V |
| POST | `/loans/links/apply` · `/loans/links/dismiss` · `/loans/links/{id}/undo` · `/loans/links/{id}/restore` | Aplicar (lista de `{loan_id, kind, seq, movement_id}`, ≤ 500, o `all=1` con la ventana), descartar, deshacer (deja descartado) y volver a proponer; 409 `E_LOAN_LINK_STALE` o `E_LOAN_LINK_NOT_ELIGIBLE` | A |
| GET | `/networth` · `/charts/networth/series.json` | Patrimonio neto (10.3): tarjetas de activos financieros, bienes, deudas y neto; serie de tres líneas `{currency, points: [{date, assets, debts, net}]}` con `range` ∈ {`1y`, `5y`, `all`} y `holder` opcional (5.13.6) | V |
| GET | `/charts/household/series.json` · `/charts/{scope_kind}/{ref}/series.json` | Serie para Chart.js (valor y aportado), sin nombres. `scope_kind` ∈ {`account`, `holder`, `institution`, `asset_class`, `instrument`}; `ref` es el id o, en `asset_class`, el valor de la enumeración | V |
| GET, POST | `/settings` | Ajustes (sección 4.2 `setting`), proveedores, MQTT | A |
| POST | `/settings/wipe` | Borrado total de los datos (ASVS 8.3.2), con aviso previo y confirmación escrita en ambos modos | A+R |
| GET | `/users` · `/users/{id}` | Lista y detalle de usuarios y sus sesiones | A (solo SA) |
| POST | `/users` · `/users/{id}` · `/users/{id}/disable` · `/users/{id}/reset` · `/users/{id}/sessions/revoke` | Alta, cambio de nivel (reglas de 9.1), desactivación, restablecimiento de contraseña y cierre de sesiones | A+R (solo SA) |
| GET | `/ha-users` | Usuarios de HA que han entrado: nombre de usuario y alias (escapados), nivel efectivo, origen del nivel (opción `admins`, asignado, por defecto); aviso de que los usuarios de HA que nunca han abierto Caudal no aparecen, avisos de conflicto de nombre | A (solo HA) |
| POST | `/notices/{id}/dismiss` | Descartar un aviso persistente de promoción a `admin` (9.1, ING-E4) para el administrador que lo hace; 404 si no existe | A |
| POST | `/ha-users/{id}/role` | Asignar `admin`, `viewer` o `guest` (`id` interno); reglas de 9.1 | A+C (solo HA) |
| GET | `/audit` | Consulta de la auditoría | A |
| GET | `/export` | Página de exportación con el aviso previo de que el fichero contiene todos los datos financieros sin protección | A |
| POST | `/export/data` · `/export/profiles` | Exportación completa (CSV + JSON) y de perfiles (YAML), con nombre de fichero fijo generado por el servidor, límite de frecuencia y `audit_log` (`export.data`); nunca incluye claves de API, `secret.key`, `pepper.key` ni hashes de contraseñas (THREAT_MODEL LCE-I3) | A+R |
| GET | `/backup` · `/backup/status.json` · `/backup/download` | Copia cifrada: pantalla, estado del trabajo en marcha (códigos y marcas, sin cifras) y descarga de la última copia, que se borra al cabo de una hora | A |
| POST | `/backup/create` | Crea la copia cifrada en segundo plano (`docs/BACKUP.md`); `audit_log` (`backup.create`) | A+R |
| GET | `/backup/restore` | Restauración en tres pasos: fichero, revisar y confirmar | A |
| POST | `/backup/restore/start` · `/chunk` · `/check` · `/upload` · `/cancel` | Recibe el fichero en trozos de 8 MiB (o entero, hasta 16 MiB, sin JavaScript) y lo comprueba en `/data/tmp`. No cambia nada de la instalación. 409 `E_BACKUP_NOT_EMPTY` si ya hay datos | A |
| POST | `/backup/restore/confirm` | Con la palabra RESTAURAR (o RESTORE) deja la copia lista y reinicia; el cambio se hace al arrancar; `audit_log` (`backup.restore`, en la base restaurada) | A+R |

Reglas comunes:
- Identificadores numéricos validados. Los parámetros de consulta solo llevan ids, fechas y
  tipos, nunca importes ni nombres (THREAT_MODEL WEB-I2).
- Respuestas de error genéricas, con un id de correlación y sin datos.
- Las exportaciones CSV/XLSX prefijan con `'` las celdas de texto que empiezan por `=`, `+`,
  `-`, `@`, tabulador, retorno de carro o salto de línea; los números se exportan como números.
- Las rutas JSON envían `Content-Type: application/json`; `Cache-Control: no-store` en toda
  respuesta dinámica.
- Fase 8b: las rutas `/import/{batch_id}/grid*` responden con el 403 genérico a `viewer` y
  `guest` (también `grid.json` y los `POST`), antes de mirar si el lote existe; para un
  `admin`, un lote inexistente da 404 y uno que existe pero no admite edición (otro estado,
  prueba de perfil, otra fuente o sin rejilla), 409 `E_GRID_NOT_EDITABLE`. Un
  `POST` con otro `Content-Type`, con claves desconocidas o con tipos erróneos da 400 sin eco de
  los valores recibidos.
- Fase 8a: en las rutas `/reports*` y `/forecast*`, importes y porcentajes van como **cadenas
  decimales** con 2 decimales (`"1504.00"`, `"42.15"`) o `null` si no son calculables; fechas ISO;
  meses `yyyy-mm`. Los `href` los genera el servidor (5.11, solo ids, fechas, enumeraciones y claves
  de 64 hex) y la plantilla los usa tal cual. Cada página HTML recibe el mismo diccionario que su
  `.json` más las listas de opciones de los filtros. Parámetros desconocidos o repetidos de más:
  400 (modelos pydantic con `extra="forbid"`). Las redirecciones 308 de las rutas antiguas exigen
  el mismo nivel V (un `guest` recibe el 403 genérico, no la redirección).
- Fase 8c: las rutas `/assets*`, `/indices*`, `/loans*`, `/networth` y
  `/charts/networth/series.json` siguen las reglas de la fase 8a (importes y porcentajes como cadenas
  decimales de 2 decimales, salvo tipos y puntos de índice, que van con su escala; `null` si no son
  calculables; modelos con `extra="forbid"`; 400 sin eco de valores). Ningún parámetro de consulta
  lleva importes ni nombres. Los cambios en `GET /forecast/calendar.json`: `kind` admite
  `loan_payment` y `totals` gana `deposits` (5.8.5); `GET /reports/networth.json` añade los grupos
  de bienes y `debt` (5.12). La lista `/movements` marca los movimientos con enlace de cuota y, con
  `counted=1` o un filtro de categoría, muestra en la columna «Importe que cuenta» solo su parte
  contada (5.10), para que la suma de la lista coincida con la cifra del informe. El aviso del
  resultado de una importación (5.13.7) enlaza con `/loans/links` con la ventana del lote.
- Fase 8c, **vistas previas de préstamos** (`POST /loans/preview`, `/loans/{id}/rates/preview` y
  `/loans/{id}/events/preview`): calculan con el mismo servicio y la misma validación pydantic que
  el guardado correspondiente, dentro de una transacción de solo lectura, y **no escriben nada**
  (ni el préstamo, ni `audit_log`, ni la caché; test que compara el recuento y el contenido de todas
  las tablas antes y después). Son `POST` porque el cuerpo lleva importes y la regla anterior
  prohíbe importes en la consulta (acabarían en los registros de acceso). Llevan token CSRF y nivel
  **V**: son la **única excepción** a «un `viewer` recibe 403 en todos los `POST`» (la lista de
  excepciones está en código y el test parametrizado de §9 la comprueba: un `viewer` obtiene la vista
  previa y sigue recibiendo 403 en el guardado); `guest` recibe el 403 genérico. Respuesta JSON con
  los campos indicados, también con `HX-Request`: la interfaz la pinta con `textContent`
  (decisión de la 0.1.0.dev6). `Cache-Control:
  no-store`. Se declaran antes que `/loans/{id}` y que `/loans/{id}/rates/{rid}` y
  `/loans/{id}/events/{eid}` para que `preview` no se lea como id. Mismo límite de cuerpo que el
  guardado.
- En modo add-on, las rutas marcadas «solo SA» no existen (404), y `A+R` equivale a `A` con
  confirmación escrita, porque la autenticación la hace HA. En modo independiente, las marcadas
  «solo HA» no existen (404).
- Las rutas `GET /me/*` y `/users` solo existen en modo independiente.
- Cualquier ruta denegada por nivel recibe un 403 genérico **idéntico**, sin datos, con la misma
  respuesta y tiempo exista o no el id pedido (sin enumeración; THREAT_MODEL WEB-I4).

### 9.1 Niveles de acceso y usuarios de Home Assistant

Decisión del mantenedor (2026-12-20): Caudal es accesible para **cualquier usuario de HA**, con
niveles distintos, usando los mismos usuarios de HA.

| Nivel | Puede |
| --- | --- |
| `admin` | Todo: importar, editar, configurar, gestionar perfiles, usuarios y niveles, exportar. |
| `viewer` | Ver todas las pantallas de datos (patrimonio, cuentas, carteras, movimientos, ingresos y gastos, conciliación, precios), sin modificar nada. |
| `guest` | Solo la **portada sin datos** y, en modo independiente, sus rutas `/me/*` y `/logout`. |

**Modo add-on.**

Decisión del mantenedor (decisión 25, 2026-12-20): «Listar los usuarios, y el administrador
asigna roles a cada uno de ellos. En el arranque inicial se tendrá que indicar quién o quiénes son
los administradores.» Ingress envía `X-Remote-User-Id`, `X-Remote-User-Name` y
`X-Remote-User-Display-Name`, pero no un indicador de administrador, y Caudal **no consulta la
API de HA** (`homeassistant_api: false`). Por eso:

- **Administradores iniciales: opción del add-on `admins`** (THREAT_MODEL D-15), una lista de
  nombres de usuario de HA que se rellena en la configuración inicial del add-on. Solo los
  administradores de HA pueden editar las opciones de un add-on. En el primer acceso, cada
  nombre de la lista se liga al `X-Remote-User-Id` que lo presenta (`ha_user.bound_admin_name`);
  si después otro id presenta el mismo nombre, no recibe `admin` y se avisa
  (`role.admin_name_conflict`). La lista se lee al arrancar; cambiar las opciones reinicia el
  add-on. [V] si HA permite cambiar el nombre de usuario (motivo del ligado nombre → id).
- **Lista de usuarios**: todo usuario de HA que llega por Ingress obtiene una fila en `ha_user`
  **con nivel `guest` en su primer acceso**. La pantalla «Usuarios de HA» lista esas filas; un
  usuario de HA que **nunca ha abierto Caudal no aparece** hasta su primer acceso (la pantalla lo
  explica). Un `admin` de Caudal asigna a cada uno `admin`, `viewer` o `guest`, **incluido
  promover a `admin`**. El nivel se asocia al `X-Remote-User-Id` (estable), nunca al nombre, y se
  lee de la base de datos en cada petición.
- **Opción `admins` vacía** (o ninguno de sus nombres ha entrado todavía y no hay otro `admin`):
  nadie es `admin`, y **todos los usuarios ven la portada sin datos** con el aviso fijo «Caudal
  no tiene administradores: un administrador de Home Assistant debe indicar al menos un nombre
  de usuario en la opción `admins` del add-on». Si la lista se vacía después de haber
  administradores, la instalación queda igual de bloqueada (todos ven la portada con el aviso,
  aunque tengan `assigned_role` `admin` o `viewer`) hasta que vuelva a tener al menos un nombre:
  es una regla simple y comprobable, y la configuración del add-on solo la toca un
  administrador de HA.
- `panel_admin: false` en el add-on: el panel es visible para todos y Caudal aplica los niveles.
- Descartadas: el token de reclamación en el registro del add-on, la consulta de la API de HA con
  `homeassistant_api: true` (una ejecución remota en Caudal controlaría la casa) y «el primer
  usuario que entra es administrador» (carrera y suplantación).
- **Reglas de cambio de nivel** (ambos modos; THREAT_MODEL WEB-E3): solo un `admin` cambia
  niveles; **nadie cambia su propio nivel**; los administradores de la opción `admins` son
  `admin` de forma fija y no se pueden degradar desde Caudal (se quitan de la opción del
  add-on); **siempre queda al menos un `admin`**; en Ingress cada cambio exige confirmación
  escrita (en modo independiente, reautenticación); todo cambio queda en `audit_log`
  (`role.change`: actor, objetivo, nivel anterior y nuevo, por id interno).

**Modo independiente**: los mismos tres niveles en `app_user.role`; el primer usuario es `admin`
(`/setup`); los nuevos usuarios se crean con el nivel que elija el administrador (por defecto
`guest`). Sin segundo factor (D-02: no).

**Portada sin datos (`guest`)** (THREAT_MODEL WEB-I4; decisión 26): plantilla
propia con un contexto mínimo construido por una función dedicada que **no recibe objetos de
dominio**: nombre y versión de Caudal, nombre visible del usuario, idioma y el mensaje fijo «No
tienes permisos para ver datos. Pide acceso a un administrador.»; sin administradores, en su
lugar, el aviso fijo de configurar la opción `admins`. **Sin importes, porcentajes, nombres (de cuentas,
carteras, entidades, instrumentos, titulares o categorías), recuentos, fechas de última
importación o actualización, estado de tareas ni avisos que revelen actividad**, y sin menú hacia
rutas de datos.

### 9.2 TLS en modo independiente

Decisión del mantenedor (D-06, 2026-12-20): en Home Assistant el acceso remoto ya va por HTTPS
(Nabu Casa o la configuración de HA), así que **el add-on no necesita certificados**. En modo
independiente, los certificados propios son **opcionales**. Para que la cookie `Secure` de
`CLAUDE.md` funcione siempre, el modo se elige con `CAUDAL_TLS`:

| `CAUDAL_TLS` | Comportamiento |
| --- | --- |
| `off` (por defecto; THREAT_MODEL S-LOCAL) | HTTP sin TLS **solo en loopback**: solo se atiende con `Host` ∈ {`localhost`, `127.0.0.1`, `[::1]`}; con cualquier otro `Host`, Caudal sirve solo una página estática que explica cómo activar TLS, sin formulario de inicio de sesión ni `/setup`. El `docker-compose` de ejemplo publica el puerto solo en `127.0.0.1`. Los navegadores tratan `http://localhost` como contexto seguro y aceptan la cookie `__Host-` con `Secure` ([V] en Safari). |
| `proxy` (recomendado para acceso en red; S-PROXY) | HTTP detrás de un proxy inverso con TLS. Exige `CAUDAL_TRUSTED_PROXIES` (lista de IP, que alimenta `forwarded_allow_ips`); el esquema se cree `https` solo si `X-Forwarded-Proto: https` viene de una de esas IP; si no, se trata como `off`. |
| `cert` (S-TLS) | TLS en uvicorn (TLS 1.2/1.3, suites «intermediate» de Mozilla) con certificado y clave propios en `/data/tls/cert.pem` y `/data/tls/key.pem` (`0600`); no arranca si faltan o no son válidos. |
| `self-signed` (S-TLS) | Como `cert`, pero Caudal genera al primer arranque en `/data/tls/` (`0600`) un certificado autofirmado (ECDSA P-256, 397 días, con los nombres de `allowed_hosts`) y escribe su huella SHA-256 en el log para comprobarla en el navegador. |

En todos los modos sigue activo `TrustedHostMiddleware` y `allowed_hosts` **no admite
comodines**. No existe un modo «HTTP en la red local»: los navegadores rechazarían la cookie
`Secure` y la contraseña viajaría en claro (decisión 31 del mantenedor: sin modo HTTP en la LAN
ni alternativa). **HSTS solo se emite con `cert` y `self-signed`**; con
`proxy` la pone el proxy.

## 10. Pantallas

Todas en es/en y navegables con teclado. Requisitos del frontend (THREAT_MODEL § 6.2):

- Sin scripts ni estilos en línea; **ningún atributo `style=`** en plantillas ni en fragmentos
  HTMX. Los `<script src>` y `<link rel="stylesheet">` propios llevan el nonce de la respuesta.
- Alpine.js en su build CSP (`@alpinejs/csp`), **sin `x-html`**.
- HTMX configurado con
  `<meta name="htmx-config" content='{"allowEval":false,"allowScriptTags":false,"includeIndicatorStyles":false,"selfRequestsOnly":true,"historyCacheSize":0}'>`;
  sin `hx-on` y sin `js:` en `hx-vals` ni `hx-headers`. El token CSRF va en `hx-headers` del
  `<body>`.
- Chart.js recibe los datos por `fetch` a las rutas `.json` o desde un
  `<script type="application/json">` generado con `tojson`.
- JS de terceros vendorizado con su hash; sin CDN. Nada en `localStorage` ni `sessionStorage`.

| Pantalla | Contenido |
| --- | --- |
| Portada sin datos (`guest`) | La de 9.1: sin importes, porcentajes ni nombres. |
| Resumen (`viewer`, `admin`) | Patrimonio total, variación del día, del mes y del año (importe y TWR), XIRR desde el inicio, liquidez y cobertura de gastos previstos; ahorro del último mes completo y tasa de ahorro de 12 meses; gráfico de patrimonio frente a aportado neto (1 m, 6 m, YTD, 1 a, 5 a, todo); reparto por clase de activo, entidad y titular; avisos (precios antiguos, precios en revisión, fuentes de precio con fallos, traspasos sin emparejar, conciliaciones pendientes, importaciones en vista previa, movimientos sin categoría del último mes). |
| Primeros pasos (`admin`) | Lista de la carga inicial (6.3) con el estado de cada paso y enlaces. |
| Ingresos y gastos | Selector de mes; tarjetas de ingresos, gastos, ahorro y tasa de ahorro, con la comparativa frente al mes anterior, el mismo mes del año anterior y la media de 12 meses; gráfico de barras de 12 meses (ingresos, gastos, ahorro) con las medias móviles de 3 y 12 meses; tabla de gasto por categoría (dos niveles, plegable) con lo previsto en `planned_expense` (desde la fase 8a, `planned_item`, también en las categorías de ingreso); enlace a los movimientos sin categoría y, desde la fase 8a, a «Informes» con el mes elegido. |
| Ahorro y patrimonio | Puente mensual ΔV = ahorro + rentabilidad + otros (barras apiladas, 12 meses) con la suma anual; proyección con controles de ahorro mensual (media de 3 o 12 meses, editable), rentabilidad anual supuesta y horizonte, dibujada junto a la serie con rentabilidad 0; texto fijo de simulación de 5.10 siempre visible junto al gráfico. |
| Categorías y reglas | Árbol de categorías (alta, renombrar, mover entre padres del mismo tipo, archivar); lista de reglas ordenada por prioridad (alta, edición, subir o bajar, activar); prueba de una regla mostrando cuántos movimientos encaja; aplicación en lote con vista previa del recuento por categoría. |
| Cuentas | Tabla por entidad: cuenta, tipo, titulares y %, valor, plusvalía latente, TWR del año; filtros por titular y tipo; acceso al alta. |
| Cuenta | Posiciones (unidades, precio y fecha, valor, coste, latente), caja por divisa, gráfico, rentabilidades por periodo, última conciliación, últimos movimientos. |
| Cartera e instrumento | Por instrumento: posiciones por cuenta, lotes FIFO con fecha de adquisición, gráfico de precio con compras y ventas, plusvalías realizadas por año, origen y fecha del último precio. **Fase 7** (lo que ya tiene la página de cuenta), ver el detalle bajo esta tabla. |
| Movimientos | Tabla paginada (50 por página) con filtros (también por categoría y «sin categoría»); alta y edición manual con formulario por tipo (solo muestra los campos válidos para ese tipo); emparejamiento de traspasos; asignación de categoría por fila o a varias filas seleccionadas y «crear regla desde este movimiento». Fase 7: etiqueta «vinculado» en los movimientos de una correspondencia aplicada (enlace a «Posibles traspasos → Aplicadas»; los campos bloqueados de 6.6.5 aparecen deshabilitados con la explicación) y enlace a la pantalla «Posibles traspasos». Fase 8b: etiqueta «editada» (texto, no solo color) en los movimientos con `edited_row = 1`, con la explicación «Viene de una fila corregida en la vista previa de la importación N». |
| Posibles traspasos (fase 7) | 6.6.4. Selector de ventana (`from`, `to`) y de tipo; pestañas Propuestas, Ambiguas, Aplicadas y Descartadas con su recuento. Cada par en una fila de dos bloques (pata de salida u operación, y pata de entrada o línea del extracto): fecha, cuenta, importe con divisa, descripción escapada y, en las operaciones, el instrumento; la diferencia en días y la acción en texto fijo (6.6.3). Botones (solo `admin`): Aplicar y Descartar en Propuestas; Elegir y Descartar por candidato en Ambiguas; Deshacer en Aplicadas; Volver a proponer en Descartadas. Antes de aplicar un `ignore`, aviso fijo «El saldo de la cuenta subirá: este cargo estaba contado dos veces». Aviso `W_SCAN_TRUNCATED` con la invitación a reducir la ventana. `viewer`: lo mismo sin botones. Paginación de 50. |
| Importar | Paso 1: fichero, perfil verificado (o propuesta por `match`, que el usuario acepta) y cuenta o fecha. Paso 2: vista previa obligatoria con recuentos por estado, totales por divisa y tipo y por instrumento, mapeo texto → tipo aplicado, errores por fila y campo, textos de tipo sin regla (con atajo para añadirlos al perfil), instrumentos y cuentas por resolver, traspasos propuestos, conciliación anticipada y aviso si la deduplicación descarta más del 1 %. Fase 7: sección «Traspasos y cargos internos» (6.6.3) con las propuestas (Aceptar, Descartar y, tras decidir, Deshacer la decisión), «Aceptar todas las propuestas sin ambigüedad», las patas ambiguas con sus candidatos (Elegir) y el aviso `W_MATCH_TRUNCATED`; las filas que se absorberán se muestran tachadas con la acción. Fase 8b: la vista previa se organiza en dos pestañas, «Resumen» (todo lo anterior) y «Fichero» (10.2); los errores por fila del resumen enlazan con su fila en «Fichero». Paso 3: confirmar o descartar. Historial con opción de revertir (con el error `E_BATCH_HAS_MATCHES` explicado y enlace a la pantalla) y, desde la fase 8b, «N filas editadas, M insertadas, K eliminadas» en los lotes editados. |
| Perfiles | Lista con el estado (verificado o no); asistente: subir un ejemplo → elegir hoja y tabla → marcar las filas de cabecera → asignar columnas a campos → formatos (con vista de 20 filas interpretadas en vivo) → reglas de tipo → guardar. Editor YAML con validación. Pantalla de verificación de perfiles importados (mapeo, reglas de tipo, signos y prueba sobre un fichero). Exportación con análisis de datos personales y confirmación. |
| Conciliación | Por cuenta, la última instantánea y su estado; detalle con diferencias por instrumento y caja; acciones: crear ajuste, marcar como revisado o usar como posición de apertura (6.3). |
| Gastos previstos y liquidez | Sustituida en la fase 8a por «Previsión» (abajo); las rutas antiguas redirigen. |
| Informes (fase 8a) | Menú «Presupuesto» → «Informes», junto a «Ingresos y gastos». Barra de filtros común (5.11): tipo de periodo y periodo con flechas anterior y siguiente, cuentas, titulares (con su porcentaje visible por cuenta), categorías en árbol plegable con «sin categoría», «Comparar con». Pestañas: Reparto (barras horizontales ordenadas con porcentaje y anillo opcional; tabla de dos niveles plegable con referencia y diferencias), Una categoría (selector de categoría; barras por mes y línea MA3; total, media, máximo, mínimo y acumulado del año), Comparativa (barras de diferencia en torno a cero), Flujo (Sankey en SVG dibujado por el servidor y tabla equivalente), Mapa de calor (tabla con clases `heat-0`…`heat-9` y totales; selector gastos/ingresos), Contrapartes (tabla de 20 + «Otras» con barra de porcentaje), Patrimonio por tipo (áreas apiladas; selector de rango y de agrupación), Tasa de ahorro (barras y línea de 12 meses), Fijos y variables (barras apiladas y lista de grupos fijos del último mes). Cada cifra es un enlace a la lista de movimientos filtrada (5.11). Botones «CSV» y «XLSX» en cada tabla. Marca «en curso» si el periodo no ha terminado. Textos de categorías y contrapartes siempre escapados (`textContent` o autoescape). |
| Previsión (fase 8a) | Menú «Presupuesto» → «Previsión». Pestañas: **Proyección** (tarjetas de liquidez, gastos previstos del horizonte y cobertura; gráfico de tres líneas con la banda del estimado; tabla mes a mes; media de lo no previsto con su ventana y el aviso `W_FORECAST_SHORT_HISTORY` si falta historial; texto fijo de simulación de 5.10), **Partidas** (tabla de ingresos y gastos previstos con alta y edición: sentido, nombre, importe fijo o variable con mínimo y máximo, divisa, categoría filtrada por sentido, cuenta, titular, primera fecha, recurrencia con selector de meses concretos, fecha de fin, activa), **Propuestas** (5.8.3: grupo, sentido, recurrencia, importe y rango, primera fecha y los movimientos que la justifican; «Aceptar» abre el formulario relleno; «Descartar»; sección Descartadas con «Volver a proponer»), **Previsto frente a real** (selector de mes; por partida previsto, real, desviación y estado; totales; desviación media; secciones de enlaces Propuestas, Ambiguas, Aplicadas y Descartadas como «Posibles traspasos»), **Calendario** (60 días agrupados por día; ingresos y gastos con color y texto, vencimientos de depósitos marcados como informativos; arriba las ocurrencias vencidas sin enlace). `viewer`: todo sin botones ni formularios. |
| Patrimonio (fase 8c) | Menú nuevo «Patrimonio»: «Patrimonio neto», «Bienes», «Préstamos», «Enlaces de cuotas» e «Índices». Detalle en 10.3. |
| Precios | En Instrumento: serie, fuentes con su prioridad, identificador y estado (último precio, fallos), búsqueda del identificador en el proveedor de la fuente con candidatos (nombre, divisa y último precio) y confirmación obligatoria del emparejamiento, marca «en seguimiento», precios en revisión para aceptar o descartar, precio manual. En Ajustes → Proveedores: activar cada proveedor (aviso y «entiendo» en los no oficiales), clave de API de solo escritura, cuota, última ejecución de la tarea y subida de CSV. |
| Catálogo de perfiles | Por país y entidad: documento que cubre, fecha de prueba, tipo, origen «comunitario» y SHA-256; aviso de que son aportaciones sin garantía que se verifican con el fichero propio; «Añadir» (queda sin verificar) y, si hay una versión nueva de un perfil ya añadido, oferta de añadirla sin verificar con el diff de claves. |
| Ajustes | Divisa base, zona horaria, idioma, hora de la tarea, proveedores, tolerancias, proyección (rentabilidad supuesta, horizonte, ventana de ahorro), MQTT, exportación, entidades y titulares. |
| Usuarios (solo SA) | Alta, nivel, desactivar, restablecer la contraseña (aleatoria y con cambio obligatorio en el primer acceso), sesiones de cada usuario. Las acciones piden reautenticación. |
| Usuarios de HA (solo HA) | Usuarios de HA que han entrado (nombre de usuario y alias escapados, última entrada), nivel efectivo y su origen, avisos de conflicto de nombre; asignar `admin` (promover), `viewer` o `guest` con confirmación escrita, según las reglas de 9.1 (no al propio usuario, no a los administradores de la opción `admins`, nunca dejando la instalación sin `admin`); texto fijo de que un usuario de HA aparece tras su primer acceso. |
| Portada (`guest`) | La de 9.1: nombre y versión de Caudal, nombre visible del usuario, idioma y mensaje fijo; sin menú hacia rutas de datos. |
| Mis sesiones (solo SA) | Sesiones activas propias (familia de navegador, inicio y última actividad) y cierre de las demás. |
| Primer arranque (solo SA) | Formulario de `/setup` con el token de un solo uso, usuario y contraseña (mínimo 12 caracteres, máximo 128, comprobada contra una lista local de contraseñas comunes). |
| Formularios de contraseña (solo SA) | En `/setup`, `/me/password` y el primer acceso con contraseña inicial: indicador de fortaleza calculado en el navegador con un script propio, sin enviar nada (ASVS 2.1.8); botón para mostrar u ocultar la contraseña (ASVS 2.1.12); se permite pegar; sin reglas de composición. |
| Auditoría | Tabla filtrable por acción y fecha. |

### 10.1 Página de instrumento (fase 7, versión 0.1.0.dev2)

Se añade a `/instruments/{id}` lo que ya tiene la página de cuenta, con el ámbito **instrumento**
de 5.2 (posiciones del instrumento en todas las cuentas). Todas las cifras de patrimonio, en
divisa base; la variación de precio, en la divisa del instrumento.

| Bloque | Contenido y reglas |
| --- | --- |
| Posición agregada | Unidades totales, valor, coste y plusvalía latente = Σ de `Calculator.holdings(Scope(INSTRUMENT, id), hoy)` (`value_base`, `cost_base`, `unrealized_base`; 5.4), con los avisos de cada posición (`unpriced`, `stale_price`, `stale_fx`). Sin unidades en ninguna cuenta: el bloque dice «Sin posición abierta» y no muestra valor, coste ni latente. |
| Gráfico | Valor frente a aportado, con `/charts/instrument/{id}/series.json` (ya existe) y el mismo selector de periodos que la cuenta (1m, 6m, YTD, 1a, 5a, todo; `period_start` de 8.4). Si el instrumento no tiene ningún movimiento, no se dibuja (texto «Sin operaciones»). El gráfico de precio con compras y ventas se mantiene aparte. |
| Rentabilidades | `Calculator.summary(Scope(INSTRUMENT, id), start, hoy)` para YTD, 1 año (los dos de la página de cuenta) y «desde el inicio» (`start` = fecha del primer movimiento del instrumento): TWR (anualizado si el periodo tiene ≥ 365 días, 5.5), XIRR («no calculable» si `XirrNoSolution`), ganancia, plusvalía realizada e ingresos netos (5.4 bis). Un periodo con `value_start = 0` y sin flujos muestra «—». `unreliable` se marca como en la cuenta. |
| Variación de precio | `price_changes` (8.4) para 1m, 6m, YTD y 1a: fecha y precio de referencia, último precio y su fecha, variación con 2 decimales y signo; «sin datos» si `change` es `None` (texto según `reason`); marca de precio antiguo si `stale_end`; «ajustado por desdoblamiento» si `split_factor ≠ 1`. **Se muestra aunque no haya posición** (instrumentos en seguimiento o con la posición cerrada), siempre que haya precios. |
| Divisa | Si `instrument.currency` ≠ divisa base, nota fija: «Valor y rentabilidades en {base}, con el efecto del tipo de cambio; la variación de precio, en {divisa del instrumento}». Si falta un tipo de cambio (`E_FX_MISSING`), los bloques de posición, gráfico y rentabilidades muestran el mismo error que la página de cuenta (con la fecha y el enlace al alta manual del tipo) y la variación de precio se sigue mostrando, porque no lo necesita. |
| Sin precios | Variación de precio: «sin datos» en los cuatro periodos. Valor con el precio implícito del último movimiento y la marca `unpriced` (5.3). |

La ruta carga todo en una sola llamada al motor ya construido (`services.summary.engine`); los
desdoblamientos salen de `split_proportions`. Mismo nivel V que hoy; `guest` recibe 403.

### 10.2 Pestaña «Fichero» de la vista previa (fase 8b, versión 0.1.0.dev4)

Solo `admin` y solo en lotes editables (6.7). La pinta el servidor (plantilla con autoescape) con
su configuración en un `<script type="application/json">`; la rejilla la dibuja un componente de
Alpine registrado en `app/web/static/js/import_grid.js` (build CSP: `Alpine.data`, sin
expresiones con lógica en los atributos), que pide las filas a `grid.json` y envía las peticiones
de edición con `fetch` (cabecera CSRF del `<body>`). Todo el texto de celdas, mensajes y etiquetas
lo asigna el propio componente con `textContent` (equivalente a `x-text`: nunca se interpreta como
HTML); **sin `x-html`, `style=` ni `hx-on`**; anchos y estados
con clases CSS. Las demás secciones de la vista previa se recargan con HTMX al recibir el evento
`caudal:preview-changed` que lanza el componente tras cada petición aplicada.

| Bloque | Contenido y reglas |
| --- | --- |
| Barra de herramientas | Selector de hoja (si hay varias), filtro «Solo filas con problemas», recuentos (errores, avisos, filas editadas, insertadas y eliminadas), botones Deshacer, Rehacer, Insertar encima, Insertar debajo, Añadir filas (número 1–1 000), Eliminar filas (con confirmación que dice cuántas), Buscar y reemplazar (diálogo: buscar, reemplazar, columna o todas; «texto literal, distingue mayúsculas»), Problema anterior y siguiente, «Aplicar cambios» con el número de operaciones pendientes y el interruptor «Aplicar automáticamente» (activado; 3 s sin teclear). Todos son `<button>` con texto y atajo indicado en `aria-keyshortcuts`. |
| Rejilla | `<table role="grid">` con `aria-rowcount` y `aria-colcount` totales; cabeceras de columna A, B, C… y, si el perfil ha encontrado la cabecera, el campo canónico que lee cada columna; cabecera de fila con el número del fichero o «nueva k». Páginas de 200 filas con «Cargar más» y salto a la fila de un problema; como mucho 1 000 filas en el DOM a la vez. Filas de cabecera, metadatos e ignoradas, atenuadas (`status` `outside`, `ignored`, `skipped`); duplicadas con su etiqueta. |
| Marcas | Fila con error o aviso: icono y texto del código traducido en una línea bajo la fila (`aria-describedby` desde la celda); celda del error resaltada (`field_columns`); celda editada con marca y texto oculto «editada» para lectores de pantalla; celda con cambios sin aplicar, con otra marca («pendiente»); celdas nativas (número, fecha) con una marca discreta del tipo; caracteres de control mostrados como símbolos (␉, ␊…) y bidireccionales marcados. Ninguna marca depende solo del color. |
| Diff | Tras cada petición, panel con cuatro grupos (Corregidas, Siguen, Nuevas, Eliminadas con su fila), recuento de cada uno, como mucho 500 entradas por grupo («y N más») y cada entrada como enlace que carga la página de la fila y lleva el foco a la celda. Región `aria-live="polite"` que anuncia «2 corregidas, 1 sigue, 2 nuevas». La fila lleva además la marca de su grupo hasta la petición siguiente. |
| Sugerencia de perfil | Aviso fijo de 6.7.6 encima de la rejilla, con enlace al perfil, si `profile_hint`. |
| Errores de la petición | `E_GRID_STALE`: «Otra pestaña ha cambiado esta importación» con «Recargar» (las operaciones pendientes se pierden y la pila de deshacer se vacía); `E_GRID_LIMIT` y `E_GRID_CELL_CHARS`: mensaje con la operación y el límite, sin aplicar nada; `E_READER_BUSY`: reintento automático una vez a los 5 s; `E_FILE_READER_KILLED`: «La revisión tardó demasiado; prueba con menos cambios». |

**Teclado** (rejilla con foco itinerante: una sola celda con `tabindex="0"`):

| Tecla | Acción |
| --- | --- |
| Flechas, Inicio, Fin, Ctrl/Cmd+Inicio y Fin, Re Pág y Av Pág | Mover la celda activa (Av Pág al final de lo cargado carga la página siguiente) |
| Mayús + flechas, Mayús + clic | Ampliar la selección rectangular (dentro de las filas cargadas) |
| Intro, F2 o doble clic | Editar la celda (campo de texto con `maxlength` 500 sobre la celda); escribir un carácter empieza a editar sustituyendo el texto |
| Intro / Tab / Mayús+Tab (editando) | Guardar como pendiente y bajar / ir a la derecha / a la izquierda |
| Escape | Cancelar la edición en curso |
| Supr o Retroceso | Vaciar las celdas seleccionadas (`set_cells` con `""`) |
| Ctrl/Cmd+C | Copiar la selección como texto separado por tabuladores, con la protección de 6.7.7 (evento `copy`, sin permisos del portapapeles) |
| Ctrl/Cmd+V | Pegar en la celda activa (evento `paste`, `text/plain`; un texto con tabuladores o saltos de línea es una operación `paste`) |
| Ctrl/Cmd+Z, Ctrl/Cmd+Mayús+Z y Ctrl+Y | Deshacer y rehacer (primero las operaciones pendientes, luego las peticiones aplicadas) |
| Ctrl/Cmd+Intro | Aplicar cambios |
| F8 y Mayús+F8 | Problema siguiente y anterior |

Tab fuera de la edición sale de la rejilla hacia la barra o el panel (no recorre celdas). Antes de
salir de la página con operaciones pendientes, el navegador pide confirmación (`beforeunload`).

**Móvil** (ancho < 640 px): la rejilla se desplaza en horizontal con la cabecera de fila fija;
tocar una celda la selecciona y abre, abajo, un campo de edición a todo el ancho con «Guardar» y
«Cancelar»; pegar en ese campo un texto con tabuladores o saltos de línea es una operación `paste`
anclada en la celda; las operaciones de fila están en un menú «Fila» de la celda seleccionada;
sin acciones que dependan de pasar el ratón; objetivos táctiles de 44 × 44 px; la selección
rectangular y Mayús + flechas solo con teclado físico. El panel de diff va debajo de la rejilla.

### 10.3 Patrimonio: bienes, préstamos e índices (fase 8c, versión 0.1.0.dev6)

Mismos requisitos de 10 (sin `style=`, `x-html` ni `hx-on`; Chart.js con datos de las rutas
`.json` o de `tojson`; textos de nombres siempre escapados). Todo valor estimado lleva la etiqueta
de texto «estimado» (no solo un color) con la base, el modelo y la fecha del último dato. `viewer`:
todo sin botones ni formularios; `guest`: nada (403).

| Pantalla | Contenido |
| --- | --- |
| Resumen (cambios) | Si hay bienes o préstamos: tarjeta «Patrimonio neto» (= PN de 5.13.6) junto a «Patrimonio financiero» (la cifra de siempre, V_hogar), con «Bienes» y «Deudas» debajo; el gráfico «patrimonio frente a aportado» sigue siendo el financiero y se añade un enlace al de patrimonio neto. Avisos nuevos: revisión próxima (`W_LOAN_REVIEW_SOON`), revisión pasada sin tipo (`W_LOAN_REVIEW_MISSING`), deuda mayor que el valor (`W_ASSET_DEBT_OVER_VALUE`), cuotas de los últimos 60 días sin enlazar y puntos de índice en revisión. Sin bienes ni préstamos, el resumen no cambia. |
| Patrimonio neto | Tarjetas de activos financieros, bienes por clase, deudas y neto; gráfico de tres líneas (activos = financiero + bienes, deudas, neto) con 1 a, 5 a y todo; selector de titular (5.13.6, con el aviso de bienes o préstamos sin titulares); tabla por bien (valor, deuda, neto, LTV) y por préstamo (pendiente, % amortizado). |
| Bienes | Tabla por clase: nombre, subtipo, valor con «estimado» y su base, deuda asociada, neto, LTV (con aviso si > 100 %), titulares; alta con formulario por clase (subtipo, divisa, fecha y precio de adquisición, titulares, modelo propuesto según 4.2 y sus parámetros: serie activa, tabla y fecha de inicio del uso con precio de referencia, o tasa anual). |
| Ficha del bien | Datos y modelo; gráfico de valor y deuda asociada (dos líneas) y neto; valoraciones (fecha, valor, origen) con alta, edición y borrado; préstamos asociados con su parte; tasa media histórica de la serie a 5 y 10 años con el texto fijo «dato histórico, no es una previsión»; venta (fecha, precio, y si tiene deuda, la elección entre registrar antes la cancelación o desasociar); texto fijo que explica cómo marcar como `internal.own_assets` el cargo de la compra o el abono de la venta, con enlace a los movimientos de la cuenta. |
| Préstamos | Tabla de la ruta `GET /loans`; alta con un formulario en pasos: condiciones (capital, firma, primer pago, número de cuotas y periodicidad, sistema con su explicación breve, base de cálculo), tipo (fijo, variable o mixto con diferencial, periodo fijo, periodicidad de revisión, suelo y techo; en ARM, margen y los tres topes), cuenta de cargo, bienes asociados (todos con porcentaje o «en proporción al valor»), titulares, aviso de revisión y «incluir en la previsión»; antes de guardar, la primera cuota y el total de intereses calculados, y el aviso `W_LOAN_PLANNED_DUPLICATE` si procede. |
| Ficha del préstamo | Pestañas: **Resumen** (pendiente, % amortizado, cuota y tipo vigentes, próxima revisión y días, intereses pagados y pendientes, comisión de apertura, bienes y titulares), **Cuadro** (tabla paginada por años plegables: fecha, tipo, cuota, intereses, capital, pendiente, marca de carencia, estado del enlace con su movimiento; totales por año; botones «CSV» y «XLSX»), **Revisiones** (fronteras de revisión con su estado, alta del índice o del tipo con el tipo resultante calculado antes de guardar, topes aplicados explicados en texto), **Eventos** (amortizaciones anticipadas con «reducir cuota» o «reducir plazo» y la diferencia de intereses y de plazo mostrada antes de guardar; carencias; novaciones), **Cuotas enlazadas** (enlaces aplicados con su reparto y `W_LOAN_PAYMENT_DIFFERS` con el botón «Registrar revisión»; acceso a la pantalla de enlaces filtrada por el préstamo). Un error `E_LOAN_LINK_CONFLICT` lista los enlaces que hay que deshacer. |
| Enlaces de cuotas | Como «Previsto frente a real» (10): ventana `from`/`to`, filtro de préstamo, secciones Propuestas, Ambiguas, Aplicadas y Descartadas con recuento; cada fila muestra la cuota (préstamo, número, fecha, importe previsto, capital) y el cargo (fecha, cuenta, importe, descripción escapada), la diferencia de días e importe y el reparto que se guardará; «Aceptar todas las propuestas sin ambigüedad»; aviso `W_LOAN_LINK_TRUNCATED`. |
| Índices | Lista de series (fuente, código, nombre escapado, frecuencia, último punto y fecha de la última descarga, estado); «Añadir serie oficial» (fuente activa, texto de búsqueda que no sale de Caudal, candidatas con nombre, código y último punto, «Confirmar»); «Serie propia» (nombre, código, frecuencia); detalle con la tabla de puntos, alta y borrado manual, puntos en revisión para aceptar o descartar, subida del CSV de formato fijo con sus errores por fila; «Actualizar índices». |
| Ajustes → Proveedores (cambios) | Las tres fuentes de índices, desactivadas por defecto, con el texto de qué se envía (solo el identificador de la tabla) y la fecha de la última descarga. |
| Previsión (cambios) | Proyección con la línea de partida L_caja y los vencimientos de depósitos en su mes (5.8.5); calendario con las cuotas de préstamo y el total de vencimientos aparte; aviso `W_LOAN_PLANNED_DUPLICATE`. |
| Importar (cambios) | En el resultado de un lote confirmado de una cuenta de cargo: «N cuotas de préstamo para enlazar» con enlace a «Enlaces de cuotas». |
| Movimientos (cambios) | Etiqueta «cuota de préstamo» (texto) en los movimientos con enlace aplicado, con el reparto y el enlace a la ficha del préstamo; los campos bloqueados (importe, divisa, cuenta, tipo) deshabilitados con la explicación. |

## 11. Integración con Home Assistant

- Add-on con `ingress: true`, **`panel_admin: false`** (panel visible para todos los usuarios de
  HA; los niveles los aplica Caudal, 9.1), sin puertos publicados, sin `host_network`,
  `privileged`, `full_access` ni `docker_api`, `auth_api: false`, `map` vacío, `apparmor: true` y
  `services: ["mqtt:want"]`. Opción del add-on `admins` (administradores iniciales: lista de
  nombres de usuario de HA; 9.1), vacía por defecto. **`homeassistant_api: false`** siempre. Las credenciales de MQTT se obtienen de la API del
  Supervisor, solo viven en memoria y nunca se escriben en `/data` ni en los logs.
- Sin certificados en el add-on: el acceso remoto va por HTTPS de HA o Nabu Casa (D-06).
- Usuario sin root (D-04, aprobado): el contenedor arranca como root solo para ajustar el
  propietario de `/data` y baja a UID 10001 antes de iniciar la aplicación.
- Copias de seguridad: `backup: cold` (el Supervisor para el add-on y copia `/data` entero) y
  `backup_exclude: ["tmp/*"]`; nunca se excluye la base de datos. Antes de migrar una base existente
  se escribe una copia en `/data/pre-migration/` y se repone si la migración falla; con claves y sin
  `caudal.db`, la aplicación no arranca (`E_DB_MISSING`).
- MQTT: **desactivado por defecto** (`mqtt_enabled = false`); se activa en Ajustes con un aviso de
  que los valores serán visibles para todos los usuarios de HA y los clientes del broker. **Solo
  en modo add-on** en la 1.0 (THREAT_MODEL D-05; ver 14).
- Cada sensor se puede activar o desactivar por separado (`mqtt_sensors`). Redondeo opcional de
  los importes (`mqtt_rounding`: a 1, 10, 100 o 1 000 unidades).
- Descubrimiento MQTT: prefijo `homeassistant`, un dispositivo `Caudal` (`identifiers:
  caudal_<install_id>`, con `install_id` aleatorio generado al instalar), disponibilidad en
  `caudal/<install_id>/status` (`online`/`offline`, mensaje de última voluntad), estados en
  `caudal/<install_id>/<key>/state` como valor plano, QoS 1. Sin atributos adicionales.
  **`retain` solo en los mensajes de configuración de descubrimiento**, no en los estados.
- Caudal **no se suscribe a temas de comando**. Su única suscripción es `homeassistant/status`:
  cuando llega `online` (validado), vuelve a publicar el descubrimiento y los estados, como mucho
  una vez por minuto.

| key | Nombre | Unidad | device_class | state_class | Valor |
| --- | --- | --- | --- | --- | --- |
| `net_worth` | Patrimonio total | divisa base (p. ej. `EUR`) | `monetary` | `total` | 2 decimales |
| `net_worth_<slug>` | Patrimonio de `<display_name>` | divisa base | `monetary` | `total` | Por titular, ponderado por `share_pct`; desactivado por defecto, se activa por titular |
| `ytd_return` | Rentabilidad del año (TWR) | `%` | — | `measurement` | 2 decimales; `unknown` si no es calculable |
| `ytd_gain` | Ganancia del año | divisa base | `monetary` | `total` | Variación del patrimonio menos aportaciones netas |
| `liquidity` | Liquidez | divisa base | `monetary` | `total` | 5.8 |
| `planned_expenses` | Gastos previstos (horizonte) | divisa base | `monetary` | `total` | 5.8; desde la fase 8a, solo las partidas de **gasto** (mismo significado que antes; los ingresos previstos no lo cambian). La 0.1.0.dev3 no añade sensores. Desde la fase 8c incluye también las cuotas de préstamos con `include_in_forecast = 1` (5.8.5); sin préstamos no cambia. |
| `last_month_savings` | Ahorro del último mes completo | divisa base | `monetary` | `total` | 5.10; desactivado por defecto |
| `savings_rate_12m` | Tasa de ahorro de 12 meses | `%` | — | `measurement` | 5.10; `unknown` si no es calculable; desactivado por defecto |
| `net_worth_total` | Patrimonio neto (con bienes y deudas) | divisa base | `monetary` | `total` | Fase 8c: PN de 5.13.6; desactivado por defecto. `net_worth` **no cambia de significado** (sigue siendo el patrimonio financiero) |
| `loans_outstanding` | Deuda pendiente total | divisa base | `monetary` | `total` | Fase 8c: Σ D_l(hoy) (5.13.4); desactivado por defecto |
| `days_to_rate_review` | Días hasta la próxima revisión | `d` | `duration` | `measurement` | Fase 8c: mínimo entre préstamos sin archivar (5.13.3); `unknown` si no hay ninguna futura; desactivado por defecto; un solo agregado, nunca por préstamo |
| `last_price_date` | Fecha del último precio | — | `date` | — | ISO |
| `last_import` | Última importación | — | `timestamp` | — | ISO UTC |

- Frecuencia: al arrancar, al terminar la tarea diaria y tras cada importación confirmada o
  cambio manual (agrupando los cambios en 60 s); como máximo una publicación por minuto. No hay
  sondeo periódico.
- `mqtt_rounding` se aplica también a `net_worth_total` y `loans_outstanding`. Al activar uno de
  los tres sensores de la fase 8c se muestra el aviso de que serán visibles para todos los usuarios
  de HA (como los de ahorro).
- Nunca se publican movimientos, posiciones, instrumentos, cuentas, entidades, bienes ni préstamos
  (nombres, valores o deudas por separado); un test
  comprueba que el contenido publicado es exactamente la lista de claves activas. Al desactivar
  un sensor o MQTT, o al borrar un titular, se publica una configuración vacía retenida para
  retirar el sensor del broker.

## 12. Requisitos no funcionales

- Seguridad: `CLAUDE.md` y `docs/THREAT_MODEL.md`; verificación OWASP ASVS nivel 2.
- Rendimiento, medido en el **equipo de referencia** (CPU x86-64 de 4 núcleos de bajo consumo,
  8 GB de RAM y SSD; ver 14): importar 10 000 filas (vista previa + confirmación) en < 5 s;
  resumen en < 1 s (p95 de 20 peticiones con la caché caliente) con los datos de demostración
  grandes (10 años, 30 instrumentos, 8 cuentas).
- Memoria: objetivo < 512 MB de RSS al importar el fichero máximo; límite duro de 1 GiB en el
  proceso lector (sección 6).
- Contenedor: usuario sin root; sistema de ficheros de **solo lectura salvo `/data` y `/tmp`**,
  que es un `tmpfs` con `noexec,nosuid` de 64 MiB (lo necesitan Python y `multiprocessing`); los
  ficheros subidos van a `/data/tmp`, no a `/tmp` (THREAT_MODEL CON-E2).
- Datos de rendimiento: el generador de `demo/` tiene un modo `--large` (10 años, 30
  instrumentos, 8 cuentas y un fichero de 10 000 filas), determinista y con la misma semilla.
  Esos ficheros no se versionan: se generan en CI y en local.
- Copias de seguridad: la base de datos está en `/data` y entra en las copias de Home Assistant
  (copia en frío, sección 11); `/data/tmp` nunca entra en las copias. Hay
  exportación manual completa (CSV y JSON) para llevarse los datos. **En la 1.0, la restauración
  es la de la copia de `/data`** (copia de HA o del volumen): al arrancar se comprueban
  `PRAGMA integrity_check` y la versión de Alembic, y si no cuadran, la aplicación no arranca y
  muestra un error claro. Restaurar desde la exportación CSV/JSON queda fuera de la 1.0 (decisión
  21, aprobada). Nunca se carga un SQLite subido por la interfaz.
- Logs: JSON estructurado a stdout con fecha UTC, nivel e id de correlación; solo ids internos,
  recuentos, códigos de error y duraciones. Nunca importes, ISIN, nombres, cabeceras, valores de
  celda ni nombres de fichero. Los modelos pydantic que validan datos del usuario usan
  `hide_input_in_errors=True` (THREAT_MODEL LCE-I1).

## 13. Fases y criterios de aceptación

Cierre común de cada fase: CI en verde (ruff, mypy `--strict`, pytest, bandit, semgrep,
pip-audit, gitleaks, Trivy cuando haya imagen), revisión del agente `seguridad` sin hallazgos
altos ni críticos, revisión del agente `revisor`, entrada en `CHANGELOG.md` y aprobación del
mantenedor.

| Fase | Contenido | Criterios de aceptación (todos medibles) |
| --- | --- | --- |
| 0 | Especificación, modelo de amenazas, esquema de perfiles, generador de demostración | 1) SPEC, THREAT_MODEL e IMPORT_PROFILES v1 aprobados por el mantenedor. 2) Cada decisión, en DECISIONS. 3) Cada decisión abierta de la sección 14, resuelta o aplazada explícitamente. 4) El generador de `demo/` produce los mismos ficheros con la misma semilla (dos ejecuciones dan una huella SHA-256 idéntica). 5) gitleaks limpio. 6) Protección de la rama `main` configurada (PR obligatorio, CI en verde, revisión, CODEOWNERS; THREAT_MODEL SUM-R1). |
| 1 | Núcleo, modelos y migraciones, motor de cálculo (sin importadores; el importador de Portfolio Performance pasa a la fase 3 como opcional) | 1) `alembic upgrade head` y `downgrade base` sin errores sobre una base vacía. 2) Los ejemplos de 5.2 (compra desde la cuenta de liquidación), 5.4, 5.4 bis, 5.5 y 5.6 pasan como tests con igualdad exacta a la escala indicada. 3) Tests de propiedades (hypothesis, ≥ 1 000 casos cada uno): Σ unidades de lotes = unidades de la posición; un traspaso emparejado conserva el coste total; identidad de coste de 5.4 (aportado = realizado + retirado + vivo); TWR sin flujos = V_e/V_{s−1} − 1; una transferencia entre dos cuentas del ámbito no cambia I_d ni O_d; flujos y valores desde la caché = calculados al vuelo. 4) **Oráculo independiente**: el generador de `demo/` escribe, además de sus ficheros, el libro inventado en el modelo canónico de Caudal (`demo/ledger/demo-ledger.json`: entidades, cuentas, instrumentos, movimientos, precios y tipos de cambio) y un oráculo calculado con una **implementación de referencia propia del generador, escrita sin reutilizar `app/core/calc`** (`demo/expected/`: participaciones, coste FIFO, saldos y valor al cierre por cuenta e instrumento, y TWR, XIRR, ganancia e ingresos de 5.4 bis por año natural y periodo completo, en los ámbitos hogar, cuenta e instrumento). Los tests construyen el `Ledger` desde ese JSON (sin importadores) y coinciden con el oráculo: participaciones exactas, importes ±0,01, TWR y XIRR ±0,0001 (0,01 puntos). Un test cambia la semilla y comprueba que el acuerdo se mantiene con 5 libros distintos. 5) (Retirado de esta fase: fuzzing del lector XML, que pasa a la fase 3 con el importador de Portfolio Performance.) 6) Cobertura de `app/core/calc` ≥ 90 % de ramas. 7) Seguridad básica: un test carga el libro de la demo con valores centinela, ejecuta todos los cálculos y comprueba que no aparecen en los logs (LCE-I1); toda modificación de datos deja una fila en `audit_log` (LCE-R1); las reglas de semgrep contra SQL formateado pasan (WEB-T2); `caudal.db`, `secret.key` y `pepper.key` se crean con `0600` y `/data/tmp` con `0700` (CON-I1); el primer workflow tiene las acciones fijadas por SHA y pasa zizmor y actionlint (SUM-T3). |
| 2 | Proveedores de precios (fondos, ETF, ETC y acciones) con resolución, prioridad y respaldo, caché, tarea diaria | 0) Evaluación de proveedores de fondos de 7.3 hecha y registrada en DECISIONS, con la muestra pública versionada en `docs/` y al menos un proveedor de fondos adoptado (o la justificación de por qué ninguno llega al umbral). 1) Sin red en CI: los **fondos, ETF, ETC y acciones** de la demo obtienen precio automático para todos los días hábiles entre su primer movimiento y la fecha final, sin huecos de más de 5 días hábiles, a partir de **respuestas sintéticas grabadas** con el formato de cada proveedor implementado (los ISIN y tickers `QZ` son ficticios); el CSV de precios de formato fijo de `demo/` se sigue importando bien; los tipos de cambio salen de respuestas grabadas del BCE. 1b) Resolución: `resolve()` solo se llama al proveedor de la fuente; ninguna fuente se usa sin confirmación del administrador, ni siquiera con una sola coincidencia; cambiar el identificador la deja sin confirmar; un identificador fuera de `^[A-Za-z0-9._-]{1,40}$` se rechaza (hypothesis); un primer precio que difiere > 25 % del último conocido queda en `needs_review`. 1c) Respaldo: sin respaldo explícito, un fallo de la fuente principal no provoca peticiones a otro proveedor; con respaldo, este cubre exactamente las fechas que faltan y `RefreshReport.fallbacks` las cuenta; nunca se sustituye un precio de una fuente de mayor prioridad. 1d) Presupuesto: como máximo una petición por instrumento, proveedor y día (más reintentos) y nunca más que `daily_request_budget` (`budget_exhausted`); un instrumento sin posición abierta ni `watch` no genera ninguna petición. 1e) Clave de API: un test con una clave centinela comprueba que no aparece en logs (con los loggers `httpx` y `httpcore` en `DEBUG` forzado en el test, la URL sale redactada), `audit_log`, excepciones, ninguna exportación, ninguna respuesta HTML o JSON ni la base de datos, y que `/data/provider_keys.json` tiene `0600`; alta y cambio exigen `A+R`. 1f) Ningún proveedor salvo `ecb` está activo tras instalar; activar uno no oficial sin marcar «entiendo» da error. 1g) Una respuesta 401 o 403 desactiva el proveedor, deja `provider.disabled_auth` en `audit_log` y no se reintenta. 1h) El registro de proveedores es estático: la regla semgrep `caudal.no-dynamic-provider` pasa. 2) Ejecutar la tarea dos veces seguidas no añade filas. 3) Un test intercepta toda salida de red y comprueba que solo hay peticiones a hosts de la lista blanca y que solo contienen ISIN, ticker, `provider_symbol`, divisa, fechas y, en los proveedores que la declaran, la clave de API en su parámetro o cabecera declarados. 4) Respuestas manipuladas (precio ≤ 0, NaN, exponente, divisa distinta, fechas fuera del rango pedido, respuesta > 5 MiB, respuesta más lenta de 15 s, redirección a otro host) rechazadas; una variación > 25 % queda en `needs_review` y no cambia la valoración. 4b) La petición lleva un `User-Agent` genérico y ninguna cookie; un ISIN con dígito de control erróneo o un ticker fuera de `^[A-Z0-9.^=-]{1,20}$` no genera petición. 5) Sin red, la aplicación arranca y muestra avisos de precio antiguo. 6) Invalidar la caché y reconstruirla da cifras idénticas a calcularlas sin caché. |
| 3 | Importador por perfiles (incluido `kind: prices`), asistente, alta manual, catálogo comunitario e importador opcional de Portfolio Performance | 1) Los perfiles de `demo/profiles/` importan sus ficheros de demostración con 0 errores y los totales esperados (en `demo/expected/`). Entre todos ejercitan **cada una** de estas capacidades (el agente `apoyo` amplía el generador para cubrirlas): los cuatro `kind` (`transactions`, `positions`, `cash`, `prices`); `counterparty` mapeada; los cuatro tipos de fichero (CSV, XLS, XLSX y tabla HTML); cabecera de 2 filas con fusión; `header.find`; `header: none` con columnas por `index`; `occurrence` y `header_starts_with`; `const` y `join`; `extract: isin`; `metadata` por `cell`, `label` (`right` y `same`) y `sheet_name`; `sheets: {all: true}`; `blocks` con `capture`; `sections`; `fill_down`; `end.before` y `skip_footer_rows`; `ignore_rows` y `skip_if_empty`; `amount.mode` `signed` (con `invert`), `debit_credit`, `indicator` y `by_type`; `types` con `equals`, `starts_with`, `contains` y `otherwise: by_sign`; separador decimal `,` con miles `.`, paréntesis negativos y `strip`; fechas con `%b` en español; `table.order: descending` con `balance_check`; `cash.opening_balance`; `transfers` con `pair_by: amount`; transferencia de efectivo emparejada; devolución de comisión. 2) Un perfil equivalente a uno de ellos se crea solo con el asistente (test extremo a extremo) y produce el mismo YAML canónico. 3) Reimportar el mismo fichero añade 0 movimientos. 4) Un tipo sin regla detiene la importación indicando fila y campo, sin el contenido en los logs. 5) Exportar e importar un perfil da el mismo `sha256`. 6) Fuzzing de cada lector y del cargador de perfiles (10 000 ejemplos) sin excepciones no controladas y con < 512 MB. 7) 10 000 filas (fichero del modo `--large` del generador) en < 5 s en el equipo de referencia. 8) Alta manual de cada tipo de movimiento con sus validaciones de 4.3 cubiertas por tests. 9) Ficheros hostiles generados en los tests (bomba ZIP, XLSX con fórmulas, HTML con scripts, tipo falseado, bomba YAML de alias, clave duplicada, anidamiento > 10) rechazados limpiamente; un lector que se cuelga muere por límite de CPU o de tiempo y devuelve un error. 10) Un perfil importado queda `unverified`, no se propone ni se puede usar hasta verificarlo. 11) La exportación de un perfil inventado con un IBAN, un NIF, un correo y el alias de un titular muestra los 4 hallazgos y exige confirmación. 12) `/data/tmp` queda vacío tras cada importación, también si hay error. 13) Los perfiles de `demo/profiles/` están reescritos en v1 y validan. 14) `kind: prices`: un fichero de precios de la demo importa los precios esperados, no crea instrumentos, conserva los precios manuales (recuento `kept`) y se revierte entero. 15) Catálogo comunitario: el CI de `profiles/community/` rechaza, con carpetas de prueba inventadas, un perfil con un IBAN, un perfil con comentarios YAML, una muestra binaria o de más de 64 KiB o 50 filas, una muestra con un ISIN que no empieza por `QZ`, una muestra cuyo resultado no coincide con `expected.json`, un `match` con menos de 3 cabeceras no genéricas y sin celda ancla, un perfil que se propone para la muestra de otro y una carpeta con ficheros de más; añadir un perfil del catálogo lo deja `unverified` y no se propone hasta verificarlo; una versión nueva con otra huella no sustituye a la instalada y se ofrece como `unverified`; un `ref` que no está en el catálogo (o con `..` o `/` de más) da 404. 15b) `kind: prices` rechaza en validación cualquier clave de proveedor, host, URL o identificador remoto. 16) Importador opcional de Portfolio Performance (6.1): el XML de la demo, producido por el generador desde el mismo libro, da las mismas cifras que el oráculo de la fase 1 con sus tolerancias; fuzzing del lector XML (10 000 ejemplos) sin excepciones no controladas; rechazo de XXE, expansión de entidades, ciclos de referencias y ficheros por encima de los límites de 6.1. La comparación con `pp_reference.json` se ejecuta solo si el fichero existe (no bloquea). Si el mantenedor decide aplazar este importador, el criterio 16 pasa a una versión posterior sin afectar a los demás. 17) Desdoblamientos (decisión 8): la migración de la fase 3 añade el tipo `split` (unidades × factor, coste y fechas de los lotes intactos; el arquitecto especifica sus reglas en 4.3 y 5.4 al empezar la fase); un desdoblamiento 1:10 y un contrasplit 10:1 de la demo dejan el coste total y las fechas de adquisición iguales y las participaciones exactas. |
| 4 | Posiciones y conciliación | 1) La demo incluye, generados por `demo/`, extractos con columna de saldo para cada cuenta con caja y ficheros de posiciones por cuenta con líneas de caja, en al menos dos fechas; con ellos, todas las cuentas concilian: \|Δu\| ≤ 0,001 y \|Δc\| ≤ 0,01. 2) Con errores inyectados (un movimiento eliminado, un signo invertido, una fila duplicada, un traspaso sin pareja) se detecta el 100 % en los tests. 3) La coherencia de saldo de los extractos detecta un signo invertido en una sola fila. 4) Un ajuste creado desde la conciliación deja la cuenta conciliada. 5) Carga inicial (6.3): con un libro de la demo recortado (sin los dos primeros años de movimientos) más un fichero de posiciones en la fecha de corte, «usar como posición de apertura» crea los ajustes esperados solo en las cuentas sin movimientos anteriores, y el valor y el coste vivo al final coinciden con el oráculo (el coste, exacto si el fichero trae coste; si no, con `W_OPENING_COST_ESTIMATED`). |
| 4b | Ingresos, gastos y ahorro (5.10). Va **después de la fase 4** porque necesita los extractos de cuenta importados y conciliados, y **antes de la fase 5** para que la interfaz y los sensores de esa fase ya la incluyan. Se numera 4b para no renumerar las fases 5 y 6, a las que remiten THREAT_MODEL y la lista ASVS. | 1) Migración con `category`, `category_rule`, las columnas nuevas de `movement`, `account.track_cashflow` y `planned_expense.category_id`; el conjunto inicial de categorías existe tras `upgrade` y tiene traducción es/en (0 cadenas sin traducir). 2) El ejemplo de 5.10 (mes, medias, comparativa, puente ΔV y proyección) pasa como test con igualdad exacta a 2 decimales. 3) Propiedades (hypothesis, ≥ 1 000 casos): `income − expense = savings`; `ΔV = S + R + X` exacto para cualquier mes y libro generado; una transferencia de efectivo emparejada, una operación con instrumento o un `adjustment` nunca cambian ingresos ni gastos; reasignar un movimiento entre dos categorías de gasto no cambia `expense`; aplicar las reglas dos veces da el mismo resultado; las reglas nunca cambian una categoría `manual`. 4) Con el oráculo `demo/expected/cashflow_monthly.json` del generador (implementación de referencia propia), ingresos, gastos por categoría, ahorro y tasa de cada mes coinciden al céntimo. 5) Reglas: `equals`, `starts_with` y `contains` sobre `description` y `counterparty`, con `sign` y `account_id`, por prioridad; la regla 501 se rechaza; 500 reglas sobre 10 000 movimientos se aplican en < 2 s en el equipo de referencia; un valor de regla con caracteres de expresión regular se trata como literal; un patrón de más de 100 caracteres se rechaza. 5b) Minimización: un IBAN inventado en la contraparte o el concepto se guarda como `…` y sus 4 últimos caracteres; descripciones, contrapartes, categorías y reglas con valores centinela no aparecen en logs, MQTT ni `audit_log`; las categorías no cambian ninguna cifra de FIFO, TWR ni XIRR (test que recategoriza todo y compara). 6) Importación: la vista previa de un extracto de la demo muestra la categoría propuesta por fila y los totales por categoría; un cambio manual en la vista previa se guarda como `manual`. 7) Lote: la vista previa del lote coincide con los cambios aplicados al confirmar, y queda una fila en `audit_log` sin textos de movimientos. 8) Niveles: un `guest` recibe 403 en todas las rutas `/cashflow*` y `/categories*` (también fragmentos y `.json`); un `viewer` ve descripciones y contrapartes, pero recibe 403 en todos los `POST`; la aplicación en lote corre como tarea única con tiempo máximo. 9) La proyección siempre muestra el texto fijo de simulación (test de plantilla) y sus parámetros fuera de rango dan 400. 10) Tarjeta de crédito (decisión 28): en una cuenta `credit_card` de la demo, las compras cuentan como gasto por categoría, la liquidación mensual emparejada desde la cuenta corriente no cambia ingresos ni gastos y el saldo negativo no levanta `negative_cash`. Los criterios 5b (parte MQTT), 6 (parte de interfaz), 8 y 9 se cubren aquí a nivel de servicio (sin rutas HTTP) y se completan en la fase 5 (criterio 9 de la fase 5), al igual que el paso de las categorías a los catálogos `.po`. |
| 5 | Interfaz, i18n, add-on, Docker independiente, MQTT | 1) El add-on se instala en HA OS (amd64 y aarch64) según la lista de comprobación manual, y el panel se abre desde la aplicación móvil de HA. 2) Un acceso directo al puerto del contenedor que no venga de `172.30.32.2` recibe 403, también con `X-Forwarded-For` o `X-Remote-User-Id` falsificados. 2b) Niveles (9.1): un nombre de la opción `admins` se liga al primer id que lo presenta y otro id con el mismo nombre no recibe `admin` (`role.admin_name_conflict`); con la opción vacía nadie es `admin` y todos los usuarios, incluidos los que tenían `assigned_role` `admin` o `viewer`, ven solo la portada con el aviso fijo; un `admin` promueve a otro usuario a `admin` y este puede asignar niveles; el add-on declara `homeassistant_api: false` y no existe ninguna ruta de reclamación; un usuario de HA nuevo obtiene una fila `guest` en su primer acceso, ve solo la portada sin datos y recibe el 403 genérico idéntico en todas las rutas V y A, también en fragmentos HTMX, `.json` y con la URL de Ingress escrita a mano; un `viewer` recibe 403 en todos los `POST`; la portada de `guest` no contiene ningún valor centinela de la demo (importes, nombres, recuentos ni fechas de actividad); nadie cambia su propio nivel, un administrador de la opción `admins` no se puede degradar, no se puede dejar la instalación sin `admin`, y en Ingress los cambios de nivel, la exportación completa y el borrado total exigen confirmación escrita; los cambios de nivel quedan en `audit_log` (`role.change`); el test parametrizado de §9 recorre todas las rutas con los tres niveles y sin identidad en ambos modos. 2c) TLS en modo independiente (9.2): con `CAUDAL_TLS=off`, un `Host` distinto de `localhost`, `127.0.0.1` o `[::1]` recibe solo la página explicativa (sin formulario de inicio de sesión ni `/setup`); `allowed_hosts` con un comodín no arranca; HSTS solo aparece con `cert` y `self-signed`; con `proxy`, una petición que no viene de un proxy de confianza o sin `X-Forwarded-Proto: https` se trata como `off` (solo loopback); con `cert` y claves ausentes no arranca; con `self-signed` genera el certificado con `0600` y escribe la huella en el log. 3) Modo independiente: `/setup` solo con el token de un solo uso; retardo exponencial tras los fallos de inicio de sesión (por cuenta+IP y por IP; y por cuenta, persistente e independiente de la IP, desde el fallo 21; máximo 15 min, sin bloqueo permanente); caducidad por inactividad (30 min) y absoluta (12 h); pantalla de sesiones; reautenticación exigida en las rutas `A+R`; cookie `__Host-` con `Secure`, `HttpOnly` y `SameSite=Strict`; un `Host` no permitido da 400; `/docs` y `/openapi.json` dan 404. 4) Las cabeceras son exactamente las de THREAT_MODEL § 6 en cada modo (en Ingress, sin HSTS ni `Clear-Site-Data`), y la CSP no contiene `unsafe-inline` ni `unsafe-eval`, comprobado en todas las rutas; ninguna plantilla contiene `style=`, `x-html` ni `hx-on`. 4b) Toda ruta no segura sin token CSRF válido recibe 403. 4c) MQTT está desactivado por defecto; con él activo, solo se publican las claves activas, los estados sin `retain`, y no hay suscripciones salvo a `homeassistant/status`; los sensores de ahorro (`last_month_savings`, `savings_rate_12m`) están desactivados por defecto. 4d) Una copia de HA hecha en caliente se restaura con la base de datos íntegra. 5) Catálogos es/en con 0 cadenas sin traducir (`msgfmt --statistics`). 6) Los sensores aparecen por descubrimiento y su valor coincide con el resumen. 7) Resumen en < 1 s (12). 8) axe-core sin infracciones graves ni críticas en las pantallas principales (herramienta de desarrollo, no de runtime). 9) Ingresos y gastos (criterios movidos de la fase 4b, que los cubre a nivel de servicio): 9-5b) los textos centinela de descripciones, contrapartes, categorías y reglas no aparecen en MQTT (además de logs y `audit_log`, ya comprobados en la 4b); 9-5c) las categorías iniciales y las cadenas de la interfaz de ingresos y gastos pasan a los catálogos `.po` y `msgfmt --statistics` da 0 sin traducir; 9-6) la vista previa de importación de la interfaz muestra la categoría propuesta por fila, los totales por categoría (y divisa) y el recuento sin categoría; 9-8a) un `guest` recibe 403 en `/cashflow*`, `/categories*` y `/movements/{id}/category` (y `/movements/category`, `/movements/{id}/category/release`, `/movements/category/release`), también en fragmentos HTMX y `.json`; 9-8b) un `viewer` ve descripciones y contrapartes, pero recibe 403 en todos los `POST`; 9-8c) la aplicación en lote corre como tarea de fondo de APScheduler (una a la vez, con tiempo máximo) y la interfaz sondea su estado; 9-9a) test de plantilla: `/cashflow/projection` y su `.json` llevan siempre `SIMULATION_TEXT` en es y en en; 9-9b) `CashflowParamError` se traduce en 400 y el resto de códigos cerrados según el mapeo de 8.4 bis. |
| 6 | Endurecimiento, pruebas extremo a extremo, documentación | 1) Recorrido extremo a extremo (Playwright para Python) de la carga inicial (6.3), del ritual mensual y de la revisión mensual de gastos con la demo, en ambos modos y con los tres niveles. 2) Lista ASVS nivel 2 de THREAT_MODEL con cada requisito aplicable «cumple» o justificado. 3) Trivy sin vulnerabilidades altas ni críticas corregibles; SBOM publicado; imágenes firmadas. 4) Contenedor sin root, sistema de ficheros de solo lectura salvo `/data` y `/tmp` (tmpfs `noexec,nosuid`, 64 MiB), `cap_drop: ALL`, comprobado en un test de despliegue. 5) Copia y restauración de `/data` probadas: copia en caliente (HA o volumen) → instalación limpia → arranque con `integrity_check` correcto → cifras del resumen idénticas; una base de datos dañada impide el arranque con un error claro. 6) Documentación de usuario es/en completa. 7) Etiqueta 1.0. |
| 7 | Mejoras 0.1.0.dev2 (aprobadas por el mantenedor el 2026-12-22): detección de traspasos y cargos internos en la importación (6.6.3), pantalla «Posibles traspasos» (6.6.4) y página de instrumento (10.1) | 1) Migración 0008 (`movement_match`, 4.2): `upgrade` y `downgrade` sin errores sobre una base vacía y sobre la base de la demo; tras `upgrade`, las restricciones CHECK e índices únicos de 4.2 rechazan una fila `charge` aplicada con `second_id`, un `transfer` sin `second_id`, un descarte duplicado y dos `charge` aplicados con la misma operación. 2) `find_matches` (puro) reproduce **exactamente** el ejemplo de 6.6.7: propuestas (r1, m1) `transfer`, (m8, r7) `charge` `link` y (m9, r8) `charge` `ignore`; ambiguas r2 [m2, m3] y r9 [m10, m12]; nada para r3, r4, r5 y r6; descartar (r2, m3) convierte (r2, m2) en propuesta. Tests unitarios de cada condición de 6.6.1 por separado (importe distinto en 0,0001; 5 y 6 días; entrada un día antes que la salida; divisa distinta; cuenta archivada, con liquidación o sin caja; categoría manual `income`/`expense` frente a regla o `internal`; operación con la caja en otra cuenta). 3) Propiedades (hypothesis, ≥ 1 000 casos cada una, con libros generados): a) cada propuesta cumple su relación y cada elemento está en como mucho una propuesta; b) el resultado no depende del orden de entrada; c) aplicar y deshacer (`transfer`, `charge` `ignore` y `charge` `link`, sobre patas guardadas) deja `movement` igual columna a columna salvo `updated_at`; d) tras aplicar un `transfer` o un `charge` `link`, el valor del hogar al cierre de cualquier día fuera del intervalo entre las fechas de las dos patas no cambia y `ΔV = S + R + X` se cumple exacto en todos los meses; e) aplicar un `transfer` entre dos cuentas con `track_cashflow = 1` y con las dos patas en el mismo mes no cambia el `savings_m` de ese mes (y baja `income_m` y `expense_m` en \|a\|). 4) Importación (extracto inventado de 6.6.7 en `tests/`): la vista previa muestra las 3 propuestas y las 2 ambiguas; confirmar **sin** aceptar nada deja los movimientos guardados idénticos (comparación columna a columna); aceptar r1, r7 y r8 da exactamente el resultado de 6.6.7 (tipos, parejas, `cash_account_id`, filas `ignored`, 3 filas `applied`, `balance_check` y conciliación anticipada correctos); reimportar el fichero añade 0 movimientos (r7 y r8 por lápida); una fila clasificada por una regla explícita de `types` nunca recibe propuesta. 5) Revertir el lote restaura m1 (`contribution`, categoría, `category_source`, `category_rule_id` y `transfer_peer_id` originales) y m8 (`cash_account_id` NULL) y no deja filas en `movement_match`; revertir el lote que importó m1 mientras la correspondencia sigue aplicada da `E_BATCH_HAS_MATCHES` y, tras deshacerla en la pantalla, se revierte. Una modificación concurrente de una pata guardada entre la vista previa y la confirmación da `E_MATCH_STALE` sin escribir nada. 6) Límites: con más de `MATCH_LOOKUP_MAX` candidatos guardados, la vista previa no hace ninguna propuesta y muestra `W_MATCH_TRUNCATED`; la pantalla con una ventana > 731 días da 400 y con más de `SCAN_MAX` movimientos muestra `W_SCAN_TRUNCATED`; la pantalla con 10 000 movimientos en la ventana responde en < 2 s en el equipo de referencia. 7) Pantalla: con el libro de 6.6.7 importado sin aceptar nada, lista las mismas 3 propuestas y 2 ambiguas; descartar persiste (no reaparece al recargar) y «Volver a proponer» la devuelve; deshacer deja la pareja en Descartadas; cada acción deja una fila `match.*` en `audit_log`, y un test con valores centinela en importes, descripciones y contrapartes comprueba que no aparecen en `audit_log` ni en los logs. 8) Protección: borrar, desemparejar o cambiar importe, fecha, cuenta, tipo, divisa o `cash_account_id` de un movimiento de una correspondencia aplicada da `E_MOVEMENT_HAS_MATCH`; cambiar su descripción funciona. 9) Niveles: el test parametrizado de §9 incluye las rutas nuevas; `guest` recibe el 403 genérico en `GET /transfers/candidates` (página, fragmento HTMX) y en todos los `POST`; `viewer` ve las cuatro secciones sin botones y recibe 403 en los `POST`; todo `POST` sin token CSRF válido recibe 403; un `key` mal formado da 400. 10) Página de instrumento: el ejemplo de variación de precio de 8.4 (con y sin desdoblamiento, y `reference_too_old`) pasa como test con igualdad exacta a 2 decimales; `period_start` es la única definición de periodos (los gráficos la usan; test que compara los inicios); con posición, la plusvalía latente es Σ `unrealized_base` de las posiciones; un instrumento en seguimiento sin movimientos muestra la variación de precio y «Sin posición abierta» sin gráfico; sin precios, «sin datos» en los cuatro periodos; con divisa distinta de la base aparece la nota fija; con `E_FX_MISSING` aparece el error y la variación de precio sigue visible; YTD, 1 año y «desde el inicio» coinciden con `Calculator.summary` del ámbito instrumento. 11) Frontend: ninguna plantilla nueva contiene `style=`, `x-html` ni `hx-on`; la CSP no cambia; axe-core sin infracciones graves ni críticas en «Posibles traspasos», la vista previa con propuestas y la página de instrumento; catálogos es/en con 0 cadenas sin traducir. 12) Revisión del agente `seguridad` (incluidas las amenazas nuevas que añada a THREAT_MODEL: conversión masiva por error, propuestas falsas por coincidencia de importes, `original` como copia de datos en la exportación) y del agente `revisor`; entrada `0.1.0.dev2` en `CHANGELOG.md`. |
| 8a — 0.1.0.dev3 | Fase 8, primera entrega (diseño aprobado el 2026-12-22): informes de ingresos y gastos (5.11), previsión de ingresos y gastos con tres escenarios, detección de recurrentes y previsto frente a real (5.8), patrimonio por tipo, tasa de ahorro, fijos y variables y calendario (5.12); migración 0009 | 1) **Migración 0009**: `upgrade` y `downgrade` sin errores sobre una base vacía y sobre la de la demo; tras `upgrade`, cada fila anterior de `planned_expense` existe en `planned_item` con el mismo id, `name`, `amount`, `currency`, `first_due`, `recurrence`, `until`, `holder_id`, `category_id` y `active`, con `direction = 'expense'` y `amount_kind = 'fixed'`; la liquidez, los gastos previstos del horizonte, la cobertura del resumen y el valor del sensor `planned_expenses` son idénticos antes y después (demo); `downgrade` devuelve idénticas las filas de gasto originales; los CHECK rechazan `months` sin lista, lista con otra recurrencia, mínimo o máximo en una partida fija e importe ≤ 0, y los índices únicos de `planned_link` rechazan dos enlaces aplicados del mismo movimiento o de la misma ocurrencia. 2) **Ocurrencias**: los ejemplos de 5.8.1 (meses concretos, fin de mes y `until`) pasan; para las recurrencias que ya existían, las fechas coinciden con la implementación de la 0.1.0.dev2 (hypothesis, ≥ 1 000 casos). 3) **Escenarios**: el ejemplo de 5.8.2 (tabla de tres meses con la banda) pasa con igualdad exacta a 2 decimales; caso mínimo: con un ingreso mensual de 2 000,00 y un gasto de 800,00, P_k − P_{k−1} = +1 200,00, C_k − C_{k−1} = −800,00 y P_k − C_k = 2 000,00 × (k + 1); sin partidas de ingreso, P_k = C_k; con t = 2025-04-16, f_0 = 0,5; con menos de 3 meses de historial no hay escenario estimado y sale `W_FORECAST_SHORT_HISTORY`. 4) **No contar dos veces**: el ejemplo de 5.8.2 da ū_inc = 50,00 y ū_exp = 600,00 (sin la regla, 2 050,00 y 1 524,17); propiedades: activar una partida con categoría que cubre (recurrente no terminada antes de la ventana, o con ocurrencias en la ventana o el horizonte) nunca aumenta ū del lado de su categoría si esa categoría (con sus hijas) tiene valor neto ≥ 0 en la ventana; una partida puntual anterior a la ventana o una recurrente terminada antes de ella no cambia ū; enlazar un movimiento lo quita exactamente de la media; desactivar la partida lo devuelve; un enlace cuyo movimiento pasa a `internal` o a un traspaso aceptado deja de cubrir, no suma al real ni a la desviación media y su ocurrencia vuelve a `pending`/`overdue`; un movimiento `internal` anterior a todos los contados no cambia el primer mes con datos. 5) **Proyección de ahorro**: `s_est` del ejemplo = 525,00; sin partidas activas, `s_est` = el ahorro medio de la ventana de la 0.1.0.dev2 (propiedad) y la proyección de 5.10 da las mismas cifras que antes. 6) **Recurrentes**: `detect_recurring` reproduce exactamente la tabla de 5.8.3 (G1 a G8, con su orden, importes, rangos, recurrencias y `first_due`); el resultado no depende del orden de entrada (hypothesis); `GET /forecast/proposals` no escribe nada (recuento de `planned_item` y `forecast_dismissal` igual antes y después); aceptar crea una partida `detected` con la `counterparty_key` del grupo y el grupo deja de proponerse; aceptar sin `rule` da 400 y con una `rule` distinta de la actual del grupo, 409 `E_PROPOSAL_STALE` sin escribir nada; un grupo de una sola divisa distinta de la base se propone en esa divisa y la partida aceptada se enlaza con sus movimientos (5.8.4); un grupo de varias divisas se propone en base; descartar persiste al recargar y «Volver a proponer» lo devuelve; con más de `RECUR_SCAN_MAX` movimientos no hay propuestas y sale `W_RECUR_TRUNCATED`. 7) **Previsto frente a real**: el ejemplo de enlaces de 5.8.4 da exactamente sus propuestas y la ambigua, y descartar convierte la ambigua en propuesta; tests unitarios de cada condición 1–5 por separado (signo, divisa, cuenta, 7 y 8 días, 1 % en fijas, mínimo y máximo y 10 % en variables, categoría y clave de contraparte); propiedades: cada propuesta cumple la relación, cada ocurrencia y cada movimiento están en como mucho una propuesta, el resultado no depende del orden; con más de `MATCH_PAIR_BUDGET` pares o `LINK_SCAN_MAX` movimientos no hay propuestas y sale `W_LINK_TRUNCATED`; una ventana de 731 días contados con los dos extremos se acepta y una de 732 da 400 `E_LINK_RANGE`; cambiar `direction` de una partida con enlaces aplicados da 409 `E_ITEM_HAS_LINKS`; aplicar y deshacer no cambia ninguna columna de `movement`; borrar el movimiento o revertir su lote borra el enlace; la desviación media del ejemplo es 2,07 % y con ocurrencias en solo 2 meses dice «sin historial suficiente». 8) **Informes**: cada cifra del ejemplo de 5.11.2 pasa con igualdad exacta a 2 decimales (reparto del hogar, de H1, de H2, de T y del trimestre, porcentajes, comparativas `prev`, `prev_year` y `avg12` con sus casos «no calculable», serie de gasolina con MA3, total, media, máximo, mínimo y acumulado, los tres Sankey, el mapa de calor con sus clases y las contrapartes). 9) **Propiedades de los informes** (hypothesis, ≥ 1 000 casos con libros generados): en un periodo `month`, los totales del reparto son `income_m` y `expense_m` de 5.10; con todas las cuentas con titulares que suman 100 %, la suma por titulares da el hogar; Σ izquierda = Σ derecha en el Sankey; Σ fijos + variables = `expense_m`; Σ de grupos de patrimonio = valor del hogar en cada punto; ninguna transferencia de efectivo (emparejada o aceptada en 6.6), línea absorbida, operación con instrumento, `adjustment` ni movimiento `internal` cambia ninguna cifra de ningún informe, tampoco a través del primer mes con datos (MA3, `avg12` y tasas de 12 meses «no calculables» iguales); mover un movimiento entre dos categorías de gasto no cambia el total de gastos. 10) **Oráculo**: el generador de `demo/` escribe `demo/expected/reports.json` con una implementación de referencia propia (sin `app/core/calc`): por mes, valor por categoría de primer nivel y de segundo nivel, «sin categoría» por lado y valor por clave de contraparte; los informes de la demo coinciden al céntimo. 11) **Enlaces a movimientos**: para cada cifra del ejemplo de 5.11.2, la lista a la que lleva su enlace suma (con el peso de titular) exactamente la cifra; un test recorre todos los `href` de las respuestas de `/reports*` y `/forecast*` con valores centinela y comprueba que solo llevan ids, fechas, enumeraciones y claves de 64 hex (ningún nombre, texto ni importe). 12) **Exportación**: CSV y XLSX de cada informe; un nombre de categoría y una contraparte inventados que empiezan por `=`, `+`, `-`, `@`, tabulador, CR y LF salen con el prefijo `'`; los importes son números; el XLSX, leído con el lector propio de Caudal, da las mismas celdas que el CSV y no contiene ningún elemento de fórmula (`<f>`), macros ni relaciones externas; nombre de fichero fijo; cada descarga deja `report.export` sin importes ni nombres. 13) **Vistas de 5.12**: los ejemplos de patrimonio por tipo (`kind` y `asset_class`), tasa de ahorro (48,80 %, 47,60 %, 42,15 %; 12 meses 47,53 % y 48,07 %; «no calculable» en 2025-01), fijos y variables (103,99 y 810,00; 418,99 y 495,00) y calendario (2 100,00, 4 000,00 y la ocurrencia vencida) pasan con igualdad exacta. 14) **Niveles**: el test parametrizado de §9 incluye todas las rutas nuevas y las redirecciones; `guest` recibe el 403 genérico idéntico en todas las de `/reports*`, `/forecast*`, `/planned-expenses*` y `/liquidity` (páginas, fragmentos HTMX, `.json` y exportación); `viewer` lo ve todo sin botones y recibe 403 en todos los `POST`; todo `POST` sin token CSRF válido recibe 403; parámetros fuera de rango dan 400 (tipo de periodo, `ref` mal formado, `range` > 3 660 días, mapa de calor > 24 meses, serie > 120 meses, más de 50 cuentas, 20 titulares o 200 categorías, `cp` que no es de 64 hex, parámetros desconocidos). 15) **Rendimiento** (equipo de referencia, demo `--large`): reparto, comparativa, mapa de calor y contrapartes de un año en < 1 s; patrimonio por tipo `all` en < 1 s con la caché caliente; detección de recurrentes y pantalla de enlaces con 20 000 movimientos en < 2 s. 16) **Privacidad**: con valores centinela en descripciones, contrapartes, nombres de categorías y de partidas e importes, nada de eso aparece en logs, `audit_log` ni MQTT; ninguna tabla guarda texto de contraparte fuera de `movement`; las claves de contraparte cambian si cambia `secret.key` (test con dos claves). 17) **Frontend**: ninguna plantilla nueva contiene `style=`, `x-html` ni `hx-on`; el Sankey (SVG) y el mapa de calor no usan estilos en línea; la CSP no cambia; una categoría llamada `<script>alert(1)</script>` (inventada) se ve como texto en todas las pestañas, el Sankey, la exportación y el calendario; axe-core sin infracciones graves ni críticas en «Informes» (todas las pestañas) y «Previsión»; catálogos es/en con 0 cadenas sin traducir; la documentación de usuario 08 y 11 (es/en) describe informes y previsión. 18) Revisión del agente `seguridad` (incluidas las amenazas 13–16 de 14.1) y del agente `revisor`; entrada `0.1.0.dev3` en `CHANGELOG.md`. |
| 8b — 0.1.0.dev4 | Fase 8, segunda entrega (diseño aprobado el 2026-12-22): edición del fichero en la vista previa (6.7, 10.2); rejilla del borrador, operaciones con deshacer y rehacer en el navegador, revalidación aislada con diff por fila, lápidas de reimportación; migración 0010 | 1) **Migración 0010**: `upgrade` y `downgrade` sin errores sobre una base vacía y sobre la de la demo; tras `upgrade`, los lotes existentes tienen `grid_status = 'none'`, `grid_version = 0` y `edit_counts` NULL, y los movimientos `edited_row = 0`; un lote en vista previa creado antes de la migración se confirma igual que antes; los CHECK rechazan una fila `inserted` con `orig_cells`, una `file` sin `orig_cells`, `record_sha` sin `record_ord`, `edited_row = 1` sin `import_batch_id`, `grid_status` fuera de la lista y dos filas con la misma `position` en la hoja. 2) **Sin ediciones nada cambia**: para cada fichero y perfil de `demo/profiles/`, vista previa y confirmación dan los mismos movimientos (columna a columna, incluidos `dedupe_key` y `seq`), posiciones, precios y recuentos que la 0.1.0.dev3; la rejilla guardada reconstruye exactamente el `Workbook` del lector (cada `CellValue` de cada tipo, con los mismos dígitos del `Decimal` y sin pasar por `float`; propiedad con hypothesis sobre libros generados). 3) **Ejemplos de 6.7.8**: A (los tres diffs exactos, las listas de deshacer y rehacer, `can_commit`, `edit_counts`, `edited_row` en los movimientos de las filas 3, 4 y 6 y 3 lápidas), B (0 nuevos con la cuenta 7; errores con la cuenta 8), C (0 nuevos) y D (cada fila de la tabla) pasan como tests. 4) **Deshacer y operaciones** (hypothesis, ≥ 1 000 casos con rejillas y secuencias de operaciones generadas dentro de los límites): `apply_ops` es determinista; aplicar y después `undo` deja el texto de todas las celdas, las filas visibles, su orden, los `row_key` y los errores de la revalidación iguales que antes; `redo` tras `undo` da lo mismo que la primera aplicación; ningún `row_key` se reutiliza; las posiciones son únicas por hoja; una petición con una operación inválida en cualquier lugar no cambia nada. 5) **Pegar**: un texto separado por tabuladores de 1 000 filas × 8 columnas (inventado, con celdas entre comillas que contienen tabuladores, saltos de línea y comillas dobladas, y finales `\r\n`) pegado en filas añadidas al final se aplica en una sola petición y la rejilla tiene exactamente esas celdas; 2 001 líneas dan `E_GRID_LIMIT` (`paste`) sin aplicar nada; `parse_tsv` y `apply_ops` resisten 10 000 ejemplos de fuzzing sin excepciones no controladas. 6) **Límites** (cada uno en el valor exacto se acepta y con uno más se rechaza con su código, sin cambiar versión, rejilla ni `import_row`): 500/501 caracteres por celda escrita, 5 000/5 001 operaciones, 50 000/50 001 celdas, 2 000/2 001 filas creadas, columna 200/201, 50 000 filas de rejilla, cuerpo de 4 MiB (413); un fichero cuya rejilla supera 50 000 filas o 32 MiB da `W_GRID_UNAVAILABLE` y se importa como siempre; un texto con un carácter de control C0 o C1, un sustituto suelto o `U+2028` da `E_GRID_CELL_CHARS`; `\t` y `\n` se guardan como espacio; un `"+k"` sin fila creada y una fila eliminada dan `E_GRID_ROW_INVALID`. 7) **Reimportación** (hypothesis, ≥ 500 casos con extractos `cash` y ficheros `transactions` generados, con filas repetidas): para cualquier secuencia de ediciones que deje el lote sin errores, confirmar y reimportar el fichero original con el mismo perfil y la misma cuenta añade 0 movimientos; revertir el lote editado borra sus lápidas y la reimportación da los mismos estados por fila que la primera vista previa del original. 8) **Concurrencia y atomicidad**: dos clientes con la misma versión: el primero aplica (v + 1) y el segundo recibe 409 `E_GRID_STALE` sin escribir nada (y `import.grid_edit` `denied`); confirmar con un `grid_version` antiguo, o sin él en un lote editado, da 409; una segunda petición al mismo lote durante una revalidación da 409 `E_GRID_BUSY`; un hijo que muere por límite (test con límites bajos) da 422 `E_FILE_READER_KILLED` y la rejilla, `import_row`, el estado y la versión quedan idénticos; ninguna transacción de escritura está abierta mientras corre el hijo (test con una escritura concurrente que no espera). 9) **El fichero original no cambia ni se guarda**: tras la subida `/data/tmp` queda vacío (criterio 12 de la fase 3), ninguna tabla contiene los bytes del fichero, `file_sha256` no cambia con las ediciones y la confirmación sigue ligada a él; confirmar, descartar y caducar dejan 0 filas de `import_grid_row` del lote. 10) **Texto hostil**: celdas inventadas `=SUMA(A1:A3)`, `=HYPERLINK("x")`, `+1`, `@x`, `-x` y `<script>alert(1)</script>` se guardan y se muestran como texto (test de la plantilla y del componente en el navegador con Playwright: ningún elemento ni script nuevo en el DOM); en un campo de importe, `+1` se lee como el número 1 (signo explícito válido) y las demás dan `E_NUMBER`; ninguna se evalúa; `copy_guard` (Python) y su equivalente de `import_grid.js` dan el mismo resultado en una tabla de casos (`=`, `+`, `@`, tabulador, CR, LF, `-5`, `-,5`, `-x`, texto normal). 11) **Auditoría y privacidad**: con valores centinela en celdas, texto pegado y textos de buscar y reemplazar, nada de eso aparece en logs, `audit_log`, mensajes de excepción, cuerpos de error (también los 400 de validación), `edit_counts`, la exportación completa ni MQTT; cada petición aplicada deja una fila `import.grid_edit` con exactamente las claves de 6.7.6; la exportación completa no incluye `import_grid_row` y el borrado total la vacía. 12) **Decisiones de la vista previa**: una categoría manual, una pareja de traspaso aceptada y una decisión de 6.6.3 sobre una fila cuyo resultado cambia se descartan y se cuentan (`W_DECISION_DROPPED`); sobre filas que no cambian se conservan tras insertar y eliminar otras filas; los alias de cuenta e instrumento se conservan. 13) **Marca y recuentos**: `edited_row = 1` exactamente en los movimientos de filas insertadas o con registro cambiado (incluida una fila sin tocar cuyo valor llega por `fill_down` desde una fila editada) y en ningún otro; un cambio en una columna que el perfil no usa no marca ni deja lápida; la lista de movimientos muestra «editada» y el historial los recuentos de `edit_counts`; un lote `positions` editado se confirma sin lápidas. 14) **Sugerencia de perfil**: con 3 lotes confirmados del mismo perfil de los que 2 corrigieron `E_DATE:date`, una vista previa nueva con ese error muestra la sugerencia; con 1 de 3, no. 15) **Niveles y peticiones**: el test parametrizado de §9 incluye las rutas nuevas; `viewer` y `guest` reciben el 403 genérico idéntico en `GET /import/{id}/grid`, `grid.json` y `POST grid/edits`; todo `POST` sin token CSRF válido recibe 403; otro `Content-Type`, claves desconocidas o tipos erróneos dan 400 sin eco de valores; un lote de prueba de perfil, uno confirmado o uno de Portfolio Performance dan 409 `E_GRID_NOT_EDITABLE` y uno inexistente 404. 16) **Rendimiento** (equipo de referencia): petición completa (aplicar, revalidar y refrescar la vista previa) < 2 s con 1 000 filas y < 5 s con 10 000 filas (fichero derivado del modo `--large` del generador); una página de 200 filas de `grid.json` < 300 ms. 17) **Frontend**: ninguna plantilla nueva contiene `style=`, `x-html` ni `hx-on`; la CSP no cambia; axe-core sin infracciones graves ni críticas en la vista previa con la pestaña «Fichero» (con errores, celdas editadas y el panel de diff); recorrido extremo a extremo (Playwright) **solo con teclado**: ir al primer problema con F8, editar con Intro, aplicar con Ctrl+Intro, ver el diff anunciado, deshacer con Ctrl+Z y confirmar; recorrido con una ventana de 375 px: editar una celda con el campo inferior y eliminar una fila desde el menú «Fila»; catálogos es/en con 0 cadenas sin traducir; la documentación de usuario 04 (es/en) explica la pestaña, los límites, la reimportación y la sugerencia de perfil. 18) Revisión del agente `seguridad` (incluidas las amenazas 17–20 de 14.1) y del agente `revisor`; entrada `0.1.0.dev4` en `CHANGELOG.md`. |
| 8c — 0.1.0.dev6 | Fase 8, tercera entrega (diseño aprobado el 2026-12-22): bienes (inmuebles, vehículos y otros) con modelos de valoración e índices de vivienda descargables (5.13.1, 7.6), préstamos con cinco sistemas de amortización, revisiones de tipo, topes de ARM, amortizaciones anticipadas, carencias y novaciones (5.13.2–5.13.5), asociación préstamo ↔ bien y patrimonio neto (5.13.6), enlace de cuotas (5.13.7, 5.10), cuotas y vencimientos en la previsión (5.8.5), patrimonio por tipo (5.12), pantallas (10.3) y sensores (11); migración 0011 | 1) **Migración 0011**: `upgrade` y `downgrade` sin errores sobre una base vacía y sobre la de la demo; tras `upgrade`, el esquema de todas las tablas anteriores es idéntico (comparación del `sqlite_master` de esas tablas; salvo `movement` y `movement_match` si el bloque T va en la misma revisión, que se comprueban con T1 de 6.8.15), existe `expense.loan_interest` con traducción es/en y `depreciation_table` tiene las 13 filas de `es_vehicle_age`; los CHECK rechazan un bien `index` sin serie, un `age_table` sin `table_key`, un `us_arm` sin topes, un préstamo `fixed` con diferencial, una amortización anticipada sin importe o sin modo, una carencia sin periodos, un enlace `applied` sin reparto y un punto de índice con día ≠ 1, y los índices únicos rechazan dos enlaces aplicados del mismo movimiento o del mismo vencimiento; `downgrade` deja el resto de tablas idénticas. 2) **Valoración**: los ejemplos de 5.13.1 pasan con igualdad exacta (índice con y sin el punto de 2024-04-01 y con la tasación nueva; tabla de antigüedad 16 800,00, 14 100,00 y 12 446,81 —un coche de más de 4 años toma el 47 %—; tasa fija 17 000,00 y 14 450,00); propiedades (hypothesis, ≥ 1 000 casos): el valor es 0 antes de `acquired_on` y desde `sold_on`; con una valoración en d, V(d) es esa valoración en todos los modelos; con `none`, V = base; los puntos en revisión no se usan. 3) **Cuadros**: cada cifra de los ejemplos A–F de 5.13.5 (francés 554,60/250,00/304,60/99 695,40 y cuotas 2 y 3; alemán 666,67/416,67/99 583,33 y última 415,87 de capital; americano 250,00 y 100 250,00; primer periodo irregular 1 778,81; `reduce_payment` y `reduce_term` con sus seis o cinco cuotas; novación 1 161,73; carencia 2 562,81; ARM 13,20 % y 13,80 % con cuotas 1 729,74 y 1 731,02 e intereses 372,48; variantes de suelo, techo y tipo directo) coincide al céntimo, y los intereses de los tres `day_count` del ejemplo de 5.13.2. 4) **Propiedades del cuadro** (hypothesis, ≥ 1 000 casos con préstamos generados dentro de los límites): Σ capital + Σ amortizaciones anticipadas = P₀; el pendiente final es 0 y nunca negativo; cada I_k = q(B × r × f) recalculado de forma independiente; en el francés la cuota es constante entre recálculos salvo la primera (X₁) y la última; en el alemán el capital es constante entre recálculos salvo la última; en el americano el capital es 0 salvo la última; una revisión o un evento en la frontera j no cambia las cuotas ≤ j; `reduce_term` nunca aumenta N ni el total de intereses frente a no amortizar; `reduce_payment` no cambia N; D(d) no crece desde la firma; el resultado no depende del orden de las filas de revisiones y eventos. 5) **Tipos y límites**: fila `index` fuera de una frontera de revisión → `E_LOAN_RATE_DATE`; tipo resultante fuera de [−10, 100] → `E_LOAN_RATE_RANGE`; revisión pasada sin fila → `W_LOAN_REVIEW_MISSING` y tipo mantenido; las revisiones futuras usan el último tipo (nunca un índice previsto); `us_fixed` y `us_arm` con parámetros que no les corresponden → `E_LOAN_SYSTEM_PARAMS`; 600 cuotas se aceptan y 601 no; un caso de amortización negativa da `E_LOAN_NEGATIVE_AMORTIZATION`; un cuadro de 600 cuotas con 600 revisiones y 600 eventos se calcula en < 200 ms en el equipo de referencia. 6) **Asociación y patrimonio neto**: el ejemplo de 5.13.6 pasa exacto (146 100,00; reparto 162 000,00/18 000,00; LTV 67,41 %, 60,00 % y 106,38 % con `W_ASSET_DEBT_OVER_VALUE`; variante 70/30); propiedades: Σ deuda repartida = D exacto; PN(d) = V_hogar(d) + Σ V_a(d) − Σ D_l(d) en cada día; con titulares que suman 100 % en todo, Σ por titulares = hogar; dar de alta bienes y préstamos no cambia ninguna cifra de TWR, XIRR, `daily_account_value`, `daily_flow` ni el patrimonio financiero (comparación antes y después); vender con deuda da 409 `E_ASSET_HAS_DEBT` y con `unlink` desasocia. 7) **Enlaces**: el ejemplo de 5.13.7 da exactamente sus propuestas, la ambigua, el aviso `W_LOAN_PAYMENT_DIFFERS` y los repartos, y descartar convierte la ambigua en propuesta; tests unitarios de cada condición por separado (tipo, instrumento, cuenta, divisa, 7 y 8 días, 15 % de tolerancia, a ≥ capital, exclusividad con `planned_link` y `movement_match`, categoría manual de ingreso); propiedades: cada propuesta cumple la relación, cada vencimiento y cada movimiento están en como mucho una, el resultado no depende del orden; con más de `LOAN_LINK_SCAN_MAX` movimientos o `MATCH_PAIR_BUDGET` pares no hay propuestas y sale `W_LOAN_LINK_TRUNCATED`; ventana de 731 días aceptada y de 732 rechazada; aplicar y deshacer no cambia ninguna columna de `movement`; cambiar importe, divisa, cuenta o tipo de un movimiento enlazado da `E_MOVEMENT_HAS_LOAN_LINK` y cambiar su fecha o su descripción funciona; borrar o revertir el movimiento borra el enlace; una revisión registrada recalcula los repartos en la misma transacción y un cambio que deja un enlace sin cubrir da 409 `E_LOAN_LINK_CONFLICT` sin escribir nada; tras confirmar un extracto de la cuenta de cargo, el resultado muestra el número de propuestas de la ventana del lote. 8) **Ingresos y gastos**: el mes de marzo de 5.13.7 da un gasto de 254,74 en `expense.loan_interest`, S_flows −254,74 y X −305,36 (línea «Capital de préstamos»); la comisión de una amortización anticipada enlazada va a `expense.bank_fees`; propiedades: `ΔV = S + R + X` exacto en todos los meses con enlaces; con enlaces, el gasto de cada mes es el de sin enlaces menos exactamente la suma de las partes de capital; en informes, Sankey, mapa de calor, contrapartes y fijos/variables, un movimiento enlazado aporta solo intereses y comisión; la lista a la que lleva cada cifra suma, con «Importe que cuenta», exactamente la cifra. 9) **Previsión**: el ejemplo de 5.8.5 pasa exacto (1 663,80; 13 336,20; 9 445,40; 13 890,80); en la demo, la liquidez, los gastos previstos del horizonte, la cobertura y los sensores `liquidity` y `planned_expenses` son idénticos antes y después de la migración; propiedad: C_{H−1} = L − Σ E; un movimiento enlazado está cubierto en ū y no se propone como recurrente; `W_LOAN_PLANNED_DUPLICATE` aparece con una partida equivalente; `include_in_forecast = 0` quita las cuotas; el ejemplo del calendario de 5.12 da las mismas cifras más `totals.deposits`. 10) **Patrimonio por tipo**: el ejemplo de 5.12 con bienes y deudas pasa; propiedad: Σ grupos = PN en cada punto; sin bienes ni préstamos la respuesta es idéntica a la de la 0.1.0.dev5. 11) **Índices** (sin red en CI, con respuestas sintéticas **inventadas** con el formato de cada fuente): cada fuente se convierte en los puntos y fechas esperados; un test intercepta toda salida de red y comprueba que solo van a los tres hosts nuevos (además de los de 7) con la ruta y los parámetros constantes de 7.6, sin país, región, código de serie ni el texto de búsqueda; con las fuentes desactivadas (el estado tras instalar) o `prices_auto = false` no sale ninguna petición, ni en la tarea diaria ni con series activas; como mucho 4 peticiones por fuente y día y ninguna automática antes de `INDEX_REFRESH_DAYS`; respuestas manipuladas (valor ≤ 0, no numérico, fecha fuera de rango, JSON de más de 20 niveles, mayor que su tope, más lenta de 15 s, redirección a otro host) se rechazan sin escribir nada; un salto > 25 % queda en revisión y no cambia el valor de la vivienda hasta aceptarlo; un 401 o 403 desactiva la fuente; ninguna serie se usa sin confirmar; el CSV de índices importa un fichero válido, rechaza entero uno con un error y nunca sustituye un punto `manual`. 12) **Niveles y peticiones**: el test parametrizado de §9 incluye todas las rutas nuevas; `guest` recibe el 403 genérico idéntico en todas (páginas, fragmentos, `.json` y exportación); `viewer` lo ve todo sin botones y recibe 403 en todos los `POST` salvo las tres vistas previas de préstamos (§9), que le responden con los campos calculados; esas tres no cambian ninguna tabla (comparación de todas las tablas antes y después), dan los mismos 400 que su guardado con la misma entrada inválida y sus cifras coinciden con las del préstamo, la revisión o el evento una vez guardados; todo `POST` sin token CSRF válido recibe 403; parámetros fuera de rango o desconocidos dan 400 sin eco; `GET /loans/links` no lo captura `/loans/{id}`, ni `POST /loans/preview` lo captura `POST /loans/{id}`. 13) **Exportación del cuadro**: CSV y XLSX con las columnas del cuadro y los totales por año, que suman lo mismo que la pantalla; un nombre de préstamo inventado que empieza por `=`, `+`, `-`, `@`, tabulador, CR o LF sale con `'`; los importes son números; el XLSX no tiene fórmulas ni relaciones externas; `loan.schedule_export` sin importes ni nombres. 14) **MQTT**: los tres sensores nuevos están desactivados por defecto; activos, su valor coincide con el resumen y `mqtt_rounding` se aplica; `net_worth` conserva su valor (patrimonio financiero); no se publica nada por bien ni por préstamo. 15) **Privacidad**: con valores centinela en nombres de bienes, préstamos y series, textos de búsqueda e importes, nada aparece en logs, `audit_log`, mensajes de error ni MQTT (salvo los agregados activos); la exportación completa incluye las tablas nuevas (no `depreciation_table`) y el borrado total las vacía. 16) **Rendimiento** (equipo de referencia, demo `--large` más 50 préstamos y 200 bienes generados): patrimonio neto `all` en < 1 s; pantalla de enlaces con 20 000 movimientos en < 2 s; el resumen sigue en < 1 s. 17) **Frontend**: ninguna plantilla nueva contiene `style=`, `x-html` ni `hx-on`; la CSP no cambia; todo valor estimado lleva la etiqueta de texto «estimado»; un bien llamado `<script>alert(1)</script>` (inventado) se ve como texto en todas las pantallas, gráficos y exportaciones; axe-core sin infracciones graves ni críticas en «Patrimonio neto», «Bienes», ficha del bien, «Préstamos», ficha del préstamo (todas las pestañas), «Enlaces de cuotas» e «Índices»; catálogos es/en con 0 cadenas sin traducir; la documentación de usuario (es/en) explica bienes, modelos de valoración, índices, préstamos, revisiones, eventos, enlaces y patrimonio neto, con el aviso de que las estimaciones no son tasaciones. 18) Revisión del agente `seguridad` (incluidas las amenazas 21–26 de 14.1) y del agente `revisor`; entrada `0.1.0.dev6` en `CHANGELOG.md`. 19) Si el bloque T va en esta versión, se cumplen además T1–T15 de la fila 8c-T. 20) **Cargo en otra divisa** (6.6.1, 6.6.2, 6.6.5): una compra de 100,00 USD y un cargo en EUR dentro de la ventana dan una relación dudosa si el cargo tiene el mismo signo y difiere ≤ 2 % del importe convertido con el tipo del BCE de la fecha de la operación (2,00 % se acepta, 2,01 % no; un tipo de más de 7 días o ausente, sin relación); si alguno de los dos tiene un candidato exacto, la dudosa no aparece; nunca es propuesta ni entra en «Aceptar todas»: sale en `ambiguous` bajo su línea y hay que elegirla; aplicarla deja `amount`, `currency`, `fee` y `tax` de la operación iguales a los de la línea y los anteriores en `original.restated`; deshacer deja `movement` igual columna a columna (salvo `updated_at`); un traspaso de efectivo en divisas distintas sigue sin detectarse. 21) **Descarga de tipos de cambio** (7.5, sin red en CI): con un movimiento, un bien o un préstamo en una divisa que no tiene ningún instrumento ni cuenta, la tarea pide esa divisa; el histórico empieza 10 días antes de la fecha más antigua entre primer movimiento, adquisición y firma, nunca antes del 1999-01-04; el número de peticiones no supera el presupuesto de `ecb`. 22) **Instrumento nuevo al importar** (6, paso 5): se propone con la divisa de la fila (fichero inventado con una fila en USD en una cuenta EUR → instrumento propuesto en USD). 23) **Degradación sin tipo** (4.2, `fx_gaps.py`): con un tipo borrado a propósito en la demo, las cuentas que lo necesitan y las ligadas a ellas por caja o traspaso (cierre transitivo, test unitario con una cadena de tres cuentas) quedan fuera de las cifras y el resto coincide con el cálculo sin esas cuentas; `/`, `/accounts` y `/accounts/{id}` muestran el aviso con el código de la divisa; la página de instrumento muestra `fx_error`; los sensores MQTT de dinero publican `unknown`; el puente y la proyección devuelven `E_FX_MISSING`; la previsión y los informes de patrimonio responden con aviso; un recorrido de todas las rutas GET de §9 con ese tipo ausente no da ningún 500. |
| 8c-T — traspasos 1 a N | Bloque T (aprobado por el mantenedor el 2026-12-22): traspasos de valores de una salida a varias entradas y de varias salidas a una entrada, con valor declarado, búsqueda acotada con desempate por orden del fichero, propuestas normales y dudosas, reparto de coste FIFO por pesos con las fechas de adquisición originales, vista previa y pantalla «Posibles traspasos» (6.8). Sale con la 0.1.0.dev6 o antes, en su propia versión | Los criterios T1–T15 de 6.8.15 (migración, valor declarado, reparto de coste con los ejemplos T-A, T-B, T-C y T-E, rentabilidad, detección con el ejemplo de 6.8.14, presupuesto, ventana, vista previa, pantalla, revertir y proteger, datos ya importados, niveles, privacidad, frontend y revisiones de `seguridad` y `revisor`). |

## 14. Decisiones de la fase 0

**No queda ninguna decisión abierta.** El 2026-12-20 el mantenedor respondió expresamente a
1–7, 10, 19–21, 25, 31 y 32 e indicó que, en lo que no comentase, se siguieran las
recomendaciones; el resto se marca «aceptada la recomendación por defecto». Se conservan todas
para que los números no cambien; el detalle y el motivo están en `docs/DECISIONS.md`. Lo único
pendiente son **tareas** con fase asignada, no decisiones: la validación del esquema con formatos
reales (15), la evaluación de proveedores de fondos (7.3) y las verificaciones marcadas [V].

| # | Tema | Pregunta | Resolución | Aplica en |
| --- | --- | --- | --- | --- |
| 1 | Alcance de ingresos y gastos | ¿Solo patrimonio o también categorizar ingresos y gastos? | **Resuelta (2026-12-20)**: patrimonio y, además, en la 1.0, control de ingresos y gastos con categorías, reglas, estadísticas mensuales de ahorro y su relación con el patrimonio (5.10, fase 4b). Presupuestos: fuera de la 1.0 (24). | — |
| 2 | Valor liquidativo de fondos | ¿Qué proveedor por ISIN? | **Resuelta (2026-12-20)**: la obtención automática diaria debe ser posible para fondos, ETF, ETC y acciones; varios proveedores enchufables con resolución, prioridad y respaldo (7.2). La elección concreta de proveedores de fondos es una tarea de la fase 2 con el procedimiento de 7.3. Siguen disponibles el precio manual, el CSV, los perfiles de precios y el fichero de posiciones. | — |
| 3 | Fuente no oficial de ETF y acciones | ¿Se incluye el proveedor no oficial del borrador? | **Resuelta (2026-12-20)**: sí, desactivada por defecto, con aviso, «entiendo» y lista blanca de hosts (D-08). | — |
| 4 | Portfolio Performance | Subconjunto del XML, versión fijada, formato de referencias | **Resuelta (2026-12-20)**: importador **opcional**, trasladado a la fase 3; los criterios de cálculo no dependen de él (oráculo independiente del generador); la comparación con Portfolio Performance es una verificación opcional. Se mantiene: subconjunto y mapeo de 6.1, última versión estable al implementarlo, XML normal y con atributos `id`, sin binario ni cifrado. | — |
| 5 | Varias divisas | ¿Alcance de la 1.0? | **Resuelta (2026-12-20, aprobada)**: una divisa base con los tipos del BCE (o `amount_base` del fichero); la plusvalía de divisa no se separa. | — |
| 6 | Titularidad variable | ¿Cambia `share_pct` con el tiempo? | **Resuelta (2026-12-20, aprobada)**: fija en la 1.0. | — |
| 7 | Usuarios y niveles | ¿Todos ven todo? ¿Qué roles? ¿Segundo factor? | **Resuelta (2026-12-20)**: un hogar con datos compartidos; tres niveles `admin`, `viewer` y `guest` (solo portada) en ambos modos; en HA, con los usuarios de HA, los administradores iniciales en la opción `admins` y los demás niveles asignados desde Caudal (9.1, 25); **sin segundo factor** (D-02: no). | — |
| 8 | Operaciones societarias | Desdoblamientos y contrasplits | **Aceptada la recomendación por defecto (2026-12-20)**: añadir el tipo `split` (unidades × factor; coste y fechas intactos) en la fase 3; el resto, como `adjustment`. Portfolio Performance reescribe el histórico en los desdoblamientos, así que su importador no lo necesita. **En v1 los desdoblamientos se dan de alta a mano** (los perfiles no producen `split`); un perfil `schema: 2` con columnas de proporción queda pendiente de decisión del mantenedor. | Fase 3 |
| 9 | Traspasos n:m | Un fondo que pasa a dos o dos a uno | **Aceptada la recomendación por defecto (2026-12-20)**: 1:1 en la 1.0 (confirmado también por el mantenedor); los casos n:m se registran como varios pares si el fichero los desglosa. Revisar si los ficheros reales lo necesitan. | Fase 3 |
| 10 | MQTT en modo independiente | ¿Configurar un broker? | **Resuelta (2026-12-20, aprobada)**: MQTT solo en el add-on y desactivado por defecto (D-05). | — |
| 11 | Sensores | ¿Qué hay activo por defecto? | **Aceptada la recomendación por defecto (2026-12-20)**: MQTT desactivado por defecto (aprobado); al activarlo, solo los agregados del hogar. Los sensores por titular y los de ahorro (`last_month_savings`, `savings_rate_12m`), desactivados hasta activarlos uno a uno. | Fase 5 |
| 12 | Equipo de referencia | Para medir el rendimiento | **Aceptada la recomendación por defecto (2026-12-20)**: el de la sección 12; en aarch64 (tipo Raspberry Pi 4) se acepta hasta el doble de tiempo. | Fase 3 |
| 13 | Tolerancias | La de caja pasa de 1 unidad (borrador) a 0,01 | **Aceptada la recomendación por defecto (2026-12-20)**: 0,01 para la caja (la conciliación de la fase 4 es «al céntimo»), 0,001 para participaciones y 1,00 para el valor, solo informativo. | Fase 4 |
| 14 | FIFO fiscal | ¿FIFO por cuenta o por titular e ISIN entre entidades? | **Aceptada la recomendación por defecto (2026-12-20)**: por cuenta en la 1.0 (patrimonio, no fiscalidad). El FIFO fiscal entre cuentas, con la fiscalidad, después de la 1.0. | Fase 1 |
| 15 | Validación del esquema de perfiles con ficheros reales | `private/` no estaba disponible en la fase 0 | **Aceptado el procedimiento (2026-12-20); queda como tarea de la fase 3**: el mantenedor (o el agente `importacion` en local) comprueba cada formato real contra el esquema v1 e informa solo de «cabe» o «no cabe: falta la capacidad X», sin detalles del formato. Lo que falte se añade al esquema antes de cerrar la fase 3. | Fase 3 |
| 16 | Hora de la tarea diaria | Los valores liquidativos se publican con retraso | **Aceptada la recomendación por defecto (2026-12-20)**: 22:30 local, más la recarga de los 5 últimos días hábiles en cada ejecución. | Fase 2 |
| 17 | Retención | Auditoría y vistas previas | **Aceptada la recomendación por defecto (2026-12-20)**: 730 días para la auditoría y 24 h para las vistas previas sin confirmar. | Fase 5 |
| 18 | Planes de pensiones | Sin ISIN; precio | **Aceptada la recomendación por defecto (2026-12-20)**: identificar por `other_code` o por nombre con alias; precio manual o del fichero de posiciones. | Fase 3 |
| 19 | Perfil de precios | Los perfiles de demostración proponen `kind: prices`, que no está en v1 | **Resuelta (2026-12-20, aprobada)**: `kind: prices` entra en el esquema v1 (IMPORT_PROFILES § 16); el CSV de formato fijo se mantiene además como formato nativo. | — |
| 20 | Decisiones de seguridad D-01 a D-13 | THREAT_MODEL § 8.1 las deja abiertas con recomendación | **Resuelta (2026-12-20)**: D-01 sí (sin cifrado de la base de datos en la aplicación; cifrado de disco); D-02 **no** (sin TOTP; el agente `seguridad` documenta la desviación de ASVS); D-03 **no** (exportación con aviso previo, A+R y confirmación escrita en Ingress); D-04 sí (no root); D-06 TLS: sin certificados en el add-on y opcionales en modo independiente (9.2); D-09 sí (catálogo comunitario, 6.5); D-11: niveles de 9.1. D-05, D-07, D-08, D-10, D-12 y D-13 se aplican como estaban. | — |
| 21 | Restauración desde la exportación | La revisión pide definirla o sacarla de la 1.0 | **Resuelta (2026-12-20, aprobada)**: fuera de la 1.0; se restaura copiando `/data`. | — |
| 22 | Pepper de contraseñas | ASVS 2.4.5 lo pide en nivel 2; la clave vive en el mismo `/data` que la base de datos | **Aceptada la recomendación por defecto (2026-12-20)**: adoptarlo; `pepper.key` propio en `/data` (`0600`) y no rotable. Protege si se filtra solo la base de datos (p. ej. una copia suelta); no protege si se filtra todo `/data`. Si se pierde la clave, hay que restablecer todas las contraseñas (por CLI dentro del contenedor). Implementado en la fase 6: `python -m app.cli reset-password <usuario>` (`docs/OPERATIONS.md`). | Fase 5 |
| 23 | Decisiones de la revisión de la fase 0 | Cambios de modelo aplicados tras la revisión | **Aceptada la recomendación por defecto (2026-12-20)** (detalle en DECISIONS): transferencias de efectivo emparejadas y flujos por contrapartida; devoluciones como `fee`/`tax` positivos; bolsa de resultados R_a; `movement.cash_account_id`; saldo inicial como `adjustment` y `cash.opening_balance`; XML de Portfolio Performance de la demo producido por el generador al empezar la fase 3 (el importador pasó a la fase 3 como opcional; ver M-4). No cambian el objetivo del producto. | Fase 1 |
| 24 | Presupuestos por categoría | ¿Límites mensuales por categoría con seguimiento? | **Aceptada la recomendación por defecto (2026-12-20): fuera de la 1.0.** En la 1.0 bastan la comparativa con lo previsto (`planned_expense.category_id`) y con la media de 12 meses de cada categoría (5.10), que no exigen mantener cifras nuevas. Después de la 1.0, si el uso lo pide: tabla `budget (category_id, amount, valid_from, valid_to)` con importe mensual y la misma pantalla de ingresos y gastos mostrando gastado frente a presupuesto. | Fase 4b |
| 25 | Cómo saber quién es administrador en HA (9.1; THREAT_MODEL D-15) | Ingress no envía si un usuario es administrador de HA | **Resuelta (2026-12-20, decisión del mantenedor)**: administradores iniciales en la opción del add-on `admins` (nombres de usuario de HA ligados al id en el primer acceso); Caudal lista los usuarios de HA que han entrado alguna vez y un `admin` asigna el nivel de cada uno, incluido promover a `admin`; con la opción vacía nadie es `admin` y todos ven la portada con un aviso fijo. Descartados el token de reclamación y la consulta de la API de HA (`homeassistant_api` siempre `false`). | Fase 5 |
| 26 | Portada sin datos | ¿Qué ve un `guest`? | **Aceptada la recomendación por defecto (2026-12-20)**: la de 9.1 y THREAT_MODEL WEB-I4: nombre y versión de Caudal, nombre visible del usuario, idioma y un mensaje fijo; **sin** importes, porcentajes, nombres, recuentos, fechas de actividad ni estado de tareas. Decisión menor. Alternativa descartada: mostrar porcentajes o la fecha de la última importación, porque revelan información financiera o actividad. | Fase 5 |
| 27 | Movimientos internos sin pareja | Un cargo en la cuenta corriente para comprar un fondo de una cuenta sin caja aparece como gasto si nadie lo categoriza | **Aceptada la recomendación por defecto (2026-12-20)**: en la 1.0, categoría `internal` asignada a mano o con reglas (5.10), y el puente ΔV lo muestra en «otros». Lo preferible sigue siendo registrar la compra con `cash_account_id` o la cuenta de liquidación y marcar la línea del extracto como `ignore`. **Revisada (2026-12-22, decisión del mantenedor para la 0.1.0.dev2)**: se añade un **detector que solo propone** (6.6): traspasos entre cuentas propias clasificados solo por el signo y cargos de compras o ventas ya registradas (mismo importe exacto, misma divisa, ≤ 5 días). Cada propuesta exige que un administrador la acepte; las ambiguas no se proponen; lo aceptado se puede deshacer y lo descartado no reaparece (`movement_match`). Para el cargo de una compra sin caja se elige fijar `cash_account_id` y absorber la línea (`link`) en lugar de la categoría `internal`, porque elimina los dos flujos externos que se compensan. La categoría `internal` sigue disponible para lo que el detector no cubre. | Fase 4b; fase 7 |
| 28 | Tarjetas de crédito y deudas | Sin ellas, los gastos con tarjeta se ven solo como un cargo mensual sin detalle, o se cuentan dos veces | **Aceptada la recomendación por defecto (2026-12-20)**; ya está en 4.2 (`account.type`) y en el criterio 10 de la fase 4b. Tipo de cuenta **`credit_card`** (caja propia con saldo normalmente negativo, `track_cashflow = 1`, `counts_as_liquidity = 1`, sin aviso `negative_cash`): las compras con tarjeta son `withdrawal` categorizables y la liquidación mensual desde la cuenta corriente es una transferencia de efectivo emparejada, que no cuenta como gasto. Coste bajo (un valor más en la enumeración). Préstamos e hipotecas como pasivos, fuera de la 1.0. | Fase 1 (modelo) y 4b |
| 29 | Rentabilidad supuesta por defecto de la proyección | ¿Qué valor sale por defecto? | **Aceptada la recomendación por defecto (2026-12-20)**: 3,00 % anual nominal, editable, siempre junto a la serie con 0 %. Alternativa: 0 % por defecto (más prudente, pero la simulación pierde sentido). | Fase 4b |
| 30 | Licencia del catálogo comunitario | ¿Con qué licencia entran los perfiles comunitarios? | **Aceptada la recomendación por defecto (2026-12-20)**: misma licencia que el repositorio (AGPL-3.0), con DCO (`Signed-off-by`) en cada PR (THREAT_MODEL COM-R1), para no mezclar licencias. Los perfiles de formatos reales del mantenedor **no** entran en el repositorio (nada derivado de `private/`), aunque el catálogo acepte los de otros contribuidores. | Fase 3 |
| 31 | Modo independiente en la red local sin TLS (THREAT_MODEL D-14) | ¿Hace falta un modo HTTP para la LAN? | **Resuelta (2026-12-20, decisión del mantenedor)**: no hay modo HTTP en la LAN ni alternativa (9.2): `off` = solo loopback; para acceso en red, proxy inverso, `cert` o `self-signed`. | Fase 5 |
| 32 | Qué sale por la red con los proveedores | `CLAUDE.md` decía «solo se envía el ISIN o el ticker» | **Resuelta (2026-12-20, aprobada por el mantenedor)**: se envían el ISIN o el ticker, el identificador del instrumento en el proveedor y, si el proveedor lo exige, la clave de API del usuario; nada más (ni posiciones, ni importes, ni datos personales) (7.1). `CLAUDE.md` lo actualiza el orquestador. | Fase 2 |

### 14.1 Amenazas nuevas para THREAT_MODEL

(Las amenazas 21–26 son de la fase 8c, 0.1.0.dev6; el agente `seguridad` las incorpora a
THREAT_MODEL al revisar la especificación.) Los cambios del 2026-12-20 añaden superficie. El agente `seguridad` las ha incorporado a
`docs/THREAT_MODEL.md` en paralelo (ING-E1, ING-E3, ING-I1, WEB-E2, WEB-E3, WEB-I4, PRE-E2,
PRE-I2, PRE-I3, PRE-S1, PRE-T4, PRE-T5, PRE-D2, PER-T4, § 4.12 COM-*, § 4.13 INC-*, LCE-I4,
D-14 a D-19 y R-11 a R-17), y esta SPEC aplica sus medidas. Lista de comprobación cruzada; la
revisión final la hace el agente `revisor`:

1. **Niveles en Ingress** (ING-E1 revisada): un usuario de HA no administrador accede por la URL
   de Ingress; escalada de `guest` o `viewer` a datos o acciones (rutas HTML, fragmentos HTMX y
   `.json`); falsificación de `X-Remote-User-Id` (ya cubierta por ING-S1/S2); conflicto de
   nombres en la opción `admins`; opción `admins` vacía (instalación bloqueada con aviso);
   último administrador que se quita el nivel.
2. (Retirada: consulta de la API de HA, descartada por la decisión 25.)
3. (Retirada: token de reclamación, descartado por la decisión 25.)
4. **Portada de `guest`**: fuga de información por la portada, mensajes de error, títulos de
   página o tiempos de respuesta.
5. **Claves de API de proveedores**: almacenamiento en `/data/provider_keys.json`, fuga por logs,
   excepciones de `httpx`, URL con la clave en consulta, exportación, copias de HA; el proveedor
   pasa a conocer una identidad del usuario (la clave) además de su IP y sus ISIN.
6. **Resolución de identificadores**: candidatos devueltos por el proveedor (texto no confiable
   mostrado en pantalla); `provider_symbol` usado en la ruta de la petición; resolución
   equivocada que valora con el precio de otro instrumento (mitigada con `needs_review`).
7. **Más proveedores y respaldo**: más hosts en la lista blanca, más formatos de respuesta (CSV),
   cuotas y bloqueos; el usuario acepta condiciones de terceros.
8. **Catálogo comunitario** (REP-T1 revisada): PR con datos personales o con una muestra
   derivada de un extracto real; perfil malicioso que clasifica mal a propósito (mitigado con
   `unverified` y vista previa); `ref` del catálogo usado como ruta (traversal); envenenamiento
   del catálogo en una versión publicada.
9. **Reglas de categorización**: coste de evaluación (500 reglas, patrones ≤ 100), textos del usuario
   mostrados en pantalla, aplicación en lote masiva por error (vista previa y auditoría).
10. **TLS en modo independiente** (D-06 revisada): `CAUDAL_TLS=off` expuesto a la red por un
    mapeo de puertos incorrecto; `X-Forwarded-Proto` de un proxy no confiable; clave privada del
    certificado en `/data`; HSTS solo con `cert` y `self-signed`.
11. **Exportación completa** (D-03 = no; THREAT_MODEL LCE-I4) y **sin TOTP** (D-02 = no): riesgo residual y
    desviación ASVS documentados.
12. **Sensores de ahorro por MQTT**: visibles para todos los usuarios de HA, incluidos los
    `guest` de Caudal (aviso al activar).
13. **Informes y exportaciones de la fase 8a**: un `viewer` descarga en CSV/XLSX agregados,
    nombres de categorías y contrapartes que ya ve en pantalla (riesgo aceptado, auditado con
    `report.export`); inyección de fórmulas en la exportación y XLSX generado a mano (sin
    fórmulas ni relaciones externas); textos del usuario dibujados en SVG (Sankey) y en tablas.
14. **Claves de contraparte**: HMAC con `secret.key` para que los textos no viajen en URLs ni
    queden en `planned_item`; riesgo de diccionario si se filtra `secret.key` junto con las URLs
    (mismo `/data` que la base de datos, que ya contiene los textos).
15. **Coste de los cálculos nuevos**: detección de recurrentes, enlaces previsto ↔ real y
    filtro `cp` de la lista de movimientos, acotados por `RECUR_SCAN_MAX`, `LINK_SCAN_MAX`,
    `MATCH_PAIR_BUDGET`, ventanas máximas y número de filtros (lección del hallazgo alto de la
    0.1.0.dev2).
16. **Previsión aceptada por error**: aceptación en lote de enlaces o de propuestas (siempre
    explícita, deshacible y auditada; no cambia movimientos).
17. **Edición del fichero (fase 8b): texto hostil en la rejilla** (6.7.7): celdas escritas o
    pegadas con fórmulas, HTML, caracteres de control o bidireccionales; mitigado con texto que
    nunca se evalúa, `textContent`, la regla de caracteres de 6.7.2 y la protección al copiar.
18. **Coste y abuso de la revalidación**: peticiones grandes o muy seguidas, pegados enormes,
    rejillas al límite; mitigado con los límites de 6.7.2, el proceso hijo con sus límites, un
    cerrojo por lote, un solo lector por instalación y ninguna transacción abierta durante la
    revalidación (lección del hallazgo alto de la 0.1.0.dev2).
19. **Integridad de lo importado**: una edición que oculta o altera operaciones (un `viewer` no
    puede editar; un `admin` sí, a sabiendas); concurrencia entre pestañas (`E_GRID_STALE`);
    reimportación que duplica o que oculta filas por las lápidas (huella con la cuenta del lote,
    ligada al lote y borrada al revertir; marca `edited_row` y recuentos visibles en el
    historial).
20. **Datos del fichero en reposo**: la rejilla conserva cabeceras y metadatos (números de cuenta,
    nombres) hasta 24 h; borrado al confirmar, descartar o caducar, fuera de la exportación;
    páginas libres de SQLite (`secure_delete=ON` y `wal_checkpoint(TRUNCATE)`); auditoría y logs sin
    valores.
21. **Descarga de índices de vivienda (fase 8c)** (7.6): tres hosts nuevos en la lista blanca;
    respuestas JSON y CSV no confiables y grandes (el CSV de la FHFA); identificadores y nombres de
    serie mostrados en pantalla; revelación de la zona del bien (mitigada: se descarga la **tabla
    completa** y se filtra en local, así la petición no lleva país, región ni serie); proveedores
    desactivados por defecto, presupuesto de 1 petición por fuente y día, tamaño máximo por
    proveedor, puntos con variación > 25 % en revisión.
22. **Coste y robustez numérica de los cuadros** (5.13): plazos de hasta 600 cuotas, tipos de −10 %
    a 100 %, potencias decimales, bucles de «reducir plazo»; mitigado con límites de entrada, número
    máximo de cuotas, error `E_LOAN_NEGATIVE_AMORTIZATION`, iteraciones acotadas por el número de
    cuotas restantes y contexto decimal con trampas (5.1).
23. **Enlaces de cuotas** (5.13.7): enlace equivocado que convierte un gasto en capital (sale del
    gasto y baja la deuda aparente); mitigado con propuestas por unicidad mutua, aceptación
    explícita, deshacer, aviso `W_LOAN_PAYMENT_DIFFERS` y auditoría; coste acotado como 5.8.4
    (`LOAN_LINK_SCAN_MAX`, `MATCH_PAIR_BUDGET`, ventana ≤ 731 días).
24. **Datos de bienes y préstamos**: nombres de bienes (que pueden contener una dirección), importes
    de deuda y tasaciones son datos personales y financieros: nunca en logs, `audit_log` ni MQTT
    salvo los agregados de 11; `guest` no los ve; entran en la exportación completa y en el borrado
    total.
25. **Sensores nuevos** (11): deuda pendiente total, patrimonio neto total y días hasta la próxima
    revisión, visibles para todos los usuarios de HA y del broker (desactivados por defecto, aviso
    al activar, como el 12).
26. **Exportación del cuadro de amortización** (9): CSV/XLSX con nombres de préstamos; protección
    contra fórmulas común, auditada con `loan.schedule_export`.
27. **Búsqueda de subconjuntos en los traspasos 1 a N** (bloque T, 6.8.4): un fichero hostil o
    un libro grande con muchas patas de valores iguales o en potencias de dos puede disparar una
    búsqueda exponencial (el detector de pares de revisiones anteriores ya tuvo un coste
    cuadrático). Mitigado con `GROUP_MAX_LEGS`, `GROUP_CANDIDATES_MAX`, presupuestos de nodos por
    pata y por llamada (al superarlo no se propone nada), universo acotado por `MAX_PAIR_LOOKUP` y
    `SCAN_MAX`, sin recursión sin límite y con un test de casos adversos (T6).
28. **Agrupación equivocada que cambia el coste fiscal** (bloque T): un grupo mal aceptado traslada
    coste y antigüedad a los fondos que no son y oculta una plusvalía. Mitigado con propuestas
    normales solo en coincidencia exacta (o pares en la tolerancia aprobada), «dudosas» con
    confirmación explícita y fuera de «Aceptar todas», desempate solo por orden del fichero,
    unicidad mutua, pesos congelados, deshacer, protección de las patas y auditoría sin valores. El
    valor declarado (`transfer_value`) es un dato financiero: nunca en logs, `audit_log` ni MQTT.

## 15. Fase 8: versiones 0.1.0.dev4 y 0.1.0.dev6

> La 0.1.0.dev4 está detallada (6.7, 10.2, fila 8b de 13) e implementada. La 0.1.0.dev6 está
> **detallada** desde el 2026-12-22 (4.2, 5.8.5, 5.10, 5.12, 5.13, 7.6, 8.4 quater, 9, 10.3, 11,
> fila 8c de 13 y 14.1, amenazas 21–26), pendiente de la aprobación del mantenedor de esta
> especificación antes de empezarla. El bloque T (traspasos de valores de 1 a N, 6.8, fila 8c-T,
> amenazas 27 y 28) es autocontenido y puede salir antes en su propia versión. Ninguna de las dos
> añade conexiones con bancos.

### 15.1 Edición del fichero en la vista previa (0.1.0.dev4, migración 0010)

**Detallada en 6.7** (rejilla, identidad de fila, operaciones, límites, revalidación, diff,
deduplicación y reimportación, confirmación, auditoría, seguridad y ejemplos), **10.2**
(pestaña «Fichero»), **4.2** (`import_grid_row`, `import_edit_tombstone` y columnas nuevas),
**8.2** (interfaces), **9** (rutas) y la fila **8b** de 13. Decisiones cerradas el 2026-12-22
(motivos en DECISIONS):

1. Celdas en bruto: **opción (a)**, tabla del borrador `import_grid_row` con el estado neto de
   cada fila (celdas leídas y actuales), en lugar de la tabla de operaciones `import_cell_edit` del
   diseño; el fichero no se guarda ni se vuelve a abrir.
2. Deshacer y rehacer: **en el navegador**; el servidor devuelve en cada respuesta las operaciones
   inversas y de repetición, y solo recibe peticiones de edición.
3. Marca «fila editada»: columna `movement.edited_row` más `import_batch.edit_counts` (recuentos
   del lote, también para posiciones y precios).
4. Umbral de la sugerencia de ajustar el perfil: el mismo `código:campo` corregido en al menos 2
   de los 3 últimos lotes confirmados del mismo perfil.

Lo que sigue es el esbozo original, que se conserva como referencia del alcance aprobado.

**Qué resuelve.** Corregir un error de importación sin salir de Caudal ni tocar el fichero: la
vista previa tiene una pestaña «Fichero» con las filas tal como se leyeron, editables como una hoja
de cálculo sencilla; al aplicar los cambios, Caudal reinterpreta las filas con el perfil y dice qué
errores se han corregido, cuáles siguen y cuáles son nuevos.

**Alcance.**

- Se editan las **celdas como texto**, después de leer el fichero y antes de aplicar el perfil
  (fechas, importes y conceptos tal como vienen), así que la corrección pasa por las mismas reglas
  que una fila del fichero. Las filas de cabecera y las ignoradas se ven atenuadas y también se
  editan. Filas con error o aviso marcadas, con el texto del problema y la celda resaltada; filtro
  «Solo filas con problemas».
- Operaciones: editar celda (doble clic, Intro o F2; Escape cancela), copiar y pegar rangos como
  texto separado por tabuladores (desde una hoja de cálculo), insertar fila encima o debajo, añadir
  filas al final, eliminar filas seleccionadas con confirmación, deshacer y rehacer durante la
  sesión, buscar y reemplazar texto literal en una columna o en todas.
- Revalidación al pulsar «Aplicar cambios» (o tras unos segundos sin teclear): reinterpretación en
  el **mismo proceso aislado** que lee los ficheros; se recalculan duplicados, categorías,
  traspasos (6.6), conciliación anticipada y totales; resultado en tres grupos (corregidos, siguen,
  nuevos) con enlace a cada fila. Confirmar solo si no quedan errores bloqueantes.
- Las ediciones solo viven en el lote en borrador; descartar o caducar (24 h) las borra; revertir
  funciona igual. Al confirmar, los movimientos guardan que vienen de una fila editada y el
  historial dice cuántas filas se editaron (nunca sus valores). Si el mismo fallo se repite en
  varios lotes del mismo perfil, Caudal sugiere ajustar el perfil (umbral por decidir).

**Datos (0010, solo añade).** `import_cell_edit` (lote, hoja, orden de la operación, tipo
`set` | `insert_row` | `delete_row`, referencia estable de fila, columna, valor nuevo ≤ 500
caracteres), una versión de edición por lote (control de concurrencia: dos pestañas no se pisan,
409 `E_GRID_STALE`) y la marca de fila editada en `movement` o en el lote (por decidir).

**Rutas previstas.** `GET /import/{id}/grid` (páginas de filas) y `POST /import/{id}/grid/edits`
(lote de cambios con su versión; devuelve el diff de errores). Nivel A.

**Seguridad.** Es el riesgo nuevo más alto de la fase 8 (escritura libre en el flujo de
importación): 500 caracteres por celda, 5 000 cambios por petición, las mismas filas y columnas
máximas que la lectura (6), validación de cada operación en el servidor, coste acotado de la
revalidación, celdas pintadas con `textContent`, una fórmula escrita (`=SUMA(…)`) es texto y nunca
se evalúa (tampoco al exportar), auditoría con ids y recuentos.

**Decisiones que estaban abiertas** (cerradas arriba).

1. **Dónde viven las celdas en bruto del borrador.** Hoy el fichero no se guarda y `import_row`
   solo tiene valores normalizados (4.2), así que no hay nada que editar. Opciones: (a) guardar las
   celdas leídas en una tabla del borrador (`import_raw_row`, JSON por fila, borrada al confirmar,
   descartar o caducar), y que el proceso aislado reinterprete esa rejilla en lugar del fichero; o
   (b) conservar el fichero en `/data/tmp` hasta que termine el lote y volver a leerlo en cada
   revalidación. **Recomendación: (a)**, porque no vuelve a abrir un fichero hostil, permite
   paginar y comparar, y los valores ya están en la base de datos 24 h en `import_row`; obliga a
   cambiar el criterio 12 de la fase 3 («/data/tmp vacío») solo en que el lector entrega la
   rejilla.
2. Deshacer y rehacer: solo en el navegador (con la lista de operaciones) o también en el
   servidor (operaciones inversas). Recomendación: en el navegador; el servidor solo recibe lotes.
3. Formato de la marca «fila editada» en los movimientos confirmados.
4. Umbral de la sugerencia de ajustar el perfil.

### 15.2 Bienes y préstamos (0.1.0.dev6, migración 0011)

**Detallada en 5.13** (valoración de bienes, cuadro de amortización, revisiones, eventos, ejemplos a
mano, asociación con bienes, enlace de cuotas y patrimonio neto), **4.2** (tablas de la 0011),
**5.8.5** (cuotas y vencimientos como fuentes de la previsión), **5.10** (cuotas enlazadas en
ingresos y gastos), **5.12** (patrimonio por tipo), **7.6** (descarga de índices de vivienda),
**8.4 quater** (interfaces), **9** (rutas), **10.3** (pantallas), **11** (sensores), la fila **8c**
de 13 y **14.1** (amenazas 21–26). Decisiones cerradas el 2026-12-22 (motivos en DECISIONS):

1. Pago del capital y motor de bolsas: **opción (b)**. Los bienes y los préstamos quedan **fuera del
   motor** (`Ledger`, `Calculator`, `daily_account_value`, `daily_flow`, TWR y XIRR no cambian). El
   patrimonio neto se calcula aparte: PN(d) = V_hogar(d) + Σ bienes(d) − Σ deudas(d) (5.13.6). El
   cargo de una cuota sigue siendo un `withdrawal`; al enlazarlo con su cuota (5.13.7), los
   intereses cuentan como gasto (`expense.loan_interest`) y el capital pasa a X en 5.10
   (`ΔV = S + R + X` sigue exacto sin tocar el motor).
2. Carencia y novación: **eventos** (`loan_event`), no periodos de tipo. `loan_rate_period` solo
   guarda tipos (índice tecleado o tipo directo).
3. Cuadro del banco: **fuera de la 0.1.0.dev6** (abierto). Necesita un `kind` nuevo en
   IMPORT_PROFILES y una pantalla de comparación; el cuadro calculado se verifica con los ejemplos
   a mano y se exporta a CSV/XLSX para compararlo fuera.
4. Aviso de revisión: **un único sensor agregado** (`days_to_rate_review`, el mínimo entre
   préstamos), desactivado por defecto; por préstamo, solo en la interfaz (un sensor por préstamo
   publicaría su existencia y su nombre en MQTT).

Lo que sigue es el esbozo original, que se conserva como referencia del alcance aprobado.

**Qué resuelve.** Patrimonio neto real: bienes (vivienda, local, garaje, terreno, coche, moto,
embarcación u otro) por su valor estimado, menos los préstamos por su capital pendiente, con
revalorización o depreciación, cuadro de amortización y revisiones de tipo. Todo se da de alta a
mano; no hay conexión con el banco.

**Decisiones del mantenedor ya tomadas** (diseño aprobado): bienes fuera de la rentabilidad de la
cartera (TWR y XIRR) pero dentro del patrimonio; los intereses de los préstamos son gasto en una
categoría propia y el capital no; los índices de referencia (Euríbor, SOFR) se teclean en cada
revisión, sin descargarlos; modelos de valoración por defecto: índice oficial para viviendas,
tabla de antigüedad de Hacienda para vehículos y tasa fija para el resto; descarga de las series
de vivienda activable por fuente y desactivada por defecto.

**Datos (0011, solo añade).** `asset` (bien: clase `real_estate` | `vehicle` | `other`, subtipo,
fecha y precio de adquisición, divisa, modelo de valoración y sus parámetros), titulares de bienes
y préstamos con la misma regla de porcentajes que `account_holder`, `asset_valuation` (valor con
fecha y origen: tasación, compraventa o estimación propia), `value_index` (puntos de serie: fuente,
serie, fecha, valor; descargados o tecleados), `depreciation_table` (porcentajes por años de uso,
con norma y año de vigencia), `loan` (capital, firma, primera cuota, plazo, periodicidad mensual,
trimestral, semestral o anual, sistema, base de cálculo, divisa, cuenta de cargo, finalidad),
`loan_asset` (préstamo ↔ bien con el porcentaje de deuda de cada bien; por defecto, en proporción
al valor), `loan_rate_period` (tipo fijo, o índice + diferencial, desde una fecha, con topes de
ARM), `loan_event` (amortización anticipada, carencia, novación) y `loan_payment_link` (cuota del
cuadro ↔ movimiento, con el reparto capital/intereses). El cuadro de amortización no se guarda: se
calcula al vuelo y se cachea como el valor diario.

**Modelos de valoración** (el valor estimado se muestra siempre como «estimado», con la fuente y la
fecha del último dato; una valoración nueva manda y reinicia el modelo desde su fecha):

| Modelo | Fórmula | Por defecto en |
| --- | --- | --- |
| Índice oficial | V = última valoración × índice(d) / índice(fecha de la valoración), con el último punto ≤ d de la serie | Inmuebles |
| Tabla de antigüedad | V = precio de referencia × porcentaje según los años de uso | Vehículos |
| Tasa anual fija | V = valoración × (1 + t)^(días / 365), con −100 % < t ≤ +100 % | Otros |
| Sin modelo | Se mantiene la última valoración | — |

La ficha del bien muestra la tasa anual media de los últimos 5 y 10 años de la serie elegida como
dato histórico, no como previsión.

**Fuentes de índices de vivienda** (solo series públicas; a cada fuente se envía únicamente el
identificador de la serie; cada una desactivable en Ajustes → Proveedores, desactivadas por
defecto; dominios en la lista blanca en código; URL y formatos **[V] a verificar al implementar**):

| Fuente | Serie | Ámbito | Frecuencia | Acceso |
| --- | --- | --- | --- | --- |
| INE, Índice de Precios de Vivienda | Tabla 80270 (trimestral, por comunidad autónoma) | España y comunidades autónomas | Trimestral | API JSON de `servicios.ine.es`, sin clave |
| Eurostat, House price index | `prc_hpi_q` (2015 = 100) | Países de la UE | Trimestral | API de difusión de Eurostat, sin clave |
| FHFA House Price Index | Master HPI (compra; por estado y área metropolitana) | Estados Unidos | Mensual y trimestral | Fichero CSV público, sin clave |

Sin descarga, el índice se teclea o se importa con un perfil de precios (`kind: prices`).

**Tabla de antigüedad de vehículos** (España): Orden HAC/1501/2025 (BOE de 23 de diciembre de
2025), anexo IV, que se publica cada año; va incluida en Caudal como dato (`depreciation_table`),
sin descarga. Porcentajes por años de uso **[V] a verificar contra el BOE al implementar**: hasta 1
año 100 %; más de 1 84 %; más de 2 67 %; más de 3 56 %; más de 4 47 %; más de 5 39 %; más de 6
34 %; más de 7 28 %; más de 8 24 %; más de 9 19 %; más de 10 17 %; más de 11 13 %; más de 12
10 %. El precio de referencia de cada modelo lo teclea el usuario (desde la orden o la factura),
porque las tablas por modelo se publican en PDF y no tienen API.

**Préstamos.** Cinco sistemas, elegidos por préstamo:

| Sistema | Cuota |
| --- | --- |
| Francés | Constante mientras no cambie el tipo: cuota = P × i / (1 − (1 + i)^(−n)), con P el capital pendiente, i el tipo por periodo y n los periodos restantes |
| Alemán | Capital constante P_0 / n más el interés del periodo (cuota decreciente) |
| Americano | Solo intereses; el capital entero en la última cuota |
| EE. UU. tipo fijo (15 o 30 años) | Francés mensual con i = tipo anual / 12 (por defecto 30/360) |
| EE. UU. ARM (p. ej. 5/1, 7/1) | Tipo fijo en el tramo inicial; después, índice + margen con tope de la primera revisión, tope por revisión, tope total sobre el tipo inicial y suelo opcional |

Tipo fijo, variable (índice tecleado + diferencial en cada revisión) o mixto. Bases de cálculo
30/360 (por defecto), Real/365 y Real/360. Cuota redondeada a céntimos con el ajuste del redondeo
en la última. Límites: plazo ≤ 50 años; tipo de −10 % a 100 %. Una revisión recalcula la cuota y
el cuadro desde su fecha con el capital pendiente y los plazos restantes. Amortización anticipada
con fecha, importe y comisión opcional, reduciendo cuota o plazo. Carencia (solo intereses durante
unos periodos) y novación (cambio de plazo). Aviso opcional N días antes de una revisión.

Ejemplos a mano que serán tests (100 000,00 a 20 años, 3 % nominal anual, mensual, i = 0,25 %):

| Sistema | Primera cuota | Intereses | Capital | Pendiente tras la 1.ª |
| --- | --- | --- | --- | --- |
| Francés | 554,60 | 250,00 | 304,60 | 99 695,40 |
| Alemán | 666,67 | 250,00 | 416,67 | 99 583,33 |
| Americano | 250,00 | 250,00 | 0,00 | 100 000,00 |

**Asociación préstamo ↔ bien.** Un préstamo puede tener cero, uno o varios bienes (hipoteca de
vivienda y garaje; préstamo de coche; préstamo personal sin bien) y un bien varios préstamos
(hipoteca y reforma). La deuda de un préstamo con varios bienes se reparte por el porcentaje
indicado. Por bien: valor estimado, deuda asociada pendiente, patrimonio neto en él y LTV (deuda /
valor), con aviso si la deuda supera el valor. Vender un bien no cancela su préstamo: Caudal pide
registrar la cancelación o dejarlo sin bien.

**Enlace de cuotas.** Al importar el extracto de la cuenta de cargo, el cargo se propone para
enlazar con la cuota prevista del cuadro con el mismo mecanismo de 5.8.4 (importe y fecha, unicidad
mutua, coste acotado, siempre a confirmar). Al enlazar, la cuota se divide: el capital no es gasto
y los intereses son gasto en la categoría nueva `expense.loan_interest` (clave de sistema). Si el
cargo real difiere del previsto, Caudal avisa y propone registrar la revisión.

**Integración con la 0.1.0.dev3.** Las cuotas futuras entran en la previsión como fuente `loan`
(gasto por la cuota completa, porque sale de la caja) y los vencimientos de depósitos como fuente
`deposit` (ingreso por el valor estimado al vencimiento), sin filas en `planned_item` (5.8.1); los
depósitos dejan de sumarse a la liquidez L para no contarse dos veces. Los movimientos enlazados a
cuotas no se suman otra vez en la estimación (5.8.2). En los informes (5.11) solo cuentan
los intereses de una cuota enlazada. «Patrimonio por tipo» (5.12) añade los grupos de bienes y la
serie negativa de deudas. Sensores MQTT opcionales y desactivados por defecto: deuda pendiente
total y días hasta la próxima revisión (agregados, como MQT-I1).

**Rutas y pantallas previstas.** Menú «Patrimonio» nuevo con «Bienes» y «Préstamos»; ficha de
préstamo con cuadro, revisiones, eventos y cuotas enlazadas; resumen con patrimonio neto = activos −
deudas. Rutas `/assets` (el diseño las llamaba `/properties`; los bienes ya no son solo inmuebles),
`/loans`, `/loans/{id}/schedule.json` y las altas de valoraciones, índices, revisiones y eventos
(lectura V, escritura A).

**Decisiones que estaban abiertas** (cerradas arriba).

1. **Cómo entra el pago del capital en el motor de bolsas** (5.2): hoy el cargo de la cuota es un
   `withdrawal` (flujo externo del hogar). Con el préstamo en el patrimonio, el capital debe ser
   interno (caja → deuda) para que el patrimonio neto no baje con cada cuota y la identidad ΔV =
   S + R + X siga cumpliéndose. Opciones: (a) el préstamo como bolsa propia de valor negativo
   fuera del ámbito de TWR del hogar; (b) el préstamo fuera del motor, con el patrimonio neto
   calculado aparte (valor del hogar + bienes − deudas) y la parte de capital de la cuota tratada
   como X en 5.10. Recomendación provisional: (b), por no tocar TWR, XIRR ni la caché.
2. Si la carencia y la novación son eventos o periodos de `loan_rate_period`.
3. Formato de importación del cuadro del banco (perfil `kind` nuevo o `prices` reutilizado) para
   comparar con el calculado.
4. Si el aviso de revisión es un sensor por préstamo o un único agregado.

## 16. Versión 1.1.0

Cada etapa añade aquí su especificación antes de programarse.

### 16.1 Etapa 1: puesta a punto

**Objetivo:** dejar el código más limpio y rápido sin que cambie una sola cifra ni una sola pantalla.

#### 16.1.1 Foto de las cifras

Antes de tocar nada se guarda lo que calcula la 1.0.2 con datos inventados.

- Datos: el hogar de demostración actual y uno nuevo de 10 años (`demo/large.py`, semilla fija), con unos 40.000 movimientos, 12 cuentas en dos divisas, 30 instrumentos, 2 titulares, traspasos 1 a N, depósitos, un préstamo y dos bienes.
- Fecha de hoy fija y precios inventados fijos.
- Cifras: resumen; saldo, valor, coste y plusvalía de cada cuenta e instrumento; TWR y XIRR por periodo; lotes; ingresos, gastos y ahorro de cada mes; los nueve informes; previsión y propuestas; préstamos; patrimonio neto; intereses y retenciones; conciliación.
- Formato: JSON ordenado, con los números como texto y todos sus decimales, en `tests/golden/`. El del hogar grande guarda la huella de cada apartado y sus totales, para no subir un fichero enorme.
- Prueba: `tests/golden/test_figures.py`. El hogar pequeño va en la batería normal; el grande se marca `slow`. Un guion aparte vuelve a crear la foto, y solo se usa cuando una etapa declara un cambio de cifra.

#### 16.1.2 Mediciones

Con el hogar de 10 años se mide cada pantalla y cada JSON del menú: tiempo en frío, tiempo en caliente, número de consultas y tamaño. Las mide `scripts/measure_screens.py`; la tabla no se versiona.

**Se considera lenta** la pantalla que en caliente tarda más de 1 s, o en frío más de 3 s, en la máquina de trabajo, o que hace un número de consultas que crece con las filas. Solo se acelera lo que cae en esa definición. Los tiempos se comparan antes y después en la misma máquina.

#### 16.1.3 Bibliotecas

- SQLAlchemy de 2.0.59 a 2.1.10 y httpx de 0.28 a 0.29, en commits separados. Es la actualización que propone Dependabot.
- Leer antes las notas oficiales de los dos cambios de versión.
- Hay 39 avisos de tipos en 12 ficheros ya vistos en un intento anterior. Se corrigen los tipos; no se callan con `ignore` salvo que el error sea de la biblioteca, y entonces con el motivo escrito.
- Comprobar lo que depende de detalles internos: contadores de escritura y sesiones de `app/db/engine.py`, los tipos de `app/db/types.py`, y los límites, dominios permitidos y tiempos de espera de `app/prices/http.py`.
- Python sigue en 3.12.

#### 16.1.4 Limpieza

Se busca y corrige, por este orden: código sin uso, bloques repetidos y ficheros que mezclan varias tareas.

- Punto de partida medido: tres importaciones sin uso de `CursorResult` (`app/auth/sessions.py`, `app/imports/pp/importer.py`, `app/imports/service.py`) y dos bloques repetidos de ocho líneas o más. La lista de 807 posibles de menor confianza es casi toda falsa: rutas, campos y plantillas que se usan por nombre.
- Antes de borrar algo: buscar su nombre en `app`, `tests`, `demo`, `scripts`, `docker` y plantillas.
- Un fichero grande se divide solo si contiene partes con tareas distintas que se puedan nombrar. El tamaño por sí solo no basta. El módulo antiguo sigue ofreciendo los nombres que usan otros.
- No se cambia el motor (`app/core/calc/engine.py`) ni la lógica de importación, salvo que una medición lo pida y con la foto idéntica.
- Un movimiento de código va en un commit sin ningún otro cambio.

#### Criterios

| Nº | Criterio |
| --- | --- |
| 1.a | La foto de los dos hogares es idéntica carácter a carácter antes y después |
| 1.b | Todas las pruebas que existían siguen, sin aflojar ninguna, y pasan |
| 1.c | `mypy`, `ruff` y `bandit` limpios con las bibliotecas nuevas |
| 1.d | Ninguna pantalla empeora más de un 10 %, y las que eran lentas dejan de serlo o se explica por qué no |
| 1.e | La huella de duplicados de la importación no cambia: una prueba compara huellas guardadas |
| 1.f | Las direcciones y respuestas JSON son las mismas |

### 16.2 Etapa 2: movimientos y categorías

**Objetivo:** clasificar más rápido y con menos errores, y saber qué hay detrás de cada cifra.

#### 16.2.1 Migración 0023

| Cambio | Detalle |
| --- | --- |
| `movement.note` | Texto, vacío o de 1 a 500 caracteres |
| `movement.extraordinary` | Texto: vacío (sin decidir), `yes` (apartado) o `no` (el usuario dijo que no lo es) |
| `counterparty_group` | `id`, `name` (1 a 120), `created_at`, `parent_id` (grupo que lo contiene, o vacío) |
| `counterparty_group_key` | `text_key` (64 hexadecimales, única), `group_id` (se borra con el grupo) |
| `counterparty_dismissal` | `key_a`, `key_b` (pareja única, `key_a < key_b`), `created_at` |
| Categorías de fábrica | Ver abajo |

Las columnas se añaden sin reconstruir la tabla, como en migraciones anteriores. La vuelta atrás borra lo añadido; las categorías adoptadas, las renombradas y las que estén en uso pierden su clave y siguen como propias.

**Categorías nuevas**, al final de la lista para no mover el orden actual:

| Principal | Clave | Subcategorías |
| --- | --- | --- |
| `expense.taxes`, que pasa a mostrarse «Impuestos y tasas» | `expense.taxes.taxes`, `expense.taxes.admin_fees` | Impuestos; Tasas administrativas |
| `expense.insurance`, «Seguros» | `expense.insurance.home`, `.vehicle`, `.health`, `.life`, `.other` | Hogar; Vehículo; Salud; Vida; Otros |

Reglas de la migración en instalaciones que ya existen:

1. Una subcategoría propia bajo la misma principal, activa o archivada, con el mismo nombre (sin distinguir tildes ni mayúsculas, en español o en inglés) **se adopta**: recibe la clave y conserva su nombre, estado, movimientos y reglas.
2. Una principal con nombre puesto por el usuario conserva ese nombre.
3. Si hay otra principal propia llamada «Impuestos y tasas», la de fábrica conserva su nombre anterior, escrito como nombre propio, para que no haya dos iguales.
4. Si la principal está archivada, sus subcategorías nuevas nacen archivadas.
5. No se mueve ningún movimiento, regla ni partida.
6. `expense.taxes` sigue siendo la que Caudal reconoce para las retenciones, y no se puede archivar.

#### 16.2.2 Principal con subcategorías

Una categoría principal con alguna subcategoría **activa** no se puede asignar. Sin subcategorías, o con todas archivadas, se asigna como hoy.

| Lugar | Comportamiento |
| --- | --- |
| Asignar uno, varios, aceptar sugerencia, cambiar en la vista previa de importación, alta de regla o partida | Se rechaza con `E_CATEGORY_NEEDS_CHILD`: «Elige una subcategoría de esta categoría» |
| Regla que ya apunta a una principal así | No se borra ni desactiva. Se marca «Falta la subcategoría». Lo que encaje **queda pendiente** y no pasa a la regla siguiente |
| Aplicar reglas en bloque | Un movimiento cuya regla ganadora está marcada se deja como está |
| Sugerencias | Nunca proponen una principal así; el modelo no aprende de ella |
| Retención en Intereses | Se elige la subcategoría; viene puesta «Impuestos» si está activa |
| Partida prevista antigua | Sigue funcionando; al editarla hay que elegir subcategoría |
| Filtros e informes | La principal suma todo, como hoy, incluidos los asignados directamente a ella |
| Movimientos ya clasificados | No cambian. Salen en «Por reasignar» |

**Por reasignar** (`GET /categories/reassign`): por cada principal afectada, sus movimientos paginados y filtrables, con selección de la página y asignación en bloque; debajo, sus reglas y partidas. En Categorías, un aviso con los números y el enlace mientras quede algo.

**Primera subcategoría.** Al crear, restaurar o mover dentro la primera subcategoría activa de una principal con movimientos, reglas o partidas, se pregunta qué hacer con ellos: pasarlos a la nueva, pasarlos a «Otros» (se crea) o decidirlo después. Todo ocurre en una sola operación. En cada principal con subcategorías y sin «Otros», un botón la crea.

#### 16.2.3 Las cuatro mejoras de Movimientos

1. **Acceso siempre visible.** La tarjeta sigue en Movimientos mientras haya pendientes, aunque no haya sugerencias, con su número y el enlace. Sin pendientes, una línea lo dice.
2. **«Pendientes de categoría»** sustituye a «Movimientos pendientes» en botón, título, enlaces y manual. En inglés, «Uncategorised movements». El botón lleva el número. La dirección no cambia.
3. **Seleccionar la página.** Una casilla en la cabecera marca o desmarca las filas visibles de la página, con estado intermedio y un contador anunciado. **No se extiende a otras páginas**, y al cambiar de página o de filtro se vacía. También en «Pendientes de categoría» y «Por reasignar».
4. **Total de lo filtrado.** Junto al número de movimientos: entradas, salidas y neto de **todas** las páginas, con una línea por divisa y sin mezclarlas. Las devoluciones restan por su signo. Si hay traspasos entre cuentas propias, se dice cuántos y cuánto, y que no son gasto. Si la lista viene de un informe, se añade el total de «Importe que cuenta».

Ejemplo inventado: filtro con −40,00, −25,50, +10,00 EUR y −8,00 USD. EUR: entradas 10,00; salidas −65,50; neto −55,50. USD: entradas 0,00; salidas −8,00; neto −8,00.

5. **Importe desde y hasta** (`amount_min`, `amount_max`). Comparan el importe sin signo, los dos incluidos; cualquiera puede faltar. Se suman a los demás filtros, al total y a la exportación.

#### 16.2.4 Selector de categoría

Un solo componente para movimientos, pendientes, reglas, partidas, importación, intereses y reasignar.

- Mejora un `<select>` normal, que sigue siendo el que se envía y funciona sin JavaScript.
- Al abrir: las 5 más usadas en los últimos 12 meses en ese sentido (ingreso o gasto) y, debajo, las principales. Al elegir una principal se ven sus subcategorías; si no tiene, queda elegida.
- Al escribir: busca en el nombre completo sin tildes ni mayúsculas. Cada resultado se lee «Vivienda › Otros».
- Teclado: flechas, Intro, Escape, Inicio, Fin; Retroceso con el texto vacío vuelve a las principales. Patrón ARIA de cuadro combinado con lista.
- Táctil: filas de 44 píxeles; en móvil ocupa el ancho y no queda tapado por el teclado.
- Las archivadas no salen, salvo la que ya esté puesta. Las principales con subcategorías se ven, pero no se eligen.
- Con una página entera en pantalla (50 filas) los datos se envían una vez, no por fila.

Los servicios entregan para cada categoría: `id`, `name`, `full_name`, `parent_id`, `kind`, `archived`, `assignable`, `recent_uses`.

#### 16.2.5 Observaciones

- Texto libre y opcional, hasta 500 caracteres, en cualquier movimiento, también importado, enlazado o bloqueado. Ruta propia: `POST /movements/{id}/note`.
- Icono en la fila que la muestra; edición sin salir de la lista.
- Entra en el buscador de Movimientos y en la exportación, protegida contra fórmulas.
- **No** entra en duplicados, reglas, sugerencias, cálculos, registros, auditoría (solo «observación cambiada» y el id), MQTT ni vista de invitado.
- Al deshacer una importación con observaciones se avisa de cuántas se perderán antes de confirmar.

#### 16.2.6 Movimientos extraordinarios

- Se marcan a mano, uno o varios: `POST /movements/extraordinary` con `ids` y `value` (`yes`, `no`, vacío).
- **Posibles extraordinarios:** un gasto que supera él solo 150 € y lo que su categoría principal suele gastar en un mes. «Suele gastar» es la mediana de los totales mensuales de esa principal en los 12 meses completos anteriores al mes de ese movimiento; con menos de 3 meses no se sugiere nada. Tampoco se sugiere lo que se repite: si en 3 de los meses que hay hasta 6 antes o después su misma categoría tiene otro gasto con un importe parecido (hasta un 10 % de diferencia), es un gasto habitual, aunque haya subido de precio. Caudal lo propone y no marca nada solo.
- Interruptor «Sin extraordinarios» (`xo=1`) en Ingresos y gastos y en los informes de reparto, categoría, comparación, tasa de ahorro y fijos y variables. Con él puesto se ve siempre cuánto se ha apartado, con enlace.
- **Posibles ingresos extraordinarios** (1.1.2): la misma regla con los ingresos, en la pestaña Tasa de ahorro. Además, no se
  sugiere lo que paga quien ya pagó en otros 3 de los 6 meses de antes o después (`text_key`), ni lo que tiene uno parecido a 5, 6,
  7, 11, 12 o 13 meses: es una paga extra.
- Los saldos, el patrimonio y las listas no cambian nunca. Un ingreso también se puede marcar a mano.

**Gráfica de la tasa de ahorro:** el eje va de −100 % a 100 %. Una barra que se sale se corta en el borde y lleva escrito su valor real. Una frase dice qué mes pesa más en la media, y otra, que solo salen meses completos. La tabla y la exportación muestran siempre el valor real.

#### 16.2.7 Contrapartes

- **Primer paso, automático:** se juntan los textos iguales después de quitar números y referencias (`text_key`). Un interruptor vuelve al texto exacto.
- **Segundo paso, propuesto:** un modelo local compara los textos y propone uniones. El usuario acepta, descarta o cambia el nombre. Sin servicios externos ni modelos de lenguaje.
- Método: parecido entre 0 y 1 por trozos de 3 letras ponderados por rareza, más palabras significativas en común. Solo se comparan textos que comparten un trozo raro. Se propone desde 0,75; el umbral se fija con ejemplos inventados y se deja escrito. Nunca propone juntar ingresos con gastos.
- Límites: 5.000 textos distintos y un tope de comparaciones. Si se pasan, se avisa y no se propone.
- Se recuerda lo aceptado y lo descartado. Deshacer una unión devuelve los textos y grupos que había y no la vuelve a proponer.
- «Juntar a mano»: buscar textos y grupos (varias palabras separadas por comas) y unir los marcados.
- Se guardan claves, no textos. El nombre del grupo lo escribe o acepta el usuario.
- La agrupación sirve al informe de contrapartes, a su filtro en Movimientos y a la detección de repetidos de la etapa 3. No cambia reglas ni categorías.

Rutas: `GET /counterparties` (V), `POST /counterparties/merge`, `/counterparties/{id}/rename`, `/counterparties/{id}/split`, `/counterparties/{id}/delete`, `/counterparties/proposals/dismiss` (A). Movimientos acepta `cpg` (id de grupo) y `cpt` (clave de texto recortado).

#### 16.2.8 Contratos

```python
# app/cashflow/assignable.py
def assignable_category_ids(session: Session) -> frozenset[int]: ...
def require_assignable(session: Session, category_id: int) -> m.Category: ...  # CategoryError


# app/core/calc/extraordinary.py
EXTRA_MIN: Final = Decimal("150")


def suggest_extraordinary(
    rows: Sequence[CountedRow], categories: Mapping[int, CategoryInfo]
) -> dict[int, Decimal]: ...  # id -> lo habitual del mes


# app/cashflow/counterparties.py
def effective_groups(session: Session) -> dict[str, int]: ...  # text_key -> group_id
def movement_ids_for(
    session: Session,
    secret: bytes,
    *,
    text_key: str | None,
    group_id: int | None,
    ids: Sequence[int],
) -> list[int]: ...
```

`CountedRow` gana `extraordinary: bool` (cierto solo con `yes`).

#### Criterios

| Nº | Criterio |
| --- | --- |
| 2.a | La migración sube y baja sobre una base 1.0.2 con cada caso de adopción, y no cambia movimientos, reglas ni partidas |
| 2.b | Ningún camino permite asignar una principal con subcategorías activas: una prueba recorre todos los escritores de `category_id` |
| 2.c | Los totales de los informes son los mismos antes y después de crear subcategorías |
| 2.d | El total de lo filtrado coincide con la suma de todas las páginas, con cualquier filtro |
| 2.e | La selección nunca aplica una acción a una fila que no está en la página |
| 2.f | Una observación no aparece en registros, auditoría, huellas, vista de invitado ni MQTT |
| 2.g | «Sin extraordinarios» solo cambia los informes citados, y lo apartado más lo mostrado da el total |
| 2.h | El selector pasa las pruebas de teclado, accesibilidad y táctil a 390 y 1.280 píxeles |
| 2.i | Aceptar y deshacer una unión de contrapartes deja todo como estaba |
| 2.j | La foto de cifras no cambia |

### 16.3 Etapa 3: presupuesto automático, anticipos y préstamos

**Objetivo:** Caudal prepara el presupuesto solo, el usuario acepta una vez y después solo carga extractos. El dinero ajeno que pasa por sus cuentas no cuenta como suyo, y cada préstamo reúne sus disposiciones, amortizaciones y gastos con los movimientos que los pagaron.

#### 16.3.1 Migración 0024

| Tabla o columna | Contenido |
| --- | --- |
| `budget_line` | `category_id` (vacía en Imprevistos y en lo habitual sin categoría), `direction`, `kind` (`usual`, `contingency`, `limit`; desde la 1.1.1, `total` y `month`, 16.3.14), `amount` en divisa base, `origin` (`proposed`, `edited`), `valid_from` (día 1). Única por categoría, sentido, clase y `valid_from`: un cambio crea otra fila y no reescribe el pasado |
| `budget_special` | `category_id` o `group_key` de un pagador, `direction`, `month_of_year` (1 a 12), `amount`, `state` (`possible`, `accepted`, `declined`), `valid_from` |
| `budget_month`, `budget_month_line` | Plan guardado de un mes acabado: recibos, habitual, especial y total por línea. `kind` de la línea: `category` (sin categoría, la de lo no clasificado), `contingency` o `loan_principal` |
| `recurring_answer` | `direction`, `group_kind` (`group`, un grupo de contrapartes; `text`, un texto suelto), `group_key` (HMAC), `currency`, `answer` (`keep`, `cancel`, `not_recurring`), `amount` al responder, `answered_on` |
| `observation_dismissal` | `kind` (`growth`, `overrun`, `price_rise`, `double_charge`, `small_purchases`, `bank_fees`), `subject` (HMAC o número: id o mes `AAAAMM`), `amount` al descartar, `created_at` |
| `account_up_to_date` | `account_id`, `on_date`: «Está al día» |
| `advance` | `id`, `name` (1 a 120), `entity` (vacía o 1 a 120), `currency`, `state` (`open`, `settling`, `closed`), `closed_on` (solo con `closed`), `created_at` |
| `advance_item` | `movement_id` (clave, se borra con el movimiento), `advance_id` (se borra con el anticipo), `own_amount` (0 o más: la parte propia que escribe el usuario) y `closing_amount` (0 o más: la que puso el cierre) |
| `movement.budget_month` | Vacío, o el día 1 del mes para el que cuenta en el presupuesto |

No se borra nada de `planned_item` ni `planned_link`.

#### 16.3.2 La estimación de 12 meses

Módulo puro `app/core/calc/budget.py`. Una sola estimación para el presupuesto y para Previsión.

Para cada categoría principal *c*, sentido y mes *m*:

> estimado(c, m) = recibos(c, m) + habitual(c) + especial(c, m)

y para el hogar se suma una línea de **Imprevistos**.

| Pieza | Regla |
| --- | --- |
| **Ventana** | Los 12 meses completos anteriores, o los que haya desde el primer mes con datos. Por fecha valor |
| **Último mes sin cargar** | Si a una cuenta le falta el final del último mes completo, ese mes no entra en lo habitual, en Imprevistos, en los meses especiales de categoría ni en la curva: la ventana empieza a contar desde el anterior. Como mucho, dos meses atrás, y sin dejar menos de 3. No cuenta para esto una cuenta con menos de un movimiento de gasto al mes de media en los 12 últimos. **Le falta el final** si desde su *t(a)* (16.3.4) hasta el último día del mes pasan más días que en el hueco más largo entre dos de sus movimientos contados de los 12 meses anteriores: una cuenta con un cargo al mes no está sin cargar |
| **Recibos** | Último importe de cada cargo repetido (16.3.3) y partidas previstas activas, en el mes en que tocan. Con dos cargos al mes de la misma empresa, 70 y 30 €, los dos: 100 €. Una partida activa sustituye a la serie detectada de la misma contraparte, desde su primera fecha: nunca se suman las dos |
| **Qué puede ser una partida** | Solo lo de su clase: una mensual (más de 6 fechas al año), una serie mensual; las demás, una anual o trimestral. Vale también si comparten contraparte o están enlazadas: una paga extra anual de la empresa no es el sueldo, aunque tenga su importe y caiga el mismo día. Una partida puntual no gasta la fecha de una serie mensual, salvo que el usuario la enlace con ese cargo |
| **Partida que empieza más tarde** | Hasta el mes de su primera fecha (45 días antes de ella, si no es mensual) todo sigue como estaba: con un sueldo nuevo desde septiembre, junio, julio y agosto llevan el de ahora. Lo mismo vale para lo que se gasta en un comercio sin fecha fija y para lo que una partida saca de lo habitual, que vuelven tras la última fecha de la partida. «Aceptar todo» y los cambios de importe guardan también esos escalones |
| **Partida que sigue a otra** | Si una mensual de la misma categoría termina antes de que otra empiece, o el mismo día, la segunda ocupa el sitio de la primera, valga lo que valga: alquiler de 800 hasta agosto y de 1.000 desde septiembre, con 40 de reparaciones, 840 y 1.040 |
| **«A qué sustituye»** | En el formulario se elige uno de los cobros o pagos que se repiten (`replaces`, el movimiento más reciente; el servicio guarda su clave en `counterparty_key`). Ha de ser del mismo tipo y de la misma clase (`E_PLANNED_REPLACES`). `keep` deja el que tenía. Solo dice qué termina: los cobros o pagos nuevos pueden ser de otro (`any_payer`, en las partidas `manual`), y se reconocen por categoría, importe y fecha como en una partida sin contraparte, si empezaron con ella: el otro sueldo de la casa, aunque sea casi igual, no es de la partida. En las `detected` la clave sí es la de quien cobra o paga |
| **Partida sin contraparte ni enlace** | Sustituye a la serie de su clase y categoría con el importe más parecido, a un 10 % o menos (`ITEM_CATEGORY_TOL`), y solo a esa; si no es mensual, además con fechas a 45 o 20 días. Más lejos del 10 % es otra: 1.800 € previstos junto a un sueldo de 2.000 € son dos sueldos. Para una subida mayor se elige en «A qué sustituye». Si es mensual y no encuentra ninguna, su importe sale de lo habitual de su categoría desde su primer mes, hasta donde haya: 300 € previstos para comida con 300 € habituales son 300 €, y un gimnasio de 60 € con 200 € de ocio, 60 + 140 |
| **Cargos anteriores de una partida** | Los que Previsión habría enlazado con sus fechas (5.8.4), también antes de la primera: uno por fecha, el más cercano. Para una partida anual o trimestral vale también un cargo a 45 o 20 días, de su contraparte y a menos de un 25 % (`ITEM_PAID_TOL`; hasta un 50 % más si cobra de más, `ITEM_RISE_TOL`) o, sin ella, de su categoría, a menos de un 10 % y de alguien que no cobre 4 veces o más al año (`OFTEN`): lo del año pasado rara vez cae el mismo día. Para una mensual sin contraparte, a 7 días y a menos de un 10 %. Lo mismo sirve para dar por llegado el de este mes. No son gasto habitual |
| **Extraordinarios** | Los marcados `yes` y los que propone `suggest_extraordinary`, salvo los marcados `no`. Salen de su categoría |
| **Meses especiales** | Total de la principal en ese mes natural más de un 30 % por encima de la media de los demás meses, y más de 150 € (`EXTRA_MIN`), dos años seguidos: importe = media de los dos. Un solo año: `possible`, **no se suma** hasta que el usuario conteste. De un mes aceptado se descuenta lo que después tenga fecha propia: el cargo que vuelve al año siguiente o una partida para él. La respuesta se puede deshacer. Con 150 € o menos no se pregunta ni se aparta: queda en lo habitual |
| **Habitual** | (Total de la ventana − recibos ya pagados en ella − extraordinarios − exceso de los meses especiales, también de los posibles) / número de meses |
| **Imprevistos** | Total de gastos extraordinarios de la ventana / número de meses |
| **Ingresos excepcionales** | Los marcados `yes`. Aparte, sin repetirlos |
| **Préstamos** | En el presupuesto, solo intereses, con el capital en su propia línea. En Previsión, la cuota completa |
| **Sin categoría** | Línea propia en el total |

| Historial | Qué se propone |
| --- | --- |
| Menos de 3 meses completos | Solo recibos |
| De 3 a 5 | Todo, con la etiqueta «Provisional» y reparto lineal |
| 6 o más | Todo, con curva propia |

**Ingresos.** Pagador habitual: su último importe; una subida se propone cuando se repite dos meses seguidos. Paga extra: lo que un pagador habitual abona por encima de su importe en un mes, venga aparte o sumado, si pasa del 30 % y de 150 €. Dos años: se propone. Uno: «Posible».

Los importes aceptados sustituyen a los propuestos. Sin aceptar nada, Previsión usa los propuestos y lo dice.

#### 16.3.3 Cargos repetidos

Se amplía `app/core/calc/recurring.py`. La detección actual, que propone partidas, sigue dando lo mismo; la nueva función es aparte.

- Grupo: el de contrapartes de la etapa 2 si existe; si no, `text_key`. Mismo sentido y divisa.
- **Mensual:** al menos 3 meses seguidos con uno o dos cargos e importes a menos de un 10 % de su mediana.
- **Mensual de importe variable**: al menos 4 de los últimos 6 meses con un solo cargo y con el día dentro de un margen de 10.
- **Trimestral:** 3 cargos separados por múltiplos de 3 meses. **Anual:** 2 cargos separados por 12 meses, con 15 días de margen.
- **Posible anual**: un solo cargo de 50 € o más en Seguros, Impuestos y tasas, Suscripciones o Comunidad.
- Sigue vivo si el último cargo es de hace menos de un periodo y medio.
- Cambio de precio: el último importe difiere del anterior y el anterior se había repetido al menos dos veces.

#### 16.3.4 El ritmo del mes

- Cada recibo cuenta en su día. Lo habitual se reparte con la curva *F(c, d)*: parte del gasto habitual que suele llevar *c* el día *d*, media de los meses de la ventana. Con menos de 6 meses, *F = d / días del mes*. En meses de distinta duración se usa la fracción del mes.
- **Hasta dónde hay datos.** Para cada cuenta *a*, *t(a)* es la fecha de su último movimiento o la de «Está al día», la mayor, sin pasar de hoy. La parte de *a* en lo habitual de *c* es la que ha tenido en la ventana.
- **Lo normal a estas alturas** = recibos con fecha ≤ *t(a)* + Σ parte(c, a) × habitual(c) × F(c, t(a)).
- **Cierre** = gastado + recibos que faltan + Σ parte(c, a) × habitual(c) × (1 − F(c, t(a))) + especial pendiente. En el total se suma la parte de Imprevistos que queda, de forma lineal.
- Un recibo ya cobrado no se espera otra vez, aunque su importe cambie. Tampoco una partida cuyo cargo ya ha llegado sin enlazar, si Previsión lo propondría (5.8.4). Una paga que no llega deja de sumarse 10 días después de su fecha, y se avisa.
- **Cuota sin vincular.** Un cargo en la cuenta del préstamo, a 10 días o menos de una cuota sin vincular y a menos de un 1 % de su importe, cuenta como si estuviera vinculado: intereses como gasto y capital aparte. Vale también para las cuotas antiguas del historial, para los cargos enlazados a la partida que repite el préstamo y para una amortización cobrada en varios cargos (capital, intereses y comisión, o dos de ellos juntos), siempre que esté el del capital. Un préstamo fuera de la previsión no tiene cuotas aquí: sus intereses son un cargo repetido más. Si el usuario elige otro mes para una cuota, su capital va con ella. La pantalla lo dice y enlaza con los vínculos.
- **Aviso de que se gasta demasiado:** solo si el cierre pasa del presupuesto en más de un 5 % (`WARNING_OVER`). Las observaciones de 16.3.7 siguen con sus propios umbrales.
- **Ingreso extraordinario** (1.1.2): el que está marcado y no enlazado a una partida no paga nada de lo que se espera, y no entra
  en lo ingresado, el cierre ni el presupuesto del mes. Va aparte (`extra_income`). En los meses siguientes ya no contaba.
- **Ingreso de importe variable** (1.1.2): se espera la mediana de sus 6 últimos meses, no el último, que puede llevar una paga
  extra.
- **Por qué una curva y no un reparto por igual:** con compras al azar dan casi lo mismo (error del día 10: 9,9 % las dos), pero si la mitad se hace en los 10 primeros días el reparto por igual falla un 28 % y la curva, un 10 %. Se repite con `python -m tests.budget.closing`.
- **Cobro adelantado o atrasado:** un pagador o recibo conocido a 10 días o menos de su fecha cuenta en su mes. Fuera de eso, el usuario elige el mes en el movimiento (`budget_month`, que siempre manda). Solo afecta al presupuesto: Ingresos y gastos e Informes siguen por fecha valor.

**Ejemplo a mano.** Mes de 30 días, día 15, una cuenta al día y menos de 6 meses de historial. Alquiler de 800 € el día 1, ya pagado; luz de 60 € el día 20; habitual 300 €; gastado aparte del alquiler, 170 €; sin imprevistos.

| Cifra | Cálculo | Resultado |
| --- | --- | --- |
| Presupuesto | 800 + 60 + 300 | 1.160 € |
| Lo normal a estas alturas | 800 + 300 × 15/30 | 950 € |
| Gastado | 800 + 170 | 970 € |
| Cierre | 970 + 60 + 300 × 15/30 | 1.180 € |

#### 16.3.5 Presupuesto del mes

La 1.1.1 rehace estas pantallas y cambia qué es el importe de una categoría: ver 16.3.14.

- **Primera vez:** ingresos y gastos propuestos, cada uno con su motivo en una frase, y «Aceptar todo». Se puede cambiar cualquiera antes. Los «Posibles» llevan su pregunta, y lo contestado queda en una lista con «Deshacer».
- **Durante el mes:** por categoría, gastado, presupuesto, lo normal a estas alturas y cierre. Al abrirla, subcategorías, movimientos y gráfica del mes. Límite opcional por subcategoría.
- Aviso de cuentas con datos atrasados y botón «Está al día».
- **Cambios:** Caudal propone, nunca cambia solo. Propone si lo habitual se aleja más de un 15 % y de 20 € de lo aceptado.
- **Meses acabados:** su plan se guarda en la tarea diaria y ya no cambia. Lo gastado se sigue calculando, porque puede llegar un extracto tarde.
- **Sustituye a «Previsto frente a real».** `/forecast/actual` y `/forecast/settle` redirigen al mes. Los enlaces ya aplicados siguen contando para no sumar dos veces.
- En la portada, el cierre previsto y la categoría que más se desvía, si la hay.

Rutas: `GET /budget`, `GET /budget/{month}`, `GET /budget/{month}/category/{id}` (V); `POST /budget/accept`, `/budget/lines`, `/budget/specials/{id}`, `/budget/specials/{id}/undo`, `/budget/limits`, `/budget/accounts/{id}/up-to-date`, `/movements/{id}/budget-month` (A).

#### 16.3.6 Gastos recurrentes

Todo lo que se repite, clasificado o no, por coste anual, con último importe, periodicidad, cambio de precio y próxima fecha. «Revisar» ofrece tres respuestas: **La mantengo** (callada hasta que cambie el precio), **Voy a cancelarla** (avisa si se cobra otra vez) y **No es recurrente** (desaparece y deja de contar como recibo). Todas se pueden deshacer.

Rutas: `GET /budget/recurring`, `GET /budget/recurring/export` (V); `POST /budget/recurring/answer`, `/budget/recurring/answer/undo`, `/budget/recurring/monthly/{id}` (A; 16.3.15). Solo gastos.

#### 16.3.7 Observaciones sobre el gasto

Como mucho cinco, ordenadas por euros, con su cifra, su enlace y «No volver a mostrar».

| Clase | Regla |
| --- | --- |
| Categoría que crece | Media de los 3 últimos meses completos frente a los 9 anteriores: más de un 15 % y de 20 € al mes |
| Mes que se va a pasar | El exceso previsto supera al de 8 de cada 10 meses anteriores, con al menos 10 |
| Suscripción más cara | Sube un cargo de importe fijo |
| Posible cobro doble | Mismo importe y contraparte en 3 días, en un cargo que suele ser único |
| Muchas compras pequeñas | Las de menos de 10 € pasan del 5 % del gasto del mes |
| Comisiones del banco | Al menos una en el mes; dice el total del año |

- **Mes que se va a pasar** va por categoría principal, y el exceso de los meses anteriores se mide contra el presupuesto de este mes. No hay en meses pasados.
- **Un cargo suele ser único** si en los 12 meses anteriores hubo al menos 2 meses con cargos de esa contraparte y en el 80 % de ellos hubo uno solo.
- **Categoría que crece** exige 12 meses completos y no cuenta los extraordinarios.
- Las comisiones del banco no cuentan como compras pequeñas.
- **Cifra** para ordenar y para saber si empeora: el sobrecoste al año, el exceso previsto, el importe doble, la suma de las compras pequeñas o el total anual de comisiones.

Ruta: `POST /budget/observations/dismiss` (A).

Una descartada vuelve solo si su cifra empeora más de un 10 %. Describen; no aconsejan productos ni comparan con otros hogares.

#### 16.3.8 Cambios en Previsión

Los escenarios conservador y previsto no cambian. El **estimado** y el **ahorro mensual estimado** pasan a usar 16.3.2 con la cuota completa de los préstamos. Más allá de 12 meses se repite el mes natural. Es el único cambio de cifras declarado de la etapa: la foto se rehace para esos dos apartados, con la explicación.

#### 16.3.9 Contratos

```python
# app/core/calc/recurring.py  (se amplía)
@dataclass(frozen=True)
class RecurringSeries: ...      # .last_amount, .per_year, .price_change, .alive(on), .dues(desde, hasta), .next_due()
def detect_series(rows, month, *, groups, data_until, yearly_categories, months) -> ...

# app/core/calc/budget.py
@dataclass(frozen=True)
class EstimateLine:
    category_id: int | None
    direction: Direction
    month: date
    receipts: Money
    usual: Money
    special: Money
    usual_proposed: Money       # `usual` antes de lo aceptado
    accepted: bool              # .total = receipts + usual + special
@dataclass(frozen=True)
class PossibleSpecial:
    category_id: int | None
    group_key: str | None       # de un pagador o cargo; None, de la categoría
    direction: Direction
    month_of_year: int
    amount: Money
    state: Literal["possible", "proposed", "accepted"]
    day: int | None = None
@dataclass(frozen=True)
class Receipt:
    source: Literal["series", "planned", "loan"]
    ref: str
    direction: Direction
    category_id: int | None
    due: date
    amount: Money               # de un préstamo, el interés o la comisión
    principal: Money = ZERO
    account_id: int | None = None
    keys: frozenset[str] = frozenset()
    part: Literal["whole", "fee"] = "whole"
@dataclass(frozen=True)
class Estimate:                 # .total(mes, sentido), .principal(mes)
    months: tuple[date, ...]
    lines: tuple[EstimateLine, ...]
    contingency: Money          # al mes, propuesta
    possible: tuple[PossibleSpecial, ...]   # preguntas: no se suman
    receipts: tuple[Receipt, ...]
    history_months: int         # los de la ventana
    provisional: bool
    specials: tuple[PossibleSpecial, ...]   # los que se suman
    contingency_by_month: tuple[Money, ...] # con lo aceptado
    contingency_accepted: bool
    unloaded_months: int = 0    # últimos meses apartados por no estar cargados
@dataclass(frozen=True)
class PaceInput:
    plan: EstimateInput
    month: date
    today: date
@dataclass(frozen=True)
class PaceLine:
    category_id: int | None
    direction: Direction
    spent: Money
    budget: Money
    normal: Money
    closing: Money
    normal_by_day: tuple[Money, ...]
@dataclass(frozen=True)
class PaceTotal: ...            # spent, budget, normal, closing
@dataclass(frozen=True)
class PaceMovement:
    movement_id: int
    on: date
    category_id: int | None
    direction: Direction
    value: Money
    extraordinary: bool
    receipt: bool
@dataclass(frozen=True)
class MonthPace:
    month: date
    lines: tuple[PaceLine, ...]
    contingency: PaceLine
    income: PaceTotal
    expense: PaceTotal          # con Imprevistos
    principal: PaceTotal        # capital de los préstamos, aparte
    movements: tuple[PaceMovement, ...]
    pending: tuple[Receipt, ...]
    missing: tuple[Receipt, ...]  # no han llegado y ya no se esperan
    provisional: bool
def estimate(data: EstimateInput) -> Estimate: ...
def month_pace(data: PaceInput) -> MonthPace: ...
def recurring_series(data: EstimateInput) -> tuple[RecurringSeries, ...]: ...
def monthly_net(found: Estimate, left: Mapping[date, MonthPace]) -> list[Money]: ...  # N_k de 5.8.2
def unplanned_month(found: Estimate) -> tuple[Money, Money]: ...  # lo no previsto que enseña Previsión

# app/budget/estimates.py  : carga los datos y guarda en memoria por generación
@dataclass(frozen=True)
class Outlook:
    estimate: Estimate
    left: dict[date, MonthPace]
class BudgetEstimates:          # una sola, en Services.estimates
    def estimate(self, actor: Actor) -> Estimate: ...
    def pace(self, actor: Actor, month: date) -> MonthPace: ...
    def series(self, actor: Actor) -> tuple[RecurringSeries, ...]: ...
    def outlook(self, actor: Actor, *, months: int, window: int = 12) -> Outlook: ...
def group_text(group_id: int, created_at: str) -> str: ...  # lo que se firma como clave de un grupo

# app/budget/service.py  : aceptar, límites, meses guardados
# app/budget/recurring.py, app/budget/observations.py  
#   Observations.top(actor, month, limit=5) -> list[Observation]
```

#### 16.3.10 Anticipos a justificar

Dinero de otra persona o entidad que pasa por una cuenta del usuario para pagar algo por su encargo. También al revés: el usuario paga primero y se lo reembolsan. No es ingreso ni gasto suyo.

**Qué es.** Un anticipo tiene nombre, entidad (opcional) y una divisa. Se le asignan movimientos enteros: ingresos, compras y devoluciones, de una o varias cuentas. Un movimiento está como mucho en un anticipo.

**Cuentas.** Con importes con su signo, *propio* = `own_amount` + `closing_amount`, con el signo del movimiento:

> pendiente(D) = Σ (importe − propio) de sus movimientos con fecha valor ≤ D

| Pendiente | Significa | Patrimonio |
| --- | --- | --- |
| Mayor que 0 | Dinero ajeno que tiene el usuario | Se resta |
| Menor que 0 | Dinero que le deben | Se suma |
| 0 | Saldado | Nada |

Así el patrimonio no se mueve por un anticipo, ni el día que entra el dinero ni el que sale.

| Lugar | Comportamiento |
| --- | --- |
| Saldos de cuentas, conciliación, comprobar cuenta, duplicados | No cambian nunca: siguen cuadrando con el banco |
| Ingresos, gastos, ahorro, los informes, extraordinarios, recurrentes, contrapartes y presupuesto | El movimiento cuenta solo por su parte propia, en su categoría y en su mes. Con parte propia 0, no cuenta |
| Patrimonio neto, su evolución y su reparto por titular | Línea propia «Anticipos a justificar», con el tipo de cambio de cada fecha. Por titular, según el porcentaje de la cuenta de cada movimiento. Una cuenta que no cuenta en el patrimonio tampoco cuenta aquí |
| Previsión | Parte de la liquidez **menos** el dinero ajeno. Lo que le deben al usuario no se suma hasta que llega |
| Pendientes de categoría, reglas y sugerencias | Con parte propia 0 no se pide categoría, no se le aplican reglas y el modelo no aprende de él. La categoría que tuviera se conserva y vuelve a contar si sale del anticipo |
| Rentabilidad de inversiones | No cambia |
| MQTT | «Patrimonio neto (con bienes y deudas)» y el patrimonio de cada titular lo descuentan. «Patrimonio total» es el patrimonio financiero y no lo descuenta (DECISIONS). Ni nombres ni entidades |
| Invitado | No lo ve |

**No se puede asignar** (con `E_ADVANCE_MOVEMENT`, que dice por qué): un traspaso entre cuentas propias, una operación de valores, una cuota de préstamo enlazada, la apertura o el cierre de un depósito, un movimiento de otra divisa, uno enlazado a una partida o uno que ya está en otro anticipo. Y al revés: un movimiento de un anticipo no se puede emparejar como traspaso, enlazar a un préstamo ni a una partida hasta sacarlo. Lo mismo que hoy hacen los enlaces de préstamos.

**Parte propia.** Por defecto 0. El usuario puede escribirla en un movimiento mixto, por ejemplo un tique con una compra suya. Nunca supera el importe del movimiento.

**Cerrar.** Si pendiente = 0, se cierra sin preguntar más. Si no, el usuario elige:

| Opción | Qué hace |
| --- | --- |
| Se devolverá, o me lo deben | Pasa a `settling`. Sigue contando en el patrimonio y se cierra solo cuando el movimiento que falta lo deja a cero |
| Lo asumo yo | La diferencia pasa a parte propia, empezando por el movimiento más reciente del signo que sobra y siguiendo hacia atrás si no llega. Cuenta como gasto propio (o ingreso, si se queda lo que sobró). Antes de confirmar se ve qué movimientos cambian, en qué mes y con qué categoría |

Un anticipo cerrado se puede reabrir: se quita la parte que puso el cierre y queda la que escribió el usuario. Por eso se guarda qué puso el cierre y qué escribió el usuario (`closing_amount` aparte de `own_amount`, los dos con `CHECK` de 0 o más). Si después del cierre se borra o cambia de importe uno de sus movimientos y deja de estar a cero, pasa a `open` y se avisa. Borrar un anticipo saca sus movimientos, que vuelven a contar como antes; se dice cuántos y cuánto antes de confirmar.

**Ejemplo a mano.** Cuenta con 2.000 €. El 3 de marzo entran 1.000 € de una entidad; el 10 y el 20 se gastan 400 € y 240 €.

| Fecha | Cuenta | Pendiente | Patrimonio | Ingresos y gastos de marzo |
| --- | --- | --- | --- | --- |
| 2 | 2.000 | 0 | 2.000 | 0 y 0 |
| 3 | 3.000 | 1.000 | 2.000 | 0 y 0 |
| 10 | 2.600 | 600 | 2.000 | 0 y 0 |
| 20 | 2.360 | 360 | 2.000 | 0 y 0 |

Si se devuelven 360 €, cuenta 2.000, pendiente 0, patrimonio 2.000. Si en vez de eso el usuario gasta 400 € más (cuenta 1.960, pendiente −40, patrimonio 2.000) y asume la diferencia: pendiente 0, patrimonio 1.960 y 40 € de gasto propio.

**Pantallas.** «Anticipos a justificar», dentro de Movimientos: lista con recibido, gastado y pendiente o debido; detalle con sus movimientos, exportable para justificar el gasto. En Movimientos, con la selección de la página: «Asignar a un anticipo» (uno que ya existe o uno nuevo). La fila lleva una marca con el nombre y enlace. El total de lo filtrado dice cuánto es de anticipos. En el Resumen y en Patrimonio, la línea solo sale si hay pendiente.

Rutas: `GET /advances`, `GET /advances/{id}`, `GET /advances/{id}/export` (V); `POST /advances`, `/advances/{id}`, `/advances/{id}/items`, `/advances/{id}/items/remove`, `/advances/{id}/items/{movement_id}/own`, `/advances/{id}/close`, `/advances/{id}/reopen`, `/advances/{id}/delete` (A).

```python
# app/core/calc/advances.py
def pending(items: Sequence[AdvanceItemRow], on: date) -> Money: ...
def absorb(
    items: Sequence[AdvanceItemRow], pending: Money
) -> dict[int, Money]: ...  # id -> parte del cierre


# app/advances/splits.py  : lo lee load_counted, sin importar servicios
def advance_shares(
    session: Session,
) -> Mapping[int, AdvanceShare]: ...  # movement_id -> propio, con signo
```

#### 16.3.11 Disposiciones de los préstamos

**Objetivo:** que cada disposición (el dinero que entrega el banco) se vincule con su abono en la cuenta, desde **Eventos** del préstamo, y deje de contar como ingreso.

**Causa, comprobada en v1.0.2.** `loan_links.py` y `links.py` solo buscan cargos (`withdrawal`) para cuotas y amortizaciones. Un evento `disbursement` cambia la deuda y nada más. Sin categoría, el abono cuenta como ingreso y ahorro.

##### Una disposición como mínimo

La **disposición inicial** se calcula, no se guarda: capital del préstamo menos las disposiciones registradas, en la fecha de la firma. Es el `initial` que ya usa `build_schedule`.

| Préstamo | Lo que se ve en Eventos |
| --- | --- |
| Sin disposiciones registradas (los ya creados y los nuevos) | Una fila: «Disposición inicial», fecha de la firma, todo el capital |
| Con disposiciones que no llegan al capital | La inicial por lo que falta, y las registradas |
| Con disposiciones que suman el capital | Solo las registradas |

- El capital es mayor que 0, así que siempre sale al menos una. **No cambian la deuda, las cuotas ni los datos guardados.**
- La fila inicial no se puede borrar ni editar. Explica por qué: cambia al editar el capital, la fecha de la firma o las demás disposiciones.

##### Qué se vincula

Una disposición se vincula con **uno o varios** abonos, hasta 10 (reglas en 16.3.12). Cada abono es una fila de `loan_payment_link` con `kind = 'disbursement'`.

| Campo | Valor |
| --- | --- |
| `seq` | 0 en la inicial; el `id` del evento en las demás. No el orden: añadir otra disposición no debe mover los vínculos |
| `due_on` | Fecha de la disposición |
| `principal`, `interest`, `fee` | Importe del abono, 0 y 0. Con gastos descontados cambia: 16.3.13 |

**Abono válido:** `contribution`, sin instrumento, importe mayor que 0 y divisa del préstamo. No puede estar en otro vínculo de préstamo, un traspaso, un depósito, una partida prevista ni un anticipo (16.3.10); y al revés, vinculado aquí no puede entrar en ellos. Una categoría puesta a mano, también de ingreso, **no** lo excluye: es el caso que se quiere arreglar.

| | Regla |
| --- | --- |
| **Propuesta** | En la cuenta de cargo, a 7 días o menos, con importe igual al de la disposición (margen de 0,01 €). Los gastos descontados se restan del importe buscado (16.3.13). Un solo candidato, que no lo sea de otra disposición de ningún préstamo |
| **Dudosa** | Hay varios candidatos: se muestran y elige el usuario |
| **A mano** | «Elegir el abono»: cualquier abono válido de cualquier cuenta que admita la divisa, a 60 días o menos. La suma de los elegidos no puede pasar del importe de la disposición (margen de 0,01 €). Sirve si el dinero llegó a otra cuenta, si el banco descontó gastos o si el préstamo no tiene cuenta de cargo |

- Se busca alrededor de la fecha de cada disposición, **sin la ventana de 12 meses** de «Enlaces de cuotas»: las disposiciones pueden tener años. Conserva los límites de filas y de parejas que ya tiene `find_loan_links`.
- Nada se vincula sin que el usuario lo acepte.
- Si los abonos suman menos, se dice cuánto falta. Esa diferencia solo se cuenta como gasto si el usuario la apunta como descontada (16.3.13).
- Si el banco pagó una disposición en varios abonos, se eligen a mano todos a la vez. Caudal propone únicamente cuando un solo abono coincide.

##### Qué cambia en las cifras

El abono vinculado usa el camino de las cuotas: todo es capital, así que no cuenta en ingresos, ahorro, informes, recurrentes, contrapartes, extraordinarios, estimación ni presupuesto. No pide categoría. La que tuviera se conserva y vuelve a contar al deshacer.

No cambian el saldo de la cuenta, la deuda, el patrimonio, la conciliación ni la previsión de cuotas.

**Ejemplo a mano.** Préstamo de 100.000 €, firmado el 1 de junio; disposición de 30.000 € el 10 de septiembre. Abonos de 70.000 € el 1 de junio y de 30.000 € el 10 de septiembre; nómina de 1.500 € el 13 de septiembre.

| | Ingresos de junio | Ingresos de septiembre | Saldo final (solo estos abonos) |
| --- | --- | --- | --- |
| Hoy, sin categoría | 70.000 | 31.500 | 101.500 |
| Con las dos vinculadas | 0 | 1.500 | 101.500 |

##### Cambios del préstamo

| Acción | Resultado |
| --- | --- |
| Cambiar fecha o importe de una disposición vinculada | Se permite si los abonos siguen cumpliendo la regla «A mano»; se actualiza `due_on`. Si no, `E_LOAN_LINK_CONFLICT` |
| Borrar una disposición vinculada, o cambiarle el tipo de evento | `E_LOAN_LINK_CONFLICT`: antes hay que deshacer |
| Añadir otra disposición que deja la inicial, ya vinculada, en 0 o por debajo de su abono | `E_LOAN_LINK_CONFLICT`, con un texto que diga que es la inicial |
| Cambiar la cuenta de cargo | No afecta a estos vínculos |
| Editar importe, divisa, cuenta o tipo del abono | Bloqueado, como en las cuotas. Borrarlo borra el vínculo |
| Borrar el préstamo | `E_LOAN_HAS_LINKS`, como hoy |

Al borrar un evento se borran también sus vínculos descartados.

##### Pantallas

**Eventos** del préstamo:

- Lista con la disposición inicial y todos los eventos. Columna nueva, **«Movimiento»**: abono vinculado (fecha, importe y enlace), «Propuesta» con **Aceptar** y **Descartar**, «Varios posibles» con **Elegir**, o «Sin vincular» con **Elegir el abono**. Si está vinculado, **Deshacer**.
- Encima, si hay propuestas claras: «Vincular las N disposiciones propuestas», con confirmación. Solo las de este préstamo.
- «Sin vincular» es informativo, no un aviso: el dinero pudo ir directo al vendedor.
- Al añadir un evento, el tipo se llama «Disposición».

**Otros sitios:**

- **Movimientos:** etiqueta «Disposición de préstamo» con enlace a Eventos. Hoy todo vínculo se llama «Cuota de préstamo»: hay que distinguirlos.
- **Tras importar** en una cuenta de cargo: «Hay N disposiciones para vincular», con enlace a Eventos del préstamo.
- **Ficha del préstamo:** el texto que pide poner «Entre cuentas propias» pasa a remitir a Eventos.
- **«Enlaces de cuotas»** no incluye disposiciones, ni sus contadores tampoco.
- El invitado no ve nada de esto; el lector ve los vínculos sin botones.

**Nombre.** En español, «Entrega» pasa a «Disposición» en todo lo de préstamos: pantallas, errores, manual y README. En inglés sigue «Disbursement». **No tocar** las «entregas» de títulos de Portfolio Performance, que son otra cosa.

##### Base de datos

En la migración **0024**: el `CHECK` `kind_enum` de `loan_payment_link` admite `disbursement` (rehace la tabla y conserva filas, índices y numeración). El resto de cambios de esa tabla está en 16.3.12. No se crea ningún evento ni vínculo. Al bajar de versión se borran solo los vínculos de disposiciones.

##### Dónde tocar

- `load_splits` descarta los importes positivos (`amount >= 0`): admitirlos solo para `disbursement`.
- `plan_relink` exige la cuenta de cargo y pasa por `loan_dues`. Las disposiciones, por su propio camino: **no meterlas en `loan_dues`**, porque `unlinked_recent` las contaría como cuotas sin enlazar.
- `_loans` deja fuera los préstamos sin cuenta de cargo; aquí sí entran.
- Repasar todos los usos de `LoanPaymentLink`: los que excluyen movimientos ya sirven; los que hablan de cuotas o de conceptos conocidos deben mirar `kind`.

##### Criterios

| Nº | Criterio |
| --- | --- |
| 3.p | El ejemplo da cada cifra exacta; deshacer deja todas como estaban |
| 3.q | Todo préstamo muestra al menos una disposición. Con uno sin eventos, otro parcial y otro completo, las disposiciones suman el capital, y deuda y cuadro son idénticos a los de antes |
| 3.r | 20 disposiciones de hace más de tres años se proponen y se vinculan de una vez |
| 3.s | Dos candidatos, o uno compartido por dos préstamos: nunca se propone solo |
| 3.t | Cada fila de «Cambios del préstamo» tiene su prueba, y añadir o borrar otra disposición no mueve los vínculos |
| 3.u | Exclusión en los dos sentidos con traspasos, depósitos, partidas y anticipos |
| 3.v | La migración sube y baja con vínculos de cuotas ya guardados, sin perder ninguno |
| 3.w | Sin disposiciones vinculadas, la foto de cifras no cambia |

#### 16.3.12 Amortizaciones y cancelaciones anticipadas

**Objetivo:** registrar una amortización o una cancelación en su fecha real, vincularla con todos sus cargos y hacerlo desde **Eventos** del préstamo.

**Límites de hoy, comprobados ejecutando el cálculo con un préstamo inventado:**

| Caso | Hoy |
| --- | --- |
| Amortización a mitad de periodo | `E_LOAN_EVENT_DATE` |
| Cargo a 14 días de la fecha | No se propone (máximo, 7) |
| Capital y comisión en dos cargos | No se propone ninguno |
| Amortizar o cancelar dentro de una carencia | `E_LOAN_EVENT_CONFLICT` |

##### Fecha real

Una amortización puede ir en cualquier fecha posterior a la firma y anterior a la última cuota.

- **En la fecha de una cuota:** todo igual que hoy, por el mismo código. Sin intereses propios.
- **Entre dos cuotas**, *d(k−1) < t < d(k)*: se aplica **después** de todo lo que ya ocurre en *d(k−1)* (amortización, novación, carencia, tipo y recálculo) y **antes** de calcular la cuota *k*.

| Pieza | Regla |
| --- | --- |
| **Intereses hasta la fecha** | *I = q(B × r × días(d(k−1), t))*, sobre **toda** la deuda *B* al empezar el periodo, con el tipo y la base de cálculo de la cuota *k* (la de carencia, si está en ella). En 30/360, días 30E/360. Desde la firma si *k = 1* |
| **Intereses del periodo** | *P = q((B − X) × r × periodo) + q(X × r × días(d(k−1), t))*. Son los dos tramos: los días con el capital antiguo y los días con el nuevo. En un primer periodo irregular, el periodo se mide como hoy |
| **Deuda** | Baja en *X* el día *t*, no el de la cuota |
| **Cuota *k* y siguientes** | Sobre el capital ya reducido, con el periodo completo. El capital de la cuota *k* es el mismo que si *X* se hubiera pagado en *d(k−1)*; sus intereses son *P* menos lo ya cobrado en el periodo |
| **Reducir cuota** | Se recalcula con las cuotas que quedan, contando la *k* |
| **Reducir plazo** | La búsqueda actual de *m**, contando la *k*. Mismo aviso si no se puede reducir |
| **Varias en un periodo** | Por orden de fecha, cada una sobre lo que dejó la anterior. *P* suma un segundo término por cada *X*. *I* cuenta la deuda de cada tramo y resta lo ya cobrado en el periodo. Una por día, como hoy |
| **Cancelación** | *X* es todo el pendiente. Se paga con ella *I*, siempre en el acto. No hay cuota *k* |

**Cuándo se cobran los intereses.** Se elige en cada amortización **parcial**:

| Opción | Capital que se reduce | Cargo esperado | Intereses de la cuota *k* |
| --- | --- | --- | --- |
| **En la cuota siguiente** (de fábrica) | Todo lo aportado: *X = E* | *E + F* | *P*, los dos tramos |
| **Al momento, descontados de lo aportado** | *X = E − I* | *E + F* | *P − I* |
| **Al momento, en un cargo aparte** | *X = E* | *E + I + F* | *P − I* |

*E* es el importe que escribe el usuario. En una **cancelación no se elige**: el cargo es *B + I + F*.

- Se guarda *E*, y *X* se calcula, porque *I* puede cambiar si se corrige algo anterior.
- Es cancelación cuando *E* es todo el pendiente, sea cual sea la opción guardada.
- Con intereses descontados, *E* tiene que ser mayor que *I*: si no, `E_LOAN_PREPAYMENT_TOO_LITTLE`.
- *I* nunca pasa de *P*: en febrero, 30E/360 puede contar 32 días. La cuota *k* no puede tener intereses negativos. En una cancelación, el tope es el interés del periodo completo sobre *B*.
- A igual *X*, las opciones dan el mismo total de intereses y el mismo capital pendiente.
- La opción solo se ve si la fecha no es la de una cuota.
- Los intereses de una disposición llegada en el mismo periodo se quedan en la cuota *k*, como hoy.

**Carencia.** Dentro de ella se admite cancelar y «reducir cuota» (se recalcula al terminar). «Reducir plazo» sigue sin admitirse, con un texto que lo explique. Vale también en la fecha de una cuota.

**Límite.** *X* no puede superar lo que se debía al empezar el periodo. Solo afecta a cancelar en el mismo periodo en que llega una disposición: error propio, `E_LOAN_PREPAYMENT_TOO_MUCH`, que diga el máximo.

##### Ejemplo a mano

El préstamo B de 5.13.5: 10.000 €, 6 cuotas mensuales, 12 %, 30/360, francés; firma el 1 de enero de 2025. Tras la cuota 2 (1 de marzo) se deben 6.732,79 €. El **16 de marzo**, 15 días después:

*B* = 6.732,79, así que *I* = 6.732,79 × 1 % × 15/30 = **33,66**.

| Caso | Capital que se reduce | Cargo esperado | Cuota 3 (1 de abril) | Queda tras la 3 | Última |
| --- | --- | --- | --- | --- | --- |
| Aporta 2.000, comisión 20, reducir cuota, **cuota siguiente** | 2.000,00 | **2.020,00** | **1.222,92** (57,33 de intereses) | 3.567,20 | Cuota 6: 1.212,94 |
| Lo mismo, **descontados** | 1.966,34 | **2.020,00** | **1.197,72** (23,83 de intereses) | 3.592,56 | Cuota 6: 1.221,55 |
| Lo mismo, **cargo aparte** | 2.000,00 | **2.053,66** | **1.189,26** (23,67 de intereses) | 3.567,20 | Cuota 6: 1.212,94 |
| Aporta 2.000, reducir plazo, cuota siguiente | 2.000,00 | **2.000,00** | **1.735,48** (57,33 de intereses) | 3.054,64 | Cuota 5: 1.373,31 |
| Cancela, comisión 60 | 6.732,79 | 6.732,79 + 33,66 + 60 = **6.826,45** | No hay | 0 | |

En el primer caso, 57,33 = 4.732,79 × 1 % + 2.000 × 1 % × 15/30 = 47,33 + 10,00. Por tramos: 33,66 de los 15 días con 6.732,79 y 23,67 de los 15 con 4.732,79. En el tercero, 33,66 al momento y 23,67 en la cuota: los mismos 57,33. Cuotas 4 y 5: 1.212,92 en el primero y el tercero; 1.221,55 en el segundo.

La deuda es 6.732,79 el 15 de marzo y 4.732,79 el 16 (4.766,45 con intereses descontados). Son cuentas hechas aparte con estas fórmulas, no salida de Caudal: hay que rehacerlas en la prueba.

##### Varios movimientos por vínculo

Vale para amortizaciones y disposiciones. Una **cuota sigue teniendo un solo cargo**.

- Cada movimiento es una fila de `loan_payment_link`, con su propio reparto. Un movimiento está en un solo vínculo, como hoy. Máximo, 10 por evento.
- Se eligen **todos a la vez**. Cambiar el conjunto lo sustituye entero en una transacción, y **Deshacer** suelta todos.
- **Amortización:** los cargos tienen que sumar al menos *X + F*. Si no llegan, no se vincula y se dice cuánto falta. Lo que pase de *X + F* son intereses, como hoy. Si difiere de lo esperado en más de 0,01 €, se marca y se recuerda revisar cuándo cobra los intereses el banco: elegir mal la opción los contaría dos veces.
- **Reparto entre cargos**, sin preguntar:
  1. si *F* > 0 y hay un cargo exactamente de *F*, ese es la comisión (el de fecha más próxima y, a igualdad, el de `id` menor);
  2. los demás, de mayor a menor (a igualdad, por `id`), cubren el capital, después la comisión que falte y al final los intereses.

  Cada fila cumple capital + intereses + comisión = importe del cargo, y las columnas suman *X*, lo que sobra y *F*.

**Ejemplo.** La cancelación de arriba, en tres cargos: 6.732,79, 33,66 y 60,00. El primero es capital; el segundo, intereses; el tercero, comisión. Gasto: 93,66. Capital, que no es gasto: 6.732,79.

##### Qué se propone

| | Regla |
| --- | --- |
| **Un cargo** | La de hoy: 7 días, 15 % de margen y al menos *X + F* |
| **Varios cargos** | Solo si coinciden al céntimo con una forma de partir en dos o tres cargos lo que se espera (capital, intereses cobrados al momento y comisión; por ejemplo, *X + I* y *F*), en la misma cuenta y a 7 días o menos |
| **Dudosa** | Hay más de una posibilidad, o un cargo sirve para otra amortización o cuota. Elige el usuario |
| **A mano** | «Elegir los cargos»: cualquier cuenta de la divisa del préstamo, a 60 días o menos, también sin cuenta de cargo |

Se busca alrededor de la fecha de cada evento, sin la ventana de 12 meses, y con los límites de filas y parejas que ya hay.

Exclusiones: las de hoy, más los anticipos (16.3.10). La categoría que tuviera el cargo se conserva y vuelve a contar al deshacer.

##### Pantallas

**Eventos**, con la columna «Movimiento» de 16.3.11:

- Las amortizaciones se vinculan ahí, igual que las disposiciones. Con varios cargos, se listan todos con su parte: capital, intereses y comisión.
- «Elegir los cargos» es una lista con casillas, la suma de lo marcado y lo que falta o sobra.
- Al añadir una amortización: fecha libre, botón **«Todo lo pendiente a esa fecha»** (rellena el importe: es la cancelación) y, si la fecha no es de cuota y no es una cancelación, cuándo se cobran los intereses. La vista previa muestra el capital que se reduce, los intereses, la comisión, el cargo esperado y la cuota siguiente con sus dos tramos.
- Una cancelación se lee «Cancelación anticipada», no «Amortización anticipada».
- El texto de ayuda deja de pedir la fecha de una cuota para las amortizaciones. Carencias y cambios de plazo la siguen pidiendo.

**«Enlaces de cuotas»** queda solo para cuotas. Las amortizaciones ya vinculadas se ven en Eventos, con sus vínculos intactos. Si hay amortizaciones por vincular, una línea lleva a Eventos. El aviso de los últimos 60 días sigue contando las dos cosas y enlaza donde toca.

**Movimientos:** etiqueta «Amortización de préstamo» o «Cancelación de préstamo».

**Totales** del préstamo y por año, y exportación: los intereses de estos eventos se suman a los intereses (hoy solo se suman los de las cuotas).

**Previsión:** una amortización futura sale por su cargo esperado, en su fecha; los intereses aplazados van en la cuota siguiente.

##### Base de datos (migración 0024)

| Cambio | Detalle |
| --- | --- |
| `loan_event.interest_charge` | `next_installment`, `deducted` o `separate`; solo y siempre en `prepayment`. Las filas actuales, `next_installment`: están en fecha de cuota, donde no cambia nada |
| `loan_payment_link.seq` en `prepayment` | Pasa de número de frontera a `id` del evento, porque puede haber varias en un periodo. Se busca por préstamo, tipo y `due_on` = `on_date`. `loan_event` pasa a AUTOINCREMENT: un `id` no se reutiliza. Un vínculo aplicado sin evento detiene la migración; uno descartado sin evento se borra |
| `ux_llink_due` | Única solo para `kind = 'installment'` |

`ux_llink_movement` no cambia. Bajar de versión se niega, sin tocar nada, si hay amortizaciones fuera de la fecha de una cuota o vínculos de amortización con varios cargos; los de disposiciones se borran, como dice 16.3.11.

##### Cuidado con

- Una cancelación en el primer periodo deja el cuadro **sin ninguna cuota**. Hoy no puede ocurrir, y hay código que usa `installments[0]` o `installments[-1]`: `wealth/loans.py` (vista y vista previa) y `core/calc/forecast.py`.
- El ajuste de un primer periodo irregular usa `initial`. Tiene que usar el saldo tras la amortización; sin amortización es el mismo número.
- `cancelled_on` y `balance_steps`: los pasos deben quedar ordenados por fecha cuando en un periodo hay disposiciones y amortizaciones.
- Una disposición posterior a una cancelación sigue siendo un conflicto.
- `loan_dues`, `LoanSource` y la previsión usan `after_seq` como clave de la amortización: pasa a `event_id`.
- Cambiar o borrar una amortización vinculada, o algo anterior que la mueva: se recalcula el reparto con sus cargos; si *X + F* ya no cabe, `E_LOAN_LINK_CONFLICT`.
- Al borrar un evento se borran sus vínculos descartados.
- Pruebas que cambian a propósito en `tests/calc/test_loans.py::test_event_conflicts_and_systems`: la amortización del 2 de marzo pasa a ser válida, y la de dentro de una carencia con «reducir cuota», también. Las demás de esa prueba se quedan como están.

##### Criterios

| Nº | Criterio |
| --- | --- |
| 3.x | El ejemplo da cada cifra exacta, con dos o más casos hechos a mano en alemán, americano, Real/360 y primer periodo irregular |
| 3.y | **Ningún préstamo existente cambia:** con préstamos al azar sin eventos entre cuotas, el cuadro, la deuda de cada día y los totales son idénticos a los de antes. La foto de cifras tampoco cambia |
| 3.z | A igual capital reducido, las tres opciones dan el mismo total de intereses y el mismo saldo; el cuadro acaba siempre en 0 y ninguna cuota tiene intereses negativos |
| 3.aa | Amortizar el día siguiente a una cuota se acerca a hacerlo en la cuota: solo cambia un día de intereses |
| 3.ab | Los tres cargos del ejemplo se proponen juntos y dan 93,66 de gasto. En cada vínculo, las partes suman el cargo; con hypothesis |
| 3.ac | La migración conserva los vínculos de amortizaciones ya hechos y su reparto, y se niega a bajar en los casos dichos |
| 3.ad | Cancelar en el primer periodo, en carencia y con disposiciones anteriores: Préstamos, Eventos, Patrimonio, Previsión y exportación abren sin error |
| 3.ae | «Enlaces de cuotas» da las mismas cuotas propuestas que antes |

#### 16.3.13 Comisiones y gastos de los préstamos

**Objetivo:** que cada préstamo reúna sus comisiones y gastos, vinculados con sus cargos, y enseñe lo que cuesta en total.

**Hoy, comprobado en el código:** `opening_fee` solo se valida, se guarda y se muestra en la ficha. No entra en ningún cálculo ni se relaciona con ningún movimiento.

##### La lista

Un gasto tiene:

| Dato | Regla |
| --- | --- |
| **Concepto** | Comisión de apertura, Tasación, Notaría, Registro, Gestoría, Impuestos, Intermediario u Otro |
| **Detalle** | Texto opcional, hasta 120 caracteres. Obligatorio en «Otro» |
| **Fecha** | Cualquiera; puede ser anterior a la firma (la tasación suele serlo) |
| **Importe** | Mayor que 0, en la divisa del préstamo |
| **Cómo se pagó** | **Con un cargo aparte** (de fábrica) o **Descontado de una disposición**, indicando cuál |

Hasta 100 por préstamo. No entran las comisiones de amortización ni los intereses: ya tienen su sitio, y se suman en el coste total.

La **comisión de apertura** ya escrita pasa a la lista con la fecha de la firma y «con un cargo aparte». En el alta del préstamo sigue habiendo un campo para ella, que crea el gasto; al editar, se cambia en la lista.

##### Pagado con un cargo aparte

El vínculo es **solo una relación**: no cambia la categoría, el importe ni ninguna cifra. El cargo sigue contando donde contaba.

- Un gasto admite varios movimientos (hasta 10), también abonos: una provisión de fondos de la gestoría y su devolución. Un movimiento está en un solo gasto.
- Válidos: retiradas y abonos sin instrumento, en la divisa del préstamo. No los vinculados a una cuota, disposición, amortización, depósito, traspaso o anticipo.
- **Propuesta:** un solo cargo en la cuenta de cargo, a 7 días o menos, con el importe exacto (0,01 €), que no sirva para otro gasto. Si hay varios, elige el usuario.
- **A mano:** cualquier cuenta de la divisa, a 60 días o menos.
- Se compara el importe escrito con lo pagado (cargos menos abonos). Si no coincide, se dice la diferencia y se ofrece «Usar lo pagado». No se cambia solo.
- No bloquea el movimiento. Si después cambia de importe, se ve la diferencia; si se borra, desaparece el vínculo; si pasa a traspaso o a otra cosa que no cuenta, el gasto dice «Este movimiento ya no cuenta como gasto».
- Un movimiento sin categoría sigue pendiente de categoría.

##### Descontado de una disposición

El banco entrega 99.000 de una disposición de 100.000 porque retiene 1.000. Se debe 100.000, y los 1.000 son un gasto que hoy no aparece.

Al vincular la disposición, con *D* su importe, *A* la suma de los abonos y *W* la suma de sus gastos descontados:

> gasto = mín(*W*, *D − A*)

- Cuenta en **«Comisiones bancarias»**, en la fecha del abono (el mayor, si hay varios).
- Sin vincular la disposición no cuenta: no hay movimiento al que unirlo. Se avisa en el gasto.
- Si *D − A > W*: «Faltan N € por explicar», con un botón para añadirlo como gasto descontado. Lo no explicado no se cuenta.
- Si *D − A < W*: el abono llegó con menos descuento del escrito. Se cuenta solo *D − A* y se marca.
- Añadir, cambiar o quitar un gasto descontado recalcula el vínculo. Nunca lo rompe.
- No se puede borrar una disposición que tenga gastos descontados: `E_LOAN_EVENT_HAS_COSTS`. La inicial, si deja de existir por sumar las registradas todo el capital, tampoco: `E_LOAN_LINK_CONFLICT` si está vinculada; si no, los gastos pasan a «con un cargo aparte» y se dice.

**Propuesta de disposiciones (cambia 16.3.11).** El importe buscado es *D − W*, en cualquier disposición. Si en la inicial solo encaja *D* menos una comisión de apertura que está como «con un cargo aparte» y sin vincular, también se propone, y dice antes de aceptar: «El abono llegó sin la comisión de apertura. Al aceptar, pasará a descontada».

**Cómo se guarda.** En la fila del abono en `loan_payment_link`: `fee` = gasto, `principal` = abono + gasto, `interest` = 0. En una disposición se cumple **capital − comisión = abono**; en cargos, sigue siendo la suma. El saldo de la cuenta es el del banco.

##### Ejemplo a mano

Préstamo de 100.000 €, firmado el 1 de junio. Tasación, 300 €, cargo del 15 de mayo. Comisión de apertura, 1.000 €, descontada. Notaría, 600 €, cargo del 10 de junio. Abono de 99.000 € el 1 de junio. Las cuotas, aparte.

| | Mayo | Junio |
| --- | --- | --- |
| Ingresos | 0 | 0 |
| Gastos | 300 | 1.600 (1.000 en Comisiones bancarias y 600 en la categoría de la notaría) |
| Cambio del patrimonio | −300 | 99.000 − 100.000 − 600 = −1.600 |

Gastos del préstamo: 1.900 €. Hoy, con el abono en «Entre cuentas propias», junio muestra 600 € de gasto y el patrimonio baja 1.600: faltan 1.000 por explicar.

##### Coste del préstamo

En la ficha, una tarjeta:

| Línea | De dónde sale |
| --- | --- |
| Intereses | Los del cuadro, también los cobrados al momento en amortizaciones (16.3.12) |
| Comisiones de amortización | Las de los eventos |
| Comisiones y gastos | La lista, con el importe pagado si está vinculado y el escrito si no |
| **Total** | La suma, separando **hasta hoy** y **previsto** |

Nada se cuenta dos veces: un gasto descontado entra por la lista, no por el vínculo. Una línea avisa de que es el coste calculado por Caudal y de que **no es la TAE**.

##### Pantallas

- Pestaña **«Gastos»** en el préstamo: lista con concepto, fecha, importe, cómo se pagó y columna «Movimiento», con las mismas acciones que Eventos (16.3.11). Añadir, editar y borrar.
- En Eventos, una disposición con descuentos muestra «100.000,00, de los que se descontaron 1.000,00».
- En Movimientos, etiqueta «Gasto de préstamo» con enlace. La disposición muestra la parte descontada.
- Exportación del cuadro: una tabla más con los gastos.
- El lector ve sin botones; el invitado, nada.

##### Base de datos (migración 0024)

| Tabla | Contenido |
| --- | --- |
| `loan_cost` | `loan_id` (se borra con el préstamo), `kind`, `detail`, `on_date`, `amount`, `paid` (`charged`, `withheld`), `disbursement_id` (evento; vacío con `withheld` = la inicial; siempre vacío con `charged`) |
| `loan_cost_movement` | `movement_id` (clave, se borra con el movimiento), `cost_id` (se borra con el gasto) |

`loan.opening_fee` mayor que 0 crea su gasto y la columna se queda siempre vacía. No se elimina: SQLite obligaría a rehacer `loan`, de la que cuelgan borrados en cascada, y el riesgo no compensa. Al bajar de versión, la columna recupera la suma de las comisiones de apertura; se niega, sin tocar nada, si hay otros gastos, porque se perderían.

Las dos tablas entran en la exportación de datos y en el borrado total. El detalle es texto del usuario: ni en registros, ni en auditoría, ni en direcciones, ni en MQTT.

##### Cuidado con

- `_loan_parts` exige que las partes sumen el importe y les da el signo del movimiento. En una disposición la comisión va con signo contrario: es un gasto dentro de un abono. `apply_loan_splits_counted` tiene el mismo supuesto, y `load_splits`, también.
- Las partes en divisa base: comisión = q4(b × comisión / abono) y capital = b + comisión, para que cuadre.
- Los descuentos de préstamos **no** entran como recibos repetidos ni como «Posible anual»; son de una vez. Los cargos aparte siguen las reglas de cualquier movimiento.

##### Criterios

| Nº | Criterio |
| --- | --- |
| 3.af | El ejemplo da cada cifra exacta, también en otra divisa y con dos titulares. Con la disposición vinculada, ingresos − gastos explica el cambio de patrimonio |
| 3.ag | Vincular un gasto pagado aparte no cambia ninguna cifra. Deshacer, tampoco |
| 3.ah | *W* menor, igual y mayor que *D − A*, y con varios abonos: nunca se cuenta más de lo que falta |
| 3.ai | Deuda, cuotas y cuadro son idénticos con gastos y sin ellos |
| 3.aj | El coste total coincide con la suma a mano y no repite ninguna comisión |
| 3.ak | La migración pasa cada comisión de apertura a la lista, conserva todas las filas que dependen de `loan`, y se niega a bajar en el caso dicho |
| 3.al | Sin gastos descontados, la foto de cifras no cambia por 16.3.13 |

#### 16.3.14 El presupuesto por importe total (1.1.1)

Cambia 16.3.5: donde difieran, vale esto. La estimación de 16.3.2 y el ritmo de 16.3.4 no cambian.

**Importe.** Lo que el usuario acepta de una categoría es **todo** lo de un mes normal, recibos incluidos.

> presupuesto(c, m) = importe(c) + lo que ese mes tiene de más
> lo que tiene de más = recibos(c, m) − recibos de un mes normal(c, m) + especial(c, m)

| Pieza | Regla |
| --- | --- |
| Recibos de un mes normal | Los de las series mensuales o variables, las partidas mensuales y las cuotas de los préstamos |
| **«Solo este mes»** | Un importe para un mes concreto (`month`). Sustituye al presupuesto de ese mes entero, también a lo que tiene de más |
| **«Desde este mes»** en un mes caro | Por encima de lo que tenía, sube el de todos los meses en lo mismo. Entre el de un mes normal y el de este, solo baja este. Por debajo de un mes normal, es el de todos |
| Importe por debajo de los recibos | Se acepta. El presupuesto es el importe; lo que se **espera** gastar nunca baja de lo que tiene fecha, y eso usan el cierre y Previsión |
| Categoría sin aceptar | Sigue a la propuesta, como antes |
| **Imprevistos** | Cantidad fija al mes, sin acumular |
| **Partida de un mes** | Nombre, mes e importe (`budget_one_off`), 500 como mucho. Los gastos que el usuario marca salen de su categoría **solo en el presupuesto**, también si son de otro mes: se ofrecen los de su mes y el actual, y los 40 mayores de los 6 anteriores. Acabado su mes, no se cambia; solo se puede quitar. Mientras dura el mes se espera el mayor entre su importe y lo gastado; al acabar, lo gastado |

**Una sola cifra de ahorro.** Si el presupuesto supera los ingresos esperados, titular, barra y gráfica usan el presupuesto. Si no, el ritmo. Nunca se enseñan las dos.

**Pantallas**

| Pantalla | Contenido |
| --- | --- |
| Mes | Ahorro, reparto de los ingresos, ahorro de los últimos meses, vasos del día a día y gastos fijos |
| Vaso | Lleno = gastado / presupuesto. Se derrama si pasa del 100 %. La línea discontinua es lo normal a estas alturas; no se dibuja por debajo del 42 %, donde cruzaría el texto. Un solo color: el aviso va en una etiqueta de texto |
| Gastos fijos | Las categorías en las que los recibos de un mes normal son al menos el 70 % de lo propuesto, según el mes en curso. Es la misma lista en todos los meses |
| Panel | Control, cantidad, propuestas, últimos meses y su efecto en el ahorro. Su altura no cambia al mover el control |
| Ajustar importes | Un mes normal. «Repartir el recorte» baja solo el día a día, en proporción |

**Lo que sale del mes.** Preguntas y especiales, a Gastos recurrentes. Partidas y enlaces, a `/forecast/links`, pestaña «Previsto y real». Observaciones: `price_rise` y `double_charge` a Gastos recurrentes; las demás, al Desglose de Informes. Cuotas sin vincular, a Préstamos. `/forecast/actual` y `/forecast/settle` redirigen a `/forecast/links`.

**El número del recibo.** `text_key` no usa lo que sigue a «Nº recibo», «Núm. factura», «Receipt no.» y parecidos hasta la siguiente etiqueta (referencia, mandato, concepto…), si tiene cifras. Un banco que escribe letras distintas en ese número cada mes hacía que cada recibo pareciera único y saliera como posible anual. Si antes del número no hay nada que nombre a la empresa, solo se quitan las palabras con cifras y la primera. «Transferencia», «compra», «cuota» y otras palabras así no nombran a nadie.

**Conversión (`app/budget/upgrade.py`).** Una vez, en el primer arranque; `setting.budget_version` dice por dónde va.

1. En la misma transacción: las claves viejas de uniones, descartes, partidas y respuestas pasan a la nueva, y cada mes desde el actual guarda como `month` el total que tenía. «No es recurrente» y los «No» de los recibos que ahora son uno solo se borran: se dijeron de cargos que parecían sueltos.
2. Los `month` se escriben como `total` más sus cambios. El que no se pueda escribir así, al céntimo, se queda.

Si algo falla, se anota `E_BUDGET_UPGRADE` y Caudal arranca; se vuelve a intentar en el siguiente arranque, y entretanto el presupuesto avisa de que algún recibo puede contar dos veces. Lo que el usuario cambie mientras tanto se respeta. Los meses acabados se guardan antes, con su plan y las claves de entonces. Si textos de grupos distintos acaban con la misma clave, se quedan sin grupo: no se juntan.

**Mes acabado.** `budget_month_line.total` es el presupuesto del mes, aunque sea menor que sus recibos.

**Migración 0026.** `budget_line.kind` admite `total` y `month`. Tablas `budget_one_off` (`id`, `name` de 1 a 60, `month`, `amount`, `created_at`) y `budget_one_off_movement` (`movement_id`, clave, se borra con el movimiento; `one_off_id`, se borra con la partida). Al bajar de versión se borran las dos tablas y las filas de las clases nuevas.

Rutas: `GET /budget`, `/budget/{month}`, `/budget/{month}/category/{id}`, `/budget/{month}/unexpected`, `/budget/one-offs/{id}`, `/budget/adjust`, `/forecast/links` (V); `GET /budget/one-offs/new` y `POST /budget/lines`, `/budget/{month}/amount`, `/budget/{month}/amount/alone`, `/budget/unexpected`, `/budget/one-offs`, `/budget/one-offs/{id}`, `/budget/one-offs/{id}/delete` (A). Desaparece `POST /budget/accept`.

| Nº | Criterio |
| --- | --- |
| 3.am | Convertir un presupuesto de la 1.1.0 no cambia ni un céntimo lo que tiene cada categoría aceptada en el mes actual y los 11 siguientes, tampoco si el arranque se corta a medias |
| 3.an | Recibos con letras distintas cada mes salen como un cargo mensual, también después de contestar «No» a todos |
| 3.aq | Lo que se espera nunca baja de lo que tiene fecha, con cualquier importe |
| 3.ao | Un gasto en una partida de un mes cuenta una vez, y los informes no cambian |
| 3.ap | El panel mide lo mismo con cualquier posición del control, y ningún texto se corta de 360 a 1.920 px |

#### 16.3.15 El mismo recibo con un texto que cambia (1.1.2)

Módulo puro `app/core/calc/alike.py`. La regla es general: no conoce palabras de ninguna empresa ni de ningún banco.

| Paso | Regla |
| --- | --- |
| Textos parecidos | Comparten al menos la mitad de sus palabras. Una palabra cortada (4 letras o más) es la misma |
| **Pregunta** | Mismo sentido, divisa e **importe exacto**, un cargo al mes, 3 meses completos seguidos y a 10 días o menos de su día habitual. El último, de hace 2 meses como mucho. Todos los textos tienen al menos una palabra en común |
| Dos iguales en un mes | Son dos recibos. Cada cargo va al recibo que tiene ese mes libre y el día más cercano. Con más de dos nuevos no se pregunta: es una tienda. Si los dos comparten textos («enero», «febrero»), es una sola pregunta y un grupo con dos cargos al mes |
| «Sí, es mensual» | Une los textos en un grupo de contrapartes y conserva lo contestado antes («Voy a cancelarla»). El siguiente cargo con otro texto entra solo si tiene **todas** las palabras comunes del grupo, su importe difiere un 10 % como mucho (el mismo, si solo hay una palabra común), al grupo le falta un cargo ese mes y el anterior es de hace 2 meses como mucho. Lo mismo ha de cumplirse en todos los cargos de ese texto; los anteriores a lo que se unió («junio» de hace un año) pueden tener otro importe. Primero, el del día más cercano. La tarea diaria lo guarda en el grupo |
| «No» | Los textos quedan descartados entre sí, como en Contrapartes, y no se vuelven a proponer |
| Posible anual | No se pregunta si es anual lo que tiene otro igual, con texto parecido, a uno o dos meses, ni el siguiente cargo, un 10 % distinto como mucho, de un recibo mensual ya unido o por el que se está preguntando |

**Lo que se aprende** son las respuestas del usuario; no hay pesos ni umbrales que cambien solos, y todo se ve y se deshace en
Contrapartes. Un texto que el usuario saca de un grupo no vuelve a entrar.

**Límites.** 200 textos con el mismo importe, 60 por recibo y 100.000 parejas de textos por cálculo (`TEXT_PAIR_BUDGET`), empezando
por los importes con menos textos; más allá no se dice nada. La pantalla enseña 30 preguntas. Un recibo que cambia de importe
cada mes no se pregunta: sería adivinar.

| Nº | Criterio |
| --- | --- |
| 3.ar | Tres meses del mismo importe con textos parecidos dan una pregunta y ninguna de «posible anual» |
| 3.as | Tras el «sí», el cargo siguiente con otro texto está en la serie sin preguntar; tras el «no», no se pregunta más |
| 3.at | Un cargo no entra nunca solo en un recibo que ya tiene el de ese mes, ni en el de otra empresa |

#### Criterios

| Nº | Criterio |
| --- | --- |
| 3.a | El ejemplo de 16.3.4 y al menos diez casos más hechos a mano dan la cifra exacta |
| 3.b | La suma de categorías, sin categoría e imprevistos es el total, siempre |
| 3.c | Ningún cargo cuenta dos veces: partida y serie, recibo y habitual, cuota y préstamo, paga adelantada |
| 3.d | Presupuesto y Previsión usan la misma estimación; la diferencia es exactamente el capital de los préstamos y los depósitos que vencen |
| 3.e | Con los hogares inventados se repite la comparación de métodos del diseño, y el elegido no queda peor que la media simple |
| 3.f | Un extracto sin cargar no baja el cierre ni parece ahorro |
| 3.g | Aceptar no cambia meses pasados; nada cambia sin que el usuario lo acepte |
| 3.h | Un especial visto un solo año no suma hasta que se confirma |
| 3.i | Cada observación tiene un caso que la activa y otro, justo por debajo, que no |
| 3.j | La foto solo cambia en lo declarado en 16.3.8 |
| 3.l | El ejemplo de 16.3.10 da cada cifra exacta, y también en el sentido contrario (paga primero el usuario), con dos cuentas, dos titulares y otra divisa |
| 3.m | Asignar y sacar un movimiento de un anticipo deja todas las cifras como estaban. Cerrar y reabrir, también |
| 3.n | Sin ningún anticipo, la foto de cifras no cambia por 16.3.10 |
| 3.o | Una prueba recorre todos los sitios que suman ingresos, gastos o patrimonio y comprueba que un anticipo saldado no aparece en ninguno |
| 3.k | El mes y los recurrentes cargan en menos de 1 s en caliente con el hogar de 10 años |

### 16.4 Etapa 4: carteras

**Objetivo:** que las carteras ayuden a decidir: de dónde viene la ganancia, si compensa, cuánto comprar o traspasar y qué pasa al vender.

- Los porcentajes suman 100 **en toda la cartera**, con su información y sus gráficos completos. **Fondos** por un lado y **acciones y ETF** por otro son dos grupos separados **solo a la vista**, con su subtotal.
- La **comisión del bróker** la escribe el usuario en cada cuenta de valores. El coste máximo de una venta suma impuesto estimado y comisión.

#### 16.4.1 Migración 0025

| Tabla o columna | Contenido |
| --- | --- |
| `portfolio` | `name` única, `band_points` (5), `band_ratio` (0,25), `max_sale_cost` (0), `price_buffer_pct` (0), `reference_id`, `archived_at` |
| `portfolio_position` | `portfolio_id`, `account_id`, `instrument_id`. Cada pareja de cuenta e instrumento está como mucho en una cartera |
| `portfolio_target` | `portfolio_id`, `instrument_id`, `target_pct`, `min_buy`, `fractional`, `tax_free_switch` (vacío: según país y clase), `buy_account_id` |
| `account_broker_fee` | `account_id`, `fixed`, `pct`, `minimum`, en la divisa de la cuenta |
| `instrument.annual_cost_pct` | Gastos anuales, de 0 a 20, vacío si no se sabe |
| `reference`, `reference_part` | Referencia: mezcla de instrumentos con pesos que suman 100, o tipo fijo anual |

Ajustes nuevos: `tax_estimate_pct` (vacío: sin estimación), `tax_common_regime` (sin contestar), `repurchase_months_listed` (2), `repurchase_months_unlisted` (12), `prior_losses` (por titular y año: una pérdida solo la aprovecha quien la tuvo), `deposit_guarantee_limit` (100.000), `concentration_limit_pct` (vacío).

#### 16.4.2 Carteras propias

- Una cartera reúne posiciones de varias cuentas. Al empezar se propone una por cada cuenta de valores, y el usuario la crea con un botón.
- **Grupos a la vista:** «Fondos» (`fund`); «Acciones y ETF» (`stock`, `etf`, `etc`); «Otros» (`bond`, `pension_plan`, `other`), solo si hay. Subtotal por grupo y total de la cartera. Peso y objetivo, siempre sobre el total.
- Objetivos: todos vacíos o suma exacta de 100,00. Se puede poner objetivo a un instrumento que aún no se tiene, con su cuenta de compra.
- La pantalla de una cartera da invertido, valor, plusvalía, rentabilidad y la gráfica de valor, como la de una cuenta.
- La pantalla Carteras actual se queda como está y pasa a ser la pestaña «Posiciones». Se añaden «Mis carteras» e «Informes».
- El motor gana el ámbito `PORTFOLIO`: las posiciones elegidas, con peso 1. Una compra es entrada y una venta o un dividendo, salida. Las comisiones sin instrumento de una cuenta van en línea aparte si toda la cuenta está en la cartera.

#### 16.4.3 Los siete informes

Ámbito a elegir: todo, una cartera, un titular o una entidad. Primero la respuesta en una frase, luego el gráfico y después la tabla. Si falta un dato, no hay cifra: se dice qué falta y dónde ponerlo.

**1. Resultado.** Ganancia de cada posición en el periodo = valor final − inicial − entradas + salidas, con lo vendido y los dividendos. La suma, menos las comisiones sin instrumento, da el total del ámbito exacto. Efecto divisa aparte, día a día: con *V* en la divisa del instrumento y *c* su cambio, efecto divisa = Σ V(t−1) × (c(t) − c(t−1)), y el resto es del instrumento; la suma de los dos es la ganancia. Al lado, TWR («el fondo») y XIRR («tu dinero»).

**2. Comparación.** Cada entrada o salida de la cartera va a la referencia en su misma fecha y con su precio de ese día. Una mezcla se reajusta el primer día con precio de cada año. Un tipo fijo capitaliza por días sobre 365. Sin precio en los 7 días anteriores a un movimiento, no se calcula. Si una retirada supera lo que habría en la referencia, se avisa y se compara hasta esa fecha. Se dan juntas rentabilidad y peor caída. Avisa si un fondo de la referencia es de reparto. No hay referencia de fábrica.

Ejemplo: 1.000 € a precio 10, 500 € a 12,5 y −300 € a 12: 100 + 40 − 25 = 115 participaciones. A 13 €, 1.495,00 €.

**3. Reparto.** Apartados 16.4.4 y 16.4.5.

**4. Venta y traspaso.** Para un importe, desde cada posición: participaciones, coste FIFO, plusvalía y comisión, y lo realizado en el año antes y después. No toca los datos.

**5. Costes.** Gastos anuales escritos × valor, más comisiones registradas en los últimos 12 meses. Aviso fijo: los gastos ya están restados en la rentabilidad. Proyección a 10 años con el rendimiento que escriba el usuario.

**6. Caídas.** Sobre el índice TWR, nunca sobre el valor, que las aportaciones taparían. Peor caída con fecha de máximo, mínimo y recuperación; distancia al máximo; equivalente en euros de hoy; y «si las acciones cayeran un N %». Con menos de un año, solo lo último.

**7. Concentración.** Peso por instrumento, entidad, clase y divisa de cotización, destacando lo que pase del límite. Garantía de depósitos: efectivo y depósitos por titular (según su porcentaje) y entidad, frente al límite; los fondos no suman. Avisa de que dos entidades del mismo grupo pueden compartir garantía y Caudal no lo sabe.

**Portada «Revisión»:** las siete respuestas en una frase, imprimible en una hoja.

#### 16.4.4 Comprar

Datos: importe, valores actuales y objetivos.

1. **Llenar primero lo más bajo:** se busca el nivel *L* tal que Σ máx(0, L × objetivo − valor) = importe. Cada posición recibe lo que le falta para ese nivel. En una cartera vacía sale el reparto exacto.
2. **ETF y acciones** sin fracciones: participaciones = suelo((importe − comisión) / precio). El precio se aumenta antes con el margen, si lo hay.
3. Lo que sobra se reparte entre los fondos con la misma regla, dejando fijos los ETF. Sin fondos, queda en efectivo y se dice.
4. Por debajo de la compra mínima, esa posición recibe 0 y se repite el cálculo sin ella.
5. Si la comisión pasa del 1 % de la orden, se propone esperar y juntar aportaciones.
6. Importe repartido + comisiones + efectivo sobrante = importe, al céntimo.

Ejemplo: 2.000 €, comisión de 3 €, ETF a 62,50 €.

| Posición | Objetivo | Hoy | Nivel | Compra final | Después |
| --- | --: | --: | --: | --: | --: |
| Fondo A | 50 | 5.200 | 800,00 | 813,75 | 6.013,75 |
| Fondo B | 20 | 2.300 | 100,00 | 105,50 | 2.405,50 |
| ETF C | 20 | 1.500 | 900,00 | 14 part. = 875,00 + 3,00 | 2.375,00 |
| Fondo D | 10 | 1.000 | 200,00 | 202,75 | 1.202,75 |

#### 16.4.5 Rebalancear

- **Margen:** la menor de `band_points` y `band_ratio` × objetivo. Dentro del margen no se propone nada. El límite exacto está dentro.
- **Orden fijo:** 1.º, con la próxima aportación, si basta; 2.º, con traspasos entre fondos; 3.º, vendiendo ETF, solo si el usuario lo pide.
- **Aportación desmedida:** si la que haría falta pasa de lo que vale la cartera, no se da la cifra y se pasa a los traspasos. La pantalla solo dice que los fondos vuelven a sus objetivos si después no queda nada fuera del margen.
- **Traspasos:** los ETF y acciones se quedan como están y los fondos se reparten el resto según sus objetivos. Se casa el mayor sobrante con el mayor hueco, una y otra vez. Solo entre fondos con los mismos titulares y porcentajes, y solo si se pueden traspasar sin tributar.

Ejemplo: A 7.000 (objetivo 50), B 1.000 (20), ETF C 1.500 (20), D 500 (10). A se desvía 20 puntos, con margen 5; D, 5 puntos con margen 2,5; el ETF, 5, justo en su margen. Los fondos se reparten 8.500: A 5.312,50; B 2.125,00; D 1.062,50. Traspasos: de A a B, 1.125,00; de A a D, 562,50.

- **Venta de un ETF:** se enseñan «dejarlo» y «vender» lado a lado, con plusvalía, impuesto estimado, comisión y desviación. Coste = impuesto + comisión de venta + comisión de la compra siguiente. Si pasa del máximo del usuario, no se propone. Con plusvalía y sin porcentaje escrito, el impuesto no se conoce: se dice y tampoco se propone.

#### 16.4.6 Fiscalidad

Comprobado el 27 de diciembre de 2026. Hay que volver a leer las fuentes al programar.

| Regla | Qué hace Caudal | Fuente |
| --- | --- | --- |
| Traspaso entre fondos registrados en la CNMV: no tributa entonces; los ETF, fuera | España: `fund` sí, resto no; se corrige por posición | Guía de fiscalidad de fondos de la CNMV, 2026 |
| Orden de compra (FIFO) por contribuyente | El manual de la AEAT habla de los valores «adquiridos en primer lugar por el contribuyente», sin citar cuentas. Que se junten todas las cuentas es una **deducción**, no una frase literal | Manual de Renta 2025, pérdidas que no se computan |
| Clases distintas de un mismo fondo; valores en solitario y compartidos | Según fuentes secundarias que citan consultas de la DGT, no se mezclan entre sí. Sin comprobar en el original | — |
| Recompra tras vender con pérdidas | 2 meses si cotiza, 1 año si no; ajustable. La guía de la CNMV habla de dos meses también para fondos: se explica la duda | Mismo manual y guía |
| Pérdidas | Contra ganancias del año; luego, hasta el 25 % de intereses y dividendos; el resto, 4 años | Ayuda de Renta 2025 |

- **FIFO entre cuentas (decisión):** Caudal conserva su orden por cuenta, que no se cambia. Si los mismos titulares tienen el mismo instrumento en varias cuentas, la simulación da **las dos plusvalías**, «orden de esta cuenta» y «orden de todas tus cuentas», y avisa de que Hacienda puede exigir la segunda. Ejemplo: 10 participaciones compradas a 10 en la cuenta 1 y, después, 10 a 20 en la cuenta 2; vender 10 a 30 desde la 2 da 100 por cuenta y 200 en conjunto.
- La cuenta de pérdidas solo sale con país España y si el usuario confirma que está en régimen común. Ejemplo: pérdida 800, ganancias 300, intereses y dividendos 400: compensa 300 y 100, y quedan 400.
- Otro país: cada cambio se trata como venta y compra, sin ventajas.
- **Nunca** se dice que sea el impuesto a pagar, ni «compra», «vende», «compensa» o «conviene», ni se usan rojo y verde como nota. Planes de pensiones, fuera de la simulación.

#### 16.4.7 Rutas

`GET /portfolios`, `/portfolios/{id}`, `/portfolios/reports`, `/portfolios/reports/{report}` y sus JSON y exportación (V). Alta, edición, posiciones, objetivos, comisión, gastos y referencias (A). Las simulaciones llevan importes: van por `POST` sin escritura (`writes=False`), con nivel V, y nunca en la dirección.

#### 16.4.8 Módulos

| Módulo | Qué hace |
| --- | --- |
| `app/core/calc/{attribution,benchmark,costs,drawdown,concentration}.py` | Los informes que miran atrás, puros |
| `app/core/calc/{allocation,sale}.py` | Comprar, rebalancear, simular una venta y usar una pérdida, puros |
| `app/portfolios/service.py` | Carteras, posiciones, objetivos, comisiones, gastos anuales y referencias |
| `app/portfolios/planning.py` | Une precios, lotes, titulares y ajustes con el segundo grupo |
| `app/portfolios/analysis.py` | Lo mismo con el primero, y la portada |
| `app/portfolios/types.py`, `settings.py` | Lo que dicen los informes y los ajustes |

El ámbito `PORTFOLIO` lleva en su referencia las posiciones y su peso, «cuenta:instrumento:peso». El peso es 1, salvo en un informe por titular, que usa su porcentaje de la cuenta. La base de datos no interviene.

#### 16.4.9 Históricos de precios desde un fichero

Para cuando el proveedor de precios no da los antiguos: el usuario descarga el histórico de otra web y lo carga.

- Se sube desde la pantalla del instrumento, de donde salen el instrumento y la divisa: el fichero no los trae. Vista previa antes de guardar.
- De fábrica solo rellena los días sin precio. Sustituir los que vinieron de un proveedor es una opción. Los precios puestos a mano no se tocan nunca.
- Si en los días comunes el precio no se parece al que ya hay, se avisa: puede ser otro instrumento u otra divisa.
- Lo lee un perfil `kind: prices`, como cualquier otro fichero: no hay un lector por web. Un perfil de precios puede no traer el identificador del instrumento; entonces solo sirve desde esa pantalla.
- El perfil se reconoce por la cabecera exacta. Con otra cabecera no se adivina nada: se dice y se ofrece crear un perfil de precios.
- El catálogo trae dos perfiles de Investing.com, en español y en inglés, porque «45,120» es 45,12 en uno y 45.120 en el otro. Las muestras son inventadas.
- Se admiten precios con fecha de fin de semana. Un número o una fecha que se pueda leer de dos maneras se rechaza.
- Caudal no se conecta a esas webs.

#### 16.4.10 Criterios

| Nº | Criterio |
| --- | --- |
| 4.a | Los ejemplos de este documento dan la cifra exacta |
| 4.b | Resultado: la suma de posiciones y comisiones es el total del motor, y divisa más instrumento es la ganancia, con cualquier libro generado al azar |
| 4.c | Comprar y rebalancear: nada negativo, todo suma el importe, ETF en enteros, y repetir el rebalanceo con el resultado no propone más traspasos |
| 4.d | La venta simulada coincide con la plusvalía que da el motor si se registra esa venta |
| 4.e | Ninguna simulación escribe en la base de datos |
| 4.f | Los traspasos solo unen fondos de los mismos titulares y conservan coste y fecha |
| 4.g | Sin porcentaje escrito no aparece ninguna cifra de impuesto |
| 4.h | Los grupos solo cambian la vista: pesos y gráficos son de toda la cartera |
| 4.i | La foto de cifras no cambia |
| 4.j | Cada informe carga en menos de 2 s en caliente con el hogar de 10 años |
| 4.k | Una prueba busca en los textos de los dos idiomas las palabras prohibidas de 16.4.6 |

### 16.5 Etapa 5: copia cifrada y restauración

El formato, las comprobaciones y el cambio de instalación están en `docs/BACKUP.md`; las amenazas, en
`docs/THREAT_MODEL.md` §4.14; las rutas, en §9.

### 16.6 Etapa 6: cierre

- **Español primero.** Portada (`README.md`), ficha y documentación del add-on, su registro de cambios y los índices del
  manual van en español y después en inglés. `README.en.md` es la portada en inglés. El código, los commits y
  `CHANGELOG.md` siguen en inglés.
- **Estable.** El add-on deja de llevar la marca `experimental` porque el ensayo de actualización desde la 1.0.2 sale bien.

| Nº | Criterio |
| --- | --- |
| 6.a | Cada pantalla y botón nuevo está en el manual, en los dos idiomas, y los textos coinciden con los de la aplicación |
| 6.b | Ningún dato real, nombre de persona ni enlace a conversaciones en el repositorio |
| 6.c | Actualizar desde la 1.0.2 conserva todas las cifras, salvo la estimación de Previsión y el ahorro mensual de la proyección (§16.3.8), y la cuota tras una carencia posterior a la firma |
| 6.d | Cero hallazgos críticos o altos abiertos |
| 6.e | Los criterios de las etapas 1 a 5 vuelven a cumplirse en la rama final |
