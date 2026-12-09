"""HTTP mot Pinnu: MCP-anrop, registrering och utloggning. Token och lapptext loggas aldrig."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from aiohttp import ClientError, ClientResponseError, ClientTimeout

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_entry_oauth2_flow
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .client import PinnuClient
from .const import (
    AUTHORIZE_URL,
    CLIENT_NAME,
    DOMAIN,
    LOGOUT_URL,
    MCP_URL,
    PUBLISHABLE_KEY,
    REGISTER_URL,
    TOKEN_URL,
)
from .protocol import AuthError, CannotConnect, registration, token_claim

TIMEOUT = ClientTimeout(total=30)
# Utloggningen får aldrig hålla upp en ny inloggning eller borttagningen längre än så här.
SIGN_OUT_SECONDS = 10


class PinnuImplementation(config_entry_oauth2_flow.LocalOAuth2ImplementationWithPkce):
    """OAuth med PKCE och en publik klient som integrationen själv har registrerat."""

    def __init__(self, hass: HomeAssistant, client_id: str) -> None:
        super().__init__(hass, DOMAIN, client_id, AUTHORIZE_URL, TOKEN_URL)

    @property
    def name(self) -> str:
        return "Pinnu"


async def async_register_client(hass: HomeAssistant, redirect_uri: str) -> str:
    try:
        async with async_get_clientsession(hass).post(
            REGISTER_URL, json=registration(redirect_uri, CLIENT_NAME), timeout=TIMEOUT, allow_redirects=False
        ) as response:
            data = await response.json(content_type=None) if response.status in (200, 201) else None
    except (ClientError, TimeoutError, ValueError) as err:
        raise CannotConnect("registration failed") from err
    if not isinstance(data, dict) or not isinstance(data.get("client_id"), str):
        raise CannotConnect("registration refused")
    return data["client_id"]


async def _async_post(
    hass: HomeAssistant, access_token: str, headers: dict[str, str], body: dict[str, Any]
) -> tuple[int, str, str]:
    try:
        # Inga omdirigeringar: token får aldrig följa med någon annanstans.
        async with async_get_clientsession(hass).post(
            MCP_URL,
            json=body,
            headers={**headers, "Authorization": f"Bearer {access_token}"},
            timeout=TIMEOUT,
            allow_redirects=False,
        ) as response:
            return response.status, response.headers.get("Content-Type", ""), await response.text(encoding="utf-8")
    except (ClientError, TimeoutError, ValueError) as err:
        raise CannotConnect("request failed") from err


def client_for_session(hass: HomeAssistant, session: config_entry_oauth2_flow.OAuth2Session) -> PinnuClient:
    """Klienten för en uppsatt integration. Token förnyas och sparas i konfigurationsposten."""

    async def post(headers: dict[str, str], body: dict[str, Any]) -> tuple[int, str, str]:
        try:
            await session.async_ensure_token_valid()
        except ConfigEntryAuthFailed as err:
            raise AuthError("sign in again") from err
        except ClientResponseError as err:
            if err.status in (400, 401, 403):
                raise AuthError("sign in again") from err
            raise CannotConnect("token refresh failed") from err
        except (ClientError, TimeoutError) as err:
            raise CannotConnect("token refresh failed") from err
        return await _async_post(hass, session.token["access_token"], headers, body)

    return PinnuClient(post)


def client_for_token(hass: HomeAssistant, access_token: str) -> PinnuClient:
    """Klienten under inloggningen, innan konfigurationsposten finns."""

    async def post(headers: dict[str, str], body: dict[str, Any]) -> tuple[int, str, str]:
        return await _async_post(hass, access_token, headers, body)

    return PinnuClient(post)


async def async_sign_out(hass: HomeAssistant, implementation: PinnuImplementation, token: dict[str, Any]) -> bool:
    """Försöker avsluta en inloggning hos Pinnu. Sant om det gick. Kastar aldrig.

    OBS: Supabase Auth 2.199.0, som Pinnu har 2026-12-08, nekar utloggning med en kopplad apps
    token (403). Då svarar den här falskt, och kopplingen måste tas bort i Pinnu.
    """
    try:
        async with asyncio.timeout(SIGN_OUT_SECONDS):
            if token.get("expires_at", 0) < time.time() + 60:
                token = await implementation.async_refresh_token(token)
            access = token["access_token"]
            # scope=local gäller bara den här sessionen. Utan session_id loggar servern ut överallt.
            if not token_claim(access, "session_id"):
                return False
            async with async_get_clientsession(hass).post(
                LOGOUT_URL,
                headers={"apikey": PUBLISHABLE_KEY, "Authorization": f"Bearer {access}"},
                timeout=TIMEOUT,
                allow_redirects=False,
            ) as response:
                return response.status < 300
    except Exception:  # noqa: BLE001 - vad felet än är får det inte stoppa något, och det loggas inte
        return False
