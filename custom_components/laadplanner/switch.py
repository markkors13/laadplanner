"""Schakelaars: hoofdschakelaar, Nu maximaal laden, boost en gastauto."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator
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
            GastSwitch(coordinator),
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



class GastSwitch(LaadplannerEntity, SwitchEntity):
    """Gastauto aan de laadpaal: automatisch herkend, of handmatig gekozen.

    Met een auto aan de laadpaal toont de schakelaar of het een gast is en zet
    hij dat vast tot het loskoppelen. Zonder auto zet aanzetten de volgende
    auto als gast vast.
    """

    _domein = "switch"

    _attr_icon = "mdi:account-car"

    def __init__(self, coordinator: LaadplannerCoordinator) -> None:
        super().__init__(coordinator, "gast")

    @property
    def is_on(self) -> bool:
        if self.coordinator.aangesloten_sinds is None:
            return bool(self.coordinator.gast_handmatig)
        return self.coordinator.gast

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        handmatig = self.coordinator.gast_handmatig
        return {"keuze": "automatisch" if handmatig is None else "handmatig"}

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_gast(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.coordinator.async_zet_gast(False)
