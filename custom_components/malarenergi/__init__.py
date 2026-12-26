"""Mälarenergi: BankID-inloggning och fjärrvärmedata i Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import MalarenergiClient, Tokens
from .const import CONF_TOKENS
from .coordinator import MalarenergiCoordinator

_LOGGER = logging.getLogger(__name__)
PLATFORMS: list[str] = ["sensor", "button"]
CONFIG_SCHEMA = cv.config_entry_only_config_schema("malarenergi")
type MalarenergiConfigEntry = ConfigEntry[MalarenergiCoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: MalarenergiConfigEntry) -> bool:
    tokens = entry.data[CONF_TOKENS]

    @callback
    def _save(new_tokens: Tokens) -> None:
        hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_TOKENS: new_tokens.as_dict()})

    client = MalarenergiClient(
        async_get_clientsession(hass),
        Tokens(tokens["access_token"], tokens["refresh_token"], tokens["expires_at"]),
        _save,
    )
    coordinator = MalarenergiCoordinator(hass, entry, client)
    entry.runtime_data = coordinator
    try:
        await coordinator.async_config_entry_first_refresh()
    except ConfigEntryAuthFailed:
        # En utgången inloggning ska lämna knappen och inloggningsstatusen tillgängliga, inte en
        # halvuppsatt plattform. Entiteterna skapas ändå så att användaren kan logga in igen.
        _LOGGER.warning("Mälarenergi-inloggningen är utgången vid start; väntar på ny BankID-inloggning")
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MalarenergiConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _options_updated(hass: HomeAssistant, entry: MalarenergiConfigEntry) -> None:
    coordinator = entry.runtime_data
    if coordinator is not None and coordinator.entry_options == dict(entry.options):
        # Tokenrotation sparar ny data i entry.data och triggar samma listener. Det ska inte
        # ladda om integrationen och avbryta en pågående BankID-inloggning.
        return
    await hass.config_entries.async_reload(entry.entry_id)


async def async_start_reauth(hass: HomeAssistant, entry: ConfigEntry) -> dict[str, Any]:
    """Starta eller öppna HA:s reauth-flöde och ta det till BankID-steget.

    Anropas av knappen. HA visar flödet i appen och i inställningarna, med länkar till
    BankID-sidan och till BankID-appen.
    """
    context = {"source": SOURCE_REAUTH, "entry_id": entry.entry_id}
    flows = hass.config_entries.flow.async_progress_by_handler(
        entry.domain, match_context={"source": SOURCE_REAUTH, "entry_id": entry.entry_id}
    )
    if not flows:
        result = await hass.config_entries.flow.async_init(entry.domain, context=context, data=dict(entry.data))
    else:
        result = flows[0]
    flow_id = result.get("flow_id")
    if flow_id and result.get("step_id") in ("reauth", "reauth_confirm", "bankid_failed"):
        result = await hass.config_entries.flow.async_configure(flow_id, {})
    return dict(result)
