"""Dynamische stroomprijzen: de goedkoopste momenten om van het net te laden.

Pure Python zonder Home Assistant. Prijzen komen uit het attribuut `prices`
van een prijssensor (Frank Energie: een lijst met `from`, `till` en `price`).
Alle tijdrekening gebeurt in UTC.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from .piek import Blok, samenvoegen


@dataclass(frozen=True, slots=True)
class Prijs:
    """Prijs per kWh (all-in) van `start` tot `einde` (UTC)."""

    start: datetime
    einde: datetime
    prijs: float


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def _tijd(waarde: Any) -> datetime | None:
    if isinstance(waarde, datetime):
        moment = waarde
    else:
        try:
            moment = datetime.fromisoformat(str(waarde))
        except ValueError:
            return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(UTC)


def lees_prijzen(reeks: Any) -> tuple[Prijs, ...]:
    """Prijzen uit een `prices`-attribuut; onleesbare regels vallen weg."""
    if not isinstance(reeks, Iterable) or isinstance(reeks, (str, bytes)):
        return ()
    prijzen: dict[datetime, Prijs] = {}
    for item in reeks:
        if not isinstance(item, dict):
            continue
        start = _tijd(item.get("from"))
        einde = _tijd(item.get("till"))
        try:
            prijs = float(item.get("price"))
        except (TypeError, ValueError):
            continue
        if start is None or einde is None or einde <= start:
            continue
        prijzen[start] = Prijs(start, einde, prijs)
    return tuple(sorted(prijzen.values(), key=lambda p: p.start))


def prijzen_naar_opslag(prijzen: Sequence[Prijs], nu: datetime) -> list[dict[str, Any]]:
    """Prijzen die nog niet voorbij zijn, in de vorm die `lees_prijzen` leest.

    Zo kent de planner na een herstart de prijzen al voordat de prijssensor
    weer geladen is: day-ahead-prijzen veranderen niet meer.
    """
    nu = _utc(nu)
    return [
        {"from": p.start.isoformat(), "till": p.einde.isoformat(), "price": p.prijs}
        for p in prijzen
        if p.einde > nu
    ]


def prijs_op(moment: datetime, prijzen: Sequence[Prijs]) -> float | None:
    """Prijs op `moment`, of None als die onbekend is."""
    moment = _utc(moment)
    for prijs in prijzen:
        if prijs.start <= moment < prijs.einde:
            return prijs.prijs
    return None


def bekend_tot(van: datetime, prijzen: Sequence[Prijs]) -> datetime:
    """Tot wanneer de prijzen vanaf `van` zonder gat bekend zijn."""
    cursor = _utc(van)
    for prijs in prijzen:
        if prijs.einde <= cursor:
            continue
        if prijs.start > cursor:
            break
        cursor = prijs.einde
    return cursor


def _zonder_piek(start: datetime, einde: datetime, piek: Sequence[Blok]) -> list[Blok]:
    """Het deel van [start, einde) buiten de piekblokken."""
    delen: list[Blok] = [(start, einde)]
    for p_start, p_einde in piek:
        nieuw: list[Blok] = []
        for d_start, d_einde in delen:
            if p_einde <= d_start or p_start >= d_einde:
                nieuw.append((d_start, d_einde))
                continue
            if d_start < p_start:
                nieuw.append((d_start, p_start))
            if p_einde < d_einde:
                nieuw.append((p_einde, d_einde))
        delen = nieuw
    return delen


def goedkoopste_blokken(
    nu: datetime,
    eind: datetime,
    duur: timedelta,
    prijzen: Sequence[Prijs],
    piek: Sequence[Blok] = (),
) -> tuple[Blok, ...] | None:
    """De goedkoopste tijd tussen `nu` en `eind` met samen `duur` laadtijd.

    Piekblokken vallen af. Bij gelijke prijs gaat eerder voor (veiliger).
    Een prijsblok dat maar deels nodig is, komt tegen een gekozen buurblok
    aan, zodat het laden in één keer doorloopt; binnen een prijsblok maakt de
    plek niet uit voor de kosten. Zonder buurblok, of als het blok nu al
    loopt, telt het begin.
    None als de prijzen niet tot `eind` bekend zijn: dan is niet te zeggen
    wat het goedkoopst is. Lukt `duur` niet in de beschikbare tijd, dan komt
    alle beschikbare tijd terug; de planner vangt de rest op met de laatste
    starttijd.
    """
    nu, eind = _utc(nu), _utc(eind)
    if duur <= timedelta(0) or eind <= nu:
        return ()
    if bekend_tot(nu, prijzen) < eind:
        return None

    stukken: list[tuple[float, datetime, datetime]] = []
    for prijs in prijzen:
        start, einde = max(prijs.start, nu), min(prijs.einde, eind)
        if einde <= start:
            continue
        for d_start, d_einde in _zonder_piek(start, einde, piek):
            stukken.append((prijs.prijs, d_start, d_einde))
    stukken.sort(key=lambda s: (s[0], s[1]))

    gekozen: list[Blok] = []
    deel: Blok | None = None
    rest = duur
    for _, start, einde in stukken:
        if rest <= timedelta(0):
            break
        lengte = einde - start
        if lengte > rest:
            deel = (start, einde)
            break
        gekozen.append((start, einde))
        rest -= lengte
    if deel is not None:
        start, einde = deel
        if start > nu and any(b_start == einde for b_start, _ in gekozen):
            # Aansluiten op het blok erna.
            gekozen.append((einde - rest, einde))
        else:
            gekozen.append((start, start + rest))
    return samenvoegen(gekozen)


def in_blok(moment: datetime, blokken: Sequence[Blok]) -> Blok | None:
    """Het blok waarin `moment` valt, of None."""
    moment = _utc(moment)
    for start, einde in blokken:
        if start <= moment < einde:
            return start, einde
    return None
