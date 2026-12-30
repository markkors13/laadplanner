"""Websocket-API voor het paneel: plan, verloop, sessies en export."""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AUTO_LAADLIMIET,
    CONF_SOLCAST_ACTIEF,
    DOMAIN,
    EXPORT_BESTAND,
)
from .coordinator import LaadplannerCoordinator
from .doelen import TerugkerendDoel
from .piek import PiekInstelling
from .sessie import naar_csv, per_maand, tarief_op
from .verloop import bereken_verloop, zon_overschot

# Grafiek: tot vertrek (minimaal 6 uur, hooguit een week vooruit); zonder
# vertrek 24 uur.
GRAFIEK_MIN = timedelta(hours=6)
GRAFIEK_STANDAARD = timedelta(hours=24)
GRAFIEK_MAX = timedelta(days=7)
MAX_SESSIES = 500


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def _coordinator(hass: HomeAssistant) -> LaadplannerCoordinator | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


@callback
def async_registreer(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_data)
    websocket_api.async_register_command(hass, ws_csv)
    websocket_api.async_register_command(hass, ws_eenmalig_verwijderen)
    websocket_api.async_register_command(hass, ws_eenmalig_voorverwarmen)
    websocket_api.async_register_command(hass, ws_piekuren_bewaren)
    websocket_api.async_register_command(hass, ws_terugkerend_bewaren)
    websocket_api.async_register_command(hass, ws_terugkerend_verwijderen)
    websocket_api.async_register_command(hass, ws_meldingen)
    websocket_api.async_register_command(hass, ws_melding_bewaren)


def _niet_geladen(connection: websocket_api.ActiveConnection, msg_id: int) -> None:
    connection.send_error(msg_id, "niet_geladen", "De Laadplanner is niet geladen")


def paneel_data(coordinator: LaadplannerCoordinator) -> dict[str, Any]:
    """Alles wat het paneel naast de entiteit-states nodig heeft."""
    nu = dt_util.now()
    tijdzone = dt_util.get_default_time_zone()
    data = coordinator.data
    config = coordinator.planner_config()
    entry = coordinator.config_entry

    vertrek = None if data is None else data.vertrek
    plan_ = None if data is None else data.beslissing.doelplan
    tot = nu + GRAFIEK_STANDAARD
    if vertrek is not None:
        tot = min(max(vertrek.tijd, nu + GRAFIEK_MIN), nu + GRAFIEK_MAX)

    zon_actief = bool(entry.options.get(CONF_SOLCAST_ACTIEF, False))
    perioden = coordinator.zon_perioden or coordinator.lees_zon_perioden(altijd=True)
    limiet = coordinator.getal(CONF_AUTO_LAADLIMIET) or 100.0
    laadstand = None if data is None else data.laadstand_geschat

    verloop = []
    if laadstand is not None:
        verloop = [
            {
                "t": _iso(punt.tijd),
                "soc": punt.laadstand,
                "zon": punt.zon_kw,
                "net": punt.net_kw,
            }
            for punt in bereken_verloop(
                nu,
                tot,
                laadstand,
                perioden,
                None if plan_ is None else plan_.laatste_start,
                None if vertrek is None else vertrek.laadstand,
                max_laad_kw=config.max_vermogen_kw,
                rendement=config.rendement,
                capaciteit_kwh=config.capaciteit_kwh,
                huisverbruik_kw=config.huisverbruik_kw,
                min_laad_kw=config.min_zon_kw,
                limiet=max(limiet, 1.0),
                piek=coordinator.piek_blokken,
                deadline=None if vertrek is None else vertrek.tijd - config.marge,
                netblokken=(plan_.goedkope_blokken or ()) if plan_ is not None else (),
            )
        ]
    zon = [
        {
            "t": _iso(periode.start),
            "pv": round(periode.kw, 3),
            "auto": round(
                zon_overschot(
                    perioden,
                    periode.start,
                    config.huisverbruik_kw,
                    config.min_zon_kw,
                    config.max_vermogen_kw,
                ),
                3,
            ),
        }
        for periode in perioden
        if periode.einde > nu and periode.start < tot
    ]

    tarief = tarief_op(coordinator.tarieven, nu.date())
    sessies = sorted(coordinator.sessies, key=lambda r: r.start, reverse=True)
    return {
        "entiteiten": dict(entry.data),
        "entry_id": entry.entry_id,
        "nu": _iso(nu),
        "grafiek_tot": _iso(tot),
        "vertrek": None
        if vertrek is None
        else {
            "tijd": _iso(vertrek.tijd),
            "laadstand": vertrek.laadstand,
            "bron": vertrek.bron.value,
            "afstand_km": vertrek.afstand_km,
            "dagen": vertrek.dagen,
            "doel_id": vertrek.doel_id,
            "voorverwarmen": vertrek.voorverwarmen,
        },
        "terugkerend": [
            {**doel.naar_dict(), "label": doel.label} for doel in coordinator.terugkerend
        ],
        "doelplan": None
        if plan_ is None
        else {
            "benodigde_energie_kwh": plan_.benodigde_energie_kwh,
            "laatste_start": _iso(plan_.laatste_start),
            "netladen_vanaf": _iso(plan_.netladen_vanaf(nu)),
            "goedkoop": plan_.goedkope_blokken is not None,
            "wacht_op_prijzen": plan_.wacht_op_prijzen,
            "verwachte_laadstand": plan_.verwachte_laadstand,
            "haalbaar": plan_.haalbaar,
            "zon_energie_kwh": plan_.zon_energie_kwh,
            "effectief_doel": plan_.effectief_doel,
        },
        "zon_actief": zon_actief,
        "piekuren": {
            "aan": coordinator.piek_aan,
            "blokken": [
                {**blok.naar_dict(), "label": blok.label} for blok in coordinator.piekuren
            ],
        },
        "piek": [
            {"van": _iso(start.astimezone(tijdzone)), "tot": _iso(einde.astimezone(tijdzone))}
            for start, einde in coordinator.piek_blokken
            if einde > nu and start < tot
        ],
        "prijzen": [
            {"van": _iso(p.start.astimezone(tijdzone)), "prijs": p.prijs}
            for p in coordinator.prijzen
            if p.einde > nu and p.start < tot
        ],
        "afwijking": None if data is None else data.afwijking,
        "zon": zon,
        "verloop": verloop,
        "laadlimiet": limiet,
        "eenmalig": [
            {
                "vertrek": _iso(doel.vertrek),
                "laadstand": doel.laadstand,
                "afstand_km": doel.afstand_km,
                "voorverwarmen": doel.voorverwarmen,
            }
            for doel in sorted(coordinator.eenmalig, key=lambda d: d.vertrek)
        ],
        "sessies": [record.samenvatting() for record in sessies[:MAX_SESSIES]],
        "aantal_sessies": len(sessies),
        "maanden": [
            {
                "maand": maand,
                "kwh_zon": round(totaal.kwh_zon, 2),
                "kwh_net": round(totaal.kwh_net, 2),
                "kosten_eur": round(totaal.kosten_eur, 2),
                "besparing_eur": round(totaal.besparing_eur, 2),
                "ere_eur": round(totaal.ere_eur, 2),
                "aantal": totaal.aantal,
            }
            for maand, totaal in per_maand(coordinator.sessies, nu, tijdzone)
        ],
        "tarief": {
            **tarief.naar_dict(),
            "zon_netto": round(tarief.zon_netto, 5),
            "dynamisch": coordinator.dynamisch,
            "configuratie": coordinator.contract is not None,
            "dynamisch_tot": _iso(coordinator.dynamisch_einde),
            "actueel": coordinator.actuele_prijs(),
        },
        "instellingen": {
            "capaciteit_kwh": config.capaciteit_kwh,
            "max_vermogen_kw": config.max_vermogen_kw,
            "rendement_pct": round(config.rendement * 100, 1),
            "rendement_geleerd": coordinator.rendement_geleerd is not None,
            "marge_min": round(config.marge.total_seconds() / 60),
            "huisverbruik_w": round(config.huisverbruik_kw * 1000),
        },
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/data"})
@callback
def ws_data(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    connection.send_result(msg["id"], paneel_data(coordinator))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/csv"})
@callback
def ws_csv(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """CSV als tekst, zodat het paneel hem als download aanbiedt (ook op de telefoon)."""
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    connection.send_result(
        msg["id"],
        {
            "bestandsnaam": EXPORT_BESTAND,
            "csv": naar_csv(coordinator.sessies, dt_util.get_default_time_zone()),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/eenmalig_verwijderen",
        vol.Required("vertrek"): str,
    }
)
@websocket_api.async_response
async def ws_eenmalig_verwijderen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    vertrek = dt_util.parse_datetime(msg["vertrek"])
    if vertrek is None:
        connection.send_error(msg["id"], "ongeldig", "Ongeldige vertrektijd")
        return
    verwijderd = await coordinator.async_verwijder_eenmalig(vertrek)
    connection.send_result(msg["id"], {"verwijderd": verwijderd})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/eenmalig_voorverwarmen",
        vol.Required("vertrek"): str,
        vol.Required("voorverwarmen"): bool,
    }
)
@websocket_api.async_response
async def ws_eenmalig_voorverwarmen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    vertrek = dt_util.parse_datetime(msg["vertrek"])
    if vertrek is None:
        connection.send_error(msg["id"], "ongeldig", "Ongeldige vertrektijd")
        return
    gevonden = await coordinator.async_zet_eenmalig_voorverwarmen(vertrek, msg["voorverwarmen"])
    connection.send_result(msg["id"], {"gevonden": gevonden})


def _tijd(waarde: str) -> time:
    try:
        return time.fromisoformat(waarde).replace(second=0, microsecond=0)
    except ValueError as err:
        raise vol.Invalid("Ongeldige tijd") from err


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/terugkerend_bewaren",
        vol.Optional("doel_id"): str,
        vol.Required("dagen"): vol.All(
            [vol.All(vol.Coerce(int), vol.Range(min=0, max=6))], vol.Length(min=1)
        ),
        vol.Required("tijd"): _tijd,
        vol.Required("laadstand"): vol.All(vol.Coerce(int), vol.Range(min=10, max=100)),
        vol.Optional("actief", default=True): bool,
        vol.Optional("voorverwarmen", default=True): bool,
    }
)
@websocket_api.async_response
async def ws_terugkerend_bewaren(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Nieuw terugkerend doel (zonder doel_id) of een bestaand doel wijzigen."""
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    doel = TerugkerendDoel(
        id=msg.get("doel_id") or uuid.uuid4().hex[:8],
        dagen=frozenset(msg["dagen"]),
        tijd=msg["tijd"],
        laadstand=msg["laadstand"],
        actief=msg["actief"],
        voorverwarmen=msg["voorverwarmen"],
    )
    await coordinator.async_bewaar_terugkerend(doel)
    connection.send_result(msg["id"], {"doel_id": doel.id})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/terugkerend_verwijderen",
        vol.Required("doel_id"): str,
    }
)
@websocket_api.async_response
async def ws_terugkerend_verwijderen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    verwijderd = await coordinator.async_verwijder_terugkerend(msg["doel_id"])
    connection.send_result(msg["id"], {"verwijderd": verwijderd})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/meldingen"})
@websocket_api.async_response
async def ws_meldingen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Alle telefoons met de Companion-app en welke meldingen ze krijgen."""
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    connection.send_result(msg["id"], await coordinator.async_meldingen())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/melding_bewaren",
        vol.Required("dienst"): vol.All(str, vol.Match(r"^notify\.mobile_app_\w+$")),
        vol.Required("aan"): bool,
        vol.Required("soorten"): [str],
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_melding_bewaren(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    await coordinator.async_bewaar_melding(msg["dienst"], msg["aan"], msg["soorten"])
    connection.send_result(msg["id"], await coordinator.async_meldingen())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/piekuren_bewaren",
        vol.Required("aan"): bool,
        vol.Required("blokken"): [
            {
                vol.Optional("id"): str,
                vol.Required("dagen"): vol.All(
                    [vol.All(vol.Coerce(int), vol.Range(min=0, max=6))], vol.Length(min=1)
                ),
                vol.Required("van"): _tijd,
                vol.Required("tot"): _tijd,
            }
        ],
    }
)
@websocket_api.async_response
async def ws_piekuren_bewaren(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Piekuren aan/uit en alle blokken in één keer (de volledige lijst)."""
    if (coordinator := _coordinator(hass)) is None:
        _niet_geladen(connection, msg["id"])
        return
    blokken = []
    for item in msg["blokken"]:
        if item["van"] == item["tot"]:
            connection.send_error(msg["id"], "ongeldig", "Begin en einde van een piekblok zijn gelijk")
            return
        blokken.append(
            PiekInstelling(
                id=item.get("id") or uuid.uuid4().hex[:8],
                dagen=frozenset(item["dagen"]),
                van=item["van"],
                tot=item["tot"],
            )
        )
    await coordinator.async_bewaar_piekuren(msg["aan"], blokken)
    connection.send_result(msg["id"], {"aantal": len(blokken)})
