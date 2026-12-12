"""Unit-tests voor het sessielogboek."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.laadplanner.sessie import (
    STANDAARD_TARIEVEN,
    ActieveSessie,
    Sessierecord,
    Tarief,
    bereken_totalen,
    naar_csv,
    periode_start,
    sluit_af,
    splits_vermogen,
    tarief_op,
    werk_eindstand_bij,
)

AMS = ZoneInfo("Europe/Amsterdam")
T0 = datetime(2027, 3, 10, 11, 0, tzinfo=UTC)
TARIEF = STANDAARD_TARIEVEN[0]


def t(minuten: float) -> datetime:
    return T0 + timedelta(minutes=minuten)


# -- splitsen ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("laad", "p1", "verwacht"),
    [
        (4000, -2000, (4000, 0)),  # volledig overschot
        (4000, 1000, (3000, 1000)),  # deels net
        (4000, 6000, (0, 4000)),  # import groter dan laden: alles net
        (4000, 0, (4000, 0)),
        (0, 500, (0, 0)),  # niet aan het laden
        (None, 500, (0, 0)),
        (4000, None, (0, 4000)),  # P1 onbekend: veilige kant
    ],
)
def test_splits_vermogen(laad, p1, verwacht) -> None:
    assert splits_vermogen(laad, p1) == verwacht


# -- tarieven ---------------------------------------------------------------


def test_zon_netto() -> None:
    assert TARIEF.zon_netto == pytest.approx(0.04006)


def test_tarief_op_ingangsdatum() -> None:
    oud = Tarief(date(2027, 1, 1), 0.26, 0.07, 0.03)
    nieuw = Tarief(date(2027, 7, 1), 0.30, 0.05, 0.04)
    assert tarief_op([nieuw, oud], date(2027, 6, 30)) is oud
    assert tarief_op([nieuw, oud], date(2027, 7, 1)) is nieuw
    # Vóór het eerste tarief: het eerste.
    assert tarief_op([nieuw, oud], date(2026, 12, 4)) is oud
    assert tarief_op([], date(2027, 1, 1)) == TARIEF


def test_tarief_dict_roundtrip() -> None:
    assert Tarief.van_dict(TARIEF.naar_dict()) == TARIEF
    assert Tarief.van_dict({"ingang": "kapot"}) is None


# -- integreren -------------------------------------------------------------


def test_integratie_links_riemann() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 6000, -2000, None, None)  # 6 kW zon
    s.verwerk(t(10), 6000, 2000, None, None)  # 1/6 h × 6 kW zon = 1 kWh
    s.verwerk(t(20), 0, 2000, None, None)  # 1/6 h × (4 zon + 2 net)
    assert s.kwh_zon == pytest.approx(1.0 + 4 / 6)
    assert s.kwh_net == pytest.approx(2 / 6)
    assert s.vermogen == (0.0, 0.0)


def test_gat_wordt_niet_geintegreerd() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 6000, 0, None, None)
    s.verwerk(t(30), 6000, 0, None, None)  # gat van 30 min > 10 min
    assert s.kwh_totaal == 0
    s.verwerk(t(35), 6000, 0, None, None)
    assert s.kwh_zon == pytest.approx(0.5)


def test_p1_ontbreekt_markeert_sessie() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 3000, None, None, None)
    s.verwerk(t(5), 3000, 0, None, None)
    assert s.p1_ontbrak
    assert s.kwh_net == pytest.approx(0.25)


def test_peblar_teller_met_reset() -> None:
    s = ActieveSessie(start=t(0))
    # Sessieteller toont eerst nog de vorige sessie, dan reset.
    for minuut, kwh in [(0, 22.1), (1, 0.0), (2, 0.5), (3, 1.25)]:
        s.verwerk(t(minuut), 0, 0, kwh, None)
    assert s.peblar_kwh == pytest.approx(1.25)


def test_peblar_teller_levenslang() -> None:
    s = ActieveSessie(start=t(0))
    for minuut, kwh in [(0, 1000.0), (1, 1002.0), (2, 1004.5)]:
        s.verwerk(t(minuut), 0, 0, kwh, None)
    assert s.peblar_kwh == pytest.approx(4.5)


def test_ere_negeert_oude_waarde_bij_aansluiten() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 0, 0, None, 2.54)  # oude waarde van de vorige sessie
    assert s.ere_eur is None
    s.verwerk(t(1), 0, 0, None, 0.0)
    assert s.ere_eur == 0.0
    s.verwerk(t(2), 0, 0, None, 0.4)
    s.verwerk(t(3), 0, 0, None, 1.1)
    # Reset na loskoppelen overschrijft het bedrag niet.
    s.verwerk(t(4), 0, 0, None, 0.0)
    assert s.ere_eur == pytest.approx(1.1)


def test_ere_zonder_reset_blijft_onbekend() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 0, 0, None, 1.0)
    s.verwerk(t(1), 0, 0, None, 1.5)
    assert s.ere_eur is None


def test_actieve_sessie_roundtrip() -> None:
    s = ActieveSessie(start=t(0), laadstand_begin=40)
    s.verwerk(t(0), 5000, 1000, 10.0, 0.0)
    s.verwerk(t(5), 5000, 1000, 10.4, 0.2)
    terug = ActieveSessie.van_dict(s.naar_dict())
    assert terug == s
    assert ActieveSessie.van_dict(None) is None
    assert ActieveSessie.van_dict({"start": "geen datum"}) is None


# -- afsluiten --------------------------------------------------------------


def _sessie() -> ActieveSessie:
    s = ActieveSessie(start=t(0), laadstand_begin=40.0)
    s.verwerk(t(0), 6000, -6000, 500.0, 0.0)
    s.verwerk(t(10), 6000, 2000, 501.0, 0.1)  # 1 kWh zon
    s.verwerk(t(20), 6000, 2000, 502.0, 0.2)  # 0,667 zon + 0,333 net
    s.verwerk(t(30), 0, 300, 503.0, 0.3)
    return s


def test_sluit_af_kosten_en_controle() -> None:
    s = _sessie()
    record = sluit_af(s, t(40), 43.0, t(35), STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.kwh_zon == pytest.approx(1 + 4 / 6 + 4 / 6)
    assert record.kwh_net == pytest.approx(2 / 6 + 2 / 6)
    kosten = record.kwh_net * TARIEF.net + record.kwh_zon * TARIEF.zon_netto
    assert record.kosten_eur == pytest.approx(kosten)
    assert record.besparing_eur == pytest.approx(3 * TARIEF.net - kosten)
    assert record.bijgeladen_pct == 3.0
    assert record.laadstand_eind_op == t(35)
    assert record.peblar_kwh == pytest.approx(3.0)
    assert record.afwijking_pct == pytest.approx(0.0)
    assert not record.controle_afwijking
    assert record.ere_eur == pytest.approx(0.3)


def test_zonder_eindmeting() -> None:
    record = sluit_af(_sessie(), t(40), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.laadstand_eind_op is None
    assert record.bijgeladen_pct is None


def test_late_melding_werkt_eindstand_bij() -> None:
    # Meting om t(15), laden tot t(30), losgekoppeld om t(40).
    record = sluit_af(_sessie(), t(40), 42.0, t(15), STANDAARD_TARIEVEN, AMS)
    assert record is not None
    # Melding vlak na het loskoppelen: telt.
    nieuw = werk_eindstand_bij(record, 43.0, t(41))
    assert nieuw is not None
    assert nieuw.laadstand_eind == 43.0 and nieuw.laadstand_eind_op == t(41)
    assert nieuw.bijgeladen_pct == 3.0
    # Dezelfde of een oudere melding: niets te doen.
    assert werk_eindstand_bij(nieuw, 43.0, t(41)) is None
    assert werk_eindstand_bij(nieuw, 42.0, t(15)) is None
    # Te lang na het loskoppelen: er kan gereden zijn.
    assert werk_eindstand_bij(record, 41.0, t(43)) is None
    # Van vóór de sessie of onbekend: negeren.
    assert werk_eindstand_bij(record, 30.0, t(-5)) is None
    assert werk_eindstand_bij(record, None, t(41)) is None
    assert werk_eindstand_bij(record, 43.0, None) is None


def test_late_melding_zonder_eerdere_eindstand() -> None:
    record = sluit_af(_sessie(), t(40), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    nieuw = werk_eindstand_bij(record, 43.0, t(38))
    assert nieuw is not None and nieuw.laadstand_eind == 43.0


def test_afwijking_boven_vijf_procent() -> None:
    s = _sessie()
    s.peblar_kwh = 2.8  # integratie 3,0: +7 %
    record = sluit_af(s, t(40), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.afwijking_pct == pytest.approx(7.14, abs=0.01)
    assert record.controle_afwijking


def test_lege_sessie_wordt_niet_bewaard() -> None:
    s = ActieveSessie(start=t(0))
    s.verwerk(t(0), 0, 500, 500.0, None)
    s.verwerk(t(5), 0, 500, 500.0, None)
    assert sluit_af(s, t(6), None, None, STANDAARD_TARIEVEN, AMS) is None


def test_tarief_van_startdag_lokale_tijd() -> None:
    oud = Tarief(date(2027, 1, 1), 0.20, 0.07, 0.03)
    nieuw = Tarief(date(2027, 3, 11), 0.40, 0.07, 0.03)
    s = ActieveSessie(start=datetime(2027, 3, 10, 23, 30, tzinfo=UTC))  # 00:30 lokaal
    s.verwerk(s.start, 3000, 5000, None, None)
    s.verwerk(s.start + timedelta(minutes=10), 0, 5000, None, None)
    record = sluit_af(s, s.start + timedelta(hours=1), None, None, [oud, nieuw], AMS)
    assert record is not None
    assert record.tarief_net == 0.40


def test_record_roundtrip() -> None:
    record = sluit_af(_sessie(), t(40), 43.0, t(35), STANDAARD_TARIEVEN, AMS)
    assert record is not None
    terug = Sessierecord.van_dict(record.naar_dict())
    assert terug is not None
    assert terug.kosten_eur == pytest.approx(record.kosten_eur, abs=0.005)
    assert terug.kwh_zon == pytest.approx(record.kwh_zon, abs=0.001)
    assert Sessierecord.van_dict({"start": "x"}) is None


# -- totalen en export ------------------------------------------------------


def _record(start: datetime, zon: float, net: float, ere: float | None = None) -> Sessierecord:
    return Sessierecord(
        start=start,
        einde=start + timedelta(hours=2),
        kwh_zon=zon,
        kwh_net=net,
        kosten_eur=net * 0.25 + zon * 0.04,
        tarief_net=0.25,
        tarief_zon=0.04,
        ere_eur=ere,
    )


def test_periode_start() -> None:
    nu = datetime(2027, 3, 31, 22, 30, tzinfo=UTC)  # 1 april 00:30 lokaal
    assert periode_start(nu, AMS, "maand") == datetime(2027, 4, 1, tzinfo=AMS)
    assert periode_start(nu, AMS, "jaar") == datetime(2027, 1, 1, tzinfo=AMS)
    with pytest.raises(ValueError):
        periode_start(nu, AMS, "week")


def test_totalen() -> None:
    records = [
        _record(datetime(2027, 2, 28, 12, tzinfo=UTC), 10, 0),
        _record(datetime(2027, 3, 1, 12, tzinfo=UTC), 8, 2, ere=1.5),
        _record(datetime(2027, 3, 5, 12, tzinfo=UTC), 0, 10),
    ]
    totaal = bereken_totalen(records, datetime(2027, 3, 1, tzinfo=AMS))
    assert totaal.aantal == 2
    assert totaal.kwh_zon == 8
    assert totaal.kwh_net == 12
    assert totaal.kosten_eur == pytest.approx(12 * 0.25 + 8 * 0.04)
    assert totaal.besparing_eur == pytest.approx(8 * (0.25 - 0.04))
    assert totaal.ere_eur == 1.5


def test_csv() -> None:
    records = [
        _record(datetime(2027, 3, 5, 12, tzinfo=UTC), 0, 10),
        _record(datetime(2027, 3, 1, 12, tzinfo=UTC), 8, 2, ere=1.5),
    ]
    regels = naar_csv(records, AMS).splitlines()
    assert regels[0].startswith("start;einde;kwh_totaal;kwh_zon;kwh_net")
    assert len(regels) == 3
    eerste = regels[1].split(";")
    assert eerste[0] == "2027-03-01 13:00"  # gesorteerd, lokale tijd
    assert eerste[2] == "10"
    assert eerste[5] == "80"  # pct_zon
    assert eerste[6] == "0,82"  # kosten
    assert "nee" in eerste


def test_per_maand() -> None:
    from custom_components.laadplanner.sessie import per_maand

    records = [
        _record(datetime(2027, 2, 28, 23, 30, tzinfo=UTC), 1, 0),  # 1 maart lokaal
        _record(datetime(2027, 3, 5, 12, tzinfo=UTC), 2, 3),
        _record(datetime(2026, 1, 5, 12, tzinfo=UTC), 9, 9),  # buiten bereik
    ]
    maanden = per_maand(records, datetime(2027, 3, 20, tzinfo=UTC), AMS, aantal=3)
    assert [m for m, _ in maanden] == ["2027-01", "2027-02", "2027-03"]
    assert maanden[1][1].aantal == 0
    assert maanden[2][1].aantal == 2
    assert maanden[2][1].kwh_zon == 3
    assert maanden[2][1].kwh_net == 3


def test_splits_vermogen_zon_nooit_meer_dan_pv():
    # Laden net gestart: P1 meldt nog het oude verbruik, de panelen leveren niets.
    assert splits_vermogen(9000, 200, pv_w=0) == (0.0, 9000.0)
    # Overdag begrensd op de opwek.
    assert splits_vermogen(9000, 200, pv_w=1500) == (1500.0, 7500.0)
    # Genoeg opwek: ongewijzigd.
    assert splits_vermogen(2000, -500, pv_w=2500) == (2000.0, 0.0)


# -- dynamisch tarief ---------------------------------------------------------


def test_dynamisch_tarief_kosten_per_interval() -> None:
    s = ActieveSessie(start=t(0), laadstand_begin=40.0)
    # Per 10 min (1 kWh bij 6 kW): 3× net tegen € 0,30, 3× net tegen € 0,20,
    # 3× zon terwijl het net € 0,25 kostte.
    for i, (p1, prijs) in enumerate([(6000, 0.30)] * 3 + [(6000, 0.20)] * 3 + [(-6000, 0.25)] * 3):
        s.verwerk(t(10 * i), 6000, p1, None, None, None, prijs)
    s.verwerk(t(90), 0, 0, None, None, None, 0.25)
    record = sluit_af(s, t(90), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.kwh_net == pytest.approx(6.0)
    assert record.kwh_zon == pytest.approx(3.0)
    # Salderen: ook zon kost de uurprijs. 3 × 0,30 + 3 × 0,20 + 3 × 0,25 = 2,25.
    assert record.kosten_eur == pytest.approx(2.25)
    assert record.tarief_net == pytest.approx(2.25 / 9)
    assert record.tarief_zon == pytest.approx(0.25)
    assert record.besparing_eur == pytest.approx(0.0)
    assert record.dynamisch_pct == pytest.approx(100.0)


def test_negatieve_prijs_bij_zon_telt_mee() -> None:
    s = ActieveSessie(start=t(0), laadstand_begin=40.0)
    s.verwerk(t(0), 6000, -6000, None, None, None, -0.05)
    s.verwerk(t(10), 0, 0, None, None, None, -0.05)
    record = sluit_af(s, t(10), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.kosten_eur == pytest.approx(-0.05)


def test_dynamisch_tarief_onbekende_prijs_valt_terug_op_vast() -> None:
    s = ActieveSessie(start=t(0), laadstand_begin=40.0)
    s.verwerk(t(0), 6000, 6000, None, None, None, 0.30)
    s.verwerk(t(10), 6000, 6000, None, None, None, None)  # prijs even onbekend
    s.verwerk(t(20), 0, 0, None, None, None, 0.30)
    record = sluit_af(s, t(20), None, None, STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.kosten_eur == pytest.approx(1 * 0.30 + 1 * TARIEF.net)
    assert record.dynamisch_pct == pytest.approx(50.0)


def test_zonder_prijs_vast_tarief_zoals_voorheen() -> None:
    record = sluit_af(_sessie(), t(40), 43.0, t(35), STANDAARD_TARIEVEN, AMS)
    assert record is not None
    assert record.tarief_net == TARIEF.net
    assert record.dynamisch_pct is None


def test_dynamisch_roundtrip() -> None:
    s = ActieveSessie(start=t(0), laadstand_begin=40)
    s.verwerk(t(0), 5000, 5000, 10.0, 0.0, None, 0.31)
    s.verwerk(t(5), 5000, 1000, 10.4, 0.2, None, 0.29)
    assert ActieveSessie.van_dict(s.naar_dict()) == s
    record = sluit_af(s, t(10), None, None, STANDAARD_TARIEVEN, AMS)
    terug = Sessierecord.van_dict(record.naar_dict())
    assert terug is not None
    assert terug.dynamisch_pct == pytest.approx(record.dynamisch_pct, abs=0.1)
    # Oude opslag zonder prijsvelden blijft leesbaar.
    oud = s.naar_dict()
    for sleutel in ("kwh_net_geprijsd", "kosten_net_eur", "kwh_geprijsd", "kosten_alles_net_eur"):
        oud.pop(sleutel)
    oud["vorige"].pop("prijs")
    assert ActieveSessie.van_dict(oud) is not None
