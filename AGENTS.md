# Setting up Rewind for someone

Follow these steps when a person asks you to install or set up Rewind. They may not be technical, so do the work
yourself, use plain words, and give them one thing to do at a time.

## 1. Ask for their groups first

Before installing anything, ask:

> What groups do you want to save things into? For example: Recipes, Places to visit, Things to buy, Content ideas.

Wait for the answer. Do not choose for them or copy the examples. The phone's list is fixed when the shortcut is
built, so tell them they can add more later by asking you to rebuild it.

## 2. Check what is missing

Rewind needs a Mac on macOS 13 or newer, iCloud Drive, Python 3.10 or newer, `swiftc` (`xcode-select --install`),
`ffmpeg` and `yt-dlp`. Say what is missing and ask before installing it.

## 3. Install

Run the commands under "Set up" in [README.md](README.md). Say first that the speech model is about 1.6 GB. Put the
folder somewhere permanent, because the background job runs from it.

If they use the Claude desktop app, back up its config file, add the `rewind` entry from the README beside whatever is
already there, and ask them to restart the app.

## 4. Build their shortcut

Use their exact names, in their order:

```bash
.venv/bin/python shortcut/build.py "First group" "Second group"
```

This creates the groups and makes `shortcut/Rewind.shortcut` for them.

## 5. Put it on the iPhone

Show them the file with `open -R shortcut/Rewind.shortcut`. They AirDrop it to their iPhone and tap Add Shortcut.
The first time they save something, the iPhone asks for permission. They should tap Always Allow.

## 6. Check it works

Ask them to open a post, tap Share, choose Rewind and pick a group. Then look for the save with Rewind's `search_saves`
tool, or in `~/Library/Application Support/Rewind/worker.log`. It can take a few minutes to arrive through iCloud.

Once Rewind's tools are available, use `edit_group` with `describe` to give each group a description and the details it
should remember. Ask if it is not obvious.

## Adding a group to the phone later

Run step 4 again with the new name, then step 5. They should delete the old shortcut from the iPhone first.

## Rules

- Never commit, upload or share `shortcut/Rewind.shortcut`. Its signature can identify the person who built it. Everyone
  builds their own.
- Never commit anything from `~/Library/Application Support/Rewind`. Those are the person's saves.
- If you change the code, run `python3 -m unittest`.
