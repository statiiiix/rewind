import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rewind import config, media, worker
from rewind.store import Store


class Worker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        paths = dict(DATA=root / "d", DB=root / "d/r.db", LOCK=root / "d/lock", ARCHIVE=root / "d/imported",
                     INBOX=root / "p/Inbox", PROBLEMS=root / "p/Problems", GROUPS_FILE=root / "p/groups.txt")
        self.patch = mock.patch.multiple(config, **paths)
        self.patch.start()
        config.INBOX.mkdir(parents=True)
        with Store() as s:
            s.create_group("Cooking")

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def drop(self, name, text):
        (config.INBOX / name).write_text(text, "utf-8")

    def saves(self):
        with Store() as s:
            return s.search(limit=50)["saves"]

    def test_parse(self):
        self.assertEqual(worker.parse("url: Look https://a.co/1?x=2 !\ngroup: Cooking\nnote: a\ngroup: not this"),
                         ("https://a.co/1?x=2", "Cooking", "a\ngroup: not this"))
        self.assertEqual(worker.parse("url: Nice reel\nhttps://a.co/1\r\ngroup: طبخ\nnote: "), ("https://a.co/1", "طبخ", ""))

    def test_inbox_to_ready(self):
        self.drop("1.txt", "url: https://a.co/1\ngroup: cooking\nnote: yum")
        self.drop("2.txt", "url: https://a.co/2\ngroup: Cars\nnote:")
        self.drop("bad.txt", "url: \ngroup: Cooking")
        self.drop("nogroup.txt", "url: https://a.co/3\ngroup: ")
        worker.run(lambda url: {"title": "T " + url})
        got = {s["url"]: s for s in self.saves()}
        self.assertEqual(set(got), {"https://a.co/1", "https://a.co/2"})
        self.assertEqual((got["https://a.co/1"]["status"], got["https://a.co/1"]["notes"]), ("ready", ["yum"]))
        self.assertEqual(got["https://a.co/2"]["new_group_names_to_confirm"], ["Cars"])
        self.assertEqual(sorted(f.name for f in config.PROBLEMS.iterdir()), ["bad.txt", "nogroup.txt"])
        self.assertEqual(list(config.INBOX.iterdir()), [])
        self.assertEqual(set(config.GROUPS_FILE.read_text().splitlines()), {"Cooking", "Cars"})

    def test_phone_list_is_never_empty(self):
        config.DB = config.DATA / "none.db"
        worker.run()
        self.assertEqual(config.GROUPS_FILE.read_text("utf-8"), "➕ New group")

    def test_failure_keeps_the_save_and_continues(self):
        self.drop("1.txt", "url: https://a.co/1\ngroup: Cooking\nnote: keep")
        self.drop("2.txt", "url: https://a.co/2\ngroup: Cooking")

        def look(url):
            if url.endswith("1"):
                raise media.MediaError("blocked")
            return {"title": "ok"}
        worker.run(look)
        got = {s["url"]: s for s in self.saves()}
        self.assertEqual((got["https://a.co/1"]["status"], got["https://a.co/1"]["problem"]), ("queued", "blocked"))
        self.assertEqual(got["https://a.co/2"]["status"], "ready")

    def test_private_addresses_refused(self):
        with self.assertRaises(media.MediaError) as e:
            media.check_public("http://127.0.0.1/x")
        self.assertTrue(e.exception.permanent)


if __name__ == "__main__":
    unittest.main()
