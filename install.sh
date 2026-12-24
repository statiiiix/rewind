#!/bin/bash
# Sets up the background job and connects Rewind to Claude. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")"
PY="${PYTHON:-$(command -v python3)}"
DATA="$HOME/Library/Application Support/Rewind"
PHONE="$HOME/Library/Mobile Documents/iCloud~is~workflow~my~workflows/Documents/Rewind"
PLIST="$HOME/Library/LaunchAgents/local.rewind.plist"
mkdir -p "$DATA" "$PHONE/Inbox" "$PHONE/Problems"
[ -x bin/readtext ] || swiftc -O bin/readtext.swift -o bin/readtext
"$PY" - "$PLIST" "$PWD" "$PY" "$DATA" "$PHONE" <<'P'
import plistlib, sys
plist, root, py, data, phone = sys.argv[1:]
plistlib.dump({
    "Label": "local.rewind", "ProgramArguments": [py, "-m", "rewind.worker"], "WorkingDirectory": root,
    "RunAtLoad": True, "WatchPaths": [phone + "/Inbox"], "StartInterval": 300,
    "StandardOutPath": data + "/worker.log", "StandardErrorPath": data + "/worker.log"}, open(plist, "wb"))
P
launchctl bootout "gui/$UID/local.rewind" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
if command -v claude >/dev/null; then
  claude mcp get rewind >/dev/null 2>&1 || \
    claude mcp add --scope user rewind --env PYTHONPATH="$PWD" -- "$PY" -m rewind.server
else
  echo "Claude Code not found. See the README to connect the Claude desktop app."
fi
echo "Rewind is installed."
