# Changelog

Semua perubahan penting proyek ini dicatat di berkas ini.

## [0.2.0] - 2026-11-30

### Ditambahkan

- Pilihan folder tujuan berupa **dropdown** di formulir unduhan: opsi
  "Root My Drive" plus semua folder pemilik yang dibaca dari Drive API
  (`files.list`, di-cache ±5 menit di memori proses). Tidak perlu lagi
  mengetik ID folder. `DRIVE_FOLDER_ID` kini hanya menjadi pilihan awal
  dropdown; tiap job menyimpan folder tujuannya (id + nama) dan nama
  folder ditampilkan di daftar unduhan.
- **Auto-deteksi nama file**: nama diambil dari header
  `Content-Disposition` (termasuk bentuk `filename*=UTF-8''...`) bila
  ada, selain itu dari nama di URL, dengan fallback
  `unduhan-<tanggal-jam>`. Nama manual dari pengguna tetap menang.
  Nama hasil deteksi tampil di daftar job begitu diketahui (sebelumnya
  tampil nama sementara dari URL). Nama disanitasi: pemisah path dan
  karakter kontrol dibuang, panjang dibatasi ±180 karakter tanpa
  memotong ekstensi bila bisa.

### Diubah

- Scope OAuth diperluas dari `drive.file` menjadi
  `https://www.googleapis.com/auth/drive` — diperlukan agar dropdown
  bisa membaca semua folder pemilik. **Pemilik harus mengklik
  "Hubungkan Google Drive" satu kali lagi** dan menempel refresh token
  baru ke env Koyeb (lihat README).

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
