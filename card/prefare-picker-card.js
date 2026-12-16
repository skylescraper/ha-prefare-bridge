/*
 * Prefare picker card \u2014 pick each week's Prefare meals from Home Assistant.
 * Reads sensor.prefare_week_1..4 (Prefare Bridge app) and saves through the
 * bridge's MQTT command topic. The bridge enforces the real limits (kit cap,
 * confirmation over a dollar amount); this card only mirrors them.
 *
 * type: custom:prefare-picker-card
 * max_kits: 10           # optional, should match the app's max_kits
 * max_per_item: 4        # optional, should match the app's max_per_item
 * confirm_over: 300      # optional, should match the app's confirm_over
 */
const CARD_VERSION = "1.2.0";

const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => (n == null || isNaN(n) ? "\u2014" : `$${Number(n).toFixed(2)}`);
const dayLabel = (iso) => {
  if (!iso) return "";
  const d = new Date(`${iso}T12:00:00`);
  return d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
};
const cutoffLabel = (iso) => {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
};
const smallImg = (url) => (url || "").replace(/\/-\/resize\/\d+x\//, "/-/resize/240x/");

class PrefarePickerCard extends HTMLElement {
  setConfig(config) {
    this._config = {
      weeks: ["sensor.prefare_week_1", "sensor.prefare_week_2", "sensor.prefare_week_3", "sensor.prefare_week_4"],
      status: "sensor.prefare_status",
      max_kits: 10,
      max_per_item: 4,
      confirm_over: 300,
      ...config,
    };
    this._tab = 0;
    this._drafts = {}; // menu_id -> {name: qty}
    this._pending = null; // {id, menu_id, items, started}
    this._message = null; // {kind, text, confirm?}
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }

  set hass(hass) {
    const old = this._hass;
    this._hass = hass;
    const ids = [...this._config.weeks, this._config.status];
    if (old && ids.every((id) => old.states[id] === hass.states[id])) return;
    this._checkResult();
    this._render();
  }

  getCardSize() {
    return 12;
  }

  getGridOptions() {
    return { columns: "full", rows: "auto" };
  }

  // ---------- data ----------

  _weeks() {
    return this._config.weeks
      .map((id) => this._hass.states[id])
      .filter((s) => s && s.attributes && s.attributes.menu_id);
  }

  _saved(week) {
    const out = {};
    for (const m of week.attributes.menu || []) if (m.in_order && m.qty) out[m.name] = m.qty;
    return out;
  }

  _draft(week) {
    const id = week.attributes.menu_id;
    if (!this._drafts[id]) this._drafts[id] = this._saved(week);
    return this._drafts[id];
  }

  _dirty(week) {
    const a = this._draft(week), b = this._saved(week);
    const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
    return [...keys].some((k) => (a[k] || 0) !== (b[k] || 0));
  }

  _open(week) {
    const c = week.attributes.cutoff;
    return !!c && new Date(c) > new Date() && week.attributes.open !== false;
  }

  _estimate(week, draft) {
    let t = 0;
    for (const m of week.attributes.menu || []) t += (m.price || 0) * (draft[m.name] || 0);
    return t + (week.attributes.delivery_fee || 0);
  }

  // ---------- actions ----------

  _bump(week, name, delta) {
    const d = { ...this._draft(week) };
    const kits = Object.values(d).reduce((a, b) => a + b, 0);
    const next = Math.max(0, (d[name] || 0) + delta);
    if (delta > 0 && kits >= this._config.max_kits) {
      this._message = { kind: "warn", text: `The limit is ${this._config.max_kits} kits a week.` };
    } else if (delta > 0 && this._config.max_per_item && next > this._config.max_per_item) {
      this._message = { kind: "warn", text: `The limit is ${this._config.max_per_item} kits of one meal.` };
    } else {
      if (next) d[name] = next;
      else delete d[name];
      this._message = null;
    }
    this._drafts[week.attributes.menu_id] = d;
    this._render();
  }

  _undo(week) {
    delete this._drafts[week.attributes.menu_id];
    this._message = null;
    this._render();
  }

  _send(payload) {
    this._hass.callService("mqtt", "publish", { topic: "prefare/command", payload: JSON.stringify(payload) });
  }

  _save(week, confirmToken) {
    const id = `card-${Date.now()}`;
    const items = { ...this._draft(week) };
    this._pending = { id, menu_id: week.attributes.menu_id, items, started: Date.now() };
    this._message = null;
    const cmd = { action: "set_order", menu_id: week.attributes.menu_id, items, replace: true, id };
    if (confirmToken) cmd.confirm_token = confirmToken;
    this._send(cmd);
    this._render();
  }

  _refresh() {
    this._send({ action: "refresh", id: `card-refresh-${Date.now()}` });
    this._message = { kind: "info", text: "Checking Prefare\u2026 this takes about 30 seconds." };
    this._render();
  }

  _checkResult() {
    if (!this._pending) return;
    const st = this._hass.states[this._config.status];
    const last = st && st.attributes.last_command;
    if (!last || last.id !== this._pending.id) {
      if (Date.now() - this._pending.started > 4 * 60 * 1000) {
        this._message = { kind: "error", text: "No answer from the Prefare app after 4 minutes. Check that it's running." };
        this._pending = null;
      }
      return;
    }
    const p = this._pending;
    this._pending = null;
    if (last.saved) {
      delete this._drafts[p.menu_id];
      this._message = { kind: "ok", text: `Saved to Prefare. New total ${money(last.total)}.` };
    } else if (last.needs_confirmation) {
      this._message = {
        kind: "confirm",
        text: `This order comes to ${money(last.confirm_total)}, which is over $${this._config.confirm_over}. Save it anyway?`,
        token: last.confirm_token,
        total: last.confirm_total,
        menu_id: p.menu_id,
      };
    } else if (last.ok && !last.changes) {
      delete this._drafts[p.menu_id];
      this._message = { kind: "ok", text: "Nothing to change \u2014 Prefare already has this order." };
    } else {
      this._message = { kind: "error", text: `Not saved: ${last.error || "unknown problem"}` };
    }
  }

  // ---------- view ----------

  _render() {
    if (!this._hass || !this.shadowRoot) return;
    const weeks = this._weeks();
    if (this._weekAsked !== location.search && weeks.length) {
      // .../prefare?week=2027-01-11 opens that delivery week.
      this._weekAsked = location.search;
      const i = weeks.findIndex((w) => w.state === new URLSearchParams(location.search).get("week"));
      if (i >= 0) this._tab = i;
    }
    if (this._tab >= weeks.length) this._tab = 0;
    const st = this._hass.states[this._config.status];
    const root = this.shadowRoot;

    if (!weeks.length) {
      root.innerHTML = `${STYLE}<ha-card><div class="empty">No Prefare weeks yet. Is the Prefare Bridge app running?
        <div class="muted">Status: ${esc(st ? st.state : "missing")}</div></div></ha-card>`;
      return;
    }

    const week = weeks[this._tab];
    const a = week.attributes;
    const open = this._open(week);
    const draft = this._draft(week);
    const saved = this._saved(week);
    const dirty = this._dirty(week);
    const kits = Object.values(draft).reduce((x, y) => x + y, 0);
    const meals = Object.keys(draft).length;
    const est = this._estimate(week, draft);
    const busy = !!this._pending;

    const tabs = weeks
      .map((w, i) => {
        const d = this._dirty(w) ? '<span class="dot" title="Unsaved changes"></span>' : "";
        const closed = this._open(w) ? "" : " closed";
        return `<button class="tab${i === this._tab ? " on" : ""}${closed}" data-tab="${i}">${esc(dayLabel(w.state))}${d}</button>`;
      })
      .join("");

    const menu = (a.menu || [])
      .slice()
      .sort((x, y) => (draft[y.name] ? 1 : 0) - (draft[x.name] ? 1 : 0))
      .map((m) => {
        const q = draft[m.name] || 0;
        const was = saved[m.name] || 0;
        const changed = q !== was;
        const tags = (m.tags || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
        const control = !open
          ? q
            ? `<span class="qty-ro">${q} kit${q > 1 ? "s" : ""}</span>`
            : ""
          : q
          ? `<div class="stepper"><button data-dec="${esc(m.name)}" ${busy ? "disabled" : ""} aria-label="Fewer">\u2212</button><span>${q}</span><button data-inc="${esc(m.name)}" ${busy || kits >= this._config.max_kits || (this._config.max_per_item && q >= this._config.max_per_item) ? "disabled" : ""} aria-label="More">+</button></div>`
          : `<button class="add" data-inc="${esc(m.name)}" ${busy || kits >= this._config.max_kits ? "disabled" : ""}>Add</button>`;
        return `<div class="meal${q ? " picked" : ""}${changed ? " changed" : ""}">
          ${m.image ? `<img src="${esc(smallImg(m.image))}" alt="" loading="lazy">` : '<div class="noimg"></div>'}
          <div class="info"><div class="name">${esc(m.name)}</div>
            <div class="sub">${money(m.price)} / ${esc(m.unit || "kit")}</div>
            ${tags ? `<div class="tags">${tags}</div>` : ""}
            ${changed ? `<div class="was">was ${was || "not picked"}</div>` : ""}</div>
          <div class="ctl">${control}</div></div>`;
      })
      .join("");

    let msg = "";
    if (busy) {
      msg = `<div class="msg info"><span class="spin"></span>Saving to Prefare\u2026 this takes about a minute. You can leave this page.</div>`;
    } else if (this._message) {
      const m = this._message;
      msg = `<div class="msg ${m.kind}">${esc(m.text)}${
        m.kind === "confirm" ? `<div class="row"><button class="primary" data-confirm>Yes, save ${money(m.total)}</button><button data-cancel>Cancel</button></div>` : ""
      }</div>`;
    }

    const head = `<div class="head">
        <div><div class="title">Delivery ${esc(dayLabel(week.state))}</div>
        <div class="muted">${open ? `Edit by ${esc(cutoffLabel(a.cutoff))}` : "Closed for changes"}${a.status ? ` \u00b7 ${esc(a.status)}` : ""}</div></div>
        <button class="icon" data-refresh title="Check Prefare now" ${busy ? "disabled" : ""}>\u27f3</button></div>`;

    const foot = `<div class="foot${dirty ? " dirty" : ""}">
        <div><b>${meals} meal${meals === 1 ? "" : "s"} \u00b7 ${kits}/${this._config.max_kits} kits</b>
          <div class="muted">${dirty ? `About ${money(est)} \u00b7 not saved yet` : `Saved \u00b7 ${money(a.total)}`}</div></div>
        ${open && dirty ? `<div class="row"><button data-undo ${busy ? "disabled" : ""}>Undo</button><button class="primary" data-save ${busy ? "disabled" : ""}>Save to Prefare</button></div>` : ""}
      </div>`;

    root.innerHTML = `${STYLE}<ha-card>
      <div class="tabs">${tabs}</div>${head}${msg}<div class="list">${menu}</div>${foot}
      <div class="ver muted">Last checked ${esc(st && st.attributes.last_success ? cutoffLabel(st.attributes.last_success) : "\u2014")}</div>
    </ha-card>`;

    root.querySelectorAll("[data-tab]").forEach((b) => (b.onclick = () => { this._tab = +b.dataset.tab; this._message = null; this._render(); }));
    root.querySelectorAll("[data-inc]").forEach((b) => (b.onclick = () => this._bump(week, b.dataset.inc, +1)));
    root.querySelectorAll("[data-dec]").forEach((b) => (b.onclick = () => this._bump(week, b.dataset.dec, -1)));
    const on = (sel, fn) => { const el = root.querySelector(sel); if (el) el.onclick = fn; };
    on("[data-save]", () => this._save(week));
    on("[data-undo]", () => this._undo(week));
    on("[data-refresh]", () => this._refresh());
    on("[data-cancel]", () => { this._message = null; this._render(); });
    on("[data-confirm]", () => {
      const m = this._message;
      const w = weeks.find((x) => x.attributes.menu_id === m.menu_id) || week;
      this._save(w, m.token);
    });
  }
}

const STYLE = `<style>
  ha-card { padding: 0 0 8px; max-width: 760px; margin: 0 auto; }
  .tabs { display: flex; gap: 6px; padding: 12px 12px 0; overflow-x: auto; }
  .tab { border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color);
         border-radius: 999px; padding: 6px 14px; font: inherit; cursor: pointer; white-space: nowrap; position: relative; }
  .tab.on { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: var(--primary-color); }
  .tab.closed { opacity: .55; }
  .dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--warning-color, #f4a100); margin-left: 6px; vertical-align: middle; }
  .head { display: flex; justify-content: space-between; align-items: center; padding: 12px 16px 4px; }
  .title { font-size: 1.25em; font-weight: 600; }
  .muted { color: var(--secondary-text-color); font-size: .9em; }
  .icon { background: none; border: none; font-size: 1.4em; color: var(--secondary-text-color); cursor: pointer; }
  .list { padding: 4px 8px; }
  .meal { display: flex; gap: 12px; align-items: center; padding: 8px; border-radius: 12px; }
  .meal + .meal { border-top: 1px solid var(--divider-color); border-radius: 0; }
  .meal.picked { background: color-mix(in srgb, var(--primary-color) 9%, transparent); border-radius: 12px; }
  .meal.changed .name::after { content: " \u2022"; color: var(--warning-color, #f4a100); }
  img, .noimg { width: 72px; height: 72px; border-radius: 10px; object-fit: cover; flex-shrink: 0; background: var(--secondary-background-color); }
  .info { flex: 1; min-width: 0; }
  .name { font-weight: 600; line-height: 1.25; }
  .sub, .was { color: var(--secondary-text-color); font-size: .88em; margin-top: 2px; }
  .was { font-style: italic; }
  .tags { margin-top: 4px; display: flex; flex-wrap: wrap; gap: 4px; }
  .tag { font-size: .75em; padding: 1px 8px; border-radius: 999px; background: var(--secondary-background-color); }
  .ctl { flex-shrink: 0; }
  .stepper { display: flex; align-items: center; gap: 6px; }
  .stepper span { min-width: 1.4em; text-align: center; font-weight: 600; }
  .stepper button, .add { border: none; border-radius: 999px; background: var(--primary-color); color: var(--text-primary-color, #fff);
         font: inherit; font-weight: 600; cursor: pointer; }
  .stepper button { width: 32px; height: 32px; font-size: 1.2em; line-height: 1; }
  .add { padding: 7px 16px; }
  button:disabled { opacity: .4; cursor: default; }
  .qty-ro { color: var(--secondary-text-color); }
  .foot { position: sticky; bottom: 0; display: flex; justify-content: space-between; align-items: center; gap: 8px;
          padding: 12px 16px; margin-top: 4px; border-top: 1px solid var(--divider-color); background: var(--card-background-color); }
  .foot.dirty { border-top: 2px solid var(--warning-color, #f4a100); }
  .row { display: flex; gap: 8px; margin-top: 6px; }
  .row button { border: 1px solid var(--divider-color); background: none; color: var(--primary-text-color); border-radius: 999px; padding: 8px 16px; font: inherit; cursor: pointer; }
  .row button.primary { background: var(--primary-color); border-color: var(--primary-color); color: var(--text-primary-color, #fff); font-weight: 600; }
  .msg { margin: 8px 16px; padding: 10px 12px; border-radius: 10px; font-size: .95em; }
  .msg.info { background: var(--secondary-background-color); }
  .msg.ok { background: color-mix(in srgb, var(--success-color, #43a047) 18%, transparent); }
  .msg.warn, .msg.confirm { background: color-mix(in srgb, var(--warning-color, #f4a100) 20%, transparent); }
  .msg.error { background: color-mix(in srgb, var(--error-color, #db4437) 18%, transparent); }
  .spin { display: inline-block; width: 12px; height: 12px; margin-right: 8px; border: 2px solid var(--secondary-text-color); border-top-color: transparent; border-radius: 50%; animation: s 1s linear infinite; vertical-align: -1px; }
  @keyframes s { to { transform: rotate(360deg); } }
  .empty { padding: 24px; }
  .ver { text-align: right; padding: 0 16px; font-size: .75em; }
</style>`;

customElements.define("prefare-picker-card", PrefarePickerCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "prefare-picker-card", name: "Prefare picker", description: "Pick each week's Prefare meals" });
console.info(`prefare-picker-card ${CARD_VERSION}`);
