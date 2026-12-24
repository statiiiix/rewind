"""Background job: bring in links from the phone, then look at each new save."""
import fcntl
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

from . import config, media
from .links import find_url
from .store import RewindError, Store


def parse(text):
    """A phone save is `url:`, `group:` and `note:` lines. A note may run over several lines."""
    fields, current = {}, None
    for line in text.replace("\r\n", "\n").split("\n"):
        start = re.match(r"\s*(url|group|note)\s*:\s?(.*)", line, re.I) if current != "note" else None
        if start:
            current = start.group(1).lower()
            fields[current] = start.group(2)
        elif current:
            fields[current] += "\n" + line
    return find_url(fields.get("url")), fields.get("group", "").strip(), fields.get("note", "").strip()


def import_inbox(store):
    count = 0
    for folder in (config.INBOX, config.PROBLEMS, config.ARCHIVE):
        folder.mkdir(parents=True, exist_ok=True)
    for file in sorted(config.INBOX.iterdir()):
        if file.name.endswith(".icloud"):  # still in iCloud: ask for it, take it next time
            subprocess.run(["/usr/bin/brctl", "download", str(file)], capture_output=True)
            continue
        if file.name.startswith(".") or not file.is_file():
            continue
        try:
            text = file.read_text("utf-8-sig")
            url, group, note = parse(text)
            if not text.strip() and time.time() - file.stat().st_mtime < 600:
                continue  # may still be arriving
            if not url:
                raise RewindError("No link found")
            store.add_save(url, [group], note, from_phone=True, created_at=file.stat().st_mtime)
        except (RewindError, UnicodeDecodeError) as e:
            print(f"{file.name}: {e}", flush=True)
            _move(file, config.PROBLEMS)
            continue
        _move(file, config.ARCHIVE)
        count += 1
    return count


def _move(file, folder):
    target = folder / file.name
    if target.exists():
        target = folder / f"{file.stem}-{time.time_ns()}{file.suffix}"
    shutil.move(str(file), target)


def write_groups(store):
    """The list the iPhone shortcut shows. Written only when it changes."""
    # iOS cannot open an empty file. This line is one the shortcut already understands.
    text = "\n".join(store.phone_names()) or "➕ New group"
    file = config.GROUPS_FILE
    if file.exists() and file.read_text("utf-8") == text:
        return
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_name(".groups.tmp")
    temp.write_text(text, "utf-8")
    os.replace(temp, file)


def sync_phone(store):
    try:
        import_inbox(store)
        write_groups(store)
    except OSError as e:
        print(f"Phone folder unavailable: {e}", flush=True)


def run(look=media.look_at):
    config.DATA.mkdir(parents=True, exist_ok=True)
    with open(config.LOCK, "w") as lock, Store() as store:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return  # another worker is already on it
        store.requeue_interrupted()
        while True:
            sync_phone(store)
            job = store.claim()
            if not job:
                return
            try:
                store.finish(job["id"], look(job["url"]))
                print(f"save {job['id']}: ready", flush=True)
            except Exception as e:
                if not isinstance(e, media.MediaError):
                    traceback.print_exc()
                store.fail(job["id"], str(e) or type(e).__name__, getattr(e, "permanent", False))
                print(f"save {job['id']}: {e}", flush=True)


def start():
    """Kick off the job without waiting for it."""
    config.DATA.mkdir(parents=True, exist_ok=True)
    with open(config.DATA / "worker.log", "a") as log:
        subprocess.Popen([sys.executable, "-m", "rewind.worker"], cwd=Path(__file__).parent.parent,
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


if __name__ == "__main__":
    run()
