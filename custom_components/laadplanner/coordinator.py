"""Coordinator: leest de bronnen, plant en stuurt de Peblar aan."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
import logging

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .actuator import (
    Aanroep,
    PeblarInstellingen,
    PeblarToestand,
    Rol,
    benodigde_aanroepen,
    gewenste_instellingen,
)
from .const import (
    CONF_AUTO_VERBINDING,
    CONF_HYSTERESE_MIN,
    CONF_INTERVAL_S,
    CONF_MAX_STROOM,
    CONF_NET_VERMOGEN,
    CONF_PEBLAR_LADEN,
    CONF_PEBLAR_LIMIETBRON,
    CONF_PEBLAR_MODUS,
    CONF_PEBLAR_NET_DOEL,
    CONF_PEBLAR_STATUS,
    CONF_PEBLAR_STROOM,
    CONF_PEBLAR_VERMOGEN,
    CONF_PV_VERMOGEN,
    DOMAIN,
    MELDING_MODBUS,
    MELDING_ONBEREIKBAAR,
    ONBEREIKBAAR_MELDING_NA_S,
    PEBLAR_LIMIETBRON_MODBUS,
    PEBLAR_STATUS_GEEN_AUTO,
    STANDAARD_HYSTERESE_MIN,
    STANDAARD_INTERVAL_S,
    STANDAARD_MAX_STROOM,
)
from .planner import Beslissing, PlannerConfig, PlannerInput, Strategie, plan

_LOGGER = logging.getLogger(__name__)

ONGELDIG = (None, STATE_UNAVAILABLE, STATE_UNKNOWN)

ROL_NAAR_CONF: dict[Rol, str] = {
    Rol.MODUS: CONF_PEBLAR_MODUS,
    Rol.STROOM: CONF_PEBLAR_STROOM,
    Rol.NET_DOEL: CONF_PEBLAR_NET_DOEL,
    Rol.LADEN: CONF_PEBLAR_LADEN,
}

type LaadplannerConfigEntry = ConfigEntry[LaadplannerCoordinator]


@dataclass(slots=True)
class LaadplannerData:
    """Resultaat van één cyclus."""

    beslissing: Beslissing
    regeling_actief: bool
    laadpaal_status: str | None
    auto_aangesloten: bool
    laadvermogen_w: float | None
    net_vermogen_w: float | None
    pv_vermogen_w: float | None


class LaadplannerCoordinator(DataUpdateCoordinator[LaadplannerData]):
    """Eén cyclus: lezen → plannen → (alleen bij hoofdschakelaar aan) schrijven."""

    config_entry: LaadplannerConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LaadplannerConfigEntry) -> None:
        interval = entry.options.get(CONF_INTERVAL_S, STANDAARD_INTERVAL_S)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.regeling_actief = False
        self.nu_maximaal = False
        self._vorige: Beslissing | None = None
        self._vorige_status: str | None = None
        self._onbereikbaar_sinds: datetime | None = None
        self._melding_onbereikbaar = False
        self._laatst_geschreven: PeblarInstellingen | None = None

    # -- configuratie -----------------------------------------------------

    def _entiteit(self, conf: str) -> str | None:
        return self.config_entry.data.get(conf)

    @property
    def _max_stroom(self) -> float:
        return float(self.config_entry.options.get(CONF_MAX_STROOM, STANDAARD_MAX_STROOM))

    @property
    def _planner_config(self) -> PlannerConfig:
        minuten = self.config_entry.options.get(CONF_HYSTERESE_MIN, STANDAARD_HYSTERESE_MIN)
        return PlannerConfig(hysterese=timedelta(minutes=minuten))

    # -- lezen ------------------------------------------------------------

    def _state(self, conf: str) -> str | None:
        entity_id = self._entiteit(conf)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ONGELDIG:
            return None
        return state.state

    def _getal(self, conf: str) -> float | None:
        waarde = self._state(conf)
        if waarde is None:
            return None
        try:
            return float(waarde)
        except ValueError:
            return None

    def _toestand(self) -> PeblarToestand:
        laden = self._state(CONF_PEBLAR_LADEN)
        return PeblarToestand(
            modus=self._state(CONF_PEBLAR_MODUS),
            stroom_a=self._getal(CONF_PEBLAR_STROOM),
            net_doel_w=self._getal(CONF_PEBLAR_NET_DOEL),
            laden_aan=None if laden is None else laden == STATE_ON,
        )

    # -- listeners --------------------------------------------------------

    @callback
    def async_start_listeners(self) -> None:
        """Herbereken direct bij statuswijziging van laadpaal of auto."""
        entiteiten = [
            entity_id
            for conf in (CONF_PEBLAR_STATUS, CONF_AUTO_VERBINDING)
            if (entity_id := self._entiteit(conf))
        ]
        if not entiteiten:
            return

        @callback
        def _gewijzigd(event: Event[EventStateChangedData]) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        self.config_entry.async_on_unload(
            async_track_state_change_event(self.hass, entiteiten, _gewijzigd)
        )

    # -- schakelaars ------------------------------------------------------

    async def async_zet_regeling(self, aan: bool) -> None:
        """Hoofdschakelaar."""
        self.regeling_actief = aan
        self._laatst_geschreven = None
        if aan and self._state(CONF_PEBLAR_LIMIETBRON) == PEBLAR_LIMIETBRON_MODBUS:
            _LOGGER.warning(
                "Limietbron van de Peblar is %s: een ander systeem (EVCC?) stuurt "
                "de lader via Modbus",
                PEBLAR_LIMIETBRON_MODBUS,
            )
            persistent_notification.async_create(
                self.hass,
                "De limietbron van de Peblar is `local_modbus_api`: een ander "
                "systeem (waarschijnlijk EVCC) stuurt de lader nog aan. Zet dat "
                "eerst uit, anders sturen beide tegelijk.",
                title="Laadplanner",
                notification_id=MELDING_MODBUS,
            )
        await self.async_refresh()

    async def async_zet_nu_maximaal(self, aan: bool) -> None:
        """Override Nu maximaal laden."""
        self.nu_maximaal = aan
        await self.async_refresh()

    # -- cyclus -----------------------------------------------------------

    def _bijwerken_bereikbaarheid(self, beschikbaar: bool, nu: datetime) -> None:
        if beschikbaar:
            self._onbereikbaar_sinds = None
            if self._melding_onbereikbaar:
                persistent_notification.async_dismiss(self.hass, MELDING_ONBEREIKBAAR)
                self._melding_onbereikbaar = False
            return
        if self._onbereikbaar_sinds is None:
            self._onbereikbaar_sinds = nu
        elif (
            not self._melding_onbereikbaar
            and (nu - self._onbereikbaar_sinds).total_seconds() >= ONBEREIKBAAR_MELDING_NA_S
        ):
            persistent_notification.async_create(
                self.hass,
                "De Peblar is al meer dan 5 minuten niet bereikbaar. De Laadplanner "
                "stuurt niets aan tot hij terug is.",
                title="Laadplanner",
                notification_id=MELDING_ONBEREIKBAAR,
            )
            self._melding_onbereikbaar = True

    async def _async_update_data(self) -> LaadplannerData:
        nu = dt_util.now()
        status = self._state(CONF_PEBLAR_STATUS)
        beschikbaar = status is not None and self._state(CONF_PEBLAR_MODUS) is not None
        self._bijwerken_bereikbaarheid(beschikbaar, nu)

        # Nu maximaal vervalt bij loskoppelen.
        if (
            status == PEBLAR_STATUS_GEEN_AUTO
            and self._vorige_status not in (None, PEBLAR_STATUS_GEEN_AUTO)
            and self.nu_maximaal
        ):
            _LOGGER.info("Auto losgekoppeld: Nu maximaal laden gaat uit")
            self.nu_maximaal = False
        if status is not None:
            self._vorige_status = status

        aangesloten = status is not None and status != PEBLAR_STATUS_GEEN_AUTO
        beslissing = plan(
            PlannerInput(
                nu=nu,
                laadpaal_beschikbaar=beschikbaar,
                auto_aangesloten=aangesloten,
                nu_maximaal=self.nu_maximaal,
            ),
            self._vorige,
            self._planner_config,
        )
        if self._vorige is None or beslissing.strategie != self._vorige.strategie:
            _LOGGER.info("Strategie: %s (%s)", beslissing.strategie, beslissing.reden)
        self._vorige = beslissing

        if self.regeling_actief:
            await self._async_aansturen(beslissing.strategie)
        else:
            self._laatst_geschreven = None

        return LaadplannerData(
            beslissing=beslissing,
            regeling_actief=self.regeling_actief,
            laadpaal_status=status,
            auto_aangesloten=aangesloten,
            laadvermogen_w=self._getal(CONF_PEBLAR_VERMOGEN),
            net_vermogen_w=self._getal(CONF_NET_VERMOGEN),
            pv_vermogen_w=self._getal(CONF_PV_VERMOGEN),
        )

    async def _async_aansturen(self, strategie: Strategie) -> None:
        gewenst = gewenste_instellingen(strategie, self._max_stroom)
        if gewenst is None:
            return
        aanroepen = benodigde_aanroepen(gewenst, self._toestand())
        if not aanroepen:
            self._laatst_geschreven = gewenst
            return
        if self._laatst_geschreven == gewenst:
            _LOGGER.warning(
                "Peblar-instellingen zijn buiten de Laadplanner om gewijzigd; "
                "terugzetten (%s)",
                ", ".join(a.rol for a in aanroepen),
            )
        for aanroep in aanroepen:
            await self._async_uitvoeren(aanroep)
        self._laatst_geschreven = gewenst

    async def _async_uitvoeren(self, aanroep: Aanroep) -> None:
        entity_id = self._entiteit(ROL_NAAR_CONF[aanroep.rol])
        if not entity_id:
            return
        _LOGGER.debug("%s.%s op %s %s", aanroep.domein, aanroep.service, entity_id, aanroep.data)
        try:
            await self.hass.services.async_call(
                aanroep.domein,
                aanroep.service,
                {**aanroep.data, "entity_id": entity_id},
                blocking=True,
            )
        except HomeAssistantError as err:
            _LOGGER.error(
                "Aanroep %s.%s op %s mislukt: %s",
                aanroep.domein,
                aanroep.service,
                entity_id,
                err,
            )
