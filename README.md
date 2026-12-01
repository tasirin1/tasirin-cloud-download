# Tasirin Cloud Download

Download manager web yang jalan di **Koyeb**: tempel URL, server mengunduh
file itu secara *streaming*, lalu mengunggahnya ke **Google Drive** pemilik
lewat Drive API (resumable upload per potongan). File besar tidak ditampung
di disk maupun memori server — yang dibuffer hanya satu potongan (±4 MB).

UI Bahasa Indonesia dengan struktur tampilan yang meniru **remote web
Tasirin Download Manager** (topbar lengket, bilah tab bawah, kartu item
radius 16px, bottom sheet formulir, palet biru `#1565C0` di atas latar
`#F2F4F8`, lencana status semantik, tema gelap sebagai rupa bawaan),
**dioptimalkan untuk HP**
(mobile-first: target sentuh besar, teks formulir 16px, tanpa scroll
horizontal, tanpa framework CSS/JS eksternal). Dibangun dengan Python +
FastAPI.

## Fitur

- Gerbang sandi sederhana untuk membuka halaman (cookie sesi).
- Antrean unduhan, dikerjakan worker latar maks 2 job paralel.
- Progres per job: ukuran total (bila diketahui), byte terunduh/terunggah,
  persen, kecepatan, dan status (`antre` / `jalan` / `selesai` / `gagal`
  beserta pesan error yang jujur).
- Unggah ke Drive dengan resumable upload (potongan kelipatan 256 KB);
  access token yang kedaluwarsa di tengah unggahan disegarkan otomatis.
- **Mesin segmen** (port dari DownloadEngine Tasirin Download Manager):
  berkas ≥ 5 MB dari server yang mendukung Range dipecah jadi 4 segmen
  yang diunduh paralel dan bisa dilanjutkan dari byte terakhirnya bila
  koneksi putus, disimpan sementara di disk, lalu diunggah berurutan.
  Server tanpa Range, berkas kecil, atau ruang disk kurang → jalur
  streaming satu koneksi seperti biasa. Kartu job menandai unduhan
  yang memakai mesin ini. Mesin video (yt-dlp, ±1.750 situs termasuk
  YouTube/TikTok/Instagram/Facebook) dan penggabung alur adaptif
  (video+audio terpisah → satu MP4) menutupi peran SocialMediaExtractor
  dan AdaptiveMp4Muxer milik Download Manager.
- Alur "Hubungkan Google Drive" dari halaman utama — refresh token
  ditampilkan satu kali untuk disalin ke environment Koyeb, tidak pernah
  disimpan di server/disk.
- Folder tujuan dipilih dari **dropdown** di formulir — daftar semua
  folder pemilik dibaca dari Drive API (di-cache ±5 menit), bukan
  mengetik ID. Env `DRIVE_FOLDER_ID` hanya menjadi pilihan awal.
  Pilihan terakhir pengguna **terkunci lintas refresh**: disimpan di
  localStorage browser dan dipulihkan saat halaman dimuat (bila
  foldernya masih ada di daftar); localStorage kosong → pilihan awal
  dari server yang berlaku.
- Nama file **terdeteksi otomatis**: dari header `Content-Disposition`
  server sumber, atau dari nama di URL; kolom nama file manual tetap
  menang bila diisi.
- **Unduh video dari tautan halaman** (YouTube, TikTok, Instagram,
  Facebook, X/Twitter, Vimeo, Dailymotion, Twitch, Reddit, dan situs
  lain yang dikenali yt-dlp): tempel tautan videonya di formulir yang
  sama — server mengambil videonya (maks 1080p) lalu mengunggahnya ke
  Drive. Lihat bagian Unduh video di bawah.
- **File Manager** (halaman `/files`): jelajahi isi Google Drive,
  ekstrak arsip langsung di server, unduh, dan pindahkan berkas ke
  sampah — lihat bagian File Manager di bawah.
- **Galeri video** (halaman `/galeri`): semua berkas video di Drive
  (maks 200 terbaru, bisa disaring per folder) tampil sebagai petak
  galeri pola remote web; ketuk kartu untuk memutar di halaman.
  Pemutaran lewat endpoint streaming aplikasi sendiri
  (`/galeri/putar/<id>`) yang meneruskan header `Range` browser ke
  Drive dan mengembalikan jawaban parsial 206 — video bisa dilompati
  posisinya dan tidak pernah dimuat utuh ke memori/disk server.
  Format yang bisa diputar tergantung browser (MP4/WebM paling aman;
  MKV/AVI mungkin tidak bisa diputar — tetap bisa diunduh lewat
  File Manager). Kartu galeri tidak memakai gambar mini karena
  thumbnail Drive tidak bisa ditautkan langsung tanpa token.
- Tampilan responsif mobile-first yang disamakan dengan remote web
  Download Manager baris demi baris (v0.9.0): token warna terang +
  gelap dan nilai CSS komponen identik dengan acuan (terverifikasi
  skrip perbandingan selector), topbar lengket dengan merek + chip
  status Drive + menu titik-tiga berbackdrop di baris sendiri di
  bawah topbar, bilah tab bawah 3 tab (Unduh / File Manager /
  Galeri — Keluar pindah ke menu titik-tiga sejak v0.11.0), strip
  kategori yang kini
  **penyaring beneran** (ketuk Aktif/Selesai/Gagal untuk menyaring
  daftar tugas; ketuk sekali lagi untuk kembali ke semua), daftar
  tugas pola kartu item beraksen status dengan ikon berkas SVG acuan,
  lencana ekstensi, dan bilah progres, formulir tambah unduhan sebagai
  bottom sheet pola acuan (kolom URL melebar, nama file di "Opsi
  lanjutan") yang dibuka tombol melayang, File Manager pola breadcrumb
  lengket + baris berkas berikon SVG garis acuan dengan satu tombol
  titik-tiga per baris yang membuka sheet aksi (Unduh / Ekstrak /
  Pindahkan ke sampah), dan galeri video pola acuan. Beda yang sengaja
  dipertahankan: baris topbar tidak membungkus (perbaikan titik-tiga
  v0.8.1), tombol melayang tetap tampil di layar lebar, dan komponen
  yang di acuan berupa tombol/div dirender sebagai tautan di sini
  sehingga perlu `text-decoration: none` tambahan agar tampilannya
  sama persis.
- **Tema mengikuti mekanisme remote web**: atribut `data-theme` di
  `<html>`, diatur tombol **Tema** (Otomatis / Terang / Gelap) di menu
  titik-tiga, tersimpan di localStorage. Rupa bawaan adalah
  **gelap** (seperti tampilan remote web acuan yang dipakai pemilik);
  terang hanya tampil bila dipilih (atau mode Otomatis + sistem
  terang).

## Environment variable

| Nama | Wajib | Isi |
| --- | --- | --- |
| `APP_PASSWORD` | Sangat dianjurkan | Sandi untuk membuka halaman. Bila kosong, aplikasi **terbuka** dan UI menampilkan peringatan. |
| `PUBLIC_BASE_URL` | Untuk menghubungkan Drive | Alamat publik aplikasi, mis. `https://nama-app.koyeb.app` (tanpa garis miring di akhir). |
| `GOOGLE_CLIENT_ID` | Ya | Client ID dari OAuth client Google Cloud (tipe Web application). |
| `GOOGLE_CLIENT_SECRET` | Ya | Client secret pasangannya. |
| `GOOGLE_REFRESH_TOKEN` | Ya | Diperoleh dari tombol "Hubungkan Google Drive" di halaman utama (lihat langkah di bawah). |
| `DRIVE_FOLDER_ID` | Tidak | ID folder Drive yang menjadi **pilihan awal** dropdown folder tujuan. Kosong = Root My Drive. Sesudah aplikasi jalan, folder bisa diganti per unduhan langsung dari dropdown di halaman. |
| `PENYIMPANAN_JSON` | Tidak | Akun penyimpanan tambahan (multi-drive): daftar JSON `[{"id","jenis":"gdrive","label","client_id","client_secret","refresh_token"}]`. Cara mudah: buka halaman **Penyimpanan** di aplikasi, hubungkan akun Google lain, lalu tempel entri JSON yang diberikan ke variabel ini. Akun dari `GOOGLE_*` di atas tetap tampil sebagai penyimpanan bawaan. |
| `ONEDRIVE_CLIENT_ID` | Untuk OneDrive | Client ID aplikasi Azure (lihat langkah OneDrive di bawah). |
| `ONEDRIVE_CLIENT_SECRET` | Untuk OneDrive | Client secret pasangannya. |
| `ONEDRIVE_REFRESH_TOKEN` | Tidak | Refresh token akun OneDrive bawaan (dari tombol hubungkan di halaman Penyimpanan tanpa label). |
| `DROPBOX_CLIENT_ID` | Untuk Dropbox | App key dari Dropbox App Console. |
| `DROPBOX_CLIENT_SECRET` | Untuk Dropbox | App secret pasangannya. |
| `DROPBOX_REFRESH_TOKEN` | Tidak | Refresh token akun Dropbox bawaan. |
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

## Unduh video (yt-dlp)

Meniru kemampuan ekstraktor media sosial **Tasirin Download Manager**
di sisi server memakai **yt-dlp** — padanan server dari
`SocialMediaExtractor` aplikasi Android itu (yang tidak bisa jalan di
server karena Kotlin/Android).

- **Deteksi otomatis**: URL yang dikenali extractor yt-dlp
  *non-generic* (±1.700 situs: YouTube, youtu.be, TikTok, Instagram,
  Facebook, X/Twitter, Vimeo, Dailymotion, Twitch, Reddit, dll.)
  menjadi **job video** (kartu tugas berpenanda "Video"); URL berkas
  langsung dan URL lain tetap menjadi job unduh biasa seperti
  sebelumnya.
- **Alur job video**: info video diambil dulu → judul video menjadi
  nama berkas otomatis (disanitasi; nama manual tetap menang, dan
  ekstensi hasil ditambahkan bila nama manual tanpa ekstensi) →
  video diunduh ke berkas sementara di server dengan format terbaik
  **maks 1080p** — video+audio yang terpisah digabung menjadi **MP4**
  memakai **ffmpeg** (bila sumbernya memang WebM/MKV, hasil diterima
  apa adanya dengan ekstensi yang benar) → berkas diunggah ke folder
  Drive pilihan pengguna lewat resumable upload yang sama. Progres
  kartu job mengikuti dua fase itu: persen unduh dari situs sumber,
  lalu persen unggah ke Drive sampai 100%.
- **Playlist**: hanya **satu video** yang diambil per job (tautan
  playlist murni → video pertamanya) — dicatat di ringkasan job.
- **Batas**: berkas sementara video maks **4 GB** (sama seperti
  ekstrak) dan **selalu dihapus** sesudah job selesai maupun gagal.
  Selama job video berjalan, video memang ditampung utuh di disk
  sementara server (beda dengan unduhan berkas biasa yang streaming)
  — ruang disk Koyeb menjadi batas nyatanya.
- **Batas jujur — tidak semua video pasti bisa diambil.** Situs yang
  mewajibkan **login**, konten **dibatasi umur**, atau video privat
  akan gagal; sebagian situs (terutama **YouTube**) juga kerap
  **memblokir IP pusat data** seperti IP server Koyeb dan menuntut
  verifikasi "bukan bot"/cookies — dari hasil uji nyata saat fitur
  ini dibuat, video TikTok publik berhasil diambil infonya dari
  server uji, sedangkan YouTube menolak dengan pesan verifikasi bot
  dan Vimeo meminta login. Bila gagal, job berakhir **gagal rapi**
  dan **pesan kesalahan asli dari yt-dlp** (diringkas) tampil di
  kartu job — tidak ada pesan karangan. Tidak ada dukungan cookies/
  login situs di aplikasi ini.

## File Manager

Halaman **`/files`** (tautan "🗂️ File Manager" di kepala halaman)
menampilkan isi Google Drive pemilik:

- Mulai dari root My Drive; folder diklik untuk masuk, breadcrumb di
  atas untuk naik level. Tiap entri menampilkan ikon jenis (📁 folder,
  🗜️ arsip, 📄 berkas), nama, ukuran, dan tanggal diubah.
- **Unduh**: tautan unduh standar Google Drive.
- **Salin / Pindah**: dari sheet aksi per berkas (tombol ⋯ di baris)
  pilih "Salin…" atau "Pindah…", lalu pilih folder tujuan di sheet
  pilih folder (Root My Drive atau folder mana pun). Salin memakai
  Drive API `files.copy`; pindah memakai `addParents`/`removeParents`.
- **Folder baru**: menu titik-tiga di bawah bar breadcrumb →
  "Folder baru" — buat folder di dalam folder yang sedang dibuka.
- **Multi-seleksi (batch)**: menu titik-tiga di bawah bar breadcrumb
  → "Pilih banyak"
  menampilkan kotak centang di tiap baris; bilah batch di atas tabbar
  menunjukkan jumlah + total ukuran pilihan dan menyediakan Pilih
  semua, Pindah, Salin, dan Hapus (ke sampah, dengan konfirmasi).
- **Hapus**: memindahkan berkas/folder ke **sampah Drive** (bukan hapus
  permanen — masih bisa dipulihkan dari sampah), dengan konfirmasi
  di browser.
- **Ekstrak arsip**: untuk berkas `.zip`, `.tar`, `.tar.gz`, `.tgz`,
  `.rar`, `.7z`. Arsip diunduh ke berkas sementara server, lalu
  diekstrak **per berkas**: satu berkas hasil diekstrak → diunggah ke
  folder baru bernama `<nama-arsip>_extracted` di folder yang sama
  dengan arsipnya (subfolder mengikuti struktur di dalam arsip) →
  berkas sementaranya dihapus → lanjut berkas berikutnya. Berjalan
  sebagai job latar pada antrean yang sama (maks 2 paralel) dan
  tampil di daftar tugas halaman utama maupun File Manager. Berkas
  sementara selalu dihapus sesudah job selesai atau gagal.
- **Ekstrak bersarang (arsip di dalam arsip)**: bila hasil ekstrak
  sebuah arsip ternyata berisi arsip lain atau pecahan volume —
  pola umum rilis scene, mis. set multi-volume `game.rar` +
  `game.r00`, `game.r01`, … di dalam satu `.rar` besar — berkas
  arsip/pecahan itu **ditahan dulu di server (staging), tidak
  diunggah**, lalu volume pertama tiap set dibuka lagi sebagai
  lapis berikutnya menuju folder hasil yang sama, sampai ketemu
  isi aslinya (mis. `.iso`). Kedalaman maksimum **3 lapis**.
  Set yang **tidak lengkap** (volume pertama tidak ada) atau tidak
  bisa dibuka tidak dibuang: berkas-berkasnya diunggah **apa
  adanya** ke folder hasil dan alasannya ditulis di ringkasan
  hasil job, mis. "Arsip bersarang: dibuka 2 lapis — hasil akhir
  2 berkas (…)".

Batas dan keamanan ekstrak:

- Maks **500 berkas** per arsip dan total hasil ekstrak maks
  **4 GB** — dihitung untuk **hasil akhir lintas semua lapis**
  ekstrak bersarang; bila batas total tercapai di tengah, job berhenti rapi
  dan ringkasan hasil job melaporkan berapa berkas yang sudah
  terunggah dan entri yang dilewati.
- Total berkas arsip/pecahan yang ditahan di staging selama
  ekstrak bersarang juga dibatasi **4 GB**; kelebihannya diunggah
  apa adanya (dicatat di ringkasan job), tidak hilang.
- Entri berbahaya ditolak: path traversal (`../`), path absolut, dan
  symlink/tautan di dalam arsip tidak pernah diekstrak; ekstrak tidak
  pernah menulis di luar folder sementara khusus job itu.
- `.zip`/`.tar`/`.tar.gz`/`.tgz` diekstrak dengan pustaka standar
  Python (`zipfile`/`tarfile`); `.rar`/`.7z` diekstrak dengan biner
  **`7z`** dari paket `p7zip-full` yang dipasang di image Docker
  (lihat Dockerfile). Bila `7z` tidak tersedia di server, job
  `.rar`/`.7z` gagal rapi dengan pesan yang jelas.
- Arsip **terproteksi kata sandi tidak didukung** — job gagal dengan
  pesan jujur bahwa arsip berlapis kata sandi tidak bisa diekstrak.
- Format yang **tidak didukung**: `.tar.bz2`, `.tar.xz`, dan format
  arsip lain di luar daftar di atas (UI menampilkan keterangan
  "format arsip belum didukung").
- **Catatan disk jujur**: karena alurnya per berkas, puncak pemakaian
  disk sementara selama satu job ekstrak biasa = ukuran arsip itu
  sendiri + berkas hasil terbesar yang sedang diunggah (bukan seluruh
  hasil ekstrak). Pada ekstrak **bersarang**, puncak disk bertambah
  sebesar set arsip/pecahan yang sedang ditahan di staging (maks
  4 GB) — untuk kasus umum (satu set multi-volume di dalam arsip
  luar) kira-kira = ukuran arsip luar + ukuran set di dalamnya +
  berkas isi terbesar. Arsip yang sangat besar tetap bergantung
  pada ruang disk sementara yang disediakan Koyeb.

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


## Menghubungkan OneDrive

1. Buka [Azure Portal](https://portal.azure.com) → **App registrations** →
   **New registration**: nama bebas, tipe akun pilih **Personal Microsoft
   accounts only** (atau "any" bila perlu akun kantor juga), platform
   **Web**, Redirect URI isi
   `https://<alamat-aplikasi-kamu>/auth/callback-ms`.
2. Di halaman aplikasi, salin **Application (client) ID** ke env
   `ONEDRIVE_CLIENT_ID`.
3. **Certificates & secrets** → **New client secret** → salin nilainya ke
   env `ONEDRIVE_CLIENT_SECRET`.
4. **API permissions** → tambah **Microsoft Graph** → delegated:
   `Files.ReadWrite.All` dan `offline_access`.
5. Restart aplikasi, buka halaman **Penyimpanan**, isi nama akun di
   kartu OneDrive, setujui di Microsoft, lalu tempel entri JSON yang
   diberikan ke env `PENYIMPANAN_JSON` dan restart sekali lagi.


## Menghubungkan Dropbox

1. Buka [Dropbox App Console](https://www.dropbox.com/developers/apps) →
   **Create app**: pilih **Scoped access**, tipe **Full Dropbox**, nama bebas.
2. Tab **Settings**: salin **App key** ke env `DROPBOX_CLIENT_ID` dan
   **App secret** ke env `DROPBOX_CLIENT_SECRET`; di bagian OAuth 2,
   tambahkan Redirect URI `https://<alamat-aplikasi-kamu>/auth/callback-db`.
3. Tab **Permissions**: centang `files.metadata.read`,
   `files.content.read`, `files.content.write`, lalu **Submit**.
4. Restart aplikasi, buka halaman **Penyimpanan**, isi nama akun di
   kartu Dropbox, setujui, lalu tempel entri JSON yang diberikan ke env
   `PENYIMPANAN_JSON` dan restart sekali lagi.

Catatan Dropbox: berkas dialamatkan lewat jalur (path); tombol Unduh
langsung di File Manager tidak tampil untuk Dropbox (metadata API-nya
tidak menyediakan URL unduh), tetapi putar video lewat Galeri dan
semua operasi berkas tetap jalan.
