# Actualizar

Caudal guarda todos sus datos en `/data`, y al arrancar **migra la base de datos** a la versión nueva de forma
automática. No tienes que ejecutar nada a mano. Antes de actualizar, haz una copia
([Copias de seguridad](13-backup-restore.md)).

Para actualizar no hace falta borrar el add-on ni la carpeta de datos: la actualización sustituye el programa y
conserva tus datos.

## De la 1.0.2 a la 1.1.0

Se actualiza **sin desinstalar**, y con una copia hecha antes. Tus datos se conservan: la base de datos se pone al
día sola. Después, conviene revisar:

- **Categorías y reglas**: hay categorías iniciales nuevas (**Impuestos y tasas** y más subcategorías de **Seguros**).
  Una categoría con subcategorías ya no se puede asignar, y una regla que apunte a ella no asigna nada hasta que elijas
  una subcategoría (ver [Categorías](09-categories-rules.md#una-categoría-con-subcategorías-solo-suma)).
- **Pendientes de categoría**: así se llama ahora la antigua lista de movimientos pendientes.
- **Presupuesto del mes**: sustituye a **Previsto frente a real** (ver [Presupuesto](25-budget.md)).
- **Previsión**: la línea **Estimado** se calcula de otra forma y puede dar cifras distintas.

## Add-on de Home Assistant

> **Si vienes de 1.0.0rc1 o anterior:** tus copias de Home Assistant de esas versiones no contienen la base de
> datos, y de ellas no se pueden recuperar tus datos. No restaures ninguna. Nada más actualizar, haz una copia nueva
> ([Copias de seguridad](13-backup-restore.md)).

**Si Instalar o Actualizar aparece en gris**, Home Assistant Core es anterior a 2026.7.0: actualiza Core primero. **Si
no se ofrece ninguna actualización** con la carpeta local, comprueba que se ha subido `version` en `config.yaml`.

### Con el repositorio publicado

1. Cuando haya una versión nueva, Home Assistant te avisa en **Ajustes > Aplicaciones > Caudal**.
2. Haz una copia de seguridad de Home Assistant (o al menos del complemento Caudal).
3. Pulsa **Actualizar** y espera a que el add-on arranque.
4. Abre Caudal y comprueba el **Resumen** y el registro.

### Con la carpeta local

Si instalaste desde la carpeta generada con `scripts/make_local_addon.sh` (ver [Instalación](01-installation.md)):

1. Haz una copia de seguridad de Home Assistant (o al menos del complemento Caudal).
2. En el equipo con el repositorio, guarda los cambios y genera una carpeta nueva con el script, en una ruta que no
   exista todavía.
3. Sustituye el contenido de `/addons/caudal` por la carpeta nueva (por Samba o SSH). Conserva `config.yaml` y
   `Dockerfile` en la raíz.
4. En **Ajustes > Aplicaciones > Instalar aplicación**, **Menú**, **Buscar actualizaciones**. Abre
   **Caudal** en **Aplicaciones locales** y pulsa **Reconstruir**, o sube el número de `version` en `config.yaml` si
   Home Assistant no detecta el cambio. La construcción tarda varios minutos.
5. Inicia el add-on si no arranca solo, abre Caudal y comprueba el **Resumen** y el registro.

## Docker independiente

1. Haz una copia en frío o en caliente ([Copias de seguridad](13-backup-restore.md)).
2. Con una imagen publicada, cambia la imagen del `compose.yaml` a la versión nueva, preferiblemente fijada por
   *digest*, y descarga y arranca:

   ```
   docker compose pull
   docker compose up -d
   ```

   Con la imagen local, actualiza el código del repositorio, vuelve a construir la imagen y arranca:

   ```
   docker build -f docker/Dockerfile --target standalone -t caudal:dev .
   docker compose up -d
   ```

3. Revisa el registro con `docker compose logs caudal`. Si el arranque se rechaza, aparece un código
   (ver [Solución de problemas](16-troubleshooting.md#códigos-de-arranque)).
4. Comprueba **Resumen** y **Conciliación**.

## Qué pasa durante la migración

- La base de datos se comprueba (`integrity_check`) y se lleva a la última versión del esquema.
- Los perfiles de importación guardados se migran al esquema vigente. Una versión antigua de Caudal no puede leer un
  perfil de una versión más nueva: por eso no conviene ejecutar dos versiones a la vez sobre los mismos datos.
- Antes de cambiar la base de datos, Caudal guarda una copia en `/data/pre-migration/` (necesita sitio libre) y la
  borra 30 días después de que la versión nueva arranque bien.
- Si la migración falla, Caudal vuelve a poner esa copia y el arranque se detiene
  ([Copias de seguridad](13-backup-restore.md#la-copia-automática-antes-de-actualizar)).

## Volver atrás

Caudal no tiene una vuelta atrás automática. Para volver a una versión anterior, restaura la copia que hiciste antes
de actualizar, con esa versión del programa.

## Notas

- Las versiones de la aplicación son las de la imagen o del complemento.
- Las notas de cada versión están en `CHANGELOG.md` del repositorio.
