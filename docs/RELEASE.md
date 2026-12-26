# Publicación y verificación de versiones / Releases and verification

## Español

### Qué hace `release.yml`

Se ejecuta **solo al subir una etiqueta `v*`** (nunca por un push a una rama ni a mano). La
etiqueta debe coincidir con la versión de `pyproject.toml` y de `addon/config.yaml`, y el commit
debe estar en `main`. Para cada imagen (`standalone` y `addon`):

1. Construye `linux/amd64` y `linux/arm64` (las dos arquitecturas del add-on: `amd64` y `aarch64`)
   y la sube a `ghcr.io/searotor/caudal` y `ghcr.io/searotor/caudal-addon` **solo por
   resumen**, sin etiqueta.
2. Pasa Trivy (sin vulnerabilidades altas ni críticas corregibles) y genera un SBOM CycloneDX por
   plataforma. Solo si pasa, pone las etiquetas (`X.Y.Z`; `latest` solo en versiones estables de la
   imagen independiente).
3. Firma la imagen con cosign sin clave (OIDC de Sigstore), atesta cada SBOM
   (`cosign attest --type cyclonedx`) y la procedencia de construcción. Las etiquetas se ponen en el
   último paso, cuando nada puede fallar ya.
4. Crea una release de GitHub con los SBOM, los resúmenes y `SHA256SUMS`.

Solo el trabajo `images` tiene `id-token: write`; no se usa ningún secreto salvo `GITHUB_TOKEN`.
Esto no sustituye la prueba en una instalación real: ver `docs/addon-checklist.es.md`.

### Verificar una imagen

Las imágenes están firmadas con cosign, y su procedencia, atestada por GitHub. En un repositorio privado (un
fork, por ejemplo) `release.yml` no firma ni atesta: quedan los resúmenes (`*.digest`) y `SHA256SUMS`.

```sh
IMAGE=ghcr.io/searotor/caudal:1.0.0   # o ghcr.io/searotor/caudal-addon:1.0.0
cosign verify "$IMAGE" \
  --certificate-identity-regexp '^https://github.com/searotor/caudal/\.github/workflows/release\.yml@refs/tags/v' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

# SBOM atestado de tu plataforma (el resumen de la plataforma está en <imagen>-<arch>.digest
# de la release; también con `docker buildx imagetools inspect "$IMAGE"`):
cosign verify-attestation --type cyclonedx "${IMAGE%:*}@sha256:<resumen-de-plataforma>" \
  --certificate-identity-regexp '^https://github.com/searotor/caudal/\.github/workflows/release\.yml@refs/tags/v' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com

# Procedencia de construcción (GitHub):
gh attestation verify "oci://$IMAGE" --owner searotor

# Ficheros de la release:
sha256sum --check SHA256SUMS
```

### Probar el add-on en tu Home Assistant sin registro (add-on local)

Home Assistant construye un add-on local cuando su `config.yaml` no tiene `image:`. El script monta una carpeta autocontenida (Dockerfile en la raíz, contexto con
`app/`, `pyproject.toml`, `uv.lock` y los ficheros de `docker/`; la etapa final es `addon`):

```sh
scripts/make_local_addon.sh /ruta/salida/caudal
```

Copia esa carpeta a `/addons/caudal` del equipo de Home Assistant (add-on Samba o SSH), y en
Ajustes > Aplicaciones > Instalar aplicación > Menú > Buscar actualizaciones aparecerá
«Caudal» en «Aplicaciones locales». La construcción es local y para la arquitectura de ese equipo. Para
una versión nueva, sube `version` o usa «Reconstruir». El `config.yaml` del repositorio conserva
`image:` para las imágenes publicadas; la copia local no lo lleva.

### Protección de `main` y catálogo de perfiles

«Buscar perfiles nuevos» descarga de la rama `main`. Por eso el repositorio se configura así:

1. **Confirmar la dirección** `CATALOG_SOURCE` de `app/community/fetch.py` (`raw.githubusercontent.com`,
   `/searotor/caudal/main/profiles/community/`): propietario, nombre y rama exactos. Probar el
   botón contra el repositorio real.
2. `main` protegida con **dos** conjuntos de reglas, porque una excepción vale para el conjunto entero:
   - A, sin excepciones: cambios solo por PR, comprobaciones obligatorias, sin envíos forzados ni borrado.
   - B, con la excepción del administrador «For pull requests only»: una aprobación, revisión de CODEOWNERS
     (incluye `profiles/community/`) y descartar aprobaciones al llegar commits nuevos. GitHub no deja aprobar un
     PR propio, y con un solo mantenedor nadie más puede aprobar los suyos.
3. Etiquetas `v*`, también con dos: solo el administrador las crea, y nadie las mueve ni las borra.
4. Comprobaciones obligatorias en verde: los trabajos de `ci.yml` y `community-profiles` (trabajo «validate the
   community catalog»). Se ejecuta sola en todos los PR (sin filtro de rutas, porque
   GitHub dejaría en espera para siempre una comprobación obligatoria que el filtro no lanza) y a mano
   con `workflow_dispatch`. Es la única comprobación de que un perfil no se apropia de la muestra de
   otro entre perfiles nuevos.
5. Sin auto-merge.
6. Los flujos de PR de forks usan `pull_request` (**nunca** `pull_request_target`), sin secretos y con
   `permissions: contents: read`; exigir aprobación para ejecutar flujos de colaboradores nuevos.
7. 2FA en la cuenta del mantenedor (llave de seguridad o passkey), y revisar tokens y claves SSH.
8. Tras cambiar un perfil, `uv run python scripts/build_community_index.py` en el mismo PR. Para retirar
   uno, quitar su carpeta y regenerar el índice.
9. El catálogo se sirve desde `main`: **cada merge publica** al momento, haya versión o no. Revisar
   un PR de perfiles como una publicación.
10. `release.yml` tiene `contents: write`. Confirmar que la protección de `main` también se aplica a
    `GITHUB_TOKEN`: ni Actions ni ningún flujo en la lista de excepciones.
    Probar que un envío a `main` desde un flujo se rechaza.

### Al publicar

- Antes de la etiqueta, `ci.yml` en verde sobre ese mismo commit de `main` (`release.yml` no lo comprueba).
- Una vez: activar el aviso privado de vulnerabilidades (sin él, `SECURITY.md` no tiene canal), las alertas de
  Dependabot y el escaneo de secretos con protección de envíos.
- Tras la primera versión: hacer públicos los paquetes `caudal` y `caudal-addon`, que en GHCR nacen privados, y
  probar sin sesión `docker pull`, la verificación de la firma y la instalación del add-on.

### Si cambia el usuario o el repositorio de GitHub

El propietario (`searotor`) y el nombre (`caudal`) del repositorio aparecen en estos sitios, que
hay que cambiar juntos. `tests/packaging/test_repository_owner.py` falla si no coinciden:

- Repositorio: `repository.yaml` (`url`), `addon/config.yaml` (`url`), `docker/Dockerfile`
  (`org.opencontainers.image.source`) y `docs/KICKOFF.md`.
- Imágenes: `addon/config.yaml` (`image`, `ghcr.io/<propietario>/caudal-addon`),
  `docker/compose.example.yaml` (`ghcr.io/<propietario>/caudal`) y los ejemplos de esta página.
- Enlace «Código fuente y licencias» del menú: `SOURCE_URL` en `app/api/config.py`.
- Catálogo: `CATALOG_SOURCE` en `app/community/fetch.py` y `tests/community/test_fetch.py`.
- Revisores: `.github/CODEOWNERS`.
- Verificación de firmas: `--certificate-identity-regexp` y `--owner` en esta página.

Para encontrarlos todos: `git grep -n searotor`. Las menciones en `docs/DECISIONS.md` y
`docs/THREAT_MODEL.md` son históricas y pueden quedarse.

## English

### What `release.yml` does

It runs **only when a `v*` tag is pushed** (never on a branch push or by hand). The tag must equal
the version in `pyproject.toml` and `addon/config.yaml`, and the commit must be on `main`. For each
image (`standalone` and `addon`) it builds `linux/amd64` and `linux/arm64` (the add-on's `amd64`
and `aarch64`), pushes by digest only to `ghcr.io/searotor/caudal` and
`ghcr.io/searotor/caudal-addon`, runs Trivy (no fixable HIGH or CRITICAL) and makes one
CycloneDX SBOM per platform; only then it adds the tags (`X.Y.Z`, plus `latest` for stable
standalone releases), signs the image with keyless cosign, attests each SBOM and the build
provenance (tagging is the very last step of the job, after everything that can fail), and creates a
GitHub release with the SBOMs, digests and `SHA256SUMS`. Only the `images` job has `id-token: write`; the only secret is `GITHUB_TOKEN`.

### Verify an image

Images are signed with cosign and their provenance is attested by GitHub. In a private repository (a fork, for
example) `release.yml` neither signs nor attests: only the digests (`*.digest`) and `SHA256SUMS` remain. The
`cosign verify`, `cosign verify-attestation --type cyclonedx` (against the digest of your
platform, listed in the release as `<image>-<arch>.digest`), `gh attestation verify` and
`sha256sum --check SHA256SUMS` commands are in the Spanish section above; they are the same.

### Try the add-on on your Home Assistant without a registry (local add-on)

Run `scripts/make_local_addon.sh /path/out/caudal`, copy the folder to `/addons/caudal` on the Home
Assistant host (Samba or SSH add-on) and check for updates in the app store (Settings > Apps > Install app > Menu > Check for updates): "Caudal" appears
under "Local apps" and Home Assistant builds it on that machine (the copy has no `image:` key,
which is what makes Home Assistant build instead of pulling). Bump `version` or use "Rebuild" to
pick up changes.

### Protection of `main` and the profile catalog

"Look for new profiles" downloads from the `main` branch. That is why the repository is set up like this:

1. **Confirm the address** `CATALOG_SOURCE` in `app/community/fetch.py` (`raw.githubusercontent.com`,
   `/searotor/caudal/main/profiles/community/`): exact owner, name and branch. Try the button
   against the real repository.
2. `main` protected with **two** rulesets, because a bypass applies to a whole ruleset:
   - A, no bypass: changes by pull request only, required checks, no forced pushes and no deletion.
   - B, with the administrator bypass "For pull requests only": one approval, CODEOWNERS review (it covers
     `profiles/community/`) and approvals dismissed when new commits arrive. GitHub does not let anyone approve
     their own pull request, and with a single maintainer nobody else can approve theirs.
3. `v*` tags, with two as well: only the administrator creates them, and nobody moves or deletes them.
4. Required status checks green: the jobs of `ci.yml` and `community-profiles` (job "validate the community
   catalog"). It runs on every pull request (no path filter, because GitHub
   would leave a required check that the filter skips waiting for ever) and by hand with
   `workflow_dispatch`. It is the only check that a new profile does not claim the sample of another
   new one.
5. No auto-merge.
6. Workflows for pull requests from forks use `pull_request` (**never** `pull_request_target`), no
   secrets and `permissions: contents: read`; require approval to run workflows of new contributors.
7. 2FA on the maintainer's account (security key or passkey); review tokens and SSH keys.
8. After changing a profile, run `uv run python scripts/build_community_index.py` in the same pull
   request. To withdraw one, remove its folder and regenerate the index.
9. The catalog is served from `main`: **every merge publishes** at once, release or not. Review a
   profile pull request as a publication.
10. `release.yml` has `contents: write`. Confirm that the protection of `main` also applies to
    `GITHUB_TOKEN`: neither Actions nor any workflow in the bypass list.
    Check that a push to `main` from a workflow is refused.

### When publishing

- Before the tag, `ci.yml` green on that same commit of `main` (`release.yml` does not check it).
- Once: turn on private vulnerability reporting (without it `SECURITY.md` has no channel), Dependabot alerts and
  secret scanning with push protection.
- After the first version: make the `caudal` and `caudal-addon` packages public (GHCR creates them private), and try
  `docker pull`, the signature check and the add-on installation without a session.

### If the GitHub user or repository changes

The owner (`searotor`) and the name (`caudal`) of the repository appear in these places, which must
change together. `tests/packaging/test_repository_owner.py` fails if they disagree:

- Repository: `repository.yaml` (`url`), `addon/config.yaml` (`url`), `docker/Dockerfile`
  (`org.opencontainers.image.source`) and `docs/KICKOFF.md`.
- Images: `addon/config.yaml` (`image`, `ghcr.io/<owner>/caudal-addon`),
  `docker/compose.example.yaml` (`ghcr.io/<owner>/caudal`) and the examples on this page.
- «Source code and licences» link of the menu: `SOURCE_URL` in `app/api/config.py`.
- Catalog: `CATALOG_SOURCE` in `app/community/fetch.py` and `tests/community/test_fetch.py`.
- Reviewers: `.github/CODEOWNERS`.
- Signature checks: `--certificate-identity-regexp` and `--owner` on this page.

To find them all: `git grep -n searotor`. The mentions in `docs/DECISIONS.md` and
`docs/THREAT_MODEL.md` are historical and can stay.
