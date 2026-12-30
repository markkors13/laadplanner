# Laadplanner

Home Assistant custom integratie die het laden van één auto (Polestar 2) op één
laadpunt (Peblar Business) plant. Vervangt EVCC. Een gastauto aan de
laadpaal wordt herkend en apart behandeld (zie Gastauto). De Peblar volgt het
zonne-overschot en wisselt zelf tussen 1 en 3 fasen; de Laadplanner kiest per
moment alleen de modus.

## Strategieën

De eerste regel die geldt wint. Alleen met de hoofdschakelaar aan wordt de
Peblar aangestuurd.

| Voorrang | Strategie | Wanneer | Peblar |
| --- | --- | --- | --- |
| – | Onbekend | Laadpaal niet bereikbaar | niets schrijven; melding na 5 min |
| 1 | Nu maximaal | Schakelaar aan; gaat uit bij loskoppelen | `default`, max. stroom |
| 2 | Gastauto | Een gastauto aan de laadpaal (zie Gastauto); doelen en boost tellen dan niet. In de piekuren Piek, met "alleen zon" Zon | `default`, max. stroom |
| 3 | Boost | Schakelaar aan; gaat uit zodra de laadstand het boostdoel haalt (begrensd op de laadlimiet van de auto) of bij loskoppelen | `default`, max. stroom |
| 4 | Doel | Doel anders niet op tijd haalbaar; in de piekuren alleen als de tijd buiten de piek tekortschiet | `default`, max. stroom |
| 5 | Voorverwarmen | Binnen het venster vóór vertrek (standaard 30 min, 5–120 min), als voorverwarmen voor dat doel aan staat | `default`, vast 6 A (± 4,1 kW op 3 fasen), nooit boven de max. stroom |
| 6 | Netblok | Netblok-schedule aan, buiten de piekuren, én het doel heeft nog energie nodig | `default`, max. stroom |
| 7 | Goedkoopste uren | Dynamische prijzen aan, auto aangesloten en nu in een van de goedkoopste uren voor het doel (die liggen buiten de piek) | `default`, max. stroom |
| 8 | Piek | Auto aangesloten en binnen de piekuren: geen netladen | `custom_solar`, net-doel 0 W, max. stroom |
| 9 | Zon | Alle andere gevallen | `custom_solar`, net-doel 0 W, max. stroom |

Een gekozen strategie blijft minimaal 5 min staan (hysterese); Nu maximaal,
Gastauto, Boost en Onbekend wisselen direct. Nu maximaal en Boost sluiten elkaar uit:
de ene aanzetten zet de andere uit.

### Gastauto

De Peblar weet niet welke auto er aan hangt. Meldt de Peblar een auto en de
eigen auto (`auto_verbinding`, bij de Polestar `Disconnected`) 5 minuten na
het aansluiten nog steeds dat hij niet aangesloten is, dan is het een gast.
De Polestar-cloud volgt de laadpaal normaal binnen een minuut; voordat het een
gast wordt, ververst de Laadplanner die sensor na 1 en na 4 minuten. Een
onbekende status (`unavailable`) verandert niets aan wat het was.

- Wordt een gast herkend, dan telt de hele sessie als gast, ook de minuten
  vóór het herkennen. Wil je niet wachten: Maximaal laden.
- De schakelaar Gastauto staat in het paneel onder Instellingen
  (`switch.laadplanner_gast`) en geldt tot het loskoppelen. Is het toch de
  eigen auto, zet hem dan uit. Wordt een gast niet herkend (de eigen auto
  meldt elders `Connected`), zet hem dan aan. Zonder auto aan de laadpaal
  maakt aanzetten de volgende auto een gast.
- Een gast laadt op vol vermogen (in de piekuren alleen op zon) of alleen op
  zon: `select.laadplanner_gast_laden`, op dezelfde plek in het paneel.
  Nu maximaal gaat voor.
- Wat een gast laadt, telt niet mee in de schatting van de eigen auto: de
  schatting rekent met de laadpaalteller min alle gast-kWh. Zonder dat zou
  de eigen auto na een gast te hoog geschat worden, als hij aansluit zonder
  nieuwe meting.
- Tijdens een gast: geen rendement leren, de Polestar niet verversen, geen
  melding "doel niet haalbaar", en boost stopt niet op de laadstand van de
  eigen auto.
- De sessie krijgt het label gastauto (kolom `gast` in de export) en geen
  laadstanden; kWh en kosten tellen gewoon mee in de totalen.
- Pushmelding "Gastauto herkend" bij automatisch herkennen (per telefoon
  te kiezen, zoals de andere meldingen).

### Doelen en planning

- Terugkerende doelen: zoveel als nodig, elk met eigen weekdagen (bijv. ma, di
  en do), vertrektijd, doel-laadstand en aan/uit. Beheer via het paneel
  (Instellingen). Het vroegste vertrek van alle actieve doelen telt.
  Bestaande doelen voor werkdagen en weekend worden bij de update omgezet naar
  een doel ma–vr en een doel za, zo; hun oude entiteiten verdwijnen.
- Eenmalige doelen via de service `laadplanner.eenmalig_doel_toevoegen`, met een
  laadstand of een afstand in km (omgerekend met het bereik bij volle accu).
  `laadplanner.eenmalige_doelen_wissen` wist ze; verlopen doelen verdwijnen vanzelf.
- Benodigde energie = max(doel − laadstand, 0) / 100 × C / η, +10 % als de
  laatste Polestar-meting ouder is dan 6 uur.
- Netladen vanaf = vertrek − energie / max. vermogen − marge (30 min).
- Ligt het doel boven de laadlimiet die in de auto is ingesteld
  (`sensor.polestar_charging_target_level`), dan rekent de planner met die
  limiet: de auto stopt daar zelf. Het paneel waarschuwt dan.
- Is het doel niet meer haalbaar, dan direct Doel en een melding met de
  verwachte laadstand bij vertrek.
- Verwacht bij vertrek = netladen tot het doel plus al het verwachte
  zon-overschot (ook boven het doel), tot de laadlimiet van de auto. Dezelfde
  berekening tekent het verloop in het paneel.
- Met de zonnevoorspelling aan (opties → Zonnevoorspelling) schuift netladen
  naar achteren als er vóór vertrek zon verwacht wordt; zie hieronder.

### Dynamisch tarief

Met het dynamische tarief aan (opties → Dynamisch tarief, standaard aan)
leest de planner de uurprijzen uit het attribuut `prices` van de prijssensor
(standaard `sensor.current_electricity_price_all_in` van Frank Energie). Tussen
nu en vertrek − marge kiest hij de goedkoopste uren buiten de piek die samen
de benodigde netenergie leveren (benodigde energie min de verwachte zon); bij
gelijke prijs gaat eerder voor. In die uren laadt de auto op vol vermogen van
het net (strategie Goedkoopste uren), daarbuiten op zon. Elke cyclus wordt
opnieuw gekozen, met de actuele laadstand.

Het dynamische tarief loopt tot een einddatum (opties, standaard 1-1-2027).
Tot dan wordt gesaldeerd: een kWh zon in de auto kost de uurprijs van dat
moment, net als netstroom. Verwachte zon (Solcast) maakt een uur daarom niet
goedkoper en gaat niet van de benodigde energie af; zon die toch komt,
verlaagt vanzelf wat nog nodig is. Vanaf de einddatum gelden weer de vaste
tarieven (opties → Tarief) en plant de planner zoals zonder prijzen: netladen
zo laat mogelijk, met de verwachte zon ervoor.

- Reiken de prijzen niet tot vertrek − marge (de prijzen van morgen komen in
  de loop van de middag), dan plant de planner niet op prijs en wacht hij. In
  het plan staat dan alleen het vangnet vlak voor vertrek; het paneel toont
  "uiterlijk" bij Netladen vanaf en zegt dat het op de prijzen wacht.
- De laatst gelezen prijzen worden bewaard. Is de prijssensor even weg,
  bijvoorbeeld vlak na een herstart, dan plant de Laadplanner daarmee verder.
- De laatste starttijd blijft het vangnet: valt het laden in de goedkope uren
  tegen, dan laadt Doel alsnog op tijd.
- "Netladen vanaf" toont het begin van het eerste goedkope blok. Het paneel
  tekent de stroomprijs als stippellijn in de grafiek.
- De sessiekosten rekenen netstroom tegen de actuele all-in prijs; zie
  Sessielogboek.

### Zonnevoorspelling (Solcast)

Uit de `detailedForecast` van de Solcast-sensoren (vandaag t/m dag 7) telt per
half uur het overschot = PV − huisverbruik (standaard 400 W), begrensd op het
max. laadvermogen. Onder 1,4 kW (6 A op 1 fase) laadt de auto niet op zon en
telt het niet mee.

Netladen vanaf is het laatste moment waarop de verwachte zon tot dan plus vol
vermogen daarna de benodigde energie nog haalt. Zon ná dat moment telt niet:
dan laadt de auto al op vol vermogen. Is de zon alleen genoeg, dan wordt
netladen vanaf = vertrek − marge, als vangnet. Standaard rekent de planner met
`pv_estimate10` (voorzichtig: 1 op 10 kans dat het minder wordt). Staat de
voorspelling uit (standaard), dan telt zon als 0.

### Zelflerend laadrendement

Tussen twee Polestar-metingen in dezelfde sessie met minstens 10 %-punt
verschil geldt η = (ΔSoC / 100 × C) / geladen kWh. Het rendement wordt dan
80 % oud + 20 % meting, begrensd op 75–98 %, en bewaard. Alleen metingen van na
het aansluiten tellen (ervoor kan gereden zijn); een daling of een
onwaarschijnlijke uitkomst (buiten 50–110 %) begint opnieuw. Zolang er niets
geleerd is, geldt het ingestelde rendement. `laadplanner.rendement_resetten`
vergeet het geleerde rendement.

### Laadstand-schatting

De Polestar-cloud loopt achter. De Laadplanner schat daarom zelf mee vanaf de
laatste echte meting (het anker) plus de geladen kWh volgens de energieteller
van de Peblar × η / C. De tellerstand op het moment van de meting wordt uit de
recente tellerstanden opgezocht, zodat een late cloudmeting niet dubbel telt.
Zonder laadkabel geldt de laatste meting. Tijdens het laden worden de
Polestar-sensoren elke 15 min ververst (instelbaar, 0 = uit), daarbuiten nooit.

## Sessielogboek

Een sessie loopt van aansluiten tot loskoppelen en wordt bij het einde één
record in de opslag, plus het event `laadplanner_sessie` met alle velden.

- **Zon/net**: elke cyclus net = min(max(P1-import, 0), laadvermogen) en
  zon = laadvermogen − net, opgeteld tot kWh. Zonnestroom gaat dus eerst naar
  het huis. Ontbreekt de P1-waarde, dan telt het als net en krijgt de sessie
  `splitsing_onvolledig`.
- **Kosten** = kWh net × nettarief + kWh zon × (terugleververgoeding −
  terugleverkosten). Tarieven hebben een ingangsdatum (opties → Tarief); een
  sessie krijgt het tarief van haar startdag en verandert daarna niet meer.
  Standaard vanaf 1-1-2027: net € 0,26347, vergoeding € 0,06306, kosten
  € 0,03624 (zon netto € 0,02682).
- **Configuratie**: staat er een stroomtarief in de integratie
  [Configuratie](https://github.com/markkors13/configuratie), dan komen de vaste
  tarieven, de terugleververgoeding en het einde van het dynamische tarief
  daarvandaan. De opties Tarief en de einddatum hierboven gelden dan niet en zijn
  verborgen; is Configuratie er niet, dan weer wel.
- **Dynamisch tarief** (aan): elke cyclus krijgt het interval de actuele
  all-in prijs uit de kosten-prijssensor (standaard `sensor.totale_stroomprijs`,
  dezelfde als in het energiedashboard). Netstroom én zon (salderen) kosten
  dan die prijs; is de prijs even onbekend, dan het vaste tarief. Na de
  einddatum van het dynamische tarief alleen nog de vaste tarieven. `tarief_net` van de sessie is de gemiddelde prijs over
  alle geladen kWh, `dynamisch_pct` het deel dat tegen de actuele prijs is
  afgerekend.
- **Besparing** = wat alles van het net gekost had min de werkelijke kosten.
- **Bijgeladen** = geschatte laadstand bij loskoppelen − (geschatte)
  laadstand bij aansluiten. De eindstand is de laatste Polestar-meting plus
  wat de Peblar sindsdien geladen heeft (× rendement). Meldt de auto daarna
  nog een laadstand, gemeten tot 2 minuten na het loskoppelen, dan vervangt
  die echte meting de schatting.
- Het tabblad **Sessies** toont de lopende sessie bovenaan, gemarkeerd als
  *huidige sessie*.
- **ERE** = hoogste Joulo-schatting in de sessie. Joulo toont bij aansluiten
  kort nog het bedrag van de vorige sessie; waarden tellen pas na de reset
  naar 0.
- **Controle**: de geïntegreerde kWh tegen de energieteller van de Peblar;
  `controle_afwijking` bij meer dan 5 % verschil.
- Een herstart of herladen hervat de lopende sessie uit de opslag. Is de auto
  losgekoppeld terwijl HA uit stond, dan eindigt de sessie bij de laatste
  meting. Sessies onder 0,05 kWh worden niet bewaard.
- `laadplanner.export_sessies` schrijft alle sessies naar
  `config/laadplanner_sessies.csv` (puntkomma, decimale komma, voor Excel).

## Paneel

De integratie zet een paneel "Laadplanner" in de zijbalk (ook voor
niet-beheerders), gemaakt voor de telefoon. Vier tabbladen:

- **Status**: laadstand met de laadlimiet van de auto ("gemeten" als die
  gelijk is aan de laatste Polestar-meting, anders "geschat"), actieradius,
  strategie met reden, de knoppen "Maximaal laden" en "Boost tot …%", laadvermogen zon/net en
  de lopende sessie.
- **Plan**: volgend vertrek, benodigde energie, netladen vanaf, en een grafiek
  met de verwachte zon, de netlaadblokken en het verwachte verloop van de
  laadstand tot vertrek. Eenmalige doelen toevoegen en verwijderen.
- **Sessies**: totalen deze maand en dit jaar, een staafgrafiek per maand
  (kWh zon/net of netto kosten: zon + net − verwachte ERE) en de sessielijst; exporteren als CSV downloadt het bestand
  direct (ook op de telefoon).
- **Instellingen**: doelen, voorverwarmen, piekuren, een link naar de meldingen, de
  schakelaar Gastauto met hoe een gast laadt, gebruikte waarden (capaciteit,
  vermogen, rendement, tarief), rendement resetten, een link naar de opties
  en helemaal onderaan de hoofdschakelaar. Uitschakelen vraagt om
  bevestiging, zodat hij niet per ongeluk uitgaat tijdens het scrollen.

Welke telefoon welke melding krijgt, kies je in
[Configuratie](https://github.com/markkors13/configuratie) (vanaf 0.2.0). Een melding
die geen enkele telefoon krijgt, verschijnt in Home Assistant; zonder
Configuratie geldt dat voor alle meldingen.

Het paneel gebruikt de entiteiten hieronder en drie websocket-commando's:
`laadplanner/data` (plan, verloop, zon, sessies, maandtotalen),
`laadplanner/csv` en `laadplanner/eenmalig_verwijderen`. Het volgt het
licht/donker-thema van Home Assistant.

## Entiteiten

Alle entiteiten horen bij het apparaat "Laadplanner". De entity-id's liggen vast,
ongeacht de taal van Home Assistant.

| Entity-id | Functie |
| --- | --- |
| `switch.laadplanner_laadregeling_actief` | Hoofdschakelaar, standaard uit |
| `switch.laadplanner_nu_maximaal` | Override tot loskoppelen |
| `switch.laadplanner_boost` | Vol vermogen tot het boostdoel, daarna terug naar het plan |
| `number.laadplanner_boost_laadstand` | Boostdoel in % (standaard 80) |
| `switch.laadplanner_gast` | Gastauto aan de laadpaal: herkend of handmatig, tot loskoppelen |
| `select.laadplanner_gast_laden` | Hoe een gast laadt: `maximaal` of `zon` |
| `sensor.laadplanner_strategie` | Strategie, met `reden` en `sinds` |
| `number.laadplanner_voorverwarmen` | Venster vóór vertrek (min, 5–120); uitzetten per doel in het paneel |
| `sensor.laadplanner_volgend_vertrek` | Eerstvolgende doel, met `dagen` en `doel_id` bij een terugkerend doel |
| `sensor.laadplanner_geschatte_laadstand` | Schatting, met laatste meting als attribuut |
| `sensor.laadplanner_benodigde_energie` | kWh tot doel, netzijde |
| `sensor.laadplanner_netladen_vanaf` | Laatste starttijd netladen |
| `sensor.laadplanner_verwachte_zon` | Verwachte zon-kWh vóór netladen (alleen met voorspelling aan) |
| `sensor.laadplanner_laadrendement` | Gebruikt η in %, met `bron` (geleerd/ingesteld) en `metingen` |
| `sensor.laadplanner_laadvermogen_zon`, `…_net` | Huidig laadvermogen per bron (W) |
| `sensor.laadplanner_laadenergie_zon`, `…_net` | Oplopende kWh per bron, voor het Energy-dashboard |
| `sensor.laadplanner_lopende_sessie` | kWh van de lopende sessie, details als attributen |
| `sensor.laadplanner_laatste_sessie` | kWh van de laatste sessie, details als attributen |
| `sensor.laadplanner_laadenergie_maand`, `…_jaar` | kWh deze maand / dit jaar (zon, net, % zon als attribuut) |
| `sensor.laadplanner_laadkosten_maand`, `…_jaar` | Kosten in € |
| `sensor.laadplanner_besparing_maand`, `…_jaar` | Besparing t.o.v. alles van het net |
| `sensor.laadplanner_ere_maand`, `…_jaar` | Geschatte ERE-opbrengst |

Doelen, eenmalige doelen, het anker, het geleerde rendement, de sessies en de
lopende sessie staan in
de opslag van de integratie (`.storage/laadplanner`) en overleven een herstart.

De opties hebben drie onderdelen. Instellingen: accucapaciteit, max.
laadvermogen, laadrendement (startwaarde), marge, pollinterval,
netblok-schedule, max. stroom, hysterese en update-interval.
Zonnevoorspelling: aan/uit, Solcast-sensoren, welke schatting en
huisverbruik. Tarief: een tarief toevoegen met ingangsdatum, of een
bestaande datum overschrijven.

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

Via de Marketplace (HACS): voeg `https://github.com/markkors13/laadplanner`
toe als custom repository met type *Integration*, download "Laadplanner" en
herstart. Of kopieer `custom_components/laadplanner` naar de
`config/custom_components`-map van Home Assistant en herstart. Voeg
daarna de integratie "Laadplanner" toe; de bekende entity-id's staan al
ingevuld. Een bestaande installatie wordt automatisch gemigreerd: de
ERE-sensor van Joulo en de Polestar-sensoren voor actieradius, laadlimiet en
laadstatus worden aangevuld (`sensor.polestar_range`,
`sensor.polestar_charging_target_level`, `sensor.polestar_charging_status`).
Na een update van het paneel kan een harde verversing van de browser of de
app nodig zijn.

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
`schatting.py`, `sessie.py`, `zonprognose.py`, `verloop.py`, `actuator.py`) en hebben Home Assistant niet nodig.

## Licentie

[PolyForm Noncommercial 1.0.0](LICENSE): vrij te gebruiken, aan te passen en te delen voor privé- en ander niet-commercieel gebruik. Commercieel gebruik is niet toegestaan.
