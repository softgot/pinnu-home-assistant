"""Ändringar från Home Assistant till Pinnu. Provad i tests/test_sync.py.

Varje ändring börjar med att lappen läses på nytt, så att den görs på det som står där nu och
inte på det surfplattan visade. Hann någon ändra mellan läsningen och skrivningen nekar servern,
och då läses den en gång till.
"""

from __future__ import annotations

from collections.abc import Callable

from .checklist import (
    Action,
    Append,
    Edit,
    Task,
    Write,
    clean_text,
    new_line,
    parse_tasks,
    plan_append,
    plan_replace,
    remove_lines,
    resolve,
    split_body,
    with_checked,
    with_text,
)
from .client import PinnuClient
from .protocol import Conflict, Note, NoteGone, PinnuError, ReadOnly

ATTEMPTS = 3


class ItemChanged(PinnuError):
    """Raden finns inte längre som den visades."""


class EmptyItem(PinnuError):
    """En rad utan text."""


class UnsafeRewrite(PinnuError):
    """Lappen går inte att skriva tillbaka hel (se Note.exact)."""


async def _apply(client: PinnuClient, note_id: str, build: Callable[[Note], Action | None]) -> None:
    for attempt in range(1, ATTEMPTS + 1):
        note = (await client.read_notes([note_id]))[0]
        if note.missing or note.trashed:
            raise NoteGone("gone")
        if note.read_only:
            raise ReadOnly("read only")
        action = build(note)
        try:
            if isinstance(action, Edit):
                await client.edit_note(note_id, action.old_text, action.new_text)
            elif isinstance(action, Append):
                await client.append_to_note(note_id, action.text)
            elif isinstance(action, Write):
                if not note.exact:
                    raise UnsafeRewrite("unsafe")
                await client.write_body(note_id, action.body, note.version)
            return
        except Conflict:
            if attempt == ATTEMPTS:
                raise


async def create_item(client: PinnuClient, note_id: str, summary: str, checked: bool = False) -> None:
    text = clean_text(summary)
    if not text:
        raise EmptyItem("empty")
    await _apply(client, note_id, lambda note: plan_append(note.body, new_line(text, checked)))


async def update_item(client: PinnuClient, note_id: str, ref: Task, summary: str | None, checked: bool) -> None:
    """Bockar av, bockar ur eller byter namn på raden som visades som ref."""
    # En oändrad text lämnas orörd, även om den har ovanliga tecken som annars städas bort.
    text = ref.text if summary is None or summary == ref.text else clean_text(summary)
    if not text:
        raise EmptyItem("empty")
    if text == ref.text and checked == ref.checked:
        return

    def build(note: Note) -> Action | None:
        tasks = parse_tasks(note.body)
        target = resolve(tasks, ref)
        if target is None:
            # Någon annan har redan gjort samma sak, till exempel på telefonen.
            if any(t.text == text and t.checked == checked for t in tasks):
                return None
            raise ItemChanged("changed")
        line = split_body(note.body)[0][target.line]
        changed = with_text(line, text) if text != ref.text else line
        if checked != target.checked:
            changed = with_checked(changed, checked)
        return None if changed == line else plan_replace(note.body, target.line, changed)

    await _apply(client, note_id, build)


async def delete_items(client: PinnuClient, note_id: str, refs: list[Task]) -> None:
    """Tar bort raderna. En rad som har ändrats sedan den visades får vara kvar."""

    def build(note: Note) -> Action | None:
        left = parse_tasks(note.body)
        lines: set[int] = set()
        for ref in refs:
            target = resolve(left, ref)
            if target:
                left.remove(target)
                lines.add(target.line)
        if not lines:
            return None
        if len(lines) == 1:
            return plan_replace(note.body, lines.pop(), None)
        # Flera på en gång (Rensa avbockade) skrivs i ett steg, med versionen som villkor.
        return Write(remove_lines(note.body, lines))

    await _apply(client, note_id, build)
