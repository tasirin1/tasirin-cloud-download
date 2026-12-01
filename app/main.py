"""Tasirin Cloud Download — download manager web untuk Koyeb.

Tempel URL → server mengunduh (streaming) → file diunggah ke Google Drive
pemilik. UI Bahasa Indonesia yang STRUKTUR tampilannya meniru remote web
Tasirin Download Manager (remote.src.html): topbar lengket .topbar/.brand,
bilah tab bawah .tabbar/.tab, strip ringkasan .cat-strip, daftar item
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

import hashlib
import hmac
import html
import os
from contextlib import asynccontextmanager
from datetime import datetime
from urllib.parse import quote

from fastapi import FastAPI, Form, Request
from fastapi.responses import (
    HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse,
)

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


# ---------- Tampilan (struktur meniru remote.src.html Download Manager) ----------

GAYA = """
<style>
  /* Token + komponen disalin dari remote.src.html Tasirin Download
     Manager: nama kelas dan nilai mengikuti acuan sedekat mungkin. */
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
    --shadow-sm:0 1px 2px rgba(23,32,58,.06),0 2px 12px rgba(23,32,58,.05);
    --shadow:0 1px 2px rgba(23,32,58,.04),0 10px 28px rgba(23,32,58,.07);
    --shadow-lg:0 8px 28px rgba(23,32,58,.20);
    --shadow-up:0 -12px 32px rgba(23,32,58,.18);
    --topbar-bg:#fbfcfe; --tabbar-bg:#fbfcfe;
    --track:#e9edf5; --hover-soft:#e3e8f4;
  }
  /* Tema gelap mengikuti acuan PERSIS mekanismenya: BUKAN
     @media (prefers-color-scheme) — acuan memakai atribut
     data-theme="dark" di <html>, diatur tombol Tema (Otomatis /
     Terang / Gelap, tersimpan di localStorage). Rupa bawaan halaman
     adalah TERANG seperti acuan; gelap hanya tampil bila pengguna
     memilihnya (atau memilih Otomatis dan sistemnya gelap). */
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
    --shadow:0 1px 2px rgba(0,0,0,.3),0 10px 28px rgba(0,0,0,.45);
    --shadow-lg:0 8px 28px rgba(0,0,0,.5);
    --shadow-up:0 -12px 32px rgba(0,0,0,.5);
    --topbar-bg:#0D1738; --tabbar-bg:#0D1738;
    --track:#1E2A4A; --hover-soft:#1B2748;
  }
  :root[data-theme="dark"] body{background:linear-gradient(180deg,
    var(--primary-soft),var(--bg-soft) 45%,var(--bg));
    background-attachment:fixed}
  :root[data-theme="dark"] .pill.primary{background:#1565C0}
  :root[data-theme="dark"] .tab.on .tab-ico{color:#212121}
  :root[data-theme="dark"] .btn-main,
  :root[data-theme="dark"] .btn-main:hover{color:#212121}
  :root[data-theme="dark"] .bar>i{background:linear-gradient(90deg,
    #42A5F5,var(--primary-2))}
  :root[data-theme="dark"] .cat-strip{background:linear-gradient(180deg,
    rgba(255,255,255,.07),rgba(255,255,255,.03));
    border-color:rgba(255,255,255,.09);box-shadow:none}
  :root[data-theme="dark"] .cat-cell.on{background:rgba(255,255,255,.08);
    box-shadow:inset 0 0 0 1px rgba(255,255,255,.12)}
  :root[data-theme="dark"] .fs-sticky{background:transparent}
  :root[data-theme="dark"] .f-type{background:rgba(120,130,160,.16);
    color:var(--muted);border-color:var(--line)}
  :root[data-theme="dark"] .f-type.t-video{background:rgba(21,101,192,.25);
    color:#90CAF9;border-color:rgba(21,101,192,.5)}
  :root[data-theme="dark"] .f-type.t-audio{background:rgba(2,119,189,.22);
    color:#4FC3F7;border-color:rgba(2,119,189,.45)}
  :root[data-theme="dark"] .f-type.t-img{background:rgba(0,131,143,.22);
    color:#4DD0E1;border-color:rgba(0,131,143,.45)}
  :root[data-theme="dark"] .f-type.t-apk{background:rgba(30,136,229,.22);
    color:#64B5F6;border-color:rgba(30,136,229,.45)}
  :root[data-theme="dark"] .f-type.t-pdf{background:rgba(217,48,37,.2);
    color:#ff9d97;border-color:rgba(217,48,37,.45)}
  :root[data-theme="dark"] .f-type.t-arc{background:rgba(84,110,122,.25);
    color:#B0BEC5;border-color:rgba(84,110,122,.5)}
  :root[data-theme="dark"] .f-type.t-doc{background:rgba(21,101,192,.25);
    color:#90CAF9;border-color:rgba(21,101,192,.5)}
  :root[data-theme="dark"] .fs-ico-arc{background:rgba(84,110,122,.25);
    color:#B0BEC5}
  :root[data-theme="dark"] .fs-ico-pdf{background:rgba(217,48,37,.2);
    color:#ff9d97}
  :root[data-theme="dark"] .fs-ico-off,
  :root[data-theme="dark"] .fs-ico-txt{background:rgba(100,113,140,.22);
    color:#b6c2d9}
  :root[data-theme="dark"] .fs-ico-img{background:rgba(0,131,143,.22);
    color:#4DD0E1}
  :root[data-theme="dark"] .fs-ico-aud{background:rgba(2,119,189,.22);
    color:#4FC3F7}
  :root[data-theme="dark"] .fs-ico-vid{background:rgba(21,101,192,.25);
    color:#90CAF9}
  :root[data-theme="dark"] .empty .ico{background:linear-gradient(135deg,
    var(--primary-soft),var(--hover-soft))}
  *{box-sizing:border-box}
  html{-webkit-text-size-adjust:100%;scrollbar-color:var(--line) transparent;
       scrollbar-width:thin}
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,
       "Helvetica Neue",Arial,sans-serif;background:var(--bg);
       color:var(--ink);margin:0;font-size:14px;line-height:1.45;
       -webkit-font-smoothing:antialiased}
  ::-webkit-scrollbar{width:8px;height:8px}
  ::-webkit-scrollbar-thumb{background:var(--line);border-radius:8px}
  ::-webkit-scrollbar-thumb:hover{background:var(--muted)}
  ::-webkit-scrollbar-track{background:transparent}
  :focus-visible{outline:3px solid var(--focus);outline-offset:2px}
  a{color:var(--primary)}
  .hidden{display:none!important}
  .wrap{max-width:880px;margin:10px auto 0;
        padding:0 12px calc(76px + env(safe-area-inset-bottom,0px))}
  h1{font-size:20px;font-weight:800;letter-spacing:-.3px;margin:14px 0 8px}
  h2{font-size:17px;font-weight:800;letter-spacing:-.2px;margin:2px 0 10px}
  /* ---- Topbar (acuan: .topbar/.topbar-in/.brand/.brand-mark) ---- */
  .topbar{position:sticky;top:0;z-index:40;background:var(--topbar-bg);
          border-bottom:1px solid var(--line);box-shadow:var(--shadow-sm);
          padding-top:env(safe-area-inset-top,0px)}
  .topbar-in{max-width:880px;margin:0 auto;padding:12px 16px;display:flex;
             align-items:center;gap:8px;flex-wrap:nowrap;
             padding-left:max(16px,env(safe-area-inset-left,0px));
             padding-right:max(16px,env(safe-area-inset-right,0px))}
  .brand{display:flex;align-items:center;gap:10px;margin-right:auto;
         min-width:0;
         cursor:pointer;text-decoration:none;color:inherit}
  .brand-mark{width:34px;height:34px;flex:0 0 auto;
              border-radius:var(--radius-sm);background:var(--grad);
              color:#fff;display:inline-flex;align-items:center;
              justify-content:center;box-shadow:0 3px 10px var(--grad-shadow)}
  .brand-mark svg{width:18px;height:18px;display:block}
  .brand-word{font-weight:800;font-size:16px;line-height:1.25;color:var(--ink);
              white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .brand-word small{display:block;font-weight:500;font-size:11px;
                    opacity:.62;letter-spacing:.3px}
  /* Chip status di kanan topbar (acuan: .srv-chip/.ro-chip) */
  .srv-chip{display:inline-flex;align-items:center;gap:7px;min-height:32px;
            flex:0 0 auto;
            padding:5px 12px;border-radius:999px;border:1px solid var(--line);
            background:var(--card);font-size:12px;font-weight:700;
            color:var(--muted);white-space:nowrap}
  .srv-chip i{width:8px;height:8px;border-radius:50%;background:var(--green);
              box-shadow:0 0 0 3px var(--green-bg);flex:0 0 auto}
  .ro-chip{display:inline-flex;align-items:center;gap:6px;min-height:32px;
           flex:0 0 auto;
           padding:5px 12px;border-radius:999px;
           border:1px solid var(--red-line);background:var(--red-bg);
           color:var(--red);font-size:12px;font-weight:700;white-space:nowrap}
  .ro-chip i.ro-dot{width:8px;height:8px;border-radius:50%;
                    background:var(--red);box-shadow:0 0 0 3px var(--red-bg);
                    flex:0 0 auto}
  /* ---- Menu titik-tiga topbar (acuan: .more-wrap/.more-btn/.more-menu)
     Menampung tombol Tema seperti menu "more" acuan. ---- */
  .more-wrap{position:relative;flex:0 0 auto}
  .more-btn{display:inline-flex;align-items:center;justify-content:center;
            width:40px;height:40px;padding:0;border-radius:50%;
            border:1px solid var(--line);background:var(--card);
            color:var(--muted);font-size:20px;line-height:1;cursor:pointer;
            transition:color .15s ease,border-color .15s ease,
            background .15s ease}
  .more-btn:hover,.more-btn[aria-expanded="true"]{color:var(--primary);
            border-color:var(--primary);background:var(--primary-soft)}
  .more-btn svg{width:18px;height:18px}
  .more-menu{position:absolute;top:calc(100% + 8px);right:0;z-index:60;
             min-width:200px;max-height:calc(100vh - 80px);overflow-y:auto;
             background:var(--card);border:1px solid var(--line);
             border-radius:14px;padding:6px;box-shadow:var(--shadow)}
  .more-menu.hidden{display:none}
  .more-menu button{display:flex;align-items:center;gap:8px;width:100%;
             min-height:40px;padding:8px 12px;border:0;
             border-radius:var(--radius-sm);background:transparent;
             color:var(--ink);font-size:13px;font-weight:600;
             text-align:left;cursor:pointer}
  .more-menu button:hover{background:var(--bg-soft);color:var(--primary)}
  .more-menu button .btn-ico{flex:0 0 auto}
  .btn-ico{display:inline-block;width:18px;height:18px;flex:0 0 auto;
           vertical-align:-3px}
  .btn-ico svg{width:18px;height:18px;display:block}
  /* ---- Tombol pill (acuan: .pill/.pill.primary) ---- */
  .pill{display:inline-flex;align-items:center;gap:6px;min-height:40px;
        padding:10px 14px;border-radius:999px;border:1px solid var(--line);
        background:var(--card);color:var(--ink);font-size:13px;
        font-weight:600;cursor:pointer;transition:all .15s ease;
        text-decoration:none}
  .pill:hover{border-color:var(--primary);color:var(--primary);
              background:var(--primary-soft)}
  .pill.primary{background:var(--grad);border-color:transparent;color:#fff;
                box-shadow:0 4px 12px var(--grad-shadow)}
  .pill.primary:hover{filter:brightness(1.08);color:#fff}
  .tombol{display:inline-flex;align-items:center;gap:6px;min-height:44px;
          padding:10px 16px;border-radius:999px;border:1px solid transparent;
          background:var(--grad);color:#fff;font-size:13px;font-weight:600;
          cursor:pointer;text-decoration:none;
          box-shadow:0 4px 12px var(--grad-shadow);transition:all .15s ease}
  .tombol:hover{filter:brightness(1.08);color:#fff}
  /* ---- Bilah tab bawah (acuan: .tabbar/.tab/.tab-ico/.tab-lbl) ---- */
  .tabbar{position:fixed;left:0;right:0;bottom:0;z-index:50;display:flex;
          gap:4px;padding:5px 10px calc(6px + env(safe-area-inset-bottom,0px));
          background:var(--tabbar-bg);border-top:1px solid var(--line);
          box-shadow:0 -1px 8px rgba(23,32,58,.05)}
  .tab{flex:1;display:flex;flex-direction:column;align-items:center;
       justify-content:center;gap:2px;min-height:48px;padding:4px 4px 3px;
       border:0;border-radius:14px;background:transparent;
       color:var(--muted);font-size:11px;font-weight:600;line-height:1.2;
       cursor:pointer;text-decoration:none;
       transition:color .15s ease,background .15s ease}
  .tab .tab-ico{font-size:15px;line-height:1;width:26px;height:26px;
                display:inline-flex;align-items:center;justify-content:center;
                border-radius:50%;transition:background .15s ease,
                color .15s ease;margin-bottom:1px}
  .tab .tab-ico svg{width:19px;height:19px}
  .tab-lbl{display:inline-flex;align-items:center;gap:4px}
  .tab:hover{color:var(--primary)}
  .tab.on{color:var(--primary);background:var(--primary-soft);
          transform:translateY(-1px);box-shadow:var(--shadow-sm)}
  .tab.on .tab-ico{background:var(--primary);color:#fff;
                   box-shadow:0 3px 8px var(--grad-shadow)}
  /* ---- Strip ringkasan kategori (acuan: .cat-strip/.cat-cell) ---- */
  .cat-strip{display:flex;align-items:stretch;gap:2px;background:var(--card);
             border:1px solid var(--line);border-radius:12px;
             padding:4px 5px;margin-bottom:12px;box-shadow:var(--shadow)}
  .cat-cell{flex:1;display:flex;align-items:center;gap:7px;padding:3px 6px;
            border-radius:9px;color:var(--ink);min-width:0}
  .cat-div{width:1px;background:var(--line);margin:3px 0;flex:0 0 auto}
  .cat-tile{width:22px;height:22px;border-radius:7px;flex:0 0 auto;
            display:inline-flex;align-items:center;justify-content:center;
            color:#fff}
  .cat-tile svg{width:12px;height:12px;display:block}
  .cat-tile.t-active{background:#1565C0}
  .cat-tile.t-done{background:#2E7D32}
  .cat-tile.t-attention{background:#C62828}
  .cat-txt{display:flex;flex-direction:column;min-width:0}
  .cat-num{font-size:15px;font-weight:800;line-height:1.05}
  .cat-lbl{font-size:10px;font-weight:600;color:var(--muted);line-height:1.15}
  /* ---- Kartu isi (peringatan/status) ---- */
  .kartu{background:var(--card);border:1px solid var(--line);
         border-radius:var(--radius);padding:16px;margin:12px 0;
         box-shadow:var(--shadow)}
  .peringatan{background:var(--amber-bg);border-color:var(--amber-line);
              box-shadow:var(--shadow-sm)}
  .bahaya{background:var(--red-bg);border-color:var(--red-line);
          box-shadow:var(--shadow-sm)}
  .info{background:var(--primary-soft);border-color:var(--primary-line);
        box-shadow:var(--shadow-sm)}
  /* ---- Formulir (acuan: input/select/.form-row/.btn-main/.btn-ghost) ---- */
  form{display:flex;flex-direction:column;gap:10px}
  form.inline{display:inline}
  label{display:block;font-weight:600;margin:2px 0 0}
  input,select{font-size:15px;padding:12px;border-radius:var(--radius-sm);
    border:1px solid var(--field-line);background:var(--bg);
    color:var(--ink);width:100%;
    transition:border-color .15s ease,box-shadow .15s ease}
  input:focus,select:focus{outline:none;border-color:var(--focus);
    box-shadow:0 0 0 3px var(--focus-ring)}
  input::placeholder{color:var(--muted);opacity:1}
  .form-row{display:flex;gap:10px}
  .form-row button{flex:1;padding:12px;border-radius:var(--radius-sm);
    border:0;font-size:15px;font-weight:700;cursor:pointer;
    transition:all .15s ease;min-height:48px}
  .btn-main{background:var(--primary);color:#fff;
            box-shadow:0 2px 6px var(--grad-shadow)}
  .btn-main:hover{background:var(--primary-2)}
  .btn-ghost{background:var(--bg-soft);color:var(--ink);
             border:1px solid var(--line)!important}
  .btn-ghost:hover{background:var(--hover-soft)}
  /* ---- Lencana status (acuan: .badge/.b-*) ---- */
  .badge{display:inline-block;padding:2px 10px;border-radius:999px;
         font-size:11px;font-weight:700}
  .b-done{background:var(--green-bg);color:var(--green);
          border:1px solid var(--green-line)}
  .b-active{background:var(--blue-bg);color:var(--primary);
            border:1px solid var(--primary-line)}
  .b-paused{background:var(--amber-bg);color:var(--amber);
            border:1px solid var(--amber-line)}
  .b-fail{background:var(--red-bg);color:var(--red);
          border:1px solid var(--red-line)}
  /* ---- Daftar item (acuan: ul.list/li.item/.swipe-content) ---- */
  ul.list{list-style:none;margin:0;padding:0;display:flex;
          flex-direction:column;gap:5px}
  li.item{position:relative;overflow:hidden;border-radius:var(--radius)}
  li.item .swipe-content{position:relative;z-index:1;background:var(--card);
    border:1px solid var(--line);border-left:3px solid transparent;
    border-radius:var(--radius);padding:7px 10px}
  li.item.st-active .swipe-content{border-left-color:var(--primary)}
  li.item.st-done .swipe-content{border-left-color:var(--green)}
  li.item.st-fail .swipe-content{border-left-color:var(--red)}
  li.item.st-paused .swipe-content{border-left-color:var(--amber)}
  .item-top{display:flex;align-items:flex-start;gap:8px}
  .icon{flex:0 0 36px;height:36px;border-radius:var(--radius-sm);
        display:flex;align-items:center;justify-content:center;
        font-size:24px;background:transparent}
  .item-body{flex:1;min-width:0}
  .name{font-weight:700;font-size:14px;display:flex;align-items:flex-start}
  .name-txt{display:-webkit-box;-webkit-line-clamp:2;
            -webkit-box-orient:vertical;overflow:hidden;
            word-break:break-all;min-width:0}
  .f-type{display:inline-block;margin-left:8px;padding:2px 7px;
          border-radius:6px;font-size:10px;font-weight:800;
          letter-spacing:.4px;vertical-align:2px;background:var(--bg-soft);
          color:var(--muted);border:1px solid var(--line);line-height:1.5;
          flex:0 0 auto}
  .f-type.t-video{background:#e8eefc;color:#0D47A1;border-color:#b9cff5}
  .f-type.t-audio{background:#e1f5fe;color:#026DA5;border-color:#a5d8f5}
  .f-type.t-img{background:#e0f7fa;color:#00707C;border-color:#a7d8de}
  .f-type.t-apk{background:#e3f0fb;color:#1565C0;border-color:#a9c6f5}
  .f-type.t-pdf{background:#fdecea;color:#C62828;border-color:#f2b5b2}
  .f-type.t-arc{background:#eceff1;color:#546E7A;border-color:#c3ced6}
  .f-type.t-doc{background:#eaf1ff;color:#1565C0;border-color:#b3c7ff}
  .item-sub{padding-left:46px}
  .meta{display:flex;flex-wrap:wrap;align-items:center;gap:6px;
        font-size:12px;color:var(--muted);margin-top:1px;
        font-variant-numeric:tabular-nums;word-break:break-word}
  .err{color:var(--red);margin-top:2px;font-size:12px;word-break:break-word}
  .err-text{font-weight:600}
  .err-actions{margin-top:2px}
  .item-retry{display:inline-flex;align-items:center;justify-content:center;
    gap:3px;min-height:40px;padding:6px 14px;border-radius:999px;
    border:1px solid var(--line);background:var(--card);
    color:var(--primary);font-size:12px;font-weight:700;cursor:pointer;
    transition:all .15s ease;vertical-align:middle;text-decoration:none}
  .item-retry:hover{border-color:var(--primary);
                    background:var(--primary-soft)}
  .bar-wrap{display:flex;align-items:center;gap:6px;margin-top:2px}
  .bar{height:3px;flex:1;background:var(--track);position:relative;
       border-radius:999px;overflow:hidden}
  .bar>i{display:block;height:100%;border-radius:999px;
         background:linear-gradient(90deg,#64B5F6,var(--primary));
         transition:width .6s cubic-bezier(.4,0,.2,1)}
  .bar>i.done{background:var(--green)}
  .bar-pct{flex:0 0 auto;min-width:38px;text-align:right;font-size:12px;
           font-weight:700;color:var(--primary);
           font-variant-numeric:tabular-nums}
  /* ---- Bottom sheet formulir (acuan: .sheet/.sheet-box/.add-sheet) ---- */
  .sheet{position:fixed;inset:0;z-index:85;background:rgba(8,12,22,.5);
         backdrop-filter:blur(4px);-webkit-backdrop-filter:blur(4px);
         display:flex;align-items:flex-end;justify-content:center}
  .sheet-box{width:100%;max-width:560px;background:var(--card);
    border:1px solid var(--line);border-radius:18px 18px 0 0;
    padding:12px 14px calc(14px + env(safe-area-inset-bottom,0px));
    box-shadow:var(--shadow-up);max-height:88vh;max-height:88dvh;
    overflow-y:auto}
  .sheet:not(.hidden){animation:sheetFade .18s ease}
  .sheet:not(.hidden) .sheet-box{animation:sheetUp .24s cubic-bezier(.2,.7,.3,1)}
  @keyframes sheetFade{from{opacity:0}to{opacity:1}}
  @keyframes sheetUp{from{opacity:0;transform:translateY(18px)}
                     to{opacity:1;transform:none}}
  .add-sheet{gap:10px;padding:16px 16px calc(16px + env(safe-area-inset-bottom,0px));
    max-height:84vh;overflow-y:auto}
  .add-title-row{display:flex;align-items:center;gap:10px;padding:0 0 12px}
  .add-title-ico{width:36px;height:36px;border-radius:var(--radius-sm);
    background:var(--primary-soft);color:var(--primary);display:flex;
    align-items:center;justify-content:center;flex:0 0 auto}
  .add-title-ico svg{width:20px;height:20px}
  .add-sheet .sheet-title{padding:0;margin:0}
  .sheet-title{font-size:13px;font-weight:700;color:var(--muted);
    padding:6px 8px 10px;word-break:break-word}
  .sheet-close{width:40px;height:40px;margin-left:auto;padding:0;
    border-radius:50%;border:1px solid var(--line);background:var(--bg);
    color:var(--muted);font-size:15px;line-height:1;cursor:pointer;
    display:inline-flex;align-items:center;justify-content:center;
    flex:0 0 auto;transition:color .15s ease,border-color .15s ease,
    background .15s ease}
  .sheet-close:hover{color:var(--red);border-color:var(--red);
                     background:var(--red-bg)}
  .sheet-close svg{width:15px;height:15px}
  @media (min-width:601px){
    .sheet{align-items:center;padding:22px}
    .sheet-box{max-width:400px;border-radius:18px}
    .add-sheet{max-width:520px}
  }
  /* ---- Tombol melayang (acuan: .fab) ---- */
  .fab{display:flex;position:fixed;right:18px;
       bottom:calc(66px + env(safe-area-inset-bottom,0px));z-index:55;
       width:44px;height:44px;border-radius:50%;border:0;
       background:var(--grad);color:#fff;font-size:24px;font-weight:600;
       box-shadow:0 4px 14px var(--grad-shadow);cursor:pointer;
       align-items:center;justify-content:center;
       transition:transform .15s ease,box-shadow .15s ease}
  .fab:hover{filter:brightness(1.08);box-shadow:0 6px 18px var(--grad-shadow)}
  .fab:active{transform:scale(.92)}
  .fab svg{width:24px;height:24px;display:block}
  /* ---- Keadaan kosong (acuan: .empty) ---- */
  .empty{padding:36px 16px;text-align:center;color:var(--muted);
         display:flex;flex-direction:column;align-items:center}
  .empty .ico{position:relative;width:88px;height:88px;margin:0 auto;
    border-radius:28px;background:var(--primary-soft);
    border:1px solid var(--line);display:flex;align-items:center;
    justify-content:center;box-shadow:var(--shadow-lg)}
  .empty .ico::after{content:"";position:absolute;inset:-9px;
    border-radius:34px;border:1.5px dashed var(--primary-line)}
  .empty .ico svg{width:40px;height:40px;color:var(--primary)}
  .empty .t{font-weight:800;color:var(--ink);font-size:17px;margin-top:20px;
            letter-spacing:-.2px}
  .empty .s{font-size:14px;margin-top:6px;max-width:320px;line-height:1.55}
  .empty .cta{margin-top:20px}
  .empty .cta .pill{min-width:168px;justify-content:center}
  /* ---- Kepala halaman (acuan: .page-head/.count) ---- */
  .page-head{display:flex;align-items:center;justify-content:space-between;
             gap:10px;padding:2px 0 10px}
  .page-head .count{font-size:13px;color:var(--ink);white-space:nowrap}
  /* ---- File Manager (acuan: .fs-sticky/.fs-path/.fs-row/.fs-ico) ---- */
  .fs-sticky{position:sticky;top:0;z-index:25;background:var(--bg);
             padding:6px 0 8px;margin:-6px 0 2px}
  .fs-pathrow{display:flex;align-items:center;gap:8px;margin-bottom:6px}
  .fs-path{flex:1;min-width:0;display:flex;flex-wrap:nowrap;
    align-items:center;gap:4px;font-size:12px;color:var(--muted);
    background:var(--card);border:1px solid var(--line);
    border-radius:var(--radius-sm);padding:4px 8px;margin-bottom:6px;
    overflow-x:auto;scrollbar-width:none}
  .fs-pathrow .fs-path{margin-bottom:0}
  .fs-path::-webkit-scrollbar{display:none}
  .fs-crumb{display:inline-flex;align-items:center;min-height:44px;
    padding:4px 8px;border-radius:999px;background:var(--bg-soft);
    border:1px solid var(--line);font-weight:600;font-size:12px;
    color:var(--muted);cursor:pointer;white-space:nowrap;
    text-decoration:none;flex:0 0 auto}
  .fs-crumb:hover{color:var(--primary);border-color:var(--primary)}
  .fs-crumb.on{background:var(--primary-soft);color:var(--primary);
               cursor:default}
  .fs-crumb-sep{color:var(--muted);opacity:.55;padding:0 1px;font-size:10px;
                flex:0 0 auto}
  .fs-list{display:flex;flex-direction:column;gap:6px}
  .fs-row{display:flex;flex-wrap:nowrap;align-items:center;gap:10px;
    background:var(--card);border:1px solid var(--line);
    border-radius:var(--radius);padding:8px 11px;
    transition:border-color .15s ease,box-shadow .15s ease}
  .fs-row:hover{box-shadow:var(--shadow-sm)}
  .fs-row.fs-dir:hover{border-color:var(--primary)}
  .fs-row .fs-main{flex:1 1 0;min-width:0;overflow:hidden}
  .fs-row .fs-name{font-weight:700;font-size:13px;line-height:1.35;
    display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;
    overflow:hidden;overflow-wrap:anywhere}
  .fs-row .fs-name a{color:inherit;text-decoration:none}
  .fs-row .fs-name a:hover{color:var(--primary)}
  .fs-row .fs-meta{font-size:12px;color:var(--muted);margin-top:1px;
    white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
  .fs-ico{flex:0 0 38px;height:38px;border-radius:var(--radius-sm);
    display:inline-flex;align-items:center;justify-content:center;
    font-size:18px;background:var(--bg-soft);border:1px solid var(--line)}
  .fs-ico-dir{background:var(--blue-bg);color:var(--primary);
              border-color:transparent}
  .fs-ico-arc{background:#eceff1;color:#546E7A;border-color:transparent}
  .fs-ico-pdf{background:#fdeceb;color:#C62828;border-color:transparent}
  .fs-ico-off{background:#eef1f8;color:#64718c;border-color:transparent}
  .fs-ico-img{background:#e0f7fa;color:#00838F;border-color:transparent}
  .fs-ico-aud{background:#e1f5fe;color:#0277BD;border-color:transparent}
  .fs-ico-vid{background:#e8eefc;color:#1565C0;border-color:transparent}
  .fs-ico-txt{background:#eef1f8;color:#64718c;border-color:transparent}
  /* Tombol aksi bulat di kanan baris (acuan: .fs-more-btn/.item-menu-btn) */
  .fs-more-btn{display:inline-flex;align-items:center;justify-content:center;
    flex:0 0 auto;width:44px;height:44px;padding:0;border-radius:50%;
    border:1px solid var(--line);background:var(--card);color:var(--muted);
    font-size:16px;line-height:1;cursor:pointer;align-self:center;
    text-decoration:none;
    transition:color .15s ease,border-color .15s ease,background .15s ease}
  .fs-more-btn:hover{color:var(--primary);border-color:var(--primary);
                     background:var(--primary-soft)}
  .fs-more-btn.bahaya:hover{color:var(--red);border-color:var(--red);
                            background:var(--red-bg)}
  .kecil{font-size:12px;color:var(--muted)}
  code{background:var(--bg-soft);padding:1px 5px;border-radius:6px;
       word-break:break-all}
  .gagal{color:var(--red)}.selesai{color:var(--green)}
  button:active:not(:disabled),.pill:active,.tab:active{transform:scale(.97)}
  .fs-row:active{transform:scale(.985)}
  /* ---- Galeri video (acuan: .gal-toolbar/.gal-grid/.gal-cell/
     .gal-thumb/.gal-info — kelas dan nilai disalin dari acuan) ---- */
  .wrap.gal-wrap{max-width:1200px}
  @media (min-width:1400px){
    .wrap,.topbar-in{max-width:1200px}
  }
  .gal-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:10px;
               margin-bottom:8px}
  .gal-toolbar h2{margin:0;font-size:17px;font-weight:800;
                  letter-spacing:-.2px}
  .page-sub{display:block;font-size:12px;font-weight:500;
            color:var(--muted);margin-top:1px}
  .gal-toolbar .count{font-size:12px;color:var(--muted);margin-left:8px}
  .gal-saring{display:flex;gap:8px;align-items:center;margin:4px 0 12px}
  .gal-saring select{flex:1;width:auto}
  .gal-saring button{flex:0 0 auto}
  .gal-grid{display:grid;grid-template-columns:repeat(auto-fill,
            minmax(150px,1fr));gap:10px 8px;grid-auto-flow:dense}
  .gal-grid>.empty{grid-column:1 / -1}
  @media (min-width:1000px){
    .gal-grid{grid-template-columns:repeat(5,1fr)}
  }
  @media (min-width:1600px){
    .gal-grid{grid-template-columns:repeat(6,1fr)}
  }
  .gal-cell{display:flex;flex-direction:column;background:var(--card);
            border:1px solid var(--line);border-radius:var(--radius);
            overflow:hidden;cursor:pointer;text-decoration:none;
            color:inherit;transition:transform .18s ease,
            box-shadow .18s ease,opacity .18s ease}
  @media (hover:hover) and (pointer:fine){
    .gal-cell:hover{box-shadow:var(--shadow-sm)}
    .gal-cell:hover .gal-play span{transform:scale(1.08)}
  }
  .gal-thumb{position:relative;padding-top:56.25%;background:var(--bg-soft);
             overflow:hidden}
  .gal-thumb::after{content:"";position:absolute;left:0;right:0;bottom:0;
             height:46px;background:linear-gradient(180deg,transparent,
             rgba(0,0,0,.5));pointer-events:none;z-index:2}
  .gal-thumb .ext{position:absolute;left:8px;top:8px;z-index:3;
             padding:3px 8px;border-radius:7px;
             background:rgba(10,14,26,.82);color:#fff;font-size:10px;
             font-weight:700;text-transform:uppercase;letter-spacing:.5px;
             border:1px solid rgba(255,255,255,.14)}
  .gal-thumb .gal-play{position:absolute;inset:0;z-index:1;display:flex;
             align-items:center;justify-content:center;
             background:rgba(0,0,0,.14)}
  .gal-thumb .gal-play span{width:46px;height:46px;border-radius:50%;
             background:rgba(255,255,255,.92);box-shadow:var(--shadow-lg);
             display:flex;align-items:center;justify-content:center;
             transition:transform .18s ease,background .18s ease}
  .gal-thumb .gal-play span::before{content:"";width:0;height:0;
             margin-left:3px;border-top:8px solid transparent;
             border-bottom:8px solid transparent;
             border-left:12px solid var(--primary)}
  .gal-info{padding:12px}
  .gal-info .n{font-size:13px;font-weight:600;color:var(--ink);
             line-height:1.35;min-height:2.7em;display:-webkit-box;
             -webkit-line-clamp:2;-webkit-box-orient:vertical;
             overflow:hidden;overflow-wrap:anywhere}
  .gal-meta-row{display:flex;align-items:center;
             justify-content:space-between;gap:6px;margin-top:5px}
  .gal-size{font-size:11px;color:var(--muted);white-space:nowrap;
             overflow:hidden;text-overflow:ellipsis}
  .gal-date{font-size:11px;color:var(--muted);white-space:nowrap}
  /* Pemutar video di halaman galeri */
  .pemutar video{width:100%;max-height:70vh;background:#000;
             border-radius:12px;display:block;margin-top:8px}
  /* Halaman masuk: merek terpusat di atas kartu */
  .masuk{max-width:420px;margin:6vh auto 0;text-align:center}
  .masuk .brand-mark{width:52px;height:52px;border-radius:14px}
  .masuk .brand-mark svg{width:28px;height:28px}
  .masuk h1{margin:12px 0 2px}
  .masuk .sub{color:var(--muted);font-size:13px;margin-bottom:6px}
  .masuk .kartu{text-align:left}
  .masuk form{text-align:left}
  @media (max-width:600px){
    .wrap{padding:0 12px calc(76px + env(safe-area-inset-bottom,0px));
          margin-top:10px}
    .topbar-in{padding:10px 12px;gap:6px;
      padding-left:max(12px,env(safe-area-inset-left,0px));
      padding-right:max(12px,env(safe-area-inset-right,0px))}
    .brand-word small{display:none}
    input,select{font-size:16px;padding:12px}
    .fs-row{padding:8px 11px}
    .fs-path{font-size:12px}
    .cat-cell{padding:6px;gap:6px}
    .cat-num{font-size:16px}
  }
  @media (prefers-reduced-motion:reduce){
    .fill,.bar>i{transition:none}
    .sheet:not(.hidden),.sheet:not(.hidden) .sheet-box{animation:none}
    .tabbar,.fab,.gal-cell{transition:none}
  }
</style>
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

_SVG_TAB_KELUAR = (
    "<svg viewBox='0 0 24 24' fill='none' stroke='currentColor' "
    "stroke-width='2' stroke-linecap='round' stroke-linejoin='round'>"
    "<path d='M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4'/>"
    "<polyline points='16 17 21 12 16 7'/>"
    "<line x1='21' y1='12' x2='9' y2='12'/></svg>"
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
    "<script>(function(){var m='light';"
    "try{m=localStorage.getItem('tcd_theme')||'light'}catch(e){}"
    "if(m!=='auto'&&m!=='light'&&m!=='dark')m='light';"
    "var gelap=m==='dark'||(m==='auto'&&window.matchMedia&&"
    "window.matchMedia('(prefers-color-scheme: dark)').matches);"
    "document.documentElement.setAttribute('data-theme',"
    "gelap?'dark':'light');})();</script>"
)

_SKRIP_TEMA = (
    "<script>(function(){"
    "var KEY='tcd_theme',mode='light';"
    "try{mode=localStorage.getItem(KEY)||'light'}catch(e){}"
    "if(mode!=='auto'&&mode!=='light'&&mode!=='dark')mode='light';"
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
    "menu=document.getElementById('menuMore');"
    "function tutupMenu(){if(menu)menu.classList.add('hidden');"
    "if(btn)btn.setAttribute('aria-expanded','false')}"
    "if(btn&&menu){btn.addEventListener('click',function(){"
    "var buka=menu.classList.toggle('hidden')===false;"
    "btn.setAttribute('aria-expanded',buka?'true':'false')});"
    "document.addEventListener('click',function(e){"
    "if(!menu.classList.contains('hidden')&&"
    "!e.target.closest('.more-wrap'))tutupMenu()});}"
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


def _kepala() -> str:
    """Topbar lengket (pola .topbar/.brand acuan): merek di kiri, chip
    status Drive (.srv-chip terhubung / .ro-chip belum), lalu menu
    titik-tiga (.more-wrap acuan) berisi tombol Tema."""
    if drive.terhubung():
        chip = (
            "<span class='srv-chip'><i></i>"
            "<span>Drive terhubung</span></span>"
        )
    else:
        chip = (
            "<span class='ro-chip'><i class='ro-dot'></i>"
            "<span class='ro-txt'>Drive belum terhubung</span></span>"
        )
    menu = (
        "<div class='more-wrap'>"
        "<button id='tombolMore' class='more-btn' type='button' "
        "aria-label='Menu lainnya' aria-haspopup='true' "
        f"aria-expanded='false'>{_SVG_MORE}</button>"
        "<div id='menuMore' class='more-menu hidden'>"
        "<button id='tombolTema' type='button'>Tema</button>"
        "</div></div>"
    )
    return (
        "<header class='topbar'><div class='topbar-in'>"
        "<a class='brand' href='/' aria-label='Beranda'>"
        f"<span class='brand-mark'>{_SVG_UNDUH}</span>"
        "<span class='brand-word'>Tasirin Cloud Download"
        "<small>Unduh ke Google Drive</small></span></a>"
        f"{chip}{menu}</div></header>"
        f"{_SKRIP_TEMA}"
    )


def _tabbar(aktif: str) -> str:
    """Bilah tab bawah (pola .tabbar/.tab acuan): Unduh / File Manager /
    Galeri / Keluar. Tab adalah tautan karena halaman dirender server."""
    keluar = ""
    if APP_PASSWORD:
        keluar = (
            "<a class='tab' href='/logout'>"
            f"<span class='tab-ico'>{_SVG_TAB_KELUAR}</span>"
            "<span class='tab-lbl'>Keluar</span></a>"
        )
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
        f"{keluar}</nav>"
    )


def halaman(
    judul: str, isi: str, extra_head: str = "", navigasi: str = "",
    fab_sheet: str = "", kelas_wrap: str = "",
) -> HTMLResponse:
    """Bungkus halaman. navigasi: '' (tanpa kepala/tab), 'unduh',
    'files', 'galeri'. fab_sheet: HTML tombol melayang + sheet (khusus
    halaman Unduh). kelas_wrap: kelas tambahan .wrap (galeri memakai
    'gal-wrap' acuan, max-width 1200px)."""
    kepala = _kepala() if navigasi else ""
    tabbar = _tabbar(navigasi) if navigasi else ""
    kelas = f"wrap {kelas_wrap}".strip()
    return HTMLResponse(
        f"<!doctype html><html lang='id'><head><meta charset='utf-8'>"
        f"{_SKRIP_TEMA_AWAL}"
        f"{extra_head}"
        f"<meta name='viewport' content='width=device-width,"
        f"initial-scale=1,viewport-fit=cover'>"
        f"<meta name='theme-color' content='#fbfcfe'>{_FAVICON}"
        f"<title>{html.escape(judul)}</title>{GAYA}</head>"
        f"<body>{kepala}<div class='{kelas}'><main>{isi}</main>"
        f"</div>{fab_sheet}{tabbar}</body></html>"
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


# Peta ekstensi → (kelas .f-type acuan, emoji petak .icon)
_TIPE_BERKAS = (
    (("zip", "rar", "7z", "tar", "gz", "tgz", "iso"), "t-arc", "🗜️"),
    (("mp4", "mkv", "avi", "webm", "mov", "m4v"), "t-video", "🎬"),
    (("mp3", "flac", "wav", "ogg", "m4a", "aac"), "t-audio", "🎵"),
    (("jpg", "jpeg", "png", "gif", "webp", "bmp", "svg"), "t-img", "🖼️"),
    (("pdf",), "t-pdf", "📕"),
    (("apk",), "t-apk", "📱"),
    (("txt", "doc", "docx", "md", "odt", "rtf"), "t-doc", "📄"),
)


def _tipe_berkas(nama: str) -> tuple[str, str, str]:
    """(label ekstensi, kelas .f-type, emoji ikon) dari nama berkas/URL."""
    dasar = (nama or "").split("?")[0].split("#")[0].rstrip("/")
    segmen = dasar.rsplit("/", 1)[-1]
    ekst = segmen.rpartition(".")[2].lower() if "." in segmen else ""
    if ekst == "gz" and segmen.lower().endswith(".tar.gz"):
        ekst = "tar.gz"
    label = ekst.upper()[:6] if ekst and len(ekst) <= 6 else ""
    for daftar, kelas, emoji in _TIPE_BERKAS:
        if ekst in daftar or (ekst == "tar.gz" and "tar" in daftar):
            return label, kelas, emoji
    return label, "", "📄"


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
        label, kelas_tipe, emoji = _tipe_berkas(nama)
        if j.jenis == "ekstrak":
            emoji = "🗜️"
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
        aksi = ""
        if j.status == "selesai" and j.tautan_drive:
            label_tautan = (
                "Buka folder hasil di Google Drive"
                if j.jenis == "ekstrak" else "Buka di Google Drive"
            )
            aksi = (
                "<div class='err-actions'>"
                f"<a class='item-retry' href='{html.escape(j.tautan_drive)}' "
                f"target='_blank'>{label_tautan}</a></div>"
            )
        detail = (
            f"terunduh {format_ukuran(j.terunduh)} · "
            f"terunggah {format_ukuran(j.terunggah)}"
        )
        if j.total:
            detail += f" dari {format_ukuran(j.total)}"
        if j.status == "jalan" and j.kecepatan:
            detail += f" · {format_ukuran(int(j.kecepatan))}/dtk"
        if j.jenis == "ekstrak":
            sumber = "Ekstrak arsip dari Google Drive"
        else:
            tujuan = (
                html.escape(j.folder_nama) if j.folder_id else "Root My Drive"
            )
            if j.folder_id and not j.folder_nama:
                tujuan = "Folder terpilih"
            sumber = f"{html.escape(j.url)} · 📁 {tujuan}"
        progres = ""
        if j.persen is not None:
            selesai = " class='done'" if j.status == "selesai" else ""
            progres = (
                f"<div class='bar-wrap'><div class='bar'>"
                f"<i{selesai} style='width:{j.persen:.0f}%'></i></div>"
                f"<span class='bar-pct'>{j.persen:.0f}%</span></div>"
            )
        catatan = ""
        if j.catatan:
            catatan = (
                f"<div class='meta'><span>{html.escape(j.catatan)}</span>"
                "</div>"
            )
        baris.append(
            f"<li class='item {_KELAS_STATUS.get(j.status, '')}'>"
            "<div class='swipe-content'>"
            "<div class='item-top'>"
            f"<div class='icon'>{emoji}</div>"
            "<div class='item-body'>"
            f"<div class='name'><span class='name-txt'>"
            f"{html.escape(nama)}</span>{lencana_tipe}</div>"
            f"{err}{aksi}"
            "</div></div>"
            "<div class='item-sub'>"
            f"<div class='meta'><span class='badge "
            f"{_BADGE_STATUS.get(j.status, '')}'>{j.status}</span>"
            f"<span>{detail}</span></div>"
            f"{progres}"
            f"<div class='meta'><span>{sumber}</span></div>"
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
        "<button class='btn-main' type='submit'>Masuk</button>"
        "</form></div></div>",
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


def _strip_ringkasan(daftar: list) -> str:
    """Strip ringkasan jumlah job (pola .cat-strip acuan; tampil saja,
    bukan penyaring seperti di acuan)."""
    aktif = sum(1 for j in daftar if j.status in ("antre", "jalan"))
    selesai = sum(1 for j in daftar if j.status == "selesai")
    gagal = sum(1 for j in daftar if j.status == "gagal")
    sel = (
        ("t-active", _SVG_STRIP_AKTIF, aktif, "Aktif"),
        ("t-done", _SVG_STRIP_SELESAI, selesai, "Selesai"),
        ("t-attention", _SVG_STRIP_GAGAL, gagal, "Gagal"),
    )
    isi = []
    for i, (kelas, svg, angka, label) in enumerate(sel):
        if i:
            isi.append("<span class='cat-div'></span>")
        isi.append(
            f"<div class='cat-cell'><span class='cat-tile {kelas}'>"
            f"{svg}</span><span class='cat-txt'>"
            f"<span class='cat-num'>{angka}</span>"
            f"<span class='cat-lbl'>{label}</span></span></div>"
        )
    return "<div class='cat-strip'>" + "".join(isi) + "</div>"


def _lembar_tambah(opsi_html: str, catatan_folder: str) -> str:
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
        "<label>URL file</label>"
        "<input type='url' name='url' "
        "placeholder='https://contoh.com/file.zip' required>"
        "<label>Folder tujuan</label>"
        "<select name='folder_id' id='folderTujuan'>"
        + opsi_html
        + "</select>"
        + catatan_folder
        + "<label>Nama file (opsional)</label>"
        "<input type='text' name='nama_file' "
        "placeholder='kosongkan = deteksi otomatis'>"
        "<div class='form-row'>"
        "<button type='submit' class='btn-main'>Unduh ke Drive</button>"
        "<button id='batalLembar' type='button' class='btn-ghost'>"
        "Batal</button></div>"
        "<p class='kecil'>Server mengunduh file secara streaming lalu "
        "mengunggahnya ke Drive — file besar tidak ditampung di disk. "
        "Nama file dideteksi otomatis dari server sumber bila kolom nama "
        "dikosongkan.</p>"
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
        "try{localStorage.setItem('tcd_folder',sel.value)}catch(e){}});}"
        "})();</script>"
    )


@app.get("/", response_class=HTMLResponse)
async def beranda(request: Request):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)

    bagian = [kartu_peringatan_sandi()]

    # Status Google Drive + daftar folder untuk dropdown tujuan.
    folder_tersedia: list[dict] = []
    folder_gagal = False
    if drive.terhubung():
        try:
            folder_tersedia = await drive.daftar_folder()
        except Exception:
            folder_gagal = True
    else:
        bagian.append(kartu_drive_belum_terhubung())

    # Opsi dropdown folder tujuan (di dalam sheet tambah unduhan)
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

    # Daftar job: strip ringkasan + ul.list (pola acuan), atau .empty
    daftar = sorted(jobs.DAFTAR.values(), key=lambda j: j.dibuat, reverse=True)
    isi_job, ada_aktif = kartu_job(daftar)
    if daftar:
        bagian.append(_strip_ringkasan(daftar))
        bagian.append("<ul class='list'>" + isi_job + "</ul>")
        bagian.append(
            "<p class='kecil'>Daftar tersimpan di memori server "
            "saja — restart Koyeb mengosongkannya (file di Drive tidak "
            "ikut hilang).</p>"
        )
    else:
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
        fab_sheet=_lembar_tambah("".join(opsi), catatan_folder),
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
    """(emoji, kelas petak .fs-ico) mengikuti pola acuan: folder
    ber-tint biru, arsip abu, pdf merah, media/hambar sesuai jenis."""
    if entri["folder"]:
        return "📁", "fs-ico-dir"
    if ekstrak.arsip_dikenal(entri["name"]):
        return "🗜️", "fs-ico-arc"
    _label, kelas_tipe, emoji = _tipe_berkas(entri["name"])
    peta = {
        "t-video": "fs-ico-vid", "t-audio": "fs-ico-aud",
        "t-img": "fs-ico-img", "t-pdf": "fs-ico-pdf",
        "t-doc": "fs-ico-txt", "t-apk": "fs-ico-off",
    }
    return emoji, peta.get(kelas_tipe, "fs-ico-off")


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

    # Breadcrumb lengket (pola .fs-sticky/.fs-path/.fs-crumb acuan)
    remah = []
    kelas_root = "fs-crumb on" if not rantai else "fs-crumb"
    remah.append(
        f"<a class='{kelas_root}' href='/files'>🏠 My Drive</a>"
    )
    for i, (fid, fnama) in enumerate(rantai):
        remah.append("<span class='fs-crumb-sep'>›</span>")
        kelas = "fs-crumb on" if i == len(rantai) - 1 else "fs-crumb"
        remah.append(
            f"<a class='{kelas}' href='/files?folder={html.escape(fid)}'>"
            f"{html.escape(fnama)}</a>"
        )
    bagian.append(
        "<div class='fs-sticky'><div class='fs-pathrow'>"
        "<div class='fs-path'>" + "".join(remah) + "</div></div></div>"
    )

    try:
        isi = await drive.daftar_isi_folder(folder_id)
    except Exception as e:
        bagian.append(
            "<p><span class='gagal'>Isi folder gagal dimuat: "
            f"{html.escape(str(e))}</span></p>"
        )
        return halaman(
            "File Manager — Tasirin Cloud Download",
            "".join(bagian), navigasi="files",
        )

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
            ikon, kelas_ikon = _ikon_berkas(entri)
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
                        "<button class='fs-more-btn' type='submit' "
                        "title='Ekstrak arsip' "
                        "aria-label='Ekstrak arsip'>🗜️</button></form>"
                    )
                elif ekstrak.arsip_dikenal(entri["name"]):
                    catatan_format = (
                        "<div class='fs-meta'>format arsip belum "
                        "didukung (yang bisa: .zip, .tar, .tar.gz, "
                        ".tgz, .rar, .7z)</div>"
                    )
                tautan_unduh = entri["webContentLink"] or (
                    "https://drive.google.com/uc?id="
                    f"{entri['id']}&export=download"
                )
                aksi.append(
                    f"<a class='fs-more-btn' "
                    f"href='{html.escape(tautan_unduh)}' title='Unduh' "
                    f"aria-label='Unduh'>⬇️</a>"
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
                "<button class='fs-more-btn bahaya' type='submit' "
                "title='Pindahkan ke sampah' "
                "aria-label='Pindahkan ke sampah'>🗑️</button></form>"
            )
            potongan.append(
                f"<div class='fs-row{' fs-dir' if entri['folder'] else ''}'>"
                f"<span class='fs-ico {kelas_ikon}'>{ikon}</span>"
                f"<div class='fs-main'><div class='fs-name'>"
                f"{nama_teks}</div>"
                f"{meta_html}{catatan_format}</div>"
                f"{''.join(aksi)}</div>"
            )
        bagian.append(
            "<div class='fs-list'>" + "".join(potongan) + "</div>"
        )
    bagian.append(
        "<p class='kecil'>Ekstrak arsip (.zip, .tar, .tar.gz, .tgz, "
        ".rar, .7z) berjalan sebagai tugas latar: hasil diunggah ke "
        "folder "
        "<code>&lt;nama-arsip&gt;_extracted</code> di folder yang sama, "
        "maks 500 berkas dan total maks 4 GB. Hapus = pindah ke "
        "sampah Drive (bukan hapus permanen).</p>"
    )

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


# ---------- Galeri video ----------

BATAS_VIDEO_GALERI = 200


def _sel_galeri(v: dict, folder_id: str) -> str:
    """Satu kartu video galeri (pola .gal-cell/.gal-thumb/.gal-info
    acuan): petak 16:9 dengan lencana ekstensi + tombol putar, nama,
    ukuran, tanggal. Ketuk → halaman galeri dengan pemutar (?tonton=).
    Tanpa gambar mini: Drive tidak menyediakan thumbnail yang bisa
    ditautkan langsung tanpa token, jadi petaknya pola acuan tanpa
    <img> (tombol putar + lencana tetap sama)."""
    label, _kelas, _emoji = _tipe_berkas(v["name"])
    tautan = f"/galeri?tonton={html.escape(v['id'])}"
    if folder_id:
        tautan += f"&folder={html.escape(folder_id)}"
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
async def galeri(request: Request, folder: str = "", tonton: str = ""):
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)

    bagian = [kartu_peringatan_sandi()]
    if not drive.terhubung():
        bagian.append(kartu_drive_belum_terhubung())
        return halaman(
            "Galeri — Tasirin Cloud Download",
            "".join(bagian), navigasi="galeri", kelas_wrap="gal-wrap",
        )

    folder_id = folder.strip()
    if folder_id and not drive.id_valid(folder_id):
        folder_id = ""
    tonton_id = tonton.strip()
    if tonton_id and not drive.id_valid(tonton_id):
        tonton_id = ""

    # Pemutar di puncak halaman bila ada video yang dipilih.
    if tonton_id:
        info = None
        try:
            info = await drive.ambil_info_berkas(tonton_id)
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
                f"src='/galeri/putar/{html.escape(tonton_id)}'></video>"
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
        for f in await drive.daftar_folder():
            terpilih = " selected" if f["id"] == folder_id else ""
            opsi_folder.append(
                f"<option value='{html.escape(f['id'])}'{terpilih}>"
                f"📁 {html.escape(f['name'])}</option>"
            )
    except Exception:
        pass  # pemilih folder gagal dimuat — daftar tetap tampil semua

    try:
        video = await drive.daftar_video(BATAS_VIDEO_GALERI)
    except Exception as e:
        bagian.append(
            "<p><span class='gagal'>Daftar video gagal dimuat: "
            f"{html.escape(str(e))}</span></p>"
        )
        return halaman(
            "Galeri — Tasirin Cloud Download",
            "".join(bagian), navigasi="galeri", kelas_wrap="gal-wrap",
        )

    if folder_id:
        video = [
            v for v in video if folder_id in (v.get("parents") or [])
        ]

    bagian.append(
        "<div class='gal-toolbar'><div><h2>Galeri Video</h2>"
        "<span class='page-sub'>Semua video di Google Drive "
        "kamu</span></div>"
        f"<span class='count'>{len(video)} video</span></div>"
    )
    bagian.append(
        "<form class='gal-saring' method='get' action='/galeri'>"
        "<select name='folder' aria-label='Saring folder'>"
        + "".join(opsi_folder)
        + "</select>"
        "<button class='pill' type='submit'>Tampilkan</button></form>"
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
            + "".join(_sel_galeri(v, folder_id) for v in video)
            + "</div>"
        )
    bagian.append(
        "<p class='kecil'>Menampilkan maksimal "
        f"{BATAS_VIDEO_GALERI} video terbaru. Format yang bisa "
        "diputar tergantung browser: MP4 dan WebM paling aman; MKV/AVI "
        "mungkin tidak bisa diputar di browser — berkas seperti itu "
        "tetap bisa diunduh lewat File Manager.</p>"
    )
    return halaman(
        "Galeri — Tasirin Cloud Download",
        "".join(bagian), navigasi="galeri", kelas_wrap="gal-wrap",
    )


@app.get("/galeri/putar/{file_id}")
async def galeri_putar(request: Request, file_id: str):
    """Streaming putar video: teruskan permintaan ke Drive (alt=media)
    dengan header Range dari browser, jawab dengan status + header
    Drive (206 + Content-Range untuk potongan, 200 utuh). Isi mengalir
    per potongan — tidak ditampung di memori/disk server."""
    if not sudah_login(request):
        return RedirectResponse("/login", status_code=303)
    if not drive.id_valid(file_id):
        return JSONResponse(
            {"error": "ID berkas tidak valid."}, status_code=400
        )
    if not drive.terhubung():
        return JSONResponse(
            {"error": "Google Drive belum terhubung."}, status_code=503
        )
    range_header = request.headers.get("range", "")
    try:
        aliran = await drive.buka_media(file_id, range_header)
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
