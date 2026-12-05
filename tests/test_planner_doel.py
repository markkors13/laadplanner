"""Unit-tests voor de doelstrategieën van de planner (fase 2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.doelen import DoelBron, Vertrek
from custom_components.laadplanner.planner import (
    Beslissing,
    PlannerConfig,
    PlannerInput,
    Strategie,
    bereken_doelplan,
    plan,
)

AMS = ZoneInfo("Europe/Amsterdam")
CONFIG = PlannerConfig()  # 70 kWh, 11 kW, 90 %, marge 30 min, voorverwarmen 30 min
VERTREK = Vertrek(datetime(2027, 1, 5, 7, 30, tzinfo=AMS), 80, DoelBron.TERUGKEREND)

# 50 % → 80 %: 30 % × 70 / 0,9 = 23,333 kWh → 2,121 uur bij 11 kW.
# Laatste start = 07:30 − 2:07:16 − 0:30 = 04:52:44.
LAATSTE_START = datetime(2027, 1, 5, 4, 52, 44, tzinfo=AMS)


def invoer(
    nu: datetime,
    *,
    laadstand: float | None = 50.0,
    verouderd: bool = False,
    vertrek: Vertrek | None = VERTREK,
    netblok: bool = False,
    nu_maximaal: bool = False,
    aangesloten: bool = True,
) -> PlannerInput:
    return PlannerInput(
        nu=nu,
        laadpaal_beschikbaar=True,
        auto_aangesloten=aangesloten,
        nu_maximaal=nu_maximaal,
        laadstand=laadstand,
        laadstand_verouderd=verouderd,
        vertrek=vertrek,
        netblok_actief=netblok,
    )


# -- doelplan -------------------------------------------------------------


def test_benodigde_energie_en_laatste_start() -> None:
    doelplan = bereken_doelplan(
        datetime(2027, 1, 4, 22, 0, tzinfo=AMS), VERTREK, 50.0, False, CONFIG
    )
    assert doelplan.benodigde_energie_kwh == pytest.approx(23.333, abs=0.001)
    assert doelplan.laatste_start is not None
    assert abs(doelplan.laatste_start - LAATSTE_START) < timedelta(seconds=1)
    assert doelplan.haalbaar
    assert doelplan.verwachte_laadstand == 80.0  # tot het doel, niet verder


def test_doel_al_bereikt_geen_energie() -> None:
    doelplan = bereken_doelplan(
        datetime(2027, 1, 4, 22, 0, tzinfo=AMS), VERTREK, 85.0, False, CONFIG
    )
    assert doelplan.benodigde_energie_kwh == 0
    assert doelplan.laatste_start is None


def test_verouderde_meting_krijgt_tien_procent_toeslag() -> None:
    doelplan = bereken_doelplan(
        datetime(2027, 1, 4, 22, 0, tzinfo=AMS), VERTREK, 50.0, True, CONFIG
    )
    assert doelplan.benodigde_energie_kwh == pytest.approx(25.667, abs=0.001)


def test_onbekende_laadstand_telt_als_leeg() -> None:
    doelplan = bereken_doelplan(
        datetime(2027, 1, 4, 22, 0, tzinfo=AMS), VERTREK, None, False, CONFIG
    )
    assert doelplan.benodigde_energie_kwh == pytest.approx(80 * 0.7 / 0.9, abs=0.001)


def test_laatste_start_over_zomertijdwissel() -> None:
    # Vertrek zo 28 maart 2027 07:00 CEST (05:00 UTC). 50 → 100 % =
    # 38,89 kWh = 3:32:07 laden + 30 min → start 00:57:53 UTC = 01:57:53 CET.
    vertrek = Vertrek(datetime(2027, 3, 28, 7, 0, tzinfo=AMS), 100, DoelBron.TERUGKEREND)
    doelplan = bereken_doelplan(
        datetime(2027, 3, 27, 22, 0, tzinfo=AMS), vertrek, 50.0, False, CONFIG
    )
    assert doelplan.laatste_start is not None
    verwacht = datetime(2027, 3, 28, 0, 57, 53, tzinfo=UTC)
    assert abs(doelplan.laatste_start.astimezone(UTC) - verwacht) < timedelta(seconds=1)
    assert doelplan.laatste_start.utcoffset() == timedelta(hours=1)


def test_onhaalbaar_doel() -> None:
    # Om 06:30 nog 1 uur: 11 × 0,9 / 70 = +14,1 % → 64,1 % < 80 %.
    doelplan = bereken_doelplan(
        datetime(2027, 1, 5, 6, 30, tzinfo=AMS), VERTREK, 50.0, False, CONFIG
    )
    assert not doelplan.haalbaar
    assert doelplan.verwachte_laadstand == pytest.approx(64.1, abs=0.1)


# -- strategieën ----------------------------------------------------------


def test_zon_voor_laatste_start() -> None:
    beslissing = plan(invoer(datetime(2027, 1, 4, 22, 0, tzinfo=AMS)), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert "netladen vanaf morgen 04:52" in beslissing.reden
    assert beslissing.doelplan is not None


def test_doel_vanaf_laatste_start() -> None:
    beslissing = plan(invoer(LAATSTE_START + timedelta(seconds=1)), None, CONFIG)
    assert beslissing.strategie is Strategie.DOEL
    assert "80% om 07:30" in beslissing.reden


def test_doel_bereikt_terug_naar_zon() -> None:
    beslissing = plan(
        invoer(datetime(2027, 1, 5, 6, 0, tzinfo=AMS), laadstand=80.0), None, CONFIG
    )
    assert beslissing.strategie is Strategie.ZON


def test_onhaalbaar_doel_direct_doel_met_reden() -> None:
    beslissing = plan(invoer(datetime(2027, 1, 5, 6, 30, tzinfo=AMS)), None, CONFIG)
    assert beslissing.strategie is Strategie.DOEL
    assert "niet haalbaar" in beslissing.reden
    assert "64%" in beslissing.reden


def test_voorverwarmen_in_venster() -> None:
    beslissing = plan(
        invoer(datetime(2027, 1, 5, 7, 5, tzinfo=AMS), laadstand=85.0), None, CONFIG
    )
    assert beslissing.strategie is Strategie.VOORVERWARMEN


def test_voorverwarmen_niet_voor_venster() -> None:
    beslissing = plan(
        invoer(datetime(2027, 1, 5, 6, 55, tzinfo=AMS), laadstand=85.0), None, CONFIG
    )
    assert beslissing.strategie is Strategie.ZON


def test_voorverwarmen_uit_bij_nul_minuten() -> None:
    config = PlannerConfig(voorverwarmen=timedelta(0))
    beslissing = plan(
        invoer(datetime(2027, 1, 5, 7, 5, tzinfo=AMS), laadstand=85.0), None, config
    )
    assert beslissing.strategie is Strategie.ZON


def test_doel_gaat_voor_voorverwarmen() -> None:
    beslissing = plan(invoer(datetime(2027, 1, 5, 7, 5, tzinfo=AMS)), None, CONFIG)
    assert beslissing.strategie is Strategie.DOEL


def test_netblok_alleen_als_doel_energie_nodig_heeft() -> None:
    nu = datetime(2027, 1, 4, 23, 0, tzinfo=AMS)
    assert plan(invoer(nu, netblok=True), None, CONFIG).strategie is Strategie.NETBLOK
    assert (
        plan(invoer(nu, netblok=True, laadstand=85.0), None, CONFIG).strategie
        is Strategie.ZON
    )
    assert (
        plan(invoer(nu, netblok=True, vertrek=None), None, CONFIG).strategie
        is Strategie.ZON
    )


def test_doel_gaat_voor_netblok() -> None:
    beslissing = plan(invoer(LAATSTE_START + timedelta(minutes=1), netblok=True), None, CONFIG)
    assert beslissing.strategie is Strategie.DOEL


def test_nu_maximaal_gaat_voor_doel() -> None:
    beslissing = plan(
        invoer(LAATSTE_START + timedelta(minutes=1), nu_maximaal=True), None, CONFIG
    )
    assert beslissing.strategie is Strategie.NU_MAXIMAAL


def test_zonder_vertrek_gewoon_zon() -> None:
    beslissing = plan(invoer(datetime(2027, 1, 4, 22, 0, tzinfo=AMS), vertrek=None), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert beslissing.doelplan is None


# -- hysterese met echte strategieën --------------------------------------


def test_hysterese_houdt_doel_vast_na_bereiken() -> None:
    sinds = datetime(2027, 1, 5, 5, 0, tzinfo=AMS)
    vorige = Beslissing(Strategie.DOEL, "doel", sinds)
    beslissing = plan(
        invoer(sinds + timedelta(minutes=3), laadstand=80.0), vorige, CONFIG
    )
    assert beslissing.strategie is Strategie.DOEL
    assert "Hysterese" in beslissing.reden
    assert beslissing.doelplan is not None
    assert beslissing.doelplan.benodigde_energie_kwh == 0


def test_hysterese_laat_zon_toe_na_vijf_minuten() -> None:
    sinds = datetime(2027, 1, 5, 5, 0, tzinfo=AMS)
    vorige = Beslissing(Strategie.DOEL, "doel", sinds)
    beslissing = plan(
        invoer(sinds + timedelta(minutes=5), laadstand=80.0), vorige, CONFIG
    )
    assert beslissing.strategie is Strategie.ZON


def test_hysterese_vertraagt_netblok_naar_zon() -> None:
    sinds = datetime(2027, 1, 4, 23, 0, tzinfo=AMS)
    vorige = plan(invoer(sinds, netblok=True), None, CONFIG)
    assert vorige.strategie is Strategie.NETBLOK
    beslissing = plan(invoer(sinds + timedelta(minutes=1), netblok=False), vorige, CONFIG)
    assert beslissing.strategie is Strategie.NETBLOK
    assert beslissing.sinds == sinds


def test_doel_boven_laadlimiet_auto() -> None:
    from custom_components.laadplanner.doelen import DoelBron, Vertrek
    from custom_components.laadplanner.planner import PlannerConfig, bereken_doelplan

    nu = datetime(2027, 1, 4, 20, tzinfo=UTC)
    vertrek = Vertrek(nu + timedelta(hours=12), 95, DoelBron.EENMALIG)
    plan_ = bereken_doelplan(nu, vertrek, 80, False, PlannerConfig(), laadlimiet=90)
    assert plan_.effectief_doel == 90
    assert plan_.benodigde_energie_kwh == pytest.approx(10 / 100 * 70 / 0.9, abs=0.01)
    assert plan_.verwachte_laadstand == 90
    assert plan_.haalbaar
    # Al boven de limiet: niets nodig, verwacht blijft de huidige stand.
    hoog = bereken_doelplan(nu, vertrek, 92, False, PlannerConfig(), laadlimiet=90)
    assert hoog.benodigde_energie_kwh == 0 and hoog.verwachte_laadstand == 92


def test_verwacht_bij_vertrek_met_zon_boven_doel() -> None:
    from custom_components.laadplanner.zonprognose import Periode

    nu = datetime(2027, 6, 1, 6, tzinfo=UTC)
    vertrek = Vertrek(datetime(2027, 6, 2, 7, 30, tzinfo=AMS), 80, DoelBron.TERUGKEREND)
    # 10–14 UTC 9 kW: 8,6 kW overschot × 4 h = 34,4 kWh × 0,9 / 70 = 44,2 %.
    zon = (Periode(datetime(2027, 6, 1, 10, tzinfo=UTC), timedelta(hours=4), 9.0),)
    vrij = bereken_doelplan(nu, vertrek, 50, False, CONFIG, zon_perioden=zon)
    assert vrij.verwachte_laadstand == pytest.approx(94.2, abs=0.1)
    assert vrij.haalbaar
    begrensd = bereken_doelplan(nu, vertrek, 50, False, CONFIG, zon, laadlimiet=90)
    assert begrensd.verwachte_laadstand == 90


def test_reden_noemt_de_dag_van_netladen() -> None:
    # Zaterdagmiddag, vertrek maandag 07:30: netladen pas maandagochtend.
    vertrek = Vertrek(datetime(2027, 1, 4, 7, 30, tzinfo=AMS), 80, DoelBron.TERUGKEREND)
    nu = datetime(2027, 1, 2, 15, 0, tzinfo=AMS)
    beslissing = plan(invoer(nu, vertrek=vertrek), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert "netladen vanaf ma 04:52" in beslissing.reden


def test_reden_noemt_datum_na_een_week() -> None:
    vertrek = Vertrek(datetime(2027, 1, 14, 7, 30, tzinfo=AMS), 80, DoelBron.EENMALIG)
    nu = datetime(2027, 1, 4, 12, 0, tzinfo=AMS)
    beslissing = plan(invoer(nu, vertrek=vertrek), None, CONFIG)
    assert "netladen vanaf do 14 jan 04:52" in beslissing.reden
