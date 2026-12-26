# Conciliación

La conciliación compara lo que dice tu entidad con lo que Caudal calcula a partir de tus movimientos.
Si los dos coinciden, tus datos están completos. Si no, la diferencia te dice dónde mirar: un
movimiento que falta, un signo invertido o un precio con otra fecha.

## Qué compara

Cada fichero de posiciones (una **instantánea**) fija, para una cuenta y una fecha, lo que tienes en
cada instrumento y en caja. Caudal compara:

- **Unidades**: por cada instrumento declarado, las unidades declaradas frente a las calculadas a
  esa fecha. Cuadra si la diferencia es igual o menor que la tolerancia de unidades (por defecto 0,001).
- **Caja**: el saldo declarado frente al calculado. Cuadra si la diferencia es igual o menor que la
  tolerancia de caja (por defecto 0,01).
- **Valor** (solo informativo): unidades declaradas por precio. Se avisa si la diferencia supera 1,00,
  porque suele indicar un precio con otra fecha.
- **Líneas que faltan**: en Caudal pero no en el fichero, o en el fichero pero no en Caudal. Esta última
  solo se comprueba si la instantánea es **completa** (el fichero enumera todas las posiciones de la
  cuenta). Una instantánea **parcial** solo compara las líneas que trae.

Las tolerancias se cambian en **Ajustes > Tolerancias de conciliación**.

## Dónde verla

En **Conciliación** aparece el último corte de cada cuenta, con su estado (cuadra, difiere o revisado).
Al abrir una cuenta ves las diferencias por instrumento y por efectivo, con los valores declarados y
calculados.

## Comprobar con el banco

La página de cada cuenta tiene el recuadro **Comprobado con el banco**: la fecha de la última comprobación y su
resultado (**Cuadra**, o la diferencia), o **Todavía no**. En una cuenta de valores el recuadro se llama
**Comprobado con el banco o broker**. El botón **Comprobar** abre dos cosas:

1. **Revisión interna**, sin necesidad del banco: unidades en negativo, traspasos sin emparejar, cargos que pueden
   estar contados dos veces, posibles duplicados de importaciones distintas, instrumentos sin precio o con precio
   antiguo, diferencias con el último extracto y valores guardados que no coinciden con los movimientos.
2. **Comparar con tu banco**: escribe el saldo y las unidades (participaciones, acciones) que muestra tu banco. Caudal las compara con
   las que calcula y guarda la comprobación con su fecha. Lo que dejes vacío no se compara. Si vuelves a guardar
   el mismo día, se sustituyen las cifras. Solo un `admin` puede guardar.

El saldo que escribes vale si coincide con cualquiera de estos dos: el que resulta por la **fecha valor**, que es el que
muestra la cuenta, o el que resulta por la **fecha del movimiento**. Cada banco enseña uno u otro. Si hoy son distintos,
la pantalla muestra los dos. Los extractos importados se comparan solo por la fecha del movimiento.

En una cuenta de valores el recuadro se llama **Comparar con tu banco o broker**. Junto a cada campo aparece, en
grande, la cifra que calcula Caudal.

### Aceptar todas las unidades de una vez

Si las unidades que calcula Caudal son las que muestra tu banco o broker, no hace falta escribirlas una a
una: **Aceptar todas las unidades que calcula Caudal** guarda la comprobación de esa cuenta con un clic.

- Solo rellena las unidades. El saldo de efectivo se compara únicamente si lo escribes (antes de pulsar el
  botón).
- No pisa lo que hayas escrito. Si una cifra tuya, ahora o guardada antes ese mismo día, no coincide con la de
  Caudal, se queda la tuya y la conciliación dice cuántas se han dejado así.
- La comprobación se guarda con la fecha indicada y las líneas quedan marcadas como **Aceptado en bloque**, para
  distinguirlas de las escritas una a una.
- Acepta las cifras que se ven en la página, que son las de hoy. Si eliges una fecha anterior en la que Caudal
  calculaba otras, no guarda nada y lo avisa: escribe entonces las cifras a mano.
- Si después pulsas **Comparar y guardar** el mismo día, se sustituyen las cifras, como siempre.

### Cómo escribir las cifras

Los miles se pueden escribir como los muestra Caudal: en español `1.234,56`, en inglés `1,234.56`. También
vale sin separador de miles (`1234,56`). En español, `1.234` son mil doscientos treinta y cuatro. Esto vale en
todos los campos de importes, precios y unidades de Caudal; en los porcentajes no hay miles.

El resultado de una comprobación hecha a mano tiene el enlace **Volver a la cuenta**, y una línea que no
escribiste aparece como **No comparado**.

No hace falta ningún fichero. La comparación se ve en **Conciliación** igual que la de un fichero, con las mismas
formas de resolver una diferencia.

Si la última comprobación tiene más de 3 meses, la página de la cuenta y el Resumen lo indican. El plazo se cambia
en **Ajustes > Tolerancias de conciliación**; con 0 no hay aviso.

## Resolver una diferencia

### Buscar la causa

Antes de ajustar, busca el origen. Lo habitual:

- Falta un fichero de operaciones de un periodo: impórtalo y vuelve a mirar.
- Un movimiento tiene el signo o la divisa al revés: revisa el perfil de importación.
- El precio usado para valorar es de otro día: revisa **Precios**.

### Saldar con un ajuste

**Saldar con un ajuste** crea movimientos de ajuste fechados en la instantánea, de modo que Caudal
iguala la posición declarada. El ajuste cubre **toda** la instantánea de una vez. En la versión 1.0 no
se puede ajustar una sola línea: corrígela a mano con un movimiento manual.

### Marcar como revisado

**Marcar como revisado** deja las diferencias tal cual y anota que las has revisado. Es útil cuando la
diferencia viene de la entidad (un ajuste suyo que aún no has descargado, por ejemplo).

### Usar como posición inicial

Para una cuenta sin histórico anterior a la fecha del fichero, **Usar como posición inicial** convierte
la instantánea en el punto de partida de la cuenta. Está explicado en [Primera carga](03-first-load.md#paso-7-posición-de-apertura).

## Extractos de caja

Un extracto de cuenta con saldo se comprueba antes de confirmarse: en orden cronológico, cada saldo
tiene que ser el anterior más el importe de la fila (con la tolerancia de caja). Si no es así, la
importación se detiene. Suele indicar signos invertidos, un separador decimal mal configurado o filas
que faltan en el fichero.

## Costes estimados

Una posición de apertura sin coste en el fichero usa el valor de mercado y lo marca como **coste
estimado** (`W_OPENING_COST_ESTIMATED`). El aviso permanece hasta que editas el coste del movimiento.
Mientras tanto, las plusvalías de esa posición son aproximadas.
