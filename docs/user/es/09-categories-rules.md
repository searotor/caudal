# Categorías y reglas

Las categorías clasifican tus ingresos y gastos. Las reglas las asignan solas a partir del texto de cada
movimiento. Ambas se gestionan en **Categorías y reglas**, y solo las cambia un `admin`.

## Categorías

- **Dos niveles**: una categoría principal (por ejemplo, «Vivienda») y sus subcategorías (por ejemplo,
  «Alquiler o hipoteca»).
- **Tipo**: `income` (ingreso), `expense` (gasto) o `internal` (interna: movimientos entre tus propios
  activos, que no son ni ingreso ni gasto). Una subcategoría tiene el mismo tipo que su padre.
- Caudal trae un conjunto inicial de categorías de sistema, con su nombre traducido a tu idioma. Las de
  sistema no se pueden mover ni eliminar, pero sí archivar, salvo las que llevan la marca **Usada por Caudal**. Las de ingresos y gastos se pueden renombrar (por ejemplo,
  «Salud» por «Salud y cuidado personal»): conservan sus reglas y sus movimientos, y si escribes de nuevo su
  nombre original vuelven al nombre traducido. Las internas no se renombran.
- Puedes **añadir**, **renombrar** y **mover** tus propias categorías (una subcategoría a otra principal del
  mismo tipo), y **archivar** cualquiera. Una categoría archivada no recibe movimientos nuevos y se oculta salvo que
  marques **Mostrar archivados**.
- No se puede archivar una categoría que tiene reglas: primero muévelas o bórralas.
- **Usada por Caudal**: Caudal usa por dentro algunas categorías (impuestos, comisiones bancarias, intereses de
  préstamos, intereses de cuentas y movimientos entre tus activos). No se pueden archivar, pero puedes añadirles
  subcategorías y cambiar el nombre a las de ingresos y gastos. Si archivaste una con una versión anterior, la pantalla
  lo avisa con un botón para restaurarla.
- **Eliminar** una categoría propia creada por error: solo si no tiene movimientos, reglas, partidas previstas ni
  subcategorías. Si tiene algo, la pantalla dice qué, y puedes archivarla.
- Si vas a crear una categoría con el nombre original de otra que renombraste, Caudal te pregunta antes, para que no
  acabes con dos por descuido.
- Si ya tienes una categoría con un nombre casi igual («Restaurante» y «Restaurantes», o «Impuestos» e «Impuestos y
  tasas»), Caudal te dice cuál es antes de crear otra. Si de verdad quieres las dos, pulsa otra vez el botón.
- En las listas para elegir, una subcategoría lleva siempre delante su categoría principal: «Vivienda › Otros».

### Una categoría con subcategorías solo suma

Si una categoría principal tiene alguna subcategoría activa, los movimientos van a sus subcategorías. La principal
suma todo en los informes, pero no se puede elegir para un movimiento, una regla ni una partida prevista.

- **La primera subcategoría**: si la principal ya tiene movimientos, reglas o partidas, Caudal pregunta qué hacer con
  ellos: pasarlos a la nueva, pasarlos a «Otros» o decidirlo después.
- **Por reasignar**: lo que siga puesto directamente en una principal con subcategorías no cambia solo. **Categorías y
  reglas** avisa de cuánto queda y, con **Reasignarlos**, enseña los movimientos para elegir su subcategoría, uno a uno o por
  páginas.
- **Falta la subcategoría**: una regla que apunta a una principal con subcategorías no asigna nada, y lo que encaja con
  ella queda sin categoría. Edítala y elige una.
- **Crear «Otros»** añade esa subcategoría a una principal que no la tiene.

### Elegir una categoría

La lista de categorías lleva un buscador: escribe parte del nombre, sin preocuparte de mayúsculas ni tildes. Sin escribir
nada, arriba salen las que más usas y debajo las principales; al elegir una se ven sus subcategorías. Si el movimiento es
un cargo salen las de gastos, y si es un abono, las de ingresos; la última fila enseña las demás.

## Reglas

Una regla dice: «si el movimiento cumple esto, asígnale esta categoría».

| Campo | Opciones |
| --- | --- |
| Campo que mira | **Descripción** o **Contraparte** (quién paga o recibe, si el fichero lo trae). |
| Condición | **Es exactamente**, **empieza por** o **contiene**. |
| Texto | El valor a buscar. Hasta 100 caracteres. Caudal lo normaliza al guardarlo (minúsculas y espacios simples); los acentos se conservan. |
| Signo | Cualquiera, **positivo** (abonos) o **negativo** (cargos). |
| Cuenta | Opcional: limita la regla a una cuenta. |
| Categoría | La que se asigna. |

Reglas de funcionamiento:

- La comparación es **literal**: sin expresiones regulares ni comodines. Los caracteres como `.` o `*` no
  tienen ningún significado especial.
- Se prueban por **prioridad** (la lista se ordena con las flechas): gana la **primera** que encaja. Hay
  como máximo 500 reglas.
- Una regla **nunca sobrescribe** una categoría asignada a mano.
- **Probar la regla** te dice con cuántos de los movimientos más recientes encaja, antes de guardarla.
- **Crear regla**, en un movimiento de **Movimientos**, abre una regla nueva con la contraparte (o el concepto)
  del movimiento ya escrito, como «es exactamente». Puedes acortarla a «empieza por» o «contiene».

## Aplicar las reglas en bloque

Las reglas se aplican al **importar** (la vista previa de la importación muestra la categoría propuesta por
fila y los totales por categoría). Para aplicarlas al histórico o tras crear reglas nuevas, pulsa **Aplicar las
reglas en bloque**:

1. Elige el intervalo de fechas y si se aplica a los movimientos **sin categoría** o también a los que ya
   tienen una asignada por regla.
2. Revisa la **vista previa**: cuántos movimientos cambiarían, por categoría.
3. Confirma. La aplicación corre en segundo plano, una a la vez, con un tiempo máximo de 60 segundos.
   Si no termina a tiempo, no cambia nada. La pantalla muestra el progreso y, al final, cuántos cambiaron.

El registro de auditoría solo guarda el número de movimientos cambiados, nunca los textos.

## Pendientes de categoría

**Movimientos**, **Pendientes de categoría**, muestra solo los movimientos que nadie ha categorizado todavía (no
aquellos a los que quitaste la categoría a mano). Puedes filtrarlos, y cada
filtro dice cuántos hay:

- **Confianza alta**: con una sugerencia del 90 % o más.
- **Dudosas**: con una sugerencia de menos del 90 %. Comprueba cada una antes de asignarla.
- **Encaja una regla**: una regla ya encaja, pero no se ha aplicado. Solo aparece si hay alguno. Aplica las reglas en
  bloque.
- **Sin sugerencia**: no se parecen a nada de lo que ya has clasificado. Elige tú la categoría.

- **En la fila**: la lista de categorías llega con la sugerencia (o la categoría de una regla que encaje) ya
  elegida. Pulsa **Asignar** y la fila se actualiza sin recargar la página.
- **Varios a la vez**: márcalos (la casilla de la cabecera marca toda la página que ves), elige la categoría en la barra que queda fija arriba y pulsa **Aplicar a los
  seleccionados**.
- **Hacer siempre así**: tras asignar una categoría en una fila, este botón propone una regla para los movimientos
  iguales: la contraparte (o el concepto) sin números ni referencias. Dice cuántos movimientos sin categoría
  rellenaría; si hace falta, cambia el texto y pulsa **Volver a contar**, y después **Crear la regla y aplicarla**.
  La regla va detrás de las que ya hay, que mantienen la prioridad, y solo rellena movimientos que siguen sin
  categoría.

Solo un `admin` asigna y crea reglas; un `viewer` ve la lista.

## Sugerencias de categoría

En **Movimientos** y en **Pendientes de categoría**, un movimiento sin categoría puede mostrar **Sugerida: …** con un
porcentaje de confianza. Caudal la aprende de lo que tú ya has categorizado.

- **Qué modelo es**: un clasificador *bayesiano ingenuo* (naive Bayes), un método estadístico sencillo que cuenta lo
  que tienen en común tus movimientos categorizados. No es un modelo de lenguaje ni otra «IA» de gran tamaño: forma
  parte de Caudal, funciona en tu equipo, no descarga nada y no envía nada.
- **En qué se fija**: las palabras de la descripción y la contraparte; el signo y el tamaño del importe; el día del
  mes y de la semana; si el movimiento se repite (una serie mensual, trimestral o anual de importe parecido); la
  cuenta y su entidad. Así, una transferencia mensual fija a una persona y una puntual a la misma persona pueden
  recibir categorías distintas.
- **De qué aprende**: de los movimientos cuya categoría pusiste a mano, aceptaste o asignó una regla (los 50 000 más
  recientes). Los números y las referencias no cuentan, así que «TIENDA 1234» y «TIENDA 987» son el mismo texto. No
  trae listas de comercios ni de bancos: en una instalación nueva no sugiere nada hasta que categorizas algunos.
- **Por qué**: bajo cada sugerencia, cuántos movimientos de esa categoría comparten la parte más distintiva del
  texto, y si el importe, la repetición, la cuenta o el día del mes se parecen.
- **Las reglas van primero**: si una regla encaja con el movimiento, no hay sugerencia (aplica las reglas en
  bloque). Tampoco la hay en un movimiento al que quitaste la categoría a mano.
- **Cuándo calla**: con menos de un 60 % de confianza, si la categoría tiene menos de 3 ejemplos con ese signo o
  está archivada, o si el texto no se parece a nada conocido. Un abono nunca recibe una categoría de gasto ni un
  cargo una de ingreso (las devoluciones y retenciones se categorizan a mano o con una regla).
- **Aceptar**: **Aceptar** en la fila; o marca varias y pulsa **Aceptar las sugerencias marcadas**; o **Aceptar las N
  sugerencias de confianza alta** (90 % o más). Las demás llevan la marca **Revisar**. Solo acepta un
  `admin`; un `viewer` las ve. Nada cambia hasta que aceptas.
- Una categoría aceptada cuenta como elegida por ti: las reglas no la sobrescriben y sirve de ejemplo. La lista
  la marca como **sugerencia aceptada** hasta que la confirmes o la cambies a mano.
- Se calculan para los 5 000 movimientos sin categoría más recientes.

### Memoria y tiempo

El modelo no se guarda en disco ni se carga de ningún sitio: se construye en memoria la primera vez que hace falta
tras un cambio, y se conserva hasta el siguiente. Cifras aproximadas, medidas en un ordenador de sobremesa con datos
inventados (un equipo pequeño tarda varias veces más):

| Movimientos | Ocupa en memoria | Extra mientras se construye | Tiempo de construcción |
| --- | --- | --- | --- |
| 5 000 | 1 MB | 4 MB | 0,2 s |
| 20 000 | 3 MB | 10 MB | 0,8 s |
| 50 000 | 7 MB | 25 MB | 2 s |

Si casi todos los movimientos tuvieran un texto distinto, con 50 000 podría llegar a unos 20 MB ocupados y 115 MB
mientras se construye.

Las sugerencias se desactivan en **Ajustes**, **Sugerencias de categoría** (activadas por defecto).

## Quién ve qué

- `admin` y `viewer` ven las descripciones, las contrapartes, las categorías y las reglas.
- `guest` no ve ninguno de esos datos.
- Las descripciones, contrapartes, categorías y reglas no aparecen en los registros, en los sensores MQTT
  ni en la auditoría.

## Consejo para empezar

Empieza con pocas reglas, las de las nóminas, el alquiler, los recibos y los supermercados habituales. Usa
**Crear regla** en los movimientos sin categoría del mes, en **Movimientos**; cada regla que añades ahorra
trabajo cada mes.
