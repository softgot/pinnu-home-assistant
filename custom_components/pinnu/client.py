"""Verktygen som integrationen använder. Själva HTTP-anropet kommer utifrån (api.py, proven)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from .protocol import (
    AuthError,
    CannotConnect,
    Entry,
    Note,
    ProtocolError,
    parse_list,
    parse_notes,
    parse_response,
    request,
    tool_text,
)

# (rubriker, kropp) -> (status, innehållstyp, text)
Post = Callable[[dict[str, str], dict[str, Any]], Awaitable[tuple[int, str, str]]]

LIST_PAGE = 200
READ_BATCH = 50
# Skydd mot en server som aldrig säger att listan är slut: 5000 lappar.
MAX_PAGES = 25


class PinnuClient:
    def __init__(self, post: Post) -> None:
        self._post = post
        self._next_id = 0

    async def _call(self, tool: str, arguments: dict[str, Any]) -> str:
        self._next_id += 1
        status, content_type, text = await self._post(*request(self._next_id, tool, arguments))
        if status == 401:
            raise AuthError("401")
        if status != 200:
            raise CannotConnect(f"HTTP {status}")
        return tool_text(parse_response(content_type, text))

    async def list_notes(self) -> list[Entry]:
        """Alla lappar utom arkiverade och slängda. Låsta syns aldrig för en kopplad app."""
        entries: list[Entry] = []
        for page in range(MAX_PAGES):
            found, total = parse_list(await self._call("list_notes", {"limit": LIST_PAGE, "offset": page * LIST_PAGE}))
            entries += found
            if not found or (page + 1) * LIST_PAGE >= total:
                break
        return entries

    async def read_notes(self, ids: list[str]) -> list[Note]:
        notes: list[Note] = []
        for start in range(0, len(ids), READ_BATCH):
            wanted = ids[start : start + READ_BATCH]
            found = parse_notes(await self._call("read_notes", {"ids": wanted}))
            if [note.id for note in found] != wanted:
                raise ProtocolError("other notes than asked for")
            notes += found
        return notes

    async def edit_note(self, note_id: str, old_text: str, new_text: str) -> None:
        await self._call("edit_note", {"id": note_id, "edits": [{"old_text": old_text, "new_text": new_text}]})

    async def append_to_note(self, note_id: str, text: str) -> None:
        await self._call("append_to_note", {"id": note_id, "text": text})

    async def write_body(self, note_id: str, body: str, expected_version: int) -> None:
        """Bara texten, och bara om versionen är den som lästes. Rubriken rörs inte."""
        await self._call("write_note", {"id": note_id, "body": body, "expected_version": expected_version})
