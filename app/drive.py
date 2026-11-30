"""Klien Google Drive: OAuth2 + unggah resumable streaming.

Semua kredensial dibaca dari environment variable — tidak ada secret
yang disimpan di kode, di disk, atau di repo.
"""

import os

import httpx

TOKEN_URL = "https://oauth2.googleapis.com/token"
UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPE = "https://www.googleapis.com/auth/drive.file"

# Potongan unggahan wajib kelipatan 256 KB (aturan Drive API).
UKURAN_POTONGAN = 4 * 1024 * 1024  # 4 MB — kelipatan 256 KB, buffer tetap kecil


def client_id():
    return os.environ.get("GOOGLE_CLIENT_ID", "").strip()


def client_secret():
    return os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()


def refresh_token():
    return os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()


def folder_id():
    return os.environ.get("DRIVE_FOLDER_ID", "").strip()


def bisa_hubungkan():
    """Client id + secret ada → tombol "Hubungkan Google Drive" bisa dipakai."""
    return bool(client_id() and client_secret())


def terhubung():
    """Drive siap dipakai bila ketiga kredensial OAuth lengkap."""
    return bool(client_id() and client_secret() and refresh_token())


def url_konsen(redirect_uri: str) -> str:
    """Bangun URL persetujuan Google (access offline agar dapat refresh token)."""
    params = {
        "client_id": client_id(),
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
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


async def ambil_access_token(client: httpx.AsyncClient) -> str:
    """Minta access token baru dari refresh token di env."""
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
    return resp.json()["access_token"]


async def mulai_sesi_unggah(
    client: httpx.AsyncClient,
    access_token: str,
    nama_file: str,
    mime: str,
    total: int | None,
) -> str:
    """Buka sesi unggah resumable, kembalikan URI sesi."""
    metadata = {"name": nama_file}
    if folder_id():
        metadata["parents"] = [folder_id()]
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


async def kirim_potongan(
    client: httpx.AsyncClient,
    sesi_uri: str,
    data: bytes,
    mulai: int,
    total_akhir: int | None,
) -> dict | None:
    """Kirim satu potongan.

    total_akhir diisi hanya pada potongan terakhir (menandai unggahan selesai).
    Mengembalikan dict berkas Drive bila unggahan selesai, None bila Drive
    menjawab 308 (lanjutkan potongan berikutnya).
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
    resp = await client.put(sesi_uri, content=data, headers=headers)
    if resp.status_code == 308:
        return None
    resp.raise_for_status()
    return resp.json()
