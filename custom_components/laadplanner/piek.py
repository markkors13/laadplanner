"""Piekuren op het net: blokken waarin de auto liever niet van het net laadt.

Pure Python zonder Home Assistant. Een blok is een (start, einde)-paar van
timezone-aware tijden; intern rekent alles in UTC. De blokken komen uit een
schedule-helper (`schedule.get_schedule`) en worden per datum omgerekend,
zodat een zomertijdwissel klopt.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from typing import Any

type Blok = tuple[datetime, datetime]

WEEKDAGEN = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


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


def _klok(waarde: Any) -> time | None:
    """Tijd uit het schema: `time`, of tekst als "16:00:00" of "24:00:00"."""
    if isinstance(waarde, time):
        return waarde
    if isinstance(waarde, str):
        if waarde.startswith("24:"):
            return time.max
        try:
            return time.fromisoformat(waarde)
        except ValueError:
            return None
    return None


def _moment(datum: date, klok: time, tijdzone: tzinfo) -> datetime:
    if klok == time.max:
        return datetime.combine(datum + timedelta(days=1), time(0), tzinfo=tijdzone)
    return datetime.combine(datum, klok, tzinfo=tijdzone)


def blokken_uit_schema(
    schema: Mapping[str, Any],
    nu: datetime,
    tijdzone: tzinfo,
    dagen: int = 9,
) -> tuple[Blok, ...]:
    """Piekblokken vanaf gisteren tot `dagen` vooruit uit een weekschema.

    `schema` is het antwoord van `schedule.get_schedule` voor één entiteit:
    {"monday": [{"from": "16:00:00", "to": "21:00:00"}], ...}.
    """
    vandaag = nu.astimezone(tijdzone).date()
    blokken: list[Blok] = []
    for verschuiving in range(-1, dagen):
        datum = vandaag + timedelta(days=verschuiving)
        for item in schema.get(WEEKDAGEN[datum.weekday()]) or []:
            van = _klok(item.get("from"))
            tot = _klok(item.get("to"))
            if van is None or tot is None:
                continue
            start = _moment(datum, van, tijdzone)
            einde = _moment(datum, tot, tijdzone)
            if einde > start:
                blokken.append((start, einde))
    return samenvoegen(blokken)
