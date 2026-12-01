"""Antrean job unduhan: unduh streaming lalu pipa langsung ke Google Drive.

Job hanya disimpan di memori proses — Koyeb restart berarti daftar bersih
(diterima untuk v1, dijelaskan di README).
"""

import asyncio
import ipaddress
import os
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import unquote, unquote_to_bytes, urljoin, urlparse

import httpx

from . import ekstrak, penyimpanan, video

# Permukaan API penyedia aktif (Google/OneDrive) lewat proksi
# multi-drive: fungsi yang dipanggil di bawah mengikuti
# penyimpanan tujuan job yang sedang diproses.
simpanan = penyimpanan.klien


def _tautan_berkas(hasil: dict | None) -> str:
    """Tautan web berkas hasil unggahan: webViewLink dari penyedia
    menang; tanpa itu pola tautan penyedia dari ID; penyedia tanpa
    pola (OneDrive) → kosong (kartu job tak menampilkan tautan)."""
    if not hasil:
        return ""
    if hasil.get("webViewLink"):
        return str(hasil["webViewLink"])
    if hasil.get("id") and simpanan.TAUTAN_BERKAS:
        return simpanan.TAUTAN_BERKAS.format(hasil["id"])
    return ""

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 TasirinCloudDownload/0.16.2"
)

MAKS_PARALEL = 2
# Batas job unduh URL biasa (issue #12): ukuran maksimum (sama
# dengan batas ekstrak/video, 4 GB) + tenggat waktu total. Tanpa
# keduanya, satu URL berkas raksasa/ aliran menetes bisa menahan
# satu dari dua slot pekerja selamanya.
MAKS_UKURAN_JOB = ekstrak.MAKS_TOTAL
BATAS_WAKTU_JOB = 3 * 3600  # detik
# Kedalaman maksimum ekstrak bersarang (arsip di dalam arsip):
# lapis 1 = arsip sumber, lapis 2 = arsip di dalamnya, dst.
MAKS_LAPIS_EKSTRAK = 3

# Mesin segmen — port dari DownloadEngine + SegmentPlanner di
# Tasirin Download Manager: berkas >= 5 MB dari server yang mendukung
# Range dipecah jadi beberapa segmen yang diunduh PARALEL (server
# yang membatasi kecepatan per koneksi jadi jauh lebih cepat) dan
# tiap segmen bisa DILANJUTKAN dari byte terakhirnya bila koneksinya
# putus di tengah. Segmen disimpan sementara di disk, lalu diunggah
# berurutan lewat pipa unggah yang sama. Server tanpa Range, berkas
# kecil, atau ruang disk tidak cukup → jalur streaming satu koneksi.
SEGMEN_MIN_BYTES = 5 * 1024 * 1024
JUMLAH_SEGMEN = 4
COBA_SEGMEN_MAKS = 5
RUANG_DISK_CADANGAN = 256 * 1024 * 1024


@dataclass
class Job:
    url: str
    nama_file: str = ""
    jenis: str = "unduh"  # unduh | ekstrak | video
    # Khusus job video: fase berjalan ("unduh" dari situs sumber via
    # yt-dlp, lalu "unggah" ke Drive) + total byte tahap unduh video
    # (untuk persen selama fase unduh, sebelum total unggah diketahui).
    fase: str = ""
    unduh_total: int | None = None
    # Khusus job ekstrak: arsip sumber di Drive + folder induknya
    # (folder hasil ekstrak dibuat di folder yang sama dengan arsip).
    arsip_id: str = ""
    arsip_nama: str = ""
    folder_induk: str = ""
    catatan: str = ""  # ringkasan hasil (mis. jumlah berkas ekstrak)
    folder_id: str = ""  # ID folder Drive tujuan; kosong = root My Drive
    folder_nama: str = ""  # nama folder tujuan untuk ditampilkan di UI
    # Penyimpanan tujuan (multi-drive): ID dari modul penyimpanan;
    # kosong = penyimpanan bawaan (env lama). Folder ID hanya berlaku
    # di dalam penyimpanan ini.
    penyimpanan_id: str = ""
    # Nama sementara dari URL — ditampilkan selagi nama asli (dari header
    # respons) belum diketahui; digantikan nama_file begitu terdeteksi.
    nama_sementara: str = ""
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    status: str = "antre"  # antre | jalan | selesai | gagal
    total: int | None = None
    terunduh: int = 0
    terunggah: int = 0
    kecepatan: float = 0.0  # byte/detik (dari byte terunggah)
    error: str = ""
    tautan_drive: str = ""
    dibuat: float = field(default_factory=time.time)
    selesai_pada: float = 0.0  # epoch saat status jadi selesai
    _sampel: list = field(default_factory=list, repr=False)

    @property
    def persen(self) -> float | None:
        if self.jenis == "video" and self.fase == "unduh":
            # Fase unduh dari situs sumber: persen dari byte video
            # yang sudah tiba (total dari yt-dlp, bisa berupa taksiran).
            if self.unduh_total:
                return min(100.0, self.terunduh / self.unduh_total * 100)
            return None
        if self.total:
            return min(100.0, self.terunggah / self.total * 100)
        return None

    def catat_kecepatan(self):
        """Hitung kecepatan unggah dari jendela ±5 detik terakhir."""
        now = time.monotonic()
        self._sampel.append((now, self.terunggah))
        while self._sampel and now - self._sampel[0][0] > 5:
            self._sampel.pop(0)
        if len(self._sampel) >= 2:
            dt = self._sampel[-1][0] - self._sampel[0][0]
            if dt > 0:
                self.kecepatan = (self._sampel[-1][1] - self._sampel[0][1]) / dt


# Daftar job global (memori saja) + antrean kerja.
DAFTAR: dict[str, Job] = {}
ANTREAN: asyncio.Queue = asyncio.Queue()

# Batas riwayat job selesai/gagal yang disimpan (issue #37): tanpa
# ini DAFTAR membesar terus selama proses hidup. Job aktif
# (antre/jalan) tidak pernah dipangkas; yang selesai/gagal disimpan
# paling banyak MAKS_JOB_SELESAI terbaru DAN paling lama
# UMUR_JOB_SELESAI detik — mana yang lebih dulu tercapai.
MAKS_JOB_SELESAI = 100
UMUR_JOB_SELESAI = 7 * 24 * 3600


def _pangkas_selesai():
    """Buang job selesai/gagal yang berlebih atau kedaluwarsa dari DAFTAR.
    Dipanggil tiap job baru ditambahkan."""
    selesai = sorted(
        (j for j in DAFTAR.values() if j.status in ("selesai", "gagal")),
        key=lambda j: j.dibuat,
        reverse=True,
    )
    sekarang = time.time()
    for j in selesai[MAKS_JOB_SELESAI:]:
        DAFTAR.pop(j.id, None)
    for j in selesai[:MAKS_JOB_SELESAI]:
        acuan = j.selesai_pada or j.dibuat
        if sekarang - acuan > UMUR_JOB_SELESAI:
            DAFTAR.pop(j.id, None)


def tambah(
    url: str, nama_file: str, folder_id: str = "", folder_nama: str = "",
    penyimpanan_id: str = "",
) -> Job:
    # Deteksi jenis: URL yang dikenali extractor yt-dlp non-generic
    # adalah tautan halaman video → job video; sisanya job unduh biasa
    # (perilaku lama tidak berubah).
    jenis = "video" if video.url_video(url) else "unduh"
    return _antrekan(
        url, nama_file, folder_id, folder_nama, jenis, penyimpanan_id
    )


async def tambah_async(
    url: str, nama_file: str, folder_id: str = "", folder_nama: str = "",
    penyimpanan_id: str = "",
) -> Job:
    """Versi async tambah() untuk handler request (issue #35):
    deteksi jenis URL melawan ±1.750 extractor yt-dlp adalah kerja
    CPU sinkron (±7 ms, dan ±1 detik pada panggilan pertama yang
    memuat yt-dlp) — dijalankan di thread terpisah supaya event loop
    tidak tertahan dan request lain tetap mengalir."""
    is_video = await asyncio.to_thread(video.url_video, url)
    return _antrekan(
        url, nama_file, folder_id, folder_nama,
        "video" if is_video else "unduh", penyimpanan_id,
    )


def _antrekan(
    url: str, nama_file: str, folder_id: str, folder_nama: str,
    jenis: str, penyimpanan_id: str = "",
) -> Job:
    job = Job(
        url=url,
        nama_file=nama_file.strip(),
        jenis=jenis,
        folder_id=folder_id.strip(),
        folder_nama=folder_nama.strip(),
        penyimpanan_id=penyimpanan_id.strip(),
    )
    if not job.nama_file:
        if jenis == "video":
            host = urlparse(url).netloc or "situs video"
            job.nama_sementara = f"Video dari {host}"
        else:
            job.nama_sementara = _bersihkan_nama(_nama_dari_url(url))
    DAFTAR[job.id] = job
    ANTREAN.put_nowait(job)
    _pangkas_selesai()
    return job


def ekstrak_aktif(arsip_id: str, penyimpanan_id: str = "") -> Job | None:
    """Job ekstrak yang sedang antre/jalan untuk arsip ini, bila ada
    (penjaga duplikat issue #29). ID arsip yang sama di penyimpanan
    berbeda adalah job yang berbeda."""
    for j in DAFTAR.values():
        if (
            j.jenis == "ekstrak"
            and j.arsip_id == arsip_id
            and j.penyimpanan_id == penyimpanan_id
            and j.status in ("antre", "jalan")
        ):
            return j
    return None


def tambah_ekstrak(
    arsip_id: str, arsip_nama: str, folder_induk: str,
    penyimpanan_id: str = "",
) -> Job:
    """Buat job ekstrak arsip dari File Manager.

    arsip_id + arsip_nama berasal dari metadata Drive API (sudah
    divalidasi route), folder_induk = folder berisi arsip itu.
    Bila ekstrak arsip yang sama masih antre/jalan, job lama yang
    dikembalikan (tidak dibuat duplikat).
    """
    ada = ekstrak_aktif(arsip_id, penyimpanan_id)
    if ada is not None:
        return ada
    job = Job(
        url=f"drive://{arsip_id}",
        nama_file=arsip_nama,
        jenis="ekstrak",
        arsip_id=arsip_id,
        arsip_nama=arsip_nama,
        folder_induk=folder_induk,
        folder_id=folder_induk,
        penyimpanan_id=penyimpanan_id,
    )
    DAFTAR[job.id] = job
    ANTREAN.put_nowait(job)
    _pangkas_selesai()
    return job


def bersihkan_selesai() -> int:
    """Hapus semua job berstatus selesai dari daftar (berkas di Drive
    tidak ikut terhapus). Mengembalikan jumlah yang dibersihkan."""
    hapus = [jid for jid, j in DAFTAR.items() if j.status == "selesai"]
    for jid in hapus:
        DAFTAR.pop(jid, None)
    return len(hapus)


def coba_lagi_gagal() -> int:
    """Antrekan ulang semua job gagal (unduh, video, ekstrak) dengan
    penghitung direset. Mengembalikan jumlah yang diantrekan ulang."""
    n = 0
    for j in DAFTAR.values():
        if j.status != "gagal":
            continue
        j.status = "antre"
        j.error = ""
        j.catatan = ""
        j.terunduh = 0
        j.terunggah = 0
        j.kecepatan = 0.0
        j.total = None
        j.fase = ""
        j.unduh_total = None
        j._sampel = []
        ANTREAN.put_nowait(j)
        n += 1
    return n


def _nama_dari_url(url: str) -> str:
    """Nama file dari path URL (persen-decode); "" bila path tak bernama."""
    path = unquote(urlparse(url).path)
    return path.rsplit("/", 1)[-1].strip()


def _nama_dari_disposition(header: str) -> str:
    """Nama file dari header Content-Disposition.

    Urutan: `filename*=UTF-8''...` (RFC 5987, decode persen + charset)
    didahulukan, lalu `filename="..."`, lalu `filename=...` polos.
    """
    if not header:
        return ""
    m = re.search(r"filename\*\s*=\s*([^;]+)", header, re.IGNORECASE)
    if m:
        nilai = m.group(1).strip().strip('"')
        charset, _, sisa = nilai.partition("'")
        _lang, _, mentah = sisa.partition("'")
        if not mentah:  # bentuk tanpa penanda bahasa: charset''data
            mentah = sisa
        try:
            hasil = unquote_to_bytes(mentah).decode(
                charset or "utf-8", errors="replace"
            ).strip()
        except (LookupError, ValueError):
            hasil = unquote(mentah).strip()
        if hasil:
            return hasil
    m = re.search(r'filename\s*=\s*"([^"]+)"', header, re.IGNORECASE)
    if m:
        return m.group(1).strip()
    m = re.search(r"filename\s*=\s*([^;]+)", header, re.IGNORECASE)
    if m:
        return unquote(m.group(1).strip().strip('"')).strip()
    return ""


PANJANG_MAKS_NAMA = 180


def _bersihkan_nama(nama: str) -> str:
    """Sanitasi nama file: buang pemisah path, karakter kontrol, dan
    awalan titik berbahaya; batasi ±180 karakter tanpa memotong ekstensi
    bila bisa. "" tetap "" (fallback diputuskan pemanggil)."""
    nama = re.sub(r"[/\\\x00-\x1f\x7f]", "_", nama or "")
    nama = nama.strip().lstrip(".").strip()
    if len(nama) > PANJANG_MAKS_NAMA:
        batang, titik, ekst = nama.rpartition(".")
        if titik and ekst and len(ekst) <= 10:
            nama = batang[: PANJANG_MAKS_NAMA - len(ekst) - 1] + "." + ekst
        else:
            nama = nama[:PANJANG_MAKS_NAMA]
    return nama


def _nama_folder_hasil(arsip_nama: str) -> str:
    """Nama folder hasil ekstrak: '<nama-arsip>_extracted' (ekstensi
    arsip dibuang, termasuk ekstensi ganda .tar.gz)."""
    dasar = arsip_nama or "arsip"
    bawah = dasar.lower()
    for ekst in (".tar.gz", ".tgz", ".zip", ".tar", ".rar", ".7z"):
        if bawah.endswith(ekst):
            dasar = dasar[: -len(ekst)]
            break
    dasar = _bersihkan_nama(dasar) or "arsip"
    return f"{dasar}_extracted"


async def _proses_ekstrak(job: Job):
    """Satu job ekstrak: unduh arsip dari Drive, lalu buka LAPIS demi
    lapis (ekstrak bersarang, maks MAKS_LAPIS_EKSTRAK lapis):

    - Entri hasil ekstrak yang BUKAN arsip langsung diunggah ke folder
      '<nama>_extracted' di folder yang sama dengan arsip sumber
      (subfolder mengikuti struktur di dalam arsip), lalu berkas
      sementaranya dihapus — hemat disk seperti sebelumnya.
    - Entri yang merupakan ARSIP atau PECAHAN VOLUME (mis. set
      multi-volume .rar + .r00... di dalam arsip luar — pola rilis
      scene) DITAHAN dulu di disk lokal (staging), tidak diunggah.
      Sesudah lapis itu selesai, volume pertama tiap set dibuka lagi
      sebagai lapis berikutnya menuju folder hasil yang sama; berkas
      set dibuang dari disk begitu isi aslinya berhasil terambil.
    - Set yang tidak lengkap (volume pertama tidak ada) atau tidak
      bisa dibuka: berkas staging-nya diunggah APA ADANYA ke folder
      hasil (tidak ada data yang hilang) dan alasannya dicatat di
      catatan job.
    - Batas 500 berkas & total 4 GB ditegakkan untuk HASIL AKHIR
      lintas semua lapis (anggaran sisa diteruskan ke tiap lapis);
      total berkas staging yang ditahan di disk juga dibatasi 4 GB —
      kelebihannya diunggah apa adanya.

    Folder sementara khusus job selalu dihapus di akhir.
    """
    if not simpanan.terhubung():
        raise RuntimeError(
            "Google Drive belum terhubung — isi GOOGLE_CLIENT_ID, "
            "GOOGLE_CLIENT_SECRET, dan GOOGLE_REFRESH_TOKEN di environment "
            "Koyeb (atau hubungkan lewat tombol di halaman utama), lalu coba lagi."
        )

    job.status = "jalan"
    timeout = httpx.Timeout(connect=30.0, read=180.0, write=120.0, pool=30.0)
    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    ) as client:
        access_token = await simpanan.ambil_access_token(client)

        # Token awal ini hanya untuk unduh arsip sumber (auth diperiksa
        # di awal aliran). Semua operasi Drive SESUDAHNYA mengambil
        # token segar sendiri-sendiri — token Google berumur ±1 jam,
        # jadi token yang sama tidak boleh dipakai sepanjang job
        # ekstrak yang bisa berjalan berjam-jam (issue #1).

        # Metadata arsip (dari API) untuk ukuran total tahap unduh.
        info = await simpanan.ambil_info_berkas(job.arsip_id)
        ukuran = info.get("size")
        job.total = int(ukuran) if ukuran and ukuran.isdigit() else None

        # Arsip SUMBER juga dibatasi (issue #13): ia ditulis utuh ke
        # disk server sebelum dibuka — tanpa pemeriksaan ini arsip
        # belasan GB memenuhi disk kontainer. Batasnya sama dengan
        # batas hasil ekstrak (4 GB).
        if job.total and job.total > ekstrak.MAKS_TOTAL:
            raise RuntimeError(
                "Arsip sumber terlalu besar: "
                f"{format_ukuran(job.total)} — batas "
                f"{format_ukuran(ekstrak.MAKS_TOTAL)}."
            )

        dir_sementara = tempfile.mkdtemp(prefix="tcd-ekstrak-")
        nama_folder = _nama_folder_hasil(job.arsip_nama)
        folder_hasil: str | None = None
        berhasil = 0
        dilewati: list[tuple[str, str]] = []
        catatan_set: list[str] = []
        berhenti = ""
        batas_tercapai = False
        total_staging = 0
        lapis_isi = 1  # lapis terdalam yang menghasilkan berkas isi asli
        staging_penuh_dicatat = False
        try:
            path_arsip = os.path.join(dir_sementara, "arsip.bin")
            job.terunduh = await simpanan.unduh_berkas(
                client, access_token, job.arsip_id, path_arsip
            )
            if job.terunduh > ekstrak.MAKS_TOTAL:
                # Metadata bisa bohong — byte yang benar-benar
                # tertulis tetap yang berkuasa (issue #13).
                raise RuntimeError(
                    "Arsip sumber melewati batas ukuran "
                    f"{format_ukuran(ekstrak.MAKS_TOTAL)} — "
                    "ekstrak dibatalkan."
                )

            # Tahap unggah: total hasil ekstrak belum diketahui di muka,
            # jadi persen dimatikan (UI menampilkan byte terunggah saja).
            job.total = None
            job.terunggah = 0
            cache_subfolder: dict[str, str] = {}

            async def pastikan_subfolder(rel_dir: str) -> str:
                if rel_dir in cache_subfolder:
                    return cache_subfolder[rel_dir]
                induk_rel, _, nama = rel_dir.rpartition("/")
                induk_id = await pastikan_subfolder(induk_rel)
                baru = await simpanan.buat_folder(
                    client, await simpanan.ambil_access_token(client),
                    nama, induk_id,
                )
                cache_subfolder[rel_dir] = baru
                return baru

            def progres(n: int):
                job.terunggah += n
                job.catat_kecepatan()

            async def unggah_satu(rel: str, path_lokal: str):
                """Unggah satu berkas lokal sebagai HASIL AKHIR ke folder
                hasil (subfolder mengikuti rel), lalu hapus berkas
                lokalnya dan hitung ke `berhasil`."""
                nonlocal folder_hasil, berhasil
                if folder_hasil is None:
                    folder_hasil = await simpanan.buat_folder(
                        client, await simpanan.ambil_access_token(client),
                        nama_folder, job.folder_induk,
                    )
                    simpanan.batalkan_cache_folder()
                    cache_subfolder[""] = folder_hasil
                rel_dir, _, nama_berkas = rel.rpartition("/")
                tujuan_id = await pastikan_subfolder(rel_dir)
                try:
                    await simpanan.unggah_berkas_lokal(
                        client,
                        await simpanan.ambil_access_token(client),
                        path_lokal,
                        nama_berkas,
                        tujuan_id,
                        on_progres=progres,
                    )
                finally:
                    try:
                        os.unlink(path_lokal)
                    except FileNotFoundError:
                        pass
                berhasil += 1

            async def unggah_cadangan(anggota: list[dict], alasan: str):
                """Unggah berkas staging APA ADANYA (set arsip yang tidak
                bisa/tidak jadi dibuka lebih dalam) supaya tidak ada data
                yang hilang, lalu catat alasannya. Berkas yang membuat
                total hasil akhir melewati 4 GB dilewati (dicatat di
                `dilewati`) — batas total tetap tidak boleh dilanggar."""
                nonlocal total_staging
                terlewat = 0
                for entri in anggota:
                    total_staging -= entri["ukuran"]
                    if job.terunggah + entri["ukuran"] > ekstrak.MAKS_TOTAL:
                        dilewati.append(
                            (entri["rel"], "batas total ukuran ekstrak (4 GB)")
                        )
                        try:
                            os.unlink(entri["path"])
                        except FileNotFoundError:
                            pass
                        terlewat += 1
                        continue
                    await unggah_satu(entri["rel"], entri["path"])
                catatan_set.append(alasan)
                if terlewat:
                    catatan_set.append(
                        f"{terlewat} berkas staging tidak diunggah "
                        "karena batas total 4 GB tercapai"
                    )

            async def proses_lapis(
                path_lapis: str, nama_lapis: str, lapis: int, dir_lapis: str
            ) -> bool:
                """Buka satu arsip sebagai satu lapis ekstrak bersarang.

                Mengembalikan True bila lapis ini (atau turunannya)
                menghasilkan minimal satu berkas hasil akhir; False bila
                tidak ada apa pun yang bisa diambil dari arsip ini
                (pemanggil lalu mengunggah berkas set-nya apa adanya).
                """
                nonlocal berhenti, batas_tercapai, total_staging
                nonlocal lapis_isi, staging_penuh_dicatat
                awal = berhasil
                staging: list[dict] = []
                galat = ""
                iterator = ekstrak.iter_ekstrak(
                    path_lapis,
                    nama_lapis,
                    os.path.join(dir_lapis, "kerja"),
                    # Anggaran lintas lapis: yang sudah jadi hasil akhir
                    # mengurangi jatah berkas & byte lapis ini.
                    maks_berkas=ekstrak.MAKS_BERKAS - berhasil,
                    maks_total=ekstrak.MAKS_TOTAL - job.terunggah,
                )
                while True:
                    # Ekstrak satu entri berjalan di thread (kerja blokir:
                    # baca arsip / panggil 7z); unggahnya tetap async.
                    try:
                        ev = await asyncio.to_thread(next, iterator, None)
                    except (ValueError, RuntimeError) as e:
                        if lapis == 1:
                            raise
                        galat = str(e) or e.__class__.__name__
                        break
                    if ev is None:
                        break
                    if ev["tipe"] == "lewat":
                        dilewati.append((ev["nama"], ev["alasan"]))
                        continue
                    if ev["tipe"] == "berhenti":
                        if not berhenti:
                            berhenti = ev["alasan"]
                        batas_tercapai = True
                        break
                    rel = ev["rel"]
                    nama_berkas = rel.rpartition("/")[2]
                    if not ekstrak.pecahan_atau_arsip(nama_berkas):
                        # Isi asli: langsung unggah sebagai hasil akhir.
                        await unggah_satu(rel, ev["path"])
                        if lapis > lapis_isi:
                            lapis_isi = lapis
                        continue
                    # Arsip/pecahan: tahan di staging untuk lapis berikut.
                    if total_staging + ev["ukuran"] > ekstrak.MAKS_TOTAL:
                        # Staging penuh: unggah apa adanya daripada hilang.
                        await unggah_satu(rel, ev["path"])
                        if not staging_penuh_dicatat:
                            staging_penuh_dicatat = True
                            catatan_set.append(
                                "batas staging (4 GB) tercapai — sebagian "
                                "arsip/pecahan diunggah apa adanya"
                            )
                        continue
                    tujuan = os.path.join(
                        dir_lapis, "staging", *rel.split("/")
                    )
                    os.makedirs(os.path.dirname(tujuan), exist_ok=True)
                    shutil.move(ev["path"], tujuan)
                    staging.append(
                        {"rel": rel, "path": tujuan, "ukuran": ev["ukuran"]}
                    )
                    total_staging += ev["ukuran"]

                if staging:
                    if galat:
                        await unggah_cadangan(
                            staging,
                            "isi arsip bersarang tidak bisa dibuka "
                            f"({galat}) — berkas diunggah apa adanya",
                        )
                    elif batas_tercapai:
                        await unggah_cadangan(
                            staging,
                            "batas total ukuran ekstrak tercapai — sisa "
                            "arsip/pecahan diunggah apa adanya",
                        )
                    elif lapis >= MAKS_LAPIS_EKSTRAK:
                        await unggah_cadangan(
                            staging,
                            "kedalaman ekstrak bersarang maksimum "
                            f"({MAKS_LAPIS_EKSTRAK} lapis) tercapai — "
                            "berkas diunggah apa adanya",
                        )
                    else:
                        for nomor_set, grup in enumerate(
                            ekstrak.kelompokkan_set(staging)
                        ):
                            anggota = grup["anggota"]
                            pertama = grup["pertama"]
                            if pertama is None:
                                await unggah_cadangan(
                                    anggota,
                                    f"set arsip '{grup['dasar']}' tidak "
                                    "lengkap (volume pertama tidak ada) "
                                    "— diunggah apa adanya",
                                )
                                continue
                            ok = await proses_lapis(
                                pertama["path"],
                                pertama["rel"].rpartition("/")[2],
                                lapis + 1,
                                os.path.join(dir_lapis, f"anak{nomor_set}"),
                            )
                            if ok:
                                # Isi asli sudah terambil: berkas arsip
                                # lapis ini dibuang dari disk.
                                for entri in anggota:
                                    total_staging -= entri["ukuran"]
                                    try:
                                        os.unlink(entri["path"])
                                    except FileNotFoundError:
                                        pass
                            else:
                                await unggah_cadangan(
                                    anggota,
                                    f"isi set arsip '{grup['dasar']}' "
                                    "tidak bisa dibuka — diunggah apa adanya",
                                )
                return berhasil > awal

            await proses_lapis(
                path_arsip,
                job.arsip_nama,
                1,
                os.path.join(dir_sementara, "lapis1"),
            )
        finally:
            shutil.rmtree(dir_sementara, ignore_errors=True)

    if berhasil == 0:
        alasan = "; ".join(f"{n} ({a})" for n, a in dilewati[:3])
        if berhenti:
            alasan = (alasan + "; " if alasan else "") + berhenti
        raise RuntimeError(
            "Tidak ada berkas yang bisa diekstrak dari arsip ini."
            + (f" Dilewati: {alasan}" if alasan else "")
        )

    job.status = "selesai"
    job.selesai_pada = time.time()
    job.kecepatan = 0.0
    job.tautan_drive = (
        simpanan.TAUTAN_FOLDER.format(folder_hasil)
        if simpanan.TAUTAN_FOLDER else ""
    )
    if lapis_isi > 1:
        ringkas = (
            f"Arsip bersarang: dibuka {lapis_isi} lapis — hasil akhir "
            f"{berhasil} berkas ({format_ukuran(job.terunggah)})"
        )
    else:
        ringkas = (
            f"{berhasil} berkas diekstrak ke folder "
            f"'{nama_folder}' ({format_ukuran(job.terunggah)})"
        )
    if catatan_set:
        ringkas += "; " + "; ".join(catatan_set)
    if dilewati:
        # Rincian per alasan (issue #43): dulu semua entri yang
        # dilewati dilabeli generik "(batas jumlah berkas atau
        # keamanan)" — entri TERENKRIPSI kata sandi di zip ikut
        # terkubur di label itu, sehingga pengguna mengira ekstrak
        # berhasil penuh padahal sebagian berkas hilang karena sandi.
        per_alasan: dict[str, int] = {}
        for _nama, alasan in dilewati:
            per_alasan[alasan] = per_alasan.get(alasan, 0) + 1
        rincian = ", ".join(
            f"{n} {a}" for a, n in per_alasan.items()
        )
        ringkas += f"; {len(dilewati)} entri dilewati: {rincian}"
    if berhenti:
        ringkas += f"; berhenti lebih awal: {berhenti}"
    job.catatan = ringkas


def format_ukuran(n: int | None) -> str:
    """Format ukuran ringkas — SATU-SATUNYA implementasi di aplikasi
    (issue #38): main.format_ukuran adalah alias fungsi ini, jadi
    perilaku format tidak bisa bercabang dua."""
    if n is None:
        return "?"
    nilai = float(n)
    for satuan in ("B", "KB", "MB", "GB", "TB"):
        if nilai < 1024 or satuan == "TB":
            return f"{nilai:.1f} {satuan}" if satuan != "B" else f"{int(nilai)} B"
        nilai /= 1024
    return "?"


async def _proses_video(job: Job):
    """Satu job video: unduh dari situs sumber via yt-dlp ke berkas
    sementara lokal (maks 1080p, gabung MP4 bila ffmpeg ada), lalu
    unggah berkas itu ke Drive lewat jalur resumable yang sama seperti
    ekstrak. Berkas sementara selalu dihapus di akhir (folder khusus
    job dibersihkan di blok finally).

    Nama berkas: nama manual pengguna bila diisi (ekstensi hasil
    ditambahkan bila nama manual tanpa ekstensi), selain itu judul
    video dari situs sumber yang disanitasi + ekstensi hasil akhir.
    Kegagalan yt-dlp diteruskan apa adanya (pesan asli, sudah
    diringkas modul video) sebagai error job.
    """
    if not simpanan.terhubung():
        raise RuntimeError(
            "Google Drive belum terhubung — isi GOOGLE_CLIENT_ID, "
            "GOOGLE_CLIENT_SECRET, dan GOOGLE_REFRESH_TOKEN di environment "
            "Koyeb (atau hubungkan lewat tombol di halaman utama), lalu coba lagi."
        )

    job.status = "jalan"
    job.fase = "unduh"

    # Penjaga SSRF yang sama dengan jalur unduh biasa (issue #46):
    # URL awal job video diperiksa _url_aman — host yang menunjuk
    # alamat internal/privat ditolak sebelum yt-dlp dipanggil. Batas
    # jujur: redirect yang terjadi DI DALAM yt-dlp sesudah itu tidak
    # bisa disisipi pemeriksaan per lompatan tanpa membongkar
    # jaringan yt-dlp; penjaga ini menutup pintu masuk langsungnya.
    if not await _url_aman(job.url):
        raise RuntimeError(
            "URL ditolak: mengarah ke alamat internal/privat."
        )

    def kait(terunduh: int, total: int | None, kecepatan: float):
        # Dipanggil dari thread yt-dlp tiap potongan tiba; yt-dlp
        # memberi kecepatan terhaluskan sendiri.
        job.terunduh = terunduh
        if total:
            job.unduh_total = total
            job.total = total
        job.kecepatan = float(kecepatan or 0.0)

    dir_sementara = tempfile.mkdtemp(prefix="tcd-video-")
    try:
        hasil = await asyncio.to_thread(
            video.unduh_video,
            job.url,
            dir_sementara,
            kait,
            ekstrak.MAKS_TOTAL,  # batas berkas sementara sama: 4 GB
        )

        ekst = hasil["ekstensi"]
        if job.nama_file:
            job.nama_file = _bersihkan_nama(job.nama_file)
            if job.nama_file and "." not in job.nama_file and ekst:
                job.nama_file = f"{job.nama_file}.{ekst}"
        if not job.nama_file:
            dasar = _bersihkan_nama(hasil["judul"])
            job.nama_file = (
                f"{dasar}.{ekst}" if dasar and ekst
                else dasar or f"video-{time.strftime('%Y%m%d-%H%M%S')}"
            )

        # Fase unggah: total = ukuran berkas final, persen beralih
        # ke byte terunggah (properti persen membaca fase ini).
        job.fase = "unggah"
        job.total = hasil["ukuran"]
        job.terunggah = 0
        job.kecepatan = 0.0

        timeout = httpx.Timeout(connect=30.0, read=180.0, write=120.0,
                                pool=30.0)
        async with httpx.AsyncClient(
            timeout=timeout, follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            access_token = await simpanan.ambil_access_token(client)

            def progres(n: int):
                job.terunggah += n
                job.catat_kecepatan()

            hasil_drive = await simpanan.unggah_berkas_lokal(
                client,
                access_token,
                hasil["path"],
                job.nama_file,
                job.folder_id,
                on_progres=progres,
            )
    finally:
        shutil.rmtree(dir_sementara, ignore_errors=True)

    job.status = "selesai"
    job.selesai_pada = time.time()
    job.kecepatan = 0.0
    if hasil_drive:
        job.tautan_drive = _tautan_berkas(hasil_drive)
    ringkas = (
        f"Video {ekst.upper() if ekst else ''} "
        f"({format_ukuran(hasil['ukuran'])})"
    )
    if hasil["situs"]:
        ringkas += f" dari {hasil['situs']}"
    if hasil["playlist"]:
        ringkas += "; tautan playlist — diambil video pertamanya saja"
    job.catatan = ringkas.strip()


async def _url_aman(url: str) -> bool:
    """Penjaga SSRF (issue #2): True hanya bila URL http/https dan
    host-nya teresolusi HANYA ke alamat publik — satu saja alamat
    privat/loopback/link-local/reserved/multicast → ditolak. Host yang
    tidak teresolusi juga ditolak (unduhannya akan gagal juga)."""
    try:
        bagian = urlparse(url)
        host = bagian.hostname
        skema = bagian.scheme
    except ValueError:
        return False
    if skema not in ("http", "https") or not host:
        return False
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None)
    except OSError:
        return False
    if not infos:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
    return True


def _rencana_segmen(total: int, jumlah: int) -> list[tuple[int, int]]:
    """Rencana segmen (port SegmentPlanner.plan dari Tasirin
    Download Manager): pasangan (awal, akhir) inklusif per segmen;
    segmen terakhir menyerap sisa pembagian."""
    if total < 2:
        return [(0, total - 1)]
    aman = max(2, min(jumlah, total))
    ukuran = total // aman
    rencana = []
    for i in range(aman):
        awal = i * ukuran
        akhir = total - 1 if i == aman - 1 else awal + ukuran - 1
        rencana.append((awal, akhir))
    return rencana


async def _unduh_segmen(
    client: httpx.AsyncClient, url: str, total: int, direktori: str,
    job: Job,
) -> list[str]:
    """Unduh semua segmen secara paralel ke berkas di `direktori`;
    kembalikan daftar path segmen berurutan. Tiap segmen dicoba
    maksimal COBA_SEGMEN_MAKS kali; percobaan berikutnya MELANJUTKAN
    dari byte yang sudah tertulis di berkas segmennya (Range dari
    posisi terakhir), bukan mengulang dari nol — resume ala
    DownloadEngine di Download Manager."""
    rencana = _rencana_segmen(total, JUMLAH_SEGMEN)
    progres = [0] * len(rencana)
    mulai_waktu = time.monotonic()

    async def satu(idx: int, awal: int, akhir: int):
        panjang = akhir - awal + 1
        path = os.path.join(direktori, f"segmen-{idx}")
        for _percobaan in range(COBA_SEGMEN_MAKS):
            sudah = os.path.getsize(path) if os.path.exists(path) else 0
            if sudah == panjang:
                progres[idx] = panjang
                job.terunduh = sum(progres)
                return
            if sudah > panjang:
                # Berkas segmen lebih besar dari rencananya: isinya
                # tidak bisa dipercaya, buang dan mulai segmen ini
                # dari nol pada percobaan ini.
                os.remove(path)
                sudah = 0
            try:
                async with client.stream(
                    "GET", url,
                    headers={"Range": f"bytes={awal + sudah}-{akhir}"},
                ) as r:
                    if r.status_code != 206:
                        # Server tiba-tiba tidak melayani Range untuk
                        # segmen ini — coba lagi dari posisi terakhir.
                        continue
                    with open(path, "ab" if sudah else "wb") as f:
                        async for potongan in r.aiter_bytes(64 * 1024):
                            f.write(potongan)
                            sudah += len(potongan)
                            progres[idx] = sudah
                            job.terunduh = sum(progres)
                            if (
                                time.monotonic() - mulai_waktu
                                > BATAS_WAKTU_JOB
                            ):
                                raise RuntimeError(
                                    "Unduhan segmen melewati batas "
                                    f"waktu {BATAS_WAKTU_JOB // 3600} "
                                    "jam — dibatalkan."
                                )
                    # Aliran berakhir: tuntas atau putus di tengah —
                    # putaran berikutnya memeriksa ukuran dan
                    # melanjutkan dari posisi terakhir.
            except (httpx.HTTPError, OSError):
                continue
        sudah = os.path.getsize(path) if os.path.exists(path) else 0
        if sudah != panjang:
            raise RuntimeError(
                f"Segmen {idx + 1} dari {len(rencana)} tidak tuntas "
                f"sesudah {COBA_SEGMEN_MAKS} percobaan "
                f"({format_ukuran(sudah)} dari "
                f"{format_ukuran(panjang)})."
            )
        progres[idx] = sudah
        job.terunduh = sum(progres)

    await asyncio.gather(
        *(satu(i, a, b) for i, (a, b) in enumerate(rencana))
    )
    return [
        os.path.join(direktori, f"segmen-{i}") for i in range(len(rencana))
    ]


async def _sumber_berkas(berkas: list[str]):
    """Async iterator isi berkas-berkas lokal secara berurutan —
    sumber pompa unggah untuk jalur segmen."""
    for path in berkas:
        with open(path, "rb") as f:
            while True:
                data = await asyncio.to_thread(f.read, 1024 * 1024)
                if not data:
                    break
                yield data


async def _unggah_aliran(
    job: Job, client: httpx.AsyncClient, sesi: str, sumber,
    kotak_token: list, hitung_unduh: bool,
):
    """Pompa byte dari `sumber` (async iterator) ke sesi unggah
    penyimpanan dalam potongan UKURAN_POTONGAN. Hanya byte yang
    penyimpanan KONFIRMASI tersimpan (header Range pada jawaban
    308 — issue #15) yang dibuang dari buffer. `kotak_token` adalah
    list satu elemen berisi access token aktif, disegarkan di
    tempat saat jawaban 401. `hitung_unduh` True untuk jalur
    streaming (byte dihitung sebagai terunduh + batas ukuran/waktu
    dijaga di sini); False untuk jalur segmen (byte sudah terunduh
    dan terverifikasi ukurannya lebih dulu). Mengembalikan hasil
    final penyimpanan; RuntimeError bila potongan terakhir hanya
    dijawab 308 (issue #14)."""
    buffer = bytearray()
    posisi = 0  # byte yang sudah terkirim ke penyimpanan
    hasil = None

    async def kirim(data: bytes, terakhir: bool) -> int:
        """Kirim satu potongan; kembalikan jumlah byte yang
        penyimpanan KONFIRMASI tersimpan untuk potongan ini (dari
        header Range pada jawaban 308 — issue #15)."""
        nonlocal posisi, hasil
        total_akhir = job.terunduh if terakhir else None
        try:
            jawab = await simpanan.kirim_potongan(
                client, sesi, data, posisi, total_akhir
            )
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 401:
                raise
            # Access token kedaluwarsa di tengah unggahan panjang:
            # segarkan sekali lalu ulangi potongan yang sama.
            kotak_token[0] = await simpanan.ambil_access_token(client)
            jawab = await simpanan.kirim_potongan(
                client, sesi, data, posisi, total_akhir
            )
        if jawab.get("_308"):
            hasil = None
            if terakhir:
                return 0
            sampai = jawab.get("terkonfirmasi")
            terkonfirmasi = (
                sampai - posisi if sampai is not None else len(data)
            )
            terkonfirmasi = max(0, min(terkonfirmasi, len(data)))
        else:
            hasil = jawab
            terkonfirmasi = len(data)
        posisi += terkonfirmasi
        job.terunggah = posisi
        job.catat_kecepatan()
        return terkonfirmasi

    mulai_waktu = time.monotonic()
    async for potongan in sumber:
        if hitung_unduh:
            job.terunduh += len(potongan)
            if job.terunduh > MAKS_UKURAN_JOB:
                raise RuntimeError(
                    "Unduhan melewati batas ukuran "
                    f"{format_ukuran(MAKS_UKURAN_JOB)} — dibatalkan."
                )
            if time.monotonic() - mulai_waktu > BATAS_WAKTU_JOB:
                raise RuntimeError(
                    "Unduhan melewati batas waktu "
                    f"{BATAS_WAKTU_JOB // 3600} jam — dibatalkan."
                )
        buffer.extend(potongan)
        # Pipa: kirim hanya potongan penuh sebesar UKURAN_POTONGAN
        # penyimpanan; sisanya tetap di buffer menunggu potongan
        # berikut. Dari buffer hanya dibuang byte yang penyimpanan
        # konfirmasi tersimpan (issue #15).
        macet = 0
        while len(buffer) >= simpanan.UKURAN_POTONGAN:
            terkirim = await kirim(
                bytes(buffer[: simpanan.UKURAN_POTONGAN]), False
            )
            if terkirim <= 0:
                macet += 1
                if macet >= 5:
                    raise RuntimeError(
                        "Penyimpanan tidak mengonfirmasi byte baru "
                        "berkali-kali — unggahan macet."
                    )
                continue
            macet = 0
            del buffer[:terkirim]

    # Potongan terakhir menandai total akhir → unggahan selesai.
    await kirim(bytes(buffer), True)
    buffer.clear()
    if hasil is None:
        # Penyimpanan menjawab 308 pada potongan terakhir: berkas
        # BELUM final — jangan tandai selesai (issue #14).
        raise RuntimeError(
            "Penyimpanan belum mengonfirmasi berkas final — "
            "unggahan belum tuntas, coba lagi."
        )
    return hasil


async def _proses(job: Job):
    """Satu job: unduh streaming → buffer potongan → unggah resumable."""
    # Pasang kredensial penyimpanan tujuan job ini ke konteks drive
    # (multi-drive): semua panggilan simpanan.* di bawah memakai akun
    # yang dipilih pemilik saat membuat job.
    penyimpanan.pasang(job.penyimpanan_id)
    if job.jenis == "ekstrak":
        await _proses_ekstrak(job)
        return
    if job.jenis == "video":
        await _proses_video(job)
        return
    if not simpanan.terhubung():
        raise RuntimeError(
            "Google Drive belum terhubung — isi GOOGLE_CLIENT_ID, "
            "GOOGLE_CLIENT_SECRET, dan GOOGLE_REFRESH_TOKEN di environment "
            "Koyeb (atau hubungkan lewat tombol di halaman utama), lalu coba lagi."
        )

    job.status = "jalan"
    timeout = httpx.Timeout(connect=30.0, read=120.0, write=60.0, pool=30.0)
    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    ) as client:
        access_token = await simpanan.ambil_access_token(client)

        # Penjaga SSRF (issue #2): periksa URL awal dan SETIAP lompatan
        # redirect — host tidak boleh menunjuk alamat internal/privat.
        # Rantai diselesaikan dulu di sini; pengambilan isi memakai
        # url_final TANPA mengikuti redirect lagi.
        url_final = job.url
        for _ in range(6):
            if not await _url_aman(url_final):
                raise RuntimeError(
                    "URL ditolak: mengarah ke alamat internal/privat."
                )
            async with client.stream("GET", url_final) as cek:
                if cek.status_code not in (301, 302, 303, 307, 308):
                    break
                lokasi = cek.headers.get("Location", "")
                if not lokasi:
                    break
                url_final = urljoin(url_final, lokasi)
        else:
            raise RuntimeError("URL ditolak: terlalu banyak redirect.")

        # ── Probe mesin segmen: GET satu byte dengan Range. Server
        # yang mendukung membalas 206 + Content-Range berisi total
        # asli berkas. Probe gagal/bukan 206 → jalur streaming biasa.
        probe_total = None
        probe_tipe = ""
        probe_disposisi = ""
        try:
            async with client.stream(
                "GET", url_final, headers={"Range": "bytes=0-0"}
            ) as pr:
                if pr.status_code == 206:
                    cocok = re.search(
                        r"bytes\s+0-0/(\d+)",
                        pr.headers.get("Content-Range", ""),
                    )
                    if cocok:
                        probe_total = int(cocok.group(1))
                        probe_tipe = pr.headers.get("Content-Type", "")
                        probe_disposisi = pr.headers.get(
                            "Content-Disposition", ""
                        )
        except httpx.HTTPError:
            probe_total = None

        if (
            probe_total is not None
            and probe_total >= SEGMEN_MIN_BYTES
            and shutil.disk_usage(tempfile.gettempdir()).free
            > probe_total + RUANG_DISK_CADANGAN
        ):
            # ── Jalur SEGMEN (mesin Download Manager): unduh paralel
            # ke disk dulu, lalu unggah berurutan dari berkas segmen.
            job.total = probe_total
            if job.total > MAKS_UKURAN_JOB:
                raise RuntimeError(
                    "Berkas terlalu besar: "
                    f"{format_ukuran(job.total)} — batas unduhan "
                    f"{format_ukuran(MAKS_UKURAN_JOB)}."
                )
            if not job.nama_file:
                job.nama_file = (
                    _nama_dari_disposition(probe_disposisi)
                    or _nama_dari_url(job.url)
                    or f"unduhan-{time.strftime('%Y%m%d-%H%M%S')}"
                )
            job.nama_file = _bersihkan_nama(job.nama_file) or (
                f"unduhan-{time.strftime('%Y%m%d-%H%M%S')}"
            )
            direktori_segmen = tempfile.mkdtemp(prefix="tcd-segmen-")
            try:
                berkas_segmen = await _unduh_segmen(
                    client, url_final, probe_total,
                    direktori_segmen, job,
                )
                # Total sesi tetap tidak dideklarasikan (None) —
                # total akhir diumumkan di potongan terakhir dari
                # byte aktual yang terhitung (issue #39).
                sesi = await simpanan.mulai_sesi_unggah(
                    client,
                    access_token,
                    job.nama_file,
                    probe_tipe or "application/octet-stream",
                    None,
                    job.folder_id,
                )
                hasil_segmen = await _unggah_aliran(
                    job, client, sesi,
                    _sumber_berkas(berkas_segmen),
                    [access_token], False,
                )
                job.catatan = (
                    f"Mesin segmen: {len(berkas_segmen)} koneksi "
                    "paralel (ala Tasirin Download Manager)"
                )
            finally:
                shutil.rmtree(direktori_segmen, ignore_errors=True)
            job.status = "selesai"
            job.selesai_pada = time.time()
            job.kecepatan = 0.0
            if hasil_segmen:
                job.tautan_drive = _tautan_berkas(hasil_segmen)
            return

        async with client.stream("GET", url_final) as resp:
            resp.raise_for_status()
            panjang = resp.headers.get("Content-Length")
            job.total = int(panjang) if panjang and panjang.isdigit() else None

            if not job.nama_file:
                # Auto-deteksi: Content-Disposition menang atas nama URL;
                # fallback terakhir nama buatan berstempel waktu.
                job.nama_file = (
                    _nama_dari_disposition(
                        resp.headers.get("Content-Disposition", "")
                    )
                    or _nama_dari_url(job.url)
                    or f"unduhan-{time.strftime('%Y%m%d-%H%M%S')}"
                )
            job.nama_file = _bersihkan_nama(job.nama_file) or (
                f"unduhan-{time.strftime('%Y%m%d-%H%M%S')}"
            )

            if job.total and job.total > MAKS_UKURAN_JOB:
                raise RuntimeError(
                    "Berkas terlalu besar: "
                    f"{format_ukuran(job.total)} — batas unduhan "
                    f"{format_ukuran(MAKS_UKURAN_JOB)}."
                )

            # Total sesi SENGAJA tidak dideklarasikan (None): angka
            # Content-Length dari server asal belum terverifikasi dan
            # bisa bohong (issue #39) — bila sesi dibuka dengan total
            # yang salah, potongan terakhir yang mengklaim total
            # sebenarnya ditolak Drive dan job gagal di garis akhir.
            # Protokol resumable mengizinkan total diumumkan sekali
            # di potongan terakhir dari byte aktual yang terhitung.
            # job.total tetap diisi untuk tampilan progres saja.
            sesi = await simpanan.mulai_sesi_unggah(
                client,
                access_token,
                job.nama_file,
                resp.headers.get("Content-Type", "application/octet-stream"),
                None,
                job.folder_id,
            )

            hasil = await _unggah_aliran(
                job, client, sesi, resp.aiter_bytes(64 * 1024),
                [access_token], True,
            )

    job.status = "selesai"
    job.selesai_pada = time.time()
    job.kecepatan = 0.0
    if hasil:
        job.tautan_drive = _tautan_berkas(hasil)


async def _pekerja():
    while True:
        job = await ANTREAN.get()
        try:
            await _proses(job)
        except httpx.HTTPStatusError as e:
            job.status = "gagal"
            job.error = f"HTTP {e.response.status_code} dari {e.request.url.host}"
        except Exception as e:  # pesan jujur ke UI, server tidak ikut mati
            job.status = "gagal"
            job.error = str(e) or e.__class__.__name__
        finally:
            job.kecepatan = 0.0
            ANTREAN.task_done()


def mulai_pekerja():
    """Jalankan worker latar (maks 2 job paralel)."""
    return [asyncio.create_task(_pekerja()) for _ in range(MAKS_PARALEL)]
