"""Actuator: vertaalt een strategie naar Peblar-instellingen.

De functies hier zijn puur: ze berekenen welke service-aanroepen nodig
zijn. Het uitvoeren gebeurt in de coordinator, via HA-services.
Alleen wat afwijkt wordt geschreven, om de flash van de lader te sparen.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from .const import (
    MAX_STROOM,
    MIN_STROOM,
    PEBLAR_MODUS_STANDAARD,
    PEBLAR_MODUS_ZON,
    VOORVERWARM_STROOM,
)
from .planner import Strategie

# Getallen die minder dan dit verschillen gelden als gelijk.
TOLERANTIE = 0.5

# Zo vaak zet de Laadplanner een afwijkende instelling terug; daarna een
# melding en alleen nog af en toe een nieuwe poging (spaart de flash).
MAX_HERSTELPOGINGEN = 3
HERSTEL_PAUZE = timedelta(minutes=15)

# Strategieën die met vol vermogen van het net laden (Peblar `default`).
NETLADEN: frozenset[Strategie] = frozenset(
    {
        Strategie.NU_MAXIMAAL,
        Strategie.GAST,
        Strategie.BOOST,
        Strategie.DOEL,
        Strategie.VOORVERWARMEN,
        Strategie.NETBLOK,
        Strategie.GOEDKOOP,
    }
)


class Rol(StrEnum):
    """Welke Peblar-entiteit een aanroep raakt."""

    MODUS = "modus"
    STROOM = "stroom"
    NET_DOEL = "net_doel"
    LADEN = "laden"


@dataclass(frozen=True, slots=True)
class PeblarInstellingen:
    """Gewenste instellingen. `net_doel_w` None = niet aanraken."""

    modus: str
    stroom_a: float
    net_doel_w: float | None
    laden_aan: bool


@dataclass(frozen=True, slots=True)
class PeblarToestand:
    """Huidige instellingen zoals HA ze ziet. None = onbekend."""

    modus: str | None
    stroom_a: float | None
    net_doel_w: float | None
    laden_aan: bool | None


@dataclass(frozen=True, slots=True)
class Aanroep:
    """Eén HA-service-aanroep op de entiteit met rol `rol`."""

    domein: str
    service: str
    rol: Rol
    data: dict[str, Any] = field(default_factory=dict)


def begrens_stroom(stroom_a: float) -> float:
    """Houd de stroom binnen wat de Peblar accepteert (6–16 A)."""
    return float(min(max(stroom_a, MIN_STROOM), MAX_STROOM))


def gewenste_instellingen(
    strategie: Strategie,
    max_stroom_a: float,
    voorverwarm_stroom_a: float = VOORVERWARM_STROOM,
) -> PeblarInstellingen | None:
    """Instellingen per strategie; None = niets aansturen.

    Voorverwarmen laadt met de vaste, lagere voorverwarmstroom (alleen het
    klimaat uit het net), nooit boven de maximale stroom. Piek laadt alleen op zon, net als Zon.
    """
    stroom = begrens_stroom(max_stroom_a)
    if strategie is Strategie.VOORVERWARMEN:
        stroom = min(stroom, begrens_stroom(voorverwarm_stroom_a))
    if strategie in (Strategie.ZON, Strategie.PIEK):
        return PeblarInstellingen(
            modus=PEBLAR_MODUS_ZON, stroom_a=stroom, net_doel_w=0.0, laden_aan=True
        )
    if strategie in NETLADEN:
        return PeblarInstellingen(
            modus=PEBLAR_MODUS_STANDAARD,
            stroom_a=stroom,
            net_doel_w=None,
            laden_aan=True,
        )
    return None


def _verschilt(huidig: float | None, gewenst: float) -> bool:
    return huidig is None or abs(huidig - gewenst) >= TOLERANTIE


def benodigde_aanroepen(
    gewenst: PeblarInstellingen, huidig: PeblarToestand
) -> list[Aanroep]:
    """Aanroepen die nodig zijn om van `huidig` naar `gewenst` te gaan.

    Volgorde zoals het prototype: eerst net-doel en stroom, dan de modus,
    als laatste laden aan.
    """
    aanroepen: list[Aanroep] = []
    if gewenst.net_doel_w is not None and _verschilt(
        huidig.net_doel_w, gewenst.net_doel_w
    ):
        aanroepen.append(
            Aanroep("number", "set_value", Rol.NET_DOEL, {"value": gewenst.net_doel_w})
        )
    if _verschilt(huidig.stroom_a, gewenst.stroom_a):
        aanroepen.append(
            Aanroep("number", "set_value", Rol.STROOM, {"value": gewenst.stroom_a})
        )
    if huidig.modus != gewenst.modus:
        aanroepen.append(
            Aanroep("select", "select_option", Rol.MODUS, {"option": gewenst.modus})
        )
    if huidig.laden_aan is not gewenst.laden_aan:
        service = "turn_on" if gewenst.laden_aan else "turn_off"
        aanroepen.append(Aanroep("switch", service, Rol.LADEN))
    return aanroepen


_ROL_NAMEN = {
    Rol.MODUS: "laadmodus",
    Rol.STROOM: "laadstroom",
    Rol.NET_DOEL: "net-doel",
    Rol.LADEN: "laden",
}


def _tekst(waarde: Any, eenheid: str = "") -> str:
    if waarde is None:
        return "onbekend"
    if isinstance(waarde, bool):
        return "aan" if waarde else "uit"
    if isinstance(waarde, float):
        return f"{waarde:g}{eenheid}"
    return f"{waarde}{eenheid}"


def beschrijf_afwijking(
    aanroepen: list[Aanroep], gewenst: PeblarInstellingen, huidig: PeblarToestand
) -> str:
    """Leesbare opsomming: 'laadmodus default (verwacht custom_solar), ...'."""
    paren = {
        Rol.MODUS: (huidig.modus, gewenst.modus, ""),
        Rol.STROOM: (huidig.stroom_a, gewenst.stroom_a, " A"),
        Rol.NET_DOEL: (huidig.net_doel_w, gewenst.net_doel_w, " W"),
        Rol.LADEN: (huidig.laden_aan, gewenst.laden_aan, ""),
    }
    delen = []
    for aanroep in aanroepen:
        nu_, verwacht, eenheid = paren[aanroep.rol]
        delen.append(
            f"{_ROL_NAMEN[aanroep.rol]} {_tekst(nu_, eenheid)} "
            f"(verwacht {_tekst(verwacht, eenheid)})"
        )
    return ", ".join(delen)


@dataclass(slots=True)
class Herstelbewaking:
    """Telt hoe vaak dezelfde gewenste stand opnieuw geschreven moest worden."""

    pogingen: int = 0
    laatste_poging: datetime | None = None

    @property
    def opgegeven(self) -> bool:
        return self.pogingen >= MAX_HERSTELPOGINGEN

    def reset(self) -> None:
        self.pogingen = 0
        self.laatste_poging = None

    def mag_herstellen(self, nu: datetime) -> bool:
        """Na MAX_HERSTELPOGINGEN alleen nog eens per HERSTEL_PAUZE."""
        if not self.opgegeven:
            return True
        return self.laatste_poging is None or nu - self.laatste_poging >= HERSTEL_PAUZE

    def poging(self, nu: datetime) -> None:
        self.pogingen += 1
        self.laatste_poging = nu
