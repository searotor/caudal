# Caudal

Primero en español. *In English, [below](https://github.com/searotor/caudal/blob/main/addon/README.md#english).*

## Español

**Las finanzas de tu hogar, en tu propio equipo.** Lo que tienes, lo que debes, lo que ganas y lo que gastas, en un solo
lugar y sin conectar tus bancos.

![Pantalla Patrimonio neto: activos, deudas y su evolución en cinco años](https://raw.githubusercontent.com/searotor/caudal/main/docs/img/readme/net-worth-es-light.png)

Nota: las capturas de pantalla no reflejan datos reales.

Caudal es una aplicación libre para seguir el ahorro y las inversiones de tu hogar. Se instala en **Home Assistant** o
con **Docker**. A partir de ahí, descargas los extractos de tu banco o bróker, los importas, y Caudal calcula el ahorro
de cada mes, la rentabilidad de tus inversiones y la evolución de tu patrimonio neto.

> **Caudal está hecho enteramente con inteligencia artificial.** Su mantenedor lo ha dirigido y lo ha probado, pero no
> ha revisado el código. Se ofrece sin garantía: el mantenedor no asume responsabilidad y lo usas por tu
> cuenta y riesgo. Lee [cómo está hecho](https://github.com/searotor/caudal/blob/main/README.md#cómo-está-hecho-caudal) y el [descargo de
> responsabilidad](https://github.com/searotor/caudal/blob/main/README.md#descargo-de-responsabilidad) antes de instalarlo.

### Por qué existe

Llevaba años con hojas de cálculo porque no encontraba una aplicación que gestionase el día a día de las finanzas de mi
hogar y el ahorro como un todo. Llevar tus cuentas de esa manera es fácil al principio, pero se terminó convirtiendo en
una tarea tediosa y sin sentido cuando empezó a ocupar demasiado tiempo. Si quieres conocer toda la historia, la cuento
en [Por qué existe Caudal](https://github.com/searotor/caudal/blob/main/docs/user/es/README.md#por-qué-existe-caudal).

### Qué puedes hacer

#### Reunir todo tu patrimonio

- Cuentas corrientes y de ahorro, tarjetas, depósitos, fondos, ETF, acciones, planes de pensiones y carteras
  gestionadas, de cualquier entidad.
- Viviendas, vehículos y otros bienes, con un valor estimado.
- Préstamos e hipotecas, con su cuadro de amortización, sus revisiones de tipo, amortizaciones anticipadas y gastos.
- Varios titulares, cada uno con su porcentaje de cada cuenta.

#### Conocer el resultado de tus inversiones

![Ficha de un fondo inventado: posición, plusvalía latente y valor frente al dinero aportado](https://raw.githubusercontent.com/searotor/caudal/main/docs/img/readme/fund-es-light.png)

- Rentabilidad ponderada por tiempo (TWR) y según tus aportaciones (XIRR).
- Plusvalías latentes y realizadas con el método FIFO: se venden primero las participaciones más antiguas.
- Traspasos entre fondos que conservan el coste y la fecha de compra, también si uno se reparte entre varios fondos.
- Precios diarios de las fuentes que actives, y tipos de cambio del Banco Central Europeo.
- Carteras propias con objetivos: cómo repartir una aportación, qué supondría vender o traspasar, e informes de
  resultado, costes, caídas y concentración.

#### Entender tu ahorro

![Puente mensual: qué parte de la variación del patrimonio viene del ahorro y cuál de la rentabilidad](https://raw.githubusercontent.com/searotor/caudal/main/docs/img/readme/savings-es-light.png)

- Ingresos, gastos y tasa de ahorro de cada mes, con informes por categoría, titular y contraparte.
- Un presupuesto del mes que Caudal te propone a partir de tus movimientos, y los gastos que se repiten, con sus subidas
  de precio.
- Categorías por reglas tuyas y sugerencias que Caudal aprende, mediante un modelo estadístico y en tu equipo, de lo que
  ya has clasificado.
- Qué parte del cambio de tu patrimonio viene de lo que ahorras y de los intereses que pueda generar, y cuál de tus
  inversiones.
- Previsión de liquidez con tus ingresos y gastos previstos.
- Los anticipos a justificar, el dinero de otros que pasa por tus cuentas, no cuentan como ingreso ni como gasto tuyo.

#### Importar sin pelearte con los formatos de tus entidades

- Un asistente te ayuda a indicar una vez cómo se lee el fichero de cada entidad. Después lo reutilizas cada mes.
- Lee CSV, XLS, XLSX, tablas HTML guardadas como `.xls` y el XML de Portfolio Performance. Caudal no lee archivos PDF.
- Antes de guardar nada ves una vista previa, y puedes deshacer una importación.
- Reconoce automáticamente los traspasos entre tus cuentas y te los propone, para que no cuenten como gasto ni como
  ingreso.
- Caudal compara tus cifras con las de tu entidad y te avisa si no cuadran.

El [catálogo comunitario](https://github.com/searotor/caudal/blob/main/profiles/community/README.md) incluye perfiles para leer ficheros de Santander, Openbank,
Pibank, MyInvestor e Inversis, e irán aumentando poco a poco. Ten en cuenta que Caudal no tiene relación con estas
entidades y que cada perfil llega sin verificar, por lo que antes de poder usarlo, Caudal te indicará cómo verificarlo
con un fichero propio.

### Tus datos se quedan contigo

- **Caudal no se conecta a tus bancos** ni te pide sus claves. No tiene telemetría ni cuenta en la nube. Todo se
  gestiona localmente y se **guarda en tu equipo**, en una carpeta que tú controlas.
- **Para obtener los precios**, Caudal solo envía el identificador del producto, la divisa, las fechas y, si la fuente
  la exige, tu clave de API para poder conectarse. Caudal nunca envía importes, posiciones, cuentas ni nombres.
- **Recién instalado**, Caudal solo descarga los tipos de cambio del Banco Central Europeo, por lo que las demás fuentes
  las activas en función de tus necesidades.
- **Buscar perfiles nuevos** descarga la lista pública de GitHub solo cuando se lo pides.

Tienes más detalles e información en [Privacidad y seguridad](https://github.com/searotor/caudal/blob/main/docs/user/es/15-privacy-security.md).

### Qué no hace Caudal

- **No calcula los impuestos que debes pagar.** Muestra plusvalías y localiza retenciones, y debes contrastarlas.
- **No es un asesor.** No recomienda inversiones ni predice rentabilidades. Sus proyecciones son simulaciones con
  supuestos que eliges tú.
- **No descarga movimientos de tus entidades bancarias.** Tienes que importar los ficheros o introducirlos manualmente.

### Primeros pasos

Antes de iniciar Caudal, escribe tu nombre de usuario de Home Assistant en `admins`, en la pestaña **Configuración**, y
guarda. Sin este paso, todos los usuarios ven solo una portada sin cifras. Después, abre Caudal:

1. Elige la divisa base, la zona horaria y el país en **Sistema > Ajustes**.
2. Crea tus entidades, los titulares y las cuentas.
3. Añade un perfil del catálogo o crea el tuyo en **Datos > Perfiles**, y verifícalo con un fichero.
4. Importa los extractos, revisa la vista previa y confirma.
5. Compara el saldo y las participaciones con los de tu entidad.

**Datos > Primeros pasos** marca lo que ya has hecho. La [guía paso a paso](https://github.com/searotor/caudal/blob/main/docs/user/es/23-guided-manual.md) recorre
todo el proceso con imágenes, y [Uso diario](https://github.com/searotor/caudal/blob/main/docs/user/es/22-daily-use.md) explica la rutina de cada mes.

### Copias de seguridad

Desde **Sistema > Copia y restauración** haces una copia cifrada de todo en un solo fichero, protegido con tu contraseña.
Se restaura en una instalación vacía, también al pasar de Home Assistant a Docker o al revés. Sin la contraseña, nadie
puede abrirla: tampoco tú.

En Home Assistant, sus copias incluyen todos los datos de Caudal. En Docker, copia el volumen de datos. Haz una copia
antes de cada actualización, guárdala cifrada y no desinstales Caudal para actualizarlo. Los pasos están en [Copias de
seguridad](https://github.com/searotor/caudal/blob/main/docs/user/es/13-backup-restore.md) y [Actualizar](https://github.com/searotor/caudal/blob/main/docs/user/es/14-updating.md).

### Ayuda

- [Manual de usuario](https://github.com/searotor/caudal/blob/main/docs/user/es/README.md), [preguntas frecuentes](https://github.com/searotor/caudal/blob/main/docs/user/es/17-faq.md) y [solución de problemas](https://github.com/searotor/caudal/blob/main/docs/user/es/16-troubleshooting.md).
- **Errores e ideas:** abre una [incidencia](https://github.com/searotor/caudal/issues). No adjuntes nunca extractos ni capturas con datos reales.
- **Fallos de seguridad:** no abras una incidencia pública. Sigue [SECURITY.md](https://github.com/searotor/caudal/blob/main/SECURITY.md).
- [Código fuente](https://github.com/searotor/caudal), con licencia [AGPL-3.0](https://github.com/searotor/caudal/blob/main/LICENSE).

La licencia de xlrd, la biblioteca que lee los ficheros `.xls`, pide este reconocimiento: «This product includes software developed by David Giffin <david@giffin.org>.»

## English

**Your household finances, on your own machine.** What you own, what you owe, what you earn and what you spend, in one place
and without connecting your banks.

![Net worth screen: assets, debts and how they changed over five years](https://raw.githubusercontent.com/searotor/caudal/main/docs/img/readme/net-worth-en-light.png)

Note: the screenshots do not show real data.

Caudal is a free, open source application for tracking your household's savings and investments. It runs on **Home
Assistant** or with **Docker**. From there, you download the statements from your bank or broker and import them, and
Caudal works out each month's savings, the return on your investments and how your net worth evolves.

> **Caudal has been made entirely with artificial intelligence.** Its maintainer directed and tested it, but did not
> review the code. It comes with no warranty: the maintainer accepts no liability and you use it at your own risk. Read
> [how it is made](https://github.com/searotor/caudal/blob/main/README.en.md#how-caudal-is-made) and the [disclaimer](https://github.com/searotor/caudal/blob/main/README.en.md#disclaimer) before you install it.

### Why it exists

I had kept spreadsheets for years because I could not find an application that handled my household's day-to-day
finances and savings as a whole. Keeping your accounts that way is easy at first, but it ended up as a tedious and
pointless chore once it started to take too much time. If you want to know the whole story, I tell it in [Why Caudal
exists](https://github.com/searotor/caudal/blob/main/docs/user/en/README.md#why-caudal-exists).

### What you can do

#### Bring all your wealth together

- Current and savings accounts, credit cards, deposits, funds, ETFs, shares, pension plans and managed portfolios, from
  any institution.
- Homes, vehicles and other assets, with an estimated value.
- Loans and mortgages, with their amortisation schedule, rate reviews, early repayments and expenses.
- Several holders, each with their share of each account.

#### Know how your investments are doing

![Page of an invented fund: position, unrealised gain, and value compared with the money contributed](https://raw.githubusercontent.com/searotor/caudal/main/docs/img/readme/fund-en-light.png)

- Time-weighted return (TWR) and return based on your contributions (XIRR).
- Unrealised and realised gains with the FIFO method: the oldest units are sold first.
- Transfers between funds that keep the cost and the purchase date, even when one is split across several funds.
- Daily prices from the sources you enable, and European Central Bank exchange rates.
- Your own portfolios with targets: how to share out new money, what selling or switching would mean, and reports of
  result, costs, falls and concentration.

#### Understand your savings

![Monthly bridge: how much of the change in net worth comes from savings and how much from returns](https://raw.githubusercontent.com/searotor/caudal/main/docs/img/readme/savings-en-light.png)

- Income, expenses and savings rate for each month, with reports by category, holder and counterparty.
- A budget for the month that Caudal proposes from your movements, and the expenses that repeat, with their price rises.
- Categories from your own rules, and suggestions that Caudal learns, with a statistical model and on your machine, from
  what you have already classified.
- How much of the change in your net worth comes from what you save and the interest it may earn, and how much from your
  investments.
- A cash-flow forecast with your planned income and expenses.
- Advances to account for, the money of others that goes through your accounts, do not count as your income or expense.

#### Import without fighting your institutions' file formats

- A wizard helps you describe once how to read each institution's file. You then reuse it every month.
- It reads CSV, XLS, XLSX, HTML tables saved as `.xls` and Portfolio Performance XML. Caudal does not read PDF files.
- You see a preview before anything is saved, and you can undo an import.
- It automatically recognises transfers between your accounts and proposes them, so they do not count as an expense or
  an income.
- Caudal compares your figures with your institution's and tells you when they do not match.

The [community catalog](https://github.com/searotor/caudal/blob/main/profiles/community/README.md) includes profiles for reading files from Santander, Openbank,
Pibank, MyInvestor and Inversis, and more will be added little by little. Bear in mind that Caudal is not affiliated
with these institutions and that every profile arrives unverified, so before you can use it, Caudal will show you how to
verify it with a file of your own.

### Your data stays with you

- **Caudal does not connect to your banks** or ask for their passwords. It has no telemetry and no cloud account.
  Everything is managed locally and **stored on your machine**, in a folder you control.
- **To get prices**, Caudal sends only the product identifier, the currency, the dates and, if the source requires one,
  your API key so that it can connect. Caudal never sends amounts, positions, accounts or names.
- **Right after installing**, Caudal only downloads the European Central Bank exchange rates, so you enable the other
  sources according to your needs.
- **Look for new profiles** downloads the public list from GitHub only when you ask for it.

You will find more details and information in [Privacy and security](https://github.com/searotor/caudal/blob/main/docs/user/en/15-privacy-security.md).

### What Caudal does not do

- **It does not work out the tax you have to pay.** It shows gains and finds withholding, and you must check them.
- **It is not an adviser.** It does not recommend investments or predict returns. Its projections are simulations with
  assumptions that you choose.
- **It does not download movements from your banks.** You have to import the files or enter the movements manually.

### First steps

Before you start Caudal, enter your Home Assistant user name in `admins`, in the **Configuration** tab, and save. Without
this step, every user sees only a cover page with no figures. Then open Caudal:

1. Choose the base currency, the time zone and the country in **System > Settings**.
2. Create your institutions, the holders and the accounts.
3. Add a profile from the catalog or create your own in **Data tools > Profiles**, and verify it with a file.
4. Import the statements, review the preview and confirm.
5. Compare the balance and the units with your institution's.

**Data tools > First steps** marks what you have already done. The [step-by-step
guide](https://github.com/searotor/caudal/blob/main/docs/user/en/23-guided-manual.md) goes through the whole process with pictures, and [Daily
use](https://github.com/searotor/caudal/blob/main/docs/user/en/22-daily-use.md) explains the monthly routine.

### Backups

From **System > Backup and restore** you make an encrypted copy of everything in a single file, protected with your
password. It is restored in an empty installation, also when you move from Home Assistant to Docker or back. Without the
password nobody can open it, and that includes you.

On Home Assistant, its backups include all of Caudal's data. With Docker, copy the data volume. Make a backup before
every update, keep it encrypted, and do not uninstall Caudal to update it. The steps are in [Backup and
restore](https://github.com/searotor/caudal/blob/main/docs/user/en/13-backup-restore.md) and [Updating](https://github.com/searotor/caudal/blob/main/docs/user/en/14-updating.md).

### Help

- [User manual](https://github.com/searotor/caudal/blob/main/docs/user/en/README.md), [FAQ](https://github.com/searotor/caudal/blob/main/docs/user/en/17-faq.md) and [Troubleshooting](https://github.com/searotor/caudal/blob/main/docs/user/en/16-troubleshooting.md).
- **Bugs and ideas:** open an [issue](https://github.com/searotor/caudal/issues). Never attach statements or screenshots with real data.
- **Security flaws:** do not open a public issue. Follow [SECURITY.md](https://github.com/searotor/caudal/blob/main/SECURITY.md).
- [Source code](https://github.com/searotor/caudal), under the [AGPL-3.0](https://github.com/searotor/caudal/blob/main/LICENSE) license.

This product includes software developed by David Giffin <david@giffin.org>.
