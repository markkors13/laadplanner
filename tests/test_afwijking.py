"""Bewaking van instellingen die de Peblar niet overneemt."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.laadplanner.actuator import (
    HERSTEL_PAUZE,
    MAX_HERSTELPOGINGEN,
    Herstelbewaking,
    PeblarInstellingen,
    PeblarToestand,
    benodigde_aanroepen,
    beschrijf_afwijking,
)

T0 = datetime(2026, 12, 5, 6, 0, tzinfo=UTC)
ZON = PeblarInstellingen(modus="custom_solar", stroom_a=16.0, net_doel_w=0.0, laden_aan=True)


def test_beschrijving_noemt_huidig_en_verwacht() -> None:
    huidig = PeblarToestand(modus="default", stroom_a=10.0, net_doel_w=0.0, laden_aan=True)
    tekst = beschrijf_afwijking(benodigde_aanroepen(ZON, huidig), ZON, huidig)
    assert tekst == (
        "laadstroom 10 A (verwacht 16 A), laadmodus default (verwacht custom_solar)"
    )


def test_beschrijving_onbekend_en_laden_uit() -> None:
    huidig = PeblarToestand(modus="custom_solar", stroom_a=16.0, net_doel_w=None, laden_aan=False)
    tekst = beschrijf_afwijking(benodigde_aanroepen(ZON, huidig), ZON, huidig)
    assert tekst == "net-doel onbekend (verwacht 0 W), laden uit (verwacht aan)"


def test_herstelbewaking_geeft_op_en_probeert_per_kwartier() -> None:
    bewaking = Herstelbewaking()
    for minuut in range(MAX_HERSTELPOGINGEN):
        assert bewaking.mag_herstellen(T0 + timedelta(minutes=minuut))
        bewaking.poging(T0 + timedelta(minutes=minuut))
    assert bewaking.opgegeven
    laatste = T0 + timedelta(minutes=MAX_HERSTELPOGINGEN - 1)
    assert not bewaking.mag_herstellen(laatste + timedelta(minutes=5))
    assert bewaking.mag_herstellen(laatste + HERSTEL_PAUZE)
    bewaking.reset()
    assert not bewaking.opgegeven
    assert bewaking.mag_herstellen(laatste)
