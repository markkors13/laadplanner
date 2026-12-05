"""Schakelaars: hoofdschakelaar, Nu maximaal laden, boost en de doelen aan/uit."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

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
            RegelingActiefSwitch(coordinator),
            NuMaximaalSwitch(coordinator),
            BoostSwitch(coordinator),
            DoelActiefSwitch(coordinator, DoelBron.WERKDAGEN),
            DoelActiefSwitch(coordinator, DoelBron.WEEKEND),
        ]
    )


class RegelingActiefSwitch(LaadplannerEntity, RestoreEntity, SwitchEntity):
    """Hoofdschakelaar. Uit = de Peblar wordt niet aangestuurd. Standaard uit."""

    _domein = "switch"

    _attr_icon = "mdi:ev-station"

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "laadregeling_actief")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        laatste = await self.async_get_last_state()
        if laatste is not None and laatste.state == STATE_ON:
            await self.coordinator.async_zet_regeling(True)

    @property
    def is_on(self) -> bool:
        return self.coordinator.regeling_actief

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_regeling(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_regeling(False)


class NuMaximaalSwitch(LaadplannerEntity, RestoreEntity, SwitchEntity):
    """Override: laden op vol vermogen tot de auto wordt losgekoppeld."""

    _domein = "switch"

    _attr_icon = "mdi:lightning-bolt"

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "nu_maximaal")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        laatste = await self.async_get_last_state()
        if laatste is not None and laatste.state == STATE_ON:
            await self.coordinator.async_zet_nu_maximaal(True)

    @property
    def is_on(self) -> bool:
        return self.coordinator.nu_maximaal

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_nu_maximaal(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_nu_maximaal(False)


class BoostSwitch(LaadplannerEntity, RestoreEntity, SwitchEntity):
    """Vol vermogen tot het boostdoel; gaat daarna (of bij loskoppelen) uit."""

    _domein = "switch"

    _attr_icon = "mdi:rocket-launch"

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "boost")

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        laatste = await self.async_get_last_state()
        if laatste is not None and laatste.state == STATE_ON:
            await self.coordinator.async_zet_boost(True)

    @property
    def is_on(self) -> bool:
        return self.coordinator.boost

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_boost(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_boost(False)


class DoelActiefSwitch(LaadplannerEntity, SwitchEntity):
    """Doel voor werkdagen of weekend aan/uit. Waarde staat in de Store."""

    _domein = "switch"

    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, coordinator: LaadplannerCoordinator, bron: DoelBron) -> None:
        super().__init__(coordinator, f"doel_{bron}_actief")
        self._bron = bron

    @property
    def is_on(self) -> bool:
        return self.coordinator.doelen[self._bron].actief

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_doel(self._bron, actief=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_doel(self._bron, actief=False)
