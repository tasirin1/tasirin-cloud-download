"""Antrean job unduhan: unduh streaming lalu pipa langsung ke Google Drive.

Job hanya disimpan di memori proses — Koyeb restart berarti daftar bersih
(diterima untuk v1, dijelaskan di README).
"""

import asyncio
import re
import time
import uuid
from dataclasses import dataclass, field
from urllib.parse import unquote, unquote_to_bytes, urlparse

import httpx

from . import drive

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 TasirinCloudDownload/0.2.0"
)

MAKS_PARALEL = 2


@dataclass
class Job:
    url: str
    nama_file: str = ""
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


async def _proses(job: Job):
    """Satu job: unduh streaming → buffer potongan → unggah resumable."""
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
