"""Inloggningen och valet av listor."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.selector import (
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import PinnuImplementation, async_register_client, async_sign_out, client_for_token
from .checklist import parse_tasks
from .client import PinnuClient
from .const import (
    CONF_ALL,
    CONF_CLIENT_ID,
    CONF_HOUSEHOLD,
    CONF_NOTES,
    CONF_SCAN_SECONDS,
    DEFAULT_SCAN_SECONDS,
    DOMAIN,
    MAX_SCAN_SECONDS,
    MIN_SCAN_SECONDS,
)
from .protocol import PinnuError, token_claim
from .selection import title_of

_LOGGER = logging.getLogger(__name__)


async def _async_checklists(client: PinnuClient) -> dict[str, str]:
    """Lapparna med listor, id till rubrik."""
    ids = [entry.id for entry in await client.list_notes() if entry.has_tasks]
    notes = await client.read_notes(ids) if ids else []
    return {note.id: title_of(note) for note in notes if not note.missing and parse_tasks(note.body)}


def _schema(checklists: dict[str, str]) -> dict[Any, Any]:
    return {
        vol.Required(CONF_HOUSEHOLD, default=True): BooleanSelector(),
        vol.Optional(CONF_NOTES, default=[]): SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(value=note_id, label=title)
                    for note_id, title in sorted(checklists.items(), key=lambda item: item[1].casefold())
                ],
                multiple=True,
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Required(CONF_ALL, default=False): BooleanSelector(),
    }


class PinnuFlowHandler(config_entry_oauth2_flow.AbstractOAuth2FlowHandler, domain=DOMAIN):
    DOMAIN = DOMAIN
    VERSION = 1

    def __init__(self) -> None:
        super().__init__()
        self._data: dict[str, Any] = {}
        self._checklists: dict[str, str] | None = None

    @property
    def logger(self) -> logging.Logger:
        return _LOGGER

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> PinnuOptionsFlow:
        return PinnuOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self._async_authorize()

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self.async_show_form(step_id="reauth_confirm")
        return await self._async_authorize()

    async def _async_authorize(self) -> ConfigFlowResult:
        """Registrerar Home Assistant hos Pinnu och skickar användaren till godkännandet."""
        try:
            redirect_uri = config_entry_oauth2_flow.async_get_redirect_uri(self.hass)
        except RuntimeError:
            return self.async_abort(reason="no_url_available")
        try:
            client_id = await async_register_client(self.hass, redirect_uri)
        except PinnuError:
            return self.async_abort(reason="cannot_register")
        self.flow_impl = PinnuImplementation(self.hass, client_id)
        return await self.async_step_auth()

    async def async_oauth_create_entry(self, data: dict[str, Any]) -> ConfigFlowResult:
        data = {**data, CONF_CLIENT_ID: self.flow_impl.client_id}
        account = token_claim(data["token"]["access_token"], "sub")
        if account is None:
            return self.async_abort(reason="oauth_error")
        await self.async_set_unique_id(account)
        if self.source == SOURCE_REAUTH:
            self._abort_if_unique_id_mismatch(reason="wrong_account")
            entry = self._get_reauth_entry()
            await self._async_sign_out_previous(entry.data)
            return self.async_update_reload_and_abort(entry, data=data)
        self._abort_if_unique_id_configured()
        self._data = data
        return await self.async_step_lists()

    async def _async_sign_out_previous(self, old: Mapping[str, Any]) -> None:
        """Den förra inloggningen avslutas när den nya finns. Går det inte fortsätter allt ändå."""
        client_id, token = old.get(CONF_CLIENT_ID), old.get("token")
        if not client_id or not token:
            return
        if not await async_sign_out(self.hass, PinnuImplementation(self.hass, client_id), dict(token)):
            _LOGGER.warning(
                "Could not sign out the previous connection. Disconnect the older Home Assistant in Pinnu "
                "under Account, Connect AI"
            )

    async def async_step_lists(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(title="Pinnu", data=self._data, options=user_input)
        if self._checklists is None:
            try:
                self._checklists = await _async_checklists(
                    client_for_token(self.hass, self._data["token"]["access_token"])
                )
            except PinnuError:
                return self.async_abort(reason="cannot_connect")
        return self.async_show_form(step_id="lists", data_schema=vol.Schema(_schema(self._checklists)))


class PinnuOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            user_input[CONF_SCAN_SECONDS] = int(user_input[CONF_SCAN_SECONDS])
            return self.async_create_entry(data=user_input)
        coordinator = getattr(self.config_entry, "runtime_data", None)
        if coordinator is None:
            return self.async_abort(reason="not_loaded")
        try:
            checklists = await _async_checklists(coordinator.client)
        except PinnuError:
            return self.async_abort(reason="cannot_connect")
        # Valda listor som är tomma just nu ska inte väljas bort av att formuläret sparas.
        for note_id in self.config_entry.options.get(CONF_NOTES, []):
            note = (coordinator.data or {}).get(note_id)
            checklists.setdefault(note_id, title_of(note) if note else f"Checklist {note_id[:4]}")
        schema = {
            **_schema(checklists),
            vol.Required(CONF_SCAN_SECONDS, default=DEFAULT_SCAN_SECONDS): NumberSelector(
                NumberSelectorConfig(
                    min=MIN_SCAN_SECONDS, max=MAX_SCAN_SECONDS, mode=NumberSelectorMode.BOX, unit_of_measurement="s"
                )
            ),
        }
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(vol.Schema(schema), self.config_entry.options),
        )
