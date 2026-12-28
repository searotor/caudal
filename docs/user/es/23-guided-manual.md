# Manual de uso de Caudal

Este manual te lleva desde una instalación vacía hasta la rutina de cada mes: configurar Caudal, cargar tus
datos, comprobar que cuadran y usarlos.

## 1. Antes de empezar

La primera carga lleva un rato y se hace una sola vez. Después, la rutina es descargar los extractos del mes,
importarlos y confirmar lo que Caudal te proponga.

```mermaid
flowchart TB
  subgraph once["Una sola vez"]
    direction LR
    A["Configurar<br>ajustes y cuentas"] --> B["Crear perfiles<br>uno por formato"] --> C["Importar la historia<br>y aplicar traspasos"] --> D["Comprobar<br>con tu banco"]
  end
  subgraph month["Cada mes"]
    direction LR
    E["Importar"] --> F["Aplicar traspasos"] --> G["Categorizar"] --> H["Comprobar"]
  end
  once --> month
```

### Qué necesitas

- **Caudal instalado** y tu usuario con nivel de administrador. Mira [Instalación](01-installation.md).
- **Los extractos de cada cuenta**, lo más antiguos que te deje descargar tu entidad, en CSV, XLS o XLSX. Los
  PDF no sirven.
- **Los ficheros de operaciones** de fondos y valores, si tienes inversiones.
- **Las cifras de hoy** de cada cuenta (saldo y participaciones), para comprobar al final que todo cuadra.

### Cómo se organiza el menú

| Menú | Para qué lo usas |
| --- | --- |
| Resumen, Cuentas, Carteras, Movimientos | Ver lo que tienes y consultar el detalle. |
| Presupuesto | Presupuesto del mes, ingresos y gastos, gastos recurrentes, anticipos, ahorro, informes, previsión y categorías. |
| Patrimonio | Patrimonio neto, bienes, préstamos, depósitos e intereses. |
| Datos | Importar, perfiles, posibles traspasos, conciliación y **Primeros pasos**. |
| Sistema | Entidades, titulares, ajustes, proveedores de precios, usuarios, auditoría, exportación y copia. |

**Datos > Primeros pasos** es tu lista de control durante la carga: marca lo que ya está hecho y enlaza con
cada pantalla.

### Cómo leer las imágenes

El recuadro **magenta de línea continua** señala dónde hacer clic. El **naranja de línea discontinua**, dónde
escribir o elegir. Los números siguen el orden de los pasos. Las capturas son de la versión 1.1.0; en las de pantallas que no han cambiado puede verse un número de versión
anterior.

### Cómo escribir las cifras

Escribe los importes, los precios y las unidades como los muestra Caudal. En español, mil doscientos treinta y
cuatro con 56 céntimos es `1.234,56`. También puedes quitar el punto de los miles: `1234,56`.

Fíjate en el signo: `1.234` son mil doscientos treinta y cuatro, y `1,234` es uno con 234 milésimas. Si usas
Caudal en inglés, los signos van al revés: `1,234.56`.

### El ejemplo de este manual

Ana y Luis tienen una cuenta corriente y una de ahorro en Banco Ejemplo, y un fondo en Gestora Ejemplo. Todo
es al 50 %. Sus tres ficheros de diciembre aparecen en el apartado 3, y las cifras del manual son las que da
Caudal al importarlos.

## 2. Configurar Caudal

Sigue este orden, porque cada paso usa lo que creaste en el anterior.

### 2.1. Entrar como administrador

- **En Home Assistant:** abre **Ajustes > Aplicaciones > Caudal > Configuración**, escribe tu nombre de
  usuario de Home Assistant en `admins`, guarda y reinicia Caudal. Si la lista está vacía, nadie es
  administrador y todos ven una portada sin cifras.
- **En Docker:** abre `/setup` y crea el primer administrador con el código que aparece en el registro del
  contenedor.

### 2.2. Ajustes generales

En **Sistema > Ajustes**, tarjeta **General**, rellena estos campos y pulsa **Guardar ajustes**:

| Campo | Qué poner |
| --- | --- |
| Divisa base | La de tus totales, normalmente EUR. Elígela antes de importar nada. |
| Zona horaria | La tuya. Si no la cambias, es UTC. |
| País por defecto | Tu país fiscal. Decide qué retenciones espera Caudal en los intereses. |
| Hora de la actualización diaria de precios | 22:30 si no la cambias. |
| Días antes de considerar antiguo un precio | 5 si no lo cambias. |

![Pantalla de Ajustes con la divisa base, la zona horaria, el país por defecto y el botón Guardar ajustes señalados](img/guided-manual/01-ajustes.png)

**Si vives en Canarias, Ceuta o Melilla, elige España (ES) como país.** La hora canaria se elige en la zona
horaria: `Atlantic/Canary`. En Ceuta y Melilla puede corresponderte una retención reducida. Si es tu caso,
cambia el porcentaje en **Impuestos retenidos en origen**.

Más abajo, en la misma pantalla:

- **Impuestos retenidos en origen** trae España con un 19 % desde el 1 de enero de 2026. Si una cuenta tiene
  otro porcentaje, añade una regla solo para ella.
- **Depósitos** guarda la retención que se propone en cada depósito nuevo.

### 2.3. Entidades y titulares

1. En **Sistema > Entidades**, pulsa **Entidad nueva** y crea cada banco, bróker o gestora. Indica el país con
   dos letras, por ejemplo `ES`.
2. En **Sistema > Titulares**, pulsa **Titular nuevo** y crea a cada persona. Basta con un nombre corto.

El porcentaje de cada titular no se escribe aquí, sino en cada cuenta.

![Alta de una entidad: menú Entidades, botón Entidad nueva, nombre, país y Crear entidad](img/guided-manual/02-entidad.png)

![Alta de un titular: menú Titulares, botón Titular nuevo, nombre y Crear titular](img/guided-manual/03-titular.png)

### 2.4. Cuentas

En **Cuentas**, pulsa **Cuenta nueva**. Crea primero las de efectivo y después las de inversión, porque estas
últimas necesitan saber desde qué cuenta se pagan.

| Campo | Qué poner |
| --- | --- |
| Tipo | Corriente, ahorro, tarjeta de crédito, depósito a plazo, intermediación (acciones y ETF), cuenta de fondos, plan de pensiones o cartera gestionada. |
| Divisa | El código de tres letras, por ejemplo `EUR`. |
| Cuenta de liquidación | Solo en cuentas de inversión: la cuenta corriente desde la que se pagan las compras. |
| Lleva su propio efectivo y Cuenta como liquidez | Déjalos en **Automático** si no tienes un motivo para cambiarlos. |
| Titulares y porcentaje | Deben sumar 100. Con tres a partes iguales: 33,3333, 33,3333 y 33,3334. |

En el ejemplo se crean **Cuenta corriente**, **Cuenta de ahorro** y **Fondos**. La última lleva **Cuenta
corriente** como cuenta de liquidación.

![Menú Cuentas y botón Cuenta nueva](img/guided-manual/04a-cuenta-nueva.png)

![Formulario de la cuenta Fondos con la entidad, el nombre, el tipo, la cuenta de liquidación y los titulares al 50 %](img/guided-manual/04b-cuenta-fondos.png)

Una cuenta sin titulares cuenta en el total del hogar, pero no aparece al filtrar por persona. Las cuentas
corrientes, de ahorro y las tarjetas cuentan para ingresos y gastos; puedes cambiarlo en **Editar cuenta**,
dentro de la ficha de cada una.

### 2.5. Fuentes de precios

En **Sistema > Proveedores de precios** solo vienen activos los tipos de cambio del Banco Central Europeo.
Para valorar tus inversiones a diario, activa al menos otra fuente:

| Fuente | Qué cubre | Qué necesita |
| --- | --- | --- |
| EODHD | Fondos (por ISIN), ETF, ETC y acciones | Una clave de API propia. El histórico y las peticiones diarias dependen de tu plan. |
| Yahoo Finance | Fondos, ETF, ETC y acciones | Nada, pero no es una fuente oficial y puede dejar de funcionar. |
| Sin proveedor | Cualquier instrumento | Precios escritos a mano o importados de un fichero. |

Marca **Entiendo que…** y pulsa **Activar**. Si tu plan limita las peticiones, indícalo en **Máximo de
peticiones por día**. El proveedor recibe el identificador del instrumento, nunca tus importes ni tus cuentas.

![Proveedores de precios: casilla Entiendo que y botón Activar de EODHD](img/guided-manual/05-proveedor.png)

### 2.6. Dar acceso a otras personas

| Nivel | Qué puede hacer |
| --- | --- |
| `admin` | Verlo y cambiarlo todo. |
| `viewer` | Ver todas las cifras, sin cambiar nada. |
| `guest` | Ver solo la portada, sin cifras. |

En Home Assistant, cada persona aparece en **Sistema > Usuarios de Home Assistant** la primera vez que abre
Caudal, con nivel `guest`. Para que entre ya con acceso de lectura, usa antes **Dar acceso por adelantado**.
Con **Revocar acceso** vuelve a la portada sin cifras.

## 3. Cargar tus datos

Cada formato de fichero necesita un **perfil de importación**, que le dice a Caudal qué hay en cada columna.
Lo creas una vez y te sirve todos los meses. Dos cuentas del mismo banco con el mismo formato comparten
perfil.

### 3.1. Los ficheros del ejemplo

**Cuenta corriente**, extracto de diciembre:

| Fecha | Concepto | Contraparte | Importe | Saldo |
| --- | --- | --- | --- | --- |
| 01/12/2025 | Nómina diciembre | Empresa Ejemplo | 2.500,00 | 4.500,00 |
| 02/12/2025 | Alquiler | Inmobiliaria Ejemplo | -800,00 | 3.700,00 |
| 05/12/2025 | Compra supermercado | Súper Ejemplo | -320,50 | 3.379,50 |
| 10/12/2025 | Traspaso a ahorro | Banco Ejemplo | -300,00 | 3.079,50 |
| 15/12/2025 | Suscripción fondo | Gestora Ejemplo | -200,00 | 2.879,50 |

**Cuenta de ahorro**, con el mismo formato:

| Fecha | Concepto | Contraparte | Importe | Saldo |
| --- | --- | --- | --- | --- |
| 10/12/2025 | Traspaso recibido | Banco Ejemplo | 300,00 | 5.300,00 |
| 31/12/2025 | Intereses | Banco Ejemplo | 1,20 | 5.301,20 |

**Fondos**, fichero de operaciones:

| Fecha | Operación | ISIN | Fondo | Participaciones | Precio | Importe |
| --- | --- | --- | --- | --- | --- | --- |
| 15/12/2025 | SUSCRIPCION | QZ0000000017 | Fondo Ejemplo Global | 20,0000 | 10,0000 | 200,00 |

### 3.2. Crear un perfil

En **Datos > Perfiles**, pulsa **Crear un perfil a partir de un fichero**. El asistente tiene siete pasos.
Estas son las respuestas para los dos formatos del ejemplo:

![Menú Perfiles y botón Crear un perfil a partir de un fichero](img/guided-manual/06-perfil-nuevo.png)

| Paso | Extracto de cuenta | Operaciones de fondos |
| --- | --- | --- |
| 1. Fichero de muestra | El extracto, con el tipo **Extracto de la cuenta de efectivo** | El fichero, con el tipo **Operaciones** |
| 2. Hoja y tabla | La que contiene los movimientos | La que contiene las operaciones |
| 3. Filas de cabecera | Fila 1, **Más antiguo primero** | Fila 1, **Más antiguo primero** |
| 4. Columnas | Fecha, Descripción, Contraparte, Importe y Saldo. En **Saldo inicial**, **Crearlo a partir de la primera fila** | Fecha, Tipo, ISIN, Nombre del instrumento, Unidades, Precio e Importe |
| 5. Formatos | Fecha `%d/%m/%Y`, decimales con coma, millares con punto y **Una columna con signo** | Los mismos formatos y **Siempre positivo; el tipo decide el signo** |
| 6. Reglas de tipo | Sin reglas. En **Un texto sin regla**, **Decidir por el signo del importe** | «es exactamente» `SUSCRIPCION` es **Compra** |
| 7. Revisar y guardar | Nombre, **Probar con la muestra** y **Guardar el perfil** | Igual |

Así queda cada paso con el **extracto de la cuenta corriente**. En el paso 2 basta con pulsar **Siguiente**.

![Paso 1, fichero de muestra: elegir el fichero, qué contiene y Analizar el fichero](img/guided-manual/07-extracto-1.png)

![Paso 3, filas de cabecera: orden de las filas Más antiguo primero y Siguiente](img/guided-manual/07-extracto-3.png)

![Paso 4, columnas: un campo para cada columna, saldo inicial a partir de la primera fila y Siguiente](img/guided-manual/07-extracto-4.png)

![Paso 5, formatos: fecha, separadores, una columna con signo y Siguiente](img/guided-manual/07-extracto-5.png)

![Paso 6, reglas de tipo: decidir por el signo del importe y Siguiente](img/guided-manual/07-extracto-6.png)

![Paso 7, revisar y guardar: nombre, Probar con la muestra y Guardar el perfil](img/guided-manual/07-extracto-7.png)

En el perfil de **operaciones de fondos** cambian sobre todo las columnas y las reglas de tipo:

![Paso 4 del perfil de operaciones: fecha, tipo, ISIN, nombre, unidades, precio e importe](img/guided-manual/08-operaciones-4.png)

![Paso 6 del perfil de operaciones: SUSCRIPCION es Compra, Añadir la regla y Siguiente](img/guided-manual/08-operaciones-6.png)

Tres respuestas causan casi todos los problemas:

- **El orden de las filas.** Muchos bancos ponen lo más reciente arriba. En ese caso, elige **Más reciente
  primero**.
- **El saldo inicial.** Sin él, la cuenta empieza en cero y el saldo no coincidirá con el del banco. Para
  crearlo hacen falta la columna de saldo y el orden de las filas.
- **Las tildes en las reglas.** Las mayúsculas dan igual, pero «Suscripción» no coincide con «SUSCRIPCION».
  Copia el texto tal como sale en el fichero.

En el catálogo de perfiles puede haber uno para tu entidad: mira el apartado 3.11. También tendrás que
comprobarlo antes de usarlo.

### 3.3. Verificar el perfil

Un perfil recién guardado no se puede usar todavía. En la pantalla que se abre:

1. Elige un fichero tuyo y pulsa **Hacer una vista previa de prueba**. No guarda nada.
2. Comprueba que no hay filas con errores ni textos de tipo sin regla.
3. Pulsa **Es correcto: marcar como verificado**.

![Verificar un perfil: elegir el fichero, hacer la vista previa de prueba y marcar como verificado](img/guided-manual/09-verificar.png)

Si editas el perfil más adelante, tendrás que verificarlo otra vez.

### 3.4. Importar

Empieza por los extractos de las cuentas de efectivo, del más antiguo al más reciente, y sigue con las
operaciones de inversión. En **Datos > Importar**:

1. Elige el fichero, el perfil y la cuenta, y pulsa **Leer el fichero y mostrar la vista previa**.
2. Mira primero las **filas con errores**. Mientras quede alguna no podrás confirmar. Puedes corregirlas en la
   pestaña **Fichero** sin tocar el original.
3. Si aparece un fondo o valor por primera vez, elige **Un instrumento nuevo** y pulsa **Aplicar mis
   decisiones y actualizar la vista previa**.
4. Comprueba que el saldo final es el de tu banco.
5. Pulsa **Confirmar la importación**. Hasta ese momento no se guarda nada.

![Paso 1 de la importación: menú Importar, fichero, perfil, cuenta y Leer el fichero](img/guided-manual/10-importar.png)

Si el fichero trae un instrumento nuevo:

![Decir que el fondo del fichero es un instrumento nuevo](img/guided-manual/12a-instrumento.png)

![Botón Aplicar mis decisiones y actualizar la vista previa](img/guided-manual/12b-decisiones.png)

Cuando todo esté bien:

![Botón Confirmar la importación](img/guided-manual/11-confirmar.png)

Esto es lo que verás con los ficheros del ejemplo:

| Fichero | Filas nuevas | Qué son |
| --- | --- | --- |
| Cuenta corriente | 6 | Los 5 movimientos y un saldo inicial de 2.000,00 €. El saldo final es 2.879,50 €. |
| Cuenta de ahorro | 3 | Los 2 movimientos y un saldo inicial de 5.000,00 €. |
| Fondos | 1 | La compra de 20 participaciones. |

Puedes importar ficheros con fechas que se solapen, porque Caudal descarta los movimientos repetidos. Si te
equivocas de fichero, usa **Revertir** en el historial de la misma pantalla.

### 3.5. Aplicar los traspasos y cargos internos

**No te saltes este paso.** Hay movimientos que aparecen en dos ficheros aunque el dinero solo se movió una
vez: los 300 € que pasan de la corriente al ahorro, y los 200 € del fondo, que están en el extracto y en las
operaciones. Caudal los encuentra y espera a que los confirmes.

Después de confirmar una importación puedes pulsar **Aplicar las 2 propuestas seguras** en la página del
resultado. También puedes hacerlo en **Datos > Posibles traspasos**, con **Aplicar todas las propuestas
seguras de esta ventana**. Así cambia el ejemplo al aplicar las dos:

| Cifra de diciembre | Antes | Después |
| --- | --- | --- |
| Saldo de la cuenta corriente | 2.679,50 € | 2.879,50 € |
| Ingresos | 2.801,20 € | 2.501,20 € |
| Gastos | 1.620,50 € | 1.120,50 € |
| Ahorro | 1.180,70 € | 1.380,70 € |
| Tasa de ahorro | 42,1 % | 55,2 % |

La pantalla muestra el último año. Si has cargado más historia, cambia **Desde** a la fecha de tu primer
movimiento. En la pestaña **Ambiguas** están los casos con varias parejas posibles, y ahí eliges tú.

Desde el resultado de la importación:

![Botón Aplicar las 2 propuestas seguras en el resultado de la importación](img/guided-manual/13-resultado.png)

Desde el menú **Datos**:

![Menú Posibles traspasos y botón Aplicar todas las propuestas seguras de esta ventana](img/guided-manual/14-traspasos.png)

### 3.6. Traspasos entre fondos

Un traspaso conserva el coste y la fecha de compra del fondo de origen. Por eso, en el perfil de operaciones,
asigna los textos correspondientes a **Traspaso de salida** y **Traspaso de entrada**, no a venta y compra.

Caudal propone qué salida va con qué entrada, también cuando una salida se reparte entre varios fondos. Si
marca una propuesta como **Dudosa**, compárala con tu justificante antes de aceptarla.

### 3.7. Si no tienes toda la historia

- **Cuentas de efectivo:** basta con el saldo inicial creado a partir de la primera fila.
- **Fondos y valores:** importa un fichero de posiciones con un perfil de tipo **Posiciones**, ábrelo en
  **Datos > Conciliación** y pulsa **Usar como posición inicial**. Solo funciona si la cuenta no tiene
  movimientos anteriores a esa fecha.
- **Pocas operaciones:** escríbelas a mano en **Movimientos > Movimiento nuevo**.

Si el fichero de posiciones no trae el coste, Caudal usa el valor de mercado y lo marca como estimado. Las
plusvalías de esa posición serán aproximadas hasta que edites el movimiento y escribas el coste real.

### 3.8. Activar el precio de cada instrumento

1. En **Carteras**, abre el instrumento. En **Buscar el identificador en un proveedor**, elige el proveedor y
   pulsa **Buscar**.
2. Compara el nombre, la divisa y el último precio, y confirma solo si son los de tu instrumento.
3. Vuelve a **Carteras** y pulsa **Descargar todos los precios**.
4. Para completar los años anteriores, pulsa **Descargar todo el histórico** en **Sistema > Proveedores de
   precios**.

![Ficha del instrumento: elegir el proveedor y pulsar Buscar](img/guided-manual/19-precio.png)

![Menú Carteras y botón Descargar todos los precios](img/guided-manual/20-descargar-precios.png)

Mientras no haya precio, Caudal valora la posición con tu última operación y te avisa.

### 3.9. Portfolio Performance y precios en CSV

**Portfolio Performance.** Está pensado para la primera carga, porque cada cuenta del fichero se crea como
cuenta nueva. No importes además esos mismos movimientos desde los extractos: los tendrías dos veces.

1. En **Datos > Importar**, pulsa **Importar desde Portfolio Performance**.
2. Elige el fichero XML y pulsa **Leer el fichero y mostrar la vista previa**. Si está protegido con
   contraseña, guárdalo antes sin ella.
3. Indica la entidad, el tipo y los titulares de cada cuenta. Los porcentajes son opcionales, pero si los
   pones deben sumar 100.
4. Di qué instrumento es cada valor: uno que ya tienes o uno nuevo.
5. Si hay entregas, que son participaciones que entran o salen sin pago, elige **Traspaso** para conservar el
   coste y la fecha, o **Ajuste** para corregir solo las unidades.
6. Pulsa **Confirmar la importación**.

![Menú Importar y botón Importar desde Portfolio Performance](img/guided-manual/30-abrir-pp.png)

![Elegir el fichero XML y leerlo](img/guided-manual/31-pp-fichero.png)

![Entidad, tipo y porcentajes de una cuenta del fichero](img/guided-manual/32-pp-cuentas.png)

![Indicar qué instrumento es cada valor](img/guided-manual/33-pp-valores.png)

![Tratar una entrega como traspaso y confirmar la importación](img/guided-manual/34-pp-confirmar.png)

**Precios en CSV.** Sirve para instrumentos que ya existen y que ningún proveedor cubre. En **Datos >
Importar**, pulsa **Importar precios de un CSV**. El fichero va separado por punto y coma, con fechas
`AAAA-MM-DD` y punto decimal, y la primera fila debe ser exactamente la de este ejemplo:

```
instrument;date;price;currency
QZ0000000017;2026-01-02;10.1500;EUR
```

![Menú Importar y botón Importar precios de un CSV](img/guided-manual/30-abrir-precios.png)

![Elegir el fichero CSV de precios y leerlo](img/guided-manual/35-precios-fichero.png)

![Vista previa con los precios nuevos y botón Confirmar la importación](img/guided-manual/36-precios-confirmar.png)

### 3.10. Depósitos, préstamos y bienes

**Depósitos a plazo contratados desde tu cuenta.** En **Patrimonio > Depósitos**, pulsa **Buscar retiradas
para marcar**, selecciona la retirada, indica el plazo y pulsa **Marcar los seleccionados como depósitos**. Al
vencimiento, confirma el ingreso con **Es el vencimiento**. Solo los intereses contarán como ingreso.

![Menú Depósitos y botón Buscar retiradas para marcar](img/guided-manual/21-depositos.png)

![Marcar la retirada, escribir los meses y pulsar Marcar los seleccionados como depósitos](img/guided-manual/22-depositos-marcar.png)

Cuando importes el extracto con el ingreso del vencimiento:

![Menú Depósitos, Vencimientos por confirmar y botón Es el vencimiento](img/guided-manual/42-deposito-vencimiento.png)

**Préstamos.** En **Patrimonio > Préstamos**, pulsa **Añadir un préstamo** y escribe las condiciones de tu
contrato. Compara el cuadro de cuotas con el de tu banco, porque lo calcula Caudal. Después, acepta en
**Enlaces de cuotas** qué cargo corresponde a cada cuota: solo los intereses y las comisiones contarán como
gasto. Si el préstamo se entrega en varias veces o amortizas antes de tiempo, anótalo en la pestaña **Eventos**; la
tasación, la notaría y demás, en **Gastos** (ver [Préstamos](20-loans.md)).

![Menú Préstamos y botón Añadir un préstamo](img/guided-manual/23-prestamo.png)

Rellena las condiciones con tu contrato delante:

![Condiciones del préstamo: nombre, finalidad, capital, fecha de firma, primer pago, número de cuotas, sistema de amortización y tipo de interés](img/guided-manual/45-prestamo-condiciones.png)

Elige después la cuenta en la que se cargan las cuotas y los titulares. **Ver la primera cuota y el total de
intereses** te deja comprobar el cálculo antes de guardar.

![Cuenta de cargo, titulares, botón Ver la primera cuota y el total de intereses y botón Guardar](img/guided-manual/46-prestamo-cuenta.png)

Cuando ya hayas importado los cargos, acepta su enlace. En esta imagen, de una cuota de 569,05 € solo cuentan
como gasto los 300,00 € de intereses:

![Menú Enlaces de cuotas y botón Aceptar](img/guided-manual/49-prestamo-cuotas.png)

**Bienes.** En **Patrimonio > Bienes**, pulsa **Añadir un bien** y elige cómo estimar su valor. Es una
estimación, no una tasación.

![Menú Bienes y botón Añadir un bien](img/guided-manual/24-bien.png)

![Formulario del bien: nombre, clase, subtipo, fecha y precio de adquisición, modelo de valoración, titulares y botón Guardar](img/guided-manual/43-bien-formulario.png)

Si un préstamo paga ese bien, abre el préstamo y elígelo en **Bienes que paga este préstamo**. Así verás en el
bien su deuda y lo que queda al restarla de su valor.

![Elegir el bien que paga el préstamo y pulsar Guardar los bienes](img/guided-manual/47-prestamo-bien.png)

El dinero que recibes de un préstamo, o el que mueves al comprar o vender un bien, no es ingreso ni gasto.
Ponle la categoría **Entre cuentas propias**.

### 3.11. Buscar perfiles nuevos

El catálogo reúne perfiles para distintas entidades. Caudal trae algunos y puede buscar los que se hayan
publicado después. Solo un administrador puede hacerlo.

1. Abre **Datos > Catálogo de perfiles** y pulsa **Buscar perfiles nuevos**.
2. Busca tu entidad y el documento que descargas de ella, y pulsa **Añadir**.
3. Pulsa **Verifícalo** y compruébalo con un fichero tuyo, como en el apartado 3.3.

![Catálogo de perfiles: menú, botón Buscar perfiles nuevos y botón Añadir](img/guided-manual/50-catalogo.png)

Caudal se conecta a GitHub solo cuando pulsas ese botón, y no envía nada sobre ti ni sobre tus datos. La
búsqueda actualiza la lista, pero no añade ningún perfil por su cuenta.

Los perfiles que añades entran como **Sin verificar** y ninguno sustituye a los que ya tienes. Si se publica
otra versión de un perfil que ya usas, puedes añadirla aparte y probarla antes de cambiar.

**Olvidar los perfiles descargados** vacía lo que vino de GitHub. Los perfiles que ya has añadido se
conservan.

### 3.12. Compartir un perfil con la comunidad

Si tu perfil funciona bien, puedes ofrecerlo para el catálogo. Es opcional y también lo hace un administrador.

1. Abre **Datos > Perfiles** y pulsa **Editar** en el perfil.
2. Pulsa **Preparar para la comunidad**.
3. Escribe la entidad, el país, el documento que lee el perfil y el mes en que lo probaste.
4. Pulsa **Descargar la carpeta (.zip)**.
5. Abre los cuatro ficheros del zip y comprueba que no hay nada personal.
6. Adjunta el zip al formulario **Community profile**, en las incidencias del proyecto Caudal en GitHub.

![Ficha del perfil con el botón Preparar para la comunidad](img/guided-manual/51-comunidad-boton.png)

![Formulario Preparar para la comunidad: entidad, país, documento, mes y botón de descarga](img/guided-manual/52-comunidad-formulario.png)

El zip contiene el perfil, su descripción, una muestra inventada y los totales de esa muestra. Caudal lo
construye solo a partir del perfil, sin usar tus ficheros ni tus movimientos, y no lo envía a ningún sitio.

Revisa sobre todo el nombre del perfil y los textos de sus columnas y reglas, porque los escribiste tú o salen
de tu fichero. Lo que envíes al formulario es público desde ese momento, antes de que nadie lo revise.

Con algunos formatos, Caudal no puede construir la muestra. Ocurre, por ejemplo, cuando la cabecera ocupa más
de una fila o el fichero tiene varias tablas seguidas. La pantalla te dice el motivo, y entonces hay que
escribir la muestra a mano, siempre con datos inventados, siguiendo la guía del catálogo.

## 4. Comprobar la carga

Comprueba cada cuenta antes de fiarte de los totales. Un error pequeño aquí se arrastra a todas las pantallas.

1. Abre la cuenta y pulsa **Comprobar**, en el recuadro **Comprobado con el banco**. En las cuentas de valores
   se llama **Comprobado con el banco o broker**.
2. Mira la **revisión interna**. En el ejemplo, todo sale **Correcto**.
3. En una cuenta de efectivo, ve a **Comparar con tu banco**. Escribe la fecha y el saldo que ves en tu
   entidad, y pulsa **Comparar y guardar**.
4. En una cuenta de valores, ve a **Comparar con tu banco o broker** y mira si las unidades que calcula
   Caudal, es decir, tus participaciones o acciones, son las que ves en tu entidad. Si todas coinciden, pulsa
   **Aceptar todas las unidades que calcula Caudal**. Si alguna no coincide, escribe la cifra de tu entidad y
   pulsa **Comparar y guardar**.
5. Repite con las demás cuentas.

![Ficha de la cuenta con el botón Comprobar](img/guided-manual/15-comprobar.png)

![Comparar con tu banco: fecha, saldo y botón Comparar y guardar](img/guided-manual/16-comparar.png)

![Comparar con tu banco o broker: fecha, botón para aceptar todas las unidades, casilla para una cifra distinta y botón Comparar y guardar](img/guided-manual/16b-comparar-fondos.png)

Mira las cifras de tu entidad antes de aceptar todas las unidades: Caudal no las conoce y guarda la
comprobación al momento. Si habías escrito una cifra distinta, se respeta. El efectivo solo se compara si lo
escribes. En el resultado, las cifras que no escribiste llevan la etiqueta **Aceptado en bloque**.

![Resultado de la comprobación: las unidades coinciden y llevan la etiqueta Aceptado en bloque](img/guided-manual/16c-comparar-resultado.png)

Si una cifra difiere, busca la causa en este orden:

1. **Un cargo contado dos veces.** Mira en **Datos > Posibles traspasos** y cambia **Desde** si has cargado
   varios años.
2. **Un fichero que falta.** Compara las fechas de tus importaciones y busca huecos.
3. **Un signo o un tipo equivocado en el perfil.** Compara una compra y una venta con tu extracto.
4. **Un precio de otra fecha.** Las participaciones coinciden y solo cambia el valor.

Si la diferencia es real y ya sabes de dónde viene, en **Datos > Conciliación** puedes elegir entre **Saldar
con un ajuste** y **Marcar como revisado**. No uses el ajuste para tapar una diferencia que no entiendes.

La carga está terminada cuando:

1. Todas las cuentas están comprobadas con el banco.
2. **Posibles traspasos** no tiene propuestas pendientes en todo tu histórico.
3. Cada instrumento de **Carteras** tiene precio.
4. Has hecho una copia de seguridad, como se explica en el apartado 7.

## 5. El uso de cada mes

### 5.1. La rutina

1. **Descarga** los extractos y las operaciones del mes.
2. **Importa** cada fichero con su perfil, como en el apartado 3.4.
3. **Aplica** los traspasos y cargos internos que proponga Caudal.
4. **Categoriza** los movimientos pendientes de categoría.
5. **Comprueba** los saldos y las participaciones con tu banco o broker, como en el apartado 4.
6. **Mira** el Resumen. El recuadro **Pendiente** enlaza con lo que aún necesita tu atención.

Los precios se actualizan solos cada día si has activado un proveedor.

![Resumen con el recuadro Pendiente y su enlace a los movimientos sin categoría](img/guided-manual/26-resumen.png)

### 5.2. Categorizar

En **Movimientos**, abre **Pendientes de categoría**. Elige la categoría en cada fila y pulsa **Asignar**. Para
varios movimientos iguales, márcalos y usa **Aplicar a los seleccionados**.

![Elegir la categoría de un movimiento y pulsar Asignar](img/guided-manual/17-categorizar.png)

En los que se repiten todos los meses, pulsa **Hacer siempre así** después de asignarlos. Caudal crea una
regla y te dice antes a cuántos movimientos afecta. Una regla nunca cambia una categoría que hayas puesto a
mano.

![Botón Hacer siempre así](img/guided-manual/18-siempre-asi.png)

Con algo de historia, Caudal también sugiere categorías a partir de las que ya has asignado. El cálculo se
hace en tu equipo. Empieza por el filtro **Confianza alta**, revisa después **Dudosas** y termina con **Sin sugerencia**.

En el ejemplo quedan cuatro movimientos por categorizar:

| Movimiento | Categoría |
| --- | --- |
| Nómina diciembre | Nómina |
| Alquiler | Vivienda / Alquiler o hipoteca |
| Compra supermercado | Alimentación / Supermercado |
| Intereses | Intereses de cuentas |

### 5.3. Dónde mirar cada cosa

| Quieres saber | Pantalla |
| --- | --- |
| Cuánto tenemos hoy | Resumen |
| Cuánto hemos ahorrado este mes | Presupuesto > Ingresos y gastos |
| Si vamos bien este mes | Presupuesto > Presupuesto del mes |
| Qué se cobra todos los meses o todos los años | Presupuesto > Gastos recurrentes |
| Qué dinero de otros pasa por nuestras cuentas | Presupuesto > Anticipos a justificar |
| Cuánto aportar o qué pasa si saco dinero | Carteras > Informes |
| En qué se va el dinero | Presupuesto > Informes |
| Si crecemos por ahorro o por los mercados | Presupuesto > Ahorro y patrimonio neto |
| Qué gastos vienen y cuánto margen queda | Presupuesto > Previsión |
| Cómo va un fondo o una acción | Carteras, y dentro, el instrumento |
| Cuánto han pagado las cuentas y qué se ha retenido | Patrimonio > Intereses |
| Cuánto queda de la hipoteca | Patrimonio > Préstamos |
| Qué parte es de cada persona | Resumen, en la distribución por titular |

### 5.4. Preparar los gastos que ya conoces

En **Presupuesto > Previsión**, pestaña **Partidas**, pulsa **Añadir partida** para apuntar el seguro, los
impuestos o cualquier gasto que sabes que llegará. En **Propuestas** aparecen los que Caudal ha detectado que
se repiten. Las partidas te enseñan qué margen de liquidez tendrás, no mueven dinero.

Para el mes en curso, abre **Presupuesto del mes**: Caudal te propone los importes la primera vez y tú pulsas
**Guardar desde este mes** (ver [Presupuesto](25-budget.md)).

![Menú Previsión, pestaña Partidas y botón Añadir partida](img/guided-manual/25-partida.png)

### 5.5. Intereses y retenciones

Los intereses de una cuenta aparecen aquí cuando su movimiento tiene la categoría **Intereses de cuentas**.
Los de los depósitos aparecen al confirmar el vencimiento.

En **Patrimonio > Intereses**, la pestaña **Cada interés y su retención** muestra con qué cargo se ha
emparejado cada interés. Si no es correcto, usa **Cambiar la retención**.

![Menú Intereses, pestaña Cada interés y su retención, Cambiar la retención, elegir el cargo y Usar este cargo](img/guided-manual/41-intereses-retencion.png)

Cuando Caudal no encuentra ninguna retención, te pregunta si los intereses llegan ya netos. Responde según lo
que indique tu banco. Mientras no lo hagas, verás **No se sabe** en lugar de una cifra.

La pregunta está en la pestaña **Totales**. Pulsa solo una de las dos respuestas:

![Pregunta sobre los intereses netos, con las respuestas Sí y No, en bruto](img/guided-manual/40-intereses-neto.png)

Si tu banco cobra la retención en un cargo aparte, Caudal la compara con la habitual de tu país. Cuando no
coinciden, lo ves en el recuadro **Pendiente** del Resumen y en la pestaña **Totales**, en la tarjeta
**Intereses y retenciones que no cuadran**. Pulsa **Revisar este interés**:

![Tarjeta de intereses y retenciones que no cuadran, con el enlace Revisar este interés marcado](img/guided-manual/56-retencion-no-cuadra.png)

Si Caudal ve un cargo que parece esa retención, pero está en otra categoría, te lo dice. Pulsa **Poner el
cargo en «Impuestos»** y se empareja solo:

![Interés que no cuadra con la retención habitual y botón Poner el cargo en «Impuestos»](img/guided-manual/57-retencion-resolver.png)

Si es otra cosa, tienes tres salidas: elegir el cargo y pulsar **Usar este cargo**, confirmar un importe
distinto con **Este cargo es correcto**, o indicar que **No llevó retención**. Lo que decidas se guarda y no
se vuelve a avisar.

Un importe negativo con el texto **Interés devuelto o corregido** es dinero que el banco te abonó de más y ha
recuperado. No tienes que hacer nada.

### 5.6. Llevarte los datos a una hoja de cálculo

Movimientos, Carteras, Depósitos, Intereses y los informes se exportan a CSV, XLSX u ODS desde su propia
pantalla. **Sistema > Exportar** descarga todos tus datos juntos. Ese fichero no va cifrado y no sirve para
restaurar Caudal.

## 6. Entender las cifras

| Cifra | Qué significa |
| --- | --- |
| Patrimonio neto | Lo que tienes, incluidos los bienes, menos lo que debes. |
| Liquidez | El dinero disponible en tus cuentas de efectivo, más los depósitos que vencen pronto. |
| Ahorro | Ingresos menos gastos. Los traspasos entre tus cuentas y las compras de fondos no cuentan. |
| Tasa de ahorro | El ahorro dividido entre los ingresos. |
| Invertido | Lo que te costó lo que sigues teniendo. |
| Plusvalía latente | Valor de mercado menos lo invertido. No es dinero cobrado. |
| TWR | Cómo han ido las inversiones, sin contar cuándo metiste o sacaste dinero. Sirve para compararlas con un índice. |
| TIR (XIRR) | Cómo te ha ido a ti, teniendo en cuenta cuándo entró y salió cada euro. |

En el ejemplo, el ahorro de diciembre es 2.501,20 − 1.120,50 = **1.380,70 €**. La tasa es 1.380,70 / 2.501,20
= **55,2 %**. Los 300 € que pasaron a la cuenta de ahorro y los 200 € del fondo no son gasto, porque siguen
siendo de Ana y Luis.

**Lo que ves mientras faltan datos.** Junto al ahorro de un mes puede aparecer **Todavía no es fiable**.
Indica que quedan movimientos sin categoría o traspasos sin emparejar, y que la cifra puede cambiar.

**Para qué sirven estas cifras.** Caudal es una herramienta informativa. Calcula las plusvalías por orden de
compra (FIFO) y localiza las retenciones, pero no calcula los impuestos que tienes que pagar. No es un
programa homologado de contabilidad ni fiscal. Contrasta siempre las cifras con los documentos de tus
entidades antes de usarlas en una declaración o en una decisión importante.

## 7. Copias de seguridad y actualizaciones

### 7.1. Hacer una copia

En Home Assistant, ve a **Ajustes > Sistema > Copias de seguridad** y crea una copia que incluya Caudal.
Caudal se para unos instantes mientras se hace. En Docker, sigue los comandos de [Copias de seguridad y
restauración](13-backup-restore.md).

- **Protege la copia con contraseña.** Dentro van tus datos y tus claves sin cifrar.
- **Guarda una fuera del equipo** donde está instalado Caudal.
- **Haz una al terminar la primera carga**, y después cada mes y antes de cada actualización.

También puedes hacer una copia cifrada desde Caudal, en **Sistema > Copia y restauración**: escribe la contraseña dos
veces y pulsa **Crear copia** (ver [Copia cifrada](13-backup-restore.md#copia-cifrada-desde-la-pantalla)).

**No restaures copias de la versión 1.0.0rc1 o anteriores.** No contienen la base de datos, y al restaurarlas
perderías lo que tengas en Caudal. Las que se hacen desde la 1.0.0rc2 sí la incluyen.

### 7.2. Actualizar

1. Haz una copia de seguridad.
2. Pulsa **Actualizar** en la ficha de Caudal. En Docker, cambia la imagen y arranca el contenedor de nuevo.
3. Abre Caudal y compara el Resumen con las cifras que tenías.

**No desinstales Caudal para actualizarlo.** Al desinstalar se borran sus datos.

Los cambios en la base de datos se hacen solos en el primer arranque. Antes, Caudal guarda una copia
automática, y si algo falla vuelve a ella y no arranca. El motivo queda en el registro.

## 8. Cuando algo no cuadra

### 8.1. Los avisos de Caudal

Caudal te avisa cuando falta un dato, algo no cuadra o necesita que lo mires. Un aviso no cambia tus datos: la
decisión es tuya. Casi todos se ven en el **Resumen**, en dos recuadros:

- **Avisos**: lo que puede afectar a las cifras, como un precio antiguo o un tipo de cambio que falta.
- **Pendiente**: tareas por hacer. Cada línea es un enlace a la pantalla donde se resuelve.

![Resumen con los recuadros Avisos y Pendiente, y el enlace de los intereses y retenciones que no cuadran marcado](img/guided-manual/54-avisos-resumen.png)

Estos son los que verás más a menudo:

| Aviso | Qué significa | Qué hacer |
| --- | --- | --- |
| Algunos precios están desactualizados | Se usa el último precio conocido | Descarga los precios en **Carteras**. Es normal en fondos que publican tarde. |
| Falta un tipo de cambio | Las cuentas en esa divisa quedan fuera de las cifras | Activa el Banco Central Europeo en **Proveedores de precios**. |
| Hay traspasos sin contrapartida | Falta la otra mitad de un traspaso entre fondos | Importa la otra cuenta y aplica la propuesta en **Posibles traspasos**. |
| Hay importaciones esperando en la vista previa | Subiste un fichero y no lo confirmaste: no se ha guardado nada | Ábrelo en **Datos > Importar** y confirma o descarta. |
| Movimientos sin categoría | Cuentan como ingreso o gasto, pero sin clasificar | Asígnalos como en el apartado 5.2. |
| Cuentas con intereses de retención desconocida | Caudal no sabe si los intereses llegan ya netos | Responde a la pregunta del apartado 5.5. |
| Cuentas con intereses y retenciones que no cuadran | La retención localizada no es la habitual para esos intereses | Revisa cada interés como en el apartado 5.5. |
| Carteras sin comprobar con el banco últimamente | Han pasado más de tres meses desde la última comprobación | Compruébalas como en el apartado 4. |

Al importar, el aviso más habitual es el de **Muchos duplicados**. Es normal si el extracto se solapa con otro
anterior. Mira cuántas filas son nuevas, marca la casilla y confirma: las repetidas no se guardan otra vez.

![Aviso de muchos duplicados en la vista previa, con la casilla para continuar marcada](img/guided-manual/53-aviso-duplicados.png)

Si una fila parece un movimiento que ya tienes, pero escrito de otra forma, sale en **Posibles duplicados** con los dos
textos y lo que cambia resaltado. Di si es el mismo o si son distintos.

![Posibles duplicados en la vista previa, con el texto nuevo y el que ya tienes](img/guided-manual/58-posibles-duplicados.png)

Para revisar una cuenta entera, ábrela y pulsa **Comprobar**. La **Revisión interna** pasa ocho comprobaciones
y dice **Correcto** o **Revisar** en cada una. Pulsa el enlace de las que digan **Revisar**.

![Revisión interna de una cuenta, con el enlace de los instrumentos con precio antiguo marcado](img/guided-manual/55-revision-interna.png)

Que no haya avisos no garantiza que esté todo: un movimiento que nunca importaste solo se descubre al comparar
con el banco.

La lista completa, con el texto exacto de cada aviso y qué hacer, está en [Avisos de Caudal](24-warnings.md).

### 8.2. Problemas frecuentes

| Qué ves | Causa más probable | Qué hacer |
| --- | --- | --- |
| Una portada sin cifras | Tu usuario no tiene acceso | Pide a un administrador el nivel `viewer`. Si nadie es administrador, rellena `admins` y reinicia. |
| Tu perfil no aparece al importar | Está sin verificar | Ábrelo en **Datos > Perfiles** y haz la prueba con un fichero. |
| Caudal rechaza un `.xls` que antes convertiste a `.xlsx` | El perfil se hizo con el fichero convertido | Pulsa **Adaptar el perfil a este fichero** y sube siempre el original. |
| No puedes confirmar una importación | Hay filas con errores | Corrígelas en la pestaña **Fichero**, o cambia el perfil. |
| El saldo no sigue los importes del extracto | El orden de las filas, los decimales o los signos del perfil | Repasa los pasos 3 y 5 del asistente. |
| El saldo de la cuenta difiere siempre en la misma cantidad | Falta el saldo inicial o hay un cargo contado dos veces | Repasa los apartados 3.2 y 3.5. |
| Los ingresos y los gastos son demasiado altos | Traspasos sin emparejar | Aplica las propuestas de **Posibles traspasos** con **Desde** en tu primer movimiento. |
| Un fondo no tiene precio | No has confirmado su fuente o el proveedor está apagado | Repasa los apartados 2.5 y 3.8. |
| Un precio nuevo no se usa | Cambió más de un 25 % | Compruébalo y acéptalo o descártalo en **Precios por revisar**. |
| No puedes editar un movimiento | Está vinculado a un traspaso, un depósito o una cuota | Deshaz primero el vínculo. |
| No puedes revertir una importación | Algo posterior depende de ella | Deshaz antes la correspondencia, el ajuste o la posición inicial. |

Si la pantalla muestra un código que empieza por `E_` o `W_`, búscalo en [Solución de
problemas](16-troubleshooting.md). Los registros de Caudal no contienen importes ni nombres, así que puedes
enseñarlos al pedir ayuda. Revísalos antes por si acaso.

Para profundizar en cualquier pantalla, consulta los demás [capítulos de la documentación de
usuario](README.md). Este manual recorre el camino principal.
