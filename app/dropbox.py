"""Klien Dropbox: OAuth2 + API v2 (files).

Pasangan modul drive.py/onedrive.py untuk multi-drive — permukaan
fungsinya sama supaya proksi penyimpanan.klien bisa memilihnya
transparan.

Model Dropbox yang berbeda dari Google/OneDrive:
- Berkas dialamatkan lewat JALUR (path), bukan ID. Di modul ini
  "file_id" = path_lower Dropbox ("" = root). Semua endpoint files
  menerima path, jadi konsisten dari jelajah sampai unggah.
- mimeType tidak disediakan API → ditebak dari ekstensi nama.
- Unggah sesi (upload_session) TIDAK mewajibkan total di muka dan
  tidak punya kelipatan potongan wajib — aliran tanpa total jalan
  apa adanya (tanpa mode spool seperti OneDrive).
- Folder BISA disalin dan dipindah seperti berkas.
- Tidak ada URL unduh langsung di metadata → webContentLink kosong
  (tombol Unduh FM tidak tampil; putar video tetap bisa lewat
  buka_media yang men-streaming lewat server ini).

Kredensial dari konteks akun aktif atau env DROPBOX_CLIENT_ID /
DROPBOX_CLIENT_SECRET / DROPBOX_REFRESH_TOKEN.
"""

import asyncio
import contextvars
import mimetypes
import os
import time
import uuid

import httpx

from .drive import AliranMedia, FolderTidakBisaDisalin

API = "https://api.dropboxapi.com/2"
ISI = "https://content.dropboxapi.com/2"
TOKEN_URL = "https://api.dropboxapi.com/oauth2/token"
AUTH_URL = "https://www.dropbox.com/oauth2/authorize"

UKURAN_POTONGAN = 4 * 1024 * 1024
MIME_FOLDER = "application/vnd.google-apps.folder"
TAUTAN_FOLDER = ""
TAUTAN_BERKAS = ""

_KONTEKS_AKUN: contextvars.ContextVar = contextvars.ContextVar(
    "kredensial_akun_dropbox", default=None
)


def pasang_akun(kredensial) -> None:
    _KONTEKS_AKUN.set(kredensial)


def _dari_konteks(kunci: str, env: str) -> str:
    kred = _KONTEKS_AKUN.get()
    if kred:
        nilai = str(kred.get(kunci) or "").strip()
        if nilai:
            return nilai
    return os.environ.get(env, "").strip()


def client_id():
    return _dari_konteks("client_id", "DROPBOX_CLIENT_ID")


def client_secret():
    return _dari_konteks("client_secret", "DROPBOX_CLIENT_SECRET")


def refresh_token():
    return _dari_konteks("refresh_token", "DROPBOX_REFRESH_TOKEN")


def folder_id():
    return ""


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
        "token_access_type": "offline",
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
                "grant_type": "authorization_code",
                "client_id": client_id(),
                "client_secret": client_secret(),
                "redirect_uri": redirect_uri,
            },
        )
        resp.raise_for_status()
        return resp.json()


_CACHE_TOKEN: dict[str, dict] = {}
MARJIN_TOKEN = 120


async def ambil_access_token(
    client: httpx.AsyncClient, paksa_baru: bool = False
) -> str:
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
            "grant_type": "refresh_token",
            "refresh_token": refresh_token(),
            "client_id": client_id(),
            "client_secret": client_secret(),
        },
    )
    resp.raise_for_status()
    data = resp.json()
    token = data["access_token"]
    try:
        umur = int(data.get("expires_in") or 14400)
    except (TypeError, ValueError):
        umur = 14400
    _CACHE_TOKEN[kunci] = {
        "token": token,
        "kedaluwarsa": sekarang + max(60, umur - MARJIN_TOKEN),
    }
    return token


async def _rpc(
    client: httpx.AsyncClient, endpoint: str, arg: dict | None,
    token: str | None = None,
) -> dict:
    """Panggilan RPC files/* (JSON). token None = ambil dari cache."""
    if token is None:
        token = await ambil_access_token(client)
    resp = await client.post(
        f"{API}/files/{endpoint}",
        json=arg,
        headers={"Authorization": f"Bearer {token}"},
    )
    resp.raise_for_status()
    return resp.json() if resp.content else {}


# ---------- Pemetaan ----------

def _mime_dari_nama(nama: str) -> str:
    mime, _ = mimetypes.guess_type(nama)
    return mime or "application/octet-stream"


def _petakan(entri: dict) -> dict:
    folder = entri.get(".tag") == "folder"
    path = entri.get("path_lower", "")
    induk = path.rsplit("/", 1)[0] if "/" in path else ""
    return {
        "id": path,
        "name": entri.get("name", ""),
        "mimeType": MIME_FOLDER if folder else _mime_dari_nama(
            entri.get("name", "")
        ),
        "size": None if folder else entri.get("size"),
        "modifiedTime": entri.get("server_modified", ""),
        "webContentLink": "",
        "webViewLink": "",
        "folder": folder,
        "parents": [induk] if induk else [],
        "path_display": entri.get("path_display", path),
    }


def id_valid(file_id: str) -> bool:
    """ID Dropbox = path: diawali '/', tanpa karakter kontrol, maks
    1000 karakter. Root diwakili string kosong (ditangani pemanggil
    sebagai kasus khusus, bukan lewat fungsi ini)."""
    s = file_id or ""
    if not s.startswith("/") or len(s) > 1000:
        return False
    return all(ord(c) > 31 for c in s)


# ---------- Unggah sesi ----------

_SESI: dict[str, dict] = {}


async def mulai_sesi_unggah(
    client: httpx.AsyncClient,
    access_token: str,
    nama_file: str,
    mime: str,
    total: int | None,
    folder_tujuan: str = "",
) -> str:
    """Mulai upload_session Dropbox. Mengembalikan URI sesi internal
    (dbsesi://…) — keadaan sesi (id + offset + tujuan) di memori."""
    data = await _rpc(
        client, "upload_session/start", {"close": False}, access_token
    )
    uri = f"dbsesi://{uuid.uuid4().hex}"
    _SESI[uri] = {
        "id": data["session_id"],
        "offset": 0,
        "nama": nama_file,
        "folder": folder_tujuan or "",
        "token": access_token,
    }
    return uri


async def _isi_post(
    client: httpx.AsyncClient,
    endpoint: str,
    arg: dict,
    data: bytes,
    token: str,
) -> httpx.Response:
    """POST ke content host dengan coba-ulang gangguan sementara."""
    import json as _json

    jeda = 1.0
    resp = None
    for percobaan in range(3):
        try:
            resp = await client.post(
                f"{ISI}/files/{endpoint}",
                content=data,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Dropbox-API-Arg": _json.dumps(arg),
                    "Content-Type": "application/octet-stream",
                },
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
    return resp


async def kirim_potongan(
    client: httpx.AsyncClient,
    sesi_uri: str,
    data: bytes,
    mulai: int,
    total_akhir: int | None,
) -> dict:
    """Kontrak sama seperti drive.kirim_potongan: potongan tengah →
    {"_308": True, "terkonfirmasi": offset baru}; potongan terakhir
    (total_akhir terisi) → append (bila ada data) + finish, kembalikan
    metadata berkas hasil."""
    keadaan = _SESI.get(sesi_uri)
    if keadaan is None:
        raise RuntimeError("Sesi unggah Dropbox tidak dikenal.")
    if mulai != keadaan["offset"]:
        # Offset pemanggil menyimpang dari catatan sesi (mis. sesudah
        # sinkron ulang) — percaya catatan sesi sendiri.
        mulai = keadaan["offset"]
    terakhir = total_akhir is not None
    if data:
        resp = await _isi_post(
            client,
            "upload_session/append_v2",
            {
                "cursor": {
                    "session_id": keadaan["id"],
                    "offset": keadaan["offset"],
                },
                "close": False,
            },
            data,
            keadaan["token"],
        )
        if resp.status_code == 409:
            # Offset salah menurut server: ambil offset yang benar
            # dari badan galat dan laporkan sebagai terkonfirmasi.
            try:
                benar = (
                    resp.json()["error"]["correct_offset"]
                )
            except Exception:
                resp.raise_for_status()
            keadaan["offset"] = int(benar)
            return {"_308": True, "terkonfirmasi": keadaan["offset"]}
        resp.raise_for_status()
        keadaan["offset"] += len(data)
    if not terakhir:
        return {"_308": True, "terkonfirmasi": keadaan["offset"]}
    tujuan = (keadaan["folder"] or "") + "/" + keadaan["nama"]
    data_selesai = await _rpc(
        client,
        "upload_session/finish",
        {
            "cursor": {
                "session_id": keadaan["id"],
                "offset": keadaan["offset"],
            },
            "commit": {
                "path": tujuan,
                "mode": "add",
                "autorename": True,
                "mute": False,
            },
        },
        keadaan["token"],
    )
    _SESI.pop(sesi_uri, None)
    return _petakan(data_selesai)


async def unggah_berkas_lokal(
    client: httpx.AsyncClient,
    access_token: str,
    path_lokal: str,
    nama_file: str,
    folder_tujuan: str = "",
    on_progres=None,
) -> dict:
    total = os.path.getsize(path_lokal)
    sesi = await mulai_sesi_unggah(
        client, access_token, nama_file, "application/octet-stream",
        total, folder_tujuan,
    )
    hasil: dict | None = None
    posisi = 0
    with open(path_lokal, "rb") as berkas:
        while True:
            berkas.seek(posisi)
            data = berkas.read(UKURAN_POTONGAN)
            terakhir = posisi + len(data) >= total
            jawab = await kirim_potongan(
                client, sesi, data, posisi, total if terakhir else None
            )
            if jawab.get("_308"):
                sampai = jawab.get("terkonfirmasi")
                baru = (
                    sampai if sampai is not None
                    else posisi + len(data)
                )
                if baru <= posisi and data:
                    raise RuntimeError(
                        "Dropbox tidak mengonfirmasi byte baru — "
                        "unggahan macet."
                    )
                if on_progres and baru > posisi:
                    on_progres(baru - posisi)
                posisi = baru
                continue
            hasil = jawab
            if on_progres:
                on_progres(len(data))
            break
    if hasil is None:
        raise RuntimeError(
            "Dropbox belum mengonfirmasi berkas final — unggahan "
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


async def _daftar_semua(
    client: httpx.AsyncClient, path: str, rekursif: bool
) -> list[dict]:
    data = await _rpc(
        client, "list_folder",
        {"path": path, "recursive": rekursif, "limit": 2000},
    )
    hasil = list(data.get("entries", []))
    while data.get("has_more"):
        data = await _rpc(
            client, "list_folder/continue", {"cursor": data["cursor"]}
        )
        hasil.extend(data.get("entries", []))
    return hasil


async def daftar_folder() -> list[dict]:
    if not terhubung():
        return []
    sekarang = time.monotonic()
    cache = _CACHE_FOLDER.get(_kunci_akun()) or {"waktu": 0.0, "data": None}
    if (
        cache["data"] is not None
        and sekarang - cache["waktu"] < UMUR_CACHE_FOLDER
    ):
        return cache["data"]
    async with httpx.AsyncClient(timeout=30) as client:
        mentah = await _daftar_semua(client, "", True)
    hasil = [
        {"id": e["path_lower"], "name": e.get("name", "")}
        for e in mentah if e.get(".tag") == "folder"
    ]
    hasil.sort(key=lambda f: f["name"].lower())
    _CACHE_FOLDER[_kunci_akun()] = {"data": hasil, "waktu": sekarang}
    return hasil


async def ambil_info_berkas(file_id: str) -> dict:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        data = await _rpc(
            client, "get_metadata", {"path": file_id.strip()}
        )
    return _petakan(data)


async def ambil_info_folder_cache(file_id: str) -> dict:
    kunci = (_kunci_akun(), file_id)
    entri = _CACHE_INFO_FOLDER.get(kunci)
    sekarang = time.monotonic()
    if entri and sekarang - entri[0] < UMUR_CACHE_INFO_FOLDER:
        return entri[1]
    if file_id in ("", "/"):
        # Root Dropbox tidak punya metadata — buat penanda root.
        info = {
            "id": "", "name": "", "mimeType": MIME_FOLDER,
            "size": None, "modifiedTime": "", "webContentLink": "",
            "webViewLink": "", "folder": True, "parents": [],
        }
    else:
        info = await ambil_info_berkas(file_id)
    _CACHE_INFO_FOLDER[kunci] = (sekarang, info)
    return info


async def daftar_isi_folder(folder_id: str = "") -> list[dict]:
    if folder_id and not id_valid(folder_id):
        raise ValueError("ID folder tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        mentah = await _daftar_semua(client, folder_id.strip(), False)
    hasil = [_petakan(e) for e in mentah]
    hasil.sort(key=lambda e: (not e["folder"], e["name"].lower()))
    return hasil


async def _unduh_aliran(
    client: httpx.AsyncClient,
    access_token: str,
    file_id: str,
    range_header: str = "",
):
    """Buka respons streaming unduh Dropbox (content host)."""
    import json as _json

    headers = {
        "Authorization": f"Bearer {access_token}",
        "Dropbox-API-Arg": _json.dumps({"path": file_id.strip()}),
    }
    if range_header:
        headers["Range"] = range_header
    req = client.build_request(
        "POST", f"{ISI}/files/download", headers=headers
    )
    return await client.send(req, stream=True)


async def unduh_berkas(
    client: httpx.AsyncClient,
    access_token: str,
    file_id: str,
    path_tujuan: str,
) -> int:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    ditulis = 0
    resp = await _unduh_aliran(client, access_token, file_id)
    try:
        resp.raise_for_status()
        with open(path_tujuan, "wb") as keluar:
            async for potongan in resp.aiter_bytes(256 * 1024):
                keluar.write(potongan)
                ditulis += len(potongan)
    finally:
        await resp.aclose()
    return ditulis


async def buat_folder(
    client: httpx.AsyncClient,
    access_token: str,
    nama: str,
    folder_induk: str = "",
) -> str:
    path = (folder_induk or "") + "/" + nama
    data = await _rpc(
        client, "create_folder_v2",
        {"path": path, "autorename": True}, access_token,
    )
    batalkan_cache_folder()
    return data.get("metadata", {}).get("path_lower", path.lower())


async def pindah_ke_sampah(file_id: str) -> None:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        await _rpc(client, "delete_v2", {"path": file_id.strip()})
    batalkan_cache_folder()


async def salin_berkas(file_id: str, folder_tujuan: str = "") -> dict:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    if folder_tujuan and not id_valid(folder_tujuan):
        raise ValueError("ID folder tujuan tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        info = await _rpc(
            client, "get_metadata", {"path": file_id.strip()}
        )
        tujuan = (folder_tujuan or "") + "/" + info.get("name", "")
        data = await _rpc(
            client, "copy_v2",
            {"from_path": file_id.strip(), "to_path": tujuan},
        )
    batalkan_cache_folder()
    return _petakan(data.get("metadata", {}))


async def pindah_berkas(file_id: str, folder_baru: str = "") -> dict:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    if folder_baru and not id_valid(folder_baru):
        raise ValueError("ID folder tujuan tidak valid.")
    async with httpx.AsyncClient(timeout=30) as client:
        info = await _rpc(
            client, "get_metadata", {"path": file_id.strip()}
        )
        tujuan = (folder_baru or "") + "/" + info.get("name", "")
        data = await _rpc(
            client, "move_v2",
            {"from_path": file_id.strip(), "to_path": tujuan},
        )
    batalkan_cache_folder()
    return _petakan(data.get("metadata", {}))


# ---------- Galeri video ----------

async def daftar_video(batas: int = 200, folder_id: str = "") -> list[dict]:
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
    async with httpx.AsyncClient(timeout=30) as client:
        mentah = await _daftar_semua(
            client, folder_id.strip() if folder_id else "", not folder_id
        )
    hasil = [
        _petakan(e) for e in mentah
        if e.get(".tag") == "file"
        and _mime_dari_nama(e.get("name", "")).startswith("video/")
    ]
    hasil.sort(key=lambda e: e["modifiedTime"], reverse=True)
    hasil = hasil[:batas]
    _CACHE_VIDEO[_kunci_akun()] = {
        "data": hasil, "kunci": kunci_cache, "waktu": time.monotonic(),
    }
    return hasil


async def buka_media(file_id: str, range_header: str = "") -> AliranMedia:
    if not id_valid(file_id):
        raise ValueError("ID berkas tidak valid.")
    client = httpx.AsyncClient(
        timeout=httpx.Timeout(connect=30.0, read=180.0, write=30.0,
                              pool=30.0)
    )
    try:
        token = await ambil_access_token(client)
        resp = await _unduh_aliran(client, token, file_id, range_header)
    except Exception:
        await client.aclose()
        raise
    return AliranMedia(client, resp)
