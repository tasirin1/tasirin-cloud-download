"""Mesin unduh video berbasis yt-dlp (padanan server dari fitur
ekstraktor media sosial Tasirin Download Manager).

Dua tanggung jawab:
- `url_video(url)`: deteksi murni — URL termasuk video bila ada
  extractor yt-dlp NON-generic yang cocok (YouTube, TikTok, Instagram,
  Facebook, X/Twitter, Vimeo, Dailymotion, Twitch, Reddit, dan ±1.700
  situs lain dari daftar extractor yt-dlp sendiri — bukan daftar
  hardcode). URL berkas langsung / yang hanya cocok extractor generic
  BUKAN video → job unduh biasa.
- `unduh_video(url, dir_tujuan, kait_progres, maks_ukuran)`: unduh
  sinkron (dijalankan di thread oleh jobs) ke berkas sementara lokal,
  maks 1080p, digabung ke MP4 bila ffmpeg tersedia. Mengembalikan
  info berkas hasil; kegagalan dilempar sebagai VideoError berisi
  pesan asli yt-dlp yang diringkas manusiawi (bukan traceback).

Batas jujur: situs yang mewajibkan login, konten dibatasi umur, atau
situs yang memblokir IP pusat data (YouTube kerap begini) akan GAGAL —
pesan kesalahan aslinya diteruskan ke catatan/error job apa adanya.
"""

import json
import os
import re
import shutil
import time

_KELAS_EKSTRAKTOR: list | None = None

# Tenggat waktu total satu job video (issue #21) — sama dengan
# tenggat job unduh URL biasa.
BATAS_WAKTU_VIDEO = 3 * 3600  # detik


class VideoError(Exception):
    """Kegagalan unduh video dengan pesan yang layak tampil ke pengguna."""


def _kelas_ekstraktor() -> list:
    """Daftar kelas extractor yt-dlp non-generic (di-cache; impor
    yt-dlp malas supaya modul aplikasi lain tidak ikut menanggung
    waktu impornya)."""
    global _KELAS_EKSTRAKTOR
    if _KELAS_EKSTRAKTOR is None:
        from yt_dlp.extractor import gen_extractor_classes

        _KELAS_EKSTRAKTOR = [
            k for k in gen_extractor_classes()
            if k.__name__ != "GenericIE"
        ]
    return _KELAS_EKSTRAKTOR


def url_video(url: str) -> bool:
    """True bila URL dikenali extractor yt-dlp non-generic (tautan
    halaman video/media), False untuk URL berkas langsung/generic.

    Fungsi ini murni mencocokkan pola URL — tidak menyentuh jaringan.
    """
    if not url or not url.startswith(("http://", "https://")):
        return False
    for kelas in _kelas_ekstraktor():
        try:
            if kelas.suitable(url):
                return True
        except Exception:
            continue
    return False


class _LoggerDiam:
    """Logger yt-dlp: telan debug/warning; kesalahan datang lewat
    pengecualian DownloadError, bukan lewat logger."""

    def debug(self, *args):
        pass

    def warning(self, *args):
        pass

    def error(self, *args):
        pass


def _ringkas_pesan_galat(teks: str) -> str:
    """Ringkas pesan kesalahan yt-dlp jadi satu baris manusiawi:
    ambil baris ERROR pertama, buang awalan 'ERROR: ' dan petunjuk
    panjang khas yt-dlp (URL pelaporan dsb.), batasi ±280 karakter.

    Kasus khusus perapian ffmpeg: pesan yt-dlp memuat stderr ffmpeg
    LENGKAP — baris pertamanya cuma banner (libav*/libpostproc)
    sedangkan sebab sebenarnya ada di baris terakhir. Bila ffmpeg
    crash tanpa pesan (mis. segfault: stderr berhenti di banner),
    tak ada sebab yang bisa dikutip — kembalikan pesan manusiawi
    yang menyebut ffmpeg berhenti mendadak, bukan pecahan banner.
    """
    teks_asli = (teks or "").strip()
    teks = teks_asli
    for baris in teks.splitlines():
        baris = baris.strip()
        if baris.startswith("ERROR:"):
            teks = baris[len("ERROR:"):].strip()
            break
    else:
        teks = teks.splitlines()[0].strip() if teks else ""
    if "postprocessing" in teks_asli.lower():
        baris_isi = [b.strip() for b in teks_asli.splitlines()
                     if b.strip()]
        # Sebab sebenarnya biasanya di baris terakhir stderr ffmpeg.
        # Baris pembungkus "ERROR: Postprocessing: ..." sendiri
        # bukan sebab — kupas dulu awalan ERROR: dan lewati bila
        # sisanya cuma banner.
        for baris in reversed(baris_isi):
            isi = baris
            if isi.lower().startswith("error:"):
                isi = isi[len("error:"):].strip()
            if isi.lower().startswith("postprocessing:"):
                isi = isi[len("postprocessing:"):].strip()
            rendah = isi.lower()
            if any(k in rendah for k in (
                    "error", "invalid", "failed", "could not",
                    "unable", "no such", "not found", "exited",
                    "moov", "unsupport")):
                hasil = re.sub(r"\s+", " ", isi).strip()
                return (hasil[:277].rstrip() + "…"
                        if len(hasil) > 280 else hasil)
        if "libpostproc" in teks_asli or "libav" in teks_asli:
            return ("Perapian video gagal: ffmpeg berhenti mendadak "
                    "saat merapikan hasil unduhan.")
    # Petunjuk baku yt-dlp yang tidak membantu pengguna akhir.
    for penanda in (
        "; please report this issue",
        ". See  https://github.com/yt-dlp",
        " See  https://github.com/yt-dlp",
        " Use --cookies",
        " Please use --cookies",
    ):
        posisi = teks.find(penanda)
        if posisi > 0:
            teks = teks[:posisi].rstrip(" .;")
    teks = re.sub(r"\s+", " ", teks).strip()
    if len(teks) > 280:
        teks = teks[:277].rstrip() + "…"
    return teks or "Unduhan video gagal tanpa pesan kesalahan."


def unduh_video(
    url: str,
    dir_tujuan: str,
    kait_progres=None,
    maks_ukuran: int = 4 * 1024 * 1024 * 1024,
) -> dict:
    """Unduh satu video ke `dir_tujuan` (folder sementara milik job).

    kait_progres(terunduh: int, total: int | None, kecepatan: float)
    dipanggil yt-dlp dari thread ini tiap potongan tiba.
    Mengembalikan {"path", "judul", "ekstensi", "ukuran", "situs",
    "playlist"} — path menunjuk berkas hasil akhir di dir_tujuan.
    Melempar VideoError untuk semua kegagalan yang diharapkan.
    """
    import yt_dlp
    from yt_dlp.utils import DownloadError

    ffmpeg_ada = shutil.which("ffmpeg") is not None
    if ffmpeg_ada:
        # Video+audio terpisah digabung jadi MP4 (maks 1080p).
        format_pilih = "bv*[height<=1080]+ba/b[height<=1080]/b"
    else:
        # Tanpa ffmpeg tidak bisa menggabung aliran terpisah —
        # ambil berkas tunggal terbaik maks 1080p.
        format_pilih = "b[height<=1080]/b"

    mulai_unduh = time.monotonic()

    def _total_sementara() -> int:
        """Total byte SEMUA berkas di folder job saat ini."""
        total = 0
        try:
            for nama in os.listdir(dir_tujuan):
                try:
                    total += os.path.getsize(
                        os.path.join(dir_tujuan, nama)
                    )
                except OSError:
                    pass
        except OSError:
            pass
        return total

    def kait(d: dict):
        # Tenggat waktu TOTAL satu job video (issue #21):
        # socket_timeout hanya membatasi jeda antar-paket, jadi
        # server yang menetes pelan bisa menahan job selamanya.
        # Kait progres terpicu di setiap potongan yang tiba — di
        # situlah tenggat diperiksa.
        if time.monotonic() - mulai_unduh > BATAS_WAKTU_VIDEO:
            raise VideoError(
                "Unduhan video melewati batas waktu "
                f"{BATAS_WAKTU_VIDEO // 3600} jam — dihentikan."
            )
        # Batas ukuran berlaku untuk TOTAL satu job (issue #19):
        # aliran video + audio terpisah dihitung BERSAMA — dulu
        # batas 4 GB berlaku per berkas (max_filesize yt-dlp), jadi
        # pasangan aliran bisa mengisi disk hampir 2x lipatnya.
        if _total_sementara() > maks_ukuran:
            raise VideoError(
                "Total unduhan video melewati batas ukuran 4 GB "
                "— unduhan dihentikan."
            )
        if kait_progres is None:
            return
        if d.get("status") == "downloading":
            terunduh = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            kait_progres(terunduh, total, d.get("speed") or 0.0)
        elif d.get("status") == "finished":
            total = d.get("total_bytes") or d.get("downloaded_bytes") or 0
            kait_progres(total, total, 0.0)

    opsi: dict = {
        "format": format_pilih,
        "outtmpl": os.path.join(dir_tujuan, "%(id)s.%(ext)s"),
        "progress_hooks": [kait],
        "logger": _LoggerDiam(),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        # Playlist MURNI: noplaylist saja TIDAK membatasi (itu hanya
        # untuk URL gabungan video+playlist) — playlistend=1 yang
        # membuat yt-dlp hanya memproses & mengunduh entri pertama
        # (issue #3).
        "playlistend": 1,
        "restrictfilenames": False,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "max_filesize": maks_ukuran,
    }
    if ffmpeg_ada:
        opsi["merge_output_format"] = "mp4"
    # Impersonasi peramban via curl-cffi (issue #40): dependensinya
    # terpasang sejak v0.10.0 dan diklaim CHANGELOG, tetapi opsi
    # yt-dlp-nya tidak pernah dipasang jadi pustakanya mati. Kini
    # dipasang beneran bila curl_cffi tersedia; bila target
    # impersonasi ditolak yt-dlp, unduhan diulang TANPA impersonasi
    # supaya tidak ada situs yang tadinya bisa jadi gagal karenanya.
    # BENTUK opsi wajib objek ImpersonateTarget, BUKAN string
    # "chrome": yt-dlp 2026.11.23 memeriksa tipe target dengan
    # assert di YoutubeDL.__init__ — string mentah melempar
    # AssertionError TANPA pesan, yang di UI tampil sebagai
    # "gagal tanpa pesan kesalahan" (kejadian nyata 2026-12-01:
    # semua job video sejak perbaikan #40 mati bisu karenanya;
    # terbukti dengan yt-dlp versi pin yang sama).
    import importlib.util

    if importlib.util.find_spec("curl_cffi") is not None:
        try:
            from yt_dlp.networking.impersonate import ImpersonateTarget

            opsi["impersonate"] = ImpersonateTarget.from_str("chrome")
        except Exception:
            pass

    def _ekstrak(opsi_coba: dict):
        with yt_dlp.YoutubeDL(opsi_coba) as ydl:
            return ydl.extract_info(url, download=True)

    opsi_tanpa = {
        k: v for k, v in opsi.items() if k != "impersonate"
    }
    FORMAT_PROGRESIF = "b[protocol=https]/b[height<=1080]/b"

    def _ke_progresif(dasar: dict) -> dict:
        # Berkas progresif langsung (satu berkas https) — tidak
        # butuh penggabungan/perapian ffmpeg sama sekali.
        hasil = dict(dasar)
        hasil["format"] = FORMAT_PROGRESIF
        hasil.pop("merge_output_format", None)
        return hasil

    def _gagal_perapian(e: BaseException) -> bool:
        # Galat dari tahap perapian sesudah unduhan selesai:
        # pesan Postprocessing yt-dlp, ffprobe hilang/rusak, atau
        # JSON metadata kosong (ffprobe crash tanpa keluaran).
        teks = str(e).lower()
        return ("postprocess" in teks or "ffprobe" in teks
                or isinstance(e, json.JSONDecodeError))

    def _ekstrak_berurutan():
        """Percobaan berurutan: (1) opsi penuh; bila target
        impersonasi ditolak -> (2) tanpa impersonasi; bila perapian
        ffmpeg gagal -> (3) format progresif yang tidak butuh
        perapian. Galat yang bukan ketiganya diteruskan apa adanya
        ke penangan luar (jadi VideoError)."""
        opsi_kerja = opsi
        coba_tanpa_impersonasi = False
        while True:
            try:
                return _ekstrak(opsi_kerja)
            except DownloadError as e:
                if ("impersonate" in opsi_kerja
                        and "impersonat" in str(e).lower()
                        and not coba_tanpa_impersonasi):
                    coba_tanpa_impersonasi = True
                    opsi_kerja = opsi_tanpa
                    continue
                if (_gagal_perapian(e)
                        and opsi_kerja.get("format") != FORMAT_PROGRESIF):
                    # Perapian ffmpeg gagal (terbukti 2026-12-01:
                    # ffmpeg 7.0.2-statis segfault pada keluaran HLS
                    # situs ini) — ulang dari format progresif yang
                    # tidak butuh perapian.
                    opsi_kerja = _ke_progresif(opsi_kerja)
                    continue
                raise
            except AssertionError:
                # Target impersonasi ditolak pemeriksaan tipe yt-dlp
                # (AssertionError bisu) — ulang tanpa impersonasi.
                if ("impersonate" in opsi_kerja
                        and not coba_tanpa_impersonasi):
                    coba_tanpa_impersonasi = True
                    opsi_kerja = opsi_tanpa
                    continue
                raise
            except Exception as e:
                if (_gagal_perapian(e)
                        and opsi_kerja.get("format") != FORMAT_PROGRESIF):
                    opsi_kerja = _ke_progresif(opsi_kerja)
                    continue
                raise

    try:
        info = _ekstrak_berurutan()
    except DownloadError as e:
        if not str(e).strip():
            raise VideoError(
                "Unduhan video gagal tanpa pesan kesalahan "
                "(DownloadError)."
            ) from e
        raise VideoError(_ringkas_pesan_galat(str(e))) from e
    except VideoError:
        raise
    except Exception as e:  # jaringan/ssl/dsb. — tetap tanpa traceback
        if not str(e).strip():
            # Galat bisu (mis. AssertionError dari pustaka): sebut
            # nama kelasnya supaya kegagalan berikutnya tidak tampil
            # sebagai "tanpa pesan kesalahan" yang tak tertelusur.
            raise VideoError(
                "Unduhan video gagal tanpa pesan kesalahan "
                f"({e.__class__.__name__})."
            ) from e
        raise VideoError(_ringkas_pesan_galat(str(e))) from e

    if info is None:
        raise VideoError("Situs tidak mengembalikan info video.")

    playlist = False
    if info.get("_type") == "playlist" or "entries" in info:
        # noplaylist membatasi URL gabungan watch+list ke satu video;
        # playlist murni dibatasi playlistend=1 ke entri pertama, dan
        # entri pertama itulah yang diambil di sini.
        entri = [e for e in (info.get("entries") or []) if e]
        if not entri:
            raise VideoError("Playlist kosong / tidak ada video yang "
                             "bisa diunduh.")
        info = entri[0]
        playlist = True

    unduhan = info.get("requested_downloads") or []
    path = ""
    if unduhan:
        path = unduhan[0].get("filepath") or ""
    if not path or not os.path.isfile(path):
        # Cadangan: tanya yt-dlp nama berkas hasil info ini.
        try:
            with yt_dlp.YoutubeDL({"logger": _LoggerDiam(),
                                   "quiet": True}) as ydl:
                kandidat = ydl.prepare_filename(info)
        except Exception:
            kandidat = ""
        if kandidat and os.path.isfile(kandidat):
            path = kandidat
    if not path or not os.path.isfile(path):
        raise VideoError("Unduhan selesai tapi berkas hasil tidak "
                         "ditemukan di server.")

    ukuran = os.path.getsize(path)
    if ukuran <= 0:
        raise VideoError("Berkas video hasil unduhan kosong.")
    if ukuran > maks_ukuran:
        raise VideoError(
            "Video hasil unduhan melewati batas ukuran 4 GB."
        )
    ekstensi = os.path.splitext(path)[1].lstrip(".").lower()
    return {
        "path": path,
        "judul": (info.get("title") or "").strip(),
        "ekstensi": ekstensi,
        "ukuran": ukuran,
        "situs": info.get("extractor_key") or info.get("extractor") or "",
        "playlist": playlist,
    }
