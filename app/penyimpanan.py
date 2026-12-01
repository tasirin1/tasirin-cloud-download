"""Registrasi penyimpanan — multi-drive (perintah Sayang 2026-12-01:
"jangan cuma bisa google drive aja, kalau bisa multi drive").

Satu "penyimpanan" = satu akun layanan yang terhubung. Daftarnya
dibaca dari environment variable PENYIMPANAN_JSON — Koyeb tidak
punya disk persisten, jadi kredensial memang tinggal di env, sama
seperti pola lama. Formatnya daftar JSON:

    [{"id": "gdrive-kerja", "jenis": "gdrive", "label": "Drive Kerja",
      "client_id": "...", "client_secret": "...",
      "refresh_token": "..."}]

Akun lama dari env GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET /
GOOGLE_REFRESH_TOKEN OTOMATIS tampil sebagai penyimpanan
"google-utama" — deployment yang sudah jalan tidak perlu migrasi
apa pun.

Modul ini hanya mengatur DAFTAR + memasang kredensial akun aktif ke
konteks drive (contextvar per tugas asyncio). Operasi berkasnya
sendiri tetap di modul per jenis (drive untuk gdrive).
"""

import contextvars
import json
import os
import re

from . import drive

ID_BAWAAN = "google-utama"
_POLA_ID_PENYIMPANAN = re.compile(r"[a-z0-9][a-z0-9_-]{0,40}")


def _entri_lama() -> dict | None:
    """Penyimpanan bawaan dari env GOOGLE_* lama (bila lengkap)."""
    cid = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    secret = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()
    token = os.environ.get("GOOGLE_REFRESH_TOKEN", "").strip()
    if not (cid and secret and token):
        return None
    return {
        "id": ID_BAWAAN,
        "jenis": "gdrive",
        "label": "Google Drive (utama)",
        "client_id": cid,
        "client_secret": secret,
        "refresh_token": token,
    }


def _entri_dropbox_lama() -> dict | None:
    """Penyimpanan bawaan Dropbox dari env DROPBOX_* (bila lengkap)."""
    cid = os.environ.get("DROPBOX_CLIENT_ID", "").strip()
    secret = os.environ.get("DROPBOX_CLIENT_SECRET", "").strip()
    token = os.environ.get("DROPBOX_REFRESH_TOKEN", "").strip()
    if not (cid and secret and token):
        return None
    return {
        "id": "dropbox-utama",
        "jenis": "dropbox",
        "label": "Dropbox (utama)",
        "client_id": cid,
        "client_secret": secret,
        "refresh_token": token,
    }


def _entri_onedrive_lama() -> dict | None:
    """Penyimpanan bawaan OneDrive dari env ONEDRIVE_* (bila lengkap)."""
    cid = os.environ.get("ONEDRIVE_CLIENT_ID", "").strip()
    secret = os.environ.get("ONEDRIVE_CLIENT_SECRET", "").strip()
    token = os.environ.get("ONEDRIVE_REFRESH_TOKEN", "").strip()
    if not (cid and secret and token):
        return None
    return {
        "id": "onedrive-utama",
        "jenis": "onedrive",
        "label": "OneDrive (utama)",
        "client_id": cid,
        "client_secret": secret,
        "refresh_token": token,
    }


def _semua_entri() -> list[dict]:
    """Semua entri penyimpanan valid: bawaan lama + PENYIMPANAN_JSON."""
    hasil: list[dict] = []
    lama = _entri_lama()
    if lama:
        hasil.append(lama)
    od = _entri_onedrive_lama()
    if od:
        hasil.append(od)
    db = _entri_dropbox_lama()
    if db:
        hasil.append(db)
    mentah = os.environ.get("PENYIMPANAN_JSON", "").strip()
    if mentah:
        try:
            data = json.loads(mentah)
        except ValueError:
            data = []
        if isinstance(data, list):
            terlihat: set[str] = {e["id"] for e in hasil}
            for item in data:
                if not isinstance(item, dict):
                    continue
                pid = str(item.get("id") or "").strip()
                jenis = str(item.get("jenis") or "").strip()
                if (
                    not _POLA_ID_PENYIMPANAN.fullmatch(pid)
                    or pid in terlihat
                    or jenis not in ("gdrive", "onedrive", "dropbox")
                ):
                    continue
                terlihat.add(pid)
                hasil.append({
                    "id": pid,
                    "jenis": jenis,
                    "label": str(item.get("label") or pid).strip()[:60],
                    "client_id": str(item.get("client_id") or "").strip(),
                    "client_secret": str(
                        item.get("client_secret") or ""
                    ).strip(),
                    "refresh_token": str(
                        item.get("refresh_token") or ""
                    ).strip(),
                })
    return hasil


def daftar() -> list[dict]:
    """Daftar publik penyimpanan (TANPA kredensial) untuk UI."""
    return [
        {
            "id": e["id"],
            "jenis": e["jenis"],
            "label": e["label"],
            "siap": bool(
                e["client_id"] and e["client_secret"]
                and e["refresh_token"]
            ),
        }
        for e in _semua_entri()
    ]


def bawaan_id() -> str:
    """ID penyimpanan pertama yang siap dipakai ('' bila belum ada)."""
    for info in daftar():
        if info["siap"]:
            return info["id"]
    semua = daftar()
    return semua[0]["id"] if semua else ""


def sah(id_penyimpanan: str) -> bool:
    """ID penyimpanan dikenal (ada di daftar)."""
    return any(e["id"] == id_penyimpanan for e in _semua_entri())


# Jenis penyimpanan yang sedang terpasang di tugas ini — dibaca
# proksi klien untuk memilih modul penyedia.
_JENIS_AKTIF: "contextvars.ContextVar[str]" = contextvars.ContextVar(
    "jenis_penyimpanan_aktif", default="gdrive"
)


def jenis_aktif() -> str:
    return _JENIS_AKTIF.get()


def pasang(id_penyimpanan: str) -> None:
    """Pasang kredensial penyimpanan terpilih ke konteks penyedia
    untuk sisa tugas asyncio ini. ID kosong/tidak dikenal → konteks
    env bawaan Google (perilaku lama persis)."""
    from . import dropbox, onedrive

    modul = {"gdrive": drive, "onedrive": onedrive, "dropbox": dropbox}
    for e in _semua_entri():
        if e["id"] == id_penyimpanan:
            kred = {
                "client_id": e["client_id"],
                "client_secret": e["client_secret"],
                "refresh_token": e["refresh_token"],
            }
            _JENIS_AKTIF.set(e["jenis"])
            for jenis_m, m in modul.items():
                m.pasang_akun(kred if jenis_m == e["jenis"] else None)
            return
    _JENIS_AKTIF.set("gdrive")
    for m in modul.values():
        m.pasang_akun(None)


class _ProksiKlien:
    """Proksi permukaan API penyedia: atribut diteruskan ke modul
    drive (Google) atau onedrive sesuai jenis yang sedang terpasang.
    Pemanggil memakai `penyimpanan.klien.<fungsi>` tanpa perlu tahu
    penyedia di balik penyimpanan aktif."""

    def __getattr__(self, nama):
        from . import dropbox, onedrive

        modul = {
            "onedrive": onedrive,
            "dropbox": dropbox,
        }.get(jenis_aktif(), drive)
        return getattr(modul, nama)


klien = _ProksiKlien()
