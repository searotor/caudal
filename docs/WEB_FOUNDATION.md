# Base web de Caudal (para el agente de interfaz)

La API y la autenticación ya están hechas (`app/api`, `app/auth`). Esta guía dice cómo
engancharse. Todo lo que no se menciona aquí no debe tocarse sin consultar.

## Qué hay

- `app.api.app.create_app(config)` construye la aplicación (modos Ingress y independiente).
  `python -m app` la arranca (`CAUDAL_PORT`, `CAUDAL_TLS`, `CAUDAL_ALLOWED_HOSTS`,
  `CAUDAL_TRUSTED_PROXIES`, `CAUDAL_DATA_DIR`).
- Cada ruta se declara con `@route(método, ruta, acceso)` (`app/api/routing.py`); niveles en
  `app/api/access.py`: `P`, `G`, `V`, `A`, `AR` (A+R), `AC` (A+C), `ARC`, `GR`, `G_PENDING`.
  Las rutas «solo SA» o «solo HA» se declaran con `only=Mode.STANDALONE` o `only=Mode.INGRESS`.
- Los módulos de `app/api/routes/*.py` registran las rutas al importarse (`routes.load_all()`).
  Las rutas de página ya existen (la lista completa es `app.api.routing.ROUTES`); devuelven
  `respond(request, datos, page="placeholder.html", fragment=...)`.

## Cómo sustituir una página

1. Crea la plantilla en `app/web/templates/` (el entorno de Jinja busca primero ahí y después en
   `app/api/templates/`, así que una plantilla con el mismo nombre sustituye a la del esqueleto).
2. En el módulo de rutas correspondiente, cambia `page="placeholder.html"` por tu plantilla
   (y `fragment="..."` para la variante HTMX: se usa si la petición lleva `HX-Request: true`).
   **No cambies el nivel ni quites `read_body`/validación.** Los datos de la plantilla son
   `data` (el mismo JSON que devuelve la ruta con `Accept: application/json`; los importes son
   cadenas, nunca `float`).
3. El resto de rutas JSON (`.json`) ya devuelven JSON y no necesitan plantilla.

`respond` devuelve JSON si la ruta termina en `.json` o si `Accept` contiene
`application/json`; es la forma de probar cada ruta sin plantilla.

## Contexto de las plantillas

`render(request, plantilla, contexto)` añade siempre:

| Variable | Contenido |
| --- | --- |
| `nonce` | Nonce de la CSP de esta respuesta: ponlo en todo `<script src>` y `<link rel="stylesheet">` propio. No hay scripts ni estilos en línea. |
| `csrf_token` | Token CSRF del usuario. Va en `hx-headers='{"X-CSRF-Token": "{{ csrf_token }}"}'` del `<body>` y en un `<input type="hidden" name="csrf_token">` de cada formulario. |
| `locale` | `es` o `en` (nivel del usuario: `app_user.locale`, o el ajuste `default_locale` en Ingress). |
| `gettext`, `ngettext`, `_` | Traducciones del idioma de la petición (`app/i18n`); `{% trans %}` funciona (extensión `i18n`). |
| `user` | `{display_name, role}` o `None`. `is_admin`, `is_viewer` ya calculados. |
| `mode` | `ingress` o `standalone`. |
| `base_path` | Prefijo de Ingress validado (`/api/hassio_ingress/<token>`) o cadena vacía: **antepónlo a todo enlace y `action`** (`{{ base_path }}/accounts`). |
| `version` | Versión de Caudal. |
| `data`, `route_name` | Los datos de la ruta y su nombre. |

El entorno usa `StrictUndefined` y autoescape siempre; HTMX con `hx-on`, `x-html` y atributos
`style=` están prohibidos (hay un test que recorre `app/**/*.html`).

## Reglas que ya cumple la base y no hay que romper

- Toda modificación es `POST` con token CSRF (cabecera `X-CSRF-Token` o campo `csrf_token`).
  Las rutas `A+R`/`A+C` piden además el campo `confirmation` con «confirmar» en Ingress (y en
  las `A+C` en ambos modos); en modo independiente las `A+R` piden reautenticación reciente:
  la respuesta es 403 `E_REAUTH_REQUIRED`; redirige a `/reauth?next=<ruta interna>`.
- Un `403` por nivel es siempre idéntico (`{"error":"E_FORBIDDEN"}`): no lo enriquezcas con
  datos ni con el id. Los demás errores son `{"error":"E_...", "cid": "..."}`; el cliente
  traduce el código, no el servidor.
- `guest`: solo `GET /` (portada sin datos: `guest_home.html`, contexto de `app/api/guest.py`), y en
  modo independiente `/me/*` y `/logout`. No añadas nada a ese contexto.
- Las cabeceras de seguridad, la CSP y las cookies las pone `EdgeMiddleware`: no emitas otras.
- Chart.js recibe los datos de las rutas `.json` o de `<script type="application/json"
  nonce="{{ nonce }}">{{ data | tojson }}</script>`.

## Pantallas de autenticación

`/login`, `/setup`, `/reauth` y `/me/password` usan `form_page.html` (formulario mínimo con los
campos, el token CSRF y `next`): sustitúyelo o amplíalo. `/me/password` debe mostrar el
indicador de fortaleza con un script propio (ASVS 2.1.8). Tras `POST /login` con éxito la
respuesta es `303` (o JSON con `Accept: application/json`); `next` solo admite rutas internas.

## Avisos de la portada (`data.notices`)

`GET /` (y `GET /.json`) para `admin` y `viewer` añade a los datos del resumen la clave `notices`
(cada persona ve los suyos; el resumen en caché no los lleva):

```json
{"notices": {
  "admin_promotions": [{"id": 3, "target_id": 7, "target": "…", "by_id": 1, "by": "…", "at": "2026-12-21T10:00:00Z"}],
  "previous_failed_logins": 2
}}
```

- `admin_promotions` (solo `admin`): promociones a administrador que este administrador aún no ha
  descartado (THREAT_MODEL ING-E4: «X ha pasado a administrador por Y»). Persistente: se muestra
  en cada visita hasta que se descarta con `POST /notices/<id>/dismiss` (A, token CSRF; 404 si no
  existe). Los textos `target`/`by` son nombres visibles ya saneados: van escapados por Jinja.
- `previous_failed_logins` (solo modo independiente): número de intentos fallidos desde el último
  inicio de sesión correcto; viene **una sola vez**, en la primera página tras iniciar sesión, y
  después es `null` (ASVS 2.2.3). Muéstralo solo si es mayor que 0.

## Estado de los trabajos

`POST /categories/rules/apply/confirm` devuelve `202 {"job_id", "state"}`; sondea
`GET /categories/rules/apply/status/<job_id>` (`queued`, `running`, `done` con `scanned` y
`changed`, o `failed` con `error`) con `hx-trigger="every 2s"` y detén el sondeo al terminar.

## Ganchos para otros agentes

- `Services.change_hooks`: funciones sin argumentos que se llaman tras cada cambio de datos
  (primero `summary.invalidate`; en Ingress, `MqttService.notify_change`).
- `Services.translations`: `Callable[[str], NullTranslations]` (por defecto `app.i18n.translations`).
- `create_app(config, **opciones)`: `hasher`, `sandbox`, `http`, `translations`, `today`,
  `catalog_root` para las pruebas.
