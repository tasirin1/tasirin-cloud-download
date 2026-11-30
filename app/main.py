"""Tasirin Cloud Download — download manager web untuk Koyeb.

Tempel URL → server mengunduh (streaming) → file diunggah ke Google Drive
pemilik. UI Bahasa Indonesia, tema terang biru-putih.
"""

import hashlib
import hmac
import html
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import drive, jobs

APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")


# ---------- Sesi login sederhana (cookie bertanda tangan HMAC) ----------

def _token_sesi() -> str:
    kunci = (APP_PASSWORD or "tanpa-sandi").encode()
    return hmac.new(kunci, b"tasirin-cloud-download", hashlib.sha256).hexdigest()


def sudah_login(request: Request) -> bool:
    if not APP_PASSWORD:
        return True  # gerbang sandi nonaktif
    return hmac.compare_digest(request.cookies.get("sesi", ""), _token_sesi())


# ---------- Tampilan ----------

GAYA = """
<style>
  body{font-family:system-ui,sans-serif;background:#eef4fb;color:#123;
       max-width:820px;margin:0 auto;padding:20px}
  h1{color:#0b5cad} a{color:#0b5cad}
  .kartu{background:#fff;border:1px solid #cfe0f2;border-radius:10px;
         padding:16px;margin:14px 0;box-shadow:0 1px 3px rgba(11,92,173,.08)}
  .peringatan{background:#fff4d6;border-color:#e8cf8a}
  .bahaya{background:#fde8e8;border-color:#f0b4b4}
  input[type=text],input[type=password],input[type=url],select{
    width:100%;padding:9px;border:1px solid #b9cfe6;border-radius:6px;
    box-sizing:border-box;margin:4px 0 10px;background:#fff}
  button,.tombol{background:#0b5cad;color:#fff;border:0;border-radius:6px;
    padding:9px 16px;cursor:pointer;text-decoration:none;display:inline-block}
  table{width:100%;border-collapse:collapse;font-size:14px}
  td,th{border-bottom:1px solid #e2ecf7;padding:7px;text-align:left;
        vertical-align:top}
  .bar{height:10px;background:#dcebf9;border-radius:5px;overflow:hidden}
  .bar>i{display:block;height:100%;background:#0b5cad}
  .kecil{font-size:13px;color:#456} code{background:#eef4fb;padding:1px 5px;
    border-radius:4px;word-break:break-all}
  .gagal{color:#b00020}.selesai{color:#0a7a42}
</style>
"""


def halaman(judul: str, isi: str, extra_head: str = "") -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><html lang='id'><head><meta charset='utf-8'>"
        f"{extra_head}"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(judul)}</title>{GAYA}</head>"
        f"<body>{isi}</body></html>"
    )


def format_ukuran(n: int | None) -> str:
    if n is None:
        return "?"
    nilai = float(n)
    for satuan in ("B", "KB", "MB", "GB", "TB"):
        if nilai < 1024 or satuan == "TB":
            return f"{nilai:.1f} {satuan}" if satuan != "B" else f"{int(nilai)} B"
        nilai /= 1024
    return "?"


# ---------- Aplikasi ----------

@asynccontextmanager
async def lifespan(app: FastAPI):
    pekerja = jobs.mulai_pekerja()
    yield
    for t in pekerja:
        t.cancel()


app = FastAPI(title="Tasirin Cloud Download", lifespan=lifespan)


@app.get("/healthz")
async def healthz():
    return JSONResponse({"status": "ok"})


@app.get("/login", response_class=HTMLResponse)
async def form_login():
    return halaman(
        "Masuk — Tasirin Cloud Download",
        "<h1>☁️ Tasirin Cloud Download</h1>"
        "<div class='kartu'><form method='post' action='/login'>"
        "<label>Sandi aplikasi</label>"
        "<input type='password' name='password' required autofocus>"
        "<button type='submit'>Masuk</button></form></div>",
    )


@app.post("/login")
async def proses_login(password: str = Form(...)):
    if APP_PASSWORD and hmac.compare_digest(password, APP_PASSWORD):
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(
            "sesi", _token_sesi(), httponly=True, samesite="lax",
            max_age=30 * 24 * 3600,
        )
        return resp
    return halaman(
        "Sandi salah",
        "<div class='kartu bahaya'><p>Sandi salah. "
        "<a href='/login'>Coba lagi</a></p></div>",
    )


@app.get("/logout")
async def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("sesi")
    return resp


def _redirect_uri() -> str:
    return f"{PUBLIC_BASE_URL}/auth/callback"


@app.get("/auth/start")
async def auth_start(request: Request):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    if not drive.bisa_hubungkan():
        return halaman(
            "Belum bisa menghubungkan",
            "<div class='kartu bahaya'><p>GOOGLE_CLIENT_ID / "
            "GOOGLE_CLIENT_SECRET belum diisi di environment Koyeb.</p>"
            "<p><a href='/'>Kembali</a></p></div>",
        )
    if not PUBLIC_BASE_URL:
        return halaman(
            "PUBLIC_BASE_URL belum diisi",
            "<div class='kartu bahaya'><p>Isi dulu env PUBLIC_BASE_URL "
            "dengan alamat publik aplikasi ini (mis. "
            "<code>https://nama-app.koyeb.app</code>), lalu restart dan "
            "coba lagi.</p><p><a href='/'>Kembali</a></p></div>",
        )
    return RedirectResponse(drive.url_konsen(_redirect_uri()), status_code=303)


@app.get("/auth/callback", response_class=HTMLResponse)
async def auth_callback(code: str = "", error: str = ""):
    if error:
        return halaman(
            "Hubungkan Drive gagal",
            f"<div class='kartu bahaya'><p>Google menjawab error: "
            f"<code>{html.escape(error)}</code></p>"
            "<p><a href='/'>Kembali</a></p></div>",
        )
    try:
        token = await drive.tukar_code(code, _redirect_uri())
    except Exception as e:
        return halaman(
            "Hubungkan Drive gagal",
            f"<div class='kartu bahaya'><p>Gagal menukar kode: "
            f"{html.escape(str(e))}</p><p><a href='/'>Kembali</a></p></div>",
        )
    refresh = token.get("refresh_token", "")
    if not refresh:
        return halaman(
            "Refresh token tidak diterbitkan",
            "<div class='kartu bahaya'><p>Google tidak memberikan refresh "
            "token kali ini. Cabut dulu akses aplikasi di "
            "<code>myaccount.google.com/permissions</code>, lalu ulangi "
            "tombol Hubungkan Google Drive.</p>"
            "<p><a href='/'>Kembali</a></p></div>",
        )
    return halaman(
        "Google Drive terhubung",
        "<div class='kartu'><h2>✅ Hampir selesai</h2>"
        "<p>Salin refresh token di bawah ini ke environment variable "
        "<code>GOOGLE_REFRESH_TOKEN</code> di Koyeb, lalu restart aplikasi. "
        "Token ini hanya ditampilkan SATU KALI di sini dan tidak disimpan "
        "di server.</p>"
        f"<p><code>{html.escape(refresh)}</code></p>"
        "<p><a href='/'>Kembali ke halaman utama</a></p></div>",
    )


@app.post("/tambah")
async def tambah_job(
    request: Request,
    url: str = Form(...),
    nama_file: str = Form(""),
    folder_id: str = Form(""),
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    url = url.strip()
    if url.startswith(("http://", "https://")):
        folder_id = folder_id.strip()
        folder_nama = ""
        if folder_id:
            # Nama folder dicari dari daftar (cache) supaya job menyimpan
            # id + nama; gagal cari tidak menghalangi job ditambahkan.
            try:
                for f in await drive.daftar_folder():
                    if f["id"] == folder_id:
                        folder_nama = f["name"]
                        break
            except Exception:
                folder_nama = ""
        jobs.tambah(url, nama_file, folder_id, folder_nama)
    return RedirectResponse("/", status_code=303)


@app.get("/", response_class=HTMLResponse)
async def beranda(request: Request):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)

    bagian = ["<h1>☁️ Tasirin Cloud Download</h1>"]

    if not APP_PASSWORD:
        bagian.append(
            "<div class='kartu bahaya'><b>⚠️ Peringatan:</b> APP_PASSWORD "
            "belum diisi — aplikasi ini TERBUKA untuk siapa saja yang tahu "
            "alamatnya. Isi APP_PASSWORD di environment Koyeb secepatnya.</div>"
        )

    # Status Google Drive + daftar folder untuk dropdown tujuan.
    folder_tersedia: list[dict] = []
    folder_gagal = False
    if drive.terhubung():
        bagian.append(
            "<div class='kartu'>✅ <b>Google Drive terhubung.</b> "
            "Pilih folder tujuan pada formulir unduhan di bawah.</div>"
        )
        try:
            folder_tersedia = await drive.daftar_folder()
        except Exception:
            folder_gagal = True
    elif drive.bisa_hubungkan():
        bagian.append(
            "<div class='kartu peringatan'><b>Google Drive belum "
            "terhubung.</b> Klik tombol ini, setujui akses, lalu salin "
            "refresh token yang muncul ke env GOOGLE_REFRESH_TOKEN di "
            "Koyeb dan restart.<br><br>"
            "<a class='tombol' href='/auth/start'>Hubungkan Google "
            "Drive</a></div>"
        )
    else:
        bagian.append(
            "<div class='kartu peringatan'><b>Google Drive belum "
            "terhubung.</b> Isi dulu GOOGLE_CLIENT_ID dan "
            "GOOGLE_CLIENT_SECRET di environment Koyeb (panduan di README), "
            "lalu restart — tombol hubungkan akan muncul di sini.</div>"
        )

    # Form tambah unduhan (dengan dropdown folder tujuan)
    bawaan = drive.folder_id()  # env DRIVE_FOLDER_ID = pilihan awal
    opsi = [
        f"<option value=''{'' if bawaan else ' selected'}>"
        "Root My Drive</option>"
    ]
    for f in folder_tersedia:
        terpilih = " selected" if f["id"] == bawaan else ""
        opsi.append(
            f"<option value='{html.escape(f['id'])}'{terpilih}>"
            f"📁 {html.escape(f['name'])}</option>"
        )
    if folder_gagal:
        catatan_folder = (
            "<p class='kecil'>Daftar folder gagal dimuat — sementara "
            "hanya Root My Drive yang bisa dipilih.</p>"
        )
    elif not drive.terhubung():
        catatan_folder = (
            "<p class='kecil'>Daftar folder belum bisa dimuat karena "
            "Google Drive belum terhubung.</p>"
        )
    else:
        catatan_folder = ""
    bagian.append(
        "<div class='kartu'><h2>Tambah unduhan</h2>"
        "<form method='post' action='/tambah'>"
        "<label>URL file</label>"
        "<input type='url' name='url' placeholder='https://contoh.com/file.zip' required>"
        "<label>Folder tujuan</label>"
        "<select name='folder_id'>"
        + "".join(opsi)
        + "</select>"
        + catatan_folder
        + "<label>Nama file (opsional)</label>"
        "<input type='text' name='nama_file' placeholder='kosongkan = deteksi otomatis'>"
        "<button type='submit'>Unduh ke Drive</button></form>"
        "<p class='kecil'>Server mengunduh file secara streaming lalu "
        "mengunggahnya ke Drive — file besar tidak ditampung di disk. "
        "Nama file dideteksi otomatis dari server sumber bila kolom nama "
        "dikosongkan.</p></div>"
    )

    # Daftar job
    daftar = sorted(jobs.DAFTAR.values(), key=lambda j: j.dibuat, reverse=True)
    baris = []
    ada_aktif = False
    for j in daftar:
        if j.status in ("antre", "jalan"):
            ada_aktif = True
        if j.persen is not None:
            progres = (
                f"<div class='bar'><i style='width:{j.persen:.0f}%'></i></div>"
                f"{j.persen:.0f}%"
            )
        else:
            progres = format_ukuran(j.terunggah)
        detail = (
            f"terunduh {format_ukuran(j.terunduh)} · "
            f"terunggah {format_ukuran(j.terunggah)}"
        )
        if j.total:
            detail += f" dari {format_ukuran(j.total)}"
        if j.status == "jalan" and j.kecepatan:
            detail += f" · {format_ukuran(int(j.kecepatan))}/dtk"
        if j.status == "gagal" and j.error:
            detail += f"<br><span class='gagal'>{html.escape(j.error)}</span>"
        if j.status == "selesai" and j.tautan_drive:
            detail += (
                f"<br><a href='{html.escape(j.tautan_drive)}' "
                "target='_blank'>Buka di Google Drive</a>"
            )
        nama = html.escape(j.nama_file or j.nama_sementara or j.url)
        tujuan = html.escape(j.folder_nama) if j.folder_id else "Root My Drive"
        if j.folder_id and not j.folder_nama:
            tujuan = "Folder terpilih"
        baris.append(
            f"<tr><td><b>{nama}</b><br><span class='kecil'>"
            f"{html.escape(j.url)}</span><br><span class='kecil'>"
            f"📁 {tujuan}</span></td>"
            f"<td class='{j.status}'>{j.status}</td>"
            f"<td style='min-width:150px'>{progres}<br>"
            f"<span class='kecil'>{detail}</span></td></tr>"
        )
    if baris:
        bagian.append(
            "<div class='kartu'><h2>Daftar unduhan</h2><table>"
            "<tr><th>File</th><th>Status</th><th>Progres</th></tr>"
            + "".join(baris)
            + "</table><p class='kecil'>Daftar tersimpan di memori server "
            "saja — restart Koyeb mengosongkannya (file di Drive tidak "
            "ikut hilang).</p></div>"
        )
    else:
        bagian.append(
            "<div class='kartu'><p class='kecil'>Belum ada unduhan.</p></div>"
        )

    if APP_PASSWORD:
        bagian.append("<p class='kecil'><a href='/logout'>Keluar</a></p>")

    # Segarkan otomatis hanya saat ada job yang masih berjalan.
    refresh = "<meta http-equiv='refresh' content='3'>" if ada_aktif else ""
    return halaman("Tasirin Cloud Download", "".join(bagian), refresh)
