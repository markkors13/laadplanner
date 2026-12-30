/*
 * Laadplanner – zijbalkpaneel voor Home Assistant.
 *
 * Eén bestand zonder build-stap of externe bibliotheken. Live waarden komen
 * uit `hass.states`; plan, verwacht verloop en sessies uit de websocket-API
 * (`laadplanner/data`). Ontworpen voor de telefoon eerst.
 */

// Vanaf dit netaandeel bij laden op zon: melding "aangevuld uit het net".
const NETSTEUN_W = 100;
const E = {
  strategie: "sensor.laadplanner_strategie",
  regeling: "switch.laadplanner_laadregeling_actief",
  numax: "switch.laadplanner_nu_maximaal",
  boost: "switch.laadplanner_boost",
  gast: "switch.laadplanner_gast",
  gastLaden: "select.laadplanner_gast_laden",
  boostDoel: "number.laadplanner_boost_laadstand",
  soc: "sensor.laadplanner_geschatte_laadstand",
  vertrek: "sensor.laadplanner_volgend_vertrek",
  energie: "sensor.laadplanner_benodigde_energie",
  netladen: "sensor.laadplanner_netladen_vanaf",
  zonVerwacht: "sensor.laadplanner_verwachte_zon",
  rendement: "sensor.laadplanner_laadrendement",
  zonW: "sensor.laadplanner_laadvermogen_zon",
  netW: "sensor.laadplanner_laadvermogen_net",
  lopend: "sensor.laadplanner_lopende_sessie",
  laatste: "sensor.laadplanner_laatste_sessie",
  voorverwarmen: "number.laadplanner_voorverwarmen",
};
const PERIODE = (soort, periode) => `sensor.laadplanner_${soort}_${periode}`;
const DAGEN = ["ma", "di", "wo", "do", "vr", "za", "zo"];
// Standaard voor een nieuw terugkerend doel: werkdagen 07:30, 80 %.
// Standaard voor een nieuw piekblok: de ochtendspits op werkdagen.
const NIEUW_PIEKBLOK = { dagen: [0, 1, 2, 3, 4], van: "07:00", tot: "09:00" };
const NIEUW_DOEL = { dagen: [0, 1, 2, 3, 4], tijd: "07:30", laadstand: 80, actief: true, voorverwarmen: true };

const STRATEGIEEN = {
  nu_maximaal: ["Nu maximaal", "var(--lp-net)"],
  gast: ["Gastauto", "var(--lp-net)"],
  boost: ["Boost", "var(--lp-net)"],
  doel: ["Doel", "var(--lp-net)"],
  voorverwarmen: ["Voorverwarmen", "var(--lp-net)"],
  netblok: ["Netblok", "var(--lp-net)"],
  goedkoop: ["Goedkoopste uren", "var(--lp-net)"],
  piek: ["Piekuren", "var(--lp-piek)"],
  zon: ["Zon", "var(--lp-zon)"],
  onbekend: ["Onbekend", "var(--secondary-text-color)"],
};
const bronNaam = (v) => (v.bron === "eenmalig" ? "Eenmalig" : v.dagen || "Terugkerend");
const TABS = [
  ["status", "Status"],
  ["plan", "Plan"],
  ["sessies", "Sessies"],
  ["instellingen", "Instellingen"],
];
const VERVERS_MS = 60_000;

const esc = (tekst) =>
  String(tekst ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const getal = (waarde) => {
  const n = typeof waarde === "number" ? waarde : parseFloat(waarde);
  return Number.isFinite(n) ? n : null;
};

const fmt = (waarde, decimalen = 0) => {
  const n = getal(waarde);
  if (n === null) return "–";
  const tekst = n.toLocaleString("nl-NL", { minimumFractionDigits: decimalen, maximumFractionDigits: decimalen });
  // Afgerond op nul: geen minteken ("-0,0").
  return /^-[0,]+$/.test(tekst) ? tekst.slice(1) : tekst;
};

// Y-as van een grafiek: ronde stappen vanaf 0, een getal bij elke rasterlijn en
// de eenheid erboven. In elk paneel hetzelfde.
const asStap = (bereik, lijnen = 4) => {
  const macht = 10 ** Math.floor(Math.log10(bereik / lijnen));
  return [1, 2, 5, 10].map((f) => f * macht).find((s) => bereik / s <= lijnen + 1e-9);
};
const asSchaal = (max) => {
  const stap = asStap(max);
  const aantal = Math.max(1, Math.ceil(max / stap - 1e-9));
  return { stap, aantal, boven: aantal * stap };
};
const asTekst = (v, stap) => fmt(v, Math.max(0, -Math.floor(Math.log10(stap) + 1e-9)));
const yAs = ({ stap, aantal }, y, W, m, eenheid) => {
  const delen = [];
  for (let i = 0; i <= aantal; i++) {
    const yy = y(i * stap);
    delen.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}" class="${i ? "raster-lijn" : "nul-lijn"}"/>`);
    delen.push(`<text x="${m.l - 5}" y="${yy + 4}" class="as as-l">${asTekst(i * stap, stap)}</text>`);
  }
  delen.push(`<text x="${m.l - 5}" y="${m.t - 10}" class="as as-l">${eenheid}</text>`);
  return delen.join("");
};

// Werk `oud` bij naar `nieuw` zonder bestaande elementen te vervangen: alleen
// teksten, attributen en ontbrekende/overtollige kinderen. Een element dat
// tijdens een scrollgebaar (touchpad) verdwijnt, breekt dat gebaar af.
const morph = (oud, nieuw) => {
  if (oud.nodeType !== nieuw.nodeType || oud.nodeName !== nieuw.nodeName) {
    oud.replaceWith(nieuw);
    return;
  }
  if (oud.nodeType !== Node.ELEMENT_NODE) {
    if (oud.nodeValue !== nieuw.nodeValue) oud.nodeValue = nieuw.nodeValue;
    return;
  }
  for (const { name } of [...oud.attributes]) {
    if (!nieuw.hasAttribute(name)) oud.removeAttribute(name);
  }
  for (const { name, value } of nieuw.attributes) {
    if (oud.getAttribute(name) !== value) oud.setAttribute(name, value);
  }
  // Ingevoerde waarden zijn properties, geen attributen.
  if (oud.nodeName === "INPUT" || oud.nodeName === "SELECT" || oud.nodeName === "TEXTAREA") {
    if (oud.value !== nieuw.value) oud.value = nieuw.value;
    if (oud.checked !== nieuw.checked) oud.checked = nieuw.checked;
  }
  morphKinderen(oud, nieuw);
};

const morphKinderen = (oud, nieuw) => {
  const oudeKinderen = [...oud.childNodes];
  const nieuweKinderen = [...nieuw.childNodes];
  nieuweKinderen.forEach((kind, i) => {
    if (i < oudeKinderen.length) morph(oudeKinderen[i], kind);
    else oud.appendChild(kind);
  });
  for (const kind of oudeKinderen.slice(nieuweKinderen.length)) kind.remove();
};

// Zet `html` in `doel`; doet niets als er niets veranderd is.
const vervang = (doel, html) => {
  if (doel._html === html) return;
  doel._html = html;
  const sjabloon = document.createElement("template");
  sjabloon.innerHTML = html;
  morphKinderen(doel, sjabloon.content);
};

// Achtergrond-updates wachten tot zo lang na de laatste scrollbeweging.
const SCROLL_RUST_MS = 400;

// Wat er al geladen is, voor de volgende keer dat het paneel opent: HA maakt
// het paneel bij elk bezoek opnieuw aan. Zo staat alles er meteen en wordt
// alleen ververst wat verouderd is.
const GEHEUGEN = {};
const BEWAARD = ["_data"];

const euro = (waarde) => (getal(waarde) === null ? "–" : `€ ${fmt(waarde, 2)}`);

// callWS weigert met een Error, met {code, message} of bij verbindingsverlies
// met {type: "result", success: false, error: {code, message}}.
const foutTekst = (err) =>
  err?.message || err?.error?.message || (typeof err === "object" ? JSON.stringify(err) : String(err));
// ERR_CONNECTION_LOST (3) uit home-assistant-js-websocket.
const verbindingWeg = (err) => err === 3 || err?.code === 3 || err?.error?.code === 3;

class LaadplannerPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._tab = (location.hash || "").replace("#", "") || "status";
    if (!TABS.some(([id]) => id === this._tab)) this._tab = "status";
    this._data = null;
    this._boostMelding = null;
    this._fout = null;
    this._sleutel = "";
    this._uitgesteld = false;
    this._sessiesTonen = 20;
    this._grafiekBreedte = 340;
    this._doelSoort = "laadstand";
    // Grafiek per maand: "kwh" (zon/net) of "kosten".
    this._maandMaat = localStorage.getItem("laadplanner-maandmaat") === "kosten" ? "kosten" : "kwh";
    // Voorverwarmen voor een nieuw eenmalig doel.
    this._emVoorverwarmen = true;
    this._bezig = new Set();
    // Pushmeldingen per telefoon (alleen geladen op Instellingen).
    this._meldingen = null;
  }

  // -- levenscyclus ---------------------------------------------------------

  set hass(hass) {
    const eerste = !this._hass;
    this._hass = hass;
    if (this._menu) {
      this._menu.hass = hass;
    }
    if (eerste) {
      this._bouw();
      this._laad();
      return;
    }
    if (this._herladen && hass.connected !== false) {
      this._herladen = false;
      this._laad();
    }
    // Sessie begonnen of afgesloten: maandtotalen en lijst meteen ophalen,
    // anders valt een net afgesloten sessie tot de volgende verversing weg.
    const lopendStart = hass.states[E.lopend]?.attributes?.start || null;
    if (lopendStart !== this._lopendStart) {
      const vorige = this._lopendStart;
      this._lopendStart = lopendStart;
      if (vorige !== undefined) this._laad();
    }
    const sleutel = this._stateSleutel();
    if (sleutel !== this._sleutel) {
      this._sleutel = sleutel;
      this._achtergrondRender();
    }
  }

  get hass() {
    return this._hass;
  }

  set narrow(narrow) {
    this._narrow = narrow;
    if (this._menu) {
      this._menu.narrow = narrow;
      this._menu.style.display = narrow ? "" : "none";
    }
  }

  set panel(panel) {
    this._panel = panel;
  }

  connectedCallback() {
    this._timer = setInterval(() => this._laad(), VERVERS_MS);
    // Alleen bij een andere breedte opnieuw tekenen (grafieken schalen mee).
    this._resize = new ResizeObserver(() => {
      const breedte = this._main?.clientWidth;
      if (breedte && breedte !== this._mainBreedte) {
        this._mainBreedte = breedte;
        this._render();
      }
    });
    if (this._main) this._resize.observe(this._main);
    if (this._hass && this._main) this._laad();
  }

  disconnectedCallback() {
    clearInterval(this._timer);
    clearTimeout(this._scrollWacht);
    this._scrollWacht = null;
    this._resize?.disconnect();
  }

  _bouw() {
    for (const veld of BEWAARD) if (GEHEUGEN[veld] !== undefined) this[veld] = GEHEUGEN[veld];
    const root = this.shadowRoot;
    root.innerHTML = `<style>${CSS}</style>
      <div class="kop">
        <span class="menu"></span>
        <div class="titel">Laadplanner</div>
      </div>
      <nav class="tabs" role="tablist"></nav>
      <div class="scroll"><main></main></div>`;
    this._main = root.querySelector("main");
    this._scroll = root.querySelector(".scroll");
    this._tabs = root.querySelector(".tabs");
    if (customElements.get("ha-menu-button")) {
      this._menu = document.createElement("ha-menu-button");
      this._menu.hass = this._hass;
      this._menu.narrow = this._narrow;
      this._menu.style.display = this._narrow ? "" : "none";
      root.querySelector(".menu").appendChild(this._menu);
    }
    root.addEventListener("click", (ev) => this._klik(ev));
    // Zonder luisteraar op touchstart toont Safari (iOS) geen :active.
    root.addEventListener("touchstart", () => {}, { passive: true });
    root.addEventListener("pointermove", (ev) => this._tip(ev));
    root.addEventListener("pointerdown", (ev) => this._tip(ev));
    root.addEventListener("pointerout", (ev) => {
      // Bij aanraken blijft de tooltip staan na het loslaten (anders zit de
      // vinger erop); een tik buiten de grafiek haalt hem weg.
      if (ev.pointerType === "touch") return;
      const vak = ev.target.closest?.(".tipvak");
      if (vak && ev.relatedTarget?.closest?.(".tipvak") !== vak) this._tip(null);
    });
    root.addEventListener("change", (ev) => this._wijziging(ev));
    root.addEventListener("input", (ev) => this._invoer(ev));
    this._scroll.addEventListener("scroll", () => (this._gescrold = Date.now()), { passive: true });
    root.addEventListener("focusout", () => {
      if (this._uitgesteld) setTimeout(() => this._render(), 0);
    });
    this._resize?.observe(this._main);
    this._sleutel = this._stateSleutel();
    this._render();
  }

  _laad() {
    this._laadt ??= this._laadNu().finally(() => (this._laadt = null));
    return this._laadt;
  }

  async _laadNu() {
    if (!this._hass) return;
    if (this._hass.connected === false) {
      this._herladen = true;
      return;
    }
    try {
      this._data = await this._hass.callWS({ type: "laadplanner/data" });
      this._fout = null;
      this._herladen = false;
    } catch (err) {
      if (verbindingWeg(err)) {
        // Verbinding met HA kwijt (app in achtergrond, herstart): geen melding,
        // opnieuw laden zodra de verbinding terug is.
        this._herladen = true;
        return;
      }
      this._fout = foutTekst(err);
    }
    if (this._tab === "instellingen") await this._laadMeldingen();
    this._achtergrondRender();
  }

  // Niet tekenen midden in een scrollgebaar; daarna één keer bijwerken.
  _achtergrondRender() {
    const rust = SCROLL_RUST_MS - (Date.now() - (this._gescrold || 0));
    if (rust <= 0) {
      this._render();
      return;
    }
    if (!this._scrollWacht) {
      this._scrollWacht = setTimeout(() => {
        this._scrollWacht = null;
        this._achtergrondRender();
      }, rust);
    }
  }

  _stateSleutel() {
    const states = this._hass?.states || {};
    if (!this._ids || this._idsVoor !== this._data) {
      // Alleen eigen entiteiten en de gekoppelde auto/laadpaal volgen.
      const eigen = Object.keys(states).filter((id) => id.includes(".laadplanner_"));
      this._ids = [...eigen, ...Object.values(this._data?.entiteiten || {})];
      this._idsVoor = this._data;
    }
    return this._ids.map((id) => states[id]?.last_updated || "").join("|");
  }

  // -- hulpjes --------------------------------------------------------------

  _st(id) {
    return id ? this._hass?.states?.[id] : undefined;
  }

  _waarde(id) {
    const s = this._st(id);
    if (!s || s.state === "unavailable" || s.state === "unknown") return null;
    return s.state;
  }

  _extern(rol) {
    return this._data?.entiteiten?.[rol];
  }

  get _tz() {
    return this._hass?.config?.time_zone;
  }

  _tijd(iso, opties = { hour: "2-digit", minute: "2-digit" }) {
    if (!iso) return "–";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "–";
    return d.toLocaleString("nl-NL", { timeZone: this._tz, ...opties });
  }

  _dagTijd(iso) {
    return this._tijd(iso, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  }

  _aan(id) {
    return this._waarde(id) === "on";
  }

  async _dienst(domein, dienst, data, sleutel) {
    if (sleutel) {
      this._bezig.add(sleutel);
      this._render();
    }
    try {
      await this._hass.callService(domein, dienst, data);
    } catch (err) {
      this._melding(foutTekst(err));
      // Schakelaars en schuiven terugzetten naar de echte stand.
      this._main._html = null;
      this._main.replaceChildren();
    } finally {
      if (sleutel) this._bezig.delete(sleutel);
      this._render();
    }
  }

  _melding(tekst) {
    this.dispatchEvent(
      new CustomEvent("hass-notification", { detail: { message: tekst }, bubbles: true, composed: true }),
    );
  }

  _navigeer(pad) {
    history.pushState(null, "", pad);
    window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
  }

  // -- events ---------------------------------------------------------------

  _klik(ev) {
    const doel = ev.target.closest("[data-actie]");
    if (!doel) return;
    const actie = doel.dataset.actie;
    const waarde = doel.dataset.waarde;
    switch (actie) {
      case "tab":
        this._tab = waarde;
        history.replaceState(null, "", `#${waarde}`);
        if (waarde === "instellingen") this._laadMeldingen().then(() => this._render());
        this._render();
        this._scroll.scrollTop = 0;
        break;
      case "schakel":
        if (waarde === E.boost && !this._aan(E.boost) && this._boostNietNodig()) break;
        if (
          waarde === E.regeling &&
          this._aan(E.regeling) &&
          !confirm("Laadregeling uitschakelen?\n\nDe Laadplanner stuurt de laadpaal dan niet meer aan: geen plan, geen doelen, geen boost. Hij rekent alleen nog mee.")
        ) break;
        this._dienst("switch", this._aan(waarde) ? "turn_off" : "turn_on", { entity_id: waarde }, waarde);
        break;
      case "meer":
        this._sessiesTonen += 30;
        this._render();
        break;
      case "export":
        this._exporteer();
        break;
      case "maandmaat":
        this._maandMaat = waarde === "kosten" ? "kosten" : "kwh";
        localStorage.setItem("laadplanner-maandmaat", this._maandMaat);
        this._render();
        break;
      case "doelsoort":
        this._doelSoort = waarde;
        this._render();
        break;
      case "em-voorverwarmen":
        this._emVoorverwarmen = !this._emVoorverwarmen;
        this._render();
        break;
      case "eenmalig-toevoegen":
        this._eenmaligToevoegen();
        break;
      case "eenmalig-verwijderen":
        this._eenmaligVerwijderen(waarde);
        break;
      case "eenmalig-voorverwarmen":
        this._eenmaligVoorverwarmen(waarde, doel.dataset.aan !== "ja");
        break;
      case "gast-laden":
        if (this._waarde(E.gastLaden) !== waarde) {
          this._dienst("select", "select_option", { entity_id: E.gastLaden, option: waarde }, E.gastLaden);
        }
        break;
      case "piek-aan":
        this._piekBewaren({ aan: !this._piekuren().aan });
        break;
      case "piek-dag": {
        const blok = this._piekuren().blokken.find((b) => b.id === doel.dataset.piek);
        if (!blok) break;
        const dag = Number(waarde);
        const dagen = blok.dagen.includes(dag) ? blok.dagen.filter((d) => d !== dag) : [...blok.dagen, dag].sort();
        if (!dagen.length) {
          this._melding("Kies minstens één dag.");
          break;
        }
        this._piekBlokWijzigen(blok.id, { dagen });
        break;
      }
      case "piek-verwijderen":
        if (confirm("Dit piekblok verwijderen?")) {
          this._piekBewaren({ blokken: this._piekuren().blokken.filter((b) => b.id !== doel.dataset.piek) });
        }
        break;
      case "piek-toevoegen":
        this._piekBewaren({ blokken: [...this._piekuren().blokken, { ...NIEUW_PIEKBLOK }] });
        break;
      case "doel-voorverwarmen":
        this._doelWijzigen(doel.dataset.doel, { voorverwarmen: waarde !== "aan" });
        break;
      case "doel-dag":
        this._doelDag(doel.dataset.doel, Number(waarde));
        break;
      case "doel-actief":
        this._doelWijzigen(doel.dataset.doel, { actief: waarde !== "aan" });
        break;
      case "doel-verwijderen":
        if (confirm("Dit terugkerende doel verwijderen?")) this._doelVerwijderen(doel.dataset.doel);
        break;
      case "doel-toevoegen":
        this._doelBewaren({ ...NIEUW_DOEL }, "doel-nieuw");
        break;
      case "rendement-reset":
        if (confirm("Het geleerde laadrendement vergeten? De ingestelde startwaarde geldt dan weer.")) {
          this._dienst("laadplanner", "rendement_resetten", {}).then(() => this._laad());
        }
        break;
      case "opties":
        this._navigeer("/config/integrations/integration/laadplanner");
        break;
      case "configuratie":
        this._navigeer("/configuratie");
        break;
      case "vernieuw":
        this._laad();
        break;
      case "melding-aan":
        this._meldingWijzigen(doel.dataset.dienst, (t) => ({ aan: !t.aan }));
        break;
      case "melding-soort":
        this._meldingWijzigen(doel.dataset.dienst, (t) => ({
          soorten: t.soorten.includes(waarde) ? t.soorten.filter((s) => s !== waarde) : [...t.soorten, waarde],
        }));
        break;
    }
  }

  _wijziging(ev) {
    const el = ev.target;
    if (el.dataset.piek && el.dataset.veld && el.value) {
      this._piekBlokWijzigen(el.dataset.piek, { [el.dataset.veld]: el.value.slice(0, 5) });
      return;
    }
    if (el.dataset.doel && el.dataset.veld) {
      if (el.dataset.veld === "tijd" && el.value) this._doelWijzigen(el.dataset.doel, { tijd: el.value.slice(0, 5) });
      if (el.dataset.veld === "laadstand") this._doelWijzigen(el.dataset.doel, { laadstand: Number(el.value) });
      return;
    }
    const id = el.dataset.entiteit;
    if (!id) return;
    if (el.type === "time" && el.value) {
      this._dienst("time", "set_value", { entity_id: id, time: `${el.value}:00` });
    } else if (el.type === "range" || el.type === "number") {
      const n = getal(el.value);
      if (n !== null) this._dienst("number", "set_value", { entity_id: id, value: n });
    }
  }

  _invoer(ev) {
    const el = ev.target;
    if (el.type === "range" && el.dataset.toon) {
      const uit = this.shadowRoot.getElementById(el.dataset.toon);
      if (uit) uit.textContent = `${el.value}%`;
    }
  }

  async _exporteer() {
    try {
      const { csv, bestandsnaam } = await this._hass.callWS({ type: "laadplanner/csv" });
      const blob = new Blob(["﻿" + csv], { type: "text/csv;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = bestandsnaam;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
    } catch (err) {
      this._melding(`Exporteren mislukt: ${foutTekst(err)}`);
    }
  }

  async _eenmaligToevoegen() {
    const root = this.shadowRoot;
    const moment = root.getElementById("em-vertrek")?.value;
    const waarde = getal(root.getElementById("em-waarde")?.value);
    if (!moment || waarde === null) {
      this._melding("Vul een vertrektijd en een laadstand of afstand in.");
      return;
    }
    const data = { vertrek: `${moment.replace("T", " ")}:00` };
    data[this._doelSoort === "km" ? "afstand_km" : "laadstand"] = waarde;
    data.voorverwarmen = this._emVoorverwarmen;
    await this._dienst("laadplanner", "eenmalig_doel_toevoegen", data, "eenmalig");
    this._laad();
  }

  // -- terugkerende doelen ---------------------------------------------------

  _doel(id) {
    return (this._data?.terugkerend || []).find((doel) => doel.id === id);
  }

  _doelDag(id, dag) {
    const doel = this._doel(id);
    if (!doel) return;
    const dagen = doel.dagen.includes(dag) ? doel.dagen.filter((d) => d !== dag) : [...doel.dagen, dag].sort();
    if (!dagen.length) {
      this._melding("Kies minstens één dag.");
      return;
    }
    this._doelWijzigen(id, { dagen });
  }

  _doelWijzigen(id, wijziging) {
    const doel = this._doel(id);
    if (!doel) return;
    // Direct tonen; de server bevestigt bij het volgende laden.
    Object.assign(doel, wijziging);
    this._doelBewaren(doel, id);
  }

  async _doelBewaren(doel, sleutel) {
    this._bezig.add(sleutel);
    this._render();
    try {
      await this._hass.callWS({
        type: "laadplanner/terugkerend_bewaren",
        ...(doel.id ? { doel_id: doel.id } : {}),
        dagen: doel.dagen,
        tijd: doel.tijd,
        laadstand: doel.laadstand,
        actief: doel.actief,
        voorverwarmen: doel.voorverwarmen !== false,
      });
    } catch (err) {
      this._melding(foutTekst(err));
    } finally {
      this._bezig.delete(sleutel);
    }
    this._laad();
  }

  async _doelVerwijderen(id) {
    try {
      await this._hass.callWS({ type: "laadplanner/terugkerend_verwijderen", doel_id: id });
    } catch (err) {
      this._melding(foutTekst(err));
    }
    this._laad();
  }

  // -- piekuren ---------------------------------------------------------------

  _piekuren() {
    return this._data?.piekuren || { aan: true, blokken: [] };
  }

  _piekBlokWijzigen(id, wijziging) {
    const blokken = this._piekuren().blokken.map((b) => (b.id === id ? { ...b, ...wijziging } : b));
    const gewijzigd = blokken.find((b) => b.id === id);
    if (gewijzigd && gewijzigd.van === gewijzigd.tot) {
      this._melding("Begin en einde van een piekblok mogen niet gelijk zijn.");
      this._render();
      return;
    }
    this._piekBewaren({ blokken });
  }

  async _piekBewaren(wijziging) {
    const huidig = this._piekuren();
    const nieuw = { aan: huidig.aan, blokken: huidig.blokken, ...wijziging };
    // Direct tonen; de server bevestigt bij het volgende laden.
    if (this._data) this._data.piekuren = nieuw;
    this._bezig.add("piek");
    this._render();
    try {
      await this._hass.callWS({
        type: "laadplanner/piekuren_bewaren",
        aan: nieuw.aan,
        blokken: nieuw.blokken.map((b) => ({ ...(b.id ? { id: b.id } : {}), dagen: b.dagen, van: b.van, tot: b.tot })),
      });
    } catch (err) {
      this._melding(foutTekst(err));
    } finally {
      this._bezig.delete("piek");
    }
    this._laad();
  }

  _piekKaarten() {
    const { aan, blokken } = this._piekuren();
    const bezig = this._bezig.has("piek") ? "disabled" : "";
    const kaarten = blokken.map((blok) => {
      const id = esc(blok.id || "");
      const dagknoppen = DAGEN.map((naam, dag) => {
        const gekozen = blok.dagen.includes(dag);
        return `<button class="${gekozen ? "actief" : ""}" data-actie="piek-dag" data-piek="${id}" data-waarde="${dag}" aria-pressed="${gekozen}" ${bezig}>${naam}</button>`;
      }).join("");
      const nacht = blok.tot <= blok.van;
      return `<section class="kaart">
        <div class="rij-titel">${esc(blok.label || "")} · ${esc(blok.van)}–${esc(blok.tot)}</div>
        ${nacht ? '<div class="sub">Loopt door tot de volgende dag.</div>' : ""}
        <div class="formulier ${aan ? "" : "gedimd"}">
          <div class="dagen" role="group" aria-label="Dagen">${dagknoppen}</div>
          <div class="tijden">
            <label>Van<input type="time" value="${esc(blok.van)}" data-piek="${id}" data-veld="van" ${bezig}></label>
            <label>Tot<input type="time" value="${esc(blok.tot)}" data-piek="${id}" data-veld="tot" ${bezig}></label>
          </div>
          <button class="knop licht" data-actie="piek-verwijderen" data-piek="${id}" ${bezig}>Blok verwijderen</button>
        </div>
      </section>`;
    }).join("");
    return `
      <h2 class="tussenkop">Piekuren</h2>
      <section class="kaart schakelrij">
        <div>
          <div class="rij-titel">Laden in piekuren vermijden</div>
          <div class="sub">In deze uren laadt de auto niet van het net, tenzij een doel anders niet op tijd gehaald wordt. Laden op zon, voorverwarmen, Boost en Nu maximaal gaan wel door.</div>
        </div>
        <button class="schakelaar ${aan ? "aan" : ""}" role="switch" aria-checked="${aan}" aria-label="Laden in piekuren vermijden" data-actie="piek-aan" ${bezig}><span></span></button>
      </section>
      ${kaarten || '<section class="kaart"><p class="sub">Geen piekblokken.</p></section>'}
      <button class="knop" data-actie="piek-toevoegen" ${bezig}>Piekblok toevoegen</button>`;
  }

  async _eenmaligVoorverwarmen(vertrek, aan) {
    const doel = (this._data?.eenmalig || []).find((d) => d.vertrek === vertrek);
    if (doel) doel.voorverwarmen = aan;
    this._render();
    try {
      await this._hass.callWS({ type: "laadplanner/eenmalig_voorverwarmen", vertrek, voorverwarmen: aan });
    } catch (err) {
      this._melding(foutTekst(err));
    }
    this._laad();
  }

  async _eenmaligVerwijderen(vertrek) {
    try {
      await this._hass.callWS({ type: "laadplanner/eenmalig_verwijderen", vertrek });
    } catch (err) {
      this._melding(foutTekst(err));
    }
    this._laad();
  }

  // -- render ---------------------------------------------------------------

  _bewaar() {
    for (const veld of BEWAARD) GEHEUGEN[veld] = this[veld];
  }

  _render() {
    this._bewaar();
    if (!this._main || !this._hass) return;
    const actief = this.shadowRoot.activeElement;
    if (actief && ["INPUT", "SELECT", "TEXTAREA"].includes(actief.tagName)) {
      this._uitgesteld = true;
      return;
    }
    this._uitgesteld = false;
    vervang(this._tabs, TABS.map(
      ([id, naam]) =>
        `<button role="tab" aria-selected="${id === this._tab}" class="${id === this._tab ? "actief" : ""}" data-actie="tab" data-waarde="${id}">${naam}</button>`,
    ).join(""));
    const inhoud = {
      status: () => this._status(),
      plan: () => this._plan(),
      sessies: () => this._sessies(),
      instellingen: () => this._instellingen(),
    }[this._tab]();
    const fout = this._fout
      ? `<div class="kaart waarschuwing">Gegevens laden mislukt: ${esc(this._fout)} <button class="link" data-actie="vernieuw">Opnieuw</button></div>`
      : "";
    if (!this._st(E.strategie)) {
      vervang(this._main, `<div class="kaart">De Laadplanner-integratie is niet geladen.</div>`);
      return;
    }
    vervang(this._main, fout + inhoud);
    // De grafiek is getekend met de vorige breedte; klopt die niet (eerste keer,
    // andere tab), dan nog één keer met de gemeten breedte.
    const grafiek = this._main.querySelector(".grafiek");
    if (grafiek?.clientWidth && Math.abs(grafiek.clientWidth - this._grafiekBreedte) > 1) {
      this._grafiekBreedte = grafiek.clientWidth;
      this._render();
    }
  }

  // -- Status ---------------------------------------------------------------

  // Bij laden op zon: de laadpaal laadt nooit onder 6 A (~1,3 kW). Valt het
  // overschot weg (wolk, warmtepomp start), dan vult hij aan uit het net tot
  // hij zelf stopt. Dat staat dan onder de reden.
  _netsteun(strategie, zonW, netW) {
    if (!["zon", "piek"].includes(strategie) || netW < NETSTEUN_W) return "";
    const deels = zonW >= NETSTEUN_W;
    return `<div class="netsteun" role="status">
        <i class="stip" style="background:var(--lp-net)"></i>
        <div>
          <div class="netsteun-titel">${deels ? "Tijdelijk aangevuld uit het net" : "Tijdelijk volledig uit het net"}</div>
          <div class="sub">${deels ? `${fmt(netW / 1000, 1)} van de ${fmt((zonW + netW) / 1000, 1)} kW` : `${fmt(netW / 1000, 1)} kW`} komt nu van het net, omdat er te weinig zon over is. De laadpaal stopt vanzelf als dat zo blijft.</div>
        </div>
      </div>`;
  }

  _status() {
    const soc = getal(this._waarde(E.soc));
    const socAttr = this._st(E.soc)?.attributes || {};
    const strat = this._st(E.strategie);
    const [stratNaam, stratKleur] = STRATEGIEEN[strat?.state] || ["–", "var(--secondary-text-color)"];
    const bereik = getal(this._waarde(this._extern("auto_bereik")));
    const limiet = getal(this._waarde(this._extern("auto_laadlimiet")));
    const vertrek = this._st(E.vertrek);
    const doel = getal(vertrek?.attributes?.laadstand);
    const kabel = strat?.attributes?.auto_aangesloten;
    const paal = strat?.attributes?.laadpaal_status;
    const laadstatus = this._waarde(this._extern("auto_laadstatus"));
    const zonW = getal(this._waarde(E.zonW)) || 0;
    const netW = getal(this._waarde(E.netW)) || 0;
    const lopend = this._st(E.lopend);
    const sessie = lopend?.attributes || {};
    const regeling = this._aan(E.regeling);
    const numax = this._aan(E.numax);
    const boost = this._aan(E.boost);
    const boostDoel = getal(this._waarde(E.boostDoel)) ?? 80;
    const gast = strat?.attributes?.gast === true;

    // Gelijk aan de laatste meting (los, of niets bijgeladen): dan is het geen schatting.
    const isMeting =
      soc !== null && socAttr.gemeten_op && getal(socAttr.gemeten) !== null && Math.abs(soc - getal(socAttr.gemeten)) < 0.05;
    const gemeten = socAttr.gemeten_op
      ? `Gemeten ${fmt(socAttr.gemeten)}% · ${this._dagTijd(socAttr.gemeten_op)}${socAttr.verouderd ? ' · <span class="chip waarschuwing">verouderd</span>' : ""}`
      : "Nog geen meting";
    const afwijking = regeling && this._data?.afwijking
      ? `<section class="kaart waarschuwing">
          <div class="rij-titel">Laadpaal volgt het plan niet</div>
          <p class="sub">${esc(this._data.afwijking)}. Terugzetten lukte herhaaldelijk niet; de Laadplanner probeert het elk kwartier opnieuw.</p>
        </section>`
      : "";

    return `${afwijking}
      <section class="kaart held">
        ${this._meter(soc, limiet, isMeting, doel)}
        <div class="held-info">
          <div class="label">Actieradius</div>
          <div class="groot">${bereik === null ? "–" : fmt(bereik)} <small>km</small></div>
          <div class="label">Laadlimiet auto</div>
          <div class="middel">${limiet === null ? "–" : `${fmt(limiet)}%`}</div>
          <div class="sub">${gemeten}</div>
          ${doel === null ? "" : `<div class="sub"><i class="stip" style="background:var(--lp-doel)"></i> Doel ${fmt(doel)}% · ${this._dagTijd(vertrek.state)}</div>`}
        </div>
      </section>

      <section class="kaart">
        <div class="rij">
          <span class="pil" style="--kleur:${stratKleur}">${esc(stratNaam)}</span>
          ${regeling ? "" : '<span class="chip">alleen meekijken</span>'}
        </div>
        <p class="reden">${esc(strat?.attributes?.reden || "")}</p>
        ${this._netsteun(strat?.state, zonW, netW)}
      </section>

      <div class="knop-duo">
        <button class="knop-groot ${numax ? "aan" : ""}" data-actie="schakel" data-waarde="${E.numax}" aria-pressed="${numax}" ${this._bezig.has(E.numax) ? "disabled" : ""}>
          <span class="knop-titel">${numax ? "Maximaal laden staat aan" : "Maximaal laden"}</span>
          <span class="knop-sub">${numax ? "Tik om te stoppen" : "Vol vermogen: Net + evt. zonne-energie"}</span>
        </button>
        <button class="knop-groot ${boost ? "aan" : this._boostMelding ? "niet-nodig" : ""}" data-actie="schakel" data-waarde="${E.boost}" aria-pressed="${boost}" ${this._bezig.has(E.boost) ? "disabled" : ""}>
          <span class="knop-titel">${boost ? `Boost tot ${fmt(boostDoel)}% staat aan` : this._boostMelding ? "Boost niet nodig" : `Boost tot ${fmt(boostDoel)}%`}</span>
          <span class="knop-sub" role="status">${boost ? "Tik om te stoppen" : this._boostMelding ? esc(this._boostMelding) : `Vol vermogen tot ${fmt(boostDoel)}%, daarna zon`}</span>
        </button>
      </div>

      <section class="raster">
        ${this._tegel("Kabel", kabel ? (gast ? "Gastauto" : "Aangesloten") : "Los", paal ? this._paalStatus(paal) : "")}
        ${this._tegel("Laadstatus auto", laadstatus ? esc(laadstatus) : "–", "")}
        ${this._tegel("Laden op zon", `${fmt(zonW / 1000, 1)} kW`, "", "var(--lp-zon)")}
        ${this._tegel("Laden van het net", `${fmt(netW / 1000, 1)} kW`, "", "var(--lp-net)")}
      </section>
      ${this._splitsBalk(zonW, netW)}

      <section class="kaart">
        <h2>Deze sessie</h2>
        ${
          lopend && lopend.state !== "unknown" && lopend.state !== "unavailable"
            ? `<div class="raster binnen">
                ${this._mini("Geladen", `${fmt(lopend.state, 1)} kWh`)}
                ${this._mini("Zon", sessie.pct_zon === null || sessie.pct_zon === undefined ? "–" : `${fmt(sessie.pct_zon)}%`)}
                ${this._mini("Kosten", euro(sessie.kosten_eur))}
                ${this._mini("Sinds", this._tijd(sessie.start))}
              </div>`
            : '<p class="sub">Geen auto aangesloten.</p>'
        }
      </section>

      <section class="kaart schakelrij">
        <div>
          <div class="rij-titel">Laadregeling</div>
          <div class="sub">${regeling ? "De Laadplanner stuurt de laadpaal aan." : "Uit: de Laadplanner rekent alleen mee en stuurt niets aan. Inschakelen onderaan Instellingen."}</div>
        </div>
        <span class="chip ${regeling ? "goed" : ""}">${regeling ? "ingeschakeld" : "uitgeschakeld"}</span>
      </section>`;
  }

  // Boost aanzetten heeft geen zin als de laadstand het doel of de laadlimiet
  // van de auto al haalt (de Laadplanner zet hem dan direct weer uit). Toon
  // dat een paar seconden in de knop zelf.
  _boostNietNodig() {
    const soc = getal(this._waarde(E.soc));
    const doel = getal(this._waarde(E.boostDoel));
    const limiet = getal(this._waarde(this._extern("auto_laadlimiet")));
    if (soc === null || doel === null) return false;
    const plafond = limiet === null ? doel : Math.min(doel, limiet);
    if (soc < plafond - 0.5) return false;
    const reden =
      limiet !== null && limiet < doel
        ? `Al ${fmt(soc)}%; laadlimiet auto is ${fmt(limiet)}%`
        : `Al ${fmt(soc)}%; boostdoel is ${fmt(doel)}%`;
    clearTimeout(this._boostTimer);
    this._boostMelding = reden;
    this._render();
    this._boostTimer = setTimeout(() => {
      this._boostMelding = null;
      this._render();
    }, 4000);
    return true;
  }

  _paalStatus(status) {
    return (
      {
        no_ev_connected: "Laadpaal: geen auto",
        charging: "Laadpaal: laden",
        suspended: "Laadpaal: gepauzeerd",
        error: "Laadpaal: fout",
      }[status] || `Laadpaal: ${esc(status)}`
    );
  }

  _meter(soc, limiet, isMeting, doel = null) {
    const r = 52;
    const omtrek = 2 * Math.PI * r;
    const fractie = (pct) => Math.max(0, Math.min(100, pct)) / 100;
    const deel = soc === null ? 0 : fractie(soc);
    // Streepje dwars op de ring bij een percentage (doel).
    const streep = (pct, klasse) => {
      const hoek = fractie(pct) * 2 * Math.PI - Math.PI / 2;
      return `<line x1="${60 + (r - 9) * Math.cos(hoek)}" y1="${60 + (r - 9) * Math.sin(hoek)}" x2="${60 + (r + 9) * Math.cos(hoek)}" y2="${60 + (r + 9) * Math.sin(hoek)}" class="${klasse}"/>`;
    };
    // De ring loopt tot de laadlimiet van de auto; verder laadt de auto niet.
    const limietDeel = limiet === null ? 1 : fractie(limiet);
    // Oranje boog: wat nog geladen moet worden tot het doel (hooguit tot de limiet).
    const doelDeel = doel === null ? 0 : Math.min(fractie(doel), limietDeel);
    const boog =
      doelDeel > deel
        ? `<circle cx="60" cy="60" r="${r}" class="meter-doel" stroke-dasharray="0 ${deel * omtrek} ${(doelDeel - deel) * omtrek} ${omtrek}" transform="rotate(-90 60 60)"/>`
        : "";
    const label = `${isMeting ? "Gemeten" : "Geschatte"} laadstand ${soc === null ? "onbekend" : fmt(soc) + " procent"}${doel === null ? "" : `, doel ${fmt(doel)} procent`}${limiet === null ? "" : `, laadlimiet ${fmt(limiet)} procent`}`;
    return `
      <svg class="meter" viewBox="0 0 120 120" role="img" aria-label="${label}">
        <circle cx="60" cy="60" r="${r}" class="meter-bak" stroke-dasharray="${limietDeel * omtrek} ${omtrek}" transform="rotate(-90 60 60)"/>
        ${boog}
        ${deel > 0 ? `<circle cx="60" cy="60" r="${r}" class="meter-vulling" stroke-dasharray="${deel * omtrek} ${omtrek}" transform="rotate(-90 60 60)"/>` : ""}
        ${doel === null ? "" : streep(doel, "meter-doelstreep")}
        <text x="60" y="62" class="meter-getal">${soc === null ? "–" : fmt(soc)}<tspan class="meter-pct">%</tspan></text>
        <text x="60" y="82" class="meter-label">${isMeting ? "gemeten" : "geschat"}</text>
      </svg>`;
  }

  _tegel(label, waarde, sub, kleur) {
    return `<div class="tegel">
      <div class="label">${kleur ? `<i class="stip" style="background:${kleur}"></i>` : ""}${label}</div>
      <div class="middel">${waarde}</div>
      ${sub ? `<div class="sub">${sub}</div>` : ""}
    </div>`;
  }

  _mini(label, waarde) {
    return `<div><div class="label">${label}</div><div class="middel">${waarde}</div></div>`;
  }

  _splitsBalk(zon, net) {
    const totaal = zon + net;
    if (totaal <= 0) return "";
    const pz = (zon / totaal) * 100;
    return `<div class="splits" aria-label="Verdeling zon en net">
      <span style="width:${pz}%;background:var(--lp-zon)"></span><span style="width:${100 - pz}%;background:var(--lp-net)"></span>
    </div>`;
  }

  _schakelaar(id, aan, label = "") {
    return `<button class="schakelaar ${aan ? "aan" : ""}" role="switch" aria-checked="${aan}" aria-label="${esc(label)}" data-actie="schakel" data-waarde="${id}" ${this._bezig.has(id) ? "disabled" : ""}><span></span></button>`;
  }

  // -- Plan -----------------------------------------------------------------

  _plan() {
    const d = this._data;
    if (!d) return '<div class="kaart">Laden…</div>';
    const v = d.vertrek;
    const p = d.doelplan;
    const zonVerwacht = getal(this._waarde(E.zonVerwacht));

    const vertrek = v
      ? `<section class="kaart held-plan">
          <div>
            <div class="label">Volgend vertrek · ${esc(bronNaam(v))}</div>
            <div class="groot">${this._dagTijd(v.tijd)}</div>
          </div>
          <div class="doel">
            <div class="label">Doel</div>
            <div class="groot">${fmt(v.laadstand)}<small>%</small></div>
            ${v.afstand_km ? `<div class="sub">${fmt(v.afstand_km)} km</div>` : ""}
          </div>
        </section>`
      : `<section class="kaart"><h2>Geen vertrek gepland</h2><p class="sub">Activeer een doel of voeg een eenmalig doel toe via Instellingen. Tot die tijd laadt de auto uitsluitend op zon.</p></section>`;

    const cijfers = p
      ? `<section class="raster">
          ${this._tegel("Nog nodig", `${fmt(p.benodigde_energie_kwh, 1)} kWh`, "aan de netzijde")}
          ${(() => {
            const vanaf = p.netladen_vanaf ?? p.laatste_start;
            const dag = vanaf ? this._tijd(vanaf, { weekday: "short", day: "numeric", month: "short" }) : "";
            if (vanaf && p.wacht_op_prijzen) {
              return this._tegel("Netladen vanaf", `uiterlijk ${this._tijd(vanaf)}`, `${dag} · wacht op de prijzen`);
            }
            const sub = vanaf ? `${dag}${p.goedkoop ? " · goedkoopste uren" : ""}` : "";
            return this._tegel("Netladen vanaf", vanaf ? this._tijd(vanaf) : "niet nodig", sub);
          })()}
          ${this._tegel("Verwacht bij vertrek", `${fmt(p.verwachte_laadstand)}%`, p.haalbaar ? '<span class="chip goed">haalbaar</span>' : '<span class="chip waarschuwing">niet haalbaar</span>')}
          ${this._tegel("Zon vóór netladen", d.zon_actief ? `${fmt(zonVerwacht ?? p.zon_energie_kwh, 1)} kWh` : "uit", d.zon_actief ? "volgens Solcast" : "zonnevoorspelling staat uit", "var(--lp-zon)")}
        </section>`
      : "";

    const begrensd =
      v && p && p.effectief_doel !== null && p.effectief_doel !== undefined && p.effectief_doel < v.laadstand
        ? `<div class="kaart waarschuwing">De laadlimiet in de auto staat op ${fmt(p.effectief_doel)}%: verder dan dat laadt de auto niet. Verhoog de limiet in de auto om ${fmt(v.laadstand)}% te halen.</div>`
        : "";
    return `
      ${vertrek}
      ${begrensd}
      ${cijfers}
      <section class="kaart">
        <h2>Verwacht verloop</h2>
        <div id="grafiek-plan" class="grafiek">${this._planGrafiek(this._grafiekBreedte)}</div>
        <div class="legenda">
          <span><i style="background:var(--lp-zon)"></i>zon voor de auto</span>
          <span><i style="background:var(--lp-zon);opacity:.3"></i>zon totaal</span>
          <span><i style="background:var(--lp-net)"></i>netladen</span>
          ${d.piek?.length ? '<span><i style="background:var(--lp-piek);opacity:.5"></i>piekuren</span>' : ""}
          <span><i class="lijn"></i>laadstand</span>
          ${d.prijzen?.length ? '<span><i class="lijn prijs"></i>stroomprijs</span>' : ""}
        </div>
        ${p?.wacht_op_prijzen ? '<p class="sub">De stroomprijzen tot het vertrek zijn nog niet bekend. Het netladen vlak voor vertrek is het vangnet; zodra de prijzen er zijn (meestal in de loop van de middag) plant de Laadplanner het laden in de goedkoopste uren.</p>' : ""}
        ${d.zon_actief ? "" : '<p class="sub">De zonnevoorspelling staat uit: de planner rekent zonder zon. Inschakelen via de opties.</p>'}
      </section>`;
  }

  _planGrafiek(breedte) {
    const d = this._data;
    if (!d || !d.verloop?.length) return '<p class="sub">Nog geen laadstand bekend.</p>';
    const W = Math.max(280, Math.round(breedte));
    const H = W < 500 ? 200 : 240;
    const m = { l: 36, r: 36, t: 20, b: 26 };
    const t0 = Date.parse(d.nu);
    const t1 = Date.parse(d.grafiek_tot);
    const x = (iso) => m.l + ((Date.parse(iso) - t0) / (t1 - t0)) * (W - m.l - m.r);
    const xt = (t) => m.l + ((t - t0) / (t1 - t0)) * (W - m.l - m.r);
    const binnen = (t) => Math.max(m.l, Math.min(W - m.r, t));
    const maxKw = Math.max(2, ...d.zon.map((z) => z.pv), ...d.verloop.map((p) => p.zon + p.net));
    // Vier stappen, zodat beide assen dezelfde rasterlijnen delen.
    const kwStap = [0.5, 1, 1.5, 2, 2.5, 3, 4, 5].find((s) => maxKw / s <= 4) || Math.ceil(maxKw / 4);
    const kwSchaal = 4 * kwStap;
    const ySoc = (v) => m.t + (1 - v / 100) * (H - m.t - m.b);
    const yKw = (k) => m.t + (1 - k / kwSchaal) * (H - m.t - m.b);
    const delen = [];

    // Links de laadstand, rechts het vermogen.
    for (let i = 0; i <= 4; i++) {
      const yy = ySoc(25 * i);
      delen.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${yy}" y2="${yy}" class="${i ? "raster-lijn" : "nul-lijn"}"/>`);
      delen.push(`<text x="${m.l - 5}" y="${yy + 4}" class="as as-l">${25 * i}</text>`);
      delen.push(`<text x="${W - m.r + 5}" y="${yy + 4}" class="as">${fmt(kwStap * i, kwStap % 1 ? 1 : 0)}</text>`);
    }
    delen.push(`<text x="${m.l - 5}" y="${m.t - 10}" class="as as-l">%</text>`);
    delen.push(`<text x="${W - m.r + 5}" y="${m.t - 10}" class="as">kW</text>`);

    // Piekuren: grijze banden, daarin laadt de auto liever niet van het net.
    for (const blok of d.piek || []) {
      const a = binnen(x(blok.van));
      const b = binnen(x(blok.tot));
      if (b > a) delen.push(`<rect x="${a}" y="${m.t}" width="${b - a}" height="${H - m.t - m.b}" class="band-piek"/>`);
    }

    // Netladen: banden waar het verloop net-vermogen heeft.
    const punten = d.verloop;
    for (let i = 0; i < punten.length - 1; i++) {
      if (punten[i].net > 0) {
        const a = x(punten[i].t);
        const b = x(punten[i + 1].t);
        delen.push(`<rect x="${a}" y="${m.t}" width="${Math.max(1, b - a)}" height="${H - m.t - m.b}" class="band-net"/>`);
      }
    }

    // Zon: totaal en wat de auto ervan kan gebruiken (trappen per half uur).
    const trap = (veld) => {
      if (!d.zon.length) return "";
      let pad = "";
      for (const z of d.zon) {
        const a = binnen(x(z.t));
        const b = binnen(xt(Date.parse(z.t) + 30 * 60_000));
        if (b <= a) continue;
        pad += `M${a},${yKw(0)}V${yKw(z[veld])}H${b}V${yKw(0)}Z`;
      }
      return pad;
    };
    delen.push(`<path d="${trap("pv")}" class="zon-totaal"/>`);
    delen.push(`<path d="${trap("auto")}" class="zon-auto"/>`);

    // Laadlimiet en doel.
    if (d.laadlimiet && d.laadlimiet < 100) {
      delen.push(`<line x1="${m.l}" x2="${W - m.r}" y1="${ySoc(d.laadlimiet)}" y2="${ySoc(d.laadlimiet)}" class="limiet"/>`);
    }
    if (d.vertrek) {
      const xv = x(d.vertrek.tijd);
      if (xv <= W - m.r + 0.5) {
        delen.push(`<line x1="${xv}" x2="${xv}" y1="${m.t}" y2="${H - m.b}" class="vertrek"/>`);
        delen.push(`<circle cx="${xv}" cy="${ySoc(d.vertrek.laadstand)}" r="4" class="doel-punt"/>`);
      }
    }

    // Stroomprijs: trappenlijn tussen de laagste en hoogste prijs in beeld.
    const prijzen = d.prijzen || [];
    const prijsOp = (t) => {
      for (let i = 0; i < prijzen.length; i++) {
        const van = Date.parse(prijzen[i].van);
        const tot = i + 1 < prijzen.length ? Date.parse(prijzen[i + 1].van) : van + 3_600_000;
        if (van <= t && t < tot) return prijzen[i].prijs;
      }
      return null;
    };
    if (prijzen.length) {
      const laag = Math.min(...prijzen.map((q) => q.prijs));
      const hoog = Math.max(...prijzen.map((q) => q.prijs));
      const yP = (v) => m.t + 8 + (1 - (hoog > laag ? (v - laag) / (hoog - laag) : 0.5)) * (H - m.t - m.b - 16);
      let pad = "";
      prijzen.forEach((q, i) => {
        const a = binnen(x(q.van));
        const volgende = i + 1 < prijzen.length ? Date.parse(prijzen[i + 1].van) : Date.parse(q.van) + 3_600_000;
        const b = binnen(xt(volgende));
        if (b <= a) return;
        pad += `${pad ? "L" : "M"}${a.toFixed(1)},${yP(q.prijs).toFixed(1)}H${b.toFixed(1)}`;
      });
      if (pad) delen.push(`<path d="${pad}" class="prijs-lijn"/>`);
    }

    // Laadstand.
    const lijn = punten.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)},${ySoc(p.soc).toFixed(1)}`).join("");
    delen.push(`<path d="${lijn}" class="soc-lijn"/>`);

    // Tijdas.
    const uren = (t1 - t0) / 3_600_000;
    const stap =
      uren <= 12 ? 2
      : uren <= 30 ? (W < 500 ? 6 : 3)
      : uren <= 54 ? (W < 500 ? 12 : 6)
      : uren <= 120 ? (W < 500 ? 24 : 12)
      : 24;
    const eerste = new Date(t0);
    eerste.setMinutes(0, 0, 0);
    for (let t = eerste.getTime() + 3_600_000; t < t1; t += 3_600_000) {
      const uur = Number(new Date(t).toLocaleString("en-GB", { timeZone: this._tz, hour: "2-digit", hour12: false }));
      if (uur % stap !== 0) continue;
      const xx = xt(t);
      const tekst = uur === 0 ? new Date(t).toLocaleString("nl-NL", { timeZone: this._tz, weekday: "short" }) : `${String(uur).padStart(2, "0")}:00`;
      delen.push(`<line x1="${xx}" x2="${xx}" y1="${H - m.b}" y2="${H - m.b + 4}" class="raster-lijn"/>`);
      delen.push(`<text x="${xx}" y="${H - 8}" class="as as-m">${tekst}</text>`);
    }
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Verwacht verloop van laadstand, zon en netladen">${delen.join("")}</svg>`;
    // Tooltip: verwachte laadstand, zon en netladen op het tijdstip onder de muis.
    return this._tipVak("plan", W, svg, (xx) => {
      if (xx < m.l || xx > W - m.r) return null;
      const t = t0 + ((xx - m.l) / (W - m.l - m.r)) * (t1 - t0);
      // Laadstand lineair tussen de punten van het verloop.
      let i = punten.findIndex((p) => Date.parse(p.t) > t);
      if (i === -1) i = punten.length;
      const a = punten[Math.max(0, i - 1)];
      const b = punten[Math.min(punten.length - 1, i)];
      const ta = Date.parse(a.t);
      const tb = Date.parse(b.t);
      const soc = tb > ta ? a.soc + ((b.soc - a.soc) * (t - ta)) / (tb - ta) : a.soc;
      const z = d.zon.find((q) => Date.parse(q.t) <= t && t < Date.parse(q.t) + 30 * 60_000);
      const regels = [`<div class="waarde"><i style="background:var(--primary-text-color)"></i>laadstand<b>${fmt(soc)}%</b></div>`];
      if ((d.piek || []).some((blok) => Date.parse(blok.van) <= t && t < Date.parse(blok.tot))) {
        regels.push(`<div class="waarde"><i style="background:var(--lp-piek)"></i>piekuren<b>geen netladen</b></div>`);
      }
      const prijs = prijsOp(t);
      if (prijs !== null) regels.push(`<div class="waarde"><i style="background:var(--lp-prijs)"></i>stroomprijs<b>€ ${fmt(prijs, 3)}</b></div>`);
      if (a.net > 0 && t < tb) regels.push(`<div class="waarde"><i style="background:var(--lp-net)"></i>netladen<b>${fmt(a.net, 1)} kW</b></div>`);
      if (z && z.pv > 0) {
        regels.push(`<div class="waarde"><i style="background:var(--lp-zon)"></i>zon voor de auto<b>${fmt(z.auto, 1)} kW</b></div>`);
        regels.push(`<div class="waarde"><i style="background:var(--lp-zon);opacity:.35"></i>zon totaal<b>${fmt(z.pv, 1)} kW</b></div>`);
      }
      return {
        html: `<div class="kopregel">${esc(this._tijd(t, { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }))}</div>${regels.join("")}`,
        lijn: { x: xx, boven: m.t, onder: H - m.b },
        punten: [{ y: ySoc(soc), kleur: "var(--primary-text-color)" }],
        boven: m.t,
      };
    });
  }

  // Grafiek met tooltip: `vind(x)` geeft voor een x in svg-eenheden
  // { html, boven, lijn?, punten?, vlak? } terug, of null voor geen tooltip.
  _tipVak(sleutel, W, svg, vind) {
    (this._tips ??= new Map()).set(sleutel, vind);
    return `<div class="tipvak" data-tip="${sleutel}" data-w="${W}">${svg}</div>`;
  }

  _tip(ev) {
    const vak = ev?.target?.closest?.(".tipvak");
    for (const oud of this.shadowRoot.querySelectorAll(".tip, .tip-lijn, .tip-punt, .tip-vlak")) {
      if (!vak || oud.parentNode !== vak) oud.remove();
    }
    if (!vak) return;
    const vind = this._tips?.get(vak.dataset.tip);
    const svg = vak.querySelector("svg");
    if (!vind || !svg) return;
    const rect = svg.getBoundingClientRect();
    const schaal = rect.width / Number(vak.dataset.w);
    const uit = vind((ev.clientX - rect.left) / schaal);
    vak.querySelectorAll(".tip-lijn, .tip-punt, .tip-vlak").forEach((e) => e.remove());
    if (!uit) {
      vak.querySelector(".tip")?.remove();
      return;
    }
    const maak = (klasse, css) => {
      const el = document.createElement("div");
      el.className = klasse;
      el.style.cssText = css;
      return el;
    };
    if (uit.vlak) {
      vak.prepend(maak("tip-vlak", `left:${uit.vlak.x1 * schaal}px;width:${(uit.vlak.x2 - uit.vlak.x1) * schaal}px;top:${uit.vlak.boven * schaal}px;height:${(uit.vlak.onder - uit.vlak.boven) * schaal}px`));
    }
    if (uit.lijn) {
      vak.appendChild(maak("tip-lijn", `left:${uit.lijn.x * schaal}px;top:${uit.lijn.boven * schaal}px;height:${(uit.lijn.onder - uit.lijn.boven) * schaal}px`));
      for (const p of uit.punten || []) {
        vak.appendChild(maak("tip-punt", `left:${uit.lijn.x * schaal}px;top:${p.y * schaal}px;background:${p.kleur}`));
      }
    }
    let tip = vak.querySelector(".tip");
    if (!tip) {
      tip = maak("tip", "");
      vak.appendChild(tip);
    }
    tip.innerHTML = uit.html;
    // Naast de muis, binnen de breedte van de grafiek.
    const px = ev.clientX - vak.getBoundingClientRect().left;
    const breed = tip.offsetWidth;
    tip.style.left = `${px + 14 + breed > vak.clientWidth ? Math.max(0, px - 14 - breed) : px + 14}px`;
    tip.style.top = `${(uit.boven ?? 0) * schaal}px`;
  }

  // Schakelaar "Voorverwarmen", gelijk voor terugkerende en eenmalige doelen.
  _voorverwarmRij(aan, attributen, label) {
    return `<div class="schakelrij">
            <div><div>Voorverwarmen</div><div class="sub">Laadpaal levert stroom vlak vóór vertrek, zodat het klimaat niet uit de accu komt.</div></div>
            <button class="schakelaar ${aan ? "aan" : ""}" role="switch" aria-checked="${aan}" aria-label="${label}" ${attributen}><span></span></button>
          </div>`;
  }

  _eenmaligKaart() {
    const d = this._data;
    const lijst = (d?.eenmalig || [])
      .map(
        (doel) => `<li>
          <div>
            <div class="rij-titel">${this._dagTijd(doel.vertrek)}</div>
            <div class="sub">${doel.afstand_km ? `${fmt(doel.afstand_km)} km → ` : ""}${fmt(doel.laadstand)}%</div>
          </div>
          <button class="chipknop ${doel.voorverwarmen !== false ? "aan" : ""}" data-actie="eenmalig-voorverwarmen" data-waarde="${esc(doel.vertrek)}" data-aan="${doel.voorverwarmen !== false ? "ja" : "nee"}" aria-pressed="${doel.voorverwarmen !== false}" title="Voorverwarmen vóór vertrek">voorverwarmen</button>
          <button class="icoon" data-actie="eenmalig-verwijderen" data-waarde="${esc(doel.vertrek)}" aria-label="Verwijderen">✕</button>
        </li>`,
      )
      .join("");
    const morgen = new Date(Date.now() + 24 * 3_600_000);
    morgen.setHours(8, 0, 0, 0);
    const standaard = new Date(morgen.getTime() - morgen.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
    const km = this._doelSoort === "km";
    return `
      <section class="kaart">
        <h2>Eenmalige doelen</h2>
        ${lijst ? `<ul class="lijst">${lijst}</ul>` : '<p class="sub">Geen eenmalige doelen.</p>'}
        <div class="formulier">
          <label>Vertrek<input id="em-vertrek" type="datetime-local" value="${standaard}"></label>
          <div class="segment" role="radiogroup">
            <button class="${km ? "" : "actief"}" data-actie="doelsoort" data-waarde="laadstand" role="radio" aria-checked="${!km}">Laadstand</button>
            <button class="${km ? "actief" : ""}" data-actie="doelsoort" data-waarde="km" role="radio" aria-checked="${km}">Afstand</button>
          </div>
          <label>${km ? "Afstand (km)" : "Laadstand (%)"}<input id="em-waarde" type="number" inputmode="numeric" min="1" max="${km ? 1000 : 100}" value="${km ? 300 : 80}"></label>
          ${this._voorverwarmRij(this._emVoorverwarmen, 'data-actie="em-voorverwarmen"', "Voorverwarmen voor dit eenmalige doel")}
          <button class="knop" data-actie="eenmalig-toevoegen" ${this._bezig.has("eenmalig") ? "disabled" : ""}>Doel toevoegen</button>
        </div>
      </section>`;
  }

  // -- Sessies --------------------------------------------------------------

  _sessies() {
    const d = this._data;
    const periode = (p) => ({
      kwh: getal(this._waarde(PERIODE("laadenergie", p))),
      zon: this._st(PERIODE("laadenergie", p))?.attributes?.pct_zon,
      kosten: this._waarde(PERIODE("laadkosten", p)),
      besparing: this._waarde(PERIODE("besparing", p)),
      ere: this._waarde(PERIODE("ere", p)),
      aantal: this._st(PERIODE("laadenergie", p))?.attributes?.aantal_sessies,
    });
    const totaal = (titel, t) => `
      <section class="kaart">
        <h2>${titel}</h2>
        <div class="raster binnen">
          ${this._mini("Geladen", `${fmt(t.kwh, 1)} kWh`)}
          ${this._mini("Zon", t.zon === null || t.zon === undefined ? "–" : `${fmt(t.zon)}%`)}
          ${this._mini("Kosten", euro(t.kosten))}
          ${this._mini("Bespaard", euro(t.besparing))}
          ${this._mini("ERE", euro(t.ere))}
          ${this._mini("Sessies", fmt(t.aantal))}
        </div>
      </section>`;

    const kosten = this._maandMaat === "kosten";
    const sessies = d?.sessies || [];
    // De lopende sessie live uit de sensor, bovenaan de lijst.
    const lopend = this._st(E.lopend);
    const huidig =
      lopend && lopend.state !== "unknown" && lopend.state !== "unavailable" && lopend.attributes?.start
        ? this._sessieKaart(lopend.attributes, true)
        : "";
    const lijst =
      huidig +
      sessies
        .slice(0, this._sessiesTonen)
        .map((s) => this._sessieKaart(s))
        .join("");
    return `
      ${totaal("Deze maand", periode("maand"))}
      ${totaal("Dit jaar", periode("jaar"))}
      <section class="kaart">
        <div class="rij">
          <h2>Per maand</h2>
          <div class="segment klein" role="radiogroup" aria-label="Toon per maand">
            <button class="${kosten ? "" : "actief"}" data-actie="maandmaat" data-waarde="kwh" role="radio" aria-checked="${!kosten}">kWh</button>
            <button class="${kosten ? "actief" : ""}" data-actie="maandmaat" data-waarde="kosten" role="radio" aria-checked="${kosten}">Netto kosten</button>
          </div>
        </div>
        <div id="grafiek-maanden" class="grafiek">${this._maandGrafiek(this._grafiekBreedte)}</div>
        <div class="legenda">
          ${kosten
            ? '<span><i style="background:var(--lp-kosten)"></i>netto kosten (zon + net − verwachte ERE)</span>'
            : '<span><i style="background:var(--lp-zon)"></i>zon</span><span><i style="background:var(--lp-net)"></i>net</span>'}
        </div>
      </section>
      <section class="kaart">
        <div class="rij">
          <h2>Sessies</h2>
          <button class="knop klein" data-actie="export" ${sessies.length ? "" : "disabled"}>Exporteren (CSV)</button>
        </div>
        ${lijst ? `<ul class="sessies">${lijst}</ul>` : '<p class="sub">Nog geen sessies.</p>'}
        ${sessies.length > this._sessiesTonen ? `<button class="knop licht" data-actie="meer">Meer tonen (${sessies.length - this._sessiesTonen})</button>` : ""}
        ${d && d.aantal_sessies > sessies.length ? `<p class="sub">De oudste ${d.aantal_sessies - sessies.length} sessies staan alleen in de export.</p>` : ""}
      </section>`;
  }

  _sessieKaart(s, huidig = false) {
    const totaal = getal(s.kwh_totaal) || 0;
    const pz = totaal > 0 ? (s.kwh_zon / totaal) * 100 : 0;
    const vlaggen = [
      s.controle_afwijking ? `<span class="chip waarschuwing" title="Integratie wijkt af van de Peblar-teller">afwijking ${fmt(s.afwijking_pct, 1)}%</span>` : "",
      s.splitsing_onvolledig ? '<span class="chip waarschuwing" title="P1-waarde ontbrak">splitsing onvolledig</span>' : "",
    ].join("");
    const bijgeladen =
      s.laadstand_begin !== null && s.laadstand_eind !== null && s.laadstand_begin !== undefined
        ? `${fmt(s.laadstand_begin)} → ${fmt(s.laadstand_eind)}%`
        : "–";
    return `<li>
      <div class="rij">
        <div class="rij-titel">${this._dagTijd(s.start)}${huidig ? ' <span class="chip goed">huidige sessie</span>' : ""}${s.gast ? ' <span class="chip">gastauto</span>' : ""}</div>
        <div class="middel">${fmt(totaal, 1)} kWh</div>
      </div>
      <div class="splits dun"><span style="width:${pz}%;background:var(--lp-zon)"></span><span style="width:${100 - pz}%;background:var(--lp-net)"></span></div>
      <div class="sessie-cijfers">
        <span>${fmt(pz)}% zon</span>
        <span>${euro(s.kosten_eur)}</span>
        <span>${bijgeladen}</span>
        <span>ERE ${euro(s.ere_eur)}</span>
      </div>
      ${vlaggen ? `<div class="vlaggen">${vlaggen}</div>` : ""}
    </li>`;
  }

  // Maandtotalen van de server (afgesloten sessies) plus de lopende sessie,
  // live uit de sensor: die kosten zijn al gemaakt. Zo klopt de lopende maand
  // met de tegel "Deze maand", die de lopende sessie ook meetelt.
  _maandenMetLopend() {
    const maanden = this._data?.maanden || [];
    const l = this._st(E.lopend);
    const a = l && l.state !== "unknown" && l.state !== "unavailable" ? l.attributes : null;
    if (!a?.start) return maanden;
    const start = new Date(a.start);
    const sleutel = `${start.getFullYear()}-${String(start.getMonth() + 1).padStart(2, "0")}`;
    return maanden.map((x) =>
      x.maand !== sleutel
        ? x
        : {
            ...x,
            kwh_zon: x.kwh_zon + (getal(a.kwh_zon) || 0),
            kwh_net: x.kwh_net + (getal(a.kwh_net) || 0),
            kosten_eur: x.kosten_eur + (getal(a.kosten_eur) || 0),
            besparing_eur: x.besparing_eur + (getal(a.besparing_eur) || 0),
            ere_eur: (x.ere_eur || 0) + (getal(a.ere_eur) || 0),
            aantal: x.aantal + 1,
          },
    );
  }

  _maandGrafiek(breedte) {
    const maanden = this._maandenMetLopend();
    if (!maanden.length) return "";
    const W = Math.max(280, Math.round(breedte));
    const H = 170;
    const m = { l: 36, r: 8, t: 20, b: 22 };
    const kosten = this._maandMaat === "kosten";
    // Netto kosten: zon + net min de verwachte ERE-opbrengst.
    const netto = (x) => (x.kosten_eur || 0) - (x.ere_eur || 0);
    const as = asSchaal(Math.max(1, ...maanden.map((x) => (kosten ? netto(x) : x.kwh_zon + x.kwh_net))));
    const kolom = (W - m.l - m.r) / maanden.length;
    const balk = Math.max(6, kolom * 0.62);
    const hoogte = (k) => (k / as.boven) * (H - m.t - m.b);
    const delen = [yAs(as, (k) => H - m.b - hoogte(k), W, m, kosten ? "€" : "kWh")];
    maanden.forEach((mnd, i) => {
      const xx = m.l + i * kolom + (kolom - balk) / 2;
      const basis = H - m.b;
      const hz = kosten ? 0 : hoogte(mnd.kwh_zon);
      const hn = kosten ? hoogte(Math.max(0, netto(mnd))) : hoogte(mnd.kwh_net);
      delen.push(`<rect x="${xx}" y="${basis - hn}" width="${balk}" height="${hn}" class="${kosten ? "balk-kosten" : "balk-net"}"/>`);
      if (!kosten) delen.push(`<rect x="${xx}" y="${basis - hn - hz}" width="${balk}" height="${hz}" class="balk-zon"/>`);
      const [jaar, maand] = mnd.maand.split("-").map(Number);
      const naam = new Date(Date.UTC(jaar, maand - 1, 15)).toLocaleString("nl-NL", { month: "short", timeZone: "UTC" }).replace(".", "");
      delen.push(`<text x="${xx + balk / 2}" y="${H - 6}" class="as as-m">${W < 420 ? naam.slice(0, 1) : naam}</text>`);
      const totaal = kosten ? netto(mnd) : mnd.kwh_zon + mnd.kwh_net;
      if ((kosten ? mnd.aantal > 0 : totaal > 0) && (W >= 420 || i === maanden.length - 1)) {
        delen.push(`<text x="${xx + balk / 2}" y="${basis - hn - hz - 4}" class="as as-m">${kosten ? `€ ${fmt(totaal)}` : fmt(totaal)}</text>`);
      }
    });
    const label = kosten ? "Netto laadkosten per maand in euro: zon en net min de verwachte ERE" : "Geladen kWh per maand, zon en net";
    const svg = `<svg width="${W}" height="${H}" viewBox="0 0 ${W} ${H}" role="img" aria-label="${label}">${delen.join("")}</svg>`;
    return this._tipVak("maanden", W, svg, (x) => {
      const i = Math.floor((x - m.l) / kolom);
      const mnd = maanden[i];
      if (!mnd) return null;
      const [jaar, maand] = mnd.maand.split("-").map(Number);
      const naam = new Date(Date.UTC(jaar, maand - 1, 15)).toLocaleString("nl-NL", { month: "long", year: "numeric", timeZone: "UTC" });
      const totaal = mnd.kwh_zon + mnd.kwh_net;
      if (kosten) {
        return {
          html: `<div class="kopregel">${esc(naam)}</div>
            <div class="waarde">zon + net<b>${euro(mnd.kosten_eur)}</b></div>
            <div class="waarde">verwachte ERE<b>− ${euro(mnd.ere_eur || 0)}</b></div>
            <div class="waarde"><i style="background:var(--lp-kosten)"></i>netto<b>${euro(netto(mnd))}</b></div>
            ${totaal > 0 ? `<div class="waarde">netto per kWh<b>€ ${fmt(netto(mnd) / totaal, 2)}</b></div>` : ""}
            <div class="waarde">bespaard<b>${euro(mnd.besparing_eur)}</b></div>
            <div class="bron">${fmt(totaal, 1)} kWh in ${fmt(mnd.aantal)} ${mnd.aantal === 1 ? "sessie" : "sessies"}</div>`,
          vlak: { x1: m.l + i * kolom, x2: m.l + (i + 1) * kolom, boven: m.t, onder: H - m.b },
          boven: m.t,
        };
      }
      return {
        html: `<div class="kopregel">${esc(naam)}</div>
          <div class="waarde"><i style="background:var(--lp-zon)"></i>zon<b>${fmt(mnd.kwh_zon, 1)} kWh</b></div>
          <div class="waarde"><i style="background:var(--lp-net)"></i>net<b>${fmt(mnd.kwh_net, 1)} kWh</b></div>
          <div class="waarde">totaal<b>${fmt(totaal, 1)} kWh</b></div>
          ${totaal > 0 ? `<div class="bron">${fmt((mnd.kwh_zon / totaal) * 100)}% zon</div>` : ""}`,
        vlak: { x1: m.l + i * kolom, x2: m.l + (i + 1) * kolom, boven: m.t, onder: H - m.b },
        boven: m.t,
      };
    });
  }

  // -- meldingen --------------------------------------------------------------

  async _laadMeldingen() {
    try {
      this._meldingen = await this._hass.callWS({ type: "laadplanner/meldingen" });
    } catch (err) {
      if (!verbindingWeg(err)) this._meldingen = { fout: foutTekst(err) };
    }
  }

  async _meldingWijzigen(dienst, wijziging) {
    const toestel = this._meldingen?.toestellen?.find((t) => t.dienst === dienst);
    if (!toestel) return;
    const nieuw = { ...toestel, ...wijziging(toestel) };
    Object.assign(toestel, nieuw);
    const sleutel = `melding:${dienst}`;
    this._bezig.add(sleutel);
    this._render();
    try {
      this._meldingen = await this._hass.callWS({
        type: "laadplanner/melding_bewaren",
        dienst,
        aan: nieuw.aan,
        soorten: nieuw.soorten,
      });
    } catch (err) {
      this._melding(foutTekst(err));
      await this._laadMeldingen();
    } finally {
      this._bezig.delete(sleutel);
    }
    this._render();
  }

  _meldingenKaart() {
    const m = this._meldingen;
    const kop = '<h2 class="tussenkop">Meldingen</h2>';
    if (!m) return `${kop}<section class="kaart"><p class="sub">Laden…</p></section>`;
    if (m.fout) return `${kop}<section class="kaart waarschuwing">Meldingen laden mislukt: ${esc(m.fout)}</section>`;
    const beheerder = !!this._hass?.user?.is_admin;
    const toestellen = (m.toestellen || []).map((t) => {
      const uit = !beheerder || this._bezig.has(`melding:${t.dienst}`) ? "disabled" : "";
      const dienst = esc(t.dienst);
      const soorten = (m.soorten || []).map((s) => {
        const aan = t.soorten.includes(s.id);
        return `<button class="vink ${aan ? "actief" : ""}" role="checkbox" aria-checked="${aan}" data-actie="melding-soort" data-dienst="${dienst}" data-waarde="${esc(s.id)}" ${uit}>
          <span class="vakje" aria-hidden="true"></span><span><span class="vink-naam">${esc(s.naam)}</span><span class="sub">${esc(s.uitleg)}</span></span></button>`;
      }).join("");
      return `<section class="kaart">
        <div class="schakelrij">
          <div><div class="rij-titel">${esc(t.naam)}</div><div class="sub">${t.gebruiker ? `${esc(t.gebruiker)} · ` : ""}${t.aan ? `${t.soorten.length} van ${(m.soorten || []).length} soorten` : "geen pushmeldingen"}</div></div>
          <button class="schakelaar ${t.aan ? "aan" : ""}" role="switch" aria-checked="${t.aan}" aria-label="Pushmeldingen naar ${esc(t.naam)}" data-actie="melding-aan" data-dienst="${dienst}" ${uit}><span></span></button>
        </div>
        ${t.aan ? `<div class="vinklijst">${soorten}</div>` : ""}
      </section>`;
    }).join("");
    return `${kop}
      ${toestellen || '<section class="kaart"><p class="sub">Nog geen telefoon met de Home Assistant-app gekoppeld.</p></section>'}
      <p class="sub uitleg">Pushmeldingen via de Home Assistant-app. Een nieuw gekoppelde telefoon krijgt niets tot hij hier aan staat.${beheerder ? "" : " Alleen een beheerder kan dit wijzigen."}</p>`;
  }

  // -- Instellingen ---------------------------------------------------------

  // Gastauto: de schakelaar (herkend of zelf gekozen, tot het loskoppelen)
  // en hoe een gast laadt. Laadstand, doelen en boost gaan over de eigen auto.
  _gastInstelling() {
    const schakelaar = this._st(E.gast);
    if (!schakelaar || !this._st(E.gastLaden)) return "";
    const strat = this._st(E.strategie)?.attributes || {};
    const kabel = strat.auto_aangesloten === true;
    const gast = strat.gast === true;
    const aan = this._aan(E.gast);
    const handmatig = schakelaar.attributes?.keuze === "handmatig";
    const zon = this._waarde(E.gastLaden) === "zon";
    let sub;
    if (kabel && gast) {
      sub = `${handmatig ? "Zelf gekozen" : "Herkend: je eigen auto meldt dat hij niet aangesloten is"}. Is het toch je eigen auto? Zet dit dan uit.`;
    } else if (kabel) {
      sub = handmatig
        ? "Zelf gekozen: de auto aan de laadpaal is je eigen auto."
        : "De auto aan de laadpaal is je eigen auto. Is het een gast die niet vanzelf herkend wordt? Zet dit dan aan.";
    } else if (aan) {
      sub = "De volgende auto die aansluit is een gast.";
    } else {
      sub = "Geen auto aan de laadpaal. Aanzetten maakt de volgende auto een gast.";
    }
    const bezig = this._bezig.has(E.gastLaden) ? "disabled" : "";
    return `<section class="kaart${kabel && gast ? " gastkaart" : ""}">
        <div class="schakelrij">
          <div>
            <div class="rij-titel">Gastauto aan de laadpaal</div>
            <div class="sub">${sub}</div>
          </div>
          <button class="schakelaar ${aan ? "aan" : ""}" role="switch" aria-checked="${aan}" aria-label="Gastauto aan de laadpaal" data-actie="schakel" data-waarde="${E.gast}" ${this._bezig.has(E.gast) ? "disabled" : ""}><span></span></button>
        </div>
        <div class="rij-titel gastkop">Gastauto laadt</div>
        <div class="segment gastkeuze" role="radiogroup" aria-label="Gastauto laadt">
          <button class="${zon ? "" : "actief"}" data-actie="gast-laden" data-waarde="maximaal" role="radio" aria-checked="${!zon}" ${bezig}>Vol vermogen</button>
          <button class="${zon ? "actief" : ""}" data-actie="gast-laden" data-waarde="zon" role="radio" aria-checked="${zon}" ${bezig}>Alleen zon</button>
        </div>
        <p class="sub">Een gast wordt vanzelf herkend als je eigen auto na het aansluiten 5 minuten blijft melden dat hij niet aangesloten is; de schakelaar geldt tot het loskoppelen. Wil je niet wachten, druk dan op Maximaal laden. Vol vermogen laadt in de piekuren alleen op zon; Maximaal laden gaat altijd voor. Wat een gast laadt, telt niet mee in de laadstand van je eigen auto.</p>
      </section>`;
  }

  _instellingen() {
    const d = this._data;
    const regeling = this._aan(E.regeling);
    const rendement = this._st(E.rendement);
    const doelen = (d?.terugkerend || []).map((doel) => {
      const id = esc(doel.id);
      const bezig = this._bezig.has(doel.id) ? "disabled" : "";
      const dagknoppen = DAGEN.map((naam, dag) => {
        const aan = doel.dagen.includes(dag);
        return `<button class="${aan ? "actief" : ""}" data-actie="doel-dag" data-doel="${id}" data-waarde="${dag}" aria-pressed="${aan}" ${bezig}>${naam}</button>`;
      }).join("");
      return `<section class="kaart">
        <div class="schakelrij">
          <div><div class="rij-titel">${esc(doel.label)} · ${esc(doel.tijd)}</div><div class="sub">Terugkerend doel · ${fmt(doel.laadstand)}%${doel.voorverwarmen !== false ? " · voorverwarmen" : ""}</div></div>
          <button class="schakelaar ${doel.actief ? "aan" : ""}" role="switch" aria-checked="${doel.actief}" aria-label="Doel ${esc(doel.label)} actief" data-actie="doel-actief" data-doel="${id}" data-waarde="${doel.actief ? "aan" : "uit"}" ${bezig}><span></span></button>
        </div>
        <div class="formulier ${doel.actief ? "" : "gedimd"}">
          <div class="dagen" role="group" aria-label="Dagen">${dagknoppen}</div>
          <label>Vertrektijd<input type="time" value="${esc(doel.tijd)}" data-doel="${id}" data-veld="tijd"></label>
          <label>Laadstand <output id="stand-${id}">${fmt(doel.laadstand)}%</output>
            <input type="range" min="10" max="100" step="5" value="${doel.laadstand}" data-doel="${id}" data-veld="laadstand" data-toon="stand-${id}">
          </label>
          ${this._voorverwarmRij(doel.voorverwarmen !== false, `data-actie="doel-voorverwarmen" data-doel="${id}" data-waarde="${doel.voorverwarmen !== false ? "aan" : "uit"}" ${bezig}`, `Voorverwarmen voor ${esc(doel.label)}`)}
          <button class="knop licht" data-actie="doel-verwijderen" data-doel="${id}">Doel verwijderen</button>
        </div>
      </section>`;
    }).join("");
    const voorverwarmen = getal(this._waarde(E.voorverwarmen)) ?? 30;
    const boostDoel = getal(this._waarde(E.boostDoel)) ?? 80;
    const i = d?.instellingen || {};
    const t = d?.tarief;
    return `
      <h2 class="tussenkop">Doelen</h2>
      ${this._eenmaligKaart()}
      ${doelen}
      <button class="knop" data-actie="doel-toevoegen" ${this._bezig.has("doel-nieuw") ? "disabled" : ""}>Terugkerend doel toevoegen</button>
      <section class="kaart">
        <label class="regel">Voorverwarmen vóór vertrek
          <span class="invoer-eenheid"><input type="number" inputmode="numeric" min="5" max="120" step="5" value="${voorverwarmen}" data-entiteit="${E.voorverwarmen}"><span class="eenheid">min</span></span>
        </label>
        <p class="sub">In dit venster levert de laadpaal stroom met een lager vermogen (6 A per fase, ongeveer 4,1 kW), alleen om de klimaatverwarming uit het net te halen in plaats van uit de accu. Of een doel voorverwarmt, stel je per doel in.</p>
      </section>
      <section class="kaart">
        <label>Boost tot laadstand <output id="stand-boost">${fmt(boostDoel)}%</output>
          <input type="range" min="10" max="100" step="5" value="${boostDoel}" data-entiteit="${E.boostDoel}" data-toon="stand-boost">
        </label>
        <p class="sub">De boostknop laadt met vol vermogen tot deze laadstand en schakelt daarna automatisch terug naar het plan.</p>
      </section>

      ${this._piekKaarten()}

      ${this._meldingenKaart()}

      <h2 class="tussenkop">Gastauto</h2>
      ${this._gastInstelling()}

      <h2 class="tussenkop">Auto en tarief</h2>
      <section class="kaart">
        <dl class="gegevens">
          <dt>Accucapaciteit</dt><dd>${fmt(i.capaciteit_kwh)} kWh</dd>
          <dt>Max. laadvermogen</dt><dd>${fmt(i.max_vermogen_kw, 1)} kW</dd>
          <dt>Laadrendement</dt><dd>${fmt(rendement?.state, 1)}% <span class="sub">${rendement?.attributes?.bron === "geleerd" ? `geleerd uit ${fmt(rendement.attributes.metingen)} meting(en)` : "ingesteld"}</span></dd>
          <dt>Marge vóór vertrek</dt><dd>${fmt(i.marge_min)} min</dd>
          <dt>Zonnevoorspelling</dt><dd>${d?.zon_actief ? `aan, huisverbruik ${fmt(i.huisverbruik_w)} W` : "uit"}</dd>
          <dt>Stroom van het net</dt><dd>${
            !t ? "–"
            : t.dynamisch ? `dynamisch, nu ${t.actueel !== null && t.actueel !== undefined ? `€ ${fmt(t.actueel, 5)}/kWh` : "onbekend"} <span class="sub">(anders € ${fmt(t.net, 5)})</span>`
            : `€ ${fmt(t.net, 5)}/kWh`
          }</dd>
          <dt>Zon in de auto</dt><dd>${!t ? "–" : t.dynamisch ? "actuele uurprijs (salderen)" : `€ ${fmt(t.zon_netto, 5)}/kWh`}</dd>
          ${t?.dynamisch && t.dynamisch_tot
            ? `<dt>Dynamisch tot</dt><dd>${this._tijd(t.dynamisch_tot, { day: "numeric", month: "long", year: "numeric" })} <span class="sub">daarna € ${fmt(t.net, 5)} net, € ${fmt(t.zon_netto, 5)} zon</span></dd>`
            : `<dt>Tarief geldig sinds</dt><dd>${t && t.ingang > "1900" ? this._tijd(`${t.ingang}T12:00:00Z`, { day: "numeric", month: "long", year: "numeric" }) : "–"}</dd>`}
        </dl>
        <div class="knoppen">
          ${this._hass?.user?.is_admin ? '<button class="knop" data-actie="opties">Opties wijzigen</button>' : ""}
          ${t?.configuratie && this._hass?.user?.is_admin ? '<button class="knop licht" data-actie="configuratie">Tarieven</button>' : ""}
          ${rendement?.attributes?.bron === "geleerd" ? '<button class="knop licht" data-actie="rendement-reset">Rendement resetten</button>' : ""}
        </div>
        <p class="sub">${t?.configuratie ? "De tarieven staan in Configuratie; accu" : "Tarieven, accu"}, zonnevoorspelling en netblokken zijn te wijzigen in de opties van de integratie.</p>
      </section>

      <h2 class="tussenkop">Laadregeling</h2>
      <section class="kaart schakelrij">
        <div>
          <div class="rij-titel">Laadregeling actief</div>
          <div class="sub">${regeling ? "De Laadplanner stuurt de laadpaal aan. Uitschakelen vraagt om bevestiging." : "Uit: de Laadplanner rekent alleen mee en stuurt de laadpaal niet aan."}</div>
        </div>
        ${this._schakelaar(E.regeling, regeling, "Laadregeling actief")}
      </section>`;
  }
}

const CSS = `
  :host {
    --lp-zon: #f2b705;
    --lp-net: #4a90e2;
    --lp-kosten: #8c6bd1;
    --lp-piek: #9e9e9e;
    --lp-prijs: #8e6bbf;
    --lp-groen: var(--success-color, #2fb46e);
    /* Donkerder groen: witte tekst erop haalt een contrast van 4,5:1. */
    --lp-groen-vol: var(--paneel-knop-kleur, color-mix(in srgb, var(--lp-groen) 78%, #000));
    --lp-op-groen: var(--paneel-knop-tekst, #fff);
    --lp-link: color-mix(in srgb, var(--primary-color) 60%, var(--primary-text-color));
    --lp-doel: #f57c00;
    --lp-rand: var(--divider-color, rgba(127,127,127,.25));
    --lp-kaart: var(--card-background-color, var(--ha-card-background, #fff));
    display: flex;
    flex-direction: column;
    height: 100%;
    /* Het paneel regelt de safe area zelf (handle_safe_area); links/rechts
       vangt de zijbalk zijn eigen kant al op. */
    padding-left: var(--safe-area-content-inset-left, 0px);
    padding-right: var(--safe-area-content-inset-right, 0px);
    box-sizing: border-box;
    background: var(--primary-background-color);
    color: var(--primary-text-color);
    font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
    -webkit-font-smoothing: antialiased;
    font-variant-numeric: tabular-nums;
  }
  * { box-sizing: border-box; }
  button:active:not(:disabled) { opacity: .6; }
  .kop {
    flex: none;
    display: flex; align-items: center; gap: 4px;
    /* Ruimte voor de statusbalk (app/telefoon) komt bovenop de kophoogte. */
    --lp-veilig-boven: var(--safe-area-inset-top, env(safe-area-inset-top, 0px));
    height: calc(var(--header-height, 56px) + var(--lp-veilig-boven));
    padding: var(--lp-veilig-boven) 12px 0;
    background: var(--app-header-background-color, var(--primary-color));
    color: var(--app-header-text-color, #fff);
  }
  .titel { font-size: 20px; font-weight: 400; margin-left: 4px; }
  .tabs {
    flex: none;
    display: grid; grid-template-columns: repeat(4, 1fr); gap: 4px;
    padding: 8px max(8px, calc((100% - 944px) / 2));
    background: var(--primary-background-color);
    border-bottom: 1px solid var(--lp-rand);
  }
  .scroll { flex: 1; min-height: 0; overflow-y: auto; -webkit-overflow-scrolling: touch; overscroll-behavior: contain; }
  .tabs button {
    min-height: 40px; border-radius: 20px; border: 1px solid var(--lp-rand);
    background: var(--lp-kaart); color: var(--primary-text-color);
    font: inherit; font-size: 14px; cursor: pointer; padding: 0 6px;
  }
  .tabs button.actief { background: var(--lp-groen-vol); border-color: var(--lp-groen-vol); color: var(--lp-op-groen); font-weight: 500; }
  main {
    max-width: 960px; margin: 0 auto;
    padding: 12px 12px calc(24px + env(safe-area-inset-bottom));
    display: grid; gap: 12px;
    grid-template-columns: minmax(0, 1fr);
  }
  h2 { font-size: 16px; font-weight: 500; margin: 0 0 8px; }
  .tussenkop { margin: 12px 4px 0; color: var(--secondary-text-color); font-size: 14px; text-transform: uppercase; letter-spacing: .04em; }
  .kaart {
    background: var(--lp-kaart); border-radius: var(--ha-card-border-radius, 12px);
    border: 1px solid var(--lp-rand); padding: 14px 16px;
    box-shadow: var(--ha-card-box-shadow, none);
  }
  .kaart.waarschuwing { border-color: var(--warning-color, #e6a100); }
  .kaart.gastkaart { border-color: var(--lp-net); }
  .segment.gastkeuze { margin: 8px 0 4px; }
  .rij-titel.gastkop { margin-top: 14px; }
  .label { font-size: 12px; color: var(--secondary-text-color); display: flex; align-items: center; gap: 6px; }
  .sub { font-size: 13px; color: var(--secondary-text-color); margin: 4px 0 0; line-height: 1.4; }
  .groot { font-size: 28px; font-weight: 500; line-height: 1.15; margin: 2px 0 8px; }
  .groot small { font-size: 15px; font-weight: 400; color: var(--secondary-text-color); margin-left: 2px; }
  .middel { font-size: 18px; font-weight: 500; margin-top: 2px; }
  .rij { display: flex; justify-content: space-between; align-items: center; gap: 8px; flex-wrap: wrap; }
  .rij h2 { margin: 0; }
  .rij-titel { font-size: 15px; font-weight: 500; }
  .reden { margin: 8px 0 0; font-size: 15px; line-height: 1.4; }
  .netsteun {
    display: flex; gap: 10px; align-items: flex-start; margin-top: 10px; padding: 10px 12px;
    border-radius: 12px; background: color-mix(in srgb, var(--lp-net) 10%, transparent);
  }
  .netsteun .stip { margin-top: 6px; flex: none; }
  .netsteun-titel { font-size: 15px; font-weight: 500; line-height: 1.35; }
  .netsteun .sub { margin-top: 2px; line-height: 1.4; }
  .pil {
    display: inline-block; padding: 4px 14px; border-radius: 16px; font-weight: 500;
    background: color-mix(in srgb, var(--kleur) 18%, transparent); color: var(--primary-text-color);
    border: 1px solid var(--kleur);
  }
  .chip {
    display: inline-block; font-size: 12px; padding: 2px 8px; border-radius: 10px;
    background: color-mix(in srgb, var(--secondary-text-color) 15%, transparent); color: var(--secondary-text-color);
  }
  .chip.goed { background: color-mix(in srgb, var(--lp-groen) 18%, transparent); color: color-mix(in srgb, var(--lp-groen) 60%, var(--primary-text-color)); }
  .chip.waarschuwing { background: color-mix(in srgb, var(--warning-color, #e6a100) 20%, transparent); color: var(--warning-color, #b07800); }
  .stip { width: 8px; height: 8px; border-radius: 50%; display: inline-block; }

  .held { display: grid; grid-template-columns: minmax(120px, 160px) 1fr; gap: 16px; align-items: center; }
  .held-info .groot { margin-bottom: 4px; }
  .meter { width: 100%; height: auto; }
  .meter-bak { fill: none; stroke: var(--lp-rand); stroke-width: 10; stroke-linecap: round; }
  .meter-vulling { fill: none; stroke: var(--lp-groen); stroke-width: 10; stroke-linecap: round; transition: stroke-dasharray .6s; }
  .meter-doel { fill: none; stroke: var(--lp-doel); stroke-width: 10; stroke-linecap: round; opacity: .45; transition: stroke-dasharray .6s; }
  .meter-doelstreep { stroke: var(--lp-doel); stroke-width: 3; stroke-linecap: round; }
  .meter-getal { text-anchor: middle; font-size: 28px; font-weight: 500; fill: var(--primary-text-color); }
  .meter-pct { font-size: 14px; }
  .meter-label { text-anchor: middle; font-size: 11px; fill: var(--secondary-text-color); }

  .raster { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
  .raster.binnen { grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 12px 16px; }
  .tegel { background: var(--lp-kaart); border: 1px solid var(--lp-rand); border-radius: var(--ha-card-border-radius, 12px); padding: 12px 14px; }

  .splits { display: flex; height: 10px; border-radius: 5px; overflow: hidden; background: var(--lp-rand); }
  .splits.dun { height: 6px; margin: 8px 0; }

  .knop-groot {
    display: flex; flex-direction: column; align-items: flex-start; gap: 4px; width: 100%;
    min-height: 72px; padding: 14px 18px; border-radius: var(--ha-card-border-radius, 12px);
    border: 2px solid var(--lp-net); background: var(--lp-kaart); color: var(--primary-text-color);
    font: inherit; text-align: left; cursor: pointer;
  }
  .knop-groot.aan { background: color-mix(in srgb, var(--lp-net) 78%, #000); color: #fff; }
  .knop-groot.aan .knop-sub, .knop-groot.niet-nodig .knop-sub { color: rgba(255,255,255,.85); }
  .knop-groot.niet-nodig { background: color-mix(in srgb, var(--lp-doel) 66%, #000); border-color: color-mix(in srgb, var(--lp-doel) 66%, #000); color: #fff; transition: background .2s; }
  .knop-duo { display: grid; grid-template-columns: 1fr; gap: 12px; }
  @media (min-width: 600px) { .knop-duo { grid-template-columns: 1fr 1fr; } }
  .knop-titel { font-size: 18px; font-weight: 500; }
  .knop-sub { font-size: 13px; color: var(--secondary-text-color); }
  .knop, .knop-groot, .schakelaar, .icoon, .segment button, .link { -webkit-tap-highlight-color: transparent; }
  .knop {
    min-height: 44px; padding: 0 18px; border-radius: 22px; border: none;
    background: var(--lp-groen-vol); color: var(--lp-op-groen); font: inherit; font-weight: 500; cursor: pointer;
  }
  .knop.klein { min-height: 36px; padding: 0 14px; font-size: 14px; }
  .knop.licht { background: transparent; color: color-mix(in srgb, var(--lp-groen) 60%, var(--primary-text-color)); border: 1px solid var(--lp-groen); }
  .knop:disabled, .knop-groot:disabled, .schakelaar:disabled { opacity: .5; cursor: default; }
  .knoppen { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
  .link { background: none; border: none; color: var(--lp-link); font: inherit; text-decoration: underline; cursor: pointer; }
  .icoon {
    min-width: 44px; min-height: 44px; border: none; border-radius: 22px; background: transparent;
    color: var(--secondary-text-color); font-size: 18px; cursor: pointer;
  }

  .vinklijst { display: grid; gap: 4px; margin-top: 12px; }
  .vink {
    display: flex; align-items: flex-start; gap: 12px; width: 100%; padding: 8px 4px;
    background: none; border: 0; border-radius: 8px; color: inherit; font: inherit; text-align: left; cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  .vink:disabled { opacity: .5; cursor: default; }
  .vink .vakje {
    flex: none; width: 20px; height: 20px; margin-top: 1px; border-radius: 5px;
    border: 2px solid var(--secondary-text-color); position: relative;
  }
  .vink.actief .vakje { background: var(--lp-groen); border-color: var(--lp-groen); }
  .vink.actief .vakje::after {
    content: ""; position: absolute; left: 5px; top: 1px; width: 5px; height: 10px;
    border: solid #fff; border-width: 0 2px 2px 0; transform: rotate(45deg);
  }
  .vink-naam { display: block; font-size: 15px; }
  .vink .sub { display: block; margin-top: 2px; }
  .schakelrij { display: flex; justify-content: space-between; align-items: center; gap: 16px; }
  .schakelaar {
    flex: none; width: 52px; height: 32px; border-radius: 16px; border: none; padding: 0;
    background: var(--lp-rand); position: relative; cursor: pointer; transition: background .2s;
  }
  .schakelaar span {
    position: absolute; top: 4px; left: 4px; width: 24px; height: 24px; border-radius: 50%;
    background: #fff; box-shadow: 0 1px 3px rgba(0,0,0,.3); transition: transform .2s;
  }
  .schakelaar.aan { background: var(--lp-groen); }
  .schakelaar.aan span { transform: translateX(20px); }

  .held-plan { display: flex; justify-content: space-between; gap: 16px; align-items: flex-start; }
  .held-plan .doel { text-align: right; }
  .grafiek { width: 100%; overflow: hidden; }
  .grafiek:has(.tipvak) { overflow: visible; }
  .tipvak { position: relative; overflow-x: clip; overflow-y: visible; touch-action: pan-y; }
  .tipvak svg { position: relative; }
  .tip {
    position: absolute; z-index: 2; pointer-events: none; white-space: nowrap;
    background: var(--lp-kaart); color: var(--primary-text-color);
    border: 1px solid var(--lp-rand); border-radius: 8px; padding: 6px 10px;
    font-size: 12px; line-height: 1.5; box-shadow: 0 2px 8px rgba(0,0,0,.25);
  }
  .tip .kopregel { font-weight: 500; font-size: 13px; }
  .tip i { display: inline-block; width: 10px; height: 10px; border-radius: 50%; margin-right: 6px; flex: none; }
  .tip .bron { color: var(--secondary-text-color); }
  .tip .waarde { display: flex; align-items: center; }
  .tip .waarde b { margin-left: auto; padding-left: 14px; font-weight: 500; }
  .tip-lijn { position: absolute; width: 0; border-left: 1px dashed var(--secondary-text-color); pointer-events: none; }
  .tip-punt { position: absolute; width: 8px; height: 8px; margin: -5px 0 0 -5px; border-radius: 50%; border: 1px solid var(--lp-kaart); pointer-events: none; }
  .tip-vlak { position: absolute; pointer-events: none; border-radius: 3px; background: color-mix(in srgb, var(--secondary-text-color) 18%, transparent); }
  .grafiek svg { display: block; }
  .raster-lijn { stroke: var(--lp-rand); stroke-width: 1; }
  .nul-lijn { stroke: var(--secondary-text-color); stroke-width: 1; opacity: .6; }
  .as { font-size: 11px; fill: var(--secondary-text-color); }
  .as-l { text-anchor: end; }
  .as-m { text-anchor: middle; }
  .band-net { fill: var(--lp-net); opacity: .28; }
  .band-piek { fill: var(--lp-piek); opacity: .18; }
  .chipknop {
    font: inherit; font-size: 12px; padding: 3px 10px; border-radius: 12px; cursor: pointer;
    border: 1px solid var(--divider-color, rgba(127,127,127,.3)); background: none; color: var(--secondary-text-color);
  }
  .chipknop.aan { border-color: var(--lp-net); color: color-mix(in srgb, var(--lp-net) 60%, var(--primary-text-color)); background: color-mix(in srgb, var(--lp-net) 12%, transparent); }
  .lijst li .chipknop { margin-left: auto; margin-right: 8px; }
  .zon-totaal { fill: var(--lp-zon); opacity: .25; }
  .zon-auto { fill: var(--lp-zon); opacity: .8; }
  .prijs-lijn { fill: none; stroke: var(--lp-prijs); stroke-width: 1.5; stroke-dasharray: 3 3; }
  .legenda i.lijn.prijs { background: none; border-top: 2px dashed var(--lp-prijs); }
  .soc-lijn { fill: none; stroke: var(--primary-text-color); stroke-width: 2.5; stroke-linejoin: round; }
  .limiet { stroke: var(--secondary-text-color); stroke-dasharray: 4 4; }
  .vertrek { stroke: var(--lp-groen); stroke-width: 2; stroke-dasharray: 2 3; }
  .doel-punt { fill: var(--lp-groen); }
  .balk-zon { fill: var(--lp-zon); }
  .balk-net { fill: var(--lp-net); }
  .balk-kosten { fill: var(--lp-kosten); }
  .segment.klein { width: 190px; }
  .segment.klein button { min-height: 30px; font-size: 13px; }
  .legenda { display: flex; flex-wrap: wrap; gap: 6px 14px; margin-top: 8px; font-size: 12px; color: var(--secondary-text-color); }
  .legenda i { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 5px; vertical-align: -2px; }
  .legenda i.lijn { height: 3px; border-radius: 2px; background: var(--primary-text-color); vertical-align: 3px; }

  .lijst, .sessies { list-style: none; margin: 0; padding: 0; }
  .lijst li { display: flex; justify-content: space-between; align-items: center; padding: 6px 0; border-bottom: 1px solid var(--lp-rand); }
  .sessies li { padding: 12px 0; border-bottom: 1px solid var(--lp-rand); }
  .sessies li:last-child, .lijst li:last-child { border-bottom: none; }
  .sessie-cijfers { display: flex; flex-wrap: wrap; gap: 4px 14px; font-size: 13px; color: var(--secondary-text-color); }
  .vlaggen { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }

  .formulier { display: grid; gap: 12px; margin-top: 12px; }
  .formulier.gedimd { opacity: .55; }
  label { display: grid; gap: 6px; font-size: 13px; color: var(--secondary-text-color); }
  label.regel { display: flex; justify-content: space-between; align-items: center; gap: 12px; font-size: 15px; color: var(--primary-text-color); }
  input[type="time"], input[type="datetime-local"], input[type="number"] {
    min-height: 44px; padding: 0 12px; border-radius: 8px; border: 1px solid var(--lp-rand);
    background: var(--primary-background-color); color: var(--primary-text-color); font: inherit; font-size: 16px;
    width: 100%; max-width: 100%; min-width: 0; box-sizing: border-box; display: block;
  }
  /* Mobiele browsers geven datum/tijd een eigen minimale breedte; die negeren. */
  input[type="time"], input[type="datetime-local"] { -webkit-appearance: none; appearance: none; text-align: left; }
  /* iOS Safari zet de waarde zonder vaste hoogte bovenaan en gecentreerd:
     vaste hoogte + regelhoogte centreert verticaal, de pseudo-elementen lijnen links uit. */
  input[type="time"], input[type="datetime-local"] { height: 44px; line-height: 42px; }
  input[type="time"]::-webkit-date-and-time-value,
  input[type="datetime-local"]::-webkit-date-and-time-value { text-align: left; margin: 0; line-height: 42px; }
  input[type="time"]::-webkit-datetime-edit,
  input[type="datetime-local"]::-webkit-datetime-edit { padding: 0; line-height: 42px; }
  .invoer-eenheid { display: flex; align-items: center; gap: 8px; color: var(--secondary-text-color); }
  .invoer-eenheid input { width: 90px; }
  .invoer-eenheid .eenheid { width: 2.2em; }
  .tijden { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
  input[type="range"] { width: 100%; min-height: 32px; accent-color: var(--lp-groen); }
  output { color: var(--primary-text-color); font-weight: 500; }
  .segment { display: grid; grid-template-columns: 1fr 1fr; border: 1px solid var(--lp-rand); border-radius: 22px; overflow: hidden; }
  .segment button { min-height: 40px; border: none; background: transparent; color: var(--primary-text-color); font: inherit; cursor: pointer; }
  .segment button.actief { background: var(--lp-groen-vol); color: var(--lp-op-groen); }
  .dagen { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 6px; }
  .dagen button {
    min-height: 40px; padding: 0; border-radius: 20px; border: 1px solid var(--lp-rand);
    background: transparent; color: var(--primary-text-color); font: inherit; font-size: 14px; cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  .dagen button.actief { background: var(--lp-groen-vol); border-color: var(--lp-groen-vol); color: var(--lp-op-groen); }
  .dagen button:disabled { opacity: .5; }

  .gegevens { display: grid; grid-template-columns: auto 1fr; gap: 8px 16px; margin: 0; font-size: 14px; }
  .gegevens dt { color: var(--secondary-text-color); }
  .gegevens dd { margin: 0; text-align: right; }

  @media (min-width: 700px) {
    main { padding: 8px 24px 32px; gap: 16px; }
    .held { grid-template-columns: 200px 1fr; }
  }
  @media (max-width: 380px) {
    .tabs button { font-size: 13px; }
    .groot { font-size: 24px; }
  }
`;

if (!customElements.get("laadplanner-panel")) {
  customElements.define("laadplanner-panel", LaadplannerPanel);
}
