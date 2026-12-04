"""Vertrektijden voor werkdagen en weekend."""

from __future__ import annotations

from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator
from .doelen import DoelBron
from .entity import LaadplannerEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LaadplannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        [
            VertrekTijd(coordinator, DoelBron.WERKDAGEN),
            VertrekTijd(coordinator, DoelBron.WEEKEND),
        ]
    )


class VertrekTijd(LaadplannerEntity, TimeEntity):
    """Lokale vertrektijd; per datum omgerekend (zomertijd-veilig)."""

    _domein = "time"

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:clock-outline"

    def __init__(self, coordinator: LaadplannerCoordinator, bron: DoelBron) -> None:
        super().__init__(coordinator, f"doel_{bron}_vertrek")
        self._bron = bron

    @property
    def native_value(self) -> time:
        return self.coordinator.doelen[self._bron].tijd

    async def async_set_value(self, value: time) -> None:
        await self.coordinator.async_zet_doel(self._bron, tijd=value)
