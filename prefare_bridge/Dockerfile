# Playwright's official image ships Python, Playwright and a matching
# headless Chromium for both amd64 and arm64 (Raspberry Pi 4).
FROM mcr.microsoft.com/playwright/python:v1.49.1-noble

ENV PYTHONUNBUFFERED=1

# The image ships the browsers (in /ms-playwright) but not the Python package
# for the system python3, so install it here, pinned to the image's version.
RUN python3 -m pip install --no-cache-dir --break-system-packages \
      playwright==1.49.1 \
      paho-mqtt==2.1.0 \
      aiohttp==3.10.11

COPY app /app
WORKDIR /app

CMD ["python3", "/app/main.py"]
