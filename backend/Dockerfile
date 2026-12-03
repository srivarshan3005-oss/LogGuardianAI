FROM python:3.12-slim

WORKDIR /app

# libpq-dev is needed for psycopg2-binary's underlying PostgreSQL client
# library at import time. gcc is deliberately NOT installed: the pinned
# psycopg2-binary==2.9.12 in requirements.txt ships a prebuilt wheel, so no
# C extension is compiled at install time — a C compiler in the final
# production image would be pure attack-surface/image-size cost with no
# functional benefit.
RUN apt-get update && apt-get install -y --no-install-recommends libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini .
COPY scripts ./scripts

# Runs as an unprivileged user rather than root (the default for a bare
# `FROM python:...` image) — this process has no legitimate need for root,
# and running as root is the default *only* because nothing here opts out
# of it.
RUN useradd --system --create-home --shell /usr/sbin/nologin appuser \
    && mkdir -p /app/data/uploads \
    && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Liveness probe for orchestrators that support HEALTHCHECK natively
# (plain `docker run`, some non-Kubernetes schedulers); Kubernetes/Compose
# deployments should instead point their own livenessProbe/healthcheck at
# GET /api/health directly rather than relying on this. Uses /api/health
# (never /api/health/ready) — see that endpoint's own docstring: liveness
# must never depend on the database being reachable, or a degraded DB
# would get the whole process killed and restarted instead of just
# reporting not-ready.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/api/health || exit 1

# `exec` replaces the shell with Uvicorn so Uvicorn runs as PID 1: SIGTERM reaches
# the server directly and its lifespan cleanup can cancel/await local background
# tasks gracefully (a bare `sh -c` without exec would swallow the signal).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port 8000"]
