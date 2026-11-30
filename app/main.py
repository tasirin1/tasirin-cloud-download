"""Tasirin Cloud Download — download manager web untuk Koyeb.

Tempel URL → server mengunduh (streaming) → file diunggah ke Google Drive
pemilik. UI Bahasa Indonesia dengan bahasa visual yang sama seperti
remote web Tasirin Download Manager (palet biru #1565C0, kartu putih,
radius 16px), dioptimalkan untuk HP (mobile-first, target sentuh besar,
tanpa framework CSS/JS eksternal).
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
  /* Bahasa visual mengikuti remote web Tasirin Download Manager:
     token warna, radius, bayangan, dan gaya komponen yang sama. */
  :root{
    color-scheme:light;
    --bg:#F2F4F8; --bg-soft:#E8EEF6; --card:#ffffff; --ink:#1B1F27;
    --muted:#5d6a86; --primary:#1565C0; --primary-2:#0D47A1;
    --primary-soft:#E3F0FB; --grad:#1565C0;
    --grad-shadow:rgba(21,101,192,.28);
    --accent:#F57C00; --focus:#E65100; --focus-ring:#E65100;
    --green-line:rgba(11,122,67,.35); --primary-line:rgba(21,101,192,.35);
    --amber-line:rgba(154,95,0,.35); --red-line:rgba(196,40,31,.4);
    --green:#0b7a43; --green-bg:#e6f6ee;
    --red:#c4281f; --red-bg:#fdeceb;
    --amber:#9a5f00; --amber-bg:#fdf3e0;
    --blue-bg:#E3F0FB; --line:#E5E9F0; --field-line:#7588A6;
    --radius:16px; --radius-sm:10px;
    --shadow-sm:0 1px 2px rgba(23,32,58,.06),0 2px 12px rgba(23,32,58,.05);
    --shadow:0 1px 2px rgba(23,32,58,.04),0 10px 28px rgba(23,32,58,.07);
    --topbar-bg:#fbfcfe; --track:#e9edf5; --hover-soft:#e3e8f4;
  }
  @media (prefers-color-scheme:dark){
    :root{
      color-scheme:dark;
      --bg:#0A0F24; --bg-soft:#0D1738; --card:#141E3D; --ink:#EAF0FF;
      --muted:#93A5CC; --primary:#42A5F5; --primary-2:#90CAF9;
      --primary-soft:#16265C; --grad:#1E88E5;
      --grad-shadow:rgba(30,136,229,.35);
      --accent:#ff922b; --focus:#ff922b; --focus-ring:#3a2410;
      --green-line:rgba(102,187,106,.45); --primary-line:rgba(66,165,245,.4);
      --amber-line:rgba(255,202,40,.45); --red-line:rgba(229,115,115,.45);
      --green:#66BB6A; --green-bg:#0B2E22;
      --red:#E57373; --red-bg:#33181C;
      --amber:#FFCA28; --amber-bg:#33270E;
      --blue-bg:#16265C; --line:#2A3757; --field-line:#64769F;
      --shadow-sm:0 1px 2px rgba(0,0,0,.25);
      --shadow:0 1px 2px rgba(0,0,0,.3),0 10px 28px rgba(0,0,0,.45);
      --topbar-bg:#0D1738; --track:#1E2A4A; --hover-soft:#1B2748;
    }
    body{background:linear-gradient(180deg,var(--primary-soft),
      var(--bg-soft) 45%,var(--bg));background-attachment:fixed}
    .pill.aktif{background:#1565C0;color:#fff}
    button,.tombol{color:#212121}
    .tombol-putih{color:var(--ink)}
    .tombol-bahaya{color:#212121}
    .bar>i{background:linear-gradient(90deg,#42A5F5,var(--primary-2))}
    .berkas-ikon.ico-arc{background:rgba(84,110,122,.25)}
  }
  *{box-sizing:border-box}
  html{-webkit-text-size-adjust:100%}
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,
       "Helvetica Neue",Arial,sans-serif;background:var(--bg);
       color:var(--ink);margin:0;font-size:14px;line-height:1.45;
       -webkit-font-smoothing:antialiased}
  .bungkus{max-width:880px;margin:10px auto 0;
           padding:0 12px calc(34px + env(safe-area-inset-bottom,0px))}
  h1{font-size:20px;font-weight:800;letter-spacing:-.3px;margin:14px 0 8px}
  h2{font-size:17px;font-weight:800;letter-spacing:-.2px;margin:2px 0 10px}
  a{color:var(--primary)}
  :focus-visible{outline:3px solid var(--focus);outline-offset:2px}
  /* Topbar lengket + merek (pola .topbar/.brand remote web) */
  .topbar{position:sticky;top:0;z-index:40;background:var(--topbar-bg);
          border-bottom:1px solid var(--line);box-shadow:var(--shadow-sm);
          padding-top:env(safe-area-inset-top,0px)}
  .topbar-in{max-width:880px;margin:0 auto;padding:12px 16px;display:flex;
             align-items:center;gap:8px;flex-wrap:wrap}
  .brand{display:flex;align-items:center;gap:10px;margin-right:auto;
         text-decoration:none;color:inherit}
  .brand-mark{width:34px;height:34px;flex:0 0 auto;
              border-radius:var(--radius-sm);background:var(--grad);
              color:#fff;display:inline-flex;align-items:center;
              justify-content:center;box-shadow:0 3px 10px var(--grad-shadow)}
  .brand-mark svg{width:18px;height:18px;display:block}
  .brand-word{font-weight:800;font-size:16px;line-height:1.25}
  .brand-word small{display:block;font-weight:500;font-size:11px;
                    opacity:.62;letter-spacing:.3px}
  /* Navigasi pill (pola .pill remote web) */
  .nav{display:flex;flex-wrap:wrap;gap:8px}
  .nav a{display:inline-flex;align-items:center;gap:6px;min-height:44px;
         padding:10px 14px;border-radius:999px;border:1px solid var(--line);
         background:var(--card);color:var(--ink);font-size:13px;
         font-weight:600;text-decoration:none;transition:all .15s ease}
  .nav a:hover{border-color:var(--primary);color:var(--primary);
               background:var(--primary-soft)}
  .nav a.aktif{background:var(--grad);border-color:transparent;color:#fff;
               box-shadow:0 4px 12px var(--grad-shadow)}
  .nav a.aktif:hover{filter:brightness(1.08);color:#fff}
  /* Kartu */
  .kartu{background:var(--card);border:1px solid var(--line);
         border-radius:var(--radius);padding:16px;margin:12px 0;
         box-shadow:var(--shadow)}
  .peringatan{background:var(--amber-bg);border-color:var(--amber-line);
              box-shadow:var(--shadow-sm)}
  .bahaya{background:var(--red-bg);border-color:var(--red-line);
          box-shadow:var(--shadow-sm)}
  .info{background:var(--primary-soft);border-color:var(--primary-line);
        box-shadow:var(--shadow-sm)}
  /* Formulir: target sentuh besar, teks 16px mencegah zoom otomatis */
  label{display:block;font-weight:600;margin:10px 0 2px}
  input[type=text],input[type=password],input[type=url],select{
    width:100%;min-height:48px;padding:12px;font-size:16px;color:var(--ink);
    border:1px solid var(--field-line);border-radius:var(--radius-sm);
    margin:4px 0 10px;background:var(--bg);
    transition:border-color .15s ease,box-shadow .15s ease}
  input:focus,select:focus{outline:none;border-color:var(--focus);
    box-shadow:0 0 0 3px var(--focus-ring)}
  input::placeholder{color:var(--muted);opacity:1}
  button,.tombol{background:var(--primary);color:#fff;border:0;
    border-radius:var(--radius-sm);min-height:48px;padding:12px 20px;
    font-size:15px;font-weight:700;cursor:pointer;text-decoration:none;
    display:inline-flex;align-items:center;justify-content:center;gap:6px;
    box-shadow:0 2px 6px var(--grad-shadow);transition:all .15s ease}
  button:hover,.tombol:hover{background:var(--primary-2)}
  .tombol-kecil{min-height:44px;padding:8px 14px;font-size:13px;
    font-weight:700;border-radius:999px}
  .tombol-putih{background:var(--bg-soft);color:var(--ink);
    border:1px solid var(--line);box-shadow:none}
  .tombol-putih:hover{background:var(--hover-soft)}
  .tombol-bahaya{background:var(--red);box-shadow:none}
  .tombol-bahaya:hover{background:var(--red);filter:brightness(1.1)}
  form.inline{display:inline}
  /* Daftar job sebagai kartu (pola li.item remote web: aksen kiri
     berwarna mengikuti status) */
  .job{border:1px solid var(--line);border-left:3px solid var(--line);
       border-radius:var(--radius);padding:12px 14px;margin:10px 0;
       background:var(--card)}
  .job.st-jalan{border-left-color:var(--primary)}
  .job.st-selesai{border-left-color:var(--green)}
  .job.st-gagal{border-left-color:var(--red)}
  .job.st-antre{border-left-color:var(--amber)}
  .job-nama{font-weight:700;font-size:14px;word-break:break-word}
  .bar-wrap{display:flex;align-items:center;gap:6px;margin-top:4px}
  .bar{height:6px;flex:1;background:var(--track);border-radius:999px;
       overflow:hidden}
  .bar>i{display:block;height:100%;border-radius:999px;
         background:linear-gradient(90deg,#64B5F6,var(--primary));
         transition:width .6s cubic-bezier(.4,0,.2,1)}
  .bar-pct{flex:0 0 auto;min-width:38px;text-align:right;font-size:12px;
           font-weight:700;color:var(--primary);
           font-variant-numeric:tabular-nums}
  /* Lencana status (pola .badge remote web) */
  .badge{display:inline-block;padding:2px 10px;border-radius:999px;
         font-size:11px;font-weight:700;vertical-align:middle}
  .badge-antre{background:var(--bg-soft);color:var(--muted);
               border:1px solid var(--line)}
  .badge-jalan{background:var(--blue-bg);color:var(--primary);
               border:1px solid var(--primary-line)}
  .badge-selesai{background:var(--green-bg);color:var(--green);
                 border:1px solid var(--green-line)}
  .badge-gagal{background:var(--red-bg);color:var(--red);
               border:1px solid var(--red-line)}
  /* File Manager: breadcrumb pill (pola .fs-path/.fs-crumb) */
  .crumb{display:flex;flex-wrap:wrap;align-items:center;gap:4px;
         background:var(--card);border:1px solid var(--line);
         border-radius:var(--radius-sm);padding:4px 8px;margin:6px 0 12px}
  .crumb a{display:inline-flex;align-items:center;min-height:44px;
           padding:6px 12px;background:var(--bg-soft);
           border:1px solid var(--line);border-radius:999px;
           text-decoration:none;font-weight:600;font-size:13px;
           color:var(--muted)}
  .crumb a:hover{color:var(--primary);border-color:var(--primary)}
  .crumb a:last-of-type{background:var(--primary-soft);
           color:var(--primary)}
  .crumb .pisah{color:var(--muted);opacity:.55;font-size:10px;padding:0 1px}
  /* Baris berkas (pola .fs-row + .fs-ico remote web) */
  .berkas{display:flex;flex-wrap:wrap;gap:8px 10px;align-items:center;
          background:var(--card);border:1px solid var(--line);
          border-radius:var(--radius);padding:10px 12px;margin:9px 0;
          transition:border-color .15s ease,box-shadow .15s ease}
  .berkas:hover{box-shadow:var(--shadow-sm)}
  .berkas-ikon{flex:0 0 38px;height:38px;border-radius:var(--radius-sm);
          display:inline-flex;align-items:center;justify-content:center;
          font-size:18px;background:var(--bg-soft);
          border:1px solid var(--line)}
  .berkas-ikon.ico-folder{background:var(--blue-bg);border-color:transparent}
  .berkas-ikon.ico-arc{background:#eceff1;border-color:transparent}
  .berkas-info{flex:1 1 180px;min-width:0}
  .berkas-nama{font-weight:700;font-size:13px;word-break:break-word}
  .berkas-nama a{text-decoration:none;color:var(--ink)}
  .berkas-nama a:hover{color:var(--primary)}
  .aksi{display:flex;flex-wrap:wrap;gap:8px}
  .kecil{font-size:12px;color:var(--muted)}
  code{background:var(--bg-soft);padding:1px 5px;border-radius:6px;
       word-break:break-all}
  .gagal{color:var(--red)}.selesai{color:var(--green)}
  /* Halaman masuk: merek terpusat di atas kartu */
  .masuk{max-width:420px;margin:6vh auto 0;text-align:center}
  .masuk .brand-mark{width:52px;height:52px;border-radius:14px}
  .masuk .brand-mark svg{width:28px;height:28px}
  .masuk h1{margin:12px 0 2px}
  .masuk .sub{color:var(--muted);font-size:13px;margin-bottom:6px}
  .masuk .kartu{text-align:left}
  .masuk button{width:100%}
  @media (max-width:560px){
    .bungkus{padding:0 10px calc(28px + env(safe-area-inset-bottom,0px))}
    .kartu{padding:14px}
    .aksi{width:100%}
  }
</style>
"""


_SVG_UNDUH = (
    "<svg viewBox='0 0 24 24' aria-hidden='true'>"
    "<path d='M12 5v8.6l3.2-3.2 1.4 1.4L12 17.4l-4.6-4.6 1.4-1.4"
    "L12 13.6V5z' fill='#fff'/></svg>"
)

_FAVICON = (
    "<link rel='icon' href=\"data:image/svg+xml,%3Csvg "
    "xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E"
    "%3Crect width='24' height='24' rx='6' fill='%231565C0'/%3E"
    "%3Cpath d='M12 5v8.6l3.2-3.2 1.4 1.4L12 17.4l-4.6-4.6 1.4-1.4"
    "L12 13.6V5z' fill='%23fff'/%3E%3C/svg%3E\">"
)


def _kepala(aktif: str) -> str:
    """Topbar lengket + navigasi pill (Unduh / File Manager / Keluar),
    mengikuti pola .topbar/.brand/.pill remote web Download Manager."""
    keluar = (
        "<a href='/logout'>Keluar</a>" if APP_PASSWORD else ""
    )
    return (
        "<header class='topbar'><div class='topbar-in'>"
        "<span class='brand'>"
        f"<span class='brand-mark'>{_SVG_UNDUH}</span>"
        "<span class='brand-word'>Tasirin Cloud Download"
        "<small>Unduh ke Google Drive</small></span></span>"
        "<nav class='nav'>"
        f"<a href='/'{' class=\"aktif\"' if aktif == 'unduh' else ''}>"
        "⬇️ Unduh</a>"
        f"<a href='/files'{' class=\"aktif\"' if aktif == 'files' else ''}>"
        "🗂️ File Manager</a>"
        f"{keluar}</nav></div></header>"
    )


def halaman(
    judul: str, isi: str, extra_head: str = "", navigasi: str = ""
) -> HTMLResponse:
    """Bungkus halaman. navigasi: '' (tanpa kepala), 'unduh', atau 'files'."""
    kepala = _kepala(navigasi) if navigasi else ""
    return HTMLResponse(
        f"<!doctype html><html lang='id'><head><meta charset='utf-8'>"
        f"{extra_head}"
        f"<meta name='viewport' content='width=device-width,"
        f"initial-scale=1,viewport-fit=cover'>"
        f"<meta name='theme-color' content='#fbfcfe'>{_FAVICON}"
        f"<title>{html.escape(judul)}</title>{GAYA}</head>"
        f"<body>{kepala}<div class='bungkus'><main>{isi}</main>"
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
                f"<div class='bar-wrap'><div class='bar'>"
                f"<i style='width:{j.persen:.0f}%'></i></div>"
                f"<span class='bar-pct'>{j.persen:.0f}%</span></div>"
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
            f"<div class='job st-{j.status}'><span class='job-nama'>"
            f"{nama}</span> "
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


def _merek_masuk() -> str:
    """Merek terpusat untuk halaman tanpa topbar (login & sandi salah)."""
    return (
        f"<span class='brand-mark'>{_SVG_UNDUH}</span>"
        "<h1>Tasirin Cloud Download</h1>"
        "<p class='sub'>Unduh ke Google Drive</p>"
    )


@app.get("/login", response_class=HTMLResponse)
async def form_login():
    return halaman(
        "Masuk — Tasirin Cloud Download",
        "<div class='masuk'>" + _merek_masuk()
        + "<div class='kartu'><form method='post' action='/login'>"
        "<label>Sandi aplikasi</label>"
        "<input type='password' name='password' required autofocus>"
        "<button type='submit'>Masuk</button></form></div></div>",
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
        "<div class='masuk'>" + _merek_masuk()
        + "<div class='kartu bahaya'><p>Sandi salah. "
        "<a href='/login'>Coba lagi</a></p></div></div>",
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


def _ikon_berkas(entri: dict) -> tuple[str, str]:
    """(emoji, kelas petak ikon) mengikuti pola .fs-ico remote web:
    folder ber-tint biru, arsip ber-tint abu, berkas lain netral."""
    if entri["folder"]:
        return "📁", "ico-folder"
    if ekstrak.arsip_dikenal(entri["name"]):
        return "🗜️", "ico-arc"
    return "📄", ""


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
        ikon, kelas_ikon = _ikon_berkas(entri)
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
            f"<div class='berkas-ikon {kelas_ikon}'>{ikon}</div>"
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
