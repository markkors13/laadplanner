"""Unit-tests voor de laadstand-schatting met vastgelegde meetreeksen."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.laadplanner.schatting import (
    Anker,
    TellerMeting,
    is_verouderd,
    schat_laadstand,
    teller_op,
    voeg_tellermeting_toe,
    werk_anker_bij,
)

T0 = datetime(2027, 1, 4, 18, 0, tzinfo=UTC)
C = 70.0
ETA = 0.9


def m(minuten: int, kwh: float) -> TellerMeting:
    return TellerMeting(T0 + timedelta(minutes=minuten), kwh)


# Avondsessie: 11 kW, elke 15 min ~2,75 kWh.
REEKS = [m(0, 100.0), m(15, 102.75), m(30, 105.5), m(45, 108.25), m(60, 111.0)]


def test_schatting_zonder_anker() -> None:
    assert schat_laadstand(None, 111.0, True, ETA, C) is None


def test_schatting_telt_geladen_energie() -> None:
    anker = Anker(laadstand=50.0, tijd=T0, teller_kwh=100.0)
    # 11 kWh × 0,9 / 70 × 100 = 14,14 %
    assert schat_laadstand(anker, 111.0, True, ETA, C) == pytest.approx(64.142857)


def test_schatting_begrensd_op_100() -> None:
    anker = Anker(laadstand=95.0, tijd=T0, teller_kwh=100.0)
    assert schat_laadstand(anker, 120.0, True, ETA, C) == 100.0


def test_teller_terug_geeft_geen_negatieve_lading() -> None:
    anker = Anker(laadstand=50.0, tijd=T0, teller_kwh=100.0)
    assert schat_laadstand(anker, 90.0, True, ETA, C) == 50.0


def test_zonder_kabel_laatste_meting() -> None:
    anker = Anker(laadstand=50.0, tijd=T0, teller_kwh=100.0)
    assert schat_laadstand(anker, 111.0, False, ETA, C) == 50.0


def test_teller_op_tussen_metingen() -> None:
    assert teller_op(REEKS, T0 + timedelta(minutes=20)) == 102.75
    assert teller_op(REEKS, T0 + timedelta(minutes=30)) == 105.5
    assert teller_op(REEKS, T0 - timedelta(minutes=5)) == 100.0
    assert teller_op([], T0) is None


def test_eerste_meting_wordt_anker() -> None:
    anker = werk_anker_bij(None, 52.0, T0 + timedelta(minutes=20), REEKS, 111.0)
    assert anker == Anker(52.0, T0 + timedelta(minutes=20), 102.75)


def test_trage_cloudmeting_gebruikt_teller_op_meetmoment() -> None:
    # De meting van 18:30 komt pas om 19:00 binnen; alleen de energie na
    # 18:30 mag nog bij de schatting opgeteld worden.
    anker = werk_anker_bij(None, 60.0, T0 + timedelta(minutes=30), REEKS, 111.0)
    assert anker is not None
    assert anker.teller_kwh == 105.5
    assert schat_laadstand(anker, 111.0, True, ETA, C) == pytest.approx(60 + 5.5 * ETA / C * 100)


def test_oudere_meting_vervangt_anker_niet() -> None:
    anker = Anker(60.0, T0 + timedelta(minutes=30), 105.5)
    assert werk_anker_bij(anker, 55.0, T0 + timedelta(minutes=15), REEKS, 111.0) is anker
    assert werk_anker_bij(anker, 60.0, T0 + timedelta(minutes=30), REEKS, 111.0) is anker


def test_nieuwe_meting_wint_ook_als_lager() -> None:
    anker = Anker(60.0, T0, 100.0)
    nieuw = werk_anker_bij(anker, 58.0, T0 + timedelta(minutes=60), REEKS, 111.0)
    assert nieuw == Anker(58.0, T0 + timedelta(minutes=60), 111.0)


def test_zonder_meting_blijft_anker() -> None:
    anker = Anker(60.0, T0, 100.0)
    assert werk_anker_bij(anker, None, None, REEKS, 111.0) is anker


def test_zonder_teller_geen_nieuw_anker() -> None:
    assert werk_anker_bij(None, 60.0, T0, [], None) is None


def test_tellermetingen_alleen_bij_wijziging() -> None:
    lijst = voeg_tellermeting_toe([], m(0, 100.0), timedelta(hours=12))
    lijst = voeg_tellermeting_toe(lijst, m(1, 100.0), timedelta(hours=12))
    lijst = voeg_tellermeting_toe(lijst, m(2, 100.1), timedelta(hours=12))
    assert lijst == [m(0, 100.0), m(2, 100.1)]


def test_tellermetingen_ruimen_op_maar_houden_een_oude() -> None:
    lijst = [m(0, 100.0), m(60, 101.0), m(120, 102.0)]
    lijst = voeg_tellermeting_toe(lijst, m(200, 103.0), timedelta(minutes=100))
    # Grens = 100 min: de meting van 60 min blijft als laatste vóór de grens.
    assert lijst == [m(60, 101.0), m(120, 102.0), m(200, 103.0)]


def test_verouderd() -> None:
    zes_uur = timedelta(hours=6)
    assert not is_verouderd(T0, T0 + timedelta(hours=5), zes_uur)
    assert is_verouderd(T0, T0 + timedelta(hours=7), zes_uur)
    assert is_verouderd(None, T0, zes_uur)


def test_niet_verouderd_zolang_aangesloten_sinds_meting() -> None:
    zes_uur = timedelta(hours=6)
    later = T0 + timedelta(hours=20)
    # Aangesloten vóór de meting en nog steeds: niet verouderd.
    assert not is_verouderd(T0, later, zes_uur, T0 - timedelta(hours=2))
    # Meting vlak voor het aansluiten (parkeren) telt mee.
    assert not is_verouderd(T0, later, zes_uur, T0 + timedelta(minutes=10))
    # Pas ruim na de meting aangesloten: er kan gereden zijn.
    assert is_verouderd(T0, later, zes_uur, T0 + timedelta(hours=1))
    # Niet aangesloten: gewone leeftijdsgrens.
    assert is_verouderd(T0, later, zes_uur, None)
    assert is_verouderd(None, later, zes_uur, T0)


def test_anker_opslag_heen_en_terug() -> None:
    anker = Anker(52.0, T0, 102.75)
    assert Anker.van_dict(anker.naar_dict()) == anker
    assert Anker.van_dict(None) is None
    assert Anker.van_dict({"tijd": "kapot"}) is None
