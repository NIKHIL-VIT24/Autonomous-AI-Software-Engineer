FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install --upgrade pip && pip install -r backend/requirements.txt pytest

RUN useradd --create-home --shell /bin/bash devpilot
COPY --chown=devpilot:devpilot backend ./backend
COPY --chown=devpilot:devpilot pytest.ini ./pytest.ini

RUN mkdir -p /app/generated_projects /app/repair_backups /app/repair_previews \
    /app/documentation_backups /app/documentation_previews \
    /app/optimization_backups /app/optimization_previews \
    /app/orchestration_runs /app/backend/auth_data \
    && chown -R devpilot:devpilot /app

USER devpilot

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
