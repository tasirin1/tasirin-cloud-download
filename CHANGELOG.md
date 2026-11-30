# Changelog

Semua perubahan penting proyek ini dicatat di berkas ini.

## [0.1.0] - 2026-11-30

### Ditambahkan

- Aplikasi awal: download manager web (FastAPI) untuk di-deploy ke Koyeb.
- Gerbang sandi sederhana (`APP_PASSWORD`) dengan cookie sesi; peringatan
  tampil di UI bila sandi belum diisi.
- Tambah unduhan dari URL: unduh streaming (httpx) lalu pipa langsung ke
  Google Drive lewat resumable upload per potongan 4 MB (kelipatan 256 KB) —
  file besar tidak ditampung di disk/memori server.
- Worker latar: maks 2 job paralel, progres per job (ukuran total, byte
  terunduh/terunggah, persen, kecepatan, status, pesan error).
- Alur "Hubungkan Google Drive": OAuth2 consent (scope `drive.file`),
  callback menukar code dan menampilkan refresh token satu kali untuk
  disalin manual ke environment Koyeb.
- Folder tujuan opsional lewat `DRIVE_FOLDER_ID`; endpoint `/healthz`.
- Dockerfile (python:3.12-slim, uvicorn, port dari env `PORT`).
