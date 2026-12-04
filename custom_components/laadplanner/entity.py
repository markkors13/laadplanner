"""Basisklasse: alle entiteiten horen bij één apparaat "Laadplanner"."""

from __future__ import annotations

from typing import ClassVar

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import LaadplannerCoordinator


class LaadplannerEntity(CoordinatorEntity[LaadplannerCoordinator]):
    """Gemeenschappelijke basis.

    De entity-id ligt vast op `<domein>.laadplanner_<sleutel>`, los van de
    taal van Home Assistant, zodat dashboards en automations stabiel blijven.
    De getoonde naam komt wel uit de vertalingen.
    """

    _attr_has_entity_name = True
    _domein: ClassVar[str]

    def __init__(self, coordinator: LaadplannerCoordinator, sleutel: str) -> None:
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self.entity_id = f"{self._domein}.{DOMAIN}_{sleutel}"
        self._attr_translation_key = sleutel
        self._attr_unique_id = f"{entry_id}_{sleutel}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Laadplanner",
            manufacturer="Laadplanner",
            entry_type=DeviceEntryType.SERVICE,
        )
