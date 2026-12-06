#!/usr/bin/env python3
"""AV Tools Helper - the local engine behind AV Tools (yt-dlp + ffmpeg).

Runs only on this device and listens on 127.0.0.1. The web UI talks to it
directly, so nothing you download or convert ever leaves your computer.
"""
from __future__ import annotations

import argparse
import html as htmllib
import json
import os
import platform
import queue
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, unquote, urljoin, urlparse
from urllib.request import Request, urlopen

APP = "AV Tools Helper"
VERSION = "1.0.0"
PORTS = list(range(47321, 47326))
BASE = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))

AUDIO_FORMATS = {"mp3", "m4a", "opus", "flac", "wav", "aac"}
VIDEO_FORMATS = {"mp4", "mkv", "webm"}
COOKIE_BROWSERS = {"", "chrome", "firefox", "edge", "brave", "opera", "vivaldi", "chromium", "safari"}
EMBED_THUMB_OK = {"mp3", "m4a", "mp4", "mkv", "opus", "flac"}

LOCK = threading.RLock()
JOBS: dict[str, dict] = {}
CANCELS: dict[str, threading.Event] = {}
PROCS: dict[str, subprocess.Popen] = {}
UPLOADS: dict[str, Path] = {}


# --------------------------------------------------------------------------- paths / config
def config_dir() -> Path:
    if os.name == "nt":
        root = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = root / "AVTools"
    d.mkdir(parents=True, exist_ok=True)
    return d


CONF_DIR = config_dir()
CONF_FILE = CONF_DIR / "config.json"
HIST_FILE = CONF_DIR / "history.json"
UPLOAD_DIR = CONF_DIR / "uploads"

DEFAULTS = {
    "download_dir": str(Path.home() / "Downloads" / "AV Tools"),
    "concurrent": 3,
    "cookies_browser": "",
    "rate_limit": "",
    "embed_thumbnail": True,
    "embed_metadata": True,
    "subtitles": False,
    "sub_langs": "en",
    "video_quality": "best",
    "video_format": "mp4",
    "audio_format": "mp3",
    "audio_quality": "best",
}


def load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


CONF = load_json(CONF_FILE, {})
if not isinstance(CONF, dict):
    CONF = {}
if not CONF.get("token"):
    CONF["token"] = secrets.token_urlsafe(24)
CONF.setdefault("settings", {})
for _k, _v in DEFAULTS.items():
    CONF["settings"].setdefault(_k, _v)
save_json(CONF_FILE, CONF)
HISTORY: list[dict] = load_json(HIST_FILE, [])
if not isinstance(HISTORY, list):
    HISTORY = []


def settings() -> dict:
    return CONF["settings"]


def ui_url() -> str:
    env = os.environ.get("AVTOOLS_UI_URL", "").strip()
    if env:
        return env
    try:
        return (BASE / "ui_url.txt").read_text(encoding="utf-8").strip()
    except Exception:
        return ""


def ui_origin() -> str:
    u = urlparse(ui_url())
    return f"{u.scheme}://{u.netloc}" if u.scheme and u.netloc else ""


# --------------------------------------------------------------------------- tools
def ytdlp():
    try:
        import yt_dlp  # noqa: WPS433
        return yt_dlp
    except Exception as exc:  # pragma: no cover
        raise RuntimeError("yt-dlp is not available in this build") from exc


def ytdlp_version() -> str:
    try:
        from yt_dlp.version import __version__
        return __version__
    except Exception:
        return ""


def find_ffmpeg() -> str | None:
    bundled = None
    try:
        import imageio_ffmpeg
        bundled = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        pass
    return shutil.which("ffmpeg") or (bundled if bundled and Path(bundled).exists() else None)


def find_deno() -> str | None:
    exe = "deno.exe" if os.name == "nt" else "deno"
    for cand in (BASE / "bin" / exe, BASE / exe):
        if cand.exists():
            return str(cand)
    return shutil.which("deno")


_deno = find_deno()
if _deno:
    os.environ["PATH"] = str(Path(_deno).parent) + os.pathsep + os.environ.get("PATH", "")


def parse_rate(value: str) -> int | None:
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([kKmM]?)\s*", value or "")
    if not m:
        return None
    n = float(m.group(1))
    mult = {"": 1, "k": 1024, "m": 1024 * 1024}[m.group(2).lower()]
    return int(n * mult) or None


# --------------------------------------------------------------------------- helpers
ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def clean_err(msg) -> str:
    s = ANSI.sub("", str(msg)).strip()
    s = re.sub(r"^(ERROR:\s*)+", "", s)
    first = s.splitlines()[0] if s else "Unknown error"
    low = first.lower()
    if "sign in to confirm" in low or "login required" in low or "cookies" in low and "browser" in low:
        first += "  Tip: choose your browser under Settings > Cookies from browser."
    elif "unsupported url" in low or "no video formats" in low:
        first = "No downloadable video or audio was found at this link."
    elif "ffmpeg" in low and ("not found" in low or "not installed" in low):
        first += "  Tip: ffmpeg is missing on this device."
    return first[:360]


def valid_url(u: str) -> bool:
    p = urlparse((u or "").strip())
    return p.scheme in ("http", "https") and bool(p.netloc)


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for i in range(1, 1000):
        cand = path.with_name(f"{path.stem} ({i}){path.suffix}")
        if not cand.exists():
            return cand
    return path.with_name(f"{path.stem} ({uuid.uuid4().hex[:6]}){path.suffix}")


def safe_name(name: str) -> str:
    name = os.path.basename(name.replace("\\", "/")) or "file"
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "file"
    return name[:180]


def to_seconds(v) -> float | None:
    if v is None or str(v).strip() == "":
        return None
    parts = str(v).strip().split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) > 3 or any(n < 0 for n in nums):
        return None
    total = 0.0
    for n in nums:
        total = total * 60 + n
    return total


def now() -> float:
    return time.time()


def public_job(j: dict) -> dict:
    return {k: v for k, v in j.items() if not k.startswith("_")}


def new_job(jtype: str, **fields) -> dict:
    jid = uuid.uuid4().hex[:12]
    job = {
        "id": jid, "type": jtype, "status": "queued", "percent": 0.0, "speed": None, "eta": None,
        "stage": "Waiting", "size": None, "file": None, "error": None, "created": now(),
        "finished": None, "title": fields.pop("title", "") or "", "thumbnail": fields.pop("thumbnail", "") or "",
        "site": fields.pop("site", "") or "", "url": fields.pop("url", ""),
    }
    job.update(fields)
    with LOCK:
        JOBS[jid] = job
        CANCELS[jid] = threading.Event()
    return job


def add_history(job: dict) -> None:
    entry = {
        "id": job["id"], "title": job["title"], "kind": job.get("kind"), "type": job["type"],
        "site": job.get("site"), "url": job.get("url"), "file": job.get("file"), "size": job.get("size"),
        "format": job.get("format"), "ts": job.get("finished") or now(), "thumbnail": job.get("thumbnail"),
    }
    with LOCK:
        HISTORY.insert(0, entry)
        del HISTORY[500:]
        save_json(HIST_FILE, HISTORY)


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------- yt-dlp
def base_opts() -> dict:
    cfg = settings()
    o = {
        "quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True,
        "retries": 10, "fragment_retries": 10, "file_access_retries": 5, "extractor_retries": 3,
        "socket_timeout": 25, "concurrent_fragment_downloads": 8, "windowsfilenames": True,
        "trim_file_name": 150, "color": {"stdout": "never", "stderr": "never"},
    }
    ff = find_ffmpeg()
    if ff:
        o["ffmpeg_location"] = ff
    if cfg.get("cookies_browser"):
        o["cookiesfrombrowser"] = (cfg["cookies_browser"],)
    rate = parse_rate(cfg.get("rate_limit", ""))
    if rate:
        o["ratelimit"] = rate
    if _deno:
        o["js_runtimes"] = {"deno": {"path": _deno}}
    return o


def ytdlp_info(url: str) -> dict:
    yt = ytdlp()
    opts = base_opts()
    opts.update({"skip_download": True, "extract_flat": "in_playlist", "playlistend": 500})
    with yt.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if not info:
        raise RuntimeError("Nothing found at this link")
    site = info.get("extractor_key") or info.get("ie_key") or ""
    if info.get("_type") == "playlist" or info.get("entries") is not None:
        items = []
        for e in info.get("entries") or []:
            if not e:
                continue
            u = e.get("webpage_url") or e.get("url")
            if not u or not valid_url(u):
                continue
            thumb = e.get("thumbnail") or ((e.get("thumbnails") or [{}])[-1].get("url") if e.get("thumbnails") else "")
            items.append({"url": u, "title": e.get("title") or u, "duration": e.get("duration"),
                          "thumbnail": thumb or "", "uploader": e.get("uploader") or e.get("channel") or ""})
        return {"type": "playlist", "title": info.get("title") or "Playlist", "site": site,
                "uploader": info.get("uploader") or info.get("channel") or "", "items": items}
    heights = sorted({int(f["height"]) for f in info.get("formats") or []
                      if f.get("height") and f.get("vcodec") not in (None, "none")}, reverse=True)
    return {
        "type": "video", "title": info.get("title") or url, "site": site, "uploader": info.get("uploader") or info.get("channel") or "",
        "duration": info.get("duration"), "thumbnail": info.get("thumbnail") or "", "url": info.get("webpage_url") or url,
        "heights": heights, "also_playlist": bool(re.search(r"[?&]list=", url)),
    }


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/131.0.0.0 Safari/537.36")
MEDIA_EXT = re.compile(r"\.(mp4|m4v|mov|webm|mkv|m3u8|mp3|m4a|aac|ogg|oga|opus|flac|wav)$", re.I)
MEDIA_FIND = re.compile(r"https?:(?:\\?/){2}[^\s\"'<>()]+?\.(?:mp4|m4v|webm|m3u8|mp3|m4a|aac|ogg|opus)(?:\?[^\s\"'<>()]*)?", re.I)
CTYPE_EXT = {"video/mp4": "mp4", "video/webm": "webm", "video/quicktime": "mov", "video/x-matroska": "mkv", "audio/mpeg": "mp3",
             "audio/mp4": "m4a", "audio/aac": "aac", "audio/ogg": "ogg", "audio/webm": "webm", "audio/flac": "flac",
             "audio/wav": "wav", "audio/x-wav": "wav", "audio/opus": "opus"}
HLS_TYPES = ("application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/mpegurl", "audio/x-mpegurl")


def looks_direct(url: str) -> bool:
    return bool(MEDIA_EXT.search(urlparse(url).path))


def http_open(url: str, headers: dict | None = None, timeout: int = 25):
    return urlopen(Request(url, headers={"User-Agent": UA, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9",
                                         **(headers or {})}), timeout=timeout)


def title_from_url(url: str) -> str:
    p = urlparse(url)
    base = unquote(Path(p.path).stem) if p.path.strip("/") else ""
    return base or p.netloc.replace("www.", "")


def meta_tags(page: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for tag in re.findall(r"<meta\s[^>]*>", page, re.I):
        attrs = {k.lower(): htmllib.unescape(v) for k, _, v in re.findall(r"([\w:-]+)\s*=\s*([\"'])(.*?)\2", tag, re.S)}
        key = (attrs.get("property") or attrs.get("name") or "").lower()
        if key and attrs.get("content"):
            out.setdefault(key, []).append(attrs["content"].strip())
    return out


def sniff(url: str) -> dict:
    """Look at a link (or the page behind it) and list direct media files found there."""
    with http_open(url) as r:
        final = r.geturl()
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if ctype.startswith(("video/", "audio/")) or ctype in HLS_TYPES or (
                ctype == "application/octet-stream" and looks_direct(final)):
            return {"title": title_from_url(final), "image": "", "media": [final], "referer": ""}
        raw = r.read(3_000_000)
    page = raw.decode("utf-8", "replace")
    meta = meta_tags(page)
    found: list[str] = []

    def add(u: str) -> None:
        u = htmllib.unescape(u).replace("\\/", "/").replace("\\u0026", "&").replace("\\u003d", "=").strip()
        u = urljoin(final, u)
        if valid_url(u) and u not in found:
            found.append(u)

    for k in ("og:video:secure_url", "og:video:url", "og:video", "og:audio:secure_url", "og:audio", "twitter:player:stream"):
        for u in meta.get(k, []):
            add(u)
    for m in re.finditer(r"<(?:video|audio|source)\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']", page, re.I):
        add(m.group(1))
    for m in MEDIA_FIND.finditer(page):
        add(m.group(0))
    title = (meta.get("og:title") or meta.get("twitter:title") or [""])[0]
    if not title:
        m = re.search(r"<title[^>]*>(.*?)</title>", page, re.I | re.S)
        title = htmllib.unescape(re.sub(r"\s+", " ", m.group(1))).strip() if m else ""
    image = (meta.get("og:image") or meta.get("twitter:image") or [""])[0]
    return {"title": title or title_from_url(final), "image": urljoin(final, image) if image else "", "media": found[:12],
            "referer": final}


def get_info(url: str) -> dict:
    if not looks_direct(url):
        try:
            return ytdlp_info(url)
        except Exception as first:  # noqa: BLE001
            err = first
    else:
        err = None
    try:
        found = sniff(url)
    except Exception:  # noqa: BLE001
        found = None
    if found and found["media"]:
        return {"type": "video", "title": found["title"], "site": urlparse(url).netloc.replace("www.", ""), "uploader": "",
                "duration": None, "thumbnail": found["image"], "url": url, "heights": [], "also_playlist": False}
    if err:
        raise err
    raise RuntimeError("No downloadable video or audio was found at this link.")


def build_dl_opts(job: dict, hook, pp_hook) -> dict:
    cfg = settings()
    kind, fmt = job["kind"], job["format"]
    root = Path(cfg["download_dir"]) / ("Audio" if kind == "audio" else "Video")
    root.mkdir(parents=True, exist_ok=True)
    o = base_opts()
    o.update({"outtmpl": {"default": str(root / "%(title)s.%(ext)s")}, "progress_hooks": [hook],
              "postprocessor_hooks": [pp_hook]})
    pps = []
    opt = job["options"]
    if opt.get("thumbnail") and fmt in EMBED_THUMB_OK:
        o["writethumbnail"] = True
        pps.append({"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"})
    if kind == "audio":
        o["format"] = "ba/b"
        q = job["quality"]
        pps.append({"key": "FFmpegExtractAudio", "preferredcodec": fmt,
                    "preferredquality": "0" if q == "best" else str(q)})
    else:
        h = job["quality"]
        if h == "best":
            o["format"] = "bv*+ba/b"
        else:
            o["format"] = f"bv*[height<={int(h)}]+ba/b[height<={int(h)}]/bv*+ba/b"
        o["merge_output_format"] = fmt
        o["format_sort"] = ["res", "ext:mp4:m4a"] if fmt == "mp4" else ["res"]
        if opt.get("subtitles"):
            o["writesubtitles"] = True
            o["writeautomaticsub"] = True
            o["subtitleslangs"] = [s.strip() for s in str(cfg.get("sub_langs", "en")).split(",") if s.strip()] or ["en"]
            pps.append({"key": "FFmpegEmbedSubtitle"})
    if opt.get("metadata"):
        pps.append({"key": "FFmpegMetadata", "add_chapters": True, "add_metadata": True})
    if opt.get("thumbnail") and fmt in EMBED_THUMB_OK:
        pps.append({"key": "EmbedThumbnail"})
    o["postprocessors"] = pps
    return o


PP_LABELS = {"Merger": "Merging video and audio", "ExtractAudio": "Converting audio", "EmbedThumbnail": "Adding cover art",
             "Metadata": "Writing tags", "EmbedSubtitle": "Embedding subtitles", "ThumbnailsConvertor": "Preparing cover art",
             "MoveFiles": "Finishing"}


def run_ytdlp(job: dict, extra: dict | None = None) -> None:
    yt = ytdlp()
    cancel = CANCELS[job["id"]]

    def hook(d):
        if cancel.is_set():
            raise Cancelled()
        info = d.get("info_dict") or {}
        with LOCK:
            if not job["title"] and info.get("title"):
                job["title"] = info["title"]
            if not job["thumbnail"] and info.get("thumbnail"):
                job["thumbnail"] = info["thumbnail"]
            if d["status"] == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                done = d.get("downloaded_bytes") or 0
                job["percent"] = round(done / total * 100, 1) if total else job["percent"]
                job["speed"], job["eta"] = d.get("speed"), d.get("eta")
                vc, ac = info.get("vcodec"), info.get("acodec")
                job["stage"] = ("Downloading video" if vc not in (None, "none") and ac in (None, "none") else
                                "Downloading audio" if ac not in (None, "none") and vc in (None, "none") else "Downloading")
                job["status"] = "running"
            elif d["status"] == "finished":
                job["percent"], job["speed"], job["eta"] = 100.0, None, None

    def pp_hook(d):
        if cancel.is_set():
            raise Cancelled()
        if d.get("status") == "started":
            with LOCK:
                job["status"], job["stage"], job["percent"], job["speed"], job["eta"] = (
                    "processing", PP_LABELS.get(d.get("postprocessor", ""), "Processing"), 100.0, None, None)

    opts = build_dl_opts(job, hook, pp_hook)
    if extra:
        opts.update(extra)
    with yt.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(job["url"], download=True)
    if not info:
        raise RuntimeError("Download failed")
    if info.get("_type") == "playlist" and info.get("entries"):
        info = next(e for e in info["entries"] if e)
    path = None
    for rd in info.get("requested_downloads") or []:
        if rd.get("filepath"):
            path = rd["filepath"]
    if not path or not os.path.exists(path):
        path = info.get("filepath") or info.get("_filename")
    with LOCK:
        job["title"] = info.get("title") or job["title"]
        job["thumbnail"] = job["thumbnail"] or info.get("thumbnail") or ""
        job["site"] = job["site"] or info.get("extractor_key") or ""
        job["file"] = path if path and os.path.exists(path) else None
        job["size"] = os.path.getsize(path) if job["file"] else None


# --------------------------------------------------------------------------- ffmpeg convert
def probe_duration(ff: str, path: Path) -> float | None:
    try:
        r = subprocess.run([ff, "-hide_banner", "-i", str(path)], capture_output=True, text=True, timeout=30)
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", r.stderr or "")
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    except Exception:
        pass
    return None


def build_ffmpeg_cmd(ff: str, src: Path, dst: Path, p: dict) -> list[str]:
    fmt, q = p["format"], p.get("quality", "balanced")
    start, end = to_seconds(p.get("start")), to_seconds(p.get("end"))
    cmd = [ff, "-hide_banner", "-y", "-nostdin", "-loglevel", "error", "-progress", "pipe:1", "-nostats"]
    if start:
        cmd += ["-ss", str(start)]
    cmd += ["-i", str(src)]
    if end is not None and end > (start or 0):
        cmd += ["-t", str(end - (start or 0))]
    crf = {"high": "18", "balanced": "23", "small": "28"}.get(q, "23")
    abr = p.get("abr") or {"high": "320k", "balanced": "192k", "small": "128k"}.get(q, "192k")
    maxh = int(p.get("max_height") or 0)
    vf = f"scale=-2:'min({maxh},ih)'" if maxh else None
    if fmt in AUDIO_FORMATS:
        cmd += ["-vn", "-map", "0:a:0"]
        codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", abr], "m4a": ["-c:a", "aac", "-b:a", abr],
                 "aac": ["-c:a", "aac", "-b:a", abr], "opus": ["-c:a", "libopus", "-b:a", abr],
                 "flac": ["-c:a", "flac"], "wav": ["-c:a", "pcm_s16le"]}[fmt]
        cmd += codec
    elif fmt == "gif":
        cmd += ["-an", "-vf", "fps=12,scale=480:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse", "-loop", "0"]
    elif fmt == "webm":
        cmd += ["-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libvpx-vp9", "-crf", str(int(crf) + 9), "-b:v", "0", "-row-mt", "1",
                "-deadline", "good", "-cpu-used", "4", "-c:a", "libopus", "-b:a", abr]
        if vf:
            cmd += ["-vf", vf]
    else:  # mp4 / mkv
        cmd += ["-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264", "-preset", "medium", "-crf", crf, "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", abr]
        if vf:
            cmd += ["-vf", vf]
        if fmt == "mp4":
            cmd += ["-movflags", "+faststart"]
    cmd.append(str(dst))
    return cmd


def run_ffmpeg(job: dict, cmd: list[str], dst: Path, total: float | None = None) -> None:
    """Run ffmpeg with live progress. Raises Cancelled or RuntimeError."""
    cancel = CANCELS[job["id"]]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    PROCS[job["id"]] = proc
    err: list[str] = []
    reader = threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)
    reader.start()
    for line in proc.stdout:
        if cancel.is_set():
            proc.kill()
            break
        if total and line.startswith(("out_time_us=", "out_time_ms=")):
            try:
                with LOCK:
                    job["percent"] = round(min(int(line.split("=")[1]) / 1_000_000 / total * 100, 99.0), 1)
            except ValueError:
                pass
    proc.wait()
    reader.join(3)
    PROCS.pop(job["id"], None)
    if cancel.is_set():
        dst.unlink(missing_ok=True)
        raise Cancelled()
    if proc.returncode != 0:
        dst.unlink(missing_ok=True)
        lines = (err[0] if err else "").strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "ffmpeg failed")


def run_convert(job: dict) -> None:
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg is missing on this device")
    src = UPLOADS.get(job["_upload"])
    if not src or not src.exists():
        raise RuntimeError("Uploaded file not found. Add it again.")
    p = job["_params"]
    out_dir = Path(settings()["download_dir"]) / "Converted"
    out_dir.mkdir(parents=True, exist_ok=True)
    dst = unique_path(out_dir / f"{src.stem}.{p['format']}")
    total = probe_duration(ff, src) or 0
    start, end = to_seconds(p.get("start")) or 0, to_seconds(p.get("end"))
    if end is not None and end > start:
        total = end - start
    elif total:
        total = max(total - start, 0.1)
    with LOCK:
        job["status"], job["stage"] = "running", "Converting"
    run_ffmpeg(job, build_ffmpeg_cmd(ff, src, dst, p), dst, total)
    with LOCK:
        job["file"], job["size"], job["percent"] = str(dst), dst.stat().st_size, 100.0
        job["title"] = job["title"] or src.stem


# --------------------------------------------------------------------------- direct files, HLS and page sniffing
def finish_direct(job: dict, src: Path, name: str, ff: str) -> None:
    kind, fmt = job["kind"], job["format"]
    root = Path(settings()["download_dir"]) / ("Audio" if kind == "audio" else "Video")
    root.mkdir(parents=True, exist_ok=True)
    dst = unique_path(root / f"{name}.{fmt}")
    total = probe_duration(ff, src)
    with LOCK:
        job["status"], job["stage"], job["percent"], job["speed"], job["eta"] = "processing", "Converting", 0.0, None, None
    if src.suffix.lower() == f".{fmt}":
        shutil.move(str(src), str(dst))
    elif kind == "audio":
        q = job["quality"]
        run_ffmpeg(job, build_ffmpeg_cmd(ff, src, dst, {"format": fmt, "quality": "high",
                                                        "abr": None if q == "best" else f"{q}k"}), dst, total)
    else:
        done = False
        if fmt in ("mp4", "mkv"):
            cmd = [ff, "-hide_banner", "-y", "-nostdin", "-loglevel", "error", "-progress", "pipe:1", "-nostats", "-i", str(src),
                   "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy"] + (["-movflags", "+faststart"] if fmt == "mp4" else []) + [str(dst)]
            try:
                run_ffmpeg(job, cmd, dst, total)
                done = True
            except Cancelled:
                raise
            except RuntimeError:
                done = False
        if not done:
            run_ffmpeg(job, build_ffmpeg_cmd(ff, src, dst, {"format": fmt, "quality": "balanced"}), dst, total)
    with LOCK:
        job["file"], job["size"], job["percent"] = str(dst), dst.stat().st_size, 100.0
        job["title"] = job["title"] if job["title"] and job["title"] != job["url"] else name


def run_direct(job: dict, media: str, referer: str, title: str) -> None:
    ff = find_ffmpeg()
    if not ff:
        raise RuntimeError("ffmpeg is missing on this device")
    cancel = CANCELS[job["id"]]
    name = safe_name(title or title_from_url(media))
    headers = {"Referer": referer} if referer else {}
    work = UPLOAD_DIR / f"dl-{job['id']}"
    work.mkdir(parents=True, exist_ok=True)
    try:
        path = urlparse(media).path.lower()
        if path.endswith(".m3u8"):
            src = work / "stream.mkv"
            hdr = "".join(f"{k}: {v}\r\n" for k, v in {"User-Agent": UA, **headers}.items())
            with LOCK:
                job["status"], job["stage"], job["percent"] = "processing", "Downloading stream", 100.0
            cmd = [ff, "-hide_banner", "-y", "-nostdin", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
                   "-headers", hdr, "-i", media, "-map", "0:v?", "-map", "0:a?", "-c", "copy", str(src)]
            run_ffmpeg(job, cmd, src, None)
        else:
            last_err: Exception | None = None
            src = None
            for attempt in range(3):
                try:
                    with http_open(media, headers) as r:
                        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                        if ctype.startswith(("text/", "application/json")):
                            raise RuntimeError("No downloadable video or audio was found at this link.")
                        if ctype in HLS_TYPES:
                            raise RuntimeError("Stream playlist without .m3u8 name is not supported")
                        ext = (CTYPE_EXT.get(ctype) or Path(path).suffix.lstrip(".") or "bin").lower()
                        src = work / f"source.{ext}"
                        total = int(r.headers.get("Content-Length") or 0)
                        limit = parse_rate(settings().get("rate_limit", ""))
                        done, t0, last = 0, time.time(), 0.0
                        csize = 256 * 1024 if not limit else max(4096, min(256 * 1024, int(limit / 8)))
                        with LOCK:
                            job["status"], job["stage"] = "running", "Downloading"
                        with open(src, "wb") as fh:
                            while True:
                                if cancel.is_set():
                                    raise Cancelled()
                                chunk = r.read(csize)
                                if not chunk:
                                    break
                                fh.write(chunk)
                                done += len(chunk)
                                if limit:
                                    while done / limit > time.time() - t0 and not cancel.is_set():
                                        time.sleep(0.1)
                                t = time.time()
                                if t - last > 0.25:
                                    last = t
                                    sp = done / max(t - t0, 0.001)
                                    with LOCK:
                                        job["speed"] = sp
                                        job["eta"] = int((total - done) / sp) if total and sp else None
                                        job["percent"] = round(done / total * 100, 1) if total else job["percent"]
                    last_err = None
                    break
                except (Cancelled, RuntimeError):
                    raise
                except (URLError, OSError, ValueError) as exc:
                    last_err = exc
                    time.sleep(1.5 * (attempt + 1))
            if last_err or not src:
                raise RuntimeError(f"Could not download the file: {last_err}")
        finish_direct(job, src, name, ff)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def run_sniffed(job: dict) -> None:
    found = sniff(job["url"])
    if not found["media"]:
        raise RuntimeError("No downloadable video or audio was found at this link.")
    title = job["title"] if job["title"] and job["title"] != job["url"] else found["title"]
    with LOCK:
        job["title"] = job["title"] or title
        job["thumbnail"] = job["thumbnail"] or found["image"]
        job["stage"], job["percent"] = "Found a file", 0.0
    err: Exception | None = None
    for media in found["media"]:
        try:
            run_direct(job, media, found["referer"], title)
            return
        except Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            err = exc
    raise err or RuntimeError("No downloadable video or audio was found at this link.")


def run_download(job: dict) -> None:
    """Best effort chain: yt-dlp, yt-dlp with other player clients, then the media found on the page."""
    cancel = CANCELS[job["id"]]
    if looks_direct(job["url"]):
        return run_direct(job, job["url"], "", job["title"] or title_from_url(job["url"]))
    first: Exception | None = None
    attempts = [None]
    if re.search(r"(youtube\.com|youtu\.be)", job["url"], re.I):
        attempts.append({"extractor_args": {"youtube": {"player_client": ["tv", "web_safari", "android_vr"]}}})
    for extra in attempts:
        try:
            return run_ytdlp(job, extra)
        except Cancelled:
            raise
        except Exception as exc:  # noqa: BLE001
            if cancel.is_set():
                raise Cancelled()
            first = first or exc
            with LOCK:
                job["stage"], job["percent"], job["status"] = "Trying another way", 0.0, "running"
    try:
        return run_sniffed(job)
    except Cancelled:
        raise
    except Exception:  # noqa: BLE001
        raise first or RuntimeError("Download failed")


def cleanup_upload(upload_id: str) -> None:
    path = UPLOADS.pop(upload_id, None)
    if path:
        shutil.rmtree(path.parent, ignore_errors=True)


# --------------------------------------------------------------------------- scheduler
def run_job(job: dict) -> None:
    jid = job["id"]
    try:
        with LOCK:
            job["status"], job["stage"] = "running", "Starting"
        if job["type"] == "download":
            run_download(job)
        else:
            run_convert(job)
        with LOCK:
            job["status"], job["stage"], job["percent"] = "done", "Done", 100.0
            job["speed"] = job["eta"] = None
            job["finished"] = now()
        add_history(job)
    except Cancelled:
        with LOCK:
            job["status"], job["stage"], job["finished"] = "cancelled", "Cancelled", now()
            job["speed"] = job["eta"] = None
    except BaseException as exc:  # noqa: BLE001
        if CANCELS[jid].is_set():
            with LOCK:
                job["status"], job["stage"], job["finished"] = "cancelled", "Cancelled", now()
        else:
            if os.environ.get("AVTOOLS_DEBUG"):
                traceback.print_exc()
            with LOCK:
                job["status"], job["stage"], job["finished"] = "error", "Failed", now()
                job["error"] = clean_err(exc)
                job["speed"] = job["eta"] = None
    finally:
        if job["type"] == "convert":
            cleanup_upload(job.get("_upload", ""))


def scheduler() -> None:
    while True:
        time.sleep(0.25)
        with LOCK:
            running = sum(1 for j in JOBS.values() if j["status"] in ("running", "processing") or j.get("_started") and j["status"] == "queued")
            limit = max(1, min(8, int(settings().get("concurrent", 3))))
            queued = sorted((j for j in JOBS.values() if j["status"] == "queued" and not j.get("_started")), key=lambda j: j["created"])
            for j in queued[: max(0, limit - running)]:
                j["_started"] = True
                threading.Thread(target=run_job, args=(j,), daemon=True).start()


# --------------------------------------------------------------------------- HTTP
def reveal(path: Path) -> None:
    try:
        if os.name == "nt":
            if path.is_file():
                subprocess.Popen(["explorer", f"/select,{path}"])
            else:
                os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])
    except Exception:
        pass


def inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except Exception:
        return False


class Handler(BaseHTTPRequestHandler):
    server_version = "AVToolsHelper/" + VERSION
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silence default logging
        pass

    # ---- plumbing
    def origin(self) -> str:
        return self.headers.get("Origin", "")

    def cors(self) -> None:
        o = self.origin()
        if o:
            self.send_header("Access-Control-Allow-Origin", o)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-AV-Token")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Private-Network", "true")
        self.send_header("Access-Control-Max-Age", "600")

    def send_json(self, data, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def fail(self, status: int, msg: str) -> None:
        self.close_connection = True  # request body may be unread
        self.send_json({"error": msg}, status)

    def host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1")

    def origin_ok(self) -> bool:
        o = self.origin()
        if not o:
            return True
        allowed = ui_origin()
        if allowed and o == allowed:
            return True
        host = urlparse(o).hostname or ""
        return host in ("localhost", "127.0.0.1") or (not allowed and bool(os.environ.get("AVTOOLS_ANY_ORIGIN")))

    def authed(self) -> bool:
        tok = self.headers.get("X-AV-Token", "")
        return bool(tok) and secrets.compare_digest(tok, CONF["token"])

    def body_json(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            raise ValueError("Request too large")
        raw = self.rfile.read(n) if n else b"{}"
        data = json.loads(raw.decode("utf-8") or "{}")
        return data if isinstance(data, dict) else {}

    # ---- verbs
    def do_OPTIONS(self):
        self.send_response(204)
        self.cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method: str) -> None:
        if not self.host_ok():
            return self.fail(403, "Bad host")
        u = urlparse(self.path)
        path = u.path.rstrip("/") or "/"
        if method == "GET" and path == "/":
            return self.home()
        if path == "/api/health":
            return self.send_json({"app": "avtools-helper", "name": APP, "version": VERSION, "paired": self.authed()})
        if not path.startswith("/api/"):
            return self.fail(404, "Not found")
        if not self.origin_ok():
            return self.fail(403, "This site is not allowed to use the helper")
        if not self.authed():
            return self.fail(401, "Pairing required")
        try:
            self.api(method, path, parse_qs(u.query))
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            self.fail(400, clean_err(exc))
        except Exception as exc:  # noqa: BLE001
            if os.environ.get("AVTOOLS_DEBUG"):
                traceback.print_exc()
            self.fail(500, clean_err(exc))

    def home(self) -> None:
        link = ui_url()
        href = f"{link}#pair={CONF['token']}" if link else ""
        html = f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>AV Tools Helper</title><body style="margin:0;min-height:100vh;display:grid;place-items:center;background:#07070b;color:#f3f3f8;font:16px system-ui,sans-serif">
<div style="padding:32px 36px;border:1px solid #ffffff22;border-radius:22px;background:#ffffff0a;max-width:420px">
<h2 style="margin:0 0 6px">AV Tools Helper is running</h2><p style="color:#9a9aac;margin:0 0 18px">Version {VERSION}. Everything stays on this device.</p>
{f'<a href="{href}" style="display:inline-block;padding:12px 20px;border-radius:14px;background:#8b5cf6;color:#fff;text-decoration:none;font-weight:600">Open AV Tools</a>' if href else '<p>Open your AV Tools page to connect.</p>'}
</div></body>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(html)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(html)

    # ---- API
    def api(self, method: str, path: str, q: dict) -> None:
        cfg = settings()
        if method == "GET" and path == "/api/state":
            ff = find_ffmpeg()
            return self.send_json({
                "version": VERSION, "ytdlp": ytdlp_version(), "ffmpeg": bool(ff), "deno": bool(_deno),
                "platform": platform.system(), "settings": cfg,
                "jobs": [public_job(j) for j in sorted(JOBS.values(), key=lambda j: -j["created"])],
            })
        if method == "GET" and path == "/api/jobs":
            return self.send_json({"jobs": [public_job(j) for j in sorted(JOBS.values(), key=lambda j: -j["created"])]})
        if method == "PUT" and path == "/api/settings":
            return self.send_json({"settings": self.update_settings(self.body_json())})
        if method == "POST" and path == "/api/info":
            url = str(self.body_json().get("url", "")).strip()
            if not valid_url(url):
                raise ValueError("Enter a link that starts with http:// or https://")
            return self.send_json(get_info(url))
        if method == "POST" and path == "/api/download":
            return self.send_json({"jobs": self.create_downloads(self.body_json())})
        if method == "PUT" and path == "/api/upload":
            return self.upload(q)
        if method == "POST" and path == "/api/convert":
            return self.send_json({"job": self.create_convert(self.body_json())})
        if method == "POST" and path == "/api/jobs/clear":
            with LOCK:
                for jid in [i for i, j in JOBS.items() if j["status"] in ("done", "error", "cancelled")]:
                    JOBS.pop(jid, None)
                    CANCELS.pop(jid, None)
            return self.send_json({"ok": True})
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})(?:/(cancel|retry))?", path)
        if m:
            return self.job_action(method, m.group(1), m.group(2))
        if method == "GET" and path == "/api/update-check":
            cur = ytdlp_version()
            try:
                with http_open("https://pypi.org/pypi/yt-dlp/json", timeout=8) as r:
                    latest = json.loads(r.read().decode())["info"]["version"]
            except Exception:  # noqa: BLE001
                return self.send_json({"current": cur, "latest": "", "outdated": False, "error": "Could not reach the update server"})
            key = lambda v: tuple(int(x) for x in re.findall(r"\d+", v))  # noqa: E731
            return self.send_json({"current": cur, "latest": latest, "outdated": bool(cur) and key(latest) > key(cur)})
        if method == "POST" and path == "/api/open":
            return self.open_item(self.body_json())
        if method == "GET" and path == "/api/history":
            with LOCK:
                items = [dict(h, exists=bool(h.get("file")) and os.path.exists(h["file"])) for h in HISTORY]
            return self.send_json({"history": items})
        if method == "DELETE" and path == "/api/history":
            with LOCK:
                HISTORY.clear()
                save_json(HIST_FILE, HISTORY)
            return self.send_json({"ok": True})
        m = re.fullmatch(r"/api/history/([0-9a-f]{12})", path)
        if method == "DELETE" and m:
            with LOCK:
                HISTORY[:] = [h for h in HISTORY if h["id"] != m.group(1)]
                save_json(HIST_FILE, HISTORY)
            return self.send_json({"ok": True})
        if method == "POST" and path == "/api/quit":
            self.send_json({"ok": True})
            threading.Thread(target=lambda: (time.sleep(0.3), os._exit(0)), daemon=True).start()
            return
        self.fail(404, "Unknown endpoint")

    def update_settings(self, body: dict) -> dict:
        cfg = settings()
        if "download_dir" in body:
            d = Path(str(body["download_dir"]).strip()).expanduser()
            if not d.is_absolute():
                raise ValueError("Download folder must be a full path")
            d.mkdir(parents=True, exist_ok=True)
            cfg["download_dir"] = str(d)
        if "concurrent" in body:
            cfg["concurrent"] = max(1, min(8, int(body["concurrent"])))
        if "cookies_browser" in body:
            if body["cookies_browser"] not in COOKIE_BROWSERS:
                raise ValueError("Unknown browser")
            cfg["cookies_browser"] = body["cookies_browser"]
        if "rate_limit" in body:
            rl = str(body["rate_limit"]).strip()
            if rl and parse_rate(rl) is None:
                raise ValueError("Speed limit looks like 500K or 5M")
            cfg["rate_limit"] = rl
        for k in ("embed_thumbnail", "embed_metadata", "subtitles"):
            if k in body:
                cfg[k] = bool(body[k])
        if "sub_langs" in body:
            cfg["sub_langs"] = re.sub(r"[^A-Za-z0-9_,.\-]", "", str(body["sub_langs"]))[:60] or "en"
        if "video_format" in body and body["video_format"] in VIDEO_FORMATS:
            cfg["video_format"] = body["video_format"]
        if "audio_format" in body and body["audio_format"] in AUDIO_FORMATS:
            cfg["audio_format"] = body["audio_format"]
        if "video_quality" in body and re.fullmatch(r"best|\d{3,4}", str(body["video_quality"])):
            cfg["video_quality"] = str(body["video_quality"])
        if "audio_quality" in body and re.fullmatch(r"best|\d{2,3}", str(body["audio_quality"])):
            cfg["audio_quality"] = str(body["audio_quality"])
        with LOCK:
            save_json(CONF_FILE, CONF)
        return cfg

    def create_downloads(self, body: dict) -> list[dict]:
        cfg = settings()
        kind = body.get("kind")
        if kind not in ("video", "audio"):
            raise ValueError("Choose video or audio")
        fmt = str(body.get("format") or cfg["video_format" if kind == "video" else "audio_format"]).lower()
        if fmt not in (VIDEO_FORMATS if kind == "video" else AUDIO_FORMATS):
            raise ValueError("Unsupported format")
        quality = str(body.get("quality") or "best")
        if not re.fullmatch(r"best|\d{2,4}", quality):
            raise ValueError("Unsupported quality")
        o = body.get("options") or {}
        options = {"thumbnail": bool(o.get("thumbnail", cfg["embed_thumbnail"])),
                   "metadata": bool(o.get("metadata", cfg["embed_metadata"])),
                   "subtitles": bool(o.get("subtitles", cfg["subtitles"]))}
        items = body.get("items") or []
        if not isinstance(items, list) or not items or len(items) > 500:
            raise ValueError("Add at least one link")
        jobs = []
        for it in items:
            url = str(it.get("url", "")).strip()
            if not valid_url(url):
                raise ValueError(f"Not a valid link: {url[:80]}")
            job = new_job("download", url=url, title=str(it.get("title", ""))[:300], thumbnail=str(it.get("thumbnail", "")),
                          site=str(it.get("site", ""))[:60], kind=kind, format=fmt, quality=quality, options=options)
            job["_retry"] = {"url": url, "kind": kind, "format": fmt, "quality": quality, "options": options}
            jobs.append(public_job(job))
        return jobs

    def upload(self, q: dict) -> None:
        name = safe_name(unquote((q.get("name") or ["file"])[0]))
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            raise ValueError("Empty file")
        uid = uuid.uuid4().hex
        folder = UPLOAD_DIR / uid
        folder.mkdir(parents=True, exist_ok=True)
        dest = folder / name
        left = n
        with open(dest, "wb") as fh:
            while left > 0:
                chunk = self.rfile.read(min(1 << 20, left))
                if not chunk:
                    break
                fh.write(chunk)
                left -= len(chunk)
        if left > 0:
            shutil.rmtree(folder, ignore_errors=True)
            raise ValueError("Upload was interrupted")
        UPLOADS[uid] = dest
        self.send_json({"upload_id": uid, "name": name, "size": n})

    def create_convert(self, body: dict) -> dict:
        uid = str(body.get("upload_id", ""))
        if not re.fullmatch(r"[0-9a-f]{32}", uid) or uid not in UPLOADS:
            raise ValueError("Add the file again")
        fmt = str(body.get("format", "")).lower()
        if fmt not in AUDIO_FORMATS | VIDEO_FORMATS | {"gif"}:
            raise ValueError("Unsupported format")
        quality = body.get("quality") if body.get("quality") in ("high", "balanced", "small") else "balanced"
        for key in ("start", "end"):
            if body.get(key) not in (None, "") and to_seconds(body.get(key)) is None:
                raise ValueError("Time looks like 1:30 or 90")
        max_h = int(body.get("max_height") or 0)
        if max_h not in (0, 2160, 1440, 1080, 720, 480, 360):
            raise ValueError("Unsupported size")
        src = UPLOADS[uid]
        job = new_job("convert", title=src.stem, kind="audio" if fmt in AUDIO_FORMATS else "video", format=fmt, site="Local file")
        job["_upload"] = uid
        job["_params"] = {"format": fmt, "quality": quality, "start": body.get("start"), "end": body.get("end"), "max_height": max_h}
        return public_job(job)

    def job_action(self, method: str, jid: str, action: str | None) -> None:
        with LOCK:
            job = JOBS.get(jid)
        if not job:
            return self.fail(404, "Job not found")
        if method == "POST" and action == "cancel":
            CANCELS[jid].set()
            proc = PROCS.get(jid)
            if proc:
                proc.kill()
            if job["status"] == "queued":
                with LOCK:
                    job["status"], job["stage"], job["finished"] = "cancelled", "Cancelled", now()
                    job["_started"] = True
            return self.send_json({"ok": True})
        if method == "POST" and action == "retry":
            if job["type"] != "download" or "_retry" not in job:
                raise ValueError("Add the file again to retry")
            r = job["_retry"]
            return self.send_json({"jobs": self.create_downloads({**r, "items": [{"url": r["url"], "title": job["title"],
                                  "thumbnail": job["thumbnail"], "site": job["site"]}]})})
        if method == "DELETE" and not action:
            if job["status"] in ("queued", "running", "processing"):
                raise ValueError("Cancel it first")
            with LOCK:
                JOBS.pop(jid, None)
                CANCELS.pop(jid, None)
            return self.send_json({"ok": True})
        self.fail(405, "Not allowed")

    def open_item(self, body: dict) -> None:
        root = Path(settings()["download_dir"])
        target = None
        ident = str(body.get("id", ""))
        with LOCK:
            job = JOBS.get(ident)
            hist = next((h for h in HISTORY if h["id"] == ident), None)
        for rec in (job, hist):
            if rec and rec.get("file"):
                target = Path(rec["file"])
                break
        if target is None or not target.exists() or not inside(target, root):
            target = root
            root.mkdir(parents=True, exist_ok=True)
        reveal(target)
        self.send_json({"ok": True})


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False


# --------------------------------------------------------------------------- main
def existing_helper(port: int) -> bool:
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1.5) as r:
            return json.loads(r.read().decode()).get("app") == "avtools-helper"
    except (URLError, OSError, ValueError):
        return False


def selftest() -> int:
    ok = True
    try:
        ytdlp()
        print("yt-dlp  :", ytdlp_version() or "ok")
    except Exception as exc:
        print("yt-dlp  : MISSING", exc)
        ok = False
    ff = find_ffmpeg()
    if ff:
        try:
            out = subprocess.run([ff, "-version"], capture_output=True, text=True, timeout=20).stdout.splitlines()[0]
            print("ffmpeg  :", out)
        except Exception as exc:
            print("ffmpeg  : BROKEN", exc)
            ok = False
    else:
        print("ffmpeg  : MISSING")
        ok = False
    print("deno    :", _deno or "not bundled (YouTube may need it)")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=APP)
    ap.add_argument("--no-browser", action="store_true", help="do not open the AV Tools page")
    ap.add_argument("--selftest", action="store_true", help="check yt-dlp and ffmpeg then exit")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except Exception:
            pass
    if args.selftest:
        return selftest()

    link = ui_url()
    open_url = f"{link}#pair={CONF['token']}" if link else ""
    server = None
    for port in PORTS:
        try:
            server = Server(("127.0.0.1", port), Handler)
            break
        except OSError:
            if existing_helper(port):
                print(f"{APP} is already running. Opening AV Tools...")
                if open_url and not args.no_browser:
                    webbrowser.open(open_url)
                return 0
    if server is None:
        print("Could not start: ports 47321-47325 are busy.")
        return 1

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(UPLOAD_DIR, ignore_errors=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=scheduler, daemon=True).start()
    port = server.server_address[1]
    print(f"\n  AV Tools Helper {VERSION}")
    print(f"  Running on 127.0.0.1:{port}  (this device only)")
    print(f"  Downloads go to: {settings()['download_dir']}")
    print(f"  yt-dlp {ytdlp_version() or '?'}  |  ffmpeg {'ok' if find_ffmpeg() else 'MISSING'}")
    print("\n  Keep this window open while you use AV Tools. Close it to quit.\n")
    if open_url and not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(open_url)).start()
    elif not link:
        print(f"  Pairing code: {CONF['token']}\n")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
