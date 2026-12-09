"""Adresser och namn. Inga hemligheter: allt här finns också i Pinnus webbapp."""

DOMAIN = "pinnu"

# MCP-servern på Pinnus egen domän (docs/mcp.md). Token skickas bara hit och till Auth nedan.
MCP_URL = "https://pinnu.app/mcp"
# Supabase Auth, som är Pinnus OAuth 2.1-server. Samma adresser som i site/worker.mjs.
AUTH_URL = "https://oqjtaomuhbgzqmxkyfpn.supabase.co/auth/v1"
AUTHORIZE_URL = f"{AUTH_URL}/oauth/authorize"
TOKEN_URL = f"{AUTH_URL}/oauth/token"
REGISTER_URL = f"{AUTH_URL}/oauth/clients/register"
LOGOUT_URL = f"{AUTH_URL}/logout?scope=local"
# Den publicerbara nyckeln. Den är inte hemlig, och används bara för att logga ut vid borttagning.
PUBLISHABLE_KEY = "sb_publishable_-ykfmtb2aatOENvYURJNTw_OVcunZjr"

# Namnet på godkännandesidan, på lappar som ändrats och under Konto, Koppla AI. Det får inte börja
# med "Pinnu": då visar godkännandesidan en varning för bedragare (src/lib/oauth-clients.ts).
CLIENT_NAME = "Home Assistant"

CONF_CLIENT_ID = "client_id"
CONF_HOUSEHOLD = "household"
CONF_NOTES = "notes"
CONF_ALL = "all_checklists"
CONF_SCAN_SECONDS = "scan_seconds"

DEFAULT_SCAN_SECONDS = 60
MIN_SCAN_SECONDS = 30
MAX_SCAN_SECONDS = 900
# Hur ofta nya listor letas upp. De som redan visas läses vid varje hämtning.
DISCOVERY_SECONDS = 300
