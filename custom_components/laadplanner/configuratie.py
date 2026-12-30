"""Stroomtarieven uit de integratie Configuratie (zonder HA, zodat het te testen is).

`hass.data["configuratie"]` is een dict. Ontbreekt die, heeft ze een andere vorm of
staat er geen stroomtarief in, dan is het resultaat None en gelden de eigen
opties van de Laadplanner: het laden mag nooit van Configuratie afhangen.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Any

from .sessie import Tarief

CONFIGURATIE = "configuratie"
VERSIE = 1


@dataclass(frozen=True, slots=True)
class Contract:
    """Het stroomcontract zoals het op een dag bekend is."""

    # Geldt vandaag een dynamisch tarief?
    dynamisch: bool
    # Eerste dag van het vaste contract na het dynamische; None = geen einde.
    dynamisch_tot: date | None
    # Vaste tarieven, oudste eerst; leeg als er alleen dynamische zijn.
    tarieven: tuple[Tarief, ...]


def _dag(tarief: dict[str, Any]) -> date:
    return date.min if tarief["vanaf"] is None else date.fromisoformat(tarief["vanaf"])


def _op(lijst: list[dict[str, Any]], dag: date) -> dict[str, Any] | None:
    """Het tarief op `dag`; voor het oudste tarief het oudste."""
    geldig = [t for t in lijst if _dag(t) <= dag]
    return geldig[-1] if geldig else (lijst[0] if lijst else None)


def _vast_tarief(dag: date, stroom: dict[str, Any], terug: dict[str, Any] | None) -> Tarief:
    prijs = float(stroom["prijs"])
    if terug is None or terug["wijze"] == "salderen":
        # Salderen, of niets ingevuld: zon in de auto kost dan wat netstroom kost.
        return Tarief(dag, net=prijs, teruglever_vergoeding=prijs, teruglever_kosten=0.0)
    return Tarief(
        dag,
        net=prijs,
        teruglever_vergoeding=float(terug["vergoeding"]),
        teruglever_kosten=float(terug["kosten"]),
    )


def lees_contract(gegevens: Any, vandaag: date) -> Contract | None:
    if not isinstance(gegevens, dict) or gegevens.get("versie") != VERSIE:
        return None
    try:
        stroom = sorted(gegevens["tarieven"]["stroom"], key=_dag)
        terug = sorted(gegevens["tarieven"]["teruglevering"], key=_dag)
        if not stroom:
            return None
        # Elke dag waarop de stroomprijs of de vergoeding verandert.
        dagen = sorted({_dag(t) for t in (*stroom, *terug)})
        tarieven = tuple(
            _vast_tarief(dag, op_dag, _op(terug, dag))
            for dag in dagen
            if (op_dag := _op(stroom, dag))["wijze"] == "vast"
        )
        nu = _op(stroom, vandaag)
        dynamisch = nu["wijze"] == "dynamisch"
        einde = next(
            (_dag(t) for t in stroom if _dag(t) > vandaag and t["wijze"] == "vast"), None
        )
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return Contract(dynamisch, einde if dynamisch else None, tarieven)
