"""Verwacht laadverloop tot vertrek, voor de grafiek in het paneel.

Pure Python zonder Home Assistant. Simuleert in stappen: zon-overschot zolang
de auto onder zijn laadlimiet zit (ook boven het doel), vanaf de laatste
starttijd aangevuld van het net tot precies het doel, en nooit boven de
laadlimiet van de auto. In piekuren pauzeert het netladen, behalve als de
tijd buiten de piek tot de deadline niet meer genoeg is (zoals de planner).
Met dynamische prijzen laadt het net ook al in de gekozen goedkope blokken.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from .piek import Blok, piek_einde, vrije_tijd
from .zonprognose import Periode

# Zo dicht onder het doel telt als gehaald. Het paneel krijgt de laadstand
# afgerond op 0,1 %, terwijl de goedkope blokken op de onafgeronde stand zijn
# berekend; zonder deze marge tekent de grafiek voor dat restje een los blok
# netladen op de laatste starttijd, vaak in een duur uur vlak voor vertrek.
GEHAALD_MARGE = 0.1


@dataclass(frozen=True, slots=True)
class Punt:
    """Begin van een stap: laadstand en het vermogen in die stap (kW)."""

    tijd: datetime
    laadstand: float
    zon_kw: float
    net_kw: float


def zon_overschot(
    perioden: Sequence[Periode],
    moment: datetime,
    huisverbruik_kw: float,
    min_laad_kw: float,
    max_laad_kw: float,
) -> float:
    """Vermogen dat de auto op `moment` uit zon kan laden (kW)."""
    moment = moment.astimezone(UTC)
    for periode in perioden:
        if periode.start <= moment < periode.einde:
            overschot = periode.kw - huisverbruik_kw
            if overschot < min_laad_kw:
                return 0.0
            return min(overschot, max_laad_kw)
    return 0.0


def _net_toegestaan(
    tijd: datetime,
    soc: float,
    doel: float,
    piek: Sequence[Blok],
    deadline: datetime | None,
    max_laad_kw: float,
    rendement: float,
    capaciteit_kwh: float,
) -> bool:
    """Buiten de piek altijd; in de piek alleen als het anders niet op tijd lukt."""
    if not piek or piek_einde(tijd, piek) is None:
        return True
    if deadline is None:
        return False
    nodig_kwh = (doel - soc) / 100 * capaciteit_kwh / rendement
    vrij_uur = vrije_tijd(tijd, deadline, piek).total_seconds() / 3600
    return vrij_uur * max_laad_kw < nodig_kwh - 0.01


def bereken_verloop(
    nu: datetime,
    tot: datetime,
    laadstand: float,
    perioden: Sequence[Periode],
    laatste_start: datetime | None,
    doel: float | None,
    *,
    max_laad_kw: float,
    rendement: float,
    capaciteit_kwh: float,
    huisverbruik_kw: float,
    min_laad_kw: float,
    limiet: float = 100.0,
    stap: timedelta = timedelta(minutes=15),
    piek: Sequence[Blok] = (),
    deadline: datetime | None = None,
    netblokken: Sequence[Blok] = (),
) -> list[Punt]:
    """Punten van `nu` tot en met `tot`, ervan uitgaand dat de auto aangesloten blijft."""
    tijd = nu.astimezone(UTC)
    eind = tot.astimezone(UTC)
    start_net = None if laatste_start is None else laatste_start.astimezone(UTC)
    soc = min(laadstand, 100.0)
    # Stappen eindigen op de grenzen van netblokken, piek en de laatste start,
    # zodat een blok precies meetelt, waar 'nu' ook valt.
    grenzen = sorted(
        {grens.astimezone(UTC) for blok in (*netblokken, *piek) for grens in blok}
        | ({start_net} if start_net is not None else set())
    )
    punten: list[Punt] = []
    while tijd <= eind:
        zon = net = 0.0
        if soc < limiet:
            zon = zon_overschot(perioden, tijd, huisverbruik_kw, min_laad_kw, max_laad_kw)
            if (
                start_net is not None
                and doel is not None
                and (tijd >= start_net or piek_einde(tijd, netblokken) is not None)
                # Afrondingsresten tellen als gehaald (anders een los kwartiertje).
                and soc < doel - GEHAALD_MARGE
                and _net_toegestaan(
                    tijd, soc, doel, piek, deadline,
                    max_laad_kw, rendement, capaciteit_kwh,
                )
            ):
                net = max_laad_kw - zon
        punten.append(Punt(tijd, round(soc, 2), round(zon, 3), round(net, 3)))
        volgende = min(tijd + stap, max(eind, tijd))
        for grens in grenzen:
            if tijd < grens < volgende:
                volgende = grens
                break
        uren = (volgende - tijd).total_seconds() / 3600
        per_kw = uren * rendement / capaciteit_kwh * 100
        if zon + net > 0:
            voor = soc
            soc += zon * per_kw
            if net > 0 and doel is not None:
                # Netladen stopt halverwege de stap zodra het doel bereikt is.
                soc = min(soc + net * per_kw, max(doel, soc))
            soc = min(soc, max(limiet, voor))
        if uren == 0:
            break
        tijd = volgende
    return punten
