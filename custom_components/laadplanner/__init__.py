"""Laadplanner: plant het laden van de auto op zon en doelen."""

from __future__ import annotations

import logging

import voluptuous as vol

from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_AFSTAND_KM,
    ATTR_LAADSTAND,
    ATTR_VERTREK,
    DOMAIN,
    FASE2_ENTITEITEN,
    FASE3_ENTITEITEN,
    SERVICE_EENMALIG_TOEVOEGEN,
    SERVICE_EENMALIG_WISSEN,
    SERVICE_EXPORT,
    SERVICE_RENDEMENT_RESETTEN,
    STANDAARD_ENTITEITEN,
)
from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator
from .doelen import EenmaligDoel, afstand_naar_laadstand

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TIME,
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

EENMALIG_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_VERTREK): cv.datetime,
        vol.Exclusive(ATTR_LAADSTAND, "doel"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=100)
        ),
        vol.Exclusive(ATTR_AFSTAND_KM, "doel"): vol.All(
            vol.Coerce(float), vol.Range(min=1, max=1000)
        ),
    }
)


def _coordinator(hass: HomeAssistant) -> LaadplannerCoordinator:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    if not entries:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="niet_geladen"
        )
    return entries[0].runtime_data


async def _async_eenmalig_toevoegen(call: ServiceCall) -> None:
    coordinator = _coordinator(call.hass)
    vertrek = call.data[ATTR_VERTREK]
    if vertrek.tzinfo is None:
        vertrek = vertrek.replace(tzinfo=dt_util.get_default_time_zone())
    if vertrek <= dt_util.now():
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="vertrek_verleden"
        )

    afstand = call.data.get(ATTR_AFSTAND_KM)
    laadstand = call.data.get(ATTR_LAADSTAND)
    if afstand is not None:
        try:
            laadstand = afstand_naar_laadstand(afstand, coordinator.bereik_vol_km() or 0)
        except ValueError as err:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="afstand_ongeldig",
                translation_placeholders={"fout": str(err)},
            ) from err
    if laadstand is None:
        raise ServiceValidationError(
            translation_domain=DOMAIN, translation_key="doel_ontbreekt"
        )
    await coordinator.async_voeg_eenmalig_toe(
        EenmaligDoel(vertrek=vertrek, laadstand=laadstand, afstand_km=afstand)
    )


async def _async_eenmalig_wissen(call: ServiceCall) -> None:
    await _coordinator(call.hass).async_wis_eenmalig()


async def _async_exporteer(call: ServiceCall) -> ServiceResponse:
    return await _coordinator(call.hass).async_exporteer()


async def _async_reset_rendement(call: ServiceCall) -> None:
    await _coordinator(call.hass).async_reset_rendement()


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Registreer de services."""
    hass.services.async_register(
        DOMAIN, SERVICE_EENMALIG_TOEVOEGEN, _async_eenmalig_toevoegen, schema=EENMALIG_SCHEMA
    )
    hass.services.async_register(DOMAIN, SERVICE_EENMALIG_WISSEN, _async_eenmalig_wissen)
    hass.services.async_register(
        DOMAIN,
        SERVICE_EXPORT,
        _async_exporteer,
        supports_response=SupportsResponse.OPTIONAL,
    )
    hass.services.async_register(DOMAIN, SERVICE_RENDEMENT_RESETTEN, _async_reset_rendement)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Zet de integratie op vanuit een config entry."""
    coordinator = LaadplannerCoordinator(hass, entry)
    await coordinator.async_laad_opslag()
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_start_listeners()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Ruim de integratie op; bewaar eerst de lopende sessie."""
    await entry.runtime_data.async_bewaar_nu()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Nieuwe rollen aanvullen met hun standaard-entiteit.

    1.1 → 1.2: laadstand-schatting en km-doelen. 1.2 → 1.3: ERE-schatting.
    """
    if entry.version > 1:
        return False
    if entry.minor_version < 2:
        data = dict(entry.data)
        for rol in FASE2_ENTITEITEN:
            data.setdefault(rol, STANDAARD_ENTITEITEN[rol])
        hass.config_entries.async_update_entry(entry, data=data, minor_version=2)
        _LOGGER.info("Laadplanner-configuratie gemigreerd naar versie 1.2")
    if entry.minor_version < 3:
        data = dict(entry.data)
        for rol in FASE3_ENTITEITEN:
            data.setdefault(rol, STANDAARD_ENTITEITEN[rol])
        hass.config_entries.async_update_entry(entry, data=data, minor_version=3)
        _LOGGER.info("Laadplanner-configuratie gemigreerd naar versie 1.3")
    return True
