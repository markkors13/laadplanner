"""Planner: kiest per cyclus precies één laadstrategie.

Pure Python zonder afhankelijkheid van Home Assistant, zodat alles
unit-testbaar is. Fase 1 kent de strategieën Nu maximaal en Zon; Doel,
Voorverwarmen en Netblok volgen in fase 2.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum


class Strategie(StrEnum):
    """Laadstrategie. De waarde is de state van de strategie-sensor."""

    NU_MAXIMAAL = "nu_maximaal"
    ZON = "zon"
    ONBEKEND = "onbekend"


# Strategieën die de gebruiker zelf aan- of uitzet. Een wissel van of naar
# zo'n strategie gaat direct, zonder hysterese.
HANDMATIGE_STRATEGIEEN: frozenset[Strategie] = frozenset({Strategie.NU_MAXIMAAL})


@dataclass(frozen=True, slots=True)
class PlannerInput:
    """Alles wat de planner over het moment moet weten."""

    nu: datetime
    laadpaal_beschikbaar: bool
    auto_aangesloten: bool
    nu_maximaal: bool


@dataclass(frozen=True, slots=True)
class PlannerConfig:
    """Instellingen van de planner."""

    hysterese: timedelta = timedelta(minutes=5)


@dataclass(frozen=True, slots=True)
class Beslissing:
    """Uitkomst van de planner."""

    strategie: Strategie
    reden: str
    sinds: datetime


def _controleer_tijd(moment: datetime) -> None:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")


def _kandidaat(invoer: PlannerInput) -> tuple[Strategie, str]:
    """Voorrangsregels: de eerste regel die geldt wint."""
    if not invoer.laadpaal_beschikbaar:
        return Strategie.ONBEKEND, "Laadpaal niet bereikbaar"
    if invoer.nu_maximaal:
        if invoer.auto_aangesloten:
            return Strategie.NU_MAXIMAAL, "Nu maximaal laden staat aan"
        return Strategie.NU_MAXIMAAL, "Nu maximaal laden staat aan; wacht op de auto"
    if invoer.auto_aangesloten:
        return Strategie.ZON, "Laden op zonne-overschot"
    return Strategie.ZON, "Geen auto aangesloten; laadpaal staat klaar op zon"


def pas_hysterese_toe(
    kandidaat: Beslissing,
    vorige: Beslissing | None,
    nu: datetime,
    hysterese: timedelta,
    handmatig: frozenset[Strategie] = HANDMATIGE_STRATEGIEEN,
) -> Beslissing:
    """Houd een strategie minimaal `hysterese` vast om pendelen te voorkomen.

    Geen hysterese bij: de eerste beslissing, een wissel van of naar
    Onbekend, en een wissel van of naar een handmatige strategie.
    De verstreken tijd wordt in UTC berekend, zodat een zomertijdwissel
    geen verschil maakt.
    """
    if vorige is None:
        return kandidaat
    if kandidaat.strategie == vorige.strategie:
        return replace(kandidaat, sinds=vorige.sinds)
    vrij = {Strategie.ONBEKEND, *handmatig}
    if kandidaat.strategie in vrij or vorige.strategie in vrij:
        return kandidaat

    verstreken = nu.astimezone(UTC) - vorige.sinds.astimezone(UTC)
    if verstreken >= hysterese:
        return kandidaat
    rest = int((hysterese - verstreken).total_seconds())
    return replace(
        vorige,
        reden=(
            f"Hysterese: {vorige.strategie.value} blijft nog {rest} s staan "
            f"(daarna {kandidaat.strategie.value})"
        ),
    )


def plan(
    invoer: PlannerInput,
    vorige: Beslissing | None = None,
    config: PlannerConfig | None = None,
) -> Beslissing:
    """Kies de strategie voor dit moment."""
    config = config or PlannerConfig()
    _controleer_tijd(invoer.nu)
    if vorige is not None:
        _controleer_tijd(vorige.sinds)

    strategie, reden = _kandidaat(invoer)
    kandidaat = Beslissing(strategie=strategie, reden=reden, sinds=invoer.nu)
    return pas_hysterese_toe(kandidaat, vorige, invoer.nu, config.hysterese)
