# Primera carga

La primera carga pone en Caudal tu patrimonio y su histórico. Se hace una vez; después, el ritual mensual solo
añade los ficheros nuevos. La pantalla **Primeros pasos** (solo `admin`) lista los pasos, marca los que están
hechos y enlaza cada uno con su pantalla.

Los pasos van en este orden, porque cada uno usa datos del anterior: primero la configuración general, después
la estructura (entidades, titulares y cuentas), luego los instrumentos y el histórico, y al final los precios y
la conciliación.

## Antes de empezar

- Entra como `admin`. Sin ese nivel no puedes dar de alta nada ni importar.
- Reúne, por cada cuenta, los extractos y los ficheros de operaciones que tu entidad te deje descargar. Si la
  entidad ofrece un fichero de posiciones reciente, mejor todavía.
- Decide la divisa base de los totales (normalmente, la de tu cuenta principal). Elígela antes de la primera
  carga.

## Paso 1. Ajustes generales

En **Ajustes**, tarjeta **General**:

1. **Divisa base**: la moneda en la que se muestran los totales, las rentabilidades y los gráficos. Los importes
   en otras monedas se convierten con los tipos de cambio del BCE.
2. **Zona horaria**: la que se usa para las fechas y para la hora de la descarga diaria de precios. Elige la
   ciudad que corresponda.
3. **Idioma predeterminado**: en el add-on, el idioma de la interfaz para todos. En Docker, el de la página de entrada; después cada usuario ve el idioma que tenga asignado en **Usuarios**.
4. **País por defecto**: rellena el país de las entidades nuevas. Lo puedes cambiar en cada una.
5. **Hora de la actualización diaria de precios** y **Días antes de considerar antiguo un precio**. Los valores
   por defecto sirven para empezar.

Pulsa **Guardar ajustes**.

Si tienes cuentas remuneradas o depósitos, revisa también la tarjeta **Impuestos retenidos en origen** (España ya
viene rellenada; las reglas usan el país por defecto) y la tarjeta **Depósitos**, con la retención que se rellena en
los depósitos nuevos (ver [Depósitos e intereses](21-deposits.md)).

## Paso 2. Entidades

En **Sistema > Entidades**, da de alta cada banco, bróker o gestora:

1. Pulsa **Entidad nueva**.
2. Escribe el **nombre** y el **país** (código de dos letras).
3. Guarda. Una entidad se puede archivar cuando deja de tener cuentas, sin perder su historial.

Cualquier nombre sirve: Caudal no trae una lista de entidades.

## Paso 3. Titulares

En **Sistema > Titulares**, da de alta a cada persona que tenga una parte de las cuentas:

1. Pulsa **Titular nuevo**.
2. Escribe el **nombre**. Es un alias para las pantallas y para los sensores de Home Assistant.
3. Opcional: **Nombre del sensor (opcional)**, solo con minúsculas, cifras y guiones bajos. Solo se usa si activas los sensores
   MQTT (ver [Sensores MQTT](12-mqtt.md)).

Los porcentajes de titularidad no se escriben aquí, sino en cada cuenta (paso siguiente).

## Paso 4. Cuentas

En **Cuentas**, pulsa **Cuenta nueva** y rellena:

- **Nombre** y **Entidad**.
- **Tipo**:
  - `Cuenta corriente` (`current`).
  - `Ahorro` (`savings`).
  - `Tarjeta de crédito` (`credit_card`).
  - `Depósito a plazo` (`term_deposit`), con su fecha de vencimiento.
  - `Intermediación` (`brokerage`), para valores.
  - `Cuenta de fondos` (`fund_account`).
  - `Plan de pensiones` (`pension_plan`).
  - `Cartera gestionada` (`managed_portfolio`).
- **Divisa** (código ISO, por ejemplo `EUR`).
- **Cuenta de liquidación**: en una cuenta de valores o de fondos, la cuenta corriente desde la que se pagan las
  compras y ventas. Déjala vacía si la cuenta tiene su propio efectivo.
- **Últimos dígitos (opcional)**: solo para distinguir cuentas parecidas.
- **Abierto el**: fecha de apertura, si la conoces.
- **Cuenta como liquidez**. Después, al editar la cuenta, aparece también **Cuenta para ingresos y gastos**: viene
  activada en las cuentas corrientes, de ahorro y tarjetas de crédito; si la cuenta es de valores o de fondos,
  déjala desactivada.
- **Titulares y porcentaje de titularidad**: añade cada titular con su porcentaje. La suma de cada cuenta tiene
  que ser exactamente 100,0000. Con tres titulares a partes iguales: 33,3333, 33,3333 y 33,3334.

Una cuenta sin titulares pertenece al hogar, pero no aparece en las vistas por titular.

## Paso 5. Instrumentos

Un instrumento es un fondo, un ETF, una acción u otro activo que se valora. Puedes crearlos de dos formas:

- **A mano**: en **Carteras**, pulsa **Instrumento nuevo** y escribe el **ISIN o ticker**, el **nombre**, la
  **divisa**, el **tipo** y la **clase de activo**. Pulsa **Crear instrumento**.
- **Al importar**: los instrumentos que aparecen por primera vez en una vista previa se crean solos, con su
  ISIN o ticker, y quedan con precio automático. Confirma después su fuente de precio (paso 8).

Si solo quieres seguir el precio de un activo que no tienes, usa **Seguir el precio sin tener el instrumento**.

## Paso 6. Histórico de movimientos

Hay dos formas de cargar movimientos. Puedes combinarlas.

### Con ficheros de tu entidad

1. Crea un **perfil de importación** para cada formato de fichero. En **Datos > Perfiles**, pulsa
   **Crear un perfil a partir de un fichero** (el asistente lee una muestra y te propone las columnas), o toma
   uno del **Catálogo de perfiles** de la comunidad con **Añadir**.
2. Verifica el perfil con un fichero tuyo, en **Verificar un perfil**. Un perfil sin verificar no se puede usar
   para importar (ver [Perfiles de importación](05-import-profiles.md)).
3. Importa cada extracto y fichero de operaciones de cada cuenta, **del más antiguo al más reciente**, desde
   **Importar** (menú **Datos**). Puedes solapar ficheros: los movimientos repetidos se descartan y lo indica la
   vista previa.
4. Revisa la vista previa y pulsa **Confirmar la importación**. El proceso completo está en
   [Importar ficheros](04-importing-files.md).

### A mano

Para movimientos sueltos o para una cuenta sin ficheros, en **Movimientos** pulsa **Movimiento nuevo** y rellena
fecha, cuenta, tipo, importe y, si es una operación de valores, instrumento, unidades y precio. Al guardar, el
movimiento queda en el historial de la cuenta. Un movimiento hecho a mano se puede editar o borrar mientras no
esté vinculado a un traspaso, a un depósito o a una cuota de préstamo.

Si la entidad no te deja descargar el histórico completo, sigue con el paso 7.

## Paso 7. Posición de apertura

Cuando el histórico no llega a una fecha de partida, usa un fichero de posiciones con una fecha `f₀` (la fecha de
corte):

1. Crea un perfil de tipo `positions` e importa el fichero. Quedará como instantánea de la cuenta a fecha `f₀`.
2. Abre la instantánea en **Conciliación** y pulsa **Usar como posición inicial**.

Caudal crea, solo para las cuentas **sin movimientos anteriores a `f₀`**, un ajuste por cada instrumento con fecha
`f₀` y descripción «posición de apertura». Si el fichero trae coste, lo usa; si no, usa el valor de mercado
prorrateado y marca el coste como **estimado** (aviso `W_OPENING_COST_ESTIMATED`) hasta que lo corrijas editando el
movimiento. La diferencia de caja se registra como ajuste de caja.

La operación se rechaza si hay movimientos anteriores a `f₀` en la cuenta (`E_OPENING_EARLIER_MOVEMENTS`) o si la
cuenta ya tiene una apertura (`E_OPENING_EXISTS`).

Este paso es opcional. Si tu histórico ya llega al principio, pulsa **No hace falta** en **Primeros pasos**.

## Paso 8. Precios

Caudal valora cada posición con su precio de cada día. Los precios llegan de un **proveedor público** (automático),
de un **fichero** que subes, a **mano**, o del **precio implícito** de tus compras y ventas.

1. En **Sistema > Proveedores de precios**, revisa los proveedores. Solo el **Tipo de cambio del
   BCE** viene activado. Los demás (EODHD y Yahoo) están desactivados; si los activas, cada uno pide confirmación y,
   si lo exige, tu clave de API. Ver [Precios y proveedores](07-prices.md).
2. En **Carteras**, abre cada instrumento y, en su pestaña de precios, pulsa **Buscar el identificador en un
   proveedor**. Caudal muestra los candidatos con nombre, divisa y último precio.
3. **Confirma** la coincidencia solo cuando el nombre, la divisa y el precio corresponden a tu instrumento. Sin
   confirmar, la fuente no se usa, y nada se descarga.
4. Pulsa **Descargar todos los precios** en **Carteras** para no esperar a la descarga diaria.

Los huecos que el proveedor no cubra se llenan con los precios de tus ficheros de posiciones, de un CSV de precios o
de un perfil de precios, o con el precio implícito de tus compras y ventas.

## Revisar un instrumento

Para comprobar el resultado de los pasos 6 a 8, abre **Carteras** y pulsa el nombre de un instrumento (también
puedes pulsarlo en **Movimientos**). La ficha muestra el instrumento en todas tus cuentas, en la divisa base, salvo
la variación de precio, que va en la divisa del instrumento.

- **Posición**: unidades, **Valor**, **Coste** y **Plusvalía latente** (valor menos coste). Si no tienes unidades en
  ninguna cuenta, el bloque dice «Sin posición abierta.» y no muestra cifras. Los avisos «Sin precio: valorada con la
  última operación», «Precio antiguo» y «Tipo de cambio antiguo» indican de dónde sale el valor.
- **Evolución**: gráfico de «Valor del instrumento frente al dinero aportado», con los periodos 1M, 6M, YTD, 1Y, 5Y
  y ALL. Sin operaciones, dice «Sin operaciones.». El gráfico de precio con compras y ventas es aparte.
- **Rentabilidad por periodo**: para «Este año», «Últimos 12 meses» y «Desde el principio», con **Valor inicial**,
  **Flujos netos**, **Ganancia**, **Plusvalía realizada**, **Ingresos netos**, **TWR** y **XIRR**. El TWR se anualiza
  si el periodo dura un año o más. La XIRR aparece como «No calculable» si no tiene solución. Un periodo sin valor
  inicial ni flujos muestra «—».
- **Variación de precio**: para 1 mes, 6 meses, este año y 1 año, con el precio de referencia, el último precio y su
  fecha, y la variación. Se muestra aunque no tengas posición. «Sin datos» indica que falta un precio para ese
  periodo. «ajustado por desdoblamiento» indica que la variación ya tiene en cuenta un desdoblamiento.

Si el instrumento está en otra divisa, la ficha lo indica: el valor y las rentabilidades incluyen el efecto del tipo
de cambio. Si falta un tipo de cambio, el valor, el gráfico y las rentabilidades no se pueden calcular y la ficha lo
dice; la variación de precio sí se muestra.

## Paso 9. Conciliación

Sube un fichero de posiciones reciente de cada cuenta y comprueba en **Conciliación** que todo cuadra (ver
[Conciliación](06-reconciliation.md)). Si hay diferencias, revísalas antes de seguir: suelen indicar un movimiento
que falta, un signo invertido o un precio con otra fecha.

## Paso 10. Categorías (opcional)

Para ver en qué se gasta y cuánto se ahorra, crea las categorías y las reglas en **Categorías y reglas** (menú
**Presupuesto**) y aplícalas en lote al histórico (ver [Categorías y reglas](09-categories-rules.md)). Puedes
hacerlo más adelante; no afecta al patrimonio ni a la rentabilidad.

## Alternativa: Portfolio Performance

Si usas Portfolio Performance, puedes importar su fichero XML en lugar de los pasos 2, 3, 4 y el histórico de precios
del paso 6. Es una vía opcional: ningún cálculo de Caudal depende de ella. Después sigue con los pasos 5, 8, 9 y 10.

## Qué comprobar al terminar

- En **Primeros pasos**, todos los pasos obligatorios aparecen como hechos.
- En **Conciliación**, las instantáneas más recientes están «correctas» o revisadas.
- En **Cuentas**, el valor de cada cuenta coincide con lo que ves en tu entidad, con la fecha del último fichero
  importado.
- En **Resumen**, no hay avisos de precios antiguos ni de movimientos sin emparejar que no esperes.
- Siguiente paso: [Uso diario](22-daily-use.md), la rutina mensual.
