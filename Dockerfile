FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/* && useradd -m desk
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && mkdir /data && chown desk /data
COPY app.py storage.py whatsapp.py tms.py agent.py intent.py index.html ./
USER desk
ENV DATABASE=/data/desk.db
HEALTHCHECK --interval=30s --timeout=4s --start-period=10s CMD curl -fsS "http://127.0.0.1:${PORT:-8000}/healthz" || exit 1
CMD ["sh","-c","exec uvicorn app:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log --workers 1"]
