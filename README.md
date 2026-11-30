# Tasirin Cloud Download

Download manager web yang jalan di **Koyeb**: tempel URL, server mengunduh
file itu secara *streaming*, lalu mengunggahnya ke **Google Drive** pemilik
lewat Drive API (resumable upload per potongan). File besar tidak ditampung
di disk maupun memori server — yang dibuffer hanya satu potongan (±4 MB).

UI Bahasa Indonesia, tema terang biru-putih. Dibangun dengan Python +
FastAPI.

## Fitur

- Gerbang sandi sederhana untuk membuka halaman (cookie sesi).
- Antrean unduhan, dikerjakan worker latar maks 2 job paralel.
- Progres per job: ukuran total (bila diketahui), byte terunduh/terunggah,
  persen, kecepatan, dan status (`antre` / `jalan` / `selesai` / `gagal`
  beserta pesan error yang jujur).
- Unggah ke Drive dengan resumable upload (potongan kelipatan 256 KB);
  access token yang kedaluwarsa di tengah unggahan disegarkan otomatis.
- Alur "Hubungkan Google Drive" dari halaman utama — refresh token
  ditampilkan satu kali untuk disalin ke environment Koyeb, tidak pernah
  disimpan di server/disk.
- Folder tujuan dipilih dari **dropdown** di formulir — daftar semua
  folder pemilik dibaca dari Drive API (di-cache ±5 menit), bukan
  mengetik ID. Env `DRIVE_FOLDER_ID` hanya menjadi pilihan awal.
- Nama file **terdeteksi otomatis**: dari header `Content-Disposition`
  server sumber, atau dari nama di URL; kolom nama file manual tetap
  menang bila diisi.

## Environment variable

| Nama | Wajib | Isi |
| --- | --- | --- |
| `APP_PASSWORD` | Sangat dianjurkan | Sandi untuk membuka halaman. Bila kosong, aplikasi **terbuka** dan UI menampilkan peringatan. |
| `PUBLIC_BASE_URL` | Untuk menghubungkan Drive | Alamat publik aplikasi, mis. `https://nama-app.koyeb.app` (tanpa garis miring di akhir). |
| `GOOGLE_CLIENT_ID` | Ya | Client ID dari OAuth client Google Cloud (tipe Web application). |
| `GOOGLE_CLIENT_SECRET` | Ya | Client secret pasangannya. |
| `GOOGLE_REFRESH_TOKEN` | Ya | Diperoleh dari tombol "Hubungkan Google Drive" di halaman utama (lihat langkah di bawah). |
| `DRIVE_FOLDER_ID` | Tidak | ID folder Drive yang menjadi **pilihan awal** dropdown folder tujuan. Kosong = Root My Drive. Sesudah aplikasi jalan, folder bisa diganti per unduhan langsung dari dropdown di halaman. |
| `PORT` | Tidak | Port server; Koyeb mengisinya otomatis (bawaan 8000). |

Tidak ada satu pun kredensial yang ditulis di repo — semuanya lewat
environment variable di Koyeb.

## Cara deploy ke Koyeb

1. Masuk ke [Koyeb](https://app.koyeb.com) → **Create App** → pilih
   **GitHub** → repo `tasirin-cloud-download` (deploy dari Dockerfile).
2. Di langkah environment, isi variabel sesuai tabel di atas
   (`GOOGLE_REFRESH_TOKEN` boleh menyusul sesudah langkah menghubungkan
   Drive di bawah).
3. Pastikan port terdeteksi dari Dockerfile (8000 / env `PORT`) dan health
   check mengarah ke `/healthz`.
4. Deploy. Sesudah aplikasi hidup, catat alamat publiknya
   (`https://<nama-app>.koyeb.app`) dan isi ke `PUBLIC_BASE_URL`, lalu
   restart/redeploy sekali.

## Membuat OAuth client di Google Cloud

1. Buka [Google Cloud Console](https://console.cloud.google.com) → buat
   project baru (atau pakai yang sudah ada).
2. **APIs & Services → Library** → cari **Google Drive API** → **Enable**.
3. **APIs & Services → OAuth consent screen** → tipe **External** → isi
   nama aplikasi + email → simpan. Tambahkan alamat email pemilik sebagai
   **Test user** (selama status masih "Testing" hanya test user yang bisa
   menghubungkan).
4. **APIs & Services → Credentials → Create Credentials → OAuth client ID**
   → tipe **Web application**.
5. Di **Authorized redirect URIs**, tambahkan persis:
   `https://<nama-app>.koyeb.app/auth/callback`
   (samakan dengan `PUBLIC_BASE_URL` + `/auth/callback`).
6. Simpan **Client ID** dan **Client secret** yang muncul → isi ke env
   `GOOGLE_CLIENT_ID` dan `GOOGLE_CLIENT_SECRET` di Koyeb → restart.

## Menghubungkan Google Drive

1. Buka halaman utama aplikasi → kotak kuning "Google Drive belum
   terhubung" → klik **Hubungkan Google Drive**.
2. Login dengan akun Google pemilik dan setujui akses (scope
   `https://www.googleapis.com/auth/drive` — akses penuh ke Drive
   pemilik; scope seluas ini diperlukan supaya dropdown folder tujuan
   bisa membaca SEMUA folder pemilik, bukan cuma file/folder buatan
   aplikasi seperti pada scope `drive.file` di versi 0.1.0).
3. Halaman callback menampilkan **refresh token satu kali**. Salin token
   itu ke env `GOOGLE_REFRESH_TOKEN` di Koyeb.
4. Restart aplikasi di Koyeb. Kotak status berubah menjadi
   "✅ Google Drive terhubung" dan unduhan bisa jalan.

> **Sesudah update ke v0.2.0:** karena scope berubah, refresh token lama
> tidak lagi cukup. Klik **Hubungkan Google Drive** SATU kali lagi,
> setujui akses, lalu tempel refresh token BARU yang muncul ke env
> `GOOGLE_REFRESH_TOKEN` di Koyeb dan restart.

## Catatan jujur (batasan v1)

- Daftar job hanya disimpan di **memori proses**: restart Koyeb
  mengosongkan daftar (file yang sudah masuk Drive tidak ikut hilang).
- Tidak ada fitur lanjutkan unduhan yang gagal — job gagal harus ditambah
  ulang.
- Kecepatan dibatasi kemampuan instance Koyeb dan jaringan sumber file.

## Menjalankan lokal

```bash
pip install -r requirements.txt
APP_PASSWORD=uji uvicorn app.main:app --port 8000
```

Buka `http://localhost:8000`, masuk dengan sandi `uji`.

## Lisensi

Open source — silakan dipakai dan diubah.
