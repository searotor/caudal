# Ahorro y proyección

La pantalla **Ahorro y patrimonio neto** responde a una pregunta: de cuánto ha crecido tu patrimonio cada
mes, cuánto se debe a lo que ahorras y cuánto a la rentabilidad de tus inversiones. Incluye además una
proyección, que es una **simulación** con supuestos que tú eliges.

## El puente del patrimonio

Cada mes, la variación del patrimonio del hogar (`ΔV`) se reparte en tres partes:

- **Ahorro (S)**: lo que entra menos lo que sale en ingresos y gastos (ver
  [Ingresos y gastos](08-income-expenses.md)).
- **Rentabilidad (R)**: la ganancia de tus inversiones del mes, sin contar los intereses y comisiones que ya
  están en el ahorro.
- **Otros (X)**: movimientos que no son ni ahorro ni rentabilidad: categorías internas, ajustes,
  transferencias sin pareja y aportaciones de cuentas sin seguimiento de flujos. Si todo está bien
  registrado, suele estar cerca de cero. Si no, es la pista para revisar.

La igualdad es exacta: **ΔV = S + R + X**. La pantalla muestra las tres partes en barras apiladas por mes y
la suma de los últimos 12 meses. No muestra porcentajes «del crecimiento» cuando el patrimonio no ha subido.

### Ejemplo inventado

En un mes, el patrimonio pasa de 50 000,00 a 51 600,00 (ΔV = 1 600,00). Las partes son:

| Parte | Importe | Origen |
| --- | --- | --- |
| Ahorro (S) | 1 246,20 | Ingresos 2 501,20 menos gastos 1 255,00. |
| Rentabilidad (R) | 353,80 | La ganancia del mes (350,00) más 3,80, que son los resultados de cuenta (intereses menos comisiones) ya incluidos en el ahorro. |
| Otros (X) | 0,00 | Un traspaso interno de 300,00 y su compra de fondo se anulan. |

Comprobación: 1 246,20 + 353,80 + 0,00 = 1 600,00.

## La proyección (simulación)

La proyección extiende tu patrimonio actual con un ahorro mensual constante y una rentabilidad anual que
tú decides. Partiendo del patrimonio al cierre del último mes completo:

- Cada mes, el patrimonio crece con la rentabilidad mensual equivalente (la anual repartida en meses
  compuestos) y se suma el ahorro mensual.
- El **ahorro mensual** sale del escenario estimado de la
  [previsión](11-planned-expenses-liquidity.md): la media mensual de lo que dejan tus partidas previstas en los
  12 meses siguientes (ingresos menos gastos), más la media mensual de lo habitual no previsto, que sale de la
  estimación del [presupuesto](25-budget.md), con la cuota completa de los préstamos. En la pantalla eliges la
  ventana de **3 o 12 meses** para esa media. Si no hay historial suficiente para la ventana elegida, no hay
  proyección.
- La **rentabilidad anual supuesta** es 3,00 % por defecto, entre −20 % y 20 %.
- El **horizonte** va de 12 a 600 meses (120 por defecto).
- La gráfica dibuja siempre la misma serie con rentabilidad 0 % al lado, para que veas cuánto aporta la
  rentabilidad y cuánto el ahorro.

Con un patrimonio inicial de 10 000,00, un ahorro de 500,00 al mes y una rentabilidad que da un 1 % mensual,
el patrimonio a los tres meses es 11 818,06. Sin rentabilidad, sería 11 500,00.

Junto al gráfico aparece siempre este texto:

> Simulación con supuestos constantes elegidos por ti. No es una previsión ni un consejo de inversión; la
> rentabilidad real varía y puede ser negativa.

La proyección no es una previsión, ni un consejo, ni una garantía. Los mercados no dan una rentabilidad
constante. Úsala para comparar escenarios, no para decidir sola.

## Ajustar los supuestos

Los controles de la proyección (ventana de la media de lo no previsto, rentabilidad y horizonte) se pueden cambiar en la pantalla sin
guardar nada. Para que se recuerden, guárdalos en **Ajustes > Proyección del ahorro**, donde también están el
horizonte y la ventana de ahorro por defecto.
