# The LIMNA API as a container, run next to the buoy chain's InfluxDB.
# Built and started from ~/Desktop/Modbus/files/docker-compose.yml (service "api").

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY limna_api ./limna_api
COPY seed ./seed

# Not root inside the container. The farm's database lives in /data, a volume.
RUN useradd --system --uid 10001 limna && mkdir /data && chown limna /data
USER limna
ENV LIMNA_DB=/data/limna.db

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)"

CMD ["uvicorn", "limna_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
