"""Ekstraksi arsip yang AMAN dan HEMAT DISK.

Dipakai File Manager untuk mengekstrak arsip dari Google Drive di server.
Alurnya PER ENTRI: satu berkas hasil diekstrak ke berkas sementara →
diunggah pemanggil → berkas sementara dihapus → lanjut entri berikutnya.
Disk sementara tidak pernah menampung seluruh hasil ekstrak sekaligus;
puncaknya = arsip itu sendiri + satu berkas hasil terbesar.

Aturan keamanan yang ditegakkan di sini:

- Path traversal (`../`, path absolut) DITOLAK.
- Symlink / hardlink / berkas perangkat di dalam arsip DILEWATI.
- Batas jumlah berkas: MAKS_BERKAS (500).
- Batas total ukuran hasil ekstrak: MAKS_TOTAL (4 GB) — dihitung dari
  byte yang BENAR-BENAR ditulis, bukan sekadar klaim header arsip.
- Ekstrak tidak pernah menulis di luar direktori kerja yang diberikan.

Format didukung: .zip, .tar, .tar.gz, .tgz (pustaka standar Python) dan
.rar, .7z (lewat biner `7z` dari p7zip-full di image Docker). Format
lain (.tar.bz2, .tar.xz, ...) dikenal sebagai arsip tetapi TIDAK
didukung — pemanggil menampilkan keterangan itu ke pengguna.

Arsip terproteksi kata sandi TIDAK didukung: untuk .rar/.7z job
gagal dengan pesan jujur (bukan traceback); untuk .zip, entri yang
tidak terenkripsi tetap diekstrak dan entri terenkripsi dicatat
TERSENDIRI di ringkasan job ("N berkas terenkripsi kata sandi")
supaya tidak dikira berhasil penuh (issue #43). Begitu juga bila
biner `7z` tidak ada di PATH.

Modul ini juga menyediakan deteksi arsip/pecahan volume
(`pecahan_atau_arsip`) dan pengelompokan set multi-volume
(`kelompokkan_set`) yang dipakai ekstrak BERSARANG di app/jobs.py:
arsip di dalam arsip (pola rilis scene: set .rar + .r00... di dalam
arsip luar) dibuka lapis demi lapis sampai ketemu isi aslinya.
"""

import gzip
import lzma
import os
import re
import select
import shutil
import subprocess
import tarfile
import time
import zipfile
import zlib
from pathlib import Path

MAKS_BERKAS = 500
# Batas waktu SATU pemanggilan 7z (daftar isi / satu entri), detik.
BATAS_WAKTU_7Z = 600
MAKS_TOTAL = 4 * 1024 * 1024 * 1024  # 4 GB

EKSTENSI_DIDUKUNG = (".zip", ".tar.gz", ".tgz", ".tar", ".rar", ".7z")
EKSTENSI_DIKENAL = (
    ".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz",
    ".rar", ".7z",
)
# Teks daftar format untuk UI dan pesan kesalahan.
TEKS_FORMAT = ".zip, .tar, .tar.gz, .tgz, .rar, .7z"

PESAN_TANPA_7Z = (
    "alat ekstrak 7z tidak tersedia di server — arsip .rar/.7z belum "
    "bisa diekstrak"
)
PESAN_SANDI = (
    "Arsip terproteksi kata sandi — tidak bisa diekstrak "
    "(ekstrak dengan kata sandi tidak didukung)."
)

_UKURAN_BACA = 256 * 1024


class BatasTotalError(ValueError):
    """Satu entri membuat total ekstrak melewati MAKS_TOTAL."""


def format_didukung(nama: str) -> bool:
    """True bila ekstrak arsip bernama ini didukung (lihat TEKS_FORMAT)."""
    return (nama or "").lower().endswith(EKSTENSI_DIDUKUNG)


def arsip_dikenal(nama: str) -> bool:
    """True bila nama ini dikenal sebagai arsip (didukung atau tidak)."""
    return (nama or "").lower().endswith(EKSTENSI_DIKENAL)


def _label_ukuran(n: int) -> str:
    if n >= 1024 ** 3:
        return f"{n // 1024 ** 3} GB"
    if n >= 1024 ** 2:
        return f"{n // 1024 ** 2} MB"
    return f"{n} byte"


def _rel_aman(nama: str) -> str | None:
    """Petakan nama entri arsip ke path relatif posix yang aman.

    Mengembalikan None bila jalurnya tidak aman (absolut, mengandung
    `..`, atau kosong sesudah dibersihkan).
    """
    nama = (nama or "").replace("\\", "/")
    if not nama or nama.startswith("/"):
        return None
    bagian = [p for p in nama.split("/") if p not in ("", ".")]
    if not bagian or any(p == ".." for p in bagian):
        return None
    return "/".join(bagian)


def _salin_terbatas(sumber, target: Path, sisa_anggaran: int) -> int:
    """Salin aliran ke berkas target sambil menghitung byte yang ditulis.

    Berhenti (dan menghapus berkas sebagian) bila melewati sisa anggaran
    total ekstrak. Mengembalikan jumlah byte yang ditulis.
    """
    ditulis = 0
    with open(target, "wb") as keluar:
        while True:
            potongan = sumber.read(_UKURAN_BACA)
            if not potongan:
                break
            ditulis += len(potongan)
            if ditulis > sisa_anggaran:
                keluar.close()
                target.unlink(missing_ok=True)
                raise BatasTotalError("batas total ukuran ekstrak terlampaui")
            keluar.write(potongan)
    return ditulis


# ---------- .zip / .tar (pustaka standar) ----------

def _iter_zip(path_arsip: str, tmp: Path, maks_berkas: int, maks_total: int):
    total = 0
    jumlah = 0
    with zipfile.ZipFile(path_arsip) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            nama = info.filename
            # Entri symlink unix di zip: mode berkas 0o120000.
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": "symlink tidak didukung"}
                continue
            if info.flag_bits & 0x1:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": "berkas terenkripsi kata sandi"}
                continue
            rel = _rel_aman(nama)
            if rel is None:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": "jalur tidak aman (path traversal)"}
                continue
            if jumlah >= maks_berkas:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": f"batas jumlah berkas ({maks_berkas})"}
                continue
            try:
                with zf.open(info) as sumber:
                    ditulis = _salin_terbatas(sumber, tmp, maks_total - total)
            except BatasTotalError:
                yield {"tipe": "berhenti",
                       "alasan": "batas total ukuran ekstrak "
                                 f"({_label_ukuran(maks_total)}) tercapai"}
                return
            total += ditulis
            jumlah += 1
            yield {"tipe": "berkas", "rel": rel, "path": str(tmp),
                   "ukuran": ditulis}


def _iter_tar(path_arsip: str, tmp: Path, maks_berkas: int, maks_total: int):
    total = 0
    jumlah = 0
    with tarfile.open(path_arsip, "r:*") as tf:
        for anggota in tf:
            if anggota.isdir():
                continue
            nama = anggota.name
            if not anggota.isfile():
                # Symlink, hardlink, device, fifo — tidak pernah diekstrak.
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": "bukan berkas biasa (symlink/tautan)"}
                continue
            rel = _rel_aman(nama)
            if rel is None:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": "jalur tidak aman (path traversal)"}
                continue
            if jumlah >= maks_berkas:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": f"batas jumlah berkas ({maks_berkas})"}
                continue
            sumber = tf.extractfile(anggota)
            if sumber is None:
                yield {"tipe": "lewat", "nama": nama,
                       "alasan": "isi berkas tidak terbaca"}
                continue
            try:
                ditulis = _salin_terbatas(sumber, tmp, maks_total - total)
            except BatasTotalError:
                yield {"tipe": "berhenti",
                       "alasan": "batas total ukuran ekstrak "
                                 f"({_label_ukuran(maks_total)}) tercapai"}
                return
            total += ditulis
            jumlah += 1
            yield {"tipe": "berkas", "rel": rel, "path": str(tmp),
                   "ukuran": ditulis}


# ---------- .rar / .7z (biner 7z dari p7zip) ----------

def _biner_7z() -> str:
    path = shutil.which("7z")
    if path is None:
        raise RuntimeError(PESAN_TANPA_7Z)
    return path


def _sepertinya_sandi(teks: str) -> bool:
    bawah = (teks or "").lower()
    return "password" in bawah or "encrypted" in bawah


_POLA_PATH_SERVER = re.compile(r"/[\w.\-]+(?:/[\w.\-]+)+")


def _saring_path(teks: str) -> str:
    """Ganti path absolut server (mis. /tmp/.../entri.bin) dalam pesan
    galat alat luar dengan penanda netral (issue #45): pesan itu
    mengalir ke kartu job di UI, dan struktur direktori internal
    aplikasi tidak perlu tampil di sana. Nama berkas relatif dan isi
    diagnostik lain dipertahankan."""
    return _POLA_PATH_SERVER.sub("<path>", teks or "")


def _daftar_7z(path_arsip: str) -> list[dict]:
    """Daftar isi arsip lewat `7z l -slt`.

    Mengembalikan [{"nama", "ukuran", "folder", "symlink"}, ...] untuk
    SEMUA entri (penyaringan keamanan dilakukan pemanggil iterasi).
    Melempar ValueError(PESAN_SANDI) bila arsip terproteksi, RuntimeError
    bila 7z tidak ada / arsip tidak terbaca.
    """
    biner = _biner_7z()
    try:
        proc = subprocess.run(
            [biner, "l", "-slt", "--", path_arsip],
            capture_output=True, text=True, timeout=BATAS_WAKTU_7Z,
        )
    except subprocess.TimeoutExpired:
        # TimeoutExpired BUKAN RuntimeError — tanpa bungkus ini ia
        # lolos dari kontrak modul dan pesannya memuat perintah +
        # path berkas sementara server (issue #18).
        raise RuntimeError(
            "7z melewati batas waktu "
            f"{BATAS_WAKTU_7Z} detik saat membaca daftar isi arsip."
        ) from None
    keluaran = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0:
        if _sepertinya_sandi(keluaran):
            raise ValueError(PESAN_SANDI)
        raise RuntimeError(
            "7z tidak bisa membaca arsip ini (mungkin rusak atau bukan "
            "arsip yang dikenal)."
        )

    # Parse blok "Kunci = Nilai" yang dipisahkan baris kosong / garis.
    # Blok dikumpulkan dulu, entri dibangun sesudahnya: listing arsip
    # TERPECAH (Type = Split, gaya .001 — issue #44) memuat entri semu
    # berisi nama arsip gabungan ("game.7z") yang Path-nya PERSIS sama
    # dengan Path blok kepala arsip dalamnya; entri semu itu bukan
    # berkas isi dan harus dibuang, dan kepala dalamnya baru muncul
    # SESUDAH entri semu itu di listing.
    semua_blok: list[dict] = []
    blok: dict = {}

    def simpan():
        if blok:
            semua_blok.append(dict(blok))

    for baris in (proc.stdout or "").splitlines():
        if not baris.strip() or set(baris.strip()) == {"-"}:
            simpan()
            blok = {}
            continue
        kunci, sep, nilai = baris.partition(" = ")
        if sep:
            blok[kunci.strip()] = nilai.strip()
    simpan()

    nama_kepala = {
        b["Path"] for b in semua_blok if "Type" in b and "Path" in b
    }
    entri: list[dict] = []
    for blok in semua_blok:
        # Blok kepala arsip punya kunci Type — bukan entri isi.
        if "Type" in blok or "Path" not in blok:
            continue
        if blok["Path"] in nama_kepala:
            continue  # entri semu arsip gabungan pada listing Split
        attr = (blok.get("Attributes") or "").strip()
        # Atribut 7z bisa berupa: kunci Folder (7z baru), atribut DOS
        # ("D", "D_"), mode unix ("drwxr-xr-x"), atau gabungannya
        # ("D_ drwxrwx---" pada p7zip 16.02). Periksa semua token.
        folder = (
            blok.get("Folder") == "+"
            or blok["Path"].endswith(("/", "\\"))
        )
        symlink = False
        for token in attr.split():
            if (
                len(token) >= 10
                and token[0] in "dl-"
                and all(c in "rwxstST-" for c in token[1:10])
            ):
                folder = folder or token[0] == "d"
                symlink = symlink or token[0] == "l"
            elif token.startswith("D") and set(token) <= set("DRASH_"):
                folder = True
        # Listing RAR menandai tautan lewat kolom tersendiri.
        if (blok.get("Symbolic Link") or "").strip() or (
            blok.get("Hard Link") or ""
        ).strip():
            symlink = True
        if blok.get("Encrypted") == "+":
            raise ValueError(PESAN_SANDI)
        ukuran_mentah = (blok.get("Size") or "").strip()
        entri.append({
            "nama": blok["Path"],
            "ukuran": int(ukuran_mentah) if ukuran_mentah.isdigit() else None,
            "folder": folder,
            "symlink": symlink,
        })
    return entri


def _ekstrak_satu_7z(
    biner: str, path_arsip: str, nama_entri: str, tmp: Path,
    sisa_anggaran: int, ukuran_harapan: int | None = None,
) -> int:
    """Ekstrak SATU entri ke berkas tmp lewat `7z e -so` (aliran stdout).

    Mengembalikan byte yang ditulis. BatasTotalError bila melewati sisa
    anggaran; ValueError(PESAN_SANDI) bila 7z menolak karena sandi;
    RuntimeError untuk kegagalan 7z lain — TERMASUK bila byte yang
    tertulis tidak sama dengan ukuran entri menurut daftar isi
    (ukuran_harapan): 7z menafsirkan nama entri sebagai POLA wildcard,
    jadi entri bernama 'b*.txt' bisa mengeluarkan gabungan beberapa
    berkas sekaligus (terbukti dengan biner asli — issue #23).
    Pemeriksaan ukuran inilah yang mencegah isi gabungan itu
    terunggah diam-diam atas nama satu entri.
    """
    proc = subprocess.Popen(
        [biner, "e", "-so", "--", path_arsip, nama_entri],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    ditulis = 0
    mulai = time.monotonic()
    try:
        with open(tmp, "wb") as keluar:
            # Baca stdout lewat select + os.read (issue #18):
            # read() biasa bisa memblokir tanpa batas menunggu
            # buffer penuh/EOF sehingga tenggat tidak pernah
            # diperiksa — di sini tenggat diperiksa di SETIAP
            # irisan tunggu select.
            fd = proc.stdout.fileno()
            while True:
                sisa = BATAS_WAKTU_7Z - (time.monotonic() - mulai)
                if sisa <= 0:
                    proc.kill()
                    raise RuntimeError(
                        "7z melewati batas waktu "
                        f"{BATAS_WAKTU_7Z} detik saat mengekstrak "
                        f"entri '{nama_entri}'."
                    )
                siap, _, _ = select.select([fd], [], [], min(sisa, 5.0))
                if not siap:
                    continue
                potongan = os.read(fd, _UKURAN_BACA)
                if not potongan:
                    break
                ditulis += len(potongan)
                if ditulis > sisa_anggaran:
                    proc.kill()
                    keluar.close()
                    tmp.unlink(missing_ok=True)
                    raise BatasTotalError(
                        "batas total ukuran ekstrak terlampaui"
                    )
                keluar.write(potongan)
        try:
            proc.wait(timeout=BATAS_WAKTU_7Z)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise RuntimeError(
                "7z melewati batas waktu "
                f"{BATAS_WAKTU_7Z} detik saat mengekstrak "
                f"entri '{nama_entri}'."
            ) from None
    except BaseException:
        if proc.poll() is None:
            proc.kill()
        raise
    if proc.returncode != 0:
        galat = proc.stderr.read().decode("utf-8", errors="replace")
        tmp.unlink(missing_ok=True)
        if _sepertinya_sandi(galat):
            raise ValueError(PESAN_SANDI)
        raise RuntimeError(
            "7z gagal mengekstrak entri "
            f"'{nama_entri}': "
            f"{_saring_path(galat).strip()[:200] or 'galat tidak dikenal'}"
        )
    if ukuran_harapan is not None and ditulis != ukuran_harapan:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(
            f"Ukuran hasil ekstrak entri '{nama_entri}' tidak cocok "
            f"dengan daftar isi ({ditulis} vs {ukuran_harapan} byte) "
            "— kemungkinan nama entri dianggap pola wildcard oleh "
            "7z; entri dilewati demi keamanan isi."
        )
    return ditulis


# ---------- Mode batch 7z (issue #22) ----------

# Ambang total ukuran TERDEKLARASI agar arsip boleh diekstrak
# sekali jalan (batch). Di atas ini jalur per entri yang dipakai.
AMBANG_BATCH_7Z = 512 * 1024 * 1024


def _ukuran_dir(path: Path) -> int:
    total = 0
    for akar, _dirs, berkas in os.walk(path):
        for nama in berkas:
            try:
                total += os.path.getsize(os.path.join(akar, nama))
            except OSError:
                pass
    return total


def _ekstrak_batch_7z(
    biner: str, path_arsip: str, dir_panggung: Path, maks_total: int
) -> None:
    """Ekstrak SELURUH arsip sekali jalan ke dir_panggung.

    Ukuran direktori dipantau selama proses berjalan: melewati
    maks_total → proses dibunuh (BatasTotalError), jadi arsip yang
    ukuran terdeklarasinya berbohong tetap tidak bisa memenuhi
    disk. ValueError(PESAN_SANDI) untuk arsip bersandi,
    RuntimeError untuk kegagalan 7z lain / melewati batas waktu.
    """
    dir_panggung.mkdir(parents=True, exist_ok=True)
    berkas_galat = dir_panggung.parent / "galat-7z.txt"
    mulai = time.monotonic()
    with open(berkas_galat, "wb") as galat:
        proc = subprocess.Popen(
            [biner, "x", "-y", f"-o{dir_panggung}", "--", path_arsip],
            stdout=subprocess.DEVNULL, stderr=galat,
        )
        try:
            while proc.poll() is None:
                if _ukuran_dir(dir_panggung) > maks_total:
                    proc.kill()
                    raise BatasTotalError(
                        "batas total ukuran ekstrak terlampaui"
                    )
                if time.monotonic() - mulai > BATAS_WAKTU_7Z:
                    proc.kill()
                    raise RuntimeError(
                        "7z melewati batas waktu "
                        f"{BATAS_WAKTU_7Z} detik saat ekstrak batch."
                    )
                time.sleep(0.25)
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
    if proc.returncode != 0:
        try:
            galat_teks = berkas_galat.read_text(errors="replace")
        except OSError:
            galat_teks = ""
        if _sepertinya_sandi(galat_teks):
            raise ValueError(PESAN_SANDI)
        raise RuntimeError("7z gagal mengekstrak arsip ini.")


def _iter_7z(path_arsip: str, tmp: Path, maks_berkas: int, maks_total: int):
    biner = _biner_7z()
    daftar = _daftar_7z(path_arsip)

    # Susun rencana peristiwa mengikuti urutan arsip persis (sama
    # seperti jalur per entri): ("berkas", entri, rel) atau
    # ("lewat", dict peristiwa).
    rencana: list[tuple] = []
    jumlah = 0
    for e in daftar:
        if e["folder"]:
            continue
        nama = e["nama"]
        if e["symlink"]:
            rencana.append(("lewat", {
                "tipe": "lewat", "nama": nama,
                "alasan": "symlink tidak didukung",
            }))
            continue
        rel = _rel_aman(nama)
        if rel is None:
            rencana.append(("lewat", {
                "tipe": "lewat", "nama": nama,
                "alasan": "jalur tidak aman (path traversal)",
            }))
            continue
        if jumlah >= maks_berkas:
            rencana.append(("lewat", {
                "tipe": "lewat", "nama": nama,
                "alasan": f"batas jumlah berkas ({maks_berkas})",
            }))
            continue
        jumlah += 1
        rencana.append(("berkas", e, rel))

    berkas_rencana = [r for r in rencana if r[0] == "berkas"]
    layak_batch = (
        len(berkas_rencana) >= 2
        and len(berkas_rencana) == len(rencana)
        and all(
            r[1]["ukuran"] is not None for r in berkas_rencana
        )
        and sum(r[1]["ukuran"] for r in berkas_rencana)
        <= AMBANG_BATCH_7Z
    )

    if layak_batch:
        # Mode batch (issue #22): SATU proses 7z untuk seluruh
        # arsip. Jalur lama menjalankan satu proses per entri —
        # pada arsip solid, mengekstrak entri ke-k memaksa
        # dekompresi ulang semua data sebelumnya (O(n²)).
        panggung = tmp.parent / "panggung-7z"
        try:
            try:
                _ekstrak_batch_7z(biner, path_arsip, panggung, maks_total)
            except BatasTotalError:
                yield {
                    "tipe": "berhenti",
                    "alasan": "batas total ukuran ekstrak "
                    f"({_label_ukuran(maks_total)}) tercapai",
                }
                return
            # Peta berkas hasil menurut path relatif posix-nya.
            peta: dict[str, Path] = {}
            for akar, _dirs, berkass in os.walk(panggung):
                for nama_f in berkass:
                    p = Path(akar) / nama_f
                    peta[p.relative_to(panggung).as_posix()] = p
            total = 0
            for _jenis, e, rel in berkas_rencana:
                path_hasil = peta.get(rel)
                if path_hasil is None:
                    raise RuntimeError(
                        "7z tidak menghasilkan berkas untuk entri "
                        f"'{e['nama']}'."
                    )
                ditulis = path_hasil.stat().st_size
                total += ditulis
                if total > maks_total:
                    yield {
                        "tipe": "berhenti",
                        "alasan": "batas total ukuran ekstrak "
                        f"({_label_ukuran(maks_total)}) tercapai",
                    }
                    return
                yield {"tipe": "berkas", "rel": rel,
                       "path": str(path_hasil), "ukuran": ditulis}
            return
        finally:
            shutil.rmtree(panggung, ignore_errors=True)

    # Jalur per entri (arsip besar / ada entri yang dilewati /
    # ukuran tak terdeklarasi): satu proses 7z per entri seperti
    # semula, dengan anggaran sisa ditegakkan saat menyalin.
    total = 0
    for item in rencana:
        if item[0] == "lewat":
            yield item[1]
            continue
        _jenis, e, rel = item
        try:
            ditulis = _ekstrak_satu_7z(
                biner, path_arsip, e["nama"], tmp, maks_total - total,
                ukuran_harapan=e["ukuran"],
            )
        except BatasTotalError:
            yield {"tipe": "berhenti",
                   "alasan": "batas total ukuran ekstrak "
                             f"({_label_ukuran(maks_total)}) tercapai"}
            return
        total += ditulis
        yield {"tipe": "berkas", "rel": rel, "path": str(tmp),
               "ukuran": ditulis}


# ---------- Pintu masuk ----------

def iter_ekstrak(
    path_arsip: str,
    nama_arsip: str,
    dir_kerja: str,
    maks_berkas: int = MAKS_BERKAS,
    maks_total: int = MAKS_TOTAL,
):
    """Generator ekstrak PER ENTRI dari arsip lokal.

    Menghasilkan dict peristiwa:
    - {"tipe": "berkas", "rel": path relatif posix, "path": berkas
      sementara berisi entri ini, "ukuran": byte} — pemanggil WAJIB
      menghapus berkas di "path" sesudah selesai memakainya (diunggah),
      sebelum meminta peristiwa berikutnya.
    - {"tipe": "lewat", "nama": ..., "alasan": ...} — entri dilewati
      (keamanan / batas jumlah berkas).
    - {"tipe": "berhenti", "alasan": ...} — batas total ukuran tercapai;
      iterasi selesai sesudah peristiwa ini.

    Melempar ValueError bila format tidak didukung atau arsip
    terproteksi kata sandi; RuntimeError bila alat ekstrak (7z) tidak
    tersedia atau arsip tidak terbaca.
    """
    kerja = Path(dir_kerja)
    kerja.mkdir(parents=True, exist_ok=True)
    tmp = kerja / "entri.bin"
    bawah = (nama_arsip or "").lower()
    # Galat arsip korup dari pustaka standar (BadZipFile, TarError,
    # EOFError, zlib/lzma/gzip) BUKAN ValueError/RuntimeError —
    # tanpa pembungkus ini ia lolos dari kontrak pengecualian modul
    # ini dan membunuh seluruh job ekstrak bersarang, padahal
    # rancangannya: arsip dalam yang korup diunggah apa adanya
    # (issue #17).
    try:
        if _POLA_VOLUME_ANGKA.search(bawah):
            # Volume pertama set pecahan penomoran mentah: 7z yang
            # membuka — ia membaca .002, .003, ... di folder yang
            # sama secara otomatis (issue #44).
            yield from _iter_7z(path_arsip, tmp, maks_berkas, maks_total)
        elif bawah.endswith(".zip"):
            yield from _iter_zip(path_arsip, tmp, maks_berkas, maks_total)
        elif bawah.endswith((".tar.gz", ".tgz", ".tar")):
            yield from _iter_tar(path_arsip, tmp, maks_berkas, maks_total)
        elif bawah.endswith((".rar", ".7z")):
            yield from _iter_7z(path_arsip, tmp, maks_berkas, maks_total)
        else:
            raise ValueError(
                f"Format arsip tidak didukung: {nama_arsip} "
                f"(yang didukung: {TEKS_FORMAT})"
            )
    except (zipfile.BadZipFile, tarfile.TarError, EOFError,
            zlib.error, lzma.LZMAError, gzip.BadGzipFile) as e:
        raise RuntimeError(
            "Arsip rusak atau tidak terbaca "
            f"({e.__class__.__name__}: {_saring_path(str(e))})"
        ) from e


# ---------- Deteksi arsip & pecahan volume (ekstrak bersarang) ----------

_PECAHAN_RAR_LAMA = re.compile(r"\.r\d{2}$", re.IGNORECASE)
_PECAHAN_ZIP_LAMA = re.compile(r"\.z\d{2}$", re.IGNORECASE)
_POLA_VOLUME_PART = re.compile(r"\.part(\d+)\.(rar|zip|7z)$", re.IGNORECASE)
# Pecahan gaya penomoran mentah: "game.7z.001", "game.zip.002", ...
_POLA_VOLUME_ANGKA = re.compile(r"\.(rar|zip|7z)\.(\d{3})$", re.IGNORECASE)


def pecahan_atau_arsip(nama: str) -> bool:
    """True bila nama berkas adalah arsip yang didukung ATAU pecahan
    volume dari set arsip multi-volume:

    - ekstensi arsip yang didukung (lihat TEKS_FORMAT),
    - pecahan RAR lama `.r00`–`.r99`,
    - pecahan ZIP lama `.z01`–`.z99`,
    - pola `.part<angka>.rar` / `.zip` / `.7z`,
    - pecahan penomoran mentah `.<ekstensi>.NNN` (mis. `.7z.001`).

    Dipakai ekstrak bersarang (app/jobs.py): berkas yang True DITAHAN
    dulu di disk lokal (staging) untuk dicoba dibuka lagi sebagai
    lapis berikutnya, bukan langsung diunggah sebagai hasil akhir.
    """
    bawah = (nama or "").lower()
    if format_didukung(bawah):
        return True
    if _PECAHAN_RAR_LAMA.search(bawah) or _PECAHAN_ZIP_LAMA.search(bawah):
        return True
    if _POLA_VOLUME_ANGKA.search(bawah):
        return True
    return bool(_POLA_VOLUME_PART.search(bawah))


def _urai_entri_set(rel: str) -> tuple[str, str, str, int | None]:
    """Uraikan path relatif berkas staging menjadi kunci pengelompokan
    set: (folder, batang, kategori, nomor_part).

    - "X.7z.003"      → ("", "X", "angka-7z", 3) — pecahan penomoran
      mentah; volume pertamanya ".001"
    - "X.part3.rar"   → ("", "X", "part-rar", 3) — ekstensi akhir
      IKUT jadi pembeda: set .part*.rar dan .part*.zip yang bernama
      sama adalah dua set BERBEDA (dulu tercampur jadi satu grup
      dan set kedua terhapus tanpa pernah dibuka — issue #20)
    - "X.r07"         → ("", "X", "rar", None) — pecahan RAR lama
    - "X.rar"         → ("", "X", "rar", None) — kepala/volume pertama
    - "X.z02"/"X.zip" → kategori "zip", pola yang sama
    - "X.7z"          → ("", "X", "7z", None)
    - arsip lain (mis. ".tar.gz") → kategori "tunggal", batang = nama utuh
    """
    folder, _, nama = (rel or "").rpartition("/")
    bawah = nama.lower()
    m = _POLA_VOLUME_ANGKA.search(bawah)
    if m:
        return (
            folder, nama[: m.start()],
            f"angka-{m.group(1).lower()}", int(m.group(2)),
        )
    m = _POLA_VOLUME_PART.search(bawah)
    if m:
        return (
            folder, nama[: m.start()],
            f"part-{m.group(2).lower()}", int(m.group(1)),
        )
    m = _PECAHAN_RAR_LAMA.search(bawah)
    if m:
        return folder, nama[: m.start()], "rar", None
    m = _PECAHAN_ZIP_LAMA.search(bawah)
    if m:
        return folder, nama[: m.start()], "zip", None
    for ekst, kategori in ((".rar", "rar"), (".zip", "zip"), (".7z", "7z")):
        if bawah.endswith(ekst):
            return folder, nama[: -len(ekst)], kategori, None
    return folder, nama, "tunggal", None


def kelompokkan_set(daftar: list[dict]) -> list[dict]:
    """Kelompokkan berkas staging menjadi set-set arsip.

    `daftar` = list dict berkas staging (kunci "rel" wajib ada; kunci
    lain diteruskan apa adanya). Mengembalikan list set:
    {"dasar": label nama dasar untuk catatan, "pertama": dict volume
    pertama atau None, "anggota": [dict, ...]}.

    Volume pertama ditentukan begini:

    - set ".partN": berkas ".part1.*" (tanpa part1 = tidak lengkap);
    - set ".NNN": berkas ".001" (tanpa .001 = tidak lengkap);
    - set RAR/ZIP lama: berkas ".rar"/".zip" yang berdiri di samping
      pecahan ".rNN"/".zNN" (tanpa dia = tidak lengkap);
    - arsip yang berdiri sendiri (tanpa pecahan): dirinya sendiri.
    """
    grup: dict[tuple[str, str, str], list[tuple[dict, int | None]]] = {}
    for entri in daftar:
        folder, batang, kategori, nomor = _urai_entri_set(entri["rel"])
        grup.setdefault((folder, batang, kategori), []).append((entri, nomor))

    hasil: list[dict] = []
    for (folder, batang, kategori), anggota_nomor in grup.items():
        anggota = [e for e, _ in anggota_nomor]
        label = f"{folder}/{batang}" if folder else batang
        if kategori.startswith(("part-", "angka-")):
            pertama = next((e for e, n in anggota_nomor if n == 1), None)
            hasil.append(
                {"dasar": label, "pertama": pertama, "anggota": anggota}
            )
        elif kategori in ("rar", "zip"):
            ekst_kepala = ".rar" if kategori == "rar" else ".zip"
            kepala = [
                e for e in anggota if e["rel"].lower().endswith(ekst_kepala)
            ]
            pecahan = [
                e for e in anggota
                if not e["rel"].lower().endswith(ekst_kepala)
            ]
            if pecahan:
                hasil.append({
                    "dasar": label,
                    "pertama": kepala[0] if kepala else None,
                    "anggota": anggota,
                })
            else:
                # Arsip tunggal tanpa pecahan: set berisi dirinya sendiri.
                for e in anggota:
                    hasil.append(
                        {"dasar": e["rel"], "pertama": e, "anggota": [e]}
                    )
        else:
            for e in anggota:
                hasil.append(
                    {"dasar": e["rel"], "pertama": e, "anggota": [e]}
                )
    return hasil
