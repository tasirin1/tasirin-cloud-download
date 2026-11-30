"""Ekstraksi arsip yang AMAN — hanya stdlib (zipfile / tarfile).

Dipakai File Manager untuk mengekstrak arsip dari Google Drive di server.
Aturan keamanan yang ditegakkan di sini:

- Path traversal (`../`, path absolut) DITOLAK.
- Symlink / hardlink / berkas perangkat di dalam arsip DILEWATI.
- Batas jumlah berkas: MAKS_BERKAS (500).
- Batas total ukuran hasil ekstrak: MAKS_TOTAL (500 MB) — dihitung dari
  byte yang BENAR-BENAR ditulis, bukan sekadar klaim header arsip.
- Ekstrak tidak pernah menulis di luar direktori tujuan yang diberikan.

Format didukung: .zip, .tar, .tar.gz, .tgz. Format lain (.rar, .7z,
.tar.bz2, .tar.xz, ...) dikenal sebagai arsip tetapi TIDAK didukung —
pemanggil menampilkan keterangan itu ke pengguna.
"""

import os
import tarfile
import zipfile
from pathlib import Path

MAKS_BERKAS = 500
MAKS_TOTAL = 500 * 1024 * 1024  # 500 MB

EKSTENSI_DIDUKUNG = (".zip", ".tar.gz", ".tgz", ".tar")
EKSTENSI_DIKENAL = (
    ".zip", ".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz",
    ".rar", ".7z",
)

_UKURAN_BACA = 256 * 1024


def format_didukung(nama: str) -> bool:
    """True bila ekstrak arsip bernama ini didukung (.zip/.tar/.tar.gz/.tgz)."""
    return (nama or "").lower().endswith(EKSTENSI_DIDUKUNG)


def arsip_dikenal(nama: str) -> bool:
    """True bila nama ini dikenal sebagai arsip (didukung atau tidak)."""
    return (nama or "").lower().endswith(EKSTENSI_DIKENAL)


def _target_aman(dest: Path, nama: str) -> Path | None:
    """Petakan nama entri arsip ke path di dalam dest.

    Mengembalikan None bila jalurnya tidak aman (absolut, mengandung
    `..`, atau lolos keluar dari dest sesudah resolusi).
    """
    nama = (nama or "").replace("\\", "/")
    if not nama or nama.startswith("/"):
        return None
    bagian = [p for p in nama.split("/") if p not in ("", ".")]
    if not bagian or any(p == ".." for p in bagian):
        return None
    dest_res = dest.resolve()
    target = dest_res.joinpath(*bagian)
    # Pastikan target tetap di dalam dest (menangkap symlink induk dsb.).
    if os.path.commonpath([str(dest_res), str(target)]) != str(dest_res):
        return None
    return target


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
                raise ValueError("batas total ukuran ekstrak terlampaui")
            keluar.write(potongan)
    return ditulis


def _ekstrak_zip(path_arsip: str, dest: Path) -> dict:
    berhasil: list[str] = []
    dilewati: list[tuple[str, str]] = []
    total = 0
    with zipfile.ZipFile(path_arsip) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            nama = info.filename
            if len(berhasil) >= MAKS_BERKAS:
                dilewati.append((nama, "batas jumlah berkas (500)"))
                continue
            # Entri symlink unix di zip: mode berkas 0o120000.
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                dilewati.append((nama, "symlink tidak didukung"))
                continue
            target = _target_aman(dest, nama)
            if target is None:
                dilewati.append((nama, "jalur tidak aman (path traversal)"))
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                with zf.open(info) as sumber:
                    ditulis = _salin_terbatas(sumber, target, MAKS_TOTAL - total)
            except ValueError:
                dilewati.append((nama, "batas total ukuran ekstrak (500 MB)"))
                continue
            total += ditulis
            berhasil.append(target.relative_to(dest.resolve()).as_posix())
    return {"berhasil": berhasil, "dilewati": dilewati, "total_ukuran": total}


def _ekstrak_tar(path_arsip: str, dest: Path) -> dict:
    berhasil: list[str] = []
    dilewati: list[tuple[str, str]] = []
    total = 0
    with tarfile.open(path_arsip, "r:*") as tf:
        for anggota in tf:
            if anggota.isdir():
                continue
            nama = anggota.name
            if not anggota.isfile():
                # Symlink, hardlink, device, fifo — tidak pernah diekstrak.
                dilewati.append((nama, "bukan berkas biasa (symlink/tautan)"))
                continue
            if len(berhasil) >= MAKS_BERKAS:
                dilewati.append((nama, "batas jumlah berkas (500)"))
                continue
            target = _target_aman(dest, nama)
            if target is None:
                dilewati.append((nama, "jalur tidak aman (path traversal)"))
                continue
            sumber = tf.extractfile(anggota)
            if sumber is None:
                dilewati.append((nama, "isi berkas tidak terbaca"))
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                ditulis = _salin_terbatas(sumber, target, MAKS_TOTAL - total)
            except ValueError:
                dilewati.append((nama, "batas total ukuran ekstrak (500 MB)"))
                continue
            total += ditulis
            berhasil.append(target.relative_to(dest.resolve()).as_posix())
    return {"berhasil": berhasil, "dilewati": dilewati, "total_ukuran": total}


def ekstrak_arsip(path_arsip: str, nama_arsip: str, dir_tujuan: str) -> dict:
    """Ekstrak arsip lokal ke dir_tujuan dengan aturan keamanan modul ini.

    Mengembalikan {"berhasil": [path relatif posix, ...],
    "dilewati": [(nama, alasan), ...], "total_ukuran": int}.
    Melempar ValueError bila format tidak didukung.
    """
    dest = Path(dir_tujuan)
    dest.mkdir(parents=True, exist_ok=True)
    bawah = (nama_arsip or "").lower()
    if bawah.endswith(".zip"):
        return _ekstrak_zip(path_arsip, dest)
    if bawah.endswith((".tar.gz", ".tgz", ".tar")):
        return _ekstrak_tar(path_arsip, dest)
    raise ValueError(
        f"Format arsip tidak didukung: {nama_arsip} "
        "(yang didukung: .zip, .tar, .tar.gz, .tgz)"
    )
