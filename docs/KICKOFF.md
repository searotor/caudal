# Arranque con Claude Code

## Preparación (una vez)

1. Clona el repositorio en el Mac: `git clone https://github.com/searotor/caudal.git`.
2. Crea la carpeta `private/` en la raíz (está en `.gitignore`) y deja en ella tus ficheros
   reales y el XML de Portfolio Performance. No salen de tu equipo.
3. Comprueba que `git status` no muestra nada de `private/`.
4. Abre Claude Code en la carpeta con Opus 5.5: `claude --model opus`.

## Mensaje de arranque para el orquestador

```
Lee CLAUDE.md y los documentos de docs/. Fase 0:

1. Con el agente arquitecto, completa docs/SPEC.md (modelo de datos, cálculos, interfaces
   internas, pantallas, sensores, criterios de aceptación por fase) y cierra la versión 1 del
   esquema de docs/IMPORT_PROFILES.md. Puedes examinar los ficheros de private/ para
   comprobar que el esquema cubre formatos reales, pero no copies nada de ellos a ningún
   fichero del repositorio.
2. En paralelo, con el agente seguridad, completa docs/THREAT_MODEL.md con STRIDE por
   componente y la lista de ASVS nivel 2 aplicable.
3. Con el agente apoyo, prepara el generador de datos de demostración en demo/ (todo inventado).
4. Pasa SPEC y THREAT_MODEL al revisor, aplica sus observaciones y muéstrame un resumen con
   las decisiones abiertas.

No escribas código de la aplicación ni empieces la fase 1 sin mi aprobación.
```
