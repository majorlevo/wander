"use strict";
// Wander: a felület. Nincs build, nincs CDN, nincs beágyazott script. A szolgáltatás szövege MINDIG textContent-tel (h() szövegcsomópont) kerül az oldalra.
const NAPN = ["vasárnap", "hétfő", "kedd", "szerda", "csütörtök", "péntek", "szombat"];
const HO = ["", "jan.", "febr.", "márc.", "ápr.", "máj.", "jún.", "júl.", "aug.", "szept.", "okt.", "nov.", "dec."];
const HON = ["", "januárban", "februárban", "márciusban", "áprilisban", "májusban", "júniusban", "júliusban", "augusztusban", "szeptemberben", "októberben", "novemberben", "decemberben"];
const RESZ = [["ut", "Utazás"], ["szallas", "Szállás"], ["napok", "Napok"], ["etel", "Étel"], ["herceg", "Herceg"], ["csomag", "Csomag"]];
const $ = s => document.querySelector(s);

// ---- kis DOM-építő: a szöveg mindig szövegcsomópont, a link csak https
function h(tag, at, ...ch) {
  const e = document.createElement(tag);
  let ertek;
  for (const [k, v] of Object.entries(at || {})) {
    if (v == null || v === false || k === "style") continue; // beágyazott stílus nincs: a CSP tiltja
    if (k === "class") e.className = v;
    else if (k.startsWith("on") && typeof v === "function") e[k] = v;
    else if (k === "value") ertek = v;
    else if (k === "checked" || k === "disabled" || k === "selected" || k === "hidden" || k === "open") e[k] = true;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of ch.flat(9)) { if (c == null || c === false) continue; e.append(c.nodeType ? c : document.createTextNode(String(c))); }
  if (ertek !== undefined) e.value = ertek;
  return e;
}
const kulso = (url, szoveg, cls) => (typeof url === "string" && url.startsWith("https://")) ?
  h("a", { class: cls || "gomb", href: url, target: "_blank", rel: "noopener noreferrer" }, szoveg, " ↗") : null;

// a távoli címről megnyitott app a másik szolgáltatásnak is a távoli címét használja
const itthonVagyTavol = (otthon, tavol) => { try { return tavol && new URL(tavol).hostname === location.hostname ? tavol : otthon; } catch (e) { return otthon; } };

// ---- dátum, szám
const dd = s => new Date(+s.slice(0, 4), +s.slice(5, 7) - 1, +s.slice(8, 10));
const ho = s => +s.slice(5, 7), nap = s => +s.slice(8, 10), ora = s => s.slice(11, 16);
const datS = s => `${HO[ho(s)]} ${nap(s)}. ${NAPN[dd(s).getDay()]}`;
const tart = (a, b) => `${HO[ho(a)]} ${nap(a)}–${ho(a) === ho(b) ? "" : HO[ho(b)] + " "}${nap(b)}.`;
const napok2 = (a, b) => `${NAPN[dd(a).getDay()]}–${NAPN[dd(b).getDay()]}`;
const ft = n => Math.round(n).toLocaleString("hu-HU") + " Ft";
const lek = ts => { const d = new Date(ts); return isNaN(d) ? "" : "lekérve " + d.toLocaleString("hu-HU", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); };
const mentIdo = ts => { const d = new Date(ts); return isNaN(d) ? "" : d.toLocaleString("hu-HU", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }); };
const napokKozott = (a, b) => { const l = []; for (let d = dd(a); d <= dd(b); d = new Date(d.getFullYear(), d.getMonth(), d.getDate() + 1)) l.push(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`); return l; };
const maVan = u => !!(u.kezdet && u.veg) && (d => u.kezdet <= d && d <= u.veg)(helyiMost(u.zona).slice(0, 10));
const helyiMost = zona => new Intl.DateTimeFormat("sv-SE", { timeZone: zona, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(new Date()).replace(" ", "T");

// ---- állapot (sessionStorage: frissítés után ugyanott; beírt adat nem vész el), előzmény (vissza-gesztus)
const SZURO = { ho: 0, max: 30000, fok: 0, ej: 0, rend: "arany" };
const ALAP = { fsz: "", fj: null, indult: false, lap: "fo", ful: "ut", ut: null, megallo: null, kr: null, kk: "", koda: "repulo", kkozte: "fold", khaza: "repulo", kho: "", kjav: null, sza: {}, tempo: null, kikUt: null, utasok: null, varos: "", szl: "", szar: "", szn: "", szc: "", fn: "", fd: "", fk: "15:00", fv: "17:00", vn: "", vk: "", vh: "", vszn: "", vszar: "", ukor: "", unev: "", uge: false, uemp: "kozepes", ido1: "", ido2: "", szn2: 20, szh: 1, szk: 1, idonap: false, tol: "", ig: "", ...SZURO };
let A = { ...ALAP };
try { A = { ...ALAP, ...JSON.parse(sessionStorage.wander || "{}") }; } catch (e) { /* üres */ }
const ment = () => { try { sessionStorage.wander = JSON.stringify(A); } catch (e) { /* tele */ } };
const HELY = () => ({ lap: A.lap, ful: A.ful, ut: A.ut, megallo: A.megallo, kikUt: A.kikUt, tol: A.tol, ig: A.ig });
// friss betöltés egy mentett belső lapon: a kezdőlap kerül alá, hogy a ← ne az appból lépjen ki
if (A.lap !== "fo" && !history.state) { history.replaceState({ ...HELY(), lap: "fo" }, ""); history.pushState(HELY(), ""); }
else history.replaceState(HELY(), "");
addEventListener("popstate", e => { Object.assign(A, e.state || { lap: "fo" }); HIBA = null; rajz(); scrollTo(0, 0); });
function menj(lap, p) {
  if (p && p.ut !== undefined && p.ut !== A.ut) { A.tempo = null; A.megallo = null; }
  Object.assign(A, { lap }, p || {});
  HIBA = null;
  history.pushState(HELY(), "");
  rajz(); scrollTo(0, 0); $("#cim").focus({ preventScroll: true });
}
$("#vissza").onclick = () => history.back();
$("#kik").onclick = () => menj("kik", { kikUt: A.lap === "ut" ? A.ut : null });

// ---- hálózat és gyorsítótár
let HIBA = null, OFFLINE = null;
const D = {};
async function api(m, u, b) {
  let r;
  try {
    r = await fetch(u, { method: m, cache: "no-store", headers: m === "POST" ? { "Content-Type": "application/json" } : {}, body: m === "POST" ? JSON.stringify(b || {}) : undefined });
  } catch (e) { throw new Error("Nincs kapcsolat a szerverrel."); }
  let j = null;
  try { j = await r.json(); } catch (e) { /* nem JSON */ }
  if (!r.ok) throw new Error((j && j.hiba) || `Hiba (${r.status}).`);
  const mentett = r.headers.get("X-Wander-Mentett");
  if (m === "GET") OFFLINE = mentett || null; // a szerviz-worker adta mentett választ jelzi
  return j;
}
function kell(kulcs, url) {
  const x = D[kulcs];
  if (x) return x;
  D[kulcs] = { toltes: true, kulcs };
  api("GET", url).then(a => { D[kulcs] = { adat: a }; }).catch(e => { D[kulcs] = { hiba: e.message, kulcs, url }; }).finally(rajz);
  return D[kulcs];
}
const tolt = (x, fn) => x.toltes ? [h("p", { class: "m", role: "status" }, "Betöltés…", /^(napok|ma|etel|herceg):/.test(x.kulcs || "") ? h("span", null, h("br"), "Egy új városnál az első alkalom akár egy percig is tarthat: most gyűjti össze a helyeket, a nyitvatartást és a menetrendet. Utána azonnali.") : null)] : x.hiba ? [hibaNode(x)] : fn(x.adat);
const hibaNode = x => h("div", { class: "kartya" }, h("p", { role: "alert" }, x.hiba), h("button", { class: "gomb fo", onclick: () => { delete D[x.kulcs]; rajz(); } }, "Újra"));
const hang = sz => { $("#hang").textContent = ""; setTimeout(() => { $("#hang").textContent = sz; }, 30); };
async function muvelet(fn) {
  HIBA = null;
  try { return await fn(); } catch (e) { HIBA = e.message; rajz(); scrollTo(0, 0); return null; }
}
const elfelejt = id => { for (const k of Object.keys(D)) if (k.startsWith(`napok:${id}:`) || k === `ma:${id}`) delete D[k]; };
// körútnál a megálló is a kulcs és a kérés része
const mk = u => u.megallo ? ":" + u.megallo : "", mq = u => u.megallo ? "m=" + u.megallo : "";
const utasIdk = () => { const sz = D.szemelyek && D.szemelyek.adat ? D.szemelyek.adat.szemelyek.map(s => s.id) : []; return A.utasok ? A.utasok.filter(i => sz.includes(i)) : sz; };

// ---- közös elemek
const HASZNOS = () => h("details", null, h("summary", null, "Mi az a hasznos óra?"), h("p", { class: "m" }, "Amennyit ténylegesen a városban tölthetsz: a 8 és 22 óra közti idő, az érkezés utáni első és a hazaindulás előtti két óra nélkül. A legjobb arány: a legtöbb hasznos óra az árért."));
const gmJel = g => h("div", { class: "gm" }, h("p", null, h("b", null, `${g.szint}. szint a ${g.szint_max}-ből`), " · ", g.jelentes), h("p", { class: "w" }, "⚠ ", g.figyelmeztetes));
const TIPUS = { restaurant: "étterem", cafe: "kávézó", bakery: "pékség", fast_food: "gyorsétterem", bar: "bár", pub: "kocsma", ice_cream: "fagylaltozó", confectionery: "cukrászda", pastry: "cukrászda", deli: "csemegebolt", food_court: "ételudvar", supermarket: "szupermarket" };
const tiz = n => n == null ? "?" : Number(n).toLocaleString("hu-HU", { maximumFractionDigits: 1 }), szam = n => Number(n || 0).toLocaleString("hu-HU");
const mezo = (cimke, input) => h("label", { class: "mezo" }, h("span", null, cimke), input);
const valasztoMezo = (id, cimke, lista, ertek, onch) => mezo(cimke, h("select", { id, onchange: ev => onch(ev.target.value) }, lista.map(([v, t]) => h("option", { value: v, selected: String(v) === String(ertek) }, t))));
const chip = (k, v, n) => h("button", { class: "chip", "aria-pressed": String(A[k] === v), onclick: () => { A[k] = v; rajz(); } }, n);
// névvel és várossal a hely adatlapja nyílik meg; város nélkül marad a koordináta
const terkep = (nev, lat, lon, varos) => kulso(`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(varos ? nev.replace(/ \(Kis herceg\)$/, "") + ", " + varos : lat != null ? lat + "," + lon : nev)}`, "Térkép");
const figy = (...sz) => h("div", { class: "figy" }, ...sz);

const hivas = t => t ? h("a", { class: "gomb", href: "tel:" + t.replace(/[^+0-9]/g, "") }, "Hívás") : null;
const helyLinkek = e => [e.weboldal ? kulso(e.weboldal, "Weboldal") : null, hivas(e.telefon), e.belepo ? h("span", { class: "m" }, "Belépő: " + e.belepo) : null];

// ---- ajtótól ajtóig (a ráhagyások egyezzenek az utvonal.py állandóival)
const idotart = p => p < 60 ? `${p} p` : `${Math.floor(p / 60)} ó${p % 60 ? ` ${p % 60} p` : ""}`;
const HOGYAN_UT = () => h("details", null, h("summary", null, "Hogyan számoljuk az utat?"),
  h("p", { class: "m" }, "Ajtótól ajtóig: Budapest belvárosától (Deák tér) a célváros központjáig. A reptéren indulás előtt 2 órával, leszállás után 30 perc a kijutás."),
  h("p", { class: "m" }, "A földi szakasz jellemző menetidő: egy átlagos szerda leggyorsabb útja, várakozás nélkül. Egyes reptéri buszok hiányozhatnak az adatból. A vonat- és buszjegy árát nem ismerjük, nincs benne az árakban."),
  h("p", { class: "m" }, "A vonatos változatnál indulás 8:00-kor, hazaérés 22:00-ig. Menetrend: Transitous."), h("p", null, kulso("https://transitous.org/sources/", "A menetrendek forrásai")));
function utSor(u) {
  const x = u.ut_ido;
  if (!x) return null;
  const ido = x.oda != null ? `ajtótól ajtóig ${idotart(x.oda)}${x.vissza != null && Math.abs(x.vissza - x.oda) >= 30 ? `, vissza ${idotart(x.vissza)}` : ""}` : x.vissza != null ? `hazaút ajtótól ajtóig ${idotart(x.vissza)}` : null;
  const tovabb = x.tovabb.length ? "innen még: " + x.tovabb.map(t => `${t.varos} ${idotart(t.perc)}`).join(", ") : null;
  return h("span", { class: "utsor" }, [ido, tovabb].filter(Boolean).join(" · "), x.keso ? " · késői érkezés: nézd meg az utolsó járatot" : "");
}
function valtozatKartya(v, varos) {
  const cim = v.mod === "repulo" ? `Közvetlen repülő${v.repter_varos !== varos ? ` (${v.repter_varos})` : ""}` : v.mod === "repulo_fold" ? `Repülő: ${v.repter_varos}, onnan vonat vagy busz` : "Csak vonat vagy busz";
  const ar = v.mod === "fold" ? "vonatjegy: ára nem ismert" : `${ft(v.ar)}/fő${v.vonatjegy ? " + vonatjegy (ára nem ismert)" : ""}`;
  const irany = v.oda != null && v.vissza != null ? (v.oda === v.vissza ? `${idotart(v.oda)} egy irányban` : `oda ${idotart(v.oda)}, vissza ${idotart(v.vissza)}`) : "az út ideje még nem ismert";
  return h("div", { class: "kartya valtozat" },
    h("p", null, h("b", null, cim)),
    h("p", null, irany, v.ora != null ? ` · ${v.ora} óra a városban (8–22 között)` : ""),
    h("p", null, ar),
    v.foldi_leiras ? h("p", { class: "m" }, `${v.mod === "fold" ? "Budapestről" : "A reptérről"} ${idotart(v.foldi_perc)}: ${v.foldi_leiras}. Jellemző menetidő, ${lek(v.menetido_lekerve)}.`) : null,
    v.oi ? h("p", { class: "m" }, `${tart(v.oi, v.vi)} · ${v.ejszaka} éj${v.lekerve ? ` · a repülőjegy ${lek(v.lekerve)}` : ""}`) : null,
    v.keso ? h("p", { class: "figy" }, v.utolso_indul ? `Késői érkezés. A lekérdezett napon ${v.utolso_indul}-kor még indul járat, foglalás előtt ellenőrizd.` : "Késői érkezés: nézd meg az utolsó járatot.") : null);
}
function hogyanLista(a, kulcs) {
  return [
    a.uzenet ? figy(a.uzenet) : null,
    a.valtozatok.length ? a.valtozatok.map(v => valtozatKartya(v, a.varos)) : h("p", { class: "m" }, "Erre a városra még nincs összevethető adat."),
    a.hianyzik ? [h("p", { class: "m" }, "Néhány menetidő még hiányzik, ez a lista nem teljes."), h("div", { class: "sor" }, h("button", { class: "gomb", onclick: () => { delete D[kulcs]; rajz(); } }, "Folytatom a lekérést"))] : null,
    HOGYAN_UT()];
}
function foldonLista(lista) {
  if (!lista || !lista.length) return null;
  return h("details", null, h("summary", null, `Repülő nélkül Budapestről (${lista.length} város)`),
    h("p", { class: "m" }, "Jellemző menetidő vonattal vagy busszal. A jegy ára nem ismert."),
    lista.map(x => h("button", { class: "belepo", onclick: () => menj("tudom", { varos: x.iata }) }, h("b", null, `${x.varos} · ${idotart(x.perc)}`), h("span", { class: "m" }, x.leiras))));
}
function jegy(u, plusz) {
  const fok = u.fok == null ? "" : ` · ${HON[ho(u.oi)]} nappal ${u.fok} °C`;
  const herceg = u.herceg && u.herceg.length ? h("span", null, h("br"), h("span", { "aria-hidden": "true" }, "🌹"), " Helyi Kis herceg: ", u.herceg.map(x => x.magyar + (x.birtoklas === "megvan" ? " (megvan)" : x.birtoklas === "hianyzik" ? " (hiányzik)" : "")).join(", ")) : null;
  const oraSor = u.ora == null ? h("span", null, h("br"), u.ora_min ? `legalább ${u.ora_min} hasznos óra, pontos idő a kiválasztáskor` : "pontos idő a kiválasztáskor") : h("span", null, h("br"), `${Math.round(u.ora)} hasznos óra`);
  return h("button", { class: "jegy", onclick: () => ujUt({ ajanlat: { cel: u.cel, oi: u.oi, vi: u.vi }, elonezet: true }) },
    h("span", null, h("b", null, u.varos), `${tart(u.oi, u.vi)} · ${u.ejszaka} éj`, h("br"), h("span", { class: "m" }, napok2(u.oi, u.vi), oraSor, fok, herceg), utSor(u)),
    h("span", { class: "ar" }, h("b", null, u.ar == null ? "ár ismeretlen" : ft(u.ar)), h("span", { class: "m" }, plusz || "oda-vissza/fő"), h("span", { class: "m" }, lek(u.lekerve))));
}
async function ujUt(adat) {
  const r = await muvelet(() => api("POST", "/api/ut", { ...adat, utasok: utasIdk() }));
  if (!r) return;
  D["ut:" + r.id] = { adat: r }; delete D.utak;
  menj("ut", { ut: r.id, ful: "ut", szl: "", szar: "", szn: "", szc: "" });
}
// az előnézetből mentett út lett (a szerver az első választáskor menti)
const mentve = id => { const x = D["ut:" + id]; if (x && x.adat) x.adat.elonezet = false; delete D.utak; };
async function utMent(id) {
  const r = await muvelet(() => api("POST", `/api/ut/${id}/ment`));
  if (r) { D["ut:" + id] = { adat: r }; delete D.utak; hang("Elmentettem az utaid közé."); rajz(); }
}
async function utElteszem(id) {
  if (!await muvelet(() => api("POST", `/api/ut/${id}/archival`))) return;
  delete D["ut:" + id]; delete D.utak;
  Object.assign(A, { lap: "fo", ut: null }); history.replaceState(HELY(), "");
  rajz(); scrollTo(0, 0); hang("Eltettem. Az Eltett utak között visszahozhatod.");
}
// megosztás és naptár: csak koppintásra, a telefon saját ablakával
const megoszt = (cim, szoveg) => navigator.share ? h("button", { class: "gomb megoszt", onclick: () => { navigator.share({ title: cim, text: szoveg }).catch(() => { /* bezárta: nem hiba */ }); } }, "Megosztás") : null;
const naptarba = url => h("a", { class: "gomb naptar", href: url, download: "" }, "Naptárba");

// ---- szabadság
const SZAB = "wander-szabadnap";
const szabadNap = () => { let n; try { n = Number(localStorage.getItem(SZAB)); } catch (e) { n = 0; } return Number.isInteger(n) && n >= 1 && n <= 40 ? n : A.szn2; };
const szabadNapMent = n => { A.szn2 = n; try { localStorage.setItem(SZAB, String(n)); } catch (e) { /* tele */ } };
const ORSZAG = { DE: "Németország", AT: "Ausztria", FR: "Franciaország", NL: "Hollandia", BE: "Belgium", CH: "Svájc", CZ: "Csehország", SK: "Szlovákia", LU: "Luxemburg", PT: "Portugália", PL: "Lengyelország", IT: "olasz", ES: "spanyol", HR: "horvát", SI: "szlovén", HU: "magyar" };
const TOMEG = { csendes: "Csendes: alig van európai iskolai szünet.", "közepes": "Közepes: több országban iskolai szünet van.", tele: "Tele: sok országban iskolai szünet van.", "nincs adat": "A tömegről nincs elég adat." };
const nagyNap = (s, ev) => `${+s.slice(0, 4) !== ev ? s.slice(0, 4) + ". " : ""}${HO[ho(s)]} ${nap(s)}. ${NAPN[dd(s).getDay()]}`;
function idoszakKartya(p, ev) {
  const t = p.tomeg, a = p.ajanlat;
  return h("div", { class: "kartya idoszak" },
    h("p", null, h("b", null, `${nagyNap(p.kezdet, ev)} – ${nagyNap(p.veg, ev)}`)),
    h("p", null, `${p.kivett.length} szabadnapból ${p.osszes} nap pihenés`),
    h("p", { class: "m" }, "Ezt kell kivenni: " + p.kivett.map(d => nagyNap(d, ev)).join(", ") + "."),
    p.unnepek.length ? h("p", { class: "m" }, "Benne van: " + p.unnepek.join(", ") + ".") : null,
    h("p", { class: t.fokozat === "tele" ? "figy" : t.fokozat === "csendes" ? "ok" : "m" }, TOMEG[t.fokozat]),
    t.hianyzo.length > 1 ? h("p", { class: "m" }, "Erre az időre nem tudunk semmit innen: " + t.hianyzo.map(c => ORSZAG[c] || c).join(", ") + ".") : null,
    a ? h("p", { class: "m" }, `Ismert ajánlat: ${a.varos}, ${tart(a.oi, a.vi)}, ${ft(a.ar)}/fő (${lek(a.lekerve)}).`) : null,
    h("div", { class: "sor" }, h("button", { class: "gomb utak", onclick: () => menj("hova", { ...SZURO, max: 60000, tol: p.kezdet, ig: p.veg }) }, "Utak erre az időre"),
      naptarba(`/api/szabadsag/naptar.ics?${new URLSearchParams({ kezdet: p.kezdet, veg: p.veg, kivett: p.kivett.join(",") })}`),
      megoszt("Szabadság", `Szabadság: ${p.kezdet} – ${p.veg}, ${p.osszes} nap pihenés. Ki kell venni: ${p.kivett.join(", ")}.`)));
}
function szabadTartalom(a) {
  return [
    a.munkarend_megjelent ? null : figy(`A ${a.ev}-es munkarend még nem jelent meg. Ha a rendelet napokat helyez át, a dátumok változhatnak.`),
    a.bizonytalan.length ? figy("Ellenőrizendő, addig munkanapnak vesszük: " + a.bizonytalan.map(d => nagyNap(d, a.ev)).join(", ") + ".") : null,
    h("h3", null, "Az évi terved"),
    a.terv.length ? h("p", null, `${a.felhasznalt} szabadnapból összesen ${a.pihenonap} nap pihenés, ${a.terv.length} alkalommal.`) : h("p", { class: "m" }, "Erre az évre már nincs mit ajánlani."),
    a.terv.length && a.hosszu_kapott < a.hosszu ? figy("Ennyi szabadnapból nem fér ki az összes kért hosszabb út.") : null,
    a.terv.length && a.maradek > 0 ? h("p", { class: "m" }, `${a.maradek} napod marad szabadon, ezeket oszd be kedved szerint. Ünnep nélkül nem adnak hosszabb pihenést, mint amennyit kiveszel.`) : null,
    a.terv.map(p => idoszakKartya(p, a.ev)),
    h("h3", null, "A legjobb hídnapok"), h("p", { class: "m" }, "Ahol a legkevesebb szabadnapból a legtöbb pihenés jön ki (1–10 napra)."),
    a.idoszakok.map(p => idoszakKartya(p, a.ev)),
    h("p", { class: "m" }, `Az iskolai szünetekből becsüljük, mikor van tele Európa. Olasz, spanyol, horvát, szlovén és magyar szünetadat nincs, a lengyelből csak a téli ismert. A két út között legalább három hetet hagyunk. Az árak nem számítanak a sorrendbe.`),
    h("p", { class: "m" }, `Iskolai szünetek: OpenHolidays API, ${a.forras.licenc} licenc (lekérve: ${a.forras.lekerve}). Ünnepek: a munka törvénykönyve.`),
    h("p", null, kulso("https://www.openholidaysapi.org", "OpenHolidays"), " ", kulso("https://opendatacommons.org/licenses/odbl/1-0/", "ODbL licenc"))];
}

const teendok = u => u.teendok && u.teendok.length ? h("details", { id: "teendok" }, h("summary", null, `Indulás előtt (${u.teendok.length})`),
  u.teendok.map(t => h("p", null, h("b", null, datS(t.nap)), " · ", t.cim))) : null;
function feliratkozas() {
  const x = kell("naptar", "/api/naptar");
  if (x.toltes || x.hiba || x.adat.rejtett) return null;
  const cim = location.host + x.adat.ut;
  return h("details", { id: "feliratkozas" }, h("summary", null, "Utak a telefon naptárában"),
    h("p", { class: "m" }, "Egyszer kell beállítani; a „Megyünk” jelölésű utak maguktól frissülnek. Ezt a címet ne add tovább."),
    h("div", { class: "sor" }, h("a", { class: "gomb fo", href: (location.protocol === "https:" ? "webcal://" : "http://") + cim }, "Feliratkozom"),
      h("button", { class: "gomb", onclick: () => { navigator.clipboard && navigator.clipboard.writeText(location.protocol + "//" + cim).then(() => hang("Kimásoltam.")); } }, "Cím másolása")));
}
// „Megyünk”: innentől a többi app (teendők, TV) is tud az útról
const megyunkSor = u => u.elonezet ? null : h("div", { class: "sor" },
  h("button", { class: "gomb " + (u.megyunk ? "" : "fo"), id: "megyunk", "aria-pressed": String(!!u.megyunk), onclick: async () => { if (await valaszt({ ...u, megallo: null }, "megyunk", !u.megyunk)) hang(u.megyunk ? "Visszavontam." : "Megjelöltem: megyünk."); } }, u.megyunk ? "✓ Megyünk" : "Megyünk"),
  u.megyunk ? h("span", { class: "m" }, "A teendők és a TV is tud róla.") : null);
function foglalasAdatok(u) {
  if (u.elonezet) return null;
  const x = kell("fadat:" + u.id, `/api/ut/${u.id}/foglalas`);
  if (x.toltes || x.hiba) return null;
  const d = x.adat;
  if (d.rejtett) return d.db ? h("p", { class: "m", id: "frejtett" }, "A foglalási szám és a nyitókód csak a saját, azonosított telefonon látszik. ",
    h("a", { href: "/azonosit/indit?vissza=%2F" }, "Ki vagy?")) : null;
  return d.adatok.length ? h("details", { id: "fadat" }, h("summary", null, "Foglalási adatok"),
    d.adatok.map(a => h("p", null, h("b", null, a.nev), a.kod ? [h("br"), `Foglalási szám: ${a.kod}`] : null, a.ajtokod ? [h("br"), `Nyitókód: ${a.ajtokod}`] : null, a.cim ? [h("br"), a.cim] : null))) : null;
}

// ---- foglalás beillesztése: előbb megmutatja, mit talált; menteni csak jóváhagyás után ment
const pdfBase64 = f => new Promise((ok, nem) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1]); r.onerror = nem; r.readAsDataURL(f); });
function foglalasUrlap() {
  const hely = h("p", { class: "hiba", id: "fgh", role: "alert" });
  const olvas = async adat => {
    hely.textContent = "Olvasom…";
    const r = await muvelet(async () => { try { return await api("POST", "/api/foglalas/olvas", adat); } catch (e) { hely.textContent = e.message; return null; } });
    if (r) { A.fj = r; rajz(); }
  };
  const t = A.fj;
  if (!t) return [h("p", null, "Illeszd be a visszaigazolást (repülő, vonat, szállás), vagy töltsd fel a PDF-et. A fájl nem marad meg."),
    mezo("A visszaigazolás szövege", h("textarea", { id: "fsz", rows: 5, value: A.fsz, oninput: ev => { A.fsz = ev.target.value; ment(); } })),
    h("div", { class: "sor" }, h("button", { class: "gomb fo", id: "folvas", onclick: () => olvas({ szoveg: A.fsz }) }, "Beolvasom"),
      mezo("vagy PDF", h("input", { id: "fpdf", type: "file", accept: "application/pdf", onchange: async ev => { const f = ev.target.files[0]; if (!f) return; if (f.size > 4 * 1024 * 1024) { hely.textContent = "Legfeljebb 4 MB-os PDF-et tölts fel."; return; } olvas({ pdf: await pdfBase64(f) }); } }))), hely];
  const napMezo = (m, kulcs, cimke) => mezo(cimke, h("input", { type: "date", value: m[kulcs] || "", onchange: ev => { m[kulcs] = ev.target.value; ment(); } }));
  return [h("div", { class: "kartya", id: "fjavaslat" }, h("p", null, h("b", null, "Ezt találtam benne")),
    t.labak.map(l => h("p", { class: "m" }, `${JEL[l.mod] || "→"} ${l.honnan_nev} → ${l.hova_nev}, ${datS(l.nap)}${l.oi ? `, ${ora(l.oi)}` : ""}${l.oe ? `–${ora(l.oe)}` : ""}${l.jarat ? ` · ${l.jarat}` : ""}`)),
    t.szallasok.map(s => h("p", { class: "m" }, `Szállás: ${s.nev || "név nélkül"}, ${tartD(s.tol, s.ig)}${s.ar ? ` · ${ft(s.ar)}` : s.ar_idegen ? ` · ${s.ar_idegen} (a forint-árat te add meg)` : ""}${s.ajtokod ? " · nyitókód megvan" : ""}`)),
    t.foglalasszam ? h("p", { class: "m" }, `Foglalási szám: ${t.foglalasszam}`) : null,
    t.hianyzik.length ? figy(`Hiányzik: ${t.hianyzik.join(", ")}. Egészítsd ki itt.`) : null,
    tolt(kell("varosok", "/api/varosok"), a => t.megallok.map(m => h("div", { class: "ketto" },
      valasztoMezo("fv-" + m.tol, "Város", [["", "Válassz…"], ...a.varosok.map(x => [x.iata, x.nev])], m.cel || "", x => { m.cel = x; ment(); }),
      napMezo(m, "tol", "Érkezés"), napMezo(m, "ig", "Továbbindulás")))),
    h("div", { class: "sor" }, h("button", { class: "gomb fo", id: "fment", onclick: async () => {
      const r = await muvelet(() => api("POST", "/api/foglalas/ment", { ...t, utasok: utasIdk() }));
      if (r) { D["ut:" + r.id] = { adat: r }; delete D.utak; delete D["fadat:" + r.id]; A.fj = null; A.fsz = ""; menj("ut", { ut: r.id, ful: "ut" }); }
    } }, "Jó, mentsd el"), h("button", { class: "gomb", onclick: () => { A.fj = null; rajz(); } }, "Mégse")))];
}

// ---- kaland: magától ajánlott többvárosos repülős lánc
function kalandKartya() {
  const x = kell("kaland", "/api/kaland");
  if (x.toltes || x.hiba) return null;
  const a = x.adat.ajanlat, b = x.adat.beallitas;
  const uj = r => { D.kaland = { adat: r }; rajz(); };
  const szam = (kulcs, cimke, lista) => valasztoMezo("kal-" + kulcs, cimke, lista, b[kulcs], async v => { const r = await muvelet(() => api("POST", "/api/kaland/beallitas", { [kulcs]: +v })); if (r) uj(r); });
  const ejek = [1, 2, 3, 4, 5, 6, 7].map(n => [n, n]);
  return [h("h3", null, "Kaland"),
    a ? h("div", { class: "kartya kaland" },
      h("p", null, h("b", null, a.cim)),
      h("p", null, `${tartD(a.kezdet, a.veg)} · ${a.ejszaka} éj · repülők ${ft(a.ar)}/fő`),
      a.labak.map(l => h("p", { class: "m" }, `✈ ${l.honnan_nev} → ${l.hova_nev}, ${datS(l.nap)} · ${ft(l.ar)} (${lek(l.lekerve)})`, l.megj ? [h("br"), l.megj] : null, " ", h("a", { href: l.link, target: "_blank", rel: "noopener noreferrer" }, "Foglalás ↗"))),
      h("p", { class: "m" }, a.kockazat),
      h("div", { class: "sor" }, h("button", { class: "gomb fo", id: "kal-kerem", onclick: async () => {
        const r = await muvelet(() => api("POST", "/api/kaland/kerem", { id: a.id, utasok: utasIdk() }));
        if (r) { D["ut:" + r.id] = { adat: r }; delete D.utak; delete D.kaland; menj("ut", { ut: r.id, ful: "terv" }); }
      } }, "Ezt kérem"), h("button", { class: "gomb", id: "kal-mas", onclick: async () => { const r = await muvelet(() => api("POST", "/api/kaland/mas", { id: a.id })); if (r) uj(r); } }, "Mást")))
      : h("p", { class: "m" }, x.adat.uzenet),
    h("details", null, h("summary", null, "Milyen kalandot keressek?"), h("div", { class: "ketto" },
      szam("min_ej", "Legalább éj városonként", ejek), szam("max_ej", "Legfeljebb éj városonként", ejek),
      szam("max_ar", "Repülők legfeljebb (fő)", [30000, 45000, 60000, 90000, 150000].map(n => [n, ft(n)]))))];
}

// ---- lapok
const LAP = {
  fo() {
    const heti = kell("heti", "/api/hetiharom"), utak = kell("utak", "/api/utak");
    const CS = { hetvege: "Hétvége", hosszabb: "Hosszabb", meleg: "Meleg" };
    if (!A.indult && utak.adat) { // az út napjain ez nyílik meg elsőként
      A.indult = true;
      const t = utak.adat.utak.find(maVan);
      if (t) setTimeout(() => { Object.assign(A, { lap: "ma", ut: t.id }); history.pushState(HELY(), ""); rajz(); }, 0); // a ← a kezdőlapra visz
    }
    return ["Wander", [
      h("h2", null, "Mit tudsz már?"),
      h("button", { class: "belepo", onclick: () => menj("hova", { tol: "", ig: "" }) }, h("b", null, "Hova menjek?"), h("span", { class: "m" }, "Olcsó utak Budapestről, időszak és keret szerint")),
      h("button", { class: "belepo", onclick: () => menj("tudom") }, h("b", null, "Tudom, hova"), h("span", { class: "m" }, "Megkeresi, mikor érdemes menni")),
      h("button", { class: "belepo", id: "uj-korut", onclick: () => menj("korut") }, h("b", null, "Körút több városba"), h("span", { class: "m" }, "Városok sorban, a többit összerakom")),
      h("button", { class: "belepo", onclick: () => menj("van") }, h("b", null, "Már van jegyem"), h("span", { class: "m" }, "A meglévő foglalás köré tervez")),
      h("button", { class: "belepo", onclick: () => menj("szabadsag") }, h("b", null, "Mikor vegyek ki szabadságot?"), h("span", { class: "m" }, "Kevés szabadnapból hosszú pihenés")),
      ...tolt(utak, a => a.utak.length ? [h("h3", null, "Az utaid"), a.utak.map(u => h("button", { class: "belepo", onclick: () => menj("ut", { ut: u.id, ful: "ut" }) }, h("b", null, u.cim), h("span", { class: "m" }, u.kezdet && u.veg ? tart(u.kezdet + "T00:00", u.veg + "T00:00") : "")))] : []),
      utak.adat && utak.adat.eltett && utak.adat.eltett.length ? h("details", { id: "eltett" }, h("summary", null, `Eltett utak (${utak.adat.eltett.length})`),
        utak.adat.eltett.map(u => h("div", { class: "sor" }, h("span", null, h("b", null, u.cim), u.kezdet && u.veg ? ` · ${tart(u.kezdet + "T00:00", u.veg + "T00:00")}` : ""),
          h("button", { class: "gomb", "aria-label": `${u.cim} visszahozása`, onclick: async () => { const r = await muvelet(() => api("POST", `/api/ut/${u.id}/vissza`)); if (r) { D.utak = { adat: r }; delete D["ut:" + u.id]; rajz(); } } }, "Visszahozom")))) : null,
      kalandKartya(),
      h("h3", null, "A hét három útja"), h("p", { class: "m" }, "A tárolt ajánlatokból, a következő 2–12 hétből."),
      ...tolt(heti, a => a.utak.length ? a.utak.map(u => [h("p", { class: "m csoport" }, CS[u.csoport] || ""), jegy(u)]) : [h("p", { class: "m" }, "Még nincs elég tárolt ajánlat ehhez.")]),
      feliratkozas(),
      HASZNOS()]];
  },
  hova() {
    const q = new URLSearchParams({ ho: A.ho, ej: A.ej, max: A.max, fok: A.fok, rend: A.rend, ...(A.tol ? { tol: A.tol, ig: A.ig } : {}) });
    const o = kell("ot:" + q, "/api/otletek?" + q);
    const akt = [A.ho && HO[A.ho], `legfeljebb ${ft(A.max)}`, A.fok && `legalább ${A.fok} °C`, A.ej && (A.ej === 2 ? "2–3 éj" : "4+ éj"), A.rend === "kh" && "van helyi Kis herceg"].filter(Boolean);
    const szur = (k, v) => { A[k] = isNaN(v) ? v : +v; rajz(); };
    return ["Hova menjek?", [
      A.tol ? h("div", { class: "kartya", id: "ablak" }, h("p", null, "Csak ami belefér: ", h("b", null, tart(A.tol + "T00:00", A.ig + "T00:00"))),
        h("button", { class: "gomb", onclick: () => { A.tol = ""; A.ig = ""; history.replaceState(HELY(), ""); rajz(); } }, "Bármelyik időpont")) : null,
      h("div", { class: "ketto" },
        valasztoMezo("v-ho", "Mikor?", [[0, "Bármikor"], ...[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map(m => [m, HO[m]])], A.ho, v => szur("ho", v)),
        valasztoMezo("v-ej", "Hány éj?", [[0, "Bármennyi"], [2, "2–3 éj"], [4, "4 éj vagy több"]], A.ej, v => szur("ej", v)),
        valasztoMezo("v-fok", "Milyen idő?", [[0, "Bármilyen"], [10, "10 °C fölött"], [15, "15 °C fölött"]], A.fok, v => szur("fok", v)),
        valasztoMezo("v-rend", "Elöl legyen", [["arany", "Legjobb arány"], ["ar", "Legolcsóbb"], ["kh", "Kis herceg"]], A.rend, v => szur("rend", v))),
      h("label", { class: "mezo mezo0" }, h("span", null, "Repülő legfeljebb ", h("b", { class: "szam", id: "maxki" }, ft(A.max)), " fejenként"),
        h("input", { type: "range", id: "max", min: 10000, max: 60000, step: 1000, value: A.max, "aria-valuetext": ft(A.max),
          oninput: ev => { $("#maxki").textContent = ft(+ev.target.value); ev.target.setAttribute("aria-valuetext", ft(+ev.target.value)); }, onchange: ev => szur("max", ev.target.value) })),
      ...tolt(o, a => [
        h("p", { id: "db" }, h("b", null, `${a.db} út`), a.levagva ? " · az első 30 látszik" : ""),
        a.utak.length ? a.utak.map(u => jegy(u)) : h("div", { class: "kartya" }, h("b", null, "Ezekkel a szűrőkkel nincs út"), h("p", { class: "m" }, "Most ez van beállítva: " + akt.join(", ") + "."), h("button", { class: "gomb fo", onclick: () => { Object.assign(A, SZURO); rajz(); } }, "Szűrők törlése")),
        foldonLista(a.foldon), HASZNOS(), HOGYAN_UT(), h("p", { class: "m" }, "Az árak a tárolt ajánlatokból jönnek; mindegyik mellett ott a lekérés ideje.")])]];
  },
  tudom() {
    const v = kell("varosok", "/api/varosok");
    const lista = tolt(v, a => {
      const m = A.varos ? kell("mikor:" + A.varos, "/api/mikor?cel=" + encodeURIComponent(A.varos)) : null;
      const hk = "hogyan:" + A.varos, hg = A.varos ? kell(hk, "/api/hogyan?cel=" + encodeURIComponent(A.varos)) : null;
      const valaszto = valasztoMezo("varos", "Hova?", [["", "Válassz várost…"], ...a.varosok.map(x => [x.iata, x.nev])], A.varos, x => { A.varos = x; rajz(); });
      if (!A.varos) return [valaszto]; // választás előtt nem indul lekérés
      return [valaszto,
        h("h3", null, "Hogyan juthatsz oda"), ...(hg ? tolt(hg, b => hogyanLista(b, hk)).flat() : []),
        h("h3", null, "Mikor érdemes?"), h("p", { class: "m" }, "Hetenként a legolcsóbb tárolt út."),
        ...(m ? tolt(m, b => b.idoszakok.length ? b.idoszakok.map((u, i) => jegy(u, i ? `+${ft(u.kulonbseg)}` : "a legolcsóbb")) : [h("p", { class: "m" }, "Erre a városra most nincs tárolt ajánlat.")]) : []), HASZNOS()];
    });
    return ["Tudom, hova", lista];
  },
  van() {
    const v = kell("varosok", "/api/varosok");
    const beilleszt = foglalasUrlap();
    const hely = h("p", { class: "hiba", id: "vh", role: "alert" });
    return ["Már van jegyem", [...beilleszt, h("h3", null, "Vagy add meg kézzel"), h("p", null, "Add meg, ami megvan: város, érkezés, hazaindulás, szállás. A többit köré tervezem."),
      ...tolt(v, a => {
        const ir = k => ev => { A[k] = ev.target.value; ment(); };
        return [valasztoMezo("vv", "Hova?", [["", "Válassz…"], ...a.varosok.map(x => [x.iata, x.nev])], A.vn, x => { A.vn = x; ment(); }),
          h("div", { class: "ketto" }, mezo("Érkezés", h("input", { id: "vk", type: "datetime-local", value: A.vk, oninput: ir("vk") })), mezo("Hazaindulás (a repülő indul)", h("input", { id: "vh2", type: "datetime-local", value: A.vh, oninput: ir("vh") }))),
          h("div", { class: "ketto" }, mezo("Szállás neve (nem kötelező)", h("input", { id: "vszn", value: A.vszn, maxlength: 120, oninput: ir("vszn") })), mezo("Szállás teljes ára (nem kötelező)", h("input", { id: "vszar", inputmode: "numeric", value: A.vszar, oninput: ir("vszar") }))),
          hely, h("button", { class: "gomb fo", id: "vkuld", onclick: async () => {
            if (!A.vn || !A.vk || !A.vh) { hely.textContent = "Válassz várost, és add meg az érkezést és a hazaindulást."; return; }
            hely.textContent = "";
            const adat = { cel: A.vn, erkezes: A.vk.slice(0, 16), hazaindulas: A.vh.slice(0, 16), utasok: utasIdk() };
            if (A.vszar.trim()) adat.szallas = { ar: A.vszar, nev: A.vszn };
            const r = await muvelet(() => api("POST", "/api/ut", adat));
            if (r) { D["ut:" + r.id] = { adat: r }; delete D.utak; menj("ut", { ut: r.id, ful: "ut", vn: "", vk: "", vh: "", vszn: "", vszar: "" }); }
          } }, "Megnézem az utat")];
      })]];
  },
  szabadsag() {
    const nap = szabadNap();
    const x = kell(`szab:${nap}:${A.szh}:${A.szk}`, `/api/szabadsag?nap=${nap}&hosszu=${A.szh}&kellemes=${A.szk}`);
    const hely = h("p", { class: "hiba", id: "szabh", role: "alert" });
    return ["Szabadság", [
      h("div", { class: "ketto" },
        mezo("Hány szabadnapom van?", h("input", { id: "szabnap", type: "number", inputmode: "numeric", min: 1, max: 40, value: nap, "aria-describedby": "szabh",
          onchange: ev => { const n = Number(ev.target.value); if (!Number.isInteger(n) || n < 1 || n > 40) { hely.textContent = "1 és 40 közötti egész számot írj be."; return; } szabadNapMent(n); rajz(); } })),
        valasztoMezo("szabh2", "Hosszabb utak (9–16 nap)", [[0, "Nem kell"], [1, "Egy"], [2, "Kettő"], [3, "Három"]], A.szh, v => { A.szh = +v; rajz(); })),
      +A.szh ? valasztoMezo("szabk", "Mikor legyen a hosszabb út?", [[1, "Kellemes időben (április–október)"], [0, "Bármikor"]], A.szk, v => { A.szk = +v; rajz(); }) : null,
      hely,
      ...tolt(x, szabadTartalom)]];
  },
  kik() {
    const sz = kell("szemelyek", "/api/szemelyek");
    const ut = A.kikUt != null ? kell("ut:" + A.kikUt, "/api/ut/" + A.kikUt) : null;
    return ["Kik mennek?", tolt(sz, a => {
      const kijelolt = ut && ut.adat ? ut.adat.utasok : utasIdk();
      const valt = async (id, be) => {
        const uj = be ? [...new Set([...kijelolt, id])] : kijelolt.filter(x => x !== id);
        if (A.kikUt != null) { const r = await muvelet(() => api("POST", `/api/ut/${A.kikUt}/utasok`, { utasok: uj })); if (r) { D["ut:" + A.kikUt] = { adat: r }; elfelejt(A.kikUt); rajz(); } } else { A.utasok = uj; rajz(); }
      };
      const hibaHely = h("p", { class: "hiba", id: "uh", role: "alert" });
      return [h("p", { class: "m" }, A.kikUt != null ? "Ennek az útnak az utasai. A szállás- és járatkeresés a létszámmal számol." : "Az új utak ezzel a társasággal készülnek."),
        a.szemelyek.length ? a.szemelyek.map(s => h("div", { class: "kartya" },
          h("label", { class: "pipa" }, h("input", { type: "checkbox", checked: kijelolt.includes(s.id), onchange: ev => valt(s.id, ev.target.checked) }), h("b", null, s.nev)),
          h("p", { class: "m" }, [s.gluten ? "gluténmentes" : null, s.eletkor != null ? s.eletkor + " éves" : null, s.tempo ? { laza: "laza tempó", kozepes: "közepes tempó", feszes: "feszes tempó" }[s.tempo] : null].filter(Boolean).join(" · ") || "nincs több adat"),
          h("button", { class: "gomb", onclick: async () => { if (await muvelet(() => api("POST", `/api/szemelyek/${s.id}/archival`))) { delete D.szemelyek; if (A.kikUt != null) { delete D["ut:" + A.kikUt]; } rajz(); } } }, "Eltávolítom"))) : h("p", { class: "m" }, "Még nincs mentett személy. Vedd fel az elsőt: a név, a gluténmentes jelölés és a tempó egyszer kell."),
        h("h3", null, "Új személy"),
        mezo("Név", h("input", { id: "un", value: A.unev, maxlength: 60, oninput: ev => { A.unev = ev.target.value; ment(); } })),
        h("div", { class: "ketto" }, mezo("Életkor (nem kötelező)", h("input", { id: "uk", inputmode: "numeric", value: A.ukor, oninput: ev => { A.ukor = ev.target.value; ment(); } })),
          valasztoMezo("ut-emp", "Tempó", [["laza", "Laza"], ["kozepes", "Közepes"], ["feszes", "Feszes"]], A.uemp, v => { A.uemp = v; ment(); })),
        h("label", { class: "pipa" }, h("input", { type: "checkbox", id: "ug", checked: A.uge, onchange: ev => { A.uge = ev.target.checked; ment(); } }), "Gluténmentesen eszik"),
        hibaHely,
        h("button", { class: "gomb fo", id: "ukuld", onclick: async () => {
          hibaHely.textContent = "";
          if (!A.unev.trim()) { hibaHely.textContent = "Írd be a nevet."; return; }
          const adat = { nev: A.unev, gluten: A.uge, tempo: A.uemp };
          if (A.ukor.trim()) adat.eletkor = A.ukor.trim();
          const r = await muvelet(() => api("POST", "/api/szemelyek", adat));
          if (r) { D.szemelyek = { adat: r }; A.unev = ""; A.ukor = ""; A.uge = false; rajz(); }
        } }, "Felveszem")];
    })];
  },
  ma() {
    const x = kell("ma:" + A.ut, `/api/ut/${A.ut}/ma`);
    if (x.toltes || x.hiba) return ["Ma", tolt(x, () => [])];
    const m = x.adat, most = helyiMost(m.zona), datum = most.slice(0, 10), ido = most.slice(11, 16);
    const nap = m.terv.napok.find(n => n.datum === datum);
    const mind = nap ? nap.elemek.filter(e => ["program", "fix", "etkezes", "repter"].includes(e.tipus)) : [];
    const kov = mind.find(e => e.kezd >= ido) || null, most_van = mind.find(e => e.kezd < ido && e.veg > ido) || null;
    const etk = mind.find(e => e.tipus === "etkezes" && e.veg > ido) || null;
    const radarUzenet = m.terv.radar && !m.terv.radar.elerheto ? m.terv.radar.uzenet || "A gluténmentes radar most nem elérhető." : null;
    return [`Ma · ${m.cim}`, [
      h("p", { class: "m" }, `${datS(datum + "T00:00")}, helyi idő ${ido}`),
      m.atutazas ? h("div", { class: "kartya", id: "atutazol" }, h("p", { class: "m" }, "Ma átutazol"), h("b", null, `${JEL[m.atutazas.mod] || ""} ${m.atutazas.honnan} → ${m.atutazas.hova}`),
        m.atutazas.kezd ? h("p", null, `Indulás ${m.atutazas.kezd}`) : null, h("div", { class: "sor" }, m.atutazas.linkek.map(l => kulso(l.url, l.nev)))) : null,
      !nap ? h("div", { class: "kartya" }, h("b", null, "Mára nincs terv"), h("p", { class: "m" }, "Az út napjai közül ez a nap kimaradt a tervből.")) : [
        most_van ? h("div", { class: "kartya kesz" }, h("p", { class: "m" }, "Most"), h("b", null, most_van.nev), h("p", { class: "m" }, `${most_van.kezd}–${most_van.veg}`)) : null,
        h("div", { class: "kartya" }, h("p", { class: "m" }, "Következő program"), kov ? [h("b", null, `${kov.kezd} · ${kov.nev}`),
          kov.odaut ? h("p", null, "Odaút: " + kov.odaut) : kov.leiras ? h("p", null, kov.leiras) : null,
          kov.tipus === "program" ? h("p", { class: "m" }, kov.ismeretlen_nyitva ? "Nyitvatartás ismeretlen, nézd meg előtte." : kov.nyitva === "kulter" ? "Kültér, bármikor." : "Nyitva " + kov.nyitva) : null,
          kov.lat != null ? h("div", { class: "sor" }, terkep(kov.nev, kov.lat, kov.lon, kov.tipus === "program" ? m.cim : null), helyLinkek(kov)) : null] : h("p", null, "Mára nincs több program.")),
        h("div", { class: "kartya" }, h("p", { class: "m" }, etk ? `${etk.nev}-jelölt (${etk.kezd})` : "Étkezés"), etk ? (etk.etel ? [h("p", null, "Legközelebbi gluténmentes jelölt: ", h("b", null, etk.etel.nev), " ", h("span", { class: "m" }, `(${etk.etel.ut})`)), gmJel(etk.etel)] : h("p", { class: "m" }, radarUzenet || "Nincs közeli gluténmentes jelölt az adatban. Használd az étteremkártyát.")) : h("p", null, "Mára nincs több tervezett étkezés."))],
      h("h3", null, "Étteremkártya"), kartyaNode(m.kartya),
      nap ? [h("h3", null, "A mai nap"), napLista(nap.elemek, m)] : null,
      h("div", { class: "sor" }, h("button", { class: "gomb", onclick: () => menj("ut", { ut: A.ut, ful: "csomag" }) }, "Idő és ruha"), h("button", { class: "gomb", onclick: () => menj("ut", { ut: A.ut, ful: "napok" }) }, "Az egész út"))]];
  },
  korut() {
    return ["Körút", ujKorut(kell("varosok", "/api/varosok"))];
  },
  ut() {
    const x = kell("ut:" + A.ut, "/api/ut/" + A.ut);
    if (x.toltes || x.hiba) return ["Út", tolt(x, () => [])];
    const u = x.adat;
    if (u.korut) {
      const m = A.megallo && u.megallok.find(y => y.id === A.megallo);
      return m ? megalloNezet(u, m) : korutNezet(u);
    }
    if (!D["elotolt:" + u.id]) { // a Ma nézet és az offline adat előtöltése (a szerviz-worker menti)
      D["elotolt:" + u.id] = true;
      for (const r of ["ma", `napok?tempo=${u.tempo}`, "etel", "csomag"]) fetch(`/api/ut/${u.id}/${r}`, { cache: "no-store" }).catch(() => {});
    }
    return [u.cim, [
      h("p", { class: "m" }, `${u.oi ? tart(u.oi, u.vi) : tart(u.kezdet + "T00:00", u.veg + "T00:00")}${u.ejszaka != null ? ` · ${napok2(u.kezdet + "T00:00", u.veg + "T00:00")} · ${u.ejszaka} éj` : ""}${u.ora != null ? ` · ${Math.round(u.ora)} hasznos óra` : ""}`),
      maVan(u) ? h("button", { class: "gomb fo", onclick: () => menj("ma", { ut: u.id }) }, "Ma") : null,
      u.elonezet ? h("div", { class: "kartya", id: "elonezet" }, h("p", null, h("b", null, "Előnézet: ez még nincs az utaid között."), " Bekerül, ha választasz valamit (jegy, szállás, napi terv, csomag)."),
        h("button", { class: "gomb fo", onclick: () => utMent(u.id) }, "Elmentem")) : null,
      megyunkSor(u), foglalasAdatok(u), teendok(u),
      h("div", { class: "sor" }, u.kezdet && u.veg ? naptarba(`/api/ut/${u.id}/naptar.ics`) : null,
        megoszt(u.cim, `${u.cim}: ${u.kezdet} – ${u.veg}${u.oe && u.oe.includes("T") ? `. Érkezés ${u.oe.replace("T", " ")}, hazaindulás ${u.vi.replace("T", " ")}` : ""}${u.reszek.szallas.kesz ? `. Szállás: ${u.reszek.szallas.nev}` : ""}`)),
      u.utkozes && u.utkozes.length ? figy("Ezekre a napokra másik utad is van: " + u.utkozes.map(t => `${t.cim}${t.ugyanaz ? " (ugyanaz a város)" : ""}, ${tart(t.kezdet + "T00:00", t.veg + "T00:00")}`).join("; ") + ".") : null,
      tudnivaloSor(u.tudnivalo),
      h("nav", { class: "ful", role: "tablist", "aria-label": "Az út részei" }, RESZ.map(([k, n]) => {
        const kesz = u.reszek[k] && u.reszek[k].kesz;
        return h("button", { role: "tab", class: kesz ? "kesz" : "", id: "t-" + k, "aria-controls": "panel", "aria-selected": String(A.ful === k), "aria-label": kesz ? `${n}, kiválasztva` : n, "data-fk": "t-" + k,
          onclick: () => { A.ful = k; history.replaceState(HELY(), ""); if (k === "napok" && u.elonezet) utMent(u.id); rajz(); scrollTo(0, 0); } }, n);
      })),
      h("div", { id: "panel", role: "tabpanel", "aria-labelledby": "t-" + A.ful }, FUL[A.ful](u)),
      u.elonezet ? null : h("div", { class: "sor" }, h("button", { class: "gomb", id: "elteszem", onclick: () => utElteszem(u.id) }, "Elteszem"), h("span", { class: "m" }, "Lekerül a listáról, visszahozhatod."))]];
  },
};

// ---- körút: idővonal, megállónként szállás / napok / étel / herceg, közös csomag
const MODOK = [["repulo", "Repülő"], ["fold", "Vonat vagy busz"], ["auto", "Autó"]];
const JEL = { repulo: "✈", fold: "🚆", auto: "🚗" };
const tartD = (a, b) => tart(a + "T00:00", b + "T00:00");
function szakaszSor(u, x) {
  const v = A.sza[x.id] || (A.sza[x.id] = { ar: "", oi: "", oe: "" });
  const nap = x.kezdet.slice(0, 10), oi = x.kezdet.length > 10 ? ora(x.kezdet) : "", oe = x.veg && x.veg.length > 10 ? ora(x.veg) : "";
  const ido = [oi && `indul ${oi}`, oe && `érkezik ${oe}`].filter(Boolean).join(" · ") || "az időpont még nincs megadva";
  return h("details", { class: "szakasz", "data-szakasz": x.id },
    h("summary", null, h("span", { "aria-hidden": "true" }, JEL[x.mod] || "→"), h("span", null, h("b", null, `${x.honnan_nev} → ${x.hova_nev}`), h("br"),
      h("span", { class: "m" }, `${datS(x.kezdet)} · ${ido} · ${x.ar == null ? "ár ismeretlen" : ft(x.ar) + "/fő"}${x.kesz ? " · ✓ megvan" : ""}`))),
    x.ar != null ? h("p", { class: "m" }, `Ár: ${lek(x.ar_ideje)}.`) : null,
    h("div", { class: "sor" }, x.linkek.map(l => kulso(l.url, l.nev))),
    h("div", { class: "ketto" },
      mezo("Ár fejenként (Ft)", h("input", { inputmode: "numeric", value: v.ar, oninput: ev => { v.ar = ev.target.value; ment(); } })),
      mezo("Indulás", h("input", { type: "time", value: v.oi || oi, oninput: ev => { v.oi = ev.target.value; ment(); } })),
      mezo("Érkezés", h("input", { type: "time", value: v.oe || oe, oninput: ev => { v.oe = ev.target.value; ment(); } }))),
    h("button", { class: "gomb", onclick: async () => {
      const adat = { azon: x.id, ar: v.ar.replace(/[\s.]|Ft/gi, "") };
      if (v.oi) adat.oi = `${nap}T${v.oi}`;
      if (v.oe) adat.oe = `${(x.veg || x.kezdet).slice(0, 10)}T${v.oe}`;
      if (await valaszt(u, "szakasz", true, adat)) { delete A.sza[x.id]; elfelejt(u.id); rajz(); }
    } }, "Ez a jegyem"));
}
function megalloKartya(u, m) {
  const fok = m.fok == null ? null : `${m.fok} °C körül`;
  return h("button", { class: "jegy", "data-megallo": m.id, onclick: () => menj("ut", { megallo: m.id, ful: "szallas", szl: "", szar: "", szn: "", szc: "", fd: "" }) },
    h("span", null, h("b", null, m.varos), `${tartD(m.tol, m.ig)} · ${m.ejszaka} éj`, h("br"),
      h("span", { class: "m" }, [m.szallas.nev ? "✓ " + m.szallas.nev : "szállás még nincs", fok].filter(Boolean).join(" · "))),
    h("span", { class: "ar" }, h("b", null, m.szallas.ar == null ? "›" : ft(m.szallas.ar)), h("span", { class: "m" }, m.szallas.ar == null ? "tervek" : "szállás")));
}
function korutNezet(u) {
  const o = u.osszes, ful = A.ful === "csomag" ? "csomag" : "terv";
  const sz = u.szakaszok, db = o.ismeretlen_ar.length;
  return [u.cim, [
    h("p", { class: "m" }, `${tartD(u.kezdet, u.veg)} · ${u.fo} fő · ${u.ejszaka} éj`),
    maVan(u) ? h("button", { class: "gomb fo", onclick: () => menj("ma", { ut: u.id }) }, "Ma") : null,
    megyunkSor(u), foglalasAdatok(u), teendok(u),
    h("div", { class: "sor" }, naptarba(`/api/ut/${u.id}/naptar.ics`), megoszt(u.cim, `${u.cim}: ${u.kezdet} – ${u.veg}`)),
    u.utkozes && u.utkozes.length ? figy("Ezekre a napokra másik utad is van: " + u.utkozes.map(t => `${t.cim}, ${tartD(t.kezdet, t.veg)}`).join("; ") + ".") : null,
    h("div", { class: "jegy osszeg" }, h("span", null, h("b", null, u.megallok.map(m => m.varos).join(" → ")),
      h("span", { class: "m" }, db ? `${db} tétel ára még ismeretlen, nincs benne` : "minden ár benne van")),
      h("span", { class: "ar" }, h("b", null, o.ossz ? ft(o.ossz) : "?"), h("span", { class: "m" }, `${u.fo} főre`))),
    h("nav", { class: "ful", role: "tablist", "aria-label": "Az út részei" }, [["terv", "Útvonal"], ["csomag", "Csomag"]].map(([k, n]) =>
      h("button", { role: "tab", id: "t-" + k, "data-fk": "t-" + k, "aria-selected": String(ful === k), onclick: () => { A.ful = k; history.replaceState(HELY(), ""); rajz(); } }, n))),
    h("div", { id: "panel", role: "tabpanel" }, ful === "csomag" ? FUL.csomag(u) : [
      u.megallok.map((m, i) => [sz[i] ? szakaszSor(u, sz[i]) : null, megalloKartya(u, m)]), sz[u.megallok.length] ? szakaszSor(u, sz[u.megallok.length]) : null,
      h("p", { class: "m" }, "Egy megállóra koppintva: szállás, napi terv, gluténmentes helyek, Kis herceg.")]),
    h("div", { class: "sor" }, h("button", { class: "gomb", id: "elteszem", onclick: () => utElteszem(u.id) }, "Elteszem"), h("span", { class: "m" }, "Lekerül a listáról, visszahozhatod."))]];
}
function megalloNezet(u, m) {
  const i = u.megallok.indexOf(m);
  // látszat-út: a meglévő részek egyetlen városra készültek
  const x = { ...u, megallo: m.id, cim: m.varos, cel: m.cel, kezdet: m.tol, veg: m.ig, tovabb: i < u.megallok.length - 1, linkek: m.linkek,
    radar_link: m.radar_link, radar_link_tavoli: m.radar_link_tavoli, fixek: u.fixek.filter(e => m.tol <= e.nap && e.nap <= m.ig),
    reszek: { ...u.reszek, szallas: m.szallas } };
  const reszek = RESZ.filter(([k]) => ["szallas", "napok", "etel", "herceg"].includes(k));
  const ful = reszek.some(([k]) => k === A.ful) ? A.ful : "szallas";
  return [m.varos, [
    h("p", { class: "m" }, `${tartD(m.tol, m.ig)} · ${m.ejszaka} éj · ${u.cim}`),
    tudnivaloSor(m.tudnivalo),
    h("nav", { class: "ful", role: "tablist", "aria-label": "A megálló részei" }, reszek.map(([k, n]) =>
      h("button", { role: "tab", id: "t-" + k, "data-fk": "t-" + k, "aria-selected": String(ful === k), onclick: () => { A.ful = k; history.replaceState(HELY(), ""); rajz(); scrollTo(0, 0); } }, n))),
    h("div", { id: "panel", role: "tabpanel" }, FUL[ful](x))]];
}
// javaslat: sorrend, indulás napja és közlekedés; semmit nem ment, amíg nem kéri
function javaslatKartya(x) {
  return h("div", { class: "kartya javaslat" },
    h("p", { class: "m" }, x.cimkek.join(" · ")),
    h("p", null, h("b", null, x.cim)),
    h("p", null, `${tartD(x.kezdet, x.veg)} · repülőjegy ${x.ar_ismert ? ft(x.ar_ismert) + "/fő" : "ára ismeretlen"}${x.perc ? ` · ${idotart(x.perc)} úton` : ""}`),
    x.szakaszok.map(s => h("p", { class: "m" }, `${JEL[s.mod] || "→"} ${s.honnan_nev} → ${s.hova_nev}, ${datS(s.nap)}: ${s.perc == null ? "idő ismeretlen" : idotart(s.perc)} · ${s.ar == null ? "ár ismeretlen" : `${ft(s.ar)} (${lek(s.lekerve)})`}`)),
    x.ido_ismeretlen ? h("p", { class: "m" }, `${x.ido_ismeretlen} szakasz ideje ismeretlen, nincs benne az utazás hosszában.`) : null,
    h("button", { class: "gomb fo", onclick: async () => {
      const r = await muvelet(() => api("POST", "/api/ut", { megallok: x.megallok, kezdet: x.kezdet, szakaszok: x.szakaszok, utasok: utasIdk() }));
      if (r) { D["ut:" + r.id] = { adat: r }; delete D.utak; A.kr = null; A.kjav = null; menj("ut", { ut: r.id, ful: "terv" }); }
    } }, "Ezt kérem"));
}
const honapok = () => { const m = new Date(); return Array.from({ length: 8 }, (_, i) => { const d = new Date(m.getFullYear(), m.getMonth() + i, 1); return [`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`, `${d.getFullYear() !== m.getFullYear() ? d.getFullYear() + ". " : ""}${HO[d.getMonth() + 1]}`]; }); };
function ujKorut(v) {
  if (!A.kr || A.kr.length < 2) A.kr = [{ cel: "", ej: 2 }, { cel: "", ej: 2 }];
  const hely = h("p", { class: "hiba", id: "kh", role: "alert" });
  return [h("p", null, "Írd be a városokat sorban. Az időpontokat, a menetidőt és a napi terveket én rakom össze."),
    ...tolt(v, a => {
      const lista = [["", "Válassz…"], ...a.varosok.map(x => [x.iata, x.nev])];
      return [
        mezo("Indulás Budapestről", h("input", { id: "kk", type: "date", value: A.kk, oninput: ev => { A.kk = ev.target.value; ment(); } })),
        A.kr.map((m, i) => h("div", { class: "sor varossor" },
          valasztoMezo("kv" + i, `${i + 1}. város`, lista, m.cel, x => { m.cel = x; ment(); }),
          valasztoMezo("ke" + i, "Éj", Array.from({ length: 14 }, (_, n) => [n + 1, n + 1]), m.ej, x => { m.ej = +x; ment(); }),
          A.kr.length > 2 ? h("button", { class: "gomb", "aria-label": `${i + 1}. város törlése`, onclick: () => { A.kr.splice(i, 1); rajz(); } }, "✕") : null)),
        A.kr.length < 6 ? h("div", { class: "sor" }, h("button", { class: "gomb", id: "kplusz", onclick: () => { A.kr.push({ cel: "", ej: 2 }); rajz(); } }, "+ Még egy város")) : null,
        h("div", { class: "ketto" }, valasztoMezo("koda", "Oda", MODOK, A.koda, x => { A.koda = x; ment(); }), valasztoMezo("kkozte", "Városok között", MODOK, A.kkozte, x => { A.kkozte = x; ment(); }),
          valasztoMezo("khaza", "Haza", MODOK, A.khaza, x => { A.khaza = x; ment(); })),
        h("div", { class: "kartya" }, h("p", null, h("b", null, "Mindegy a sorrend és a nap?"), " Megnézem, hogyan a legjobb."),
          valasztoMezo("kho", "Mikor?", [["", "A következő két hónapban"], ...honapok()], A.kho, x => { A.kho = x; ment(); }),
          h("button", { class: "gomb", id: "kjavasol", onclick: async () => {
            if (A.kr.some(m => !m.cel)) { hely.textContent = "Add meg a városokat."; return; }
            hely.textContent = "Számolom…";
            const r = await muvelet(() => api("POST", "/api/korut/terv", { varosok: A.kr.map(m => m.cel), ejszaka: A.kr.reduce((o, m) => o + m.ej, 0), honap: A.kho }));
            hely.textContent = "";
            if (r) { A.kjav = r; rajz(); }
          } }, "Ajánlj változatokat")),
        A.kjav ? [A.kjav.uzenet ? figy(A.kjav.uzenet) : null, A.kjav.valtozatok.map(javaslatKartya)] : null,
        hely,
        h("button", { class: "gomb fo", id: "kkuld", onclick: async () => {
          if (!A.kk || A.kr.some(m => !m.cel)) { hely.textContent = "Add meg az indulás napját és minden várost."; return; }
          hely.textContent = "Összerakom…";
          const r = await muvelet(() => api("POST", "/api/ut", { megallok: A.kr, kezdet: A.kk, oda: A.koda, kozte: A.kkozte, haza: A.khaza, utasok: utasIdk() }));
          if (r) { D["ut:" + r.id] = { adat: r }; delete D.utak; A.kr = null; A.kk = ""; menj("ut", { ut: r.id, ful: "terv" }); }
        } }, "Kész a körút")];
    })];
}

function tudnivaloSor(t) {
  if (!t || !(t.penznem || t.poggyasz)) return null;
  return h("p", { class: "m" }, [t.penznem ? `Pénznem: ${t.penznem}. ${t.aljzat}.` : null].filter(Boolean),
    t.poggyasz ? [` Díjmentes kis táska (${t.poggyasz.legitarsasag}): ${t.poggyasz.meret}, foglaláskor ellenőrizd. `, h("a", { href: t.poggyasz.link, target: "_blank", rel: "noopener noreferrer" }, "Szabályok ↗")] : null);
}

// ---- az út részei
const valaszt = async (u, resz, igen, extra) => {
  const r = await muvelet(() => api("POST", `/api/ut/${u.id}/valaszt`, { resz, igen, ...(u.megallo ? { megallo: u.megallo } : {}), ...(extra || {}) }));
  if (r) { D["ut:" + u.id] = { adat: r }; delete D.utak; if (resz === "ut") elfelejt(u.id); rajz(); }
  return r;
};
const valasztGomb = (u, resz, szoveg) => u.reszek[resz].kesz ?
  h("span", null, h("span", { class: "ok" }, "✓ Kiválasztva"), " ", h("button", { class: "gomb", onclick: () => valaszt(u, resz, false) }, "Módosítom")) :
  h("button", { class: "gomb fo", onclick: () => valaszt(u, resz, true) }, szoveg);
const keretSor = u => u.keret.kulcs ? h("span", { class: "m" }, `Havi maradék: ${u.keret.serpapi_maradek} keresés`) : h("span", { class: "m" }, "A keresés kulcs nélkül ki van kapcsolva.");

const FUL = {
  ut(u) {
    const r = u.reszek.ut, jk = D["jarat:" + u.id];
    const idok = u.oe && u.oe.includes("T") ? h("p", null, u.kezi ? [`Érkezés: ${datS(u.oe)} ${ora(u.oe)}`, h("br"), `Hazaindulás: ${datS(u.vi)} ${ora(u.vi)}`] :
      [`Oda: ${datS(u.oi)} ${ora(u.oi)} → ${ora(u.oe)} `, h("span", { class: "m" }, (u.jaratok || [])[0] || ""), h("br"), `Vissza: ${datS(u.vi)} ${ora(u.vi)} → ${ora(u.ve)} `, h("span", { class: "m" }, (u.jaratok || [])[1] || "")]) :
      h("p", null, `Oda: ${datS(u.oi)}`, h("br"), `Vissza: ${datS(u.vi)}`, h("br"), h("span", { class: "m" }, "Pontos idő a kiválasztáskor: a járatkeresés vagy a kézi megadás után látszik."));
    const hely = h("p", { class: "hiba", id: "ih", role: "alert" });
    const idoForm = u.oe && u.oe.includes("T") ? null : h("details", null, h("summary", null, "Ismered a pontos időt? Add meg"),
      h("div", { class: "ketto" }, mezo(`Érkezés (${datS(u.kezdet + "T00:00")})`, h("input", { type: "time", id: "i1", value: A.ido1, oninput: ev => { A.ido1 = ev.target.value; ment(); } })), mezo(`Hazaindulás (${datS(u.veg + "T00:00")})`, h("input", { type: "time", id: "i2", value: A.ido2, oninput: ev => { A.ido2 = ev.target.value; ment(); } }))), hely,
      h("button", { class: "gomb", onclick: () => { if (!A.ido1 || !A.ido2) { hely.textContent = "Add meg mindkét időpontot."; return; } valaszt(u, "ut", r.kesz, { oe: `${u.kezdet}T${A.ido1}`, vi: `${u.veg}T${A.ido2}` }); } }, "Mentem az időket"));
    return [
      h("div", { class: "kartya " + (r.kesz ? "kesz" : "") },
        h("div", { class: "fej" }, h("b", null, r.cim || "Utazás"), h("b", { class: "szam" }, r.ar == null ? "ár ismeretlen" : `${ft(r.ar)}/fő`)),
        idok,
        r.ar != null ? h("p", { class: "m" }, `Alapár, nagy poggyász nélkül. ${lek(r.ar_ideje)}.`) : h("p", { class: "m" }, "A jegy ára nincs megadva."),
        h("div", { class: "sor" }, valasztGomb(u, "ut", "Ezt választom")),
        u.linkek ? h("div", { class: "sor" }, kulso(u.linkek.ryanair, "Foglalás: Ryanair"), kulso(u.linkek.google_flights, "Google Flights")) : null,
        idoForm),
      h("h3", null, "Járatok és szokásos ársáv"),
      h("div", { class: "sor" }, h("button", { class: "gomb", id: "jarat", disabled: !u.keret.kulcs, onclick: async () => { const j = await muvelet(() => api("POST", `/api/ut/${u.id}/jarat`)); if (j) { D["jarat:" + u.id] = j; if (j.keret) u.keret.serpapi_maradek = j.keret.maradek; rajz(); } } }, "Járatok keresése"), keretSor(u)),
      jk ? (jk.elerheto ? [jk.arsav ? h("p", { class: "m" }, `Szokásos ársáv: ${jk.arsav.tipikus_tol != null ? `${ft(jk.arsav.tipikus_tol)}–${ft(jk.arsav.tipikus_ig)}` : "ismeretlen"}${jk.arsav.szint ? ` · most: ${{ low: "alacsony", typical: "szokásos", high: "magas" }[jk.arsav.szint] || jk.arsav.szint}` : ""}. ${lek(jk.lekerve)}.`) : null,
        jk.jaratok.map(j => h("p", { class: "m" }, `${j.legitarsasag || ""} ${j.jaratszamok.join(", ")} · ${j.indul ? ora(j.indul) : "?"} → ${j.erkezik ? ora(j.erkezik) : "?"} · ${j.atszallas ? j.atszallas + " átszállás" : "közvetlen"} · ${j.ar == null ? "ár ismeretlen" : ft(j.ar)}`))] : figy(jk.uzenet)) : null,
      h("p", { class: "m" }, "Ugyanarra a keresésre 24 órán belül gyorsítótárból válaszol, nem fogy a keret.")];
  },
  szallas(u) {
    const r = u.reszek.szallas, sk = D["szallas:" + u.id + mk(u)];
    const hely = h("p", { class: "hiba", id: "szh", role: "alert" });
    const z = r.kesz;
    return [
      h("h3", null, "1. Keress"), h("p", { class: "m" }, `A dátum és a létszám (${u.fo} fő) már ki van töltve.`),
      h("div", { class: "sor" }, h("button", { class: "gomb fo", id: "szkeres", disabled: !u.keret.kulcs, onclick: async () => { const s = await muvelet(() => api("POST", `/api/ut/${u.id}/szallas`, u.megallo ? { megallo: u.megallo } : {})); if (s) { D["szallas:" + u.id + mk(u)] = s; if (s.keret) u.keret.serpapi_maradek = s.keret.maradek; hang("Három szállás-javaslat érkezett."); rajz(); } } }, "Szállás-javaslatok"), keretSor(u)),
      u.linkek ? h("div", { class: "sor" }, kulso(u.linkek.booking, "Booking"), kulso(u.linkek.airbnb, "Airbnb")) : null,
      sk ? (sk.elerheto ? [sk.regi ? figy("Régi adat: a frissítés nem sikerült.") : null, sk.javaslatok.map(j => h("div", { class: "kartya" },
        h("div", { class: "fej" }, h("b", null, { legolcsobb: "Legolcsóbb", legjobb_helyen: "Legjobb helyen", legjobb_arany: "Legjobb arány" }[j.kategoria] || j.kategoria), h("b", { class: "szam" }, ft(j.fizetendo))),
        h("p", null, h("b", null, j.nev)), h("p", { class: "m" }, j.ado_ismeretlen ? "Az adó ismeretlen, a fizetendő ennél több lehet." : `Fizetendő adóval: ${ft(j.fizetendo)} (adó nélkül ${ft(j.ar)})`),
        h("p", { class: "m" }, j.indok), h("p", { class: "m" }, `${j.ertekeles != null ? `Értékelés ${tiz(j.ertekeles)} (${szam(j.ertekeles_db)} vélemény) · ` : "Értékelés nélkül · "}${tiz(j.tavolsag_km)} km a központtól · ${lek(j.lekerve)}`),
        h("div", { class: "sor" }, h("button", { class: "gomb", onclick: () => valaszt(u, "szallas", true, { ar: j.fizetendo, nev: j.nev, link: j.link || "", forras: "booking", ar_ideje: j.lekerve, lat: j.lat, lon: j.lon }) }, "Ezt választom"), kulso(j.link, "Booking")))), sk.javaslatok.length ? null : h("p", { class: "m" }, "Nem jött használható találat.")] : figy(sk.uzenet)) : null,
      h("h3", null, "2. Illeszd be, amit választottál"),
      h("div", { class: "kartya " + (z ? "kesz" : "") },
        r.kesz ? h("p", null, h("b", null, r.nev), " · ", ft(r.ar), " ", h("span", { class: "m" }, `(${r.forras === "booking" ? "Booking" : "kézi"}, ${lek(r.ar_ideje)})`)) : null,
        mezo("Szállás neve (nem kötelező)", h("input", { id: "szn", value: A.szn, maxlength: 120, disabled: z, oninput: ev => { A.szn = ev.target.value; ment(); } })),
        mezo("Cím (nem kötelező, innen indul a napi terv)", h("input", { id: "szc", value: A.szc, maxlength: 200, disabled: z, oninput: ev => { A.szc = ev.target.value; ment(); } })),
        mezo("Link (nem kötelező)", h("input", { id: "szl", type: "url", value: A.szl, placeholder: "https://…", disabled: z, oninput: ev => { A.szl = ev.target.value; ment(); } })),
        mezo("Teljes ár forintban", h("input", { id: "szar", inputmode: "numeric", value: A.szar, placeholder: "például 60000", disabled: z, "aria-describedby": "szh", oninput: ev => { A.szar = ev.target.value; ment(); } })), hely,
        z ? h("span", null, h("span", { class: "ok" }, "✓ Kiválasztva"), " ", h("button", { class: "gomb", onclick: () => valaszt(u, "szallas", false) }, "Módosítom")) :
          h("button", { class: "gomb fo", id: "szkesz", onclick: () => {
            const n = A.szar.replace(/[\s.]|Ft/gi, "");
            if (!/^[1-9]\d{2,7}$/.test(n)) { hely.textContent = "Írd be a teljes árat számmal, például 60000."; $("#szar").focus(); return; }
            if (A.szl.trim() && !/^https:\/\//.test(A.szl.trim())) { hely.textContent = "A link https:// címmel kezdődjön."; $("#szl").focus(); return; }
            hely.textContent = ""; valaszt(u, "szallas", true, { ar: n, nev: A.szn, cim: A.szc.trim(), link: A.szl.trim(), forras: "kézi" }); elfelejt(u.id);
          } }, "Ez lesz a szállás"))];
  },
  napok(u) {
    const q = `${A.tempo || u.tempo}`;
    const x = kell(`napok:${u.id}:${q}${mk(u)}`, `/api/ut/${u.id}/napok?tempo=${q}&${mq(u)}`);
    const napok = napokKozott(u.kezdet, u.veg).slice(0, u.tovabb ? -1 : undefined);
    if (!A.fd || !napok.includes(A.fd)) A.fd = napok[Math.min(1, napok.length - 1)];
    const eh = h("p", { class: "hiba", id: "eh", role: "alert" });
    const tempoSor = h("div", { class: "sor", role: "group", "aria-label": "Tempó" }, [["laza", "Laza"], ["kozepes", "Közepes"], ["feszes", "Feszes"]].map(([k, n]) =>
      h("button", { class: "chip", "aria-pressed": String(q === k), onclick: () => { A.tempo = k; elfelejt(u.id); rajz(); } }, n)));
    const fixek = u.fixek.map(e => h("div", { class: "sor" }, h("span", null, h("b", null, e.nev), ` · ${datS(e.nap + "T00:00")} ${e.kezd}–${e.veg}`), h("button", { class: "gomb", "aria-label": `${e.nev} kivétele`, onclick: async () => { const r = await muvelet(() => api("POST", `/api/ut/${u.id}/fix/${e.id}/ki`)); if (r) { D["ut:" + u.id] = { adat: r }; elfelejt(u.id); rajz(); } } }, "Kiveszem")));
    const urlap = h("details", { id: "ujesem" }, h("summary", null, "+ Fix program (koncert, jegy, találkozó)"),
      mezo("Mi az?", h("input", { id: "fn", value: A.fn, maxlength: 80, placeholder: "például koncert", oninput: ev => { A.fn = ev.target.value; ment(); } })),
      h("div", { class: "ketto" }, valasztoMezo("fd", "Nap", napok.map(d => [d, datS(d + "T00:00")]), A.fd, v => { A.fd = v; ment(); }),
        mezo("Kezdete", h("input", { id: "fk", type: "time", value: A.fk, oninput: ev => { A.fk = ev.target.value; ment(); } })), mezo("Vége", h("input", { id: "fv", type: "time", value: A.fv, oninput: ev => { A.fv = ev.target.value; ment(); } }))), eh,
      h("button", { class: "gomb fo", id: "ehozz", onclick: async () => {
        eh.textContent = "";
        const r = await muvelet(async () => { try { return await api("POST", `/api/ut/${u.id}/fix`, { nev: A.fn, nap: A.fd, kezd: A.fk, veg: A.fv }); } catch (e) { eh.textContent = e.message; return null; } });
        if (r) { D["ut:" + u.id] = { adat: r }; delete D.utak; elfelejt(u.id); rajz(); hang("Újraterveztem a napot."); }
      } }, "Tervezz köré"));
    return [tempoNote(), tempoSor, ...fixek, urlap, ...tolt(x, t => [
      !t.idopontok.erkezes_ismert || !t.idopontok.hazaindulas_ismert ? figy("Az érkezés vagy a hazaindulás ideje ismeretlen, ezért az első és az utolsó nap teljes napként van tervezve. Add meg a pontos időt az Utazás fülön.") : null,
      Object.keys(t.jelzesek).length ? figy("Egy-egy forrás most nem érhető el: " + Object.entries(t.jelzesek).map(([k, v]) => `${k}: ${v}`).join("; ") + ".") : null,
      t.etkezes_kimaradt.length ? h("div", { class: "figy nagy", role: "alert" }, "⚠ Nem fért be az étkezés: " + t.etkezes_kimaradt.join(", ") + ". Vegyél ki programot, vagy válassz lazább tempót.") : null,
      t.napok.map(n => [h("h3", null, datS(n.datum + "T00:00")), napLista(n.elemek, u)]),
      t.kimaradt.length ? [h("h3", null, "Nem fért bele"), h("p", { class: "m" }, t.kimaradt.join(", "))] : null,
      t.otletek && t.otletek.length ? h("details", null, h("summary", null, "További ötletek"), h("p", { class: "m" }, t.otletek.join(", "))) : null,
      h("div", { class: "sor" }, valasztGomb(u, "napok", "Ez a terv jó")),
      h("p", { class: "m" }, `Források: ${t.forrasok}. © OpenStreetMap contributors (ODbL). Menetrend: Transitous és közlekedési társaságok.`), h("p", null, kulso("https://transitous.org/sources/", "A menetrendek forrásai"))]) ];
  },
  etel(u) {
    const x = kell("etel:" + u.id + mk(u), `/api/ut/${u.id}/etel?${mq(u)}`);
    return tolt(x, e => [
      figy("⚠ Egyik jelzés sem ígéret. Indulás előtt minden helyet hívj fel, és kérdezz rá a konyhára."),
      h("p", { class: "m" }, e.felirat),
      e.elerheto ? [e.regi ? figy("Régi adat: a radar most nem volt elérhető.") : null, e.helyek.length ? e.helyek.map(g => h("div", { class: "kartya" },
        h("div", { class: "fej" }, h("b", null, g.nev), h("span", { class: "m" }, [TIPUS[g.tipus] || g.tipus, `${tiz(g.tavolsag_km)} km a központtól`].filter(Boolean).join(" · "))), gmJel(g),
        g.bizonyitek.length ? h("details", null, h("summary", null, "Mi áll mögötte?"), h("ul", { class: "m" }, g.bizonyitek.map(b => h("li", null, [b.cimke, b.ki, b.datum].filter(Boolean).join(" · "))))) : null,
        h("div", { class: "sor" }, terkep(g.nev, g.lat, g.lon, g.varos || u.cim), kulso(g.weboldal, "Weboldal"), hivas(g.telefon)))) : h("p", { class: "m" }, "A radar ehhez a városhoz most nem ad 2. szintű vagy jobb helyet."),
        e.rejtett ? h("p", { class: "m" }, `${e.rejtett} gyengébb jelű hely nem látszik.`) : null,
        h("details", null, h("summary", null, "Mit jelentenek a szintek?"), h("ul", { class: "m" }, h("li", null, h("b", null, "4 a 4-ből: "), "dedikáltként vagy tanúsítottként jelölt hely, és ellenőrző jel is van."), h("li", null, h("b", null, "3: "), "legalább két független forrás egybevág."), h("li", null, h("b", null, "2: "), "vannak pozitív jelek, de legfeljebb egy független forrás áll mögöttük. Nem megerősített."), h("li", null, h("b", null, "0–1: "), "nincs vagy alig van adat. Ezek itt nem látszanak."))),
        h("p", { class: "m" }, `A gluténmentes radar adata, ${lek(e.lekerve)}. ${e.megjeloles || ""}`)] :
        h("div", { class: "kartya" }, h("b", null, "A gluténmentes helyek most nem látszanak"), h("p", null, e.uzenet), h("p", { class: "m" }, "Más forrásból nem pótoljuk. Az étteremkártya ettől még használható.")),
      u.radar_link ? h("div", { class: "sor" }, kulso(itthonVagyTavol(u.radar_link, u.radar_link_tavoli), "Keresés a gluténmentes radarban")) : null,
      u.radar_link ? h("p", { class: "m" }, "A kereső kitöltve nyílik meg, a Keres gombbal indul.") : null,
      h("h3", null, "Étteremkártya"), kartyaNode(e.kartya)]);
  },
  herceg(u) {
    const x = kell("herceg:" + u.id + mk(u), `/api/ut/${u.id}/herceg?${mq(u)}`);
    return tolt(x, g => [
      h("h3", null, "Itt ezt keresd"),
      g.valtozatok.length ? g.valtozatok.map(v => h("div", { class: "kartya " + (v.megvan_jel ? "kesz" : "") }, h("b", null, `${v.magyar} Kis herceg`),
        v.birtoklas === "megvan" ? h("p", { class: "ok" }, "✓ Megvan a gyűjteményedben") : v.birtoklas === "hianyzik" ? h("p", null, "Hiányzik a gyűjteményedből") : null,
        h("div", { class: "sor" }, h("button", { class: "gomb", "aria-pressed": String(!!v.megvan_jel), onclick: async () => { const r = await valaszt(u, "megvan", !v.megvan_jel, { azon: v.azon }); if (r) delete D["herceg:" + u.id + mk(u)]; } }, v.megvan_jel ? "✓ Megvan" : "Megvan már")))) :
        h("div", { class: "kartya" }, h("b", null, g.katalogus ? "Ehhez a városhoz nincs külön helyi változat" : "A gyűjtemény-katalógus nincs megadva"), h("p", { class: "m" }, g.katalogus ? "Az ország nyelvén megjelent régi és különleges kiadásokat nézd az antikváriumokban." : "Ezért a helyi változatok nem látszanak.")),
      h("p", { class: "m" }, g.kiadasok_megjegyzes),
      g.jelzesek.length ? figy("A boltkeresés most nem teljes: " + g.jelzesek.join("; ")) : null,
      h("h3", null, "Antikváriumok"), h("p", { class: "m" }, "Régi és különleges kiadásokhoz. A nyitvatartásuk és a telefonszámuk ismeretlen, nézd meg előtte."),
      g.antikvariumok.length ? g.antikvariumok.map(b => boltKartya(u, b)) : h("p", { class: "m" }, "Nem találtam antikváriumot."),
      h("h3", null, "Könyvesboltok"), g.konyvesboltok.length ? g.konyvesboltok.map(b => boltKartya(u, b)) : h("p", { class: "m" }, "Nem találtam könyvesboltot."),
      h("p", { class: "m" }, `Források: saját Kis herceg-katalógus, OpenStreetMap/Photon (${lek(g.lekerve)}). © OpenStreetMap contributors (ODbL)`)]);
  },
  csomag(u) {
    const w = kell("ido:" + u.id, `/api/ut/${u.id}/idojaras`);
    const kulcs = "csomag:" + u.id, x = kell(kulcs, `/api/ut/${u.id}/csomag`);
    if (w.adat && x.adat && !w.atvezetve) { // megjött az időadat: a lista egyszer, csendben frissül hozzá
      w.atvezetve = true;
      api("GET", `/api/ut/${u.id}/csomag`).then(a => { D[kulcs] = { adat: a }; rajz(); }).catch(() => { /* marad a mostani lista */ });
    }
    return [h("h3", null, "Idő és ruha"), ...tolt(w, idoBlokk).flat(), h("h3", null, "Csomaglista"), ...tolt(x, c => [h("p", { class: "m" }, c.ido_alapjan ? "A ruhaféléket az időadathoz igazítottam. " : c.fok == null ? "" : `${c.fok} °C körüli napokra, `, u.ejszaka != null ? u.ejszaka + " éjre." : ""),
      c.csomag.categories.map(k => [h("h3", null, k.name), k.items.map(it => h("label", { class: "pipa" }, h("input", { type: "checkbox", checked: it.kesz, onchange: async ev => { const r = await muvelet(() => api("POST", `/api/ut/${u.id}/csomag`, { id: it.id, kesz: ev.target.checked })); if (r) { D["csomag:" + u.id] = { adat: r }; if (ev.target.checked) { mentve(u.id); rajz(); } } else ev.target.checked = !ev.target.checked; } }), h("span", null, it.quantity > 1 ? `${it.quantity} ${it.unit} ` : "", it.name, it.essential ? " ★" : "")))])]).flat()];
  },
};
// ---- idő és ruha (az előrejelzés és az „ilyenkor szokásos” mindig külön jelölve)
const fokt = n => n == null ? "?" : String(n).replace("-", "−");
const tolIg = (a, b) => a === b ? `${fokt(a)} °C` : `${fokt(a)}…${fokt(b)} °C`;
const POLLEN_HIANY = "pollen: nincs adat";
function kornyezet(n) {
  const ki = [], uv = n.uv, l = n.levego, p = n.pollen;
  if (uv) ki.push(`UV ${tiz(uv.max)} (${uv.kategoria})${uv.kerulendo ? `, ${uv.kerulendo[0]}–${uv.kerulendo[1]} óra között jobb az árnyék` : ""}`);
  if (l && l.szo) ki.push(`levegő: ${l.szo}${l.aqi > 40 ? ` (PM2,5 ${l.pm25 == null ? "nincs adat" : `${l.pm25} µg/m³, ${l.pm25_szo}`}; ózon ${l.ozon == null ? "nincs adat" : `${l.ozon} µg/m³, ${l.ozon_szo}`})` : ""}`);
  else ki.push("levegő: még nincs adat");
  ki.push(p && p.allapot === "adat" ? (p.fajok.length ? "pollen: " + p.fajok.map(f => `${f.nev} (${f.szint})`).join(", ") : "pollen: a mért fajokból egyik sem számottevő") : POLLEN_HIANY);
  return ki.join(" · ");
}
function napKartya(n) {
  const cim = datS(n.datum + "T00:00");
  if (n.tipus === "elmult") return h("div", { class: "kartya" }, h("b", null, cim), h("p", { class: "m" }, "Ez a nap már elmúlt."));
  if (n.tipus === "nincs") return h("div", { class: "kartya" }, h("b", null, cim), h("p", { class: "m" }, "Erre a napra még nincs adat."));
  const sz = n.tipus === "szokasos", e = n.hoerzet, r = n.ruha;
  const eso = n.eso_esely == null ? "eső: nincs adat" : sz ? `eső esélye kb. ${Math.round(n.eso_esely / 10) * 10}%` : `eső esélye ${n.eso_esely}%`;
  const reteg = (nev, l) => l.length ? h("li", null, h("b", null, nev + ": "), l.join(", ")) : null;
  return h("div", { class: "kartya idonap" },
    h("div", { class: "fej" }, h("b", null, cim), h("span", { class: "jel" }, sz ? "ilyenkor szokásos" : "előrejelzés")),
    h("p", null, sz ? `Nappal jellemzően ${tolIg(n.max_sav[0], n.max_sav[1])}, hajnalban ${tolIg(n.min_sav[0], n.min_sav[1])}` : `${tolIg(n.min, n.max)}`,
      ` · ${eso}${n.ho ? ", havazhat" : ""} · szél ${n.szel == null ? "nincs adat" : n.szel + " km/h"}`),
    h("p", { class: "m" }, `Hőérzet: reggel ${fokt(e.reggel)}°, délután ${fokt(e.delutan)}°, este ${fokt(e.este)}°`),
    r ? h("ul", { class: "retegek" }, reteg("Alap", r.alap), reteg("Rá", r.kozepso), reteg("Kívül", r.kulso), reteg("Még", r.kiegeszito)) : h("p", { class: "m" }, "Öltözékhez nincs elég adat."),
    r && r.levehet.length ? h("p", { class: "m" }, "Délutánra levehető: " + r.levehet.join(", ") + ".") : null,
    h("p", { class: "m" }, kornyezet(n)),
    n.ablak ? h("p", { class: "ok" }, `Szabadban a legjobb: ${n.ablak.tol}–${n.ablak.ig} óra (máskor ${n.ablak.miert.join(", ")}).`) : null);
}
function idoBlokk(d) {
  if (!d.elerheto) return [h("p", { class: "m" }, d.uzenet)];
  const hatra = d.napok.filter(n => n.tipus !== "elmult");
  if (!hatra.length) return [h("p", { class: "m" }, "Ez az út már elmúlt, időadat nem kell hozzá.")];
  const db = t => hatra.filter(n => n.tipus === t).length;
  const ossz = (lista, cim) => {
    if (!lista.length) return null;
    const esos = lista.filter(n => n.eso_esely >= 50).length;
    return h("p", null, h("b", null, cim + ": "), `${tolIg(Math.min(...lista.map(n => n.min)), Math.max(...lista.map(n => n.max)))}${esos ? `, ${esos} napon valószínű eső` : ""}`);
  };
  const o = d.osszegzes, idok = Object.entries(d.lekerve), nevek = { elorejelzes: "előrejelzés", levego: "levegő", szokasos: "múlt évek" };
  return [
    ...d.uzenetek.map(t => figy(t)),
    h("div", { class: "kartya" },
      ossz(hatra.filter(n => n.tipus === "elorejelzes"), `Előrejelzés (${db("elorejelzes")} nap)`),
      ossz(hatra.filter(n => n.tipus === "szokasos"), `Ilyenkor szokásos (${db("szokasos")} nap)`),
      db("nincs") ? h("p", { class: "m" }, `${db("nincs")} napra még nincs adat.`) : null,
      o ? [h("p", null, h("b", null, "Utazáskor viseld: "), o.viseld.join(", ") + "."),
        h("p", null, h("b", null, "Kézipoggyászba, fejenként (40×30×20 cm): "), o.taska.join(", ") + "."),
        o.megjegyzes.map(m => h("p", { class: "m" }, m))] : h("p", { class: "m" }, "Ruhatanácshoz még nincs elég adat.")),
    h("details", { open: A.idonap, ontoggle: ev => { A.idonap = ev.target.open; ment(); } }, h("summary", null, "Napról napra"), d.napok.map(napKartya)),
    h("p", { class: "m" }, `Adat: Open-Meteo (CC BY 4.0), levegő és pollen: Copernicus Atmosphere Monitoring Service (CAMS). ${idok.map(([k, v]) => `${nevek[k]}: ${lek(v)}`).join("; ")}. A „szokásos” az utolsó 3 év azonos napjaiból (±5 nap) számolt jellemző érték, nem előrejelzés. Általános tájékoztatás, nem orvosi tanács.`),
    h("p", null, kulso("https://open-meteo.com/", "Open-Meteo"), " ", kulso("https://atmosphere.copernicus.eu/", "Copernicus CAMS"))];
}
const tempoNote = () => h("p", { class: "m" }, "A terv a nyitvatartáshoz igazodik; az ismeretlen nyitvatartású helyet jelöljük.");
const boltKartya = (u, b) => h("div", { class: "kartya " + (b.a_tervben ? "kesz" : "") },
  h("div", { class: "fej" }, h("b", null, b.nev), h("span", { class: "m" }, `${tiz(b.tavolsag_km)} km a központtól`)), h("p", { class: "m" }, b.cim || ""),
  h("p", { class: "m" }, "Nyitvatartás és telefon: ismeretlen"),
  h("div", { class: "sor" }, h("button", { class: "gomb " + (b.a_tervben ? "" : "fo"), "aria-pressed": String(b.a_tervben), onclick: async () => {
    const r = await valaszt(u, "antik", !b.a_tervben, { azon: b.azon, nev: b.nev, cim: b.cim, lat: b.lat, lon: b.lon });
    if (r) { delete D["herceg:" + u.id + mk(u)]; elfelejt(u.id); hang(!b.a_tervben ? b.nev + " bekerült a napi tervbe" : b.nev + " kivéve a napi tervből"); rajz(); }
  } }, b.a_tervben ? "✓ A napi tervben" : "Beveszem a napba"), terkep(b.nev, b.lat, b.lon, u.cim)));
function kartyaNode(k) {
  return h("div", { class: "kartya kartyaszoveg" },
    h("p", { class: "m" }, `${k.language_name_hu}${k.helyi ? "" : " (a helyi nyelvű kártya ehhez az országhoz még nincs)"}${k.ellenorizetlen ? " · " + k.felirat : ""}`),
    h("h4", { lang: k.code.toLowerCase() }, k.headline), h("p", { lang: k.code.toLowerCase() }, k.greeting), h("p", { lang: k.code.toLowerCase() }, k.body),
    h("h4", null, k.avoid_label), h("ul", { lang: k.code.toLowerCase() }, k.avoid_items.map(i => h("li", null, i))),
    h("h4", null, k.contamination_label), h("p", { lang: k.code.toLowerCase() }, k.contamination_text), h("p", { lang: k.code.toLowerCase() }, k.question), h("p", { lang: k.code.toLowerCase() }, k.thanks));
}
// a napi lista: egy sor egy elem; az étkezésnél a legközelebbi jelölt a szintjével és a figyelmeztetésével együtt
function napLista(elemek, u) {
  return elemek.map(e => {
    const hol = e.lat != null ? h("div", { class: "sor" }, terkep(e.nev, e.lat, e.lon, e.tipus === "program" ? u.cim : null), helyLinkek(e)) : null;
    if (e.tipus === "repter") return h("div", { class: "prog" }, h("time", null, e.kezd), h("div", null, h("b", null, e.nev), h("span", { class: "m" }, h("br"), e.leiras), hol));
    if (e.tipus === "szabad") return h("div", { class: "prog" }, h("time", null, e.kezd), h("div", null, h("span", { class: "m" }, `Szabad idő ${e.veg}-ig`)));
    const sajat = e.tipus === "fix" ? h("span", { class: "jel" }, "fix") : null;
    const ny = e.tipus === "program" ? (e.ismeretlen_nyitva ? h("span", { class: "m" }, h("br"), "nyitvatartás ismeretlen, nézd meg előtte") : h("span", { class: "m" }, h("br"), e.nyitva === "kulter" ? "kültér, bármikor" : "nyitva " + e.nyitva)) : null;
    const etel = e.tipus === "etkezes" ? (e.etel ? h("div", { class: "gm" }, h("p", null, "Legközelebbi gluténmentes jelölt: ", h("b", null, e.etel.nev), " ", h("span", { class: "m" }, `(${e.etel.ut})`)), gmJel(e.etel), h("div", { class: "sor" }, terkep(e.etel.nev, e.etel.lat, e.etel.lon, u.cim), hivas(e.etel.telefon), h("button", { class: "gomb", "data-fk": "etel-" + e.kezd, onclick: () => { A.ful = "etel"; rajz(); } }, "Összes hely"))) : h("p", { class: "m" }, "Gluténmentes jelölt: nincs adat (a radar nem elérhető vagy nincs közeli hely).")) : null;
    return h("div", { class: "prog" }, h("time", null, e.kezd || ""), h("div", null, h("b", null, e.nev), e.veg && e.kezd ? " " : "", e.veg && e.kezd && e.tipus !== "fix" ? h("span", { class: "m" }, `${e.perc} perc`) : null, e.veg && e.kezd && e.tipus === "fix" ? h("span", { class: "m" }, `${e.kezd}–${e.veg}`) : null, " ", sajat, e.csuszas ? h("span", { class: "m" }, ` · ${e.csuszas} percet csúszott`) : null, ny, etel, hol),
      e.odaut ? h("div", { class: "ut" }, "odaút: " + e.odaut) : null);
  });
}

// ---- rajzolás
function rajz() {
  const fokusz = document.activeElement && document.activeElement.dataset && document.activeElement.dataset.fk;
  const lap = LAP[A.lap] || LAP.fo;
  const [c, n] = lap();
  ment();
  $("#cim").textContent = c; document.title = c + " · Wander";
  const fej = [];
  if (OFFLINE) fej.push(h("div", { class: "figy", role: "status" }, `Mentett adat, ${mentIdo(OFFLINE)}. Nincs internet, a szerver nem érhető el.`));
  if (HIBA) fej.push(h("div", { class: "figy nagy", role: "alert" }, HIBA));
  $("#m").replaceChildren(...fej, ...[n].flat(9).filter(Boolean));
  $("#vissza").hidden = A.lap === "fo";
  const kb = $("#kik"), szem = D.szemelyek && D.szemelyek.adat ? D.szemelyek.adat : null;
  const fo = A.lap === "ut" && D["ut:" + A.ut] && D["ut:" + A.ut].adat ? D["ut:" + A.ut].adat.fo : (szem ? Math.max(1, utasIdk().length) : null);
  kb.hidden = A.lap === "kik";
  kb.replaceChildren(h("span", { "aria-hidden": "true" }, "👤"), fo == null ? " Kik?" : ` ${fo} fő`);
  kb.setAttribute("aria-label", fo == null ? "Kik mennek" : `Kik mennek: ${fo} fő`);
  const al = $("#also"); al.hidden = !(A.lap === "ut" && D["ut:" + A.ut] && D["ut:" + A.ut].adat);
  if (!al.hidden) {
    const u = D["ut:" + A.ut].adat, o = u.osszes;
    al.firstChild.replaceChildren(h("span", { class: "m" }, o.kivalasztott.length ? "✓ " + o.kivalasztott.join(", ") : "Még semmi nincs kiválasztva", o.nyitott.length ? [h("br"), "Nyitott: " + o.nyitott.join(", ")] : null, o.ismeretlen_ar.length ? [h("br"), o.ismeretlen_ar.length > 3 ? `Ár ismeretlen: ${o.ismeretlen_ar.length} tétel` : "Ár ismeretlen: " + o.ismeretlen_ar.join(", ")] : null),
      h("span", { class: "jobbra" }, h("b", { class: "szam" }, ft(o.ossz)), h("br"), h("span", { class: "m" }, `eddig, ${o.fo} főre`)));
  }
  if (fokusz) { const e = document.querySelector(`[data-fk="${CSS.escape(fokusz)}"]`); if (e) e.focus({ preventScroll: true }); }
}
kell("szemelyek", "/api/szemelyek");
rajz();

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => { /* offline használat nélkül is működik */ });
