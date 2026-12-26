"""Knapp för att starta en ny BankID-inloggning direkt från Home Assistant."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity

from . import async_start_reauth
from .sensor import PREFIX, _device


class MalarenergiReauthButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Logga in igen"
    _attr_icon = "mdi:login"
    _attr_entity_category = None

    def __init__(self, entry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_logga_in_igen"
        self._attr_device_info = _device(entry)
        self.entity_id = f"button.{PREFIX}logga_in_igen"

    @property
    def available(self) -> bool:
        # Knappen är hela poängen när inloggningen har gått ut.
        return True

    async def async_press(self) -> None:
        await async_start_reauth(self.hass, self._entry)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([MalarenergiReauthButton(entry)])
