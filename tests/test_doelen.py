"""Unit-tests voor het bepalen van het volgende vertrek."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.doelen import (
    DoelBron,
    EenmaligDoel,
    TerugkerendDoel,
    afstand_naar_laadstand,
    dagen_label,
    migreer_oude_doelen,
    verwijder_verlopen,
    volgend_vertrek,
)

AMS = ZoneInfo("Europe/Amsterdam")
WERK = TerugkerendDoel("werk", frozenset(range(5)), time(7, 30), 65)
WEEKEND = TerugkerendDoel("weekend", frozenset({5, 6}), time(10, 0), 80)
WEEKEND_UIT = TerugkerendDoel("weekend", frozenset({5, 6}), time(10, 0), 80, actief=False)

# Maandag 4 januari 2027.
MAANDAG = datetime(2027, 1, 4, 6, 0, tzinfo=AMS)


def test_werkdag_later_vandaag() -> None:
    vertrek = volgend_vertrek(MAANDAG, [WERK, WEEKEND], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 4, 7, 30, tzinfo=AMS)
    assert vertrek.laadstand == 65
    assert vertrek.bron is DoelBron.TERUGKEREND
    assert vertrek.doel_id == "werk"
    assert vertrek.dagen == "ma–vr"


def test_na_vertrektijd_volgende_dag() -> None:
    vertrek = volgend_vertrek(MAANDAG.replace(hour=8), [WERK, WEEKEND], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 5, 7, 30, tzinfo=AMS)


def test_precies_op_vertrektijd_telt_als_voorbij() -> None:
    vertrek = volgend_vertrek(MAANDAG.replace(hour=7, minute=30), [WERK, WEEKEND], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd.date().day == 5


def test_vrijdagavond_naar_weekend() -> None:
    vrijdag = datetime(2027, 1, 8, 20, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(vrijdag, [WERK, WEEKEND], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 9, 10, 0, tzinfo=AMS)
    assert vertrek.doel_id == "weekend"
    assert vertrek.laadstand == 80


def test_vrijdagavond_weekend_uit_naar_maandag() -> None:
    vrijdag = datetime(2027, 1, 8, 20, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(vrijdag, [WERK, WEEKEND_UIT], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 11, 7, 30, tzinfo=AMS)


def test_geen_doelen_actief() -> None:
    assert volgend_vertrek(MAANDAG, [WEEKEND_UIT], [], AMS) is None


def test_eenmalig_eerder_dan_terugkerend() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 4, 7, 0, tzinfo=AMS), 90, 300.0)
    vertrek = volgend_vertrek(MAANDAG, [WERK, WEEKEND], [eenmalig], AMS)
    assert vertrek is not None
    assert vertrek.bron is DoelBron.EENMALIG
    assert vertrek.laadstand == 90
    assert vertrek.afstand_km == 300.0


def test_eenmalig_later_dan_terugkerend() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 6, 7, 0, tzinfo=AMS), 90)
    vertrek = volgend_vertrek(MAANDAG, [WERK, WEEKEND], [eenmalig], AMS)
    assert vertrek is not None
    assert vertrek.bron is DoelBron.TERUGKEREND


def test_eenmalig_in_utc_wordt_lokaal() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 4, 6, 0, tzinfo=UTC), 90)
    vertrek = volgend_vertrek(MAANDAG, [], [eenmalig], AMS)
    assert vertrek is not None
    assert vertrek.tijd.tzinfo == AMS
    assert vertrek.tijd.hour == 7


def test_verlopen_eenmalig_telt_niet() -> None:
    eenmalig = EenmaligDoel(MAANDAG - timedelta(minutes=1), 90)
    assert volgend_vertrek(MAANDAG, [], [eenmalig], AMS) is None


def test_verwijder_verlopen_sorteert() -> None:
    oud = EenmaligDoel(MAANDAG - timedelta(hours=1), 50)
    later = EenmaligDoel(MAANDAG + timedelta(days=2), 70)
    eerder = EenmaligDoel(MAANDAG + timedelta(days=1), 60)
    assert verwijder_verlopen(MAANDAG, [oud, later, eerder]) == [eerder, later]


def test_zomertijd_vertrek_is_lokale_kloktijd() -> None:
    # Zondag 28 maart 2027 springt de klok vooruit; vertrek 10:00 is dan CEST.
    zaterdag = datetime(2027, 3, 27, 12, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(zaterdag, [WEEKEND], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd.hour == 10
    assert vertrek.tijd.astimezone(UTC) == datetime(2027, 3, 28, 8, 0, tzinfo=UTC)


def test_wintertijd_vertrek_is_lokale_kloktijd() -> None:
    zaterdag = datetime(2027, 10, 30, 12, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(zaterdag, [WEEKEND], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd.astimezone(UTC) == datetime(2027, 10, 31, 9, 0, tzinfo=UTC)


def test_naive_tijd_wordt_geweigerd() -> None:
    with pytest.raises(ValueError):
        volgend_vertrek(datetime(2027, 1, 4, 6, 0), [WERK, WEEKEND], [], AMS)


@pytest.mark.parametrize(("km", "verwacht"), [(300, 80), (377.36, 100), (1, 1), (150, 40)])
def test_afstand_naar_laadstand(km: float, verwacht: int) -> None:
    assert afstand_naar_laadstand(km, 377.36) == verwacht


def test_afstand_te_ver() -> None:
    with pytest.raises(ValueError, match="meer dan het bereik"):
        afstand_naar_laadstand(400, 377.36)


def test_afstand_zonder_bereik() -> None:
    with pytest.raises(ValueError, match="onbekend"):
        afstand_naar_laadstand(100, 0)


def test_opslag_heen_en_terug() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 9, 9, 0, tzinfo=AMS), 80, 300.0)
    assert EenmaligDoel.van_dict(eenmalig.naar_dict()) == eenmalig
    assert TerugkerendDoel.van_dict(WERK.naar_dict()) == WERK
    assert TerugkerendDoel.van_dict(WEEKEND_UIT.naar_dict()) == WEEKEND_UIT


def test_kapotte_opslag_wordt_overgeslagen() -> None:
    assert TerugkerendDoel.van_dict({**WERK.naar_dict(), "tijd": "geen tijd"}) is None
    assert TerugkerendDoel.van_dict({**WERK.naar_dict(), "dagen": []}) is None
    assert TerugkerendDoel.van_dict({**WERK.naar_dict(), "dagen": [7]}) is None
    assert EenmaligDoel.van_dict({"vertrek": "2027-01-09T09:00:00"}) is None


# -- weekdagkeuze -----------------------------------------------------------


def test_alleen_gekozen_dagen() -> None:
    # ma, di, do: woensdagochtend is het volgende vertrek donderdag.
    doel = TerugkerendDoel("mdd", frozenset({0, 1, 3}), time(7, 30), 70)
    woensdag = datetime(2027, 1, 6, 6, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(woensdag, [doel], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 7, 7, 30, tzinfo=AMS)
    assert vertrek.dagen == "ma, di, do"


def test_meerdere_doelen_vroegste_wint() -> None:
    vroeg = TerugkerendDoel("vroeg", frozenset({1}), time(6, 0), 90)
    laat = TerugkerendDoel("laat", frozenset({0, 1}), time(9, 0), 60)
    # Maandag 10:00: dinsdag 06:00 (vroeg) gaat voor dinsdag 09:00 (laat).
    vertrek = volgend_vertrek(MAANDAG.replace(hour=10), [laat, vroeg], [], AMS)
    assert vertrek is not None
    assert vertrek.doel_id == "vroeg"
    assert vertrek.laadstand == 90


def test_zelfde_dag_volgende_week() -> None:
    doel = TerugkerendDoel("ma", frozenset({0}), time(7, 30), 70)
    vertrek = volgend_vertrek(MAANDAG.replace(hour=8), [doel], [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 11, 7, 30, tzinfo=AMS)


@pytest.mark.parametrize(
    ("dagen", "label"),
    [
        ({0, 1, 2, 3, 4}, "ma–vr"),
        ({5, 6}, "za, zo"),
        ({0, 1, 3}, "ma, di, do"),
        ({1, 2, 3}, "di–do"),
        (set(range(7)), "elke dag"),
        ({2}, "wo"),
    ],
)
def test_dagen_label(dagen: set[int], label: str) -> None:
    assert dagen_label(dagen) == label


def test_migratie_oude_doelen() -> None:
    oud = {
        "werkdagen": {"actief": True, "tijd": "07:15", "laadstand": 70},
        "weekend": {"actief": False, "tijd": "10:00", "laadstand": 65},
    }
    werk, weekend = migreer_oude_doelen(oud)
    assert werk == TerugkerendDoel("werkdagen", frozenset(range(5)), time(7, 15), 70, True)
    assert weekend == TerugkerendDoel("weekend", frozenset({5, 6}), time(10, 0), 65, False)


def test_migratie_lege_opslag_geeft_uitgeschakelde_doelen() -> None:
    werk, weekend = migreer_oude_doelen({})
    assert not werk.actief and not weekend.actief
    assert werk.tijd == time(7, 30)
