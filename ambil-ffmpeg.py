"""Unduh ffmpeg STATIS saat build Docker (issue #48).

Dipanggil Dockerfile satu kali lalu berkas ini dihapus dari image.
Paket ffmpeg Debian menarik ±347 paket dependensi (terukur simulasi
apt Debian trixie dari basis kosong), padahal kebutuhan aplikasi
hanya menggabungkan aliran video+audio untuk yt-dlp. Biner statis
dari johnvansickle.com (sumber build statis ffmpeg yang lazim)
dipasang sendiri: 77 MB, tanpa rantai dependensi.

Versi + sha256 DIPIN (selaras aturan pin issue #41): build gagal
keras bila tarball berubah isinya.
"""

import hashlib
import io
import os
import tarfile
import urllib.request

VERSI = "7.0.2"
NAMA_TARBALL = f"ffmpeg-{VERSI}-amd64-static.tar.xz"
URL = f"https://johnvansickle.com/ffmpeg/releases/{NAMA_TARBALL}"
SHA256 = "abda8d77ce8309141f83ab8edf0596834087c52467f6badf376a6a2a4c87cf67"
TUJUAN = "/usr/local/bin/ffmpeg"


def main() -> None:
    print(f"Mengunduh {URL} ...")
    with urllib.request.urlopen(URL, timeout=180) as resp:
        data = resp.read()
    cocok = hashlib.sha256(data).hexdigest() == SHA256
    if not cocok:
        raise SystemExit("SHA256 tarball ffmpeg TIDAK cocok — build dibatalkan.")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:xz") as tf:
        sumber = tf.extractfile(f"ffmpeg-{VERSI}-amd64-static/ffmpeg")
        if sumber is None:
            raise SystemExit("Biner ffmpeg tidak ada di dalam tarball.")
        with open(TUJUAN, "wb") as keluar:
            keluar.write(sumber.read())
    os.chmod(TUJUAN, 0o755)
    print(f"ffmpeg statis {VERSI} terpasang di {TUJUAN}.")


if __name__ == "__main__":
    main()
