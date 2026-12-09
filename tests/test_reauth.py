"""Ny inloggning: den förra avslutas, och ett misslyckande stoppar ingenting.

Home Assistant går inte att installera här, så config_flow.py och api.py körs mot enkla
ersättningar för det de importerar. Det provar vår logik, inte Home Assistants.
"""

import asyncio
import base64
import importlib
import json
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

from support import PACKAGE_DIR


def _module(name, **attributes):
    module = types.ModuleType(name)
    module.__dict__.update(attributes)
    module.__path__ = []
    module.__getattr__ = lambda key: MagicMock(name=f"{name}.{key}")
    return module


class _Flow:
    def __init_subclass__(cls, **kwargs):
        pass

    def __init__(self):
        self.hass = object()
        self.source = "reauth"
        self.entry = None
        self.same_account = True
        self.updated = None

    async def async_set_unique_id(self, value):
        pass

    def _abort_if_unique_id_mismatch(self, reason):
        if not self.same_account:
            raise RuntimeError(reason)

    def _get_reauth_entry(self):
        return self.entry

    def async_update_reload_and_abort(self, entry, data):
        self.updated = data
        return "reauth_successful"


class _Implementation:
    refreshed: list = []

    def __init__(self, hass, domain, client_id, authorize_url, token_url):
        self.client_id = client_id

    async def async_refresh_token(self, token):
        self.refreshed.append((self.client_id, token["access_token"]))
        return {**token, "access_token": _token("refreshed"), "expires_at": 9e12}


class _Server:
    """Det enda utloggningen anropar."""

    def __init__(self):
        self.posted = []
        self.status = 204
        self.error = None

    def post(self, url, *, headers, **kwargs):
        server = self

        class Request:
            async def __aenter__(self):
                if server.error:
                    raise server.error
                server.posted.append((url, headers["Authorization"]))
                return types.SimpleNamespace(status=server.status)

            async def __aexit__(self, *args):
                return False

        return Request()


def _token(session):
    payload = base64.urlsafe_b64encode(json.dumps({"sub": "me", "session_id": session}).encode()).decode()
    return f"x.{payload.rstrip('=')}.y"


SERVER = _Server()
_flow_helpers = _module(
    "homeassistant.helpers.config_entry_oauth2_flow",
    AbstractOAuth2FlowHandler=_Flow,
    LocalOAuth2ImplementationWithPkce=_Implementation,
)
_STUBS = {
    "aiohttp": _module("aiohttp", ClientError=type("ClientError", (Exception,), {}),
                       ClientResponseError=type("ClientResponseError", (Exception,), {}), ClientTimeout=MagicMock()),
    "voluptuous": _module("voluptuous"),
    "homeassistant": _module("homeassistant"),
    "homeassistant.config_entries": _module("homeassistant.config_entries", SOURCE_REAUTH="reauth", OptionsFlowWithReload=_Flow),
    "homeassistant.core": _module("homeassistant.core", callback=lambda f: f),
    "homeassistant.exceptions": _module("homeassistant.exceptions", ConfigEntryAuthFailed=type("Auth", (Exception,), {})),
    "homeassistant.helpers": _module("homeassistant.helpers", config_entry_oauth2_flow=_flow_helpers),
    "homeassistant.helpers.config_entry_oauth2_flow": _flow_helpers,
    "homeassistant.helpers.aiohttp_client": _module("homeassistant.helpers.aiohttp_client",
                                                    async_get_clientsession=lambda hass: SERVER),
    "homeassistant.helpers.selector": _module("homeassistant.helpers.selector"),
    "pinnu_flow": _module("pinnu_flow"),
}
_STUBS["pinnu_flow"].__path__ = [str(PACKAGE_DIR)]

# Ersättningarna gäller bara medan modulerna laddas, så att andra prov inte ser dem.
with patch.dict(sys.modules, _STUBS):
    config_flow = importlib.import_module("pinnu_flow.config_flow")
    api = importlib.import_module("pinnu_flow.api")


class Reauth(unittest.TestCase):
    def setUp(self):
        SERVER.__init__()
        _Implementation.refreshed = []
        self.old = {"client_id": "old-client", "token": {"access_token": _token("old"), "expires_at": 9e12}}
        self.new = {"auth_implementation": "pinnu", "token": {"access_token": _token("new"), "expires_at": 9e12}}
        self.flow = config_flow.PinnuFlowHandler()
        self.flow.entry = types.SimpleNamespace(data=self.old)
        self.flow.flow_impl = types.SimpleNamespace(client_id="new-client")

    def sign_in_again(self):
        return asyncio.run(self.flow.async_oauth_create_entry(dict(self.new)))

    def test_the_old_session_is_signed_out_and_the_new_one_saved(self):
        self.assertEqual(self.sign_in_again(), "reauth_successful")
        self.assertEqual(SERVER.posted, [(api.LOGOUT_URL, f"Bearer {_token('old')}")])
        self.assertIn("scope=local", api.LOGOUT_URL)
        self.assertEqual(self.flow.updated, {**self.new, "client_id": "new-client"})

    def test_an_expired_old_token_is_refreshed_with_the_old_client(self):
        self.old["token"]["expires_at"] = 0
        self.sign_in_again()
        self.assertEqual(_Implementation.refreshed, [("old-client", _token("old"))])
        self.assertEqual(SERVER.posted, [(api.LOGOUT_URL, f"Bearer {_token('refreshed')}")])

    def test_a_refused_sign_out_does_not_block(self):
        SERVER.status = 403
        with self.assertLogs(config_flow._LOGGER, "WARNING") as log:
            self.assertEqual(self.sign_in_again(), "reauth_successful")
        self.assertNotIn(_token("old"), "".join(log.output))
        self.assertEqual(self.flow.updated["client_id"], "new-client")

    def test_a_failing_sign_out_does_not_block(self):
        for error in (TimeoutError(), RuntimeError("anything")):
            SERVER.error = error
            with self.assertLogs(config_flow._LOGGER, "WARNING"):
                self.assertEqual(self.sign_in_again(), "reauth_successful")

    def test_another_account_signs_nothing_out(self):
        self.flow.same_account = False
        with self.assertRaises(RuntimeError):
            self.sign_in_again()
        self.assertEqual((SERVER.posted, self.flow.updated), ([], None))


if __name__ == "__main__":
    unittest.main()
