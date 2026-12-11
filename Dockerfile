FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app

RUN useradd --create-home --uid 10001 newsdesk
COPY pyproject.toml README.md ./
COPY newsdesk ./newsdesk
RUN pip install .
COPY config.yaml ./config.yaml

USER newsdesk
VOLUME ["/app/data"]
# Secrets come from the environment (docker compose env_file: .env), never the image.
ENTRYPOINT ["newsdesk"]
CMD ["run"]
