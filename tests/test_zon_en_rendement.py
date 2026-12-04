"""Unit-tests voor Solcast in de planner en het zelflerende rendement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.doelen import DoelBron, Vertrek
from custom_components.laadplanner.planner import (
    PlannerConfig,
    PlannerInput,
    Strategie,
    bereken_doelplan,
    plan,
)
from custom_components.laadplanner.schatting import Anker, leer_rendement
from custom_components.laadplanner.zonprognose import (
    lees_perioden,
    verwachte_zonne_energie,
)

AMS = ZoneInfo("Europe/Amsterdam")
CONFIG = PlannerConfig(huisverbruik_kw=0.4, min_zon_kw=1.4)


def reeks(dag: datetime, kw: dict[int, float]) -> list[dict]:
    """Half-uurlijkse detailedForecast; kw per heel uur (lokaal), rest 0."""
    uit = []
    for halfuur in range(48):
        start = dag + timedelta(minutes=30 * halfuur)
        waarde = kw.get(start.hour, 0.0)
        uit.append(
            {
                "period_start": start.isoformat(),
                "pv_estimate": waarde,
                "pv_estimate10": waarde / 2,
                "pv_estimate90": waarde * 1.5,
            }
        )
    return uit


DAG = datetime(2027, 6, 1, tzinfo=AMS)
ZONNIG = {h: 6.0 for h in range(10, 16)}  # 10:00–16:00 6 kW
BEWOLKT = {h: 3.0 for h in range(10, 16)}  # 6 h × 2,6 kW = 15,6 kWh


# -- zonprognose ------------------------------------------------------------


def test_lees_perioden_en_schatting() -> None:
    perioden = lees_perioden([reeks(DAG, ZONNIG), None, [{"kapot": 1}]], "pv_estimate")
    assert len(perioden) == 48
    assert perioden[0].duur == timedelta(minutes=30)
    tien = lees_perioden([reeks(DAG, ZONNIG)], "pv_estimate10")
    assert max(p.kw for p in tien) == 3.0


def test_dubbele_perioden_tellen_eenmaal() -> None:
    r = reeks(DAG, ZONNIG)
    assert len(lees_perioden([r, r], "pv_estimate")) == 48


def test_verwachte_zonne_energie() -> None:
    perioden = lees_perioden([reeks(DAG, ZONNIG)], "pv_estimate")
    van = DAG.replace(hour=11)
    tot = DAG.replace(hour=13, minute=15)
    # 2,25 h × (6 − 0,4) kW
    assert verwachte_zonne_energie(perioden, van, tot, 0.4, 1.4, 11) == pytest.approx(
        2.25 * 5.6
    )
    # Begrensd op max laadvermogen.
    assert verwachte_zonne_energie(perioden, van, tot, 0.4, 1.4, 3.7) == pytest.approx(
        2.25 * 3.7
    )
    # Overschot onder het minimum telt niet.
    zwak = lees_perioden([reeks(DAG, {12: 1.6})], "pv_estimate")
    assert verwachte_zonne_energie(zwak, DAG, DAG + timedelta(days=1), 0.4, 1.4, 11) == 0
    assert verwachte_zonne_energie(perioden, tot, van, 0.4, 1.4, 11) == 0


# -- planner met zon ---------------------------------------------------------


def vertrek(uur: int) -> Vertrek:
    return Vertrek(DAG.replace(hour=uur), 80, DoelBron.EENMALIG)


def test_zon_schuift_netladen_op() -> None:
    nu = DAG.replace(hour=8)
    perioden = tuple(lees_perioden([reeks(DAG, BEWOLKT)], "pv_estimate"))
    zonder = bereken_doelplan(nu, vertrek(17), 50, False, CONFIG)
    met = bereken_doelplan(nu, vertrek(17), 50, False, CONFIG, perioden)
    # 30 % van 70 kWh / 0,9 = 23,3 kWh
    assert zonder.benodigde_energie_kwh == pytest.approx(23.333, abs=0.01)
    assert zonder.zon_energie_kwh == 0
    assert met.laatste_start > zonder.laatste_start
    # Controle: zon tot de start + vol vermogen daarna = benodigde energie.
    eind = vertrek(17).tijd - CONFIG.marge
    net = (eind - met.laatste_start).total_seconds() / 3600 * CONFIG.max_vermogen_kw
    assert met.zon_energie_kwh + net == pytest.approx(met.benodigde_energie_kwh, abs=0.1)
    # Netladen begint terwijl de zon nog schijnt (≈15:44): zon daarna telt niet.
    start = met.laatste_start.astimezone(AMS)
    assert (start.hour, start.minute // 10) == (15, 4)
    assert met.zon_energie_kwh < 15.6


def test_zon_alleen_genoeg() -> None:
    nu = DAG.replace(hour=8)
    perioden = tuple(lees_perioden([reeks(DAG, ZONNIG)], "pv_estimate"))
    plan_ = bereken_doelplan(nu, vertrek(17), 75, False, CONFIG, perioden)
    # 5 % = 3,9 kWh, ruim binnen de zon: netladen pas bij vertrek − marge.
    assert plan_.laatste_start == vertrek(17).tijd - CONFIG.marge
    assert plan_.zon_energie_kwh == pytest.approx(plan_.benodigde_energie_kwh)


def test_zon_na_vertrek_telt_niet() -> None:
    nu = DAG.replace(hour=6)
    perioden = tuple(lees_perioden([reeks(DAG, ZONNIG)], "pv_estimate"))
    met = bereken_doelplan(nu, vertrek(9), 50, False, CONFIG, perioden)
    zonder = bereken_doelplan(nu, vertrek(9), 50, False, CONFIG)
    assert met.laatste_start == zonder.laatste_start
    assert met.zon_energie_kwh == 0


def test_te_laat_geen_zonwinst() -> None:
    nu = DAG.replace(hour=14)
    perioden = tuple(lees_perioden([reeks(DAG, ZONNIG)], "pv_estimate"))
    plan_ = bereken_doelplan(nu, vertrek(16), 20, False, CONFIG, perioden)
    assert plan_.laatste_start < nu
    assert plan_.zon_energie_kwh == 0
    assert not plan_.haalbaar


def test_planner_blijft_zon_met_voorspelling() -> None:
    perioden = tuple(lees_perioden([reeks(DAG, ZONNIG)], "pv_estimate"))
    invoer = PlannerInput(
        nu=DAG.replace(hour=11),
        laadpaal_beschikbaar=True,
        auto_aangesloten=True,
        nu_maximaal=False,
        laadstand=50,
        vertrek=vertrek(17),
        zon_perioden=perioden,
    )
    zonder = plan(PlannerInput(**{**_velden(invoer), "zon_perioden": ()}), None, CONFIG)
    met = plan(invoer, None, CONFIG)
    assert zonder.strategie is met.strategie is Strategie.ZON
    assert "netladen vanaf 14:22" in zonder.reden
    # Zon alleen is genoeg: netladen pas bij vertrek − marge.
    assert "netladen vanaf 16:30 (23.3 kWh zon verwacht)" in met.reden

    # Na 14:22 is vol vermogen al nodig; zon komt daar niet bovenop: beide Doel.
    later = {**_velden(invoer), "nu": DAG.replace(hour=14, minute=30)}
    for perioden_ in ((), perioden):
        beslissing = plan(PlannerInput(**{**later, "zon_perioden": perioden_}), None, CONFIG)
        assert beslissing.strategie is Strategie.DOEL


def _velden(invoer: PlannerInput) -> dict:
    return {naam: getattr(invoer, naam) for naam in invoer.__slots__}


# -- zelflerend rendement ---------------------------------------------------

T = datetime(2027, 3, 1, 18, tzinfo=UTC)


def anker(uur: float, laadstand: float, teller: float) -> Anker:
    return Anker(laadstand, T + timedelta(hours=uur), teller)


def test_leren_na_tien_procent() -> None:
    basis = anker(0, 40, 1000)
    # 20 % van 70 kWh = 14 kWh in de accu, 16 kWh geladen: η = 0,875
    stap = leer_rendement(0.90, basis, anker(2, 60, 1016), 70)
    assert stap.meting == pytest.approx(0.875)
    assert stap.nieuw_rendement == pytest.approx(0.8 * 0.90 + 0.2 * 0.875)
    assert stap.nieuwe_basis == anker(2, 60, 1016)


def test_te_klein_verschil_houdt_basis() -> None:
    basis = anker(0, 40, 1000)
    stap = leer_rendement(0.90, basis, anker(1, 45, 1004), 70)
    assert stap.meting is None
    assert stap.nieuwe_basis is basis


def test_eerste_meting_wordt_basis() -> None:
    nieuw = anker(0, 40, 1000)
    stap = leer_rendement(0.90, None, nieuw, 70)
    assert stap.meting is None and stap.nieuwe_basis is nieuw


def test_daling_of_onzin_reset_basis() -> None:
    basis = anker(0, 60, 1000)
    daling = leer_rendement(0.90, basis, anker(1, 55, 1000), 70)
    assert daling.meting is None and daling.nieuwe_basis.laadstand == 55
    # 20 % in de accu maar maar 5 kWh geladen: η 2,8 → onzin.
    onzin = leer_rendement(0.90, anker(0, 40, 1000), anker(1, 60, 1005), 70)
    assert onzin.meting is None and onzin.nieuw_rendement == 0.90


def test_rendement_begrensd() -> None:
    hoog = 0.97
    for i in range(20):
        stap = leer_rendement(hoog, anker(i, 40, 1000), anker(i + 1, 60, 1014.2), 70)
        hoog = stap.nieuw_rendement
    assert hoog == 0.98
