"""Unit-tests voor de gastauto: herkennen, plannen, sessies en de schatting."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.actuator import gewenste_instellingen
from custom_components.laadplanner.doelen import DoelBron, Vertrek
from custom_components.laadplanner.gast import (
    GAST_NA,
    eigen_auto_los,
    eigen_teller,
    is_gast,
)
from custom_components.laadplanner.planner import (
    Beslissing,
    PlannerConfig,
    PlannerInput,
    Strategie,
    plan,
)
from custom_components.laadplanner.schatting import Anker, schat_laadstand
from custom_components.laadplanner.sessie import (
    STANDAARD_TARIEVEN,
    ActieveSessie,
    Sessierecord,
    naar_csv,
    sluit_af,
    werk_eindstand_bij,
)

AMS = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2027, 1, 4, 12, 0, tzinfo=AMS)
CONFIG = PlannerConfig(hysterese=timedelta(minutes=5))


def t(minuten: float) -> datetime:
    return T0 + timedelta(minutes=minuten)


# -- herkennen --------------------------------------------------------------


@pytest.mark.parametrize(
    ("verbinding", "los"),
    [
        ("Disconnected", True),
        ("disconnected", True),
        ("Connected", False),
        (None, False),
        ("Fault", False),
    ],
)
def test_eigen_auto_los(verbinding: str | None, los: bool) -> None:
    assert eigen_auto_los(verbinding) is los


def test_geen_auto_is_geen_gast() -> None:
    assert not is_gast(None, t(30), "Disconnected", None)
    # Ook handmatig niet: zonder auto valt er niets te laden.
    assert not is_gast(None, t(30), "Disconnected", True)


def test_gast_pas_na_wachttijd() -> None:
    # De cloud van de eigen auto loopt achter: eerst nog de eigen auto.
    assert not is_gast(t(0), t(0) + GAST_NA - timedelta(seconds=1), "Disconnected", None)
    assert is_gast(t(0), t(0) + GAST_NA, "Disconnected", None)


@pytest.mark.parametrize("verbinding", ["Connected", None, "Fault"])
def test_eigen_auto_of_onbekend_is_geen_gast(verbinding: str | None) -> None:
    assert not is_gast(t(0), t(60), verbinding, None)


def test_onbekende_status_houdt_de_gast_vast() -> None:
    # De Polestar-integratie start nog na een herstart: de gast blijft een gast.
    assert is_gast(t(0), t(60), None, None, vorige=True)
    # Een andere status dan "los" maakt er wel weer de eigen auto van.
    assert not is_gast(t(0), t(60), "Connected", None, vorige=True)


def test_handmatig_gaat_voor() -> None:
    assert is_gast(t(0), t(0), "Connected", True)
    assert not is_gast(t(0), t(60), "Disconnected", False)


def test_eigen_teller() -> None:
    assert eigen_teller(None, 5.0) is None
    assert eigen_teller(130.0, 0.0) == 130.0
    assert eigen_teller(130.0, 20.0, 10.0) == 100.0


# -- plannen ----------------------------------------------------------------


def invoer(
    *,
    gast: bool = True,
    alleen_zon: bool = False,
    aangesloten: bool = True,
    nu_maximaal: bool = False,
    boost_tot: float | None = None,
    piek: tuple = (),
    vertrek: Vertrek | None = None,
    laadstand: float | None = None,
) -> PlannerInput:
    return PlannerInput(
        nu=T0,
        laadpaal_beschikbaar=True,
        auto_aangesloten=aangesloten,
        nu_maximaal=nu_maximaal,
        boost_tot=boost_tot,
        piek=piek,
        vertrek=vertrek,
        laadstand=laadstand,
        gast=gast,
        gast_alleen_zon=alleen_zon,
    )


def test_gast_laadt_op_vol_vermogen() -> None:
    beslissing = plan(invoer(), None, CONFIG)
    assert beslissing.strategie is Strategie.GAST
    assert "Gastauto" in beslissing.reden


def test_gast_alleen_zon() -> None:
    beslissing = plan(invoer(alleen_zon=True), None, CONFIG)
    assert beslissing.strategie is Strategie.ZON
    assert "Gastauto" in beslissing.reden


def test_gast_in_piekuren_alleen_zon() -> None:
    piek = ((t(-60).astimezone(UTC), t(60).astimezone(UTC)),)
    beslissing = plan(invoer(piek=piek), None, CONFIG)
    assert beslissing.strategie is Strategie.PIEK
    assert "Gastauto" in beslissing.reden


def test_nu_maximaal_gaat_voor_gast() -> None:
    assert plan(invoer(nu_maximaal=True), None, CONFIG).strategie is Strategie.NU_MAXIMAAL


def test_boost_en_doel_van_eigen_auto_tellen_niet() -> None:
    # De eigen auto zou nu voor zijn doel moeten netladen; de gast krijgt
    # gewoon de gaststrategie, ook met de boost aan.
    vertrek = Vertrek(t(60), 100, DoelBron.EENMALIG)
    beslissing = plan(
        invoer(alleen_zon=True, boost_tot=80, vertrek=vertrek, laadstand=20), None, CONFIG
    )
    assert beslissing.strategie is Strategie.ZON
    # Het plan van de eigen auto blijft wel zichtbaar.
    assert beslissing.doelplan is not None


def test_gast_zonder_auto_aan_de_paal() -> None:
    assert plan(invoer(aangesloten=False), None, CONFIG).strategie is Strategie.ZON


def test_wissel_naar_gast_zonder_hysterese() -> None:
    vorige = Beslissing(Strategie.ZON, "Laden op zon", t(-1))
    assert plan(invoer(), vorige, CONFIG).strategie is Strategie.GAST


def test_gast_stuurt_als_nu_maximaal() -> None:
    assert gewenste_instellingen(Strategie.GAST, 16) == gewenste_instellingen(
        Strategie.NU_MAXIMAAL, 16
    )


# -- sessies ----------------------------------------------------------------


def _gastsessie() -> ActieveSessie:
    s = ActieveSessie(start=t(0), laadstand_begin=55.0, gast=True)
    s.verwerk(t(0), 11000, 11000, 200.0, 0.0)
    s.verwerk(t(10), 11000, 11000, 201.8, 0.0)
    s.verwerk(t(20), 0, 300, 203.6, 0.0)
    return s


def test_gastsessie_zonder_laadstanden() -> None:
    s = _gastsessie()
    assert s.gast_kwh == pytest.approx(3.6)
    record = sluit_af(s, t(30), 60.0, t(25), STANDAARD_TARIEVEN, AMS)
    assert record is not None and record.gast
    assert record.laadstand_begin is None
    assert record.laadstand_eind is None
    assert record.laadstand_eind_op is None
    assert record.kwh_net == pytest.approx(11 * 20 / 60)
    # Een melding van de eigen auto na afloop hoort niet bij de gast.
    assert werk_eindstand_bij(record, 61.0, t(31)) is None


def test_eigen_sessie_telt_niet_als_gast() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 1000, 1000, 10.0, None)
    s.verwerk(t(5), 1000, 1000, 11.0, None)
    assert s.gast_kwh == 0.0


def test_gast_roundtrip_en_csv() -> None:
    s = _gastsessie()
    assert ActieveSessie.van_dict(s.naar_dict()) == s
    record = sluit_af(s, t(30), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert Sessierecord.van_dict(record.naar_dict()).gast is True
    # Oude records zonder veld: geen gast.
    oud = record.naar_dict()
    del oud["gast"]
    assert Sessierecord.van_dict(oud).gast is False
    kop, rij = naar_csv([record], AMS).splitlines()
    assert kop.split(";")[-1] == "gast"
    assert rij.split(";")[-1] == "ja"


# -- schatting --------------------------------------------------------------


def test_gast_kwh_tellen_niet_bij_de_eigen_auto() -> None:
    """De eigen auto stond op de oprit terwijl een gast 30 kWh laadde.

    Daarna gaat de eigen auto aan de lader zonder nieuwe meting: zijn laadstand
    is nog steeds 50 %, niet 50 % plus de energie van de gast.
    """
    anker = Anker(laadstand=50.0, tijd=t(-120), teller_kwh=100.0)
    # Tijdens de gastsessie: de lopende gast-kWh gaan eraf.
    tijdens = eigen_teller(120.0, 0.0, 20.0)
    assert tijdens == 100.0
    # Na afloop staan ze in gast_kwh; de eigen auto laadt daarna 7 kWh.
    na = eigen_teller(137.0, 30.0)
    stand = schat_laadstand(anker, na, True, 0.9, 70.0)
    assert stand == pytest.approx(50.0 + 7 * 0.9 / 70 * 100)
