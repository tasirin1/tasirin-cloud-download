"""Klien Microsoft OneDrive: OAuth2 + Microsoft Graph.

Pasangan modul drive.py (Google) untuk fitur multi-drive: permukaan
fungsinya SENGAJA sama (terhubung, ambil_access_token,
mulai_sesi_unggah, kirim_potongan, daftar_folder, daftar_isi_folder,
unggah_berkas_lokal, buka_media, ...) supaya pemanggil bisa memakai
proksi penyimpanan.klien tanpa tahu penyedia di baliknya.

Perbedaan penting dari Google yang ditangani di sini:
- Potongan unggah sesi WAJIB kelipatan 320 KiB → UKURAN_POTONGAN
  5 MiB (16 × 320 KiB).
- Content-Range sesi Graph WAJIB menyebut total berkas. Aliran
  unduh yang totalnya belum diketahui (server sumber tanpa
  Content-Length) ditampung dulu ke berkas sementara di disk
  (mode spool) lalu diputar ulang ke sesi asli pada potongan
  terakhir — pemanggil tidak perlu tahu.
- Folder BISA disalin (Graph mendukungnya) — tidak ada penolakan
  FolderTidakBisaDisalin di sini.
- Hapus = DELETE item (masuk recycle bin OneDrive).

Kredensial dari konteks akun aktif (contextvar, dipasang modul
penyimpanan) atau env ONEDRIVE_CLIENT_ID / ONEDRIVE_CLIENT_SECRET /
ONEDRIVE_REFRESH_TOKEN. Tidak ada secret di kode/disk/repo.
"""

import asyncio
import contextvars
import os
import tempfile
import time
import uuid

import httpx

from .drive import AliranMedia, FolderTidakBisaDisalin

TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
AUTH_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/authorize"
GRAPH = "https://graph.microsoft.com/v1.0/me/drive"
SCOPE = "Files.ReadWrite.All offline_access"

# Kelipatan 320 KiB (aturan Graph) sekaligus kelipatan 256 KiB.
UKURAN_POTONGAN = 5 * 1024 * 1024

# Penanda internal "ini folder" — diselaraskan dengan penanda Google
# supaya lapisan UI tidak perlu membedakan penyedia.
MIME_FOLDER = "application/vnd.google-apps.folder"

# Tautan web cadangan bila respons API tidak membawa webUrl.
TAUTAN_FOLDER = ""
TAUTAN_BERKAS = ""


_KONTEKS_AKUN: contextvars.ContextVar = contextvars.ContextVar(
    "kredensial_akun_onedrive", default=None
)


def pasang_akun(kredensial) -> None:
    """Pasang kredensial akun OneDrive untuk sisa tugas ini."""
    _KONTEKS_AKUN.set(kredensial)


def _dari_konteks(kunci: str, env: str) -> str:
    kred = _KONTEKS_AKUN.get()
    if kred:
        nilai = str(kred.get(kunci) or "").strip()
        if nilai:
            return nilai
    return os.environ.get(env, "").strip()


def client_id():
    return _dari_konteks("client_id", "ONEDRIVE_CLIENT_ID")


def client_secret():
    return _dari_konteks("client_secret", "ONEDRIVE_CLIENT_SECRET")


def refresh_token():
    return _dari_konteks("refresh_token", "ONEDRIVE_REFRESH_TOKEN")


def folder_id():
    return ""  # tak ada konsep folder bawaan env di OneDrive


def bisa_hubungkan():
    return bool(client_id() and client_secret())


def terhubung():
    return bool(client_id() and client_secret() and refresh_token())


def _kunci_akun() -> str:
    return refresh_token() or "__tanpa_token__"


# ---------- OAuth ----------

def url_konsen(redirect_uri: str, state: str = "") -> str:
    params = {
        "client_id": client_id(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "response_mode": "query",
        "scope": SCOPE,
    }
    if state:
        params["state"] = state
    req = httpx.Request("GET", AUTH_URL, params=params)
    return str(req.url)


async def tukar_code(code: str, redirect_uri: str) -> dict:
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": client_id(),
                "client_secret": client_secret(),
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
                "scope": SCOPE,
            },
        )
        resp.raise_for_status()
        return resp.json()


_CACHE_TOKEN: dict[str, dict] = {}
MARJIN_TOKEN = 120  # detik


async def ambil_access_token(
    client: httpx.AsyncClient, paksa_baru: bool = False
) -> str:
    """Access token Graph dari refresh token, di-cache per akun."""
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
            "scope": SCOPE,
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


async def _head(client: httpx.AsyncClient) -> dict:
    token = await ambil_access_token(client)
    return {"Authorization": f"Bearer {token}"}


# ---------- Pemetaan item Graph → bentuk umum ----------

def _petakan(item: dict) -> dict:
    folder = "folder" in item
    berkas = item.get("file") or {}
    induk = (item.get("parentReference") or {}).get("id", "")
    return {
        "id": item.get("id", ""),
        "name": item.get("name", ""),
        "mimeType": MIME_FOLDER if folder else berkas.get("mimeType", ""),
        "size": None if folder else item.get("size"),
        "modifiedTime": item.get("lastModifiedDateTime", ""),
        "webContentLink": item.get("@microsoft.graph.downloadUrl", ""),
        "webViewLink": item.get("webUrl", ""),
        "folder": folder,
        "parents": [induk] if induk else [],
    }


def id_valid(file_id: str) -> bool:
    """ID item OneDrive: tanpa spasi/garis miring/tanda tanya, maks
    256 karakter. Dikonfirmasi lagi ke API oleh pemanggil."""
    s = (file_id or "").strip()
    if not s or len(s) > 256:
        return False
    return not any(c in s for c in "/\\?#") and all(
        ord(c) > 31 for c in s
    )


# ---------- Unggah sesi (resumable) ----------

# Keadaan sesi: untuk mode normal nilainya {"spool": None}; untuk
# aliran tanpa total {"spool": path} dan sesi Graph asli baru dibuat
# saat potongan terakhir tiba.
_SESI: dict[str, dict] = {}


async def _buat_sesi_graph(
    client: httpx.AsyncClient,
    access_token: str,
    nama_file: str,
    folder_tujuan: str,
) -> str:
    if folder_tujuan:
        url = f"{GRAPH}/items/{folder_tujuan}:/{nama_file}:/createUploadSession"
    else:
        url = f"{GRAPH}/root:/{nama_file}:/createUploadSession"
    resp = await client.post(
        url,
        json={"item": {"@microsoft.graph.conflictBehavior": "rename"}},
        headers={"Authorization": f"Bearer {access_token}"},
    )
    resp.raise_for_status()
    uri = resp.json().get("uploadUrl")
    if not uri:
        raise RuntimeError("OneDrive tidak mengembalikan URL sesi unggah.")
    return uri


async def mulai_sesi_unggah(
    client: httpx.AsyncClient,
    access_token: str,
    nama_file: str,
    mime: str,
    total: int | None,
    folder_tujuan: str = "",
) -> str:
    """Buka sesi unggah. Total diketahui → sesi Graph langsung.
    Total belum diketahui → mode spool (berkas sementara di disk),
    sesi Graph dibuat belakangan oleh kirim_potongan terakhir."""
    if total is None:
        fd, path = tempfile.mkstemp(prefix="tcd-spool-")
        os.close(fd)
        uri = f"spool://{uuid.uuid4().hex}"
        _SESI[uri] = {
            "spool": path,
            "nama": nama_file,
            "folder": folder_tujuan,
            "token": access_token,
        }
        return uri
    uri = await _buat_sesi_graph(
        client, access_token, nama_file, folder_tujuan
    )
    _SESI[uri] = {
        "spool": None,
        "nama": nama_file,
        "folder": folder_tujuan,
        "token": access_token,
    }
    return uri


async def _put_potongan_graph(
    client: httpx.AsyncClient,
    sesi_uri: str,
    data: bytes,
    mulai: int,
    total: int,
) -> httpx.Response:
    """Satu PUT potongan Graph dengan coba-ulang gangguan sementara
    (pola yang sama seperti drive._put_potongan)."""
    headers = {
        "Content-Length": str(len(data)),
        "Content-Range": f"bytes {mulai}-{mulai + len(data) - 1}/{total}",
    }
    jeda = 1.0
    resp = None
    for percobaan in range(3):
        try:
            resp = await client.put(sesi_uri, content=data, headers=headers)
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
    return resp


def _urai_terkonfirmasi(data: dict) -> int | None:
    """nextExpectedRanges Graph: ["5242880-"] → byte berikutnya."""
    rentang = data.get("nextExpectedRanges") or []
    if rentang:
        awal = str(rentang[0]).split("-", 1)[0]
        if awal.isdigit():
            return int(awal)
    return None


async def _putar_spool(
    client: httpx.AsyncClient, keadaan: dict, total: int
) -> dict:
    """Putar ulang berkas spool ke sesi Graph asli per potongan sah."""
    uri = await _buat_sesi_graph(
        client, keadaan["token"], keadaan["nama"], keadaan["folder"]
    )
    posisi = 0
    with open(keadaan["spool"], "rb") as berkas:
        while True:
            data = berkas.read(UKURAN_POTONGAN)
            if not data and posisi < total:
                raise RuntimeError("Berkas spool lebih pendek dari total.")
            jawab = await _put_potongan_graph(
                client, uri, data, posisi, total
            )
            if jawab.status_code == 202:
                sampai = _urai_terkonfirmasi(jawab.json())
                if sampai is None or sampai <= posisi:
                    raise RuntimeError(
                        "OneDrive tidak mengonfirmasi byte baru."
                    )
                posisi = sampai
                berkas.seek(posisi)
                continue
            jawab.raise_for_status()
            return _petakan(jawab.json())


async def kirim_potongan(
    client: httpx.AsyncClient,
    sesi_uri: str,
    data: bytes,
    mulai: int,
    total_akhir: int | None,
) -> dict:
    """Kirim satu potongan — kontrak sama seperti drive.kirim_potongan:
    202 Graph → {"_308": True, "terkonfirmasi": N}; selesai → dict
    berkas hasil (dengan webViewLink dari webUrl Graph)."""
    if total_akhir == 0 and not data:
        # Berkas kosong: sesi Graph tidak menerima Content-Range
        # 0 byte — pakai unggah sederhana (PUT content) saja.
        keadaan0 = _SESI.get(sesi_uri) or {}
        nama0 = keadaan0.get("nama", "berkas")
        folder0 = keadaan0.get("folder", "")
        if folder0:
            url0 = f"{GRAPH}/items/{folder0}:/{nama0}:/content"
        else:
            url0 = f"{GRAPH}/root:/{nama0}:/content"
        resp0 = await client.put(
            url0,
            content=b"",
            headers={
                "Authorization": f"Bearer {keadaan0.get('token', '')}",
                "Content-Type": "application/octet-stream",
            },
        )
        resp0.raise_for_status()
        _SESI.pop(sesi_uri, None)
        return _petakan(resp0.json())
    keadaan = _SESI.get(sesi_uri)
    if keadaan and keadaan.get("spool"):
        if total_akhir is None:
            with open(keadaan["spool"], "ab") as berkas:
                berkas.write(data)
            return {"_308": True, "terkonfirmasi": mulai + len(data)}
        try:
            with open(keadaan["spool"], "ab") as berkas:
                berkas.write(data)
            return await _putar_spool(client, keadaan, total_akhir)
        finally:
            _SESI.pop(sesi_uri, None)
            try:
                os.unlink(keadaan["spool"])
            except OSError:
                pass
    if total_akhir is None:
        # Sesi Graph selalu dibuat dengan total (lihat
        # mulai_sesi_unggah); total_akhir None di sini berarti
        # pemanggil mengirim potongan tengah — totalnya keadaan sesi
        # tidak menyimpannya, jadi keadaan ini hanya mungkin bila
        # sesi dibuat di luar modul ini.
        raise RuntimeError(
            "Sesi OneDrive tanpa total tidak dikenal — unggahan dibatalkan."
        )
    jawab = await _put_potongan_graph(
        client, sesi_uri, data, mulai, total_akhir
    )
    if jawab.status_code == 202:
        return {
            "_308": True,
            "terkonfirmasi": _urai_terkonfirmasi(jawab.json()),
        }
    jawab.raise_for_status()
    _SESI.pop(sesi_uri, None)
    return _petakan(jawab.json())


async def unggah_berkas_lokal(
    client: httpx.AsyncClient,
    access_token: str,
    path_lokal: str,
    nama_file: str,
    folder_tujuan: str = "",
    on_progres=None,
) -> dict:
    """Unggah berkas lokal lewat sesi Graph (pola drive.unggah_berkas_
    lokal): potongan UKURAN_POTONGAN, sinkron ulang ke posisi yang
    dikonfirmasi server, penjaga macet 5x."""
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
            jawab = await kirim_potongan(
                client, sesi, data, posisi, total
            )
            if jawab.get("_308"):
                sampai = jawab.get("terkonfirmasi")
                baru = (
                    sampai if sampai is not None
                    else posisi + len(data)
                )
                baru = max(posisi, min(baru, posisi + len(data)))
                if baru <= posisi:
                    macet += 1
                    if macet >= 5:
                        raise RuntimeError(
                            "OneDrive tidak mengonfirmasi byte baru "
                            "berkali-kali — unggahan macet."
                        )
                else:
                    macet = 0
                    if on_progres:
                        on_progres(baru - posisi)
                posisi = baru
                continue
            hasil = jawab
            if on_progres:
                on_progres(len(data))
            break
    if hasil is None:
        raise RuntimeError(
            "OneDrive belum mengonfirmasi berkas final — unggahan "
            "belum tuntas, coba lagi."
        )
    return hasil


# ---------- Jelajah / File Manager ----------

_CACHE_FOLDER: dict[str, dict] = {}
UMUR_CACHE_FOLDER = 300
_CACHE_INFO_FOLDER: dict[tuple[str, str], tuple[float, dict]] = {}
UMUR_CACHE_INFO_FOLDER = 300
_CACHE_VIDEO: dict[str, dict] = {}
UMUR_CACHE_VIDEO = 60


def batalkan_cache_folder():
    kunci = _kunci_akun()
    _CACHE_FOLDER.pop(kunci, None)
    cache_video = _CACHE_VIDEO.get(kunci)
    if cache_video is not None:
        cache_video["data"] = None
        cache_video["waktu"] = 0.0
        cache_video["kunci"] = None
    for kunci_info in [k for k in _CACHE_INFO_FOLDER if k[0] == kunci]:
        del _CACHE_INFO_FOLDER[kunci_info]


async def _anak(
    client: httpx.AsyncClient, folder_id: str
) -> list[dict]:
    """Semua anak satu folder (mentah Graph, mengikuti nextLink)."""
    if folder_id:
        url = f"{GRAPH}/items/{folder_id}/children"
    else:
        url = f"{GRAPH}/root/children"
    hasil: list[dict] = []
    headers = await _head(client)
    while url:
        resp = await client.get(
            url,
            params={"$top": "200"} if "?" not in url else None,
            headers=headers,
        )
        resp.raise_for_status()
        data = resp.json()
        hasil.extend(data.get("value", []))
        url = data.get("@odata.nextLink", "")
    return hasil


async def daftar_folder() -> list[dict]:
    """Semua folder (rekursif BFS dari root, datar, urut nama) —
    bentuk sama seperti drive.daftar_folder: [{"id","name"}]."""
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
        antrean = [""]
        jaga = 0
        while antrean and len(hasil) < 1000 and jaga < 40:
            jaga += 1
            kini = antrean.pop(0)
            for item in await _anak(client, kini):
                if "folder" in item:
                    hasil.append(
                        {"id": item["id"], "name": item.get("name", "")}
                    )
                    antrean.append(item["id"])
    hasil.sort(key=lambda f: f["name"].lower())
    _CACHE_FOLDER[_kunci_akun()] = {"data": hasil, "waktu": sekarang}
    return hasil


async def ambil_info_berkas(file_id: str) -> dict:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.get(
            f"{GRAPH}/items/{file_id.strip()}",
            headers=await _head(client),
        )
        resp.raise_for_status()
        return _petakan(resp.json())


async def ambil_info_folder_cache(file_id: str) -> dict:
    kunci = (_kunci_akun(), file_id)
    entri = _CACHE_INFO_FOLDER.get(kunci)
    sekarang = time.monotonic()
    if entri and sekarang - entri[0] < UMUR_CACHE_INFO_FOLDER:
        return entri[1]
    info = await ambil_info_berkas(file_id)
    _CACHE_INFO_FOLDER[kunci] = (sekarang, info)
    return info


async def daftar_isi_folder(folder_id: str = "") -> list[dict]:
    if folder_id and not id_valid(folder_id):
        raise ValueError("ID folder tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        mentah = await _anak(client, folder_id.strip())
    hasil = [_petakan(item) for item in mentah]
    hasil.sort(key=lambda e: (not e["folder"], e["name"].lower()))
    return hasil


async def unduh_berkas(
    client: httpx.AsyncClient,
    access_token: str,
    file_id: str,
    path_tujuan: str,
) -> int:
    """Unduh isi berkas ke berkas lokal lewat downloadUrl item."""
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    resp = await client.get(
        f"{GRAPH}/items/{file_id.strip()}",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    resp.raise_for_status()
    url = resp.json().get("@microsoft.graph.downloadUrl")
    if not url:
        raise RuntimeError("OneDrive tidak memberi URL unduh.")
    ditulis = 0
    async with client.stream("GET", url) as aliran:
        aliran.raise_for_status()
        with open(path_tujuan, "wb") as keluar:
            async for potongan in aliran.aiter_bytes(256 * 1024):
                keluar.write(potongan)
                ditulis += len(potongan)
    return ditulis


async def buat_folder(
    client: httpx.AsyncClient,
    access_token: str,
    nama: str,
    folder_induk: str = "",
) -> str:
    induk = folder_induk.strip() if folder_induk else "root"
    resp = await client.post(
        f"{GRAPH}/items/{induk}/children",
        json={
            "name": nama,
            "folder": {},
            "@microsoft.graph.conflictBehavior": "rename",
        },
        headers={"Authorization": f"Bearer {access_token}"},
    )
    resp.raise_for_status()
    batalkan_cache_folder()
    return resp.json()["id"]


async def pindah_ke_sampah(file_id: str) -> None:
    """DELETE item — masuk recycle bin OneDrive (bisa dipulihkan)."""
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.delete(
            f"{GRAPH}/items/{file_id.strip()}",
            headers=await _head(client),
        )
        resp.raise_for_status()
    batalkan_cache_folder()


async def salin_berkas(file_id: str, folder_tujuan: str = "") -> dict:
    """Salin item (folder pun bisa di Graph). Penyalinan berjalan
    asinkron di sisi Microsoft — fungsi ini mengembalikan sesudah
    perintah DITERIMA (202), berkas salinan muncul sesaat lagi."""
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    if folder_tujuan and not id_valid(folder_tujuan):
        raise ValueError("ID folder tujuan tidak valid.")
    tujuan = folder_tujuan.strip() if folder_tujuan else "root"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            f"{GRAPH}/items/{file_id.strip()}/copy",
            json={"parentReference": {"id": tujuan}},
            headers=await _head(client),
        )
        resp.raise_for_status()
    batalkan_cache_folder()
    return {"id": file_id, "disalin": True}


async def pindah_berkas(file_id: str, folder_baru: str = "") -> dict:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    if folder_baru and not id_valid(folder_baru):
        raise ValueError("ID folder tujuan tidak valid.")
    tujuan = folder_baru.strip() if folder_baru else "root"
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.patch(
            f"{GRAPH}/items/{file_id.strip()}",
            json={"parentReference": {"id": tujuan}},
            headers=await _head(client),
        )
        resp.raise_for_status()
        hasil = _petakan(resp.json())
    batalkan_cache_folder()
    return hasil


# ---------- Galeri video ----------

_EKSTENSI_VIDEO = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v")


async def daftar_video(batas: int = 200, folder_id: str = "") -> list[dict]:
    """Daftar video: per folder lewat isi folder; global lewat
    pencarian Graph per ekstensi (digabung, urut terbaru)."""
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
    hasil: list[dict] = []
    if folder_id and id_valid(folder_id):
        isi = await daftar_isi_folder(folder_id)
        hasil = [
            e for e in isi
            if str(e.get("mimeType", "")).startswith("video/")
        ]
    else:
        async with httpx.AsyncClient(timeout=30) as client:
            headers = await _head(client)
            terlihat: set[str] = set()
            for ekst in _EKSTENSI_VIDEO:
                resp = await client.get(
                    f"{GRAPH}/root/search(q='{ekst}')",
                    headers=headers,
                )
                resp.raise_for_status()
                for item in resp.json().get("value", []):
                    if item.get("id") in terlihat:
                        continue
                    if "folder" in item:
                        continue
                    terlihat.add(item["id"])
                    hasil.append(_petakan(item))
        hasil.sort(key=lambda e: e["modifiedTime"], reverse=True)
    hasil = hasil[:batas]
    _CACHE_VIDEO[_kunci_akun()] = {
        "data": hasil, "kunci": kunci_cache, "waktu": time.monotonic(),
    }
    return hasil


async def buka_media(file_id: str, range_header: str = "") -> AliranMedia:
    """Buka aliran unduh video (downloadUrl pra-otorisasi Graph —
    mendukung Range, tanpa header Authorization)."""
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=30.0, read=180.0, write=30.0,
                              pool=30.0)
    )
    try:
        resp_info = await client.get(
            f"{GRAPH}/items/{file_id.strip()}",
            headers=await _head(client),
        )
        resp_info.raise_for_status()
        url = resp_info.json().get("@microsoft.graph.downloadUrl")
        if not url:
            raise RuntimeError("OneDrive tidak memberi URL putar.")
        headers = {}
        if range_header:
            headers["Range"] = range_header
        req = client.build_request("GET", url, headers=headers)
        resp = await client.send(req, stream=True)
    except Exception:
        await client.aclose()
        raise
    return AliranMedia(client, resp)
