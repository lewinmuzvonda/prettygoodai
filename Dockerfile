# Shared image for the Python services (control API + Twilio<->Realtime bridge).
# docker-compose sets a different command per service.
FROM python:3.11-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY run.py ./
COPY src ./src

EXPOSE 5050 8000

CMD ["python", "run.py", "serve"]
