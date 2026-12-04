"""Laadplanner: plant het laden van de auto op zon en doelen."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Zet de integratie op vanuit een config entry."""
    coordinator = LaadplannerCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_start_listeners()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Ruim de integratie op."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
