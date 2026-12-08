"""Laaddoelen en het bepalen van het eerstvolgende vertrek.

Pure Python zonder Home Assistant. Vertrektijden zijn lokale kloktijden
die per datum worden omgerekend, zodat een zomertijdwissel klopt.
Vergelijkingen gebeuren in UTC.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from enum import StrEnum
from typing import Any


class DoelBron(StrEnum):
    """Waar een vertrek vandaan komt."""

    TERUGKEREND = "terugkerend"
    EENMALIG = "eenmalig"


DAGNAMEN = ("ma", "di", "wo", "do", "vr", "za", "zo")


def dagen_label(dagen: frozenset[int] | set[int] | tuple[int, ...]) -> str:
    """Korte omschrijving van weekdagen (0 = maandag): "ma–vr", "ma, di, do"."""
    gekozen = sorted(set(dagen))
    if not gekozen:
        return "geen dagen"
    if len(gekozen) == 7:
        return "elke dag"
    # Aaneengesloten reeks van minstens drie dagen als bereik.
    if len(gekozen) >= 3 and gekozen == list(range(gekozen[0], gekozen[-1] + 1)):
        return f"{DAGNAMEN[gekozen[0]]}–{DAGNAMEN[gekozen[-1]]}"
    return ", ".join(DAGNAMEN[dag] for dag in gekozen)


@dataclass(frozen=True, slots=True)
class TerugkerendDoel:
    """Doel dat terugkomt op gekozen weekdagen (0 = maandag … 6 = zondag)."""

    id: str
    dagen: frozenset[int]
    tijd: time
    laadstand: int
    actief: bool = True
    # Laadpaal levert stroom in het venster vóór vertrek (klimaat uit het net).
    voorverwarmen: bool = True

    @property
    def label(self) -> str:
        return dagen_label(self.dagen)

    def naar_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "dagen": sorted(self.dagen),
            "tijd": self.tijd.strftime("%H:%M"),
            "laadstand": self.laadstand,
            "actief": self.actief,
            "voorverwarmen": self.voorverwarmen,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any]) -> TerugkerendDoel | None:
        try:
            dagen = frozenset(int(dag) for dag in data["dagen"])
            if not dagen or not dagen <= set(range(7)):
                return None
            return cls(
                id=str(data["id"]),
                dagen=dagen,
                tijd=time.fromisoformat(data["tijd"]),
                laadstand=int(data["laadstand"]),
                actief=bool(data.get("actief", True)),
                voorverwarmen=bool(data.get("voorverwarmen", True)),
            )
        except (KeyError, TypeError, ValueError):
            return None


# Oude opslag (vóór weekdagkeuze): vast doel voor werkdagen en weekend.
_OUDE_DOELEN = {
    "werkdagen": (frozenset(range(5)), time(7, 30), 65),
    "weekend": (frozenset({5, 6}), time(10, 0), 65),
}


def migreer_oude_doelen(doelen: dict[str, Any]) -> list[TerugkerendDoel]:
    """Zet {"werkdagen": {...}, "weekend": {...}} om naar terugkerende doelen."""
    uitkomst = []
    for sleutel, (dagen, tijd, laadstand) in _OUDE_DOELEN.items():
        oud = doelen.get(sleutel) or {}
        try:
            uitkomst.append(
                TerugkerendDoel(
                    id=sleutel,
                    dagen=dagen,
                    tijd=time.fromisoformat(oud.get("tijd", tijd.isoformat())),
                    laadstand=int(oud.get("laadstand", laadstand)),
                    actief=bool(oud.get("actief", False)),
                )
            )
        except (TypeError, ValueError):
            uitkomst.append(TerugkerendDoel(sleutel, dagen, tijd, laadstand, False))
    return uitkomst


@dataclass(frozen=True, slots=True)
class EenmaligDoel:
    """Los doel op een vast moment, bijv. "zaterdag 300 km"."""

    vertrek: datetime
    laadstand: int
    afstand_km: float | None = None
    voorverwarmen: bool = True

    def naar_dict(self) -> dict[str, Any]:
        return {
            "vertrek": self.vertrek.isoformat(),
            "laadstand": self.laadstand,
            "afstand_km": self.afstand_km,
            "voorverwarmen": self.voorverwarmen,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any]) -> EenmaligDoel | None:
        try:
            vertrek = datetime.fromisoformat(data["vertrek"])
            if vertrek.tzinfo is None:
                return None
            afstand = data.get("afstand_km")
            return cls(
                vertrek=vertrek,
                laadstand=int(data["laadstand"]),
                afstand_km=None if afstand is None else float(afstand),
                voorverwarmen=bool(data.get("voorverwarmen", True)),
            )
        except (KeyError, TypeError, ValueError):
            return None


@dataclass(frozen=True, slots=True)
class Vertrek:
    """Het eerstvolgende vertrek met zijn doel."""

    tijd: datetime
    laadstand: int
    bron: DoelBron
    afstand_km: float | None = None
    # Terugkerend doel: id en dagen ("ma–vr"), voor paneel en sensor.
    doel_id: str | None = None
    dagen: str | None = None
    voorverwarmen: bool = True


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def volgend_vertrek(
    nu: datetime,
    terugkerend: Sequence[TerugkerendDoel],
    eenmalig: Sequence[EenmaligDoel],
    tijdzone: tzinfo,
    horizon_dagen: int = 8,
) -> Vertrek | None:
    """Het eerstvolgende vertrek na `nu`, of None als er geen doel actief is."""
    nu_utc = _utc(nu)
    kandidaten: list[Vertrek] = []

    vandaag = nu.astimezone(tijdzone).date()
    for doel in terugkerend:
        if not doel.actief:
            continue
        for dag in range(horizon_dagen):
            datum = vandaag + timedelta(days=dag)
            if datum.weekday() not in doel.dagen:
                continue
            moment = datetime.combine(datum, doel.tijd, tzinfo=tijdzone)
            if _utc(moment) > nu_utc:
                kandidaten.append(
                    Vertrek(
                        moment,
                        doel.laadstand,
                        DoelBron.TERUGKEREND,
                        doel_id=doel.id,
                        dagen=doel.label,
                        voorverwarmen=doel.voorverwarmen,
                    )
                )
                break

    for doel in eenmalig:
        if _utc(doel.vertrek) > nu_utc:
            kandidaten.append(
                Vertrek(
                    doel.vertrek.astimezone(tijdzone),
                    doel.laadstand,
                    DoelBron.EENMALIG,
                    doel.afstand_km,
                    voorverwarmen=doel.voorverwarmen,
                )
            )

    if not kandidaten:
        return None
    return min(kandidaten, key=lambda vertrek: _utc(vertrek.tijd))


def verwijder_verlopen(nu: datetime, eenmalig: Sequence[EenmaligDoel]) -> list[EenmaligDoel]:
    """Eenmalige doelen waarvan het vertrek nog moet komen, op volgorde."""
    nu_utc = _utc(nu)
    return sorted(
        (doel for doel in eenmalig if _utc(doel.vertrek) > nu_utc),
        key=lambda doel: _utc(doel.vertrek),
    )


def afstand_naar_laadstand(afstand_km: float, bereik_vol_km: float) -> int:
    """Laadstand (%) die nodig is voor `afstand_km`, afgerond naar boven.

    Raises ValueError als het bereik onbekend is of de afstand niet met
    een volle accu te halen is.
    """
    if bereik_vol_km <= 0:
        raise ValueError("Bereik bij volle accu is onbekend")
    if afstand_km <= 0:
        raise ValueError("Afstand moet groter dan 0 zijn")
    laadstand = -(-afstand_km * 100 // bereik_vol_km)  # naar boven afronden
    if laadstand > 100:
        raise ValueError(
            f"{afstand_km:.0f} km is meer dan het bereik met volle accu "
            f"({bereik_vol_km:.0f} km)"
        )
    return int(laadstand)
