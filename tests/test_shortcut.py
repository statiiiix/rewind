"""Plays the shortcut's steps with pretend taps. It cannot check iPhone permissions."""
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from rewind.store import Store
from rewind.worker import parse

LINK = "https://www.instagram.com/reel/ABC/?igsh=1"


def built():
    found = {}
    try:
        source = (Path(__file__).parent.parent / "shortcut/build.py")
        code = compile(source.read_text("utf-8"), str(source), "exec")
        exec(code, found := {"__name__": "test", "__file__": str(source)})
    except SystemExit:
        pass
    return found


def play(steps, taps, typed, files, link=LINK):
    """Runs once. `files` is the phone's storage, kept between runs. Returns what was saved and the lists shown."""
    taps, typed, variables, outputs, saved, shown, checks, skipping = list(taps), list(typed), {}, {}, [], [], [], None

    def token(t):
        if t["Type"] == "ExtensionInput":
            return link
        return variables[t["VariableName"]] if t["Type"] == "Variable" else outputs[t["OutputUUID"]]

    def value(v):
        if isinstance(v, str):
            return v
        if v["WFSerializationType"] == "WFTextTokenAttachment":
            return token(v["Value"])
        text = v["Value"]["string"]
        for spot, t in sorted(v["Value"]["attachmentsByRange"].items(), key=lambda i: -int(i[0][1:].split(",")[0])):
            at = int(spot[1:].split(",")[0])
            assert text[at] == "\ufffc"
            text = text[:at] + token(t) + text[at + 1:]
        return text

    for step in steps:
        kind, p = step["WFWorkflowActionIdentifier"].removeprefix("is.workflow.actions."), step["WFWorkflowActionParameters"]
        if skipping:
            if p.get("GroupingIdentifier") == skipping and p["WFControlFlowMode"] in (1, 2):
                skipping = None
            continue
        if kind == "setvariable":
            variables[p["WFVariableName"]] = value(p["WFInput"])
        elif kind == "gettext":
            outputs[p["UUID"]] = value(p["WFTextActionText"])
        elif kind == "text.split":
            outputs[p["UUID"]] = value(p["text"]).split("\n")
        elif kind == "choosefromlist":
            tap = taps.pop(0)
            shown.append(value(p["WFInput"]))
            assert tap in shown[-1], (tap, shown[-1])
            outputs[p["UUID"]] = tap
        elif kind == "ask":
            outputs[p["UUID"]] = typed.pop(0)
        elif kind == "conditional":
            if p["WFControlFlowMode"] == 1:
                skipping = p["GroupingIdentifier"]
            elif p["WFControlFlowMode"] == 0 and p["WFConditionalActionString"] not in value(p["WFInput"]["Variable"]):
                skipping = p["GroupingIdentifier"]
        elif kind in ("date", "format.date"):
            outputs[p["UUID"]] = "2026-12-24-120000-000"
        elif kind == "documentpicker.save":
            path = value(p["WFFileDestinationPath"])
            (checks if "/Check/" in path else saved).append((path, value(p["WFInput"])))
            assert saved, "the reel must be saved before anything is checked"
        elif kind in ("documentpicker.open", "base64encode"):
            outputs[p["UUID"]] = files[p["WFGetFilePath"]] if kind.endswith("open") else value(p["WFInput"])
        elif kind == "file.append":
            old = files.get(p["WFFilePath"], "")
            files[p["WFFilePath"]] = old + ("\n" if old else "") + value(p["WFInput"])
            outputs[p["UUID"]] = files[p["WFFilePath"]]
        elif kind == "detect.text":
            outputs[p["UUID"]] = value(p["WFInput"])
        elif kind == "text.replace":
            outputs[p["UUID"]] = re.sub(p["WFReplaceTextFind"], p["WFReplaceTextReplace"], value(p["WFInput"]))
        elif kind == "alert":
            pass
        elif kind == "notification":
            value(p["WFNotificationActionBody"])
        else:
            raise AssertionError(f"unknown step {kind}")
    assert not taps and not typed
    return saved, shown


NOTE, NEW = "📝 Add a note", "➕ New group"


class Shortcut(unittest.TestCase):
    def setUp(self):
        with mock.patch("rewind.store.Store.phone_names", return_value=["Content ideas", "Content tips"]):
            self.built = built()
            self.steps, self.files = self.built["actions"], {}

    def share(self, taps, typed=(), **more):
        return play(self.steps, taps, typed, self.files, **more)

    def test_every_path(self):
        for taps, typed, want in ((["Content tips"], [], (LINK, "Content tips", "")), ([NEW], ["Cars"], (LINK, "Cars", "")),
                                  ([NOTE, "Content ideas"], ["love it"], (LINK, "Content ideas", "love it")),
                                  ([NOTE, NEW], ["love it", "Gym"], (LINK, "Gym", "love it"))):
            [(path, content)], _ = self.share(taps, typed)
            self.assertEqual(path, "Rewind/Inbox/2026-12-24-120000-000.txt")
            self.assertEqual(parse(content), want)

    def test_list_and_single_file(self):
        _, [shown] = self.share(["Content ideas"])
        self.assertEqual(shown, [NOTE, NEW, "Content ideas", "Content tips"])
        touching = [s["WFWorkflowActionIdentifier"] for s in self.steps if "file" in s["WFWorkflowActionIdentifier"]
                    or "documentpicker" in s["WFWorkflowActionIdentifier"]]
        self.assertEqual(touching, ["is.workflow.actions.documentpicker.save"])

    def test_groups_named_when_building(self):
        with tempfile.TemporaryDirectory() as folder, Store(Path(folder) / "t.db") as store:
            store.create_group("Recipes")
            store.add_alias("Recipes", "Cooking")
            groups = self.built["phone_groups"](store, ["Content tips", "Content ideas", "cooking"])
            self.assertEqual(groups, ["Content tips", "Content ideas", "Recipes"])
            self.assertEqual(self.built["phone_groups"](store, ["Gym"])[:3], ["Gym", "Content tips", "Content ideas"])
            self.assertEqual(len(store.list_groups()["groups"]), 4)

    def test_opened_without_a_link_saves_nothing(self):
        self.assertEqual(self.share([], link=""), ([], []))
        self.assertEqual(self.files, {})


if __name__ == "__main__":
    unittest.main()
