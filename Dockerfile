FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /srv

# Installed before the code is copied, so changing code does not reinstall everything.
COPY requirements.lock.txt .
RUN pip install --no-cache-dir -r requirements.lock.txt

COPY app ./app
COPY scripts ./scripts
COPY data/rules.yaml ./data/rules.yaml

# Do not run as root inside the container.
RUN useradd --create-home appuser && mkdir -p /srv/storage /srv/models && chown -R appuser /srv/storage /srv/models
USER appuser

CMD ["uvicorn", "app.api:app", "--host", "0.0.0.0", "--port", "8000"]
