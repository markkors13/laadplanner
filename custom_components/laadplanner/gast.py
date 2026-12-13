"""Gastauto: is de auto aan de laadpaal de eigen auto of een gast?

Pure Python zonder Home Assistant. De laadpaal weet niet welke auto er
aan hangt; de eigen auto meldt via zijn cloud of zijn laadkabel aangesloten
is. Meldt de laadpaal een auto en de eigen auto al een tijdje van niet, dan
is het een gast. Een handmatige keuze gaat altijd voor.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum

# Zo lang na het aansluiten moet de eigen auto "niet aangesloten" melden
# voordat het een gast is. De Polestar-cloud volgt de laadpaal meestal binnen
# een minuut; tot dan geldt de auto als de eigen auto (zoals voorheen).
GAST_NA = timedelta(minutes=5)

# Kabelstatus van de eigen auto (kleine letters). Andere waarden (onbekend,
# storing, laden) zeggen niets: dan blijft het de eigen auto.
NIET_AANGESLOTEN = frozenset(
    {"disconnected", "not_connected", "unplugged", "off", "false", "no"}
)


class GastLaden(StrEnum):
    """Hoe een gastauto laadt. De waarde is de state van de select."""

    MAXIMAAL = "maximaal"
    ZON = "zon"


STANDAARD_GAST_LADEN = GastLaden.MAXIMAAL


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def eigen_auto_los(verbinding: str | None) -> bool:
    """Meldt de eigen auto zeker dat hij niet aangesloten is?"""
    return verbinding is not None and verbinding.strip().lower() in NIET_AANGESLOTEN


def is_gast(
    aangesloten_sinds: datetime | None,
    nu: datetime,
    verbinding: str | None,
    handmatig: bool | None,
    vorige: bool = False,
) -> bool:
    """Is de aangesloten auto een gast?

    `aangesloten_sinds` None = er hangt geen auto aan de laadpaal.
    `handmatig` True/False = door de gebruiker gekozen; None = automatisch.
    `verbinding` None = kabelstatus van de eigen auto onbekend (de integratie
    start nog, of de cloud is even weg): dan blijft het `vorige` uitkomst.
    """
    if aangesloten_sinds is None:
        return False
    if handmatig is not None:
        return handmatig
    if verbinding is None:
        return vorige
    return eigen_auto_los(verbinding) and _utc(nu) - _utc(aangesloten_sinds) >= GAST_NA


def eigen_teller(
    teller_kwh: float | None, gast_kwh: float, lopend_gast_kwh: float = 0.0
) -> float | None:
    """Energieteller van de laadpaal zonder wat gasten geladen hebben.

    De schatting van de laadstand telt de stijging van de teller sinds de
    laatste meting van de eigen auto. Haal je de energie van gasten eraf (de
    afgesloten gastsessies plus de lopende), dan telt die nooit mee, ook niet
    als de eigen auto daarna aangesloten wordt zonder nieuwe meting.
    """
    if teller_kwh is None:
        return None
    return teller_kwh - gast_kwh - lopend_gast_kwh
