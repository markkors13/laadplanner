"""Unit-tests voor plannen op dynamische stroomprijzen."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from zoneinfo import ZoneInfo

from custom_components.laadplanner.actuator import gewenste_instellingen
from custom_components.laadplanner.const import PEBLAR_MODUS_STANDAARD
from custom_components.laadplanner.doelen import DoelBron, Vertrek
from custom_components.laadplanner.piek import samenvoegen
from custom_components.laadplanner.planner import (
    PlannerConfig,
    PlannerInput,
    Strategie,
    bereken_doelplan,
    plan,
)
from custom_components.laadplanner.zonprognose import Periode
from custom_components.laadplanner.prijzen import (
    Prijs,
    bekend_tot,
    goedkoopste_blokken,
    lees_prijzen,
    prijs_op,
    prijzen_naar_opslag,
)

AMS = ZoneInfo("Europe/Amsterdam")
CONFIG = PlannerConfig()  # 70 kWh, 11 kW, 90 %, marge 30 min

# 50 % → 80 %: 23,333 kWh → 2:07:16 bij 11 kW.
DUUR = timedelta(hours=23.333333 / 11)


def ams(dag: int, uur: int, minuut: int = 0, seconde: int = 0) -> datetime:
    return datetime(2027, 1, dag, uur, minuut, seconde, tzinfo=AMS)


def utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC)


# Ma 4 jan 22:00 t/m di 5 jan 08:00; 's nachts goedkoop, 03–05 het goedkoopst.
UURPRIJZEN = {22: 0.30, 23: 0.29, 0: 0.27, 1: 0.25, 2: 0.22, 3: 0.20, 4: 0.21, 5: 0.26, 6: 0.33, 7: 0.36}


def prijzen(tot_uur: int = 8) -> tuple[Prijs, ...]:
    reeks = []
    for uur, prijs in UURPRIJZEN.items():
        start = ams(4, uur) if uur >= 22 else ams(5, uur)
        if uur < 22 and uur >= tot_uur:
            continue
        reeks.append(
            {
                "from": utc(start).isoformat(),
                "till": utc(start + timedelta(hours=1)).isoformat(),
                "price": prijs,
            }
        )
    return lees_prijzen(reeks)


VERTREK = Vertrek(tijd=ams(5, 7, 30), laadstand=80, bron=DoelBron.TERUGKEREND)


def invoer(
    nu: datetime,
    *,
    prijs: tuple[Prijs, ...] | None = None,
    aangesloten: bool = True,
    piek=(),
    laadstand: float = 50.0,
) -> PlannerInput:
    return PlannerInput(
        nu=nu,
        laadpaal_beschikbaar=True,
        auto_aangesloten=aangesloten,
        nu_maximaal=False,
        laadstand=laadstand,
        vertrek=VERTREK,
        piek=samenvoegen(piek),
        prijzen=prijzen() if prijs is None else prijs,
    )


# -- prijzen.py --------------------------------------------------------------


def test_lees_prijzen_frank_formaat_en_rommel() -> None:
    gelezen = lees_prijzen(
        [
            {"from": "2027-01-05T02:00:00+00:00", "till": "2027-01-05T03:00:00+00:00", "price": 0.2},
            {"from": "2027-01-05T01:00:00+00:00", "till": "2027-01-05T02:00:00+00:00", "price": "0.3"},
            {"from": "geen tijd", "till": "2027-01-05T02:00:00+00:00", "price": 0.1},
            {"from": "2027-01-05T03:00:00", "till": "2027-01-05T04:00:00", "price": 0.1},
            {"from": "2027-01-05T04:00:00+00:00", "till": "2027-01-05T05:00:00+00:00", "price": None},
            "onzin",
        ]
    )
    assert [(p.start.hour, p.prijs) for p in gelezen] == [(1, 0.3), (2, 0.2)]
    assert lees_prijzen(None) == ()
    assert lees_prijzen("tekst") == ()


def test_prijs_op_en_bekend_tot() -> None:
    reeks = prijzen()
    assert prijs_op(ams(5, 3, 30), reeks) == 0.20
    assert prijs_op(ams(5, 9), reeks) is None
    assert bekend_tot(ams(4, 22, 15), reeks) == utc(ams(5, 8))
    # Een gat: vanaf het gat is niets bekend.
    zonder_twee = tuple(p for p in reeks if p.start != utc(ams(5, 2)))
    assert bekend_tot(ams(4, 22), zonder_twee) == utc(ams(5, 2))


def test_goedkoopste_blokken() -> None:
    blokken = goedkoopste_blokken(ams(4, 22), ams(5, 7), DUUR, prijzen())
    # 03–05 (0,20 en 0,21) en de rest uit 02–03 (0,22), tegen 03:00 aan:
    # één aaneengesloten blok.
    rest = DUUR - timedelta(hours=2)
    assert blokken == ((utc(ams(5, 3) - rest), utc(ams(5, 5))),)


def test_deelblok_aan_buurblok_ervoor_of_vanaf_begin() -> None:
    # 1,5 uur tussen 00:30 en 04:00: 03–04 (0,20) en 30 min uit 02–03 (0,22),
    # tegen 03:00 aan.
    blokken = goedkoopste_blokken(ams(5, 0, 30), ams(5, 4), timedelta(hours=1, minutes=30), prijzen())
    assert blokken == ((utc(ams(5, 2, 30)), utc(ams(5, 4))),)
    # Alleen 30 min uit 01–02 (0,25), zonder buurblok: vanaf het begin.
    los = goedkoopste_blokken(ams(4, 22), ams(5, 2), timedelta(minutes=30), prijzen())
    assert los == ((utc(ams(5, 1)), utc(ams(5, 1, 30))),)


def test_lopend_deelblok_laadt_door() -> None:
    # Om 02:52 loopt het blok al: het deel blijft vanaf nu, ook als er minder
    # nodig is dan tot 03:00 overblijft (geen pauze tot later in het uur).
    blokken = goedkoopste_blokken(ams(5, 2, 52), ams(5, 7), timedelta(hours=2, minutes=5), prijzen())
    assert blokken == ((utc(ams(5, 2, 52)), utc(ams(5, 2, 57))), (utc(ams(5, 3)), utc(ams(5, 5))))


def test_goedkoopste_blokken_aansluitend_samengevoegd() -> None:
    blokken = goedkoopste_blokken(ams(4, 22), ams(5, 7), timedelta(hours=3), prijzen())
    assert blokken == ((utc(ams(5, 2)), utc(ams(5, 5))),)


def test_goedkoopste_blokken_onbekende_prijzen() -> None:
    # Prijzen tot 05:00, vertrek − marge om 07:00: niet te zeggen wat het goedkoopst is.
    assert goedkoopste_blokken(ams(4, 22), ams(5, 7), DUUR, prijzen(tot_uur=5)) is None
    assert goedkoopste_blokken(ams(4, 22), ams(5, 7), timedelta(0), prijzen()) == ()


def test_goedkoopste_blokken_slaat_piek_over() -> None:
    piek = samenvoegen([(ams(5, 3), ams(5, 4))])
    blokken = goedkoopste_blokken(ams(4, 22), ams(5, 7), timedelta(hours=2), prijzen(), piek)
    # 03–04 valt af: dan 04–05 (0,21) en 02–03 (0,22).
    assert blokken == ((utc(ams(5, 2)), utc(ams(5, 3))), (utc(ams(5, 4)), utc(ams(5, 5))))


def test_goedkoopste_blokken_te_weinig_tijd_geeft_alles() -> None:
    blokken = goedkoopste_blokken(ams(5, 5), ams(5, 7), timedelta(hours=3), prijzen())
    assert blokken == ((utc(ams(5, 5)), utc(ams(5, 7))),)


# -- planner -----------------------------------------------------------------


def test_doelplan_met_prijzen() -> None:
    doelplan = bereken_doelplan(ams(4, 22), VERTREK, 50.0, False, CONFIG, prijzen=prijzen())
    assert doelplan.goedkope_blokken is not None
    start = ams(5, 3) - (DUUR - timedelta(hours=2))
    assert abs(doelplan.goedkope_blokken[0][0] - start) < timedelta(seconds=1)
    assert abs(doelplan.netladen_vanaf(ams(4, 22)) - start) < timedelta(seconds=1)
    # Het vangnet blijft: laatste start = 07:00 − 2:07:16.
    assert abs(doelplan.laatste_start - (ams(5, 7) - DUUR)) < timedelta(seconds=1)
    # In de goedkope blokken haalt de auto het doel al.
    assert doelplan.verwachte_laadstand >= 79.5
    # Midden in een blok: netladen vanaf nu.
    assert doelplan.netladen_vanaf(ams(5, 3, 30)) == ams(5, 3, 30)


def test_doelplan_zonder_prijzen_ongewijzigd() -> None:
    doelplan = bereken_doelplan(ams(4, 22), VERTREK, 50.0, False, CONFIG)
    assert doelplan.goedkope_blokken is None
    assert doelplan.netladen_vanaf(ams(4, 22)) == doelplan.laatste_start


def test_plan_goedkoop_in_goedkoop_blok() -> None:
    # Om 03:30 nog 1,5 uur laden nodig (≈ 66,6 %): 03:30–05:00.
    beslissing = plan(invoer(ams(5, 3, 30), laadstand=80 - 1.5 * 11 * 0.9 / 70 * 100), config=CONFIG)
    assert beslissing.strategie == Strategie.GOEDKOOP
    assert "€ 0,200/kWh" in beslissing.reden
    assert "netladen tot 05:00" in beslissing.reden


def test_plan_zon_buiten_goedkope_blokken() -> None:
    beslissing = plan(invoer(ams(4, 22)), config=CONFIG)
    assert beslissing.strategie == Strategie.ZON
    assert "netladen vanaf morgen 02:52 (goedkoopste uren)" in beslissing.reden
    # Tussen de blokken in: om 02:30 nog 2 uur nodig, dat past in 03–05.
    tussen = invoer(ams(5, 2, 30), laadstand=80 - 2 * 11 * 0.9 / 70 * 100)
    assert plan(tussen, config=CONFIG).strategie == Strategie.ZON


def test_plan_vangnet_na_laatste_start() -> None:
    # Na de laatste start wint Doel, ook als de goedkope uren voorbij zijn.
    assert plan(invoer(ams(5, 5, 30)), config=CONFIG).strategie == Strategie.DOEL


def test_plan_wacht_als_prijzen_niet_tot_vertrek_reiken() -> None:
    beslissing = plan(invoer(ams(4, 22), prijs=prijzen(tot_uur=5)), config=CONFIG)
    assert beslissing.strategie == Strategie.ZON
    assert beslissing.doelplan.goedkope_blokken is None
    assert beslissing.doelplan.wacht_op_prijzen
    assert "(goedkoopste uren)" not in beslissing.reden
    assert "netladen uiterlijk vanaf morgen 04:52" in beslissing.reden
    assert "zodra de prijzen tot vertrek bekend zijn" in beslissing.reden


def test_wacht_op_prijzen_alleen_met_onvolledige_prijzen() -> None:
    def wacht(laadstand: float, reeks: tuple[Prijs, ...]) -> bool:
        return bereken_doelplan(
            ams(4, 22), VERTREK, laadstand, False, CONFIG, prijzen=reeks
        ).wacht_op_prijzen

    assert wacht(50.0, prijzen(tot_uur=5))
    assert not wacht(50.0, prijzen())
    # Geen prijzen (vast tarief): er komt niets om op te wachten.
    assert not wacht(50.0, ())
    # Doel al gehaald: geen netladen, dus ook niet wachten.
    assert not wacht(80.0, prijzen(tot_uur=5))


def test_prijzen_naar_opslag_en_terug() -> None:
    reeks = prijzen()
    nu = ams(5, 2, 30)
    terug = lees_prijzen(prijzen_naar_opslag(reeks, nu))
    # Voorbije uren vallen weg; het lopende uur en alles daarna blijft.
    assert terug == tuple(p for p in reeks if p.einde > utc(nu))
    assert terug[0].start == utc(ams(5, 2))
    assert lees_prijzen(prijzen_naar_opslag(reeks, ams(6, 0))) == ()


def test_plan_goedkoop_alleen_met_auto() -> None:
    beslissing = plan(invoer(ams(5, 3, 30), aangesloten=False), config=CONFIG)
    assert beslissing.strategie == Strategie.ZON


def test_goedkoop_laadt_van_het_net() -> None:
    gewenst = gewenste_instellingen(Strategie.GOEDKOOP, 16)
    assert gewenst is not None
    assert gewenst.modus == PEBLAR_MODUS_STANDAARD


def test_zon_maakt_uren_niet_goedkoper_bij_salderen() -> None:
    # Zon verwacht (5 kW, 00:00–02:00; onrealistisch, maar vóór de laatste
    # start): met salderen kost die zon de uurprijs, dus de goedkope blokken
    # blijven gelijk.
    zon = tuple(
        Periode(utc(ams(5, 0) + timedelta(minutes=30 * i)), timedelta(minutes=30), 5.0)
        for i in range(4)
    )
    met_zon = bereken_doelplan(ams(4, 22), VERTREK, 50.0, False, CONFIG, zon, prijzen=prijzen())
    zonder = bereken_doelplan(ams(4, 22), VERTREK, 50.0, False, CONFIG, prijzen=prijzen())
    assert met_zon.zon_energie_kwh > 0
    assert met_zon.goedkope_blokken == zonder.goedkope_blokken


def test_verloop_volgt_blokken_ongeacht_nu() -> None:
    # 'Nu' valt niet op een kwartier (22:07): het verloop laadt precies in de
    # goedkope blokken, zonder restje via het vangnet vlak voor vertrek.
    from custom_components.laadplanner.verloop import bereken_verloop

    for minuut in (0, 7, 37, 52):
        nu = ams(4, 22, minuut)
        doelplan = bereken_doelplan(nu, VERTREK, 50.0, False, CONFIG, prijzen=prijzen())
        punten = bereken_verloop(
            nu,
            VERTREK.tijd,
            50.0,
            (),
            doelplan.laatste_start,
            80,
            max_laad_kw=CONFIG.max_vermogen_kw,
            rendement=CONFIG.rendement,
            capaciteit_kwh=CONFIG.capaciteit_kwh,
            huisverbruik_kw=CONFIG.huisverbruik_kw,
            min_laad_kw=CONFIG.min_zon_kw,
            netblokken=doelplan.goedkope_blokken,
            deadline=VERTREK.tijd - CONFIG.marge,
        )
        laden = [p.tijd for p in punten if p.net_kw > 0]
        blok_start, blok_einde = doelplan.goedkope_blokken[0]
        assert len(doelplan.goedkope_blokken) == 1
        assert all(blok_start <= t < blok_einde for t in laden), minuut
        assert punten[-1].laadstand == pytest.approx(80.0, abs=0.05), minuut
