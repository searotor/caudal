# Carteras e informes

Una cartera junta posiciones de una o varias cuentas para seguirlas como un todo, con sus propios objetivos. Los
informes responden preguntas sobre lo que tienes: de dónde viene la ganancia, qué cuesta, cuánto puede caer. Caudal
calcula y compara. No te recomienda qué comprar o vender, ni calcula el impuesto que debes pagar. Las órdenes las das
tú en tu entidad.

Todo está en **Carteras**, con tres pestañas: **Posiciones**, **Mis carteras** e **Informes**.

## Crear una cartera

Hace falta ser administrador.

1. Abre **Carteras** y pulsa la pestaña **Mis carteras**.
2. En **Carteras propuestas** hay una por cada cuenta de valores sin cartera. Cambia el nombre si quieres y pulsa
   **Crear esta cartera**.
3. O pulsa **Cartera nueva**, escribe el nombre y pulsa **Crear cartera**. Después eliges sus posiciones en
   **Posiciones de la cartera** y pulsas **Guardar posiciones**.

Cada posición de una cuenta está como mucho en una cartera. Los fondos se muestran aparte de las acciones y los ETF.

![Mis carteras](img/portfolios/01-carteras.png)

## Poner objetivos

El objetivo es la parte de la cartera que quieres en cada posición.

1. Abre la cartera y baja a **Objetivos**.
2. Escribe el porcentaje de cada instrumento. Todos vacíos, o la suma exacta de 100.
3. En **Más opciones** puedes poner el **Importe mínimo por orden**, la **Cuenta que recibe el dinero** y si
   **Se puede traspasar sin tributar**.
4. Si quieres un instrumento que aún no tienes, usa **Añadir un instrumento que aún no tienes**.
5. Pulsa **Guardar objetivos**.

Ejemplo inventado: 50 en un fondo mundial, 30 en renta fija y 20 en un monetario suman 100.

En **Ajustes de la cartera** está el margen: cuánto puede separarse una posición antes de salir como **Fuera del
margen**. Es el menor de **Margen en puntos** y **Margen como parte del objetivo (%)**. Ahí eliges también la
**Referencia con la que comparar** y el **Coste máximo para reducir una acción o ETF**. Pulsa **Guardar ajustes**.
**Archivar cartera** suelta sus posiciones; **Borrar cartera** la borra, pero los movimientos se quedan. Una archivada vuelve con **Recuperar cartera**.

![Objetivos de una cartera](img/portfolios/02-objetivos.png)

## Dinero para aportar

Reparte un importe entre las posiciones para acercarte a los objetivos, sin vender nada.

1. Abre la cartera, pestaña **Reparto**.
2. En **Dinero para aportar**, escribe **Importe** y pulsa **Calcular**.
3. Lee cuánto va a cada posición, con las unidades, la **Comisión** y el peso antes y después.

Ejemplo inventado: tienes 6.000,00 en A y 4.000,00 en B, con objetivo 50 y 50, y aportas 1.000,00. Todo va a B, que
queda en 5.000,00. A, que ya está por encima, recibe 0,00.

El importe no se guarda. Las cifras son aproximadas: la orden se hará a otro precio. **Precio antiguo** avisa de que
conviene actualizar los precios antes.

![Dinero para aportar](img/portfolios/03-aportar.png)

### Volver a los objetivos

Debajo, **Volver a los objetivos** dice cuánto habría que aportar para que todo quede en su margen, y
**Distancia a los objetivos** cuánto se separa cada posición.

- Si tu país permite traspasar fondos sin tributar (se elige en **Ajustes**), **Con traspasos entre fondos** enseña
  de qué fondo a qué fondo se movería.
- Para lo que pasa de su objetivo y no se traspasa (acciones y ETF), pulsa **Ver qué supone reducir lo que pasa de su
  objetivo y no se traspasa**: compara **Dejarlo como está** con **Reducirlo**, con la plusvalía, la comisión y la
  estimación del impuesto. Hace falta el porcentaje de **Ajustes**.

## Informes

En la pestaña **Informes** hay siete preguntas y una página de resumen. Arriba eliges **Qué mirar** (todo, una
cartera, una entidad o un titular) y, donde tiene sentido, el **Periodo**. Pulsa **Mostrar**. Ningún informe cambia
nada.

| Informe | Pregunta |
| --- | --- |
| **Resultado** | ¿De dónde viene lo que he ganado? Separa lo que aporta el instrumento de lo que aporta la divisa. |
| **Comparación** | ¿Cómo habría ido el mismo dinero en una referencia más sencilla? |
| **Reparto** | ¿Cuánto pongo en cada posición para mantener mis objetivos? |
| **Venta y traspaso** | ¿Qué pasa si saco dinero? |
| **Costes** | ¿Cuánto me cuesta cada año? |
| **Caídas** | ¿Cuánto puedo llegar a perder? |
| **Concentración** | ¿Dependo demasiado de algo? |

**Revisión** junta las siete respuestas en una página, con el botón **Imprimir**.

![Revisión](img/portfolios/05-revision.png)

### Comparar con una referencia

1. En **Mis carteras**, en **Referencias para comparar**, pulsa **Referencia nueva**.
2. Elige **Mezcla de instrumentos** (con sus pesos, reajustada cada año) o **Tasa anual fija**, como la de un
   depósito.
3. Pulsa **Guardar referencia** y elígela en los **Ajustes de la cartera**.

En una mezcla usa fondos de acumulación: el precio de uno de reparto no recoge sus dividendos.

### Dinero para sacar

1. Abre el informe **Venta y traspaso**.
2. En **Desde**, elige de dónde. Escribe **Importe** y pulsa **Calcular**.
3. Verás la ganancia o pérdida que dejaría cada posición, contando primero las compras más antiguas.

**La estimación del impuesto usa el porcentaje que escribas en Ajustes. No es tu declaración.** Sin porcentaje, no
hay cifra. Los planes de pensiones quedan fuera. Si una posición no alcanza, pone **No llega a ese importe**.

![Dinero para sacar](img/portfolios/04-sacar.png)

## Datos que escribes tú

- **Comisión del bróker**: en la cuenta de valores, **Comisión del bróker por orden**; escribe la comisión fija, el
  porcentaje y el mínimo, y pulsa **Guardar comisión**.
- **Gasto anual**: en la página de un fondo o ETF, **Gasto anual (%)** y **Guardar gasto anual**.
- **Precios antiguos**: en la página del instrumento, **Precios antiguos desde un fichero** (ver
  [Precios](07-prices.md)).
- **Ajustes > Carteras e informes**: porcentaje para estimar el impuesto, si tu régimen es el común, meses alrededor
  de una pérdida, garantía de depósitos, límite de concentración y pérdidas de años anteriores. Pulsa **Guardar ajustes de carteras**.

## Si algo no sale

- **«Guardar objetivos» está apagado**: la suma no es 100 o una casilla tiene más de dos decimales. Al abrir una
  cartera que ya tenía objetivos, las cifras pueden salir con cuatro decimales: vuelve a escribirlas.
- **Sale «No se sabe»**: falta un dato (un precio, el porcentaje del impuesto o una referencia). El texto de al lado
  dice cuál.
- **Una cifra lleva «Coste estimado»**: parte de la posición se dio de alta con un coste aproximado.
- **Una posición no aparece en la cartera**: está en otra cartera. Cada posición solo puede estar en una.
