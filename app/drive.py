"""Klien Google Drive: OAuth2 + unggah resumable streaming.

Semua kredensial dibaca dari environment variable — tidak ada secret
yang disimpan di kode, di disk, atau di repo.
"""

import asyncio
import contextvars
import os
import re
import time
from contextlib import contextmanager

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable"
FILES_URL = "https://www.googleapis.com/drive/v3/files"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
# Scope penuh: dropdown folder tujuan harus bisa MEMBACA semua folder
# pemilik, bukan cuma file/folder yang dibuat aplikasi (drive.file).
SCOPE = "https://www.googleapis.com/auth/drive"

# Tautan web berkas/folder (pola URL Google Drive).
TAUTAN_FOLDER = "https://drive.google.com/drive/folders/{}"
TAUTAN_BERKAS = "https://drive.google.com/file/d/{}/view"

# Potongan unggahan wajib kelipatan 256 KB (aturan Drive API).
UKURAN_POTONGAN = 4 * 1024 * 1024  # 4 MB — kelipatan 256 KB, buffer tetap kecil


# Konteks akun aktif (multi-penyimpanan): modul penyimpanan memasang
# kredensial akun yang dipilih untuk tugas/permintaan yang sedang
# berjalan lewat contextvar ini — tiap tugas asyncio membawa
# konteksnya sendiri, jadi job dua akun berbeda yang berjalan
# bersamaan tidak saling menimpa. Tanpa konteks, kredensial dibaca
# dari env lama (akun Google bawaan).
_KONTEKS_AKUN: contextvars.ContextVar = contextvars.ContextVar(
    "kredensial_akun", default=None
)


@contextmanager
def konteks_akun(kredensial):
    """Pasang kredensial akun (dict client_id/client_secret/
    refresh_token) sebagai konteks blok ini; None = env bawaan."""
    penanda = _KONTEKS_AKUN.set(kredensial)
    try:
        yield
    finally:
        _KONTEKS_AKUN.reset(penanda)


def pasang_akun(kredensial) -> None:
    """Pasang kredensial akun untuk sisa tugas asyncio ini (tanpa
    reset — konteks tugas terisolasi per permintaan/job dan selalu
    dipasang ulang sebelum dipakai)."""
    _KONTEKS_AKUN.set(kredensial)


def _dari_konteks(kunci: str, env: str) -> str:
    kred = _KONTEKS_AKUN.get()
    if kred:
        nilai = str(kred.get(kunci) or "").strip()
        if nilai:
            return nilai
    return os.environ.get(env, "").strip()


def client_id():
    return _dari_konteks("client_id", "GOOGLE_CLIENT_ID")


def client_secret():
    return _dari_konteks("client_secret", "GOOGLE_CLIENT_SECRET")


def refresh_token():
    return _dari_konteks("refresh_token", "GOOGLE_REFRESH_TOKEN")


def _kunci_akun() -> str:
    """Kunci pemisah cache antar akun = refresh token aktif."""
    return refresh_token() or "__tanpa_token__"


def folder_id():
    return os.environ.get("DRIVE_FOLDER_ID", "").strip()


def bisa_hubungkan():
    """Client id + secret ada → tombol "Hubungkan Google Drive" bisa dipakai."""
    return bool(client_id() and client_secret())


def terhubung():
    """Drive siap dipakai bila ketiga kredensial OAuth lengkap."""
    return bool(client_id() and client_secret() and refresh_token())


def url_konsen(redirect_uri: str, state: str = "") -> str:
    """Bangun URL persetujuan Google (access offline agar dapat refresh token).

    state = token acak sekali pakai yang dibuat /auth/start dan
    diperiksa kembali di /auth/callback (issue #8) — mengikat alur
    persetujuan ini ke sesi pemilik yang memulainya.
    """
    params = {
        "client_id": client_id(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
    if state:
        params["state"] = state
    req = httpx.Request("GET", AUTH_URL, params=params)
    return str(req.url)


async def tukar_code(code: str, redirect_uri: str) -> dict:
    """Tukar authorization code jadi token (dipakai sekali di callback)."""
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id(),
                "client_secret": client_secret(),
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
        resp.raise_for_status()
        return resp.json()


# Cache access token (issue #11): token Google berumur ±1 jam —
# jangan ditukar baru untuk SETIAP panggilan API. Token dipakai
# ulang selama sisa umurnya masih di atas marjin; paksa_baru untuk
# jalur yang menerima 401.
_CACHE_TOKEN: dict[str, dict] = {}
MARJIN_TOKEN = 120  # detik


async def ambil_access_token(
    client: httpx.AsyncClient, paksa_baru: bool = False
) -> str:
    """Access token dari refresh token di env, di-cache di memori."""
    sekarang = time.monotonic()
    kunci = _kunci_akun()
    cache = _CACHE_TOKEN.get(kunci) or {"token": "", "kedaluwarsa": 0.0}
    if (
        not paksa_baru
        and cache["token"]
        and sekarang < cache["kedaluwarsa"]
    ):
        return cache["token"]
    resp = await client.post(
        TOKEN_URL,
        data={
            "client_id": client_id(),
            "client_secret": client_secret(),
            "refresh_token": refresh_token(),
            "grant_type": "refresh_token",
        },
    )
    resp.raise_for_status()
    data = resp.json()
    token = data["access_token"]
    try:
        umur = int(data.get("expires_in") or 3600)
    except (TypeError, ValueError):
        umur = 3600
    _CACHE_TOKEN[kunci] = {
        "token": token,
        "kedaluwarsa": sekarang + max(60, umur - MARJIN_TOKEN),
    }
    return token


async def mulai_sesi_unggah(
    client: httpx.AsyncClient,
    access_token: str,
    nama_file: str,
    mime: str,
    total: int | None,
    folder_tujuan: str = "",
) -> str:
    """Buka sesi unggah resumable, kembalikan URI sesi.

    folder_tujuan = ID folder pilihan pengguna untuk job ini; kosong
    berarti root My Drive.
    """
    metadata = {"name": nama_file}
    if folder_tujuan:
        metadata["parents"] = [folder_tujuan]
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Type": mime or "application/octet-stream",
    }
    if total is not None:
        headers["X-Upload-Content-Length"] = str(total)
    resp = await client.post(UPLOAD_URL, json=metadata, headers=headers)
    resp.raise_for_status()
    lokasi = resp.headers.get("Location")
    if not lokasi:
        raise RuntimeError("Drive tidak mengembalikan URI sesi unggah.")
    return lokasi


async def _put_potongan(
    client: httpx.AsyncClient,
    sesi_uri: str,
    data: bytes,
    headers: dict,
) -> httpx.Response:
    """Satu PUT potongan dengan percobaan ulang untuk gangguan
    SEMENTARA (issue #16): status 500/502/503/504 dan galat
    transport (timeout/putus) dicoba sampai 3x dengan jeda
    membesar. Dulu satu glitch sesaat langsung membunuh job
    berjam-jam. Status lain (termasuk 308 dan 4xx) dikembalikan/
    dilempar apa adanya."""
    jeda = 1.0
    for percobaan in range(3):
        try:
            resp = await client.put(
                sesi_uri, content=data, headers=headers
            )
        except httpx.TransportError:
            if percobaan == 2:
                raise
            await asyncio.sleep(jeda)
            jeda *= 3
            continue
        if resp.status_code in (500, 502, 503, 504) and percobaan < 2:
            await asyncio.sleep(jeda)
            jeda *= 3
            continue
        return resp
    return resp  # tak tercapai; pengulangan di atas selalu keluar


async def kirim_potongan(
    client: httpx.AsyncClient,
    sesi_uri: str,
    data: bytes,
    mulai: int,
    total_akhir: int | None,
) -> dict:
    """Kirim satu potongan.

    total_akhir diisi hanya pada potongan terakhir (menandai unggahan selesai).
    Mengembalikan dict berkas Drive bila unggahan selesai. Bila Drive
    menjawab 308, mengembalikan penanda {"_308": True,
    "terkonfirmasi": N} — N = posisi byte berikutnya yang Drive
    harapkan menurut header Range jawabannya (None bila header tidak
    ada). Pemanggil WAJIB menyinkronkan ulang posisinya ke N: dulu
    header ini dibuang dan posisi diasumsikan maju penuh, padahal
    Drive bisa saja menyimpan potongan hanya sebagian (issue #15).
    """
    headers = {"Content-Length": str(len(data))}
    if total_akhir is not None:
        if data:
            headers["Content-Range"] = (
                f"bytes {mulai}-{mulai + len(data) - 1}/{total_akhir}"
            )
        else:
            headers["Content-Range"] = f"bytes */{total_akhir}"
    else:
        headers["Content-Range"] = f"bytes {mulai}-{mulai + len(data) - 1}/*"
    resp = await _put_potongan(client, sesi_uri, data, headers)
    if resp.status_code == 308:
        terkonfirmasi = None
        rentang = resp.headers.get("Range", "")
        # Bentuk header: "bytes=0-12345" → byte berikutnya 12346.
        if rentang.startswith("bytes=") and "-" in rentang:
            try:
                terkonfirmasi = int(rentang.split("-", 1)[1]) + 1
            except ValueError:
                terkonfirmasi = None
        return {"_308": True, "terkonfirmasi": terkonfirmasi}
    resp.raise_for_status()
    return resp.json()


# ---------- Daftar folder (untuk dropdown folder tujuan) ----------

_CACHE_FOLDER: dict[str, dict] = {}
UMUR_CACHE_FOLDER = 300  # ±5 menit — halaman tidak memanggil API tiap muat


async def daftar_folder() -> list[dict]:
    """Ambil SEMUA folder milik pemilik dari Drive API.

    Hasilnya [{"id": ..., "name": ...}, ...] terurut nama. Daftar di-cache
    di memori proses ±5 menit. Mengembalikan [] bila Drive belum terhubung;
    pengecualian API dibiarkan naik supaya pemanggil bisa menampilkan
    keterangan "gagal dimuat" tanpa membuat halaman crash.
    """
    if not terhubung():
        return []
    sekarang = time.monotonic()
    cache = _CACHE_FOLDER.get(_kunci_akun()) or {"waktu": 0.0, "data": None}
    if (
        cache["data"] is not None
        and sekarang - cache["waktu"] < UMUR_CACHE_FOLDER
    ):
        return cache["data"]

    hasil: list[dict] = []
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        page_token = ""
        while True:
            params = {
                "q": "mimeType='application/vnd.google-apps.folder' "
                "and trashed=false",
                "fields": "nextPageToken,files(id,name)",
                "pageSize": "1000",
                "orderBy": "name",
            }
            if page_token:
                params["pageToken"] = page_token
            resp = await client.get(
                FILES_URL,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            data = resp.json()
            hasil.extend(
                {"id": f["id"], "name": f.get("name", "")}
                for f in data.get("files", [])
            )
            page_token = data.get("nextPageToken", "")
            if not page_token:
                break

    _CACHE_FOLDER[_kunci_akun()] = {"data": hasil, "waktu": sekarang}
    return hasil


def batalkan_cache_folder():
    """Paksa daftar folder dimuat ulang (mis. sesudah folder dipindah
    ke sampah dari File Manager). Sekalian membatalkan cache daftar
    video Galeri (issue #11) karena isinya ikut berubah. Hanya akun
    aktif yang dibatalkan — cache akun lain tidak ikut terhapus."""
    kunci = _kunci_akun()
    _CACHE_FOLDER.pop(kunci, None)
    cache_video = _CACHE_VIDEO.get(kunci)
    if cache_video is not None:
        cache_video["data"] = None
        cache_video["waktu"] = 0.0
        cache_video["kunci"] = None
    for kunci_info in [k for k in _CACHE_INFO_FOLDER if k[0] == kunci]:
        del _CACHE_INFO_FOLDER[kunci_info]


# Cache metadata folder khusus rantai breadcrumb (issue #30): nama +
# induk folder nyaris tidak pernah berubah, jadi rantai sampai 10
# tingkat tidak perlu 10 panggilan API serial di setiap muat halaman.
_CACHE_INFO_FOLDER: dict[tuple[str, str], tuple[float, dict]] = {}
UMUR_CACHE_INFO_FOLDER = 300  # detik


async def ambil_info_folder_cache(file_id: str) -> dict:
    """Seperti ambil_info_berkas, tetapi hasilnya di-cache 5 menit —
    hanya untuk membangun breadcrumb. Validasi segar (hapus, ekstrak,
    putar) tetap memakai ambil_info_berkas langsung."""
    kunci = (_kunci_akun(), file_id)
    entri = _CACHE_INFO_FOLDER.get(kunci)
    sekarang = time.monotonic()
    if entri and sekarang - entri[0] < UMUR_CACHE_INFO_FOLDER:
        return entri[1]
    info = await ambil_info_berkas(file_id)
    _CACHE_INFO_FOLDER[kunci] = (sekarang, info)
    return info


# ---------- File Manager: jelajah, unduh, unggah lokal, sampah ----------

MIME_FOLDER = "application/vnd.google-apps.folder"

_POLA_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")  # fullmatch di id_valid


def id_valid(file_id: str) -> bool:
    """ID berkas/folder Drive hanya boleh berisi karakter ID yang wajar —
    ID dari pengguna selalu divalidasi pola ini lalu dikonfirmasi ke API,
    tidak pernah dipakai sebagai path lokal."""
    return bool(file_id) and bool(_POLA_ID.fullmatch(file_id.strip()))


async def ambil_info_berkas(file_id: str) -> dict:
    """Ambil metadata satu berkas/folder dari Drive API.

    Dipakai memvalidasi ID yang datang dari pengguna: ID yang tidak ada
    di Drive membuat fungsi ini melempar pengecualian (HTTP 404).
    Mengembalikan dict mentah API (id, name, mimeType, size, parents,
    modifiedTime, webViewLink, webContentLink).
    """
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        resp = await client.get(
            f"{FILES_URL}/{file_id.strip()}",
            params={
                "fields": "id,name,mimeType,size,parents,modifiedTime,"
                "webViewLink,webContentLink"
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        return resp.json()


async def daftar_isi_folder(folder_id: str = "") -> list[dict]:
    """Daftar isi satu folder Drive (folder dulu, lalu berkas, urut nama).

    folder_id kosong berarti root My Drive. Tiap entri:
    {"id", "name", "mimeType", "size" (int|None), "modifiedTime",
     "webContentLink", "webViewLink", "folder" (bool)}.
    """
    induk = folder_id.strip() if folder_id else "root"
    if folder_id and not id_valid(folder_id):
        raise ValueError("ID folder tidak valid.")
    hasil: list[dict] = []
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        page_token = ""
        while True:
            params = {
                "q": f"'{induk}' in parents and trashed=false",
                "fields": "nextPageToken,files(id,name,mimeType,size,"
                "modifiedTime,webViewLink,webContentLink)",
                "pageSize": "1000",
                "orderBy": "folder,name",
            }
            if page_token:
                params["pageToken"] = page_token
            resp = await client.get(
                FILES_URL,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            data = resp.json()
            for f in data.get("files", []):
                ukuran = f.get("size")
                hasil.append(
                    {
                        "id": f["id"],
                        "name": f.get("name", ""),
                        "mimeType": f.get("mimeType", ""),
                        "size": int(ukuran) if ukuran and ukuran.isdigit()
                        else None,
                        "modifiedTime": f.get("modifiedTime", ""),
                        "webContentLink": f.get("webContentLink", ""),
                        "webViewLink": f.get("webViewLink", ""),
                        "folder": f.get("mimeType") == MIME_FOLDER,
                    }
                )
            page_token = data.get("nextPageToken", "")
            if not page_token:
                break
    return hasil


async def unduh_berkas(
    client: httpx.AsyncClient,
    access_token: str,
    file_id: str,
    path_tujuan: str,
) -> int:
    """Unduh isi berkas Drive (alt=media, streaming) ke berkas lokal.

    Mengembalikan jumlah byte yang ditulis. Path tujuan selalu berkas
    sementara buatan server sendiri, bukan masukan pengguna.
    """
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    ditulis = 0
    async with client.stream(
        "GET",
        f"{FILES_URL}/{file_id.strip()}",
        params={"alt": "media"},
        headers={"Authorization": f"Bearer {access_token}"},
    ) as resp:
        resp.raise_for_status()
        with open(path_tujuan, "wb") as keluar:
            async for potongan in resp.aiter_bytes(256 * 1024):
                keluar.write(potongan)
                ditulis += len(potongan)
    return ditulis


async def buat_folder(
    client: httpx.AsyncClient,
    access_token: str,
    nama: str,
    folder_induk: str = "",
) -> str:
    """Buat folder baru di Drive; kembalikan ID folder barunya."""
    metadata: dict = {"name": nama, "mimeType": MIME_FOLDER}
    if folder_induk:
        metadata["parents"] = [folder_induk]
    resp = await client.post(
        FILES_URL,
        json=metadata,
        headers={"Authorization": f"Bearer {access_token}"},
    )
    resp.raise_for_status()
    batalkan_cache_folder()
    return resp.json()["id"]


async def unggah_berkas_lokal(
    client: httpx.AsyncClient,
    access_token: str,
    path_lokal: str,
    nama_file: str,
    folder_tujuan: str = "",
    on_progres=None,
) -> dict:
    """Unggah satu berkas lokal ke Drive lewat sesi resumable yang sama
    seperti unduhan URL (potongan 4 MB kelipatan 256 KB).

    on_progres(jumlah_byte_terkirim) dipanggil sesudah tiap potongan.
    Mengembalikan dict berkas Drive hasil unggahan.
    """
    total = os.path.getsize(path_lokal)
    sesi = await mulai_sesi_unggah(
        client, access_token, nama_file, "application/octet-stream",
        total, folder_tujuan,
    )
    hasil: dict | None = None
    posisi = 0
    macet = 0
    with open(path_lokal, "rb") as berkas:
        while True:
            berkas.seek(posisi)
            data = berkas.read(UKURAN_POTONGAN)
            terakhir = posisi + len(data) >= total
            jawab = await kirim_potongan(
                client, sesi, data, posisi, total if terakhir else None
            )
            if jawab.get("_308"):
                if terakhir:
                    break  # hasil tetap None → gagal jujur (issue #14)
                # Sinkron ulang ke posisi yang Drive konfirmasi
                # (issue #15): maju hanya sejauh itu, sisanya
                # dibaca & dikirim ulang dari posisi baru.
                sampai = jawab.get("terkonfirmasi")
                baru = (
                    sampai if sampai is not None
                    else posisi + len(data)
                )
                # Penjaga: jangan pernah maju melebihi yang dikirim.
                baru = max(posisi, min(baru, posisi + len(data)))
                if baru <= posisi:
                    macet += 1
                    if macet >= 5:
                        raise RuntimeError(
                            "Drive tidak mengonfirmasi byte baru "
                            "berkali-kali — unggahan macet."
                        )
                else:
                    macet = 0
                    if on_progres:
                        on_progres(baru - posisi)
                posisi = baru
                continue
            hasil = jawab
            posisi += len(data)
            if on_progres:
                on_progres(len(data))
            if terakhir:
                break
    if hasil is None:
        # Potongan terakhir dijawab 308 = Drive BELUM menerima semua
        # byte; berkas belum ada di Drive. Dulu keadaan ini ditelan
        # jadi {} dan job tetap ditandai selesai (issue #14).
        raise RuntimeError(
            "Drive belum mengonfirmasi berkas final — unggahan "
            "belum tuntas, coba lagi."
        )
    return hasil


async def pindah_ke_sampah(file_id: str) -> None:
    """Pindahkan berkas/folder ke sampah Drive (BUKAN hapus permanen —
    pemilik masih bisa memulihkannya dari sampah Drive)."""
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        resp = await client.patch(
            f"{FILES_URL}/{file_id.strip()}",
            json={"trashed": True},
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
    batalkan_cache_folder()


class FolderTidakBisaDisalin(ValueError):
    """Item yang mau disalin adalah folder — Drive API memang tidak
    mendukung menyalin folder (dokumentasi resmi files.copy: 'Folders
    cannot be copied'), jadi ini kegagalan pasti, bukan galat sesaat
    (issue #36)."""


async def salin_berkas(file_id: str, folder_tujuan: str = "") -> dict:
    """Salin berkas ke folder tujuan (POST files/{id}/copy).

    folder_tujuan kosong berarti salinan dibuat di root My Drive
    (parents tidak dikirim selain bila tujuan diisi). Mengembalikan
    dict berkas hasil salinan dari Drive API. Folder ditolak di muka
    dengan FolderTidakBisaDisalin.
    """
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    if folder_tujuan and not id_valid(folder_tujuan):
        raise ValueError("ID folder tujuan tidak valid.")
    info = await ambil_info_berkas(file_id)
    if info.get("mimeType") == MIME_FOLDER:
        raise FolderTidakBisaDisalin(
            "Folder tidak bisa disalin — Google Drive tidak mendukung "
            "menyalin folder; salin isi berkasnya satu per satu."
        )
    body: dict = {}
    if folder_tujuan:
        body["parents"] = [folder_tujuan.strip()]
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        resp = await client.post(
            f"{FILES_URL}/{file_id.strip()}/copy",
            json=body,
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        hasil = resp.json()
    batalkan_cache_folder()
    return hasil


async def pindah_berkas(file_id: str, folder_baru: str = "") -> dict:
    """Pindahkan berkas/folder ke folder lain (PATCH addParents/
    removeParents). Parents lama diambil dari metadata berkas;
    folder_baru kosong berarti pindah ke root My Drive ("root").
    Mengembalikan dict berkas hasil pemindahan dari Drive API.
    """
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    if folder_baru and not id_valid(folder_baru):
        raise ValueError("ID folder tujuan tidak valid.")
    info = await ambil_info_berkas(file_id)
    lama = ",".join(info.get("parents") or [])
    tujuan = folder_baru.strip() if folder_baru else "root"
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        resp = await client.patch(
            f"{FILES_URL}/{file_id.strip()}",
            params={
                "addParents": tujuan,
                "removeParents": lama,
                "fields": "id,name,parents",
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        hasil = resp.json()
    batalkan_cache_folder()
    return hasil


# ---------- Galeri video: daftar + streaming putar ----------

# Cache daftar video Galeri (issue #11): dulu daftar_video dipanggil
# segar di SETIAP muat /galeri. Umur pendek (60 detik) supaya video
# yang baru terunggah tetap cepat muncul; dibatalkan juga oleh
# batalkan_cache_folder().
_CACHE_VIDEO: dict[str, dict] = {}
UMUR_CACHE_VIDEO = 60  # detik


async def daftar_video(batas: int = 200, folder_id: str = "") -> list[dict]:
    """Daftar berkas video (mimeType video/*), terbaru dulu, maksimal
    `batas` entri. Tanpa folder_id: di SELURUH Drive pemilik. Dengan
    folder_id: hanya isi folder itu — penyaringan dilakukan di
    SERVER Drive lewat klausa 'in parents', BUKAN menyaring hasil
    global sesudahnya (dulu folder lama bisa tampil kosong palsu
    karena videonya tidak masuk 200 terbaru global — issue #9).

    Tiap entri: {"id", "name", "mimeType", "size" (int|None),
    "modifiedTime", "parents"}. Mengembalikan [] bila Drive belum
    terhubung; pengecualian API dibiarkan naik ke pemanggil.
    """
    if not terhubung():
        return []
    kunci_cache = (batas, folder_id)
    sekarang = time.monotonic()
    cache_video = _CACHE_VIDEO.get(_kunci_akun()) or {
        "waktu": 0.0, "kunci": None, "data": None,
    }
    if (
        cache_video["data"] is not None
        and cache_video["kunci"] == kunci_cache
        and sekarang - cache_video["waktu"] < UMUR_CACHE_VIDEO
    ):
        return cache_video["data"]
    kueri = "mimeType contains 'video/' and trashed=false"
    if folder_id and id_valid(folder_id):
        kueri = (
            "mimeType contains 'video/' "
            f"and '{folder_id.strip()}' in parents and trashed=false"
        )
    hasil: list[dict] = []
    async with httpx.AsyncClient(timeout=30) as client:
        token = await ambil_access_token(client)
        page_token = ""
        while len(hasil) < batas:
            params = {
                "q": kueri,
                "fields": "nextPageToken,files(id,name,mimeType,size,"
                "modifiedTime,parents)",
                "pageSize": "100",
                "orderBy": "modifiedTime desc",
            }
            if page_token:
                params["pageToken"] = page_token
            resp = await client.get(
                FILES_URL,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            data = resp.json()
            for f in data.get("files", []):
                ukuran = f.get("size")
                hasil.append(
                    {
                        "id": f["id"],
                        "name": f.get("name", ""),
                        "mimeType": f.get("mimeType", ""),
                        "size": int(ukuran) if ukuran and ukuran.isdigit()
                        else None,
                        "modifiedTime": f.get("modifiedTime", ""),
                        "parents": f.get("parents") or [],
                    }
                )
            page_token = data.get("nextPageToken", "")
            if not page_token:
                break
    hasil = hasil[:batas]
    _CACHE_VIDEO[_kunci_akun()] = {
        "data": hasil, "kunci": kunci_cache, "waktu": time.monotonic(),
    }
    return hasil


class AliranMedia:
    """Aliran unduh media Drive yang sudah terbuka (streaming).

    Membungkus klien httpx + respons streaming alt=media: pemanggil
    membaca status/header, mengiterasi byte lewat iter_bytes(), lalu
    WAJIB memanggil tutup() agar sambungan dikembalikan.
    """

    def __init__(self, client: httpx.AsyncClient, resp: httpx.Response):
        self._client = client
        self._resp = resp
        self.status = resp.status_code
        self.headers = resp.headers

    async def iter_bytes(self, ukuran: int = 256 * 1024):
        """Iterasi isi respons per potongan (tidak ditampung di memori)."""
        async for potongan in self._resp.aiter_bytes(ukuran):
            yield potongan

    async def tutup(self):
        await self._resp.aclose()
        await self._client.aclose()


async def buka_media(file_id: str, range_header: str = "") -> AliranMedia:
    """Buka aliran unduh berkas Drive (alt=media) untuk diputar.

    Header Range dari browser diteruskan apa adanya ke Drive, jadi
    jawaban parsial 206 + Content-Range datang dari Drive sendiri dan
    pemutar bisa lompat posisi (seek). Isi tidak pernah dimuat utuh
    ke memori/disk server — dibaca per potongan oleh pemanggil.
    """
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=30.0, read=180.0, write=30.0,
                              pool=30.0)
    )
    try:
        token = await ambil_access_token(client)
        headers = {"Authorization": f"Bearer {token}"}
        if range_header:
            headers["Range"] = range_header
        req = client.build_request(
            "GET",
            f"{FILES_URL}/{file_id.strip()}",
            params={"alt": "media"},
            headers=headers,
        )
        resp = await client.send(req, stream=True)
    except Exception:
        await client.aclose()
        raise
    return AliranMedia(client, resp)
