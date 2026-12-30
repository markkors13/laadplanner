from datetime import date

import pytest

from custom_components.laadplanner.sessie import Tarief, tarief_op
from custom_components.laadplanner.configuratie import lees_contract

DYN = {"vanaf": None, "wijze": "dynamisch", "prijs_entiteit": "sensor.x", "opslag": 0, "belasting": 0, "vast_jaar": None}
VAST = {"vanaf": "2027-01-01", "wijze": "vast", "prijs": 0.25, "vast_jaar": None}
SALDEREN = {"vanaf": None, "wijze": "salderen"}
TERUG = {"vanaf": "2027-01-01", "wijze": "vast", "vergoeding": 0.06, "kosten": 0.04}
OUD, NIEUW = date(2026, 12, 31), date(2027, 1, 1)


def _gegevens(stroom, terug=()):
    return {"versie": 1, "tarieven": {"stroom": list(stroom), "teruglevering": list(terug), "gas": [], "water": []}}


def test_dynamisch_met_vast_contract_erna():
    g = _gegevens([DYN, VAST], [SALDEREN, TERUG])
    c = lees_contract(g, OUD)
    assert (c.dynamisch, c.dynamisch_tot) == (True, NIEUW)
    assert c.tarieven == (Tarief(NIEUW, 0.25, 0.06, 0.04),)
    c = lees_contract(g, NIEUW)
    assert (c.dynamisch, c.dynamisch_tot) == (False, None)
    assert tarief_op(c.tarieven, NIEUW).zon_netto == pytest.approx(0.02)


def test_alleen_dynamisch_heeft_geen_einde_en_geen_vaste_tarieven():
    c = lees_contract(_gegevens([DYN]), OUD)
    assert (c.dynamisch, c.dynamisch_tot, c.tarieven) == (True, None, ())


def test_vergoeding_wijzigt_halverwege_het_contract():
    later = {**TERUG, "vanaf": "2027-07-01", "vergoeding": 0.05}
    c = lees_contract(_gegevens([VAST], [TERUG, later]), date(2027, 8, 1))
    assert [t.ingang for t in c.tarieven] == [NIEUW, date(2027, 7, 1)]
    assert tarief_op(c.tarieven, date(2027, 6, 30)).teruglever_vergoeding == 0.06
    assert tarief_op(c.tarieven, date(2027, 7, 1)).teruglever_vergoeding == 0.05


@pytest.mark.parametrize("terug", [[], [SALDEREN]])
def test_salderen_met_vast_tarief(terug):
    c = lees_contract(_gegevens([VAST], terug), NIEUW)
    assert tarief_op(c.tarieven, NIEUW).zon_netto == 0.25


def test_terug_naar_dynamisch():
    weer = {**DYN, "vanaf": "2030-01-01"}
    assert lees_contract(_gegevens([VAST, weer]), date(2029, 1, 1)).dynamisch is False
    c = lees_contract(_gegevens([VAST, weer]), date(2030, 1, 1))
    assert (c.dynamisch, c.dynamisch_tot) == (True, None)


@pytest.mark.parametrize(
    "gegevens",
    [None, {}, "x", {"versie": 2}, {"versie": 1}, _gegevens([]), _gegevens([{"vanaf": None}]), _gegevens([{**VAST, "vanaf": "onzin"}])],
)
def test_onbruikbaar_valt_terug(gegevens):
    assert lees_contract(gegevens, OUD) is None
