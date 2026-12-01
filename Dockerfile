# Base image dipin ke digest (issue #41) — tag 3.12-slim per 2026-12-01.
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

# 7-Zip (biner `7z`) untuk ekstrak arsip .rar/.7z di File Manager.
# ffmpeg (penggabung video+audio yt-dlp) TIDAK lagi dari apt: paket
# Debian-nya menarik ±347 paket dependensi — diganti biner statis
# dipin versi+sha256 lewat ambil-ffmpeg.py (issue #48).
RUN apt-get update \
    && apt-get install -y --no-install-recommends p7zip-full \
    && rm -rf /var/lib/apt/lists/*

COPY ambil-ffmpeg.py /tmp/ambil-ffmpeg.py
RUN python3 /tmp/ambil-ffmpeg.py && rm /tmp/ambil-ffmpeg.py

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Jalankan sebagai pengguna non-root (issue #24): aplikasi hanya
# menulis berkas sementara job ke /tmp, jadi tidak butuh root —
# satu celah RCE tidak lagi berarti kendali penuh atas kontainer.
RUN useradd --system --no-create-home appuser
USER appuser

ENV PORT=8000
EXPOSE 8000

# Port diambil dari env PORT (Koyeb mengisinya otomatis).
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
