"""Look at a link: details, speech and on-screen text. The video itself is not kept."""
import ipaddress
import json
import re
import socket
import ssl
import subprocess
import sys
import tempfile
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import certifi

from . import config

MAX_SECONDS = 40 * 60
READER = Path(__file__).parent.parent / "bin/readtext"
TLS = ssl.create_default_context(cafile=certifi.where())
_model = None


class MediaError(Exception):
    def __init__(self, message, permanent=False):
        super().__init__(message)
        self.permanent = permanent


def check_public(url):
    host = urlsplit(url).hostname
    try:
        found = {a[4][0].split("%")[0] for a in socket.getaddrinfo(host, None)}
    except OSError:
        raise MediaError(f"Could not reach {host}. Offline?")
    if any(not ipaddress.ip_address(a).is_global for a in found):
        raise MediaError("That link points to a private address.", permanent=True)


def yt_dlp(*args, timeout):
    command = [config.tool("yt-dlp"), "--ignore-config", "--no-warnings", "--no-playlist",
               "--socket-timeout", "20", "--ffmpeg-location", config.tool("ffmpeg")]
    try:
        command += ["--js-runtimes", "node:" + config.tool("node")]
    except FileNotFoundError:
        pass
    try:
        done = subprocess.run(command + list(args), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise MediaError("The download took too long.")
    if done.returncode:
        lines = [l for l in done.stderr.splitlines() if l.startswith("ERROR")] or [done.stderr.strip() or "Download failed"]
        raise MediaError(lines[-1][:400])
    return done.stdout


def lookup(url):
    """Details of a post. A post with several slides has them under "entries"."""
    slides = "1:20" if "instagram.com" in url else "1"
    info = json.loads(yt_dlp("--dump-single-json", "--skip-download", "--ignore-no-formats-error",
                             "--playlist-items", slides, "--", url, timeout=90))
    if not info:
        raise MediaError("Nothing could be read from this link.")
    return info


def slides_of(info):
    return [e for e in info["entries"] if e] if info.get("_type") == "playlist" else [info]


def describe(info):
    return {"title": info.get("title") or "", "creator": info.get("uploader") or info.get("channel") or "",
            "caption": info.get("description") or "",
            "duration": sum(e.get("duration") or 0 for e in slides_of(info)) or None}


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta, self.title, self.text, self.stack = {}, "", [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("content"):
            self.meta.setdefault(a.get("property") or a.get("name") or "", a["content"])
        elif tag in ("title", "script", "style", "nav", "footer", "svg", "noscript"):
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if self.stack and self.stack[-1] == tag:
            self.stack.pop()

    def handle_data(self, data):
        if self.stack:
            if self.stack[-1] == "title":
                self.title += data
        elif data.strip():
            self.text.append(data.strip())


def read_page(url):
    """For links that are not videos, such as articles and tools."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=20, context=TLS) as r:
            if "html" not in r.headers.get("Content-Type", ""):
                raise MediaError("That link is not a video or a web page.", permanent=True)
            check_public(r.url)
            html = r.read(3_000_000).decode(r.headers.get_content_charset() or "utf-8", "replace")
    except OSError as e:
        raise MediaError(f"Could not open the page: {e}")
    page = _Page()
    page.feed(html)
    return {"title": (page.meta.get("og:title") or page.title).strip(),
            "creator": page.meta.get("og:site_name") or urlsplit(url).hostname,
            "caption": page.meta.get("og:description") or page.meta.get("description") or "",
            "transcript": " ".join(page.text)[:20000]}


SOCIAL = re.compile(r"(^|\.)(instagram|tiktok|youtube|facebook|twitter|x)\.com$")


def is_social(url):
    return bool(SOCIAL.search(urlsplit(url).hostname or ""))


def preview(url):
    check_public(url)
    if is_social(url):
        return describe(lookup(url))
    page = read_page(url)
    return {**page, "transcript": page["transcript"][:500]}


def has_sound(path):
    import av
    with av.open(str(path)) as video:
        return bool(video.streams.audio)


def transcribe(path):
    global _model
    if not has_sound(path):
        return ""
    if _model is None:
        # ctranslate2 imports torch if it is installed, only for converting models. Both bring
        # their own OpenMP, which aborts the process, so keep torch out of this one.
        sys.modules.setdefault("torch", None)
        from faster_whisper import WhisperModel
        _model = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8", cpu_threads=4, local_files_only=True)
    segments, _ = _model.transcribe(str(path), vad_filter=True, condition_on_previous_text=False)
    return " ".join(s.text.strip() for s in segments)


def read_images(files):
    if not files or not READER.exists():
        return ""
    return subprocess.run([str(READER), *map(str, files)], capture_output=True, text=True, timeout=300).stdout.strip()


def screen_text(path, duration, folder):
    gap = max(2, (duration or 60) / 40)
    subprocess.run([config.tool("ffmpeg"), "-v", "error", "-i", str(path), "-vf", f"fps=1/{gap},scale=720:-2",
                    "-frames:v", "40", f"{folder}/{path.stem}-frame%03d.jpg"], check=True, capture_output=True, timeout=300)
    return read_images(sorted(Path(folder).glob(f"{path.stem}-frame*.jpg")))


def fetch_image(slide, target):
    pictures = [t["url"] for t in slide.get("thumbnails") or [] if t.get("url")]
    if not pictures:
        raise MediaError("no picture found")
    check_public(pictures[-1])  # the last one is the largest
    request = urllib.request.Request(pictures[-1], headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=30, context=TLS) as r:
        target.write_bytes(r.read(30_000_000))


def tiktok_photo(error):
    """TikTok shows the slides of photo posts only behind a bot check, so keep what the link itself tells us."""
    post = re.search(r"tiktok\.com/@([\w.-]*)/photo/\d+", error)
    return post and {"title": "TikTok photo post", "creator": post.group(1),
                     "problem": "TikTok does not share the slides of photo posts, so only the link, group and note were "
                                "saved. The user can describe it in a note or give Claude screenshots."}


def look_at(url):
    check_public(url)
    try:
        info = lookup(url)
    except MediaError as e:
        if is_social(url):
            photo = tiktok_photo(str(e))
            if photo:
                return photo
            raise
        return read_page(url)
    found, slides = describe(info), slides_of(info)
    if not slides:
        raise MediaError("Nothing could be read from this post.")
    if info.get("is_live") or (found["duration"] or 0) > MAX_SECONDS:
        return {**found, "problem": "Longer than 40 minutes or live, so only the title and caption were saved."}
    if not any(s.get("formats") for s in slides):
        found["title"] = re.sub(r"^Video by ", "Photo by ", found["title"])
    problems, spoken, shown = [], [], []
    with tempfile.TemporaryDirectory(prefix="rewind-") as folder:
        if any(s.get("formats") for s in slides):
            saved = Path(folder) / "info.json"
            saved.write_text(json.dumps(info))
            try:
                yt_dlp("-f", "b[height<=720]/bv*[height<=720]+ba/b/bv*+ba", "--max-filesize", "400M",
                       "--ignore-no-formats-error", "--load-info-json", str(saved),
                       "-o", f"{folder}/{'%(playlist_index)03d' if info.get('_type') == 'playlist' else '001'}.%(ext)s", timeout=600)
            except MediaError:
                if len(slides) == 1:
                    raise
                # one bad slide must not lose the others; missing ones are reported below
        for number, slide in enumerate(slides, 1):
            name = f"Slide {number}: " if len(slides) > 1 else ""
            speech = text = ""
            try:
                if slide.get("formats"):
                    video = next(Path(folder).glob(f"{number:03d}.*"), None)
                    if not video:
                        raise MediaError("the video could not be downloaded or was too large")
                    # Each step may fail alone without losing the other.
                    try:
                        speech = transcribe(video)
                    finally:
                        text = screen_text(video, slide.get("duration"), folder)
                else:
                    picture = Path(folder) / f"{number:03d}-photo.jpg"
                    fetch_image(slide, picture)
                    text = read_images([picture])
            except Exception as e:
                problems.append(f"{name}{type(e).__name__}: {e}")
            if speech:
                spoken.append(name + speech)
            if text or name:
                shown.append(name + (text or "(no text)"))
    return {**found, "transcript": "\n".join(spoken), "screen_text": "\n".join(shown), "problem": "; ".join(problems)}
