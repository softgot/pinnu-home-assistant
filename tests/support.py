"""Gemensamt för proven.

Modulerna utan Home Assistant laddas under namnet pinnu_pure, så att paketets __init__.py (som
kräver Home Assistant) aldrig körs. FakePinnu härmar serverns verktyg: format.ts och databasens
edit_note, append_to_note och write_note (supabase/migrations/20261117100000_anteckningar.sql).
"""

from __future__ import annotations

import importlib
import json
import re
import sys
import types
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "pinnu"

if "pinnu_pure" not in sys.modules:
    package = types.ModuleType("pinnu_pure")
    package.__path__ = [str(PACKAGE_DIR)]
    sys.modules["pinnu_pure"] = package


def load(name: str):
    return importlib.import_module(f"pinnu_pure.{name}")


def note_id(n: int) -> str:
    return f"7e57a000-0000-4000-8000-{n:012d}"


class FakePinnu:
    def __init__(self) -> None:
        self.notes: dict[str, dict] = {}
        self.calls: list[str] = []
        # Körs en gång, strax före nästa skrivning: någon annan hinner före.
        self.before_write = None
        self.status = 200

    def add(self, n: int, body: str, *, title: str = "Handla", **flags) -> str:
        key = note_id(n)
        self.notes[key] = {"body": body, "title": title, "version": 1, **flags}
        return key

    def body(self, key: str) -> str:
        return self.notes[key]["body"]

    def change(self, key: str, body: str) -> None:
        """En ändring från telefonen."""
        self.notes[key]["body"] = body
        self.notes[key]["version"] += 1

    async def post(self, headers: dict, request: dict) -> tuple[int, str, str]:
        if self.status != 200:
            return self.status, "application/json", "{}"
        name = request["params"]["name"]
        assert headers["Mcp-Name"] == name
        args = request["params"]["arguments"]
        self.calls.append(name)
        if name in ("edit_note", "append_to_note", "write_note") and self.before_write:
            hook, self.before_write = self.before_write, None
            hook()
        text, error = getattr(self, f"_{name}")(args)
        result = {"content": [{"type": "text", "text": text}]}
        if error:
            result["isError"] = True
        message = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        return 200, "text/event-stream", f"event: message\ndata: {json.dumps(message, ensure_ascii=False)}\n\n"

    def _list_notes(self, args):
        keys = list(self.notes)[args["offset"] : args["offset"] + args["limit"]]
        if not keys:
            return ("No more notes." if args["offset"] else "No notes found."), False
        lines = [f"{len(keys)} of {len(self.notes)} notes"]
        for key in keys:
            note = self.notes[key]
            parts = [key, f'"{note["title"]}"']
            if note.get("household"):
                parts.append("on the household board")
            if re.search(r"^\s*[-*+] \[[ xX]\] ", note["body"], re.M):
                parts.append("tasks 0/1")
            parts += [f"v{note['version']}", "edited 2026-12-08T10:00Z"]
            lines.append("- " + " · ".join(parts) + "\n  förhandsvisning")
        return "\n".join(lines), False

    def _read_notes(self, args):
        parts = []
        for key in args["ids"]:
            note = self.notes.get(key)
            if note is None:
                parts.append(f'<note id="{key}" missing="true"></note>')
                continue
            attributes = [f'id="{key}"', f'version="{note["version"]}"']
            if note.get("read_only"):
                attributes += ['shared="with_you"', 'access="read_only"']
            if note.get("household"):
                attributes.append('household_board="true"')
            attributes.append(f'title="{note["title"]}"')
            if note.get("trashed"):
                attributes.append('trashed="2026-12-08T10:00Z"')
            if note.get("archived"):
                attributes.append('archived="true"')
            body = re.sub(r"</(note|attachments)", r"<\\/\1", note["body"], flags=re.I)
            parts.append(f"<note {' '.join(attributes)}>\n{body}\n</note>")
        return "\n\n".join(parts), False

    def _writable(self, key):
        if key not in self.notes:
            return "Note not found. Check the id with list_notes."
        if self.notes[key].get("read_only"):
            return "The user can only read this shared note. The owner has not let them edit it."
        return None

    def _edit_note(self, args):
        key = args["id"]
        if problem := self._writable(key):
            return problem, True
        body = self.notes[key]["body"]
        for edit in args["edits"]:
            count = body.count(edit["old_text"])
            if count == 0:
                return "old_text was not found in the note (edit #1). Nothing was changed.", True
            if count > 1:
                return f"old_text appears {count} times (edit #1). Nothing was changed.", True
            body = body.replace(edit["old_text"], edit["new_text"])
        self.change(key, body)
        return "Edited.", False

    def _append_to_note(self, args):
        key = args["id"]
        if problem := self._writable(key):
            return problem, True
        body = self.notes[key]["body"]
        self.change(key, args["text"] if body == "" else body.rstrip("\n") + "\n" + args["text"])
        return "Appended.", False

    def _write_note(self, args):
        key = args["id"]
        if problem := self._writable(key):
            return problem, True
        if args["expected_version"] != self.notes[key]["version"]:
            return "The note has changed since you read it (now version 9). Nothing was changed.", True
        self.change(key, args["body"])
        return "Wrote.", False
