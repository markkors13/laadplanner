"""Config flow en options flow voor de Laadplanner."""

from __future__ import annotations

from datetime import date
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.util import dt as dt_util

from .configuratie import CONFIGURATIE, Contract, lees_contract
from .const import (
    CONF_AUTO_BEREIK,
    CONF_AUTO_BEREIK_VOL,
    CONF_AUTO_LAADLIMIET,
    CONF_AUTO_LAADSTAND,
    CONF_AUTO_LAADSTATUS,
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
    CONF_POLL_MIN,
    CONF_RENDEMENT_PCT,
    CONF_PEBLAR_LADEN,
    CONF_PEBLAR_LIMIETBRON,
    CONF_PEBLAR_MODUS,
    CONF_PEBLAR_NET_DOEL,
    CONF_PEBLAR_STATUS,
    CONF_PEBLAR_STROOM,
    CONF_PEBLAR_VERMOGEN,
    CONF_PV_VERMOGEN,
    CONF_TARIEVEN,
    CONF_HUISVERBRUIK_W,
    CONF_DYNAMISCH_TOT,
    CONF_KOSTEN_PRIJS_ENTITEIT,
    CONF_PRIJS_ENTITEIT,
    CONF_PRIJZEN_ACTIEF,
    CONF_SOLCAST_ACTIEF,
    CONF_SOLCAST_ENTITEITEN,
    CONF_SOLCAST_SCHATTING,
    DOMAIN,
    MAX_STROOM,
    MIN_STROOM,
    STANDAARD_CAPACITEIT_KWH,
    STANDAARD_ENTITEITEN,
    STANDAARD_HYSTERESE_MIN,
    STANDAARD_INTERVAL_S,
    STANDAARD_MARGE_MIN,
    STANDAARD_MAX_STROOM,
    STANDAARD_MAX_VERMOGEN_KW,
    STANDAARD_NETBLOK,
    STANDAARD_POLL_MIN,
    STANDAARD_RENDEMENT_PCT,
    STANDAARD_HUISVERBRUIK_W,
    STANDAARD_SOLCAST_ENTITEITEN,
    STANDAARD_DYNAMISCH_TOT,
    STANDAARD_KOSTEN_PRIJS_ENTITEIT,
    STANDAARD_PRIJS_ENTITEIT,
    STANDAARD_SOLCAST_SCHATTING,
)
from .sessie import STANDAARD_TARIEVEN, Tarief, tarief_op
from .zonprognose import SCHATTINGEN

# (rol, domein, verplicht)
ENTITEIT_VELDEN: list[tuple[str, str, bool]] = [
    (CONF_PEBLAR_MODUS, "select", True),
    (CONF_PEBLAR_STROOM, "number", True),
    (CONF_PEBLAR_NET_DOEL, "number", True),
    (CONF_PEBLAR_LADEN, "switch", True),
    (CONF_PEBLAR_STATUS, "sensor", True),
    (CONF_PEBLAR_LIMIETBRON, "sensor", False),
    (CONF_PEBLAR_VERMOGEN, "sensor", False),
    (CONF_NET_VERMOGEN, "sensor", False),
    (CONF_PV_VERMOGEN, "sensor", False),
    (CONF_AUTO_LAADSTAND, "sensor", False),
    (CONF_AUTO_VERBINDING, "sensor", False),
    (CONF_PEBLAR_ENERGIE_TOTAAL, "sensor", False),
    (CONF_AUTO_LAATST_BIJGEWERKT, "sensor", False),
    (CONF_AUTO_BEREIK_VOL, "sensor", False),
    (CONF_ERE, "sensor", False),
    (CONF_AUTO_BEREIK, "sensor", False),
    (CONF_AUTO_LAADLIMIET, "sensor", False),
    (CONF_AUTO_LAADSTATUS, "sensor", False),
]


def _bestaat(hass: HomeAssistant, entity_id: str) -> bool:
    """Bestaat de entiteit, ook als haar integratie nog aan het laden is?

    Kort na een herstart staat een entiteit wel in het register maar heeft
    ze nog geen state. Alleen naar de state kijken laat dan velden leeg.
    """
    return (
        hass.states.get(entity_id) is not None
        or er.async_get(hass).async_get(entity_id) is not None
    )


def _entiteit_schema(standaard: dict[str, Any]) -> vol.Schema:
    velden: dict[Any, Any] = {}
    for rol, domein, verplicht in ENTITEIT_VELDEN:
        sleutel = vol.Required if verplicht else vol.Optional
        waarde = standaard.get(rol)
        kwargs = {"default": waarde} if waarde else {}
        velden[sleutel(rol, **kwargs)] = selector.EntitySelector(
            selector.EntitySelectorConfig(domain=domein)
        )
    return vol.Schema(velden)


def _getal(
    minimum: float, maximum: float, stap: float, eenheid: str, schuif: bool = False
) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=stap,
            unit_of_measurement=eenheid,
            mode=selector.NumberSelectorMode.SLIDER if schuif else selector.NumberSelectorMode.BOX,
        )
    )


# Opties met een kommagetal; de rest wordt als geheel getal opgeslagen.
KOMMAGETALLEN = {CONF_MAX_VERMOGEN_KW}

OPTIES_SCHEMA = vol.Schema(
    {
        vol.Required(
            CONF_CAPACITEIT_KWH, default=STANDAARD_CAPACITEIT_KWH
        ): _getal(20, 150, 1, "kWh"),
        vol.Required(
            CONF_MAX_VERMOGEN_KW, default=STANDAARD_MAX_VERMOGEN_KW
        ): _getal(1.4, 22, 0.1, "kW"),
        vol.Required(
            CONF_RENDEMENT_PCT, default=STANDAARD_RENDEMENT_PCT
        ): _getal(75, 98, 1, "%", schuif=True),
        vol.Required(CONF_MARGE_MIN, default=STANDAARD_MARGE_MIN): _getal(0, 180, 5, "min"),
        vol.Required(CONF_POLL_MIN, default=STANDAARD_POLL_MIN): _getal(0, 60, 5, "min"),
        vol.Optional(CONF_NETBLOK): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="schedule")
        ),
        vol.Required(CONF_MAX_STROOM, default=STANDAARD_MAX_STROOM): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=MIN_STROOM,
                max=MAX_STROOM,
                step=1,
                unit_of_measurement="A",
                mode=selector.NumberSelectorMode.SLIDER,
            )
        ),
        vol.Required(
            CONF_HYSTERESE_MIN, default=STANDAARD_HYSTERESE_MIN
        ): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=0, max=30, step=1, unit_of_measurement="min",
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
        vol.Required(CONF_INTERVAL_S, default=STANDAARD_INTERVAL_S): selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=10, max=300, step=5, unit_of_measurement="s",
                mode=selector.NumberSelectorMode.BOX,
            )
        ),
    }
)


class LaadplannerConfigFlow(ConfigFlow, domain=DOMAIN):
    """Kies de entiteiten van laadpaal, netmeter, omvormer en auto."""

    VERSION = 1
    MINOR_VERSION = 4

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            for rol, waarde in user_input.items():
                if waarde and not _bestaat(self.hass, waarde):
                    fouten[rol] = "entiteit_onbekend"
            if not fouten:
                return self.async_create_entry(title="Laadplanner", data=user_input)

        standaard = {
            rol: entity_id
            for rol, entity_id in STANDAARD_ENTITEITEN.items()
            if _bestaat(self.hass, entity_id)
        }
        schema = _entiteit_schema(standaard)
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="user", data_schema=schema, errors=fouten)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LaadplannerOptionsFlow:
        return LaadplannerOptionsFlow()


TARIEF_INGANG = "ingang"
TARIEF_NET = "net"
TARIEF_VERGOEDING = "teruglever_vergoeding"
TARIEF_KOSTEN = "teruglever_kosten"


def _euro_per_kwh() -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0, max=2, step="any", unit_of_measurement="€/kWh",
            mode=selector.NumberSelectorMode.BOX,
        )
    )


TARIEF_SCHEMA = vol.Schema(
    {
        vol.Required(TARIEF_INGANG): selector.DateSelector(),
        vol.Required(TARIEF_NET): _euro_per_kwh(),
        vol.Required(TARIEF_VERGOEDING): _euro_per_kwh(),
        vol.Required(TARIEF_KOSTEN): _euro_per_kwh(),
    }
)


ZON_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_SOLCAST_ACTIEF, default=False): selector.BooleanSelector(),
        vol.Required(
            CONF_SOLCAST_ENTITEITEN, default=STANDAARD_SOLCAST_ENTITEITEN
        ): selector.EntitySelector(
            selector.EntitySelectorConfig(domain="sensor", multiple=True)
        ),
        vol.Required(
            CONF_SOLCAST_SCHATTING, default=STANDAARD_SOLCAST_SCHATTING
        ): selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=list(SCHATTINGEN),
                translation_key=CONF_SOLCAST_SCHATTING,
                mode=selector.SelectSelectorMode.LIST,
            )
        ),
        vol.Required(
            CONF_HUISVERBRUIK_W, default=STANDAARD_HUISVERBRUIK_W
        ): _getal(0, 5000, 50, "W"),
    }
)
ZON_SLEUTELS = {
    CONF_SOLCAST_ACTIEF,
    CONF_SOLCAST_ENTITEITEN,
    CONF_SOLCAST_SCHATTING,
    CONF_HUISVERBRUIK_W,
}


PRIJZEN_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PRIJZEN_ACTIEF, default=True): selector.BooleanSelector(),
        vol.Required(CONF_DYNAMISCH_TOT, default=STANDAARD_DYNAMISCH_TOT): selector.DateSelector(),
        vol.Required(
            CONF_PRIJS_ENTITEIT, default=STANDAARD_PRIJS_ENTITEIT
        ): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
        vol.Required(
            CONF_KOSTEN_PRIJS_ENTITEIT, default=STANDAARD_KOSTEN_PRIJS_ENTITEIT
        ): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
    }
)
PRIJS_SLEUTELS = {
    CONF_PRIJZEN_ACTIEF,
    CONF_DYNAMISCH_TOT,
    CONF_PRIJS_ENTITEIT,
    CONF_KOSTEN_PRIJS_ENTITEIT,
}


def _tarieven(opties: dict[str, Any]) -> list[Tarief]:
    tarieven = [
        tarief
        for item in opties.get(CONF_TARIEVEN, [])
        if (tarief := Tarief.van_dict(item)) is not None
    ]
    return tarieven or list(STANDAARD_TARIEVEN)


class LaadplannerOptionsFlow(OptionsFlowWithReload):
    """Instellingen en tarieven die later kunnen veranderen."""

    def _contract(self) -> Contract | None:
        return lees_contract(self.hass.data.get(CONFIGURATIE), dt_util.now().date())

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        # Tarieven uit Configuratie gaan voor; dan heeft een eigen tarief geen effect.
        contract = self._contract()
        stappen = ["instellingen", "zon", "prijzen"]
        if contract is None or not contract.tarieven:
            stappen.append("tarief")
        return self.async_show_menu(step_id="init", menu_options=stappen)

    async def async_step_instellingen(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            opties: dict[str, Any] = {
                sleutel: waarde
                for sleutel, waarde in self.config_entry.options.items()
                if sleutel == CONF_TARIEVEN
                or sleutel in ZON_SLEUTELS
                or sleutel in PRIJS_SLEUTELS
            }
            for sleutel, waarde in user_input.items():
                if sleutel == CONF_NETBLOK:
                    opties[sleutel] = waarde
                elif sleutel in KOMMAGETALLEN:
                    opties[sleutel] = float(waarde)
                else:
                    opties[sleutel] = int(waarde)
            return self.async_create_entry(data=opties)

        huidig = dict(self.config_entry.options)
        if (
            CONF_NETBLOK not in huidig
            and _bestaat(self.hass, STANDAARD_NETBLOK)
        ):
            huidig[CONF_NETBLOK] = STANDAARD_NETBLOK
        return self.async_show_form(
            step_id="instellingen",
            data_schema=self.add_suggested_values_to_schema(OPTIES_SCHEMA, huidig),
        )

    async def async_step_zon(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Solcast in de planner: aan/uit, bronnen, zekerheid, huisverbruik."""
        if user_input is not None:
            opties = dict(self.config_entry.options)
            opties.update(
                {
                    CONF_SOLCAST_ACTIEF: bool(user_input[CONF_SOLCAST_ACTIEF]),
                    CONF_SOLCAST_ENTITEITEN: list(user_input[CONF_SOLCAST_ENTITEITEN]),
                    CONF_SOLCAST_SCHATTING: user_input[CONF_SOLCAST_SCHATTING],
                    CONF_HUISVERBRUIK_W: int(user_input[CONF_HUISVERBRUIK_W]),
                }
            )
            return self.async_create_entry(data=opties)

        huidig = {k: v for k, v in self.config_entry.options.items() if k in ZON_SLEUTELS}
        if CONF_SOLCAST_ENTITEITEN not in huidig:
            huidig[CONF_SOLCAST_ENTITEITEN] = [
                e for e in STANDAARD_SOLCAST_ENTITEITEN if _bestaat(self.hass, e)
            ]
        return self.async_show_form(
            step_id="zon",
            data_schema=self.add_suggested_values_to_schema(ZON_SCHEMA, huidig),
        )

    async def async_step_prijzen(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Dynamische prijzen: aan/uit en de prijssensor."""
        if user_input is not None:
            opties = dict(self.config_entry.options)
            opties.update(
                {
                    CONF_PRIJZEN_ACTIEF: bool(user_input[CONF_PRIJZEN_ACTIEF]),
                    CONF_PRIJS_ENTITEIT: user_input[CONF_PRIJS_ENTITEIT],
                    CONF_KOSTEN_PRIJS_ENTITEIT: user_input[CONF_KOSTEN_PRIJS_ENTITEIT],
                }
            )
            if CONF_DYNAMISCH_TOT in user_input:
                opties[CONF_DYNAMISCH_TOT] = str(user_input[CONF_DYNAMISCH_TOT])
            return self.async_create_entry(data=opties)

        huidig = {k: v for k, v in self.config_entry.options.items() if k in PRIJS_SLEUTELS}
        schema = PRIJZEN_SCHEMA
        if self._contract() is not None:
            # Het einde volgt dan uit het vaste tarief in Configuratie.
            schema = vol.Schema({k: v for k, v in schema.schema.items() if k != CONF_DYNAMISCH_TOT})
        return self.async_show_form(
            step_id="prijzen",
            data_schema=self.add_suggested_values_to_schema(schema, huidig),
        )

    async def async_step_tarief(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Tarief toevoegen of wijzigen; een bestaande ingangsdatum wordt vervangen."""
        tarieven = _tarieven(dict(self.config_entry.options))
        if user_input is not None:
            nieuw = Tarief(
                ingang=date.fromisoformat(str(user_input[TARIEF_INGANG])),
                net=float(user_input[TARIEF_NET]),
                teruglever_vergoeding=float(user_input[TARIEF_VERGOEDING]),
                teruglever_kosten=float(user_input[TARIEF_KOSTEN]),
            )
            lijst = sorted(
                [t for t in tarieven if t.ingang != nieuw.ingang] + [nieuw],
                key=lambda t: t.ingang,
            )
            opties = dict(self.config_entry.options)
            opties[CONF_TARIEVEN] = [t.naar_dict() for t in lijst]
            return self.async_create_entry(data=opties)

        geldend = tarief_op(tarieven, dt_util.now().date())
        overzicht = "\n".join(
            f"- {t.ingang.isoformat()}: net € {t.net:.5f}, zon netto € {t.zon_netto:.5f}"
            for t in sorted(tarieven, key=lambda t: t.ingang)
        )
        return self.async_show_form(
            step_id="tarief",
            data_schema=self.add_suggested_values_to_schema(
                TARIEF_SCHEMA,
                {
                    TARIEF_INGANG: dt_util.now().date().isoformat(),
                    TARIEF_NET: geldend.net,
                    TARIEF_VERGOEDING: geldend.teruglever_vergoeding,
                    TARIEF_KOSTEN: geldend.teruglever_kosten,
                },
            ),
            description_placeholders={"tarieven": overzicht},
        )
