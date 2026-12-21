FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080

WORKDIR /app

# Create non-root runtime user for least-privilege container execution
RUN useradd --create-home --shell /bin/bash advisor

COPY pyproject.toml README.md ./
COPY sustainability_advisor ./sustainability_advisor

RUN pip install --upgrade pip && pip install .

RUN mkdir -p /app/data_runtime /app/reports_output && chown -R advisor:advisor /app
USER advisor

EXPOSE 8080

# Serves the ADK API & Web UI for Cloud Run
CMD ["sh", "-c", "adk api_server --host 0.0.0.0 --port ${PORT} ."]
