"""Laadplanner: plant het laden van de auto op zon en doelen."""

from __future__ import annotations

import hashlib
import inspect
import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import Platform
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_AFSTAND_KM,
    ATTR_VOORVERWARMEN,
    ATTR_LAADSTAND,
    ATTR_VERTREK,
    DOMAIN,
    FASE2_ENTITEITEN,
    FASE3_ENTITEITEN,
    FASE5_ENTITEITEN,
    MELDING_SOORTEN,
    PANEEL_COMPONENT,
    PANEEL_STATISCH,
    PANEEL_URL,
    SERVICE_EENMALIG_TOEVOEGEN,
    SERVICE_EENMALIG_WISSEN,
    SERVICE_EXPORT,
    SERVICE_RENDEMENT_RESETTEN,
    STANDAARD_ENTITEITEN,
)
from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator
from .doelen import EenmaligDoel, afstand_naar_laadstand
from .meldingen import meld_aan, meld_af
from .websocket import async_registreer as async_registreer_websocket

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]

# Entiteiten van de vaste werkdagen/weekend-doelen; vervangen door
# terugkerende doelen met weekdagkeuze (alleen nog in het paneel).
OUDE_DOEL_SLEUTELS = [
    f"doel_{bron}_{wat}"
    for bron in ("werkdagen", "weekend")
    for wat in ("actief", "laadstand", "vertrek")
]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

FRONTEND_MAP = Path(__file__).parent / "frontend"
PANEEL_BESTAND = "laadplanner-panel.js"

EENMALIG_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_VERTREK): cv.datetime,
        vol.Exclusive(ATTR_LAADSTAND, "doel"): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=100)
        ),
        vol.Exclusive(ATTR_AFSTAND_KM, "doel"): vol.All(
            vol.Coerce(float), vol.Range(min=1, max=1000)
        ),
        vol.Optional(ATTR_VOORVERWARMEN, default=True): cv.boolean,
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
        EenmaligDoel(
            vertrek=vertrek,
            laadstand=laadstand,
            afstand_km=afstand,
            voorverwarmen=call.data[ATTR_VOORVERWARMEN],
        )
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
    async_registreer_websocket(hass)
    # Een statisch pad kan maar één keer per HA-run geregistreerd worden.
    await hass.http.async_register_static_paths(
        [StaticPathConfig(PANEEL_STATISCH, str(FRONTEND_MAP), cache_headers=False)]
    )
    return True


async def _async_registreer_paneel(hass: HomeAssistant) -> None:
    versie = (await async_get_integration(hass, DOMAIN)).version
    # Hash van het bestand in de URL: na elke wijziging laden browser en
    # Companion-app het nieuwe paneel, ook zonder ander versienummer.
    inhoud = await hass.async_add_executor_job((FRONTEND_MAP / PANEEL_BESTAND).read_bytes)
    versie = f"{versie}-{hashlib.sha256(inhoud).hexdigest()[:10]}"
    extra = {}
    # Het paneel zet zelf de statusbalk-ruimte in de kop. Nieuwere HA-versies
    # voegen die anders ook nog eens rond het paneel toe (dubbele ruimte).
    if "handle_safe_area" in inspect.signature(panel_custom.async_register_panel).parameters:
        extra["handle_safe_area"] = True
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=PANEEL_URL,
        webcomponent_name=PANEEL_COMPONENT,
        sidebar_title="Laadplanner",
        sidebar_icon="mdi:ev-station",
        # Versie in de URL: na een update laadt de browser het nieuwe paneel.
        module_url=f"{PANEEL_STATISCH}/{PANEEL_BESTAND}?v={versie}",
        require_admin=False,
        **extra,
    )


async def async_setup_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Zet de integratie op vanuit een config entry."""
    coordinator = LaadplannerCoordinator(hass, entry)
    await coordinator.async_laad_opslag()
    meld_aan(hass, DOMAIN, "Laadplanner", MELDING_SOORTEN, coordinator.meldingen)
    entry.async_on_unload(lambda: meld_af(hass, DOMAIN))
    await coordinator.async_config_entry_first_refresh()
    coordinator.async_start_listeners()
    entry.runtime_data = coordinator
    _verwijder_oude_doel_entiteiten(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await _async_registreer_paneel(hass)
    return True


def _verwijder_oude_doel_entiteiten(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> None:
    register = er.async_get(hass)
    # Voorverwarmstroom is niet meer instelbaar (vast 6 A).
    if entity_id := register.async_get_entity_id(
        "number", DOMAIN, f"{entry.entry_id}_voorverwarm_stroom"
    ):
        _LOGGER.info("Vervallen entiteit %s verwijderd", entity_id)
        register.async_remove(entity_id)
    for sleutel in OUDE_DOEL_SLEUTELS:
        for domein in ("switch", "number", "time"):
            entity_id = register.async_get_entity_id(domein, DOMAIN, f"{entry.entry_id}_{sleutel}")
            if entity_id is not None:
                _LOGGER.info("Oude doel-entiteit %s verwijderd", entity_id)
                register.async_remove(entity_id)


async def async_unload_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Ruim de integratie op; bewaar eerst de lopende sessie."""
    await entry.runtime_data.async_bewaar_nu()
    frontend.async_remove_panel(hass, PANEEL_URL, warn_if_unknown=False)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_migrate_entry(hass: HomeAssistant, entry: LaadplannerConfigEntry) -> bool:
    """Nieuwe rollen aanvullen met hun standaard-entiteit.

    1.1 → 1.2: laadstand-schatting en km-doelen. 1.2 → 1.3: ERE-schatting.
    1.3 → 1.4: bereik, laadlimiet en laadstatus van de auto (paneel).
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
    if entry.minor_version < 4:
        data = dict(entry.data)
        for rol in FASE5_ENTITEITEN:
            data.setdefault(rol, STANDAARD_ENTITEITEN[rol])
        hass.config_entries.async_update_entry(entry, data=data, minor_version=4)
        _LOGGER.info("Laadplanner-configuratie gemigreerd naar versie 1.4")
    return True
