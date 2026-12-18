FROM mcr.microsoft.com/playwright/python:v1.58.0-noble

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=America/Sao_Paulo \
    PORT=7860 \
    HEADLESS=true \
    HOME=/tmp

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY bot ./bot
COPY main.py .
COPY MANUAL_OPERACIONAL.md .

RUN mkdir -p /app/data && chmod -R 777 /app && (chmod -R a+rx /ms-playwright || true)

EXPOSE 7860

CMD ["python", "main.py"]
