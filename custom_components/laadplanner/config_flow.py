"""Config flow en options flow voor de Laadplanner."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_AUTO_LAADSTAND,
    CONF_AUTO_VERBINDING,
    CONF_HYSTERESE_MIN,
    CONF_INTERVAL_S,
    CONF_MAX_STROOM,
    CONF_NET_VERMOGEN,
    CONF_PEBLAR_LADEN,
    CONF_PEBLAR_LIMIETBRON,
    CONF_PEBLAR_MODUS,
    CONF_PEBLAR_NET_DOEL,
    CONF_PEBLAR_STATUS,
    CONF_PEBLAR_STROOM,
    CONF_PEBLAR_VERMOGEN,
    CONF_PV_VERMOGEN,
    DOMAIN,
    MAX_STROOM,
    MIN_STROOM,
    STANDAARD_ENTITEITEN,
    STANDAARD_HYSTERESE_MIN,
    STANDAARD_INTERVAL_S,
    STANDAARD_MAX_STROOM,
)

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
]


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


OPTIES_SCHEMA = vol.Schema(
    {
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

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        fouten: dict[str, str] = {}
        if user_input is not None:
            for rol, waarde in user_input.items():
                if waarde and self.hass.states.get(waarde) is None:
                    fouten[rol] = "entiteit_onbekend"
            if not fouten:
                return self.async_create_entry(title="Laadplanner", data=user_input)

        standaard = {
            rol: entity_id
            for rol, entity_id in STANDAARD_ENTITEITEN.items()
            if self.hass.states.get(entity_id) is not None
        }
        schema = _entiteit_schema(standaard)
        if user_input is not None:
            schema = self.add_suggested_values_to_schema(schema, user_input)
        return self.async_show_form(step_id="user", data_schema=schema, errors=fouten)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> LaadplannerOptionsFlow:
        return LaadplannerOptionsFlow()


class LaadplannerOptionsFlow(OptionsFlowWithReload):
    """Instellingen die later kunnen veranderen."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={sleutel: int(waarde) for sleutel, waarde in user_input.items()}
            )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIES_SCHEMA, self.config_entry.options
            ),
        )
