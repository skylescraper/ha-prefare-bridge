# Playwright's official image ships Python, Playwright and a matching
# headless Chromium for both amd64 and arm64 (Raspberry Pi 4).
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

ENV PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir --break-system-packages \
      paho-mqtt==2.1.0 \
      aiohttp==3.10.11

COPY app /app
WORKDIR /app

CMD ["python3", "/app/main.py"]
