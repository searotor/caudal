# Privacidad y seguridad

Caudal está pensado para que tus datos financieros no salgan de tu máquina. Esta página resume qué hace y qué no
hace. El detalle técnico está en el repositorio (`docs/THREAT_MODEL.md`).

## Qué sale de tu máquina

| Destino | Qué se envía | Cuándo | Cómo se apaga |
| --- | --- | --- | --- |
| Proveedores de precios que actives | El ISIN o el ticker, el identificador del instrumento en ese proveedor, la divisa, las fechas y, si la exige, tu clave de API. | Al descargar precios. | Desactivar el proveedor o el interruptor general. |
| Tipos de cambio del BCE | Divisas y fechas. | Al descargar tipos de cambio (activo por defecto). | Desactivar «Tipos de cambio». |
| GitHub (`raw.githubusercontent.com`), catálogo de perfiles | Nada tuyo: solo la petición de los ficheros públicos (GitHub ve tu dirección IP). | Solo cuando un administrador pulsa «Buscar perfiles nuevos». | No pulsar el botón. |
| Broker MQTT de Home Assistant (add-on) | Los totales de los sensores activados. | Solo si activas los sensores MQTT. | Desactivar la publicación. |

Nunca salen: posiciones, importes, movimientos, nombres de cuentas, entidades, titulares, categorías, descripciones
ni contrapartes. Caudal **no se conecta a bancos** ni a agregadores, no tiene telemetría ni comprueba actualizaciones
por red. El catálogo de perfiles viene en la imagen; solo se descargan perfiles nuevos si un administrador pulsa
«Buscar perfiles nuevos». Lo descargado se comprueba, no se añade solo y, si lo añades, queda sin verificar.

Cada proveedor de precios que activas puede saber qué instrumentos tienes (en la práctica, el ISIN o el ticker que
le consultas). Por eso cada proveedor se activa por separado, y los no oficiales piden tu confirmación expresa.

## Dónde están tus datos

- La base de datos y las claves viven en `/data`, con permisos restringidos (`0600` para los ficheros
  sensibles). Quien tenga acceso a esa carpeta tiene acceso a tus datos: protege el equipo y las copias.
- Las contraseñas se guardan con argon2id, con una clave adicional (`pepper.key`) que no se rota; las
  contraseñas no se guardan en claro ni en registros.
- Las claves de API de los proveedores se guardan en un fichero aparte, nunca en la base de datos ni en las
  exportaciones, y no se muestran de nuevo.
- La [copia cifrada](13-backup-restore.md#copia-cifrada-desde-la-pantalla) lleva todos los datos y, si quieres, las
  claves de los proveedores, protegidos con tu contraseña. Caudal borra su copia en una hora; la que descargas la
  guardas tú.
- Las [contrapartes](08-income-expenses.md#informes) se comparan en tu equipo. Los importes que escribes para simular
  un aporte o una venta no se guardan ni quedan en el historial del navegador.
- Los ficheros que subes son temporales: se guardan con permisos restringidos y se borran al terminar.

## Acceso

- **Add-on**: solo el proxy de Home Assistant puede llegar a Caudal. Quien entra es el usuario de Home Assistant,
  y su nivel lo decide Caudal ([Usuarios y niveles](02-users-and-levels.md)).
- **Docker**: cuentas locales, contraseñas de 12 a 128 caracteres, límite de intentos, sesiones que caducan a los
  30 minutos sin actividad o a las 12 horas, y reautenticación para las acciones sensibles.
- Sin segundo factor de autenticación.
- Cada petición que cambia algo exige un token de protección contra CSRF. Las cookies de sesión son `Secure`,
  `HttpOnly` y `SameSite=Strict`.

## Protección de la interfaz

- Una política de contenidos estricta: sin scripts ni estilos en línea, sin recursos de terceros.
- Los textos se escapan en la plantilla; los datos de los ficheros nunca se ejecutan.
- Las fórmulas, macros y enlaces de los ficheros de hoja de cálculo nunca se evalúan.
- Al exportar a CSV, XLSX u ODS, los valores que empiezan por `=`, `+`, `-` o `@` se escriben como texto, para que una hoja de cálculo no los ejecute.
- Se rechazan las peticiones que llegan desde otra web. En la imagen independiente, un programa propio
  que escriba en Caudal (por ejemplo con `curl`) debe enviar la cabecera `Origin` con la dirección de
  Caudal, igual que hace el navegador.
- Las exportaciones se atienden de dos en dos y una por usuario; si hay otra en curso, Caudal pide
  reintentar en unos segundos.

## Ficheros hostiles

Tratamos todo fichero subido como potencialmente malicioso: límites de tamaño, filas y columnas, tipo detectado por
su contenido, lectura en un proceso aislado con límites de memoria y de tiempo, y perfiles declarativos sin código.
Un perfil no admite rutas, URL ni expresiones.

## Registros y auditoría

- Los registros no contienen importes, nombres, descripciones ni nombres de fichero.
- La auditoría guarda quién hizo qué y cuándo (por ejemplo, un cambio de nivel o una importación), pero no los
  textos.
- Las denegaciones de acceso se registran sin identidad ni ruta.

## Qué permisos tiene Caudal

Caudal pide los mínimos para funcionar, y lo comprueban las pruebas del paquete del add-on:

- Solo ve su propia carpeta `/data`. No monta `/config`, `/ssl`, `/share`, `/media` ni `/backup` de Home Assistant
  (`map` vacío).
- Sin acceso a la API de Home Assistant, de autenticación ni de Docker, sin `full_access`, sin red del anfitrión y
  sin dispositivos. Perfil AppArmor propio. Al Supervisor solo le pide las credenciales del broker MQTT, y solo si
  activas los sensores.
- No publica puertos y solo responde a las peticiones que llegan desde la dirección del proxy Ingress de Home
  Assistant.
- En el add-on el contenedor arranca como root solo para dar `/data` al usuario de la aplicación; después todo corre
  como un usuario sin privilegios (UID 10001), sin capacidades y con `no_new_privs`. En Docker independiente nunca
  corre como root, y es el ejemplo de compose el que quita las capacidades, activa `no_new_privs` y deja el sistema de
  ficheros en solo lectura salvo `/data` y `/tmp`.

Sus permisos no dan acceso de administrador ni de root a Home Assistant ni al equipo. Un fallo de Caudal sí podría
exponer sus propios datos, llegar a tu red local y, si tienes un broker MQTT, obtener sus credenciales y publicar en él
(aunque los sensores de Caudal estén desactivados). Con el add-on de broker habitual, esas credenciales leen y escriben
en todos los temas, así que un fallo podría leer lo que informan tus dispositivos y enviarles órdenes. Los fallos del núcleo, de Docker o de Home Assistant quedan fuera
del control de Caudal.

## Medidas mínimas que te recomendamos

- **No expongas Caudal ni Home Assistant directamente a Internet.** Instálalo en una máquina de tu red local. Si
  necesitas entrar desde fuera, usa una VPN (por ejemplo, WireGuard o Tailscale) en lugar de abrir puertos.
- Mantén Home Assistant, su sistema operativo y el add-on actualizados. Usa Home Assistant Core 2026.7.0 o posterior
  y un Supervisor al día: corrigen fallos publicados, entre ellos algunos que permiten que una copia de seguridad
  manipulada escriba fuera de su sitio al restaurarla. Home Assistant no instala ni actualiza el add-on en un Core
  anterior.
- Restaura solo copias de seguridad que hayas hecho tú.
- En modo independiente, no pongas Caudal detrás de un proxy o de cualquier equipo que cambie la dirección del
  cliente, salvo que esté declarado en `CAUDAL_TRUSTED_PROXIES` como se explica en
  [Instalación](01-installation.md#proxy-inverso). Si no, todos aparecen con la misma dirección y los límites de
  intentos de acceso dejan de distinguirlos.
- Usa contraseñas fuertes y únicas para Home Assistant (y para Caudal en modo independiente) y, si puedes, la
  verificación en dos pasos de Home Assistant.
- Da nivel de administrador en Caudal solo a quien lo necesite.
- Haz copias de seguridad cifradas y comprueba de vez en cuando que se pueden restaurar.
- No instales Caudal en una máquina compartida con personas en las que no confías: quien administre el equipo puede
  leer tus datos.

## Soporte y mantenimiento

- Caudal lo mantiene una sola persona en su tiempo libre, y se ha desarrollado con IA (ver [Cómo está hecho
  Caudal](../../../README.es.md#cómo-está-hecho-caudal)). No hay soporte garantizado, ni plazos para corregir fallos o
  vulnerabilidades.
- **No se puede garantizar que Caudal siga arrancando y funcionando tras las actualizaciones de Home Assistant**, de
  su Supervisor o de las imágenes base de Python y del sistema. Un cambio en ellas puede impedir que el add-on se
  construya o arranque. Antes de actualizar Home Assistant, haz una copia de seguridad.
- El autor no asume ninguna responsabilidad por fallos de seguridad, errores de funcionamiento, pérdidas o
  filtraciones de datos (ver el [descargo de responsabilidad](../../../README.es.md#descargo-de-responsabilidad)).

## Lo que Caudal no protege

- Un atacante con acceso de administrador al equipo o a `/data` lo puede leer todo. Caudal no cifra la base de datos
  en reposo: la protección es el equipo, sus cuentas y tus copias.
- Un sensor MQTT activado es visible para todos los usuarios de Home Assistant; esa decisión es tuya.
- Un proveedor no oficial puede dejar de funcionar o cambiar su formato en cualquier momento.

## Notificar una vulnerabilidad

Sigue las instrucciones de [SECURITY.md](../../../SECURITY.md). No publiques una vulnerabilidad en un issue público.
