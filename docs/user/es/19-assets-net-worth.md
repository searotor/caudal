# Bienes, índices y patrimonio neto

El menú **Patrimonio** reúne lo que tienes (viviendas, vehículos y otros bienes) y lo que debes (préstamos),
para ver tu patrimonio neto. **Las cifras estimadas no son tasaciones**: son un cálculo a partir de los datos que
tú das. Nada de esto sale de tu máquina.

## Bienes

En **Patrimonio > Bienes** un administrador da de alta cada bien: nombre, clase (inmueble, vehículo u otro),
subtipo, divisa, fecha y precio de adquisición, titulares con su porcentaje y el modelo de valoración. La tabla
muestra por cada bien su valor, la deuda asociada, el neto y el **LTV** (deuda dividida entre valor). Si la deuda
supera al valor, aparece un aviso.

Los bienes no tienen rentabilidad: la TWR y la XIRR siguen siendo solo las de tus inversiones.

## Modelos de valoración

Entre dos valoraciones tuyas, Caudal estima el valor con uno de estos modelos y siempre lo marca como
**estimado**, con la base (origen y fecha), el modelo y la fecha del último dato:

- **Índice oficial** (inmuebles): el valor sigue la variación de una serie de precios de vivienda.
- **Tabla de antigüedad** (vehículos): porcentaje sobre el precio como nuevo según los años de uso (tabla española
  de Hacienda incluida). El precio de referencia lo escribes tú.
- **Tasa anual fija**: el valor sube o baja el porcentaje que indiques cada año.
- **Sin modelo**: se mantiene la última valoración.

## Valoraciones, venta y avisos

Una **valoración** (tasación, compraventa o estimación propia) sustituye a la estimación desde su fecha. Al
**vender** un bien, deja de tener valor desde la fecha de venta. Si aún tiene deuda, registra primero la
cancelación del préstamo o desasocia el préstamo en el mismo formulario; vender no cancela el préstamo.

El cargo de una compra o el abono de una venta en tu cuenta no son gasto ni ingreso: dales la categoría
«Entre cuentas propias» (interna).

## Índices de vivienda

En **Patrimonio > Índices** ves las series con su último punto y la variación media anual a 5 y 10 años, que es un
dato histórico y no una previsión. Puedes:

- Activar una fuente oficial (INE, Eurostat o FHFA) en **Proveedores de precios**; están desactivadas. Caudal
  descarga la tabla completa y la filtra en tu máquina: a la fuente solo llega el identificador de la tabla, y
  verá tu dirección IP. El texto que buscas no se envía.
- Crear una **serie propia** y escribir sus puntos, o subir un CSV con la cabecera `series;date;value`.

Un punto descargado que varía más de un 25 % respecto al anterior queda **en revisión** y no se usa hasta que lo
aceptas.

## Patrimonio neto

**Patrimonio > Patrimonio neto** suma tus activos financieros y el valor de tus bienes y resta lo pendiente de tus
préstamos. Se puede ver por titular y en 1 año, 5 años o todo el histórico. Los bienes o préstamos sin titulares
solo cuentan en el total del hogar. En el **Resumen**, cuando hay bienes o préstamos, aparecen el patrimonio neto y
el patrimonio financiero (la cifra de siempre).
