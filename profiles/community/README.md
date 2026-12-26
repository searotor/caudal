# Community profiles / Perfiles comunitarios

[Español](#es) | [English](#en)

<a id="es"></a>
## Español

Catálogo de perfiles de importación aportados por la comunidad (`docs/SPEC.md` 6.5). Un perfil es
**datos declarativos** (YAML), no código. En la aplicación entra siempre como **sin verificar**:
un administrador lo comprueba con su propio fichero antes de usarlo.

**Los agentes del proyecto nunca redactan ni editan estos perfiles.** No se admiten perfiles
derivados de ficheros que no sean del propio contribuidor, ni muestras reales o «anonimizadas».

### Estructura

`profiles/community/<país>/<entidad>/<perfil>/`, con `<país>` ISO 3166-1 alfa-2 en minúsculas y
`<entidad>` y `<perfil>` en `[a-z0-9_-]{1,40}`. La carpeta contiene **exactamente**:

| Fichero | Contenido |
| --- | --- |
| `profile.yaml` | Perfil con el esquema vigente, **sin comentarios YAML** (exporta el YAML canónico desde la aplicación). |
| `sample.csv`, `sample.html` o `sample.txt` | Muestra **inventada**, solo texto UTF-8, ≤ 64 KiB y ≤ 50 filas. `sample.csv` para `file.type: csv`, `sample.html` para `html_table`, `sample.txt` para `xls` y `xlsx`. |
| `expected.json` | Recuentos por estado y totales por divisa y tipo que produce la muestra. |
| `meta.yaml` | `institution`, `country`, `document` (qué descarga cubre, ≤ 200), `contributed` (fecha ISO) y `tested_with` (`AAAA-MM`). Las dos últimas entre comillas. |

Nada más: ni binarios, ni carpetas, ni enlaces simbólicos.

### Reglas que comprueba el CI

- Validación estricta del perfil y de `meta.yaml`; sin comentarios YAML.
- Detector de datos personales en **modo estricto** (IBAN, 8 o más dígitos seguidos, NIF/NIE,
  correos, teléfonos, nombres propios frecuentes) sobre el perfil, `meta.yaml` y la muestra. Los
  ISIN válidos con prefijo `QZ` se enmascaran antes. Cualquier hallazgo falla; no hay excepciones.
- Todo ISIN de la muestra empieza por `QZ` y tiene dígito de control válido. Ningún IBAN válido.
- `match` específico: al menos **3 cabeceras no genéricas** (no cuentan «fecha», «importe»,
  «concepto», «date», «amount»…); o **2 cabeceras distintas con una no genérica**; o **4 cabeceras
  distintas en una fila de cabecera fija**; o **una celda ancla** con texto distintivo (≥ 4
  caracteres). Además, el perfil se propone para su propia muestra.
- La muestra se importa con 0 errores y el resultado es igual a `expected.json`.
- El perfil no se propone para la muestra de ningún otro perfil del catálogo (ni al revés), y los
  nombres de perfil son únicos.

Para comprobarlo en local: `uv run python scripts/check_community_profiles.py [carpeta…]`.
Al añadir o cambiar un perfil, regenera el índice con `uv run python scripts/build_community_index.py` y
inclúyelo en el PR (`index.json` es la lista que descarga «Buscar perfiles nuevos»; el control falla si no
está al día).

`--print-expected CARPETA` imprime el resumen que produce la muestra para redactar
`expected.json`; revísalo a mano antes de confirmarlo.

### `expected.json`

```json
{
  "counts": {"rows": 3, "ignored": 1, "skipped": 0, "ignored_by_type": 0,
             "duplicates": 0, "warnings": 0, "opening": 0},
  "totals": {"EUR": {"buy": {"count": 2, "amount": "-120.50"}}}
}
```

Los importes son cadenas. La divisa vacía se escribe `-`. En `positions` el tipo es `position`
(importe = valor); en `prices`, `price` (importe = precio).

### `sample.txt` (formatos binarios)

Los binarios no entran en el repositorio: la muestra de un perfil XLS o XLSX es una especificación
de celdas en texto y el CI genera el fichero en memoria.

```
@caudal-sample 1
@type xlsx
@sheet Statement
@merge A1:C1
Account | Z-0001
@empty
Date | Concept | Amount
d:2025-03-14 | Invented purchase | n:-12.50
```

- Primera línea `@caudal-sample 1`, después `@type xls|xlsx` y una o más hojas `@sheet Nombre`
  (XLS: una sola; nombre ≤ 31 caracteres).
- `@merge A1:C1` (solo XLSX, ≤ 20 por hoja) y `@empty` (fila vacía).
- Cada otra línea es una fila; las celdas se separan con `|` y se recortan. `n:` número,
  `d:` fecha ISO, `s:` texto forzado; una celda vacía queda vacía. No hay líneas en blanco.

### Cómo contribuir

Hay dos caminos. Lo que envíes es público desde ese momento, antes de cualquier revisión.

- **Formulario** «Community profile / Perfil comunitario» (incidencia de GitHub), con el zip que genera
  **Preparar para la comunidad** en la página del perfil.
- **Pull request** con la plantilla `community_profile.md` (declara que la muestra es inventada) y
  `Signed-off-by` (DCO) en cada commit. Es el camino para los perfiles cuya muestra se prepara a mano.

Protocolo de aceptación:

1. La comprobación automática en GitHub (`community-profiles`, que lanza el mantenedor) revisa el
   esquema, los datos personales, la muestra, `expected.json` y que el `match` sea propio.
2. El mantenedor acepta o rechaza la propuesta. Nada entra en el catálogo sin su aceptación.

<a id="en"></a>
## English

Catalog of import profiles contributed by the community (`docs/SPEC.md` 6.5). A profile is
**declarative data** (YAML), not code. In the application it always enters as **unverified**: an
administrator checks it with their own file before using it.

**The project's agents never write or edit these profiles.** Profiles derived from files that are
not the contributor's own, and real or "anonymised" samples, are not accepted.

### Layout

`profiles/community/<country>/<institution>/<profile>/`, with `<country>` ISO 3166-1 alpha-2 in
lowercase and `<institution>` and `<profile>` in `[a-z0-9_-]{1,40}`. The folder holds **exactly**:

| File | Content |
| --- | --- |
| `profile.yaml` | Profile in the current schema, **without YAML comments** (export the canonical YAML from the app). |
| `sample.csv`, `sample.html` or `sample.txt` | **Invented** sample, UTF-8 text only, <= 64 KiB and <= 50 rows. `sample.csv` for `file.type: csv`, `sample.html` for `html_table`, `sample.txt` for `xls` and `xlsx`. |
| `expected.json` | Counts by state and totals by currency and type that the sample produces. |
| `meta.yaml` | `institution`, `country`, `document` (what download it covers, <= 200), `contributed` (ISO date) and `tested_with` (`YYYY-MM`). The last two quoted. |

Nothing else: no binaries, folders or symlinks.

### Rules checked by CI

- Strict validation of the profile and `meta.yaml`; no YAML comments.
- Personal-data detector in **strict mode** (IBAN, runs of 8 or more digits, NIF/NIE, e-mail,
  phone numbers, common given names) over the profile, `meta.yaml` and the sample. Valid `QZ`
  ISINs are masked first. Any finding fails; there are no exceptions.
- Every ISIN in the sample starts with `QZ` and has a valid check digit. No valid IBAN.
- Specific `match`: at least **3 non generic headers** ("date", "amount", "description"... do not
  count); or **2 distinct headers, one of them non generic**; or **4 distinct headers at a fixed
  header row**; or **one anchor cell** with distinctive text (>= 4 characters). The profile must
  also be proposed for its own sample.
- The sample imports with 0 errors and the result equals `expected.json`.
- The profile is not proposed for the sample of any other catalog profile (nor the other way
  round), and profile names are unique.

Run it locally: `uv run python scripts/check_community_profiles.py [folder...]`.
After adding or changing a profile, regenerate the index with
`uv run python scripts/build_community_index.py` and include it in the pull request (`index.json` is the list
that "Look for new profiles" downloads; the check fails while it is out of date).

`--print-expected FOLDER` prints the summary the sample produces so you can write `expected.json`;
review it by hand before committing it.

### `expected.json`

See the Spanish section for the exact shape: `counts` (`rows`, `ignored`, `skipped`,
`ignored_by_type`, `duplicates`, `warnings`, `opening`) and `totals` by currency and type with
`count` and `amount` (a string). An empty currency is written `-`. `positions` use the type
`position` (amount = value) and `prices` use `price` (amount = price).

### `sample.txt` (binary formats)

Binaries never enter the repository: the sample of an XLS or XLSX profile is a text specification
of the cells and CI builds the file in memory. The syntax is the one shown in the Spanish section:
first line `@caudal-sample 1`, then `@type xls|xlsx` and one or more `@sheet Name` (XLS: exactly
one; name <= 31 characters); `@merge A1:C1` (XLSX only, <= 20 per sheet); `@empty` for an empty
row; every other line is a row of cells separated by `|` (trimmed), with the prefixes `n:` number,
`d:` ISO date and `s:` forced text. No blank lines.

### How to contribute

There are two ways. Whatever you submit is public from that moment, before any review.

- **Form** "Community profile / Perfil comunitario" (a GitHub issue), with the zip made by **Prepare for
  the community** on the page of the profile.
- **Pull request** with the `community_profile.md` template (it declares the sample is invented) and a
  `Signed-off-by` line (DCO) on every commit. This is the way for profiles whose sample is written by hand.

Acceptance protocol:

1. The automatic check in GitHub (`community-profiles`, started by the maintainer) verifies the schema,
   personal data, the sample, `expected.json` and that the `match` is distinctive.
2. The maintainer accepts or rejects the proposal. Nothing enters the catalog without that acceptance.
