"""Sensoren: strategie, vertrek, laadstand, doelplan en sessielogboek."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfEnergy, UnitOfPower
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import LaadplannerConfigEntry, LaadplannerCoordinator, LaadplannerData
from .entity import LaadplannerEntity
from .planner import Strategie
from .sessie import Sessierecord, Totalen

EURO = "EUR"


@dataclass(frozen=True, kw_only=True)
class LaadplannerSensorDescription(SensorEntityDescription):
    """Sensor die zijn waarde en attributen uit LaadplannerData haalt."""

    waarde: Callable[[LaadplannerData], Any]
    attributen: Callable[[LaadplannerData], dict[str, Any]] | None = None


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _strategie_attributen(data: LaadplannerData) -> dict[str, Any]:
    return {
        "reden": data.beslissing.reden,
        "sinds": _iso(data.beslissing.sinds),
        "regeling_actief": data.regeling_actief,
        "laadpaal_status": data.laadpaal_status,
        "auto_aangesloten": data.auto_aangesloten,
        "gast": data.gast,
    }


def _vertrek_attributen(data: LaadplannerData) -> dict[str, Any]:
    if data.vertrek is None:
        return {}
    plan_ = data.beslissing.doelplan
    return {
        "laadstand": data.vertrek.laadstand,
        "bron": data.vertrek.bron.value,
        "afstand_km": data.vertrek.afstand_km,
        "dagen": data.vertrek.dagen,
        "doel_id": data.vertrek.doel_id,
        "voorverwarmen": data.vertrek.voorverwarmen,
        "verwachte_laadstand": None if plan_ is None else plan_.verwachte_laadstand,
        "haalbaar": None if plan_ is None else plan_.haalbaar,
    }


def _laadstand_attributen(data: LaadplannerData) -> dict[str, Any]:
    return {
        "gemeten": data.laadstand_gemeten,
        "gemeten_op": _iso(data.laadstand_gemeten_op),
        "verouderd": data.laadstand_verouderd,
    }


def _benodigde_energie(data: LaadplannerData) -> float | None:
    plan_ = data.beslissing.doelplan
    return None if plan_ is None else plan_.benodigde_energie_kwh


def _verwachte_zon(data: LaadplannerData) -> float | None:
    plan_ = data.beslissing.doelplan
    if plan_ is None or not data.zon_voorspelling:
        return None
    return plan_.zon_energie_kwh


def _rendement_attributen(data: LaadplannerData) -> dict[str, Any]:
    return {
        "bron": "geleerd" if data.rendement_geleerd else "ingesteld",
        "metingen": data.rendement_metingen,
        "laatste_meting": None
        if data.rendement_laatste_meting is None
        else round(data.rendement_laatste_meting * 100, 1),
    }


def _netladen_vanaf(data: LaadplannerData) -> datetime | None:
    plan_ = data.beslissing.doelplan
    return None if plan_ is None else plan_.netladen_vanaf(dt_util.utcnow())


def _sessie_attributen(record: Sessierecord | None) -> dict[str, Any]:
    return {} if record is None else record.samenvatting()


def _totaal_attributen(totaal: Totalen) -> dict[str, Any]:
    return {
        "kwh_zon": round(totaal.kwh_zon, 2),
        "kwh_net": round(totaal.kwh_net, 2),
        "pct_zon": None
        if totaal.kwh_totaal <= 0
        else round(totaal.kwh_zon / totaal.kwh_totaal * 100, 1),
        "aantal_sessies": totaal.aantal,
    }


def _totaal_sensoren(
    periode: str, totaal: Callable[[LaadplannerData], Totalen]
) -> tuple[LaadplannerSensorDescription, ...]:
    """Energie, kosten, besparing en ERE voor de lopende maand of het lopende jaar."""
    return (
        LaadplannerSensorDescription(
            key=f"laadenergie_{periode}",
            translation_key=f"laadenergie_{periode}",
            device_class=SensorDeviceClass.ENERGY,
            native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
            suggested_display_precision=1,
            waarde=lambda data: round(totaal(data).kwh_totaal, 3),
            attributen=lambda data: _totaal_attributen(totaal(data)),
        ),
        LaadplannerSensorDescription(
            key=f"laadkosten_{periode}",
            translation_key=f"laadkosten_{periode}",
            device_class=SensorDeviceClass.MONETARY,
            native_unit_of_measurement=EURO,
            suggested_display_precision=2,
            waarde=lambda data: round(totaal(data).kosten_eur, 2),
        ),
        LaadplannerSensorDescription(
            key=f"besparing_{periode}",
            translation_key=f"besparing_{periode}",
            device_class=SensorDeviceClass.MONETARY,
            native_unit_of_measurement=EURO,
            suggested_display_precision=2,
            icon="mdi:piggy-bank",
            waarde=lambda data: round(totaal(data).besparing_eur, 2),
        ),
        LaadplannerSensorDescription(
            key=f"ere_{periode}",
            translation_key=f"ere_{periode}",
            device_class=SensorDeviceClass.MONETARY,
            native_unit_of_measurement=EURO,
            suggested_display_precision=2,
            icon="mdi:leaf",
            waarde=lambda data: round(totaal(data).ere_eur, 2),
        ),
    )


SENSOREN: tuple[LaadplannerSensorDescription, ...] = (
    LaadplannerSensorDescription(
        key="strategie",
        translation_key="strategie",
        device_class=SensorDeviceClass.ENUM,
        options=[strategie.value for strategie in Strategie],
        icon="mdi:strategy",
        waarde=lambda data: data.beslissing.strategie.value,
        attributen=_strategie_attributen,
    ),
    LaadplannerSensorDescription(
        key="volgend_vertrek",
        translation_key="volgend_vertrek",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:car-clock",
        waarde=lambda data: None if data.vertrek is None else data.vertrek.tijd,
        attributen=_vertrek_attributen,
    ),
    LaadplannerSensorDescription(
        key="geschatte_laadstand",
        translation_key="geschatte_laadstand",
        device_class=SensorDeviceClass.BATTERY,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=0,
        waarde=lambda data: data.laadstand_geschat,
        attributen=_laadstand_attributen,
    ),
    LaadplannerSensorDescription(
        key="benodigde_energie",
        translation_key="benodigde_energie",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        icon="mdi:battery-arrow-up",
        waarde=_benodigde_energie,
    ),
    LaadplannerSensorDescription(
        key="netladen_vanaf",
        translation_key="netladen_vanaf",
        device_class=SensorDeviceClass.TIMESTAMP,
        icon="mdi:transmission-tower-import",
        waarde=_netladen_vanaf,
    ),
    LaadplannerSensorDescription(
        key="verwachte_zon",
        translation_key="verwachte_zon",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        icon="mdi:weather-sunny",
        waarde=_verwachte_zon,
    ),
    LaadplannerSensorDescription(
        key="laadrendement",
        translation_key="laadrendement",
        native_unit_of_measurement=PERCENTAGE,
        suggested_display_precision=1,
        icon="mdi:battery-charging-high",
        waarde=lambda data: round(data.rendement * 100, 1),
        attributen=_rendement_attributen,
    ),
    LaadplannerSensorDescription(
        key="laadvermogen_zon",
        translation_key="laadvermogen_zon",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        icon="mdi:solar-power",
        waarde=lambda data: round(data.vermogen_zon_w),
    ),
    LaadplannerSensorDescription(
        key="laadvermogen_net",
        translation_key="laadvermogen_net",
        device_class=SensorDeviceClass.POWER,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfPower.WATT,
        suggested_display_precision=0,
        icon="mdi:transmission-tower",
        waarde=lambda data: round(data.vermogen_net_w),
    ),
    LaadplannerSensorDescription(
        key="laadenergie_zon",
        translation_key="laadenergie_zon",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        icon="mdi:solar-power",
        waarde=lambda data: round(data.energie_zon_kwh, 3),
    ),
    LaadplannerSensorDescription(
        key="laadenergie_net",
        translation_key="laadenergie_net",
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        icon="mdi:transmission-tower",
        waarde=lambda data: round(data.energie_net_kwh, 3),
    ),
    LaadplannerSensorDescription(
        key="lopende_sessie",
        translation_key="lopende_sessie",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        icon="mdi:ev-station",
        waarde=lambda data: None
        if data.lopende_sessie is None
        else round(data.lopende_sessie.kwh_totaal, 3),
        attributen=lambda data: _sessie_attributen(data.lopende_sessie),
    ),
    LaadplannerSensorDescription(
        key="laatste_sessie",
        translation_key="laatste_sessie",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        icon="mdi:history",
        waarde=lambda data: None
        if data.laatste_sessie is None
        else round(data.laatste_sessie.kwh_totaal, 3),
        attributen=lambda data: _sessie_attributen(data.laatste_sessie),
    ),
    *_totaal_sensoren("maand", lambda data: data.totaal_maand),
    *_totaal_sensoren("jaar", lambda data: data.totaal_jaar),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LaadplannerConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(
        (LopendeSessieSensor if beschrijving.key == "lopende_sessie" else LaadplannerSensor)(coordinator, beschrijving)
        for beschrijving in SENSOREN
    )


class LaadplannerSensor(LaadplannerEntity, SensorEntity):
    """Generieke sensor op basis van een beschrijving."""

    _domein = "sensor"

    entity_description: LaadplannerSensorDescription

    def __init__(
        self,
        coordinator: LaadplannerCoordinator,
        beschrijving: LaadplannerSensorDescription,
    ) -> None:
        super().__init__(coordinator, beschrijving.key)
        self.entity_description = beschrijving

    @property
    def native_value(self) -> Any:
        if self.coordinator.data is None:
            return None
        return self.entity_description.waarde(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if self.coordinator.data is None or self.entity_description.attributen is None:
            return None
        return self.entity_description.attributen(self.coordinator.data)


class LopendeSessieSensor(LaadplannerSensor):
    """Lopende sessie: de attributen veranderen bij elke update, dus niet opslaan.

    Anders schrijft de recorder tijdens het laden telkens een nieuwe
    attributenrij weg. Het paneel leest ze alleen live.
    """

    _unrecorded_attributes = frozenset(
        {
            "start", "einde", "kwh_zon", "kwh_net", "kosten_eur", "tarief_net", "tarief_zon",
            "laadstand_begin", "laadstand_eind", "laadstand_eind_op", "ere_eur", "peblar_kwh",
            "splitsing_onvolledig", "kwh_totaal", "pct_zon", "bijgeladen_pct", "besparing_eur",
            "afwijking_pct", "controle_afwijking", "dynamisch_pct", "gast",
        }
    )
