"""Unit-tests voor piekuren, voorverwarmen per doel en de voorverwarmstroom."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.actuator import gewenste_instellingen
from custom_components.laadplanner.const import PEBLAR_MODUS_STANDAARD, PEBLAR_MODUS_ZON
from custom_components.laadplanner.doelen import (
    DoelBron,
    EenmaligDoel,
    TerugkerendDoel,
    Vertrek,
    volgend_vertrek,
)
from custom_components.laadplanner.piek import (
    STANDAARD_PIEKUREN,
    PiekInstelling,
    blokken_uit_instellingen,
    piek_einde,
    samenvoegen,
    start_voor,
    vrije_tijd,
)
from custom_components.laadplanner.planner import (
    PlannerConfig,
    PlannerInput,
    Strategie,
    bereken_doelplan,
    plan,
)
from custom_components.laadplanner.verloop import bereken_verloop

AMS = ZoneInfo("Europe/Amsterdam")
CONFIG = PlannerConfig()  # 70 kWh, 11 kW, 90 %, marge 30 min, voorverwarmen 30 min


def ams(dag: int, uur: int, minuut: int = 0, maand: int = 1) -> datetime:
    return datetime(2027, maand, dag, uur, minuut, tzinfo=AMS)


def piek(dag: int, van: int = 16, tot: int = 21) -> tuple[datetime, datetime]:
    return (ams(dag, van), ams(dag, tot))


# 50 % → 80 %: 30 % × 70 / 0,9 = 23,333 kWh → 2:07:16 bij 11 kW.
DUUR = timedelta(hours=23.333333 / 11)


def invoer(
    nu: datetime,
    vertrek: Vertrek | None,
    *,
    laadstand: float = 50.0,
    piekblokken: tuple = (),
    netblok: bool = False,
    aangesloten: bool = True,
) -> PlannerInput:
    return PlannerInput(
        nu=nu,
        laadpaal_beschikbaar=True,
        auto_aangesloten=aangesloten,
        nu_maximaal=False,
        laadstand=laadstand,
        vertrek=vertrek,
        netblok_actief=netblok,
        piek=samenvoegen(piekblokken),
    )


# -- piek.py ----------------------------------------------------------------


def test_samenvoegen_overlap_en_aansluitend() -> None:
    blokken = samenvoegen([piek(5, 18, 20), piek(5, 16, 17), piek(5, 17, 18), piek(5, 19, 21)])
    assert blokken == ((ams(5, 16).astimezone(UTC), ams(5, 21).astimezone(UTC)),)


def test_piek_einde() -> None:
    blokken = samenvoegen([piek(5)])
    assert piek_einde(ams(5, 17), blokken) == ams(5, 21)
    assert piek_einde(ams(5, 21), blokken) is None
    assert piek_einde(ams(5, 15, 59), blokken) is None


def test_vrije_tijd() -> None:
    blokken = samenvoegen([piek(5)])
    assert vrije_tijd(ams(5, 15), ams(5, 22), blokken) == timedelta(hours=2)
    assert vrije_tijd(ams(5, 17), ams(5, 20), blokken) == timedelta(0)
    assert vrije_tijd(ams(5, 20), ams(5, 17), blokken) == timedelta(0)


def test_start_voor_slaat_piek_over() -> None:
    eind = ams(5, 21)
    een = samenvoegen([piek(5)])
    assert start_voor(eind, timedelta(hours=2), een) == ams(5, 14)
    assert start_voor(eind, timedelta(hours=2), ()) == ams(5, 19)
    # Twee blokken: 16–17 en 18–20; vrij 20–21 en 17–18.
    twee = samenvoegen([piek(5, 16, 17), piek(5, 18, 20)])
    assert start_voor(eind, timedelta(hours=2), twee) == ams(5, 17)
    assert start_voor(eind, timedelta(hours=2, minutes=30), twee) == ams(5, 15, 30)
    # Eind midden in een piek: de piek tot het eind telt niet.
    assert start_voor(ams(5, 18), timedelta(hours=1), een) == ams(5, 15)


def test_instellingen_naar_blokken() -> None:
    werkdagen = PiekInstelling("ochtend", frozenset(range(5)), time(7), time(9))
    blokken = blokken_uit_instellingen([*STANDAARD_PIEKUREN, werkdagen], ams(4, 12), AMS, dagen=2)
    # Zo 3 jan (gisteren) alleen de avond; ma 4 en di 5 ook de ochtend.
    assert blokken == tuple(
        (start.astimezone(UTC), einde.astimezone(UTC))
        for start, einde in [
            piek(3), (ams(4, 7), ams(4, 9)), piek(4), (ams(5, 7), ams(5, 9)), piek(5),
        ]
    )


def test_blok_over_middernacht() -> None:
    nacht = PiekInstelling("nacht", frozenset({0}), time(22), time(6))
    blokken = blokken_uit_instellingen([nacht], ams(4, 12), AMS, dagen=1)
    assert blokken == ((ams(4, 22).astimezone(UTC), ams(5, 6).astimezone(UTC)),)


def test_blok_zomertijd() -> None:
    # Zondag 28 maart 2027: om 02:00 gaat de klok naar 03:00.
    blok = PiekInstelling("x", frozenset({6}), time(1), time(4))
    blokken = blokken_uit_instellingen([blok], ams(27, 12, maand=3), AMS, dagen=3)
    assert len(blokken) == 1
    start, einde = blokken[0]
    assert einde - start == timedelta(hours=2)


def test_piekinstelling_bewaren() -> None:
    blok = PiekInstelling("a", frozenset({0, 2}), time(7), time(9))
    assert blok.label == "ma, wo"
    assert PiekInstelling.van_dict(blok.naar_dict()) == blok
    assert PiekInstelling.van_dict({"id": "b", "dagen": [], "van": "07:00", "tot": "09:00"}) is None
    assert PiekInstelling.van_dict({"id": "b", "dagen": [1], "van": "07:00", "tot": "07:00"}) is None
    assert PiekInstelling.van_dict({"id": "b", "dagen": [9], "van": "07:00", "tot": "09:00"}) is None


# -- planner: laatste start -------------------------------------------------


def test_laatste_start_schuift_voor_de_piek() -> None:
    vertrek = Vertrek(ams(5, 21, 30), 80, DoelBron.EENMALIG)
    zonder = bereken_doelplan(ams(5, 8), vertrek, 50.0, False, CONFIG)
    met = bereken_doelplan(
        ams(5, 8), vertrek, 50.0, False, CONFIG, piek=samenvoegen([piek(5)])
    )
    assert abs(zonder.laatste_start - (ams(5, 21) - DUUR)) < timedelta(seconds=2)
    assert abs(met.laatste_start - (ams(5, 16) - DUUR)) < timedelta(seconds=2)
    assert met.haalbaar


def test_verwachte_laadstand_haalt_doel_om_de_piek_heen() -> None:
    vertrek = Vertrek(ams(5, 21, 30), 80, DoelBron.EENMALIG)
    doelplan = bereken_doelplan(
        ams(5, 8), vertrek, 50.0, False, CONFIG, piek=samenvoegen([piek(5)])
    )
    assert doelplan.verwachte_laadstand == pytest.approx(80, abs=0.5)


# -- planner: strategie -----------------------------------------------------


def test_piek_pauzeert_netladen_als_doel_na_de_piek_haalbaar_is() -> None:
    vertrek = Vertrek(ams(5, 7, 30), 80, DoelBron.TERUGKEREND)
    beslissing = plan(invoer(ams(4, 17), vertrek, piekblokken=(piek(4),)), None, CONFIG)
    assert beslissing.strategie is Strategie.PIEK
    assert "Piekuren tot 21:00" in beslissing.reden
    assert "blijft haalbaar" in beslissing.reden


def test_piek_laadt_toch_als_het_anders_niet_lukt() -> None:
    vertrek = Vertrek(ams(5, 21, 30), 80, DoelBron.EENMALIG)
    beslissing = plan(invoer(ams(5, 17), vertrek, piekblokken=(piek(5),)), None, CONFIG)
    assert beslissing.strategie is Strategie.DOEL
    assert "piekuren" in beslissing.reden


@pytest.mark.parametrize(("energie_kwh", "strategie"), [(10.0, Strategie.PIEK), (12.0, Strategie.DOEL)])
def test_piek_net_genoeg_of_net_te_weinig_tijd_erna(
    energie_kwh: float, strategie: Strategie
) -> None:
    # Piek 16–20, vertrek 21:30 (marge 30 min): na de piek 1 uur = 11 kWh.
    vertrek = Vertrek(ams(5, 21, 30), 80, DoelBron.EENMALIG)
    laadstand = 80 - energie_kwh * 0.9 / 70 * 100
    beslissing = plan(
        invoer(ams(5, 17), vertrek, laadstand=laadstand, piekblokken=(piek(5, 16, 20),)),
        None,
        CONFIG,
    )
    assert beslissing.strategie is strategie


def test_buiten_de_piek_doel_als_normaal() -> None:
    vertrek = Vertrek(ams(5, 21, 30), 80, DoelBron.EENMALIG)
    # Laatste start ligt rond 13:53; om 14:00 laden, vóór de piek.
    beslissing = plan(invoer(ams(5, 14), vertrek, piekblokken=(piek(5),)), None, CONFIG)
    assert beslissing.strategie is Strategie.DOEL
    eerder = plan(invoer(ams(5, 13), vertrek, piekblokken=(piek(5),)), None, CONFIG)
    assert eerder.strategie is Strategie.ZON


def test_netblok_niet_in_de_piek() -> None:
    vertrek = Vertrek(ams(5, 7, 30), 80, DoelBron.TERUGKEREND)
    in_piek = plan(
        invoer(ams(4, 17), vertrek, piekblokken=(piek(4),), netblok=True), None, CONFIG
    )
    assert in_piek.strategie is Strategie.PIEK
    erbuiten = plan(
        invoer(ams(4, 22), vertrek, piekblokken=(piek(4),), netblok=True), None, CONFIG
    )
    assert erbuiten.strategie is Strategie.NETBLOK


def test_piek_zonder_auto_is_gewoon_zon() -> None:
    vertrek = Vertrek(ams(5, 7, 30), 80, DoelBron.TERUGKEREND)
    beslissing = plan(
        invoer(ams(4, 17), vertrek, piekblokken=(piek(4),), aangesloten=False), None, CONFIG
    )
    assert beslissing.strategie is Strategie.ZON


@pytest.mark.parametrize(("aan", "strategie"), [(True, Strategie.VOORVERWARMEN), (False, Strategie.ZON)])
def test_voorverwarmen_per_doel(aan: bool, strategie: Strategie) -> None:
    vertrek = Vertrek(ams(5, 7, 30), 80, DoelBron.TERUGKEREND, voorverwarmen=aan)
    beslissing = plan(invoer(ams(5, 7, 10), vertrek, laadstand=80.0), None, CONFIG)
    assert beslissing.strategie is strategie


def test_voorverwarmen_mag_in_de_piek() -> None:
    vertrek = Vertrek(ams(5, 17, 30), 80, DoelBron.EENMALIG)
    beslissing = plan(
        invoer(ams(5, 17, 10), vertrek, laadstand=80.0, piekblokken=(piek(5),)), None, CONFIG
    )
    assert beslissing.strategie is Strategie.VOORVERWARMEN


# -- actuator -----------------------------------------------------------------


def test_voorverwarmen_met_lage_stroom() -> None:
    gewenst = gewenste_instellingen(Strategie.VOORVERWARMEN, 16)
    assert gewenst.modus == PEBLAR_MODUS_STANDAARD
    assert gewenst.stroom_a == 6  # vast: ongeveer 4,1 kW op 3 fasen
    # Nooit boven de maximale stroom.
    assert gewenste_instellingen(Strategie.VOORVERWARMEN, 10, 16).stroom_a == 10
    # Doel blijft op de maximale stroom.
    assert gewenste_instellingen(Strategie.DOEL, 16, 6).stroom_a == 16


def test_piek_laadt_alleen_op_zon() -> None:
    gewenst = gewenste_instellingen(Strategie.PIEK, 16, 6)
    assert gewenst.modus == PEBLAR_MODUS_ZON
    assert gewenst.net_doel_w == 0


# -- verloop ------------------------------------------------------------------

T = datetime(2027, 6, 1, 8, tzinfo=UTC)
ARGS = {
    "max_laad_kw": 11.0,
    "rendement": 1.0,
    "capaciteit_kwh": 100.0,
    "huisverbruik_kw": 0.4,
    "min_laad_kw": 1.4,
}
PIEK_VERLOOP = ((T + timedelta(hours=1), T + timedelta(hours=3)),)


def test_verloop_pauzeert_in_de_piek() -> None:
    punten = bereken_verloop(
        T, T + timedelta(hours=6), 40, (), T, 60, **ARGS,
        piek=PIEK_VERLOOP, deadline=T + timedelta(hours=5),
    )
    in_piek = [p for p in punten if T + timedelta(hours=1) <= p.tijd < T + timedelta(hours=3)]
    assert in_piek and all(p.net_kw == 0 for p in in_piek)
    assert punten[-1].laadstand == pytest.approx(60)


def test_verloop_laadt_in_de_piek_als_het_moet() -> None:
    punten = bereken_verloop(
        T, T + timedelta(hours=3), 40, (), T, 60, **ARGS,
        piek=PIEK_VERLOOP, deadline=T + timedelta(hours=2),
    )
    assert any(p.net_kw > 0 for p in punten if p.tijd >= T + timedelta(hours=1))
    assert punten[-1].laadstand == pytest.approx(60)


# -- doelen -------------------------------------------------------------------


def test_doelen_zonder_veld_voorverwarmen_blijven_aan() -> None:
    oud = TerugkerendDoel.van_dict({"id": "a", "dagen": [0], "tijd": "07:30", "laadstand": 80})
    assert oud is not None and oud.voorverwarmen
    eenmalig = EenmaligDoel.van_dict({"vertrek": ams(5, 8).isoformat(), "laadstand": 80})
    assert eenmalig is not None and eenmalig.voorverwarmen


def test_voorverwarmen_bewaard_en_doorgegeven() -> None:
    doel = TerugkerendDoel("a", frozenset({1}), time(7, 30), 80, voorverwarmen=False)
    assert TerugkerendDoel.van_dict(doel.naar_dict()) == doel
    eenmalig = EenmaligDoel(ams(6, 9), 70, voorverwarmen=False)
    assert EenmaligDoel.van_dict(eenmalig.naar_dict()) == eenmalig
    vertrek = volgend_vertrek(ams(4, 12), [doel], [], AMS)  # di 5 jan 07:30
    assert vertrek is not None and vertrek.voorverwarmen is False
    vertrek = volgend_vertrek(ams(5, 12), [], [eenmalig], AMS)
    assert vertrek is not None and vertrek.voorverwarmen is False
