"""Basisklasse: alle entiteiten horen bij één apparaat "Laadplanner"."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LaadplannerCoordinator


class LaadplannerEntity(CoordinatorEntity[LaadplannerCoordinator]):
    """Gemeenschappelijke basis."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: LaadplannerCoordinator, sleutel: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_translation_key = sleutel
        self._attr_unique_id = f"{entry_id}_{sleutel}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Laadplanner",
            manufacturer="Laadplanner",
            entry_type=DeviceEntryType.SERVICE,
        )
