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
# Sinds fase 2 (config entry minor version 2).
CONF_PEBLAR_ENERGIE_TOTAAL = "peblar_energie_totaal"
CONF_AUTO_LAATST_BIJGEWERKT = "auto_laatst_bijgewerkt"
CONF_AUTO_BEREIK_VOL = "auto_bereik_vol"
# Sinds fase 3 (minor version 3).
CONF_ERE = "ere_schatting"
# Sinds fase 5 (minor version 4), voor het paneel.
CONF_AUTO_BEREIK = "auto_bereik"
CONF_AUTO_LAADLIMIET = "auto_laadlimiet"
CONF_AUTO_LAADSTATUS = "auto_laadstatus"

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
    CONF_PEBLAR_ENERGIE_TOTAAL: "sensor.buiten_peblar_ev_charger_lifetime_energy",
    CONF_AUTO_LAATST_BIJGEWERKT: "sensor.polestar_last_updated_battery_data",
    CONF_AUTO_BEREIK_VOL: "sensor.polestar_estimate_full_charge_range",
    CONF_ERE: "sensor.buiten_peblar_business_estimated_session_ere_payout",
    CONF_AUTO_BEREIK: "sensor.polestar_range",
    CONF_AUTO_LAADLIMIET: "sensor.polestar_charging_target_level",
    CONF_AUTO_LAADSTATUS: "sensor.polestar_charging_status",
}

# Rollen die in fase 2 zijn toegevoegd; de migratie vult ze aan.
FASE2_ENTITEITEN = (
    CONF_PEBLAR_ENERGIE_TOTAAL,
    CONF_AUTO_LAATST_BIJGEWERKT,
    CONF_AUTO_BEREIK_VOL,
)
FASE3_ENTITEITEN = (CONF_ERE,)
FASE5_ENTITEITEN = (CONF_AUTO_BEREIK, CONF_AUTO_LAADLIMIET, CONF_AUTO_LAADSTATUS)

# Opties (entry.options).
CONF_MAX_STROOM = "max_stroom"
CONF_HYSTERESE_MIN = "hysterese_min"
CONF_INTERVAL_S = "interval_s"
CONF_CAPACITEIT_KWH = "capaciteit_kwh"
CONF_MAX_VERMOGEN_KW = "max_vermogen_kw"
CONF_RENDEMENT_PCT = "rendement_pct"
CONF_MARGE_MIN = "marge_min"
CONF_POLL_MIN = "poll_min"
CONF_NETBLOK = "netblok"
# Oude optie: één notify-dienst voor pushmeldingen ("" = geen push). Nu stel
# je pushmeldingen per telefoon in op het tabblad Instellingen.
CONF_MELDING_DIENST = "melding_dienst"
# Lijst van tarieven met ingangsdatum (zie sessie.Tarief).
CONF_TARIEVEN = "tarieven"
# Zonnevoorspelling (fase 4).
CONF_SOLCAST_ACTIEF = "solcast_actief"
CONF_SOLCAST_ENTITEITEN = "solcast_entiteiten"
CONF_SOLCAST_SCHATTING = "solcast_schatting"
CONF_HUISVERBRUIK_W = "huisverbruik_w"
# Dynamische stroomprijzen: plannen op de goedkoopste uren.
CONF_PRIJZEN_ACTIEF = "prijzen_actief"
CONF_PRIJS_ENTITEIT = "prijs_entiteit"
# Actuele all-in prijs voor de sessiekosten (zoals in het energiedashboard).
CONF_KOSTEN_PRIJS_ENTITEIT = "kosten_prijs_entiteit"
# Laatste dag (exclusief) van het dynamische tarief; daarna het vaste contract.
CONF_DYNAMISCH_TOT = "dynamisch_tot"

STANDAARD_MAX_STROOM = 16
STANDAARD_HYSTERESE_MIN = 5
STANDAARD_INTERVAL_S = 30
STANDAARD_CAPACITEIT_KWH = 70
STANDAARD_MAX_VERMOGEN_KW = 11.0
STANDAARD_RENDEMENT_PCT = 90
STANDAARD_MARGE_MIN = 30
STANDAARD_POLL_MIN = 15
STANDAARD_NETBLOK = "schedule.laadblok_net"
STANDAARD_SOLCAST_ENTITEITEN = [
    "sensor.solcast_pv_forecast_forecast_today",
    "sensor.solcast_pv_forecast_forecast_tomorrow",
    *(f"sensor.solcast_pv_forecast_forecast_day_{dag}" for dag in range(3, 8)),
]
# pv_estimate10: 1 op 10 kans dat het minder wordt. Een gemist doel is
# erger dan wat extra netstroom.
STANDAARD_SOLCAST_SCHATTING = "pv_estimate10"
STANDAARD_HUISVERBRUIK_W = 400
# Frank Energie: all-in prijs met de uurprijzen van vandaag en morgen in `prices`.
STANDAARD_PRIJS_ENTITEIT = "sensor.current_electricity_price_all_in"
# Het energiedashboard rekent met deze sensor: Frank-prijs incl. btw plus
# inkoopvergoeding en energiebelasting.
STANDAARD_KOSTEN_PRIJS_ENTITEIT = "sensor.totale_stroomprijs"
# Tot 1 januari 2027 dynamisch met salderen; daarna het vaste contract.
STANDAARD_DYNAMISCH_TOT = "2027-01-01"

# Doelen (opgeslagen in de Store), standaard zoals in het prototype.
STANDAARD_VOORVERWARMEN_MIN = 30
# Vaste stroom tijdens voorverwarmen (A): 6 A op 3 fasen is ongeveer 4,1 kW,
# genoeg voor de klimaatregeling en lager dan het maximum.
VOORVERWARM_STROOM = 6
STANDAARD_BOOST_LAADSTAND = 80

# Polestar-data ouder dan dit krijgt een veiligheidstoeslag, tenzij de auto
# sinds die meting aangesloten bleef.
VEROUDERD_NA_UUR = 6
# Zo lang blijven tellerstanden bewaard om het anker te bepalen.
TELLER_BEWAARTIJD_UUR = 12

PEBLAR_STATUS_LADEN = "charging"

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
MELDING_ONHAALBAAR = f"{DOMAIN}_doel_onhaalbaar"
MELDING_AFWIJKING = f"{DOMAIN}_instelling_afwijkend"
MELDING_BOOST = f"{DOMAIN}_boost_klaar"
MELDING_GAST = f"{DOMAIN}_gastauto"

# Soorten pushmeldingen: id -> (naam, uitleg).
MELDING_SOORTEN = {
    "boost": ("Boost klaar", "De auto heeft de boostlaadstand bereikt."),
    "onhaalbaar": ("Doel niet haalbaar", "Het laaddoel wordt niet gehaald; de auto laadt op vol vermogen."),
    "afwijking": ("Laadpaal volgt plan niet", "De Peblar wijkt af van het plan en terugzetten lukt niet."),
    "onbereikbaar": ("Laadpaal onbereikbaar", "De Peblar is langer dan 5 minuten niet bereikbaar."),
    "gast": ("Gastauto herkend", "Er hangt een andere auto dan de eigen auto aan de laadpaal."),
}
# Bij welke soort elke melding hoort.
MELDING_SOORT = {
    MELDING_BOOST: "boost",
    MELDING_ONHAALBAAR: "onhaalbaar",
    MELDING_AFWIJKING: "afwijking",
    MELDING_ONBEREIKBAAR: "onbereikbaar",
    MELDING_GAST: "gast",
}

OPSLAG_SLEUTEL = DOMAIN
OPSLAG_VERSIE = 1

# Paneel.
PANEEL_URL = "laadplanner"
PANEEL_COMPONENT = "laadplanner-panel"
PANEEL_STATISCH = "/laadplanner_static"

SERVICE_EENMALIG_TOEVOEGEN = "eenmalig_doel_toevoegen"
SERVICE_EENMALIG_WISSEN = "eenmalige_doelen_wissen"
SERVICE_EXPORT = "export_sessies"
SERVICE_RENDEMENT_RESETTEN = "rendement_resetten"
EXPORT_BESTAND = "laadplanner_sessies.csv"
EVENT_SESSIE = f"{DOMAIN}_sessie"
ATTR_VERTREK = "vertrek"
ATTR_LAADSTAND = "laadstand"
ATTR_AFSTAND_KM = "afstand_km"
ATTR_VOORVERWARMEN = "voorverwarmen"
