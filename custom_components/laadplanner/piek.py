"""Piekuren op het net: blokken waarin de auto liever niet van het net laadt.

Pure Python zonder Home Assistant. Een blok is een (start, einde)-paar van
timezone-aware tijden; intern rekent alles in UTC. De piekuren stel je in
het paneel in als terugkerende blokken (weekdagen, van, tot); die worden per
datum omgerekend, zodat een zomertijdwissel klopt.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta, tzinfo
from typing import Any

from .doelen import dagen_label

type Blok = tuple[datetime, datetime]

def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def samenvoegen(blokken: Iterable[Blok]) -> tuple[Blok, ...]:
    """Op volgorde, in UTC, overlappende en aansluitende blokken samengevoegd."""
    gesorteerd = sorted(
        (_utc(start), _utc(einde)) for start, einde in blokken if _utc(einde) > _utc(start)
    )
    uitkomst: list[Blok] = []
    for start, einde in gesorteerd:
        if uitkomst and start <= uitkomst[-1][1]:
            uitkomst[-1] = (uitkomst[-1][0], max(uitkomst[-1][1], einde))
        else:
            uitkomst.append((start, einde))
    return tuple(uitkomst)


def piek_einde(moment: datetime, blokken: Sequence[Blok]) -> datetime | None:
    """Einde van het piekblok waarin `moment` valt, of None buiten de piek."""
    moment = _utc(moment)
    for start, einde in blokken:
        if start <= moment < einde:
            return einde
    return None


def vrije_tijd(van: datetime, tot: datetime, blokken: Sequence[Blok]) -> timedelta:
    """Tijd tussen `van` en `tot` die niet in een piekblok valt."""
    van, tot = _utc(van), _utc(tot)
    if tot <= van:
        return timedelta(0)
    vrij = tot - van
    for start, einde in blokken:
        overlap = min(einde, tot) - max(start, van)
        if overlap > timedelta(0):
            vrij -= overlap
    return max(vrij, timedelta(0))


def start_voor(eind: datetime, duur: timedelta, blokken: Sequence[Blok]) -> datetime:
    """Laatste start waarna tot `eind` nog `duur` aan tijd buiten de piek overblijft.

    Rekent terug vanaf `eind` en slaat piekblokken over. Het resultaat ligt
    altijd buiten een piekblok (of precies op het einde ervan).
    """
    cursor = _utc(eind)
    rest = max(duur, timedelta(0))
    for start, einde in sorted(blokken, reverse=True):
        if start >= cursor:
            continue
        if einde < cursor:
            vrij = cursor - einde
            if vrij >= rest:
                return cursor - rest
            rest -= vrij
        cursor = start
    return cursor - rest


@dataclass(frozen=True, slots=True)
class PiekInstelling:
    """Terugkerend piekblok: op deze weekdagen (0 = maandag) van `van` tot `tot`.

    Een `tot` op of vóór `van` loopt door tot de volgende dag (22:00–06:00).
    """

    id: str
    dagen: frozenset[int]
    van: time
    tot: time

    @property
    def label(self) -> str:
        return dagen_label(self.dagen)

    def naar_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "dagen": sorted(self.dagen),
            "van": self.van.strftime("%H:%M"),
            "tot": self.tot.strftime("%H:%M"),
        }

    @classmethod
    def van_dict(cls, data: Mapping[str, Any]) -> PiekInstelling | None:
        try:
            dagen = frozenset(int(dag) for dag in data["dagen"])
            if not dagen or not dagen <= set(range(7)):
                return None
            van = time.fromisoformat(data["van"])
            tot = time.fromisoformat(data["tot"])
            if van == tot:
                return None
            return cls(id=str(data["id"]), dagen=dagen, van=van, tot=tot)
        except (KeyError, TypeError, ValueError):
            return None


# Zoals netbeheerders vragen: elke dag 16:00–21:00 zo min mogelijk stroom.
STANDAARD_PIEKUREN = (
    PiekInstelling("avond", frozenset(range(7)), time(16, 0), time(21, 0)),
)


def blokken_uit_instellingen(
    instellingen: Sequence[PiekInstelling],
    nu: datetime,
    tijdzone: tzinfo,
    dagen: int = 9,
) -> tuple[Blok, ...]:
    """Piekblokken vanaf gisteren tot `dagen` vooruit."""
    vandaag = nu.astimezone(tijdzone).date()
    blokken: list[Blok] = []
    for verschuiving in range(-1, dagen):
        datum = vandaag + timedelta(days=verschuiving)
        for instelling in instellingen:
            if datum.weekday() not in instelling.dagen:
                continue
            start = datetime.combine(datum, instelling.van, tzinfo=tijdzone)
            einddatum = datum if instelling.tot > instelling.van else datum + timedelta(days=1)
            einde = datetime.combine(einddatum, instelling.tot, tzinfo=tijdzone)
            blokken.append((start, einde))
    return samenvoegen(blokken)
