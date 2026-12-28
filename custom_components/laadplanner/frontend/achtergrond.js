// Achtergrond van het paneel Laadplanner: De Polestar op de oprit, met de Peblar aan de muur; 's nachts met noorderlicht.
// Een getekende afbeelding (SVG) achter de kop en de tabbladen, die onderaan
// overloopt in de achtergrondkleur. Schuift mee met de inhoud.

const VOORVOEGSEL = "lp";
// Vanaf deze x staat het onderwerp; op een smal scherm is alleen dat deel te zien.
const FOCUS = 462;
const LICHT = {base:'#e9edef',sky:['#a9c1d1','#d3e0e7','#f3efe8']};
const DONKER = {base:'#0f1519',sky:['#0a1219','#15303a','#2b5257']};

// De tekening is 1180 breed; de grond (y = 300) komt vlak boven de eerste kaart.
const BREEDTE = 1180;
const GROND = 300;
// Hoogte van de tekening die onder de tabbladen zichtbaar blijft.
const ZICHTBAAR = 240;

// -- tekenhulpjes -----------------------------------------------------------

const rep=(n,f)=>Array.from({length:n},(_,i)=>f(i)).join('');
const seed=(i,m)=>((i*7919+i*i*131)%m);
const stars=(n,c)=>rep(n,i=>`<circle cx="${6+seed(i+3,1168)}" cy="${seed(i+11,190)}" r="${i%5?1:1.8}" fill="${c}" opacity="${.35+(i%4)*.18}"></circle>`);
const grad=(id,a,b,c)=>`<linearGradient id="${id}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${a}"></stop>${c?`<stop offset=".6" stop-color="${b}"></stop>`:''}<stop offset="1" stop-color="${c||b}"></stop></linearGradient>`;
const R=(x,y,w,h,f,r=0,e='')=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${r}" fill="${f}" ${e}></rect>`;
const P=(d,f,e='')=>`<path d="${d}" fill="${f}" ${e}></path>`;
const L=(d,s,w=2,e='')=>`<path d="${d}" fill="none" stroke="${s}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" ${e}></path>`;
const C=(x,y,r,f,e='')=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${f}" ${e}></circle>`;
const E=(x,y,a,b,f,e='')=>`<ellipse cx="${x}" cy="${y}" rx="${a}" ry="${b}" fill="${f}" ${e}></ellipse>`;
const dennen=(xs,y,c)=>xs.map(([x,h])=>P(`M${x} ${y-h}L${x+h*.2} ${y-h*.55}L${x+h*.11} ${y-h*.55}L${x+h*.28} ${y-h*.2}L${x+h*.14} ${y-h*.2}L${x+h*.33} ${y}L${x-h*.33} ${y}L${x-h*.14} ${y-h*.2}L${x-h*.28} ${y-h*.2}L${x-h*.11} ${y-h*.55}L${x-h*.2} ${y-h*.55}Z`,c)).join('');
function autoVoor(d){const zw='#0d1118',bl=d?'#38568a':'#2f4d80',li=d?'#7d9cd0':'#6f8fc4';
 const sp=f=>f(1)+f(-1);
 return E(0,0,136,9,'#000','opacity=".32"')
 +sp(k=>R(k>0?74:-104,-40,30,40,'#14171b',7)+R(k>0?80:-98,-38,18,34,'#23282e',4))
 +sp(k=>P(`M${k*88} -112C${k*96} -120 ${k*104} -125 ${k*116} -124C${k*126} -122 ${k*128} -112 ${k*122} -107C${k*112} -104 ${k*98} -106 ${k*88} -108Z`,d?'#2a4474':'#223a66')+L(`M${k*98} -121Q${k*110} -127 ${k*121} -121`,li,1.6,'opacity=".7"'))
 +P('M-90 -108C-78 -130 -68 -154 -57 -167C-32 -177 32 -177 57 -167C68 -154 78 -130 90 -108Z',d?'#2b4470':'#243b63')
 +P('M-77 -112C-70 -132 -63 -150 -54 -162Q0 -170 54 -162C63 -150 70 -132 77 -112Q0 -121 -77 -112Z','url(#glas)')
 +P('M-40 -165L-8 -167L-36 -116L-68 -113Z','#fff','opacity=".12"')
 +L('M-52 -118C-40 -122 -20 -124 -6 -123M8 -123C24 -124 44 -122 56 -118','#0a0d12',2)
 +P('M-106 -18C-112 -42 -113 -72 -107 -90C-102 -103 -90 -110 -78 -113Q0 -122 78 -113C90 -110 102 -103 107 -90C113 -72 112 -42 106 -18C80 -12 -80 -12 -106 -18Z','url(#lak)')
 +P('M-78 -113Q0 -122 78 -113C88 -110 97 -104 102 -95C70 -90 60 -88 56 -86H-56C-60 -88 -70 -90 -102 -95C-97 -104 -88 -110 -78 -113Z',bl)
 +L('M-62 -113L-46 -87M62 -113L46 -87',li,1.6,'opacity=".6"')+L('M-78 -112Q0 -121 78 -112',li,1.6,'opacity=".7"')
 +P('M-58 -84H58L53 -65H-53Z',zw)+rep(3,i=>L(`M${-54+i} ${-79+i*5}H${54-i}`,'#2b3443',1.2))
 +sp(k=>P(`M${k*60} -85L${k*105} -91C${k*109} -84 ${k*110} -76 ${k*108} -70L${k*62} -72Z`,zw)
  +(d?C(k*88,-79,24,'#dff0ff','opacity=".16"'):'')
  +L(`M${k*65} -80L${k*103} -84M${k*92} -88V-73`,'#ffffff',3.6)
  +P(`M${k*82} -56L${k*102} -60L${k*100} -34L${k*86} -32Z`,zw))
 +P('M-66 -42H66L56 -23H-56Z',zw)+rep(2,i=>L(`M${-58+i*3} ${-36+i*7}H${58-i*3}`,'#2b3443',1.2))
 +R(-27,-60,54,13,d?'#d9a51f':'#f5c22b',2)+R(-27,-60,6,13,'#2450a8',2)
 +P('M-104 -20C-80 -14 80 -14 104 -20L98 -12C70 -8 -70 -8 -98 -12Z',zw);
}
function peblar(x,y,k,d){return `<g transform="translate(${x} ${y}) scale(${k})">${R(3,4,27,50,'#000',7,'opacity=".3"')}${R(0,0,27,50,d?'#5c696f':'#4f5b61',7)}${R(2,1.5,8,47,'#fff',5,'opacity=".09"')}${R(8,-.6,11,2.6,d?'#8dffab':'#3fe07a',1.2)}${d?E(13.500,0,14,7,'#8dffab','opacity=".3"'):''}${R(0,27,27,5,'#0a0c0e')}${R(14,28.500,6,2,'#ffffff',.5)}${R(5,28.700,4,1.6,'#aeb8bd',.5)}</g>`}
function huis(d){const st=d?'#74392f':'#a9513f',sv=d?'#642f27':'#964434',pl=d?'#3a2422':'#5a3a35',dak=d?'#272d35':'#4d5660',dk=d?'#1f242b':'#414953',dl=d?'#39414b':'#626c77',wit=d?'#c9cbd0':'#fbfbf8',gl=d?'#ffd27a':'#7f97a5',beuk=d?'#7a4326':'#c4713a',b2=d?'#935332':'#d98a4c',gr=d?'#24493b':'#55834a',tak=d?'#5b5148':'#9a8a72';
 const steen=(x,y,w,h)=>rep(Math.floor(h/12),i=>L(`M${x} ${y+6+i*12}h${w}`,sv,2));
 const raam=(x,y,w,h,n=2,bl=.28)=>R(x-6,y-6,w+12,h+12,wit)+R(x,y,w,h,gl)+(d?'':P(`M${x} ${y+h}L${x+w*.5} ${y}H${x+w*.8}L${x+w*.3} ${y+h}Z`,'#fff','opacity=".25"'))+rep(n-1,i=>R(x+w*(i+1)/n-2.5,y,5,h,wit))+(bl?R(x,y+h*bl,w,4,wit):'');
 const haag=(x,y,w,h)=>R(x,y,w,h,beuk,9)+R(x,y,w,13,b2,7)+rep(Math.floor(w/11),i=>C(x+8+i*11,y+20+seed(i+3,Math.max(8,h-28)),3.4,i%2?b2:(d?'#5f331d':'#a65a2b')));
 const lei=(x)=>R(x-5,480,10,160,tak,3)+[486,508,530].map((y,i)=>L(`M${x-58+i*4} ${y-3}Q${x} ${y+5} ${x+58-i*4} ${y-3}`,tak,5)).join('')+rep(9,i=>L(`M${x-48+i*12} ${486}v-${9+seed(i+2,9)}`,tak,2.4));
 const kaal=(x,y,k)=>`<g transform="translate(${x} ${y}) scale(${k})">${L('M0 0C-2 -50 3 -90 0 -150',tak,7)}${L('M0 -60C-18 -84 -32 -98 -42 -126M1 -78C18 -98 30 -110 40 -140M0 -104C-12 -122 -18 -140 -22 -166M0 -112C10 -130 14 -146 18 -170',tak,3.4)}${L('M-28 -100C-40 -106 -50 -108 -60 -120M24 -112C38 -118 48 -122 56 -134M-36 -114L-34 -138M34 -126L30 -150M0 -150L-6 -178M0 -150L8 -176',tak,1.8)}</g>`;
 return {kaal,haag,gr,svg:""
 // garagevleugel: gevel, nok en goot recht van voren; het hoofddak loopt naar verdwijnpunt (319, 560)
 +R(362,526,380,114,st)+steen(362,526,380,114)+R(362,622,380,18,pl)
 +P('M411 640V562Q480 520 550 562V640Z',wit)+rep(5,i=>L(`M413 ${568+i*15}H548`,d?'#a4a7ad':'#d9dbd8',2))
 +R(586,538,70,102,wit)+R(591,544,11,90,gl)+R(640,544,11,90,gl)+R(606,544,30,92,d?'#dcdee0':'#ffffff')+[552,580,608].map(y=>R(610,y,9,20,gl)+R(623,y,9,20,gl)).join('')+`<circle cx="621" cy="566" r="9" fill="none" stroke="${d?'#6d5a3a':'#8a6b3c'}" stroke-width="5"></circle>`
 +`<clipPath id="gdak"><path d="M508 302H728L668 522H338Z"></path></clipPath>`+P('M508 302H728L668 522H338Z',dak)+`<g clip-path="url(#gdak)">${rep(13,i=>L(`M330 ${318+i*16}H740`,dl,2.4))}</g>`+L('M508 302L338 522',dl,7)+L('M508 302H714',dl,7)
 // linkerwang van de dakkapel
 +P('M530 402L508 420L530 464Z',dk)
 +R(528,398,84,66,wit)+raam(543,412,54,40,2,0)+P('M506 386H630V402H506Z',wit)+R(506,402,124,4,'#000',0,'opacity=".25"')
 // voorgevel met puntdak: symmetrisch om x = 916, de ramen dus ook
 +P('M916 188L742 506V640H1086V506Z',st)+`<clipPath id="gev"><path d="M916 188L742 506V640H1086V506Z"></path></clipPath><g clip-path="url(#gev)">${steen(740,190,350,450)}</g>`+R(742,622,344,18,pl)
 +`<clipPath id="hdak"><path d="M916 168L712 302L652 516L742 504Z"></path></clipPath>`+P('M916 168L712 302L652 516L742 504Z',dk)+`<g clip-path="url(#hdak)">${rep(15,i=>{const t=(i+1)/16;return L(`M${916-174*t} ${168+336*t}L319 560`,dl,2.2)})}</g>`+L('M916 170L712 303',dl,7)+R(708,402,9,40,d?'#15191e':'#33393f',2)
 +L('M916 172L1102 508',dk,16)+L('M916 188L746 502',wit,15)+L('M916 188L1086 502',wit,15)
 +P('M664 526L742 514V640H664Z','#000','opacity=".16"')
 +R(336,518,320,15,wit)+P('M650 512L772 500V514L650 528Z',wit)+R(1056,502,50,14,wit)
 +R(398,533,6,107,d?'#7b838b':'#a9b1b7')+R(728,514,6,126,d?'#7b838b':'#a9b1b7')
 +raam(910,284,12,50,1,0)+raam(840,402,58,54)+raam(934,402,58,54)+raam(992,540,32,74,1)
 +R(786,530,154,98,wit)+raam(800,540,128,74,4,.24)+R(768,516,200,15,wit)+R(768,531,200,4,'#000',0,'opacity=".25"')
 +R(1040,528,52,112,gr,14)+[540,560,582,604].map((y,i)=>C(1050+(i%2)*28,y,14,d?'#2f5a48':'#6b9a5c')).join('')
}}

// -- tekening (d: donker) ---------------------------------------------------

function teken(d) {const h=huis(d);return `<defs>${grad('lak',d?'#5377ad':'#46689c',d?'#1a2d50':'#14243f')}${grad('glas',d?'#1d3a44':'#4b5f6a',d?'#0c1519':'#1b262c')}</defs>`
 +(d?stars(60,'#fff')+L('M-40 150C200 40 420 190 640 90S1000 40 1230 120','#4fd6a5',46,'opacity=".13"')+L('M-40 180C240 80 440 210 700 120S1050 80 1230 150','#59b7d6',26,'opacity=".13"'):'')
 +`<g transform="translate(162 52) scale(.75)">${P('M480 26L486 60L520 66L486 72L480 106L474 72L440 66L474 60Z','#fff')+C(480,66,30,'#fff','opacity=".2"')}</g>`
 +P('M-10 240C160 212 330 240 520 230S980 216 1190 238V300H-10Z',d?'#1a2e36':'#b9c9bd')
 +dennen([[40,80],[95,110],[150,74],[1100,96],[1134,120]],262,d?'#0d1b20':'#7d929a')+h.kaal(300,262,.75)+h.kaal(405,262,.95)
 +P('M-10 258C300 250 800 256 1190 256V540H-10Z',d?'#1a2925':'#cbd6c2')
 +E(640,250,34,22,h.gr)
 +`<g transform="translate(531 -17) scale(.42)">${h.svg}${h.haag(770,628,560,62)}</g>`
 +(d?E(792,252,50,11,'#ffd27a','opacity=".2"'):'')
 +P('M668 252H818L890 340H396L590 262Z',d?'#3d4243':'#a5a79f')+rep(5,i=>L(`M${588-i*22} ${264+i*9}H${826+i*7}`,d?'#4a5051':'#b7b8b0',2))
 +peblar(761,205,.6,d)+L('M769 235C770 256 772 268 748 268C722 268 704 262 692 246',d?'#0a0d0f':'#23292e',3.2)
 +`<g transform="translate(612 297) scale(.76)">${autoVoor(d)}</g>`}

function svg(donker) {
  const { base, sky } = donker ? DONKER : LICHT;
  // Randen: een strookje van de buitenkant uitgerekt, voor brede schermen.
  const rand = (id, x, naar) =>
    `<clipPath id="${id}"><rect x="${x}" y="-600" width="2" height="1400"></rect></clipPath>
     <g transform="translate(${naar} 0) scale(600 1)"><g clip-path="url(#${id})"><use href="#scene"></use></g></g>`;
  return `<svg aria-hidden="true" preserveAspectRatio="none">
    <defs>${grad("lucht", ...sky)}<linearGradient id="weg" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${base}" stop-opacity="0"></stop><stop offset="1" stop-color="${base}"></stop></linearGradient></defs>
    ${rand("links", 0, -1199)}${rand("rechts", BREEDTE - 2, BREEDTE - 1 - (BREEDTE - 2) * 600)}
    <mask id="midden" maskUnits="userSpaceOnUse" x="-1" y="-600" width="${BREEDTE + 2}" height="1400"><rect x="-0.5" y="-600" width="${BREEDTE + 1}" height="1400" fill="#fff"></rect></mask>
    <g mask="url(#midden)"><g id="scene">${R(-10, -600, 1200, 540, sky[0])}${R(-10, -61, 1200, 371, "url(#lucht)")}${teken(donker)}
      ${R(-10, GROND, 1200, 170, "url(#weg)")}${R(-10, 469, 1200, 331, base)}</g></g>
  </svg>`
    // Eigen voorvoegsel, zodat de id's niet botsen met die van het paneel.
    .replace(/id="/g, 'id="ag-').replace(/url\(#/g, "url(#ag-").replace(/href="#/g, 'href="#ag-');
}

const CSS = `
  :host { position: relative; background: var(--ag-basis); }
  .achtergrond { position: absolute; top: 0; left: 0; right: 0; bottom: 0; overflow: hidden; pointer-events: none; }
  .achtergrond svg { display: block; will-change: transform, opacity; }
  .kop, .tabs, .scroll { position: relative; }
  .kop { background: none; color: var(--primary-text-color); }
  .titel { font-weight: 500; }
  .tabs { background: none; border-bottom: none; }
  .tabs button, .kaart, .tegel { background: color-mix(in srgb, var(--${VOORVOEGSEL}-kaart) 94%, transparent); }
  main { padding-top: var(--ag-ruimte); }
  /* Staat op de tekening in plaats van op een kaart. */
  main > .tussenkop:first-child { color: var(--primary-text-color); }
`;

export class Achtergrond {
  // paneel: het paneel zelf, met kop, tabbladen en .scroll al in de shadow root.
  constructor(paneel) {
    this._paneel = paneel;
    const root = paneel.shadowRoot;
    this._scroll = root.querySelector(".scroll");
    const stijl = document.createElement("style");
    stijl.textContent = CSS;
    this._vak = document.createElement("div");
    this._vak.className = "achtergrond";
    root.querySelector(".kop").before(stijl, this._vak);
    this._scroll.addEventListener("scroll", () => this._schuif(), { passive: true });
    new ResizeObserver(() => this._maat()).observe(this._scroll);
  }

  zetDonker(donker) {
    if (donker === this._donker) return;
    this._donker = donker;
    this._paneel.style.setProperty("--ag-basis", (donker ? DONKER : LICHT).base);
    this._vak.innerHTML = svg(donker);
    this._svg = this._vak.firstElementChild;
    this._maat();
  }

  _maat() {
    const breedte = this._vak.clientWidth;
    const hoogte = this._vak.clientHeight;
    if (!this._svg || !breedte || !hoogte) return;
    // Telefoon: 540 van de 1180 in beeld. Heel breed: iets groter. Laag scherm
    // (telefoon liggend): kleiner, zodat de kaarten in beeld blijven.
    const schaal = Math.min(
      breedte < 540 ? breedte / 540 : Math.min(1.25, Math.max(1, breedte / 1400)),
      Math.max(0.4, hoogte / 750),
    );
    const beeld = breedte / schaal;
    const links = beeld >= BREEDTE
      ? (BREEDTE - beeld) / 2
      : FOCUS * Math.min(1, (BREEDTE - beeld) / (BREEDTE - 540));
    const ruimte = Math.round(ZICHTBAAR * schaal);
    this._ruimte = ruimte;
    const grond = this._scroll.offsetTop + ruimte - 4 * schaal;
    const totaal = grond + 170 * schaal;
    this._svg.setAttribute("width", breedte);
    this._svg.setAttribute("height", totaal);
    this._svg.setAttribute("viewBox", `${links} ${GROND - grond / schaal} ${beeld} ${totaal / schaal}`);
    this._paneel.style.setProperty("--ag-ruimte", `${ruimte}px`);
    this._schuif();
  }

  _schuif() {
    if (!this._svg) return;
    const y = Math.max(0, this._scroll.scrollTop);
    this._svg.style.transform = `translateY(${-y}px)`;
    // Vervaagt onderweg, zodat de titel en losse tekst leesbaar blijven.
    this._svg.style.opacity = Math.max(0, 1 - y / (0.6 * this._ruimte)).toFixed(3);
  }
}
