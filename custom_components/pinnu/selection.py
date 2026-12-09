"""Vilka lappar som blir listor i Home Assistant. Provad i tests/test_selection.py.

Surfplattan i köket syns för alla, så som standard visas bara listorna på hushållets tavla Vi och
dem man själv har valt.

Att göra-listor är som standard synliga för Assist, och en samtalsagent där kan styra saker i
huset. Därför tar "alla listor" aldrig med lappar som kommit med e-post eller från en webbsida: dem
får man välja själv. Vi och delade listor är med, eftersom poängen är att andra skriver i dem.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .checklist import parse_tasks
from .const import CONF_ALL, CONF_HOUSEHOLD, CONF_NOTES
from .protocol import Entry, Note


@dataclass(frozen=True)
class Choice:
    household: bool
    all_lists: bool
    selected: frozenset[str]

    @classmethod
    def from_options(cls, options: Mapping[str, Any]) -> Choice:
        return cls(
            bool(options.get(CONF_HOUSEHOLD, True)),
            bool(options.get(CONF_ALL, False)),
            frozenset(options.get(CONF_NOTES, ())),
        )

    @property
    def discovers(self) -> bool:
        """Behöver nya listor letas upp, eller räcker de valda?"""
        return self.household or self.all_lists

    def candidates(self, entries: Iterable[Entry]) -> set[str]:
        return {e.id for e in entries if e.has_tasks and (self.all_lists or (self.household and e.household))}


def choose(notes: Iterable[Note], choice: Choice, known: set[str]) -> tuple[dict[str, Note], set[str]]:
    """Listorna att visa, och de kända lappar som inte längre är valda.

    known är de lappar som redan har visats. En sådan finns kvar även när den sista raden har tagits
    bort, så att inköpslistan inte försvinner när den är tom.
    """
    shown: dict[str, Note] = {}
    dropped: set[str] = set()
    for note in notes:
        # Borttagen, inte längre delad, låst eller slängd: listan blir otillgänglig i stället.
        if note.missing or note.trashed:
            continue
        picked = note.id in choice.selected
        matches = not note.archived and (
            (choice.household and note.household) or (choice.all_lists and not note.from_outside)
        )
        if not picked and not matches:
            if note.id in known:
                dropped.add(note.id)
        elif picked or note.id in known or parse_tasks(note.body):
            shown[note.id] = note
    return shown, dropped


def title_of(note: Note) -> str:
    return " ".join(note.title.split()) or f"Checklist {note.id[:4]}"
