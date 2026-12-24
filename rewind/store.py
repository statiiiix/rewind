"""The database: saves, groups and search. Raises RewindError with a message Claude can act on."""
import difflib
import json
import re
import sqlite3
import time
import unicodedata

from . import config
from .links import canonical

SCHEMA = """
CREATE TABLE IF NOT EXISTS groups(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, key TEXT NOT NULL UNIQUE,
  description TEXT NOT NULL DEFAULT '', fields TEXT NOT NULL DEFAULT '[]', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS aliases(
  key TEXT PRIMARY KEY, group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS saves(
  id INTEGER PRIMARY KEY, url TEXT NOT NULL, canonical TEXT NOT NULL UNIQUE,
  title TEXT NOT NULL DEFAULT '', creator TEXT NOT NULL DEFAULT '', caption TEXT NOT NULL DEFAULT '',
  duration REAL, transcript TEXT NOT NULL DEFAULT '', screen_text TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '',
  attempts INTEGER NOT NULL DEFAULT 0, next_try REAL NOT NULL DEFAULT 0,
  done INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS save_groups(
  save_id INTEGER NOT NULL REFERENCES saves(id) ON DELETE CASCADE,
  group_id INTEGER NOT NULL REFERENCES groups(id) ON DELETE CASCADE,
  details TEXT NOT NULL DEFAULT '{}', added_at REAL NOT NULL, PRIMARY KEY(save_id, group_id));
CREATE TABLE IF NOT EXISTS pending_groups(
  save_id INTEGER NOT NULL REFERENCES saves(id) ON DELETE CASCADE,
  key TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY(save_id, key));
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY, save_id INTEGER NOT NULL REFERENCES saves(id) ON DELETE CASCADE,
  text TEXT NOT NULL, created_at REAL NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
  title, notes, details, caption, transcript, screen_text, creator, group_names,
  tokenize='porter unicode61 remove_diacritics 2');
"""


SMALL_WORDS = set("a an and at by for from i in is it my of on or that the this to with في من على".split())


class RewindError(Exception):
    pass


def key_of(name):
    text = unicodedata.normalize("NFKC", name or "").casefold()
    return " ".join(re.findall(r"\w+", text))


def day(ts):
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class Store:
    def __init__(self, path=None):
        path = path or config.DB
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=20, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def tx(self):
        return _Tx(self.db)

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()

    def all(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    # ---- groups ----
    def find_group(self, name):
        key = key_of(name)
        return self.one("SELECT * FROM groups WHERE key=?", key) or self.one(
            "SELECT g.* FROM groups g JOIN aliases a ON a.group_id=g.id WHERE a.key=?", key)

    def group(self, name):
        found = self.find_group(name)
        if not found:
            names = ", ".join(r["name"] for r in self.all("SELECT name FROM groups ORDER BY name")) or "none yet"
            raise RewindError(f"There is no group called {name!r}. Existing groups: {names}.")
        return found

    def lookalikes(self, name):
        """Groups whose spelling is close. Different words for one idea are left to Claude."""
        key, out = key_of(name), []
        for row in self.all("SELECT g.name, g.key FROM groups g UNION SELECT g.name, a.key FROM aliases a JOIN groups g ON g.id=a.group_id"):
            close = difflib.SequenceMatcher(None, key, row["key"]).ratio() >= 0.8
            shared = set(key.split()) & set(row["key"].split()) - SMALL_WORDS
            if (close or shared) and row["name"] not in out:
                out.append(row["name"])
        return out

    def create_group(self, name, description="", fields=(), confirmed_different=False):
        name = " ".join((name or "").split())
        if not key_of(name) or len(name) > 60:
            raise RewindError("A group name needs 1 to 60 characters, with at least one letter or number.")
        existing = self.find_group(name)
        old_name = existing and existing["key"] != key_of(name)
        if existing and not (old_name and confirmed_different):
            raise RewindError(f"{name!r} is " + (f"another name for the group {existing['name']!r}. Ask the user if they want a "
                              "separate group. If so, use confirmed_different=true." if old_name else "already a group."))
        close = self.lookalikes(name)
        if close and not confirmed_different:
            raise RewindError(f"{name!r} looks like an existing group: {', '.join(close)}. Not created. "
                              "Ask the user if it is the same. If it is different, use confirmed_different=true.")
        with self.tx():
            self.db.execute("DELETE FROM aliases WHERE key=?", (key_of(name),))
            gid = self.db.execute("INSERT INTO groups(name,key,description,fields,created_at) VALUES(?,?,?,?,?)",
                                  (name, key_of(name), description, json.dumps(list(fields)), time.time())).lastrowid
            self._claim_pending(gid, key_of(name))
        return self.group_info(gid)

    def _claim_pending(self, gid, key):
        """Phone saves waiting under this name now have a home."""
        for row in self.all("SELECT save_id FROM pending_groups WHERE key=?", key):
            self._link(row["save_id"], gid)
            self._index(row["save_id"])
        self.db.execute("DELETE FROM pending_groups WHERE key=?", (key,))

    def group_info(self, gid):
        g = self.one("SELECT * FROM groups WHERE id=?", gid)
        return {"name": g["name"], "description": g["description"], "remembers": json.loads(g["fields"]),
                "also_called": [r["key"] for r in self.all("SELECT key FROM aliases WHERE group_id=? ORDER BY key", gid)],
                "saves": self.one("SELECT count(*) n FROM save_groups sg JOIN saves s ON s.id=sg.save_id "
                                  "WHERE group_id=? AND NOT archived", gid)["n"]}

    def list_groups(self):
        waiting = [{"name": r["name"], "save_ids": [int(i) for i in r["ids"].split(",")]} for r in self.all(
            "SELECT min(name) name, group_concat(save_id) ids FROM pending_groups GROUP BY key")]
        return {"groups": [self.group_info(r["id"]) for r in self.all("SELECT id FROM groups ORDER BY name")],
                "new_names_from_phone": waiting}

    def phone_names(self):
        """Most recently used first, including new names typed on the phone."""
        rows = self.all("""SELECT name, max(used) used FROM (
            SELECT g.name, coalesce(max(sg.added_at), g.created_at) used FROM groups g
              LEFT JOIN save_groups sg ON sg.group_id=g.id GROUP BY g.id
            UNION ALL SELECT min(p.name), max(s.created_at) FROM pending_groups p
              JOIN saves s ON s.id=p.save_id GROUP BY p.key) GROUP BY name ORDER BY used DESC""")
        return [r["name"] for r in rows]

    def rename_group(self, name, new_name):
        g, key = self.group(name), key_of(new_name)
        if not key:
            raise RewindError("The new name needs at least one letter or number.")
        other = self.find_group(new_name)
        if other and other["id"] != g["id"]:
            raise RewindError(f"{new_name!r} already belongs to {other['name']!r}. Merge them instead.")
        with self.tx():
            self.db.execute("DELETE FROM aliases WHERE key=?", (key,))
            self.db.execute("UPDATE groups SET name=?, key=? WHERE id=?", (" ".join(new_name.split()), key, g["id"]))
            if g["key"] != key:  # the old name keeps working
                self.db.execute("INSERT OR REPLACE INTO aliases VALUES(?,?)", (g["key"], g["id"]))
            self._claim_pending(g["id"], key)
            self._index_group(g["id"])
        return self.group_info(g["id"])

    def add_alias(self, name, alias):
        g, key = self.group(name), key_of(alias)
        other = self.find_group(alias)
        if not key or (other and other["id"] != g["id"]):
            raise RewindError(f"{alias!r} is empty or already belongs to another group.")
        with self.tx():
            if key != g["key"]:
                self.db.execute("INSERT OR IGNORE INTO aliases VALUES(?,?)", (key, g["id"]))
            self._claim_pending(g["id"], key)
        return self.group_info(g["id"])

    def describe_group(self, name, description=None, fields=None):
        g = self.group(name)
        with self.tx():
            if description is not None:
                self.db.execute("UPDATE groups SET description=? WHERE id=?", (description, g["id"]))
            if fields is not None:
                self.db.execute("UPDATE groups SET fields=? WHERE id=?", (json.dumps(list(fields)), g["id"]))
        return self.group_info(g["id"])

    def merge_group(self, name, into):
        a, b = self.group(name), self.group(into)
        if a["id"] == b["id"]:
            raise RewindError("Those are already the same group.")
        with self.tx():
            fields = list(dict.fromkeys(json.loads(b["fields"]) + json.loads(a["fields"])))
            self.db.execute("UPDATE groups SET fields=? WHERE id=?", (json.dumps(fields), b["id"]))
            moved = self.all("SELECT * FROM save_groups WHERE group_id=?", a["id"])
            for row in moved:
                self._link(row["save_id"], b["id"], json.loads(row["details"]), keep=True)
            self.db.execute("UPDATE aliases SET group_id=? WHERE group_id=?", (b["id"], a["id"]))
            self.db.execute("DELETE FROM groups WHERE id=?", (a["id"],))
            self.db.execute("INSERT INTO aliases VALUES(?,?)", (a["key"], b["id"]))
            for row in moved:
                self._index(row["save_id"])
        return self.group_info(b["id"])

    def split_group(self, name, into, save_ids):
        a, b = self.group(name), self.group(into)
        if a["id"] == b["id"]:
            raise RewindError("Choose a different group to split into.")
        inside = {r["save_id"] for r in self.all("SELECT save_id FROM save_groups WHERE group_id=?", a["id"])}
        missing = [i for i in save_ids if i not in inside]
        if missing or not save_ids:
            raise RewindError(f"These saves are not in {a['name']!r}: {missing}. Nothing was moved.")
        with self.tx():
            for sid in set(save_ids):
                row = self.one("SELECT details FROM save_groups WHERE save_id=? AND group_id=?", sid, a["id"])
                self._link(sid, b["id"], json.loads(row["details"]), keep=True)
                self.db.execute("DELETE FROM save_groups WHERE save_id=? AND group_id=?", (sid, a["id"]))
                self._index(sid)
        return {"from": self.group_info(a["id"]), "to": self.group_info(b["id"])}

    # ---- saves ----
    def add_save(self, url, groups, note="", from_phone=False, created_at=None):
        """Every save needs a group. Only the phone may name one that does not exist yet."""
        groups = [g for g in groups if key_of(g)]
        if not groups:
            raise RewindError("Not saved: a group is required.")
        try:
            clean = canonical(url)
        except ValueError as e:
            raise RewindError(str(e))
        found = [(g, self.find_group(g)) for g in groups]
        if not from_phone:
            for g, row in found:
                if not row:
                    self.group(g)  # raises, listing the real groups
        now = created_at or time.time()
        with self.tx():
            old = self.one("SELECT id FROM saves WHERE canonical=?", clean)
            sid = old["id"] if old else self.db.execute(
                "INSERT INTO saves(url,canonical,created_at) VALUES(?,?,?)", (url, clean, now)).lastrowid
            if old:
                self.db.execute("UPDATE saves SET archived=0 WHERE id=?", (sid,))
            for g, row in found:
                if row:
                    self._link(sid, row["id"])
                else:
                    self.db.execute("INSERT OR IGNORE INTO pending_groups VALUES(?,?,?)",
                                    (sid, key_of(g), " ".join(g.split())))
            self._note(sid, note, now)
            self._index(sid)
        return sid, bool(old)

    def _link(self, sid, gid, details=None, keep=False):
        row = self.one("SELECT details FROM save_groups WHERE save_id=? AND group_id=?", sid, gid)
        if row is None:
            self.db.execute("INSERT INTO save_groups VALUES(?,?,?,?)", (sid, gid, json.dumps(details or {}, ensure_ascii=False), time.time()))
        elif details:
            old = json.loads(row["details"])
            merged = {**details, **old} if keep else {**old, **details}
            self.db.execute("UPDATE save_groups SET details=? WHERE save_id=? AND group_id=?",
                            (json.dumps(merged, ensure_ascii=False), sid, gid))

    def _note(self, sid, note, when=None):
        note = (note or "").strip()
        if note and not self.one("SELECT 1 FROM notes WHERE save_id=? AND text=?", sid, note):
            self.db.execute("INSERT INTO notes(save_id,text,created_at) VALUES(?,?,?)", (sid, note, when or time.time()))

    def save_row(self, sid):
        row = self.one("SELECT * FROM saves WHERE id=?", sid)
        if not row:
            raise RewindError(f"There is no save with id {sid}. Use search_saves to find the right one.")
        return row

    def update_save(self, sid, note="", details=None, details_group=None, done=None, archived=None,
                    add_group=None, remove_group=None, retry=False):
        self.save_row(sid)
        add = self.group(add_group) if add_group else None
        remove = self.group(remove_group) if remove_group else None
        with self.tx():
            if add:
                self._link(sid, add["id"])
            if remove:
                self.db.execute("DELETE FROM save_groups WHERE save_id=? AND group_id=?", (sid, remove["id"]))
                if not self.one("SELECT 1 FROM save_groups WHERE save_id=?", sid):
                    raise RewindError("Every save needs a group. Add another group before removing this one.")
            if details:
                mine = self.all("SELECT g.id, g.name FROM save_groups sg JOIN groups g ON g.id=sg.group_id WHERE save_id=?", sid)
                if details_group:
                    gid = self.group(details_group)["id"]
                    if gid not in [r["id"] for r in mine]:
                        raise RewindError(f"Save {sid} is not in {details_group!r}.")
                elif len(mine) == 1:
                    gid = mine[0]["id"]
                else:
                    raise RewindError("Say which group these details are for: " + ", ".join(r["name"] for r in mine))
                self._link(sid, gid, details)
            self._note(sid, note)
            for column, value in (("done", done), ("archived", archived)):
                if value is not None:
                    self.db.execute(f"UPDATE saves SET {column}=? WHERE id=?", (int(value), sid))
            if retry:
                self.db.execute("UPDATE saves SET status='queued', attempts=0, next_try=0, error='' WHERE id=?", (sid,))
            self._index(sid)
        return self.show(sid)

    def show(self, sid, full=True):
        s = self.save_row(sid)
        groups, missing = {}, []
        for r in self.all("SELECT g.name, g.fields, sg.details FROM save_groups sg JOIN groups g ON g.id=sg.group_id "
                          "WHERE save_id=? ORDER BY g.name", sid):
            groups[r["name"]] = json.loads(r["details"])
            if json.loads(r["fields"]) and not groups[r["name"]]:
                missing.append({"group": r["name"], "wants": json.loads(r["fields"])})
        out = {"id": sid, "url": s["url"], "title": s["title"], "creator": s["creator"], "groups": groups,
               "notes": [r["text"] for r in self.all("SELECT text FROM notes WHERE save_id=? ORDER BY id", sid)],
               "saved_on": day(s["created_at"]), "status": s["status"], "done": bool(s["done"])}
        waiting = [r["name"] for r in self.all("SELECT name FROM pending_groups WHERE save_id=?", sid)]
        if waiting:
            out["new_group_names_to_confirm"] = waiting
        if s["error"]:
            out["problem"] = s["error"]
        if s["archived"]:
            out["archived"] = True
        if missing and s["status"] == "ready":
            out["details_missing"] = missing
        limit = None if full else 300
        for column in ("caption", "transcript", "screen_text"):
            text = s[column]
            if text:
                out[column] = text if limit is None or len(text) <= limit else text[:limit] + "…"
        return out

    # ---- search ----
    def _index_group(self, gid):
        for r in self.all("SELECT save_id FROM save_groups WHERE group_id=?", gid):
            self._index(r["save_id"])

    def _index(self, sid):
        s = self.save_row(sid)
        notes = "\n".join(r["text"] for r in self.all("SELECT text FROM notes WHERE save_id=?", sid))
        rows = self.all("SELECT g.name, sg.details FROM save_groups sg JOIN groups g ON g.id=sg.group_id WHERE save_id=?", sid)
        self.db.execute("DELETE FROM search WHERE rowid=?", (sid,))
        self.db.execute("INSERT INTO search(rowid,title,notes,details,caption,transcript,screen_text,creator,group_names) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (sid, s["title"], notes, "\n".join(r["details"] for r in rows), s["caption"], s["transcript"],
                         s["screen_text"], s["creator"], " ".join(r["name"] for r in rows)))

    def search(self, query="", group=None, done=None, since_days=None, needs=None, archived=False, limit=10):
        where, args = ["s.archived=?"], [int(archived)]
        if group:
            where.append("s.id IN (SELECT save_id FROM save_groups WHERE group_id=?)")
            args.append(self.group(group)["id"])
        if done is not None:
            where.append("s.done=?")
            args.append(int(done))
        if since_days:
            where.append("s.created_at>=?")
            args.append(time.time() - since_days * 86400)
        if needs == "details":
            where.append("s.status='ready' AND s.id IN (SELECT sg.save_id FROM save_groups sg JOIN groups g "
                         "ON g.id=sg.group_id WHERE sg.details='{}' AND g.fields!='[]')")
        elif needs == "group":
            where.append("s.id IN (SELECT save_id FROM pending_groups)")
        elif needs == "retry":
            where.append("s.status='failed'")
        words = re.findall(r"\w+", query or "")
        source, order = "saves s", "s.created_at DESC"
        if words:
            source = "search JOIN saves s ON s.id=search.rowid"
            where.append("search MATCH ?")
            args.append(" OR ".join(f'"{w}"*' for w in words))
            order = "bm25(search, 8, 8, 6, 3, 2, 2, 2, 3)"
        elif (query or "").strip():
            return {"total": 0, "saves": []}
        base = f"FROM {source} WHERE {' AND '.join(where)}"
        total = self.one(f"SELECT count(*) n {base}", *args)["n"]
        ids = self.all(f"SELECT s.id {base} ORDER BY {order} LIMIT ?", *args, limit)
        return {"total": total, "saves": [self.show(r["id"], full=False) for r in ids]}

    # ---- worker queue ----
    def requeue_interrupted(self):
        self.db.execute("UPDATE saves SET status='queued' WHERE status='processing'")

    def claim(self):
        with self.tx():
            row = self.one("SELECT id, url FROM saves WHERE status='queued' AND next_try<=? AND NOT archived "
                           "ORDER BY created_at LIMIT 1", time.time())
            if row:
                self.db.execute("UPDATE saves SET status='processing', attempts=attempts+1 WHERE id=?", (row["id"],))
        return row

    def finish(self, sid, found):
        columns = ("title", "creator", "caption", "duration", "transcript", "screen_text")
        with self.tx():
            self.db.execute(f"UPDATE saves SET {', '.join(c + '=?' for c in columns)}, status='ready', error=? WHERE id=?",
                            [found.get(c) if c == "duration" else found.get(c) or "" for c in columns]
                            + [found.get("problem", ""), sid])
            self._index(sid)

    def fail(self, sid, error, permanent=False):
        attempts = self.save_row(sid)["attempts"]
        final = permanent or attempts >= config.MAX_ATTEMPTS
        self.db.execute("UPDATE saves SET status=?, error=?, next_try=? WHERE id=?",
                        ("failed" if final else "queued", error[:500], time.time() + 300 * 4 ** (attempts - 1), sid))


class _Tx:
    def __init__(self, db):
        self.db = db

    def __enter__(self):
        self.db.execute("BEGIN IMMEDIATE")

    def __exit__(self, kind, *_):
        self.db.execute("ROLLBACK" if kind else "COMMIT")
