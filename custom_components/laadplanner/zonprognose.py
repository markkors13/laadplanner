"""Verwachte zonne-energie voor de auto tot vertrek, uit de Solcast-voorspelling.

Pure Python zonder Home Assistant.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

# Lengte van een Solcast-periode als die niet uit de reeks volgt.
STANDAARD_PERIODE = timedelta(minutes=30)

SCHATTINGEN = ("pv_estimate10", "pv_estimate", "pv_estimate90")


@dataclass(frozen=True, slots=True)
class Periode:
    """Gemiddeld PV-vermogen (kW) vanaf `start`, voor `duur`."""

    start: datetime
    duur: timedelta
    kw: float

    @property
    def einde(self) -> datetime:
        return self.start + self.duur


def _tijd(waarde: Any) -> datetime | None:
    if isinstance(waarde, datetime):
        moment = waarde
    elif isinstance(waarde, str):
        try:
            moment = datetime.fromisoformat(waarde)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(UTC)


def lees_perioden(
    reeksen: Iterable[Sequence[Mapping[str, Any]] | None], schatting: str
) -> list[Periode]:
    """Zet `detailedForecast`-attributen (vandaag, morgen, …) om naar perioden.

    Dubbele starttijden tellen één keer; de duur volgt uit de afstand tot de
    volgende periode (standaard 30 min).
    """
    punten: dict[datetime, float] = {}
    for reeks in reeksen:
        for item in reeks or ():
            if not isinstance(item, Mapping):
                continue
            start = _tijd(item.get("period_start"))
            waarde = item.get(schatting, item.get("pv_estimate"))
            if start is None or waarde is None:
                continue
            try:
                punten[start] = max(float(waarde), 0.0)
            except (TypeError, ValueError):
                continue
    starts = sorted(punten)
    perioden = []
    for i, start in enumerate(starts):
        duur = STANDAARD_PERIODE
        if i + 1 < len(starts) and starts[i + 1] - start <= STANDAARD_PERIODE:
            duur = starts[i + 1] - start
        perioden.append(Periode(start, duur, punten[start]))
    return perioden


def verwachte_zonne_energie(
    perioden: Sequence[Periode],
    van: datetime,
    tot: datetime,
    huisverbruik_kw: float,
    min_laad_kw: float,
    max_laad_kw: float,
) -> float:
    """kWh zon die de auto tussen `van` en `tot` kan opnemen.

    Per periode: overschot = PV − huisverbruik. Onder het minimale laadvermogen
    laadt de auto niet op zon; boven het maximum niet meer dan het maximum.
    """
    van, tot = van.astimezone(UTC), tot.astimezone(UTC)
    if tot <= van:
        return 0.0
    totaal = 0.0
    for periode in perioden:
        begin = max(periode.start, van)
        einde = min(periode.einde, tot)
        if einde <= begin:
            continue
        overschot = periode.kw - huisverbruik_kw
        if overschot < min_laad_kw:
            continue
        uren = (einde - begin).total_seconds() / 3600
        totaal += min(overschot, max_laad_kw) * uren
    return totaal
