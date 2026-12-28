# Sensores MQTT

Caudal puede publicar unos pocos **totales** como sensores de Home Assistant, para verlos en paneles y
automatizaciones. Es una función **solo del add-on**, **desactivada por defecto**, y que expone datos que
todos los usuarios de Home Assistant pueden ver. Lee esta página antes de activarla.

## Antes de activarla

- Necesitas el servicio MQTT de Home Assistant (por ejemplo, el add-on del broker Mosquitto). Caudal pide las
  credenciales al Supervisor en el momento de activarla; las mantiene solo en memoria y no las guarda en disco
  ni en los registros.
- **Visibilidad**: los valores son visibles para **todos los usuarios de Home Assistant**, también para los
  que en Caudal solo ven la portada (`guest`), y para cualquier cliente conectado al broker. Activa la
  publicación solo si todos esos usuarios pueden ver esas cifras.

## Activarla

En **Ajustes > Sensores de Home Assistant (MQTT)**:

1. Marca **Publicar sensores**. Antes de guardar, Caudal muestra el aviso de visibilidad.
2. Elige qué sensores publicar. Cada uno se activa o desactiva por separado.
3. Elige el **redondeo**: ninguno, o a 1, 10, 100 o 1 000 unidades de tu divisa base.
4. Guarda. Los sensores aparecen en Home Assistant por descubrimiento, en el dispositivo «Caudal».

Los sensores por titular (`Patrimonio de <titular>`) están desactivados por defecto: se activan uno a uno.

## Sensores disponibles

| Sensor | Qué muestra | Unidad | Por defecto |
| --- | --- | --- | --- |
| Patrimonio total | Patrimonio financiero del hogar: lo que hay en las cuentas, también el dinero de anticipos pendientes. | Divisa base | Activado |
| Patrimonio de *titular* | Parte del patrimonio financiero de cada titular, según su porcentaje, sin el dinero de otros de los anticipos pendientes. | Divisa base | Desactivado |
| Rentabilidad del año (TWR) | Rentabilidad ponderada por tiempo de 1 de enero a hoy; «desconocido» si no se puede calcular. | % | Activado |
| Ganancia del año | Variación del patrimonio menos las aportaciones netas. | Divisa base | Activado |
| Liquidez | Liquidez actual (ver [Previsión de ingresos y gastos](11-planned-expenses-liquidity.md)). | Divisa base | Activado |
| Gastos previstos (horizonte) | Gastos previstos dentro del horizonte. | Divisa base | Activado |
| Ahorro del último mes completo | Ingresos menos gastos del último mes completo. | Divisa base | Desactivado |
| Tasa de ahorro de 12 meses | Tasa de ahorro de los últimos 12 meses; «desconocido» si no hay datos suficientes. | % | Desactivado |
| Fecha del último precio | Fecha del precio más reciente. | Fecha | Activado |
| Última importación | Fecha y hora de la última importación confirmada. | Fecha y hora | Activado |
| Alerta de precio | Sensor binario (`binary_sensor`): «activado» si el último precio válido de algún instrumento en cartera o en seguimiento se ha movido respecto al anterior precio válido en al menos el umbral de subida o de bajada. | Activado/desactivado | Desactivado |
| Patrimonio neto (con bienes y deudas) | Patrimonio financiero más bienes menos deudas (ver [Bienes](19-assets-net-worth.md)). | Divisa base | Desactivado |
| Deuda pendiente total | Capital pendiente de todos los préstamos. | Divisa base | Desactivado |
| Días hasta la próxima revisión | El menor entre los préstamos; un solo número, nunca por préstamo. | Días | Desactivado |

Mientras haya un [anticipo a justificar](25-budget.md) pendiente, la suma de los titulares no coincide con «Patrimonio
total»: la diferencia es lo pendiente.

### Alerta de precio

En **Ajustes > Sensores de Home Assistant (MQTT)** eliges dos umbrales en porcentaje: **subida** y **bajada**
(de 0 a 100, hasta 2 decimales; por defecto 5 y 5). Un umbral de **0** desactiva esa dirección. El sensor se
activa cuando la variación entre el último precio válido y el anterior es igual o mayor que el umbral. Los
precios pendientes de revisión no cuentan, y un instrumento con un solo precio válido no genera alerta.

Está **desactivado por defecto** y, como los de ahorro, lo verán todos los usuarios de Home Assistant. Atributos
del sensor: `count` (cuántos instrumentos superan su umbral) y, si hay alerta, `change_pct` (variación en %
del movimiento mayor, **redondeada a entero**) y `direction` (`up` o `down`). No se publican decimales, fecha,
nombre ni identificador del instrumento: cifras exactas podrían cruzarse con precios públicos para deducir qué
instrumento tienes. Se actualiza
cuando se descargan o importan precios.

Nunca se publican movimientos, posiciones, instrumentos, cuentas ni entidades. Solo los totales de la lista.
Los nombres de titulares sí aparecen, porque forman parte del nombre del sensor.

## Frecuencia y desactivación

- Caudal publica al arrancar, al terminar la tarea diaria de precios y después de cada importación confirmada o
  cambio manual. Agrupa los cambios durante un minuto y no publica más de una vez por minuto. No consulta el
  broker periódicamente.
- Si Home Assistant reinicia, Caudal vuelve a publicar la configuración y los estados.
- Al **desactivar** un sensor, o la publicación entera, Caudal retira el sensor del broker. Al borrar un titular
  también se retira su sensor.
