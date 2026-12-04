# Base image pinned by digest (python:3.12-slim, Python 3.12.15).
FROM python:3.12-slim@sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1 AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    PYTHONTZPATH= \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Every package is version- and hash-pinned. Our own code is not pip-installed
# (it is found through PYTHONPATH), so no unpinned build backend is downloaded.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

FROM base AS test
COPY requirements-dev.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements-dev.lock
COPY . .
CMD ["python", "-m", "pytest", "-p", "no:cacheprovider"]

FROM base AS runtime
COPY src ./src
COPY policies ./policies
RUN useradd --system --no-create-home auditor
USER auditor
ENTRYPOINT ["python", "-m", "voiceaudit"]
