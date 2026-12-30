"""Coordinator: leest de bronnen, schat de laadstand, plant en stuurt de Peblar aan."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfPower,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .actuator import (
    Aanroep,
    PeblarInstellingen,
    PeblarToestand,
    Rol,
    Herstelbewaking,
    benodigde_aanroepen,
    beschrijf_afwijking,
    gewenste_instellingen,
)
from .const import (
    CONF_AUTO_BEREIK_VOL,
    CONF_AUTO_LAADLIMIET,
    CONF_AUTO_LAADSTAND,
    CONF_AUTO_LAATST_BIJGEWERKT,
    CONF_AUTO_VERBINDING,
    CONF_CAPACITEIT_KWH,
    CONF_ERE,
    CONF_HYSTERESE_MIN,
    CONF_INTERVAL_S,
    CONF_MARGE_MIN,
    CONF_MAX_STROOM,
    CONF_MAX_VERMOGEN_KW,
    CONF_NET_VERMOGEN,
    CONF_NETBLOK,
    CONF_PEBLAR_ENERGIE_TOTAAL,
    CONF_PEBLAR_LADEN,
    CONF_PEBLAR_LIMIETBRON,
    CONF_PEBLAR_MODUS,
    CONF_PEBLAR_NET_DOEL,
    CONF_PEBLAR_STATUS,
    CONF_PEBLAR_STROOM,
    CONF_PEBLAR_VERMOGEN,
    CONF_POLL_MIN,
    CONF_PV_VERMOGEN,
    CONF_RENDEMENT_PCT,
    CONF_HUISVERBRUIK_W,
    CONF_DYNAMISCH_TOT,
    CONF_KOSTEN_PRIJS_ENTITEIT,
    CONF_PRIJS_ENTITEIT,
    CONF_PRIJZEN_ACTIEF,
    CONF_SOLCAST_ACTIEF,
    CONF_SOLCAST_ENTITEITEN,
    CONF_SOLCAST_SCHATTING,
    CONF_TARIEVEN,
    DOMAIN,
    EVENT_SESSIE,
    EXPORT_BESTAND,
    CONF_MELDING_DIENST,
    MELDING_AFWIJKING,
    MELDING_BOOST,
    MELDING_GAST,
    MELDING_MODBUS,
    MELDING_SOORT,
    MELDING_SOORTEN,
    PANEEL_URL,
    MELDING_ONBEREIKBAAR,
    MELDING_ONHAALBAAR,
    ONBEREIKBAAR_MELDING_NA_S,
    OPSLAG_SLEUTEL,
    OPSLAG_VERSIE,
    PEBLAR_LIMIETBRON_MODBUS,
    PEBLAR_STATUS_GEEN_AUTO,
    PEBLAR_STATUS_LADEN,
    STANDAARD_CAPACITEIT_KWH,
    STANDAARD_HYSTERESE_MIN,
    STANDAARD_INTERVAL_S,
    STANDAARD_MARGE_MIN,
    STANDAARD_MAX_STROOM,
    STANDAARD_MAX_VERMOGEN_KW,
    STANDAARD_POLL_MIN,
    STANDAARD_RENDEMENT_PCT,
    STANDAARD_HUISVERBRUIK_W,
    STANDAARD_SOLCAST_ENTITEITEN,
    STANDAARD_DYNAMISCH_TOT,
    STANDAARD_KOSTEN_PRIJS_ENTITEIT,
    STANDAARD_PRIJS_ENTITEIT,
    STANDAARD_SOLCAST_SCHATTING,
    MIN_STROOM,
    STANDAARD_BOOST_LAADSTAND,
    STANDAARD_VOORVERWARMEN_MIN,
    TELLER_BEWAARTIJD_UUR,
    VEROUDERD_NA_UUR,
)
from .gast import (
    GAST_NA,
    STANDAARD_GAST_LADEN,
    GastLaden,
    eigen_auto_los,
    eigen_teller,
    is_gast,
)
from .meldingen import async_toestellen, ontvangers, opgeschoond, startinstellingen
from .doelen import (
    EenmaligDoel,
    TerugkerendDoel,
    Vertrek,
    migreer_oude_doelen,
    verwijder_verlopen,
    volgend_vertrek,
)
from .planner import (
    Beslissing,
    PlannerConfig,
    PlannerInput,
    Strategie,
    boost_gehaald,
    plan,
)
from .schatting import (
    Anker,
    TellerMeting,
    is_verouderd,
    schat_laadstand,
    voeg_tellermeting_toe,
    werk_anker_bij,
    leer_rendement,
)
from .piek import STANDAARD_PIEKUREN, Blok, PiekInstelling, blokken_uit_instellingen
from .prijzen import Prijs, lees_prijzen, prijzen_naar_opslag
from .configuratie import CONFIGURATIE, Contract, lees_contract
from .zonprognose import Periode, lees_perioden
from .sessie import (
    MAX_GAT,
    STANDAARD_TARIEVEN,
    ActieveSessie,
    Sessierecord,
    Tarief,
    Totalen,
    bereken_totalen,
    maak_record,
    naar_csv,
    periode_start,
    sluit_af,
    werk_eindstand_bij,
)

_LOGGER = logging.getLogger(__name__)

ONGELDIG = (None, STATE_UNAVAILABLE, STATE_UNKNOWN)

# Zo lang krijgt de Peblar om een geschreven instelling als state te melden.
WACHTTIJD_NA_SCHRIJVEN = timedelta(seconds=60)

# Meldt de eigen auto na het aansluiten "niet aangesloten", dan wordt zijn
# cloud op deze momenten ververst, voordat het een gast wordt (GAST_NA).
GAST_VERVERS_NA = (timedelta(minutes=1), GAST_NA - timedelta(minutes=1))

# Meldingsoorten die er waren voordat de opslag ze bijhield.
MELDING_SOORTEN_VOOR_GAST = ("boost", "onhaalbaar", "afwijking", "onbereikbaar")

ROL_NAAR_CONF: dict[Rol, str] = {
    Rol.MODUS: CONF_PEBLAR_MODUS,
    Rol.STROOM: CONF_PEBLAR_STROOM,
    Rol.NET_DOEL: CONF_PEBLAR_NET_DOEL,
    Rol.LADEN: CONF_PEBLAR_LADEN,
}

type LaadplannerConfigEntry = ConfigEntry[LaadplannerCoordinator]


@dataclass(slots=True)
class LaadplannerData:
    """Resultaat van één cyclus."""

    beslissing: Beslissing
    regeling_actief: bool
    laadpaal_status: str | None
    auto_aangesloten: bool
    laadvermogen_w: float | None
    net_vermogen_w: float | None
    pv_vermogen_w: float | None
    laadstand_geschat: float | None
    laadstand_gemeten: float | None
    laadstand_gemeten_op: datetime | None
    laadstand_verouderd: bool
    vertrek: Vertrek | None
    vermogen_zon_w: float = 0.0
    vermogen_net_w: float = 0.0
    lopende_sessie: Sessierecord | None = None
    totaal_maand: Totalen = Totalen()
    totaal_jaar: Totalen = Totalen()
    laatste_sessie: Sessierecord | None = None
    energie_zon_kwh: float = 0.0
    energie_net_kwh: float = 0.0
    rendement: float = 0.9
    rendement_geleerd: bool = False
    rendement_metingen: int = 0
    rendement_laatste_meting: float | None = None
    zon_voorspelling: bool = False
    # Peblar volgt het plan niet (na herhaald terugzetten); leesbare uitleg.
    afwijking: str | None = None
    # Er hangt een gastauto aan de laadpaal (niet de eigen auto).
    gast: bool = False


class LaadplannerCoordinator(DataUpdateCoordinator[LaadplannerData]):
    """Eén cyclus: lezen → schatten → plannen → (alleen bij hoofdschakelaar aan) schrijven."""

    config_entry: LaadplannerConfigEntry

    def __init__(self, hass: HomeAssistant, entry: LaadplannerConfigEntry) -> None:
        interval = entry.options.get(CONF_INTERVAL_S, STANDAARD_INTERVAL_S)
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=interval),
        )
        self.regeling_actief = False
        self.nu_maximaal = False
        self.boost = False
        self._vorige: Beslissing | None = None
        self._vorige_status: str | None = None
        self._onbereikbaar_sinds: datetime | None = None
        self._melding_onbereikbaar = False
        self._melding_onhaalbaar_voor: datetime | None = None
        self._laatst_geschreven: PeblarInstellingen | None = None
        self._geschreven_op: datetime | None = None
        self._herstel = Herstelbewaking()
        self._afwijking: str | None = None
        self._laatste_poll: datetime | None = None
        self._tellermetingen: list[TellerMeting] = []
        # Gastauto: is het nu een gast, en hoe vaak is de eigen auto ververst
        # sinds het aansluiten.
        self.gast = False
        self._gast_verversingen = 0

        # Opgeslagen in de Store.
        self._store: Store[dict[str, Any]] = Store(hass, OPSLAG_VERSIE, OPSLAG_SLEUTEL)
        self.terugkerend: list[TerugkerendDoel] = []
        self.voorverwarmen_min: int = STANDAARD_VOORVERWARMEN_MIN
        self.boost_laadstand: int = STANDAARD_BOOST_LAADSTAND
        self.eenmalig: list[EenmaligDoel] = []
        self.anker: Anker | None = None
        self.sessies: list[Sessierecord] = []
        self.actieve_sessie: ActieveSessie | None = None
        # Oplopende tellers voor het Energy-dashboard.
        self.energie_zon_kwh = 0.0
        self.energie_net_kwh = 0.0
        # Zelflerend rendement (None = nog niets geleerd: optie geldt).
        self.rendement_geleerd: float | None = None
        self.rendement_metingen = 0
        self.rendement_laatste_meting: float | None = None
        self.leerbasis: Anker | None = None
        # Sinds wanneer de auto onafgebroken aangesloten is (None = los).
        self.aangesloten_sinds: datetime | None = None
        # Laatst gebruikte zonnevoorspelling (voor het paneel).
        self.zon_perioden: tuple[Periode, ...] = ()
        self.prijzen: tuple[Prijs, ...] = ()
        # Laatst gelezen prijzen (ook opgeslagen): reserve zolang de prijssensor
        # er niet is, bijvoorbeeld vlak na een herstart.
        self._bewaarde_prijzen: tuple[Prijs, ...] = ()
        # Pushmeldingen per telefoon: {dienst: {"aan", "soorten"}}.
        self.meldingen: dict[str, dict[str, Any]] = {}
        # Piekuren (in het paneel ingesteld) en de blokken daaruit.
        self.piek_aan: bool = True
        self.piekuren: list[PiekInstelling] = list(STANDAARD_PIEKUREN)
        self.piek_blokken: tuple[Blok, ...] = ()
        # Gastauto: handmatige keuze (None = automatisch; geldt tot het
        # loskoppelen), hoe een gast laadt en alle energie van afgesloten
        # gastsessies (gaat af van de teller voor de schatting).
        self.gast_handmatig: bool | None = None
        self.gast_laden: GastLaden = STANDAARD_GAST_LADEN
        self.gast_kwh = 0.0

    # -- opslag -------------------------------------------------------------

    async def async_laad_opslag(self) -> None:
        """Herstel doelen en anker na een herstart."""
        data = await self._store.async_load() or {}
        if "terugkerend" in data:
            self.terugkerend = [
                doel
                for item in data["terugkerend"]
                if (doel := TerugkerendDoel.van_dict(item)) is not None
            ]
        elif "doelen" in data:
            # Oude opslag met vaste werkdagen/weekend-doelen.
            self.terugkerend = migreer_oude_doelen(data["doelen"])
            _LOGGER.info("Doelen voor werkdagen en weekend omgezet naar terugkerende doelen")
            self._bewaar()
        # Minimaal 5 min; uitzetten gaat per doel (oude waarde 0 = standaard).
        self.voorverwarmen_min = int(
            data.get("voorverwarmen_min") or STANDAARD_VOORVERWARMEN_MIN
        )
        if isinstance(piek := data.get("piek"), dict):
            self.piek_aan = bool(piek.get("aan", True))
            self.piekuren = [
                blok
                for item in piek.get("blokken", [])
                if (blok := PiekInstelling.van_dict(item)) is not None
            ]
        self.boost_laadstand = int(
            data.get("boost_laadstand", STANDAARD_BOOST_LAADSTAND)
        )
        self.eenmalig = [
            doel
            for item in data.get("eenmalig", [])
            if (doel := EenmaligDoel.van_dict(item)) is not None
        ]
        self.anker = Anker.van_dict(data.get("anker"))
        self.sessies = [
            record
            for item in data.get("sessies", [])
            if (record := Sessierecord.van_dict(item)) is not None
        ]
        self.actieve_sessie = ActieveSessie.van_dict(data.get("actieve_sessie"))
        # Een gast die al aan de laadpaal hing: geen nieuwe melding na een herstart.
        self.gast = self.actieve_sessie is not None and self.actieve_sessie.gast
        self.energie_zon_kwh = float(data.get("energie_zon_kwh", 0.0))
        self.energie_net_kwh = float(data.get("energie_net_kwh", 0.0))
        leren = data.get("rendement") or {}
        self.rendement_geleerd = leren.get("waarde")
        self.rendement_metingen = int(leren.get("metingen", 0))
        self.rendement_laatste_meting = leren.get("laatste_meting")
        self.leerbasis = Anker.van_dict(data.get("leerbasis"))
        sinds = data.get("aangesloten_sinds")
        self.aangesloten_sinds = dt_util.parse_datetime(sinds) if sinds else None
        gast = data.get("gast") or {}
        handmatig = gast.get("handmatig")
        self.gast_handmatig = None if handmatig is None else bool(handmatig)
        try:
            self.gast_laden = GastLaden(gast.get("laden", STANDAARD_GAST_LADEN))
        except ValueError:
            self.gast_laden = STANDAARD_GAST_LADEN
        self.gast_kwh = float(gast.get("kwh", 0.0))
        self._bewaarde_prijzen = lees_prijzen(data.get("prijzen"))
        if "meldingen" in data:
            self.meldingen = opgeschoond(data["meldingen"], MELDING_SOORTEN)
            # Nieuwe soorten krijgt elke telefoon die meldingen aan heeft. Een
            # opslag zonder lijst is van vóór de gastmelding.
            gezien = data.get("melding_soorten", MELDING_SOORTEN_VOOR_GAST)
            if nieuw := [soort for soort in MELDING_SOORTEN if soort not in gezien]:
                for item in self.meldingen.values():
                    if item["aan"]:
                        item["soorten"] = [
                            s for s in MELDING_SOORTEN if s in item["soorten"] or s in nieuw
                        ]
                self._bewaar()
        else:
            # Eerste keer: de telefoon uit de oude optie krijgt alle meldingen.
            oud = self.config_entry.options.get(CONF_MELDING_DIENST)
            start = (
                {}
                if oud == ""
                else startinstellingen(self.hass, oud, MELDING_SOORTEN)
            )
            if start is not None:
                self.meldingen = start
                self._bewaar()

    @callback
    def _opslag_data(self) -> dict[str, Any]:
        return {
            "terugkerend": [doel.naar_dict() for doel in self.terugkerend],
            "voorverwarmen_min": self.voorverwarmen_min,
            "piek": {
                "aan": self.piek_aan,
                "blokken": [blok.naar_dict() for blok in self.piekuren],
            },
            "boost_laadstand": self.boost_laadstand,
            "eenmalig": [doel.naar_dict() for doel in self.eenmalig],
            "anker": None if self.anker is None else self.anker.naar_dict(),
            "sessies": [record.naar_dict() for record in self.sessies],
            "actieve_sessie": None
            if self.actieve_sessie is None
            else self.actieve_sessie.naar_dict(),
            "energie_zon_kwh": self.energie_zon_kwh,
            "energie_net_kwh": self.energie_net_kwh,
            "rendement": {
                "waarde": self.rendement_geleerd,
                "metingen": self.rendement_metingen,
                "laatste_meting": self.rendement_laatste_meting,
            },
            "leerbasis": None if self.leerbasis is None else self.leerbasis.naar_dict(),
            "aangesloten_sinds": None
            if self.aangesloten_sinds is None
            else self.aangesloten_sinds.isoformat(),
            "meldingen": self.meldingen,
            "melding_soorten": list(MELDING_SOORTEN),
            "gast": {
                "handmatig": self.gast_handmatig,
                "laden": self.gast_laden.value,
                "kwh": self.gast_kwh,
            },
            "prijzen": prijzen_naar_opslag(self._bewaarde_prijzen, dt_util.utcnow()),
        }

    @callback
    def _bewaar(self, vertraging: float = 5) -> None:
        """Bewaar later; een eerder geplande schrijfactie gaat voor."""
        self._store.async_delay_save(self._opslag_data, vertraging)

    async def async_bewaar_nu(self) -> None:
        """Direct bewaren, bijvoorbeeld bij herladen van de integratie."""
        await self._store.async_save(self._opslag_data())

    # -- configuratie -------------------------------------------------------

    def _entiteit(self, conf: str) -> str | None:
        return self.config_entry.data.get(conf)

    def _optie(self, sleutel: str, standaard: Any) -> Any:
        return self.config_entry.options.get(sleutel, standaard)

    @property
    def _max_stroom(self) -> float:
        return float(self._optie(CONF_MAX_STROOM, STANDAARD_MAX_STROOM))

    @property
    def capaciteit_kwh(self) -> float:
        return float(self._optie(CONF_CAPACITEIT_KWH, STANDAARD_CAPACITEIT_KWH))

    @property
    def rendement(self) -> float:
        """Geleerd laadrendement, of de ingestelde startwaarde."""
        if self.rendement_geleerd is not None:
            return self.rendement_geleerd
        return float(self._optie(CONF_RENDEMENT_PCT, STANDAARD_RENDEMENT_PCT)) / 100

    @property
    def contract(self) -> Contract | None:
        """Stroomcontract uit Configuratie; None = de eigen opties gelden."""
        return lees_contract(self.hass.data.get(CONFIGURATIE), dt_util.now().date())

    @property
    def tarieven(self) -> list[Tarief]:
        if (contract := self.contract) is not None and contract.tarieven:
            return list(contract.tarieven)
        tarieven = [
            tarief
            for item in self._optie(CONF_TARIEVEN, [])
            if (tarief := Tarief.van_dict(item)) is not None
        ]
        return tarieven or list(STANDAARD_TARIEVEN)

    def planner_config(self) -> PlannerConfig:
        return PlannerConfig(
            hysterese=timedelta(minutes=self._optie(CONF_HYSTERESE_MIN, STANDAARD_HYSTERESE_MIN)),
            capaciteit_kwh=self.capaciteit_kwh,
            max_vermogen_kw=float(self._optie(CONF_MAX_VERMOGEN_KW, STANDAARD_MAX_VERMOGEN_KW)),
            rendement=self.rendement,
            marge=timedelta(minutes=self._optie(CONF_MARGE_MIN, STANDAARD_MARGE_MIN)),
            voorverwarmen=timedelta(minutes=self.voorverwarmen_min),
            huisverbruik_kw=float(
                self._optie(CONF_HUISVERBRUIK_W, STANDAARD_HUISVERBRUIK_W)
            )
            / 1000,
            min_zon_kw=MIN_STROOM * 230 / 1000,
        )

    def lees_prijzen(self) -> tuple[Prijs, ...]:
        """Uurprijzen uit de prijssensor, als plannen op prijs aan staat."""
        if not self.dynamisch:
            return ()
        state = self.hass.states.get(
            self._optie(CONF_PRIJS_ENTITEIT, STANDAARD_PRIJS_ENTITEIT)
        )
        gelezen = () if state is None else lees_prijzen(state.attributes.get("prices"))
        if gelezen:
            if gelezen != self._bewaarde_prijzen:
                self._bewaarde_prijzen = gelezen
                self._bewaar()
            prijzen = gelezen
        else:
            # Sensor (nog) niet beschikbaar: de laatst gelezen prijzen gelden nog,
            # want day-ahead-prijzen veranderen niet meer.
            prijzen = self._bewaarde_prijzen
        if (einde := self.dynamisch_einde) is not None:
            # Na de einddatum geldt het vaste contract: daar niet op uurprijs plannen.
            # Een vertrek daarna valt zo buiten de bekende prijzen.
            prijzen = tuple(p for p in prijzen if p.einde <= einde)
        return prijzen

    def _prijzen_voor(self, vertrek: Vertrek | None, prijzen: tuple[Prijs, ...]) -> tuple[Prijs, ...]:
        """Prijzen voor de planner. Valt het vertrek in het vaste contract, dan
        komen er nooit prijzen tot het vertrek: dan niet op prijs plannen (en
        het paneel niet laten wachten op prijzen die niet komen)."""
        einde = self.dynamisch_einde
        if vertrek is not None and einde is not None and vertrek.tijd >= einde:
            return ()
        return prijzen

    @property
    def dynamisch_einde(self) -> datetime | None:
        """Begin van het vaste contract (lokale middernacht); None = geen einde."""
        if (contract := self.contract) is not None:
            if (dag := contract.dynamisch_tot) is None:
                return None
        else:
            try:
                dag = date.fromisoformat(
                    str(self._optie(CONF_DYNAMISCH_TOT, STANDAARD_DYNAMISCH_TOT))
                )
            except ValueError:
                return None
        return datetime.combine(dag, time(0), tzinfo=dt_util.get_default_time_zone())

    @property
    def dynamisch(self) -> bool:
        """Dynamisch tarief (met salderen): plannen op uurprijs, net én zon
        kosten de actuele prijs. Na de einddatum geldt het vaste contract."""
        if not self._optie(CONF_PRIJZEN_ACTIEF, True):
            return False
        if (contract := self.contract) is not None:
            return contract.dynamisch
        einde = self.dynamisch_einde
        return einde is None or dt_util.now() < einde

    def actuele_prijs(self) -> float | None:
        """Actuele all-in stroomprijs voor de kosten; None = vast tarief."""
        if not self.dynamisch:
            return None
        waarde = self._state(
            entity_id=self._optie(CONF_KOSTEN_PRIJS_ENTITEIT, STANDAARD_KOSTEN_PRIJS_ENTITEIT)
        )
        try:
            prijs = float(waarde) if waarde is not None else None
        except ValueError:
            return None
        # Een prijs buiten ± € 5 is een storing, geen tarief.
        if prijs is None or not -5 <= prijs <= 5:
            return None
        return prijs

    def lees_zon_perioden(self, altijd: bool = False) -> tuple[Periode, ...]:
        """Solcast-perioden uit `detailedForecast`, als de voorspelling aan staat.

        `altijd` leest ze ook met de voorspelling uit (voor de grafiek).
        """
        if not altijd and not self._optie(CONF_SOLCAST_ACTIEF, False):
            return ()
        reeksen = []
        for entity_id in self._optie(CONF_SOLCAST_ENTITEITEN, STANDAARD_SOLCAST_ENTITEITEN):
            state = self.hass.states.get(entity_id)
            if state is not None:
                reeksen.append(state.attributes.get("detailedForecast"))
        return tuple(
            lees_perioden(
                reeksen, self._optie(CONF_SOLCAST_SCHATTING, STANDAARD_SOLCAST_SCHATTING)
            )
        )

    # -- lezen --------------------------------------------------------------

    def _state(self, conf: str | None = None, *, entity_id: str | None = None) -> str | None:
        entity_id = entity_id or (self._entiteit(conf) if conf else None)
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ONGELDIG:
            return None
        return state.state

    def getal(self, conf: str) -> float | None:
        waarde = self._state(conf)
        if waarde is None:
            return None
        try:
            return float(waarde)
        except ValueError:
            return None

    def _vermogen_w(self, conf: str) -> float | None:
        """Vermogen in W, ook als de sensor kW meldt."""
        waarde = self.getal(conf)
        if waarde is None:
            return None
        entity_id = self._entiteit(conf)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is not None and state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) == UnitOfPower.KILO_WATT:
            return waarde * 1000
        return waarde

    def _toestand(self) -> PeblarToestand:
        laden = self._state(CONF_PEBLAR_LADEN)
        return PeblarToestand(
            modus=self._state(CONF_PEBLAR_MODUS),
            stroom_a=self.getal(CONF_PEBLAR_STROOM),
            net_doel_w=self.getal(CONF_PEBLAR_NET_DOEL),
            laden_aan=None if laden is None else laden == STATE_ON,
        )

    def _meting(self) -> tuple[float | None, datetime | None]:
        """Laatste echte laadstand van de auto en het tijdstip ervan."""
        laadstand = self.getal(CONF_AUTO_LAADSTAND)
        if laadstand is None:
            return None, None
        tijd = None
        if (tekst := self._state(CONF_AUTO_LAATST_BIJGEWERKT)) is not None:
            tijd = dt_util.parse_datetime(tekst)
        if tijd is None and (entity_id := self._entiteit(CONF_AUTO_LAADSTAND)):
            if (state := self.hass.states.get(entity_id)) is not None:
                tijd = state.last_changed
        if tijd is not None and tijd.tzinfo is None:
            tijd = tijd.replace(tzinfo=dt_util.UTC)
        return laadstand, tijd

    def bereik_vol_km(self) -> float | None:
        """Geschat bereik met volle accu, voor doelen in km."""
        return self.getal(CONF_AUTO_BEREIK_VOL)

    def _netblok_actief(self) -> bool:
        entity_id = self._optie(CONF_NETBLOK, None)
        return bool(entity_id) and self._state(entity_id=entity_id) == STATE_ON

    # -- listeners ----------------------------------------------------------

    @callback
    def async_start_listeners(self) -> None:
        """Herbereken direct bij statuswijziging van laadpaal, auto of netblok."""
        entiteiten = [
            entity_id
            for conf in (CONF_PEBLAR_STATUS, CONF_AUTO_VERBINDING, CONF_AUTO_LAADSTAND)
            if (entity_id := self._entiteit(conf))
        ]
        if netblok := self._optie(CONF_NETBLOK, None):
            entiteiten.append(netblok)
        if not entiteiten:
            return

        @callback
        def _gewijzigd(event: Event[EventStateChangedData]) -> None:
            self.hass.async_create_task(self.async_request_refresh())

        self.config_entry.async_on_unload(
            async_track_state_change_event(self.hass, entiteiten, _gewijzigd)
        )

    # -- bediening ----------------------------------------------------------

    async def async_zet_regeling(self, aan: bool) -> None:
        """Hoofdschakelaar."""
        self.regeling_actief = aan
        self._laatst_geschreven = None
        self._herstel.reset()
        if not aan:
            self._afwijking_opgelost()
        if aan and self._state(CONF_PEBLAR_LIMIETBRON) == PEBLAR_LIMIETBRON_MODBUS:
            _LOGGER.warning(
                "Limietbron van de Peblar is %s: een ander systeem (EVCC?) stuurt "
                "de lader via Modbus",
                PEBLAR_LIMIETBRON_MODBUS,
            )
            persistent_notification.async_create(
                self.hass,
                "De limietbron van de Peblar is `local_modbus_api`: een ander "
                "systeem (waarschijnlijk EVCC) stuurt de lader nog aan. Schakel "
                "dat systeem eerst uit; anders sturen beide de lader tegelijk aan.",
                title="Laadplanner",
                notification_id=MELDING_MODBUS,
            )
        await self.async_refresh()

    async def async_zet_nu_maximaal(self, aan: bool) -> None:
        """Override Nu maximaal laden. Sluit de boost uit."""
        self.nu_maximaal = aan
        if aan:
            self.boost = False
        await self.async_refresh()

    async def async_zet_boost(self, aan: bool) -> None:
        """Boost: vol vermogen tot het boostdoel. Sluit Nu maximaal uit."""
        self.boost = aan
        if aan:
            self.nu_maximaal = False
        await self.async_refresh()

    async def async_zet_gast(self, aan: bool) -> None:
        """Handmatig: de (volgende) auto is wel of geen gast, tot het loskoppelen.

        Uitzetten zonder auto aan de laadpaal zet de herkenning weer op
        automatisch, in plaats van de volgende auto als eigen auto vast te zetten.
        """
        self.gast_handmatig = aan if aan or self.aangesloten_sinds is not None else None
        self._bewaar()
        await self.async_refresh()

    async def async_zet_gast_laden(self, laden: GastLaden) -> None:
        self.gast_laden = GastLaden(laden)
        self._bewaar()
        await self.async_refresh()

    async def async_zet_boost_laadstand(self, laadstand: int) -> None:
        self.boost_laadstand = int(laadstand)
        self._bewaar()
        await self.async_refresh()

    async def async_bewaar_terugkerend(self, doel: TerugkerendDoel) -> None:
        """Voeg een terugkerend doel toe, of vervang het doel met hetzelfde id."""
        doelen = [bestaand for bestaand in self.terugkerend if bestaand.id != doel.id]
        if len(doelen) == len(self.terugkerend):
            doelen.append(doel)
        else:
            doelen = [doel if bestaand.id == doel.id else bestaand for bestaand in self.terugkerend]
        self.terugkerend = doelen
        self._bewaar()
        await self.async_refresh()

    async def async_verwijder_terugkerend(self, doel_id: str) -> bool:
        over = [doel for doel in self.terugkerend if doel.id != doel_id]
        if len(over) == len(self.terugkerend):
            return False
        self.terugkerend = over
        self._bewaar()
        await self.async_refresh()
        return True

    async def async_zet_voorverwarmen(self, minuten: int) -> None:
        self.voorverwarmen_min = int(minuten)
        self._bewaar()
        await self.async_refresh()

    async def async_bewaar_piekuren(
        self, aan: bool, piekuren: list[PiekInstelling]
    ) -> None:
        """Piekuren aan/uit en de blokken, zoals in het paneel ingesteld."""
        self.piek_aan = aan
        self.piekuren = piekuren
        self._bewaar()
        await self.async_refresh()

    async def async_zet_eenmalig_voorverwarmen(self, vertrek: datetime, aan: bool) -> bool:
        """Voorverwarmen aan of uit voor het eenmalige doel met deze vertrektijd."""
        gevonden = False
        doelen = []
        for doel in self.eenmalig:
            if dt_util.as_utc(doel.vertrek) == dt_util.as_utc(vertrek):
                doel = replace(doel, voorverwarmen=aan)
                gevonden = True
            doelen.append(doel)
        if not gevonden:
            return False
        self.eenmalig = doelen
        self._bewaar()
        await self.async_refresh()
        return True

    async def async_voeg_eenmalig_toe(self, doel: EenmaligDoel) -> None:
        self.eenmalig = verwijder_verlopen(dt_util.now(), [*self.eenmalig, doel])
        self._bewaar()
        await self.async_refresh()

    async def async_verwijder_eenmalig(self, vertrek: datetime) -> bool:
        """Verwijder het eenmalige doel met deze vertrektijd."""
        over = [
            doel
            for doel in self.eenmalig
            if dt_util.as_utc(doel.vertrek) != dt_util.as_utc(vertrek)
        ]
        if len(over) == len(self.eenmalig):
            return False
        self.eenmalig = over
        self._bewaar()
        await self.async_refresh()
        return True

    async def async_wis_eenmalig(self) -> None:
        self.eenmalig = []
        self._bewaar()
        await self.async_refresh()

    async def async_exporteer(self) -> dict[str, Any]:
        """Schrijf alle afgesloten sessies naar een CSV in de config-map."""
        pad = self.hass.config.path(EXPORT_BESTAND)
        inhoud = naar_csv(self.sessies, dt_util.get_default_time_zone())

        def _schrijf() -> None:
            # BOM, zodat Excel de tekens als UTF-8 leest.
            with open(pad, "w", encoding="utf-8-sig", newline="") as bestand:
                bestand.write(inhoud)

        await self.hass.async_add_executor_job(_schrijf)
        _LOGGER.info("%d sessies geëxporteerd naar %s", len(self.sessies), pad)
        return {"pad": pad, "aantal": len(self.sessies)}

    # -- cyclus -------------------------------------------------------------

    # -- meldingen ----------------------------------------------------------

    async def async_meldingen(self) -> dict[str, Any]:
        """Telefoons en soorten meldingen, voor het paneel."""
        return {
            "toestellen": await async_toestellen(self.hass, self.meldingen, list(MELDING_SOORTEN)),
            "soorten": [
                {"id": soort, "naam": naam, "uitleg": uitleg}
                for soort, (naam, uitleg) in MELDING_SOORTEN.items()
            ],
        }

    async def async_bewaar_melding(self, dienst: str, aan: bool, soorten: list[str]) -> None:
        self.meldingen = {
            **self.meldingen,
            dienst: {"aan": aan, "soorten": [s for s in MELDING_SOORTEN if s in soorten]},
        }
        await self.async_bewaar_nu()

    def _meld(self, melding_id: str, tekst: str, *, in_ha: bool = True) -> None:
        """Melding in HA en een pushmelding naar de telefoons die deze soort willen."""
        if in_ha:
            persistent_notification.async_create(
                self.hass, tekst, title="Laadplanner", notification_id=melding_id
            )
        self._push(
            melding_id,
            {
                "title": "Laadplanner",
                "message": tekst,
                # tag: dezelfde melding vervangt de vorige en kan weer weg.
                "data": {
                    "tag": melding_id,
                    "group": "laadplanner",
                    "url": f"/{PANEEL_URL}",
                    "clickAction": f"/{PANEEL_URL}",
                    "push": {"interruption-level": "time-sensitive"},
                },
            },
        )

    def _meld_weg(self, melding_id: str) -> None:
        persistent_notification.async_dismiss(self.hass, melding_id)
        self._push(melding_id, {"message": "clear_notification", "data": {"tag": melding_id}})

    def _push(self, melding_id: str, data: dict[str, Any]) -> None:
        soort = MELDING_SOORT.get(melding_id)
        if soort is None:
            return
        for dienst in ontvangers(self.hass, self.meldingen, soort):
            self.config_entry.async_create_background_task(
                self.hass, self._async_verstuur(dienst, data), f"{DOMAIN}_push_{dienst}"
            )

    async def _async_verstuur(self, dienst: str, data: dict[str, Any]) -> None:
        domein, naam = dienst.split(".", 1)
        try:
            await self.hass.services.async_call(domein, naam, data, blocking=True)
        except (HomeAssistantError, vol.Invalid) as err:
            _LOGGER.warning("Pushmelding via %s mislukt: %s", dienst, err)

    def _bijwerken_bereikbaarheid(self, beschikbaar: bool, nu: datetime) -> None:
        if beschikbaar:
            self._onbereikbaar_sinds = None
            if self._melding_onbereikbaar:
                self._meld_weg(MELDING_ONBEREIKBAAR)
                self._melding_onbereikbaar = False
            return
        if self._onbereikbaar_sinds is None:
            self._onbereikbaar_sinds = nu
        elif (
            not self._melding_onbereikbaar
            and (nu - self._onbereikbaar_sinds).total_seconds() >= ONBEREIKBAAR_MELDING_NA_S
        ):
            self._meld(
                MELDING_ONBEREIKBAAR,
                "De Peblar is al meer dan 5 minuten niet bereikbaar. De Laadplanner "
                "stuurt niets aan tot hij terug is.",
            )
            self._melding_onbereikbaar = True

    def _eigen_teller(self) -> float | None:
        """Laadpaalteller zonder de energie die gasten geladen hebben.

        Alle schattingen van de laadstand rekenen hiermee, zodat de kWh van een
        gast nooit bij de eigen auto opgeteld worden.
        """
        lopend = 0.0 if self.actieve_sessie is None else self.actieve_sessie.gast_kwh
        return eigen_teller(self.getal(CONF_PEBLAR_ENERGIE_TOTAAL), self.gast_kwh, lopend)

    def _bijwerken_schatting(
        self, nu: datetime, aangesloten: bool
    ) -> tuple[float | None, float | None, datetime | None, bool]:
        """Werk tellerstanden en anker bij; geef schatting, meting, tijd, verouderd.

        `aangesloten` gaat over de eigen auto: niet bij een gast.
        """
        teller = self._eigen_teller()
        if teller is not None:
            self._tellermetingen = voeg_tellermeting_toe(
                self._tellermetingen,
                TellerMeting(nu, teller),
                timedelta(hours=TELLER_BEWAARTIJD_UUR),
            )
        gemeten, gemeten_op = self._meting()
        anker = werk_anker_bij(self.anker, gemeten, gemeten_op, self._tellermetingen, teller)
        if anker != self.anker:
            _LOGGER.debug("Nieuw anker: %s", anker)
            self.anker = anker
            if anker is not None:
                self._leer_rendement(anker, aangesloten)
            self._bewaar()
        if not aangesloten and self.leerbasis is not None:
            # Na loskoppelen kan er gereden zijn: opnieuw beginnen.
            self.leerbasis = None
            self._bewaar()
        geschat = schat_laadstand(
            self.anker, teller, aangesloten, self.rendement, self.capaciteit_kwh
        )
        verouderd = is_verouderd(
            None if self.anker is None else self.anker.tijd,
            nu,
            timedelta(hours=VEROUDERD_NA_UUR),
            self.aangesloten_sinds if aangesloten else None,
        )
        return geschat, gemeten, gemeten_op, verouderd

    def _leer_rendement(self, anker: Anker, aangesloten: bool) -> None:
        """Leer η van twee metingen binnen dezelfde sessie."""
        sessie = self.actieve_sessie
        if not aangesloten or sessie is None or dt_util.as_utc(anker.tijd) < dt_util.as_utc(
            sessie.start
        ):
            # Meting van vóór het aansluiten: er kan tussendoor gereden zijn.
            return
        stap = leer_rendement(self.rendement, self.leerbasis, anker, self.capaciteit_kwh)
        self.leerbasis = stap.nieuwe_basis
        if stap.meting is not None:
            _LOGGER.info(
                "Laadrendement gemeten: %.1f%%; nieuw rendement %.1f%%",
                stap.meting * 100,
                stap.nieuw_rendement * 100,
            )
            self.rendement_geleerd = stap.nieuw_rendement
            self.rendement_metingen += 1
            self.rendement_laatste_meting = round(stap.meting, 4)

    async def async_reset_rendement(self) -> None:
        """Vergeet het geleerde rendement; de ingestelde startwaarde geldt weer."""
        self.rendement_geleerd = None
        self.rendement_metingen = 0
        self.rendement_laatste_meting = None
        self.leerbasis = None
        self._bewaar()
        await self.async_refresh()

    def _eindstand(self) -> tuple[float | None, datetime | None]:
        """Eindstand van de sessie: laatste meting plus wat er sindsdien geladen is.

        Ook na het loskoppelen, want de laadpaalteller loopt dan niet meer op.
        De tijd is die van de meting, zodat een nieuwere melding van de auto
        de schatting nog kan vervangen.
        """
        if self.anker is None:
            return None, None
        stand = schat_laadstand(
            self.anker,
            self._eigen_teller(),
            True,
            self.rendement,
            self.capaciteit_kwh,
        )
        return (None if stand is None else round(stand, 1)), self.anker.tijd

    def _bijwerken_sessie(
        self,
        nu: datetime,
        status: str | None,
        aangesloten: bool,
        gast: bool,
        laadstand_begin: float | None,
        eind: float | None,
        eind_op: datetime | None,
    ) -> None:
        """Sessie openen, bijwerken of afsluiten. Onbekende status: niets doen."""
        if status is None:
            return
        laad_w = self._vermogen_w(CONF_PEBLAR_VERMOGEN)
        p1_w = self._vermogen_w(CONF_NET_VERMOGEN)
        pv_w = self._vermogen_w(CONF_PV_VERMOGEN)
        teller = self.getal(CONF_PEBLAR_ENERGIE_TOTAAL)
        ere = self.getal(CONF_ERE)
        sessie = self.actieve_sessie

        if aangesloten:
            if sessie is None:
                sessie = self.actieve_sessie = ActieveSessie(
                    start=nu, laadstand_begin=laadstand_begin
                )
                _LOGGER.info("Laadsessie gestart")
            sessie.gast = gast
            self._tel_op(
                *sessie.verwerk(nu, laad_w, p1_w, teller, ere, pv_w, self.actuele_prijs())
            )
            self._bewaar(60)
            return

        if sessie is None:
            return
        if (
            sessie.vorige is not None
            and dt_util.as_utc(nu) - dt_util.as_utc(sessie.vorige.tijd) > MAX_GAT
        ):
            # Losgekoppeld terwijl HA uit stond: einde = laatste meting.
            einde = sessie.vorige.tijd
        else:
            einde = nu
            self._tel_op(*sessie.verwerk(nu, 0.0, p1_w, teller, ere, None, self.actuele_prijs()))
        record = sluit_af(
            sessie,
            einde,
            eind,
            eind_op,
            self.tarieven,
            dt_util.get_default_time_zone(),
        )
        self.actieve_sessie = None
        if sessie.gast:
            # Vanaf nu staat deze energie in gast_kwh in plaats van in de sessie.
            self.gast_kwh += sessie.gast_kwh
            _LOGGER.info("Gastsessie afgesloten: %.2f kWh", sessie.gast_kwh)
        if record is not None:
            self.sessies.append(record)
            samenvatting = record.samenvatting()
            _LOGGER.info("Laadsessie afgesloten: %s", samenvatting)
            self.hass.bus.async_fire(EVENT_SESSIE, samenvatting)
        else:
            _LOGGER.info("Laadsessie zonder laden; niet bewaard")
        self._bewaar()

    def _bijwerken_eindstand(
        self, gemeten: float | None, gemeten_op: datetime | None
    ) -> None:
        """Laat een late melding van de auto de eindstand van de vorige sessie zetten."""
        if not self.sessies:
            return
        bijgewerkt = werk_eindstand_bij(self.sessies[-1], gemeten, gemeten_op)
        if bijgewerkt is None:
            return
        _LOGGER.info(
            "Eindstand vorige sessie bijgewerkt: %s%% → %s%%",
            self.sessies[-1].laadstand_eind,
            bijgewerkt.laadstand_eind,
        )
        self.sessies[-1] = bijgewerkt
        self._bewaar()

    def _tel_op(self, kwh_zon: float, kwh_net: float) -> None:
        self.energie_zon_kwh += kwh_zon
        self.energie_net_kwh += kwh_net

    def _totalen(self, nu: datetime, lopend: Sessierecord | None) -> tuple[Totalen, Totalen]:
        tijdzone = dt_util.get_default_time_zone()
        records = [*self.sessies, lopend] if lopend is not None else self.sessies
        return (
            bereken_totalen(records, periode_start(nu, tijdzone, "maand")),
            bereken_totalen(records, periode_start(nu, tijdzone, "jaar")),
        )

    async def _async_poll_auto(self, nu: datetime, status: str | None, gast: bool) -> None:
        """Ververs de Polestar-sensoren tijdens het laden, nooit daarbuiten.

        Niet als er een gast laadt: de eigen auto staat dan niet aan de lader.
        """
        minuten = int(self._optie(CONF_POLL_MIN, STANDAARD_POLL_MIN))
        if minuten <= 0 or status != PEBLAR_STATUS_LADEN or gast:
            return
        if self._laatste_poll is not None and nu - self._laatste_poll < timedelta(minutes=minuten):
            return
        self._laatste_poll = nu
        await self._async_ververs_auto(CONF_AUTO_LAADSTAND, CONF_AUTO_LAATST_BIJGEWERKT)

    async def _async_ververs_auto(self, *rollen: str) -> None:
        """Laat de cloud van de auto deze sensoren nu bijwerken."""
        entiteiten = [entity_id for conf in rollen if (entity_id := self._entiteit(conf))]
        if not entiteiten:
            return
        try:
            await self.hass.services.async_call(
                "homeassistant",
                "update_entity",
                {"entity_id": entiteiten},
                blocking=False,
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Polestar-sensoren verversen mislukt: %s", err)

    def _bijwerken_melding_onhaalbaar(self, beslissing: Beslissing, aangesloten: bool) -> None:
        plan_ = beslissing.doelplan
        onhaalbaar = (
            self.regeling_actief
            and aangesloten
            and beslissing.strategie is Strategie.DOEL
            and plan_ is not None
            and not plan_.haalbaar
        )
        if not onhaalbaar:
            if self._melding_onhaalbaar_voor is not None:
                self._meld_weg(MELDING_ONHAALBAAR)
                self._melding_onhaalbaar_voor = None
            return
        assert plan_ is not None
        if self._melding_onhaalbaar_voor == plan_.vertrek.tijd:
            return
        self._meld(
            MELDING_ONHAALBAAR,
            f"Het doel van {plan_.vertrek.laadstand}% om "
            f"{plan_.vertrek.tijd.strftime('%H:%M')} is niet meer haalbaar. "
            f"Verwachte laadstand bij vertrek: {plan_.verwachte_laadstand:.0f}%. "
            "De auto laadt nu op vol vermogen.",
        )
        self._melding_onhaalbaar_voor = plan_.vertrek.tijd

    async def _async_update_data(self) -> LaadplannerData:
        nu = dt_util.now()
        status = self._state(CONF_PEBLAR_STATUS)
        beschikbaar = status is not None and self._state(CONF_PEBLAR_MODUS) is not None
        self._bijwerken_bereikbaarheid(beschikbaar, nu)

        # Nu maximaal vervalt bij loskoppelen.
        if (
            status == PEBLAR_STATUS_GEEN_AUTO
            and self._vorige_status not in (None, PEBLAR_STATUS_GEEN_AUTO)
            and self.nu_maximaal
        ):
            _LOGGER.info("Auto losgekoppeld: Nu maximaal laden gaat uit")
            self.nu_maximaal = False
        if (
            status == PEBLAR_STATUS_GEEN_AUTO
            and self._vorige_status not in (None, PEBLAR_STATUS_GEEN_AUTO)
            and self.boost
        ):
            _LOGGER.info("Auto losgekoppeld: boost gaat uit")
            self.boost = False
        if status is not None:
            self._vorige_status = status
        aangesloten = status is not None and status != PEBLAR_STATUS_GEEN_AUTO
        # Alleen bij een bekende status: een laadpaal die even onbereikbaar
        # is, betekent niet dat de auto is losgekoppeld.
        if status is not None and aangesloten != (self.aangesloten_sinds is not None):
            self.aangesloten_sinds = nu if aangesloten else None
            self._gast_verversingen = 0
            if not aangesloten and self.gast_handmatig is not None:
                # Een handmatige keuze geldt tot het loskoppelen.
                _LOGGER.info("Auto losgekoppeld: gastkeuze vervalt")
                self.gast_handmatig = None
            self._bewaar()

        gast = (
            await self._async_bijwerken_gast(nu, aangesloten)
            if status is not None
            else self.gast  # Laadpaal even onbereikbaar: niets veranderd.
        )
        # Alles over de laadstand gaat over de eigen auto: bij een gast is die
        # niet aangesloten.
        eigen_aangesloten = aangesloten and not gast

        # Verlopen eenmalige doelen opruimen.
        actueel = verwijder_verlopen(nu, self.eenmalig)
        if actueel != self.eenmalig:
            self.eenmalig = actueel
            self._bewaar()

        geschat, gemeten, gemeten_op, verouderd = self._bijwerken_schatting(
            nu, eigen_aangesloten
        )
        laadlimiet = self.getal(CONF_AUTO_LAADLIMIET)
        if (
            self.boost
            and eigen_aangesloten
            and boost_gehaald(geschat, self.boost_laadstand, laadlimiet)
        ):
            _LOGGER.info(
                "Boost klaar: laadstand %.0f%% (doel %d%%); terug naar het plan",
                geschat,
                self.boost_laadstand,
            )
            self.boost = False
            self._meld(
                MELDING_BOOST,
                f"Boost klaar: de auto is geladen tot {geschat:.0f}%. "
                "De Laadplanner volgt weer het plan.",
                in_ha=False,
            )
        eind, eind_op = self._eindstand()
        self._bijwerken_sessie(nu, status, aangesloten, gast, geschat, eind, eind_op)
        self._bijwerken_eindstand(gemeten, gemeten_op)
        lopend = (
            None
            if self.actieve_sessie is None
            else maak_record(
                self.actieve_sessie,
                nu,
                eind,
                eind_op,
                self.tarieven,
                dt_util.get_default_time_zone(),
            )
        )
        totaal_maand, totaal_jaar = self._totalen(nu, lopend)
        zon_w, net_w = (
            (0.0, 0.0) if self.actieve_sessie is None else self.actieve_sessie.vermogen
        )
        vertrek = volgend_vertrek(
            nu,
            self.terugkerend,
            self.eenmalig,
            dt_util.get_default_time_zone(),
        )

        zon_perioden = self.zon_perioden = self.lees_zon_perioden()
        prijzen = self.prijzen = self.lees_prijzen()
        piek = self.piek_blokken = (
            blokken_uit_instellingen(self.piekuren, nu, dt_util.get_default_time_zone())
            if self.piek_aan
            else ()
        )
        beslissing = plan(
            PlannerInput(
                nu=nu,
                laadpaal_beschikbaar=beschikbaar,
                auto_aangesloten=aangesloten,
                nu_maximaal=self.nu_maximaal,
                boost_tot=float(self.boost_laadstand) if self.boost else None,
                laadstand=geschat,
                laadstand_verouderd=verouderd,
                vertrek=vertrek,
                netblok_actief=self._netblok_actief(),
                zon_perioden=zon_perioden,
                laadlimiet=laadlimiet,
                piek=piek,
                prijzen=self._prijzen_voor(vertrek, prijzen),
                gast=gast,
                gast_alleen_zon=self.gast_laden is GastLaden.ZON,
            ),
            self._vorige,
            self.planner_config(),
        )
        if self._vorige is None or beslissing.strategie != self._vorige.strategie:
            _LOGGER.info("Strategie: %s (%s)", beslissing.strategie, beslissing.reden)
        self._vorige = beslissing

        if self.regeling_actief:
            await self._async_aansturen(beslissing.strategie)
        else:
            self._laatst_geschreven = None
            self._afwijking_opgelost()
        self._bijwerken_melding_onhaalbaar(beslissing, eigen_aangesloten)
        await self._async_poll_auto(nu, status, gast)

        return LaadplannerData(
            beslissing=beslissing,
            regeling_actief=self.regeling_actief,
            laadpaal_status=status,
            auto_aangesloten=aangesloten,
            laadvermogen_w=self.getal(CONF_PEBLAR_VERMOGEN),
            net_vermogen_w=self.getal(CONF_NET_VERMOGEN),
            pv_vermogen_w=self.getal(CONF_PV_VERMOGEN),
            laadstand_geschat=None if geschat is None else round(geschat, 1),
            laadstand_gemeten=gemeten,
            laadstand_gemeten_op=gemeten_op,
            laadstand_verouderd=verouderd,
            vertrek=vertrek,
            vermogen_zon_w=zon_w,
            vermogen_net_w=net_w,
            lopende_sessie=lopend,
            totaal_maand=totaal_maand,
            totaal_jaar=totaal_jaar,
            laatste_sessie=self.sessies[-1] if self.sessies else None,
            energie_zon_kwh=self.energie_zon_kwh,
            energie_net_kwh=self.energie_net_kwh,
            rendement=self.rendement,
            rendement_geleerd=self.rendement_geleerd is not None,
            rendement_metingen=self.rendement_metingen,
            rendement_laatste_meting=self.rendement_laatste_meting,
            zon_voorspelling=bool(zon_perioden),
            afwijking=self._afwijking,
            gast=gast,
        )

    async def _async_bijwerken_gast(self, nu: datetime, aangesloten: bool) -> bool:
        """Bepaal of er een gast aan de laadpaal hangt, met melding bij een wissel.

        Meldt de eigen auto na het aansluiten "niet aangesloten", dan wordt zijn
        cloud eerst nog twee keer ververst: een trage melding mag geen gast maken.
        """
        verbinding = self._state(CONF_AUTO_VERBINDING)
        if (
            aangesloten
            and self.aangesloten_sinds is not None
            and self.gast_handmatig is None
            and eigen_auto_los(verbinding)
            and self._gast_verversingen < len(GAST_VERVERS_NA)
            and nu - self.aangesloten_sinds >= GAST_VERVERS_NA[self._gast_verversingen]
        ):
            self._gast_verversingen += 1
            await self._async_ververs_auto(
                CONF_AUTO_VERBINDING, CONF_AUTO_LAADSTAND, CONF_AUTO_LAATST_BIJGEWERKT
            )

        gast = aangesloten and is_gast(
            self.aangesloten_sinds, nu, verbinding, self.gast_handmatig, self.gast
        )
        if gast != self.gast:
            self.gast = gast
            if self.actieve_sessie is not None and aangesloten:
                # Telt vanaf nu (ook de energie sinds het aansluiten) als gast,
                # of juist weer als eigen auto.
                self.actieve_sessie.gast = gast
            if gast:
                _LOGGER.info(
                    "Gastauto aan de laadpaal (%s)",
                    "handmatig" if self.gast_handmatig else f"eigen auto meldt {verbinding}",
                )
                if self.gast_handmatig is None:
                    self._meld(
                        MELDING_GAST,
                        "Er hangt een andere auto dan de eigen auto aan de laadpaal. "
                        + (
                            "Die laadt alleen op zon."
                            if self.gast_laden is GastLaden.ZON
                            else "Die laadt op vol vermogen (niet in de piekuren)."
                        )
                        + " Klopt dat niet? Zet Gastauto uit onder Instellingen in het paneel.",
                        in_ha=False,
                    )
            else:
                _LOGGER.info("Geen gastauto (meer) aan de laadpaal")
                self._meld_weg(MELDING_GAST)
                if aangesloten:
                    # Toch de eigen auto: haal zo snel mogelijk een echte meting.
                    await self._async_ververs_auto(
                        CONF_AUTO_LAADSTAND, CONF_AUTO_LAATST_BIJGEWERKT
                    )
        return gast

    async def _async_aansturen(self, strategie: Strategie) -> None:
        gewenst = gewenste_instellingen(strategie, self._max_stroom)
        if gewenst is None:
            return
        huidig = self._toestand()
        aanroepen = benodigde_aanroepen(gewenst, huidig)
        if not aanroepen:
            self._laatst_geschreven = gewenst
            self._herstel.reset()
            self._afwijking_opgelost()
            return
        nu = dt_util.utcnow()
        if (
            self._laatst_geschreven == gewenst
            and self._geschreven_op is not None
            and nu - self._geschreven_op < WACHTTIJD_NA_SCHRIJVEN
        ):
            # De Peblar meldt zijn nieuwe stand met vertraging; niet dubbel schrijven.
            return
        if self._laatst_geschreven == gewenst:
            # Al geschreven en toch weer anders: terugzetten, maar niet eindeloos.
            if self._herstel.opgegeven:
                self._afwijking_gemeld(beschrijf_afwijking(aanroepen, gewenst, huidig))
                if not self._herstel.mag_herstellen(nu):
                    return
                _LOGGER.info("Peblar volgt het plan nog steeds niet; nieuwe poging")
            else:
                _LOGGER.warning(
                    "Peblar-instellingen zijn buiten de Laadplanner om gewijzigd; "
                    "terugzetten (%s)",
                    ", ".join(a.rol for a in aanroepen),
                )
            self._herstel.poging(nu)
        else:
            # Nieuwe gewenste stand: opnieuw tellen.
            self._herstel.reset()
        for aanroep in aanroepen:
            await self._async_uitvoeren(aanroep)
        self._laatst_geschreven = gewenst
        self._geschreven_op = nu

    def _afwijking_gemeld(self, beschrijving: str) -> None:
        if self._afwijking == beschrijving:
            return
        eerste = self._afwijking is None
        self._afwijking = beschrijving
        _LOGGER.warning("Peblar volgt het plan niet: %s", beschrijving)
        if eerste:
            self._meld(
                MELDING_AFWIJKING,
                f"De laadpaal volgt het plan niet: {beschrijving}. Terugzetten is "
                f"{self._herstel.pogingen} keer mislukt; de Laadplanner probeert het "
                "nog eens per kwartier. Is de instelling in de Peblar-app gewijzigd?",
            )

    def _afwijking_opgelost(self) -> None:
        if self._afwijking is None:
            return
        _LOGGER.info("Peblar volgt het plan weer")
        self._afwijking = None
        self._meld_weg(MELDING_AFWIJKING)

    async def _async_uitvoeren(self, aanroep: Aanroep) -> None:
        entity_id = self._entiteit(ROL_NAAR_CONF[aanroep.rol])
        if not entity_id:
            return
        _LOGGER.debug("%s.%s op %s %s", aanroep.domein, aanroep.service, entity_id, aanroep.data)
        try:
            await self.hass.services.async_call(
                aanroep.domein,
                aanroep.service,
                {**aanroep.data, "entity_id": entity_id},
                blocking=True,
            )
        except HomeAssistantError as err:
            _LOGGER.error(
                "Aanroep %s.%s op %s mislukt: %s",
                aanroep.domein,
                aanroep.service,
                entity_id,
                err,
            )
