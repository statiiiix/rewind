"""Where Rewind keeps things. Every path can be overridden for tests."""
import os
import shutil
from pathlib import Path

HOME = Path.home()
DATA = Path(os.environ.get("REWIND_DATA", HOME / "Library/Application Support/Rewind"))
# "iCloud Drive/Shortcuts" on the iPhone.
PHONE = Path(os.environ.get(
    "REWIND_PHONE",
    HOME / "Library/Mobile Documents/iCloud~is~workflow~my~workflows/Documents/Rewind"))
INBOX = PHONE / "Inbox"
PROBLEMS = PHONE / "Problems"
GROUPS_FILE = PHONE / "groups.txt"
DB = DATA / "rewind.db"
ARCHIVE = DATA / "imported"
LOCK = DATA / "worker.lock"
WHISPER_MODEL = os.environ.get("REWIND_WHISPER", "mobiuslabsgmbh/faster-whisper-large-v3-turbo")
MAX_ATTEMPTS = 4


def tool(name):
    """launchd starts jobs with a bare PATH, so look in the usual places too."""
    found = shutil.which(name)
    if found:
        return found
    for folder in (HOME / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin")):
        if (folder / name).exists():
            return str(folder / name)
    raise FileNotFoundError(f"{name} is not installed")
