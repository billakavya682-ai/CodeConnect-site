FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PORT=5000
WORKDIR /app
# Compilers/runtimes so students can run C, Java and JavaScript as well as Python.
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev default-jdk-headless nodejs && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 appuser
COPY . .
RUN mkdir -p /data && chown -R appuser:appuser /app /data
USER appuser
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/healthz' % os.environ.get('PORT','5000'), timeout=3)" || exit 1
# One worker (SQLite + in-memory presence), many threads for WebSocket connections.
CMD ["sh", "-c", "gunicorn --worker-class gthread --workers 1 --threads 64 --timeout 60 --bind 0.0.0.0:${PORT:-5000} app:app"]
