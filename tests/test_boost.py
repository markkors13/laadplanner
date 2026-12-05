"""Unit-tests voor de boost: vol vermogen tot een laadstand, daarna het plan."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from custom_components.laadplanner.actuator import NETLADEN
from custom_components.laadplanner.planner import (
    PlannerConfig,
    PlannerInput,
    Strategie,
    boost_gehaald,
    boost_plafond,
    plan,
)

AMS = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2027, 1, 4, 12, 0, tzinfo=AMS)
CONFIG = PlannerConfig(hysterese=timedelta(minutes=5))


def invoer(
    nu: datetime = T0,
    *,
    aangesloten: bool = True,
    nu_maximaal: bool = False,
    boost_tot: float | None = 80,
    laadstand: float | None = 40,
    laadlimiet: float | None = None,
) -> PlannerInput:
    return PlannerInput(
        nu=nu,
        laadpaal_beschikbaar=True,
        auto_aangesloten=aangesloten,
        nu_maximaal=nu_maximaal,
        boost_tot=boost_tot,
        laadstand=laadstand,
        laadlimiet=laadlimiet,
    )


def test_boost_laadt_van_het_net() -> None:
    beslissing = plan(invoer(), None, CONFIG)
    assert beslissing.strategie is Strategie.BOOST
    assert beslissing.reden == "Boost tot 80%: nu 40%"
    assert Strategie.BOOST in NETLADEN


def test_boost_zonder_auto_wacht() -> None:
    beslissing = plan(invoer(aangesloten=False), None, CONFIG)
    assert beslissing.strategie is Strategie.BOOST
    assert "wacht op de auto" in beslissing.reden


def test_nu_maximaal_gaat_voor_boost() -> None:
    beslissing = plan(invoer(nu_maximaal=True), None, CONFIG)
    assert beslissing.strategie is Strategie.NU_MAXIMAAL


def test_boost_uit_is_zon() -> None:
    beslissing = plan(invoer(boost_tot=None), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON


def test_boost_wissels_zonder_hysterese() -> None:
    vorige = plan(invoer(boost_tot=None), None, CONFIG)
    aan = plan(invoer(T0 + timedelta(seconds=30)), vorige, CONFIG)
    assert aan.strategie is Strategie.BOOST
    uit = plan(invoer(T0 + timedelta(seconds=60), boost_tot=None), aan, CONFIG)
    assert uit.strategie is Strategie.ZON


def test_boost_gehaald() -> None:
    assert not boost_gehaald(79, 80, None)
    assert boost_gehaald(79.6, 80, None)
    assert boost_gehaald(85, 80, None)
    assert not boost_gehaald(None, 80, None)


def test_boost_begrensd_op_laadlimiet() -> None:
    assert boost_plafond(90, 80) == 80
    assert boost_plafond(70, 80) == 70
    assert boost_gehaald(80, 90, 80)
    beslissing = plan(invoer(boost_tot=90, laadlimiet=80), None, CONFIG)
    assert beslissing.reden == "Boost tot 80%: nu 40%"
