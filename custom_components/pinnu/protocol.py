"""Svaren från Pinnus MCP-server: JSON-RPC över HTTP och textformatet i format.ts.

Ren logik utan Home Assistant, provad i tests/test_protocol.py, och mot serverns riktiga format.ts i
tests/test_contract.py.

Felen här har aldrig med något ur en lapp i sina meddelanden, så att de kan loggas.
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from typing import Any

PROTOCOL_VERSION = "2026-07-28"
CLIENT_INFO = {"name": "home-assistant-pinnu", "version": "0.1.0"}


class PinnuError(Exception):
    """Något gick fel mot Pinnu."""


class AuthError(PinnuError):
    """Inloggningen gäller inte längre: logga in igen."""


class CannotConnect(PinnuError):
    """Servern gick inte att nå eller svarade med fel."""


class ProtocolError(PinnuError):
    """Svaret såg inte ut som väntat."""


class Conflict(PinnuError):
    """Lappen hade ändrats: ingenting skrevs."""


class ReadOnly(PinnuError):
    """Lappen får bara läsas."""


class NoteGone(PinnuError):
    """Lappen finns inte längre, eller går inte att nå (t.ex. låst)."""


@dataclass(frozen=True)
class Entry:
    """En rad ur list_notes.

    Rubriken står oskyddad på raden, så flaggorna är bara en gissning om vad som är värt att läsa.
    Det som gäller kommer från read_notes.
    """

    id: str
    has_tasks: bool
    household: bool


@dataclass(frozen=True)
class Note:
    id: str
    title: str = ""
    body: str = ""
    version: int = 0
    read_only: bool = False
    household: bool = False
    archived: bool = False
    trashed: bool = False
    missing: bool = False
    # Falskt när texten innehåller "</note": servern skriver om den, så texten kan inte skrivas
    # tillbaka hel.
    exact: bool = True
    # Varifrån lappen kom (from="email" eller "web") och vem som senast skrev i den.
    origin: str = ""
    edited_by: str = ""

    @property
    def from_outside(self) -> bool:
        """Kom lappen med e-post eller från en webbsida? Då har en främling skrivit texten."""
        return self.origin in ("email", "web") or self.edited_by in ("email", "web")


def request(request_id: int, tool: str, arguments: dict[str, Any]) -> tuple[dict[str, str], dict[str, Any]]:
    """Ett verktygsanrop med det protokoll som inte behöver någon session."""
    headers = {
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL_VERSION,
        "Mcp-Method": "tools/call",
        "Mcp-Name": tool,
    }
    body = {
        "jsonrpc": "2.0",
        "id": request_id,
        "method": "tools/call",
        "params": {
            "name": tool,
            "arguments": arguments,
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": PROTOCOL_VERSION,
                "io.modelcontextprotocol/clientInfo": CLIENT_INFO,
                "io.modelcontextprotocol/clientCapabilities": {},
            },
        },
    }
    return headers, body


def parse_response(content_type: str, text: str) -> dict[str, Any]:
    """JSON-RPC-svaret, som ren JSON eller som händelser (text/event-stream)."""
    try:
        if "text/event-stream" not in content_type:
            return _rpc(json.loads(text))
        data: list[str] = []
        # Bara riktiga radbrytningar: str.splitlines delar också vid tecken som får stå i JSON.
        for line in [*re.split(r"\r\n|\r|\n", text), ""]:
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif not line and data:
                message = json.loads("\n".join(data))
                data = []
                if isinstance(message, dict) and ("result" in message or "error" in message):
                    return message
    except ValueError:
        pass
    raise ProtocolError("unreadable answer")


def _rpc(message: Any) -> dict[str, Any]:
    if isinstance(message, dict) and ("result" in message or "error" in message):
        return message
    raise ProtocolError("not a JSON-RPC answer")


def tool_text(message: dict[str, Any]) -> str:
    """Verktygets text. Fel blir undantag, utan serverns text i meddelandet."""
    if "error" in message:
        raise ProtocolError(f"JSON-RPC error {message['error'].get('code')}")
    result = message.get("result") or {}
    text = "".join(part.get("text", "") for part in result.get("content") or [] if part.get("type") == "text")
    if result.get("isError"):
        raise _tool_error(text)
    return text


# Början av explainError i format.ts.
_ERRORS: tuple[tuple[str, type[PinnuError]], ...] = (
    ("old_text was not found", Conflict),
    ("old_text appears", Conflict),
    ("The note has changed since you read it", Conflict),
    ("The user can only read this shared note", ReadOnly),
    ("Note not found", NoteGone),
)


def _tool_error(text: str) -> PinnuError:
    for start, error in _ERRORS:
        if text.startswith(start):
            return error(error.__name__)
    return PinnuError("the server refused the call")


_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
# Förhandsvisningen under varje rad börjar med två mellanslag och kan inte se ut som en rad.
_ENTRY = re.compile(rf"- ({_UUID}) · (.*)")


def parse_list(text: str) -> tuple[list[Entry], int]:
    """Svaret från list_notes: raderna och hur många lappar det finns i urvalet."""
    if text in ("No notes found.", "No more notes."):
        return [], 0
    lines = text.split("\n")
    header = re.match(r"(\d+) of (\d+) notes", lines[0])
    if not header:
        raise ProtocolError("unreadable list")
    entries = []
    for line in lines[1:]:
        match = _ENTRY.match(line)
        if match:
            rest = match[2]
            entries.append(Entry(match[1], "· tasks " in rest, "· on the household board" in rest))
    return entries, int(header[2])


# Attributen kan innehålla ">" men aldrig '"' (attr i format.ts).
_OPEN = re.compile(r'<note((?: [a-z_]+="[^"]*")*)>')
_ATTRIBUTE = re.compile(r' ([a-z_]+)="([^"]*)"')
_ESCAPED_END = re.compile(r"<\\/(note|attachments)", re.IGNORECASE)


def _unescape(value: str) -> str:
    return value.replace("&lt;", "<").replace("&quot;", '"').replace("&amp;", "&")


def parse_notes(text: str) -> list[Note]:
    """Svaret från read_notes.

    Läses i ordning från början, så att något i en lapps text som ser ut som en tagg är kvar i
    texten. Servern ser till att texten inte kan innehålla "</note".
    """
    notes: list[Note] = []
    at = 0
    while at < len(text):
        opened = _OPEN.match(text, at)
        if not opened:
            raise ProtocolError("unreadable note")
        attributes = {name: _unescape(value) for name, value in _ATTRIBUTE.findall(opened[1])}
        at = opened.end()
        if attributes.get("missing") == "true":
            if not text.startswith("</note>", at):
                raise ProtocolError("unreadable note")
            at += len("</note>")
            notes.append(Note(attributes.get("id", ""), missing=True))
        else:
            end = text.find("\n</note>", at + 1)
            if not text.startswith("\n", at) or end < 0:
                raise ProtocolError("unreadable note")
            raw = text[at + 1 : end]
            at = end + len("\n</note>")
            body, escaped = _ESCAPED_END.subn(r"</\1", raw)
            version = attributes.get("version", "")
            if "id" not in attributes or not version.isdigit():
                raise ProtocolError("unreadable note")
            notes.append(
                Note(
                    id=attributes["id"],
                    title=attributes.get("title", ""),
                    body=body,
                    version=int(version),
                    read_only=attributes.get("access") == "read_only",
                    household=attributes.get("household_board") == "true",
                    archived=attributes.get("archived") == "true",
                    trashed="trashed" in attributes,
                    exact=not escaped,
                    origin=attributes.get("from", ""),
                    edited_by=attributes.get("edited_by", ""),
                )
            )
            if text.startswith("\n<attachments note=", at):
                end = text.find("\n</attachments>", at + 1)
                if end < 0:
                    raise ProtocolError("unreadable attachments")
                at = end + len("\n</attachments>")
        if at < len(text):
            if not text.startswith("\n\n", at):
                raise ProtocolError("unreadable note")
            at += 2
    return notes


def token_claim(access_token: str, name: str) -> str | None:
    """Ett fält ur token, utan kontroll av signaturen: servern kontrollerar den.

    Används bara för att känna igen samma konto (sub) och sessionen (session_id).
    """
    try:
        payload = access_token.split(".")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        value = data.get(name)
    except (IndexError, ValueError, AttributeError):
        return None
    return value if isinstance(value, str) and value else None


def registration(redirect_uri: str, client_name: str) -> dict[str, Any]:
    """Dynamisk registrering (RFC 7591) av en publik klient: ingen hemlighet, PKCE skyddar koden."""
    return {
        "client_name": client_name,
        "redirect_uris": [redirect_uri],
        "grant_types": ["authorization_code", "refresh_token"],
        "token_endpoint_auth_method": "none",
    }
