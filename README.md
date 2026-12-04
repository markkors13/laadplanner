# Laadplanner

Home Assistant custom integratie die het laden van één auto (Polestar 2) op één
laadpunt (Peblar Business) plant. Vervangt EVCC. De Peblar volgt het
zonne-overschot en wisselt zelf tussen 1 en 3 fasen; de Laadplanner kiest per
moment alleen de modus.

## Fase 1 (kern)

| Strategie | Wanneer | Peblar |
| --- | --- | --- |
| Nu maximaal | Schakelaar aan; gaat uit bij loskoppelen | `default`, max. stroom |
| Zon | Alle andere gevallen | `custom_solar`, net-doel 0 W, max. stroom |
| Onbekend | Laadpaal niet bereikbaar | niets schrijven; melding na 5 min |

Entiteiten op het apparaat "Laadplanner":

- `switch` Laadregeling actief: hoofdschakelaar, standaard uit. Uit = niets aansturen.
- `switch` Nu maximaal laden.
- `sensor` Strategie (enum), met `reden` en `sinds` als attribuut.

De Peblar wordt alleen via HA-services aangestuurd en alleen bij een afwijking.
Een handmatige wijziging wordt in de volgende cyclus teruggezet (met een
waarschuwing in het log). Bij het aanzetten van de hoofdschakelaar volgt een
melding als de limietbron van de Peblar `local_modbus_api` is (EVCC stuurt nog).

**Let op:** zet de prototype-automation "Laadregeling – Peblar modus bepalen"
(of `input_boolean.laadregeling_actief`) uit voordat je de hoofdschakelaar
aanzet, anders sturen beide de Peblar.

## Installatie

Via HACS als custom repository, of kopieer `custom_components/laadplanner`
naar de `config/custom_components`-map van Home Assistant en herstart. Voeg
daarna de integratie "Laadplanner" toe; de bekende entity-id's staan al
ingevuld.

## Ontwikkelen

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements_test.txt
.\.venv\Scripts\python.exe -m pytest
```

De tests dekken de pure modules (`planner.py`, `actuator.py`) en hebben Home
Assistant niet nodig.
