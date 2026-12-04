# Laadplanner

Home Assistant custom integratie die het laden van één auto (Polestar 2) op één
laadpunt (Peblar Business) plant. Vervangt EVCC. De Peblar volgt het
zonne-overschot en wisselt zelf tussen 1 en 3 fasen; de Laadplanner kiest per
moment alleen de modus.

## Strategieën

De eerste regel die geldt wint. Alleen met de hoofdschakelaar aan wordt de
Peblar aangestuurd.

| Voorrang | Strategie | Wanneer | Peblar |
| --- | --- | --- | --- |
| – | Onbekend | Laadpaal niet bereikbaar | niets schrijven; melding na 5 min |
| 1 | Nu maximaal | Schakelaar aan; gaat uit bij loskoppelen | `default`, max. stroom |
| 2 | Doel | Doel anders niet op tijd haalbaar | `default`, max. stroom |
| 3 | Voorverwarmen | Binnen het venster vóór vertrek (standaard 30 min) | `default`, max. stroom |
| 4 | Netblok | Netblok-schedule aan én het doel heeft nog energie nodig | `default`, max. stroom |
| 5 | Zon | Alle andere gevallen | `custom_solar`, net-doel 0 W, max. stroom |

Een gekozen strategie blijft minimaal 5 min staan (hysterese); Nu maximaal en
Onbekend wisselen direct.

### Doelen en planning

- Werkdagen (ma–vr) en weekend (za–zo) hebben elk een aan/uit, vertrektijd en
  doel-laadstand. Standaard uit, 07:30 / 10:00, 65 %.
- Eenmalige doelen via de service `laadplanner.eenmalig_doel_toevoegen`, met een
  laadstand of een afstand in km (omgerekend met het bereik bij volle accu).
  `laadplanner.eenmalige_doelen_wissen` wist ze; verlopen doelen verdwijnen vanzelf.
- Benodigde energie = max(doel − laadstand, 0) / 100 × C / η, +10 % als de
  laatste Polestar-meting ouder is dan 6 uur.
- Netladen vanaf = vertrek − energie / max. vermogen − marge (30 min).
- Is het doel niet meer haalbaar, dan direct Doel en een melding met de
  verwachte laadstand bij vertrek.
- Zonne-energie tot vertrek telt nog als 0 (Solcast volgt in fase 4).

### Laadstand-schatting

De Polestar-cloud loopt achter. De Laadplanner schat daarom zelf mee vanaf de
laatste echte meting (het anker) plus de geladen kWh volgens de energieteller
van de Peblar × η / C. De tellerstand op het moment van de meting wordt uit de
recente tellerstanden opgezocht, zodat een late cloudmeting niet dubbel telt.
Zonder laadkabel geldt de laatste meting. Tijdens het laden worden de
Polestar-sensoren elke 15 min ververst (instelbaar, 0 = uit), daarbuiten nooit.

## Entiteiten

Alle entiteiten horen bij het apparaat "Laadplanner". De entity-id's liggen vast,
ongeacht de taal van Home Assistant.

| Entity-id | Functie |
| --- | --- |
| `switch.laadplanner_laadregeling_actief` | Hoofdschakelaar, standaard uit |
| `switch.laadplanner_nu_maximaal` | Override tot loskoppelen |
| `sensor.laadplanner_strategie` | Strategie, met `reden` en `sinds` |
| `switch.laadplanner_doel_werkdagen_actief`, `…_weekend_actief` | Doel aan/uit |
| `time.laadplanner_doel_werkdagen_vertrek`, `…_weekend_vertrek` | Vertrektijd |
| `number.laadplanner_doel_werkdagen_laadstand`, `…_weekend_laadstand` | Doel in % |
| `number.laadplanner_voorverwarmen` | Venster vóór vertrek (min, 0 = uit) |
| `sensor.laadplanner_volgend_vertrek` | Eerstvolgende doel |
| `sensor.laadplanner_geschatte_laadstand` | Schatting, met laatste meting als attribuut |
| `sensor.laadplanner_benodigde_energie` | kWh tot doel, netzijde |
| `sensor.laadplanner_netladen_vanaf` | Laatste starttijd netladen |

Doelen, eenmalige doelen en het anker staan in de opslag van de integratie
(`.storage/laadplanner`) en overleven een herstart.

In de options flow: accucapaciteit, max. laadvermogen, laadrendement, marge,
pollinterval, netblok-schedule, max. stroom, hysterese en update-interval.

## Veiligheid

De Peblar wordt alleen via HA-services aangestuurd en alleen bij een afwijking.
Na een schrijfactie krijgt de Peblar 60 s om zijn nieuwe stand te melden. Een
handmatige wijziging daarna wordt teruggezet (met een waarschuwing in het log).
Bij het aanzetten van de hoofdschakelaar volgt een melding als de limietbron
van de Peblar `local_modbus_api` is (EVCC stuurt nog).

**Let op:** zet EVCC uit (of koppel de Peblar daar los) voordat je de
hoofdschakelaar aanzet, anders sturen beide de Peblar. Met de hoofdschakelaar
uit leest en rekent de Laadplanner alleen mee; zo kun je de gekozen strategie
eerst naast EVCC vergelijken.

## Installatie

Via HACS als custom repository, of kopieer `custom_components/laadplanner`
naar de `config/custom_components`-map van Home Assistant en herstart. Voeg
daarna de integratie "Laadplanner" toe; de bekende entity-id's staan al
ingevuld. Een bestaande installatie uit fase 1 wordt automatisch gemigreerd.

Voor netblokken: maak een schedule-helper aan met de tijdsblokken waarin van
het net geladen mag worden, en kies die in de opties van de Laadplanner.
Zonder schedule doet de strategie Netblok niets.

## Ontwikkelen

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements_test.txt
.\.venv\Scripts\python.exe -m pytest
```

De unit-tests dekken de pure modules (`planner.py`, `doelen.py`,
`schatting.py`, `actuator.py`) en hebben Home Assistant niet nodig.
