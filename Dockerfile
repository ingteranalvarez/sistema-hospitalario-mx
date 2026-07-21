FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_APP=run.py \
    HMS_AUTO_INIT=0 \
    UPLOAD_FOLDER=/data/uploads \
    LOG_DIR=/data/logs \
    DATABASE_URL=sqlite:////data/hms_mx.db

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        curl \
        libffi-dev \
        libjpeg62-turbo-dev \
        libopenjp2-7-dev \
        libpango-1.0-0 \
        libpangoft2-1.0-0 \
        libharfbuzz-subset0 \
        libzbar0 \
        sqlite3 \
        tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN chmod +x docker/entrypoint.sh

VOLUME ["/data"]
EXPOSE 5000

ENTRYPOINT ["docker/entrypoint.sh"]
CMD ["gunicorn", "-k", "gevent", "-w", "1", "-b", "0.0.0.0:5000", "run:app"]
