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
    verwijder_verlopen,
    volgend_vertrek,
)

AMS = ZoneInfo("Europe/Amsterdam")
WERK = TerugkerendDoel(actief=True, tijd=time(7, 30), laadstand=65)
WEEKEND = TerugkerendDoel(actief=True, tijd=time(10, 0), laadstand=80)
UIT = TerugkerendDoel(actief=False, tijd=time(7, 30), laadstand=65)

# Maandag 4 januari 2027.
MAANDAG = datetime(2027, 1, 4, 6, 0, tzinfo=AMS)


def test_werkdag_later_vandaag() -> None:
    vertrek = volgend_vertrek(MAANDAG, WERK, WEEKEND, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 4, 7, 30, tzinfo=AMS)
    assert vertrek.laadstand == 65
    assert vertrek.bron is DoelBron.WERKDAGEN


def test_na_vertrektijd_volgende_dag() -> None:
    vertrek = volgend_vertrek(MAANDAG.replace(hour=8), WERK, WEEKEND, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 5, 7, 30, tzinfo=AMS)


def test_precies_op_vertrektijd_telt_als_voorbij() -> None:
    vertrek = volgend_vertrek(MAANDAG.replace(hour=7, minute=30), WERK, WEEKEND, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd.date().day == 5


def test_vrijdagavond_naar_weekend() -> None:
    vrijdag = datetime(2027, 1, 8, 20, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(vrijdag, WERK, WEEKEND, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 9, 10, 0, tzinfo=AMS)
    assert vertrek.bron is DoelBron.WEEKEND
    assert vertrek.laadstand == 80


def test_vrijdagavond_weekend_uit_naar_maandag() -> None:
    vrijdag = datetime(2027, 1, 8, 20, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(vrijdag, WERK, UIT, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd == datetime(2027, 1, 11, 7, 30, tzinfo=AMS)


def test_geen_doelen_actief() -> None:
    assert volgend_vertrek(MAANDAG, UIT, UIT, [], AMS) is None


def test_eenmalig_eerder_dan_terugkerend() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 4, 7, 0, tzinfo=AMS), 90, 300.0)
    vertrek = volgend_vertrek(MAANDAG, WERK, WEEKEND, [eenmalig], AMS)
    assert vertrek is not None
    assert vertrek.bron is DoelBron.EENMALIG
    assert vertrek.laadstand == 90
    assert vertrek.afstand_km == 300.0


def test_eenmalig_later_dan_terugkerend() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 6, 7, 0, tzinfo=AMS), 90)
    vertrek = volgend_vertrek(MAANDAG, WERK, WEEKEND, [eenmalig], AMS)
    assert vertrek is not None
    assert vertrek.bron is DoelBron.WERKDAGEN


def test_eenmalig_in_utc_wordt_lokaal() -> None:
    eenmalig = EenmaligDoel(datetime(2027, 1, 4, 6, 0, tzinfo=UTC), 90)
    vertrek = volgend_vertrek(MAANDAG, UIT, UIT, [eenmalig], AMS)
    assert vertrek is not None
    assert vertrek.tijd.tzinfo == AMS
    assert vertrek.tijd.hour == 7


def test_verlopen_eenmalig_telt_niet() -> None:
    eenmalig = EenmaligDoel(MAANDAG - timedelta(minutes=1), 90)
    assert volgend_vertrek(MAANDAG, UIT, UIT, [eenmalig], AMS) is None


def test_verwijder_verlopen_sorteert() -> None:
    oud = EenmaligDoel(MAANDAG - timedelta(hours=1), 50)
    later = EenmaligDoel(MAANDAG + timedelta(days=2), 70)
    eerder = EenmaligDoel(MAANDAG + timedelta(days=1), 60)
    assert verwijder_verlopen(MAANDAG, [oud, later, eerder]) == [eerder, later]


def test_zomertijd_vertrek_is_lokale_kloktijd() -> None:
    # Zondag 28 maart 2027 springt de klok vooruit; vertrek 10:00 is dan CEST.
    zaterdag = datetime(2027, 3, 27, 12, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(zaterdag, UIT, WEEKEND, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd.hour == 10
    assert vertrek.tijd.astimezone(UTC) == datetime(2027, 3, 28, 8, 0, tzinfo=UTC)


def test_wintertijd_vertrek_is_lokale_kloktijd() -> None:
    zaterdag = datetime(2027, 10, 30, 12, 0, tzinfo=AMS)
    vertrek = volgend_vertrek(zaterdag, UIT, WEEKEND, [], AMS)
    assert vertrek is not None
    assert vertrek.tijd.astimezone(UTC) == datetime(2027, 10, 31, 9, 0, tzinfo=UTC)


def test_naive_tijd_wordt_geweigerd() -> None:
    with pytest.raises(ValueError):
        volgend_vertrek(datetime(2027, 1, 4, 6, 0), WERK, WEEKEND, [], AMS)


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
    assert TerugkerendDoel.van_dict(WERK.naar_dict(), UIT) == WERK


def test_kapotte_opslag_valt_terug_op_standaard() -> None:
    assert TerugkerendDoel.van_dict({"tijd": "geen tijd"}, WERK) == WERK
    assert EenmaligDoel.van_dict({"vertrek": "2027-01-09T09:00:00"}) is None
