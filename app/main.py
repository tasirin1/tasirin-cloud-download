"""Tasirin Cloud Download — download manager web untuk Koyeb.

Tempel URL → server mengunduh (streaming) → file diunggah ke Google Drive
pemilik. UI Bahasa Indonesia, tema terang biru-putih, dioptimalkan untuk
HP (mobile-first, target sentuh besar, tanpa framework CSS/JS eksternal).
"""

import hashlib
import hmac
import html
import os
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import quote

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import drive, ekstrak, jobs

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


# ---------- Tampilan (mobile-first, biru-putih, tanpa framework) ----------

GAYA = """
<style>
  *{box-sizing:border-box}
  body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
       background:#eef4fb;color:#16324a;margin:0;line-height:1.5;
       -webkit-text-size-adjust:100%}
  .bungkus{max-width:840px;margin:0 auto;padding:0 14px 34px}
  h1{color:#0b5cad;font-size:26px;margin:18px 0 6px}
  h2{font-size:19px;margin:4px 0 10px;color:#0b5cad}
  a{color:#0b5cad}
  /* Kepala aplikasi + navigasi */
  .kepala{display:flex;flex-wrap:wrap;align-items:center;gap:10px 14px;
          padding:16px 0 6px}
  .merek{font-size:20px;font-weight:800;color:#0b5cad;margin-right:auto}
  .nav{display:flex;flex-wrap:wrap;gap:8px}
  .nav a{display:inline-flex;align-items:center;min-height:44px;
         padding:8px 16px;background:#fff;border:1px solid #cfe0f2;
         border-radius:999px;text-decoration:none;font-weight:600;
         box-shadow:0 1px 3px rgba(11,92,173,.08)}
  .nav a.aktif{background:#0b5cad;color:#fff;border-color:#0b5cad}
  /* Kartu */
  .kartu{background:#fff;border:1px solid #d7e6f5;border-radius:14px;
         padding:18px;margin:14px 0;box-shadow:0 2px 10px rgba(11,92,173,.09)}
  .peringatan{background:#fff8e1;border-color:#ecd28a}
  .bahaya{background:#fdecec;border-color:#f0b4b4}
  .info{background:#e8f3fe;border-color:#bcd9f7}
  /* Formulir: target sentuh besar, teks 16px mencegah zoom otomatis */
  label{display:block;font-weight:600;margin:10px 0 2px}
  input[type=text],input[type=password],input[type=url],select{
    width:100%;min-height:48px;padding:12px;font-size:16px;color:#16324a;
    border:1px solid #b9cfe6;border-radius:10px;margin:4px 0 10px;
    background:#fff}
  button,.tombol{background:#0b5cad;color:#fff;border:0;border-radius:10px;
    min-height:48px;padding:12px 20px;font-size:16px;font-weight:600;
    cursor:pointer;text-decoration:none;display:inline-flex;
    align-items:center;justify-content:center;gap:6px}
  button:active,.tombol:active{background:#094d8f}
  .tombol-kecil{min-height:44px;padding:8px 14px;font-size:14px;
    border-radius:9px}
  .tombol-putih{background:#fff;color:#0b5cad;border:1px solid #b9cfe6}
  .tombol-bahaya{background:#c62828}
  form.inline{display:inline}
  /* Daftar job sebagai kartu */
  .job{border:1px solid #e2ecf7;border-radius:12px;padding:13px 14px;
       margin:10px 0;background:#fbfdff}
  .job-nama{font-weight:700;word-break:break-word}
  .bar{height:10px;background:#dcebf9;border-radius:5px;overflow:hidden;
       margin:8px 0 4px}
  .bar>i{display:block;height:100%;background:#0b5cad}
  /* Lencana status */
  .badge{display:inline-block;padding:2px 11px;border-radius:999px;
         font-size:12px;font-weight:700;vertical-align:middle}
  .badge-antre{background:#eceff1;color:#546e7a}
  .badge-jalan{background:#dbeafe;color:#0b5cad}
  .badge-selesai{background:#dcf2e5;color:#0a7a42}
  .badge-gagal{background:#fde8e8;color:#b00020}
  /* File Manager */
  .crumb{display:flex;flex-wrap:wrap;gap:6px;align-items:center;
         margin:6px 0 12px}
  .crumb a{display:inline-flex;align-items:center;min-height:40px;
           padding:6px 13px;background:#eef4fb;border:1px solid #cfe0f2;
           border-radius:999px;text-decoration:none;font-weight:600}
  .crumb .pisah{color:#789}
  .berkas{display:flex;flex-wrap:wrap;gap:8px 12px;align-items:center;
          border:1px solid #e2ecf7;border-radius:12px;padding:12px 14px;
          margin:9px 0;background:#fff}
  .berkas-ikon{font-size:27px;line-height:1}
  .berkas-info{flex:1 1 180px;min-width:0}
  .berkas-nama{font-weight:700;word-break:break-word}
  .berkas-nama a{text-decoration:none}
  .aksi{display:flex;flex-wrap:wrap;gap:8px}
  .kecil{font-size:13px;color:#56707f}
  code{background:#eef4fb;padding:1px 5px;border-radius:4px;
       word-break:break-all}
  .gagal{color:#b00020}.selesai{color:#0a7a42}
  @media (max-width:560px){
    .bungkus{padding:0 10px 28px}
    .kartu{padding:15px}
    h1{font-size:23px}
    .aksi{width:100%}
  }
</style>
"""


def _kepala(aktif: str) -> str:
    """Kepala aplikasi + navigasi (Unduh / File Manager / Keluar)."""
    keluar = (
        "<a href='/logout'>Keluar</a>" if APP_PASSWORD else ""
    )
    return (
        "<header class='kepala'>"
        "<div class='merek'>☁️ Tasirin Cloud Download</div>"
        "<nav class='nav'>"
        f"<a href='/'{' class=\"aktif\"' if aktif == 'unduh' else ''}>"
        "⬇️ Unduh</a>"
        f"<a href='/files'{' class=\"aktif\"' if aktif == 'files' else ''}>"
        "🗂️ File Manager</a>"
        f"{keluar}</nav></header>"
    )


def halaman(
    judul: str, isi: str, extra_head: str = "", navigasi: str = ""
) -> HTMLResponse:
    """Bungkus halaman. navigasi: '' (tanpa kepala), 'unduh', atau 'files'."""
    kepala = _kepala(navigasi) if navigasi else ""
    return HTMLResponse(
        f"<!doctype html><html lang='id'><head><meta charset='utf-8'>"
        f"{extra_head}"
        f"<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(judul)}</title>{GAYA}</head>"
        f"<body><div class='bungkus'>{kepala}<main>{isi}</main>"
        f"</div></body></html>"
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


_BULAN = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)


def format_tanggal(rfc3339: str) -> str:
    """'2026-12-01T05:30:00.000Z' → '1 Des 2026 05.30'; '' bila tak terbaca."""
    if not rfc3339:
        return ""
    try:
        dt = datetime.fromisoformat(rfc3339.replace("Z", "+00:00"))
    except ValueError:
        return ""
    return (
        f"{dt.day} {_BULAN[dt.month - 1]} {dt.year} "
        f"{dt.hour:02d}.{dt.minute:02d}"
    )


def kartu_drive_belum_terhubung() -> str:
    """Kartu status bila Drive belum terhubung (pola halaman utama,
    dipakai juga di File Manager)."""
    if drive.bisa_hubungkan():
        return (
            "<div class='kartu peringatan'><b>Google Drive belum "
            "terhubung.</b> Klik tombol ini, setujui akses, lalu salin "
            "refresh token yang muncul ke env GOOGLE_REFRESH_TOKEN di "
            "Koyeb dan restart.<br><br>"
            "<a class='tombol' href='/auth/start'>Hubungkan Google "
            "Drive</a></div>"
        )
    return (
        "<div class='kartu peringatan'><b>Google Drive belum "
        "terhubung.</b> Isi dulu GOOGLE_CLIENT_ID dan "
        "GOOGLE_CLIENT_SECRET di environment Koyeb (panduan di README), "
        "lalu restart — tombol hubungkan akan muncul di sini.</div>"
    )


def kartu_peringatan_sandi() -> str:
    if APP_PASSWORD:
        return ""
    return (
        "<div class='kartu bahaya'><b>⚠️ Peringatan:</b> APP_PASSWORD "
        "belum diisi — aplikasi ini TERBUKA untuk siapa saja yang tahu "
        "alamatnya. Isi APP_PASSWORD di environment Koyeb secepatnya.</div>"
    )


def kartu_job(daftar_job: list) -> tuple[str, bool]:
    """Render daftar job sebagai kartu + flag ada job aktif."""
    baris = []
    ada_aktif = False
    for j in daftar_job:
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
        if j.catatan:
            detail += f"<br>{html.escape(j.catatan)}"
        if j.status == "selesai" and j.tautan_drive:
            label = (
                "Buka folder hasil di Google Drive"
                if j.jenis == "ekstrak" else "Buka di Google Drive"
            )
            detail += (
                f"<br><a href='{html.escape(j.tautan_drive)}' "
                f"target='_blank'>{label}</a>"
            )
        nama = html.escape(j.nama_file or j.nama_sementara or j.url)
        if j.jenis == "ekstrak":
            sumber = "🗜️ Ekstrak arsip dari Google Drive"
        else:
            tujuan = (
                html.escape(j.folder_nama) if j.folder_id else "Root My Drive"
            )
            if j.folder_id and not j.folder_nama:
                tujuan = "Folder terpilih"
            sumber = (
                f"{html.escape(j.url)}<br>📁 {tujuan}"
            )
        baris.append(
            f"<div class='job'><span class='job-nama'>{nama}</span> "
            f"<span class='badge badge-{j.status}'>{j.status}</span><br>"
            f"<span class='kecil'>{sumber}</span>"
            f"{progres}<br><span class='kecil'>{detail}</span></div>"
        )
    return "".join(baris), ada_aktif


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
        "<h1>☁️ Tasirin Cloud Download</h1>"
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

    bagian = [kartu_peringatan_sandi()]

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
    else:
        bagian.append(kartu_drive_belum_terhubung())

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

    # Daftar job (kartu)
    daftar = sorted(jobs.DAFTAR.values(), key=lambda j: j.dibuat, reverse=True)
    isi_job, ada_aktif = kartu_job(daftar)
    if daftar:
        bagian.append(
            "<div class='kartu'><h2>Daftar unduhan &amp; tugas</h2>"
            + isi_job
            + "<p class='kecil'>Daftar tersimpan di memori server "
            "saja — restart Koyeb mengosongkannya (file di Drive tidak "
            "ikut hilang).</p></div>"
        )
    else:
        bagian.append(
            "<div class='kartu'><p class='kecil'>Belum ada unduhan.</p></div>"
        )

    # Segarkan otomatis hanya saat ada job yang masih berjalan.
    refresh = "<meta http-equiv='refresh' content='3'>" if ada_aktif else ""
    return halaman(
        "Tasirin Cloud Download", "".join(bagian), refresh, navigasi="unduh"
    )


# ---------- File Manager ----------

def _ke_files(folder: str, pesan: str) -> RedirectResponse:
    """Redirect ke File Manager dengan folder + pesan yang ter-encode."""
    params = []
    if folder:
        params.append(f"folder={quote(folder)}")
    if pesan:
        params.append(f"pesan={quote(pesan)}")
    url = "/files" + ("?" + "&".join(params) if params else "")
    return RedirectResponse(url, status_code=303)


def _ikon_berkas(entri: dict) -> str:
    if entri["folder"]:
        return "📁"
    if ekstrak.arsip_dikenal(entri["name"]):
        return "🗜️"
    return "📄"


@app.get("/files", response_class=HTMLResponse)
async def file_manager(request: Request, folder: str = "", pesan: str = ""):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)

    bagian = [kartu_peringatan_sandi()]
    if pesan:
        bagian.append(
            f"<div class='kartu info'>{html.escape(pesan)}</div>"
        )

    if not drive.terhubung():
        bagian.append(kartu_drive_belum_terhubung())
        return halaman(
            "File Manager — Tasirin Cloud Download",
            "".join(bagian), navigasi="files",
        )

    folder_id = folder.strip()
    if folder_id and not drive.id_valid(folder_id):
        folder_id = ""

    # Validasi folder tujuan ke API + bangun rantai breadcrumb ke root.
    rantai: list[tuple[str, str]] = []  # dari root menuju folder ini
    if folder_id:
        try:
            info = await drive.ambil_info_berkas(folder_id)
            if info.get("mimeType") != drive.MIME_FOLDER:
                raise ValueError("bukan folder")
            rantai.append((info["id"], info.get("name", "")))
            induk = (info.get("parents") or [""])[0]
            jaga = 0
            while induk and jaga < 10:
                info_induk = await drive.ambil_info_berkas(induk)
                rantai.append((info_induk["id"], info_induk.get("name", "")))
                induk = (info_induk.get("parents") or [""])[0]
                jaga += 1
            rantai.reverse()
        except Exception:
            return _ke_files(
                "", "Folder tidak ditemukan atau tidak bisa dibuka."
            )

    # Breadcrumb
    remah = ["<a href='/files'>🏠 My Drive</a>"]
    for fid, fnama in rantai:
        remah.append("<span class='pisah'>›</span>")
        remah.append(
            f"<a href='/files?folder={html.escape(fid)}'>"
            f"{html.escape(fnama)}</a>"
        )
    bagian.append(
        "<div class='kartu'><h2>🗂️ File Manager</h2>"
        "<div class='crumb'>" + "".join(remah) + "</div>"
    )

    try:
        isi = await drive.daftar_isi_folder(folder_id)
    except Exception as e:
        bagian.append(
            "<p><span class='gagal'>Isi folder gagal dimuat: "
            f"{html.escape(str(e))}</span></p></div>"
        )
        return halaman(
            "File Manager — Tasirin Cloud Download",
            "".join(bagian), navigasi="files",
        )

    if not isi:
        bagian.append("<p class='kecil'>Folder ini kosong.</p>")

    potongan = []
    for entri in isi:
        ikon = _ikon_berkas(entri)
        nama_esc = html.escape(entri["name"])
        meta = []
        if not entri["folder"] and entri["size"] is not None:
            meta.append(format_ukuran(entri["size"]))
        tgl = format_tanggal(entri["modifiedTime"])
        if tgl:
            meta.append(tgl)
        meta_teks = " · ".join(meta)

        aksi = []
        if entri["folder"]:
            nama_teks = (
                f"<a href='/files?folder={html.escape(entri['id'])}'>"
                f"{nama_esc}</a>"
            )
        else:
            nama_teks = nama_esc
            if ekstrak.format_didukung(entri["name"]):
                aksi.append(
                    "<form class='inline' method='post' "
                    "action='/files/ekstrak'>"
                    f"<input type='hidden' name='file_id' "
                    f"value='{html.escape(entri['id'])}'>"
                    f"<input type='hidden' name='folder' "
                    f"value='{html.escape(folder_id)}'>"
                    "<button class='tombol-kecil' type='submit'>"
                    "🗜️ Ekstrak</button></form>"
                )
            elif ekstrak.arsip_dikenal(entri["name"]):
                aksi.append(
                    "<span class='kecil'>format arsip belum didukung "
                    "(yang bisa: .zip, .tar, .tar.gz, .tgz, .rar, "
                    ".7z)</span>"
                )
            tautan_unduh = entri["webContentLink"] or (
                "https://drive.google.com/uc?id="
                f"{entri['id']}&export=download"
            )
            aksi.append(
                f"<a class='tombol tombol-kecil tombol-putih' "
                f"href='{html.escape(tautan_unduh)}'>⬇️ Unduh</a>"
            )
        # Hapus (ke sampah) tersedia untuk berkas maupun folder.
        aksi.append(
            "<form class='inline' method='post' action='/files/hapus' "
            "onsubmit=\"return confirm('Pindahkan berkas ini ke sampah "
            "Drive? Berkas masih bisa dipulihkan dari sampah.')\">"
            f"<input type='hidden' name='file_id' "
            f"value='{html.escape(entri['id'])}'>"
            f"<input type='hidden' name='folder' "
            f"value='{html.escape(folder_id)}'>"
            "<button class='tombol-kecil tombol-bahaya' type='submit'>"
            "🗑️ Hapus</button></form>"
        )
        potongan.append(
            "<div class='berkas'>"
            f"<div class='berkas-ikon'>{ikon}</div>"
            f"<div class='berkas-info'><div class='berkas-nama'>"
            f"{nama_teks}</div>"
            f"<div class='kecil'>{html.escape(meta_teks)}</div></div>"
            f"<div class='aksi'>{''.join(aksi)}</div></div>"
        )
    bagian.append("".join(potongan))
    bagian.append(
        "<p class='kecil'>Ekstrak arsip (.zip, .tar, .tar.gz, .tgz, "
        ".rar, .7z) berjalan sebagai tugas latar: hasil diunggah ke "
        "folder "
        "<code>&lt;nama-arsip&gt;_extracted</code> di folder yang sama, "
        "maks 500 berkas dan total maks 4 GB. Hapus = pindah ke "
        "sampah Drive (bukan hapus permanen).</p></div>"
    )

    # Job ekstrak yang sedang berjalan juga tampil di sini.
    daftar = sorted(jobs.DAFTAR.values(), key=lambda j: j.dibuat, reverse=True)
    daftar_ekstrak = [j for j in daftar if j.jenis == "ekstrak"]
    if daftar_ekstrak:
        isi_job, ada_aktif = kartu_job(daftar_ekstrak)
        bagian.append(
            "<div class='kartu'><h2>Tugas ekstrak</h2>" + isi_job + "</div>"
        )
        refresh = "<meta http-equiv='refresh' content='3'>" if ada_aktif else ""
    else:
        refresh = ""
    return halaman(
        "File Manager — Tasirin Cloud Download",
        "".join(bagian), refresh, navigasi="files",
    )


@app.post("/files/ekstrak")
async def files_ekstrak(
    request: Request, file_id: str = Form(...), folder: str = Form("")
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    folder = folder.strip()
    if not drive.terhubung():
        return _ke_files(folder, "Google Drive belum terhubung.")
    try:
        # Validasi ID ke API: nama + folder induk diambil dari metadata
        # Drive, bukan dari masukan pengguna.
        info = await drive.ambil_info_berkas(file_id)
    except Exception:
        return _ke_files(folder, "Berkas tidak ditemukan di Drive.")
    nama = info.get("name", "")
    if not ekstrak.format_didukung(nama):
        return _ke_files(
            folder,
            f"Format arsip {nama} belum didukung — yang bisa diekstrak: "
            ".zip, .tar, .tar.gz, .tgz, .rar, .7z.",
        )
    induk = (info.get("parents") or [""])[0]
    jobs.tambah_ekstrak(info["id"], nama, induk)
    return _ke_files(
        folder,
        f"Ekstrak {nama} dimulai — pantau statusnya di daftar tugas "
        "di bawah atau di halaman Unduh.",
    )


@app.post("/files/hapus")
async def files_hapus(
    request: Request, file_id: str = Form(...), folder: str = Form("")
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    folder = folder.strip()
    try:
        info = await drive.ambil_info_berkas(file_id)
        await drive.pindah_ke_sampah(info["id"])
        pesan = f"“{info.get('name', '')}” dipindahkan ke sampah Drive."
    except Exception as e:
        pesan = f"Gagal memindahkan ke sampah: {e}"
    return _ke_files(folder, pesan)
