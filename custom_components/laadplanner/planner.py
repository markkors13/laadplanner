"""Planner: kiest per cyclus precies één laadstrategie.

Pure Python zonder afhankelijkheid van Home Assistant, zodat alles
unit-testbaar is. De eerste regel die geldt wint:

1. Onbekend      laadpaal niet bereikbaar (niets aansturen)
2. Nu maximaal   schakelaar aan
3. Gast          een gastauto aan de laadpaal: vol vermogen (of alleen zon,
                 als dat zo ingesteld is), in piekuren alleen zon. Doelen en
                 boost gelden voor de eigen auto en tellen dan niet.
4. Boost         schakelaar aan, tot het boostdoel gehaald is
5. Doel          doel anders niet op tijd haalbaar (in piekuren alleen als
                 de tijd buiten de piek niet meer genoeg is)
6. Voorverwarmen binnen het venster vóór vertrek, als het doel dat wil
7. Netblok       binnen een netblok (niet in piekuren), en alleen als het
                 doel energie nodig heeft
8. Goedkoop      met dynamische prijzen: binnen de goedkoopste uren die samen
                 genoeg laadtijd geven voor het doel
9. Piek          in piekuren met de auto aangesloten: alleen zon
10. Zon          alle andere gevallen

Piekuren tellen niet mee als laadtijd: de laatste starttijd van het netladen
schuift zo ver naar voren als nodig om om de piek heen te laden.

Met dynamische prijzen kiest de planner tussen nu en vertrek − marge de
goedkoopste uren (buiten de piek) die samen de benodigde energie leveren.
Met het dynamische tarief wordt gesaldeerd: een kWh zon in de auto kost dan de
uurprijs van dat moment, net als netstroom. Verwachte zon maakt een uur dus
niet goedkoper en gaat niet van de benodigde energie af; zon die toch komt,
verlaagt bij de volgende cyclus vanzelf wat nog nodig is.
De laatste starttijd blijft het vangnet: lukt het niet in de goedkope uren,
dan laadt Doel alsnog op tijd.

Alle tijdrekening gebeurt in UTC; vertrektijden komen als lokale,
timezone-aware tijden binnen.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from .doelen import Vertrek
from .piek import Blok, piek_einde, start_voor, vrije_tijd
from .prijzen import Prijs, goedkoopste_blokken, in_blok, prijs_op
from .verloop import bereken_verloop
from .zonprognose import Periode, verwachte_zonne_energie


class Strategie(StrEnum):
    """Laadstrategie. De waarde is de state van de strategie-sensor."""

    NU_MAXIMAAL = "nu_maximaal"
    GAST = "gast"
    BOOST = "boost"
    DOEL = "doel"
    VOORVERWARMEN = "voorverwarmen"
    NETBLOK = "netblok"
    GOEDKOOP = "goedkoop"
    PIEK = "piek"
    ZON = "zon"
    ONBEKEND = "onbekend"


# Strategieën die de gebruiker zelf aan- of uitzet (de gastschakelaar ook).
# Een wissel van of naar zo'n strategie gaat direct, zonder hysterese.
HANDMATIGE_STRATEGIEEN: frozenset[Strategie] = frozenset(
    {Strategie.NU_MAXIMAAL, Strategie.GAST, Strategie.BOOST}
)

# Laadstanden die minder dan dit onder het doel liggen gelden als gehaald.
LAADSTAND_TOLERANTIE = 0.5


@dataclass(frozen=True, slots=True)
class PlannerInput:
    """Alles wat de planner over het moment moet weten."""

    nu: datetime
    laadpaal_beschikbaar: bool
    auto_aangesloten: bool
    nu_maximaal: bool
    laadstand: float | None = None
    laadstand_verouderd: bool = False
    vertrek: Vertrek | None = None
    netblok_actief: bool = False
    # Solcast-perioden; leeg = geen zon meetellen.
    zon_perioden: tuple[Periode, ...] = ()
    # Laadlimiet die in de auto is ingesteld; daarboven laadt de auto niet.
    laadlimiet: float | None = None
    # Boost: vol vermogen tot deze laadstand (%); None = boost uit.
    boost_tot: float | None = None
    # Piekblokken op het net (UTC, op volgorde, samengevoegd).
    piek: tuple[Blok, ...] = ()
    # Dynamische stroomprijzen (UTC, op volgorde); leeg = niet op prijs plannen.
    prijzen: tuple[Prijs, ...] = ()
    # Een gastauto aan de laadpaal; laadstand, laadlimiet en vertrek horen
    # dan bij de eigen auto, die niet aangesloten is.
    gast: bool = False
    # Een gast laadt alleen op zon in plaats van op vol vermogen.
    gast_alleen_zon: bool = False


@dataclass(frozen=True, slots=True)
class PlannerConfig:
    """Instellingen van de planner."""

    hysterese: timedelta = timedelta(minutes=5)
    capaciteit_kwh: float = 70.0
    max_vermogen_kw: float = 11.0
    rendement: float = 0.90
    marge: timedelta = timedelta(minutes=30)
    voorverwarmen: timedelta = timedelta(minutes=30)
    verouderd_toeslag: float = 0.10
    huisverbruik_kw: float = 0.4
    # Onder dit overschot laadt de auto niet op zon (6 A, 1 fase).
    min_zon_kw: float = 1.4


@dataclass(frozen=True, slots=True)
class Doelplan:
    """Berekening voor het eerstvolgende vertrek."""

    vertrek: Vertrek
    benodigde_energie_kwh: float
    laatste_start: datetime | None
    verwachte_laadstand: float
    haalbaar: bool
    zon_energie_kwh: float = 0.0
    # Doel na begrenzing op de laadlimiet van de auto.
    effectief_doel: float | None = None
    # Goedkoopste netlaadblokken (UTC). None = niet op prijs gepland (geen
    # prijzen, of de prijzen reiken niet tot het vertrek).
    goedkope_blokken: tuple[Blok, ...] | None = None
    # Er zijn prijzen, maar nog niet tot het vertrek (de prijzen van morgen
    # komen rond 13:00): tot dan staat alleen de laatste starttijd in het plan.
    wacht_op_prijzen: bool = False

    def netladen_vanaf(self, nu: datetime) -> datetime | None:
        """Wanneer het netladen begint: het eerste goedkope blok, uiterlijk de laatste start."""
        if self.laatste_start is None:
            return None
        start = self.laatste_start
        nu = _utc(nu)
        for blok_start, blok_einde in self.goedkope_blokken or ():
            if blok_einde > nu:
                eerst = max(blok_start, nu).astimezone(start.tzinfo)
                return min(eerst, start)
        return start


@dataclass(frozen=True, slots=True)
class Beslissing:
    """Uitkomst van de planner."""

    strategie: Strategie
    reden: str
    sinds: datetime
    doelplan: Doelplan | None = None


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


_DAGEN = ("ma", "di", "wo", "do", "vr", "za", "zo")
_MAANDEN = ("jan", "feb", "mrt", "apr", "mei", "jun", "jul", "aug", "sep", "okt", "nov", "dec")


def _klok(moment: datetime, referentie: datetime, nu: datetime) -> str:
    """Tijdstip in de tijdzone van `referentie` (de lokale vertrektijd).

    Vandaag alleen HH:MM; "morgen"/"gisteren HH:MM"; binnen een week de dag
    erbij ("ma 06:35"), daarna ook de datum ("ma 14 dec 06:35").
    """
    lokaal = moment.astimezone(referentie.tzinfo)
    klok = lokaal.strftime("%H:%M")
    dagen = (lokaal.date() - nu.astimezone(referentie.tzinfo).date()).days
    if dagen == 0:
        return klok
    if dagen == 1:
        return f"morgen {klok}"
    if dagen == -1:
        return f"gisteren {klok}"
    dag = _DAGEN[lokaal.weekday()]
    if 1 < dagen < 7:
        return f"{dag} {klok}"
    return f"{dag} {lokaal.day} {_MAANDEN[lokaal.month - 1]} {klok}"


def _laatste_start(
    nu: datetime,
    vertrek: datetime,
    energie: float,
    perioden: tuple[Periode, ...],
    config: PlannerConfig,
    piek: tuple[Blok, ...] = (),
) -> tuple[datetime, float]:
    """Laatste start van netladen en de zon-kWh die daarvóór verwacht wordt.

    Zoekt het laatste moment s waarop zon(nu → s) + P × (vertrek − marge − s)
    nog de benodigde energie oplevert. Zon is begrensd op P, dus die functie
    daalt met s en binair zoeken is exact genoeg. Zon na s telt niet: dan laadt
    de auto al op vol vermogen. Piekblokken tellen niet als laadtijd.
    """
    p = config.max_vermogen_kw
    eind = vertrek - config.marge
    zonder_zon = start_voor(eind, timedelta(hours=energie / p), piek)
    if not perioden or zonder_zon >= eind:
        return zonder_zon, 0.0

    def zon(tot: datetime) -> float:
        return verwachte_zonne_energie(
            perioden, nu, tot, config.huisverbruik_kw, config.min_zon_kw, p
        )

    def genoeg(s: datetime) -> bool:
        net_uren = vrije_tijd(s, eind, piek).total_seconds() / 3600
        return zon(s) + p * net_uren >= energie

    if zonder_zon <= nu or not genoeg(nu):
        # Zon helpt niet meer op tijd: rekenen als zonder zon.
        return zonder_zon, 0.0
    laag, hoog = nu, eind
    if genoeg(hoog):
        # De zon alleen is genoeg; geen netladen nodig.
        return hoog, min(zon(hoog), energie)
    while hoog - laag > timedelta(seconds=30):
        midden = laag + (hoog - laag) / 2
        if genoeg(midden):
            laag = midden
        else:
            hoog = midden
    zon_kwh = min(zon(laag), energie)
    if zon_kwh <= 0:
        return zonder_zon, 0.0
    return laag, zon_kwh


def bereken_doelplan(
    nu: datetime,
    vertrek: Vertrek,
    laadstand: float | None,
    verouderd: bool,
    config: PlannerConfig,
    zon_perioden: tuple[Periode, ...] = (),
    laadlimiet: float | None = None,
    piek: tuple[Blok, ...] = (),
    prijzen: tuple[Prijs, ...] = (),
) -> Doelplan:
    """Benodigde energie (netzijde), laatste starttijd en verwachte laadstand.

    E_nodig = max(doel − nu, 0) / 100 × C / η, plus een toeslag als de
    meting verouderd is. Onbekende laadstand telt als 0 %. Verwachte zon
    vóór de laatste start schuift die start naar achteren. Een doel boven de
    laadlimiet van de auto telt als die limiet: verder laadt de auto niet.
    """
    huidig = 0.0 if laadstand is None else laadstand
    plafond = 100.0 if laadlimiet is None else max(min(laadlimiet, 100.0), 0.0)
    doel = min(float(vertrek.laadstand), plafond)
    tekort = max(doel - huidig, 0.0)
    energie = tekort / 100 * config.capaciteit_kwh / config.rendement
    if verouderd and laadstand is not None:
        energie *= 1 + config.verouderd_toeslag

    laatste_start: datetime | None = None
    zon_kwh = 0.0
    goedkoop: tuple[Blok, ...] | None = None
    if energie > 0:
        start, zon_kwh = _laatste_start(
            _utc(nu), _utc(vertrek.tijd), energie, zon_perioden, config, piek
        )
        laatste_start = start.astimezone(vertrek.tijd.tzinfo)
        if prijzen:
            # Salderen: zon kost de uurprijs, dus alle energie uit de goedkoopste
            # uren; verwachte zon telt niet als gratis.
            goedkoop = goedkoopste_blokken(
                nu,
                _utc(vertrek.tijd) - config.marge,
                timedelta(hours=energie / config.max_vermogen_kw),
                prijzen,
                piek,
            )

    # Haalbaar: met vol vermogen vanaf nu komt de auto op tijd bij het doel.
    resterend_uur = max((_utc(vertrek.tijd) - _utc(nu)).total_seconds(), 0) / 3600
    bij_te_laden = resterend_uur * config.max_vermogen_kw * config.rendement
    maximaal = (
        huidig
        if huidig >= plafond
        else min(plafond, huidig + bij_te_laden / config.capaciteit_kwh * 100)
    )
    # Verwacht bij vertrek: netladen tot het doel, plus al het zon-overschot
    # (ook boven het doel) tot de laadlimiet van de auto.
    verwacht = bereken_verloop(
        nu,
        vertrek.tijd,
        huidig,
        zon_perioden,
        nu if laatste_start is None else laatste_start,
        doel,
        max_laad_kw=config.max_vermogen_kw,
        rendement=config.rendement,
        capaciteit_kwh=config.capaciteit_kwh,
        huisverbruik_kw=config.huisverbruik_kw,
        min_laad_kw=config.min_zon_kw,
        limiet=plafond,
        piek=piek,
        deadline=_utc(vertrek.tijd) - config.marge,
        netblokken=goedkoop or (),
    )[-1].laadstand
    return Doelplan(
        vertrek=vertrek,
        benodigde_energie_kwh=round(energie, 3),
        laatste_start=laatste_start,
        verwachte_laadstand=round(verwacht, 1),
        haalbaar=maximaal >= doel - LAADSTAND_TOLERANTIE,
        zon_energie_kwh=round(zon_kwh, 3),
        effectief_doel=doel,
        goedkope_blokken=goedkoop,
        wacht_op_prijzen=bool(prijzen) and energie > 0 and goedkoop is None,
    )


def boost_plafond(boost_tot: float, laadlimiet: float | None) -> float:
    """Boostdoel, begrensd op de laadlimiet van de auto."""
    if laadlimiet is None:
        return boost_tot
    return min(boost_tot, max(laadlimiet, 0.0))


def boost_gehaald(
    laadstand: float | None, boost_tot: float, laadlimiet: float | None
) -> bool:
    """Is de boost klaar? Een onbekende laadstand telt als niet gehaald."""
    if laadstand is None:
        return False
    return laadstand >= boost_plafond(boost_tot, laadlimiet) - LAADSTAND_TOLERANTIE


def _piek_te_krap(
    nu: datetime, doelplan: Doelplan, invoer: PlannerInput, config: PlannerConfig
) -> bool:
    """Haalt alleen de tijd buiten de piek het doel niet meer? Dan in de piek laden.

    Zon telt hier niet mee: piekuren vallen 's avonds, en een gemist doel is
    erger dan wat netstroom in de piek.
    """
    eind = _utc(doelplan.vertrek.tijd) - config.marge
    vrij_uur = vrije_tijd(nu, eind, invoer.piek).total_seconds() / 3600
    return vrij_uur * config.max_vermogen_kw < doelplan.benodigde_energie_kwh - 0.01


def _kandidaat(
    invoer: PlannerInput, doelplan: Doelplan | None, config: PlannerConfig
) -> tuple[Strategie, str]:
    """Voorrangsregels: de eerste regel die geldt wint."""
    if not invoer.laadpaal_beschikbaar:
        return Strategie.ONBEKEND, "Laadpaal niet bereikbaar"

    if invoer.nu_maximaal:
        if invoer.auto_aangesloten:
            return Strategie.NU_MAXIMAAL, "Nu maximaal laden staat aan"
        return Strategie.NU_MAXIMAAL, "Nu maximaal laden staat aan; wacht op de auto"

    nu = _utc(invoer.nu)
    piek_tot = piek_einde(nu, invoer.piek)
    if invoer.gast and invoer.auto_aangesloten:
        if piek_tot is not None:
            return (
                Strategie.PIEK,
                f"Gastauto; piekuren tot {_klok(piek_tot, invoer.nu, nu)}: alleen zon",
            )
        if invoer.gast_alleen_zon:
            return Strategie.ZON, "Gastauto: laden op zon"
        return Strategie.GAST, "Gastauto: laden op vol vermogen"

    if invoer.boost_tot is not None:
        plafond = boost_plafond(invoer.boost_tot, invoer.laadlimiet)
        if not invoer.auto_aangesloten:
            return Strategie.BOOST, f"Boost tot {plafond:.0f}%; wacht op de auto"
        if invoer.laadstand is None:
            return Strategie.BOOST, f"Boost tot {plafond:.0f}%; laadstand onbekend"
        return Strategie.BOOST, f"Boost tot {plafond:.0f}%: nu {invoer.laadstand:.0f}%"

    if doelplan is not None:
        vertrek = doelplan.vertrek
        doel = f"{vertrek.laadstand}% om {_klok(vertrek.tijd, vertrek.tijd, nu)}"

        if (
            doelplan.laatste_start is not None
            and nu >= _utc(doelplan.laatste_start)
            and (piek_tot is None or _piek_te_krap(nu, doelplan, invoer, config))
        ):
            if not doelplan.haalbaar:
                return (
                    Strategie.DOEL,
                    f"Doel {doel} niet haalbaar; verwacht "
                    f"{doelplan.verwachte_laadstand:.0f}% bij vertrek",
                )
            if piek_tot is not None:
                return (
                    Strategie.DOEL,
                    f"Doel {doel}: netladen in de piekuren, anders niet op tijd",
                )
            return (
                Strategie.DOEL,
                f"Doel {doel}: netladen sinds "
                f"{_klok(doelplan.laatste_start, vertrek.tijd, nu)}",
            )

        if vertrek.voorverwarmen and config.voorverwarmen > timedelta(0):
            venster_start = _utc(vertrek.tijd) - config.voorverwarmen
            if venster_start <= nu < _utc(vertrek.tijd):
                return (
                    Strategie.VOORVERWARMEN,
                    f"Voorverwarmen voor vertrek om {_klok(vertrek.tijd, vertrek.tijd, nu)}",
                )

        if (
            invoer.netblok_actief
            and piek_tot is None
            and doelplan.benodigde_energie_kwh > 0
        ):
            return (
                Strategie.NETBLOK,
                f"Netblok: {doelplan.benodigde_energie_kwh:.1f} kWh nodig voor doel {doel}",
            )

        blok = (
            in_blok(nu, doelplan.goedkope_blokken)
            if doelplan.goedkope_blokken and invoer.auto_aangesloten
            else None
        )
        if blok is not None:
            prijs = prijs_op(nu, invoer.prijzen)
            bedrag = "" if prijs is None else f" (€ {prijs:.3f}/kWh)".replace(".", ",")
            return (
                Strategie.GOEDKOOP,
                f"Goedkoopste uren{bedrag}: netladen tot "
                f"{_klok(blok[1], vertrek.tijd, nu)} voor doel {doel}",
            )

    if invoer.auto_aangesloten and piek_tot is not None:
        referentie = invoer.nu if doelplan is None else doelplan.vertrek.tijd
        reden = f"Piekuren tot {_klok(piek_tot, referentie, nu)}: geen netladen"
        if doelplan is not None and doelplan.laatste_start is not None:
            vertrek = doelplan.vertrek
            start = _utc(doelplan.netladen_vanaf(nu))
            wanneer = (
                f"vanaf {_klok(start, vertrek.tijd, nu)}" if start > piek_tot else "na de piek"
            )
            reden += (
                f"; doel {vertrek.laadstand}% om "
                f"{_klok(vertrek.tijd, vertrek.tijd, nu)} blijft haalbaar, netladen {wanneer}"
            )
        return Strategie.PIEK, reden

    if invoer.auto_aangesloten:
        if doelplan is not None and doelplan.laatste_start is not None:
            zon = (
                f" ({doelplan.zon_energie_kwh:.1f} kWh zon verwacht)"
                if doelplan.zon_energie_kwh > 0
                else ""
            )
            goedkoop = " (goedkoopste uren)" if doelplan.goedkope_blokken else ""
            vanaf = _klok(doelplan.netladen_vanaf(nu), doelplan.vertrek.tijd, nu)
            if doelplan.wacht_op_prijzen:
                return (
                    Strategie.ZON,
                    f"Laden op zon; netladen uiterlijk vanaf {vanaf}{zon}. "
                    "De goedkoopste uren volgen zodra de prijzen tot vertrek bekend zijn",
                )
            return (
                Strategie.ZON,
                f"Laden op zon; netladen vanaf {vanaf}{goedkoop}{zon}",
            )
        return Strategie.ZON, "Laden op zon"
    return Strategie.ZON, "Geen auto aangesloten; laadpaal staat klaar op zon"


def pas_hysterese_toe(
    kandidaat: Beslissing,
    vorige: Beslissing | None,
    nu: datetime,
    hysterese: timedelta,
    handmatig: frozenset[Strategie] = HANDMATIGE_STRATEGIEEN,
) -> Beslissing:
    """Houd een strategie minimaal `hysterese` vast om pendelen te voorkomen.

    Geen hysterese bij: de eerste beslissing, een wissel van of naar
    Onbekend, en een wissel van of naar een handmatige strategie.
    De verstreken tijd wordt in UTC berekend, zodat een zomertijdwissel
    geen verschil maakt. Het doelplan is altijd dat van de kandidaat.
    """
    if vorige is None:
        return kandidaat
    if kandidaat.strategie == vorige.strategie:
        return replace(kandidaat, sinds=vorige.sinds)
    vrij = {Strategie.ONBEKEND, *handmatig}
    if kandidaat.strategie in vrij or vorige.strategie in vrij:
        return kandidaat

    verstreken = _utc(nu) - _utc(vorige.sinds)
    if verstreken >= hysterese:
        return kandidaat
    rest = int((hysterese - verstreken).total_seconds())
    return replace(
        vorige,
        reden=(
            f"Hysterese: {vorige.strategie.value} blijft nog {rest} s staan "
            f"(daarna {kandidaat.strategie.value})"
        ),
        doelplan=kandidaat.doelplan,
    )


def plan(
    invoer: PlannerInput,
    vorige: Beslissing | None = None,
    config: PlannerConfig | None = None,
) -> Beslissing:
    """Kies de strategie voor dit moment."""
    config = config or PlannerConfig()
    _utc(invoer.nu)
    if vorige is not None:
        _utc(vorige.sinds)

    doelplan = None
    if invoer.vertrek is not None:
        doelplan = bereken_doelplan(
            invoer.nu,
            invoer.vertrek,
            invoer.laadstand,
            invoer.laadstand_verouderd,
            config,
            invoer.zon_perioden,
            invoer.laadlimiet,
            invoer.piek,
            invoer.prijzen,
        )

    strategie, reden = _kandidaat(invoer, doelplan, config)
    kandidaat = Beslissing(
        strategie=strategie, reden=reden, sinds=invoer.nu, doelplan=doelplan
    )
    return pas_hysterese_toe(kandidaat, vorige, invoer.nu, config.hysterese)
