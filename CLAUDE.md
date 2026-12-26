# Caudal — seguimiento local de inversiones y ahorro

Caudal es una aplicación de código abierto (AGPL-3.0) para seguir el patrimonio de un hogar:
cuentas, fondos, ETF, acciones, planes, depósitos y carteras de cualquier entidad. Todo se
ejecuta en la máquina del usuario. Se instala como add-on de Home Assistant (panel por Ingress)
o como imagen Docker independiente con usuarios propios.

## Stack

- Python 3.12, FastAPI, SQLAlchemy 2 + Alembic, SQLite en `/data`, APScheduler.
- Jinja2 (autoescape) + HTMX + Alpine.js (build CSP) + Chart.js. Sin Node en runtime.
- Interfaz traducible (gettext), español e inglés desde la primera versión.
- Gestión de dependencias con `uv`, versiones fijadas con hash.

## Principios del producto

- **Sin conexión con bancos ni servicios de terceros.** Los datos entran por importación
  manual de ficheros o alta a mano. La única salida de red a Internet es la descarga de precios
  públicos, desactivable por proveedor. A cada proveedor solo se envía el ISIN o el ticker, su
  identificador del instrumento y, si el proveedor lo exige, la clave de API del usuario; nunca
  posiciones, importes ni datos personales.
- **Sin formatos de banco en el código.** Cada formato de fichero es un *perfil de importación*
  declarativo (YAML): lo crea el usuario desde la interfaz o lo instala desde el catálogo de
  perfiles comunitarios (`profiles/community/`), donde entra sin verificar hasta que lo acepta.
  Los perfiles comunitarios son datos, no código, y llevan siempre una muestra inventada. Si un
  formato no cabe en el esquema de perfiles, se amplía el esquema; nunca se escribe un lector
  específico de una entidad.
- **Genérico.** Entidades, titulares (con porcentaje de titularidad), cuentas, divisa base y zona
  horaria son datos configurables. Ningún concepto propio de una entidad concreta en el modelo.
- **Exactitud.** Importes con `Decimal`, nunca `float`. Coste FIFO; un traspaso entre fondos
  conserva coste y fecha de adquisición. TWR y XIRR verificados con casos calculados a mano.

## Privacidad del repositorio (regla absoluta)

- El repositorio es público. **Ningún dato real** puede entrar en él: ni movimientos, ni
  importes, ni nombres de fondos de usuarios reales, ni nombres de personas, ni claves.
- La carpeta `private/` (en `.gitignore`) guarda los ficheros reales del mantenedor para probar
  en local. **Nunca copies nada de `private/`** a código, tests, perfiles, documentación,
  mensajes de commit o issues: ni valores, ni cabeceras, ni estructuras, ni nombres de entidades.
  Los perfiles del mantenedor solo entran en el catálogo comunitario cuando los aporta él: sin datos
  personales y con muestra inventada; el agente prepara la carpeta sin mirar `private/` (decisión del
  2026-12-25).
- Los tests y la demo usan solo datos y formatos inventados, generados en `demo/`.
- Antes de cada commit: `gitleaks protect --staged`. Si dudas de si algo deriva de `private/`,
  no lo incluyas y pregunta.

## Seguridad (obligatorio; bloquea el cierre de cada fase)

- Todo fichero subido es hostil: límites de tamaño, filas y columnas; tipo detectado por
  contenido; XML con `defusedxml`; XLSX con límites de descompresión; HTML sin ejecutar nada;
  nunca `eval`, fórmulas ni macros.
- Perfiles YAML con `yaml.safe_load` y validación estricta (pydantic, `extra="forbid"`). Un perfil
  no admite código, expresiones regulares sin límite, rutas ni URL.
- SQL solo con el ORM o consultas parametrizadas. Plantillas con autoescape.
- CSP estricta sin scripts ni estilos en línea, tokens CSRF, cabeceras de seguridad, cookies
  `Secure`, `HttpOnly`, `SameSite=Strict`.
- Exportaciones CSV/XLSX protegidas contra inyección de fórmulas (`=`, `+`, `-`, `@`).
- Salidas de red solo a dominios de una lista blanca en código; ninguna URL configurable.
- Autenticación: en Home Assistant, aceptar solo peticiones del proxy Ingress; en modo
  independiente, usuarios locales con argon2id, límite de intentos y sesiones con caducidad.
- Logs sin datos personales ni importes. Secretos nunca en código ni en logs.
- Contenedor sin root, sistema de ficheros de solo lectura salvo `/data`, capacidades mínimas.
- CI: ruff, mypy, pytest, bandit, semgrep, pip-audit, gitleaks y Trivy. Cada cambio pasa por el
  agente `seguridad` antes de integrarse; un hallazgo alto o crítico lo bloquea.

## Convenciones

- Código, identificadores, commits y comentarios en inglés. Documentación de usuario en
  español e inglés.
- Commits convencionales (`feat:`, `fix:`, `sec:`, `docs:`, `test:`, `chore:`).
- Toda función de cálculo o de importación lleva tests; los lectores de ficheros, además,
  pruebas de fuzzing con `hypothesis`.

## Flujo de trabajo

1. El orquestador (sesión principal) sigue `docs/SPEC.md` fase a fase.
2. Delega en los subagentes de `.claude/agents/` según su descripción.
3. Al cerrar una fase: tests en verde, revisión del agente `seguridad`, revisión del agente
   `revisor`, entrada en `CHANGELOG.md` y resumen para el mantenedor.
4. No se empieza una fase sin aprobación explícita del mantenedor.
5. Las decisiones de arquitectura se registran en `docs/DECISIONS.md`.
