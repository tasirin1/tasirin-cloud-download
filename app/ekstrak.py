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

Arsip terproteksi kata sandi TIDAK didukung: job gagal dengan pesan
jujur, bukan traceback. Begitu juga bila biner `7z` tidak ada di PATH.
"""

import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path

MAKS_BERKAS = 500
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


def _daftar_7z(path_arsip: str) -> list[dict]:
    """Daftar isi arsip lewat `7z l -slt`.

    Mengembalikan [{"nama", "ukuran", "folder", "symlink"}, ...] untuk
    SEMUA entri (penyaringan keamanan dilakukan pemanggil iterasi).
    Melempar ValueError(PESAN_SANDI) bila arsip terproteksi, RuntimeError
    bila 7z tidak ada / arsip tidak terbaca.
    """
    biner = _biner_7z()
    proc = subprocess.run(
        [biner, "l", "-slt", "--", path_arsip],
        capture_output=True, text=True, timeout=600,
    )
    keluaran = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0:
        if _sepertinya_sandi(keluaran):
            raise ValueError(PESAN_SANDI)
        raise RuntimeError(
            "7z tidak bisa membaca arsip ini (mungkin rusak atau bukan "
            "arsip yang dikenal)."
        )

    # Parse blok "Kunci = Nilai" yang dipisahkan baris kosong / garis.
    entri: list[dict] = []
    blok: dict = {}

    def simpan():
        if not blok:
            return
        # Blok kepala arsip punya kunci Type — bukan entri isi.
        if "Type" in blok or "Path" not in blok:
            return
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

    for baris in (proc.stdout or "").splitlines():
        if not baris.strip() or set(baris.strip()) == {"-"}:
            simpan()
            blok = {}
            continue
        kunci, sep, nilai = baris.partition(" = ")
        if sep:
            blok[kunci.strip()] = nilai.strip()
    simpan()
    return entri


def _ekstrak_satu_7z(
    biner: str, path_arsip: str, nama_entri: str, tmp: Path,
    sisa_anggaran: int,
) -> int:
    """Ekstrak SATU entri ke berkas tmp lewat `7z e -so` (aliran stdout).

    Mengembalikan byte yang ditulis. BatasTotalError bila melewati sisa
    anggaran; ValueError(PESAN_SANDI) bila 7z menolak karena sandi;
    RuntimeError untuk kegagalan 7z lain.
    """
    proc = subprocess.Popen(
        [biner, "e", "-so", "--", path_arsip, nama_entri],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    ditulis = 0
    try:
        with open(tmp, "wb") as keluar:
            while True:
                potongan = proc.stdout.read(_UKURAN_BACA)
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
        proc.wait(timeout=600)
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
            f"'{nama_entri}': {galat.strip()[:200] or 'galat tidak dikenal'}"
        )
    return ditulis


def _iter_7z(path_arsip: str, tmp: Path, maks_berkas: int, maks_total: int):
    biner = _biner_7z()
    daftar = _daftar_7z(path_arsip)
    total = 0
    jumlah = 0
    for e in daftar:
        if e["folder"]:
            continue
        nama = e["nama"]
        if e["symlink"]:
            yield {"tipe": "lewat", "nama": nama,
                   "alasan": "symlink tidak didukung"}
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
            ditulis = _ekstrak_satu_7z(
                biner, path_arsip, nama, tmp, maks_total - total
            )
        except BatasTotalError:
            yield {"tipe": "berhenti",
                   "alasan": "batas total ukuran ekstrak "
                             f"({_label_ukuran(maks_total)}) tercapai"}
            return
        total += ditulis
        jumlah += 1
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
    if bawah.endswith(".zip"):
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
