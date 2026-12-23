"""Offline, zero-CDN, sötét/világos és nyomtatható HTML renderelő."""

from __future__ import annotations

import html
from typing import Iterable

from . import CELIAC_DISCLAIMER, TRANSLATION_NOTICE_HU
from .cards import CELIAC_CARDS
from .models import (
    ACTIVITIES,
    ACTIVITY_LABELS,
    SEASON_LABELS,
    SEASONS,
    TRANSPORT_LABELS,
    TRANSPORTS,
    CeliacCard,
    TripPlan,
)


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


_BASE_CSS = """
:root {
  --bg: #f6f7f9;
  --surface: #ffffff;
  --surface-alt: #eef1f5;
  --text: #161b22;
  --muted: #57606a;
  --border: #d0d7de;
  --accent: #0f766e;
  --accent-strong: #115e59;
  --accent-soft: #ccfbf1;
  --warn-bg: #fff8e1;
  --warn-border: #d97706;
  --warn-text: #78350f;
  --danger: #b91c1c;
  --shadow: 0 1px 3px rgba(15, 23, 42, 0.08);
  --radius: 12px;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #0d1117;
    --surface: #161b22;
    --surface-alt: #21262d;
    --text: #e6edf3;
    --muted: #8b949e;
    --border: #30363d;
    --accent: #2dd4bf;
    --accent-strong: #14b8a6;
    --accent-soft: rgba(45, 212, 191, 0.14);
    --warn-bg: rgba(217, 119, 6, 0.16);
    --warn-border: #f59e0b;
    --warn-text: #fde68a;
    --danger: #f87171;
    --shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
  }
}
:root[data-theme="dark"] {
  --bg: #0d1117;
  --surface: #161b22;
  --surface-alt: #21262d;
  --text: #e6edf3;
  --muted: #8b949e;
  --border: #30363d;
  --accent: #2dd4bf;
  --accent-strong: #14b8a6;
  --accent-soft: rgba(45, 212, 191, 0.14);
  --warn-bg: rgba(217, 119, 6, 0.16);
  --warn-border: #f59e0b;
  --warn-text: #fde68a;
  --danger: #f87171;
  --shadow: 0 2px 8px rgba(0, 0, 0, 0.35);
}
* { box-sizing: border-box; }
html, body {
  margin: 0;
  padding: 0;
  background: var(--bg);
  color: var(--text);
  font-family: system-ui, -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  line-height: 1.5;
}
a { color: var(--accent); text-decoration: none; }
a:hover { text-decoration: underline; }
.wrap {
  max-width: 1040px;
  margin: 0 auto;
  padding: 1.25rem 1rem 3rem;
}
header.hero {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 1.25rem 1.4rem;
  box-shadow: var(--shadow);
  margin-bottom: 1rem;
}
.hero-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: flex-start;
  gap: 0.75rem;
}
h1 { margin: 0 0 0.3rem; font-size: 1.65rem; line-height: 1.2; }
h2 { margin: 0 0 0.75rem; font-size: 1.25rem; }
h3 { margin: 0 0 0.5rem; font-size: 1.02rem; }
.meta {
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
  margin-top: 0.5rem;
}
.pill {
  display: inline-block;
  font-size: 0.82rem;
  padding: 0.2rem 0.6rem;
  border-radius: 999px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  color: var(--text);
}
.pill.accent {
  background: var(--accent-soft);
  border-color: var(--accent);
  color: var(--text);
  font-weight: 600;
}
.pill.warn {
  background: var(--warn-bg);
  border-color: var(--warn-border);
  color: var(--warn-text);
  font-weight: 600;
}
.actions {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  align-items: center;
}
button, .btn {
  display: inline-flex;
  align-items: center;
  gap: 0.35rem;
  font: inherit;
  font-size: 0.88rem;
  font-weight: 600;
  padding: 0.45rem 0.85rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  color: var(--text);
  cursor: pointer;
  text-decoration: none;
}
button:hover, .btn:hover { border-color: var(--accent); text-decoration: none; }
button.primary, .btn.primary {
  background: var(--accent);
  border-color: var(--accent);
  color: #042f2e;
}
:root:not([data-theme="dark"]) button.primary,
:root:not([data-theme="dark"]) .btn.primary {
  color: #ffffff;
}
.disclaimer {
  margin-top: 0.85rem;
  padding: 0.65rem 0.9rem;
  border-radius: 8px;
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  color: var(--warn-text);
  font-size: 0.88rem;
}
.grid-2 {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
  gap: 1rem;
  margin-bottom: 1rem;
}
.panel {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 1.1rem 1.25rem;
  box-shadow: var(--shadow);
  margin-bottom: 1rem;
}
.grid-2 .panel { margin-bottom: 0; }
.progress-wrap {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 0.6rem;
  margin-bottom: 0.75rem;
}
.progress-bar {
  width: 100%;
  height: 10px;
  border-radius: 999px;
  background: var(--surface-alt);
  overflow: hidden;
  border: 1px solid var(--border);
}
.progress-fill {
  height: 100%;
  width: 0%;
  background: var(--accent);
  transition: width 0.2s ease;
}
.cat-block {
  margin-top: 1rem;
  border-top: 1px solid var(--border);
  padding-top: 0.85rem;
}
.cat-block:first-of-type { border-top: 0; padding-top: 0.25rem; }
.cat-head {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  margin-bottom: 0.45rem;
}
.cat-count { font-size: 0.82rem; color: var(--muted); }
ul.pack-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 0.35rem;
}
li.pack-item {
  display: flex;
  align-items: flex-start;
  gap: 0.6rem;
  padding: 0.45rem 0.6rem;
  border-radius: 8px;
  background: var(--surface-alt);
  border: 1px solid transparent;
}
li.pack-item.checked { opacity: 0.62; }
li.pack-item.checked .item-name { text-decoration: line-through; }
li.pack-item.hidden-item { display: none; }
li.pack-item input[type="checkbox"] {
  margin-top: 0.25rem;
  width: 1.05rem;
  height: 1.05rem;
  accent-color: var(--accent);
  flex-shrink: 0;
}
.item-body { flex: 1; min-width: 0; }
.item-name { font-weight: 500; }
.item-qty {
  font-size: 0.82rem;
  font-weight: 600;
  color: var(--accent);
  margin-left: 0.35rem;
}
.item-star {
  font-size: 0.78rem;
  font-weight: 700;
  color: var(--warn-border);
  margin-left: 0.3rem;
}
.item-note { font-size: 0.82rem; color: var(--muted); margin-top: 0.1rem; }
.deadline-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: grid;
  gap: 0.5rem;
}
.deadline-list li {
  display: grid;
  grid-template-columns: 96px 1fr;
  gap: 0.65rem;
  align-items: baseline;
  font-size: 0.92rem;
}
.dl-date {
  font-variant-numeric: tabular-nums;
  font-weight: 700;
  color: var(--accent);
}
.dl-note { font-size: 0.8rem; color: var(--muted); }
.tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin-bottom: 0.85rem;
}
.tab-btn {
  padding: 0.35rem 0.68rem;
  font-size: 0.84rem;
}
.tab-btn.active {
  background: var(--accent);
  border-color: var(--accent);
  color: #ffffff;
}
:root[data-theme="dark"] .tab-btn.active { color: #042f2e; }
.celiac-card {
  border: 2px solid var(--accent);
  border-radius: var(--radius);
  padding: 1.15rem 1.25rem;
  background: var(--surface);
}
.celiac-card[hidden] { display: none; }
.card-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 0.5rem;
  margin-bottom: 0.5rem;
}
.card-code {
  font-weight: 800;
  letter-spacing: 0.06em;
  font-size: 0.9rem;
  padding: 0.15rem 0.5rem;
  border-radius: 6px;
  background: var(--accent-soft);
}
.card-headline {
  font-size: 1.2rem;
  font-weight: 800;
  margin: 0.35rem 0 0.5rem;
  color: var(--text);
}
.card-avoid {
  margin: 0.5rem 0 0.75rem;
  padding-left: 1.2rem;
}
.card-avoid li { margin-bottom: 0.2rem; }
.card-contam {
  padding: 0.65rem 0.8rem;
  border-radius: 8px;
  background: var(--surface-alt);
  border-left: 4px solid var(--warn-border);
  margin: 0.6rem 0;
  font-size: 0.94rem;
}
.card-question { font-weight: 700; margin: 0.6rem 0 0.25rem; }
.card-thanks { color: var(--muted); font-style: italic; margin: 0; }
.card-footer-note {
  margin-top: 0.75rem;
  padding-top: 0.5rem;
  border-top: 1px dashed var(--border);
  font-size: 0.76rem;
  color: var(--muted);
}
.overlay {
  position: fixed;
  inset: 0;
  z-index: 100;
  background: var(--bg);
  padding: 1rem;
  overflow-y: auto;
  display: none;
}
.overlay.open { display: block; }
.overlay-inner {
  max-width: 720px;
  margin: 0 auto;
}
.overlay .celiac-card {
  font-size: 1.12rem;
  border-width: 3px;
}
.modal-backdrop {
  position: fixed;
  inset: 0;
  z-index: 90;
  background: rgba(0, 0, 0, 0.55);
  display: none;
  align-items: center;
  justify-content: center;
  padding: 1rem;
}
.modal-backdrop.open { display: flex; }
.modal {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  max-width: 520px;
  width: 100%;
  max-height: 90vh;
  overflow-y: auto;
  padding: 1.25rem;
  box-shadow: var(--shadow);
}
.field { margin-bottom: 0.8rem; }
.field label { display: block; font-weight: 600; font-size: 0.88rem; margin-bottom: 0.25rem; }
.field input[type="text"],
.field input[type="date"],
.field input[type="number"],
.field select {
  width: 100%;
  font: inherit;
  padding: 0.45rem 0.6rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--bg);
  color: var(--text);
}
.field-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0.65rem;
}
.check-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 0.45rem;
}
.check-chip {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  font-size: 0.85rem;
  padding: 0.3rem 0.6rem;
  border-radius: 8px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  cursor: pointer;
}
.muted { color: var(--muted); font-size: 0.86rem; }
footer.site-foot {
  margin-top: 1.5rem;
  text-align: center;
  font-size: 0.8rem;
  color: var(--muted);
}
@media print {
  body { background: #ffffff; color: #000000; }
  .no-print { display: none !important; }
  .wrap { max-width: none; padding: 0; }
  header.hero, .panel { box-shadow: none; border-color: #999999; break-inside: avoid; }
  li.pack-item { background: #ffffff; border-bottom: 1px solid #dddddd; border-radius: 0; }
  a { color: #000000; }
}
"""

_CARDS_PRINT_CSS = """
.cards-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 1rem;
}
.cut-card {
  border: 2px dashed var(--accent);
  border-radius: 10px;
  padding: 0.9rem 1rem;
  background: var(--surface);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  break-inside: avoid;
}
.cut-card .card-headline { font-size: 1.02rem; }
.cut-card .card-body,
.cut-card .card-avoid,
.cut-card .card-contam,
.cut-card .card-question,
.cut-card .card-thanks { font-size: 0.86rem; }
.cut-card[hidden] { display: none; }
@media print {
  @page { size: A4 portrait; margin: 8mm; }
  .cards-grid {
    grid-template-columns: 1fr 1fr;
    gap: 5mm;
  }
  .cut-card {
    border: 1.2pt dashed #333333;
    border-radius: 4pt;
    padding: 4.5mm;
    background: #ffffff;
    color: #000000;
    min-height: 86mm;
  }
  .cut-card .card-headline { font-size: 9.5pt; }
  .cut-card .card-body,
  .cut-card .card-avoid,
  .cut-card .card-contam,
  .cut-card .card-question,
  .cut-card .card-thanks { font-size: 7.8pt; line-height: 1.28; }
  .cut-card .card-contam { background: #f5f5f5; border-left-color: #333333; padding: 2.5mm; }
  .cut-card .card-footer-note { font-size: 6.5pt; }
}
"""

_TRIP_JS = """
(function() {
  const root = document.documentElement;
  const themeBtn = document.getElementById("theme-toggle");
  const savedTheme = localStorage.getItem("utazas-tervezo:theme");
  if (savedTheme === "dark" || savedTheme === "light") {
    root.setAttribute("data-theme", savedTheme);
  }
  if (themeBtn) {
    themeBtn.addEventListener("click", function() {
      const current = root.getAttribute("data-theme");
      const next = current === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      localStorage.setItem("utazas-tervezo:theme", next);
    });
  }

  const tripId = document.body.getAttribute("data-trip-id") || "default";
  const storageKey = "utazas-tervezo:" + tripId + ":checked";
  let checkedSet = new Set();
  try {
    const raw = localStorage.getItem(storageKey);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) checkedSet = new Set(parsed.map(String));
    }
  } catch (e) {}

  const boxes = Array.from(document.querySelectorAll("input.pack-box"));
  const progressText = document.getElementById("progress-text");
  const progressFill = document.getElementById("progress-fill");
  const onlyMissing = document.getElementById("only-missing");

  function saveState() {
    try {
      localStorage.setItem(storageKey, JSON.stringify(Array.from(checkedSet)));
    } catch (e) {}
  }

  function updateUI() {
    let done = 0;
    const hideChecked = onlyMissing && onlyMissing.checked;
    boxes.forEach(function(cb) {
      const li = cb.closest("li.pack-item");
      const isDone = checkedSet.has(cb.value);
      cb.checked = isDone;
      if (isDone) done++;
      if (li) {
        li.classList.toggle("checked", isDone);
        li.classList.toggle("hidden-item", Boolean(hideChecked && isDone));
      }
    });
    const total = boxes.length;
    const pct = total ? Math.round((done / total) * 100) : 0;
    if (progressText) progressText.textContent = done + " / " + total + " kész (" + pct + "%)";
    if (progressFill) progressFill.style.width = pct + "%";

    document.querySelectorAll(".cat-block").forEach(function(block) {
      const catBoxes = Array.from(block.querySelectorAll("input.pack-box"));
      const catDone = catBoxes.filter(function(b) { return b.checked; }).length;
      const badge = block.querySelector(".cat-count");
      if (badge) badge.textContent = catDone + " / " + catBoxes.length;
    });
  }

  boxes.forEach(function(cb) {
    cb.addEventListener("change", function() {
      if (cb.checked) checkedSet.add(cb.value);
      else checkedSet.delete(cb.value);
      saveState();
      updateUI();
    });
  });

  if (onlyMissing) {
    onlyMissing.addEventListener("change", updateUI);
  }

  const resetBtn = document.getElementById("reset-checks");
  if (resetBtn) {
    resetBtn.addEventListener("click", function() {
      checkedSet.clear();
      saveState();
      updateUI();
    });
  }
  updateUI();

  // Language tabs
  const tabBtns = Array.from(document.querySelectorAll(".tab-btn"));
  const cardEls = Array.from(document.querySelectorAll(".celiac-card[data-lang]"));
  let activeLang = tabBtns.length ? tabBtns[0].getAttribute("data-lang") : "HU";
  const initialActive = tabBtns.find(function(b) { return b.classList.contains("active"); });
  if (initialActive) activeLang = initialActive.getAttribute("data-lang") || activeLang;

  function selectLang(code) {
    activeLang = code;
    tabBtns.forEach(function(b) {
      const on = b.getAttribute("data-lang") === code;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", on ? "true" : "false");
    });
    cardEls.forEach(function(el) {
      el.hidden = el.getAttribute("data-lang") !== code;
    });
  }

  tabBtns.forEach(function(b) {
    b.addEventListener("click", function() {
      selectLang(b.getAttribute("data-lang") || "HU");
    });
  });

  // Fullscreen waiter overlay
  const fsBtn = document.getElementById("card-fullscreen");
  const overlay = document.getElementById("card-overlay");
  const overlayBody = document.getElementById("overlay-body");
  const overlayClose = document.getElementById("overlay-close");

  if (fsBtn && overlay && overlayBody) {
    fsBtn.addEventListener("click", function() {
      const active = document.querySelector('.celiac-card[data-lang="' + activeLang + '"]');
      if (!active) return;
      overlayBody.innerHTML = "";
      const clone = active.cloneNode(true);
      clone.hidden = false;
      overlayBody.appendChild(clone);
      overlay.classList.add("open");
    });
  }
  if (overlayClose && overlay) {
    overlayClose.addEventListener("click", function() {
      overlay.classList.remove("open");
    });
  }
  document.addEventListener("keydown", function(ev) {
    if (ev.key === "Escape") {
      if (overlay) overlay.classList.remove("open");
      const mb = document.getElementById("new-trip-modal");
      if (mb) mb.classList.remove("open");
    }
  });

  // New trip modal (server mode)
  const openModalBtn = document.getElementById("open-new-trip");
  const closeModalBtn = document.getElementById("close-new-trip");
  const modalBackdrop = document.getElementById("new-trip-modal");
  const newTripForm = document.getElementById("new-trip-form");
  const formError = document.getElementById("form-error");

  if (openModalBtn && modalBackdrop) {
    openModalBtn.addEventListener("click", function() { modalBackdrop.classList.add("open"); });
  }
  if (closeModalBtn && modalBackdrop) {
    closeModalBtn.addEventListener("click", function() { modalBackdrop.classList.remove("open"); });
  }
  if (newTripForm) {
    newTripForm.addEventListener("submit", async function(ev) {
      ev.preventDefault();
      if (formError) formError.textContent = "";
      const fd = new FormData(newTripForm);
      const activities = fd.getAll("activities");
      const tempRaw = String(fd.get("temp_c") || "").trim();
      const payload = {
        destination: String(fd.get("destination") || "").trim(),
        start_date: String(fd.get("start_date") || "").trim(),
        days: Number(fd.get("days") || 1),
        transport: String(fd.get("transport") || "vonat"),
        season: String(fd.get("season") || ""),
        activities: activities,
        temp_c: tempRaw === "" ? null : Number(tempRaw),
      };
      try {
        const resp = await fetch("/api/plan", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          if (formError) formError.textContent = data.error || "Hiba az utazás mentésekor.";
          return;
        }
        window.location.href = "/";
      } catch (err) {
        if (formError) formError.textContent = "Nem sikerült elérni a helyi szervert.";
      }
    });
  }
})();
"""

_CARDS_JS = """
(function() {
  const root = document.documentElement;
  const savedTheme = localStorage.getItem("utazas-tervezo:theme");
  if (savedTheme === "dark" || savedTheme === "light") {
    root.setAttribute("data-theme", savedTheme);
  }
  const themeBtn = document.getElementById("theme-toggle");
  if (themeBtn) {
    themeBtn.addEventListener("click", function() {
      const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
      root.setAttribute("data-theme", next);
      localStorage.setItem("utazas-tervezo:theme", next);
    });
  }
  const filters = Array.from(document.querySelectorAll("input.lang-filter"));
  function apply() {
    const active = new Set(filters.filter(function(f) { return f.checked; }).map(function(f) { return f.value; }));
    document.querySelectorAll(".cut-card[data-lang]").forEach(function(el) {
      el.hidden = !active.has(el.getAttribute("data-lang"));
    });
  }
  filters.forEach(function(f) { f.addEventListener("change", apply); });
  const allBtn = document.getElementById("select-all");
  const noneBtn = document.getElementById("select-none");
  if (allBtn) allBtn.addEventListener("click", function() { filters.forEach(function(f) { f.checked = true; }); apply(); });
  if (noneBtn) noneBtn.addEventListener("click", function() { filters.forEach(function(f) { f.checked = false; }); apply(); });
})();
"""


def _render_card_inner(card: CeliacCard) -> str:
    badge = (
        '<span class="pill accent">HU alap</span>'
        if card.verified
        else f'<span class="pill warn">{_e(TRANSLATION_NOTICE_HU)}</span>'
    )
    avoid_li = "".join(f"<li>{_e(item)}</li>" for item in card.avoid_items)
    return (
        f'<div class="card-head">'
        f'  <span class="card-code">{_e(card.code)} · {_e(card.language_name_native)}</span>'
        f'  {badge}'
        f'</div>'
        f'<div class="card-headline">{_e(card.headline)}</div>'
        f'<p class="card-body">{_e(card.greeting)} {_e(card.body)}</p>'
        f'<strong>{_e(card.avoid_label)}</strong>'
        f'<ul class="card-avoid">{avoid_li}</ul>'
        f'<div class="card-contam"><strong>{_e(card.contamination_label)}</strong> {_e(card.contamination_text)}</div>'
        f'<p class="card-question">{_e(card.question)}</p>'
        f'<p class="card-thanks">{_e(card.thanks)}</p>'
        f'<div class="card-footer-note">{_e(card.language_name_hu)} · {_e(CELIAC_DISCLAIMER)}</div>'
    )


def _render_builder_form(default_dest: str = "", default_start: str = "2027-01-15", default_days: int = 3) -> str:
    transport_opts = "".join(
        f'<option value="{_e(t)}">{_e(TRANSPORT_LABELS[t])}</option>' for t in TRANSPORTS
    )
    season_opts = '<option value="">Automatikus (dátumból)</option>' + "".join(
        f'<option value="{_e(s)}">{_e(SEASON_LABELS[s])}</option>' for s in SEASONS
    )
    act_checks = "".join(
        f'<label class="check-chip">'
        f'  <input type="checkbox" name="activities" value="{_e(a)}"{" checked" if a == "varosnezes" else ""}>'
        f'  {_e(ACTIVITY_LABELS[a])}'
        f'</label>'
        for a in ACTIVITIES
    )
    return f"""
    <form id="new-trip-form">
      <div class="field">
        <label for="f-dest">Úti cél (város / régió)</label>
        <input id="f-dest" name="destination" type="text" required maxlength="120" value="{_e(default_dest)}" placeholder="pl. Bécs">
      </div>
      <div class="field-row">
        <div class="field">
          <label for="f-start">Indulás</label>
          <input id="f-start" name="start_date" type="date" required value="{_e(default_start)}">
        </div>
        <div class="field">
          <label for="f-days">Napok száma</label>
          <input id="f-days" name="days" type="number" min="1" max="90" required value="{_e(default_days)}">
        </div>
      </div>
      <div class="field-row">
        <div class="field">
          <label for="f-transport">Közlekedés</label>
          <select id="f-transport" name="transport">{transport_opts}</select>
        </div>
        <div class="field">
          <label for="f-season">Évszak</label>
          <select id="f-season" name="season">{season_opts}</select>
        </div>
      </div>
      <div class="field">
        <label for="f-temp">Várható átlaghőmérséklet (°C, opcionális)</label>
        <input id="f-temp" name="temp_c" type="number" step="0.5" min="-40" max="55" placeholder="pl. 2">
      </div>
      <div class="field">
        <label>Programok</label>
        <div class="check-grid">{act_checks}</div>
      </div>
      <p id="form-error" class="muted" style="color: var(--danger);"></p>
      <div class="actions">
        <button type="submit" class="primary">Terv elkészítése</button>
      </div>
    </form>
    """


def render_trip_html(
    plan: TripPlan,
    cards: Iterable[CeliacCard] = CELIAC_CARDS,
    interactive_server: bool = False,
) -> str:
    """Teljes offline útikalauz + interaktív csomagoláslista (`utazas.html`)."""
    spec = plan.spec
    card_list = list(cards)
    default_lang = plan.preferred_languages[0] if plan.preferred_languages else "HU"
    if not any(c.code == default_lang for c in card_list) and card_list:
        default_lang = card_list[0].code

    # Csomagoláslista kategóriánként
    cat_sections: list[str] = []
    for cat_name, cat_items in plan.packing.by_category().items():
        li_parts: list[str] = []
        for it in cat_items:
            qty_txt = f"{it.quantity} {it.unit}" if (it.quantity > 1 or it.unit != "db") else ""
            qty_html = f'<span class="item-qty">{_e(qty_txt)}</span>' if qty_txt else ""
            star_html = '<span class="item-star" title="Alapvető">★</span>' if it.essential else ""
            note_html = f'<div class="item-note">{_e(it.note)}</div>' if it.note else ""
            li_parts.append(
                f'<li class="pack-item">'
                f'  <input class="pack-box" type="checkbox" id="pk-{_e(it.id)}" value="{_e(it.id)}">'
                f'  <div class="item-body">'
                f'    <label for="pk-{_e(it.id)}" class="item-name">{_e(it.name)}</label>{qty_html}{star_html}'
                f'    {note_html}'
                f'  </div>'
                f'</li>'
            )
        cat_sections.append(
            f'<div class="cat-block">'
            f'  <div class="cat-head"><h3>{_e(cat_name)}</h3><span class="cat-count">0 / {len(cat_items)}</span></div>'
            f'  <ul class="pack-list">{"".join(li_parts)}</ul>'
            f'</div>'
        )

    # Határidők
    dl_items = plan.deadlines.get("items") or []
    dl_html = "".join(
        f'<li>'
        f'  <span class="dl-date">{_e(d["due_date"])}</span>'
        f'  <div><strong>{_e(d["title"])}</strong><div class="dl-note">{_e(d.get("note", ""))}</div></div>'
        f'</li>'
        for d in dl_items
    )

    # Időjárás
    if plan.weather:
        w = plan.weather
        w_parts: list[str] = []
        if w.temp_min_c is not None and w.temp_max_c is not None:
            w_parts.append(f"{w.temp_min_c:.1f} °C – {w.temp_max_c:.1f} °C")
        if w.temp_avg_c is not None:
            w_parts.append(f"átlag {w.temp_avg_c:.1f} °C")
        if w.precipitation_mm is not None:
            w_parts.append(f"csapadék ~{w.precipitation_mm:.1f} mm")
        weather_html = (
            f'<p><strong>{_e(" · ".join(w_parts))}</strong></p>'
            f'<p class="muted">{_e(w.note)}</p>'
        )
    elif spec.temp_c is not None:
        weather_html = f'<p><strong>Megadott átlaghőmérséklet: {_e(spec.temp_c)} °C</strong></p>'
    else:
        weather_html = '<p class="muted">Offline évszak-becslés alapján (nincs lekérdezett előrejelzés).</p>'
    radar_link_html = (
        f'<p style="margin:0 0 0.45rem;"><a class="btn" href="{_e(plan.radar.search_url)}" target="_blank" '
        'rel="noopener noreferrer" referrerpolicy="no-referrer">Megnyitás a glutenmentes-radarban ↗</a></p>'
        if plan.radar.search_url else ""
    )

    # Kártya fülek
    tabs_html = "".join(
        f'<button type="button" class="tab-btn{" active" if c.code == default_lang else ""}" '
        f'role="tab" aria-selected="{"true" if c.code == default_lang else "false"}" '
        f'data-lang="{_e(c.code)}">{_e(c.code)} · {_e(c.language_name_hu)}</button>'
        for c in card_list
    )
    cards_html = "".join(
        f'<article class="celiac-card" data-lang="{_e(c.code)}"{" hidden" if c.code != default_lang else ""}>'
        f'{_render_card_inner(c)}</article>'
        for c in card_list
    )

    act_pills = "".join(f'<span class="pill">{_e(ACTIVITY_LABELS[a])}</span>' for a in spec.activities)
    new_trip_btn = (
        '<button type="button" id="open-new-trip" class="primary">+ Új utazás</button>'
        if interactive_server
        else ""
    )
    modal_html = ""
    if interactive_server:
        modal_html = f"""
        <div id="new-trip-modal" class="modal-backdrop no-print" role="dialog" aria-modal="true" aria-labelledby="modal-title">
          <div class="modal">
            <div class="hero-top" style="margin-bottom: 0.75rem;">
              <h2 id="modal-title" style="margin:0;">Új utazás tervezése</h2>
              <button type="button" id="close-new-trip">Bezárás</button>
            </div>
            {_render_builder_form(spec.destination, spec.start_date.isoformat(), spec.days)}
          </div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Utazás: {_e(spec.destination)} ({_e(spec.start_date.isoformat())})</title>
  <style>{_BASE_CSS}</style>
</head>
<body data-trip-id="{_e(spec.trip_id)}">
  <div class="wrap">
    <header class="hero">
      <div class="hero-top">
        <div>
          <h1>{_e(spec.destination)}</h1>
          <div class="muted">{_e(spec.start_date.isoformat())} – {_e(spec.end_date.isoformat())} · {_e(spec.days)} nap</div>
          <div class="meta">
            <span class="pill accent">{_e(TRANSPORT_LABELS[spec.transport])}</span>
            <span class="pill">{_e(SEASON_LABELS[spec.season or "tavasz"])}</span>
            {act_pills}
          </div>
        </div>
        <div class="actions no-print">
          {new_trip_btn}
          <a class="btn" href="kartyak.html">Nyomtatható kártyák</a>
          <button type="button" onclick="window.print()">Nyomtatás</button>
          <button type="button" id="theme-toggle">Téma</button>
        </div>
      </div>
      <div class="disclaimer">
        <strong>Cöliákia figyelmeztetés:</strong> {_e(plan.disclaimer)}.
        A lista és a kártyák tájékoztató jellegűek; étkezés előtt mindig kérdezz rá az összetevőkre és az elkészítésre!
      </div>
    </header>

    <div class="grid-2">
      <section class="panel">
        <h2>Időjárás &amp; glutenmentes-radar</h2>
        {weather_html}
        <hr style="border:0;border-top:1px solid var(--border);margin:0.8rem 0;">
        <p style="margin:0 0 0.45rem;"><strong>Helyek keresése ({_e(plan.radar.city)}):</strong></p>
        {radar_link_html}
        <p class="muted" style="margin:0;">{_e(plan.radar.status_note)}</p>
      </section>

      <section class="panel">
        <h2>Emlékeztetők (határidők)</h2>
        <ul class="deadline-list">{dl_html}</ul>
      </section>
    </div>

    <section class="panel">
      <div class="progress-wrap">
        <h2 style="margin:0;">Csomagoláslista</h2>
        <div class="actions no-print">
          <span id="progress-text" class="muted">0 / {len(plan.packing.items)} kész</span>
          <label class="check-chip" style="padding:0.25rem 0.55rem;">
            <input type="checkbox" id="only-missing"> Csak hiányzók
          </label>
          <button type="button" id="reset-checks">Pipák törlése</button>
        </div>
      </div>
      <div class="progress-bar no-print"><div id="progress-fill" class="progress-fill"></div></div>
      {"".join(cat_sections)}
    </section>

    <section class="panel">
      <div class="hero-top" style="margin-bottom:0.65rem;">
        <h2 style="margin:0;">Cöliákia éttermi kártyák ({len(card_list)} nyelv)</h2>
        <div class="actions no-print">
          <button type="button" id="card-fullscreen" class="primary">Teljes képernyő (pincérnek)</button>
          <a class="btn" href="kartyak.html">A4 kivágható lap</a>
        </div>
      </div>
      <div class="tabs no-print" role="tablist" aria-label="Kártyanyelvek">{tabs_html}</div>
      {cards_html}
    </section>

    <footer class="site-foot">
      Generálva: {_e(plan.generated_at)} · utazas-tervezo (100% offline, helyi tárolás)
    </footer>
  </div>

  <div id="card-overlay" class="overlay no-print" role="dialog" aria-modal="true" aria-label="Éttermi kártya teljes képernyőn">
    <div class="overlay-inner">
      <div class="actions" style="justify-content:flex-end;margin-bottom:0.75rem;">
        <button type="button" id="overlay-close" class="primary">Bezárás (ESC)</button>
      </div>
      <div id="overlay-body"></div>
    </div>
  </div>

  {modal_html}
  <script>{_TRIP_JS}</script>
</body>
</html>
"""


def render_cards_html(
    cards: Iterable[CeliacCard] = CELIAC_CARDS,
    trip_dest: str | None = None,
) -> str:
    """A4-es nyomtatható, kivágható cöliákia kártyalap (`kartyak.html`)."""
    card_list = list(cards)
    subtitle = f" · {_e(trip_dest)}" if trip_dest else ""
    filter_chips = "".join(
        f'<label class="check-chip">'
        f'  <input type="checkbox" class="lang-filter" value="{_e(c.code)}" checked>'
        f'  {_e(c.code)} ({_e(c.language_name_hu)})'
        f'</label>'
        for c in card_list
    )
    grid_cards = "".join(
        f'<article class="cut-card" data-lang="{_e(c.code)}">{_render_card_inner(c)}</article>'
        for c in card_list
    )
    return f"""<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Cöliákia éttermi kártyák ({len(card_list)} nyelv){subtitle}</title>
  <style>{_BASE_CSS}\n{_CARDS_PRINT_CSS}</style>
</head>
<body>
  <div class="wrap">
    <header class="hero no-print">
      <div class="hero-top">
        <div>
          <h1>Cöliákia éttermi kártyák{subtitle}</h1>
          <div class="muted">{len(card_list)} nyelv · A4-es nyomtatáshoz és kivágáshoz (szaggatott vonal mentén)</div>
        </div>
        <div class="actions">
          <button type="button" class="primary" onclick="window.print()">Nyomtatás (A4)</button>
          <button type="button" id="theme-toggle">Téma</button>
        </div>
      </div>
      <div class="disclaimer">
        <strong>Figyelmeztetés:</strong> {_e(CELIAC_DISCLAIMER)}.
        A nem magyar nyelvű kártyák <em>{_e(TRANSLATION_NOTICE_HU)}</em> jelzéssel szerepelnek.
      </div>
      <div style="margin-top:0.85rem;">
        <div class="actions" style="margin-bottom:0.45rem;">
          <strong style="font-size:0.88rem;">Nyelvek szűrése:</strong>
          <button type="button" id="select-all">Mind</button>
          <button type="button" id="select-none">Egyik sem</button>
        </div>
        <div class="check-grid">{filter_chips}</div>
      </div>
    </header>

    <main class="cards-grid">
      {grid_cards}
    </main>
  </div>
  <script>{_CARDS_JS}</script>
</body>
</html>
"""


def render_empty_index_html() -> str:
    """Üres állapotú kezdőoldal szerver módban, ha még nincs elmentett utazás."""
    return f"""<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>utazas-tervezo — Új utazás</title>
  <style>{_BASE_CSS}</style>
</head>
<body data-trip-id="empty">
  <div class="wrap" style="max-width:600px;">
    <header class="hero">
      <h1>Gluténmentes Utazás-tervező</h1>
      <p class="muted">Még nincs elmentett utazás. Hozz létre egyet az alábbi űrlappal!</p>
      <div class="disclaimer">{_e(CELIAC_DISCLAIMER)}</div>
    </header>
    <section class="panel">
      {_render_builder_form()}
    </section>
  </div>
  <script>{_TRIP_JS}</script>
</body>
</html>
"""
