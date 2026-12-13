"""Hoe een gastauto laadt."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator
from .entity import LaadplannerEntity
from .gast import GastLaden


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LaadplannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([GastLadenSelect(entry.runtime_data)])


class GastLadenSelect(LaadplannerEntity, SelectEntity):
    """Vol vermogen (buiten de piekuren) of alleen zon voor een gastauto."""

    _domein = "select"

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:account-car"
    _attr_options = [laden.value for laden in GastLaden]

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "gast_laden")

    @property
    def current_option(self) -> str:
        return self.coordinator.gast_laden.value

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_zet_gast_laden(GastLaden(option))
