"""Turn the many forms of a shared link into one, so duplicates are spotted."""
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

URL = re.compile(r"https?://[^\s<>\"']+", re.I)
TRACKING = {"igsh", "igshid", "fbclid", "gclid", "si", "feature", "ref_src", "mc_cid", "mc_eid"}


def find_url(text):
    match = URL.search(text or "")
    return match.group(0).rstrip(").,;]") if match else None


def canonical(url):
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() not in ("http", "https") or not host:
        raise ValueError(f"Not a web link: {url!r}")
    bare = re.sub(r"^(www|m)\.", "", host)
    path = parts.path

    if bare == "instagram.com":
        post = re.search(r"/(?:reels?|p|tv)/([\w-]+)", path)
        if post and post.group(1) != "audio":
            return f"https://www.instagram.com/reel/{post.group(1)}/"
    if bare == "youtu.be" and path.strip("/"):
        return f"https://www.youtube.com/watch?v={path.strip('/').split('/')[0]}"
    if bare in ("youtube.com", "music.youtube.com"):
        short = re.match(r"/(?:shorts|live|embed)/([\w-]+)", path)
        video = short.group(1) if short else dict(parse_qsl(parts.query)).get("v")
        if video:
            return f"https://www.youtube.com/watch?v={video}"
    query = "" if bare.endswith("tiktok.com") else urlencode(
        [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
         if k.lower() not in TRACKING and not k.lower().startswith("utm_")])
    netloc = host + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme.lower(), netloc, path.rstrip("/") or "/", query, ""))
