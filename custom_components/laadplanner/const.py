"""Constanten voor de Laadplanner.

Dit bestand importeert bewust niets uit Home Assistant, zodat de pure
modules (planner, actuator) het ook kunnen gebruiken.
"""

from __future__ import annotations

DOMAIN = "laadplanner"

# Rollen van de gekoppelde entiteiten (sleutels in entry.data).
CONF_PEBLAR_MODUS = "peblar_modus"
CONF_PEBLAR_STROOM = "peblar_stroom"
CONF_PEBLAR_NET_DOEL = "peblar_net_doel"
CONF_PEBLAR_LADEN = "peblar_laden"
CONF_PEBLAR_STATUS = "peblar_status"
CONF_PEBLAR_LIMIETBRON = "peblar_limietbron"
CONF_PEBLAR_VERMOGEN = "peblar_vermogen"
CONF_NET_VERMOGEN = "net_vermogen"
CONF_PV_VERMOGEN = "pv_vermogen"
CONF_AUTO_LAADSTAND = "auto_laadstand"
CONF_AUTO_VERBINDING = "auto_verbinding"

# Standaardwaarden, gecontroleerd in Home Assistant op 2026-12-04.
STANDAARD_ENTITEITEN: dict[str, str] = {
    CONF_PEBLAR_MODUS: "select.buiten_peblar_ev_charger_smart_charging",
    CONF_PEBLAR_STROOM: "number.buiten_peblar_ev_charger_charge_limit",
    CONF_PEBLAR_NET_DOEL: "number.buiten_peblar_ev_charger_custom_solar_grid_target",
    CONF_PEBLAR_LADEN: "switch.buiten_peblar_ev_charger_charge",
    CONF_PEBLAR_STATUS: "sensor.buiten_peblar_ev_charger_state",
    CONF_PEBLAR_LIMIETBRON: "sensor.buiten_peblar_ev_charger_limit_source",
    CONF_PEBLAR_VERMOGEN: "sensor.buiten_peblar_ev_charger_power",
    CONF_NET_VERMOGEN: "sensor.p1_meter_power",
    CONF_PV_VERMOGEN: "sensor.solaredge_i1_ac_power",
    CONF_AUTO_LAADSTAND: "sensor.polestar_battery_charge_level",
    CONF_AUTO_VERBINDING: "sensor.polestar_charger_connection_status",
}

# Opties (entry.options).
CONF_MAX_STROOM = "max_stroom"
CONF_HYSTERESE_MIN = "hysterese_min"
CONF_INTERVAL_S = "interval_s"

STANDAARD_MAX_STROOM = 16
STANDAARD_HYSTERESE_MIN = 5
STANDAARD_INTERVAL_S = 30

MIN_STROOM = 6
MAX_STROOM = 16

# Peblar-waarden.
PEBLAR_STATUS_GEEN_AUTO = "no_ev_connected"
PEBLAR_LIMIETBRON_MODBUS = "local_modbus_api"
PEBLAR_MODUS_ZON = "custom_solar"
PEBLAR_MODUS_STANDAARD = "default"

# Na zoveel tijd onbereikbaar volgt een melding.
ONBEREIKBAAR_MELDING_NA_S = 5 * 60

MELDING_ONBEREIKBAAR = f"{DOMAIN}_peblar_onbereikbaar"
MELDING_MODBUS = f"{DOMAIN}_modbus_actief"
