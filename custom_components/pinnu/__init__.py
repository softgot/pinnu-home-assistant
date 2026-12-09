"""Pinnu: lapparnas listor som att göra-listor i Home Assistant."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers import entity_registry as er

from .api import PinnuImplementation, async_sign_out, client_for_session
from .const import CONF_CLIENT_ID
from .coordinator import PinnuCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.TODO]


def entity_unique_id(entry: ConfigEntry, note_id: str) -> str:
    return f"{entry.unique_id}_{note_id}"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    implementation = PinnuImplementation(hass, entry.data[CONF_CLIENT_ID])
    session = config_entry_oauth2_flow.OAuth2Session(hass, entry, implementation)

    registry = er.async_get(hass)
    prefix = entity_unique_id(entry, "")
    known = {
        item.unique_id.removeprefix(prefix): item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id.startswith(prefix)
    }

    coordinator = PinnuCoordinator(hass, entry, client_for_session(hass, session), set(known))
    await coordinator.async_config_entry_first_refresh()

    # Listor som har valts bort i inställningarna tas bort, i stället för att stå kvar tomma.
    for note_id in coordinator.dropped & known.keys():
        registry.async_remove(known[note_id])

    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    implementation = PinnuImplementation(hass, entry.data[CONF_CLIENT_ID])
    if not await async_sign_out(hass, implementation, dict(entry.data.get("token", {}))):
        _LOGGER.warning("Could not sign out. Disconnect Home Assistant in Pinnu under Account, Connect AI")
