# Rewind

Save reels, videos and posts from your iPhone, then ask Claude about them later.

![Three iPhone screens: Rewind in the share sheet, the list of groups, and a notification saying the post was saved to Content tips](docs/screens.png)

Rewind is an [MCP](https://modelcontextprotocol.io) server that runs on your Mac. It keeps every link in a group
you choose, writes down what is said, reads the text on screen, and lets Claude search all of it. There is no account
to make and no server to pay for.

## How it works

1. On your iPhone, tap Share on any post and choose Rewind.
2. Pick a group. Add a note if you want one.
3. The link waits in iCloud Drive until your Mac picks it up, even if the Mac is asleep.
4. Your Mac downloads the post, writes down what is said and reads the text on screen.
5. Ask Claude about it whenever you like.

Speech is written down on your Mac with Whisper, and on-screen text is read with macOS Vision. Carousels are read slide
by slide. Each group can remember its own details, such as ingredients and time for recipes, or city and price for places.

Then ask Claude things like:

- "What did I save about hooks?"
- "Which dinner recipes have I not tried yet?"
- "Fill in the details for my new saves."
- "Make a group called Gift ideas."

## Let your AI set it up

Paste this into Claude Code, or another AI that can run commands on your Mac:

```
Set up Rewind for me from https://github.com/statiiiix/rewind. Read AGENTS.md and follow it. Ask me which groups I want before you build the iPhone shortcut.
```

It asks for your groups, installs everything and builds an iPhone shortcut with your own list. To do it by hand, read on.

## You need

- macOS 13 or newer, with iCloud Drive on
- An iPhone signed in to the same Apple ID (only for saving from the phone)
- Python 3.10 or newer
- Xcode command line tools (`xcode-select --install`)
- `ffmpeg` and `yt-dlp` (`brew install ffmpeg yt-dlp`)
- Claude Code or the Claude desktop app

## Set up

```bash
git clone https://github.com/statiiiix/rewind.git && cd rewind
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Download the speech model once (about 1.6 GB):

```bash
.venv/bin/python -c "from faster_whisper import WhisperModel; WhisperModel('mobiuslabsgmbh/faster-whisper-large-v3-turbo', device='cpu', compute_type='int8')"
```

Install the background job and connect Claude Code:

```bash
PYTHON="$PWD/.venv/bin/python" ./install.sh
```

For the Claude desktop app, add this to `~/Library/Application Support/Claude/claude_desktop_config.json`,
with your own folder path, then restart Claude:

```json
{
  "mcpServers": {
    "rewind": {
      "command": "/path/to/rewind/.venv/bin/python",
      "args": ["-m", "rewind.server"],
      "env": { "PYTHONPATH": "/path/to/rewind" }
    }
  }
}
```

### The iPhone shortcut

1. Build it with the groups you want, in the order you want them:

   ```bash
   .venv/bin/python shortcut/build.py "Recipes" "Places to visit" "Things to buy"
   ```

2. AirDrop `shortcut/Rewind.shortcut` to your iPhone and add it.
3. The first time you save something, tap **Always Allow**.

The list on the phone is fixed when the shortcut is built. To add a group, run it again with the new name and replace
the shortcut on your iPhone. The file is signed as yours and can identify you, so everyone should build their own.

If it will not import, make a shortcut called "Rewind", turn on **Show in Share Sheet**, and have it save a text
file to `Shortcuts/Rewind/Inbox/` with a unique name and these lines:

```
url: (Shortcut Input)
group: (a group name)
note: (optional)
```

## Good to know

- Saving from the phone works while the Mac is asleep. The link waits in iCloud until the Mac wakes.
- A short reel takes about a minute to transcribe on an older Intel Mac.
- TikTok is unreliable: video details sometimes fail and are retried, and photo posts keep only the link and your note.
- It reads public posts only, and is meant for your own personal use. Follow the rules of the sites you save from.

## Privacy

Your saves stay in `~/Library/Application Support/Rewind/rewind.db` on your Mac. Links from the phone pass through
your own iCloud Drive. The Mac downloads each post from its site, and when you ask Claude about a save,
that text is sent to Claude like anything else in your chat.

## Inside

| File | Job |
| --- | --- |
| `rewind/server.py` | The six tools Claude uses |
| `rewind/worker.py` | Background job that brings in phone saves, downloads and transcribes |
| `rewind/media.py` | Downloading, speech and on-screen text |
| `rewind/store.py` | Database, groups and search |
| `shortcut/build.py` | Builds the iPhone shortcut |
| `install.sh` | Sets up the background job. Safe to run again |

Tests: `python3 -m unittest`. The log is `worker.log`, beside the database.

## Remove it

```bash
launchctl bootout gui/$UID/local.rewind; rm ~/Library/LaunchAgents/local.rewind.plist
claude mcp remove rewind -s user
```

## License

[MIT](LICENSE)
