"""Unit-tests voor het verwachte laadverloop."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.laadplanner.verloop import bereken_verloop, zon_overschot
from custom_components.laadplanner.zonprognose import Periode

T = datetime(2027, 6, 1, 8, tzinfo=UTC)
ZON = [Periode(T + timedelta(hours=2), timedelta(hours=2), 5.4)]  # 10–12 UTC
ARGS = {
    "max_laad_kw": 11.0,
    "rendement": 1.0,
    "capaciteit_kwh": 100.0,
    "huisverbruik_kw": 0.4,
    "min_laad_kw": 1.4,
}


def test_zon_overschot() -> None:
    assert zon_overschot(ZON, T + timedelta(hours=3), 0.4, 1.4, 11) == 5.0
    assert zon_overschot(ZON, T + timedelta(hours=3), 0.4, 1.4, 3.7) == 3.7
    assert zon_overschot(ZON, T, 0.4, 1.4, 11) == 0
    assert zon_overschot(ZON, T + timedelta(hours=3), 4.5, 1.4, 11) == 0


def test_verloop_zon_dan_net_tot_doel() -> None:
    punten = bereken_verloop(
        T, T + timedelta(hours=6), 40, ZON, T + timedelta(hours=5), 60, **ARGS
    )
    assert punten[0].tijd == T and punten[-1].tijd == T + timedelta(hours=6)
    assert len(punten) == 25
    na_zon = next(p for p in punten if p.tijd == T + timedelta(hours=4))
    assert na_zon.laadstand == pytest.approx(50)  # 2 h × 5 kW = 10 kWh = 10 %
    net = [p for p in punten if p.net_kw > 0]
    assert net[0].tijd == T + timedelta(hours=5)
    # 10 % = 10 kWh bij 11 kW ≈ 55 min: daarna geen netladen meer.
    assert all(p.tijd < T + timedelta(hours=6) for p in net)
    assert punten[-1].laadstand == pytest.approx(60, abs=1.0)


def test_verloop_stopt_bij_limiet() -> None:
    punten = bereken_verloop(T, T + timedelta(hours=4), 88, ZON, T, 95, limiet=90, **ARGS)
    assert max(p.laadstand for p in punten) == 90
    assert punten[-1].zon_kw == 0 and punten[-1].net_kw == 0
    # Boven de limiet begonnen: niet naar beneden afronden.
    hoog = bereken_verloop(T, T + timedelta(hours=1), 95, ZON, None, None, limiet=90, **ARGS)
    assert hoog[-1].laadstand == 95


def test_verloop_laatste_stap_kort() -> None:
    punten = bereken_verloop(T, T + timedelta(minutes=40), 50, (), None, None, **ARGS)
    assert [p.tijd - T for p in punten] == [
        timedelta(0), timedelta(minutes=15), timedelta(minutes=30), timedelta(minutes=40)
    ]


def test_verloop_netladen_precies_tot_doel() -> None:
    # 10 kWh bij 11 kW is 54,5 min: de stap waarin het doel valt schiet niet door.
    punten = bereken_verloop(T, T + timedelta(hours=2), 50, (), T, 60, **ARGS)
    assert punten[-1].laadstand == 60
    assert max(p.laadstand for p in punten) == 60


def test_verloop_zon_ook_boven_doel() -> None:
    punten = bereken_verloop(T, T + timedelta(hours=6), 58, ZON, None, 60, **ARGS)
    assert punten[-1].laadstand == pytest.approx(68)  # 2 h × 5 kW, doel 60 telt niet


def test_verloop_geen_los_blok_door_afgeronde_laadstand() -> None:
    """Het paneel krijgt de laadstand op 0,1 % afgerond; de goedkope blokken zijn
    op de onafgeronde stand berekend. Het restje mag geen netladen op de laatste
    start opleveren (dat viel in een duur uur vlak voor vertrek)."""
    blok = (T + timedelta(hours=1), T + timedelta(hours=1, minutes=60 * 6 / 11))
    laatste = T + timedelta(hours=8)
    # Blok berekend voor 74,04 % → 80 %; paneel rekent met 74,0 %.
    punten = bereken_verloop(
        T, T + timedelta(hours=9), 74.0, [], laatste, 80,
        netblokken=[(blok[0], blok[0] + (blok[1] - blok[0]) * (5.96 / 6))], **ARGS,
    )
    assert not [p for p in punten if p.tijd >= laatste and p.net_kw > 0]
    assert punten[-1].laadstand == pytest.approx(80, abs=0.1)
