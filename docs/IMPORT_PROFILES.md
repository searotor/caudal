# Perfiles de importación — esquema versión 1

> Cerrado en la fase 0 (2026-12-19) por el agente `arquitecto`. Incorpora los requisitos de
> `docs/THREAT_MODEL.md` (§ 4.1, § 4.2: SUB-*, PER-*). El agente `seguridad` lo revisa de nuevo
> antes de implementarlo (fase 3).
>
> **Revisión del 2026-12-20** (respuestas del mantenedor; v1 aún no está publicada, así que
> sigue siendo `schema: 1` sin migración): se añaden `kind: prices` (§ 16), el campo
> `counterparty` (§ 9) para la categorización de ingresos y gastos (`SPEC.md` 5.10), y se
> admiten perfiles de entidades reales en el catálogo comunitario `profiles/community/`
> (`SPEC.md` 6.5). Los perfiles de `demo/profiles/` siguen siendo solo de formatos inventados.
> Alineado el mismo día con THREAT_MODEL (PRE-T5, PER-T4, COM-*, INC-I2): saltos de precio
> importados en `needs_review`, `prices` solo con columnas, requisitos de los perfiles
> comunitarios (§ 17 bis) y enmascarado de IBAN en `description` y `counterparty` (§ 9).
>
> **Pendiente de validar con ficheros reales.** Durante la fase 0 no había ficheros reales
> disponibles (`private/` no existía en el equipo de trabajo), así que el esquema se ha diseñado
> para cubrir de forma genérica las variantes habituales de extractos bancarios, ficheros de
> operaciones de gestoras y brókeres e informes de posición europeos. El mantenedor (o el agente
> `importacion` trabajando en local) debe comprobar cada formato real contra este esquema e
> informar solo de «cabe» o «no cabe: falta la capacidad X», **sin copiar cabeceras, valores ni
> estructura**. Lo que falte se añade como nueva capacidad genérica, con un ejemplo inventado,
> antes de cerrar la fase 3 (decisión 15 de `SPEC.md`, tarea de la fase 3).

Un perfil describe cómo convertir un fichero tabular en movimientos (`transactions`), en una
instantánea de posiciones (`positions`), en líneas de un extracto de cuenta (`cash`) o en una
serie de precios (`prices`). Es **declarativo**: no contiene código, expresiones, expresiones
regulares, rutas ni URL. El usuario lo crea con el asistente de la interfaz o lo añade desde el
catálogo comunitario; se guarda en la base de datos y se exporta o importa como YAML. Los de
`demo/profiles/` usan solo formatos inventados. Los perfiles de entidades reales solo entran en
el repositorio por el catálogo comunitario (`profiles/community/`, `SPEC.md` 6.5), aportados por
contribuidores, con una muestra inventada, validación en CI y revisión; dentro de la aplicación
siempre entran sin verificar (§ 17 bis). **Los perfiles de los formatos reales del mantenedor no
entran en el repositorio** (decisión del mantenedor, 2026-12-20), y ningún perfil del repositorio
se redacta a partir de los ficheros de `private/`; los agentes no escriben perfiles comunitarios.

## 1. Modelo de procesamiento

1. **Fichero** → tipo detectado por contenido; tiene que coincidir con `file.type`.
2. **Hojas** → `file.sheets` elige una o varias hojas (XLS/XLSX) o tablas (HTML). En CSV hay una
   sola hoja.
3. **Tabla** → en cada hoja (en todos los `kind`, también `prices`), `table` localiza la cabecera (fila fija, búsqueda por contenido o
   ninguna), el principio y el final de los datos, y los bloques si hay varias tablas seguidas.
4. **Metadatos** → `metadata` toma valores de celdas fuera de la tabla (fecha del informe,
   referencia de cuenta, divisa) y los aplica a todas las filas de la hoja o del bloque.
5. **Registros** → cada fila de datos que no se ignora ni es de sección se convierte en un
   registro con los campos de `columns`, después de aplicar `sections` y `fill_down`.
6. **Interpretación** → números, fechas, signos (`amount`, `units`) y tipos (`types`).
7. **Validación de fila** → campos obligatorios, signos frente al tipo, escalas y rangos.
   Cada problema es un error con código, hoja, fila y campo.

## 2. Normalización de texto

Antes de comparar cualquier texto (cabeceras, reglas, `match`, `ignore_rows`, alias), los dos lados
se normalizan así: Unicode NFC, se quita el BOM, se sustituyen los espacios no separables por
espacios, se recortan los extremos, se reducen los espacios repetidos a uno y se pasa a minúsculas
con `casefold`. **Los acentos sí cuentan** (también en las reglas de tipo: «Suscripción» no
encaja con «SUSCRIPCION»). Las comparaciones son siempre literales: igualdad,
prefijo (`starts_with`) o contención de subcadena (`contains`). No hay comodines ni expresiones
regulares.

## 3. Estructura del perfil

Claves de primer nivel (cualquier otra invalida el perfil):

| Clave | Tipo | Obligatoria | Descripción |
| --- | --- | --- | --- |
| `schema` | entero | sí | Versión del esquema. En este documento, `1`. |
| `name` | texto 1–80 | sí | Nombre único del perfil. |
| `kind` | `transactions` \| `positions` \| `cash` \| `prices` | sí | Qué produce el perfil. |
| `description` | texto ≤ 500 | no | Nota libre. |
| `match` | objeto | no | Criterios para proponer el perfil al subir un fichero (§ 4). |
| `file` | objeto | sí | Tipo, codificación y hojas (§ 5). |
| `table` | objeto | sí | Cabecera, inicio, final, orden y bloques (§ 6). |
| `metadata` | objeto | no | Valores tomados fuera de la tabla (§ 7). |
| `columns` | objeto | sí | Campo canónico → localizador (§ 8 y § 9). |
| `formats` | objeto | no | Números y fechas (§ 10). |
| `amount` | objeto | no | Signo del importe (§ 11). Prohibido en `positions` y `prices`. |
| `units` | objeto | no | Signo de las participaciones (§ 11). Prohibido en `cash` y `prices`. |
| `types` | objeto | según `kind` | Clasificación en tipos de movimiento (§ 12). Obligatorio en `transactions`, opcional en `cash` y prohibido en `positions` y `prices`. |
| `ignore_rows` | lista ≤ 50 | no | Filas que se descartan (§ 13). |
| `skip_if_empty` | lista de campos | no | Filas que se saltan si falta alguno de estos campos (§ 13). |
| `fill_down` | lista de campos | no | Campos que heredan el valor de la fila anterior si están vacíos (§ 13). |
| `sections` | objeto | no | Filas de sección que fijan un campo para las siguientes (§ 13). |
| `dedupe` | lista de campos | no | Campos de la clave de duplicados (§ 14). Prohibida en `positions` y `prices` (en `prices` la clave es siempre instrumento y fecha). |
| `transfers` | objeto | no | Emparejamiento de traspasos; solo en `transactions` (§ 15). |
| `positions` | objeto | no | Opciones de `kind: positions` (§ 16). |
| `cash` | objeto | no | Opciones de `kind: cash` (§ 16). |
| `prices` | objeto | no | Opciones de `kind: prices` (§ 16). |

Cada bloque de opciones (`positions`, `cash`, `prices`) solo se admite con su `kind`.

## 4. `match`

| Clave | Tipo | Obligatoria | Descripción |
| --- | --- | --- | --- |
| `headers` | lista ≤ 30 de texto ≤ 200 | no | Todas tienen que estar entre los nombres de columna de la cabecera detectada (tras fusionar, si hay varias filas). |
| `cells` | lista ≤ 5 | no | Cada elemento: `row` (1–200), `column` (1–200) y exactamente uno de `equals` o `starts_with`. Se comprueba en la primera hoja seleccionada. |

Un perfil se **propone** si está verificado (§ 17 bis), el tipo de fichero coincide y se cumplen
todos los criterios. `match` nunca decide: el usuario confirma siempre qué perfil se aplica. Sin
`match`, el perfil solo se usa si el usuario lo elige. Nunca se usa el nombre del fichero.
Si ninguno del tipo del fichero encaja, se ofrece **adaptar** los de otro tipo que encajarían
(§ 17 ter).

## 5. `file`

| Clave | Tipo | Obligatoria | Valores y valor por defecto |
| --- | --- | --- | --- |
| `type` | enum | sí | `csv`, `xls`, `xlsx`, `html_table` (tabla HTML guardada como `.xls` o `.html`). |
| `encoding` | enum | no | Solo `csv` y `html_table`: `utf-8` (por defecto), `utf-8-sig`, `utf-16`, `cp1252`, `iso-8859-1`, `iso-8859-15`. |
| `delimiter` | enum | no | Solo `csv`: `","` (por defecto), `";"`, `"\t"`, `"\|"`. |
| `quote` | enum | no | Solo `csv`: `'"'` (por defecto), `"'"`, `none`. |
| `sheets` | objeto | no | Exactamente una clave: `index` (entero ≥ 1; por defecto `{index: 1}`), `name` (texto, igualdad normalizada), `name_starts_with` (texto) o `all: true`. En `html_table`, cada `<table>` es una hoja numerada en orden de aparición y solo valen `index` y `all`. Con varias hojas, todas se procesan con la misma `table` y los mismos `metadata`, que se evalúan por hoja. Máximo 50 hojas. |

## 6. `table`

| Clave | Tipo | Obligatoria | Descripción |
| --- | --- | --- | --- |
| `header` | objeto o `none` | sí | Ver abajo. `none` = sin cabecera; las columnas solo se pueden localizar por `index`. |
| `data_offset` | entero 0–20 | no | Filas que se saltan entre la última fila de cabecera y la primera de datos (por defecto 0). |
| `end` | objeto | no | Final de la tabla. Por defecto, la última fila no vacía de la hoja o del bloque. |
| `order` | `ascending` \| `descending` \| `unknown` | no | Orden cronológico de las filas (por defecto `unknown`). Determina `seq` dentro de un día y permite comprobar saldos. |
| `blocks` | objeto | no | Varias tablas con la misma estructura, una detrás de otra, en la misma hoja. |

`header` (objeto):

| Clave | Tipo | Obligatoria | Descripción |
| --- | --- | --- | --- |
| `row` | entero 1–200 | uno de `row` o `find`, salvo con `blocks` (ninguno) | Primera fila de cabecera (base 1, contando todas las filas físicas de la hoja). |
| `find` | objeto | ídem | `contains_all`: lista (1–10) de textos que deben aparecer como celdas completas en la fila; `within_rows`: 1–200 (por defecto 50). La primera fila que cumple es la primera fila de cabecera. Sirve cuando el bloque de metadatos tiene una longitud variable. |
| `rows` | entero 1–4 | no | Número de filas de cabecera (por defecto 1). |
| `fill` | `right` \| `none` | no | Con `rows > 1`, cómo se tratan las celdas vacías de las filas superiores (por defecto `right`). |

**Cabeceras de varias filas (fusión)**: con `rows: k > 1`, en cada fila de cabecera salvo la
última, una celda vacía toma el valor de la celda no vacía más próxima a su izquierda en esa
misma fila (`fill: right`; así se representan las celdas combinadas). El nombre de cada columna es
la unión con `" / "` de sus partes no vacías, de arriba abajo, ya normalizadas. Ejemplo
inventado:

```
fila 1: |  (vacía)  | Movement |  (vacía) | Balance |
fila 2: | Date      | Charge   | Payment  | (vacía) |
→ nombres: "date", "movement / charge", "movement / payment", "balance"
```

El asistente nombra las columnas con esta misma regla (`fill: right`), con el texto tal como está
en el fichero. Propone dos filas cuando la fila superior es la única que titula alguna columna con
datos; el usuario puede cambiar la fila inicial y el número de filas.

`end` (objeto; claves combinables):

| Clave | Tipo | Descripción |
| --- | --- | --- |
| `at` | `last_row` \| `first_empty_row` | `first_empty_row`: la tabla termina en la primera fila totalmente vacía. |
| `before` | condición estructural | La tabla termina justo antes de la primera fila que cumple la condición (p. ej. una fila de totales). |
| `skip_footer_rows` | entero 0–50 | Filas que se descartan al final, después de aplicar lo anterior. |

**Condición estructural** (se usa en `end.before`, `blocks.start` y `sections`): `column` (entero
1–200 o `any`) y exactamente uno de `equals`, `starts_with` o `contains` (texto ≤ 200).

`blocks` (objeto):

| Clave | Tipo | Obligatoria | Descripción |
| --- | --- | --- | --- |
| `start` | condición estructural | sí | Fila que abre cada bloque. |
| `header_offset` | entero 0–10 | sí | La primera fila de cabecera del bloque está `header_offset` filas por debajo de la fila de inicio (0 = es la propia fila). `header.rows`, `header.fill` y `data_offset` se aplican igual; `header.row` y `header.find` no se admiten con `blocks`. |
| `capture` | objeto | no | Campo → `{column: entero, strip_prefix?: texto, strip_suffix?: texto}`: valores tomados de la fila de inicio que se aplican a todas las filas del bloque (p. ej. `account_ref`). |

Cada bloque termina en la fila anterior al siguiente inicio o donde indique `end`. Máximo 500
bloques por hoja.

## 7. `metadata`

Valores que no están en la tabla. Campos admitidos: `as_of`, `account_ref`, `currency`, `isin`,
`ticker`, `other_code`, `name`. Si un campo aparece en `metadata` y en `columns`, prevalece la
columna cuando la celda no está vacía.

Cada valor es un **localizador de metadatos**, con exactamente una de estas formas:

| Forma | Descripción |
| --- | --- |
| `{cell: {row: r, column: c}}` | Celda fija (base 1). |
| `{label: {equals \| starts_with: texto}, take: right \| below \| same, distance: 1–10, within_rows: 1–200}` | Busca la primera celda que cumple la condición en las primeras `within_rows` filas (por defecto 50) y toma la celda situada `distance` posiciones a su derecha o debajo (por defecto 1). Con `take: same` se toma la propia celda, a la que se quita el texto de la etiqueta (exige `starts_with`). |
| `{sheet_name: true}` | Nombre de la hoja (solo XLS y XLSX). |
| `{const: texto}` | Valor fijo (p. ej. una divisa). |

Todas las formas admiten `strip_prefix` y `strip_suffix` (texto literal ≤ 50) y, en `isin`,
`extract: isin` (§ 8).

## 8. Localizadores de columna

Cada entrada de `columns` es una de estas formas:

| Forma | Descripción |
| --- | --- |
| `"Nombre"` | Columna cuyo nombre normalizado es igual. Si hay varias, error salvo que se use `occurrence`. |
| `{header: "Nombre", occurrence: n}` | La n-ésima columna (1–10) con ese nombre. |
| `{header_starts_with: "Prefijo"}` | La única columna cuyo nombre empieza por el prefijo (útil cuando la cabecera incluye una fecha variable). Si hay cero o más de una, error. |
| `{index: n}` | Columna n (1–200, base 1). Es la única forma válida con `header: none`. |
| `{const: texto}` | Valor fijo para todas las filas. Solo en `currency`, `price_currency`, `type` y `account_ref`. |
| `{join: [localizador, …], separator: texto}` | Une 2–5 columnas con el separador (≤ 3 caracteres, por defecto un espacio), omitiendo las vacías. Solo en `description` y `name`. |

Modificadores opcionales en las formas de columna: `strip_prefix` y `strip_suffix` (texto literal
≤ 50) y, solo en el campo `isin`, `extract: isin`, que busca dentro del texto la primera secuencia
de 12 caracteres con forma y dígito de control de ISIN válidos. Es una función fija del código,
no un patrón del usuario.

## 9. Campos canónicos por tipo de perfil

Tipos: *texto* (≤ 4 096 caracteres en la celda; se recorta a la longitud de la columna de destino
y se marca con un aviso; se normaliza a NFC, se eliminan los caracteres de control C0 y C1 salvo
el tabulador, y en la vista previa se marcan los caracteres bidireccionales), *fecha* (§ 10), *número* (§ 10), *divisa* (ISO 4217 o símbolo de una
lista cerrada: `€`→EUR, `$`→USD, `£`→GBP, `CHF`).

| Campo | Tipo | `transactions` | `positions` | `cash` | `prices` | Notas |
| --- | --- | --- | --- | --- | --- | --- |
| `date` | fecha | **obligatorio** | — | **obligatorio** | **obligatorio** | Fecha de la operación o del precio. |
| `value_date` | fecha | opcional | — | opcional | — | Fecha valor (informativa). |
| `as_of` | fecha | — | **obligatorio**¹ | — | — | Fecha de la instantánea. |
| `type` | texto | opcional² | — | opcional² | — | Texto que clasifica `types` (si `types.source: type`). |
| `description` | texto | opcional | opcional | opcional | — | Concepto (≤ 200 tras recortar, con `W_TEXT_TRUNCATED`; `SPEC.md` 4.2). Toda secuencia con forma de IBAN se guarda como `…` y sus 4 últimos caracteres (THREAT_MODEL INC-I2). |
| `counterparty` | texto | opcional | — | opcional | — | Ordenante o beneficiario (≤ 120 tras recortar, con `W_TEXT_TRUNCATED`). Un IBAN se guarda solo como `…` y sus 4 últimos caracteres. Solo se guarda y se usa en las reglas de categorización (`SPEC.md` 5.10); no interviene en `types` ni en la resolución de cuentas. Admite `join`. |
| `external_id` | texto | opcional | — | opcional | — | Referencia de la entidad; mejora la deduplicación. |
| `account_ref` | texto | opcional³ | opcional³ | opcional³ | — | Se resuelve con `account_alias`. |
| `isin` | texto | uno de los cuatro⁴ | uno de los cuatro⁴ | — | opcional⁹ | Se valida el dígito de control. |
| `ticker` | texto | ⁴ | ⁴ | — | ⁹ | |
| `other_code` | texto | ⁴ | ⁴ | — | ⁹ | |
| `name` | texto | ⁴ | ⁴ | — | ⁹ | Se resuelve con `instrument_alias`. |
| `units` | número | según el tipo⁵ | uno de `units` o `value` | — | — | |
| `price` | número | opcional | opcional | — | **obligatorio** | En la divisa del instrumento; en `prices`, > 0 (`E_RANGE` si no). |
| `price_currency` | divisa | opcional | opcional | — | — | |
| `price_date` | fecha | — | opcional | — | — | |
| `amount` | número | opcional⁶ | — | **obligatorio**⁷ | — | Importe de la operación. |
| `debit` / `credit` | número | con `amount.mode: debit_credit` | — | con `amount.mode: debit_credit` | — | Sustituyen a `amount`. |
| `currency` | divisa | opcional⁸ | opcional⁸ | opcional⁸ | opcional¹⁰ | Divisa de `amount`, de `value` o del precio. |
| `amount_base` | número | opcional | — | — | — | Importe ya convertido a la divisa base. |
| `fee` | número | opcional | — | — | — | Valor absoluto; incluido en `amount`. |
| `tax` | número | opcional | — | — | — | Valor absoluto; incluido en `amount`. |
| `transfer_ref` | texto | opcional | — | — | — | Referencia común a las dos patas de un traspaso. |
| `value` | número | — | uno de `units` o `value` | — | — | Valor de la posición. |
| `cost` | número | — | opcional | — | — | Coste declarado (informativo; en la posición de apertura de `SPEC.md` 6.3, coste del lote). |
| `balance` | número | — | — | opcional | — | Saldo tras la línea; activa la comprobación de saldos. |

1. Desde `columns`, desde `metadata` o, si no se mapea, lo indica el usuario al subir el fichero.
2. Obligatorio si alguna regla de `types` usa `source: type`.
3. Si no se mapea, el usuario elige la cuenta al subir el fichero.
4. Al menos uno de `isin`, `ticker`, `other_code` o `name` (en `positions`, salvo en las filas de caja).
5. Obligatorio en filas de tipo `buy`, `sell`, `transfer_in` y `transfer_out`.
6. Si falta en una fila que lo necesita y hay `units` y `price`, se calcula `units × price`
   (cuantizado a 4 decimales) con el aviso `W_AMOUNT_COMPUTED`. En traspasos, el importe del
   fichero se toma como valor de mercado (precio = \|amount\| / \|units\| si no se mapea `price`)
   y el movimiento se guarda con `amount = 0`.
7. O `debit` y `credit`.
8. Desde `columns`, desde `metadata` o, por defecto, la divisa de la cuenta de destino.
9. Uno de `isin`, `ticker`, `other_code` o `name`, desde `columns` o desde `metadata`
   (ficheros con el histórico de un solo instrumento y su ISIN en la cabecera). Sin ninguno, el
   perfil solo se usa desde la pantalla del instrumento (§ 16).
10. Si se mapea, tiene que coincidir con la divisa del instrumento (`E_CURRENCY`); si no, se usa
    la del instrumento.

**Campos que el tipo de movimiento no admite.** Tras clasificar la fila (§ 12), los campos con
valor que ese tipo no admite según `SPEC.md` 4.3 **se descartan con el aviso
`W_FIELD_IGNORED`** (fila y campo) y no se intentan resolver: por ejemplo, `units` en un
`dividend`, o `isin`/`name` en una `contribution` o una `withdrawal` (no se busca ni se crea
ningún instrumento). Un campo obligatorio para el tipo que falta sigue dando `E_REQUIRED`.

## 10. `formats`

| Clave | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `date` | lista 1–4 de texto | `["%Y-%m-%d"]` | Formatos que se prueban en orden. Directivas admitidas: `%d %m %Y %y %b %B %H %M %S`; literales admitidos: espacio, `/ - . , : T`. Cualquier otra directiva o carácter invalida el perfil. El formato solo se pasa a un analizador de fechas; **nunca se usa como plantilla** (`str.format`, `%` ni Jinja). La hora se lee y se descarta. `%y`: 00–68 → 20xx, 69–99 → 19xx. |
| `month_names` | `en` \| `es` | `en` | Idioma de `%b` y `%B` (tablas cerradas en código; sin depender de la configuración regional del sistema). |
| `excel_serial_dates` | booleano | `false` | Acepta números de serie de fecha de Excel (sistema 1900) en celdas numéricas de fecha. |
| `decimal` | `"."` \| `","` | `"."` | Separador decimal de las celdas de texto. |
| `thousands` | `none` \| `"."` \| `","` \| `" "` \| `"'"` | `none` | Separador de miles. `" "` incluye el espacio no separable y el estrecho. Debe ser distinto de `decimal`. |
| `negative` | lista de `leading_minus`, `trailing_minus`, `parentheses` | `[leading_minus]` | Formas de signo negativo aceptadas. `leading_minus` acepta también `+` y el signo menos Unicode. |
| `strip` | lista ≤ 5 de texto ≤ 5 | `[]` | Textos literales que se quitan antes de leer el número (símbolos de divisa, `%`). |
| `empty_values` | lista ≤ 5 de texto ≤ 10 | `[]` | Textos que equivalen a celda vacía (p. ej. `"-"`). |

**Lectura de números**: a una celda numérica nativa (XLS/XLSX) no se le aplican `decimal` ni
`thousands`. En XLSX se convierte a `Decimal` el texto literal guardado en el fichero, sin pasar
por coma flotante. En XLS (binario), donde el valor es de coma flotante, se convierte con
`Decimal(repr(x))` y se redondea a 15 cifras significativas antes de comprobar la escala
(`SPEC.md` 6, paso 2).
En una celda de texto: se recorta; si está en `empty_values` queda vacía; se quitan los `strip`;
se detecta y retira el signo según `negative`; se quitan los separadores de miles, **exigiendo
grupos de exactamente tres dígitos** (si no, `E_NUMBER`, porque casi siempre indica un separador
mal configurado); se cambia el decimal por punto; el resto solo puede tener dígitos y, como mucho,
un punto, con **≤ 18 dígitos enteros y ≤ 12 decimales**. No se admiten exponentes (`1E5`), `NaN`,
`Infinity` ni `sNaN` (`E_NUMBER`). Las celdas numéricas nativas cumplen los mismos límites.
Después, un valor fuera del rango de dominio (\|x\| ≥ 10¹⁵) da `E_RANGE`, y más decimales que la
escala de destino, `E_SCALE` (`SPEC.md` 4.1).

**Lectura de fechas**: una celda de fecha nativa se usa tal cual (solo la parte de fecha). Una
celda de texto se prueba con cada formato en orden; si ninguno encaja, `E_DATE`. Rango válido
para cualquier fecha: 1900-01-01 a hoy + 1 año (`E_DATE_RANGE`); además, `date` y `as_of` no
pueden pasar de hoy + 7 días.

## 11. Signos: `amount` y `units`

`amount`:

| Clave | Tipo | Descripción |
| --- | --- | --- |
| `mode` | enum | `signed`: el importe trae su signo, desde el punto de vista de la cuenta (abono +, cargo −). `debit_credit`: dos columnas (`debit` y `credit`) con valores absolutos; importe = credit − debit; si ambas tienen un valor distinto de 0, `E_DEBIT_CREDIT_BOTH`. `indicator`: valor absoluto más una columna que indica el signo. `by_type`: valor absoluto; el signo lo pone el tipo (`SPEC.md` 4.3). Por defecto: `by_type` en `transactions` y `signed` en `cash`. |
| `invert` | booleano | Solo con `signed`: invierte el signo leído (ficheros que usan el punto de vista contrario). Por defecto `false`. |
| `indicator` | objeto | Solo con `indicator`: `column` (localizador de columna), `positive` (lista 1–10 de texto) y `negative` (lista 1–10 de texto), comparados por igualdad normalizada. Un valor que no está en ninguna lista da `E_INDICATOR`. |

`units` admite `mode` (`signed`, `indicator` o `by_type`; por defecto `by_type`), `invert` e
`indicator` con el mismo significado. En `positions`, las unidades se toman siempre en valor
absoluto y un valor negativo da `E_SIGN` (las posiciones cortas quedan fuera de alcance).

Con `signed` o `indicator`, el signo resultante debe ser compatible con el tipo de movimiento
(`SPEC.md` 4.3); si no lo es, `E_SIGN_MISMATCH`. Con `by_type`, un `adjustment` no se puede
importar (no tiene signo implícito) y da `E_SIGN_REQUIRED`.

Reglas de signo por tipo con `by_type` (y comprobación con `signed`/`indicator`):

| Tipo | Signo de `amount` | Signo de `units` |
| --- | --- | --- |
| `contribution`, `sell`, `dividend`, `interest` | + | — / − (`sell`) |
| `withdrawal`, `buy` | − | — / + (`buy`) |
| `fee`, `tax` | − (cargo) | − si hay unidades |
| `fee_refund`, `tax_refund` (§ 12) | + (se guardan como `fee`/`tax` con importe positivo) | — |
| `transfer_out` / `transfer_in` **de valores** (con instrumento) | **sin signo**: el importe del fichero se toma en valor absoluto como valor de mercado (nota 6 de § 9) y el movimiento se guarda con `amount = 0`; **no** da `E_SIGN_MISMATCH` | − / + (se comprueba) |
| `transfer_out` / `transfer_in` **de efectivo** (sin instrumento) | − / + (se comprueba; es el efecto real en la caja) | — |

Una fila de traspaso es «de valores» si tiene instrumento (`isin`, `ticker`, `other_code` o
`name`) y «de efectivo» si no lo tiene.

## 12. `types`

Clasifica cada fila en un tipo de movimiento de `SPEC.md` 4.3. Las **categorías** de ingresos y
gastos no son parte del perfil: las asignan las reglas de categorización de la instalación
(`SPEC.md` 5.10), que son independientes de la entidad y del formato.

| Clave | Tipo | Obligatoria | Descripción |
| --- | --- | --- | --- |
| `source` | `type` \| `description` | no | Campo por defecto para las reglas (por defecto `type`). |
| `rules` | lista ≤ 500 | no | Se evalúan en orden; gana la primera que encaja. |
| `otherwise` | enum | no | Qué hacer si ninguna regla encaja: `error` (por defecto), `ignore`, `by_sign` (solo `cash`: importe > 0 → `contribution`, < 0 → `withdrawal`, 0 → `E_ZERO_AMOUNT`) o un tipo de movimiento (para ficheros que solo contienen un tipo). |

Cada regla: exactamente uno de `equals`, `starts_with` o `contains` (texto 1–100), `type`
(tipo de movimiento, `fee_refund`, `tax_refund` o `ignore`) y, opcionalmente, `source`
(sobrescribe el de nivel superior). `fee_refund` y `tax_refund` son alias de importación: se
guardan como `fee` o `tax` con importe positivo (devolución; `SPEC.md` 4.3), lo que permite
usarlos con `amount.mode: by_type`.

Tipos admitidos: en `transactions`, los doce de `SPEC.md` 4.3 más `fee_refund` y `tax_refund`, **salvo `split`**: en v1 los perfiles no producen `split` (los desdoblamientos se dan de alta a mano o llegan por el importador de Portfolio Performance, que reescribe el histórico; un `schema: 2` con columnas de proporción está pendiente de decisión del mantenedor);
en `cash`, `contribution`, `withdrawal`, `interest`, `fee`, `tax`, `fee_refund`, `tax_refund`,
`adjustment` y `transfer_out`/`transfer_in` **de efectivo** (transferencias entre cuentas
propias, que se emparejan como en § 15 y no son flujo en el ámbito hogar). En `cash` no se
admiten tipos que exigen instrumento (`buy`, `sell`, traspasos de valores, `dividend`): los
cobros y cargos de una cuenta de valores asociada entran con el perfil de operaciones de esa
cuenta (que apunta la caja en la cuenta de liquidación). En el extracto, esas líneas se marcan
`ignore` para no duplicarlas.

Un texto sin regla con `otherwise: error` detiene la importación (`E_UNKNOWN_TYPE`, con hoja,
fila y campo). La vista previa enumera los textos distintos sin regla para añadirlos al perfil con
un clic; esos textos solo se muestran en pantalla y no se escriben en los logs.

## 13. Filas especiales

- `ignore_rows`: lista (≤ 50) de condiciones; una fila que cumple cualquiera se descarta y se
  cuenta como `ignored`. Cada condición tiene exactamente uno de `field` (campo canónico mapeado) o
  `column` (localizador de columna) y exactamente uno de `equals`, `starts_with`, `contains` o
  `empty: true`.
- `skip_if_empty`: lista de campos; una fila con alguno de ellos vacío se salta y se cuenta como
  `skipped` (útil para filas de subtotal o separadores). La vista previa muestra el recuento.
- `fill_down`: lista de campos (texto o fecha); si la celda está vacía, toma el valor de la fila
  de datos anterior del mismo bloque y hoja (ficheros que solo escriben el fondo en la primera
  fila de su grupo).
- `sections`: `{column: entero 1–200, field: account_ref | isin | name | description,
  strip_prefix?, strip_suffix?}`. Una fila cuya única celda no vacía está en `column` es una fila
  de sección: no es un dato, y su valor se asigna a `field` en las filas siguientes hasta la
  próxima fila de sección.

Orden de aplicación: final de tabla → filas de sección → `ignore_rows` → `fill_down` →
`skip_if_empty` → interpretación.

## 14. Deduplicación

- `dedupe`: lista de campos canónicos mapeados. Por defecto: `[external_id]` si `external_id` está
  mapeado; si no, `[date, type, isin, ticker, other_code, name, units, amount, description]` en
  `transactions` y `[date, amount, balance, description]` en `cash`.
- Clave = SHA-256 del JSON canónico `[kind, account_id, valores normalizados de los campos,
  ordinal]`: fechas ISO, números a la escala de destino, texto normalizado (§ 2), y ordinal = el
  número de orden (1, 2, …) entre las filas del mismo fichero con los mismos valores. El ordinal
  permite importar dos operaciones idénticas el mismo día, y que al reimportar el fichero ambas se
  reconozcan como duplicadas.
- Una fila cuya clave ya existe en la cuenta se marca `duplicate` y no se importa. La vista
  previa muestra cuántas filas se descartan por duplicadas; si son más del 1 % de las filas de
  datos, muestra el aviso destacado `W_DEDUPE_HIGH`, que hay que reconocer antes de confirmar (un
  `dedupe` demasiado pobre o un perfil malicioso pueden ocultar operaciones). Limitación
  conocida: si dos operaciones idénticas aparecen repartidas entre ficheros que se solapan, el
  ordinal puede no coincidir; la vista previa avisa cuando hay claves con ordinal > 1.

## 15. `transfers` (solo `transactions`)

| Clave | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `pair_by` | `amount` \| `transfer_ref` | `amount` | Criterio para proponer parejas `transfer_out` → `transfer_in`. |
| `max_days` | entero 0–31 | 10 | Días máximos entre la salida y la entrada. Hasta la 0.1.0.dev5 el valor por defecto era 5; un perfil ya guardado conserva el que tiene escrito. |
| `amount_tolerance_pct` | número 0–5 | 0.5 | Con `pair_by: amount`, diferencia relativa máxima entre los valores de mercado. |

Se buscan candidatos en el propio fichero y entre los traspasos sin pareja ya guardados. Las
parejas son **propuestas**: el usuario las acepta en la vista previa. Con varios candidatos, no se
propone ninguna y se pide elegir.

**Traspasos de valores (`SPEC.md` 6.8).** En una fila de traspaso de valores, el importe que lee
`amount` (o `debit`/`credit`) no es efectivo: se guarda **en valor absoluto** como **valor
declarado** del traspaso (`transfer_value`) y el movimiento queda con `amount = 0`; si el importe
falta o es 0, no hay valor declarado. Además de parejas, se proponen grupos de una salida con
varias entradas (1 a N) y de varias salidas con una entrada (N a 1), de hasta 12 patas en la misma
entidad. La comparación usa el valor declarado; `pair_by` no les afecta. El orden de las filas del
fichero desempata entre grupos con las mismas sumas. Las propuestas con diferencia (con dos o más
patas), con valor estimado o entre divisas son **dudosas** y exigen confirmación expresa. No hay
claves nuevas en el esquema.

**Perfiles `cash` y liquidaciones de tarjeta (fase 4b).** Un perfil `kind: cash` no admite la
clave `transfers` (`E_PROFILE_INCONSISTENT`), y no hace falta: sus filas `transfer_in` y
`transfer_out` se emparejan con los valores por defecto de esta sección (`pair_by: amount`,
`max_days: 5`, `amount_tolerance_pct: 0.5`) contra los traspasos de efectivo sin pareja ya
guardados o del propio fichero. La liquidación mensual de una tarjeta de crédito (decisión 28) es
una fila `transfer_in` del extracto de la tarjeta que se empareja con la `transfer_out` de la
cuenta corriente del mismo importe y a menos de 5 días; con la demo, importada la cuenta corriente antes, se emparejan
las 59 liquidaciones. No se amplía el esquema: un perfil de efectivo
que necesite otro criterio (por ejemplo `transfer_ref`) es una propuesta de `schema: 2` para el
arquitecto.

**Filas de `cash` clasificadas por el signo (fase 7, versión 0.1.0.dev2).** Las filas a las que
`types.otherwise: by_sign` (o la ausencia de `types`) da `contribution` o `withdrawal` pueden
recibir en la vista previa propuestas de **traspaso interno** (con un abono o un cargo de otra
cuenta propia) o de **cargo de inversión** (con una compra o venta ya registrada), que el usuario
acepta o descarta (`SPEC.md` 6.6). Usa las reglas de este apartado para el efectivo (importe
exacto, `max_days: 5`). **No cambia el esquema**: no hay claves nuevas, y una fila clasificada por
una regla explícita de `types` no recibe esas propuestas.

## 16. Opciones por tipo de perfil

`positions`:

| Clave | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `complete` | booleano | `false` | El fichero enumera todas las posiciones de la cuenta; activa la detección de `missing_in_file`. |
| `cash_rows` | condición | — | Las filas que la cumplen son líneas de caja (sin instrumento). Misma forma que una entrada de `ignore_rows`. |
| `prices` | `store` \| `ignore` | `store` | Guarda `price` y `price_date` como precios con `source = 'import'`, sin sobrescribir los manuales. |

`cash` (opciones):

| Clave | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `opening_balance` | `none` \| `from_first_row` | `none` | Con `from_first_row` (exige `balance` y `table.order` distinto de `unknown`), si la cuenta no tiene ningún movimiento, se propone en la vista previa un `adjustment` de caja con fecha del día anterior e importe `saldo − importe` de la primera fila cronológica, con descripción «saldo inicial» (`SPEC.md` 4.3). Si la cuenta ya tiene **cualquier** movimiento (anterior o posterior), no se propone nada y la fila queda `skipped` con el aviso `W_OPENING_SKIPPED` (así un extracto antiguo importado después de uno reciente no duplica el saldo de partida). Excepción: si lo único anterior a la primera fila es el saldo inicial que escribió una importación anterior (marca estructural: movimiento de origen `profile`, `adjustment` de caja con la descripción «saldo inicial» y la clave de deduplicación que el importador deriva de su fecha e importe, fechado después de la primera fila, sin enlace de traspaso ni procedencia de conciliación), la vista previa avisa con `W_OPENING_MOVABLE` y el administrador puede aceptar moverlo (`move_opening`): al confirmar se borra el antiguo y se crea el de este fichero; revertir restaura el anterior. Si ya no es movible al confirmar: `E_OPENING_NOT_MOVABLE`. |
| `balance_check` | booleano | `true` si `balance` está mapeado | Comprueba la coherencia saldo anterior + importe = saldo (`SPEC.md` 5.7). Las filas clasificadas como `ignore` por `types` también cuentan, porque su importe sí mueve el saldo del extracto; las descartadas por `ignore_rows` o `skip_if_empty` no cuentan. Exige `table.order` distinto de `unknown`; si no, se omite con aviso. La divisa del último saldo de una fila `ignore` es la de `currency` (columna o constante) cuando el perfil la mapea; si no, la de la cuenta (la fila y las demás del extracto comparten entonces clave). |

`prices` (opciones; `SPEC.md` 6.4):

| Clave | Tipo | Por defecto | Descripción |
| --- | --- | --- | --- |
| `on_conflict` | `keep` \| `replace` | `replace` | Qué hacer si ya hay un precio de **proveedor** en esa fecha: `replace` lo sustituye (la precedencia de `SPEC.md` 4.2 pone `import` por encima de `provider`); `keep` lo conserva. Los precios `manual` nunca se sustituyen (recuento `kept`, aviso `W_PRICE_KEPT`). Un precio `csv` o `import` anterior se sustituye solo con `replace`. |

Reglas de `kind: prices`:

- Cada fila produce un precio `(instrumento, fecha, precio)`. **No se crean instrumentos**: los
  que no se resuelven (ISIN → ticker → `other_code` → `instrument_alias`) se asocian en la vista
  previa a uno existente o sus filas se descartan.
- El identificador puede faltar: hay webs cuyos históricos no dicen de qué instrumento son. Un
  perfil así solo sirve desde la pantalla del instrumento («Precios antiguos desde un fichero»,
  `SPEC.md` 16.4.9), que pone el instrumento y la divisa. En la pantalla general se rechaza con
  `E_PRICE_INSTRUMENT_REQUIRED`; la prueba de verificación sí lo lee (`W_TRIAL_NO_INSTRUMENT`).
- Desde esa pantalla manda la elección del usuario y no `on_conflict`: de fábrica solo se rellenan
  los días sin precio. Si el fichero sí nombra instrumentos, las filas de los demás se saltan.
  `W_PRICE_MISMATCH` avisa si más de uno de cada diez días comunes se separa más de un 2 %.
- Dos filas del mismo fichero con el mismo instrumento y la misma fecha: si el precio es igual,
  la segunda es `duplicate`; si es distinto, `E_PRICE_CONFLICT` en ambas.
- Fechas con el rango general (§ 10) y nunca futuras (`E_DATE_RANGE`).
- Las variaciones de más del 25 % frente al precio anterior se muestran en la vista previa con
  el aviso `W_PRICE_JUMP` y, al confirmar, se guardan con `needs_review = 1`: no valoran hasta
  que el administrador las acepta, igual que las de los proveedores (THREAT_MODEL PRE-T5).
- Un perfil `prices` describe **solo columnas** de un fichero: no admite (ni tiene claves para)
  proveedor, host, URL ni identificador remoto (THREAT_MODEL PER-T4). Lo validan `extra="forbid"`
  y la tabla de § 9.
- Solo un `admin` puede importar precios (`SPEC.md` 6.4).
- Admite `match`, `file`, `table` (incluidos `blocks` y varias hojas: p. ej. una hoja por fondo
  con su ISIN en `metadata`), `metadata`, `columns`, `formats`, `ignore_rows`, `skip_if_empty`,
  `fill_down` y `sections` (con `field: isin` o `name`, para ficheros con un bloque por
  instrumento). No admite `amount`, `units`, `types`, `dedupe` ni `transfers`.
- Las tablas «anchas» (una columna por instrumento) siguen fuera de v1 (§ 22).

## 17. Validación del perfil

Además del tipo y el rango de cada clave (pydantic, `extra="forbid"`, modelos inmutables):

- YAML: UTF-8, ≤ 64 KiB (se comprueba antes de analizarlo), cargado con un cargador derivado de
  `SafeLoader` (equivalente a `yaml.safe_load`) que **rechaza** anclas, alias, etiquetas, claves de
  fusión (`<<`) y claves duplicadas; profundidad máxima 10; ≤ 2 000 escalares.
- `schema` es obligatorio; una versión desconocida (mayor que la actual o no entera) se rechaza.
- pydantic con `extra="forbid"`, `strict=True` y `hide_input_in_errors=True`; enumeraciones
  cerradas (`Literal`/`Enum`).
- Textos: sin caracteres de control; **≤ 256 caracteres**, salvo que este documento indique un
  límite menor para una clave concreta (p. ej. `name` ≤ 80, reglas de tipo ≤ 100).
- Listas: **≤ 200 elementos** salvo `types.rules`, que admite **≤ 500**, y los límites menores
  indicados en cada clave.
- **Sin expresiones regulares en la versión 1.** Si una versión futura las admitiera, solo con
  `google-re2` (tiempo lineal), patrones ≤ 200 caracteres y sin retroreferencias.
- Ningún valor se interpreta como ruta, URL, código, plantilla o patrón; los textos solo se
  comparan literalmente o se emiten como datos. Nunca se usa un texto del perfil como plantilla
  de formato (`str.format`, `format_map`, `%` ni Jinja).
- Coherencia entre claves: campos obligatorios por `kind` (§ 9); `amount.mode: debit_credit` ⇔
  `debit` y `credit` mapeados y `amount` no mapeado; `indicator` presente ⇔ `mode: indicator`;
  `header: none` ⇒ solo localizadores `index` o `const`; `blocks` ⇒ sin `header.row` ni
  `header.find`; `file.delimiter`, `encoding` y `quote` solo en los tipos que los admiten;
  `sheets.name` solo en XLS y XLSX; `decimal ≠ thousands`; tipos de `types` válidos para el
  `kind`; `by_sign` solo en `cash`; claves y campos prohibidos por `kind` (§ 3 y § 9), en
  particular, en `prices`, `date` y `price` obligatorios (el identificador de instrumento, no: § 16); campos de `dedupe`, `fill_down`, `skip_if_empty` e
  `ignore_rows.field` mapeados; índices ≤ `max_columns`.
- Un perfil que no valida no se guarda; el error indica la ruta de la clave
  (p. ej. `columns.units`) y el motivo, sin repetir el valor.

## 17 bis. Perfiles no verificados y exportación

- Un perfil que entra como YAML (importado o editado a mano) queda en estado **`unverified`** y
  **nunca se aplica solo**: ni `match` lo propone ni se puede elegir para importar hasta que un
  administrador revisa su pantalla de verificación (columnas, reglas de tipo con el tipo de
  movimiento resultante, modos de signo, `ignore_rows` y `dedupe`, más una prueba sobre un
  fichero) y lo marca como verificado. Los perfiles guardados desde el asistente también entran
  como YAML (el texto se puede retocar en su último paso), así que quedan **`unverified`** y el
  asistente abre su pantalla de verificación. Los añadidos desde el **catálogo comunitario** (`SPEC.md` 6.5) entran siempre como
  `unverified`, aunque el CI del repositorio ya los haya validado.
- En el CI del catálogo comunitario, el detector de datos personales de abajo funciona en **modo
  estricto**: cualquier hallazgo en el perfil, en `meta.yaml` o en la muestra hace fallar el CI.
- Requisitos adicionales de un perfil **comunitario** (`SPEC.md` 6.5; THREAT_MODEL COM-*):
  - **sin comentarios YAML** (el CI rechaza cualquier `#` fuera de una cadena), para que no
    transporten datos ni instrucciones;
  - `match` **específico** (1.0.0rc6): al menos **3 cabeceras no genéricas**; **o 2 cabeceras
    distintas con al menos una no genérica**; **o 4 cabeceras distintas, aunque sean genéricas, en
    una fila de cabecera fija** (`table.header.row`); **o una celda ancla** (`match.cells` con texto
    distintivo). Una lista fija en código de cabeceras genéricas como «fecha», «importe» o
    «concepto», en es/en, no cuenta como no genérica. Muchos extractos solo llevan el nombre de la
    entidad como imagen, así que no se puede exigir siempre una celda propia; si dos perfiles
    encajan con un fichero, Caudal los propone y el usuario elige en la vista previa. El CI comprueba que
    el perfil **no** se propone para las muestras de ningún otro perfil del catálogo;
  - muestra solo de texto (`sample.csv`, `sample.html` o `sample.txt`), ≤ 64 KiB y ≤ 50 filas,
    con datos inventados e ISIN con prefijo `QZ`; los formatos binarios se generan en el CI desde
    una especificación de texto;
  - el perfil se identifica por la **SHA-256** de su YAML canónico; la interfaz muestra el origen
    «comunitario» y la huella; una versión nueva **no sustituye** a la instalada: se ofrece como
    otro perfil `unverified` con el diff de claves.
- Las **reglas de categorización** (`SPEC.md` 5.10) no forman parte de ningún perfil; un perfil
  no tiene claves de categoría.
- La vista previa de cualquier importación es obligatoria (`SPEC.md` 6): recuentos por estado,
  totales por divisa y tipo, filas ignoradas, saltadas y duplicadas, y el mapeo de tipos aplicado.
- **Exportar** un perfil pasa antes por un detector de datos personales sobre todas sus cadenas:
  IBAN, secuencias de 8 o más dígitos seguidos, NIF/NIE, direcciones de correo y los alias de los
  titulares de la instalación. Si hay hallazgos, se muestran las claves afectadas y el tipo de
  dato, y la descarga exige una confirmación explícita. El detector es código fijo y no se
  configura desde el perfil.

## 17 ter. Adaptar un perfil a otro tipo de fichero

Un mismo extracto puede llegar como página web con nombre `.xls` (`html_table`), como libro (`xls`,
`xlsx`) o como texto (`csv`). Un perfil de un tipo no lee los otros (`E_FILE_PROFILE_TYPE`), pero
el usuario puede pedir una **copia adaptada** a un fichero concreto (`POST /profiles/{id}/adapt`).
La copia conserva `columns`, `types`, `amount`, `units`, `sections`, `transfers`, `match` y el
resto, y cambia solo:

- `file`: el tipo detectado; la primera tabla u hoja donde se encuentra la cabecera del perfil (y
  las cabeceras de `match.headers`) como `sheets.index`; en `csv`, el separador y la codificación
  detectados. Una página sin `file.encoding` se decodifica con su BOM, el `charset` declarado o
  UTF-8 y Windows-1252.
- `formats`: los formatos de fecha y número que el asistente lee en las celdas de texto se ponen
  delante de los del perfil; `excel_serial_dates` solo queda en un libro.
- `name`: el del perfil con el tipo entre paréntesis.

La copia entra como `user` / `unverified` (§ 17 bis): se prueba en la pantalla de verificación con
una vista previa de prueba antes de importar nada, y el perfil original no cambia. Si ninguna
tabla tiene la cabecera, la respuesta es `E_PROFILE_ADAPT`. Límites: las columnas se buscan por su
nombre (o en la misma posición si el perfil las nombra por número); con fechas ambiguas, como
`01/02`, se usa día/mes si el fichero no lo aclara, y la vista previa lo muestra.

## 18. Límites de los ficheros

| Límite | Valor por defecto | Ajustable |
| --- | --- | --- |
| Tamaño del fichero (cuerpo HTTP, en streaming) | 20 MiB | Solo a la baja |
| Filas por hoja | 100 000 | Solo a la baja |
| Columnas | 200 | Solo a la baja |
| Caracteres por celda | 4 096 | Solo a la baja |
| Hojas o tablas HTML | 50 | Solo a la baja |
| Entradas del ZIP de un XLSX | 1 000 | No |
| XLSX descomprimido | 100 MiB en total y relación ≤ 100:1 por entrada; sin ZIP cifrados ni nombres con `..` o absolutos | No |
| Proceso lector | 1 GiB de memoria (`RLIMIT_AS`), 60 s de CPU y un temporizador de pared | No |
| Procesos lectores simultáneos | 1 por instalación (las vistas previas pueden coexistir) | No |
| Errores detallados en la vista previa | 500 (el resto, contado) | No |

El tipo se detecta por los bytes iniciales y tiene que coincidir con `file.type`
(`E_FILE_TYPE`). El fichero se guarda en `/data/tmp` con un nombre aleatorio y permisos `0600`, y
se borra al terminar, también si hay error. El lector se ejecuta en un proceso hijo aislado
(`SPEC.md` 6). Superar un límite detiene la lectura con un error que no incluye contenido del
fichero; nunca se trunca en silencio. Las fórmulas, macros, enlaces externos y objetos OLE nunca
se evalúan: se usa el último valor guardado en el fichero o la celda queda vacía, con aviso. Una
celda de texto que empieza por `=`, `+`, `-`, `@`, tabulador o retorno de carro se trata siempre
como texto.

## 19. Versionado y migración

- `schema` es un entero obligatorio. Cualquier cambio del esquema, incluso añadir una clave
  opcional, incrementa la versión: como `extra="forbid"` rechaza las claves desconocidas, así una
  versión antigua de Caudal rechaza claramente un perfil más nuevo (`E_SCHEMA_FUTURE`) en lugar de
  interpretarlo a medias.
- Caudal lee todas las versiones anteriores mediante funciones de migración puras y encadenadas
  (`migrate_1_to_2`, `migrate_2_to_3`, …), sin pérdida de significado. Si un cambio no admite una
  migración automática, la función falla con un mensaje que indica qué debe revisar el usuario.
- Al actualizar Caudal, una migración de datos de Alembic migra los perfiles guardados,
  incrementa su `revision` y registra el cambio en la auditoría. La exportación siempre escribe la
  versión actual en YAML canónico (claves ordenadas, sin comentarios).
- Cada versión mantiene en `demo/profiles/legacy/` perfiles de ejemplo de todas las versiones
  anteriores, que los tests migran y comparan con su equivalente actual.
- `revision` (en la base de datos) cuenta las ediciones de un perfil; cada importación guarda la
  huella del perfil exacto que usó (`import_batch.profile_sha256`).

## 20. Códigos de error

Perfil: `E_PROFILE_YAML`, `E_PROFILE_TOO_LARGE`, `E_PROFILE_UNKNOWN_KEY`, `E_PROFILE_VALUE`,
`E_PROFILE_INCONSISTENT`, `E_SCHEMA_FUTURE`, `E_SCHEMA_MIGRATION`.

Fichero: `E_FILE_TYPE`, `E_FILE_LIMIT`, `E_FILE_ENCODING`, `E_FILE_READER_KILLED`,
`E_PROFILE_UNVERIFIED`, `E_SHEET_NOT_FOUND`, `E_HEADER_NOT_FOUND`, `E_COLUMN_NOT_FOUND`,
`E_COLUMN_AMBIGUOUS`, `E_METADATA_NOT_FOUND`.

Fila: `E_REQUIRED`, `E_NUMBER`, `E_RANGE`, `E_SCALE`, `E_DATE`, `E_DATE_RANGE`, `E_CURRENCY`, `E_ISIN`,
`E_SIGN`, `E_SIGN_MISMATCH`, `E_SIGN_REQUIRED`, `E_INDICATOR`, `E_DEBIT_CREDIT_BOTH`,
`E_ZERO_AMOUNT`, `E_UNKNOWN_TYPE`, `E_TYPE_NOT_ALLOWED`, `E_BALANCE_MISMATCH`,
`E_PRICE_CONFLICT`, `E_INSTRUMENT_UNRESOLVED` (solo `prices`, si no se asocia en la vista previa).
En `positions`, una línea de instrumento con valor o coste negativo es `E_SIGN` (solo la línea de
caja puede ser negativa). Una instantánea (cuenta y fecha) admite **hasta 5 000 líneas**; si el
fichero trae más, la vista previa informa `E_SNAPSHOT_LINES` y la importación no se confirma.
Un extracto `kind: cash` cuyas filas son todas `ignore` y que trae saldo se puede confirmar: guarda
solo la instantánea del último saldo (0 movimientos).

Avisos: `W_AMOUNT_COMPUTED`, `W_TEXT_TRUNCATED`, `W_FORMULA_NO_VALUE`, `W_DEDUPE_ORDINAL`,
`W_DEDUPE_HIGH`, `W_BALANCE_CHECK_SKIPPED`, `W_BIDI_CHARS`, `W_FIELD_IGNORED`, `W_PRICE_KEPT`,
`W_PRICE_JUMP`, `W_PRICE_MISMATCH`, `W_TRIAL_NO_INSTRUMENT`, `W_OPENING_SKIPPED`, `W_GRID_UNAVAILABLE` (el fichero es demasiado grande para
editarlo en la vista previa: más de 50 000 filas, 200 columnas o 32 MiB; se importa igual),
`W_ROW_EDITED_EARLIER` (la fila se corrigió o eliminó a mano en una importación anterior de este
fichero y cuenta como duplicada), `W_POSSIBLE_DUPLICATE` (puede ser un movimiento ya importado con
otra puntuación; SPEC 6.6.9), `W_POSSIBLE_TRUNCATED` (hay demasiados movimientos parecidos para
buscarlos), `W_DECISION_DROPPED` (una edición cambió filas y se descartaron
decisiones de la vista previa sobre ellas).

Edición en la vista previa (SPEC 6.7): `E_GRID_LIMIT`, `E_GRID_CELL_CHARS`, `E_GRID_ROW_INVALID`,
`E_GRID_STALE`, `E_GRID_BUSY`, `E_GRID_NOT_EDITABLE`. La pestaña «Fichero» dice además por qué
no se puede editar: `W_GRID_UNAVAILABLE`, `E_GRID_SOURCE`, `E_GRID_CLOSED`, `E_GRID_TRIAL` o
`E_GRID_LEGACY`.

Los mensajes indican hoja, fila, columna y campo; nunca el contenido de la celda en los logs (en
la vista previa, la celda se muestra al usuario escapada).

## 21. Ejemplos (formatos inventados)

Todos los nombres, cabeceras e ISIN son ficticios (prefijo `QZ`, con dígito de control válido).

### 21.1 Operaciones de una gestora (CSV, signo por tipo, traspasos)

```yaml
schema: 1
name: Example Fund Manager - operations
kind: transactions
match:
  headers: ["Trade date", "ISIN", "Units", "Net amount"]
file:
  type: csv
  encoding: utf-8
  delimiter: ";"
table:
  header: {row: 1}
  order: ascending
columns:
  date: "Trade date"
  value_date: "Settlement date"
  external_id: "Reference"
  type: "Operation"
  isin: "ISIN"
  name: "Fund"
  units: "Units"
  price: "NAV"
  amount: "Net amount"
  currency: "Currency"
formats:
  date: ["%d/%m/%Y"]
  decimal: ","
  thousands: "."
amount: {mode: by_type}
units: {mode: by_type}
types:
  rules:
    - {equals: "SUBSCRIPTION", type: buy}
    - {equals: "REDEMPTION", type: sell}
    - {equals: "SWITCH IN", type: transfer_in}
    - {equals: "SWITCH OUT", type: transfer_out}
    - {starts_with: "CUSTODY FEE", type: fee}
ignore_rows:
  - {field: type, equals: "OPENING BALANCE"}
transfers:
  pair_by: amount
  max_days: 5
```

Fila de ejemplo: `03/03/2025;05/03/2025;R-0001;SWITCH OUT;QZ0000000017;Alpha Index Fund;90,000000;16,00;1.440,00;EUR`.

### 21.2 Extracto de cuenta (XLSX, metadatos, cabecera de dos filas, debe y haber, orden descendente)

```yaml
schema: 1
name: Example Bank - current account statement
kind: cash
file:
  type: xlsx
  sheets: {index: 1}
metadata:
  account_ref: {label: {equals: "Account"}, take: right}
  currency: {const: "EUR"}
table:
  header:
    find: {contains_all: ["Movement"], within_rows: 30}
    rows: 2
  end: {before: {column: 1, starts_with: "Total"}}
  order: descending
columns:
  date: "date"
  value_date: "value date"
  description: {join: ["concept", "detail"], separator: " - "}
  counterparty: "payee"
  debit: "movement / charge"
  credit: "movement / payment"
  balance: "balance"
amount: {mode: debit_credit}
types:
  source: description
  rules:
    - {starts_with: "interest", type: interest}
    - {contains: "maintenance fee", type: fee}
    - {starts_with: "withholding", type: tax}
  otherwise: by_sign
cash:
  balance_check: true
```

### 21.3 Posiciones de una cartera gestionada (XLSX, una hoja por cartera, fecha en una etiqueta)

```yaml
schema: 1
name: Example Robo Advisor - positions
kind: positions
file:
  type: xlsx
  sheets: {all: true}
metadata:
  account_ref: {sheet_name: true}
  as_of: {label: {starts_with: "Valuation as of"}, take: same}
table:
  header: {find: {contains_all: ["Product", "Units"]}}
  end: {at: first_empty_row}
columns:
  name: "Product"
  isin: {header: "Product", extract: isin}
  units: "Units"
  price: "Price"
  price_date: "Price date"
  value: {header_starts_with: "Value"}
  currency: "Ccy"
formats:
  date: ["%d %b %Y", "%d/%m/%Y"]
  month_names: en
positions:
  complete: true
  cash_rows: {field: name, starts_with: "Cash"}
```

### 21.4 Posiciones en una tabla HTML guardada como `.xls`, con bloques por contrato

```yaml
schema: 1
name: Example Broker - holdings report
kind: positions
file:
  type: html_table
  encoding: cp1252
  sheets: {index: 2}
metadata:
  as_of: {cell: {row: 2, column: 2}}
table:
  blocks:
    start: {column: 1, starts_with: "Contract:"}
    header_offset: 1
    capture:
      account_ref: {column: 1, strip_prefix: "Contract:"}
  header: {rows: 1}
  end: {before: {column: any, equals: "Grand total"}}
columns:
  ticker: "Symbol"
  name: "Description"
  units: "Quantity"
  price: "Last price"
  value: "Market value"
  currency: "Currency"
formats:
  date: ["%Y-%m-%d"]
  thousands: ","
  negative: [leading_minus, parentheses]
skip_if_empty: [units]
```

### 21.5 Operaciones sin cabecera, columnas por índice y signo por indicador (CSV)

```yaml
schema: 1
name: Example Savings Bank - fixed layout export
kind: transactions
file:
  type: csv
  encoding: iso-8859-15
  delimiter: "|"
  quote: none
table:
  header: none
  end: {skip_footer_rows: 1}
columns:
  date: {index: 1}
  type: {index: 2}
  isin: {index: 3}
  units: {index: 4}
  amount: {index: 6}
  currency: {const: "EUR"}
  description: {index: 7}
formats:
  date: ["%Y%m%d"]
  decimal: "."
amount:
  mode: indicator
  indicator: {column: {index: 5}, positive: ["C"], negative: ["D"]}
units: {mode: by_type}
types:
  rules:
    - {equals: "BUY", type: buy}
    - {equals: "SEL", type: sell}
    - {equals: "DIV", type: dividend}
    - {equals: "COM", type: fee}
```

Notas sobre 21.5:

- `amount.mode: indicator` en una compra (`buy`) exige que el indicador sea `D` (cargo); si no,
  `E_SIGN_MISMATCH`.
- La columna 4 (`units`) está mapeada para todas las filas. En las filas `DIV`, si trae valor, se
  descarta con `W_FIELD_IGNORED`, porque `dividend` no admite unidades. En las filas `COM`, con
  `units.mode: by_type` y unidades, el valor se toma como negativo (comisión cobrada en
  participaciones); vacía, la comisión es en efectivo.
- La columna 3 (`isin`) en una fila `COM` vincula la comisión al instrumento; vacía, la comisión
  es de la cuenta.

### 21.6 Histórico de precios de una gestora (XLSX, una hoja por fondo, ISIN en la cabecera)

```yaml
schema: 1
name: Example Fund Manager - NAV history
kind: prices
match:
  cells:
    - {row: 1, column: 1, equals: "NAV history"}
file:
  type: xlsx
  sheets: {all: true}
metadata:
  isin: {label: {starts_with: "ISIN:"}, take: same}
  currency: {label: {equals: "Currency"}, take: right}
table:
  header: {find: {contains_all: ["Date", "NAV"]}}
  end: {at: first_empty_row}
  order: descending
columns:
  date: "Date"
  price: "NAV"
formats:
  date: ["%d/%m/%Y"]
  decimal: ","
  empty_values: ["-", "n/a"]
skip_if_empty: [price]
prices:
  on_conflict: replace
```

Hoja de ejemplo (inventada): fila 1 `NAV history`; fila 2 `ISIN: QZ0000000017`; fila 3
`Currency | EUR`; fila 5 `Date | NAV`; filas siguientes `14/03/2025 | 16,0450`,
`13/03/2025 | 15,9821`… Cada fila da un precio de `QZ0000000017` en EUR; las celdas `-` se
saltan (`skipped`).

## 22. Fuera de la versión 1

- Ficheros PDF, de ancho fijo sin separador y formatos binarios propietarios.
- Tablas «anchas» (una columna por fecha o por instrumento) que haya que trasponer.
- Varias filas físicas por operación.
- Cálculos entre columnas salvo `credit − debit`, `units × price` y la unión de textos.

Si un formato real necesita alguna de estas capacidades, se propone como ampliación genérica del
esquema (versión 2) con un ejemplo inventado.
