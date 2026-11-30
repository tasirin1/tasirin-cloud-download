"""Antrean job unduhan: unduh streaming lalu pipa langsung ke Google Drive.

Job hanya disimpan di memori proses — Koyeb restart berarti daftar bersih
(diterima untuk v1, dijelaskan di README).
"""

import asyncio
import os
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import unquote, unquote_to_bytes, urlparse

import httpx

from . import drive, ekstrak

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 TasirinCloudDownload/0.6.0"
)

MAKS_PARALEL = 2


@dataclass
class Job:
    url: str
    nama_file: str = ""
    jenis: str = "unduh"  # unduh | ekstrak
    # Khusus job ekstrak: arsip sumber di Drive + folder induknya
    # (folder hasil ekstrak dibuat di folder yang sama dengan arsip).
    arsip_id: str = ""
    arsip_nama: str = ""
    folder_induk: str = ""
    catatan: str = ""  # ringkasan hasil (mis. jumlah berkas ekstrak)
    folder_id: str = ""  # ID folder Drive tujuan; kosong = root My Drive
    folder_nama: str = ""  # nama folder tujuan untuk ditampilkan di UI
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
    _sampel: list = field(default_factory=list, repr=False)

    @property
    def persen(self) -> float | None:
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


def tambah(
    url: str, nama_file: str, folder_id: str = "", folder_nama: str = ""
) -> Job:
    job = Job(
        url=url,
        nama_file=nama_file.strip(),
        folder_id=folder_id.strip(),
        folder_nama=folder_nama.strip(),
    )
    if not job.nama_file:
        job.nama_sementara = _bersihkan_nama(_nama_dari_url(url))
    DAFTAR[job.id] = job
    ANTREAN.put_nowait(job)
    return job


def tambah_ekstrak(arsip_id: str, arsip_nama: str, folder_induk: str) -> Job:
    """Buat job ekstrak arsip dari File Manager.

    arsip_id + arsip_nama berasal dari metadata Drive API (sudah
    divalidasi route), folder_induk = folder berisi arsip itu.
    """
    job = Job(
        url=f"drive://{arsip_id}",
        nama_file=arsip_nama,
        jenis="ekstrak",
        arsip_id=arsip_id,
        arsip_nama=arsip_nama,
        folder_induk=folder_induk,
        folder_id=folder_induk,
    )
    DAFTAR[job.id] = job
    ANTREAN.put_nowait(job)
    return job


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
    """Satu job ekstrak: unduh arsip dari Drive, lalu PER ENTRI —
    ekstrak satu berkas ke folder sementara → unggah ke folder
    '<nama>_extracted' di folder yang sama dengan arsip → hapus berkas
    sementaranya → lanjut entri berikutnya. Disk sementara tidak pernah
    menampung seluruh hasil ekstrak sekaligus (hemat disk untuk arsip
    besar); folder sementara selalu dihapus di akhir."""
    if not drive.terhubung():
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
        access_token = await drive.ambil_access_token(client)

        # Metadata arsip (dari API) untuk ukuran total tahap unduh.
        info = await drive.ambil_info_berkas(job.arsip_id)
        ukuran = info.get("size")
        job.total = int(ukuran) if ukuran and ukuran.isdigit() else None

        dir_sementara = tempfile.mkdtemp(prefix="tcd-ekstrak-")
        nama_folder = _nama_folder_hasil(job.arsip_nama)
        folder_hasil: str | None = None
        berhasil = 0
        dilewati: list[tuple[str, str]] = []
        berhenti = ""
        try:
            path_arsip = os.path.join(dir_sementara, "arsip.bin")
            job.terunduh = await drive.unduh_berkas(
                client, access_token, job.arsip_id, path_arsip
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
                baru = await drive.buat_folder(
                    client, access_token, nama, induk_id
                )
                cache_subfolder[rel_dir] = baru
                return baru

            def progres(n: int):
                job.terunggah += n
                job.catat_kecepatan()

            iterator = ekstrak.iter_ekstrak(
                path_arsip,
                job.arsip_nama,
                os.path.join(dir_sementara, "kerja"),
            )
            while True:
                # Ekstrak satu entri berjalan di thread (kerja blokir:
                # baca arsip / panggil 7z); unggahnya tetap async.
                ev = await asyncio.to_thread(next, iterator, None)
                if ev is None:
                    break
                if ev["tipe"] == "lewat":
                    dilewati.append((ev["nama"], ev["alasan"]))
                    continue
                if ev["tipe"] == "berhenti":
                    berhenti = ev["alasan"]
                    break
                # Folder hasil dibuat malas — hanya bila benar-benar
                # ada berkas yang bisa diunggah.
                if folder_hasil is None:
                    folder_hasil = await drive.buat_folder(
                        client, access_token, nama_folder, job.folder_induk
                    )
                    drive.batalkan_cache_folder()
                    cache_subfolder[""] = folder_hasil
                rel = ev["rel"]
                rel_dir, _, nama_berkas = rel.rpartition("/")
                tujuan_id = await pastikan_subfolder(rel_dir)
                try:
                    await drive.unggah_berkas_lokal(
                        client,
                        access_token,
                        ev["path"],
                        nama_berkas,
                        tujuan_id,
                        on_progres=progres,
                    )
                finally:
                    # Hemat disk: berkas hasil entri ini langsung dibuang
                    # sesudah diunggah, sebelum entri berikutnya diekstrak.
                    os.unlink(ev["path"])
                berhasil += 1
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
    job.kecepatan = 0.0
    job.tautan_drive = (
        f"https://drive.google.com/drive/folders/{folder_hasil}"
    )
    ringkas = (
        f"{berhasil} berkas diekstrak ke folder "
        f"'{nama_folder}' ({format_ukuran_lokal(job.terunggah)})"
    )
    if dilewati:
        ringkas += (
            f"; {len(dilewati)} entri dilewati "
            "(batas jumlah berkas atau keamanan)"
        )
    if berhenti:
        ringkas += f"; berhenti lebih awal: {berhenti}"
    job.catatan = ringkas


def format_ukuran_lokal(n: int) -> str:
    """Format ukuran ringkas untuk catatan job (duplikasi kecil dari
    main.format_ukuran agar jobs tidak mengimpor main)."""
    nilai = float(n)
    for satuan in ("B", "KB", "MB", "GB", "TB"):
        if nilai < 1024 or satuan == "TB":
            return f"{nilai:.1f} {satuan}" if satuan != "B" else f"{int(nilai)} B"
        nilai /= 1024
    return "?"


async def _proses(job: Job):
    """Satu job: unduh streaming → buffer potongan → unggah resumable."""
    if job.jenis == "ekstrak":
        await _proses_ekstrak(job)
        return
    if not drive.terhubung():
        raise RuntimeError(
            "Google Drive belum terhubung — isi GOOGLE_CLIENT_ID, "
            "GOOGLE_CLIENT_SECRET, dan GOOGLE_REFRESH_TOKEN di environment "
            "Koyeb (atau hubungkan lewat tombol di halaman utama), lalu coba lagi."
        )

    job.status = "jalan"
    timeout = httpx.Timeout(connect=30.0, read=120.0, write=60.0, pool=30.0)
    async with httpx.AsyncClient(
        timeout=timeout, follow_redirects=True, headers={"User-Agent": USER_AGENT}
    ) as client:
        access_token = await drive.ambil_access_token(client)

        async with client.stream("GET", job.url) as resp:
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

            sesi = await drive.mulai_sesi_unggah(
                client,
                access_token,
                job.nama_file,
                resp.headers.get("Content-Type", "application/octet-stream"),
                job.total,
                job.folder_id,
            )

            buffer = bytearray()
            posisi = 0  # byte yang sudah terkirim ke Drive
            hasil = None

            async def kirim(data: bytes, terakhir: bool):
                nonlocal posisi, hasil, access_token
                total_akhir = job.terunduh if terakhir else None
                try:
                    hasil = await drive.kirim_potongan(
                        client, sesi, data, posisi, total_akhir
                    )
                except httpx.HTTPStatusError as e:
                    if e.response.status_code != 401:
                        raise
                    # Access token kedaluwarsa di tengah unggahan panjang:
                    # segarkan sekali lalu ulangi potongan yang sama.
                    access_token = await drive.ambil_access_token(client)
                    hasil = await drive.kirim_potongan(
                        client, sesi, data, posisi, total_akhir
                    )
                posisi += len(data)
                job.terunggah = posisi
                job.catat_kecepatan()

            async for potongan in resp.aiter_bytes(64 * 1024):
                job.terunduh += len(potongan)
                buffer.extend(potongan)
                # Pipa: kirim hanya potongan penuh kelipatan 256 KB;
                # sisanya tetap di buffer (maks ±4 MB) menunggu potongan berikut.
                while len(buffer) >= drive.UKURAN_POTONGAN:
                    await kirim(bytes(buffer[: drive.UKURAN_POTONGAN]), False)
                    del buffer[: drive.UKURAN_POTONGAN]

            # Potongan terakhir menandai total akhir → unggahan selesai.
            await kirim(bytes(buffer), True)
            buffer.clear()

    job.status = "selesai"
    job.kecepatan = 0.0
    if hasil and hasil.get("id"):
        job.tautan_drive = (
            f"https://drive.google.com/file/d/{hasil['id']}/view"
        )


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
