# Lightweight non-root container for OpsPilot AI Simulated Microservices
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN groupadd --gid 10002 simuser \
    && useradd --uid 10002 --gid simuser --shell /usr/sbin/nologin --create-home simuser

WORKDIR /app

RUN pip install --no-cache-dir fastapi uvicorn prometheus-client pydantic

COPY simulator ./simulator

RUN chown -R simuser:simuser /app

USER simuser

EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/health', timeout=3)"

CMD ["uvicorn", "simulator.services.microservice:app", "--host", "0.0.0.0", "--port", "8080"]
