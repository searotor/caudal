<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/logo-oscuro.png">
    <img src="docs/img/logo-claro.png" alt="Caudal" width="250" height="100">
  </picture>
</p>

<p align="center"><strong>Las finanzas de tu hogar, en tu propio equipo.</strong><br>
Lo que tienes, lo que debes, lo que ganas y lo que gastas, en un solo lugar y sin conectar tus bancos.</p>

<p align="center">
  <a href="README.en.md">English</a> ·
  <a href="docs/user/es/README.md">Manual de usuario</a> ·
  <a href="docs/user/es/23-guided-manual.md">Guía paso a paso</a> ·
  <a href="CHANGELOG.md">Cambios</a> ·
  <a href="LICENSE">AGPL-3.0</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/readme/net-worth-es-dark.png">
  <img src="docs/img/readme/net-worth-es-light.png" alt="Pantalla Patrimonio neto: activos, deudas y su evolución en cinco años">
</picture>

<sub>Nota: Las capturas de pantalla no reflejan datos reales.</sub>

# Caudal

Caudal es una aplicación libre para seguir el ahorro y las inversiones de tu hogar. Se instala en **Home Assistant** o
con **Docker**. A partir de ahí, descargas los extractos de tu banco o bróker, los importas, y Caudal calcula el ahorro
de cada mes, la rentabilidad de tus inversiones y la evolución de tu patrimonio neto.

> [!IMPORTANT]
> **Caudal está hecho enteramente con inteligencia artificial.** Su mantenedor lo ha dirigido y lo ha probado, pero no
> ha revisado el código. Se ofrece sin garantía: el mantenedor no asume responsabilidad y lo usas por tu
> cuenta y riesgo. Lee [cómo está hecho](#cómo-está-hecho-caudal) y el [descargo de
> responsabilidad](#descargo-de-responsabilidad) antes de instalarlo.

## Por qué existe

Llevaba años con hojas de cálculo porque no encontraba una aplicación que gestionase el día a día de las finanzas de mi
hogar y el ahorro como un todo. Llevar tus cuentas de esa manera es fácil al principio, pero se terminó convirtiendo en
una tarea tediosa y sin sentido cuando empezó a ocupar demasiado tiempo. Si quieres conocer toda la historia, la cuento
en [Por qué existe Caudal](docs/user/es/README.md#por-qué-existe-caudal).

## Qué puedes hacer

### Reunir todo tu patrimonio

- Cuentas corrientes y de ahorro, tarjetas, depósitos, fondos, ETF, acciones, planes de pensiones y carteras
  gestionadas, de cualquier entidad.
- Viviendas, vehículos y otros bienes, con un valor estimado.
- Préstamos e hipotecas, con su cuadro de amortización, sus revisiones de tipo, amortizaciones anticipadas y gastos.
- Varios titulares, cada uno con su porcentaje de cada cuenta.

### Conocer el resultado de tus inversiones

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/readme/fund-es-dark.png">
  <img src="docs/img/readme/fund-es-light.png" alt="Ficha de un fondo inventado: posición, plusvalía latente y valor frente al dinero aportado">
</picture>

- Rentabilidad ponderada por tiempo (TWR) y según tus aportaciones (XIRR).
- Plusvalías latentes y realizadas con el método FIFO: se venden primero las participaciones más antiguas.
- Traspasos entre fondos que conservan el coste y la fecha de compra, también si uno se reparte entre varios fondos.
- Precios diarios de las fuentes que actives, y tipos de cambio del Banco Central Europeo.
- Carteras propias con objetivos: cómo repartir una aportación, qué supondría vender o traspasar, e informes de
  resultado, costes, caídas y concentración.

### Entender tu ahorro

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/img/readme/savings-es-dark.png">
  <img src="docs/img/readme/savings-es-light.png" alt="Puente mensual: qué parte de la variación del patrimonio viene del ahorro y cuál de la rentabilidad">
</picture>

- Ingresos, gastos y tasa de ahorro de cada mes, con informes por categoría, titular y contraparte.
- Un presupuesto del mes que Caudal te propone a partir de tus movimientos, y los gastos que se repiten, con sus subidas
  de precio.
- Categorías por reglas tuyas y sugerencias que Caudal aprende, mediante un modelo estadístico y en tu equipo, de lo que
  ya has clasificado.
- Qué parte del cambio de tu patrimonio viene de lo que ahorras y de los intereses que pueda generar, y cuál de tus
  inversiones.
- Previsión de liquidez con tus ingresos y gastos previstos.
- Los anticipos a justificar, el dinero de otros que pasa por tus cuentas, no cuentan como ingreso ni como gasto tuyo.

### Importar sin pelearte con los formatos de tus entidades

- Un asistente te ayuda a indicar una vez cómo se lee el fichero de cada entidad. Después lo reutilizas cada mes.
- Lee CSV, XLS, XLSX, tablas HTML guardadas como `.xls` y el XML de Portfolio Performance. Caudal no lee archivos PDF.
- Antes de guardar nada ves una vista previa, y puedes deshacer una importación.
- Reconoce automáticamente los traspasos entre tus cuentas y te los propone, para que no cuenten como gasto ni como
  ingreso.
- Caudal compara tus cifras con las de tu entidad y te avisa si no cuadran.

El [catálogo comunitario](profiles/community/README.md) incluye perfiles para leer ficheros de Santander, Openbank,
Pibank, MyInvestor e Inversis, e irán aumentando poco a poco. Ten en cuenta que Caudal no tiene relación con estas
entidades y que cada perfil llega sin verificar, por lo que antes de poder usarlo, Caudal te indicará cómo verificarlo
con un fichero propio.

## Tus datos se quedan contigo

- **Caudal no se conecta a tus bancos** ni te pide sus claves. No tiene telemetría ni cuenta en la nube. Todo se
  gestiona localmente y se **guarda en tu equipo**, en una carpeta que tú controlas.
- **Para obtener los precios**, Caudal solo envía el identificador del producto, la divisa, las fechas y, si la fuente
  la exige, tu clave de API para poder conectarse. Caudal nunca envía importes, posiciones, cuentas ni nombres.
- **Recién instalado**, Caudal solo descarga los tipos de cambio del Banco Central Europeo, por lo que las demás fuentes
  las activas en función de tus necesidades.
- **Buscar perfiles nuevos** descarga la lista pública de GitHub solo cuando se lo pides.

Tienes más detalles e información en [Privacidad y seguridad](docs/user/es/15-privacy-security.md).

## Qué no hace Caudal

- **No calcula los impuestos que debes pagar.** Muestra plusvalías y localiza retenciones, y debes contrastarlas.
- **No es un asesor.** No recomienda inversiones ni predice rentabilidades. Sus proyecciones son simulaciones con
  supuestos que eliges tú.
- **No descarga movimientos de tus entidades bancarias.** Tienes que importar los ficheros o introducirlos manualmente.

## Instalación

### En Home Assistant

Necesitas Home Assistant OS con Home Assistant Core 2026.7.0 o posterior, en un equipo `amd64` o `aarch64`.

[![Añadir el repositorio a Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fsearotor%2Fcaudal)

1. Pulsa el botón de arriba. Si prefieres hacerlo a mano, ve a **Ajustes > Aplicaciones > Instalar aplicación**, abre el
   menú, entra en **Repositorios** y añade `https://github.com/searotor/caudal`.
2. Abre **Caudal** en la tienda y pulsa **Instalar**.
3. En la pestaña **Configuración**, escribe tu nombre de usuario de Home Assistant en `admins` y guarda. Sin este paso,
   todos los usuarios ven solo una portada sin cifras.
4. Inicia Caudal y ábrelo.

Home Assistant llama ahora «aplicaciones» a lo que antes eran complementos o *add-ons*.

### Con Docker

```sh
mkdir caudal && cd caudal
curl -fsSLo compose.yaml https://raw.githubusercontent.com/searotor/caudal/v1.1.0/docker/compose.example.yaml
docker compose up -d
docker compose logs caudal
```

Abre `http://localhost:8099/setup` en ese mismo equipo, escribe el código de un solo uso que aparece en el registro y
crea el primer administrador. Para entrar desde otros equipos necesitas HTTPS: se explica en
[Instalación](docs/user/es/01-installation.md#modos-tls).

> [!WARNING]
> No expongas Caudal ni Home Assistant directamente a Internet. Para entrar desde fuera, usa una VPN.

## Primeros pasos

1. Elige la divisa base, la zona horaria y el país en **Sistema > Ajustes**.
2. Crea tus entidades, los titulares y las cuentas.
3. Añade un perfil del catálogo o crea el tuyo en **Datos > Perfiles**, y verifícalo con un fichero.
4. Importa los extractos, revisa la vista previa y confirma.
5. Compara el saldo y las participaciones con los de tu entidad.

**Datos > Primeros pasos** marca lo que ya has hecho. La [guía paso a paso](docs/user/es/23-guided-manual.md) recorre
todo el proceso con imágenes, y [Uso diario](docs/user/es/22-daily-use.md) explica la rutina de cada mes.

## Copias de seguridad

Desde **Sistema > Copia y restauración** haces una copia cifrada de todo en un solo fichero, protegido con tu contraseña.
Se restaura en una instalación vacía, también al pasar de Home Assistant a Docker o al revés. Sin la contraseña, nadie
puede abrirla: tampoco tú.

En Home Assistant, sus copias incluyen todos los datos de Caudal. En Docker, copia el volumen de datos. Haz una copia
antes de cada actualización, guárdala cifrada y no desinstales Caudal para actualizarlo. Los pasos están en [Copias de
seguridad](docs/user/es/13-backup-restore.md) y [Actualizar](docs/user/es/14-updating.md).

## Ayuda y colaboración

- **Dudas:** empieza por las [preguntas frecuentes](docs/user/es/17-faq.md) y la [solución de
  problemas](docs/user/es/16-troubleshooting.md).
- **Errores e ideas:** abre una [incidencia](https://github.com/searotor/caudal/issues). No adjuntes nunca extractos ni
  capturas con datos reales.
- **Fallos de seguridad:** no abras una incidencia pública. Sigue [SECURITY.md](SECURITY.md).
- **El perfil de tu banco:** en la página del perfil, **Preparar para la comunidad** crea un paquete con una muestra con
  datos ficticios. Compruébalo y adjúntalo al [formulario de
  GitHub](https://github.com/searotor/caudal/issues/new?template=community-profile.yml).
- **Código:** lee [CONTRIBUTING.md](CONTRIBUTING.md).

## Cómo está hecho Caudal

Caudal se ha escrito enteramente con inteligencia artificial. El código, las pruebas y la documentación los ha generado
un asistente de programación con IA (Claude Code, de Anthropic), dirigido por mí. Ten en cuenta que no he revisado el
código, pero he testeado la aplicación en mis dispositivos, aunque no puedo garantizar que esté totalmente libre de
errores. Cada cambio pasa pruebas automáticas y revisiones de seguridad hechas con ayuda de IA, pero ninguna persona ha
escrito ni auditado el código línea a línea. Tenlo en cuenta al decidir si lo usas, y revisa el código por tu cuenta si
necesitas esa garantía. [Cómo se ha desarrollado Caudal](docs/HISTORY.es.md) cuenta el proceso completo.

## Descargo de responsabilidad

Caudal se ofrece **«tal cual», sin garantía de ningún tipo**, expresa o implícita, incluidas, entre otras, las de
comerciabilidad, idoneidad para un fin concreto y no infracción. En ningún caso los autores o titulares de los derechos
serán responsables de ninguna reclamación, daño u otra responsabilidad, ya sea contractual, extracontractual o de otro
tipo, que surja del software, de su uso o de cualquier relación con él. Esto resume las secciones 15 y 16 de la
[AGPL-3.0](LICENSE), que son las que rigen.

- **Lo usas bajo tu propia responsabilidad.** Eres el único responsable de cómo instalas, configuras y usas Caudal, de
  los datos que introduces, de tus copias de seguridad y de cualquier decisión que tomes a partir de sus cifras.
- **No es asesoramiento financiero, de inversión, fiscal ni jurídico.** Sus cifras (valoraciones, rentabilidades,
  retenciones, proyecciones, categorías sugeridas) son estimaciones calculadas con los datos que tú aportas y con
  precios públicos que pueden ser erróneos, llegar tarde o faltar. Compruébalas siempre con los extractos de tu entidad
  y, cuando importe, con un profesional cualificado.
- **Es una herramienta informativa:** me ayuda a entender qué ocurre con mis finanzas, y espero que a ti también, pero
  hay que tener claro lo que no es: no es un software homologado ni certificado para la gestión contable o tributaria, y
  no sustituye a los documentos de tus entidades ni al asesoramiento de un profesional.
- **Contrasta las cifras fiscales.** Las plusvalías, las retenciones y las demás cifras se calculan a partir de los
  datos que tú importas o introduces; por ese motivo, pueden estar incompletas o contener errores. **Antes de usarlas en
  una declaración o para pagar impuestos, contrástalas siempre con la información fiscal de tus entidades financieras y
  de la administración tributaria.** Cada usuario es responsable de los datos que declara y del uso que haga de Caudal.
- **Sin soporte ni compatibilidad garantizados.** Ten en cuenta que, por el momento, Caudal lo mantengo sin más ayuda y
  en mi tiempo libre. Aunque el desarrollo con IA sea mucho más sencillo, no puedo garantizar que siga mejorándose, ni
  que siga arrancando y funcionando tras las actualizaciones de Home Assistant, de su Supervisor o de las imágenes base
  de Python y del sistema donde lo hayas instalado.
- **Seguridad mínima.** No expongas Caudal ni Home Assistant directamente a Internet (usa al menos una VPN para entrar
  desde fuera), mantén todo actualizado y haz copias cifradas. Ver [Privacidad y
  seguridad](docs/user/es/15-privacy-security.md).
- **Servicios de terceros.** Los proveedores de precios que uses (los tipos de cambio del Banco Central Europeo están
  activados por defecto; los demás, solo si los activas) tienen sus propias condiciones de uso, que se aplican a sus
  usuarios, no a mí.

## Licencia

Caudal es software libre bajo la licencia [AGPL-3.0](LICENSE), con un [permiso adicional](LICENSE-EXCEPTION.md) para
distribuirlo junto con xlrd, la biblioteca que lee los ficheros `.xls`.

Caudal incluye componentes de terceros, cada uno con su propia licencia. Están en los [avisos de
terceros](THIRD_PARTY_NOTICES.md), y los textos completos, en [THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).

La licencia de xlrd pide este reconocimiento: «This product includes software developed by David Giffin <david@giffin.org>.»
