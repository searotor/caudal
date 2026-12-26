# Evaluación de proveedores de precios de fondos (SPEC 7.3)

Fecha de consulta: 2026-12-20. Solo se leyeron páginas públicas; no se creó ninguna cuenta.

## Muestra

`funds_sample_60.csv`: 60 ISIN públicos de fondos UCITS (no ETF), elegidos de listados públicos y
**sin relación con las carteras del mantenedor**. Cada ISIN tiene dígito de control válido y se
verificó con la API pública de OpenFIGI (tipo «Open-End Fund»). No se usaron los proveedores
evaluados para elegirlos ni para verificarlos.

- Clase: 24 renta variable, 14 renta fija, 10 monetarios, 12 mixtos.
- Domicilio: 25 LU, 8 FR, 7 IE, 7 DE, 6 ES, 5 GB, 1 AT, 1 BE.
- Divisa de la clase: 49 EUR, 5 USD, 5 GBP, 1 CHF. Acumulación 46, distribución 14.
- 39 gestoras distintas (como mucho 4 por gestora); 51 de gestión activa y 9 indexados.

Los nombres son abreviados y orientativos; la prueba solo usa el ISIN y la divisa.

## Cómo repetir la prueba

```sh
read -rs CAUDAL_EODHD_KEY && export CAUDAL_EODHD_KEY    # la clave no se ve ni queda en el historial
uv run python scripts/eval_fund_providers.py eodhd                       # búsqueda + cierres: 2 llamadas por ISIN
uv run python scripts/eval_fund_providers.py eodhd --direct --limit 15   # ISIN.EUFUND: 1 llamada por ISIN
uv run python scripts/eval_fund_providers.py eodhd --sample mis_isin.txt # uno por línea, fuera del repositorio
unset CAUDAL_EODHD_KEY
```

Imprime solo porcentajes: ISIN resueltos, con precio en uno de los dos últimos días hábiles y con
al menos un año de histórico (358 días o más, porque el plan gratuito sirve justo un año), y
cuántos ISIN probó del total. Se detiene si el proveedor avisa de cuota agotada
(`E_PROVIDER_QUOTA`, respuesta 402 o 429) o rechaza la clave. Ejecútala solo contra proveedores
cuyas condiciones permitan el acceso automatizado.

## Candidatos

| Proveedor | Clase | Clave | Cuota gratuita | Fondos por ISIN | Condiciones de uso (2026-12-20) | Veredicto |
| --- | --- | --- | --- | --- | --- | --- |
| EOD Historical Data (`eodhd.com`) | API oficial documentada (REST, JSON) | Sí, del usuario | 20 peticiones al día y 1 año de histórico; el plan más barato que cubre 100 instrumentos ronda 20 €/mes (100 000 peticiones al día) | Sí, como `ISIN.EUFUND` (unos 2 000 fondos europeos según su blog de 2019; cobertura actual sin verificar) | Permiten al usuario no profesional guardar y analizar los datos para uso privado y no comercial; prohíben redistribuir y compartir el acceso ([condiciones](https://eodhd.com/financial-apis/terms-conditions)) | **Compatible** con la clave propia del usuario; el plan gratuito no llega a 100 instrumentos |
| Yahoo Finance (`query1.finance.yahoo.com`) | Fuente no oficial (JSON no documentado) | No | Sin cuota publicada | Sí en la práctica: la búsqueda por ISIN devuelve un símbolo `0P…` | Prohíben acceder o recopilar datos por medios automatizados sin permiso previo, §2(d) ([condiciones](https://legal.yahoo.com/ie/en/yahoo/terms/otos/index.html)) | **No compatible**. Ya aprobado para ETF y acciones como no oficial, desactivado y con «entiendo» (D-08) |
| onvista (`api.onvista.de`) | Fuente no oficial regional (Alemania, JSON) | No | Sin cuota publicada; devolvió 429 a las pocas peticiones manuales | Sí en la práctica | Prohíben la descarga automatizada sin consentimiento expreso ([Nutzungsbedingungen §6](https://www.onvista.de/nutzungsbedingungen), [AGB §3.3](https://www.onvista.de/agb)) | **No compatible** |
| Financial Times (`markets.ft.com`) | Fuente no oficial (JSON con HTML dentro) | No | Sin cuota publicada | Sí (`ISIN:EUR`) | No se pudieron leer las condiciones actuales; las archivadas restringen guardar contenido en bases de datos. Devuelve el valor liquidativo con **2 decimales** | **No adoptado**: condiciones sin verificar y precisión insuficiente |
| Morningstar (widgets públicos) | Fuente no oficial | No | — | Sí en la práctica | Prohíben la extracción automatizada o sistemática de datos (condiciones globales; leídas en extractos) | **No compatible** |
| Twelve Data, FMP, Alpha Vantage, Tiingo, Marketstack | APIs oficiales con clave | Sí | 25–800 peticiones al día según el caso | No hay cobertura fiable de fondos UCITS por ISIN en el plan gratuito | — | **No útiles** para fondos europeos |

Ninguna fuente comunitaria regional de valores liquidativos con condiciones compatibles y formato
estructurado se encontró en esta ronda (las webs españolas consultadas prohíben la reproducción
sin consentimiento escrito).

## Cobertura

La prueba solo se ejecuta contra proveedores cuyas condiciones permiten el acceso automatizado. La
ejecuta el mantenedor en local con su clave y comunica solo los porcentajes.

| Fecha | Proveedor | Modo | Probados | Resueltos | Precio reciente | 1 año | Nota |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-20 | eodhd (plan gratuito) | `--direct --limit 18` | 6 de 18 | 83 % | 83 % | 0 % | Se detuvo por cuota (la clave se comparte con otro programa); el criterio de un año exigía 365 días y el plan sirve justo uno: corregido a 358 |
| 2026-12-20 | eodhd (plan de pago temporal) | `--direct` (`ISIN.EUFUND`) | 60 de 60 | 100 % | 98 % | 100 % | Sin errores |
| 2026-12-20 | eodhd (plan de pago temporal) | búsqueda (como al dar de alta una fuente) | 60 de 60 | 97 % | 95 % | 97 % | Sin errores |

## Estabilidad (14 días)

Pendiente: requiere 14 ejecuciones diarias seguidas de la prueba anterior.

El mantenedor confirmó el 2026-12-20 que ningún ISIN de la muestra coincide con sus fondos.
