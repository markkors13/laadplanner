"""Unit-tests voor de pure actuator-logica."""

from __future__ import annotations

import pytest

from custom_components.laadplanner.actuator import (
    Aanroep,
    PeblarInstellingen,
    PeblarToestand,
    Rol,
    begrens_stroom,
    benodigde_aanroepen,
    gewenste_instellingen,
)
from custom_components.laadplanner.planner import Strategie

ZON_TOESTAND = PeblarToestand(
    modus="custom_solar", stroom_a=16.0, net_doel_w=0.0, laden_aan=True
)


def test_zon_instellingen() -> None:
    assert gewenste_instellingen(Strategie.ZON, 16) == PeblarInstellingen(
        modus="custom_solar", stroom_a=16.0, net_doel_w=0.0, laden_aan=True
    )


def test_nu_maximaal_instellingen_raken_net_doel_niet() -> None:
    assert gewenste_instellingen(Strategie.NU_MAXIMAAL, 16) == PeblarInstellingen(
        modus="default", stroom_a=16.0, net_doel_w=None, laden_aan=True
    )


@pytest.mark.parametrize(
    "strategie", [Strategie.DOEL, Strategie.VOORVERWARMEN, Strategie.NETBLOK]
)
def test_netstrategieen_laden_op_vol_vermogen(strategie: Strategie) -> None:
    assert gewenste_instellingen(strategie, 16) == gewenste_instellingen(
        Strategie.NU_MAXIMAAL, 16
    )


def test_onbekend_stuurt_niets_aan() -> None:
    assert gewenste_instellingen(Strategie.ONBEKEND, 16) is None


@pytest.mark.parametrize(("invoer", "verwacht"), [(4, 6.0), (6, 6.0), (10, 10.0), (32, 16.0)])
def test_stroom_wordt_begrensd(invoer: float, verwacht: float) -> None:
    assert begrens_stroom(invoer) == verwacht


def test_niets_schrijven_als_alles_klopt() -> None:
    gewenst = gewenste_instellingen(Strategie.ZON, 16)
    assert gewenst is not None
    assert benodigde_aanroepen(gewenst, ZON_TOESTAND) == []


def test_kleine_afwijking_binnen_tolerantie() -> None:
    gewenst = gewenste_instellingen(Strategie.ZON, 16)
    assert gewenst is not None
    toestand = PeblarToestand("custom_solar", 15.8, 0.2, True)
    assert benodigde_aanroepen(gewenst, toestand) == []


def test_van_zon_naar_nu_maximaal_alleen_modus() -> None:
    gewenst = gewenste_instellingen(Strategie.NU_MAXIMAAL, 16)
    assert gewenst is not None
    assert benodigde_aanroepen(gewenst, ZON_TOESTAND) == [
        Aanroep("select", "select_option", Rol.MODUS, {"option": "default"})
    ]


def test_alles_onbekend_schrijft_alles_in_volgorde() -> None:
    gewenst = gewenste_instellingen(Strategie.ZON, 16)
    assert gewenst is not None
    aanroepen = benodigde_aanroepen(gewenst, PeblarToestand(None, None, None, None))
    assert [a.rol for a in aanroepen] == [Rol.NET_DOEL, Rol.STROOM, Rol.MODUS, Rol.LADEN]
    assert aanroepen[0].data == {"value": 0.0}
    assert aanroepen[1].data == {"value": 16.0}
    assert aanroepen[3] == Aanroep("switch", "turn_on", Rol.LADEN)


def test_handmatige_modus_wordt_teruggezet() -> None:
    gewenst = gewenste_instellingen(Strategie.ZON, 16)
    assert gewenst is not None
    toestand = PeblarToestand("pure_solar", 16.0, 0.0, True)
    assert benodigde_aanroepen(gewenst, toestand) == [
        Aanroep("select", "select_option", Rol.MODUS, {"option": "custom_solar"})
    ]


def test_laden_uit_wordt_aangezet() -> None:
    gewenst = gewenste_instellingen(Strategie.NU_MAXIMAAL, 16)
    assert gewenst is not None
    toestand = PeblarToestand("default", 16.0, 500.0, False)
    assert benodigde_aanroepen(gewenst, toestand) == [
        Aanroep("switch", "turn_on", Rol.LADEN)
    ]
