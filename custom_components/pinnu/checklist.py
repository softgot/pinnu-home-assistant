"""Listorna i en lapps Markdown, och hur en ändring görs utan att skriva över någon annans.

Ren logik utan Home Assistant, provad i tests/test_checklist.py. Samma tolkning som appens
src/lib/markdown.ts: "- [ ] sak" och "- [x] sak", aldrig inuti en stängd kodruta.

Texten i en rad kan vara skriven av vem som helst (delade lappar, e-post). Den är bara text: inget
här tolkar den som något annat.

En ändring görs på ett av tre sätt (Edit, Write, Append), se plan_replace.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass

_BREAK = re.compile(r"(\r\n|\r|\n)")
_TASK = re.compile(r"(\s*[-*+] \[)([ xX])(\])(?: ([^  ]*))?")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})([^`]*)")
_NOT_ONE_LINE = re.compile(r"[\r\n\v\f\x00\x1c\x1d\x1e\x85  ]+")


@dataclass(frozen=True)
class Task:
    """En rad att bocka av.

    uid bygger på texten och vilken i ordningen med samma text det är, eftersom Markdown inte har
    några id. Det är därför samma före och efter att raden bockas av.
    """

    uid: str
    text: str
    checked: bool
    line: int


@dataclass(frozen=True)
class Edit:
    """Byt en hel rad, med radbrytningen före och efter (verktyget edit_note)."""

    old_text: str
    new_text: str


@dataclass(frozen=True)
class Write:
    """Skriv hela texten, bara om lappens version är den som lästes (write_note)."""

    body: str


@dataclass(frozen=True)
class Append:
    """Lägg till sist (append_to_note)."""

    text: str


Action = Edit | Write | Append


def split_body(body: str) -> tuple[list[str], list[str]]:
    """Raderna och radbrytningarna mellan dem, så att texten kan sättas ihop exakt som den var."""
    parts = _BREAK.split(body)
    return parts[0::2], parts[1::2]


def join_body(lines: list[str], breaks: list[str]) -> str:
    return "".join(line + (breaks[i] if i < len(breaks) else "") for i, line in enumerate(lines))


def _code_lines(lines: list[str]) -> set[int]:
    """Raderna i stängda kodrutor. En ruta som aldrig stängs räknas inte."""
    inside: set[int] = set()
    # Kortaste början per tecken som aldrig stängdes: en lika lång senare stängs inte heller.
    hopeless: dict[str, int] = {}
    i = 0
    while i < len(lines):
        opened = _FENCE.fullmatch(lines[i])
        if not opened or len(opened[1]) >= hopeless.get(opened[1][0], 1 << 30):
            i += 1
            continue
        mark = opened[1]
        end = i + 1
        while end < len(lines):
            close = _FENCE.fullmatch(lines[end])
            if close and close[1][0] == mark[0] and len(close[1]) >= len(mark) and not close[2].strip():
                break
            end += 1
        if end == len(lines):
            hopeless[mark[0]] = len(mark)
            i += 1
            continue
        inside.update(range(i, end + 1))
        i = end + 1
    return inside


def _task_lines(lines: list[str]) -> list[tuple[int, re.Match[str]]]:
    code = _code_lines(lines)
    found = []
    for index, line in enumerate(lines):
        match = None if index in code else _TASK.fullmatch(line)
        if match:
            found.append((index, match))
    return found


def parse_tasks(body: str) -> list[Task]:
    """Raderna att bocka av. Tomma rader ("- [ ]") visas inte."""
    seen: dict[str, int] = {}
    tasks = []
    for index, match in _task_lines(split_body(body)[0]):
        text = (match[4] or "").strip()
        if not text:
            continue
        number = seen.get(text, 0)
        seen[text] = number + 1
        digest = hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]
        tasks.append(Task(f"{digest}-{number}", text, match[2] != " ", index))
    return tasks


def clean_text(text: str) -> str:
    """Texten för en rad: en enda rad, utan tecken som skulle göra den till flera."""
    return _NOT_ONE_LINE.sub(" ", text).strip()


def new_line(text: str, checked: bool = False) -> str:
    return f"- [{'x' if checked else ' '}] {clean_text(text)}"


def with_checked(line: str, checked: bool) -> str:
    """Bockar i eller ur raden. Resten av raden lämnas exakt som den var."""
    match = _match_task(line)
    return line[: match.start(2)] + ("x" if checked else " ") + line[match.end(2) :]


def with_text(line: str, text: str) -> str:
    match = _match_task(line)
    return f"{match[1]}{match[2]}{match[3]} {clean_text(text)}"


def _match_task(line: str) -> re.Match[str]:
    match = _TASK.fullmatch(line)
    if not match:
        raise ValueError("not a task line")
    return match


def resolve(tasks: Iterable[Task], ref: Task) -> Task | None:
    """Samma rad i en nyläst text: samma ord och samma kryss, helst på samma plats i ordningen."""
    same = [t for t in tasks if t.text == ref.text and t.checked == ref.checked]
    return next((t for t in same if t.uid == ref.uid), same[0] if same else None)


def remove_lines(body: str, indexes: set[int]) -> str:
    lines, breaks = split_body(body)
    kept = [i for i in range(len(lines)) if i not in indexes]
    return "".join((breaks[i - 1] if n else "") + lines[i] for n, i in enumerate(kept))


def _only_at(body: str, piece: str) -> bool:
    """Finns biten exakt en gång, även räknat med överlappande träffar?"""
    first = body.find(piece)
    return first >= 0 and body.find(piece, first + 1) < 0


def _whole_line(body: str, index: int) -> tuple[str, str, str] | None:
    """Radbrytningen före, raden och radbrytningen efter, om biten bara finns på ett ställe."""
    lines, breaks = split_body(body)
    if not 0 < index < len(lines) - 1:
        return None
    parts = (breaks[index - 1], lines[index], breaks[index])
    return parts if _only_at(body, "".join(parts)) else None


def plan_replace(body: str, index: int, line: str | None) -> Edit | Write:
    """Byter (eller tar bort, line=None) raden index.

    Med radbrytningen på båda sidor träffar edit_note bara hela raden, så en ändring någon annan
    gör samtidigt på andra rader står kvar, och har just den raden ändrats händer ingenting.
    Första och sista raden (och en rad som står två gånger likadan) går inte att peka ut så: då
    skrivs texten med lappens version som villkor, som nekas om något har ändrats sedan den lästes.
    """
    whole = _whole_line(body, index)
    if whole:
        before, old, after = whole
        return Edit(before + old + after, before if line is None else before + line + after)
    if line is None:
        return Write(remove_lines(body, {index}))
    lines, breaks = split_body(body)
    lines[index] = line
    return Write(join_body(lines, breaks))


def plan_append(body: str, line: str) -> Action:
    """En ny rad efter den sista i listan.

    Står listan sist läggs den till sist av servern. Står det mer efter listan stoppas den in
    direkt efter sista raden att bocka av.
    """
    lines, breaks = split_body(body)
    found = _task_lines(lines)
    if not found:
        return Append(line)
    last = found[-1][0]
    if not any(rest.strip() for rest in lines[last + 1 :]):
        return Append(line)
    whole = _whole_line(body, last)
    if whole:
        before, old, after = whole
        return Edit(before + old + after, before + old + after + line + after)
    lines.insert(last + 1, line)
    breaks.insert(last, breaks[last])
    return Write(join_body(lines, breaks))
