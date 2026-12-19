FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    libgl1 libglib2.0-0 libgomp1 curl \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend /app/backend
COPY web/dist /app/web/dist

ENV ANPR_DATA_DIR=/data
ENV ANPR_STORAGE_DIR=/storage
ENV ANPR_LOGS_DIR=/logs
ENV ANPR_PORT=18472
ENV ANPR_WEB_DIST_DIR=/app/web/dist
ENV PADDLE_PDX_CACHE_HOME=/app/backend/models/.paddlex
ENV PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK=True
ENV FLAGS_use_mkldnn=0

VOLUME ["/data", "/storage", "/logs"]
EXPOSE 18472

WORKDIR /app/backend
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "18472"]
