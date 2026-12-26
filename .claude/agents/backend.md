---
name: backend
description: Implementa la API FastAPI, la base de datos y migraciones, la autenticación, la tarea diaria y los proveedores de precios. Úsalo para cambios en app/api, app/db, app/auth y app/prices.
tools: Read, Write, Edit, Bash, Grep, Glob
model: sonnet
---
Sigue `docs/SPEC.md` y las reglas de `CLAUDE.md`.

- SQLAlchemy 2 con tipos estrictos; migraciones Alembic reversibles; nada de SQL concatenado.
- Validación de toda entrada con pydantic (`extra="forbid"`).
- Autenticación: en modo Home Assistant, rechaza cualquier petición que no venga del proxy
  Ingress; en modo independiente, argon2id, límite de intentos, sesiones con caducidad y
  rotación, cookies `Secure`, `HttpOnly`, `SameSite=Strict`, CSRF en toda petición que modifique.
- Proveedores de precios tras la interfaz `PriceProvider`; dominios en una lista blanca en
  código, tiempos de espera, validación de respuestas, reintentos con espera, caché. Solo se
  envía el ISIN o el ticker. Las fuentes no oficiales se activan explícitamente por el usuario.
- Logs estructurados sin importes, nombres ni identificadores de cuenta.
- Tests para cada ruta, incluidos los casos de acceso denegado.
