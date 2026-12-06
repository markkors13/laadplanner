"""Laadstand-schatting tussen de (trage) metingen van de Polestar-cloud.

Pure Python zonder Home Assistant. Werkt met een anker: de laatste echte
meting en de stand van de energieteller van de laadpaal op het moment
van die meting. Schatting = anker + geladen kWh × η / C × 100.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any


def _utc(moment: datetime) -> datetime:
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ValueError("Tijden moeten timezone-aware zijn")
    return moment.astimezone(UTC)


@dataclass(frozen=True, slots=True)
class TellerMeting:
    """Stand van de energieteller (kWh, oplopend) op een moment."""

    tijd: datetime
    kwh: float


@dataclass(frozen=True, slots=True)
class Anker:
    """Laatste echte laadstand-meting met de tellerstand op dat moment."""

    laadstand: float
    tijd: datetime
    teller_kwh: float

    def naar_dict(self) -> dict[str, Any]:
        return {
            "laadstand": self.laadstand,
            "tijd": self.tijd.isoformat(),
            "teller_kwh": self.teller_kwh,
        }

    @classmethod
    def van_dict(cls, data: dict[str, Any] | None) -> Anker | None:
        if not data:
            return None
        try:
            tijd = datetime.fromisoformat(data["tijd"])
            if tijd.tzinfo is None:
                return None
            return cls(
                laadstand=float(data["laadstand"]),
                tijd=tijd,
                teller_kwh=float(data["teller_kwh"]),
            )
        except (KeyError, TypeError, ValueError):
            return None


def voeg_tellermeting_toe(
    metingen: Sequence[TellerMeting],
    meting: TellerMeting,
    bewaartijd: timedelta,
) -> list[TellerMeting]:
    """Voeg een tellerstand toe als die veranderd is en ruim oude op.

    De laatste meting vóór de bewaargrens blijft staan, zodat een
    tellerstand op een tijdstip net daarna nog te bepalen is.
    """
    lijst = list(metingen)
    if not lijst or abs(lijst[-1].kwh - meting.kwh) > 1e-9:
        lijst.append(meting)
    grens = _utc(meting.tijd) - bewaartijd
    oud = [i for i, m in enumerate(lijst) if _utc(m.tijd) < grens]
    if oud:
        lijst = lijst[oud[-1] :]
    return lijst


def teller_op(metingen: Sequence[TellerMeting], moment: datetime) -> float | None:
    """Tellerstand op `moment`: de laatste meting op of vóór dat moment.

    Ligt het moment vóór alle metingen, dan de oudste bekende stand. Dat
    telt mogelijk te weinig geladen energie mee: een veilige onderschatting.
    """
    if not metingen:
        return None
    doel = _utc(moment)
    stand = metingen[0].kwh
    for meting in metingen:
        if _utc(meting.tijd) <= doel:
            stand = meting.kwh
        else:
            break
    return stand


def werk_anker_bij(
    anker: Anker | None,
    meting_laadstand: float | None,
    meting_tijd: datetime | None,
    metingen: Sequence[TellerMeting],
    teller_nu: float | None,
) -> Anker | None:
    """Een nieuwere echte meting wordt het nieuwe anker."""
    if meting_laadstand is None or meting_tijd is None:
        return anker
    if anker is not None and _utc(meting_tijd) <= _utc(anker.tijd):
        return anker
    teller = teller_op(metingen, meting_tijd)
    if teller is None:
        teller = teller_nu
    if teller is None:
        return anker
    return Anker(laadstand=float(meting_laadstand), tijd=meting_tijd, teller_kwh=teller)


def schat_laadstand(
    anker: Anker | None,
    teller_nu: float | None,
    aangesloten: bool,
    rendement: float,
    capaciteit_kwh: float,
) -> float | None:
    """Geschatte laadstand in %, begrensd op 100.

    Zonder laadkabel geldt de laatste meting.
    """
    if anker is None:
        return None
    if not aangesloten or teller_nu is None:
        return anker.laadstand
    geladen = max(teller_nu - anker.teller_kwh, 0.0)
    return min(100.0, anker.laadstand + geladen * rendement / capaciteit_kwh * 100)


# Een meting kort voor het aansluiten telt nog als "sinds aangesloten": de
# auto meldt zich vaak bij het parkeren, net voor de stekker erin gaat.
AANSLUIT_MARGE = timedelta(minutes=15)


def is_verouderd(
    meting_tijd: datetime | None,
    nu: datetime,
    max_leeftijd: timedelta,
    aangesloten_sinds: datetime | None = None,
) -> bool:
    """Is de laatste echte meting ouder dan `max_leeftijd` (of onbekend)?

    Zolang de auto sinds de meting aangesloten bleef (`aangesloten_sinds`,
    None = nu niet aangesloten), kan er niet gereden zijn: de schatting met
    de laadpaalteller is dan betrouwbaar en de meting niet verouderd.
    """
    if meting_tijd is None:
        return True
    if aangesloten_sinds is not None and _utc(meting_tijd) >= _utc(aangesloten_sinds) - AANSLUIT_MARGE:
        return False
    return _utc(nu) - _utc(meting_tijd) > max_leeftijd


# -- zelflerend rendement ---------------------------------------------------

# Minimaal verschil tussen twee metingen om van te leren (%-punt). De
# Polestar meldt hele procenten; bij 10 %-punt is de afrondfout ≤ 10 %.
LEER_MIN_VERSCHIL = 10.0
# Gewicht van een nieuwe meting in het gemiddelde.
LEER_GEWICHT = 0.2
RENDEMENT_MIN = 0.75
RENDEMENT_MAX = 0.98
# Metingen hierbuiten zijn geen laadrendement (rijden, klimaat, fout).
PLAUSIBEL_MIN = 0.5
PLAUSIBEL_MAX = 1.1


@dataclass(frozen=True, slots=True)
class Leerstap:
    """Uitkomst van één vergelijking tussen twee metingen."""

    meting: float | None
    nieuw_rendement: float
    nieuwe_basis: Anker | None


def leer_rendement(
    rendement: float,
    basis: Anker | None,
    nieuw: Anker,
    capaciteit_kwh: float,
) -> Leerstap:
    """Vergelijk een nieuwe meting met de leerbasis.

    η = (ΔSoC / 100 × C) / geladen kWh tussen beide metingen. Het nieuwe
    rendement is 80 % oud + 20 % meting, begrensd op 75–98 %. Een daling van
    de laadstand of een onwaarschijnlijke uitkomst maakt de nieuwe meting de
    basis zonder te leren; minder dan 10 %-punt verschil laat de basis staan.
    """
    if basis is None or _utc(nieuw.tijd) <= _utc(basis.tijd):
        return Leerstap(None, rendement, nieuw if basis is None else basis)
    verschil = nieuw.laadstand - basis.laadstand
    geladen = nieuw.teller_kwh - basis.teller_kwh
    if verschil < 0 or geladen < 0:
        return Leerstap(None, rendement, nieuw)
    if verschil < LEER_MIN_VERSCHIL:
        return Leerstap(None, rendement, basis)
    if geladen <= 0:
        return Leerstap(None, rendement, nieuw)
    meting = verschil / 100 * capaciteit_kwh / geladen
    if not PLAUSIBEL_MIN <= meting <= PLAUSIBEL_MAX:
        return Leerstap(None, rendement, nieuw)
    gemiddeld = (1 - LEER_GEWICHT) * rendement + LEER_GEWICHT * meting
    return Leerstap(meting, min(max(gemiddeld, RENDEMENT_MIN), RENDEMENT_MAX), nieuw)
