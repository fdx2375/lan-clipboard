# -*- coding: utf-8 -*-
"""局域网剪贴板：手机和电脑互相传文字与图片。

用法：python 剪贴板.py
电脑打开 http://127.0.0.1:8770/ ，手机在同一局域网打开 http://本机IP:8770/
"""
import base64
import json
import mimetypes
import os
import re
import socket
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "clipboard.json")
THEME = os.path.join(HERE, "theme.json")
FILES = os.path.join(HERE, "files")
PORT = 8770
MAX_ITEMS = 300
MAX_IMAGE_MB = 30
MAX_FILE_MB = 4096

_lock = threading.Lock()
os.makedirs(FILES, exist_ok=True)


def _rm_file(fp):
    """删物理文件；被预览/下载占用时挪到 _trash。只在后台线程调用，避免拖住请求。"""
    try:
        if not os.path.exists(fp):
            return
        try:
            os.remove(fp)
            return
        except Exception:
            pass
        trash = os.path.join(FILES, "_trash")
        os.makedirs(trash, exist_ok=True)
        base = os.path.basename(fp)
        dst = os.path.join(trash, base + ".del")
        if os.path.exists(dst):
            dst = os.path.join(trash, "%s.%d.del" % (base, int(time.time())))
        os.replace(fp, dst)
    except Exception:
        pass


def _rm_async(fp):
    threading.Thread(target=_rm_file, args=(fp,), daemon=True).start()


def load_items():
    try:
        with open(DATA, encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def save_items(items):
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False)
    os.replace(tmp, DATA)


items = load_items()


OFFERS = {}
OFFER_TTL = 15 * 60


def prune_offers():
    now = time.time()
    for k in [k for k, v in OFFERS.items() if now - v.get("ts", 0) > OFFER_TTL]:
        OFFERS.pop(k, None)


def load_theme():
    try:
        with open(THEME, encoding="utf-8") as f:
            bg = (json.load(f) or {}).get("bg") or ""
            if re.match(r"^#[0-9a-fA-F]{6}$", bg):
                return bg
    except Exception:
        pass
    return "#12141a"


def save_theme(bg):
    with open(THEME, "w", encoding="utf-8") as f:
        json.dump({"bg": bg}, f, ensure_ascii=False)


def page_html():
    """注入当前局域网 IP 与背景色，两端看到的地址与配色一致。"""
    txt = ("%gGB" % (MAX_FILE_MB / 1024)) if MAX_FILE_MB >= 1024 else ("%dMB" % MAX_FILE_MB)
    return (PAGE.replace("__LAN__", lan_ip()).replace("__BG__", load_theme())
            .replace("__MAXIMG__", str(MAX_IMAGE_MB)).replace("__MAXFILE__", str(MAX_FILE_MB))
            .replace("__MAXFILETXT__", txt))


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1">
<title>局域网剪贴板</title>
<link rel="icon" href="/favicon.ico" sizes="any">
<link rel="apple-touch-icon" href="/favicon.ico">
<style>
*{box-sizing:border-box}
body{margin:0;background:#12141a;color:#e6e8ee;font-family:-apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:860px;margin:0 auto;padding:14px 14px 60px}
h1{font-size:18px;margin:4px 0 10px;font-weight:600}
.addr{font-size:12px;color:#8b93a7;word-break:break-all;margin-bottom:10px}
.addr b{color:#66d9a0}
.box{display:flex;gap:10px;align-items:flex-start;margin-bottom:8px}
textarea{flex:1;width:100%;box-sizing:border-box;min-width:0;min-height:96px;padding:12px;border-radius:10px;border:1px solid #2b3040;background:#1a1d26;color:#e6e8ee;font-size:15px;line-height:1.5;resize:vertical}
textarea:focus{outline:none;border-color:#4c7dff}
button{cursor:pointer;border:none;border-radius:10px;font-size:14px;padding:11px 16px;background:#4c7dff;color:#fff}
button:active{opacity:.8}
button.ghost{background:#242938;color:#c8cfdd}
.send{height:96px;padding:0 22px;font-size:16px;white-space:nowrap}
.hint{font-size:12px;color:#7d8598;margin:0 0 16px;line-height:1.7}
.hint b{color:#9fb0d0}
.bar{display:flex;gap:10px;align-items:center;margin:0 0 16px;flex-wrap:wrap}
.hidefile{position:fixed;left:-9999px;top:0;width:1px;height:1px;opacity:0;pointer-events:none}
.bar .hint{margin:0;flex:1;min-width:180px}
.bar button{padding:10px 14px;font-size:14px;background:#2a3145;color:#dbe4f5}
ul{list-style:none;padding:0;margin:0}
li{background:#181b24;border:1px solid #232838;border-radius:12px;padding:10px 12px;margin-bottom:10px}
.meta{display:flex;justify-content:space-between;align-items:center;font-size:11px;color:#7d8598;margin-bottom:6px}
.txt{white-space:pre-wrap;word-break:break-word;font-size:15px;line-height:1.6;max-height:220px;overflow:auto}
img.pic{max-width:100%;max-height:320px;border-radius:8px;display:block;cursor:zoom-in;background:#0e1015}
.filebox{background:var(--panel2);border:1px solid var(--line);border-radius:8px;padding:12px 14px;max-width:420px}
.filebox .fname{font-size:14px;word-break:break-all;margin-bottom:4px}
.offers{display:flex;flex-direction:column;gap:8px}
.offer{background:var(--panel);border:1px dashed #4c7dff;border-radius:10px;padding:10px 12px;display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.offer .nm{font-size:14px;word-break:break-all;flex:1;min-width:160px}
.offer .meta2{font-size:12px;color:var(--muted)}
.offer button{padding:7px 12px;font-size:13px}
.offer .bar{flex-basis:100%;height:8px;background:rgba(255,255,255,.12);border-radius:5px;overflow:hidden}
.offer .bar i{display:block;height:100%;width:0;background:#4c7dff;transition:width .3s}
.lb{position:fixed;inset:0;background:rgba(0,0,0,.88);display:none;align-items:center;justify-content:center;z-index:50;padding:16px;cursor:zoom-out}
.lb.show{display:flex}
.lb img{max-width:96vw;max-height:90vh;object-fit:contain;border-radius:6px;box-shadow:0 8px 30px rgba(0,0,0,.5);cursor:zoom-in;touch-action:none;user-select:none;-webkit-user-drag:none;transform-origin:center center}
.lbhint{position:absolute;left:50%;bottom:14px;transform:translateX(-50%);font-size:12px;color:#fff;background:rgba(0,0,0,.55);padding:6px 12px;border-radius:999px;display:none;pointer-events:none;white-space:nowrap}
.lbhint.show{display:block}
.lbbody{display:flex;align-items:center;justify-content:center;max-width:96vw;max-height:90vh}
.lbbody iframe{width:92vw;height:88vh;border:0;border-radius:6px;background:#fff}
.lbbody video{max-width:96vw;max-height:88vh;border-radius:6px;background:#000}
.lbbody audio{width:min(560px,92vw)}
.lbbody pre{margin:0;width:92vw;height:88vh;overflow:auto;background:#fff;color:#111;font-size:14px;line-height:1.6;padding:18px;border-radius:6px;white-space:pre-wrap;word-break:break-word}
.lb .lbbtn{position:absolute;top:14px;right:16px;padding:8px 14px;font-size:13px;background:rgba(255,255,255,.14);color:#fff;border:1px solid rgba(255,255,255,.3);border-radius:8px;cursor:pointer}
.prog{display:none;align-items:center;gap:10px;margin-top:10px}
.prog.show{display:flex}
.progbar{flex:1;height:8px;background:var(--chip);border-radius:5px;overflow:hidden}
.progbar i{display:block;height:100%;width:0;background:var(--accent);transition:width .2s}
.acts{display:flex;gap:8px;margin-top:8px}
.acts button,.acts a{padding:7px 12px;font-size:13px;border-radius:10px;text-decoration:none;background:#242938;color:#c8cfdd;border:none;cursor:pointer}
.empty{color:#6b7280;text-align:center;padding:24px 0;font-size:14px}
.tag{font-size:11px;color:#66d9a0}
@media (max-width:820px){
 .box{flex-direction:column;align-items:stretch}
 .send{width:100%;height:46px;padding:0}
 textarea{width:100%;min-height:110px;font-size:16px}
}
/* ---- 主题变量（可换背景色） ---- */
:root{--bg:#12141a;--panel:#181b24;--panel2:#1a1d26;--line:#232838;--fg:#e6e8ee;--muted:#7d8598;--chip:#242938;--accent:#66d9a0}
body{background:var(--bg);color:var(--fg)}
li{background:var(--panel);border-color:var(--line)}
textarea{background:var(--panel2);border-color:var(--line);color:var(--fg)}
button.ghost,.acts button,.acts a,.bar button{background:var(--chip);color:var(--fg)}
.meta,.addr,.hint,.empty{color:var(--muted)}
.head{display:flex;align-items:center;justify-content:space-between;gap:10px}
.swatch{width:34px;height:34px;border-radius:50%;background:var(--bg);border:2px solid var(--line);padding:0}
.picker{position:fixed;right:14px;top:64px;z-index:20;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px;width:260px;box-shadow:0 12px 30px rgba(0,0,0,.45);display:none}
.picker.show{display:block}
.picker h3{margin:0 0 10px;font-size:13px;font-weight:500;color:var(--muted)}
.ring{position:relative;width:200px;height:200px;margin:0 auto 12px;border-radius:50%;
  background:conic-gradient(#ff0000,#ffff00,#00ff00,#00ffff,#0000ff,#ff00ff,#ff0000);cursor:crosshair;touch-action:none}
.ring::before{content:"";position:absolute;inset:0;border-radius:50%;
  background:radial-gradient(circle at 50% 50%,#000 0%,rgba(0,0,0,0) 55%,rgba(255,255,255,.35) 78%,#fff 100%)}
.knob{position:absolute;width:16px;height:16px;border-radius:50%;border:2px solid #fff;box-shadow:0 0 6px rgba(0,0,0,.6);transform:translate(-50%,-50%);pointer-events:none}
.picker .row{display:flex;gap:8px;align-items:center;margin-top:10px}
.picker input[type=range]{flex:1;accent-color:#4c7dff}
.picker .row button{flex:1;padding:9px;font-size:13px}
</style>
</head>
<body>
<div class="wrap">
  <div class="head">
    <h1>局域网剪贴板</h1>
    <button class="swatch" id="themeBtn" title="换个背景色"></button>
  </div>
  <div class="addr">局域网访问（手机/平板）：<b>http://__LAN__:8770/</b> ｜ 本机：<b>http://127.0.0.1:8770/</b></div>
  <div class="box">
    <textarea id="new" placeholder="文字粘到这里，截图直接 Ctrl+V 也能发"></textarea>
    <button class="send" id="send">发送</button>
  </div>
  <div class="bar">
    <button class="ghost" id="pickImg">选图片</button>
    <button class="ghost" id="pick">选文件（文档/压缩包…）</button>
    <span class="hint">可多选：电脑按住 Ctrl / Shift 点；平板在“最近”页长按勾选（进“文件管理”里通常只能单选，那就分几次点，每次都追加）。</span>
  </div>
  <div class="hint limits">大小限制：图片 ≤ __MAXIMG__MB，其他文件 ≤ __MAXFILETXT__（边收边写盘）；最多保留 300 条。</div>
  <div class="offers" id="offers"></div>
  <div class="prog" id="prog"><div class="progbar"><i id="progfill"></i></div><span id="progtxt"></span></div>
  <input type="file" id="file" class="hidefile" multiple>
  <input type="file" id="fileImg" class="hidefile" accept="image/*" multiple>
  <ul id="list"></ul>
  <div class="empty" id="empty">还没有内容</div>

  <div class="picker" id="picker">
    <h3>在色盘上拖动选背景色（角度=颜色，远近=深浅）</h3>
    <div class="ring" id="ring"><div class="knob" id="knob"></div></div>
    <div class="row"><span class="hint">深浅</span><input type="range" id="light" min="6" max="94" value="10"></div>
    <div class="row">
      <button id="applyBtn">保存到两端</button>
      <button class="ghost" id="resetBtn">默认</button>
    </div>
  </div>
  <div class="lb" id="lb"><div class="lbbody" id="lbbody"></div><div class="lbhint" id="lbtip"></div><button class="lbbtn" id="lbclose">关闭</button></div>
</div>
<script>
const $ = id => document.getElementById(id);
window.onerror = (m, s, l) => {
  const e = document.getElementById("empty");
  if (e) { e.style.display = "block"; e.textContent = "JS 错误：" + m + " (行 " + l + ")"; }
};
let last = "";
const _ua = navigator.userAgent;
const _isPad = /iPad|Tablet|PlayBook|Silk|Kindle/i.test(_ua)
  || (/Android/i.test(_ua) && !/Mobile/i.test(_ua))
  || (/Macintosh/i.test(_ua) && navigator.maxTouchPoints > 1)
  || /Windows NT.*Touch/i.test(_ua);
const DEV = _isPad ? "平板" : (/Mobi|Android|iPhone|iPod|Windows Phone/i.test(_ua) ? "手机" : "电脑");

async function api(path, body) {
  const opt = body ? {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {};
  const r = await fetch(path, opt);
  return r.json();
}

async function copyText(t) {
  try {
    await navigator.clipboard.writeText(t);
    return true;
  } catch (e) {
    const ta = document.createElement("textarea");
    ta.value = t;
    ta.style.position = "fixed";
    ta.style.top = "-1000px";
    document.body.appendChild(ta);
    ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (e2) {}
    document.body.removeChild(ta);
    return ok;
  }
}

function fmt(ts) {
  const d = new Date(ts * 1000);
  const p = n => String(n).padStart(2, "0");
  return `${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

function readAsDataURL(file) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(fr.result);
    fr.onerror = rej;
    fr.readAsDataURL(file);
  });
}

const MAX_IMG_MB = __MAXIMG__, MAX_FILE_MB = __MAXFILE__;
const SID = (() => {
  let s = localStorage.getItem("lcb_sid");
  if (!s) { s = Math.random().toString(36).slice(2, 10); localStorage.setItem("lcb_sid", s); }
  return s;
})();
const waiting = {};   // offerId -> {file, started}

/* 图片在当前页放大，不再开新标签 */
function openNode(el, tip) {
  const body = $("lbbody");
  body.innerHTML = "";
  body.append(el);
  const tp = $("lbtip");
  if (tip) { tp.textContent = tip; tp.classList.add("show"); } else { tp.classList.remove("show"); }
  $("lb").classList.add("show");
}
/* 图片可滚轮 / 双指缩放，按住拖动，双击复位 */
function enableZoom(el) {
  let s = 1, x = 0, y = 0, drag = null, baseDist = 0, baseS = 1;
  const pts = new Map();
  const clampS = v => Math.min(8, Math.max(1, v));
  const apply = () => {
    el.style.transform = "translate(" + x + "px," + y + "px) scale(" + s + ")";
    el.style.cursor = s > 1 ? (drag ? "grabbing" : "grab") : "zoom-in";
  };
  const reset = () => { s = 1; x = 0; y = 0; apply(); };
  el.addEventListener("wheel", e => {
    e.preventDefault();
    const ns = clampS(s * (e.deltaY < 0 ? 1.15 : 1 / 1.15));
    const r = el.getBoundingClientRect();
    const cx = e.clientX - (r.left + r.width / 2);
    const cy = e.clientY - (r.top + r.height / 2);
    x = cx - (cx - x) * (ns / s);
    y = cy - (cy - y) * (ns / s);
    s = ns;
    if (s <= 1.001) { s = 1; x = 0; y = 0; }
    apply();
  }, {passive: false});
  el.addEventListener("pointerdown", e => {
    if (e.button) return;
    pts.set(e.pointerId, {x: e.clientX, y: e.clientY});
    try { el.setPointerCapture(e.pointerId); } catch (err) {}
    if (pts.size === 2) {
      const p = [...pts.values()];
      baseDist = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y) || 1;
      baseS = s;
      drag = null;
    } else if (s > 1) {
      drag = {x: e.clientX, y: e.clientY, ox: x, oy: y};
    }
    apply();
  });
  el.addEventListener("pointermove", e => {
    if (!pts.has(e.pointerId)) return;
    pts.set(e.pointerId, {x: e.clientX, y: e.clientY});
    if (pts.size === 2) {
      const p = [...pts.values()];
      const d = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
      s = clampS(baseS * d / baseDist);
      if (s <= 1.001) { s = 1; x = 0; y = 0; }
      apply();
      return;
    }
    if (drag) {
      x = drag.ox + (e.clientX - drag.x);
      y = drag.oy + (e.clientY - drag.y);
      apply();
    }
  });
  const up = e => {
    pts.delete(e.pointerId);
    drag = null;
    apply();
  };
  el.addEventListener("pointerup", up);
  el.addEventListener("pointercancel", up);
  el.addEventListener("dblclick", e => { e.preventDefault(); reset(); });
}
function openBox(src) {
  const img = document.createElement("img");
  img.src = src;
  img.alt = "";
  openNode(img, "滚轮 / 双指缩放 · 按住拖动 · 双击复位");
  enableZoom(img);
}
const EXT_TEXT = /^(txt|md|markdown|json|log|csv|xml|ini|bat|ps1|sh|py|js|ts|css|yml|yaml|html|htm)$/i;
const EXT_VIDEO = /^(mp4|webm|ogv|mov|m4v)$/i;
const EXT_AUDIO = /^(mp3|m4a|aac|wav|flac|oga|ogg)$/i;
function extOf(name) {
  const m = /[.]([a-z0-9]+)$/i.exec(name || "");
  return m ? m[1].toLowerCase() : "";
}
// 返回可在线预览的类型：image / pdf / video / audio / text，空串表示只能下载
function previewKind(it) {
  if ((it.type || "text") === "image") return "image";
  const e = extOf(it.name || it.file || "");
  if (e === "pdf") return "pdf";
  if (EXT_VIDEO.test(e)) return "video";
  if (EXT_AUDIO.test(e)) return "audio";
  if (EXT_TEXT.test(e)) return "text";
  return "";
}
function openPreview(it) {
  const src = "/files/" + it.file;
  const kind = previewKind(it);
  if (kind === "image") return openBox(src);
  if (kind === "pdf") {
    const f = document.createElement("iframe");
    f.src = src;
    return openNode(f);
  }
  if (kind === "video" || kind === "audio") {
    const v = document.createElement(kind === "video" ? "video" : "audio");
    v.src = src;
    v.controls = true;
    v.autoplay = true;
    return openNode(v);
  }
  if (kind === "text") {
    const pre = document.createElement("pre");
    pre.textContent = "正在加载…";
    openNode(pre);
    fetch(src).then(r => r.text()).then(t => {
      pre.textContent = t.length > 400000 ? t.slice(0, 400000) + "\\n\\n……（只显示前 40 万字符，完整内容请下载）" : t;
    }).catch(() => { pre.textContent = "读取失败，请下载后用本地程序打开"; });
    return;
  }
  alert("这种格式浏览器打不开，只能下载");
}
function closeBox() {
  $("lb").classList.remove("show");
  $("lbbody").innerHTML = "";
}
$("lb").addEventListener("click", e => { if (e.target.id === "lb") closeBox(); });
$("lbclose").onclick = closeBox;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeBox(); });

function showProg(name, pct) {
  const p = $("prog");
  p.classList.add("show");
  $("progfill").style.width = Math.round(pct * 100) + "%";
  $("progtxt").textContent = `${name} ${Math.round(pct * 100)}%`;
}
function hideProg() { $("prog").classList.remove("show"); $("progfill").style.width = "0"; }

function uploadNow(file, offerId) {
  return new Promise(resolve => {
    const isImg = (file.type || "").startsWith("image/");
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/upload");
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name || (isImg ? "截图.png" : "文件")));
    xhr.setRequestHeader("X-Src", encodeURIComponent(DEV));
    xhr.setRequestHeader("X-Kind", isImg ? "image" : "file");
    if (offerId) xhr.setRequestHeader("X-Offer-Id", offerId);
    xhr.upload.onprogress = e => { if (e.lengthComputable) showProg(file.name || "文件", e.loaded / e.total); };
    xhr.onload = () => {
      hideProg();
      if (xhr.status !== 200) alert("发送失败：" + (xhr.responseText || xhr.status));
      refresh(true); resolve();
    };
    xhr.onerror = () => { hideProg(); alert("网络中断，发送失败"); resolve(); };
    xhr.send(file);
  });
}

// 图片：直接传（≤30MB）。其他文件：先发“传输请求”，对方点接收后再开始传。
async function offerFile(file) {
  if (file.size > MAX_FILE_MB * 1024 * 1024) { alert(`文件最大 ${MAX_FILE_MB}MB，这个有 ${(file.size/1073741824).toFixed(2)}GB`); return; }
  const r = await api("/api/offer", {name: file.name || "文件", size: file.size, kind: "file", src: DEV, sid: SID});
  if (!r || !r.id) { alert("请求发送失败"); return; }
  waiting[r.id] = {file, started: false};
  refreshOffers();
}

async function uploadFile(file) {
  const isImg = (file.type || "").startsWith("image/");
  if (!isImg) return offerFile(file);
  if (file.size > MAX_IMG_MB * 1024 * 1024) { alert(`图片最大 ${MAX_IMG_MB}MB，这个有 ${(file.size/1048576).toFixed(1)}MB`); return; }
  await uploadNow(file, null);
}

// 多选时：文件请求全部先发出去，再逐个传图片（共用一条进度条）
async function sendFiles(fs) {
  const imgs = fs.filter(f => (f.type || "").startsWith("image/"));
  const others = fs.filter(f => !(f.type || "").startsWith("image/"));
  for (const f of others) { try { await offerFile(f); } catch (e) { console.warn(e); } }
  for (const f of imgs) { try { await uploadFile(f); } catch (e) { console.warn(e); } }
}
const human = n => n > 1048576 ? (n/1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n/1024)) + " KB";

function render(list) {
  const ul = $("list");
  ul.innerHTML = "";
  $("empty").style.display = list.length ? "none" : "block";
  list.forEach(it => {
   try {
    const li = document.createElement("li");
    const meta = document.createElement("div");
    meta.className = "meta";
    const t = it.type || "text";   // 早期文字条目没有 type 字段
    const kind = t === "image" ? "图片" : (t === "file" ? "文件" : "文字");
    meta.innerHTML = `<span>${fmt(it.ts)} · ${kind}</span><span class="tag">${it.src || ""}</span>`;
    li.append(meta);

    if (t === "image") {
      const img = document.createElement("img");
      img.className = "pic";
      img.src = "/files/" + it.file;
      img.onclick = () => openBox("/files/" + it.file);
      li.append(img);
    } else if (t === "file") {
      const box = document.createElement("div");
      box.className = "filebox";
      const nm = document.createElement("div");
      nm.className = "fname";
      nm.textContent = it.name || it.file;
      const sz = document.createElement("div");
      sz.className = "hint";
      sz.textContent = human(it.size || 0);
      box.append(nm, sz);
      li.append(box);
    } else {
      const txt = document.createElement("div");
      txt.className = "txt";
      txt.textContent = it.text;
      li.append(txt);
    }

    const acts = document.createElement("div");
    acts.className = "acts";
    if (t === "text") {
      const b1 = document.createElement("button");
      b1.textContent = "复制";
      b1.onclick = async () => {
        const ok = await copyText(it.text);
        b1.textContent = ok ? "已复制" : "长按文本复制";
        setTimeout(() => b1.textContent = "复制", 1200);
      };
      acts.append(b1);
    } else {
      const a = document.createElement("a");
      a.href = "/files/" + it.file;
      a.download = it.name || it.file;
      a.textContent = "下载";
      if (t === "file" && previewKind(it)) {
        const p = document.createElement("button");
        p.textContent = previewKind(it) === "text" ? "查看" : "预览";
        p.onclick = () => openPreview(it);
        acts.append(p);
      }
      acts.append(a);
    }
    const b2 = document.createElement("button");
    b2.className = "ghost";
    b2.textContent = "删除";
    b2.onclick = async () => {
      if (b2.disabled) return;
      b2.disabled = true;
      b2.textContent = "删除中…";
      try {
        await api("/api/del", {id: it.id});
      } catch (e) {
        b2.disabled = false;
        b2.textContent = "删除";
        alert("删除失败，稍后再试：" + (e && e.message ? e.message : e));
        return;
      }
      li.remove();
      refresh(true);
    };
    acts.append(b2);
    li.append(acts);
    ul.append(li);
   } catch (err) { console.warn("这条渲染失败，已跳过", it, err); }
  });
}

async function refreshOffers() {
  let list = [];
  try { list = await api("/api/offers"); } catch (e) { return; }
  const box = $("offers");
  box.innerHTML = "";
  list.forEach(o => {
    const mine = (o.sid || "") === SID;
    if (mine) {
      const w = waiting[o.id];
      if (o.status === "accepted" && w && !w.started) {
        w.started = true;
        delete waiting[o.id];
        uploadNow(w.file, o.id);
        return;
      }
      if (o.status === "rejected" && w) {
        delete waiting[o.id];
        alert("对方拒收了：" + o.name);
      }
      if (!w) return;   // 已进入上传，进度由发送端进度条显示
      const d = document.createElement("div");
      d.className = "offer";
      d.innerHTML = `<div class="nm">正在等对方接收：${o.name}</div><div class="meta2">${human(o.size || 0)}</div>`;
      const b = document.createElement("button");
      b.className = "ghost";
      b.textContent = "取消";
      b.onclick = async () => { delete waiting[o.id]; await api("/api/offer/reject", {id: o.id}); refreshOffers(); };
      d.append(b);
      box.append(d);
      return;
    }
    if (o.status === "accepted" || o.status === "receiving") {
      const got = Math.min(o.recv || 0, o.size || 0);
      const pct = o.size ? Math.min(100, Math.round(got * 100 / o.size)) : 0;
      const d = document.createElement("div");
      d.className = "offer";
      d.innerHTML = `<div class="nm">正在接收：${o.name}</div>`
        + `<div class="bar"><i style="width:${pct}%"></i></div>`
        + `<div class="meta2">${pct}% · ${human(got)} / ${human(o.size || 0)}</div>`;
      box.append(d);
      return;
    }
    if (o.status !== "pending") return;
    const d = document.createElement("div");
    d.className = "offer";
    d.innerHTML = `<div class="nm">${o.src || "对方"} 想发文件：${o.name}</div><div class="meta2">${human(o.size || 0)}</div>`;
    const ok = document.createElement("button");
    ok.textContent = "接收";
    ok.onclick = async () => { await api("/api/offer/accept", {id: o.id}); refreshOffers(); };
    const no = document.createElement("button");
    no.className = "ghost";
    no.textContent = "拒收";
    no.onclick = async () => { await api("/api/offer/reject", {id: o.id}); refreshOffers(); };
    d.append(ok, no);
    box.append(d);
  });
}

async function refresh(force) {
  try {
    const list = await api("/api/list");
    const s = JSON.stringify(list);
    if (force || s !== last) { last = s; render(list); }
  } catch (e) {
    const el = $("empty");
    if (el) { el.style.display = "block"; el.textContent = "加载出错：" + (e && e.message ? e.message : e); }
  }
}

async function send() {
  const ta = $("new");
  const text = ta.value.trim();
  if (!text) return;
  await api("/api/add", {text, src: DEV});
  ta.value = "";
  refresh(true);
}

$("send").onclick = send;
$("new").addEventListener("keydown", e => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); send(); }
});

document.addEventListener("paste", async e => {
  const cd = e.clipboardData;
  if (!cd) return;
  const imgs = [...(cd.items || [])].filter(i => i.kind === "file" && i.type.startsWith("image/"));
  if (!imgs.length) return;
  e.preventDefault();
  for (const i of imgs) {
    const f = i.getAsFile();
    if (f) await uploadFile(f);
  }
});

document.addEventListener("dragover", e => e.preventDefault());
document.addEventListener("drop", async e => {
  e.preventDefault();
  await sendFiles([...(e.dataTransfer.files || [])]);
});

function openPicker(id) {
  const el = $(id);
  if (el.showPicker) { try { el.showPicker(); return; } catch (e) {} }
  el.click();
}
document.addEventListener("dblclick", () => openPicker("file"));
$("pick").onclick = () => openPicker("file");
$("pickImg").onclick = () => openPicker("fileImg");
$("file").onchange = async e => {
  const fs = [...(e.target.files || [])];
  e.target.value = "";
  await sendFiles(fs);
};
$("fileImg").onchange = async e => {
  const fs = [...(e.target.files || [])];
  e.target.value = "";
  await sendFiles(fs);
};

/* ---------- 背景色 ---------- */
function hexToRgb(h){h=(h||'#12141a').replace('#','');if(h.length===3)h=h.split('').map(c=>c+c).join('');return [parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16)];}
function rgbToHex(r,g,b){const f=n=>Math.max(0,Math.min(255,Math.round(n))).toString(16).padStart(2,'0');return '#'+f(r)+f(g)+f(b);}
function hsl2rgb(h,s,l){h=((h%360)+360)%360/360;const a=s*Math.min(l,1-l);const f=n=>{const k=(n+h*12)%12;return l-a*Math.max(-1,Math.min(k-3,9-k,1));};return [f(0)*255,f(8)*255,f(4)*255];}
function rgb2hsl(r,g,b){r/=255;g/=255;b/=255;const mx=Math.max(r,g,b),mn=Math.min(r,g,b);let h=0,s=0;const l=(mx+mn)/2;const d=mx-mn;if(d){s=l>0.5?d/(2-mx-mn):d/(mx+mn);if(mx===r)h=((g-b)/d+(g<b?6:0));else if(mx===g)h=(b-r)/d+2;else h=(r-g)/d+4;h*=60;}return [h,s,l];}
function shade(hex,amt){const [r,g,b]=hexToRgb(hex);const t=amt>0?255:0;const p=Math.abs(amt);return rgbToHex(r+(t-r)*p,g+(t-g)*p,b+(t-b)*p);}
function lumOf(hex){const [r,g,b]=hexToRgb(hex);const f=v=>{v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4);};return 0.2126*f(r)+0.7152*f(g)+0.0722*f(b);}

let current = "__BG__";

function applyTheme(hex){
  current = hex;
  const light = lumOf(hex) > 0.5;
  const s = document.documentElement.style;
  s.setProperty('--bg', hex);
  s.setProperty('--panel', light ? shade(hex,-0.05) : shade(hex,0.055));
  s.setProperty('--panel2', light ? shade(hex,-0.02) : shade(hex,0.03));
  s.setProperty('--line', light ? shade(hex,-0.14) : shade(hex,0.14));
  s.setProperty('--fg', light ? '#1b1e26' : '#e8ecf5');
  s.setProperty('--muted', light ? shade(hex,-0.42) : shade(hex,0.42));
  s.setProperty('--chip', light ? shade(hex,-0.09) : shade(hex,0.17));
  $("themeBtn").style.background = hex;
}

let hue = 220, sat = 1, lig = 0.1;

function ligToRf(l){ return l <= 0.5 ? (l/0.5)*0.55 : 0.55 + (l-0.5)/0.5*0.45; }
function rfToLig(r){ r = Math.max(0, Math.min(1, r)); return r <= 0.55 ? (r/0.55)*0.5 : 0.5 + (r-0.55)/0.45*0.5; }

function paintKnob(){
  const ring = $("ring"), k = $("knob");
  const max = ring.clientWidth/2 - 9;
  const a = (hue - 90) * Math.PI/180;
  const d = ligToRf(lig) * max;
  k.style.left = (ring.clientWidth/2 + Math.cos(a)*d) + "px";
  k.style.top = (ring.clientWidth/2 + Math.sin(a)*d) + "px";
  k.style.background = `hsl(${hue} ${Math.round(sat*100)}% ${Math.round(lig*100)}%)`;
}

function pickFromPoint(x, y){
  const r = $("ring").getBoundingClientRect();
  const cx = r.left + r.width/2, cy = r.top + r.height/2;
  const dx = x - cx, dy = y - cy;
  let ang = Math.atan2(dy, dx) * 180/Math.PI + 90;
  if (ang < 0) ang += 360;
  hue = ang;
  const rf = Math.sqrt(dx*dx + dy*dy) / (r.width/2);
  lig = Math.max(0.02, Math.min(0.98, rfToLig(rf)));
  $("light").value = Math.round(lig*100);
  const [rr,gg,bb] = hsl2rgb(hue, sat, lig);
  applyTheme(rgbToHex(rr,gg,bb));
  paintKnob();
}

let dragging = false;
$("ring").addEventListener("pointerdown", e => { dragging = true; pickFromPoint(e.clientX, e.clientY); e.preventDefault(); });
window.addEventListener("pointermove", e => { if (dragging) pickFromPoint(e.clientX, e.clientY); });
window.addEventListener("pointerup", () => dragging = false);

$("light").addEventListener("input", e => {
  lig = parseInt(e.target.value, 10) / 100;
  const [rr,gg,bb] = hsl2rgb(hue, sat, lig);
  applyTheme(rgbToHex(rr,gg,bb));
  paintKnob();
});

$("themeBtn").onclick = () => {
  const p = $("picker");
  p.classList.toggle("show");
  if (p.classList.contains("show")) {
    const [hh,ss,ll] = rgb2hsl(...hexToRgb(current));
    hue = hh; sat = 1; lig = ll;
    $("light").value = Math.round(ll*100);
    paintKnob();
  }
};

$("applyBtn").onclick = async () => {
  const r = await api("/api/theme", {bg: current});
  $("applyBtn").textContent = r && r.ok ? "已保存" : "保存失败";
  setTimeout(() => $("applyBtn").textContent = "保存到两端", 1400);
};

$("resetBtn").onclick = async () => {
  applyTheme("#12141a");
  const [hh,ss,ll] = rgb2hsl(18,20,26);
  hue = hh; sat = ss; lig = ll;
  $("light").value = Math.round(ll*100);
  paintKnob();
  await api("/api/theme", {bg: "#12141a"});
};

applyTheme(current);

refresh(true);
refreshOffers();
setInterval(refresh, 1200);
setInterval(refreshOffers, 1500);
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "LanClipboard/1.1"

    def _send(self, code, body=b"", ctype="application/json; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"))

    def _send_file(self, fp, ctype):
        """支持 Range 分段，音视频才能拖动进度条；大文件边读边发。"""
        size = os.path.getsize(fp)
        start, end, code = 0, size - 1, 200
        m = re.match(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if m and size > 0:
            g1, g2 = m.group(1), m.group(2)
            if g1:
                start = int(g1)
                if g2:
                    end = min(int(g2), size - 1)
            elif g2:
                start = max(0, size - int(g2))
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                return
            code = 206
        length = end - start + 1
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        if code == 206:
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        self.end_headers()
        try:
            with open(fp, "rb") as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            self._send(200, page_html().encode("utf-8"), "text/html; charset=utf-8")
        elif path == "/api/list":
            with _lock:
                body = json.dumps(items, ensure_ascii=False).encode("utf-8")
            self._send(200, body)
        elif path == "/api/offers":
            with _lock:
                prune_offers()
                snapshot = list(OFFERS.values())
            self._json(snapshot)
        elif path == "/api/theme":
            self._json({"bg": load_theme()})
        elif path.startswith("/files/"):
            name = os.path.basename(path[len("/files/"):])
            fp = os.path.join(FILES, name)
            if not os.path.isfile(fp):
                return self._send(404, b'{"error":"not found"}')
            ext = os.path.splitext(name)[1].lower()
            ctype = {
                ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".gif": "image/gif", ".webp": "image/webp", ".bmp": "image/bmp",
            }.get(ext) or mimetypes.guess_type(name)[0] or "application/octet-stream"
            self._send_file(fp, ctype)
        elif path == "/favicon.ico":
            fpi = os.path.join(HERE, "favicon.ico")
            if os.path.isfile(fpi):
                with open(fpi, "rb") as f:
                    self._send(200, f.read(), "image/x-icon")
            else:
                self._send(204)
        else:
            self._send(404, b'{"error":"not found"}')

    def _handle_upload(self):
        """流式接收原始二进制：边收边写盘，内存占用恒定，支持大文件。"""
        name = urllib.parse.unquote(self.headers.get("X-File-Name") or "") or "文件"
        name = name[:120]
        src = urllib.parse.unquote(self.headers.get("X-Src") or "")[:8]
        kind = (self.headers.get("X-Kind") or "file").lower()
        offer_id = (self.headers.get("X-Offer-Id") or "").strip()[:16]
        is_img = kind == "image"
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except Exception:
            length = 0
        if length <= 0:
            return self._json({"error": "empty"}, 400)
        limit = (MAX_FILE_MB) * 1024 * 1024
        if length > limit:
            self.close_connection = True
            return self._json({"error": "too large", "limit_mb": MAX_FILE_MB}, 413)
        ext = os.path.splitext(name)[1].lower().lstrip(".")
        ext = re.sub(r"[^a-z0-9]", "", ext)[:8] or ("png" if is_img else "bin")
        fid = uuid.uuid4().hex[:12]
        fname = "%s.%s" % (fid, ext)
        tmp = os.path.join(FILES, fname + ".part")
        received = 0
        mark = 0
        if offer_id:
            with _lock:
                o = OFFERS.get(offer_id)
                if o is not None:
                    o["status"] = "receiving"
                    o["recv"] = 0
        try:
            with open(tmp, "wb") as f:
                while received < length:
                    chunk = self.rfile.read(min(262144, length - received))
                    if not chunk:
                        break
                    f.write(chunk)
                    received += len(chunk)
                    if offer_id and received - mark >= 262144:
                        mark = received
                        with _lock:
                            o = OFFERS.get(offer_id)
                            if o is not None:
                                o["recv"] = received
                                o["status"] = "receiving"
        except Exception:
            try:
                os.remove(tmp)
            except Exception:
                pass
            if offer_id:
                with _lock:
                    OFFERS.pop(offer_id, None)
            return self._json({"error": "write failed"}, 500)
        if received != length:
            try:
                os.remove(tmp)
            except Exception:
                pass
            if offer_id:
                with _lock:
                    OFFERS.pop(offer_id, None)
            return self._json({"error": "incomplete"}, 400)
        os.replace(tmp, os.path.join(FILES, fname))
        item = {
            "id": fid,
            "type": "image" if is_img else "file",
            "file": fname,
            "name": name,
            "size": received,
            "text": "",
            "ts": time.time(),
            "src": src,
        }
        with _lock:
            items.insert(0, item)
            del items[MAX_ITEMS:]
            save_items(items)
            if offer_id:
                OFFERS.pop(offer_id, None)
        return self._json(item)

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/upload":
            return self._handle_upload()
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            data = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)

        if path == "/api/add":
            src = (data.get("src") or "")[:8]
            if data.get("type") in ("image", "file"):
                durl = data.get("data") or ""
                m = re.match(r"data:([^;,]*);base64,(.*)$", durl, re.S)
                if not m:
                    return self._json({"error": "bad data"}, 400)
                mime = (m.group(1) or "").lower()
                try:
                    blob = base64.b64decode(m.group(2), validate=False)
                except Exception:
                    return self._json({"error": "bad base64"}, 400)
                is_img = mime.startswith("image/") or mime == ""
                limit = (MAX_IMAGE_MB if is_img else MAX_FILE_MB) * 1024 * 1024
                if len(blob) > limit:
                    return self._json({"error": "too large"}, 400)
                name = (data.get("name") or ("截图" if is_img else "文件"))[:120]
                ext = os.path.splitext(name)[1].lower().lstrip(".")
                if is_img and (mime.startswith("image/")):
                    ext = ext or mime.split("/", 1)[1].lower()
                if ext == "jpeg":
                    ext = "jpg"
                ext = re.sub(r"[^a-z0-9]", "", ext)[:8] or ("png" if is_img else "bin")
                fid = uuid.uuid4().hex[:12]
                fname = "%s.%s" % (fid, ext)
                with open(os.path.join(FILES, fname), "wb") as f:
                    f.write(blob)
                item = {
                    "id": fid,
                    "type": "image" if is_img else "file",
                    "file": fname,
                    "name": name,
                    "mime": mime,
                    "size": len(blob),
                    "text": "",
                    "ts": time.time(),
                    "src": src,
                }
            else:
                text = (data.get("text") or "").strip()
                if not text:
                    return self._json({"error": "empty"}, 400)
                text = text.replace("\r\n", "\n")
                item = {
                    "id": uuid.uuid4().hex[:12],
                    "type": "text",
                    "text": text[:20000],
                    "ts": time.time(),
                    "src": src,
                }
            with _lock:
                items.insert(0, item)
                del items[MAX_ITEMS:]
                save_items(items)
            return self._json(item)

        if path == "/api/offer":
            name = (data.get("name") or "文件")[:120]
            try:
                size = int(data.get("size") or 0)
            except Exception:
                size = 0
            oid = uuid.uuid4().hex[:12]
            with _lock:
                prune_offers()
                OFFERS[oid] = {
                    "id": oid,
                    "name": name,
                    "size": size,
                    "kind": (data.get("kind") or "file")[:8],
                    "src": (data.get("src") or "")[:8],
                    "sid": (data.get("sid") or "")[:16],
                    "status": "pending",
                    "ts": time.time(),
                }
            return self._json({"id": oid, "status": "pending"})

        if path == "/api/offer/accept":
            oid = data.get("id")
            with _lock:
                o = OFFERS.get(oid)
                if not o:
                    return self._json({"error": "not found"}, 404)
                o["status"] = "accepted"
                o["accepted_ts"] = time.time()
            return self._json({"ok": True})

        if path == "/api/offer/reject":
            oid = data.get("id")
            with _lock:
                o = OFFERS.get(oid)
                if not o:
                    return self._json({"error": "not found"}, 404)
                o["status"] = "rejected"
            return self._json({"ok": True})

        if path == "/api/theme":
            bg = (data.get("bg") or "").strip()
            if not re.match(r"^#[0-9a-fA-F]{6}$", bg):
                return self._json({"error": "bad color"}, 400)
            save_theme(bg.lower())
            return self._json({"ok": True, "bg": bg.lower()})

        if path == "/api/del":
            target = data.get("id")
            gone = []
            with _lock:
                kept = []
                for it in items:
                    if it.get("id") == target:
                        if it.get("file"):
                            gone.append(os.path.join(FILES, it["file"]))
                        continue
                    kept.append(it)
                items.clear()
                items.extend(kept)
                save_items(items)
            for fp in gone:
                _rm_async(fp)
            return self._json({"ok": True})

        if path == "/api/clear":
            gone = []
            with _lock:
                for it in items:
                    if it.get("file"):
                        gone.append(os.path.join(FILES, it["file"]))
                items.clear()
                save_items(items)
            for fp in gone:
                _rm_async(fp)
            return self._json({"ok": True})

        self._json({"error": "not found"}, 404)

    def log_message(self, fmt, *args):
        pass


def main():
    ip = lan_ip()
    print("局域网剪贴板已启动")
    print("  本机访问: http://127.0.0.1:%d/" % PORT)
    print("  手机访问: http://%s:%d/" % (ip, PORT))
    print("  按 Ctrl+C 退出")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open("http://127.0.0.1:%d/" % PORT)).start()
    srv = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()