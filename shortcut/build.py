"""Builds "Rewind.shortcut" for the iPhone share menu.

    python shortcut/build.py "Recipes" "Places to visit"

Names that are not groups yet are created. They come first in the phone's list, in the order given,
followed by any other groups. With no names, it uses the groups that already exist."""
import plistlib
import subprocess
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rewind.store import RewindError, Store

HERE = Path(__file__).parent
actions = []


def add(kind, **params):
    uid = str(uuid.uuid4()).upper()
    actions.append({"WFWorkflowActionIdentifier": "is.workflow.actions." + kind,
                    "WFWorkflowActionParameters": {"UUID": uid, **params}})
    return uid


def out(uid, name):
    return {"Type": "ActionOutput", "OutputUUID": uid, "OutputName": name}


def var(name):
    return {"Type": "Variable", "VariableName": name}


def whole(value):
    return {"Value": value, "WFSerializationType": "WFTextTokenAttachment"}


def text(*parts):
    string, spots = "", {}
    for p in parts:
        if isinstance(p, str):
            string += p
        else:
            spots["{%d, 1}" % len(string)] = p
            string += "\ufffc"
    return {"Value": {"string": string, "attachmentsByRange": spots}, "WFSerializationType": "WFTextTokenString"}


def setvar(name, value):
    add("setvariable", WFVariableName=name, WFInput=whole(value))


def when_contains(name, words, body, otherwise=None):
    group = str(uuid.uuid4()).upper()
    add("conditional", GroupingIdentifier=group, WFControlFlowMode=0, WFCondition=99, WFConditionalActionString=words,
        WFInput={"Type": "Variable", "Variable": whole(var(name))})
    body()
    if otherwise:
        add("conditional", GroupingIdentifier=group, WFControlFlowMode=1)
        otherwise()
    add("conditional", GroupingIdentifier=group, WFControlFlowMode=2)


def ask(prompt, name):
    setvar(name, out(add("ask", WFAskActionPrompt=prompt, WFInputType="Text"), "Provided Input"))


def choose(prompt, *first):
    lines = add("gettext", WFTextActionText="\n".join([*first, *GROUPS]))
    items = add("text.split", text=whole(out(lines, "Text")), WFTextSeparator="New Lines")
    setvar("Group", out(add("choosefromlist", WFInput=whole(out(items, "Split Text")),
                            WFChooseFromListActionPrompt=prompt), "Chosen Item"))


def save():
    setvar("Note", out(add("gettext", WFTextActionText=""), "Text"))
    choose("Save to which group?", NOTE, NEW)
    when_contains("Group", NOTE, lambda: (ask("Why are you saving it?", "Note"), choose("Save to which group?", NEW)))
    when_contains("Group", NEW, lambda: ask("Name the group", "Group"))
    content = add("gettext", WFTextActionText=text("url: ", var("Link"), "\ngroup: ", var("Group"), "\nnote: ", var("Note")))
    now = add("date")
    stamp = add("format.date", WFDate=text(out(now, "Date")), WFDateFormatStyle="Custom", WFDateFormat="yyyy-MM-dd-HHmmss-SSS")
    add("documentpicker.save", WFInput=whole(out(content, "Text")), WFAskWhereToSave=False, WFSaveFileOverwrite=False,
        WFFileDestinationPath=text("Rewind/Inbox/", out(stamp, "Formatted Date"), ".txt"))
    add("notification", WFNotificationActionTitle="Rewind", WFNotificationActionBody=text("Saved to ", var("Group"), " ✓"))


# The list is fixed when this is built. The shortcut touches exactly one file, the save itself,
# because the iPhone can ask permission for every file it reads or writes.
def phone_groups(store, wanted):
    for name in reversed(wanted):  # newest shows first, so this keeps their order on a rebuild
        if not store.find_group(name):
            store.create_group(name, confirmed_different=True)  # the user listed them, so they are separate
    return list(dict.fromkeys([store.find_group(n)["name"] for n in wanted] + store.phone_names()))


with Store() as store:
    try:
        GROUPS = phone_groups(store, sys.argv[1:] if __name__ == "__main__" else [])
    except RewindError as e:
        sys.exit(str(e))
if not GROUPS:
    sys.exit('Which groups should the phone show? For example: build.py "Recipes" "Places to visit"')
NOTE, NEW = "📝 Add a note", "➕ New group"
setvar("Link", out(add("gettext", WFTextActionText=text({"Type": "ExtensionInput"})), "Text"))
when_contains("Link", "http", save, lambda: add(
    "alert", WFAlertActionTitle="Nothing saved", WFAlertActionCancelButtonShown=False,
    WFAlertActionMessage="Open a reel, tap Share, then choose Rewind."))

if __name__ != "__main__":
    raise SystemExit  # the test only needs the actions

raw = HERE / "unsigned.shortcut"
raw.write_bytes(plistlib.dumps({
    "WFWorkflowActions": actions, "WFWorkflowClientVersion": "1146.14", "WFWorkflowMinimumClientVersion": 900,
    "WFWorkflowMinimumClientVersionString": "900", "WFWorkflowHasShortcutInputVariables": True,
    "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4282601983, "WFWorkflowIconGlyphNumber": 59511},
    "WFWorkflowImportQuestions": [], "WFWorkflowTypes": ["ActionExtension"], "WFQuickActionSurfaces": [],
    "WFWorkflowInputContentItemClasses": ["WFURLContentItem", "WFStringContentItem", "WFSafariWebPageContentItem"],
    "WFWorkflowOutputContentItemClasses": [], "WFWorkflowNoInputBehavior": {
        "Name": "WFWorkflowNoInputBehaviorGetClipboard", "Parameters": {}},
}, fmt=plistlib.FMT_BINARY))
subprocess.run(["shortcuts", "sign", "--mode", "people-who-know-me", "--input", str(raw),
                "--output", str(HERE / "Rewind.shortcut")], check=True, timeout=60)
raw.unlink()
print("Built", HERE / "Rewind.shortcut", "with these groups:", ", ".join(GROUPS))
