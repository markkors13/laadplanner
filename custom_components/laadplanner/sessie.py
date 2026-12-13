"""Sessielogboek: zon/net-splitsing, kosten, totalen en export.

Pure Python zonder Home Assistant. Een sessie loopt van aansluiten tot
loskoppelen en wordt bij het einde één record.

Met een dynamisch tarief (met salderen) krijgt elk interval de actuele
stroomprijs mee; netstroom én zonnestroom kosten dan wat een kWh op dat moment
kostte (zon in de auto is gemiste saldering). Intervallen zonder bekende prijs
vallen terug op het vaste tarief van de startdag.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
import csv
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta, tzinfo
import io
from typing import Any

# Sessies met minder energie zijn ruis (aansluiten zonder te laden).
MIN_SESSIE_KWH = 0.05
# Langere gaten tussen twee metingen worden niet geïntegreerd.
MAX_GAT = timedelta(minutes=10)
# Afwijking tussen integratie en teller van de Peblar die gemarkeerd wordt.
AFWIJKING_GRENS = 0.05
# Een laadstand die de auto tot zo lang na het loskoppelen meldt, telt nog als
# eindstand: in die korte tijd is er (vrijwel) niet gereden.
EINDSTAND_NA_LOSKOPPELEN = timedelta(minutes=2)


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


def _tijd(tekst: str | None) -> datetime | None:
    if not tekst:
        return None
    moment = datetime.fromisoformat(tekst)
    return moment if moment.tzinfo is not None else None


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


# -- tarieven ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Tarief:
    """Tarieven vanaf een ingangsdatum, in €/kWh."""

    ingang: date
    net: float
    teruglever_vergoeding: float
    teruglever_kosten: float

    @property
    def zon_netto(self) -> float:
        """Wat een kWh zon in de auto kost: gemiste vergoeding min uitgespaarde kosten."""
        return self.teruglever_vergoeding - self.teruglever_kosten

    def naar_dict(self) -> dict[str, Any]:
        return {
            "ingang": self.ingang.isoformat(),
            "net": self.net,
            "teruglever_vergoeding": self.teruglever_vergoeding,
            "teruglever_kosten": self.teruglever_kosten,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any]) -> Tarief | None:
        try:
            return cls(
                ingang=date.fromisoformat(data["ingang"]),
                net=float(data["net"]),
                teruglever_vergoeding=float(data["teruglever_vergoeding"]),
                teruglever_kosten=float(data["teruglever_kosten"]),
            )
        except (KeyError, TypeError, ValueError):
            return None


STANDAARD_TARIEVEN: tuple[Tarief, ...] = (
    Tarief(date(2027, 1, 1), net=0.26347, teruglever_vergoeding=0.07630, teruglever_kosten=0.03624),
)


def tarief_op(tarieven: Sequence[Tarief], datum: date) -> Tarief:
    """Het tarief dat op `datum` geldt; vóór het eerste tarief het eerste."""
    lijst = sorted(tarieven or STANDAARD_TARIEVEN, key=lambda t: t.ingang)
    geldig = [t for t in lijst if t.ingang <= datum]
    return geldig[-1] if geldig else lijst[0]


# -- vermogen splitsen ------------------------------------------------------


def splits_vermogen(
    laad_w: float | None, p1_w: float | None, pv_w: float | None = None
) -> tuple[float, float]:
    """(zon, net) in W. Aanname: zonnestroom gaat eerst naar het huis.

    net = min(max(P1-import, 0), laadvermogen); zon = laadvermogen − net.
    Zon is nooit meer dan de PV-opwek: loopt P1 achter op de laadpaal (net na
    het starten van het laden), dan telt het verschil als net en niet als zon.
    Zonder P1-waarde telt alles als net (veilige kant voor de kosten).
    """
    if laad_w is None or laad_w <= 0:
        return 0.0, 0.0
    if p1_w is None:
        return 0.0, float(laad_w)
    net = min(max(p1_w, 0.0), laad_w)
    zon = laad_w - net
    if pv_w is not None:
        zon = min(zon, max(pv_w, 0.0))
    return float(zon), float(laad_w - zon)


# -- actieve sessie ---------------------------------------------------------


@dataclass(slots=True)
class Meting:
    tijd: datetime
    zon_w: float
    net_w: float
    # Actuele stroomprijs (€/kWh) op dit moment; None = vast tarief.
    prijs: float | None = None


@dataclass(slots=True)
class ActieveSessie:
    """Lopende sessie; wordt elke cyclus bijgewerkt en in de Store bewaard."""

    start: datetime
    laadstand_begin: float | None = None
    kwh_zon: float = 0.0
    kwh_net: float = 0.0
    p1_ontbrak: bool = False
    vorige: Meting | None = None
    teller_vorige: float | None = None
    peblar_kwh: float | None = None
    ere_gereset: bool = False
    ere_eur: float | None = None
    # Dynamisch tarief: kWh met een bekende prijs en wat die kostten.
    kwh_net_geprijsd: float = 0.0
    kosten_net_eur: float = 0.0
    # Zelfde, voor alles (zon + net): wat het van het net gekost had.
    kwh_geprijsd: float = 0.0
    kosten_alles_net_eur: float = 0.0
    # Een gastauto: geen laadstand van de eigen auto, apart gemarkeerd.
    gast: bool = False

    @property
    def kwh_totaal(self) -> float:
        return self.kwh_zon + self.kwh_net

    @property
    def gast_kwh(self) -> float:
        """Energie volgens de laadpaalteller als dit een gastsessie is, anders 0."""
        return (self.peblar_kwh or 0.0) if self.gast else 0.0

    @property
    def vermogen(self) -> tuple[float, float]:
        """Laatste (zon, net) in W."""
        if self.vorige is None:
            return 0.0, 0.0
        return self.vorige.zon_w, self.vorige.net_w

    def verwerk(
        self,
        nu: datetime,
        laad_w: float | None,
        p1_w: float | None,
        teller_kwh: float | None,
        ere_eur: float | None,
        pv_w: float | None = None,
        prijs: float | None = None,
    ) -> tuple[float, float]:
        """Integreer sinds de vorige meting (links-Riemann) en sla de nieuwe op.

        `prijs` is de actuele stroomprijs (dynamisch tarief); het interval
        krijgt, net als het vermogen, de prijs van de vorige meting.
        Geeft (kWh zon, kWh net) van dit interval terug.
        """
        dzon = dnet = 0.0
        if self.vorige is not None:
            dt = _utc(nu) - _utc(self.vorige.tijd)
            if timedelta(0) < dt <= MAX_GAT:
                uur = dt.total_seconds() / 3600
                dzon = self.vorige.zon_w * uur / 1000
                dnet = self.vorige.net_w * uur / 1000
                self.kwh_zon += dzon
                self.kwh_net += dnet
                if (p := self.vorige.prijs) is not None:
                    self.kwh_net_geprijsd += dnet
                    self.kosten_net_eur += dnet * p
                    self.kwh_geprijsd += dzon + dnet
                    self.kosten_alles_net_eur += (dzon + dnet) * p

        zon_w, net_w = splits_vermogen(laad_w, p1_w, pv_w)
        if laad_w is not None and laad_w > 0 and p1_w is None:
            self.p1_ontbrak = True
        self.vorige = Meting(nu, zon_w, net_w, prijs)

        self._verwerk_teller(teller_kwh)
        self._verwerk_ere(ere_eur)
        return dzon, dnet

    def _verwerk_teller(self, teller_kwh: float | None) -> None:
        """Tel de stijging van de Peblar-teller op; een reset telt vanaf 0."""
        if teller_kwh is None:
            return
        if self.teller_vorige is not None:
            stijging = teller_kwh - self.teller_vorige
            if stijging < 0:
                stijging = teller_kwh
            self.peblar_kwh = (self.peblar_kwh or 0.0) + stijging
        else:
            self.peblar_kwh = self.peblar_kwh or 0.0
        self.teller_vorige = teller_kwh

    def _verwerk_ere(self, ere_eur: float | None) -> None:
        """ERE-schatting van Joulo bijhouden.

        Bij aansluiten toont Joulo kort nog het bedrag van de vorige sessie en
        zet het daarna op 0; na loskoppelen gaat het weer naar 0. Waarden tellen
        daarom pas na een 0 in deze sessie, en het hoogste bedrag blijft staan.
        """
        if ere_eur is None:
            return
        if ere_eur <= 0:
            self.ere_gereset = True
            if self.ere_eur is None:
                self.ere_eur = 0.0
        elif self.ere_gereset:
            self.ere_eur = max(self.ere_eur or 0.0, ere_eur)

    def naar_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "laadstand_begin": self.laadstand_begin,
            "kwh_zon": self.kwh_zon,
            "kwh_net": self.kwh_net,
            "p1_ontbrak": self.p1_ontbrak,
            "vorige": None
            if self.vorige is None
            else {
                "tijd": self.vorige.tijd.isoformat(),
                "zon_w": self.vorige.zon_w,
                "net_w": self.vorige.net_w,
                "prijs": self.vorige.prijs,
            },
            "teller_vorige": self.teller_vorige,
            "peblar_kwh": self.peblar_kwh,
            "ere_gereset": self.ere_gereset,
            "ere_eur": self.ere_eur,
            "kwh_net_geprijsd": self.kwh_net_geprijsd,
            "kosten_net_eur": self.kosten_net_eur,
            "kwh_geprijsd": self.kwh_geprijsd,
            "kosten_alles_net_eur": self.kosten_alles_net_eur,
            "gast": self.gast,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any] | None) -> ActieveSessie | None:
        if not data:
            return None
        try:
            start = _tijd(data["start"])
            if start is None:
                return None
            vorige = None
            if (v := data.get("vorige")) and (tijd := _tijd(v.get("tijd"))):
                prijs = v.get("prijs")
                vorige = Meting(
                    tijd,
                    float(v["zon_w"]),
                    float(v["net_w"]),
                    None if prijs is None else float(prijs),
                )
            return cls(
                start=start,
                laadstand_begin=data.get("laadstand_begin"),
                kwh_zon=float(data.get("kwh_zon", 0.0)),
                kwh_net=float(data.get("kwh_net", 0.0)),
                p1_ontbrak=bool(data.get("p1_ontbrak", False)),
                vorige=vorige,
                teller_vorige=data.get("teller_vorige"),
                peblar_kwh=data.get("peblar_kwh"),
                ere_gereset=bool(data.get("ere_gereset", False)),
                ere_eur=data.get("ere_eur"),
                kwh_net_geprijsd=float(data.get("kwh_net_geprijsd", 0.0)),
                kosten_net_eur=float(data.get("kosten_net_eur", 0.0)),
                kwh_geprijsd=float(data.get("kwh_geprijsd", 0.0)),
                kosten_alles_net_eur=float(data.get("kosten_alles_net_eur", 0.0)),
                gast=bool(data.get("gast", False)),
            )
        except (KeyError, TypeError, ValueError):
            return None


# -- sessierecord -----------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Sessierecord:
    """Afgesloten sessie. Kosten en tarief liggen vast bij het afsluiten.

    `tarief_net` is bij een dynamisch tarief de gemiddelde prijs over alle
    geladen kWh: wat het van het net gekost had, gedeeld door de kWh.
    """

    start: datetime
    einde: datetime
    kwh_zon: float
    kwh_net: float
    kosten_eur: float
    tarief_net: float
    tarief_zon: float
    laadstand_begin: float | None = None
    laadstand_eind: float | None = None
    # Wanneer de auto de eindstand meldde; een latere melding kan hem bijwerken.
    laadstand_eind_op: datetime | None = None
    ere_eur: float | None = None
    peblar_kwh: float | None = None
    splitsing_onvolledig: bool = False
    # Deel van de kWh dat met de actuele (dynamische) prijs is afgerekend.
    dynamisch_pct: float | None = None
    # Een gastauto laadde; de laadstanden zijn dan onbekend.
    gast: bool = False

    @property
    def kwh_totaal(self) -> float:
        return self.kwh_zon + self.kwh_net

    @property
    def pct_zon(self) -> float | None:
        totaal = self.kwh_totaal
        return None if totaal <= 0 else self.kwh_zon / totaal * 100

    @property
    def bijgeladen_pct(self) -> float | None:
        if self.laadstand_begin is None or self.laadstand_eind is None:
            return None
        return self.laadstand_eind - self.laadstand_begin

    @property
    def afwijking_pct(self) -> float | None:
        if self.peblar_kwh is None or self.peblar_kwh <= 0:
            return None
        return (self.kwh_totaal - self.peblar_kwh) / self.peblar_kwh * 100

    @property
    def controle_afwijking(self) -> bool:
        afwijking = self.afwijking_pct
        return afwijking is not None and abs(afwijking) > AFWIJKING_GRENS * 100

    @property
    def besparing_eur(self) -> float:
        """Besparing ten opzichte van alles van het net laden."""
        return self.kwh_totaal * self.tarief_net - self.kosten_eur

    def naar_dict(self) -> dict[str, Any]:
        return {
            "start": self.start.isoformat(),
            "einde": self.einde.isoformat(),
            "kwh_zon": round(self.kwh_zon, 3),
            "kwh_net": round(self.kwh_net, 3),
            "kosten_eur": round(self.kosten_eur, 2),
            "tarief_net": self.tarief_net,
            "tarief_zon": round(self.tarief_zon, 5),
            "laadstand_begin": self.laadstand_begin,
            "laadstand_eind": self.laadstand_eind,
            "laadstand_eind_op": _iso(self.laadstand_eind_op),
            "ere_eur": self.ere_eur,
            "peblar_kwh": None if self.peblar_kwh is None else round(self.peblar_kwh, 3),
            "splitsing_onvolledig": self.splitsing_onvolledig,
            "dynamisch_pct": None
            if self.dynamisch_pct is None
            else round(self.dynamisch_pct, 1),
            "gast": self.gast,
        }

    def samenvatting(self) -> dict[str, Any]:
        """Opgeslagen velden plus afgeleide waarden (voor attributen en events)."""
        return {
            **self.naar_dict(),
            "kwh_totaal": round(self.kwh_totaal, 3),
            "pct_zon": None if self.pct_zon is None else round(self.pct_zon, 1),
            "bijgeladen_pct": None
            if self.bijgeladen_pct is None
            else round(self.bijgeladen_pct, 1),
            "besparing_eur": round(self.besparing_eur, 2),
            "afwijking_pct": None
            if self.afwijking_pct is None
            else round(self.afwijking_pct, 1) + 0.0,
            "controle_afwijking": self.controle_afwijking,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any]) -> Sessierecord | None:
        try:
            start, einde = _tijd(data["start"]), _tijd(data["einde"])
            if start is None or einde is None:
                return None
            return cls(
                start=start,
                einde=einde,
                kwh_zon=float(data["kwh_zon"]),
                kwh_net=float(data["kwh_net"]),
                kosten_eur=float(data["kosten_eur"]),
                tarief_net=float(data["tarief_net"]),
                tarief_zon=float(data["tarief_zon"]),
                laadstand_begin=data.get("laadstand_begin"),
                laadstand_eind=data.get("laadstand_eind"),
                laadstand_eind_op=_tijd(data.get("laadstand_eind_op")),
                ere_eur=data.get("ere_eur"),
                peblar_kwh=data.get("peblar_kwh"),
                splitsing_onvolledig=bool(data.get("splitsing_onvolledig", False)),
                dynamisch_pct=data.get("dynamisch_pct"),
                gast=bool(data.get("gast", False)),
            )
        except (KeyError, TypeError, ValueError):
            return None


def maak_record(
    sessie: ActieveSessie,
    einde: datetime,
    laadstand_eind: float | None,
    laadstand_eind_tijd: datetime | None,
    tarieven: Sequence[Tarief],
    tijdzone: tzinfo,
) -> Sessierecord:
    """Record van een (lopende of afgesloten) sessie.

    Elke kWh (net en zon) met een bekende actuele prijs kost die prijs. De
    rest kost het vaste tarief van de startdag: net het nettarief, zon de
    terugleververgoeding min de terugleverkosten. Een gastsessie heeft geen
    laadstanden: die van de eigen auto zeggen niets over de gast.
    """
    tarief = tarief_op(tarieven, sessie.start.astimezone(tijdzone).date())
    kwh_net_vast = max(sessie.kwh_net - sessie.kwh_net_geprijsd, 0.0)
    kwh_zon_geprijsd = max(sessie.kwh_geprijsd - sessie.kwh_net_geprijsd, 0.0)
    kwh_zon_vast = max(sessie.kwh_zon - kwh_zon_geprijsd, 0.0)
    kosten_zon_dynamisch = sessie.kosten_alles_net_eur - sessie.kosten_net_eur
    kosten = (
        sessie.kosten_net_eur
        + kwh_net_vast * tarief.net
        + kosten_zon_dynamisch
        + kwh_zon_vast * tarief.zon_netto
    )
    totaal = sessie.kwh_totaal
    dynamisch_pct = None
    tarief_net = tarief.net
    tarief_zon = tarief.zon_netto
    if sessie.kwh_geprijsd > 0 and totaal > 0:
        kwh_vast = max(totaal - sessie.kwh_geprijsd, 0.0)
        tarief_net = (sessie.kosten_alles_net_eur + kwh_vast * tarief.net) / totaal
        dynamisch_pct = min(sessie.kwh_geprijsd / totaal * 100, 100.0)
        if sessie.kwh_zon > 0:
            tarief_zon = (
                kosten_zon_dynamisch + kwh_zon_vast * tarief.zon_netto
            ) / sessie.kwh_zon
    return Sessierecord(
        start=sessie.start,
        einde=einde,
        kwh_zon=sessie.kwh_zon,
        kwh_net=sessie.kwh_net,
        kosten_eur=kosten,
        tarief_net=tarief_net,
        tarief_zon=tarief_zon,
        laadstand_begin=None if sessie.gast else sessie.laadstand_begin,
        laadstand_eind=None if sessie.gast else laadstand_eind,
        laadstand_eind_op=None
        if sessie.gast or laadstand_eind is None
        else laadstand_eind_tijd,
        ere_eur=sessie.ere_eur,
        peblar_kwh=sessie.peblar_kwh,
        splitsing_onvolledig=sessie.p1_ontbrak,
        dynamisch_pct=dynamisch_pct,
        gast=sessie.gast,
    )


def sluit_af(
    sessie: ActieveSessie,
    einde: datetime,
    laadstand_eind: float | None,
    laadstand_eind_tijd: datetime | None,
    tarieven: Sequence[Tarief],
    tijdzone: tzinfo,
) -> Sessierecord | None:
    """Sluit een sessie af; None als er (vrijwel) niet geladen is."""
    record = maak_record(
        sessie, einde, laadstand_eind, laadstand_eind_tijd, tarieven, tijdzone
    )
    if max(record.kwh_totaal, record.peblar_kwh or 0.0) < MIN_SESSIE_KWH:
        return None
    return record


def werk_eindstand_bij(
    record: Sessierecord, laadstand: float | None, tijd: datetime | None
) -> Sessierecord | None:
    """Nieuw record als de auto na het afsluiten nog een geldige eindstand meldt.

    De auto meldt zijn laadstand vaak pas kort na het stoppen of loskoppelen.
    Een melding telt als ze nieuwer is dan de bewaarde eindstand, niet van
    vóór de sessie is en uiterlijk kort na het loskoppelen is gedaan. Nooit
    bij een gastsessie: dan meldt de eigen auto, niet de geladen auto.
    """
    if record.gast or laadstand is None or tijd is None:
        return None
    moment = _utc(tijd)
    if moment < _utc(record.start) or moment > _utc(record.einde) + EINDSTAND_NA_LOSKOPPELEN:
        return None
    if record.laadstand_eind_op is not None and moment <= _utc(record.laadstand_eind_op):
        return None
    if record.laadstand_eind == laadstand and record.laadstand_eind_op is not None:
        return None
    return replace(record, laadstand_eind=laadstand, laadstand_eind_op=tijd)


# -- totalen ----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Totalen:
    kwh_zon: float = 0.0
    kwh_net: float = 0.0
    kosten_eur: float = 0.0
    besparing_eur: float = 0.0
    ere_eur: float = 0.0
    aantal: int = 0

    @property
    def kwh_totaal(self) -> float:
        return self.kwh_zon + self.kwh_net


def periode_start(nu: datetime, tijdzone: tzinfo, periode: str) -> datetime:
    """Begin van de lopende maand of het lopende jaar, lokale tijd."""
    lokaal = nu.astimezone(tijdzone)
    if periode == "maand":
        dag = date(lokaal.year, lokaal.month, 1)
    elif periode == "jaar":
        dag = date(lokaal.year, 1, 1)
    else:
        raise ValueError(f"Onbekende periode: {periode}")
    return datetime(dag.year, dag.month, dag.day, tzinfo=tijdzone)


def bereken_totalen(records: Iterable[Sessierecord], vanaf: datetime) -> Totalen:
    """Optelling van alle sessies die op of na `vanaf` zijn begonnen."""
    grens = _utc(vanaf)
    zon = net = kosten = besparing = ere = 0.0
    aantal = 0
    for record in records:
        if _utc(record.start) < grens:
            continue
        zon += record.kwh_zon
        net += record.kwh_net
        kosten += record.kosten_eur
        besparing += record.besparing_eur
        ere += record.ere_eur or 0.0
        aantal += 1
    return Totalen(zon, net, kosten, besparing, ere, aantal)


def per_maand(
    records: Iterable[Sessierecord], nu: datetime, tijdzone: tzinfo, aantal: int = 12
) -> list[tuple[str, Totalen]]:
    """Totalen per kalendermaand (lokale tijd), de laatste `aantal` maanden, oud → nieuw."""
    lokaal = nu.astimezone(tijdzone)
    maanden: list[tuple[int, int]] = []
    jaar, maand = lokaal.year, lokaal.month
    for _ in range(aantal):
        maanden.append((jaar, maand))
        jaar, maand = (jaar, maand - 1) if maand > 1 else (jaar - 1, 12)
    maanden.reverse()
    groepen: dict[tuple[int, int], list[Sessierecord]] = {m: [] for m in maanden}
    for record in records:
        start = record.start.astimezone(tijdzone)
        if (sleutel := (start.year, start.month)) in groepen:
            groepen[sleutel].append(record)
    uit = []
    for jaar, maand in maanden:
        vanaf = datetime(jaar, maand, 1, tzinfo=tijdzone)
        uit.append((f"{jaar:04d}-{maand:02d}", bereken_totalen(groepen[(jaar, maand)], vanaf)))
    return uit


# -- export -----------------------------------------------------------------

CSV_KOLOMMEN = (
    "start",
    "einde",
    "kwh_totaal",
    "kwh_zon",
    "kwh_net",
    "pct_zon",
    "kosten_eur",
    "besparing_eur",
    "laadstand_begin",
    "laadstand_eind",
    "bijgeladen_pct",
    "ere_eur",
    "peblar_kwh",
    "afwijking_pct",
    "controle_afwijking",
    "splitsing_onvolledig",
    "tarief_net",
    "dynamisch_pct",
    "gast",
)


def _csv_waarde(waarde: Any) -> str:
    if waarde is None:
        return ""
    if isinstance(waarde, bool):
        return "ja" if waarde else "nee"
    if isinstance(waarde, float):
        waarde += 0.0  # geen "-0"
        return f"{waarde:.3f}".rstrip("0").rstrip(".").replace(".", ",")
    return str(waarde)


def naar_csv(records: Iterable[Sessierecord], tijdzone: tzinfo) -> str:
    """CSV voor Nederlandse Excel: puntkomma als scheiding, komma als decimaal."""
    buffer = io.StringIO()
    schrijver = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    schrijver.writerow(CSV_KOLOMMEN)
    for record in sorted(records, key=lambda r: _utc(r.start)):
        rij = record.samenvatting()
        rij["start"] = record.start.astimezone(tijdzone).strftime("%Y-%m-%d %H:%M")
        rij["einde"] = record.einde.astimezone(tijdzone).strftime("%Y-%m-%d %H:%M")
        schrijver.writerow(_csv_waarde(rij[kolom]) for kolom in CSV_KOLOMMEN)
    return buffer.getvalue()

