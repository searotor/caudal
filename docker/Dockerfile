# Caudal image (SPEC 11, 12; THREAT_MODEL 4.8). Build context: the repository root.
#
#   docker build -f docker/Dockerfile --target standalone -t caudal:dev .   # default target
#   docker build -f docker/Dockerfile --target addon      -t caudal-addon:dev .
#
# Two final stages share everything but the user: `standalone` runs as UID 10001 from the start;
# `addon` starts as root only for the entry point to give /data to UID 10001; the restore of a
# backup, the backup hooks and the application all run through `drop.sh` as UID 10001 with no
# capabilities (decision D-04). Bases are pinned by digest;
# dependencies come from uv.lock (`--locked`, hashes verified).

ARG PYTHON_IMAGE=python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv
WORKDIR /src
# Dependencies first (cached while only the code changes).
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-dev --no-install-project
# Then the application, installed as a regular (non-editable) package.
COPY app ./app
RUN uv sync --locked --no-dev --no-editable

FROM ${PYTHON_IMAGE} AS runtime
LABEL org.opencontainers.image.title="Caudal" \
      org.opencontainers.image.description="Local tracking of household investments and savings" \
      org.opencontainers.image.licenses="AGPL-3.0-only" \
      org.opencontainers.image.source="https://github.com/searotor/caudal"
RUN groupadd --gid 10001 caudal \
    && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent \
        --shell /usr/sbin/nologin caudal \
    && mkdir /data \
    && chown 10001:10001 /data \
    && chmod 0700 /data
# No package manager in the final image (DECISIONS, F5-B10): the base ships pip, setuptools,
# wheel, apt and dpkg, and nothing at runtime needs them (the dependencies live in /opt/venv).
# The dpkg database stays, so image scanners still see the installed packages.
RUN python -m pip uninstall --yes pip setuptools wheel \
    && rm -f /usr/bin/apt /usr/bin/apt-* /usr/bin/dpkg /usr/bin/dpkg-*
COPY --from=build /opt/venv /opt/venv
COPY docker/entrypoint.sh docker/drop.sh docker/dbtool.py docker/healthcheck.py /opt/caudal/
# The community catalog of import profiles (data, read-only; app/imports/catalog.py looks here).
COPY profiles/community /opt/caudal/profiles/community
COPY LICENSE LICENSE-EXCEPTION.md THIRD_PARTY_NOTICES.md THIRD_PARTY_LICENSES.txt /opt/caudal/licenses/
# Modes set here, not taken from the build context: a local add-on copied to Home Assistant over
# Samba loses the execute bit, and runc then refuses the entry point ("permission denied").
RUN chmod 0555 /opt/caudal/entrypoint.sh /opt/caudal/drop.sh \
    && chmod 0444 /opt/caudal/dbtool.py /opt/caudal/healthcheck.py \
    && chmod -R a=rX /opt/caudal/profiles /opt/caudal/licenses
ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    CAUDAL_DATA_DIR=/data \
    CAUDAL_PORT=8099
WORKDIR /opt/caudal
VOLUME ["/data"]
EXPOSE 8099
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD ["python", "/opt/caudal/healthcheck.py"]
STOPSIGNAL SIGTERM
# The runtime stage is only the common base: both final stages below set USER (standalone:
# 10001; addon: root by decision D-04, and drop.sh switches to 10001 before any application code).
# nosemgrep: dockerfile.security.missing-user-entrypoint.missing-user-entrypoint
ENTRYPOINT ["/opt/caudal/entrypoint.sh"]
# nosemgrep: dockerfile.security.missing-user.missing-user
CMD ["python", "-m", "app"]

# Home Assistant add-on: root only until the entry point has dropped to UID 10001.
FROM runtime AS addon
# The Supervisor starts the add-on as root; entrypoint.sh only fixes ownership and drop.sh
# switches to UID 10001 before any application code (D-04, THREAT_MODEL F5-M2).
# hadolint ignore=DL3002
USER root

# Standalone Docker image (default target: the last stage).
FROM runtime AS standalone
USER 10001:10001
