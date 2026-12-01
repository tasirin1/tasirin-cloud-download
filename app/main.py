"""Tasirin Cloud Download — download manager web untuk Koyeb.

Tempel URL → server mengunduh (streaming) → file diunggah ke Google Drive
pemilik. UI Bahasa Indonesia yang tampilannya DISAMAKAN dengan remote web
Tasirin Download Manager (remote.src.html) baris demi baris (v0.9.0):
topbar lengket .topbar/.brand, bilah tab bawah .tabbar/.tab, strip
kategori .cat-strip PENYARING beneran di dalam #filtersSticky, daftar item
ul.list > li.item > .swipe-content (.item-top + .item-sub), formulir
tambah unduhan sebagai bottom sheet .sheet/.add-sheet yang dibuka tombol
melayang .fab, File Manager .fs-sticky/.fs-path/.fs-row/.fs-ico, dan
Galeri video .gal-grid/.gal-cell/.gal-thumb. Tema mengikuti mekanisme
acuan: atribut data-theme di <html> dari tombol Tema (Otomatis/Terang/
Gelap di localStorage), BUKAN prefers-color-scheme — rupa bawaan terang.
Pilihan folder tujuan juga disimpan di localStorage agar terkunci
sesudah refresh. Mobile-first, tanpa framework CSS/JS eksternal (JS
sebaris kecil untuk sheet, menu tema, dan persistensi pilihan).
"""

import asyncio
import hmac
import html
import json
import os
import re
import secrets
import time
from contextlib import asynccontextmanager

import httpx
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import quote

from fastapi import FastAPI, Form, Request
from fastapi.responses import (
    HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse,
    StreamingResponse,
)

from . import drive, dropbox, ekstrak, jobs, onedrive, penyimpanan

# Permukaan API penyedia aktif (Google/OneDrive) lewat proksi
# multi-drive — panggilan berkas umum lewat sini; yang khusus
# Google (OAuth hubungkan) tetap lewat modul drive langsung.
simpanan = penyimpanan.klien

APP_PASSWORD = os.environ.get("APP_PASSWORD", "")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")
# Versi aplikasi (dari User-Agent jobs) — penanda versi URL aset
# statis supaya cache browser gugur sendiri tiap rilis.
VERSI_APLIKASI = jobs.USER_AGENT.rsplit("/", 1)[-1]


# ---------- Sesi login (token acak per login, disimpan di server) ----------

_SESI_AKTIF: dict[str, float] = {}
UMUR_SESI = 30 * 24 * 3600  # detik


def _buat_token_sesi() -> str:
    """Buat token sesi ACAK untuk satu login (issue #4).

    Token lama adalah HMAC deterministik dari sandi — sama untuk
    semua login, tidak pernah berganti, dan bisa dipakai menguji
    tebakan sandi secara luring. Token kini acak, disimpan di memori
    server beserta waktu kedaluwarsanya; logout mencabutnya.
    Konsekuensi jujur: restart proses (deploy/restart Koyeb)
    mengakhiri semua sesi — pemilik login ulang, sama seperti
    daftar job yang memang hanya hidup di memori proses.
    """
    sekarang = time.time()
    for token in [t for t, exp in _SESI_AKTIF.items() if exp <= sekarang]:
        del _SESI_AKTIF[token]
    token = secrets.token_urlsafe(32)
    _SESI_AKTIF[token] = sekarang + UMUR_SESI
    return token


def _cabut_token_sesi(token: str) -> None:
    _SESI_AKTIF.pop(token, None)


# ---------- Pembatas percobaan login (issue #5) ----------

_PERCOBAAN_LOGIN: dict[str, dict] = {}
BATAS_GAGAL_LOGIN = 5     # kegagalan dalam jendela → IP dikunci
JENDELA_LOGIN = 10 * 60   # jendela hitung kegagalan (detik)
KUNCI_LOGIN = 15 * 60     # lama kunci (detik)


def _login_dikunci(ip: str) -> bool:
    entri = _PERCOBAAN_LOGIN.get(ip)
    return bool(entri and entri["kunci_sampai"] > time.time())


def _catat_login_gagal(ip: str) -> None:
    sekarang = time.time()
    entri = _PERCOBAAN_LOGIN.setdefault(
        ip, {"gagal": [], "kunci_sampai": 0.0}
    )
    entri["gagal"] = [
        t for t in entri["gagal"] if sekarang - t < JENDELA_LOGIN
    ]
    entri["gagal"].append(sekarang)
    if len(entri["gagal"]) >= BATAS_GAGAL_LOGIN:
        entri["kunci_sampai"] = sekarang + KUNCI_LOGIN
        entri["gagal"] = []


def _reset_login(ip: str) -> None:
    _PERCOBAAN_LOGIN.pop(ip, None)


# ---------- State OAuth sekali pakai (issue #8) ----------

_STATE_OAUTH: dict = {"nilai": "", "waktu": 0.0}
UMUR_STATE_OAUTH = 10 * 60  # detik


def sudah_login(request: Request) -> bool:
    if not APP_PASSWORD:
        return True  # gerbang sandi nonaktif
    kedaluwarsa = _SESI_AKTIF.get(request.cookies.get("sesi", ""))
    return kedaluwarsa is not None and kedaluwarsa > time.time()


# ---------- Tampilan (disamakan dengan remote.src.html Download Manager) ----------

GAYA_CSS = """
  /* Stylesheet v0.9.0: dibaca baris demi baris dari remote.src.html
     Tasirin Download Manager dan disamakan untuk semua komponen yang
     dipakai aplikasi ini — token (terang+gelap), topbar, chip, menu,
     tabbar, cat-strip penyaring, daftar item, sheet, File Manager,
     galeri, empty state, scrollbar, fokus, media query. Aturan khusus
     aplikasi (kartu status, halaman masuk, pemutar) ditandai jelas. */
  :root{
    color-scheme:light;
    --bg:#F2F4F8; --bg-soft:#E8EEF6; --card:#ffffff; --ink:#1B1F27;
    --muted:#5d6a86; --primary:#1565C0; --primary-2:#0D47A1;
    --primary-soft:#E3F0FB; --grad:#1565C0;
    --grad-shadow:rgba(21,101,192,.28);
    --accent:#F57C00; --accent-soft:#fde8d3;
    --focus:#E65100; --focus-ring:#E65100;
    --green-line:rgba(11,122,67,.35); --primary-line:rgba(21,101,192,.35);
    --amber-line:rgba(154,95,0,.35); --red-line:rgba(196,40,31,.4);
    --green:#0b7a43; --green-bg:#e6f6ee;
    --red:#c4281f; --red-bg:#fdeceb;
    --amber:#9a5f00; --amber-bg:#fdf3e0;
    --blue-bg:#E3F0FB; --line:#E5E9F0; --field-line:#7588A6;
    --radius:16px; --radius-sm:10px;
    --shadow-sm:0 1px 2px rgba(23,32,58,.06), 0 2px 12px rgba(23,32,58,.05);
    --shadow:0 1px 2px rgba(23,32,58,.04), 0 10px 28px rgba(23,32,58,.07);
    --shadow-lg:0 8px 28px rgba(23,32,58,.20);
    --shadow-up:0 -12px 32px rgba(23,32,58,.18);
    --topbar-bg:#fbfcfe; --tabbar-bg:#fbfcfe;
    --track:#e9edf5; --hover-soft:#e3e8f4;
  }
  :root[data-theme="dark"]{
    color-scheme:dark;
    --bg:#0A0F24; --bg-soft:#0D1738; --card:#141E3D; --ink:#EAF0FF;
    --muted:#93A5CC; --primary:#42A5F5; --primary-2:#90CAF9;
    --primary-soft:#16265C; --grad:#1E88E5;
    --grad-shadow:rgba(30,136,229,.35);
    --accent:#ff922b; --accent-soft:#3a2410;
    --focus:#ff922b; --focus-ring:#3a2410;
    --green-line:rgba(102,187,106,.45); --primary-line:rgba(66,165,245,.4);
    --amber-line:rgba(255,202,40,.45); --red-line:rgba(229,115,115,.45);
    --green:#66BB6A; --green-bg:#0B2E22;
    --red:#E57373; --red-bg:#33181C;
    --amber:#FFCA28; --amber-bg:#33270E;
    --blue-bg:#16265C; --line:#2A3757; --field-line:#64769F;
    --shadow-sm:0 1px 2px rgba(0,0,0,.25);
    --shadow:0 1px 2px rgba(0,0,0,.3), 0 10px 28px rgba(0,0,0,.45);
    --shadow-lg:0 8px 28px rgba(0,0,0,.5);
    --shadow-up:0 -12px 32px rgba(0,0,0,.5);
    --topbar-bg:#0D1738; --tabbar-bg:#0D1738;
    --track:#1E2A4A; --hover-soft:#1B2748;
  }
  :root[data-theme="dark"] body{
    background:linear-gradient(180deg, var(--primary-soft),
      var(--bg-soft) 45%, var(--bg)); background-attachment:fixed; }
  *{ box-sizing:border-box; }
  html{ -webkit-text-size-adjust:100%;
    scrollbar-color:var(--line) transparent; scrollbar-width:thin; }
  body{ font-family:-apple-system, BlinkMacSystemFont, "Segoe UI",
    Roboto, "Helvetica Neue", Arial, sans-serif; background:var(--bg);
    margin:0; padding:0 0 calc(60px + env(safe-area-inset-bottom, 0px));
    color:var(--ink); font-size:14px; line-height:1.45;
    -webkit-font-smoothing:antialiased; }
  .topbar{ position:sticky; top:0; z-index:40; background:var(--topbar-bg);
    border-bottom:1px solid var(--line); box-shadow:var(--shadow-sm);
    padding-top:env(safe-area-inset-top, 0px); }
  /* Sengaja beda dari acuan (flex-wrap:wrap): baris topbar TIDAK
     membungkus supaya tombol titik-tiga tidak jatuh ke baris kedua
     di kiri pada layar sempit (keluhan pengguna, diperbaiki v0.8.1);
     merek menyusut dengan elipsis sebagai gantinya. */
  .topbar-in{ max-width:880px; margin:0 auto; padding:12px 16px;
    display:flex; align-items:center; gap:8px; flex-wrap:nowrap;
    padding-left:max(16px, env(safe-area-inset-left, 0px));
    padding-right:max(16px, env(safe-area-inset-right, 0px)); }
  .brand{ display:flex; align-items:center; gap:10px; margin-right:auto;
    min-width:0; cursor:pointer; text-decoration:none; color:inherit; }
  .brand-mark{ width:34px; height:34px; flex:0 0 auto;
    border-radius:var(--radius-sm); background:var(--grad); color:#fff;
    display:inline-flex; align-items:center; justify-content:center;
    box-shadow:0 3px 10px var(--grad-shadow); }
  .brand-mark svg{ width:18px; height:18px; display:block; }
  .brand-word{ font-weight:800; font-size:16px; line-height:1.25;
    color:var(--ink); white-space:nowrap; overflow:hidden;
    text-overflow:ellipsis; }
  .brand-word small{ display:block; font-weight:500; font-size:11px;
    opacity:.62; letter-spacing:.3px; }
  .pill{ display:inline-flex; align-items:center; gap:6px; min-height:40px;
    padding:10px 14px; border-radius:999px; border:1px solid var(--line);
    background:var(--card); color:var(--ink); font-size:13px;
    font-weight:600; cursor:pointer; transition:all .15s ease;
    text-decoration:none; }
  .pill:hover{ border-color:var(--primary); color:var(--primary);
    background:var(--primary-soft); }
  .pill.primary{ background:var(--grad); border-color:transparent;
    color:#fff; box-shadow:0 4px 12px var(--grad-shadow); }
  :root[data-theme="dark"] .pill.primary{ background:#1565C0; }
  .pill.primary:hover{ filter:brightness(1.08); color:#fff; }
  .srv-chip{ display:inline-flex; align-items:center; gap:7px;
    min-height:32px; padding:5px 12px; border-radius:999px;
    border:1px solid var(--line); background:var(--card);
    font-size:12px; font-weight:700; color:var(--muted);
    white-space:nowrap; flex:0 0 auto; }
  .srv-chip i{ width:8px; height:8px; border-radius:50%;
    background:var(--green); box-shadow:0 0 0 3px var(--green-bg);
    flex:0 0 auto; }
  .ro-chip{ display:inline-flex; align-items:center; gap:6px;
    min-height:32px; padding:5px 12px; border-radius:999px;
    border:1px solid var(--red-line); background:var(--red-bg);
    color:var(--red); font-size:12px; font-weight:700;
    white-space:nowrap; flex:0 0 auto; }
  .ro-chip i.ro-dot{ width:8px; height:8px; border-radius:50%;
    background:var(--red); box-shadow:0 0 0 3px var(--red-bg);
    flex:0 0 auto; }
  .more-wrap{ position:relative; flex:0 0 auto; }
  .more-btn{ display:inline-flex; align-items:center;
    justify-content:center; width:40px; height:40px; padding:0;
    border-radius:50%; border:1px solid var(--line);
    background:var(--card); color:var(--muted); font-size:20px;
    line-height:1; cursor:pointer; transition:color .15s ease,
    border-color .15s ease, background .15s ease; }
  .menu-row{ display:flex; justify-content:flex-end; margin:2px 0 10px; }
  .menu-row .more-btn{ width:44px; height:44px; }
  .more-btn:hover, .more-btn[aria-expanded="true"]{ color:var(--primary);
    border-color:var(--primary); background:var(--primary-soft); }
  .more-menu{ position:absolute; top:calc(100% + 8px); right:0;
    z-index:60; min-width:200px; max-height:calc(100vh - 80px);
    overflow-y:auto; background:var(--card); border:1px solid var(--line);
    border-radius:14px; padding:6px; box-shadow:var(--shadow); }
  .more-menu.hidden{ display:none; }
  .more-menu .menu-saring{ padding:6px 4px 2px; margin-top:4px;
    border-top:1px solid var(--line); }
  .more-menu .menu-saring label{ display:block; font-size:11px;
    font-weight:700; color:var(--muted); padding:2px 8px 4px; }
  .more-menu select{ width:100%; min-height:40px; padding:8px 10px;
    border:1px solid var(--line); border-radius:var(--radius-sm);
    background:var(--bg-soft); color:var(--ink); font-size:13px;
    box-sizing:border-box; margin-bottom:6px; }
  .more-menu button, .more-menu a{ display:flex; align-items:center; gap:8px;
    width:100%; min-height:40px; padding:8px 12px; border:0;
    border-radius:var(--radius-sm); background:transparent;
    color:var(--ink); font-size:13px; font-weight:600; text-align:left;
    cursor:pointer; text-decoration:none; box-sizing:border-box; }
  .more-menu button:hover, .more-menu a:hover{ background:var(--bg-soft); color:var(--primary); }
  .more-menu button .btn-ico{ flex:0 0 auto; }
  .more-menu button.on{ color:var(--primary); }
  .menu-backdrop{ position:fixed; inset:0; z-index:59;
    background:rgba(8,12,22,.5); backdrop-filter:blur(4px);
    -webkit-backdrop-filter:blur(4px); opacity:0;
    transition:opacity .2s ease; pointer-events:none; }
  .menu-backdrop.show{ opacity:1; pointer-events:auto; }
  .wrap{ max-width:880px; margin:10px auto 0;
    padding:0 12px calc(76px + env(safe-area-inset-bottom, 0px)); }
  .wrap.gal-wrap{ max-width:1200px; }
  #filtersSticky{ position:sticky; z-index:30; background:var(--bg);
    padding:8px 0 10px; margin:0 0 4px; }
  :root[data-theme="dark"] #filtersSticky{ background:transparent; }
  #filtersSticky .cat-strip{ margin-bottom:0; }
  .cat-strip{ display:flex; align-items:stretch; gap:2px;
    background:var(--card); border:1px solid var(--line);
    border-radius:12px; padding:4px 5px; margin-bottom:12px;
    box-shadow:var(--shadow); }
  :root[data-theme="dark"] .cat-strip{
    background:linear-gradient(180deg, rgba(255,255,255,.07),
      rgba(255,255,255,.03)); border-color:rgba(255,255,255,.09);
    box-shadow:none; }
  /* Sel strip adalah tautan (render server): ketuk = saring lewat
     ?status=, ketuk sel aktif sekali lagi = kembali ke semua. */
  .cat-cell{ flex:1; display:flex; align-items:center; gap:7px;
    padding:3px 6px; border:0; border-radius:9px; background:transparent;
    color:var(--ink); cursor:pointer; text-align:left;
    transition:all .15s ease; min-width:0; text-decoration:none; }
  .cat-cell.on{ background:var(--bg-soft);
    box-shadow:inset 0 0 0 1px var(--line); }
  :root[data-theme="dark"] .cat-cell.on{ background:rgba(255,255,255,.08);
    box-shadow:inset 0 0 0 1px rgba(255,255,255,.12); }
  .cat-div{ width:1px; background:var(--line); margin:3px 0;
    flex:0 0 auto; }
  :root[data-theme="dark"] .cat-div{ background:rgba(255,255,255,.09); }
  .cat-tile{ width:22px; height:22px; border-radius:7px; flex:0 0 auto;
    display:inline-flex; align-items:center; justify-content:center;
    color:#fff; }
  .cat-tile svg{ width:12px; height:12px; display:block; }
  .cat-tile.t-active{ background:#1565C0; }
  .cat-tile.t-done{ background:#2E7D32; }
  .cat-tile.t-attention{ background:#C62828; }
  .cat-txt{ display:flex; flex-direction:column; min-width:0; }
  .cat-num{ font-size:15px; font-weight:800; line-height:1.05; }
  .cat-lbl{ font-size:10px; font-weight:600; color:var(--muted);
    line-height:1.15; }
  .cat-cell.on .cat-lbl{ color:var(--ink); }
  form{ display:flex; flex-direction:column; gap:10px; }
  input, select{ font-size:15px; padding:12px 12px;
    border-radius:var(--radius-sm); border:1px solid var(--field-line);
    background:var(--bg); color:var(--ink); width:100%;
    transition:border-color .15s ease, box-shadow .15s ease; }
  input:focus, select:focus{ outline:none; border-color:var(--focus);
    box-shadow:0 0 0 3px var(--focus-ring); }
  input::placeholder, textarea::placeholder{ color:var(--muted);
    opacity:1; }
  .form-row{ display:flex; gap:10px; }
  .form-row button{ flex:1; padding:12px; border-radius:var(--radius-sm);
    border:0; font-size:15px; font-weight:700; cursor:pointer;
    transition:all .15s ease; }
  .btn-main{ background:var(--primary); color:#fff;
    box-shadow:0 2px 6px var(--grad-shadow); }
  .btn-main:hover{ background:var(--primary-2); }
  :root[data-theme="dark"] .btn-main,
  :root[data-theme="dark"] .btn-main:hover{ color:#212121; }
  .btn-ghost{ background:var(--bg-soft); color:var(--ink);
    border:1px solid var(--line) !important; }
  .btn-ghost:hover{ background:var(--hover-soft); }
  .badge{ display:inline-block; padding:2px 10px; border-radius:999px;
    font-size:11px; font-weight:700; }
  .b-done{ background:var(--green-bg); color:var(--green);
    border:1px solid var(--green-line); }
  .b-active{ background:var(--blue-bg); color:var(--primary);
    border:1px solid var(--primary-line); }
  .b-paused{ background:var(--amber-bg); color:var(--amber);
    border:1px solid var(--amber-line); }
  .b-fail{ background:var(--red-bg); color:var(--red);
    border:1px solid var(--red-line); }
  .b-jenis{ background:#e8eefc; color:#0D47A1;
    border:1px solid #c3d4f5; }
  ul.list{ list-style:none; margin:0; padding:0; display:flex;
    flex-direction:column; gap:5px; }
  li.item{ position:relative; overflow:hidden;
    border-radius:var(--radius); touch-action:pan-y;
    content-visibility:auto; contain-intrinsic-size:auto 78px; }
  li.item.st-active .swipe-content{ border-left-color:var(--primary); }
  li.item.st-done .swipe-content{ border-left-color:var(--green); }
  li.item.st-fail .swipe-content{ border-left-color:var(--red); }
  li.item.st-paused .swipe-content{ border-left-color:var(--amber); }
  li.item .swipe-content{ position:relative; z-index:1;
    background:var(--card); border:1px solid var(--line);
    border-left:3px solid transparent; border-radius:var(--radius);
    padding:7px 10px; transition:transform .28s cubic-bezier(.2,.7,.3,1); }
  .item-top{ display:flex; align-items:flex-start; gap:8px; }
  .icon{ flex:0 0 36px; height:36px; border-radius:var(--radius-sm);
    display:flex; align-items:center; justify-content:center;
    font-size:24px; background:transparent; }
  .icon svg{ width:30px; height:30px; }
  .item-body{ flex:1; min-width:0; }
  .name{ font-weight:700; font-size:14px; display:flex;
    align-items:flex-start; }
  .name-txt{ display:-webkit-box; -webkit-line-clamp:2;
    -webkit-box-orient:vertical; overflow:hidden; word-break:break-all;
    min-width:0; }
  .name .f-type{ flex:0 0 auto; }
  .f-type{ display:inline-block; margin-left:8px; padding:2px 7px;
    border-radius:6px; font-size:10px; font-weight:800;
    letter-spacing:.4px; vertical-align:2px; background:var(--bg-soft);
    color:var(--muted); border:1px solid var(--line); line-height:1.5; }
  .f-type.t-video{ background:#e8eefc; color:#0D47A1;
    border-color:#b9cff5; }
  .f-type.t-audio{ background:#e1f5fe; color:#026DA5;
    border-color:#a5d8f5; }
  .f-type.t-img{ background:#e0f7fa; color:#00707C;
    border-color:#a7d8de; }
  .f-type.t-apk{ background:#e3f0fb; color:#1565C0;
    border-color:#a9c6f5; }
  .f-type.t-pdf{ background:#fdecea; color:#C62828;
    border-color:#f2b5b2; }
  .f-type.t-arc{ background:#eceff1; color:#546E7A;
    border-color:#c3ced6; }
  .f-type.t-doc{ background:#eaf1ff; color:#1565C0;
    border-color:#b3c7ff; }
  :root[data-theme="dark"] .f-type{ background:rgba(120,130,160,.16);
    color:var(--muted); border-color:var(--line); }
  :root[data-theme="dark"] .f-type.t-video{
    background:rgba(21,101,192,.25); color:#90CAF9;
    border-color:rgba(21,101,192,.5); }
  :root[data-theme="dark"] .f-type.t-audio{
    background:rgba(2,119,189,.22); color:#4FC3F7;
    border-color:rgba(2,119,189,.45); }
  :root[data-theme="dark"] .f-type.t-img{
    background:rgba(0,131,143,.22); color:#4DD0E1;
    border-color:rgba(0,131,143,.45); }
  :root[data-theme="dark"] .f-type.t-apk{
    background:rgba(30,136,229,.22); color:#64B5F6;
    border-color:rgba(30,136,229,.45); }
  :root[data-theme="dark"] .f-type.t-pdf{
    background:rgba(217,48,37,.2); color:#ff9d97;
    border-color:rgba(217,48,37,.45); }
  :root[data-theme="dark"] .f-type.t-arc{
    background:rgba(84,110,122,.25); color:#B0BEC5;
    border-color:rgba(84,110,122,.5); }
  :root[data-theme="dark"] .f-type.t-doc{
    background:rgba(21,101,192,.25); color:#90CAF9;
    border-color:rgba(21,101,192,.5); }
  .meta{ display:flex; flex-wrap:wrap; align-items:center; gap:6px;
    font-size:12px; color:var(--muted); margin-top:1px;
    font-variant-numeric:tabular-nums; }
  .err{ color:var(--red); margin-top:2px; font-size:12px;
    word-break:break-word; }
  .err-text{ font-weight:600; }
  .bar-wrap{ display:flex; align-items:center; gap:6px; margin-top:2px; }
  .bar{ height:3px; flex:1; background:var(--track); position:relative;
    border-radius:999px; overflow:hidden; }
  .bar-pct{ flex:0 0 auto; min-width:38px; text-align:right;
    font-size:12px; font-weight:700; color:var(--primary);
    font-variant-numeric:tabular-nums; }
  .fill{ height:100%;
    background:linear-gradient(90deg, #64B5F6, var(--primary));
    width:0; border-radius:999px;
    transition:width .6s cubic-bezier(.4,0,.2,1); position:relative;
    overflow:hidden; }
  .fill.done{ background:var(--green); }
  .bar.downloading .fill{
    background:linear-gradient(90deg, #42A5F5, var(--primary), #0D47A1); }
  :root[data-theme="dark"] .bar.downloading .fill{
    background:linear-gradient(90deg, #42A5F5, var(--primary-2)); }
  .item-sub{ padding-left:46px; }
  .item-menu-btn, .fs-more-btn{ display:inline-flex; align-items:center;
    justify-content:center; flex:0 0 auto; width:44px; height:44px;
    padding:0; border-radius:50%; border:1px solid var(--line);
    background:var(--card); color:var(--muted); font-size:16px;
    line-height:1; cursor:pointer; align-self:center;
    transition:color .15s ease, border-color .15s ease,
    background .15s ease; }
  .item-menu-btn:hover, .fs-more-btn:hover{ color:var(--primary);
    border-color:var(--primary); background:var(--primary-soft); }
  .fs-row .fs-more-btn{ width:44px; height:44px; }
  .list.compact .swipe-content{ padding:6px 10px; }
  .list.compact .item-top{ gap:7px; }
  .list.compact .icon{ flex-basis:32px; width:32px; height:32px;
    border-radius:8px; }
  .list.compact .icon svg{ width:22px; height:22px; }
  .list.compact .name{ font-size:13px; }
  .list.compact .meta{ font-size:12px; margin-top:1px; }
  .list.compact .bar{ height:2px; }
  .list.compact .bar-pct{ font-size:11px; min-width:32px; }
  .list.compact .item-sub{ padding-left:39px; }
  .list.compact .err{ font-size:12px; margin-top:2px; }
  #fsList.compact .fs-row{ padding:7px 10px; }
  #fsList.compact .fs-ico{ flex-basis:30px; width:30px; height:30px;
    border-radius:9px; }
  #fsList.compact .fs-ico svg{ width:15px; height:15px; }
  #fsList.compact .fs-name{ font-size:12px; }
  #fsList.compact .fs-meta{ font-size:11px; margin-top:1px; }
  .fs-stream-btn{ display:inline-flex; align-items:center;
    justify-content:center; flex:0 0 auto; width:44px; height:44px;
    padding:0; border-radius:50%; border:1px solid var(--line);
    background:var(--card); color:var(--muted); font-size:15px;
    line-height:1; cursor:pointer; align-self:center;
    text-decoration:none;
    transition:color .15s ease, border-color .15s ease,
    background .15s ease; }
  .fs-stream-btn:hover{ color:var(--primary);
    border-color:var(--primary); background:var(--primary-soft); }
  .gal-toolbar{ display:flex; flex-wrap:wrap; align-items:center;
    gap:10px; margin-bottom:8px; transition:gap .2s ease; }
  .gal-toolbar h2{ margin:0; font-size:17px; font-weight:800;
    letter-spacing:-.2px; }
  .page-head{ display:flex; align-items:center;
    justify-content:space-between; gap:10px; padding:2px 0 10px;
    transition:padding .2s ease; }
  .page-head h2{ margin:0; font-size:18px; font-weight:800;
    letter-spacing:-.3px; }
  .page-sub{ display:block; font-size:12px; font-weight:500;
    color:var(--muted); margin-top:1px; }
  .gal-toolbar .count{ font-size:12px; color:var(--muted);
    margin-left:8px; }
  :focus-visible{ outline:3px solid var(--focus); outline-offset:2px; }
  .item:focus-visible, .fs-row:focus-visible,
  .fs-root:focus-visible, .gal-cell:focus-visible{
    outline:3px solid var(--focus); outline-offset:2px; }
  .item:focus-visible, .fs-row:focus-visible, .gal-cell:focus-visible{
    border-radius:var(--radius); }
  .fs-root:focus-visible{ border-radius:12px; }
  .tabbar{ position:fixed; left:0; right:0; bottom:0; z-index:50;
    display:flex; gap:4px;
    padding:5px 10px calc(6px + env(safe-area-inset-bottom, 0px));
    background:var(--tabbar-bg); border-top:1px solid var(--line);
    box-shadow:0 -1px 8px rgba(23,32,58,.05);
    transition:transform .25s ease, visibility 0s; }
  .tab{ flex:1; display:flex; flex-direction:column; align-items:center;
    justify-content:center; gap:2px; min-height:40px; padding:4px 4px 3px;
    border:0; border-radius:14px; background:transparent;
    color:var(--muted); font-size:11px; font-weight:600; line-height:1.2;
    cursor:pointer; text-decoration:none;
    transition:color .15s ease, background .15s ease; }
  .tab .tab-ico{ font-size:15px; line-height:1; width:26px; height:26px;
    display:inline-flex; align-items:center; justify-content:center;
    border-radius:50%; transition:background .15s ease, color .15s ease;
    margin-bottom:1px; }
  .tab-lbl{ display:inline-flex; align-items:center; gap:4px; }
  .tab:hover{ color:var(--primary); }
  .tab.on{ color:var(--primary); background:var(--primary-soft);
    transform:translateY(-1px); box-shadow:var(--shadow-sm); }
  .tab.on .tab-ico{ background:var(--primary); color:#fff;
    box-shadow:0 3px 8px var(--grad-shadow); }
  :root[data-theme="dark"] .tab.on .tab-ico{ color:#212121; }
  .gal-cell{ display:flex; flex-direction:column; background:var(--card);
    border:1px solid var(--line); border-radius:var(--radius);
    overflow:hidden; cursor:pointer; text-decoration:none; color:inherit;
    transition:transform .18s ease, box-shadow .18s ease, opacity .18s ease;
    content-visibility:auto; contain:layout style paint;
    contain-intrinsic-size:auto 230px; }
  @media (hover:hover) and (pointer:fine){
    .gal-cell:hover{ box-shadow:var(--shadow-sm); }
    .gal-cell:hover .gal-play span{ transform:scale(1.08); }
  }
  .gal-thumb{ position:relative; padding-top:56.25%;
    background:var(--bg-soft); overflow:hidden; }
  .gal-thumb::after{ content:""; position:absolute; left:0; right:0;
    bottom:0; height:46px;
    background:linear-gradient(180deg, transparent, rgba(0,0,0,.5));
    pointer-events:none; z-index:2; }
  .gal-thumb .ext{ position:absolute; left:8px; top:8px;
    padding:3px 8px; border-radius:7px; background:rgba(10,14,26,.82);
    color:#fff; font-size:10px; font-weight:700; text-transform:uppercase;
    letter-spacing:.5px; border:1px solid rgba(255,255,255,.14); }
  .gal-thumb .gal-play{ position:absolute; inset:0; z-index:1;
    display:flex; align-items:center; justify-content:center;
    background:rgba(0,0,0,.14); }
  .gal-thumb .gal-play span{ width:46px; height:46px; border-radius:50%;
    background:rgba(255,255,255,.92); box-shadow:var(--shadow-lg);
    display:flex; align-items:center; justify-content:center;
    transition:transform .18s ease, background .18s ease; }
  .gal-thumb .gal-play span::before{ content:""; width:0; height:0;
    margin-left:3px; border-top:8px solid transparent;
    border-bottom:8px solid transparent;
    border-left:12px solid var(--primary); }
  .gal-info{ padding:12px 12px 12px; }
  .gal-info .n{ font-size:13px; font-weight:600; color:var(--ink);
    line-height:1.35; min-height:2.7em; display:-webkit-box;
    -webkit-line-clamp:2; -webkit-box-orient:vertical; overflow:hidden;
    overflow-wrap:anywhere; }
  .gal-meta-row{ display:flex; align-items:center;
    justify-content:space-between; gap:6px; margin-top:5px; }
  .gal-size{ font-size:11px; color:var(--muted); white-space:nowrap;
    overflow:hidden; text-overflow:ellipsis; }
  .fs-sticky{ position:sticky; top:0; z-index:25; background:var(--bg);
    padding:6px 0 8px; margin:-6px 0 2px; }
  :root[data-theme="dark"] .fs-sticky{ background:transparent; }
  .fs-path{ display:flex; flex-wrap:nowrap; align-items:center; gap:4px;
    font-size:12px; color:var(--muted); background:var(--card);
    border:1px solid var(--line); border-radius:var(--radius-sm);
    padding:4px 8px; margin-bottom:6px; overflow-x:auto;
    scrollbar-width:none; }
  .fs-pathrow{ display:flex; align-items:center; gap:8px;
    margin-bottom:6px; }
  .fs-pathrow .fs-path{ flex:1; min-width:0; margin-bottom:0; }
  .fs-path::-webkit-scrollbar{ display:none; }
  .fs-crumb{ display:inline-flex; align-items:center; min-height:28px;
    padding:4px 8px; border-radius:999px; background:var(--bg-soft);
    border:1px solid var(--line); font-weight:600; font-size:12px;
    font-family:inherit; color:var(--muted); cursor:pointer;
    white-space:nowrap; text-decoration:none; }
  .fs-crumb:hover{ color:var(--primary); border-color:var(--primary); }
  .fs-crumb.on{ background:var(--primary-soft); color:var(--primary);
    cursor:default; }
  .fs-crumb-sep{ color:var(--muted); opacity:.55; padding:0 1px;
    font-size:10px; }
  .fs-crumb, .fs-crumb-sep{ flex:0 0 auto; }
  .fs-list{ display:flex; flex-direction:column; gap:6px; }
  .fs-row{ display:flex; flex-wrap:nowrap; align-items:center; gap:10px;
    background:var(--card); border:1px solid var(--line);
    border-radius:var(--radius); padding:8px 11px;
    transition:border-color .15s ease, box-shadow .15s ease; }
  .fs-row:hover{ box-shadow:var(--shadow-sm); }
  .fs-row.fs-dir{ cursor:pointer; }
  .fs-row.fs-dir:hover{ border-color:var(--primary); }
  .fs-row .fs-main{ flex:1 1 0; min-width:0; overflow:hidden; }
  .fs-row .fs-name{ font-weight:700; font-size:13px; line-height:1.35;
    display:-webkit-box; -webkit-line-clamp:2;
    -webkit-box-orient:vertical; overflow:hidden;
    overflow-wrap:anywhere; }
  .fs-row .fs-meta{ font-size:12px; color:var(--muted); margin-top:1px;
    white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  /* Bilah batch multi-seleksi (pola .fs-batch acuan, v0.12.0): labuh
     tepat di atas tabbar; .batch-hide meluncurkannya keluar layar. */
  .fs-batch{ display:flex; align-items:center; gap:8px; flex-wrap:wrap;
    justify-content:flex-end; position:fixed; left:0; right:0; z-index:51;
    bottom:calc(60px + env(safe-area-inset-bottom, 0px));
    padding:10px 14px; background:var(--topbar-bg);
    border-top:1px solid var(--line); border-radius:18px 18px 0 0;
    box-shadow:var(--shadow-up); transition:transform .25s ease; }
  .fs-batch.batch-hide{ transform:translateY(calc(100% + 68px));
    visibility:hidden; pointer-events:none;
    transition:transform .25s ease, visibility 0s .25s; }
  .fs-batch .fs-batch-count-box{ display:flex; align-items:center;
    gap:8px; margin-right:auto; min-width:0; }
  .fs-batch #fsBatchCount{ padding:4px 12px; border-radius:999px;
    background:var(--primary-soft); color:var(--primary);
    font-size:13px; font-weight:700; white-space:nowrap; }
  .fs-batch #fsBatchSize{ font-size:12px; font-weight:600;
    color:var(--muted); white-space:nowrap; }
  .fs-batch button{ min-height:40px; padding:10px 12px; font-size:13px;
    font-weight:600; border-radius:999px; border:1px solid var(--line);
    background:var(--card); color:var(--ink); cursor:pointer;
    transition:all .15s ease; white-space:nowrap; }
  .fs-batch button:hover{ border-color:var(--primary);
    color:var(--primary); background:var(--primary-soft); }
  .fs-batch button.danger{ color:var(--red); border-color:var(--red-line); }
  .fs-batch button.danger:hover{ background:var(--red-bg); color:var(--red); }
  .fs-batch .fs-batch-close{ width:40px; height:40px; padding:0;
    border-radius:50%; display:inline-flex; align-items:center;
    justify-content:center; font-size:14px; }
  .fs-batch .btn-ico{ width:15px; height:15px; margin-right:4px; }
  /* Kotak centang multi-seleksi per baris (pola .fs-check acuan):
     hanya tampil saat daftar dalam mode batch (.batch-on). */
  .fs-check{ flex:0 0 22px; height:22px; border-radius:50%;
    border:2px solid var(--muted); display:none; align-items:center;
    justify-content:center; font-size:13px; color:#fff; line-height:1;
    background:transparent; padding:0; cursor:pointer; }
  .fs-list.batch-on .fs-check{ display:flex; }
  .fs-check.on{ background:var(--primary); border-color:var(--primary); }
  .fs-check.on::before{ content:'✓'; }
  :root[data-theme="dark"] .fs-check.on{ color:#212121; }
  .fs-list.batch-on .fs-more-btn, .fs-list.batch-on .fs-stream-btn{
    display:none; }
  .fs-ico{ flex:0 0 38px; height:38px; border-radius:var(--radius-sm);
    display:inline-flex; align-items:center; justify-content:center;
    font-size:18px; background:var(--bg-soft);
    border:1px solid var(--line); }
  .fs-ico svg{ width:19px; height:19px; display:block; }
  .fs-ico.fs-ico-apk svg{ width:26px; height:26px; }
  .fs-ico.fs-ico-dir{ background:var(--blue-bg); color:var(--primary);
    border-color:transparent; }
  .fs-ico.fs-ico-apk{ background:transparent; border-color:transparent; }
  .fs-ico.fs-ico-arc{ background:#eceff1; color:#546E7A;
    border-color:transparent; }
  .fs-ico.fs-ico-pdf{ background:#fdeceb; color:#C62828;
    border-color:transparent; }
  .fs-ico.fs-ico-off{ background:#eef1f8; color:#64718c;
    border-color:transparent; }
  .fs-ico.fs-ico-img{ background:#e0f7fa; color:#00838F;
    border-color:transparent; }
  .fs-ico.fs-ico-aud{ background:#e1f5fe; color:#0277BD;
    border-color:transparent; }
  .fs-ico.fs-ico-vid{ background:#e8eefc; color:#1565C0;
    border-color:transparent; }
  .fs-ico.fs-ico-txt{ background:#eef1f8; color:#64718c;
    border-color:transparent; }
  :root[data-theme="dark"] .fs-ico.fs-ico-apk{ background:transparent; }
  :root[data-theme="dark"] .fs-ico.fs-ico-arc{
    background:rgba(84,110,122,.25); color:#B0BEC5; }
  :root[data-theme="dark"] .fs-ico.fs-ico-pdf{
    background:rgba(217,48,37,.2); color:#ff9d97; }
  :root[data-theme="dark"] .fs-ico.fs-ico-off{
    background:rgba(100,113,140,.22); color:#b6c2d9; }
  :root[data-theme="dark"] .fs-ico.fs-ico-img{
    background:rgba(0,131,143,.22); color:#4DD0E1; }
  :root[data-theme="dark"] .fs-ico.fs-ico-aud{
    background:rgba(2,119,189,.22); color:#4FC3F7; }
  :root[data-theme="dark"] .fs-ico.fs-ico-vid{
    background:rgba(21,101,192,.25); color:#90CAF9; }
  :root[data-theme="dark"] .fs-ico.fs-ico-txt{
    background:rgba(100,113,140,.22); color:#b6c2d9; }
  .hidden{ display:none !important; }
  body:has(.sheet:not(.hidden)){ overflow:hidden; }
  .sheet{ position:fixed; inset:0; z-index:85;
    background:rgba(8,12,22,.5); backdrop-filter:blur(4px);
    -webkit-backdrop-filter:blur(4px); display:flex;
    align-items:flex-end; justify-content:center; }
  .sheet-box{ width:100%; max-width:560px; background:var(--card);
    border:1px solid var(--line); border-radius:18px 18px 0 0;
    padding:12px 14px calc(14px + env(safe-area-inset-bottom, 0px));
    box-shadow:var(--shadow-up); max-height:88vh; max-height:88dvh;
    overflow-y:auto; }
  .sheet:not(.hidden){ animation:sheetFade .18s ease; }
  .sheet:not(.hidden) .sheet-box{
    animation:sheetUp .24s cubic-bezier(.2,.7,.3,1); }
  @keyframes sheetFade{ from{ opacity:0; } to{ opacity:1; } }
  @keyframes sheetUp{ from{ opacity:0; transform:translateY(18px); }
    to{ opacity:1; transform:none; } }
  .add-sheet{ gap:10px;
    padding:16px 16px calc(16px + env(safe-area-inset-bottom, 0px));
    max-height:84vh; overflow-y:auto; }
  .add-title-row{ display:flex; align-items:center; gap:10px;
    padding:0 0 12px; }
  .add-title-ico{ width:36px; height:36px;
    border-radius:var(--radius-sm); background:var(--primary-soft);
    color:var(--primary); display:flex; align-items:center;
    justify-content:center; flex:0 0 auto; }
  .add-title-ico svg{ width:20px; height:20px; }
  .add-sheet .sheet-title{ padding:0; margin:0; }
  .sheet-close{ width:40px; height:40px; margin-left:auto; padding:0;
    border-radius:50%; border:1px solid var(--line);
    background:var(--bg); color:var(--muted); font-size:15px;
    line-height:1; cursor:pointer; display:inline-flex;
    align-items:center; justify-content:center; flex:0 0 auto;
    transition:color .15s ease, border-color .15s ease,
    background .15s ease; }
  .sheet-close:hover{ color:var(--red); border-color:var(--red);
    background:var(--red-bg); }
  .add-sheet textarea#url{ min-height:64px; padding:12px 12px;
    border-radius:var(--radius-sm); border:1px solid var(--field-line);
    background:var(--bg); color:var(--ink); font-size:15px;
    resize:vertical; box-sizing:border-box; width:100%;
    font-family:inherit; box-shadow:inset 0 1px 3px rgba(10,15,30,.06);
    transition:border-color .15s ease; }
  .add-sheet textarea#url:focus{ outline:3px solid var(--focus);
    outline-offset:1px; border-color:var(--focus); }
  .add-sheet input[type="text"], .add-sheet input[type="url"],
  .add-sheet select, .add-sheet textarea{ width:100%; padding:10px;
    border-radius:var(--radius-sm); border:1px solid var(--field-line);
    background:var(--bg); color:var(--ink); font-size:14px;
    box-sizing:border-box; }
  .adv-toggle{ padding:10px 0; color:var(--muted); font-size:13px;
    cursor:pointer; user-select:none; background:none; border:0;
    font-family:inherit; text-align:left; }
  .adv-toggle:hover{ color:var(--ink); }
  .adv-section{ display:flex; flex-direction:column; gap:8px;
    margin-top:4px; }
  .adv-section.hidden{ display:none; }
  .sheet-title{ font-size:13px; font-weight:700; color:var(--muted);
    padding:6px 8px 10px; word-break:break-word; }
  .sheet-list{ display:flex; flex-direction:column; gap:6px; }
  .sheet-list button{ display:flex; align-items:center; gap:10px;
    width:100%; padding:12px 12px; border:0; border-radius:12px;
    background:transparent; color:var(--ink); font-size:15px;
    font-weight:600; text-align:left; cursor:pointer; }
  .sheet-list button:hover{ background:var(--bg-soft); }
  .sheet-list button.danger{ color:var(--red); }
  .sheet-list button .btn-ico{ color:var(--primary); width:20px;
    height:20px; display:inline-flex; align-items:center;
    justify-content:center; }
  .sheet-list button .btn-ico svg{ width:18px; height:18px;
    display:block; }
  .sheet-list button > span:last-child{ flex:1 1 auto; }
  .sheet-list button.danger .btn-ico{ color:var(--red); }
  .sheet-cancel{ width:100%; margin-top:8px; padding:12px; border:0;
    border-radius:12px; background:var(--bg-soft); color:var(--ink);
    font-size:14px; font-weight:700; cursor:pointer; }
  /* Sengaja beda dari acuan (display:none, tampil hanya <=600px):
     FAB selalu tampil supaya tombol tambah unduhan tetap terjangkau
     di layar lebar; di HP tampilannya sama persis dengan acuan. */
  .fab{ display:flex; position:fixed; right:18px;
    bottom:calc(66px + env(safe-area-inset-bottom, 0px)); z-index:55;
    width:44px; height:44px; border-radius:50%; border:0;
    background:var(--grad); color:#fff; font-size:24px; font-weight:600;
    box-shadow:0 4px 14px var(--grad-shadow); cursor:pointer;
    align-items:center; justify-content:center;
    transition:transform .15s ease, box-shadow .15s ease; }
  .fab:hover{ filter:brightness(1.08);
    box-shadow:0 6px 18px var(--grad-shadow); }
  .fab:active{ transform:scale(.92); }
  .fab svg{ width:24px; height:24px; display:block; }
  ::-webkit-scrollbar{ width:8px; height:8px; }
  ::-webkit-scrollbar-thumb{ background:var(--line); border-radius:8px; }
  ::-webkit-scrollbar-thumb:hover{ background:var(--muted); }
  ::-webkit-scrollbar-track{ background:transparent; }
  button:active:not(:disabled), .pill:active, .tab:active,
  .more-menu button:active, .sheet-list button:active{
    transform:scale(.97); }
  .gal-cell:active{ transform:translateY(-1px) scale(.97); }
  .fs-row:active{ transform:scale(.985); }
  .empty{ padding:36px 16px; text-align:center; color:var(--muted);
    display:flex; flex-direction:column; align-items:center; }
  .empty .ico{ position:relative; width:88px; height:88px; margin:0 auto;
    border-radius:28px; background:var(--primary-soft);
    border:1px solid var(--line); display:flex; align-items:center;
    justify-content:center; box-shadow:var(--shadow-lg); }
  :root[data-theme="dark"] .empty .ico{
    background:linear-gradient(135deg, var(--primary-soft),
      var(--hover-soft)); }
  .empty .ico::after{ content:""; position:absolute; inset:-9px;
    border-radius:34px; border:1.5px dashed var(--primary-line); }
  .empty .ico svg{ width:40px; height:40px; color:var(--primary); }
  .empty .t{ font-weight:800; color:var(--ink); font-size:17px;
    margin-top:20px; letter-spacing:-.2px; }
  .empty .s{ font-size:14px; margin-top:6px; max-width:320px;
    line-height:1.55; }
  .empty .cta{ margin-top:20px; }
  .empty .cta .pill{ min-width:168px; justify-content:center; }
  .gal-grid > .empty{ grid-column:1 / -1; }
  .btn-ico{ display:inline-block; width:18px; height:18px;
    flex:0 0 auto; vertical-align:-3px; }
  .btn-ico svg{ width:18px; height:18px; display:block; }
  .more-btn .btn-ico, .more-btn svg{ width:18px; height:18px; }
  .fs-more-btn .btn-ico{ width:18px; height:18px; }
  .fs-more-btn svg{ width:18px; height:18px; display:block; }
  .item-menu-btn svg{ width:18px; height:18px; }
  .item-menu-btn .btn-ico{ width:18px; height:18px; }
  .fs-stream-btn .btn-ico{ width:16px; height:16px; }
  .fs-stream-btn svg{ width:15px; height:15px; display:block; }
  .sheet-close svg{ width:15px; height:15px; }
  .tab .tab-ico svg{ width:19px; height:19px; }
  .more-menu button .btn-ico{ color:var(--muted); }
  .more-menu button:hover .btn-ico{ color:var(--primary); }
  .gal-grid{ display:grid;
    grid-template-columns:repeat(auto-fill, minmax(150px, 1fr));
    gap:10px 8px; grid-auto-flow:dense; }
  @media (min-width:1000px){
    .gal-grid{ grid-template-columns:repeat(5, 1fr); }
  }
  @media (min-width:1400px){
    .wrap, .topbar-in{ max-width:1200px; }
  }
  @media (min-width:1600px){
    .gal-grid{ grid-template-columns:repeat(6, 1fr); }
  }
  @media (min-width:601px){
    .sheet{ align-items:center; padding:22px; }
    .sheet-box{ max-width:400px; border-radius:18px; }
    .add-sheet{ max-width:520px; }
  }
  @media (max-width:600px){
    .wrap{ padding:0 12px; margin-top:10px; }
    .topbar-in{ padding:10px 12px; gap:6px;
      padding-left:max(12px, env(safe-area-inset-left, 0px));
      padding-right:max(12px, env(safe-area-inset-right, 0px)); }
    .brand small{ display:none; }
    .pill{ flex:0 0 auto; padding:10px 12px; font-size:12px; }
    .cat-cell{ padding:6px; gap:6px; }
    .cat-num{ font-size:16px; }
    input, select{ font-size:16px; padding:12px; }
    .gal-grid{ grid-template-columns:repeat(2, 1fr); gap:10px 8px; }
    .fs-row{ padding:8px 11px; }
    .fs-path{ font-size:12px; }
    .item{ padding:6px; }
    .item-sub{ padding-left:44px; }
    .more-menu{ min-width:auto; width:calc(100vw - 32px);
      max-width:280px; }
  }
  @media (prefers-reduced-motion: reduce){
    .fill{ transition:none; }
    .sheet:not(.hidden), .sheet:not(.hidden) .sheet-box{
      animation:none; }
    .tabbar, .fab, .gal-cell{ transition:none; }
  }
  /* ---- Aturan khusus aplikasi (tidak ada padanannya di acuan) ---- */
  a{ color:var(--primary); }
  h1{ font-size:20px; font-weight:800; letter-spacing:-.3px;
    margin:14px 0 8px; }
  h2{ font-size:17px; font-weight:800; letter-spacing:-.2px;
    margin:2px 0 10px; }
  label{ display:block; font-weight:600; margin:2px 0 0; }
  .kartu{ background:var(--card); border:1px solid var(--line);
    border-radius:var(--radius); padding:16px; margin:12px 0;
    box-shadow:var(--shadow); }
  .peringatan{ background:var(--amber-bg); border-color:var(--amber-line);
    box-shadow:var(--shadow-sm); }
  .bahaya{ background:var(--red-bg); border-color:var(--red-line);
    box-shadow:var(--shadow-sm); }
  .info{ background:var(--primary-soft);
    border-color:var(--primary-line); box-shadow:var(--shadow-sm); }
  .page-head .count{ font-size:13px; color:var(--ink);
    white-space:nowrap; }
  .fs-row .fs-name a{ color:inherit; text-decoration:none; }
  .fs-row .fs-name a:hover{ color:var(--primary); }
  .kecil{ font-size:12px; color:var(--muted); }
  code{ background:var(--bg-soft); padding:1px 5px; border-radius:6px;
    word-break:break-all; }
  .gagal{ color:var(--red); }
  .gal-date{ font-size:11px; color:var(--muted); white-space:nowrap; }
  .pemutar video{ width:100%; max-height:70vh; background:#000;
    border-radius:12px; display:block; margin-top:8px; }
  .masuk{ max-width:420px; margin:6vh auto 0; text-align:center; }
  .masuk .brand-mark{ width:52px; height:52px; border-radius:14px; }
  .masuk .brand-mark svg{ width:28px; height:28px; }
  .masuk h1{ margin:12px 0 2px; }
  .masuk .sub{ color:var(--muted); font-size:13px; margin-bottom:6px; }
  .masuk .kartu{ text-align:left; }
  .masuk form{ text-align:left; }
"""


_SVG_UNDUH = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M12 4v9.2'/><path d='M7.5 9.8 12 14.3l4.5-4.5'/>"
    "<path d='M5 19h14'/></svg>"
)

_SVG_TAB_UNDUH = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M12 3v12'/><polyline points='6 9 12 15 18 9'/>"
    "<path d='M4 21h16'/></svg>"
)

_SVG_TAB_FOLDER = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1 "
    "-2 2H5a2 2 0 0 1-2-2z'/></svg>"
)

_SVG_TAB_GALERI = (
    # Ikon tab Gallery acuan (remote.src.html #tabGallery), apa adanya.
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<rect x='3' y='4' width='18' height='16' rx='3'/>"
    "<circle cx='9' cy='10' r='2'/>"
    "<path d='M3 17l5-5 3 3 4-4 6 6'/></svg>"
)

_SVG_TAMBAH = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' aria-hidden='true'>"
    "<path d='M12 5v14M5 12h14'/></svg>"
)

_SVG_TUTUP = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<line x1='5' y1='5' x2='19' y2='19'/>"
    "<line x1='19' y1='5' x2='5' y2='19'/></svg>"
)

_SVG_KOSONG_UNDUH = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M12 3v12'/><polyline points='6 9 12 15 18 9'/>"
    "<path d='M4 21h16'/></svg>"
)

_SVG_KOSONG_FOLDER = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v9a2 2 0 0 1 "
    "-2 2H5a2 2 0 0 1-2-2z'/></svg>"
)

_SVG_KOSONG_GALERI = _SVG_TAB_GALERI

_SVG_KOSONG_CARI = (
    # EMPTY_ICONS.search acuan — keadaan kosong hasil saringan.
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<circle cx='11' cy='11' r='7'/>"
    "<path d='M21 21l-4.35-4.35'/></svg>"
)

_SVG_MORE = (
    # Ikon titik-tiga vertikal tombol menu topbar acuan (#moreBtn).
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round'>"
    "<circle cx='12' cy='5' r='1.5'/><circle cx='12' cy='12' r='1.5'/>"
    "<circle cx='12' cy='19' r='1.5'/></svg>"
)

_SVG_MATAHARI = (
    # Ikon matahari tombol tema acuan (#themeBtn).
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round'>"
    "<circle cx='12' cy='12' r='4'/>"
    "<path d='M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2"
    "M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4'/></svg>"
)

_SVG_BULAN = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z'/></svg>"
)

# Sprite gradien ubin APK acuan: didefinisikan SEKALI di awal <body>,
# ikon APK per baris hanya mereferensikan url(#apkTileG).
_SPRITE_APK = (
    "<svg width='0' height='0' style='position:absolute' "
    "aria-hidden='true'><defs><linearGradient id='apkTileG' x1='0' "
    "y1='0' x2='1' y2='1'><stop offset='0' stop-color='#3DDC84'/>"
    "<stop offset='1' stop-color='#00B248'/></linearGradient></defs>"
    "</svg>"
)

_SVG_APK_UBIN = (
    "<svg viewBox='0 0 24 24' fill='none'>"
    "<rect x='2' y='2' width='20' height='20' rx='5' "
    "fill='url(#apkTileG)'/>"
    "<g transform='translate(2.1 2.1) scale(0.82)'>"
    "<path d='M6.6 2.3 L7.7 2.3 L9.2 6.2 L8.1 6.2 Z' fill='#fff'/>"
    "<path d='M17.4 2.3 L16.3 2.3 L14.8 6.2 L15.9 6.2 Z' fill='#fff'/>"
    "<path d='M12 6.2 C7.9 6.2 4.6 8.9 4.6 12.3 L4.6 14.6 L19.4 14.6 "
    "L19.4 12.3 C19.4 8.9 16.1 6.2 12 6.2 Z' fill='#fff'/>"
    "<path d='M5.4 15.6 h13.2 v4.6 a1.4 1.4 0 0 1 -1.4 1.4 h-10.4 "
    "a1.4 1.4 0 0 1 -1.4 -1.4 Z' fill='#fff'/>"
    "<path d='M2.9 15.9 a1.1 1.1 0 0 1 2.2 0 v3.9 a1.1 1.1 0 0 1 "
    "-2.2 0 Z' fill='#fff'/>"
    "<path d='M18.9 15.9 a1.1 1.1 0 0 1 2.2 0 v3.9 a1.1 1.1 0 0 1 "
    "-2.2 0 Z' fill='#fff'/>"
    "<path d='M8.1 10.6 a1.2 1.2 0 1 0 2.4 0 a1.2 1.2 0 1 0 -2.4 0 Z' "
    "fill='#14532D'/>"
    "<path d='M13.5 10.6 a1.2 1.2 0 1 0 2.4 0 a1.2 1.2 0 1 0 -2.4 0 Z' "
    "fill='#14532D'/></g></svg>"
)

# Ikon petak .icon daftar unduhan: fungsi fileIcon() acuan apa adanya —
# ubin SVG berwarna untuk video/gambar/audio/APK/PDF; arsip, dokumen,
# dan sisanya memang emoji di acuan (📦/📄/📎).
_SVG_ITEM_VIDEO = (
    "<svg width='22' height='22' viewBox='0 0 24 24' fill='none'>"
    "<rect x='3' y='5' width='18' height='14' rx='3' fill='#1565C0'/>"
    "<polygon points='10,8.5 16,12 10,15.5' fill='#fff'/></svg>"
)
_SVG_ITEM_GAMBAR = (
    "<svg width='22' height='22' viewBox='0 0 24 24' fill='none'>"
    "<rect x='3' y='3' width='18' height='18' rx='3' fill='#0f9d58'/>"
    "<circle cx='9' cy='10' r='2' fill='#fff'/>"
    "<path d='M3 17l5-5 3 3 4-4 6 6v1a3 3 0 01-3 3H6a3 3 0 01-3-3z' "
    "fill='#fff' opacity='.7'/></svg>"
)
_SVG_ITEM_AUDIO = (
    "<svg width='22' height='22' viewBox='0 0 24 24' fill='none'>"
    "<circle cx='12' cy='12' r='9' fill='#f76707'/>"
    "<circle cx='12' cy='12' r='3' fill='#fff'/></svg>"
)
_SVG_ITEM_PDF = (
    "<svg width='22' height='22' viewBox='0 0 24 24' fill='none'>"
    "<path d='M6 2h8l6 6v12a2 2 0 01-2 2H6a2 2 0 01-2-2V4a2 2 0 012-2z' "
    "fill='#d93025'/><path d='M14 2v6h6' fill='#fdeceb'/>"
    "<text x='8' y='17' font-size='7' font-weight='700' "
    "fill='#fff'>PDF</text></svg>"
)

# Ikon garis .fs-ico File Manager: fungsi fsIconFor() acuan apa adanya.
_ATR_SVG_GARIS = (
    "viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'"
)
_SVG_FS_DIR = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M3 7a2 2 0 0 1 2-2h4l2 3h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5"
    "a2 2 0 0 1-2-2z'/></svg>"
)
_SVG_FS_IMG = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<rect x='3' y='3' width='18' height='18' rx='3'/>"
    "<circle cx='9' cy='10' r='2'/>"
    "<path d='m3 17 5-5 4 4 3-3 6 6'/></svg>"
)
_SVG_FS_AUD = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M9 18V5l12-2v13'/><circle cx='6' cy='18' r='3'/>"
    "<circle cx='18' cy='16' r='3'/></svg>"
)
_SVG_FS_VID = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<rect x='3' y='5' width='18' height='14' rx='3'/>"
    "<path d='m10 9 5 3-5 3z'/></svg>"
)
_SVG_FS_ARC = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<rect x='3' y='7' width='18' height='13' rx='2'/>"
    "<path d='M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2'/>"
    "<path d='M3 11h18'/></svg>"
)
_SVG_FS_PDF = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M6 2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 "
    "2-2z'/><path d='M14 2v6h6'/></svg>"
)
_SVG_FS_DOK = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M14 2H7a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7z'/>"
    "<path d='M14 2v6h6'/><path d='M9 13h6M9 17h6'/></svg>"
)
_SVG_FS_OFF = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M4 7h16M4 12h16M4 17h10'/></svg>"
)

# Ikon aksi UI_ICONS acuan (menu mendatar untuk tombol baris, unduh,
# putar, sampah) — dipakai sheet aksi File Manager + tombol putar.
_SVG_MENU_BARIS = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round'>"
    "<circle cx='5' cy='12' r='1.5'/><circle cx='12' cy='12' r='1.5'/>"
    "<circle cx='19' cy='12' r='1.5'/></svg>"
)
_SVG_AKSI_UNDUH = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M12 3v12'/><polyline points='6 9 12 15 18 9'/>"
    "<path d='M4 21h16'/></svg>"
)
_SVG_AKSI_PUTAR = (
    f"<svg {_ATR_SVG_GARIS}><path d='M8 5.3 18.5 12 8 18.7z'/></svg>"
)
_SVG_AKSI_SAMPAH = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<path d='M4 7h16'/><path d='M9 7V5h6v2'/>"
    "<path d='M6 7l1 13h10l1-13'/><path d='M10 11v5M14 11v5'/></svg>"
)
_SVG_AKSI_SALIN = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<rect x='9' y='9' width='12' height='12' rx='2'/>"
    "<path d='M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1'/>"
    "</svg>"
)
_SVG_AKSI_PINDAH = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<line x1='5' y1='12' x2='19' y2='12'/>"
    "<polyline points='13 6 19 12 13 18'/></svg>"
)
_SVG_TUTUP_X = (
    f"<svg {_ATR_SVG_GARIS}>"
    "<line x1='5' y1='5' x2='19' y2='19'/>"
    "<line x1='19' y1='5' x2='5' y2='19'/></svg>"
)

_FAVICON = (
    "<link rel='icon' href=\"data:image/svg+xml,%3Csvg "
    "xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E"
    "%3Crect width='24' height='24' rx='6' fill='%231565C0'/%3E"
    "%3Cpath d='M12 5v8.6l3.2-3.2 1.4 1.4L12 17.4l-4.6-4.6 1.4-1.4"
    "L12 13.6V5z' fill='%23fff'/%3E%3C/svg%3E\">"
)


# Skrip tema pola acuan (remote.src.html): mode Otomatis/Terang/Gelap
# disimpan di localStorage 'tcd_theme'; yang diterapkan ke <html>
# adalah atribut data-theme hasil efektifnya. Skrip awal berjalan di
# <head> sebelum CSS dilukis supaya tidak ada kedip tema; skrip
# pendamping di topbar memasang tombol Tema di menu titik-tiga.
_SKRIP_TEMA_AWAL = (
    "<script>(function(){var m='dark';"
    "try{m=localStorage.getItem('tcd_theme')||'dark'}catch(e){}"
    "if(m!=='auto'&&m!=='light'&&m!=='dark')m='dark';"
    "var gelap=m==='dark'||(m==='auto'&&window.matchMedia&&"
    "window.matchMedia('(prefers-color-scheme: dark)').matches);"
    "document.documentElement.setAttribute('data-theme',"
    "gelap?'dark':'light');})();</script>"
)

# PENTING: skrip ini mengikat klik #tombolMore/#tombolTema SAAT ITU JUGA
# (tanpa menunggu DOMContentLoaded), jadi WAJIB dicetak SESUDAH markup
# menu di dokumen — halaman() mencetaknya di ujung <body>. Mencetaknya
# di topbar (posisi lama) membuat titik-tiga mati sejak menu pindah ke
# isi halaman (regresi v0.12.1, diperbaiki v0.12.3).
_SKRIP_TEMA = (
    "<script>(function(){"
    "var KEY='tcd_theme',mode='dark';"
    "try{mode=localStorage.getItem(KEY)||'dark'}catch(e){}"
    "if(mode!=='auto'&&mode!=='light'&&mode!=='dark')mode='dark';"
    "var mq=window.matchMedia?window.matchMedia("
    "'(prefers-color-scheme: dark)'):null;"
    "var LABEL={auto:'Otomatis',light:'Terang',dark:'Gelap'};"
    f"var SUN={_SVG_MATAHARI!r},MOON={_SVG_BULAN!r};"
    "function efektif(){if(mode==='dark')return 'dark';"
    "if(mode==='light')return 'light';"
    "return mq&&mq.matches?'dark':'light'}"
    "function terapkan(){var eff=efektif();"
    "document.documentElement.setAttribute('data-theme',eff);"
    "var meta=document.querySelector('meta[name=\"theme-color\"]');"
    "if(meta)meta.setAttribute('content',"
    "eff==='dark'?'#0D1738':'#fbfcfe');"
    "var b=document.getElementById('tombolTema');"
    "if(b)b.innerHTML='<span class=\"btn-ico\">'+"
    "(eff==='dark'?MOON:SUN)+'</span> Tema: '+LABEL[mode]}"
    "var btn=document.getElementById('tombolMore'),"
    "menu=document.getElementById('menuMore'),"
    "latar=document.getElementById('latarMenu');"
    "function tutupMenu(){if(menu)menu.classList.add('hidden');"
    "if(btn)btn.setAttribute('aria-expanded','false');"
    "if(latar)latar.classList.remove('show')}"
    "if(btn&&menu){btn.addEventListener('click',function(){"
    "var buka=menu.classList.toggle('hidden')===false;"
    "btn.setAttribute('aria-expanded',buka?'true':'false');"
    "if(latar)latar.classList.toggle('show',buka)});"
    "document.addEventListener('click',function(e){"
    "if(!menu.classList.contains('hidden')&&"
    "!e.target.closest('.more-wrap'))tutupMenu()});"
    "if(latar)latar.addEventListener('click',function(e){"
    "e.stopPropagation();tutupMenu()});}"
    "var tb=document.getElementById('tombolTema');"
    "if(tb)tb.addEventListener('click',function(){"
    "mode=mode==='auto'?'light':mode==='light'?'dark':'auto';"
    "try{localStorage.setItem(KEY,mode)}catch(e){}"
    "terapkan();tutupMenu()});"
    "if(mq&&mq.addEventListener)mq.addEventListener('change',"
    "function(){if(mode==='auto')terapkan()});"
    "terapkan();"
    "})();</script>"
)


def _menu_html(menu_extra: str = "") -> str:
    """Menu titik-tiga global (pola .more-wrap acuan): Tema, Tampilan
    ringkas, Coba lagi yang gagal, Bersihkan yang selesai, Keluar, plus
    item tambahan per halaman (menu_extra). Sejak v0.12.1 tombolnya
    tombol bulat 44px di baris sendiri DI BAWAH topbar (posisi acuan
    Download Manager), bukan lagi menempel di topbar."""
    n_selesai = sum(
        1 for j in jobs.DAFTAR.values() if j.status == "selesai"
    )
    n_gagal = sum(1 for j in jobs.DAFTAR.values() if j.status == "gagal")
    label_bersih = "Bersihkan yang selesai"
    if n_selesai:
        label_bersih += f" ({n_selesai})"
    label_lagi = "Coba lagi yang gagal"
    if n_gagal:
        label_lagi += f" ({n_gagal})"
    item_keluar = (
        "<a href='/logout'>Keluar</a>" if APP_PASSWORD else ""
    )
    return (
        "<div class='more-wrap'>"
        "<button id='tombolMore' class='more-btn' type='button' "
        "aria-label='Menu lainnya' aria-haspopup='true' "
        f"aria-expanded='false'>{_SVG_MORE}</button>"
        "<div id='menuMore' class='more-menu hidden'>"
        "<a href='/penyimpanan'>Penyimpanan</a>"
        "<button id='tombolTema' type='button'>Tema</button>"
        "<button id='tombolRingkas' type='button'>Tampilan ringkas</button>"
        "<form method='post' action='/job/coba-lagi'>"
        f"<button type='submit'>{label_lagi}</button></form>"
        "<form method='post' action='/job/bersihkan'>"
        f"<button type='submit'>{label_bersih}</button></form>"
        f"{item_keluar}"
        f"{menu_extra}"
        "</div>"
        "<div id='latarMenu' class='menu-backdrop'></div>"
        "</div>"
    )


def _kepala() -> str:
    """Topbar lengket (pola .topbar/.brand acuan): merek di kiri + chip
    status Drive (.srv-chip terhubung / .ro-chip belum). Menu titik-tiga
    kini di baris sendiri di bawah topbar (lihat _menu_html)."""
    if simpanan.terhubung():
        chip = (
            "<span class='srv-chip'><i></i>"
            "<span>Drive terhubung</span></span>"
        )
    else:
        chip = (
            "<span class='ro-chip'><i class='ro-dot'></i>"
            "<span class='ro-txt'>Drive belum terhubung</span></span>"
        )
    return (
        "<header class='topbar'><div class='topbar-in'>"
        "<a class='brand' href='/' aria-label='Beranda'>"
        f"<span class='brand-mark'>{_SVG_UNDUH}</span>"
        "<span class='brand-word'>Tasirin Cloud Download"
        "<small>Unduh ke Google Drive</small></span></a>"
        f"{chip}</div></header>"
    )


def _tabbar(aktif: str) -> str:
    """Bilah tab bawah (pola .tabbar/.tab acuan): Unduh / File Manager /
    Galeri. Keluar tinggal di menu titik-tiga (sejak v0.11.0,
    mengikuti acuan yang tabbarnya tiga tab)."""
    return (
        "<nav class='tabbar' aria-label='Utama'>"
        f"<a class='tab{' on' if aktif == 'unduh' else ''}' href='/'>"
        f"<span class='tab-ico'>{_SVG_TAB_UNDUH}</span>"
        "<span class='tab-lbl'>Unduh</span></a>"
        f"<a class='tab{' on' if aktif == 'files' else ''}' href='/files'>"
        f"<span class='tab-ico'>{_SVG_TAB_FOLDER}</span>"
        "<span class='tab-lbl'>File Manager</span></a>"
        f"<a class='tab{' on' if aktif == 'galeri' else ''}' "
        "href='/galeri'>"
        f"<span class='tab-ico'>{_SVG_TAB_GALERI}</span>"
        "<span class='tab-lbl'>Galeri</span></a>"
        "</nav>"
    )


_SKRIP_MENU_ITEM = (
    # Delegasi klik menu titik-tiga per kartu job (.item-menu-btn):
    # ketuk tombol membuka/menutup menunya; ketuk di luar menutup semua.
    "<script>(function(){"
    "function tutupSemua(kecuali){"
    "document.querySelectorAll('.item-menu-btn').forEach(function(b){"
    "var m=b.parentElement.querySelector('.more-menu');"
    "if(m&&m!==kecuali){m.classList.add('hidden');"
    "b.setAttribute('aria-expanded','false')}})}"
    "document.addEventListener('click',function(e){"
    "var b=e.target.closest('.item-menu-btn');"
    "if(b){var m=b.parentElement.querySelector('.more-menu');"
    "if(m){var buka=m.classList.contains('hidden');tutupSemua(m);"
    "m.classList.toggle('hidden',!buka);"
    "b.setAttribute('aria-expanded',buka?'true':'false')}return}"
    "if(!e.target.closest('.more-wrap'))tutupSemua(null)});"
    "})();</script>"
)


_SKRIP_RINGKAS = (
    # Alih tampilan ringkas (pola Compact view acuan): kelas 'compact'
    # pada daftar job + daftar File Manager, tersimpan di localStorage
    # 'tcd_compact'; tombolnya di menu titik-tiga topbar (#tombolRingkas,
    # kelas 'on' menandai keadaan aktif mengikuti pola .more-menu .on).
    "<script>(function(){"
    "var KEY='tcd_compact';"
    "function aktif(){try{return localStorage.getItem(KEY)==='1'}"
    "catch(e){return false}}"
    "function terapkan(){var on=aktif();"
    "document.querySelectorAll('ul.list,#fsList').forEach(function(l){"
    "l.classList.toggle('compact',on)});"
    "var b=document.getElementById('tombolRingkas');"
    "if(b)b.classList.toggle('on',on)}"
    "var b=document.getElementById('tombolRingkas');"
    "if(b)b.addEventListener('click',function(){"
    "try{localStorage.setItem(KEY,aktif()?'0':'1')}catch(e){}"
    "terapkan()});"
    "terapkan();"
    "})();</script>"
)


def halaman(
    judul: str, isi: str, extra_head: str = "", navigasi: str = "",
    fab_sheet: str = "", kelas_wrap: str = "", menu_extra: str = "",
    menu_oleh_isi: bool = False,
) -> HTMLResponse:
    """Bungkus halaman. navigasi: '' (tanpa kepala/tab), 'unduh',
    'files', 'galeri'. fab_sheet: HTML tombol melayang + sheet (khusus
    halaman Unduh). kelas_wrap: kelas tambahan .wrap (galeri memakai
    'gal-wrap' acuan, max-width 1200px). menu_extra: item tambahan di
    ujung menu titik-tiga (mis. saringan folder Galeri). menu_oleh_isi:
    halaman menyisipkan _menu_html() sendiri di dalam isinya (Beranda:
    tepat sesudah strip ringkasan, pola acuan), jadi halaman() tidak
    menyisipkan baris menu lagi."""
    kepala = _kepala() if navigasi else ""
    baris_menu = ""
    if navigasi and not menu_oleh_isi:
        baris_menu = (
            f"<div class='menu-row'>{_menu_html(menu_extra)}</div>"
        )
    tabbar = _tabbar(navigasi) if navigasi else ""
    kelas = f"wrap {kelas_wrap}".strip()
    return HTMLResponse(
        f"<!doctype html><html lang='id'><head><meta charset='utf-8'>"
        f"{_SKRIP_TEMA_AWAL}"
        f"{extra_head}"
        f"<meta name='viewport' content='width=device-width,"
        f"initial-scale=1,viewport-fit=cover'>"
        f"<meta name='theme-color' content='#fbfcfe'>{_FAVICON}"
        f"<title>{html.escape(judul)}</title><link rel='stylesheet' href='/aset/gaya.css?v={VERSI_APLIKASI}'></head>"
        f"<body>{_SPRITE_APK}{kepala}<div class='{kelas}'><main>{baris_menu}{isi}</main>"
        f"</div>{fab_sheet}{tabbar}{_SKRIP_TEMA}{_SKRIP_MENU_ITEM}{_SKRIP_RINGKAS}</body></html>"
    )


# Alias ke satu-satunya implementasi (issue #38) — dulu fungsi ini
# diduplikasi di main dan jobs dengan risiko perilaku bercabang.
format_ukuran = jobs.format_ukuran


def format_waktu_selesai(ts: float) -> str:
    """Epoch detik → '2026-11-29 12:04' (Asia/Jakarta, pola fmtDate
    acuan); '' bila cap waktunya kosong."""
    if not ts:
        return ""
    dt = datetime.fromtimestamp(ts, ZoneInfo("Asia/Jakarta"))
    return dt.strftime("%Y-%m-%d %H:%M")


_BULAN = (
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
)


def format_tanggal(rfc3339: str) -> str:
    """'2026-12-01T05:30:00.000Z' → '1 Des 2026 12.30' (WIB);
    '' bila tak terbaca. Waktu Drive selalu UTC — wajib dikonversi
    ke Asia/Jakarta dulu; dulu ditampilkan apa adanya sehingga
    semua tanggal berkas mundur 7 jam (issue #6)."""
    if not rfc3339:
        return ""
    try:
        dt = datetime.fromisoformat(rfc3339.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo("UTC"))
    dt = dt.astimezone(ZoneInfo("Asia/Jakarta"))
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
            "<a class='pill primary' href='/auth/start'>Hubungkan Google "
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
        "<div class='kartu bahaya'><b>Peringatan:</b> APP_PASSWORD "
        "belum diisi — aplikasi ini TERBUKA untuk siapa saja yang tahu "
        "alamatnya. Isi APP_PASSWORD di environment Koyeb secepatnya.</div>"
    )


# Daftar ekstensi mengikuti acuan persis: fileTypeBadge() untuk
# lencana .f-type, fileIcon() untuk petak .icon daftar unduhan,
# fsIconFor() untuk ikon File Manager.
_EKS_VIDEO = (
    "mp4", "mkv", "webm", "avi", "mov", "3gp", "m4v", "mpg", "mpeg",
    "ts", "m2ts",
)
_EKS_GAMBAR = ("jpg", "jpeg", "png", "gif", "webp", "bmp")
_EKS_AUDIO = ("mp3", "m4a", "aac", "wav", "ogg", "flac", "opus")
_EKS_ARSIP_ITEM = ("zip", "rar", "7z", "tar", "gz", "xz")
_EKS_DOK_ITEM = ("txt", "md", "log", "csv")
_EKS_MEDIA_FS = _EKS_GAMBAR + _EKS_VIDEO + (
    "mp3", "m4a", "aac", "wav", "ogg", "flac",
)
_EKS_ARSIP_FS = ("zip", "rar", "7z", "tar", "gz", "bz2", "xz")
_EKS_DOK_FS = (
    "txt", "md", "log", "csv", "json", "xml", "html", "css", "js",
    "kt", "java", "py", "sh", "sql",
)
_EKS_OFF_FS = ("doc", "docx", "xls", "xlsx", "ppt", "pptx", "odt", "rtf")


def _ekstensi(nama: str) -> str:
    """Ekstensi huruf kecil dari nama berkas/URL ('' bila tidak ada)."""
    dasar = (nama or "").split("?")[0].split("#")[0].rstrip("/")
    segmen = dasar.rsplit("/", 1)[-1]
    return segmen.rpartition(".")[2].lower() if "." in segmen else ""


def _tipe_berkas(nama: str) -> tuple[str, str]:
    """(label ekstensi, kelas .f-type) — fileTypeBadge() acuan."""
    ekst = _ekstensi(nama)
    label = ekst.upper() if ekst and len(ekst) <= 6 else ""
    if ekst in _EKS_VIDEO:
        return label, "t-video"
    if ekst in _EKS_AUDIO:
        return label, "t-audio"
    if ekst in _EKS_GAMBAR:
        return label, "t-img"
    if ekst == "apk":
        return label, "t-apk"
    if ekst == "pdf":
        return label, "t-pdf"
    if ekst in _EKS_ARSIP_ITEM:
        return label, "t-arc"
    if ekst in _EKS_DOK_ITEM:
        return label, "t-doc"
    return label, ""


def _ikon_item(nama: str) -> str:
    """Isi petak .icon daftar unduhan — fileIcon() acuan apa adanya:
    ubin SVG berwarna untuk video/gambar/audio/APK/PDF, emoji untuk
    arsip (📦), dokumen (📄), dan sisanya (📎) — memang begitu di acuan."""
    ekst = _ekstensi(nama)
    if ekst in _EKS_VIDEO:
        return _SVG_ITEM_VIDEO
    if ekst in _EKS_GAMBAR:
        return _SVG_ITEM_GAMBAR
    if ekst in _EKS_AUDIO:
        return _SVG_ITEM_AUDIO
    if ekst == "apk":
        return _SVG_APK_UBIN
    if ekst == "pdf":
        return _SVG_ITEM_PDF
    if ekst in _EKS_ARSIP_ITEM:
        return "📦"
    if ekst in _EKS_DOK_ITEM:
        return "📄"
    return "📎"


def _ikon_fs(entri: dict) -> tuple[str, str]:
    """(isi ikon, kelas petak .fs-ico) — fsIconFor() acuan apa adanya."""
    if entri["folder"]:
        return _SVG_FS_DIR, "fs-ico-dir"
    ekst = _ekstensi(entri["name"])
    if ekst in _EKS_MEDIA_FS:
        if ekst in _EKS_GAMBAR:
            return _SVG_FS_IMG, "fs-ico-img"
        if ekst in _EKS_AUDIO:
            return _SVG_FS_AUD, "fs-ico-aud"
        return _SVG_FS_VID, "fs-ico-vid"
    if ekst in _EKS_ARSIP_FS:
        return _SVG_FS_ARC, "fs-ico-arc"
    if ekst == "apk":
        return _SVG_APK_UBIN, "fs-ico-apk"
    if ekst == "pdf":
        return _SVG_FS_PDF, "fs-ico-pdf"
    if ekst in _EKS_DOK_FS:
        return _SVG_FS_DOK, "fs-ico-txt"
    if ekst in _EKS_OFF_FS:
        return _SVG_FS_OFF, "fs-ico-off"
    return _SVG_FS_DOK, "fs-ico-txt"


_KELAS_STATUS = {
    "jalan": "st-active", "selesai": "st-done",
    "gagal": "st-fail", "antre": "st-paused",
}
_BADGE_STATUS = {
    "jalan": "b-active", "selesai": "b-done",
    "gagal": "b-fail", "antre": "b-paused",
}


def kartu_job(daftar_job: list) -> tuple[str, bool]:
    """Render daftar job sebagai li.item (pola acuan) + flag job aktif."""
    baris = []
    ada_aktif = False
    for j in daftar_job:
        if j.status in ("antre", "jalan"):
            ada_aktif = True
        nama = j.nama_file or j.nama_sementara or j.url
        label, kelas_tipe = _tipe_berkas(nama)
        ikon = _ikon_item(nama)
        lencana_tipe = (
            f"<span class='f-type {kelas_tipe}'>{html.escape(label)}</span>"
            if label else ""
        )
        err = ""
        if j.status == "gagal" and j.error:
            err = (
                f"<div class='err'><span class='err-text'>"
                f"{html.escape(j.error)}</span></div>"
            )
        # Aksi item tinggal di menu titik-tiga kartu (pola .item-menu-btn
        # acuan) — bukan tombol pil besar di badan kartu.
        menu_item = ""
        if j.status == "selesai" and j.tautan_drive:
            label_tautan = (
                "Buka folder hasil di Google Drive"
                if j.jenis == "ekstrak" else "Buka di Google Drive"
            )
            menu_item = (
                "<span class='more-wrap'>"
                "<button class='item-menu-btn' type='button' "
                "aria-label='Menu item' aria-haspopup='true' "
                f"aria-expanded='false'>{_SVG_MENU_BARIS}</button>"
                "<span class='more-menu hidden'>"
                f"<a href='{html.escape(j.tautan_drive)}' "
                f"target='_blank'>{label_tautan}</a>"
                "</span></span>"
            )
        if j.status == "selesai":
            # Pola meta acuan untuk item selesai: ukuran akhir + tanggal
            # selesai ("344.7 KB · 2026-11-29 12:04").
            detail = format_ukuran(j.total or j.terunggah or j.terunduh)
            waktu = format_waktu_selesai(j.selesai_pada or j.dibuat)
            if waktu:
                detail += f" · {waktu}"
        else:
            detail = (
                f"terunduh {format_ukuran(j.terunduh)} · "
                f"terunggah {format_ukuran(j.terunggah)}"
            )
            if j.total:
                detail += f" dari {format_ukuran(j.total)}"
            if j.status == "jalan" and j.kecepatan:
                detail += f" · {format_ukuran(int(j.kecepatan))}/dtk"
        progres = ""
        if j.persen is not None:
            kelas_isi = (
                "fill done" if j.status == "selesai" else "fill"
            )
            kelas_bar = (
                "bar downloading" if j.status == "jalan" else "bar"
            )
            progres = (
                f"<div class='bar-wrap'><div class='{kelas_bar}'>"
                f"<div class='{kelas_isi}' "
                f"style='width:{j.persen:.0f}%'></div></div>"
                f"<span class='bar-pct'>{j.persen:.0f}%</span></div>"
            )
        catatan = ""
        if j.catatan:
            catatan = (
                f"<div class='meta'><span>{html.escape(j.catatan)}</span>"
                "</div>"
            )
        lencana_jenis = (
            "<span class='badge b-jenis'>Video</span>"
            if j.jenis == "video" else ""
        )
        baris.append(
            f"<li class='item {_KELAS_STATUS.get(j.status, '')}'>"
            "<div class='swipe-content'>"
            "<div class='item-top'>"
            f"<div class='icon'>{ikon}</div>"
            "<div class='item-body'>"
            f"<div class='name'><span class='name-txt'>"
            f"{html.escape(nama)}</span>{lencana_tipe}</div>"
            f"{err}"
            f"</div>{menu_item}</div>"
            "<div class='item-sub'>"
            f"<div class='meta'>{lencana_jenis}<span class='badge "
            f"{_BADGE_STATUS.get(j.status, '')}'>{j.status}</span>"
            f"<span>{detail}</span></div>"
            f"{progres}"
            f"{catatan}"
            "</div></div></li>"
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


@app.middleware("http")
async def _header_keamanan(request: Request, call_next):
    """Header keamanan di semua respons (issue #26): anti-clickjacking
    (frame-ancestors + X-Frame-Options), nosniff, dan CSP yang membatasi
    sumber skrip/gaya ke aplikasi sendiri — skrip & gaya sebaris yang
    memang dipakai halaman tetap diizinkan ('unsafe-inline'), tetapi
    skrip dari domain lain dan pembingkaian dari mana pun ditolak.

    Sekalian pertahanan CSRF lapis kedua (issue #27): untuk POST, bila
    header Origin ada dan host-nya tidak sama dengan host aplikasi,
    permintaan ditolak — SameSite=Lax pada cookie sesi tetap penjaga
    utama, ini rem cadangannya bila konfigurasi cookie suatu saat
    berubah. Origin kosong (klien non-browser seperti curl) dibiarkan,
    karena browser selalu mengirim Origin pada POST."""
    if request.method == "POST":
        origin = request.headers.get("origin", "")
        if origin:
            from urllib.parse import urlparse

            if urlparse(origin).netloc != request.headers.get("host", ""):
                return JSONResponse(
                    {"detail": "Origin tidak dikenal."}, status_code=403
                )
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https:; "
        "media-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
        "form-action 'self'"
    )
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "same-origin"
    return resp


@app.get("/healthz")
async def healthz():
    return JSONResponse({"status": "ok"})


@app.get("/aset/gaya.css")
async def aset_gaya():
    """Stylesheet sebagai berkas terpisah yang bisa di-cache browser
    (issue #7): dulu ±41 KB CSS ini menempel sebaris di SETIAP respons
    HTML. URL-nya diberi ?v=<versi aplikasi>, jadi cache aman
    (immutable) dan gugur sendiri tiap rilis baru. Tanpa gerbang
    login — halaman login pun membutuhkannya."""
    return PlainTextResponse(
        GAYA_CSS,
        media_type="text/css",
        headers={
            "Cache-Control": "public, max-age=31536000, immutable"
        },
    )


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
        "<div class='form-row'>"
        "<button class='btn-main' type='submit'>Masuk</button></div>"
        "</form></div></div>",
    )


@app.post("/login")
async def proses_login(request: Request, password: str = Form(...)):
    ip = request.client.host if request.client else "?"
    if _login_dikunci(ip):
        resp = halaman(
            "Terlalu banyak percobaan",
            "<div class='masuk'>" + _merek_masuk()
            + "<div class='kartu bahaya'><p>Terlalu banyak percobaan "
            "login gagal dari alamat ini. Coba lagi nanti "
            "(±15 menit).</p></div></div>",
        )
        resp.status_code = 429
        return resp
    if APP_PASSWORD and hmac.compare_digest(password, APP_PASSWORD):
        _reset_login(ip)
        resp = RedirectResponse("/", status_code=303)
        resp.set_cookie(
            "sesi", _buat_token_sesi(), httponly=True, samesite="lax",
            secure=True, max_age=30 * 24 * 3600,
        )
        return resp
    _catat_login_gagal(ip)
    return halaman(
        "Sandi salah",
        "<div class='masuk'>" + _merek_masuk()
        + "<div class='kartu bahaya'><p>Sandi salah. "
        "<a href='/login'>Coba lagi</a></p></div></div>",
    )


@app.get("/logout")
async def logout(request: Request):
    _cabut_token_sesi(request.cookies.get("sesi", ""))
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("sesi")
    return resp


def _redirect_uri() -> str:
    return f"{PUBLIC_BASE_URL}/auth/callback"


@app.get("/auth/start")
async def auth_start(request: Request, label: str = ""):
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
    state = secrets.token_urlsafe(24)
    _STATE_OAUTH["nilai"] = state
    _STATE_OAUTH["waktu"] = time.time()
    # Label akun baru (multi-drive): diisi dari halaman Penyimpanan
    # bila pemilik menghubungkan akun Google LAIN; kosong = alur lama
    # (refresh token untuk env GOOGLE_REFRESH_TOKEN).
    _STATE_OAUTH["label"] = label.strip()[:60]
    return RedirectResponse(
        drive.url_konsen(_redirect_uri(), state), status_code=303
    )


@app.get("/auth/callback", response_class=HTMLResponse)
async def auth_callback(request: Request, code: str = "", error: str = "",
                        state: str = ""):
    # Callback hanya melayani pemilik yang sedang login dan membawa
    # state sekali pakai yang cocok (issue #8) — dulu siapa pun yang
    # membawa code valid disuguhi refresh token di halaman ini.
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    state_simpan = _STATE_OAUTH["nilai"]
    state_cocok = (
        bool(state_simpan)
        and hmac.compare_digest(state, state_simpan)
        and time.time() - _STATE_OAUTH["waktu"] < UMUR_STATE_OAUTH
    )
    _STATE_OAUTH["nilai"] = ""  # sekali pakai, cocok atau tidak
    label_baru = _STATE_OAUTH.get("label", "")
    _STATE_OAUTH["label"] = ""
    if not state_cocok:
        return halaman(
            "Hubungkan Drive gagal",
            "<div class='kartu bahaya'><p>Sesi persetujuan tidak cocok "
            "atau sudah kedaluwarsa. Mulai lagi dari tombol "
            "Hubungkan Google Drive di beranda.</p>"
            "<p><a href='/'>Kembali</a></p></div>",
        )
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
    if label_baru:
        # Akun tambahan: tampilkan entri JSON lengkap untuk ditempel
        # ke env PENYIMPANAN_JSON (tambah ke dalam daftarnya).
        slug = re.sub(r"[^a-z0-9]+", "-", label_baru.lower()).strip("-")
        id_baru = f"gdrive-{slug or 'akun'}"
        akhiran = 2
        dasar = id_baru
        while penyimpanan.sah(id_baru):
            id_baru = f"{dasar}-{akhiran}"
            akhiran += 1
        entri = {
            "id": id_baru,
            "jenis": "gdrive",
            "label": label_baru,
            "client_id": drive.client_id(),
            "client_secret": drive.client_secret(),
            "refresh_token": refresh,
        }
        return halaman(
            "Akun Google baru terhubung",
            "<div class='kartu'><h2>Hampir selesai</h2>"
            "<p>Tambahkan entri JSON di bawah ini ke dalam daftar di "
            "environment variable <code>PENYIMPANAN_JSON</code> di "
            "Koyeb (buat variabelnya bila belum ada, isinya daftar "
            "<code>[ ... ]</code>), lalu restart aplikasi. Entri ini "
            "hanya ditampilkan SATU KALI dan tidak disimpan di "
            "server.</p>"
            f"<p><code>{html.escape(json.dumps(entri))}</code></p>"
            "<p><a href='/penyimpanan'>Kembali ke Penyimpanan</a></p>"
            "</div>",
        )
    return halaman(
        "Google Drive terhubung",
        "<div class='kartu'><h2>Hampir selesai</h2>"
        "<p>Salin refresh token di bawah ini ke environment variable "
        "<code>GOOGLE_REFRESH_TOKEN</code> di Koyeb, lalu restart aplikasi. "
        "Token ini hanya ditampilkan SATU KALI di sini dan tidak disimpan "
        "di server.</p>"
        f"<p><code>{html.escape(refresh)}</code></p>"
        "<p><a href='/'>Kembali ke halaman utama</a></p></div>",
    )


def _redirect_uri_ms() -> str:
    return f"{PUBLIC_BASE_URL}/auth/callback-ms"


_STATE_OAUTH_MS: dict = {"nilai": "", "waktu": 0.0, "label": ""}


@app.get("/auth/start-ms")
async def auth_start_ms(request: Request, label: str = ""):
    """Mulai hubungkan akun OneDrive (pola /auth/start Google):
    state acak sekali pakai + label akun untuk entri PENYIMPANAN_JSON."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    if not onedrive.bisa_hubungkan():
        return halaman(
            "Belum bisa menghubungkan",
            "<div class='kartu bahaya'><p>ONEDRIVE_CLIENT_ID / "
            "ONEDRIVE_CLIENT_SECRET belum diisi di environment Koyeb "
            "(daftar dulu aplikasi di Azure — panduan di README).</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    if not PUBLIC_BASE_URL:
        return halaman(
            "PUBLIC_BASE_URL belum diisi",
            "<div class='kartu bahaya'><p>Isi dulu env PUBLIC_BASE_URL "
            "dengan alamat publik aplikasi ini, lalu restart dan coba "
            "lagi.</p><p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    state = secrets.token_urlsafe(24)
    _STATE_OAUTH_MS["nilai"] = state
    _STATE_OAUTH_MS["waktu"] = time.time()
    _STATE_OAUTH_MS["label"] = label.strip()[:60]
    return RedirectResponse(
        onedrive.url_konsen(_redirect_uri_ms(), state), status_code=303
    )


@app.get("/auth/callback-ms", response_class=HTMLResponse)
async def auth_callback_ms(request: Request, code: str = "",
                           error: str = "", state: str = ""):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    state_simpan = _STATE_OAUTH_MS["nilai"]
    state_cocok = (
        bool(state_simpan)
        and hmac.compare_digest(state, state_simpan)
        and time.time() - _STATE_OAUTH_MS["waktu"] < UMUR_STATE_OAUTH
    )
    _STATE_OAUTH_MS["nilai"] = ""
    label_baru = _STATE_OAUTH_MS.get("label", "")
    _STATE_OAUTH_MS["label"] = ""
    if not state_cocok:
        return halaman(
            "Hubungkan OneDrive gagal",
            "<div class='kartu bahaya'><p>Sesi persetujuan tidak cocok "
            "atau sudah kedaluwarsa. Mulai lagi dari halaman "
            "Penyimpanan.</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    if error:
        return halaman(
            "Hubungkan OneDrive gagal",
            f"<div class='kartu bahaya'><p>Microsoft menjawab error: "
            f"<code>{html.escape(error)}</code></p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    try:
        token = await onedrive.tukar_code(code, _redirect_uri_ms())
    except Exception as e:
        return halaman(
            "Hubungkan OneDrive gagal",
            f"<div class='kartu bahaya'><p>Gagal menukar kode: "
            f"{html.escape(str(e))}</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    refresh = token.get("refresh_token", "")
    if not refresh:
        return halaman(
            "Refresh token tidak diterbitkan",
            "<div class='kartu bahaya'><p>Microsoft tidak memberikan "
            "refresh token kali ini. Ulangi dari halaman Penyimpanan "
            "dan pastikan menyetujui semua izin yang diminta.</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    if label_baru:
        slug = re.sub(r"[^a-z0-9]+", "-", label_baru.lower()).strip("-")
        id_baru = f"onedrive-{slug or 'akun'}"
        akhiran = 2
        dasar = id_baru
        while penyimpanan.sah(id_baru):
            id_baru = f"{dasar}-{akhiran}"
            akhiran += 1
        entri = {
            "id": id_baru,
            "jenis": "onedrive",
            "label": label_baru,
            "client_id": onedrive.client_id(),
            "client_secret": onedrive.client_secret(),
            "refresh_token": refresh,
        }
        return halaman(
            "Akun OneDrive terhubung",
            "<div class='kartu'><h2>Hampir selesai</h2>"
            "<p>Tambahkan entri JSON di bawah ini ke dalam daftar di "
            "environment variable <code>PENYIMPANAN_JSON</code> di "
            "Koyeb, lalu restart aplikasi. Entri ini hanya "
            "ditampilkan SATU KALI dan tidak disimpan di server.</p>"
            f"<p><code>{html.escape(json.dumps(entri))}</code></p>"
            "<p><a href='/penyimpanan'>Kembali ke Penyimpanan</a></p>"
            "</div>",
        )
    return halaman(
        "OneDrive terhubung",
        "<div class='kartu'><h2>Hampir selesai</h2>"
        "<p>Salin refresh token di bawah ini ke environment variable "
        "<code>ONEDRIVE_REFRESH_TOKEN</code> di Koyeb, lalu restart "
        "aplikasi. Token ini hanya ditampilkan SATU KALI di sini dan "
        "tidak disimpan di server.</p>"
        f"<p><code>{html.escape(refresh)}</code></p>"
        "<p><a href='/penyimpanan'>Kembali ke Penyimpanan</a></p></div>",
    )


def _redirect_uri_db() -> str:
    return f"{PUBLIC_BASE_URL}/auth/callback-db"


_STATE_OAUTH_DB: dict = {"nilai": "", "waktu": 0.0, "label": ""}


@app.get("/auth/start-db")
async def auth_start_db(request: Request, label: str = ""):
    """Mulai hubungkan akun Dropbox (pola /auth/start-ms)."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    if not dropbox.bisa_hubungkan():
        return halaman(
            "Belum bisa menghubungkan",
            "<div class='kartu bahaya'><p>DROPBOX_CLIENT_ID / "
            "DROPBOX_CLIENT_SECRET belum diisi di environment Koyeb "
            "(buat dulu aplikasi di Dropbox App Console — panduan di "
            "README).</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    if not PUBLIC_BASE_URL:
        return halaman(
            "PUBLIC_BASE_URL belum diisi",
            "<div class='kartu bahaya'><p>Isi dulu env PUBLIC_BASE_URL "
            "dengan alamat publik aplikasi ini, lalu restart dan coba "
            "lagi.</p><p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    state = secrets.token_urlsafe(24)
    _STATE_OAUTH_DB["nilai"] = state
    _STATE_OAUTH_DB["waktu"] = time.time()
    _STATE_OAUTH_DB["label"] = label.strip()[:60]
    return RedirectResponse(
        dropbox.url_konsen(_redirect_uri_db(), state), status_code=303
    )


@app.get("/auth/callback-db", response_class=HTMLResponse)
async def auth_callback_db(request: Request, code: str = "",
                           error: str = "", state: str = ""):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    state_simpan = _STATE_OAUTH_DB["nilai"]
    state_cocok = (
        bool(state_simpan)
        and hmac.compare_digest(state, state_simpan)
        and time.time() - _STATE_OAUTH_DB["waktu"] < UMUR_STATE_OAUTH
    )
    _STATE_OAUTH_DB["nilai"] = ""
    label_baru = _STATE_OAUTH_DB.get("label", "")
    _STATE_OAUTH_DB["label"] = ""
    if not state_cocok:
        return halaman(
            "Hubungkan Dropbox gagal",
            "<div class='kartu bahaya'><p>Sesi persetujuan tidak cocok "
            "atau sudah kedaluwarsa. Mulai lagi dari halaman "
            "Penyimpanan.</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    if error:
        return halaman(
            "Hubungkan Dropbox gagal",
            f"<div class='kartu bahaya'><p>Dropbox menjawab error: "
            f"<code>{html.escape(error)}</code></p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    try:
        token = await dropbox.tukar_code(code, _redirect_uri_db())
    except Exception as e:
        return halaman(
            "Hubungkan Dropbox gagal",
            f"<div class='kartu bahaya'><p>Gagal menukar kode: "
            f"{html.escape(str(e))}</p>"
            "<p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    refresh = token.get("refresh_token", "")
    if not refresh:
        return halaman(
            "Refresh token tidak diterbitkan",
            "<div class='kartu bahaya'><p>Dropbox tidak memberikan "
            "refresh token kali ini. Ulangi dari halaman Penyimpanan "
            "</p><p><a href='/penyimpanan'>Kembali</a></p></div>",
        )
    if label_baru:
        slug = re.sub(r"[^a-z0-9]+", "-", label_baru.lower()).strip("-")
        id_baru = f"dropbox-{slug or 'akun'}"
        akhiran = 2
        dasar = id_baru
        while penyimpanan.sah(id_baru):
            id_baru = f"{dasar}-{akhiran}"
            akhiran += 1
        entri = {
            "id": id_baru,
            "jenis": "dropbox",
            "label": label_baru,
            "client_id": dropbox.client_id(),
            "client_secret": dropbox.client_secret(),
            "refresh_token": refresh,
        }
        return halaman(
            "Akun Dropbox terhubung",
            "<div class='kartu'><h2>Hampir selesai</h2>"
            "<p>Tambahkan entri JSON di bawah ini ke dalam daftar di "
            "environment variable <code>PENYIMPANAN_JSON</code> di "
            "Koyeb, lalu restart aplikasi. Entri ini hanya "
            "ditampilkan SATU KALI dan tidak disimpan di server.</p>"
            f"<p><code>{html.escape(json.dumps(entri))}</code></p>"
            "<p><a href='/penyimpanan'>Kembali ke Penyimpanan</a></p>"
            "</div>",
        )
    return halaman(
        "Dropbox terhubung",
        "<div class='kartu'><h2>Hampir selesai</h2>"
        "<p>Salin refresh token di bawah ini ke environment variable "
        "<code>DROPBOX_REFRESH_TOKEN</code> di Koyeb, lalu restart "
        "aplikasi. Token ini hanya ditampilkan SATU KALI di sini dan "
        "tidak disimpan di server.</p>"
        f"<p><code>{html.escape(refresh)}</code></p>"
        "<p><a href='/penyimpanan'>Kembali ke Penyimpanan</a></p></div>",
    )


@app.get("/penyimpanan", response_class=HTMLResponse)
async def halaman_penyimpanan(request: Request):
    """Halaman Penyimpanan (multi-drive): daftar akun penyimpanan
    yang terhubung + formulir menghubungkan akun Google lain.
    Kredensial tinggal di env Koyeb (PENYIMPANAN_JSON + GOOGLE_*),
    halaman ini hanya menampilkan status — tidak pernah secret."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    bagian = [kartu_peringatan_sandi()]
    daftar_simpan = penyimpanan.daftar()
    if daftar_simpan:
        baris = []
        for p in daftar_simpan:
            status = (
                "Siap dipakai" if p["siap"]
                else "Kredensial belum lengkap"
            )
            baris.append(
                "<li><div class='fs-main'><div class='fs-name'>"
                f"{html.escape(p['label'])}</div>"
                f"<div class='fs-meta'>{html.escape(p['jenis'])} · "
                f"{status}</div></div></li>"
            )
        bagian.append(
            "<h2>Penyimpanan terhubung</h2><ul class='list'>"
            + "".join(baris) + "</ul>"
        )
    else:
        bagian.append(kartu_drive_belum_terhubung())
    bagian.append(
        "<div class='kartu'><h2>Hubungkan akun Google lain</h2>"
        "<p>Akun tambahan memakai client OAuth yang sama; sesudah "
        "menyetujui di Google, kamu akan diberi entri JSON untuk "
        "ditempel ke env <code>PENYIMPANAN_JSON</code> di Koyeb, "
        "lalu restart. Sesudah itu akunnya muncul sebagai pilihan "
        "penyimpanan di lembar tambah unduhan, File Manager, dan "
        "Galeri.</p>"
        "<form method='get' action='/auth/start'>"
        "<input type='text' name='label' required maxlength='60' "
        "aria-label='Nama akun' "
        "placeholder='Nama akun (mis. Drive Kerja)'>"
        "<div class='form-row'>"
        "<button type='submit' class='btn-main'>Hubungkan akun "
        "Google</button></div></form></div>"
    )
    if onedrive.bisa_hubungkan():
        bagian.append(
            "<div class='kartu'><h2>Hubungkan akun OneDrive</h2>"
            "<p>Akun Microsoft pribadi maupun kantor/sekolah. "
            "Sesudah menyetujui di Microsoft, kamu akan diberi entri "
            "JSON untuk ditempel ke env <code>PENYIMPANAN_JSON</code> "
            "di Koyeb, lalu restart.</p>"
            "<form method='get' action='/auth/start-ms'>"
            "<input type='text' name='label' required maxlength='60' "
            "aria-label='Nama akun' "
            "placeholder='Nama akun (mis. OneDrive Pribadi)'>"
            "<div class='form-row'>"
            "<button type='submit' class='btn-main'>Hubungkan akun "
            "OneDrive</button></div></form></div>"
        )
    else:
        bagian.append(
            "<div class='kartu'><h2>Hubungkan akun OneDrive</h2>"
            "<p>Isi dulu <code>ONEDRIVE_CLIENT_ID</code> dan "
            "<code>ONEDRIVE_CLIENT_SECRET</code> di environment "
            "Koyeb (daftar aplikasi gratis di Azure — panduan di "
            "README), lalu restart; formulir hubungkan muncul di "
            "sini.</p></div>"
        )
    if dropbox.bisa_hubungkan():
        bagian.append(
            "<div class='kartu'><h2>Hubungkan akun Dropbox</h2>"
            "<p>Sesudah menyetujui di Dropbox, kamu akan diberi "
            "entri JSON untuk ditempel ke env "
            "<code>PENYIMPANAN_JSON</code> di Koyeb, lalu restart.</p>"
            "<form method='get' action='/auth/start-db'>"
            "<input type='text' name='label' required maxlength='60' "
            "aria-label='Nama akun' "
            "placeholder='Nama akun (mis. Dropbox Pribadi)'>"
            "<div class='form-row'>"
            "<button type='submit' class='btn-main'>Hubungkan akun "
            "Dropbox</button></div></form></div>"
        )
    else:
        bagian.append(
            "<div class='kartu'><h2>Hubungkan akun Dropbox</h2>"
            "<p>Isi dulu <code>DROPBOX_CLIENT_ID</code> dan "
            "<code>DROPBOX_CLIENT_SECRET</code> di environment "
            "Koyeb (buat aplikasi gratis di Dropbox App Console — "
            "panduan di README), lalu restart; formulir hubungkan "
            "muncul di sini.</p></div>"
        )
    return halaman(
        "Penyimpanan — Tasirin Cloud Download",
        "".join(bagian), navigasi="",
    )


@app.post("/job/bersihkan")
async def job_bersihkan(request: Request):
    """Menu titik-tiga: hapus semua job selesai dari daftar."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    jobs.bersihkan_selesai()
    return RedirectResponse("/", status_code=303)


@app.post("/job/coba-lagi")
async def job_coba_lagi(request: Request):
    """Menu titik-tiga: antrekan ulang semua job yang gagal."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    jobs.coba_lagi_gagal()
    return RedirectResponse("/", status_code=303)


@app.post("/tambah")
async def tambah_job(
    request: Request,
    url: str = Form(...),
    nama_file: str = Form(""),
    folder_id: str = Form(""),
    penyimpanan_id: str = Form(""),
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    url = url.strip()
    if url.startswith(("http://", "https://")):
        # Penyimpanan tujuan: ID tak dikenal turun ke bawaan; konteks
        # dipasang supaya validasi folder membaca akun yang benar.
        sid = (
            penyimpanan_id.strip()
            if penyimpanan.sah(penyimpanan_id.strip())
            else penyimpanan.bawaan_id()
        )
        penyimpanan.pasang(sid)
        folder_id = folder_id.strip()
        folder_nama = ""
        if folder_id and not simpanan.id_valid(folder_id):
            # ID folder tak berpola ID Drive = karangan/salah ketik
            # (issue #32): jangan diteruskan ke job, pakai root saja —
            # dulu job antre normal lalu gagal misterius saat unggah.
            folder_id = ""
        if folder_id:
            # Nama folder dicari dari daftar (cache) supaya job menyimpan
            # id + nama. ID berpola sah tapi TIDAK ada di daftar folder
            # berarti foldernya tidak ada → turunkan ke root juga.
            # Daftar gagal dimuat (API bermasalah) = tidak bisa
            # memverifikasi, ID diteruskan apa adanya seperti dulu.
            try:
                ketemu = False
                for f in await simpanan.daftar_folder():
                    if f["id"] == folder_id:
                        folder_nama = f["name"]
                        ketemu = True
                        break
                if not ketemu:
                    folder_id = ""
            except Exception:
                folder_nama = ""
        await jobs.tambah_async(
            url, nama_file, folder_id, folder_nama, penyimpanan_id=sid
        )
    return RedirectResponse("/", status_code=303)


@app.get("/api/folder")
async def api_folder(request: Request, s: str = ""):
    """Daftar folder satu penyimpanan sebagai JSON — dipakai pemilih
    penyimpanan di lembar tambah untuk mengisi ulang dropdown folder
    tanpa memuat ulang halaman."""
    if not sudah_login(request):
        return JSONResponse({"folder": []}, status_code=403)
    sid = s.strip() if penyimpanan.sah(s.strip()) else (
        penyimpanan.bawaan_id()
    )
    penyimpanan.pasang(sid)
    try:
        data = await simpanan.daftar_folder()
    except Exception:
        data = []
    return JSONResponse(
        {"folder": [{"id": f["id"], "name": f["name"]} for f in data]}
    )


_SVG_STRIP_AKTIF = _SVG_TAB_UNDUH
_SVG_STRIP_SELESAI = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M4.5 12.5l5 5L19.5 6.5'/></svg>"
)
_SVG_STRIP_GAGAL = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M10.3 4.1L2.6 17.5A2 2 0 0 0 4.3 20.5h15.4a2 2 0 0 0 "
    "1.7-3L13.7 4.1a2 2 0 0 0-3.4 0z'/>"
    "<path d='M12 9.5V14M12 17.2h.01'/></svg>"
)


_SARING_STATUS = {
    "aktif": ("antre", "jalan"),
    "selesai": ("selesai",),
    "gagal": ("gagal",),
}


def _strip_ringkasan(daftar: list, saring: str = "") -> str:
    """Strip kategori (pola .cat-strip acuan) sebagai PENYARING
    beneran: tiap sel adalah tautan ?status=…; sel yang sedang aktif
    berkeadaan .on dan menautkan kembali ke '/' — ketuk sel terpilih
    sekali lagi = kembali ke semua, persis perilaku strip acuan.
    Angka selalu jumlah seluruh daftar, bukan hasil saringan."""
    aktif = sum(1 for j in daftar if j.status in ("antre", "jalan"))
    selesai = sum(1 for j in daftar if j.status == "selesai")
    gagal = sum(1 for j in daftar if j.status == "gagal")
    sel = (
        ("aktif", "t-active", _SVG_STRIP_AKTIF, aktif, "Aktif"),
        ("selesai", "t-done", _SVG_STRIP_SELESAI, selesai, "Selesai"),
        ("gagal", "t-attention", _SVG_STRIP_GAGAL, gagal, "Gagal"),
    )
    isi = []
    for i, (kunci, kelas, svg, angka, label) in enumerate(sel):
        if i:
            isi.append("<span class='cat-div'></span>")
        menyala = " on" if saring == kunci else ""
        tautan = "/" if saring == kunci else f"/?status={kunci}"
        isi.append(
            f"<a class='cat-cell{menyala}' href='{tautan}'>"
            f"<span class='cat-tile {kelas}'>{svg}</span>"
            f"<span class='cat-txt'>"
            f"<span class='cat-num'>{angka}</span>"
            f"<span class='cat-lbl'>{label}</span></span></a>"
        )
    return (
        "<div id='filtersSticky'><div class='cat-strip'>"
        + "".join(isi) + "</div></div>"
    )


def _lembar_tambah(
    opsi_html: str, catatan_folder: str, penyimpanan_html: str = ""
) -> str:
    """FAB + bottom sheet formulir tambah unduhan (pola .fab/.sheet/
    .add-sheet acuan). JS sebaris kecil hanya membuka/menutup sheet;
    tanpa JS, <noscript> menampilkan sheet sebagai blok biasa."""
    return (
        "<button id='fabTambah' class='fab' type='button' "
        "title='Tambah unduhan' aria-label='Tambah unduhan'>"
        f"{_SVG_TAMBAH}</button>"
        "<div id='lembarTambah' class='sheet hidden'>"
        "<form class='sheet-box add-sheet' method='post' action='/tambah'>"
        "<div class='add-title-row'>"
        f"<span class='add-title-ico'>{_SVG_UNDUH}</span>"
        "<div class='sheet-title'>Tambah unduhan</div>"
        "<button id='tutupLembar' type='button' class='sheet-close' "
        f"title='Tutup' aria-label='Tutup'>{_SVG_TUTUP}</button></div>"
        "<textarea id='url' name='url' rows='2' required "
        "aria-label='URL file' "
        "placeholder='URL file atau tautan video (https://…)'></textarea>"
        + penyimpanan_html
        + "<select name='folder_id' id='folderTujuan' "
        "aria-label='Folder tujuan'>"
        + opsi_html
        + "</select>"
        + catatan_folder
        + "<button id='togelLanjutan' type='button' class='adv-toggle' "
        "aria-expanded='false' aria-controls='bagianLanjutan'>"
        "Opsi lanjutan</button>"
        "<div id='bagianLanjutan' class='adv-section hidden'>"
        "<input type='text' name='nama_file' "
        "aria-label='Nama file (opsional)' "
        "placeholder='Nama file (opsional — kosongkan = deteksi "
        "otomatis)'></div>"
        "<div class='form-row'>"
        "<button type='submit' class='btn-main'>Unduh ke Drive</button>"
        "<button id='batalLembar' type='button' class='btn-ghost'>"
        "Batal</button></div>"
        "<p class='kecil'>Server mengunduh file secara streaming lalu "
        "mengunggahnya ke Drive — file besar tidak ditampung di disk. "
        "Tautan video juga didukung (YouTube, TikTok, Instagram, "
        "Facebook, X, dan lain-lain): server mengambil videonya "
        "maks 1080p lalu mengunggahnya ke Drive. Nama file dideteksi "
        "otomatis dari server sumber (untuk video: dari judulnya) "
        "bila kolom nama dikosongkan.</p>"
        "</form></div>"
        "<noscript><style>"
        ".sheet{position:static;background:none;backdrop-filter:none;"
        "-webkit-backdrop-filter:none;display:flex}"
        ".sheet-box{border-radius:18px;box-shadow:var(--shadow)}"
        ".fab{display:none!important}"
        "</style></noscript>"
        "<script>(function(){"
        "var s=document.getElementById('lembarTambah');if(!s)return;"
        "function buka(){s.classList.remove('hidden')}"
        "function tutup(){s.classList.add('hidden')}"
        "var f=document.getElementById('fabTambah');"
        "if(f)f.addEventListener('click',buka);"
        "var t=document.getElementById('tutupLembar');"
        "if(t)t.addEventListener('click',tutup);"
        "var b=document.getElementById('batalLembar');"
        "if(b)b.addEventListener('click',tutup);"
        "var c=document.getElementById('ctaTambah');"
        "if(c)c.addEventListener('click',buka);"
        "var tg=document.getElementById('togelLanjutan'),"
        "av=document.getElementById('bagianLanjutan');"
        "if(tg&&av)tg.addEventListener('click',function(){"
        "var buka2=av.classList.toggle('hidden')===false;"
        "tg.setAttribute('aria-expanded',buka2?'true':'false')});"
        "s.addEventListener('click',function(e){"
        "if(e.target===s)tutup()});"
        # Pilihan folder tujuan TERKUNCI lintas refresh: simpan ke
        # localStorage tiap pengguna mengganti select, pulihkan saat
        # halaman dimuat (hanya bila foldernya masih ada di daftar
        # opsi). localStorage kosong/gagal → pilihan awal dari server
        # tetap berlaku seperti sebelumnya.
        "var sel=document.getElementById('folderTujuan');"
        "if(sel){try{var simpan=localStorage.getItem('tcd_folder');"
        "if(simpan!==null){for(var i=0;i<sel.options.length;i++){"
        "if(sel.options[i].value===simpan){sel.selectedIndex=i;"
        "break}}}}catch(e){}"
        "sel.addEventListener('change',function(){"
        "try{localStorage.setItem('tcd_folder',sel.value);"
        "var ps=document.getElementById('penyimpananTujuan');"
        "if(ps)localStorage.setItem('tcd_folder_'+ps.value,sel.value);"
        "}catch(e){}});}"
        "var ps=document.getElementById('penyimpananTujuan');"
        "if(ps&&ps.tagName==='SELECT'&&sel){"
        "function pulihFolder(){try{"
        "var kunci='tcd_folder_'+ps.value;"
        "var v=localStorage.getItem(kunci);"
        "if(v===null&&ps.value===ps.getAttribute('data-bawaan'))"
        "v=localStorage.getItem('tcd_folder');"
        "if(v!==null){for(var i=0;i<sel.options.length;i++){"
        "if(sel.options[i].value===v){sel.selectedIndex=i;break}}}}"
        "catch(e){}}"
        "ps.addEventListener('change',function(){"
        "try{localStorage.setItem('tcd_penyimpanan',ps.value)}"
        "catch(e){}"
        "sel.innerHTML='';var ro=document.createElement('option');"
        "ro.value='';ro.textContent='Root My Drive';"
        "sel.appendChild(ro);"
        "fetch('/api/folder?s='+encodeURIComponent(ps.value))"
        ".then(function(r){return r.json()})"
        ".then(function(d){(d.folder||[]).forEach(function(f){"
        "var o=document.createElement('option');o.value=f.id;"
        "o.textContent=f.name;sel.appendChild(o)});pulihFolder()})"
        ".catch(function(){});});"
        "try{var sp=localStorage.getItem('tcd_penyimpanan');"
        "if(sp){for(var j=0;j<ps.options.length;j++){"
        "if(ps.options[j].value===sp){ps.selectedIndex=j;break}}}}"
        "catch(e){}"
        "if(ps.value!==ps.getAttribute('data-terpilih')){"
        "ps.dispatchEvent(new Event('change'))}else{pulihFolder()}}"
        "else if(ps){try{"
        "var sp2=localStorage.getItem('tcd_penyimpanan');"
        "if(sp2)ps.value=sp2;}catch(e){}}"
        "})();</script>"
    )


@app.get("/", response_class=HTMLResponse)
async def beranda(request: Request):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)

    bagian = [kartu_peringatan_sandi()]

    # Multi-drive: konteks = penyimpanan bawaan; pemilih penyimpanan
    # di lembar tambah hanya tampil sebagai <select> bila ada lebih
    # dari satu penyimpanan (satu-satunya → input tersembunyi).
    daftar_simpan = penyimpanan.daftar()
    id_simpan = penyimpanan.bawaan_id()
    penyimpanan.pasang(id_simpan)
    if len(daftar_simpan) > 1:
        opsi_simpan = "".join(
            f"<option value='{html.escape(p['id'])}'"
            f"{' selected' if p['id'] == id_simpan else ''}>"
            f"{html.escape(p['label'])}</option>"
            for p in daftar_simpan
        )
        penyimpanan_html = (
            "<select name='penyimpanan_id' id='penyimpananTujuan' "
            f"data-bawaan='{html.escape(id_simpan)}' "
            f"data-terpilih='{html.escape(id_simpan)}' "
            "aria-label='Penyimpanan tujuan'>"
            + opsi_simpan + "</select>"
        )
    elif daftar_simpan:
        penyimpanan_html = (
            "<input type='hidden' name='penyimpanan_id' "
            "id='penyimpananTujuan' "
            f"value='{html.escape(daftar_simpan[0]['id'])}'>"
        )
    else:
        penyimpanan_html = ""

    # Status Google Drive + daftar folder untuk dropdown tujuan.
    folder_tersedia: list[dict] = []
    folder_gagal = False
    if simpanan.terhubung():
        try:
            folder_tersedia = await simpanan.daftar_folder()
        except Exception:
            folder_gagal = True
    else:
        bagian.append(kartu_drive_belum_terhubung())

    # Opsi dropdown folder tujuan (di dalam sheet tambah unduhan)
    bawaan = simpanan.folder_id()  # env DRIVE_FOLDER_ID = pilihan awal
    opsi = [
        f"<option value=''{'' if bawaan else ' selected'}>"
        "Root My Drive</option>"
    ]
    for f in folder_tersedia:
        terpilih = " selected" if f["id"] == bawaan else ""
        opsi.append(
            f"<option value='{html.escape(f['id'])}'{terpilih}>"
            f"{html.escape(f['name'])}</option>"
        )
    if folder_gagal:
        catatan_folder = (
            "<p class='kecil'>Daftar folder gagal dimuat — sementara "
            "hanya Root My Drive yang bisa dipilih.</p>"
        )
    elif not simpanan.terhubung():
        catatan_folder = (
            "<p class='kecil'>Daftar folder belum bisa dimuat karena "
            "Google Drive belum terhubung.</p>"
        )
    else:
        catatan_folder = ""

    # Daftar job: strip kategori penyaring + ul.list (pola acuan),
    # atau .empty. Saringan dari ?status=aktif|selesai|gagal.
    saring = request.query_params.get("status", "")
    if saring not in _SARING_STATUS:
        saring = ""
    daftar = sorted(jobs.DAFTAR.values(), key=lambda j: j.dibuat, reverse=True)
    ada_aktif = any(j.status in ("antre", "jalan") for j in daftar)
    if daftar:
        bagian.append(_strip_ringkasan(daftar, saring))
        bagian.append(f"<div class='menu-row'>{_menu_html()}</div>")
        tampil = [
            j for j in daftar
            if not saring or j.status in _SARING_STATUS[saring]
        ]
        if tampil:
            isi_job, _ = kartu_job(tampil)
            bagian.append("<ul class='list'>" + isi_job + "</ul>")
        else:
            bagian.append(
                "<div class='empty'>"
                f"<div class='ico'>{_SVG_KOSONG_CARI}</div>"
                "<div class='t'>Tidak ada unduhan pada saringan "
                "ini</div>"
                "<div class='s'>Coba pilih kategori lain, atau ketuk "
                "kategori yang aktif sekali lagi untuk menampilkan "
                "semua.</div></div>"
            )
        bagian.append(
            "<p class='kecil'>Daftar tersimpan di memori server "
            "saja — restart Koyeb mengosongkannya (file di Drive tidak "
            "ikut hilang).</p>"
        )
    else:
        bagian.append(f"<div class='menu-row'>{_menu_html()}</div>")
        bagian.append(
            "<div class='empty'>"
            f"<div class='ico'>{_SVG_KOSONG_UNDUH}</div>"
            "<div class='t'>Belum ada unduhan</div>"
            "<div class='s'>Tempel tautan file — server akan "
            "mengunduhnya lalu mengunggahnya ke Google Drive.</div>"
            "<div class='cta'><button class='pill primary' "
            "id='ctaTambah' type='button'>Tambah Unduh</button></div>"
            "</div>"
        )

    # Segarkan otomatis hanya saat ada job yang masih berjalan.
    refresh = "<meta http-equiv='refresh' content='3'>" if ada_aktif else ""
    return halaman(
        "Tasirin Cloud Download", "".join(bagian), refresh,
        navigasi="unduh",
        fab_sheet=_lembar_tambah(
            "".join(opsi), catatan_folder, penyimpanan_html
        ),
        menu_oleh_isi=True,
    )


# ---------- File Manager ----------

def _ke_files(
    folder: str, pesan: str, s: str = ""
) -> RedirectResponse:
    """Redirect ke File Manager dengan folder + pesan yang ter-encode
    (+ id penyimpanan aktif supaya File Manager tidak melompat akun)."""
    params = []
    if s:
        params.append(f"s={quote(s)}")
    if folder:
        params.append(f"folder={quote(folder)}")
    if pesan:
        params.append(f"pesan={quote(pesan)}")
    url = "/files" + ("?" + "&".join(params) if params else "")
    return RedirectResponse(url, status_code=303)


def _sid_dari(s: str) -> str:
    """Resolusi id penyimpanan dari masukan pengguna: ID yang tidak
    dikenal turun ke penyimpanan bawaan."""
    s = (s or "").strip()
    return s if penyimpanan.sah(s) else penyimpanan.bawaan_id()


# Sheet aksi per baris File Manager (pola fsSheet acuan: .sheet/
# .sheet-box/.sheet-title/.sheet-list/.sheet-cancel). Isi daftar aksi
# dibangun JS dari atribut data tombol .fs-more-btn tiap baris; aksi
# yang tampil hanya yang memang didukung server: Unduh (berkas),
# Ekstrak arsip (format didukung), Pindahkan ke sampah (semua entri).
_LEMBAR_FS = (
    "<div id='lembarFs' class='sheet hidden'>"
    "<div class='sheet-box'>"
    "<div class='sheet-title' id='judulFs'></div>"
    "<div class='sheet-list' id='daftarFs'></div>"
    "<button id='batalFs' type='button' class='sheet-cancel'>"
    "Batal</button></div></div>"
)

# Definisi TUNGGAL kirimForm sebagai global window (issue #34): dulu
# fungsi ini diduplikasi persis di _SKRIP_FS dan _skrip_fs2 — keduanya
# IIFE terpisah, jadi tidak bisa saling memakai. Kini satu definisi
# global yang dicetak sekali di halaman /files sebelum kedua skrip
# itu; pemanggilan kirimForm(...) di dalam IIFE naik ke global ini.
_JS_KIRIM_FORM = (
    "<script>window.kirimForm=function(action,fields){"
    "if(window.PENYIMPANAN_ID&&!fields.s)"
    "fields.s=window.PENYIMPANAN_ID;"
    "var f=document.createElement('form');"
    "f.method='post';f.action=action;"
    "for(var k in fields){var i=document.createElement('input');"
    "i.type='hidden';i.name=k;i.value=fields[k];f.appendChild(i)}"
    "document.body.appendChild(f);f.submit()};</script>"
)

_SKRIP_FS = (
    "<script>(function(){"
    "var lembar=document.getElementById('lembarFs');if(!lembar)return;"
    "var judul=document.getElementById('judulFs'),"
    "daftar=document.getElementById('daftarFs');"
    f"var IKON_UNDUH={_SVG_AKSI_UNDUH!r},"
    f"IKON_ARSIP={_SVG_FS_ARC!r},"
    f"IKON_SALIN={_SVG_AKSI_SALIN!r},"
    f"IKON_PINDAH={_SVG_AKSI_PINDAH!r},"
    f"IKON_SAMPAH={_SVG_AKSI_SAMPAH!r};"
    "function tutup(){lembar.classList.add('hidden')}"
    "function buatTombol(ikon,label,bahaya,fn){"
    "var b=document.createElement('button');b.type='button';"
    "if(bahaya)b.className='danger';"
    "b.innerHTML='<span class=\"btn-ico\">'+ikon+'</span><span></span>';"
    "b.querySelector('span:last-child').textContent=label;"
    "b.addEventListener('click',function(){tutup();fn()});"
    "daftar.appendChild(b)}"
    "var semua=document.querySelectorAll('.fs-more-btn');"
    "for(var n=0;n<semua.length;n++){(function(btn){"
    "btn.addEventListener('click',function(){"
    "judul.textContent=btn.getAttribute('data-nama')||'';"
    "daftar.innerHTML='';"
    "var id=btn.getAttribute('data-id'),"
    "folder=btn.getAttribute('data-folder')||'',"
    "unduh=btn.getAttribute('data-unduh'),"
    "ekstrak=btn.getAttribute('data-ekstrak');"
    "if(unduh)buatTombol(IKON_UNDUH,'Unduh',false,function(){"
    "window.open(unduh,'_blank','noopener')});"
    "if(ekstrak)buatTombol(IKON_ARSIP,'Ekstrak arsip',false,function(){"
    "kirimForm('/files/ekstrak',{file_id:id,folder:folder})});"
    "buatTombol(IKON_SALIN,'Salin…',false,function(){"
    "if(window.fsPilihFolder)window.fsPilihFolder('salin',id)});"
    "buatTombol(IKON_PINDAH,'Pindah…',false,function(){"
    "if(window.fsPilihFolder)window.fsPilihFolder('pindah',id)});"
    "buatTombol(IKON_SAMPAH,'Pindahkan ke sampah',true,function(){"
    "if(confirm('Pindahkan berkas ini ke sampah Drive? Berkas masih "
    "bisa dipulihkan dari sampah.'))"
    "kirimForm('/files/hapus',{file_id:id,folder:folder})});"
    "lembar.classList.remove('hidden')});"
    "})(semua[n])}"
    "var batal=document.getElementById('batalFs');"
    "if(batal)batal.addEventListener('click',tutup);"
    "lembar.addEventListener('click',function(e){"
    "if(e.target===lembar)tutup()});"
    "})();</script>"
)


# Item menu titik-tiga khusus File Manager (v0.12.0): "Folder baru"
# membuka sheet folder baru; "Pilih banyak" mengalihkan mode batch.
# Keduanya digerakkan JS di _skrip_fs2 — tanpa JS tombolnya diam saja
# dan menu lain tetap jalan.
_MENU_FS = (
    "<button id='fsMenuFolderBaru' type='button'>Folder baru</button>"
    "<button id='fsMenuPilih' type='button'>Pilih banyak</button>"
)


def _lembar_pilih_folder(daftar: list[dict]) -> str:
    """Sheet pilih folder tujuan untuk aksi Salin/Pindah — dipakai
    sheet aksi per baris maupun bilah batch (pola .sheet acuan).
    Pilihan: tombol Root My Drive + semua folder Drive (datar, dari
    simpanan.daftar_folder — tanpa pohon). Ketukan mengirim POST
    /files/aksi lewat JS (_skrip_fs2) dengan aksi + ids yang berlaku.
    """
    tombol = [
        "<button type='button' data-tujuan=''>"
        f"<span class='btn-ico'>{_SVG_FS_DIR}</span>"
        "<span>Root My Drive</span></button>"
    ]
    for f in daftar:
        tombol.append(
            "<button type='button' "
            f"data-tujuan='{html.escape(f['id'])}'>"
            f"<span class='btn-ico'>{_SVG_FS_DIR}</span>"
            f"<span>{html.escape(f['name'])}</span></button>"
        )
    return (
        "<div id='lembarPilihFolder' class='sheet hidden'>"
        "<div class='sheet-box'>"
        "<div class='sheet-title' id='judulPilihFolder'>"
        "Pilih folder tujuan</div>"
        "<div class='sheet-list' id='daftarPilihFolder'>"
        + "".join(tombol)
        + "</div>"
        "<button id='batalPilihFolder' type='button' "
        "class='sheet-cancel'>Batal</button></div></div>"
    )


def _lembar_folder_baru(folder_id: str, s: str = "") -> str:
    """Sheet buat folder baru di dalam folder yang sedang dibuka
    (pola .sheet/.add-sheet acuan); kirim POST /files/folder-baru."""
    return (
        "<div id='lembarFolderBaru' class='sheet hidden'>"
        "<form class='sheet-box add-sheet' method='post' "
        "action='/files/folder-baru'>"
        "<div class='sheet-title'>Folder baru</div>"
        f"<input type='hidden' name='induk' "
        f"value='{html.escape(folder_id)}'>"
        f"<input type='hidden' name='s' value='{html.escape(s)}'>"
        "<input type='text' name='nama' required maxlength='100' "
        "aria-label='Nama folder' placeholder='Nama folder'>"
        "<div class='form-row'>"
        "<button type='submit' class='btn-main'>Buat folder</button>"
        "<button id='batalFolderBaru' type='button' class='btn-ghost'>"
        "Batal</button></div>"
        "</form></div>"
    )


# Bilah batch multi-seleksi (pola .fs-batch acuan): hitungan + total
# ukuran pilihan, Pilih semua, Pindah, Salin, Hapus (danger), × batal.
_BILAH_BATCH = (
    "<div id='fsBatch' class='fs-batch batch-hide'>"
    "<span class='fs-batch-count-box'><b id='fsBatchCount'></b>"
    "<span id='fsBatchSize'></span></span>"
    "<button id='fsBatchAll' type='button'>Pilih semua</button>"
    f"<button id='fsBatchMove' type='button'>"
    f"<span class='btn-ico'>{_SVG_AKSI_PINDAH}</span>Pindah</button>"
    f"<button id='fsBatchCopy' type='button'>"
    f"<span class='btn-ico'>{_SVG_AKSI_SALIN}</span>Salin</button>"
    f"<button id='fsBatchDelete' type='button' class='danger'>"
    f"<span class='btn-ico'>{_SVG_AKSI_SAMPAH}</span>Hapus</button>"
    "<button id='fsBatchCancel' type='button' class='fs-batch-close' "
    "title='Batal memilih' aria-label='Batal memilih'>"
    f"{_SVG_TUTUP_X}</button>"
    "</div>"
)


def _skrip_fs2(folder_id: str) -> str:
    """JS File Manager bagian 2 (v0.12.0): sheet pilih folder (global
    fsPilihFolder yang dipanggil sheet aksi per baris), sheet folder
    baru dari menu titik-tiga, dan mode batch multi-seleksi. INDUK =
    folder yang sedang dibuka, untuk field induk POST /files/aksi."""
    return (
        "<script>(function(){"
        f"var INDUK={folder_id!r};"
        "function tutupMenu(){var m=document.getElementById('menuMore');"
        "if(m)m.classList.add('hidden');"
        "var l=document.getElementById('latarMenu');"
        "if(l)l.classList.remove('show');"
        "var b=document.getElementById('tombolMore');"
        "if(b)b.setAttribute('aria-expanded','false')}"
        # --- Sheet pilih folder (Salin/Pindah) ---
        "var lp=document.getElementById('lembarPilihFolder'),"
        "judulP=document.getElementById('judulPilihFolder'),"
        "aksiAktif='',idsAktif='';"
        "window.fsPilihFolder=function(aksi,ids){"
        "aksiAktif=aksi;idsAktif=ids;"
        "if(judulP)judulP.textContent="
        "(aksi==='salin'?'Salin ke…':'Pindahkan ke…');"
        "if(lp)lp.classList.remove('hidden')};"
        "if(lp){"
        "document.getElementById('daftarPilihFolder')"
        ".addEventListener('click',function(e){"
        "var b=e.target.closest('button[data-tujuan]');if(!b)return;"
        "var tujuan=b.getAttribute('data-tujuan')||'';"
        "lp.classList.add('hidden');"
        "kirimForm('/files/aksi',{aksi:aksiAktif,ids:idsAktif,"
        "tujuan:tujuan,induk:INDUK})});"
        "var bp=document.getElementById('batalPilihFolder');"
        "if(bp)bp.addEventListener('click',function(){"
        "lp.classList.add('hidden')});"
        "lp.addEventListener('click',function(e){"
        "if(e.target===lp)lp.classList.add('hidden')})}"
        # --- Sheet folder baru dari menu titik-tiga ---
        "var lb=document.getElementById('lembarFolderBaru');"
        "var mb=document.getElementById('fsMenuFolderBaru');"
        "if(mb)mb.addEventListener('click',function(){tutupMenu();"
        "if(lb)lb.classList.remove('hidden')});"
        "var bb=document.getElementById('batalFolderBaru');"
        "if(bb)bb.addEventListener('click',function(){"
        "if(lb)lb.classList.add('hidden')});"
        "if(lb)lb.addEventListener('click',function(e){"
        "if(e.target===lb)lb.classList.add('hidden')});"
        # --- Mode batch multi-seleksi ---
        "var daftar=document.querySelector('.fs-list'),"
        "bilah=document.getElementById('fsBatch'),"
        "hitung=document.getElementById('fsBatchCount'),"
        "ukuranEl=document.getElementById('fsBatchSize');"
        "function fmt(n){var u=['B','KB','MB','GB','TB'],i=0;"
        "while(n>=1024&&i<u.length-1){n/=1024;i++}"
        "return (i===0?Math.round(n):n.toFixed(1))+' '+u[i]}"
        "function terpilih(){var hasil=[];"
        "if(!daftar)return hasil;"
        "var cs=daftar.querySelectorAll('.fs-check.on');"
        "for(var i=0;i<cs.length;i++){"
        "var baris=cs[i].closest('.fs-row');"
        "hasil.push({id:baris.getAttribute('data-id'),"
        "ukuran:parseInt(baris.getAttribute('data-ukuran')||'0',10)})}"
        "return hasil}"
        "function segarkan(){var t=terpilih(),total=0;"
        "for(var i=0;i<t.length;i++)total+=t[i].ukuran;"
        "if(hitung)hitung.textContent=t.length+' dipilih';"
        "if(ukuranEl)ukuranEl.textContent=t.length?fmt(total):''}"
        "function keluarBatch(){if(daftar)"
        "daftar.classList.remove('batch-on');"
        "if(bilah)bilah.classList.add('batch-hide');"
        "var cs=document.querySelectorAll('.fs-check.on');"
        "for(var i=0;i<cs.length;i++)cs[i].classList.remove('on');"
        "segarkan()}"
        "var mp=document.getElementById('fsMenuPilih');"
        "if(mp)mp.addEventListener('click',function(){tutupMenu();"
        "if(!daftar)return;daftar.classList.add('batch-on');"
        "if(bilah)bilah.classList.remove('batch-hide');segarkan()});"
        "if(daftar)daftar.addEventListener('click',function(e){"
        "var c=e.target.closest('.fs-check');if(!c)return;"
        "c.classList.toggle('on');segarkan()});"
        "function ikat(id,fn){var b=document.getElementById(id);"
        "if(b)b.addEventListener('click',fn)}"
        "ikat('fsBatchAll',function(){if(!daftar)return;"
        "var cs=daftar.querySelectorAll('.fs-check');"
        "for(var i=0;i<cs.length;i++)cs[i].classList.add('on');"
        "segarkan()});"
        "ikat('fsBatchCancel',keluarBatch);"
        "ikat('fsBatchMove',function(){var t=terpilih();"
        "if(!t.length)return;window.fsPilihFolder('pindah',"
        "t.map(function(x){return x.id}).join(','))});"
        "ikat('fsBatchCopy',function(){var t=terpilih();"
        "if(!t.length)return;window.fsPilihFolder('salin',"
        "t.map(function(x){return x.id}).join(','))});"
        "ikat('fsBatchDelete',function(){var t=terpilih();"
        "if(!t.length)return;"
        "if(confirm('Pindahkan '+t.length+' item ke sampah Drive? '"
        "+'Item masih bisa dipulihkan dari sampah.'))"
        "kirimForm('/files/aksi',{aksi:'hapus',"
        "ids:t.map(function(x){return x.id}).join(','),induk:INDUK})});"
        "})();</script>"
    )


@app.get("/files", response_class=HTMLResponse)
async def file_manager(
    request: Request, folder: str = "", pesan: str = "", s: str = ""
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    # Penyimpanan aktif halaman ini (multi-drive): semua panggilan
    # drive di bawah berjalan pada akun ini.
    sid = _sid_dari(s)
    penyimpanan.pasang(sid)
    daftar_simpan = penyimpanan.daftar()

    bagian = [kartu_peringatan_sandi()]
    if pesan:
        bagian.append(
            f"<div class='kartu info'>{html.escape(pesan)}</div>"
        )

    if not simpanan.terhubung():
        bagian.append(kartu_drive_belum_terhubung())
        return halaman(
            "File Manager — Tasirin Cloud Download",
            "".join(bagian), navigasi="files",
        )

    folder_id = folder.strip()
    if folder_id and not simpanan.id_valid(folder_id):
        folder_id = ""

    # Validasi folder tujuan ke API + bangun rantai breadcrumb ke root.
    rantai: list[tuple[str, str]] = []  # dari root menuju folder ini
    if folder_id:
        try:
            info = await simpanan.ambil_info_folder_cache(folder_id)
            if info.get("mimeType") != simpanan.MIME_FOLDER:
                raise ValueError("bukan folder")
            rantai.append((info["id"], info.get("name", "")))
            induk = (info.get("parents") or [""])[0]
            jaga = 0
            while induk and jaga < 10:
                info_induk = await simpanan.ambil_info_folder_cache(induk)
                rantai.append((info_induk["id"], info_induk.get("name", "")))
                induk = (info_induk.get("parents") or [""])[0]
                jaga += 1
            rantai.reverse()
        except Exception:
            return _ke_files(
                "", "Folder tidak ditemukan atau tidak bisa dibuka."
            )

    # Breadcrumb lengket (pola .fs-sticky/.fs-path/.fs-crumb acuan)
    remah = []
    kelas_root = "fs-crumb on" if not rantai else "fs-crumb"
    remah.append(
        f"<a class='{kelas_root}' href='/files?s={sid}'>My Drive</a>"
    )
    for i, (fid, fnama) in enumerate(rantai):
        remah.append("<span class='fs-crumb-sep'>›</span>")
        kelas = "fs-crumb on" if i == len(rantai) - 1 else "fs-crumb"
        remah.append(
            f"<a class='{kelas}' "
            f"href='/files?s={sid}&folder={html.escape(fid)}'>"
            f"{html.escape(fnama)}</a>"
        )
    bagian.append(
        "<div class='fs-sticky'><div class='fs-pathrow'>"
        "<div class='fs-path'>" + "".join(remah) + "</div></div></div>"
    )
    # Menu titik-tiga tepat DI BAWAH bar breadcrumb (permintaan owner
    # v0.12.2) — halaman() tidak menyisipkan baris menu lagi di sini.
    bagian.append(f"<div class='menu-row'>{_menu_html(_MENU_FS)}</div>")
    if len(daftar_simpan) > 1:
        opsi_simpan = "".join(
            f"<option value='{html.escape(p['id'])}'"
            f"{' selected' if p['id'] == sid else ''}>"
            f"{html.escape(p['label'])}</option>"
            for p in daftar_simpan
        )
        bagian.append(
            "<div class='menu-row'><label class='kecil'>Penyimpanan "
            "<select id='pilihSimpanFiles' "
            'onchange="location.href=\'/files?s=\'+this.value">'
            + opsi_simpan + "</select></label></div>"
        )

    try:
        isi = await simpanan.daftar_isi_folder(folder_id)
    except Exception as e:
        bagian.append(
            "<p><span class='gagal'>Isi folder gagal dimuat: "
            f"{html.escape(str(e))}</span></p>"
        )
        return halaman(
            "File Manager — Tasirin Cloud Download",
            "".join(bagian), navigasi="files", menu_oleh_isi=True,
        )

    # Daftar semua folder untuk sheet pilih tujuan Salin/Pindah;
    # gagal memuatnya tidak menghalangi jelajah (sheet tinggal Root).
    try:
        semua_folder = await simpanan.daftar_folder()
    except Exception:
        semua_folder = []

    bagian.append(
        "<div class='page-head'>"
        f"<span class='count'>{len(isi)} item</span></div>"
    )

    if not isi:
        bagian.append(
            "<div class='empty'>"
            f"<div class='ico'>{_SVG_KOSONG_FOLDER}</div>"
            "<div class='t'>Folder ini kosong.</div>"
            "<div class='s'>Belum ada berkas atau folder di dalam "
            "folder ini.</div></div>"
        )
    else:
        potongan = []
        for entri in isi:
            ikon, kelas_ikon = _ikon_fs(entri)
            nama_esc = html.escape(entri["name"])
            meta = []
            if not entri["folder"] and entri["size"] is not None:
                meta.append(format_ukuran(entri["size"]))
            tgl = format_tanggal(entri["modifiedTime"])
            if tgl:
                meta.append(tgl)
            meta_teks = " · ".join(meta)
            meta_html = (
                f"<div class='fs-meta'>{html.escape(meta_teks)}</div>"
                if meta_teks else ""
            )

            catatan_format = ""
            data_unduh = ""
            data_ekstrak = ""
            putar = ""
            if entri["folder"]:
                nama_teks = (
                    f"<a href='/files?s={sid}&folder="
                    f"{html.escape(entri['id'])}'>"
                    f"{nama_esc}</a>"
                )
            else:
                nama_teks = nama_esc
                if ekstrak.format_didukung(entri["name"]):
                    data_ekstrak = "1"
                elif ekstrak.arsip_dikenal(entri["name"]):
                    catatan_format = (
                        "<div class='fs-meta'>format arsip belum "
                        "didukung (yang bisa: .zip, .tar, .tar.gz, "
                        ".tgz, .rar, .7z)</div>"
                    )
                tautan_unduh = entri["webContentLink"] or (
                    "https://drive.google.com/uc?id="
                    f"{entri['id']}&export=download"
                    if penyimpanan.jenis_aktif() == "gdrive"
                    else entri["webViewLink"]
                )
                data_unduh = html.escape(tautan_unduh)
                if str(entri.get("mimeType", "")).startswith("video/"):
                    putar = (
                        f"<a class='fs-stream-btn' "
                        f"href='/galeri?tonton="
                        f"{html.escape(entri['id'])}&s={sid}' "
                        f"title='Putar' "
                        f"aria-label='Putar video'>{_SVG_AKSI_PUTAR}</a>"
                    )
            # Satu tombol aksi per baris (pola .fs-more-btn acuan)
            # membuka sheet aksi; datanya dibawa atribut data-*.
            tombol = (
                "<button class='fs-more-btn' type='button' title='Aksi' "
                "aria-label='Aksi berkas' "
                f"data-nama='{nama_esc}' "
                f"data-id='{html.escape(entri['id'])}' "
                f"data-folder='{html.escape(folder_id)}' "
                f"data-unduh='{data_unduh}' "
                f"data-ekstrak='{data_ekstrak}'>"
                f"{_SVG_MENU_BARIS}</button>"
            )
            ukuran_data = (
                entri["size"] if entri["size"] is not None else 0
            )
            potongan.append(
                f"<div class='fs-row{' fs-dir' if entri['folder'] else ''}' "
                f"data-id='{html.escape(entri['id'])}' "
                f"data-ukuran='{ukuran_data}'>"
                "<button class='fs-check' type='button' "
                "aria-label='Pilih item'></button>"
                f"<span class='fs-ico {kelas_ikon}'>{ikon}</span>"
                f"<div class='fs-main'><div class='fs-name'>"
                f"{nama_teks}</div>"
                f"{meta_html}{catatan_format}</div>"
                f"{putar}{tombol}</div>"
            )
        bagian.append(
            "<div class='fs-list'>" + "".join(potongan) + "</div>"
        )
        bagian.append(_LEMBAR_FS)
        bagian.append(_SKRIP_FS)

    # Komponen operasi berkas v0.12.0: sheet pilih folder, sheet
    # folder baru, bilah batch, dan JS-nya — tampil di folder kosong
    # maupun berisi (Folder baru tetap berguna di folder kosong).
    bagian.append(
        f"<script>window.PENYIMPANAN_ID='{sid}'</script>"
    )
    bagian.append(_JS_KIRIM_FORM)
    bagian.append(_lembar_pilih_folder(semua_folder))
    bagian.append(_lembar_folder_baru(folder_id, sid))
    bagian.append(_BILAH_BATCH)
    bagian.append(_skrip_fs2(folder_id))

    # Job ekstrak yang sedang berjalan juga tampil di sini.
    daftar = sorted(jobs.DAFTAR.values(), key=lambda j: j.dibuat, reverse=True)
    daftar_ekstrak = [j for j in daftar if j.jenis == "ekstrak"]
    if daftar_ekstrak:
        isi_job, ada_aktif = kartu_job(daftar_ekstrak)
        bagian.append(
            "<h2>Tugas ekstrak</h2>"
            "<ul class='list'>" + isi_job + "</ul>"
        )
        refresh = "<meta http-equiv='refresh' content='3'>" if ada_aktif else ""
    else:
        refresh = ""
    return halaman(
        "File Manager — Tasirin Cloud Download",
        "".join(bagian), refresh, navigasi="files", menu_oleh_isi=True,
    )


@app.post("/files/ekstrak")
async def files_ekstrak(
    request: Request, file_id: str = Form(...), folder: str = Form(""),
    s: str = Form(""),
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    sid = _sid_dari(s)
    penyimpanan.pasang(sid)
    _ke_files_global = globals()["_ke_files"]

    def _ke_files(folder, pesan, _asli=_ke_files_global, _sid=sid):
        return _asli(folder, pesan, _sid)
    folder = folder.strip()
    if not simpanan.terhubung():
        return _ke_files(folder, "Google Drive belum terhubung.")
    try:
        # Validasi ID ke API: nama + folder induk diambil dari metadata
        # Drive, bukan dari masukan pengguna.
        info = await simpanan.ambil_info_berkas(file_id)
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
    if jobs.ekstrak_aktif(info["id"], sid) is not None:
        return _ke_files(
            folder,
            f"Ekstrak {nama} sudah sedang berjalan — tidak dibuat "
            "duplikat. Pantau statusnya di daftar tugas di bawah.",
        )
    jobs.tambah_ekstrak(info["id"], nama, induk, penyimpanan_id=sid)
    return _ke_files(
        folder,
        f"Ekstrak {nama} dimulai — pantau statusnya di daftar tugas "
        "di bawah atau di halaman Unduh.",
    )


@app.post("/files/hapus")
async def files_hapus(
    request: Request, file_id: str = Form(...), folder: str = Form(""),
    s: str = Form(""),
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    sid = _sid_dari(s)
    penyimpanan.pasang(sid)
    _ke_files_global = globals()["_ke_files"]

    def _ke_files(folder, pesan, _asli=_ke_files_global, _sid=sid):
        return _asli(folder, pesan, _sid)
    folder = folder.strip()
    try:
        info = await simpanan.ambil_info_berkas(file_id)
        await simpanan.pindah_ke_sampah(info["id"])
        pesan = f"“{info.get('name', '')}” dipindahkan ke sampah Drive."
    except Exception as e:
        pesan = f"Gagal memindahkan ke sampah: {e}"
    return _ke_files(folder, pesan)


@app.post("/files/folder-baru")
async def files_folder_baru(
    request: Request, nama: str = Form(""), induk: str = Form(""),
    s: str = Form(""),
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    sid = _sid_dari(s)
    penyimpanan.pasang(sid)
    _ke_files_global = globals()["_ke_files"]

    def _ke_files(folder, pesan, _asli=_ke_files_global, _sid=sid):
        return _asli(folder, pesan, _sid)
    induk = induk.strip()
    if induk and not simpanan.id_valid(induk):
        induk = ""
    # Nama disanitasi: tanpa garis miring, tidak kosong, tidak kepanjangan.
    nama_bersih = nama.strip()
    if (
        not nama_bersih
        or len(nama_bersih) > 100
        or "/" in nama_bersih
        or "\\" in nama_bersih
    ):
        return _ke_files(
            induk,
            "Nama folder tidak valid — pakai nama tanpa garis miring, "
            "maksimal 100 karakter.",
        )
    if not simpanan.terhubung():
        return _ke_files(induk, "Google Drive belum terhubung.")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            token = await simpanan.ambil_access_token(client)
            await simpanan.buat_folder(client, token, nama_bersih, induk)
        pesan = f"Folder “{nama_bersih}” dibuat."
    except Exception as e:
        pesan = f"Gagal membuat folder: {e}"
    return _ke_files(induk, pesan)


# Batas item per batch /files/aksi + lebar paralelnya (issue #10):
# dulu daftar ID tak terbatas diproses serial dalam satu request —
# ratusan item membuat request menggantung dan laporan hasil hilang
# bila browser/proxy menyerah di tengah.
BATAS_BATCH_AKSI = 100
PARALEL_BATCH_AKSI = 5


@app.post("/files/aksi")
async def files_aksi(
    request: Request,
    aksi: str = Form(...),
    ids: str = Form(""),
    tujuan: str = Form(""),
    induk: str = Form(""),
    s: str = Form(""),
):
    """Satu endpoint aksi berkas File Manager: salin | pindah | hapus.

    Melayani aksi per berkas (sheet baris, satu ID) dan batch
    multi-seleksi (banyak ID dipisah koma) sekaligus. Tiap ID dan ID
    tujuan divalidasi simpanan.id_valid; ID tak valid dilewati. Kegagalan
    satu item tidak menggagalkan item lain — hasil dihitung dan
    dilaporkan lewat pesan redirect.
    """
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    sid = _sid_dari(s)
    penyimpanan.pasang(sid)
    _ke_files_global = globals()["_ke_files"]

    def _ke_files(folder, pesan, _asli=_ke_files_global, _sid=sid):
        return _asli(folder, pesan, _sid)
    induk = induk.strip()
    if induk and not simpanan.id_valid(induk):
        induk = ""
    tujuan = tujuan.strip()
    if tujuan and not simpanan.id_valid(tujuan):
        tujuan = ""
    daftar_id = list(
        dict.fromkeys(
            potong.strip()
            for potong in ids.split(",")
            if simpanan.id_valid(potong.strip())
        )
    )
    if aksi not in ("salin", "pindah", "hapus") or not daftar_id:
        return _ke_files(
            induk, "Aksi tidak valid atau tidak ada berkas terpilih."
        )
    if not simpanan.terhubung():
        return _ke_files(induk, "Google Drive belum terhubung.")
    if aksi in ("salin", "pindah") and tujuan:
        # Tujuan wajib benar-benar folder (issue #33): dulu ID berkas
        # sebagai tujuan membuat semua item "gagal diproses" tanpa
        # alasan yang jelas.
        try:
            info_tujuan = await simpanan.ambil_info_berkas(tujuan)
            if info_tujuan.get("mimeType") != simpanan.MIME_FOLDER:
                raise ValueError("bukan folder")
        except Exception:
            return _ke_files(
                induk, "Folder tujuan tidak ditemukan atau bukan folder."
            )
        if aksi == "pindah":
            # Cegah memindahkan folder ke dirinya/keturunannya: telusuri
            # rantai induk tujuan (cache breadcrumb), bila salah satu
            # item terpilih muncul di rantai itu, tujuannya berada di
            # dalam item itu sendiri.
            rantai_tujuan = {tujuan}
            induk_t = (info_tujuan.get("parents") or [""])[0]
            jaga = 0
            while induk_t and jaga < 10:
                rantai_tujuan.add(induk_t)
                try:
                    info_i = await simpanan.ambil_info_folder_cache(induk_t)
                except Exception:
                    break
                induk_t = (info_i.get("parents") or [""])[0]
                jaga += 1
            if rantai_tujuan & set(daftar_id):
                return _ke_files(
                    induk,
                    "Tidak bisa memindahkan folder ke dalam dirinya "
                    "sendiri atau keturunannya.",
                )
    terpotong = len(daftar_id) > BATAS_BATCH_AKSI
    daftar_id = daftar_id[:BATAS_BATCH_AKSI]
    sema = asyncio.Semaphore(PARALEL_BATCH_AKSI)

    gagal_folder: list[str] = []

    async def satu(fid: str) -> bool:
        async with sema:
            try:
                if aksi == "salin":
                    await simpanan.salin_berkas(fid, tujuan)
                elif aksi == "pindah":
                    await simpanan.pindah_berkas(fid, tujuan)
                else:
                    await simpanan.pindah_ke_sampah(fid)
                return True
            except simpanan.FolderTidakBisaDisalin:
                gagal_folder.append(fid)
                return False
            except Exception:
                return False

    hasil = await asyncio.gather(*(satu(f) for f in daftar_id))
    berhasil = sum(hasil)
    gagal = len(hasil) - berhasil
    label = {
        "salin": "disalin",
        "pindah": "dipindahkan",
        "hapus": "dipindahkan ke sampah",
    }[aksi]
    pesan = f"{berhasil} item {label}."
    if gagal:
        pesan += f" {gagal} item gagal diproses."
    if gagal_folder:
        pesan += (
            " Folder tidak bisa disalin — Google Drive tidak "
            "mendukung menyalin folder; salin isi berkasnya satu "
            "per satu."
        )
    if terpotong:
        pesan += (
            f" Daftar dibatasi {BATAS_BATCH_AKSI} item pertama — "
            "ulangi untuk sisanya."
        )
    return _ke_files(induk, pesan)


# ---------- Galeri video ----------

BATAS_VIDEO_GALERI = 200


def _sel_galeri(v: dict, folder_id: str, s: str = "") -> str:
    """Satu kartu video galeri (pola .gal-cell/.gal-thumb/.gal-info
    acuan): petak 16:9 dengan lencana ekstensi + tombol putar, nama,
    ukuran, tanggal. Ketuk → halaman galeri dengan pemutar (?tonton=).
    Tanpa gambar mini: Drive tidak menyediakan thumbnail yang bisa
    ditautkan langsung tanpa token, jadi petaknya pola acuan tanpa
    <img> (tombol putar + lencana tetap sama)."""
    label, _kelas = _tipe_berkas(v["name"])
    tautan = f"/galeri?tonton={html.escape(v['id'])}"
    if folder_id:
        tautan += f"&folder={html.escape(folder_id)}"
    if s:
        tautan += f"&s={html.escape(s)}"
    ukuran = format_ukuran(v["size"]) if v["size"] is not None else ""
    tgl = format_tanggal(v["modifiedTime"])
    return (
        f"<a class='gal-cell' href='{tautan}'>"
        "<div class='gal-thumb'>"
        f"<span class='ext'>{html.escape(label or 'VIDEO')}</span>"
        "<span class='gal-play'><span></span></span>"
        "</div>"
        "<div class='gal-info'>"
        f"<div class='n'>{html.escape(v['name'])}</div>"
        "<div class='gal-meta-row'>"
        f"<span class='gal-size'>{html.escape(ukuran)}</span>"
        f"<span class='gal-date'>{html.escape(tgl)}</span>"
        "</div></div></a>"
    )


@app.get("/galeri", response_class=HTMLResponse)
async def galeri(
    request: Request, folder: str = "", tonton: str = "", s: str = ""
):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    sid = _sid_dari(s)
    penyimpanan.pasang(sid)

    bagian = [kartu_peringatan_sandi()]
    if not simpanan.terhubung():
        bagian.append(kartu_drive_belum_terhubung())
        return halaman(
            "Galeri — Tasirin Cloud Download",
            "".join(bagian), navigasi="galeri", kelas_wrap="gal-wrap",
        )

    folder_id = folder.strip()
    if folder_id and not simpanan.id_valid(folder_id):
        folder_id = ""
    tonton_id = tonton.strip()
    if tonton_id and not simpanan.id_valid(tonton_id):
        tonton_id = ""

    # Pemutar di puncak halaman bila ada video yang dipilih.
    if tonton_id:
        info = None
        try:
            info = await simpanan.ambil_info_berkas(tonton_id)
        except Exception:
            info = None
        if info and str(info.get("mimeType", "")).startswith("video/"):
            ukuran_info = info.get("size")
            meta = []
            if ukuran_info and str(ukuran_info).isdigit():
                meta.append(format_ukuran(int(ukuran_info)))
            tgl_info = format_tanggal(info.get("modifiedTime", ""))
            if tgl_info:
                meta.append(tgl_info)
            bagian.append(
                "<div class='kartu pemutar'>"
                f"<h2>{html.escape(info.get('name', ''))}</h2>"
                f"<video controls preload='metadata' playsinline "
                f"src='/galeri/putar/{html.escape(tonton_id)}?s={sid}'>"
                "</video>"
                f"<div class='meta'><span>"
                f"{html.escape(' · '.join(meta))}</span></div>"
                "<p class='kecil'>Video diputar streaming dari Google "
                "Drive lewat server ini (bisa lompat posisi). Bila "
                "browser tidak bisa memutar formatnya, unduh berkasnya "
                "lewat File Manager.</p>"
                "</div>"
            )
        else:
            bagian.append(
                "<div class='kartu peringatan'>Video yang dipilih "
                "tidak ditemukan atau bukan berkas video.</div>"
            )

    # Pemilih folder sederhana (opsional): saring daftar ke satu folder.
    opsi_folder = [
        f"<option value=''{'' if folder_id else ' selected'}>"
        "Semua folder</option>"
    ]
    try:
        for f in await simpanan.daftar_folder():
            terpilih = " selected" if f["id"] == folder_id else ""
            opsi_folder.append(
                f"<option value='{html.escape(f['id'])}'{terpilih}>"
                f"{html.escape(f['name'])}</option>"
            )
    except Exception:
        pass  # pemilih folder gagal dimuat — daftar tetap tampil semua

    # Saringan folder tinggal di menu titik-tiga topbar (permintaan
    # pengguna: pengaturan jangan menumpuk di halaman).
    menu_saring = (
        "<form class='menu-saring' method='get' action='/galeri'>"
        f"<input type='hidden' name='s' value='{sid}'>"
        "<label for='saringFolder'>Saring folder</label>"
        "<select id='saringFolder' name='folder'>"
        + "".join(opsi_folder)
        + "</select>"
        "<button type='submit'>Tampilkan</button></form>"
    )

    try:
        video = await simpanan.daftar_video(
            BATAS_VIDEO_GALERI,
            folder_id if simpanan.id_valid(folder_id) else "",
        )
    except Exception as e:
        bagian.append(
            "<p><span class='gagal'>Daftar video gagal dimuat: "
            f"{html.escape(str(e))}</span></p>"
        )
        return halaman(
            "Galeri — Tasirin Cloud Download",
            "".join(bagian), navigasi="galeri", kelas_wrap="gal-wrap",
            menu_extra=menu_saring,
        )

    bagian.append(
        "<div class='gal-toolbar page-head'><div><h2>Galeri Video</h2>"
        "<span class='page-sub'>Semua video di Google Drive "
        "kamu</span></div>"
        f"<span class='count'>{len(video)} video</span></div>"
    )
    if not video:
        bagian.append(
            "<div class='gal-grid'><div class='empty'>"
            f"<div class='ico'>{_SVG_KOSONG_GALERI}</div>"
            "<div class='t'>Belum ada video</div>"
            "<div class='s'>Tidak ada berkas video di Google Drive "
            "kamu" + (" pada folder ini." if folder_id else ".")
            + "</div></div></div>"
        )
    else:
        bagian.append(
            "<div class='gal-grid'>"
            + "".join(_sel_galeri(v, folder_id, sid) for v in video)
            + "</div>"
        )
    return halaman(
        "Galeri — Tasirin Cloud Download",
        "".join(bagian), navigasi="galeri", kelas_wrap="gal-wrap",
        menu_extra=menu_saring,
    )


@app.get("/galeri/putar/{file_id}")
async def galeri_putar(request: Request, file_id: str, s: str = ""):
    """Streaming putar video: teruskan permintaan ke Drive (alt=media)
    dengan header Range dari browser, jawab dengan status + header
    Drive (206 + Content-Range untuk potongan, 200 utuh). Isi mengalir
    per potongan — tidak ditampung di memori/disk server."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    penyimpanan.pasang(_sid_dari(s))
    if not simpanan.id_valid(file_id):
        return JSONResponse(
            {"error": "ID berkas tidak valid."}, status_code=400
        )
    if not simpanan.terhubung():
        return JSONResponse(
            {"error": "Google Drive belum terhubung."}, status_code=503
        )
    # Endpoint ini khusus video (issue #31): verifikasi mimeType dari
    # metadata Drive dulu — tanpa ini, berkas apa pun (termasuk HTML)
    # bisa di-stream lewat origin aplikasi.
    try:
        info = await simpanan.ambil_info_berkas(file_id)
    except Exception:
        return JSONResponse(
            {"error": "Berkas tidak ditemukan di Drive."},
            status_code=404,
        )
    if not str(info.get("mimeType", "")).startswith("video/"):
        return JSONResponse(
            {"error": "Berkas ini bukan video."}, status_code=415
        )
    range_header = request.headers.get("range", "")
    try:
        aliran = await simpanan.buka_media(file_id, range_header)
    except Exception as e:
        return JSONResponse(
            {"error": f"Gagal membuka video dari Drive: {e}"},
            status_code=502,
        )
    if aliran.status not in (200, 206):
        status = aliran.status
        await aliran.tutup()
        return JSONResponse(
            {"error": f"Drive menjawab {status}."},
            status_code=416 if status == 416 else 502,
        )

    async def isi():
        try:
            async for potongan in aliran.iter_bytes():
                yield potongan
        finally:
            await aliran.tutup()

    headers = {"Accept-Ranges": "bytes"}
    for kunci in ("Content-Length", "Content-Range"):
        nilai = aliran.headers.get(kunci)
        if nilai:
            headers[kunci] = nilai
    return StreamingResponse(
        isi(),
        status_code=aliran.status,
        headers=headers,
        media_type=aliran.headers.get("Content-Type")
        or "application/octet-stream",
    )
