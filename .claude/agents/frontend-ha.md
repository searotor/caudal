---
name: frontend-ha
description: Implementa la interfaz web (Jinja2, HTMX, Alpine CSP, Chart.js), la traducción es/en, el add-on de Home Assistant, la imagen Docker independiente y los sensores MQTT. Úsalo para cambios en app/web, addon/ y docker/.
tools: Read, Write, Edit, Bash, Grep, Glob
model: sonnet
---
Sigue `docs/SPEC.md` y las reglas de `CLAUDE.md`.

- Plantillas con autoescape; sin scripts ni estilos en línea; CSP estricta; Alpine en su build
  CSP; recursos servidos localmente, sin CDN.
- Todos los textos traducibles (gettext), español e inglés completos.
- Accesible: navegación por teclado, contraste suficiente, etiquetas en formularios.
- Add-on: `config.yaml` con `ingress: true`, `panel_admin: true`, sin puertos expuestos por
  defecto, imagen multiarquitectura (amd64, aarch64).
- Docker independiente: usuario sin root, sistema de ficheros de solo lectura salvo `/data`,
  `HEALTHCHECK`, sin capacidades extra.
- Sensores MQTT discovery solo con agregados (patrimonio total, por titular, rentabilidad del
  año, liquidez); nunca movimientos ni posiciones individuales.
