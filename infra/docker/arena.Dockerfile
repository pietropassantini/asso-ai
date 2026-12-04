# Arena API, migrations, runner and admin CLI: one image, four commands.
# Build from the repository root:  docker build -f infra/docker/arena.Dockerfile -t asso-arena:local .
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# PostgreSQL 16 client tools (same major as the `db` service): the backup
# command reuses this image and pg_dump must not be older than the server.
# Debian bookworm ships 15, so the signed PGDG repository is used.
RUN apt-get update     && apt-get install -y --no-install-recommends ca-certificates curl gnupg     && install -d /usr/share/keyrings     && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc         | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg     && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] https://apt.postgresql.org/pub/repos/apt bookworm-pgdg main"         > /etc/apt/sources.list.d/pgdg.list     && apt-get update     && apt-get install -y --no-install-recommends postgresql-client-16     && apt-get purge -y --auto-remove curl gnupg     && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md LICENSE alembic.ini ./
COPY src ./src
COPY alembic ./alembic
COPY infra ./infra
# Exact pins from pyproject.toml; `runtime` provides NumPy/ONNX for strict validation.
RUN python -m pip install -e ".[arena,runtime]"

RUN groupadd --gid 10001 asso \
    && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin asso \
    && mkdir -p /var/lib/asso/arena /var/backups/asso \
    && chown -R asso:asso /var/lib/asso /var/backups/asso
USER asso

ENV ARENA_HOST=0.0.0.0 \
    ARENA_PORT=8080 \
    ARENA_STORAGE_DIR=/var/lib/asso/arena
EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=4s --start-period=20s --retries=4 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3).status == 200 else 1)"]

CMD ["python", "-m", "asso.arena.server"]
