"""Laadstand-schatting tussen de (trage) metingen van de Polestar-cloud.

Pure Python zonder Home Assistant. Werkt met een anker: de laatste echte
meting en de stand van de energieteller van de laadpaal op het moment
van die meting. Schatting = anker + geladen kWh × η / C × 100.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class TellerMeting:
    """Stand van de energieteller (kWh, oplopend) op een moment."""

    tijd: datetime
    kwh: float


@dataclass(frozen=True, slots=True)
class Anker:
    """Laatste echte laadstand-meting met de tellerstand op dat moment."""

    laadstand: float
    tijd: datetime
    teller_kwh: float

    def naar_dict(self) -> dict[str, Any]:
        return {
            "laadstand": self.laadstand,
            "tijd": self.tijd.isoformat(),
            "teller_kwh": self.teller_kwh,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any] | None) -> Anker | None:
        if not data:
            return None
        try:
            tijd = datetime.fromisoformat(data["tijd"])
            if tijd.tzinfo is None:
                return None
            return cls(
                laadstand=float(data["laadstand"]),
                tijd=tijd,
                teller_kwh=float(data["teller_kwh"]),
            )
        except (KeyError, TypeError, ValueError):
            return None


def voeg_tellermeting_toe(
    metingen: Sequence[TellerMeting],
    meting: TellerMeting,
    bewaartijd: timedelta,
) -> list[TellerMeting]:
    """Voeg een tellerstand toe als die veranderd is en ruim oude op.

    De laatste meting vóór de bewaargrens blijft staan, zodat een
    tellerstand op een tijdstip net daarna nog te bepalen is.
    """
    lijst = list(metingen)
    if not lijst or abs(lijst[-1].kwh - meting.kwh) > 1e-9:
        lijst.append(meting)
    grens = _utc(meting.tijd) - bewaartijd
    oud = [i for i, m in enumerate(lijst) if _utc(m.tijd) < grens]
    if oud:
        lijst = lijst[oud[-1] :]
    return lijst


def teller_op(metingen: Sequence[TellerMeting], moment: datetime) -> float | None:
    """Tellerstand op `moment`: de laatste meting op of vóór dat moment.

    Ligt het moment vóór alle metingen, dan de oudste bekende stand. Dat
    telt mogelijk te weinig geladen energie mee: een veilige onderschatting.
    """
    if not metingen:
        return None
    doel = _utc(moment)
    stand = metingen[0].kwh
    for meting in metingen:
        if _utc(meting.tijd) <= doel:
            stand = meting.kwh
        else:
            break
    return stand


def werk_anker_bij(
    anker: Anker | None,
    meting_laadstand: float | None,
    meting_tijd: datetime | None,
    metingen: Sequence[TellerMeting],
    teller_nu: float | None,
) -> Anker | None:
    """Een nieuwere echte meting wordt het nieuwe anker."""
    if meting_laadstand is None or meting_tijd is None:
        return anker
    if anker is not None and _utc(meting_tijd) <= _utc(anker.tijd):
        return anker
    teller = teller_op(metingen, meting_tijd)
    if teller is None:
        teller = teller_nu
    if teller is None:
        return anker
    return Anker(laadstand=float(meting_laadstand), tijd=meting_tijd, teller_kwh=teller)


def schat_laadstand(
    anker: Anker | None,
    teller_nu: float | None,
    aangesloten: bool,
    rendement: float,
    capaciteit_kwh: float,
) -> float | None:
    """Geschatte laadstand in %, begrensd op 100.

    Zonder laadkabel geldt de laatste meting.
    """
    if anker is None:
        return None
    if not aangesloten or teller_nu is None:
        return anker.laadstand
    geladen = max(teller_nu - anker.teller_kwh, 0.0)
    return min(100.0, anker.laadstand + geladen * rendement / capaciteit_kwh * 100)


def is_verouderd(meting_tijd: datetime | None, nu: datetime, max_leeftijd: timedelta) -> bool:
    """Is de laatste echte meting ouder dan `max_leeftijd` (of onbekend)?"""
    if meting_tijd is None:
        return True
    return _utc(nu) - _utc(meting_tijd) > max_leeftijd
