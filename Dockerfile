# Atlas-RLM API image. Pin the base digest in production.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

# docker.io is the CLI used to launch sandbox containers. In Kubernetes, replace
# this with a remote sandbox runtime and remove the socket mount.
RUN apt-get update && apt-get install -y --no-install-recommends docker.io curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd -m -u 10001 atlas

WORKDIR /app
COPY requirements.txt pyproject.toml README.md LICENSE ./
RUN pip install --no-cache-dir -r requirements.txt
COPY atlas ./atlas
COPY eval ./eval
COPY study ./study
RUN pip install --no-cache-dir -e . --no-deps

RUN mkdir -p /app/data && chown -R atlas:atlas /app
USER atlas
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8080/health || exit 1
CMD ["uvicorn", "atlas.api.app:app", "--host", "0.0.0.0", "--port", "8080"]
