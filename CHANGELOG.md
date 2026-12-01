# Changelog

Semua perubahan penting proyek ini dicatat di berkas ini.

## [0.16.2] - 2026-12-01

### Diperbaiki
- Job video yang sudah 100% terunduh masih gagal di langkah perapian ffmpeg: ffmpeg 7.0.2-statis SEGFAULT (exit 139, tanpa pesan galat) saat memproses keluaran HLS situs video ini — terbukti lokal dengan biner pin yang sama (sha terverifikasi): ffprobe ikut diam, dan pesan galat yang sampai ke kartu job cuma pecahan banner "libpostproc 58.1.100". Kini bila perapian gagal (pesan Postprocessing, galat ffprobe, atau JSON metadata kosong), job diulang otomatis dari format progresif langsung (`b[protocol=https]`, satu berkas https tanpa fragmen/perapian — terbukti unduh bersih 26 MB dalam 12 detik tanpa ffmpeg). Pesan galat perapian kini dikutip dari baris terakhir stderr ffmpeg, dan bila hanya ada banner, diganti pesan manusiawi "ffmpeg berhenti mendadak". ffprobe ikut dipasang di image (ambil-ffmpeg.py mengekstraknya dari tarball yang sama) supaya yt-dlp bisa memeriksa metadata hasil HLS. Uji regresi lokal 6 skenario lulus (termasuk 3 skenario v0.16.1).

## [0.16.1] - 2026-12-01

### Diperbaiki
- SEMUA job video mati bisu "Unduhan video gagal tanpa pesan kesalahan" sejak perbaikan issue #40 (v0.12.44): opsi yt-dlp `impersonate` diisi string "chrome", padahal yt-dlp 2026.11.23 (versi pin) memeriksa tipe target dengan assert di `YoutubeDL.__init__` — string melempar AssertionError tanpa pesan sebelum unduhan apa pun mulai, dan jalur ulang-tanpa-impersonasi tidak mengenali galat bisu itu. Kini opsi diisi objek `ImpersonateTarget.from_str("chrome")`, AssertionError dari percobaan ber-impersonasi diulang tanpa impersonasi, dan galat tanpa pesan kini menyebut nama kelas pengecualiannya di kartu job. Terbukti: ekstraksi XVideos (URL uji resmi extractor) berhasil dengan bentuk opsi baru di yt-dlp versi pin; uji regresi lokal 3 skenario lulus. Reel Instagram yang berhasil 2026-12-01 pagi adalah SEBELUM perbaikan #40 masuk — regresi murni dari perbaikan itu.

## [0.16.0] - 2026-12-01

### Ditambahkan
- Mesin segmen — port dari DownloadEngine + SegmentPlanner Tasirin Download Manager: berkas ≥ 5 MB dari server pendukung Range diunduh sebagai 4 segmen paralel (resume per segmen dari byte terakhir bila koneksi putus, maks 5 percobaan per segmen), disimpan sementara di disk, lalu diunggah berurutan lewat pipa unggah yang sama; server tanpa Range/berkas kecil/ruang disk kurang jatuh ke jalur streaming satu koneksi yang lama. Pipa unggah diekstrak jadi `_unggah_aliran` dipakai kedua jalur. Kartu job menandai "Mesin segmen: 4 koneksi paralel". Terverifikasi uji lokal: unduhan segmen byte-identik, putus-di-tengah dilanjutkan dari posisi sebenarnya, fallback streaming byte-identik.

## [0.15.0] - 2026-12-01

Multi-drive fase 3: Dropbox — modul dropbox (API v2, alamat path, unggah sesi tanpa syarat total, jelajah FM + galeri + salin/pindah/hapus), auth /auth/start-db + callback-db, env DROPBOX_* sebagai dropbox-utama, proksi penyedia kini tiga jenis

## [0.14.0] - 2026-12-01

Multi-drive fase 2: OneDrive (Microsoft Graph) — modul onedrive permukaan sama dengan drive (jelajah FM, unggah sesi Graph potongan 5 MiB, mode spool untuk total tak diketahui, galeri, salin folder didukung), proksi penyimpanan.klien memilih penyedia aktif, auth /auth/start-ms + callback-ms (entri JSON PENYIMPANAN_JSON), env ONEDRIVE_* sebagai onedrive-utama

## [0.13.0] - 2026-12-01

Multi-drive fase 1: banyak akun Google Drive — modul penyimpanan (PENYIMPANAN_JSON + akun bawaan env lama), pemilih penyimpanan di lembar tambah + File Manager + Galeri, halaman /penyimpanan, hubungkan akun Google lain lewat label (callback memberi entri JSON), konteks kredensial per akun di drive (contextvar + cache per akun), job menyimpan penyimpanan_id

## [0.12.51] - 2026-12-01

### Diperbaiki
- Image Docker jauh lebih ramping: ffmpeg tidak lagi dipasang dari apt (rantai ±347 paket dependensi di Debian) — diganti biner ffmpeg statis 77 MB yang dipin versi + sha256, cukup untuk menggabungkan video+audio yt-dlp (issue #48).

## [0.12.50] - 2026-12-01

### Diperbaiki
- Job video kini melewati penjaga SSRF yang sama seperti unduh biasa: URL awal yang menunjuk alamat internal/privat ditolak sebelum yt-dlp dipanggil (issue #46).

## [0.12.49] - 2026-12-01

### Diperbaiki
- Pesan galat ekstrak tidak lagi memuat path berkas sementara server: stderr 7z dan pesan arsip rusak disaring dari path absolut sebelum tampil di kartu job (issue #45).

## [0.12.48] - 2026-12-01

### Ditambahkan
- Ekstrak bersarang kini mengenali set pecahan penomoran mentah (.7z.001, .zip.001, .rar.001, ...): volume .001 dibuka sebagai lapis berikutnya seperti set multi-volume lain, bukan diunggah apa adanya. Parser daftar isi 7z juga membuang entri semu arsip gabungan pada listing Split (issue #44).

## [0.12.47] - 2026-12-01

### Diperbaiki
- Ringkasan job ekstrak kini merinci entri yang dilewati per alasan — entri zip terenkripsi disebut tersendiri sebagai 'terenkripsi kata sandi', tidak lagi terkubur di label generik 'batas jumlah berkas atau keamanan' (issue #43).

## [0.12.46] - 2026-12-01

### Diperbaiki
- README diselaraskan dengan aplikasi sekarang: tabbar 3 tab (Keluar sudah pindah ke menu titik-tiga), posisi menu titik-tiga File Manager di bawah bar breadcrumb, dan tema gelap sebagai rupa bawaan (issue #42).

## [0.12.45] - 2026-12-01

### Diperbaiki
- Build Docker kini reprodusibel: base image dipin ke digest dan semua dependensi Python dipin ke versi persis yang lolos uji (sebelumnya semua rentang >=) (issue #41).

## [0.12.44] - 2026-12-01

### Diperbaiki
- curl-cffi kini benar-benar dipakai: opsi impersonate yt-dlp dipasang (target chrome) untuk unduhan video, dengan pengulangan otomatis tanpa impersonasi bila targetnya ditolak — sebelumnya dependensinya terpasang tapi tidak pernah dipakai, bertentangan dengan klaim CHANGELOG (issue #40).

## [0.12.43] - 2026-12-01

### Diperbaiki
- Sesi unggah job unduh tidak lagi mendeklarasikan total dari Content-Length server asal yang bisa bohong — total sebenarnya kini diumumkan sekali di potongan terakhir dari byte aktual, jadi unggahan tidak gagal di garis akhir (issue #39).

## [0.12.42] - 2026-12-01

### Diperbaiki
- Duplikasi format ukuran disatukan: kini hanya ada satu implementasi (di jobs), versi main menjadi aliasnya; pola regex \Z yang redundan dengan fullmatch dibuang (issue #38).

## [0.12.41] - 2026-12-01

### Diperbaiki
- Daftar job tidak lagi tumbuh tanpa batas: job selesai/gagal kini dipangkas otomatis (maks 100 terbaru, paling lama 7 hari); job aktif tidak pernah dibuang (issue #37).

## [0.12.40] - 2026-12-01

### Diperbaiki
- Salin folder kini ditolak di muka dengan alasan jelas ('Google Drive tidak mendukung menyalin folder'), bukan terhitung gagal generik — sesuai dokumentasi resmi Drive API bahwa folder tidak bisa disalin (issue #36).

## [0.12.39] - 2026-12-01

### Diperbaiki
- Deteksi jenis video saat menambah job tidak lagi memblokir event loop: pencocokan ±1.750 extractor yt-dlp kini berjalan di thread terpisah (panggilan pertama yang memuat yt-dlp bisa ±1 detik) (issue #35).

## [0.12.38] - 2026-12-01

### Diperbaiki
- Fungsi JS kirimForm File Manager tidak lagi diduplikasi di dua skrip: kini satu definisi global yang dipakai bersama oleh sheet aksi baris dan mode batch (issue #34).

## [0.12.37] - 2026-12-01

### Diperbaiki
- /files/aksi kini memverifikasi folder tujuan benar-benar folder (pesan jelas bila bukan), menyaring ID ganda, dan menolak memindahkan folder ke dalam dirinya/keturunannya (issue #33).

## [0.12.36] - 2026-12-01

### Diperbaiki
- Route /tambah kini memvalidasi folder tujuan: ID tak berpola Drive atau yang tidak ada di daftar folder diturunkan ke root, bukan diteruskan ke job yang lalu gagal misterius saat unggah (issue #32).

## [0.12.35] - 2026-12-01

### Diperbaiki
- Endpoint putar Galeri kini memverifikasi mimeType berkas dari metadata Drive: hanya video yang boleh di-stream, berkas lain (termasuk HTML) ditolak 415 (issue #31).

## [0.12.34] - 2026-12-01

### Diperbaiki
- Breadcrumb File Manager tidak lagi memanggil API Drive serial per tingkat folder: metadata folder kini di-cache 5 menit, jadi membuka folder dalam sesudah kunjungan pertama nyaris tanpa panggilan API (issue #30).

## [0.12.33] - 2026-12-01

### Diperbaiki
- Ekstrak arsip yang sama tidak bisa lagi diantrekan dua kali selama masih antre/jalan — ketukan ganda atau kirim ulang formulir kini memakai job yang sudah ada, bukan membuat duplikat (issue #29).

## [0.12.32] - 2026-12-01

### Diperbaiki
- Kode sampah dibersihkan dari main.py: konstanta _SVG_TAB_KELUAR, aturan CSS mati (.err-actions, .item-retry, form.inline, .selesai), dan variabel --mm-* yang tak pernah dipakai (issue #28).

## [0.12.31] - 2026-12-01

### Ditambahkan
- Pertahanan CSRF lapis kedua: POST dengan header Origin yang host-nya tidak sama dengan host aplikasi kini ditolak 403 (SameSite=Lax tetap penjaga utama) (issue #27).

## [0.12.30] - 2026-12-01

### Ditambahkan
- Header keamanan di semua respons: CSP (frame-ancestors 'none'), X-Frame-Options DENY, X-Content-Type-Options nosniff, Referrer-Policy same-origin — anti-clickjacking dan rem lapis kedua untuk XSS (issue #26).

## [0.12.29] - 2026-12-01

### Diperbaiki
- Cookie sesi kini dipasang dengan atribut Secure, jadi tidak pernah terkirim lewat HTTP biasa (issue #25).

## [0.12.28] - 2026-12-01

### Diperbaiki
- Kontainer tidak lagi berjalan sebagai root: Dockerfile kini membuat pengguna sistem khusus dan menjalankan aplikasi sebagai pengguna itu. Aplikasi hanya menulis ke /tmp dan mengikat port 8000, jadi tidak ada fungsi yang berubah (issue #24).

## [0.12.27] - 2026-12-01

### Diperbaiki
- Nama entri arsip tidak lagi bisa menipu ekstrak 7z sebagai pola wildcard: terbukti dengan biner 7z asli bahwa entri bernama 'b*.txt' mengeluarkan gabungan isi beberapa berkas sekaligus. Kini ukuran hasil ekstrak tiap entri diverifikasi terhadap daftar isi — ketidakcocokan menggagalkan entri dengan pesan jelas, bukan mengunggah isi gabungan diam-diam (mode batch memang kebal karena tidak meneruskan nama sebagai pola) (issue #23, dugaan yang terbukti).

## [0.12.26] - 2026-12-01

### Diperbaiki
- Ekstrak .rar/.7z tidak lagi menjalankan satu proses 7z per entri untuk arsip kecil-sedang: arsip yang seluruh entrinya layak dan total terdeklarasinya ≤512 MB kini diekstrak SEKALI jalan (mode batch) — pada arsip solid cara lama berbiaya O(n²) karena tiap entri memaksa dekompresi ulang. Ukuran direktori hasil dipantau selama proses berjalan (melewati batas total → proses dibunuh), dan arsip besar/bercampur entri lewati tetap memakai jalur per entri yang aman seperti semula (issue #22).

## [0.12.25] - 2026-12-01

### Diperbaiki
- Job video kini punya tenggat waktu total 3 jam (diperiksa di kait progres yt-dlp): server yang menetes pelan tidak lagi bisa menahan satu slot pekerja tanpa batas — socket_timeout saja hanya membatasi jeda antar-paket, bukan umur total job (issue #21).

## [0.12.24] - 2026-12-01

### Diperbaiki
- Pengelompokan set multi-volume kini membedakan ekstensi akhir: set .part*.rar dan .part*.zip yang bernama sama tidak lagi tercampur jadi satu grup (dulu volume pertama salah satu set dibuka, lalu anggota set lain ikut terhapus tanpa pernah dibuka — isi set kedua hilang) (issue #20).

## [0.12.23] - 2026-12-01

### Diperbaiki
- Batas 4 GB job video kini berlaku untuk TOTAL semua berkas sementara satu job (aliran video + audio dihitung bersama lewat kait progres yang menjumlah isi folder job), bukan per berkas — pasangan aliran besar tidak lagi bisa mengisi disk server hampir dua kali batas (issue #19).

## [0.12.22] - 2026-12-01

### Diperbaiki
- Tenggat ekstrak satu entri 7z dibuat nyata: stdout kini dibaca lewat select + os.read sehingga batas waktu diperiksa di setiap irisan tunggu (versi sebelumnya membaca dengan read() yang bisa memblokir sampai EOF — tenggat untuk proses yang menggantung tanpa keluaran tidak pernah terpicu). Timeout wait() penutup juga dibungkus RuntimeError (pelengkapan issue #18).

## [0.12.21] - 2026-12-01

### Diperbaiki
- Timeout 7z kini menyeluruh: timeout saat membaca daftar isi dibungkus jadi RuntimeError bersih (dulu subprocess.TimeoutExpired lolos dari kontrak ekstrak), dan loop baca stdout saat mengekstrak satu entri kini punya batas waktu total — proses 7z yang menggantung tanpa keluaran tidak lagi bisa menahan job selamanya (issue #18).

## [0.12.20] - 2026-12-01

### Diperbaiki
- Arsip korup tidak lagi membunuh seluruh job ekstrak bersarang: galat pustaka standar (BadZipFile, TarError, EOFError, zlib/lzma/gzip) kini dibungkus jadi RuntimeError sesuai kontrak ekstrak, sehingga jalur 'arsip dalam tidak bisa dibuka → unggah apa adanya' bekerja sebagaimana dirancang (issue #17).

## [0.12.19] - 2026-12-01

### Diperbaiki
- Unggahan potongan kini tahan glitch sesaat: status 500/502/503/504 dan galat transport (timeout/putus) dicoba ulang sampai 3x dengan jeda membesar sebelum job dinyatakan gagal — satu gangguan detik tidak lagi membunuh unggahan berjam-jam (issue #16).

## [0.12.18] - 2026-12-01

### Diperbaiki
- Unggahan resumable kini membaca header Range pada jawaban 308 dan menyinkronkan ulang posisi ke byte yang benar-benar dikonfirmasi Drive (dulu header dibuang dan posisi diasumsikan maju penuh — potongan yang tersimpan sebagian membuat Content-Range berikutnya tidak cocok). Berlaku di unggah berkas lokal dan pipa unduhan; byte buffer hanya dibuang sesudah terkonfirmasi (issue #15).

## [0.12.17] - 2026-12-01

### Diperbaiki
- Job tidak lagi ditandai selesai padahal berkas belum final di Drive: bila potongan terakhir dijawab 308 (Drive belum menerima semua byte), unggahan kini menggagalkan job dengan pesan jujur — berlaku untuk unggah berkas lokal (ekstrak/video) dan pipa unduhan URL (issue #14).

## [0.12.16] - 2026-12-01

### Diperbaiki
- Arsip sumber ekstrak kini juga dibatasi 4 GB: ukuran dari metadata Drive diperiksa sebelum unduhan dimulai, dan byte yang benar-benar tertulis diperiksa lagi sesudahnya (metadata bisa tidak akurat) — disk server tidak lagi bisa dipenuhi arsip belasan GB (issue #13).

## [0.12.15] - 2026-12-01

### Diperbaiki
- Job unduh URL kini punya batas ukuran 4 GB (sama seperti ekstrak/video) dan tenggat waktu total 3 jam: berkas yang Content-Length-nya saja sudah kebesaran ditolak sebelum sesi unggah dibuka, aliran tanpa keterangan ukuran dihentikan saat melewati batas, dan server yang menetes tidak lagi bisa menahan slot pekerja selamanya (issue #12).

## [0.12.14] - 2026-12-01

### Diperbaiki
- Access token Google kini di-cache di memori selama sisa umurnya masih aman (dulu ditukar baru pada SETIAP panggilan API — satu muat File Manager = beberapa POST token), dan daftar video Galeri di-cache 60 detik (dulu diambil segar tiap muat). Cache video ikut dibatalkan saat isi Drive berubah lewat File Manager (issue #11).

## [0.12.13] - 2026-12-01

### Diperbaiki
- Batch File Manager dibatasi 100 item per kiriman dan diproses paralel (maks 5 serentak), bukan serial tanpa batas: request tidak lagi menggantung pada pilihan ratusan berkas, dan pesan hasil selalu sampai (kelebihan item dilaporkan agar diulangi) (issue #10).

## [0.12.12] - 2026-12-01

### Diperbaiki
- Saringan folder Galeri tidak lagi bisa tampil kosong palsu: penyaringan kini dilakukan di server Google Drive (klausa in parents pada kueri) sebelum batas 200 video diterapkan, bukan menyaring 200 video terbaru global sesudahnya (issue #9).

## [0.12.11] - 2026-12-01

### Diperbaiki
- Alur Hubungkan Drive diperketat: /auth/callback kini wajib login DAN membawa state OAuth acak sekali pakai (berlaku 10 menit) yang diterbitkan /auth/start — code dari luar sesi pemilik tidak lagi bisa ditukar, dan refresh token tidak lagi tampil ke pembawa code sembarangan (issue #8).

## [0.12.10] - 2026-12-01

### Diperbaiki
- Stylesheet ±41 KB tidak lagi menempel sebaris di setiap respons HTML: kini dilayani sebagai /aset/gaya.css berversi (?v=versi aplikasi) dengan cache immutable setahun — halaman login menyusut dari ±46 KB jadi ±5 KB dan muatan ulang berkala saat job berjalan hampir tidak lagi mengunduh CSS (issue #7).

## [0.12.9] - 2026-12-01

### Diperbaiki
- Tanggal berkas di File Manager & Galeri tidak lagi mundur 7 jam: format_tanggal kini mengonversi waktu UTC dari Drive ke Asia/Jakarta sebelum ditampilkan, sama seperti format waktu selesai job (issue #6).

## [0.12.8] - 2026-12-01

### Diperbaiki
- Login kini dibatasi: 5 kegagalan dari satu alamat IP dalam 10 menit mengunci percobaan login dari alamat itu selama 15 menit (jawaban 429), dan login berhasil mereset hitungan — sandi tunggal tidak lagi bisa ditebak paksa tanpa henti (issue #5).

## [0.12.7] - 2026-12-01

### Diperbaiki
- Token sesi tidak lagi HMAC deterministik dari sandi: kini token acak per login yang disimpan server beserta kedaluwarsanya, dan logout benar-benar mencabutnya. Cookie curian tidak lagi berlaku selamanya dan token tidak bisa dipakai menguji tebakan sandi secara luring (issue #4). Konsekuensi: restart/deploy server mengakhiri sesi — pemilik login ulang.

## [0.12.6] - 2026-12-01

### Diperbaiki
- Playlist murni kini benar-benar hanya mengunduh video pertama: opsi yt-dlp ditambah playlistend=1 (noplaylist saja tidak membatasi playlist murni — seluruh isi playlist sempat terunduh dulu). Terverifikasi uji A/B extractor lokal: tanpa batas 3 berkas terunduh, dengan playlistend=1 tepat 1 (issue #3).

## [0.12.5] - 2026-12-01

### Diperbaiki
- Celah SSRF job unduh ditutup: URL awal dan setiap lompatan redirect kini diperiksa — host yang menunjuk alamat privat/loopback/link-local (termasuk 169.254.169.254 metadata) ditolak, dan pengambilan isi tidak lagi mengikuti redirect buta (issue #2).

## [0.12.4] - 2026-12-01

### Diperbaiki
- Job ekstrak tidak lagi memakai satu access token untuk seluruh proses: token Google berumur ±1 jam, jadi setiap operasi Drive (buat folder, buka sesi unggah) kini mengambil token segar sendiri-sendiri — job ekstrak berjam-jam tidak lagi mati 401 di tengah (issue #1). Jalur video terverifikasi aman tanpa perubahan: tokennya memang diambil tepat sebelum dipakai.

## [0.12.3] - 2026-12-01

### Diperbaiki
- Tombol titik-tiga menu utama MATI sejak v0.12.1 (regresi pemindahan
  posisi): skrip pengikat kliknya tercetak di topbar, sebelum tombolnya
  ada di dokumen, jadi klik tidak pernah terikat. Skrip kini dicetak di
  ujung body sesudah markup menu — terbukti lewat simulasi klik memakai
  skrip asli dari HTML (menu membuka dan menutup).

## [0.12.2] - 2026-12-01

### Diubah
- File Manager: tombol titik-tiga menu dipindah lagi ke bawah — kini
  tepat di bawah bar breadcrumb folder (di atas hitungan item), sesuai
  permintaan owner dari tangkapan layarnya.

## [0.12.1] - 2026-12-01

### Diubah
- Posisi tombol titik-tiga menu utama dipindah dari topbar ke baris
  sendiri di bawahnya (tombol bulat 44px di kanan, pola acuan Download
  Manager): di Beranda tepat sesudah strip ringkasan, di File Manager
  dan Galeri di awal isi halaman. Topbar kini hanya merek + chip status
  Drive. Isi menu tidak berubah.

## [0.12.0] - 2026-12-01

### Ditambah

- **Operasi berkas File Manager lengkap** (permintaan pengguna:
  "nggak bisa copy move create folder delete nggak bisa multi
  seleksi?"), meniru remote web Download Manager:
  - **Salin** — `drive.salin_berkas` (POST `files/{id}/copy`).
  - **Pindah** — `drive.pindah_berkas` (PATCH `addParents`/
    `removeParents` dari parents lama di metadata berkas).
  - **Folder baru** — route POST `/files/folder-baru` memakai
    `drive.buat_folder` yang sudah ada; nama disanitasi (tolak
    kosong/>100 karakter/mengandung garis miring). Tombolnya di
    menu titik-tiga topbar halaman File Manager.
  - **Multi-seleksi (batch)** — mode "Pilih banyak" dari menu
    titik-tiga: kotak centang per baris + bilah batch pola
    `.fs-batch` acuan (hitungan + total ukuran, Pilih semua,
    Pindah, Salin, Hapus danger dengan `confirm()`).
  - **Satu endpoint aksi** POST `/files/aksi` (`aksi`=salin|pindah|
    hapus, `ids` satu/banyak dipisah koma, `tujuan`, `induk`)
    melayani sheet aksi per baris maupun batch; semua ID
    divalidasi `drive.id_valid`, kegagalan sebagian tidak
    menggagalkan sisanya.
  - Sheet aksi per baris kini berisi **Salin…** dan **Pindah…** yang
    membuka sheet pilih folder bersama (Root My Drive + semua
    folder, datar).

## [0.11.1] - 2026-12-01

### Diubah

- **Saringan folder Galeri pindah ke menu titik-tiga** (permintaan
  pengguna dari screenshot Galeri: pengaturan jangan menumpuk di
  halaman). Formulir pilih folder + tombol Tampilkan di badan halaman
  dihapus; kini ada bagian "Saring folder" di ujung menu titik-tiga
  khusus halaman Galeri. Teks keterangan di kaki Galeri (maks 200
  video, catatan format) ikut dihapus — pola yang sama dengan kaki
  File Manager di v0.9.1.

## [0.11.0] - 2026-12-01

### Ditambah

- **Menu titik-tiga topbar kini berisi pengaturan & aksi nyata**
  (permintaan pengguna: "titik tiga nggak guna kalo cuma jadi tempat
  ganti tema"). Isinya sekarang: Tema, **Tampilan ringkas** (pola
  Compact view acuan — kelas `compact` pada daftar job dan File
  Manager, tersimpan di localStorage), **Coba lagi yang gagal**
  (antrekan ulang semua job gagal, dengan hitungan), **Bersihkan yang
  selesai** (hapus job selesai dari daftar; berkas di Drive tidak
  ikut terhapus, dengan hitungan), dan **Keluar**.

### Diubah

- Tab **Keluar di tabbar bawah dihapus** — tabbar kini tiga tab
  (Unduh / File Manager / Galeri) seperti acuan; Keluar pindah ke
  menu titik-tiga.

## [0.10.2] - 2026-12-01

### Diubah

- **Tema bawaan kini GELAP** — screenshot acuan pengguna menunjukkan
  remote web Download Manager miliknya tampil gelap; bawaan terang
  sejak v0.8.0 membuat Cloud Download terasa "nggak sebagus" acuan.
  Pilihan Tema (Otomatis/Terang/Gelap) tidak berubah; yang berubah
  hanya keadaan tanpa pilihan tersimpan: kini Gelap.
- **Meta item selesai kini memuat tanggal selesai** pola acuan
  ("344.7 KB · 2026-11-29 12:04", Asia/Jakarta) — cap waktu selesai
  dicatat di job (`selesai_pada`) pada ketiga jalur (unduh, ekstrak,
  video).
- Tombol menu kartu job memakai ikon titik-tiga mendatar acuan
  (sebelumnya vertikal).

## [0.10.1] - 2026-12-01

### Diubah

- **Kartu job disamakan ke pola item acuan** (keluhan pengguna dari
  screenshot: tampilan belum sebagus remote web Download Manager).
  Tombol pil besar "Buka di Google Drive" di badan kartu dihapus —
  aksi itu kini tinggal di menu titik-tiga per kartu (`.item-menu-btn`
  acuan, kanan atas kartu). Baris URL panjang di kartu dihapus (acuan
  tidak menampilkannya). Meta item selesai kini ringkas pola acuan:
  lencana status + ukuran akhir saja (sebelumnya "terunduh X ·
  terunggah Y dari Y" yang bertele-tele).

## [0.10.0] - 2026-12-01

### Ditambahkan

- **Mesin unduh video (yt-dlp)** — padanan server dari ekstraktor
  media sosial Tasirin Download Manager. URL yang dikenali extractor
  yt-dlp non-generic (±1.700 situs: YouTube, TikTok, Instagram,
  Facebook, X/Twitter, Vimeo, Dailymotion, Twitch, Reddit, dll.)
  otomatis menjadi **job video**; URL berkas langsung tetap job
  unduh biasa. Video diambil maks **1080p**, video+audio terpisah
  digabung jadi **MP4** dengan **ffmpeg** (baru dipasang di image),
  nama berkas dari judul video (disanitasi), lalu diunggah ke folder
  Drive pilihan pengguna lewat resumable upload yang sama. Progres
  kartu job dua fase (unduh dari situs sumber → unggah ke Drive),
  kartu berpenanda lencana "Video", dan petunjuk dukungan tautan
  video ditambahkan di sheet tambah unduhan. Berkas sementara maks
  4 GB dan selalu dihapus sesudah job selesai/gagal. Playlist hanya
  diambil satu video (yang pertama). Dependensi baru: `yt-dlp` +
  `curl-cffi` (impersonasi peramban yang diminta sebagian situs).
- **Batas jujur**: video yang mewajibkan login, dibatasi umur, atau
  dari situs yang memblokir IP pusat data bisa gagal — job gagal
  rapi dan pesan kesalahan asli yt-dlp tampil di kartu job. Uji
  nyata saat rilis: info video TikTok publik berhasil diambil;
  YouTube menolak dari IP server uji ("Sign in to confirm you're
  not a bot") dan Vimeo meminta login — jadi YouTube dari server
  Koyeb **belum terbukti** bisa dan tidak dijanjikan.

## [0.9.1] - 2026-12-01

### Diubah

- **Teks keterangan di bawah daftar File Manager dihapus** (permintaan
  pengguna dari screenshot: paragraf penjelasan ekstrak arsip & hapus
  di kaki halaman /files tidak ditampilkan lagi).

## [0.9.0] - 2026-12-01

### Diubah

- **Tampilan disamakan menyeluruh dengan remote web Tasirin Download
  Manager, baris demi baris.** Stylesheet ditulis ulang dari acuan:
  token warna terang + gelap (termasuk token `--mm-*`) dan nilai CSS
  semua komponen bersama kini identik — terverifikasi skrip
  perbandingan selector (271 selector bersama, 0 beda selain yang
  dicatat sengaja di bawah).
- **Strip kategori jadi penyaring beneran** (sebelumnya tampil saja):
  ketuk Aktif / Selesai / Gagal menyaring daftar tugas lewat
  `?status=…`; sel terpilih berkeadaan aktif persis acuan dan
  mengetuknya sekali lagi kembali menampilkan semua. Strip kini
  dibungkus `#filtersSticky` lengket seperti acuan.
- **Ikon berkas memakai SVG acuan.** Petak ikon daftar tugas memakai
  `fileIcon()` acuan (ubin SVG berwarna video/gambar/audio/APK/PDF;
  arsip/dokumen memang emoji di acuan sendiri) dan ikon File Manager
  memakai `fsIconFor()` acuan (SVG garis per jenis + kelas tint
  majemuk). Emoji pada breadcrumb, opsi folder, dan meta tugas
  dibuang mengikuti acuan.
- **File Manager: satu tombol titik-tiga per baris** (pola
  `.fs-more-btn` acuan) membuka sheet aksi pola acuan berisi hanya
  aksi yang didukung server — Unduh, Ekstrak arsip (format
  didukung), Pindahkan ke sampah — menggantikan tombol-tombol emoji
  sebaris. Berkas video dapat tombol putar ke galeri.
- **Sheet tambah unduhan mengikuti acuan**: kolom URL menjadi
  textarea melebar tanpa label terlihat, nama file pindah ke bagian
  "Opsi lanjutan" yang bisa dilipat; menu titik-tiga topbar kini
  berbackdrop seperti acuan; bilah progres memakai markup `.fill`
  acuan (dengan status `downloading`); tab dan breadcrumb memakai
  tinggi persis acuan (40px/28px — tinggi nyata tetap nyaman diketuk
  karena isi ikon + label).
- Beda yang sengaja dipertahankan (dengan alasan): baris topbar
  `nowrap` + merek menyusut berelipsis (perbaikan titik-tiga jatuh ke
  kiri v0.8.1 — acuan membungkus); tombol melayang tetap tampil di
  layar lebar (di HP identik acuan); `text-decoration: none` tambahan
  pada komponen yang di aplikasi berupa tautan (di acuan tombol/div);
  menu titik-tiga per item tugas dilewati karena server tidak punya
  aksi per tugas (jeda/lanjut/batal tidak ada); pemutar galeri tetap
  kartu sederhana, bukan modal layar penuh acuan.

## [0.8.1] - 2026-12-01

### Diperbaiki

- **Tombol titik-tiga topbar kembali ke kanan.** Baris topbar memakai
  `flex-wrap: wrap`, jadi di layar HP sempit tombol titik-tiga (menu
  Tema) turun ke baris kedua di sisi kiri. Baris topbar sekarang tidak
  membungkus (`nowrap`); merek boleh menyusut (nama aplikasi terpotong
  rapi bila perlu), chip status dan tombol titik-tiga terkunci di
  kanan pada baris yang sama.

## [0.8.0] - 2026-12-01

### Diperbaiki

- **Pilihan folder tujuan kini terkunci sesudah refresh.** Keluhan
  pengguna: folder di formulir tambah unduhan diganti, halaman
  di-refresh, pilihan kembali ke "Root My Drive". Pilihan terakhir
  sekarang disimpan di localStorage browser (`tcd_folder`) tiap
  select diganti dan dipulihkan saat halaman dimuat — hanya bila
  foldernya masih ada di daftar opsi; localStorage kosong/gagal →
  pilihan awal dari server tetap berlaku seperti sebelumnya.

### Diubah

- **Tema disamakan ke mekanisme remote web acuan.** Blok tema gelap
  `@media (prefers-color-scheme)` (bawaan v0.5.0) dicabut: halaman
  tidak lagi tampil gelap sendiri mengikuti mode gelap HP. Tema kini
  persis pola acuan — atribut `data-theme` di `<html>` dengan token
  gelap yang sama, diatur tombol **Tema** (Otomatis / Terang /
  Gelap) di menu titik-tiga topbar, tersimpan di localStorage
  (`tcd_theme`), dengan skrip awal di `<head>` agar tidak kedip.
  Rupa bawaan = **terang** biru-putih seperti acuan. Seluruh token
  warna terang/gelap terverifikasi identik dengan acuan (selain
  token `--mm-*` pemutar media acuan yang tidak dipakai di sini).

### Ditambah

- **Galeri video** (tab baru di tabbar: Unduh / File Manager /
  Galeri / Keluar; ikon tab persis ikon Gallery acuan). Halaman
  `/galeri` memuat semua berkas video Drive (mimeType `video/*`,
  terbaru dulu, maks 200, bisa disaring per folder) sebagai petak
  `.gal-grid`/`.gal-cell`/`.gal-thumb` pola acuan: lencana ekstensi,
  tombol putar, nama, ukuran, tanggal. Ketuk kartu → pemutar
  `<video controls>` di halaman yang memutar lewat endpoint
  streaming sendiri `/galeri/putar/<id>`: server meneruskan header
  `Range` browser ke Drive (alt=media) dan mengembalikan 206 +
  `Content-Range` dari Drive, mengalir per potongan 256 KB tanpa
  menampung berkas di memori/disk. Semua route galeri di balik
  gerbang login yang sama; `file_id` divalidasi pola ID Drive.
  Jujur di UI: format yang bisa diputar tergantung browser
  (MP4/WebM aman; MKV/AVI mungkin tidak) dan kartu tidak memakai
  gambar mini (thumbnail Drive butuh token, tidak bisa ditautkan
  langsung).

## [0.7.0] - 2026-12-01

### Ditambah

- **Ekstrak bersarang (arsip di dalam arsip)** di File Manager.
  Sebelumnya, mengekstrak arsip yang isinya ternyata set arsip lain
  berhenti di lapis pertama: kasus nyata pengguna — `.rar` God of
  War PSP 1,1 GB — menghasilkan 76 berkas pecahan
  `psy-gwgs.rar` + `.r00`–`.r74` + `.sfv`, bukan `.iso` yang
  dicari. Sekarang job ekstrak bekerja lapis demi lapis (maks
  **3 lapis**): entri hasil ekstrak yang merupakan arsip atau
  pecahan volume (ekstensi arsip yang didukung, pecahan RAR lama
  `.r00`–`.r99`, pecahan ZIP `.z01`–`.z99`, pola
  `.part<angka>.rar/.zip/.7z`) **ditahan di staging lokal**,
  dikelompokkan menjadi set berdasarkan nama dasar, lalu volume
  pertamanya (`.rar` di samping `.rNN`, `.part1.*`, atau arsip
  tunggal) dibuka lagi sebagai lapis berikutnya menuju folder
  hasil Drive yang sama. Berkas bukan arsip (mis. `.iso`, `.sfv`)
  tetap langsung diunggah per berkas seperti sebelumnya.
- Set yang **tidak lengkap** (volume pertama tidak ada) atau
  gagal dibuka: berkas staging-nya **diunggah apa adanya** ke
  folder hasil — tidak ada data yang hilang — dan alasannya
  dicatat di ringkasan hasil job. Ringkasan job kini juga
  menyebut bila arsip bersarang terdeteksi, mis. "Arsip
  bersarang: dibuka 2 lapis — hasil akhir 2 berkas (…)".
- Batas ditegakkan **lintas lapis**: hasil akhir tetap maks
  500 berkas & 4 GB (anggaran sisa diteruskan ke tiap lapis),
  dan total staging yang ditahan di disk dibatasi 4 GB —
  kelebihannya diunggah apa adanya dan dicatat. Perilaku job
  unduh biasa dan tampilan tidak berubah.

## [0.6.0] - 2026-12-01

### Diubah

- **Struktur tampilan kini meniru remote web Tasirin Download Manager
  secara harfiah** (bukan hanya palet warna seperti 0.5.0): topbar
  lengket `.topbar`/`.brand` dengan chip status Drive (`.srv-chip`/
  `.ro-chip`) di kanan; navigasi pill di topbar diganti **bilah tab
  bawah `.tabbar`/`.tab`** (Unduh / File Manager / Keluar) dengan
  lingkaran ikon `.tab-ico` untuk tab aktif; halaman Unduh dibuka
  **strip ringkasan `.cat-strip`** (Aktif / Selesai / Gagal) lalu daftar
  tugas sebagai `ul.list > li.item > .swipe-content` — petak ikon 36px,
  nama dua baris dengan lencana jenis berkas `.f-type`, `.item-sub`
  berisi `.meta` + lencana `.badge` dan bilah progres 3px `.bar`/`.fill`
  dengan persen di kanan, aksen kiri kartu berwarna mengikuti status;
  formulir tambah unduhan pindah ke **bottom sheet `.sheet`/`.add-sheet`**
  (baris judul `.add-title-row` + tombol tutup `.sheet-close`, baris
  tombol `.form-row` berisi `.btn-main` + `.btn-ghost`) yang dibuka
  **tombol melayang `.fab`**; File Manager memakai breadcrumb lengket
  `.fs-sticky`/`.fs-path`/`.fs-crumb`, hitungan `.page-head`/`.count`,
  dan baris `.fs-row` dengan petak `.fs-ico` ber-tint per jenis serta
  tombol aksi bulat 44px `.fs-more-btn` di kanan; keadaan kosong memakai
  pola `.empty` berikon; gaya scrollbar mengikuti acuan. Murni perubahan
  struktur markup + CSS — route, nama field formulir, dan seluruh
  perilaku aplikasi tidak berubah.

## [0.5.0] - 2026-12-01

### Diubah

- **Tampilan ditulis ulang mengikuti remote web Tasirin Download
  Manager** — bahasa visual yang sama persis: palet token (`--primary`
  `#1565C0`, latar `#F2F4F8`, kartu putih, teks `#1B1F27`), topbar
  lengket dengan petak merek gradasi + navigasi pill, kartu radius
  16px dengan bayangan lembut dua lapis, kolom formulir berbingkai
  `#7588A6` dengan cincin fokus oranye `#E65100`, lencana status
  semantik (hijau/biru/amber/merah ber-tint), kartu job beraksen kiri
  berwarna mengikuti status, bilah progres gradasi biru dengan persen
  di kanan, breadcrumb pill dan petak ikon berkas ber-tint di File
  Manager, serta favicon + `theme-color` yang sama. Tema gelap token
  acuan yang sama ikut diterapkan mengikuti `prefers-color-scheme`
  perangkat. Murni perubahan kulit — route, nama field formulir, dan
  seluruh perilaku aplikasi tidak berubah.

## [0.4.0] - 2026-12-01

### Ditambahkan

- **Ekstrak `.rar` dan `.7z`** di File Manager lewat biner `7z` dari
  paket `p7zip-full` yang kini dipasang di image Docker. Daftar isi
  dibaca lewat `7z l -slt`; entri path traversal/absolut dan symlink
  ditolak sama seperti jalur pustaka standar. Arsip terproteksi kata
  sandi gagal dengan pesan jujur (fitur kata sandi tidak didukung),
  dan bila `7z` tidak tersedia di server job gagal rapi dengan pesan
  yang jelas — bukan traceback.

### Diubah

- **Ekstrak kini per berkas dan hemat disk** (semua format): satu
  berkas hasil diekstrak ke folder sementara → diunggah ke Drive →
  berkas sementaranya dihapus → lanjut berkas berikutnya. Disk
  sementara tidak lagi menampung seluruh hasil ekstrak sekaligus;
  puncaknya = ukuran arsip + berkas hasil terbesar yang sedang
  diunggah.
- Batas total hasil ekstrak naik dari 500 MB menjadi **4 GB** per
  arsip (batas jumlah tetap 500 berkas). Bila batas tercapai di
  tengah, job berhenti rapi dan ringkasannya melaporkan hasilnya.

## [0.3.0] - 2026-12-01

### Ditambahkan

- **File Manager** (halaman `/files`): jelajahi isi Google Drive
  pemilik dari root atau folder mana pun — folder bisa diklik masuk
  dengan breadcrumb untuk naik level; tiap entri berikon jenis
  (📁/🗜️/📄) plus nama, ukuran, dan tanggal diubah.
- **Ekstrak arsip di server** untuk `.zip`, `.tar`, `.tar.gz`, `.tgz`
  (hanya pustaka standar Python): hasil diunggah ke folder baru
  `<nama-arsip>_extracted` di folder yang sama dengan arsip, berjalan
  sebagai job latar pada antrean yang sama dan tampil di daftar tugas.
  Keamanan: path traversal dan symlink ditolak, maks 500 berkas dan
  total maks 500 MB per arsip, berkas sementara selalu dihapus.
  Format `.rar`/`.7z`/`.tar.bz2`/`.tar.xz` ditampilkan sebagai belum
  didukung.
- Aksi **Unduh** (tautan Drive standar) dan **Hapus** (pindah ke
  sampah Drive, bukan hapus permanen, dengan konfirmasi) per berkas
  di File Manager.
- Navigasi sederhana di kepala halaman: **Unduh** dan **File Manager**
  di semua halaman sesudah login.

### Diubah

- **Tampilan dioptimalkan untuk HP** (mobile-first): lebar cair tanpa
  scroll horizontal, target sentuh minimal ±44–48px, teks formulir
  16px (mencegah zoom otomatis), kartu bersudut membulat dengan
  bayangan halus, kepala aplikasi yang rapi, status job berupa
  lencana berwarna, dan daftar job kini berupa kartu (bukan tabel).
  Tema tetap biru-putih, Bahasa Indonesia, tanpa framework CSS/JS
  eksternal.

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
