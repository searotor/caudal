# Preguntas frecuentes

## ¿Caudal se conecta a mi banco?

No. Caudal no tiene ninguna conexión con bancos, bróker ni agregadores. Los datos entran por ficheros que descargas
tú o por altas a mano. La única salida a Internet son los precios de los proveedores que actives y los tipos de
cambio del BCE ([Privacidad y seguridad](15-privacy-security.md)).

## ¿Necesito Portfolio Performance?

No. Es una vía opcional para la carga inicial. Ningún cálculo de Caudal depende de ella.

## ¿Funciona sin Internet?

Sí. Los precios manuales, los ficheros de posiciones, los CSV de precios y los perfiles de precios no necesitan
conexión. Sin proveedores activos, Caudal te avisa de los precios antiguos.

## ¿Qué formato de fichero puedo importar?

CSV, XLS (incluidas las tablas HTML guardadas como `.xls`), XLSX y, como vía opcional, el XML de Portfolio
Performance. Lo que defina el **perfil** de importación: si tu entidad da un formato que no encaja, se crea un perfil
nuevo, no se cambia el programa ([Perfiles de importación](05-import-profiles.md)).

## ¿Por qué aparecen movimientos «duplicados» en la vista previa?

Porque ya están importados: subiste un fichero que solapa con otro. Caudal los marca como `duplicate` y no los vuelve a
escribir. Si el aviso indica más de un 1 % de duplicados, revisa el perfil y el periodo del fichero.

## ¿Por qué mi tasa de ahorro dice «no calculable»?

Porque el mes no tiene ingresos (la tasa es ahorro entre ingresos). Igual pasa en las comparativas cuando la
referencia es cero ([Ingresos y gastos](08-income-expenses.md)).

## ¿Por qué mi cartera gestionada y su cuenta de efectivo dan rentabilidades raras por separado?

Porque la cartera se paga desde la cuenta de efectivo y sus comisiones se cargan allí. Por separado, la
cartera no ve sus comisiones y la cuenta de efectivo, casi vacía tras invertir, muestra una pérdida
grande aunque solo haya pagado unos euros. En la ficha de cualquiera de las dos, **Rentabilidad junto
con la cuenta de efectivo** las mide juntas (con todas las carteras que se pagan desde esa cuenta): es
la rentabilidad del dinero que aportaste. En las cuentas de efectivo (corriente, ahorro, depósito),
**Intereses y comisiones** muestra en euros lo que han rendido y lo que han costado, en lugar de un
porcentaje.

## ¿Por qué el puente del patrimonio tiene una parte «Otros» distinta de cero?

Porque hay movimientos que no son ni ahorro ni rentabilidad: categorías internas, ajustes, transferencias sin pareja
o aportaciones de cuentas sin seguimiento de flujos. Revísalos; suelen indicar un traspaso sin emparejar o una cuenta
mal configurada ([Ahorro y proyección](10-savings-projection.md)).

## ¿Por qué no se propone un traspaso entre mis cuentas?

Cada banco anota su lado con su propia fecha. Caudal propone el traspaso si la entrada llega el mismo día que la
salida o hasta cinco días después, comparando la fecha y la fecha valor de los dos movimientos. Si la entrada
aparece antes que la salida y no hay fecha valor que lo aclare, no se propone, pero puedes emparejarlos a mano en
**Movimientos**: marca la retirada y la aportación y pulsa **Emparejar los movimientos seleccionados**. Se
convierten en traspaso sin cambiar sus fechas, y puedes deshacerlo en **Posibles traspasos**. A mano, la entrada
puede ser hasta 3 días anterior a la salida. Si no se puede, el aviso dice el motivo: tipo, importe, divisa,
fechas o una categoría de ingreso o gasto puesta a mano.

## ¿La proyección es una previsión?

No. Es una simulación con un ahorro y una rentabilidad constantes que tú eliges. La rentabilidad real varía y puede
ser negativa. Así lo indica siempre la pantalla.

## ¿Puedo ver mis datos en otra aplicación?

Sí, con la exportación completa (un zip con un CSV por tabla y un JSON) (solo `admin`, con confirmación). Restaurar desde esa exportación no
está disponible en la 1.0: la restauración es la de la copia de `/data`
([Copias de seguridad](13-backup-restore.md)).

## ¿Hay autenticación de dos factores?

No. En Home Assistant, lo protege el inicio de sesión de Home Assistant; en Docker, la contraseña y el límite de
intentos.

## ¿Los sensores MQTT son privados?

No están pensados para serlo. Todos los usuarios de Home Assistant y los clientes del broker pueden verlos. Actívalos
solo si eso te parece bien ([Sensores MQTT](12-mqtt.md)).

## ¿Qué idiomas tiene?

Español e inglés. En el add-on, el ajuste **Idioma predeterminado** de **Ajustes** vale para todos, sea cual sea el idioma de Home Assistant. En Docker, cada usuario tiene el suyo, que se asigna en **Usuarios**.

## ¿Se puede tener más de una divisa base?

No en la 1.0. Cada cuenta puede tener su divisa de caja y cada instrumento la suya, pero los importes se muestran en
una única divisa base.

## ¿Qué licencia tiene?

Caudal es software libre bajo AGPL-3.0 ([LICENSE](../../../LICENSE)), con un permiso adicional para combinarlo con
xlrd, la biblioteca que lee los ficheros `.xls` ([LICENSE-EXCEPTION.md](../../../LICENSE-EXCEPTION.md)).

## ¿Puedo exportar los listados?

Sí, en CSV, XLSX y ODS:

- **Movimientos:** exporta todas las filas que cumplen los filtros y la búsqueda, no solo la página
  visible. Hay un tope de 100 000 filas.
- **Carteras, Depósitos, Intereses, cuadro de un préstamo e informes:** tienen sus propios botones de
  exportación.

En XLSX y ODS las fechas y los importes son valores de verdad, así que se pueden ordenar y sumar. Con
el idioma en español, el CSV usa «;» y la coma decimal, como espera una hoja de cálculo en español.
Los textos que empiezan como una fórmula (`=`, `+`, `-`, `@`) llevan delante un apóstrofo, para que
la hoja no los ejecute. Cada exportación queda en la auditoría con el formato y el número de filas,
nunca con los datos.

## ¿Dónde reporto un error?

En el repositorio del proyecto, en la sección de incidencias. Si el error es de seguridad, sigue
[SECURITY.md](../../../SECURITY.md) en lugar de abrir una incidencia pública.
