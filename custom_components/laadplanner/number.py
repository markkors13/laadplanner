"""Doel-laadstanden, het boostdoel en het voorverwarmvenster."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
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
            DoelLaadstand(coordinator, DoelBron.WERKDAGEN),
            DoelLaadstand(coordinator, DoelBron.WEEKEND),
            Voorverwarmen(coordinator),
            BoostLaadstand(coordinator),
        ]
    )


class DoelLaadstand(LaadplannerEntity, NumberEntity):
    """Doel-laadstand in % voor werkdagen of weekend."""

    _domein = "number"

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:battery-charging-high"
    _attr_native_min_value = 10
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: LaadplannerCoordinator, bron: DoelBron) -> None:
        super().__init__(coordinator, f"doel_{bron}_laadstand")
        self._bron = bron

    @property
    def native_value(self) -> float:
        return self.coordinator.doelen[self._bron].laadstand

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_zet_doel(self._bron, laadstand=round(value))


class Voorverwarmen(LaadplannerEntity, NumberEntity):
    """Venster vóór vertrek waarin de laadpaal stroom levert. 0 = uit."""

    _domein = "number"

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:car-defrost-front"
    _attr_native_min_value = 0
    _attr_native_max_value = 120
    _attr_native_step = 5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "voorverwarmen")

    @property
    def native_value(self) -> float:
        return self.coordinator.voorverwarmen_min

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_zet_voorverwarmen(round(value))


class BoostLaadstand(LaadplannerEntity, NumberEntity):
    """Laadstand in % waarop de boost stopt."""

    _domein = "number"

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:rocket-launch"
    _attr_native_min_value = 10
    _attr_native_max_value = 100
    _attr_native_step = 5
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "boost_laadstand")

    @property
    def native_value(self) -> float:
        return self.coordinator.boost_laadstand

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_zet_boost_laadstand(round(value))
