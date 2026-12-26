# Lista de comprobación manual del add-on (fase 5, criterio 1)

Se hace una vez por versión candidata, en una instalación de prueba de **Home Assistant OS** con
datos inventados (los de `demo/`), nunca con datos reales. Anota la versión y la arquitectura
(amd64 o aarch64); hay que pasarla en las dos.

## 0. Instalación local, sin registro (versiones sin publicar)

Una versión que todavía no tiene imagen en GHCR se instala como **add-on local**, que Home
Assistant construye en la propia máquina.

- [ ] En el equipo de desarrollo: `scripts/make_local_addon.sh /ruta/salida/caudal` (monta una
      carpeta autocontenida: `Dockerfile` en la raíz con la etapa `addon` al final, contexto con
      `app/`, `pyproject.toml`, `uv.lock` y `docker/`, y un `config.yaml` **sin `image:`**, que es
      lo que hace que Home Assistant construya en lugar de descargar).
- [ ] Copiar la carpeta a `/addons/caudal` de Home Assistant (add-on Samba o SSH). Tiene que
      quedar `/addons/caudal/config.yaml` y `/addons/caudal/Dockerfile`.
- [ ] Ajustes > Aplicaciones > Instalar aplicación > Menú > Buscar actualizaciones:
      «Caudal» aparece en «Aplicaciones locales» (su identificador es `local_caudal`). Instalar tarda
      unos minutos (construcción local, en la arquitectura de ese equipo).
- [ ] Tras cambiar el código: volver a ejecutar el script sobre una carpeta vacía, copiar, subir
      `version` en `config.yaml` o pulsar «Reconstruir».
- [ ] Los apartados 2 y siguientes se hacen igual; el 1 (tienda de repositorios y descarga de la
      imagen multiarquitectura) se hace con la versión publicada.

## 1. Instalación y arranque

- [ ] Añadir el repositorio en Ajustes > Aplicaciones > Instalar aplicación > Menú > Repositorios.
- [ ] Caudal aparece en la tienda con su nombre, descripción y versión.
- [ ] Instalar. La descarga es la imagen multiarquitectura y no falla en la arquitectura probada.
- [ ] La pestaña Información muestra **sin puertos publicados** (la sección de red está vacía) y
      Ingress activado.
- [ ] Iniciar. El registro muestra el arranque sin errores y **sin importes, nombres ni nombres de
      fichero**. Si hay migraciones, terminan.
- [ ] Parar y volver a iniciar: arranca igual y no pierde datos.

## 2. Panel y aplicación móvil

- [ ] El panel «Caudal» aparece en la barra lateral para un usuario administrador de HA.
- [ ] Abre la portada por Ingress (la URL empieza por `/api/hassio_ingress/`).
- [ ] En la aplicación móvil de HA (iOS o Android), el panel se abre, se puede navegar y el menú
      es usable con el dedo. Anota el sistema y la versión de la aplicación.
- [ ] Con un usuario de HA **no administrador**, el panel también aparece y abre la portada.

## 3. Niveles (SPEC 9.1)

- [ ] Con la opción `admins` vacía, todos ven solo la portada con el aviso fijo.
- [ ] Escribir tu nombre de usuario en `admins`, guardar (reinicia el add-on) y abrir: eres
      `admin`.
- [ ] Un segundo usuario de HA nuevo entra como `guest`: solo la portada, y escribir a mano la
      URL de Ingress de `/accounts` da 403.
- [ ] Como `admin`, promover al segundo usuario a `viewer`: lee todo y no puede cambiar nada.

## 4. Acceso directo y red (criterio 2)

- [ ] Desde otro add-on o terminal del Supervisor: `curl -i http://<ip-del-add-on>:8099/` da 403
      (también con `-H 'X-Forwarded-For: 172.30.32.2'` y `-H 'X-Remote-User-Id: x'`).
- [ ] El puerto 8099 del host no responde desde la red local.
- [ ] **Cabeceras falsificadas por Ingress (F5-B3).** Con un usuario de HA **no administrador**
      que haya abierto Caudal, enviar por la URL de Ingress (por ejemplo, con las herramientas de
      desarrollo del navegador o `curl` con su cookie de sesión de HA) una petición con
      `X-Remote-User-Id: <id de un administrador>` (y, aparte, con la misma cabecera repetida dos
      veces). El Supervisor debe sustituir o descartar la cabecera del cliente: la respuesta sigue
      siendo la del usuario real (un 403 en `/accounts` si es `guest`) y nunca la de un
      administrador. Si el Supervisor deja pasar la cabecera, anotarlo como hallazgo alto.
- [ ] **AppArmor (F5-B9).** Con `addon/apparmor.txt` activo, el add-on arranca, sirve la portada,
      importa un fichero de la demo, hace una copia y la restaura; `ha addons info
      local_caudal` (o el registro del Supervisor) no muestra denegaciones `apparmor="DENIED"` del
      perfil `caudal`. Si las hay, ajustar el perfil con lo mínimo imprescindible.

## 5. Datos de demostración

- [ ] Importar los ficheros de `demo/` con sus perfiles; la reconciliación cuadra.
- [ ] El resumen se muestra en menos de un segundo.
- [ ] Cambiar el idioma entre español e inglés: no queda ninguna cadena sin traducir en las
      pantallas principales.

## 6. Sensores MQTT (criterio 4c y 6; opcional, requiere el add-on Mosquitto)

- [ ] Con MQTT desactivado (por defecto), el broker no recibe nada de `caudal/`.
- [ ] Activarlo en Ajustes: aparece el aviso de que los usuarios `guest` verán los valores en HA.
- [ ] Aparece el dispositivo «Caudal» con los sensores por descubrimiento; sus valores coinciden
      con el resumen. Los sensores por titular y los de ahorro **no** aparecen hasta activarlos.
- [ ] En un cliente MQTT: los mensajes `.../state` no tienen la marca de retenido; solo los de
      `homeassistant/sensor/.../config` están retenidos; no hay textos de movimientos.
- [ ] Reiniciar Home Assistant: Caudal vuelve a publicar (como mucho una vez por minuto).
- [ ] Desactivar un sensor y luego MQTT: desaparecen de HA y su configuración retenida queda
      vacía.

## 7. Copia de seguridad en frío (criterio 4d; DECISIONS, 1.0.0rc2)

- [ ] Con el add-on en marcha y la demo cargada, anotar tres cifras del resumen (patrimonio,
      rentabilidad del año, liquidez).
- [ ] Ajustes > Sistema > Copias de seguridad > crear una copia que incluya Caudal. El add-on se
      para y vuelve a arrancar solo, sin errores.
- [ ] **Abrir la copia descargada (sin cifrar, con la demo): el archivo del add-on contiene
      `data/caudal.db`, `data/secret.key` y `data/pepper.key`.** Repetirlo con el add-on parado.
- [ ] Actualizar de 1.0.0rc1 o rc2 a rc3: el registro muestra `I_PREMIGRATION_COPY`, arranca y las cifras
      no cambian.
- [ ] Hacer un cambio visible (por ejemplo, una alta manual) y restaurar la copia **sobre esta
      misma instalación**: el cambio desaparece, el add-on arranca sin errores de integridad y las
      tres cifras coinciden con las anotadas.
- [ ] Restaurar la copia en una **instalación limpia** de otra máquina: arranca y las cifras
      coinciden.
- [ ] Durante la copia, tener otra pestaña guardando datos (alta manual): la copia sigue siendo
      válida.

## 8. Desinstalación

- [ ] Desactivar MQTT en Ajustes **antes** de desinstalar: las configuraciones retenidas de
      `homeassistant/sensor/caudal_*` quedan vacías y los sensores desaparecen de HA.
- [ ] (Informativo) Si se desinstala con MQTT activo, esas configuraciones retenidas permanecen en
      el broker (riesgo MQT-I2, documentado): borrarlas a mano.
