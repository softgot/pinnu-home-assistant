"""Hämtar listorna med jämna mellanrum."""

from __future__ import annotations

import logging
import time
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .client import PinnuClient
from .const import CONF_SCAN_SECONDS, DEFAULT_SCAN_SECONDS, DISCOVERY_SECONDS, DOMAIN
from .protocol import AuthError, Note, PinnuError
from .selection import Choice, choose

_LOGGER = logging.getLogger(__name__)


class PinnuCoordinator(DataUpdateCoordinator[dict[str, Note]]):
    """data är lapparna som visas, efter id."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: PinnuClient, known: set[str]) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=int(entry.options.get(CONF_SCAN_SECONDS, DEFAULT_SCAN_SECONDS))),
            always_update=False,
        )
        self.client = client
        self.choice = Choice.from_options(entry.options)
        self.known = known
        self.dropped: set[str] = set()
        self._candidates: set[str] = set()
        self._discovered_at: float | None = None

    async def _async_update_data(self) -> dict[str, Note]:
        try:
            if self.choice.discovers and (
                self._discovered_at is None or time.monotonic() - self._discovered_at >= DISCOVERY_SECONDS
            ):
                self._candidates = self.choice.candidates(await self.client.list_notes())
                self._discovered_at = time.monotonic()
            ids = sorted(self.choice.selected | self._candidates | self.known)
            notes = await self.client.read_notes(ids) if ids else []
        except AuthError as err:
            raise ConfigEntryAuthFailed("Sign in to Pinnu again") from err
        except PinnuError as err:
            # Meddelandet har inget ur svaret (protocol.py).
            raise UpdateFailed(str(err)) from err
        shown, dropped = choose(notes, self.choice, self.known)
        self.dropped |= dropped
        self.known = (self.known | shown.keys()) - dropped
        return shown
