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
    else if (k === "checked" || k === "disabled" || k === "selected" || k === "hidden") e[k] = true;
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const c of ch.flat(9)) { if (c == null || c === false) continue; e.append(c.nodeType ? c : document.createTextNode(String(c))); }
  if (ertek !== undefined) e.value = ertek;
  return e;
}
const kulso = (url, szoveg, cls) => (typeof url === "string" && url.startsWith("https://")) ?
  h("a", { class: cls || "gomb", href: url, target: "_blank", rel: "noopener noreferrer" }, szoveg, " ↗") : null;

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
const ALAP = { indult: false, lap: "fo", ful: "ut", ut: null, tempo: null, kikUt: null, utasok: null, varos: "", szl: "", szar: "", szn: "", fn: "Koncert", fd: "", fk: "15:00", fv: "17:00", vn: "", vk: "", vh: "", vszn: "", vszar: "", ukor: "", unev: "", uge: false, uemp: "kozepes", ido1: "", ido2: "", ...SZURO };
let A = { ...ALAP };
try { A = { ...ALAP, ...JSON.parse(sessionStorage.wander || "{}") }; } catch (e) { /* üres */ }
const ment = () => { try { sessionStorage.wander = JSON.stringify(A); } catch (e) { /* tele */ } };
const HELY = () => ({ lap: A.lap, ful: A.ful, ut: A.ut, kikUt: A.kikUt });
history.replaceState(HELY(), "");
addEventListener("popstate", e => { Object.assign(A, e.state || { lap: "fo" }); HIBA = null; rajz(); scrollTo(0, 0); });
function menj(lap, p) {
  if (p && p.ut !== undefined && p.ut !== A.ut) A.tempo = null;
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
const elfelejt = id => { for (const k of Object.keys(D)) if (k.startsWith(`napok:${id}`) || k === `ma:${id}`) delete D[k]; };
const utasIdk = () => { const sz = D.szemelyek && D.szemelyek.adat ? D.szemelyek.adat.szemelyek.map(s => s.id) : []; return A.utasok ? A.utasok.filter(i => sz.includes(i)) : sz; };

// ---- közös elemek
const HASZNOS = () => h("details", null, h("summary", null, "Mi az a hasznos óra?"), h("p", { class: "m" }, "Amennyit ténylegesen a városban tölthetsz: a 8 és 22 óra közti idő, az érkezés utáni első és a hazaindulás előtti két óra nélkül. A legjobb arány: a legtöbb hasznos óra az árért."));
const gmJel = g => h("div", { class: "gm" }, h("p", null, h("b", null, `${g.szint}. szint a ${g.szint_max}-ből`), " · ", g.jelentes), h("p", { class: "w" }, "⚠ ", g.figyelmeztetes));
const TIPUS = { restaurant: "étterem", cafe: "kávézó", bakery: "pékség", fast_food: "gyorsétterem", bar: "bár", pub: "kocsma", ice_cream: "fagylaltozó", confectionery: "cukrászda", pastry: "cukrászda", deli: "csemegebolt", food_court: "ételudvar", supermarket: "szupermarket" };
const tiz = n => n == null ? "?" : Number(n).toLocaleString("hu-HU", { maximumFractionDigits: 1 }), szam = n => Number(n || 0).toLocaleString("hu-HU");
const mezo = (cimke, input) => h("label", { class: "mezo" }, h("span", null, cimke), input);
const valasztoMezo = (id, cimke, lista, ertek, onch) => mezo(cimke, h("select", { id, onchange: ev => onch(ev.target.value) }, lista.map(([v, t]) => h("option", { value: v, selected: String(v) === String(ertek) }, t))));
const chip = (k, v, n) => h("button", { class: "chip", "aria-pressed": String(A[k] === v), onclick: () => { A[k] = v; rajz(); } }, n);
const terkep = (nev, lat, lon) => kulso(`https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(lat != null ? lat + "," + lon : nev)}`, "Térkép");
const figy = (...sz) => h("div", { class: "figy" }, ...sz);

function jegy(u, plusz) {
  const fok = u.fok == null ? "" : ` · ${HON[ho(u.oi)]} nappal ${u.fok} °C`;
  const herceg = u.herceg && u.herceg.length ? h("span", null, h("br"), h("span", { "aria-hidden": "true" }, "🌹"), " Helyi Kis herceg: ", u.herceg.map(x => x.magyar + (x.birtoklas === "megvan" ? " (megvan)" : x.birtoklas === "hianyzik" ? " (hiányzik)" : "")).join(", ")) : null;
  const oraSor = u.ora == null ? h("span", null, h("br"), u.ora_min ? `legalább ${u.ora_min} hasznos óra, pontos idő a kiválasztáskor` : "pontos idő a kiválasztáskor") : h("span", null, h("br"), `${Math.round(u.ora)} hasznos óra`);
  return h("button", { class: "jegy", onclick: () => ujUt({ ajanlat: { cel: u.cel, oi: u.oi, vi: u.vi } }) },
    h("span", null, h("b", null, u.varos), `${tart(u.oi, u.vi)} · ${u.ejszaka} éj`, h("br"), h("span", { class: "m" }, napok2(u.oi, u.vi), oraSor, fok, herceg)),
    h("span", { class: "ar" }, h("b", null, u.ar == null ? "ár ismeretlen" : ft(u.ar)), h("span", { class: "m" }, plusz || "oda-vissza/fő"), h("span", { class: "m" }, lek(u.lekerve))));
}
async function ujUt(adat) {
  const r = await muvelet(() => api("POST", "/api/ut", { ...adat, utasok: utasIdk() }));
  if (!r) return;
  D["ut:" + r.id] = { adat: r }; delete D.utak;
  menj("ut", { ut: r.id, ful: "ut", szl: "", szar: "", szn: "" });
}

// ---- lapok
const LAP = {
  fo() {
    const heti = kell("heti", "/api/hetiharom"), utak = kell("utak", "/api/utak");
    const CS = { hetvege: "Hétvége", hosszabb: "Hosszabb", meleg: "Meleg" };
    if (!A.indult && utak.adat) { // az út napjain ez nyílik meg elsőként
      A.indult = true;
      const t = utak.adat.utak.find(maVan);
      if (t) setTimeout(() => { Object.assign(A, { lap: "ma", ut: t.id }); history.replaceState(HELY(), ""); rajz(); }, 0);
    }
    return ["Wander", [
      h("h2", null, "Mit tudsz már?"),
      h("button", { class: "belepo", onclick: () => menj("hova") }, h("b", null, "Hova menjek?"), h("span", { class: "m" }, "Olcsó utak Budapestről, időszak és keret szerint")),
      h("button", { class: "belepo", onclick: () => menj("tudom") }, h("b", null, "Tudom, hova"), h("span", { class: "m" }, "Megkeresi, mikor érdemes menni")),
      h("button", { class: "belepo", onclick: () => menj("van") }, h("b", null, "Már van jegyem"), h("span", { class: "m" }, "A meglévő foglalás köré tervez")),
      ...tolt(utak, a => a.utak.length ? [h("h3", null, "Az utaid"), a.utak.map(u => h("button", { class: "belepo", onclick: () => menj("ut", { ut: u.id, ful: "ut" }) }, h("b", null, u.cim), h("span", { class: "m" }, u.kezdet && u.veg ? tart(u.kezdet + "T00:00", u.veg + "T00:00") : "")))] : []),
      h("h3", null, "A hét három útja"), h("p", { class: "m" }, "A tárolt ajánlatokból, a következő 2–12 hétből."),
      ...tolt(heti, a => a.utak.length ? a.utak.map(u => [h("p", { class: "m csoport" }, CS[u.csoport] || ""), jegy(u)]) : [h("p", { class: "m" }, "Még nincs elég tárolt ajánlat ehhez.")]),
      HASZNOS()]];
  },
  hova() {
    const q = new URLSearchParams({ ho: A.ho, ej: A.ej, max: A.max, fok: A.fok, rend: A.rend });
    const o = kell("ot:" + q, "/api/otletek?" + q);
    const akt = [A.ho && HO[A.ho], `legfeljebb ${ft(A.max)}`, A.fok && `legalább ${A.fok} °C`, A.ej && (A.ej === 2 ? "2–3 éj" : "4+ éj"), A.rend === "kh" && "van helyi Kis herceg"].filter(Boolean);
    const szur = (k, v) => { A[k] = isNaN(v) ? v : +v; rajz(); };
    return ["Hova menjek?", [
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
        HASZNOS(), h("p", { class: "m" }, "Az árak a tárolt ajánlatokból jönnek; mindegyik mellett ott a lekérés ideje.")])]];
  },
  tudom() {
    const v = kell("varosok", "/api/varosok");
    const lista = tolt(v, a => {
      if (!A.varos) A.varos = a.varosok.length ? a.varosok[0].iata : "";
      const m = A.varos ? kell("mikor:" + A.varos, "/api/mikor?cel=" + encodeURIComponent(A.varos)) : null;
      return [valasztoMezo("varos", "Hova?", a.varosok.map(x => [x.iata, x.nev]), A.varos, x => { A.varos = x; rajz(); }),
        h("h3", null, "Mikor érdemes?"), h("p", { class: "m" }, "Hetenként a legolcsóbb tárolt út."),
        ...(m ? tolt(m, b => b.idoszakok.length ? b.idoszakok.map((u, i) => jegy(u, i ? `+${ft(u.kulonbseg)}` : "a legolcsóbb")) : [h("p", { class: "m" }, "Erre a városra most nincs tárolt ajánlat.")]) : []), HASZNOS()];
    });
    return ["Tudom, hova", lista];
  },
  van() {
    const v = kell("varosok", "/api/varosok");
    const hely = h("p", { class: "hiba", id: "vh", role: "alert" });
    return ["Már van jegyem", [h("p", null, "Add meg, ami megvan: város, érkezés, hazaindulás, szállás. A többit köré tervezem."),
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
      !nap ? h("div", { class: "kartya" }, h("b", null, "Mára nincs terv"), h("p", { class: "m" }, "Az út napjai közül ez a nap kimaradt a tervből.")) : [
        most_van ? h("div", { class: "kartya kesz" }, h("p", { class: "m" }, "Most"), h("b", null, most_van.nev), h("p", { class: "m" }, `${most_van.kezd}–${most_van.veg}`)) : null,
        h("div", { class: "kartya" }, h("p", { class: "m" }, "Következő program"), kov ? [h("b", null, `${kov.kezd} · ${kov.nev}`),
          kov.odaut ? h("p", null, "Odaút: " + kov.odaut) : kov.leiras ? h("p", null, kov.leiras) : null,
          kov.tipus === "program" ? h("p", { class: "m" }, kov.ismeretlen_nyitva ? "Nyitvatartás ismeretlen, nézd meg előtte." : kov.nyitva === "kulter" ? "Kültér, bármikor." : "Nyitva " + kov.nyitva) : null,
          kov.lat != null ? h("div", { class: "sor" }, terkep(kov.nev, kov.lat, kov.lon)) : null] : h("p", null, "Mára nincs több program.")),
        h("div", { class: "kartya" }, h("p", { class: "m" }, etk ? `${etk.nev}-jelölt (${etk.kezd})` : "Étkezés"), etk ? (etk.etel ? [h("p", null, "Legközelebbi gluténmentes jelölt: ", h("b", null, etk.etel.nev), " ", h("span", { class: "m" }, `(${etk.etel.ut})`)), gmJel(etk.etel)] : h("p", { class: "m" }, radarUzenet || "Nincs közeli gluténmentes jelölt az adatban. Használd az étteremkártyát.")) : h("p", null, "Mára nincs több tervezett étkezés."))],
      h("h3", null, "Étteremkártya"), kartyaNode(m.kartya),
      nap ? [h("h3", null, "A mai nap"), napLista(nap.elemek, m)] : null,
      h("div", { class: "sor" }, h("button", { class: "gomb", onclick: () => menj("ut", { ut: A.ut, ful: "napok" }) }, "Az egész út"))]];
  },
  ut() {
    const x = kell("ut:" + A.ut, "/api/ut/" + A.ut);
    if (x.toltes || x.hiba) return ["Út", tolt(x, () => [])];
    const u = x.adat;
    if (!D["elotolt:" + u.id]) { // a Ma nézet és az offline adat előtöltése (a szerviz-worker menti)
      D["elotolt:" + u.id] = true;
      for (const r of ["ma", `napok?tempo=${u.tempo}`, "etel", "csomag"]) fetch(`/api/ut/${u.id}/${r}`, { cache: "no-store" }).catch(() => {});
    }
    return [u.cim, [
      h("p", { class: "m" }, `${u.oi ? tart(u.oi, u.vi) : tart(u.kezdet + "T00:00", u.veg + "T00:00")}${u.ejszaka != null ? ` · ${napok2(u.kezdet + "T00:00", u.veg + "T00:00")} · ${u.ejszaka} éj` : ""}${u.ora != null ? ` · ${Math.round(u.ora)} hasznos óra` : ""}`),
      maVan(u) ? h("button", { class: "gomb fo", onclick: () => menj("ma", { ut: u.id }) }, "Ma") : null,
      h("nav", { class: "ful", role: "tablist", "aria-label": "Az út részei" }, RESZ.map(([k, n]) => {
        const kesz = u.reszek[k] && u.reszek[k].kesz;
        return h("button", { role: "tab", class: kesz ? "kesz" : "", id: "t-" + k, "aria-controls": "panel", "aria-selected": String(A.ful === k), "aria-label": kesz ? `${n}, kiválasztva` : n, "data-fk": "t-" + k,
          onclick: () => { A.ful = k; history.replaceState(HELY(), ""); rajz(); scrollTo(0, 0); } }, n);
      })),
      h("div", { id: "panel", role: "tabpanel", "aria-labelledby": "t-" + A.ful }, FUL[A.ful](u))]];
  },
};

// ---- az út részei
const valaszt = async (u, resz, igen, extra) => {
  const r = await muvelet(() => api("POST", `/api/ut/${u.id}/valaszt`, { resz, igen, ...(extra || {}) }));
  if (r) { D["ut:" + u.id] = { adat: r }; if (resz === "ut") elfelejt(u.id); rajz(); }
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
    const r = u.reszek.szallas, sk = D["szallas:" + u.id];
    const hely = h("p", { class: "hiba", id: "szh", role: "alert" });
    const z = r.kesz;
    return [
      h("h3", null, "1. Keress"), h("p", { class: "m" }, `A dátum és a létszám (${u.fo} fő) már ki van töltve.`),
      h("div", { class: "sor" }, h("button", { class: "gomb fo", id: "szkeres", disabled: !u.keret.kulcs, onclick: async () => { const s = await muvelet(() => api("POST", `/api/ut/${u.id}/szallas`)); if (s) { D["szallas:" + u.id] = s; if (s.keret) u.keret.serpapi_maradek = s.keret.maradek; hang("Három szállás-javaslat érkezett."); rajz(); } } }, "Szállás-javaslatok"), keretSor(u)),
      u.linkek ? h("div", { class: "sor" }, kulso(u.linkek.booking, "Booking"), kulso(u.linkek.airbnb, "Airbnb")) : null,
      sk ? (sk.elerheto ? [sk.regi ? figy("Régi adat: a frissítés nem sikerült.") : null, sk.javaslatok.map(j => h("div", { class: "kartya" },
        h("div", { class: "fej" }, h("b", null, { legolcsobb: "Legolcsóbb", legjobb_helyen: "Legjobb helyen", legjobb_arany: "Legjobb arány" }[j.kategoria] || j.kategoria), h("b", { class: "szam" }, ft(j.fizetendo))),
        h("p", null, h("b", null, j.nev)), h("p", { class: "m" }, j.ado_ismeretlen ? "Az adó ismeretlen, a fizetendő ennél több lehet." : `Fizetendő adóval: ${ft(j.fizetendo)} (adó nélkül ${ft(j.ar)})`),
        h("p", { class: "m" }, j.indok), h("p", { class: "m" }, `${j.ertekeles != null ? `Értékelés ${tiz(j.ertekeles)} (${szam(j.ertekeles_db)} vélemény) · ` : "Értékelés nélkül · "}${tiz(j.tavolsag_km)} km a központtól · ${lek(j.lekerve)}`),
        h("div", { class: "sor" }, h("button", { class: "gomb", onclick: () => valaszt(u, "szallas", true, { ar: j.fizetendo, nev: j.nev, link: j.link || "", forras: "booking", ar_ideje: j.lekerve }) }, "Ezt választom"), kulso(j.link, "Booking")))), sk.javaslatok.length ? null : h("p", { class: "m" }, "Nem jött használható találat.")] : figy(sk.uzenet)) : null,
      h("h3", null, "2. Illeszd be, amit választottál"),
      h("div", { class: "kartya " + (z ? "kesz" : "") },
        r.kesz ? h("p", null, h("b", null, r.nev), " · ", ft(r.ar), " ", h("span", { class: "m" }, `(${r.forras === "booking" ? "Booking" : "kézi"}, ${lek(r.ar_ideje)})`)) : null,
        mezo("Szállás neve (nem kötelező)", h("input", { id: "szn", value: A.szn, maxlength: 120, disabled: z, oninput: ev => { A.szn = ev.target.value; ment(); } })),
        mezo("Link (nem kötelező)", h("input", { id: "szl", type: "url", value: A.szl, placeholder: "https://…", disabled: z, oninput: ev => { A.szl = ev.target.value; ment(); } })),
        mezo("Teljes ár forintban", h("input", { id: "szar", inputmode: "numeric", value: A.szar, placeholder: "például 60000", disabled: z, "aria-describedby": "szh", oninput: ev => { A.szar = ev.target.value; ment(); } })), hely,
        z ? h("span", null, h("span", { class: "ok" }, "✓ Kiválasztva"), " ", h("button", { class: "gomb", onclick: () => valaszt(u, "szallas", false) }, "Módosítom")) :
          h("button", { class: "gomb fo", id: "szkesz", onclick: () => {
            const n = A.szar.replace(/[\s.]|Ft/gi, "");
            if (!/^[1-9]\d{2,7}$/.test(n)) { hely.textContent = "Írd be a teljes árat számmal, például 60000."; $("#szar").focus(); return; }
            if (A.szl.trim() && !/^https:\/\//.test(A.szl.trim())) { hely.textContent = "A link https:// címmel kezdődjön."; $("#szl").focus(); return; }
            hely.textContent = ""; valaszt(u, "szallas", true, { ar: n, nev: A.szn, link: A.szl.trim(), forras: "kézi" });
          } }, "Ez lesz a szállás"))];
  },
  napok(u) {
    const q = `${A.tempo || u.tempo}`;
    const x = kell(`napok:${u.id}:${q}`, `/api/ut/${u.id}/napok?tempo=${q}`);
    const napok = napokKozott(u.kezdet, u.veg);
    if (!A.fd || !napok.includes(A.fd)) A.fd = napok[Math.min(1, napok.length - 1)];
    const eh = h("p", { class: "hiba", id: "eh", role: "alert" });
    const tempoSor = h("div", { class: "sor", role: "group", "aria-label": "Tempó" }, [["laza", "Laza"], ["kozepes", "Közepes"], ["feszes", "Feszes"]].map(([k, n]) =>
      h("button", { class: "chip", "aria-pressed": String(q === k), onclick: () => { A.tempo = k; elfelejt(u.id); rajz(); } }, n)));
    const fixek = u.fixek.map(e => h("div", { class: "sor" }, h("span", null, h("b", null, e.nev), ` · ${datS(e.nap + "T00:00")} ${e.kezd}–${e.veg}`), h("button", { class: "gomb", "aria-label": `${e.nev} kivétele`, onclick: async () => { const r = await muvelet(() => api("POST", `/api/ut/${u.id}/fix/${e.id}/ki`)); if (r) { D["ut:" + u.id] = { adat: r }; elfelejt(u.id); rajz(); } } }, "Kiveszem")));
    const urlap = h("details", { id: "ujesem" }, h("summary", null, "+ Fix program (koncert, jegy, találkozó)"),
      mezo("Mi az?", h("input", { id: "fn", value: A.fn, maxlength: 80, oninput: ev => { A.fn = ev.target.value; ment(); } })),
      h("div", { class: "ketto" }, valasztoMezo("fd", "Nap", napok.map(d => [d, datS(d + "T00:00")]), A.fd, v => { A.fd = v; ment(); }),
        mezo("Kezdete", h("input", { id: "fk", type: "time", value: A.fk, oninput: ev => { A.fk = ev.target.value; ment(); } })), mezo("Vége", h("input", { id: "fv", type: "time", value: A.fv, oninput: ev => { A.fv = ev.target.value; ment(); } }))), eh,
      h("button", { class: "gomb fo", id: "ehozz", onclick: async () => {
        eh.textContent = "";
        const r = await muvelet(async () => { try { return await api("POST", `/api/ut/${u.id}/fix`, { nev: A.fn, nap: A.fd, kezd: A.fk, veg: A.fv }); } catch (e) { eh.textContent = e.message; return null; } });
        if (r) { D["ut:" + u.id] = { adat: r }; elfelejt(u.id); rajz(); hang("Újraterveztem a napot."); }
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
    const x = kell("etel:" + u.id, `/api/ut/${u.id}/etel`);
    return tolt(x, e => [
      figy("⚠ Egyik jelzés sem ígéret. Indulás előtt minden helyet hívj fel, és kérdezz rá a konyhára."),
      h("p", { class: "m" }, e.felirat),
      e.elerheto ? [e.regi ? figy("Régi adat: a radar most nem volt elérhető.") : null, e.helyek.length ? e.helyek.map(g => h("div", { class: "kartya" },
        h("div", { class: "fej" }, h("b", null, g.nev), h("span", { class: "m" }, [TIPUS[g.tipus] || g.tipus, `${tiz(g.tavolsag_km)} km a központtól`].filter(Boolean).join(" · "))), gmJel(g),
        g.bizonyitek.length ? h("details", null, h("summary", null, "Mi áll mögötte?"), h("ul", { class: "m" }, g.bizonyitek.map(b => h("li", null, [b.cimke, b.ki, b.datum].filter(Boolean).join(" · "))))) : null,
        h("div", { class: "sor" }, terkep(g.nev, g.lat, g.lon), kulso(g.weboldal, "Weboldal")))) : h("p", { class: "m" }, "A radar ehhez a városhoz most nem ad 2. szintű vagy jobb helyet."),
        e.rejtett ? h("p", { class: "m" }, `${e.rejtett} gyengébb jelű hely nem látszik.`) : null,
        h("details", null, h("summary", null, "Mit jelentenek a szintek?"), h("ul", { class: "m" }, h("li", null, h("b", null, "4 a 4-ből: "), "dedikáltként vagy tanúsítottként jelölt hely, és ellenőrző jel is van."), h("li", null, h("b", null, "3: "), "legalább két független forrás egybevág."), h("li", null, h("b", null, "2: "), "vannak pozitív jelek, de legfeljebb egy független forrás áll mögöttük. Nem megerősített."), h("li", null, h("b", null, "0–1: "), "nincs vagy alig van adat. Ezek itt nem látszanak."))),
        h("p", { class: "m" }, `A gluténmentes radar adata, ${lek(e.lekerve)}. ${e.megjeloles || ""}`)] :
        h("div", { class: "kartya" }, h("b", null, "A gluténmentes helyek most nem látszanak"), h("p", null, e.uzenet), h("p", { class: "m" }, "Más forrásból nem pótoljuk. Az étteremkártya ettől még használható.")),
      h("h3", null, "Étteremkártya"), kartyaNode(e.kartya)]);
  },
  herceg(u) {
    const x = kell("herceg:" + u.id, `/api/ut/${u.id}/herceg`);
    return tolt(x, g => [
      h("h3", null, "Itt ezt keresd"),
      g.valtozatok.length ? g.valtozatok.map(v => h("div", { class: "kartya " + (v.megvan_jel ? "kesz" : "") }, h("b", null, `${v.magyar} Kis herceg`),
        v.birtoklas === "megvan" ? h("p", { class: "ok" }, "✓ Megvan a gyűjteményedben") : v.birtoklas === "hianyzik" ? h("p", null, "Hiányzik a gyűjteményedből") : null,
        h("div", { class: "sor" }, h("button", { class: "gomb", "aria-pressed": String(!!v.megvan_jel), onclick: async () => { const r = await valaszt(u, "megvan", !v.megvan_jel, { azon: v.azon }); if (r) delete D["herceg:" + u.id]; } }, v.megvan_jel ? "✓ Megvan" : "Megvan már")))) :
        h("div", { class: "kartya" }, h("b", null, g.katalogus ? "Ehhez a városhoz nincs külön helyi változat" : "A gyűjtemény-katalógus nincs megadva"), h("p", { class: "m" }, g.katalogus ? "Az ország nyelvén megjelent régi és különleges kiadásokat nézd az antikváriumokban." : "Ezért a helyi változatok nem látszanak.")),
      h("p", { class: "m" }, g.kiadasok_megjegyzes),
      g.jelzesek.length ? figy("A boltkeresés most nem teljes: " + g.jelzesek.join("; ")) : null,
      h("h3", null, "Antikváriumok"), h("p", { class: "m" }, "Régi és különleges kiadásokhoz. A nyitvatartásuk és a telefonszámuk ismeretlen, nézd meg előtte."),
      g.antikvariumok.length ? g.antikvariumok.map(b => boltKartya(u, b)) : h("p", { class: "m" }, "Nem találtam antikváriumot."),
      h("h3", null, "Könyvesboltok"), g.konyvesboltok.length ? g.konyvesboltok.map(b => boltKartya(u, b)) : h("p", { class: "m" }, "Nem találtam könyvesboltot."),
      h("p", { class: "m" }, `Források: saját Kis herceg-katalógus, OpenStreetMap/Photon (${lek(g.lekerve)}). © OpenStreetMap contributors (ODbL)`)]);
  },
  csomag(u) {
    const x = kell("csomag:" + u.id, `/api/ut/${u.id}/csomag`);
    return tolt(x, c => [h("p", { class: "m" }, `${c.fok == null ? "" : `${c.fok} °C körüli napokra, `}${u.ejszaka != null ? u.ejszaka + " éjre." : ""}`),
      c.csomag.categories.map(k => [h("h3", null, k.name), k.items.map(it => h("label", { class: "pipa" }, h("input", { type: "checkbox", checked: it.kesz, onchange: async ev => { const r = await muvelet(() => api("POST", `/api/ut/${u.id}/csomag`, { id: it.id, kesz: ev.target.checked })); if (r) D["csomag:" + u.id] = { adat: r }; else ev.target.checked = !ev.target.checked; } }), h("span", null, it.quantity > 1 ? `${it.quantity} ${it.unit} ` : "", it.name, it.essential ? " ★" : "")))])]);
  },
};
const tempoNote = () => h("p", { class: "m" }, "A terv a nyitvatartáshoz igazodik; az ismeretlen nyitvatartású helyet jelöljük.");
const boltKartya = (u, b) => h("div", { class: "kartya " + (b.a_tervben ? "kesz" : "") },
  h("div", { class: "fej" }, h("b", null, b.nev), h("span", { class: "m" }, `${tiz(b.tavolsag_km)} km a központtól`)), h("p", { class: "m" }, b.cim || ""),
  h("p", { class: "m" }, "Nyitvatartás és telefon: ismeretlen"),
  h("div", { class: "sor" }, h("button", { class: "gomb " + (b.a_tervben ? "" : "fo"), "aria-pressed": String(b.a_tervben), onclick: async () => {
    const r = await valaszt(u, "antik", !b.a_tervben, { azon: b.azon, nev: b.nev, cim: b.cim, lat: b.lat, lon: b.lon });
    if (r) { delete D["herceg:" + u.id]; elfelejt(u.id); hang(!b.a_tervben ? b.nev + " bekerült a napi tervbe" : b.nev + " kivéve a napi tervből"); rajz(); }
  } }, b.a_tervben ? "✓ A napi tervben" : "Beveszem a napba"), terkep(b.nev, b.lat, b.lon)));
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
    if (e.tipus === "repter") return h("div", { class: "prog" }, h("time", null, e.kezd), h("div", null, h("b", null, e.nev), h("span", { class: "m" }, h("br"), e.leiras)));
    if (e.tipus === "szabad") return h("div", { class: "prog" }, h("time", null, e.kezd), h("div", null, h("span", { class: "m" }, `Szabad idő ${e.veg}-ig`)));
    const sajat = e.tipus === "fix" ? h("span", { class: "jel" }, "fix") : null;
    const ny = e.tipus === "program" ? (e.ismeretlen_nyitva ? h("span", { class: "m" }, h("br"), "nyitvatartás ismeretlen, nézd meg előtte") : h("span", { class: "m" }, h("br"), e.nyitva === "kulter" ? "kültér, bármikor" : "nyitva " + e.nyitva)) : null;
    const etel = e.tipus === "etkezes" ? (e.etel ? h("div", { class: "gm" }, h("p", null, "Legközelebbi gluténmentes jelölt: ", h("b", null, e.etel.nev), " ", h("span", { class: "m" }, `(${e.etel.ut})`)), gmJel(e.etel), h("button", { class: "gomb", "data-fk": "etel-" + e.kezd, onclick: () => { A.ful = "etel"; rajz(); } }, "Összes hely")) : h("p", { class: "m" }, "Gluténmentes jelölt: nincs adat (a radar nem elérhető vagy nincs közeli hely).")) : null;
    return h("div", { class: "prog" }, h("time", null, e.kezd || ""), h("div", null, h("b", null, e.nev), e.veg && e.kezd ? " " : "", e.veg && e.kezd && e.tipus !== "fix" ? h("span", { class: "m" }, `${e.perc} perc`) : null, e.veg && e.kezd && e.tipus === "fix" ? h("span", { class: "m" }, `${e.kezd}–${e.veg}`) : null, " ", sajat, e.csuszas ? h("span", { class: "m" }, ` · ${e.csuszas} percet csúszott`) : null, ny, etel),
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
    al.firstChild.replaceChildren(h("span", { class: "m" }, o.kivalasztott.length ? "✓ " + o.kivalasztott.join(", ") : "Még semmi nincs kiválasztva", o.nyitott.length ? [h("br"), "Nyitott: " + o.nyitott.join(", ")] : null, o.ismeretlen_ar.length ? [h("br"), "Ár ismeretlen: " + o.ismeretlen_ar.join(", ")] : null),
      h("span", { class: "jobbra" }, h("b", { class: "szam" }, ft(o.ossz)), h("br"), h("span", { class: "m" }, `eddig, ${o.fo} főre`)));
  }
  if (fokusz) { const e = document.querySelector(`[data-fk="${CSS.escape(fokusz)}"]`); if (e) e.focus({ preventScroll: true }); }
}
kell("szemelyek", "/api/szemelyek");
rajz();

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => { /* offline használat nélkül is működik */ });
