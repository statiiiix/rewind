import tempfile
import unittest
from pathlib import Path

from rewind.links import canonical, find_url
from rewind.store import RewindError, Store

REEL = "https://www.instagram.com/reel/ABC123/"


class Links(unittest.TestCase):
    def test_same_post_same_link(self):
        for u in ("https://www.instagram.com/reel/ABC123/?igsh=xyz", "https://instagram.com/p/ABC123",
                  "https://www.instagram.com/someone/reel/ABC123/", "https://www.instagram.com/reels/ABC123/"):
            self.assertEqual(canonical(u), REEL)
        for u in ("https://youtu.be/dQw4?si=1", "https://youtube.com/shorts/dQw4?feature=share",
                  "https://www.youtube.com/watch?v=dQw4&t=3"):
            self.assertEqual(canonical(u), "https://www.youtube.com/watch?v=dQw4")
        self.assertEqual(canonical("https://x.com/a?id=4&utm_source=q"), "https://x.com/a?id=4")

    def test_rejects_non_web(self):
        for u in ("file:///etc/passwd", "hello", "--exec=x"):
            with self.assertRaises(ValueError):
                canonical(u)

    def test_finds_link_in_shared_text(self):
        self.assertEqual(find_url("Look at this https://a.co/x. wow"), "https://a.co/x")
        self.assertIsNone(find_url("nothing"))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Store(Path(self.tmp.name) / "r.db")
        self.s.create_group("Cooking", "Recipes", ["ingredients", "time"])
        self.s.create_group("Content ideas", "Hooks", ["hook"])

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def ready(self, url, group, **found):
        sid, _ = self.s.add_save(url, [group])
        self.s.finish(sid, found)
        return sid


class Groups(Base):
    def test_group_is_required_and_must_exist(self):
        for groups in ([], [""], ["Nope"]):
            with self.assertRaises(RewindError):
                self.s.add_save(REEL, groups)
        self.assertEqual(self.s.search()["total"], 0)

    def test_lookalike_needs_confirmation(self):
        with self.assertRaises(RewindError):
            self.s.create_group("cookin")
        self.s.create_group("Cooking gear", confirmed_different=True)
        with self.assertRaises(RewindError):
            self.s.create_group("COOKING", confirmed_different=True)

    def test_small_words_do_not_make_groups_alike(self):
        self.s.create_group("Places to visit")
        self.s.create_group("Things to buy")
        with self.assertRaises(RewindError):
            self.s.create_group("Places to eat")

    def test_alias_remembered(self):
        self.s.add_alias("Cooking", "Recipes")
        sid, _ = self.s.add_save(REEL, ["recipes"])
        self.assertEqual(list(self.s.show(sid)["groups"]), ["Cooking"])

    def test_old_name_can_become_its_own_group(self):
        self.s.add_alias("Cooking", "AI tools")
        with self.assertRaises(RewindError):
            self.s.create_group("AI tools")
        self.s.create_group("AI tools", confirmed_different=True)
        self.assertEqual(self.s.find_group("ai tools")["name"], "AI tools")

    def test_phone_new_name_waits_then_resolves(self):
        sid, _ = self.s.add_save(REEL, ["Cars"], from_phone=True)
        self.assertEqual(self.s.show(sid)["new_group_names_to_confirm"], ["Cars"])
        self.assertIn("Cars", self.s.phone_names())
        self.s.create_group("Cars")
        self.assertEqual(list(self.s.show(sid)["groups"]), ["Cars"])
        self.assertEqual(self.s.list_groups()["new_names_from_phone"], [])
        self.assertEqual(self.s.search("cars")["total"], 1)
        other, _ = self.s.add_save("https://a.co/2", ["Recipes"], from_phone=True)
        self.s.add_alias("Cooking", "recipes")
        self.assertEqual(list(self.s.show(other)["groups"]), ["Cooking"])

    def test_merge_keeps_saves_details_and_old_name(self):
        sid = self.ready(REEL, "Cooking", title="Pasta")
        self.s.update_save(sid, details={"time": "20"})
        self.s.merge_group("Cooking", "Content ideas")
        self.assertEqual(self.s.show(sid)["groups"], {"Content ideas": {"time": "20"}})
        self.assertEqual(self.s.find_group("cooking")["name"], "Content ideas")

    def test_split_is_all_or_nothing(self):
        sid = self.ready(REEL, "Cooking")
        self.s.create_group("Desserts")
        with self.assertRaises(RewindError):
            self.s.split_group("Cooking", "Desserts", [sid, 99])
        self.assertEqual(list(self.s.show(sid)["groups"]), ["Cooking"])
        self.s.split_group("Cooking", "Desserts", [sid])
        self.assertEqual(list(self.s.show(sid)["groups"]), ["Desserts"])

    def test_rename_keeps_old_name_working(self):
        self.s.rename_group("Cooking", "Food")
        self.assertEqual(self.s.find_group("cooking")["name"], "Food")
        self.s.rename_group("Food", "Cooking")
        self.assertEqual(self.s.find_group("food")["name"], "Cooking")


class Saves(Base):
    def test_duplicate_adds_group_and_note(self):
        a, _ = self.s.add_save(REEL, ["Cooking"], "yum")
        b, old = self.s.add_save(REEL + "?igsh=1", ["Content ideas"], "great hook")
        self.assertEqual((a, True), (b, old))
        self.assertEqual(set(self.s.show(a)["groups"]), {"Cooking", "Content ideas"})
        self.assertEqual(self.s.show(a)["notes"], ["yum", "great hook"])

    def test_cannot_remove_last_group(self):
        sid = self.ready(REEL, "Cooking")
        with self.assertRaises(RewindError):
            self.s.update_save(sid, note="lost?", remove_group="Cooking")
        self.assertEqual(list(self.s.show(sid)["groups"]), ["Cooking"])
        self.s.update_save(sid, add_group="Content ideas", remove_group="Cooking")
        self.assertEqual(list(self.s.show(sid)["groups"]), ["Content ideas"])

    def test_search(self):
        a = self.ready(REEL, "Cooking", title="Creamy pasta", transcript="add garlic and cream")
        b = self.ready("https://a.co/2", "Content ideas", title="Hook", transcript="stop scrolling")
        c = self.ready("https://a.co/3", "Cooking", title="وصفة", transcript="دجاج مع الرز")
        ids = lambda **k: [x["id"] for x in self.s.search(**k)["saves"]]
        self.assertEqual(ids(query="garlic"), [a])
        self.assertEqual(ids(query="scroll"), [b])
        self.assertEqual(ids(query="دجاج"), [c])
        self.assertEqual(ids(query='garlic" OR (*'), [a])
        self.assertEqual(ids(query="garlic", group="Content ideas"), [])
        self.assertEqual(set(ids(needs="details")), {a, b, c})
        self.s.update_save(a, details={"ingredients": ["parmesan"]}, done=True)
        self.assertEqual(ids(query="parmesan"), [a])
        self.assertEqual(ids(done=True), [a])
        self.s.update_save(a, archived=True)
        self.assertEqual(ids(query="garlic"), [])

    def test_retry_backs_off_then_fails(self):
        sid, _ = self.s.add_save(REEL, ["Cooking"], "keep me")
        for _ in range(4):
            self.s.db.execute("UPDATE saves SET next_try=0")
            self.assertEqual(self.s.claim()["id"], sid)
            self.s.fail(sid, "offline")
            self.assertIsNone(self.s.claim())
        shown = self.s.show(sid)
        self.assertEqual((shown["status"], shown["notes"]), ("failed", ["keep me"]))
        self.s.update_save(sid, retry=True)
        self.assertEqual(self.s.claim()["id"], sid)


if __name__ == "__main__":
    unittest.main()
