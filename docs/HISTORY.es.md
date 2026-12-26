# Cómo se ha desarrollado Caudal

[English](HISTORY.md)

Este documento cuenta cómo se ha llegado a la versión 1.0, para que quien lo use o lo revise sepa de dónde sale.
Recoge el camino hasta la versión 1.0, publicada el 26 de diciembre de 2026.

## Quién hace qué

- **El mantenedor** decide qué se construye y en qué orden, aprueba cada fase antes de empezarla, responde a las
  decisiones abiertas y prueba cada entrega en su propia instalación de Home Assistant y en sus dispositivos (móvil,
  tableta y ordenador). No ha escrito ni revisado el código.
- **Un asistente de programación con IA** (Claude Code, de Anthropic) escribe todo lo demás: especificación, código,
  pruebas, documentación y revisiones. Trabaja como una sesión principal que sigue la especificación fase a fase y
  reparte el trabajo entre agentes especializados, definidos en `.claude/agents/`:
  - `arquitecto`: especificación (`docs/SPEC.md`), modelo de datos y esquema de perfiles de importación;
  - `calculo-financiero`: valoración, coste FIFO, traspasos, TWR y XIRR;
  - `backend`, `importacion` y `frontend-ha`: API y base de datos, importador por perfiles, e interfaz y add-on;
  - `seguridad`: modelo de amenazas y revisión de cada cambio antes de integrarlo;
  - `revisor`: revisión independiente al cerrar cada fase;
  - `apoyo`: datos de demostración inventados, documentación y registro de cambios.

## Reglas desde el primer día

Las reglas de `CLAUDE.md` se fijaron antes de escribir código y se han aplicado en cada cambio:

- **Ningún dato real en el repositorio.** El mantenedor prueba con sus ficheros reales solo en su equipo, en una
  carpeta que nunca se versiona; las pruebas, la demostración y la documentación usan solo datos inventados. Antes
  de cada commit se pasa `gitleaks`.
- **Sin formatos de bancos en el código**: cada formato es un perfil declarativo que crea el usuario.
- **Exactitud**: importes con `Decimal`; los cálculos de rentabilidad se verifican con casos calculados a mano y con
  un oráculo independiente sobre la demostración.
- **Seguridad**: todo fichero subido se trata como hostil; CSP estricta, CSRF, autenticación propia o por el proxy de
  Home Assistant, contenedor sin privilegios. Un hallazgo alto o crítico de la revisión de seguridad bloquea la
  integración.

## Etapas

| Etapa | Fechas (2026) | Qué se hizo |
| --- | --- | --- |
| Fase 0 | 19-20 dic | Especificación, modelo de amenazas, esquema de perfiles y generador de datos de demostración. El mantenedor respondió las decisiones abiertas (niveles de usuario, proveedores de precios, perfiles comunitarios). |
| Fases 1 a 6 | 20-21 dic | Núcleo y motor de cálculo; proveedores de precios; importador por perfiles; posiciones y conciliación; ingresos, gastos y ahorro; interfaz en español e inglés, add-on, Docker y MQTT; endurecimiento, pruebas de extremo a extremo y documentación. Cada fase cerró con pruebas en verde, revisión de seguridad, revisión independiente y aprobación del mantenedor. |
| 0.1.0.dev1 a dev15 | 22-24 dic | Quince entregas de prueba instaladas por el mantenedor en su Home Assistant. Cada una recogía lo que encontraba al usarlo: funciones nuevas, correcciones y mejoras de uso. La dev15 cerró con una auditoría en cinco rondas con tres agentes (atacante, experto y desarrollador) contra una instancia local con datos inventados. |
| 1.0.0rc1 | 24 dic | Primera versión candidata: documentación reescrita, retención de intereses, ajustes para tableta y sugerencias de categoría con un modelo local pequeño. |
| 1.0.0rc2 | 24 dic | Corrección urgente: las copias de seguridad de Home Assistant de las versiones anteriores no incluían la base de datos. Se encontró al probar la restauración antes de la 1.0. |
| 1.0.0rc3 | 24 dic | Las mejoras pedidas tras probar la rc1 (impuestos por país, lista de revisión, comprobación con el banco, bandeja de pendientes, Safari), copias más seguras en las actualizaciones, una pasada de optimización y una auditoría de seguridad en rondas hasta que una ronda no encuentra nada nuevo. |
| 1.0.0rc4 | 25 dic | Revisión visual aprobada, pantallas para importar ficheros de Portfolio Performance y CSV de precios, logotipo nuevo. |
| 1.0.0rc6 | 25 dic | Aceptación masiva de participaciones, catálogo comunitario de perfiles de importación, búsqueda de perfiles nuevos, corrección de separadores de miles en formularios y manual ilustrado. |
| 1.0.0rc7 | 25 dic | Intereses y comisiones correctos en la ficha de una cuenta de efectivo, aviso cuando una retención no es la habitual, capítulo con todos los avisos y licencias del software incluido. |
| 1.0.0 | 26 de diciembre de 2026 | Primera versión pública. |

## Cómo se ha probado

- Unas 8.000 pruebas automáticas: unitarias, de propiedades (`hypothesis`), de fuzzing de los lectores de ficheros,
  de API, de migraciones, de copia y restauración, y de extremo a extremo con navegador en varios tamaños de pantalla.
- Análisis estático y de dependencias: ruff, mypy estricto, bandit, semgrep, pip-audit, gitleaks y Trivy.
- Auditorías de seguridad hechas por agentes de IA, atacando solo instancias locales con datos inventados.
- Uso real por el mantenedor, con sus datos, en su instalación. Sus datos no han entrado en el repositorio.

## Límites de este proceso

Todo lo anterior lo ha hecho o lo ha comprobado una IA, salvo las pruebas de uso del mantenedor. Ninguna persona ha
auditado el código. Ver el [descargo de responsabilidad](../README.es.md#descargo-de-responsabilidad).
