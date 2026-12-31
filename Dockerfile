FROM python:3.12-slim-trixie
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
COPY requirements.txt constraints.txt ./
RUN pip install --no-cache-dir -r requirements.txt -c constraints.txt
COPY --chown=nobody:nogroup . .
RUN mkdir /data && chown nobody:nogroup /data
ENV BACKUP_DIR=/data \
    VEXRA_DOCS=/data/docs \
    BELAJAR_FILE=/data/belajar.json \
    VEXRA_DB=/data/vexra_v31_base.db
USER nobody
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/v31/healthz')"
# uvicorn membaca WEB_CONCURRENCY sebagai jumlah worker
ENV WEB_CONCURRENCY=4
CMD ["uvicorn", "vexra_app:app", "--host", "0.0.0.0", "--port", "8000"]

