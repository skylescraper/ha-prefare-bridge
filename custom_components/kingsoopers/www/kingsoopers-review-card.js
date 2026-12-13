/* King Soopers grocery review card. v0.1.1. Pure ASCII on purpose. */
const KS_CARD_VERSION = "0.1.1";

const KS_LABEL = {
  ok: ["OK", "#2e7d32"],
  guess: ["Best guess", "#ef6c00"],
  question: ["Question", "#c62828"],
  not_found: ["Not found", "#6d4c41"],
  skip: ["Skipped", "#757575"],
  blocked: ["Not added", "#757575"],
  removed: ["Off the list", "#9e9e9e"],
};

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function money(v) { return v == null ? "--" : "$" + Number(v).toFixed(2); }

class KingSoopersReviewCard extends HTMLElement {
  setConfig(config) {
    this._config = Object.assign({ entity: "sensor.king_soopers_grocery_draft" }, config || {});
    this._data = null;
    this._open = {};      // uid -> expanded
    this._results = {};   // uid -> search results
    this._busy = false;
    this._msg = "";
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }
  getCardSize() { return 8; }
  static getStubConfig() { return {}; }

  set hass(hass) {
    this._hass = hass;
    const st = hass.states[this._config.entity];
    const stamp = st ? st.last_updated : "none";
    if (stamp !== this._stamp) {
      this._stamp = stamp;
      this._load();
    }
  }

  async _call(service, data, wantResponse) {
    const msg = { type: "call_service", domain: "kingsoopers", service, service_data: data || {} };
    if (wantResponse) msg.return_response = true;
    const res = await this._hass.connection.sendMessagePromise(msg);
    return res && res.response;
  }

  async _load() {
    try {
      this._data = await this._call("get_draft", {}, true);
      this._err = "";
    } catch (e) {
      this._err = (e && e.message) || "Couldn't load the grocery draft";
    }
    this._render();
  }

  async _do(fn, okMsg) {
    if (this._busy) return;
    this._busy = true; this._msg = "Working..."; this._render();
    try {
      const r = await fn();
      this._msg = typeof okMsg === "function" ? okMsg(r) : (okMsg || "");
    } catch (e) {
      this._msg = "Error: " + ((e && e.message) || e);
    }
    this._busy = false;
    await this._load();
  }

  _items() { return (this._data && this._data.draft && this._data.draft.items) || []; }

  _render() {
    if (!this.shadowRoot) return;
    const d = this._data || {};
    const s = d.summary || {};
    const draft = d.draft;
    const pushed = draft && draft.status !== "draft";
    const over = s.estimate > s.budget;
    const items = this._items().slice().sort((a, b) => this._rank(a) - this._rank(b));
    const lp = d.last_push;
    const nd = d.next_delivery;

    let h = `<style>
      :host{display:block}
      ha-card{padding:16px}
      .top{display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between}
      .title{font-size:20px;font-weight:600}
      .sub{color:var(--secondary-text-color);font-size:13px}
      .btns{display:flex;gap:8px;flex-wrap:wrap}
      button{font:inherit;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);border-radius:8px;padding:6px 10px;cursor:pointer}
      button.primary{background:var(--primary-color);color:var(--text-primary-color,#fff);border-color:var(--primary-color)}
      button:disabled{opacity:.5;cursor:default}
      .warn{background:rgba(239,108,0,.12);border-radius:8px;padding:8px 10px;margin:10px 0;font-size:14px}
      .msg{font-size:13px;margin:8px 0;color:var(--secondary-text-color)}
      .item{border-top:1px solid var(--divider-color);padding:10px 0}
      .row{display:flex;gap:10px;align-items:center}
      .img{width:52px;height:52px;border-radius:6px;object-fit:contain;background:#fff;flex:none}
      .noimg{width:52px;height:52px;border-radius:6px;background:var(--secondary-background-color);flex:none}
      .grow{flex:1;min-width:0}
      .said{font-weight:600}
      .badge{display:inline-block;font-size:11px;color:#fff;border-radius:10px;padding:1px 8px;margin-left:6px;vertical-align:middle}
      .prod{font-size:13px}
      .reason{font-size:12px;color:var(--secondary-text-color)}
      .qty{display:flex;align-items:center;gap:4px}
      .qty button{padding:2px 8px}
      .more{margin:8px 0 0 62px}
      .choice{display:flex;gap:8px;align-items:center;padding:6px;border-radius:8px;cursor:pointer;border:1px solid transparent}
      .choice:hover{border-color:var(--divider-color)}
      .choice.sel{border-color:var(--primary-color)}
      .choice img,.choice .noimg{width:40px;height:40px}
      .src{font-size:11px;color:var(--secondary-text-color)}
      .acts{display:flex;gap:6px;flex-wrap:wrap;margin-top:6px}
      input{font:inherit;padding:6px 8px;border-radius:8px;border:1px solid var(--divider-color);background:var(--card-background-color);color:var(--primary-text-color);flex:1}
      .sale{color:#c62828;font-weight:600}
    </style><ha-card>`;

    h += `<div class="top"><div><div class="title">Groceries</div><div class="sub">`;
    if (!draft) h += "No draft yet. It builds itself Friday at 7 PM.";
    else {
      h += `${items.length} items &middot; est. <b>${money(s.estimate)}</b> of ${money(s.budget)}`;
      h += ` &middot; ${pushed ? (draft.status === "ordered" ? "ordered" : "in your cart") : "draft"}`;
    }
    h += `</div></div><div class="btns">
      <button data-act="build" ${this._busy ? "disabled" : ""}>${draft ? "Rebuild" : "Build now"}</button>
      ${draft && !pushed ? `<button class="primary" data-act="push" ${this._busy ? "disabled" : ""}>Fill cart now</button>` : ""}
    </div></div>`;

    if (this._err) h += `<div class="warn">${esc(this._err)}</div>`;
    if (over && draft && !pushed) h += `<div class="warn">Estimate is over your ${money(s.budget)} limit. The Saturday fill will ask you to confirm first.</div>`;
    if (lp && !lp.confirmed && draft && !pushed) h += `<div class="warn">The last cart HA filled hasn't had an order confirmation yet, so those items may still be in your King Soopers cart.</div>`;
    if (nd && nd.delivery_start) {
      const a = new Date(nd.delivery_start), b = new Date(nd.delivery_end || nd.delivery_start);
      if (b >= new Date(new Date().toDateString())) {
        const t = (x) => x.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
        h += `<div class="sub" style="margin-top:6px">Next delivery: ${a.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}, ${t(a)}-${t(b)}</div>`;
      }
    }
    if (this._msg) h += `<div class="msg">${esc(this._msg)}</div>`;

    for (const it of items) h += this._itemHtml(it, pushed);
    h += `<div class="sub" style="margin-top:10px">Remembered phrases: ${s.remembered || 0} &middot; purchase history: ${s.history || 0} items</div>`;
    h += `</ha-card>`;
    this.shadowRoot.innerHTML = h;
    this._wire();
  }

  _rank(it) {
    const order = { question: 0, guess: 1, not_found: 2, ok: 3, skip: 4, blocked: 5 };
    return (it.answered && it.status !== "ok" ? 3 : 0) + (order[it.status] != null ? order[it.status] : 6);
  }

  _prodLine(p) {
    if (!p) return "";
    const price = p.on_sale ? `<span class="sale">${money(p.price)}</span> <s>${money(p.regular_price)}</s>` : money(p.price);
    return `${esc(p.description)}${p.size ? " &middot; " + esc(p.size) : ""} &middot; ${price}`;
  }

  _itemHtml(it, locked) {
    const [lab, col] = KS_LABEL[it.status] || [it.status, "#555"];
    const p = it.product;
    const uid = esc(it.uid);
    const flagged = !it.answered && ["guess", "question", "not_found"].includes(it.status);
    const open = this._open[it.uid] != null ? this._open[it.uid] : (flagged && !locked);
    let h = `<div class="item"><div class="row">`;
    h += p && p.image ? `<img class="img" src="${esc(p.image)}" loading="lazy">` : `<div class="noimg"></div>`;
    h += `<div class="grow"><div class="said">${esc(it.text)}<span class="badge" style="background:${col}">${lab}</span></div>`;
    if (p) h += `<div class="prod">${this._prodLine(p)}</div>`;
    if (it.reason) h += `<div class="reason">${esc(it.reason)}</div>`;
    h += `</div>`;
    if (p && !locked && ["ok", "guess", "question"].includes(it.status)) {
      h += `<div class="qty"><button data-act="qty" data-uid="${uid}" data-d="-1">-</button><span>${it.quantity}</span><button data-act="qty" data-uid="${uid}" data-d="1">+</button></div>`;
    } else if (p) {
      h += `<div>x${it.quantity}</div>`;
    }
    h += `</div>`;
    if (!locked) {
      h += `<div class="more">`;
      if (open) {
        for (const c of it.choices || []) h += this._choiceHtml(it, c);
        for (const c of this._results[it.uid] || []) h += this._choiceHtml(it, c);
        h += `<div class="acts" style="margin-top:8px"><input placeholder="Search King Soopers..." data-search="${uid}" value="${esc(it.phrase)}"><button data-act="search" data-uid="${uid}">Search</button></div>`;
        h += `<div class="acts">`;
        if (p && flagged) h += `<button class="primary" data-act="confirm" data-uid="${uid}">Looks right - remember it</button>`;
        h += `<button data-act="skipweek" data-uid="${uid}">Skip this week</button>`;
        h += `<button data-act="skipalways" data-uid="${uid}">Not from King Soopers</button>`;
        h += `<button data-act="toggle" data-uid="${uid}">Close</button></div>`;
      } else {
        h += `<div class="acts"><button data-act="toggle" data-uid="${uid}">Change</button></div>`;
      }
      h += `</div>`;
    }
    return h + `</div>`;
  }

  _choiceHtml(it, c) {
    const sel = it.product && it.product.product_id === c.product_id;
    const src = { usual: "your usual", history: "bought before", search: "" }[c.source] || "";
    return `<div class="choice ${sel ? "sel" : ""}" data-act="pick" data-uid="${esc(it.uid)}" data-pid="${esc(c.product_id)}">
      ${c.image ? `<img class="img" src="${esc(c.image)}" loading="lazy">` : `<div class="noimg"></div>`}
      <div class="grow"><div class="prod">${this._prodLine(c)}</div>${src ? `<div class="src">${src}</div>` : ""}</div></div>`;
  }

  _wire() {
    this.shadowRoot.querySelectorAll("[data-act]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this._act(el.dataset.act, el.dataset.uid, el.dataset);
      });
    });
    this.shadowRoot.querySelectorAll("input[data-search]").forEach((el) => {
      el.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") this._act("search", el.dataset.search, {});
      });
    });
  }

  _item(uid) { return this._items().find((i) => i.uid === uid); }

  async _act(act, uid, ds) {
    const it = uid ? this._item(uid) : null;
    if (act === "toggle") {
      const cur = this._open[uid] != null ? this._open[uid] : !it.answered && ["guess", "question", "not_found"].includes(it.status);
      this._open[uid] = !cur; this._render(); return;
    }
    if (act === "build") return this._do(() => this._call("build_draft", {}, true), "Draft rebuilt from the list.");
    if (act === "push") {
      return this._do(async () => {
        let r = await this._call("push_cart", {}, true);
        if (r && r.needs_confirmation) {
          if (!confirm(`The estimate is ${money(r.estimate)}, over your ${money(r.budget)} limit. Fill the cart anyway?`)) return { cancelled: true };
          r = await this._call("push_cart", { confirm_over_budget: true }, true);
        }
        return r;
      }, (r) => (r && r.cancelled ? "Not filled." : (r && r.warning ? r.warning + " " : "") + "Cart filled. Check out in the King Soopers app."));
    }
    if (act === "qty") {
      const q = Math.max(1, (it.quantity || 1) + Number(ds.d));
      return this._do(() => this._call("choose", { uid, quantity: q, remember: false }, true));
    }
    if (act === "pick") {
      this._open[uid] = false;
      return this._do(() => this._call("choose", { uid, product_id: ds.pid, remember: true, search_term: this._term(uid) }, true), "Saved. HA will use this next time too.");
    }
    if (act === "confirm") {
      this._open[uid] = false;
      return this._do(() => this._call("choose", { uid, product_id: it.product.product_id, remember: true }, true), "Remembered.");
    }
    if (act === "skipweek") return this._do(() => this._call("choose", { uid, skip: true, remember: false }, true), "Skipped this week.");
    if (act === "skipalways") return this._do(() => this._call("choose", { uid, skip: true, remember: true }, true), "OK, HA won't look for this at King Soopers again.");
    if (act === "search") {
      const term = this._term(uid);
      if (!term) return;
      return this._do(async () => {
        const r = await this._call("search", { term }, true);
        this._results[uid] = (r && r.results) || [];
        this._open[uid] = true;
        return r;
      }, (r) => ((r && r.results && r.results.length) ? "" : "Nothing found for that search."));
    }
  }

  _term(uid) {
    const el = this.shadowRoot.querySelector(`input[data-search="${CSS.escape(uid)}"]`);
    return el ? el.value.trim() : "";
  }
}

customElements.define("kingsoopers-review-card", KingSoopersReviewCard);
window.customCards = window.customCards || [];
window.customCards.push({ type: "kingsoopers-review-card", name: "King Soopers grocery review", description: "Review and fix the weekly King Soopers cart." });
console.info("kingsoopers-review-card " + KS_CARD_VERSION);
