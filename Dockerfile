# syntax=docker/dockerfile:1.7
# One codebase, three build targets:
#   app     -> roles bot / web / all   (Python, FFmpeg, Opus, Deno for yt-dlp)
#   worker  -> role worker             (adds Essentia + TensorFlow + Chromaprint, phase 5)
#   test    -> lint and test tooling   (`make test`, `make lint`)
#
#   docker build --target app    -t ghcr.io/jccode288/klara:<tag> .
#   docker build --target worker -t ghcr.io/jccode288/klara:<tag>-worker .

ARG PYTHON_IMAGE=python:3.13-slim
# yt-dlp needs an external JavaScript runtime for YouTube since 2025.11.12; Deno is the default.
ARG DENO_IMAGE=denoland/deno:bin

FROM ${DENO_IMAGE} AS deno

# ---------------------------------------------------------------- shared base
FROM ${PYTHON_IMAGE} AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg libopus0 tini ca-certificates \
 && rm -rf /var/lib/apt/lists/*

COPY --from=deno /deno /usr/local/bin/deno

# Non-root user; these dirs seed the ownership of the named volumes mounted on them.
RUN useradd --system --uid 10001 --create-home klara \
 && mkdir -p /var/lib/klara/outbox /var/lib/klara/models \
 && chown -R klara:klara /var/lib/klara

WORKDIR /app
COPY requirements/base.txt requirements/base.txt
RUN pip install -r requirements/base.txt

# ---------------------------------------------------------------- bot / web
FROM base AS app
COPY alembic.ini ./alembic.ini
COPY klara ./klara
USER klara
ENTRYPOINT ["tini", "--", "python", "-m", "klara"]
CMD ["--role", "all"]

# ---------------------------------------------------------------- worker
FROM base AS worker
RUN apt-get update \
 && apt-get install -y --no-install-recommends libchromaprint-tools \
 && rm -rf /var/lib/apt/lists/*
COPY requirements/worker.txt requirements/worker.txt
RUN pip install -r requirements/worker.txt
COPY alembic.ini ./alembic.ini
COPY klara ./klara
USER klara
ENTRYPOINT ["tini", "--", "python", "-m", "klara"]
CMD ["--role", "worker"]

# ---------------------------------------------------------------- tests / lint
FROM base AS test
COPY requirements/dev.txt requirements/dev.txt
RUN pip install -r requirements/dev.txt
COPY pyproject.toml alembic.ini ./
COPY klara ./klara
COPY tests ./tests
ENV PYTHONPATH=/app
ENTRYPOINT []
CMD ["pytest"]
