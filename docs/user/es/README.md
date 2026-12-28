# Caudal: manual de usuario

## Por qué existe Caudal

Soy una persona obsesionada con los datos y el control de la información, y por ese motivo siempre he querido
mantener el control de mis finanzas. Al principio (ya casi hablamos de *prehistoria*) usaba cuadernos de forma
manual; luego, hace unos años, antes de la irrupción de la IA, busqué aplicaciones que me permitiesen llevar cierto
control, entre ellas las que ofrecen las propias entidades financieras o empresas que permiten obtener datos de
forma automatizada desde las entidades con las que trabajes, pero tenían varios inconvenientes para mí. Entre estos
inconvenientes estaban el coste del servicio, normalmente vinculado a una suscripción; la dependencia tecnológica
de un servicio que no sabía cuánto tiempo iba a funcionar; la falta de funciones que unieran el seguimiento de las
inversiones con la economía del hogar; y, sobre todo, lo más importante para mí: la pérdida de control de mis datos
y el desconocimiento del uso que se haría de ellos. Por ese motivo, llevaba varios años con un libro de hojas de
cálculo que había crecido de forma exponencial con cada vez más pestañas, gráficos y funciones añadidas con el paso
de los años. El problema: tenía que seguir cargando la información de forma manual, lidiar a mano con los formatos
de los extractos de las distintas entidades y pelearme con todas las fórmulas cada vez que tenía que hacer algún
cambio, por ejemplo, crear o dar de baja una cuenta bancaria. Evidentemente, no es algo que se haga todos los días,
pero requiere tener que dedicar un tiempo a una tarea que, sinceramente, requería cada vez más tiempo que tenía que
detraer de otras cosas que creo que son más importantes en nuestras vidas. En ese momento descubrí Portfolio
Performance (<https://www.portfolio-performance.info/en/>), y pensé que quizás la combinación de la hoja de cálculo
junto con esta aplicación era el combo perfecto. Dediqué muchas horas a recargar desde cero todos los extractos y
la información sobre mis inversiones, pero no nos engañemos: ahora tenía dos herramientas con datos que actualizar
periódicamente, pero seguía sin poder combinar todo en un conjunto, con una sola visión familiar; al fin y al cabo,
las finanzas familiares del día a día afectan de forma recíproca al ahorro familiar: eso es indiscutible. La
imposibilidad de poder visualizar mis finanzas como un todo y, sobre todo, el enorme trabajo que suponía mantener
al día los datos en ambas herramientas, implicó que, poco a poco, fuera abandonando el control de mis finanzas.

¿Qué pasó después? Llegó la IA y, gracias a ella, la posibilidad de crear herramientas y software a una velocidad y
con unas capacidades que son impensables para una única persona. De la noche a la mañana tuve a mi disposición todo
un equipo de desarrollo que era capaz de trabajar para mí las 24 horas. Ahí es cuando surge Caudal, y es gracias a
esta posibilidad por lo que lo comparto para que cualquier persona pueda usarlo, disfrutarlo e incluso mejorarlo.
Caudal reúne en un solo lugar lo que tienes, lo que debes, lo que ganas y lo que gastas, con el menor trabajo
posible y sin que tus datos salgan de casa.

### Tu parte: importar los extractos

No nos engañemos: la primera vez hay que dedicarle un rato. Tienes que crear tus cuentas, elegir las fuentes de
precios e indicarle a Caudal cómo se lee el fichero de cada entidad (y sí, cada una lo hace a su manera). A partir
de ahí, la rutina es bastante más llevadera: descargas los extractos, los importas y confirmas lo que Caudal te
proponga.

### De lo demás se ocupa Caudal

- **Los precios:** los actualiza cada día desde las fuentes que tú actives, junto con los tipos de cambio del Banco
  Central Europeo. Se acabó ir buscándolos uno a uno.
- **Las categorías:** te las sugiere para tus ingresos y gastos a partir de tus reglas y de lo que ya has
  clasificado y, además, detecta los gastos que se repiten.
- **Los traspasos:** reconoce los que haces entre tus cuentas y entre fondos, porque mover el dinero de un sitio a
  otro no es ni un gasto ni un ingreso.
- **La visión de conjunto:** calcula el ahorro de cada mes, la rentabilidad de tus inversiones y la evolución de tu
  patrimonio neto, con tus bienes, depósitos y préstamos incluidos; es decir, tus finanzas como un todo.
- **Las plusvalías y las retenciones:** te muestra las plusvalías latentes y las que has realizado cada año, con el
  método FIFO (se venden primero las participaciones más antiguas); en los traspasos entre fondos, conserva el
  coste y la fecha de compra. También localiza las retenciones de los intereses, según el porcentaje que configures
  para tu país, y las que figuren en tus movimientos, y distingue entre el importe bruto y el neto.
- **Los avisos:** cuando algo no cuadra con los datos de tu entidad, o necesita que le eches un vistazo, te lo
  dice.

### Tú decides

Como decía al principio, lo más importante para mí es no perder el control de mis datos, y Caudal parte de esa
idea: no se conecta a tus bancos ni te pide sus claves, y todo se guarda en tu propio equipo. Para obtener los
precios solo envía lo imprescindible, como el identificador de cada producto; nunca tus importes ni tus cuentas.

Tampoco hace nada a tus espaldas: antes de cada importación te enseña una vista previa, si te equivocas puedes
deshacerla y, cuando un traspaso es dudoso, te pregunta antes de emparejarlo. La última palabra es siempre tuya.

## Qué es y qué no es

Caudal sigue el patrimonio de tu hogar en tu propia máquina: cuentas, fondos, ETF, acciones, planes de
pensiones, depósitos, préstamos, bienes y carteras de cualquier entidad. Los datos entran desde ficheros que
descargas a mano de tu banco o bróker (CSV, XLS, XLSX o XML de Portfolio Performance), o que das de alta a mano.

Caudal **no** se conecta a ningún banco, bróker ni agregador, no tiene telemetría y no descarga nada salvo los
precios de los proveedores que actives y los tipos de cambio del BCE. Tampoco es un asesor: no recomienda
inversiones ni predice rentabilidades. Sus proyecciones son simulaciones con supuestos que tú eliges.

Este manual describe Caudal 1.1.

## Cómo está hecho y descargo de responsabilidad

Caudal se ha escrito enteramente con inteligencia artificial (Claude Code, de Anthropic), dirigido por el
mantenedor, que lo ha probado en su instalación y sus dispositivos pero no ha revisado el código. Se ofrece «tal cual», sin garantía de ningún tipo; lo usas bajo tu propia responsabilidad, y sus cifras
no son asesoramiento financiero, de inversión, fiscal ni jurídico. Ver [Cómo está hecho
Caudal](../../../README.md#cómo-está-hecho-caudal) y el [Descargo de
responsabilidad](../../../README.md#descargo-de-responsabilidad).

Además:

- **Es una herramienta informativa.** Me ayuda a entender qué ocurre con mis finanzas, y espero que a ti también,
  pero hay que tener claro lo que no es: no es un software homologado ni certificado para la gestión contable o
  tributaria, y no sustituye a los documentos de tus entidades ni al asesoramiento de un profesional.
- **Contrasta las cifras fiscales.** Las plusvalías, las retenciones y las demás cifras se calculan a partir de los
  datos que tú importas o introduces; por ese motivo, pueden estar incompletas o contener errores. **Antes de
  usarlas en una declaración o para pagar impuestos, contrástalas siempre con la información fiscal de tus entidades
  financieras y de la administración tributaria.** Cada usuario es responsable de los datos que declara y del uso
  que haga de Caudal.

## Por dónde empezar

1. Elige cómo lo vas a usar: como **add-on de Home Assistant** o como **imagen Docker** independiente. Lo
   explica [Instalación](01-installation.md).
2. Lee [Usuarios y niveles](02-users-and-levels.md) para saber quién puede ver y cambiar qué.
3. Haz la [Primera carga](03-first-load.md): ajustes generales, entidades, titulares, cuentas, instrumentos,
   histórico, precios y conciliación, en ese orden.
4. Para el día a día, sigue [Uso diario](22-daily-use.md): la rutina mensual de importación, revisión y
   categorización.

## Qué puedes hacer

- **Montar tu estructura**: entidades, titulares con su porcentaje de titularidad y cuentas de cualquier tipo
  ([Primera carga](03-first-load.md)).
- **Importar extractos y operaciones**: con perfiles que defines tú, sin código específico de ningún banco. Vista
  previa obligatoria, deduplicación y reversión ([Importar ficheros](04-importing-files.md),
  [Perfiles de importación](05-import-profiles.md)).
- **Traspasos y cargos internos**: Caudal propone emparejar los traspasos entre tus cuentas y los cargos que pagan una
  compra ya registrada. Nada cambia hasta que lo aceptas ([Importar ficheros](04-importing-files.md#posibles-traspasos)).
- **Conciliar**: compara tus posiciones declaradas con las calculadas y te dice dónde mirar ([Conciliación](06-reconciliation.md)).
- **Valorar**: precios diarios de proveedores públicos (desactivables uno a uno), precios manuales o de ficheros
  ([Precios y proveedores](07-prices.md)).
- **Rentabilidad real**: TWR, XIRR, coste FIFO y traspasos entre fondos que conservan coste y fecha de compra
  ([Primera carga](03-first-load.md#revisar-un-instrumento)).
- **Ingresos y gastos**: el mes, la tasa de ahorro, categorías y reglas, y los informes
  ([Ingresos y gastos](08-income-expenses.md), [Categorías y reglas](09-categories-rules.md)).
- **Ahorro y proyección**: el puente que reparte la variación del patrimonio en ahorro, rentabilidad y otros, y una
  proyección simulada ([Ahorro y proyección](10-savings-projection.md)).
- **Presupuesto del mes**: Caudal lo propone a partir de tus movimientos y tú decides; con los gastos que se repiten y los
  anticipos a justificar, el dinero de otros que pasa por tus cuentas ([Presupuesto automático](25-budget.md)).
- **Previsión de liquidez**: partidas previstas, tres escenarios y calendario
  ([Previsión](11-planned-expenses-liquidity.md)).
- **Carteras propias e informes**: objetivos, qué hacer con un dinero para aportar o sacar, y siete informes sobre lo que
  tienes. Caudal calcula y compara; no recomienda ([Carteras e informes](26-portfolios-reports.md)).
- **Bienes y patrimonio neto**: viviendas, vehículos y otros bienes con modelos de valoración estimados, y el
  patrimonio neto ([Bienes, índices y patrimonio neto](19-assets-net-worth.md)).
- **Préstamos y depósitos**: cuadros de amortización, revisiones de tipo, disposiciones por fases y enlace de cuotas;
  depósitos a plazo dentro de una cuenta y pantalla de intereses ([Préstamos](20-loans.md),
  [Depósitos](21-deposits.md)).
- **Sensores para Home Assistant** (solo add-on, desactivados por defecto): totales publicados por MQTT, visibles
  para todos los usuarios de Home Assistant ([Sensores MQTT](12-mqtt.md)).
- **Exportar** listas a CSV, XLSX y ODS, y el conjunto de tus datos ([Uso diario](22-daily-use.md#paso-7-exportar-listas)).
- **Copias de seguridad**: las de Home Assistant, una copia de la carpeta de datos o un fichero cifrado con contraseña, que
  también sirve para pasar a otra instalación ([Copias de seguridad](13-backup-restore.md)).
- **Seguridad y privacidad**: qué sale de tu máquina y cómo se protegen los ficheros subidos
  ([Privacidad y seguridad](15-privacy-security.md)).

Si algo no funciona, empieza por [Solución de problemas](16-troubleshooting.md). Las dudas frecuentes están en
[Preguntas frecuentes](17-faq.md) y los términos, en el [Glosario](18-glossary.md).

## Índice

1. [Instalación](01-installation.md): add-on de Home Assistant (desde el repositorio de add-ons o desde una carpeta local),
   Docker con compose, modos TLS, proxy inverso y primer arranque.
2. [Usuarios y niveles](02-users-and-levels.md): niveles `admin`, `viewer` y `guest`, usuarios de Home Assistant,
   acceso por adelantado, sesiones, contraseñas y recuperación.
3. [Primera carga](03-first-load.md): configuración inicial en orden, de cero al patrimonio completo, y revisión de
   un instrumento.
4. [Importar ficheros](04-importing-files.md): subida, vista previa, confirmación y reversión, traspasos y cargos
   internos, y la pantalla Posibles traspasos.
5. [Perfiles de importación](05-import-profiles.md): el asistente, el YAML, el catálogo comunitario y cómo aportar
   un perfil.
6. [Conciliación](06-reconciliation.md): comprobar las posiciones declaradas y usar una posición de apertura.
7. [Precios y proveedores](07-prices.md): qué se envía a cada proveedor y cómo desactivarlos.
8. [Ingresos y gastos](08-income-expenses.md): qué cuenta, cómo se calcula el mes, los informes y cómo afectan los
   traspasos aceptados.
9. [Categorías y reglas](09-categories-rules.md): árbol de categorías, reglas literales y aplicación en bloque.
10. [Ahorro y proyección](10-savings-projection.md): el puente del patrimonio y la proyección simulada.
11. [Previsión de ingresos y gastos](11-planned-expenses-liquidity.md): partidas previstas, escenarios y
    calendario.
12. [Sensores MQTT](12-mqtt.md): qué se publica en Home Assistant y quién puede verlo.
13. [Copias de seguridad y restauración](13-backup-restore.md): copias de Home Assistant y del volumen de Docker,
    y copia cifrada desde la pantalla.
14. [Actualizar](14-updating.md): cómo actualizar sin perder datos.
15. [Privacidad y seguridad](15-privacy-security.md): qué sale de tu máquina y cómo se protegen los datos.
16. [Solución de problemas](16-troubleshooting.md): síntomas frecuentes y tabla de códigos de error.
17. [Preguntas frecuentes](17-faq.md).
18. [Glosario](18-glossary.md).
19. [Bienes, índices y patrimonio neto](19-assets-net-worth.md): bienes, modelos de valoración, índices de vivienda y
    patrimonio neto. Las estimaciones no son tasaciones.
20. [Préstamos y enlace de cuotas](20-loans.md): cuadros, revisiones, eventos y cuotas enlazadas.
21. [Depósitos e intereses](21-deposits.md): depósitos a plazo dentro de una cuenta y lo que ganan tus cuentas.
22. [Uso diario](22-daily-use.md): la rutina mensual, paso a paso: importar, revisar, categorizar, conciliar, mirar los
    resultados y exportar.
23. [Manual de uso ilustrado](23-guided-manual.md): de una instalación vacía a la rutina de cada mes, con capturas de
    cada paso.
24. [Avisos de Caudal](24-warnings.md): todos los avisos de la interfaz, qué significan y qué hacer con cada uno.
25. [Presupuesto automático](25-budget.md): el presupuesto del mes, los gastos recurrentes y los anticipos a justificar.
26. [Carteras e informes](26-portfolios-reports.md): carteras propias con objetivos, dinero para aportar o sacar e
    informes.

## Convenciones

- Los nombres de pantallas son los del menú de la interfaz en español (por ejemplo, **Carteras**, **Movimientos**,
  **Datos > Conciliación**). En inglés aparecen traducidos.
- Los menús agrupan las pantallas: **Resumen**, **Cuentas**, **Carteras** y **Movimientos** están arriba; después,
  **Presupuesto**, **Patrimonio**, **Datos** (importar, conciliación, posibles traspasos y perfiles), **Sistema**
  (entidades, titulares, ajustes, proveedores de precios, usuarios, registro de auditoría, exportación, y copia y
  restauración) y
  **Mi cuenta**.
- Los ejemplos usan datos inventados (entidades ficticias, personas inventadas, fondos con ISIN `QZ...`). Cualquier
  parecido con datos reales es casual.
- Los enlaces a ficheros del repositorio apuntan a la rama principal.
