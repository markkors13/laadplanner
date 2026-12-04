"""Unit-tests voor de planner (pure functie)."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.planner import (
    Beslissing,
    PlannerConfig,
    PlannerInput,
    Strategie,
    pas_hysterese_toe,
    plan,
)

AMS = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2027, 1, 4, 12, 0, tzinfo=AMS)
CONFIG = PlannerConfig(hysterese=timedelta(minutes=5))


def invoer(
    nu: datetime = T0,
    *,
    beschikbaar: bool = True,
    aangesloten: bool = True,
    nu_maximaal: bool = False,
) -> PlannerInput:
    return PlannerInput(
        nu=nu,
        laadpaal_beschikbaar=beschikbaar,
        auto_aangesloten=aangesloten,
        nu_maximaal=nu_maximaal,
    )


# -- voorrangsregels ----------------------------------------------------


def test_standaard_zon() -> None:
    beslissing = plan(invoer(), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert beslissing.sinds == T0


def test_zon_zonder_auto() -> None:
    beslissing = plan(invoer(aangesloten=False), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert "Geen auto" in beslissing.reden


def test_nu_maximaal_gaat_voor_zon() -> None:
    beslissing = plan(invoer(nu_maximaal=True), None, CONFIG)
    assert beslissing.strategie is Strategie.NU_MAXIMAAL


def test_nu_maximaal_zonder_auto_wacht() -> None:
    beslissing = plan(invoer(nu_maximaal=True, aangesloten=False), None, CONFIG)
    assert beslissing.strategie is Strategie.NU_MAXIMAAL
    assert "wacht op de auto" in beslissing.reden


def test_onbereikbare_laadpaal_gaat_voor_alles() -> None:
    beslissing = plan(invoer(beschikbaar=False, nu_maximaal=True), None, CONFIG)
    assert beslissing.strategie is Strategie.ONBEKEND


# -- wissels en hysterese -------------------------------------------------


def test_nu_maximaal_aan_werkt_direct() -> None:
    vorige = plan(invoer(), None, CONFIG)
    beslissing = plan(invoer(T0 + timedelta(seconds=30), nu_maximaal=True), vorige, CONFIG)
    assert beslissing.strategie is Strategie.NU_MAXIMAAL
    assert beslissing.sinds == T0 + timedelta(seconds=30)


def test_nu_maximaal_uit_werkt_direct() -> None:
    vorige = plan(invoer(nu_maximaal=True), None, CONFIG)
    beslissing = plan(invoer(T0 + timedelta(seconds=30)), vorige, CONFIG)
    assert beslissing.strategie is Strategie.ZON


def test_terug_van_onbekend_werkt_direct() -> None:
    vorige = plan(invoer(beschikbaar=False), None, CONFIG)
    beslissing = plan(invoer(T0 + timedelta(seconds=30)), vorige, CONFIG)
    assert beslissing.strategie is Strategie.ZON


def test_zelfde_strategie_houdt_sinds() -> None:
    vorige = plan(invoer(), None, CONFIG)
    beslissing = plan(invoer(T0 + timedelta(minutes=10)), vorige, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert beslissing.sinds == T0


def _beslissing(strategie: Strategie, sinds: datetime) -> Beslissing:
    return Beslissing(strategie=strategie, reden="test", sinds=sinds)


def test_hysterese_houdt_automatische_wissel_tegen() -> None:
    # Zonder handmatige uitzondering, om het mechanisme zelf te testen:
    # in fase 1 zijn alle wissels handmatig of van/naar Onbekend.
    vorige = _beslissing(Strategie.ZON, T0)
    nu = T0 + timedelta(minutes=4)
    uitkomst = pas_hysterese_toe(
        _beslissing(Strategie.NU_MAXIMAAL, nu),
        vorige,
        nu,
        timedelta(minutes=5),
        handmatig=frozenset(),
    )
    assert uitkomst.strategie is Strategie.ZON
    assert uitkomst.sinds == T0
    assert "nog 60 s" in uitkomst.reden


def test_hysterese_laat_wissel_toe_na_afloop() -> None:
    vorige = _beslissing(Strategie.ZON, T0)
    nu = T0 + timedelta(minutes=5)
    uitkomst = pas_hysterese_toe(
        _beslissing(Strategie.NU_MAXIMAAL, nu),
        vorige,
        nu,
        timedelta(minutes=5),
        handmatig=frozenset(),
    )
    assert uitkomst.strategie is Strategie.NU_MAXIMAAL
    assert uitkomst.sinds == nu


def test_handmatige_strategie_omzeilt_hysterese() -> None:
    vorige = _beslissing(Strategie.ZON, T0)
    nu = T0 + timedelta(minutes=1)
    uitkomst = pas_hysterese_toe(
        _beslissing(Strategie.NU_MAXIMAAL, nu), vorige, nu, timedelta(minutes=5)
    )
    assert uitkomst.strategie is Strategie.NU_MAXIMAAL


# -- tijdzones ------------------------------------------------------------


def test_hysterese_rekent_echte_tijd_over_zomertijdwissel() -> None:
    # 28 maart 2027: om 02:00 CET springt de klok naar 03:00 CEST.
    # Van 01:58 tot 03:01 lokale tijd zijn maar 3 echte minuten verstreken.
    sinds = datetime(2027, 3, 28, 1, 58, tzinfo=AMS)
    nu = datetime(2027, 3, 28, 3, 1, tzinfo=AMS)
    uitkomst = pas_hysterese_toe(
        _beslissing(Strategie.NU_MAXIMAAL, nu),
        _beslissing(Strategie.ZON, sinds),
        nu,
        timedelta(minutes=5),
        handmatig=frozenset(),
    )
    assert uitkomst.strategie is Strategie.ZON
    assert "nog 120 s" in uitkomst.reden


def test_hysterese_rekent_echte_tijd_over_wintertijdwissel() -> None:
    # 31 oktober 2027: om 03:00 CEST gaat de klok terug naar 02:00 CET.
    # 02:58 CEST → 02:01 CET (fold=1) = 3 echte minuten, ook al loopt de klok terug.
    sinds = datetime(2027, 10, 31, 2, 58, tzinfo=AMS)
    nu = datetime(2027, 10, 31, 2, 1, fold=1, tzinfo=AMS)
    uitkomst = pas_hysterese_toe(
        _beslissing(Strategie.NU_MAXIMAAL, nu),
        _beslissing(Strategie.ZON, sinds),
        nu,
        timedelta(minutes=5),
        handmatig=frozenset(),
    )
    assert uitkomst.strategie is Strategie.ZON
    assert "nog 120 s" in uitkomst.reden


def test_naive_tijd_wordt_geweigerd() -> None:
    with pytest.raises(ValueError):
        plan(invoer(datetime(2027, 1, 4, 12, 0)), None, CONFIG)


def test_naive_vorige_tijd_wordt_geweigerd() -> None:
    vorige = _beslissing(Strategie.ZON, datetime(2027, 1, 4, 12, 0))
    with pytest.raises(ValueError):
        plan(invoer(), vorige, CONFIG)
