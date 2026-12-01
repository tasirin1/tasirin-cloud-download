FROM python:3.12-slim

# 7-Zip (biner `7z`) untuk ekstrak arsip .rar/.7z di File Manager;
# ffmpeg untuk menggabungkan video+audio terpisah dari yt-dlp jadi MP4.
RUN apt-get update \
    && apt-get install -y --no-install-recommends p7zip-full ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV PORT=8000
EXPOSE 8000

# Port diambil dari env PORT (Koyeb mengisinya otomatis).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
