"""Sensor: de gekozen laadstrategie met reden."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator
from .entity import LaadplannerEntity
from .planner import Strategie


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LaadplannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([StrategieSensor(entry.runtime_data)])


class StrategieSensor(LaadplannerEntity, SensorEntity):
    """Huidige strategie; reden en sinds als attributen."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = [strategie.value for strategie in Strategie]
    _attr_icon = "mdi:strategy"

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "strategie")

    @property
    def native_value(self) -> str | None:
        if self.coordinator.data is None:
            return None
        return self.coordinator.data.beslissing.strategie.value

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        data = self.coordinator.data
        if data is None:
            return None
        return {
            "reden": data.beslissing.reden,
            "sinds": data.beslissing.sinds.isoformat(),
            "regeling_actief": data.regeling_actief,
            "laadpaal_status": data.laadpaal_status,
            "auto_aangesloten": data.auto_aangesloten,
        }
