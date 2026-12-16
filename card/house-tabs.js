/*
 * House tabs - a floating tab bar and a Food page for a Home Assistant dashboard.
 * Pure ASCII on purpose. Everything here comes from entities; no house details in this file.
 *
 * type: custom:hov-tab-bar
 * tabs:                                   # one per dashboard view
 *   - { name: Overview, path: /dashboard-home/overview }
 *   - { name: Food, path: /dashboard-home/food, badge: todo.prefare_meals }   # badge = number state
 *
 * type: custom:hov-food-card
 * meals: todo.prefare_meals               # one item per delivered meal; ticking one off completes it
 */
const TABS_VERSION = '1.0.0';
const U = (n) => String.fromCharCode(n);
const APOS = U(8217);
const WEEKDAYS = ['Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday'];
const MONTH = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
const UNDO_MS = 7000;

const FOOD_DEFAULTS = {
  meals: 'todo.prefare_meals',
  next_delivery: 'sensor.prefare_next_delivery',
  weeks: ['sensor.prefare_week_1', 'sensor.prefare_week_2', 'sensor.prefare_week_3', 'sensor.prefare_week_4'],
  nurturelife: 'sensor.nurturelife_next_delivery',
  groceries: 'sensor.king_soopers_next_delivery',
  picker_path: '/dashboard-meals/prefare',
  groceries_path: '/dashboard-groceries/review'
};

const ICONS = {
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  bag: '<path d="M4 8h16l-1 12H5z"/><path d="M9 8a3 3 0 0 1 6 0"/>',
  box: '<path d="M3 8l9-5 9 5v8l-9 5-9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>',
  cart: '<path d="M3 4h2.5l2.2 11h10l2-8H6.5"/><circle cx="9" cy="19" r="1.3"/><circle cx="17" cy="19" r="1.3"/>',
  plate: '<circle cx="12" cy="12" r="8.500"/><circle cx="12" cy="12" r="4.500"/>'
};
const icon = (p, s, w) => '<svg width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' + (w || 2) + '" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + p + '</svg>';
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const bad = (s) => !s || s.state === 'unknown' || s.state === 'unavailable';
const midnight = (n) => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + (n || 0)); return d; };
const day = (s) => { const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || ''); return m ? new Date(+m[1], m[2] - 1, +m[3]) : null; };
const daysAway = (d) => Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - midnight()) / 86400000);
const mdy = (d) => MONTH[d.getMonth()].slice(0, 3) + ' ' + d.getDate();
const wmd = (d) => WEEKDAYS[d.getDay()].slice(0, 3) + ', ' + mdy(d);
const when = (d) => { const n = daysAway(d); return n === 0 ? 'Today' : n === 1 ? 'Tomorrow' : n > 1 && n < 7 ? WEEKDAYS[d.getDay()] : mdy(d); };
const go = (path) => { history.pushState(null, '', path); window.dispatchEvent(new CustomEvent('location-changed', { detail: { replace: false } })); };

const TAB_CSS = `
:host{display:block;height:84px;font-family:'Plus Jakarta Sans',system-ui,-apple-system,'Segoe UI',sans-serif}
nav{position:fixed;bottom:calc(18px + env(safe-area-inset-bottom,0px));left:50%;transform:translateX(-50%);z-index:4;display:flex;gap:4px;padding:5px;border-radius:999px;box-sizing:border-box;max-width:calc(100vw - 20px);
  background:linear-gradient(180deg,rgba(255,255,255,0.80),rgba(240,234,226,0.80));border:1px solid rgba(255,255,255,0.95);
  box-shadow:inset 0 1px 0 #fff,0 2px 5px rgba(60,45,30,0.08),0 18px 36px -10px rgba(60,45,30,0.34);-webkit-backdrop-filter:blur(18px) saturate(1.15);backdrop-filter:blur(18px) saturate(1.15)}
button{font:inherit;font-size:16px;font-weight:600;color:#2B2621;border:0;background:transparent;border-radius:999px;min-height:48px;padding:0 26px;display:flex;align-items:center;gap:8px;cursor:pointer;white-space:nowrap;-webkit-tap-highlight-color:transparent}
button.on{background:#fff;box-shadow:0 3px 10px rgba(60,45,30,0.18)}
button:focus-visible{outline:3px solid #2F6FD0;outline-offset:1px}
i{font-style:normal;font-size:13px;font-weight:700;min-width:23px;height:23px;padding:0 6px;box-sizing:border-box;border-radius:999px;background:#F3B152;display:flex;align-items:center;justify-content:center}
@media (max-width:600px){button{padding:0 14px;font-size:15px}}
`;

class HovTabBar extends HTMLElement {
  setConfig(c) {
    if (!c || !Array.isArray(c.tabs) || !c.tabs.length) throw new Error('List the tabs: name and path for each');
    this._c = c;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: 'open' });
      this.shadowRoot.innerHTML = '<style>' + TAB_CSS + '</style><nav aria-label="Dashboard tabs"></nav>';
      this.shadowRoot.querySelector('nav').addEventListener('click', (e) => {
        const b = e.target.closest('button');
        if (b && !b.classList.contains('on')) go(this._c.tabs[+b.dataset.i].path);
      });
    }
    this._html = null;
    this._render();
  }
  connectedCallback() {
    this._loc = () => this._render();
    window.addEventListener('location-changed', this._loc);
    window.addEventListener('popstate', this._loc);
    // Centre on the page content, not the window, so an open sidebar doesn't push it off centre.
    this._ro = new ResizeObserver(() => this._place());
    this._ro.observe(this);
    window.addEventListener('resize', this._pl = () => this._place());
    this._render();
  }
  disconnectedCallback() {
    window.removeEventListener('location-changed', this._loc);
    window.removeEventListener('popstate', this._loc);
    window.removeEventListener('resize', this._pl);
    if (this._ro) this._ro.disconnect();
  }
  set hass(h) { this._hass = h; this._render(); }
  getCardSize() { return 2; }
  getGridOptions() { return { columns: 'full', rows: 'auto' }; }
  _place() {
    const r = this.getBoundingClientRect(), nav = this.shadowRoot && this.shadowRoot.querySelector('nav');
    if (nav && r.width) nav.style.left = Math.round(r.left + r.width / 2) + 'px';
  }
  _render() {
    if (!this._c || !this.shadowRoot) return;
    const here = location.pathname.replace(/\/$/, '');
    let cur = this._c.tabs.findIndex((t) => t.path.replace(/\/$/, '') === here);
    if (cur < 0) cur = 0;
    const html = this._c.tabs.map((t, i) => {
      const st = t.badge && this._hass && this._hass.states[t.badge];
      const n = st ? parseInt(st.state, 10) : 0;
      return '<button data-i="' + i + '"' + (i === cur ? ' class="on" aria-current="page"' : '') + '>' + esc(t.name) + (n > 0 ? '<i>' + n + '</i>' : '') + '</button>';
    }).join('');
    if (html !== this._html) { this._html = html; this.shadowRoot.querySelector('nav').innerHTML = html; }
    this._place();
  }
}

const FOOD_CSS = `
:host{display:block;font-family:'Plus Jakarta Sans',system-ui,-apple-system,'Segoe UI',sans-serif;color:#2B2621}
*{box-sizing:border-box}
h1,h2{margin:0}
button{font:inherit;cursor:pointer;-webkit-tap-highlight-color:transparent}
button:focus-visible{outline:3px solid #2F6FD0;outline-offset:2px}
.head{display:flex;justify-content:space-between;align-items:flex-end;gap:24px;padding:8px 4px 18px}
.date{font-size:15px;font-weight:500;color:#6E655B}
h1{margin-top:4px;font-size:40px;font-weight:700;letter-spacing:-0.02em}
.sub{font-size:15px;color:#6E655B;margin-top:4px}
.clock{display:flex;align-items:baseline;gap:8px;flex:none}
.clock b{font-size:84px;font-weight:300;letter-spacing:-0.04em;line-height:1}
.clock span{font-size:20px;color:#6E655B;font-weight:500}
.g{border-radius:28px;background:linear-gradient(180deg,rgba(255,255,255,0.86) 0%,rgba(255,255,255,0.62) 100%);border:1px solid rgba(255,255,255,0.95);padding:22px 24px;
  box-shadow:inset 0 1px 0 #fff,inset 0 -1px 0 rgba(120,100,80,0.06),0 1px 2px rgba(60,45,30,0.05),0 8px 16px -6px rgba(60,45,30,0.10),0 26px 50px -14px rgba(60,45,30,0.22)}
.cols{display:grid;grid-template-columns:minmax(0,1fr) 370px;gap:20px;align-items:stretch}
.side{display:flex;flex-direction:column;gap:20px;min-width:0}
.pt{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:14px}
.pt h2{font-size:20px;font-weight:700}
.pt span{font-size:14px;color:#6E655B}
.meals{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.meal{background:rgba(255,255,255,0.85);border-radius:20px;overflow:hidden;display:flex;flex-direction:column;box-shadow:0 1px 2px rgba(60,45,30,0.06),0 8px 18px -8px rgba(60,45,30,0.20)}
.ph{position:relative;height:clamp(118px,15.5vh,230px);background:#E6DDD0;color:#A39683;display:flex;align-items:center;justify-content:center}
.ph img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.mb{padding:13px 14px 14px 18px;display:flex;flex-direction:column;gap:6px;flex:1;justify-content:space-between}
.mn{font-size:17px;font-weight:700;line-height:1.3}
.mf{display:flex;justify-content:space-between;align-items:center;gap:10px}
.mf span{font-size:14px;color:#6E655B}
.made{font-size:15px;font-weight:700;border:0;border-radius:999px;min-height:46px;padding:0 20px 0 15px;background:#F3B152;color:#2B2621;display:flex;align-items:center;gap:7px;flex:none;box-shadow:0 6px 14px -6px rgba(224,137,43,0.8)}
.none{text-align:center;padding:64px 20px;font-size:15px;color:#6E655B;line-height:1.5}
.none b{display:block;font-size:22px;color:#2B2621;margin-bottom:4px}
.row{display:flex;align-items:center;gap:14px;width:100%;text-align:left;border:0;background:none;color:inherit;padding:5px 0}
.ic{width:44px;height:44px;flex:none;border-radius:50%;color:#fff;display:flex;align-items:center;justify-content:center;box-shadow:0 6px 14px -5px rgba(60,45,30,0.5)}
.rn{flex:1;min-width:0;font-size:16px;font-weight:700}
.rw{text-align:right;flex:none;font-size:14px;color:#6E655B}
.rw b{display:block;font-size:16px;color:#2B2621}
.wk{display:flex;align-items:center;justify-content:space-between;gap:12px;padding:5px 0}
.wk b{display:block;font-size:16px}
.wk span{font-size:14px;color:#6E655B}
.wk .pill{flex:none;display:inline-flex;align-items:center;gap:5px;font-size:14px;font-weight:700;padding:7px 12px;border-radius:999px}
.wk .yes{background:#D6E8D8;color:#1F5A36}
.wk .no{background:#FBE0B5;color:#6B3F05}
.pick{width:100%;margin-top:12px;font-size:15px;font-weight:700;min-height:48px;border:0;border-radius:999px;background:#2B2621;color:#fff}
.toast{position:fixed;left:50%;bottom:calc(92px + env(safe-area-inset-bottom,0px));transform:translateX(-50%);z-index:5;display:flex;align-items:center;gap:16px;max-width:calc(100vw - 24px);background:#2B2621;color:#fff;border-radius:999px;padding:6px 6px 6px 24px;font-size:16px;box-shadow:0 16px 34px -8px rgba(30,20,10,0.55)}
.toast span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.toast button{border:0;border-radius:999px;background:#F3B152;color:#2B2621;font-weight:700;min-height:46px;padding:0 24px;flex:none}
@media (max-width:960px){.cols{grid-template-columns:minmax(0,1fr)}}
@media (max-width:720px){h1{font-size:30px}.clock b{font-size:52px}.head{align-items:flex-start}.g{padding:18px}}
@media (max-width:520px){.meals{grid-template-columns:minmax(0,1fr)}}
`;

class HovFoodCard extends HTMLElement {
  setConfig(c) {
    this._c = Object.assign({}, FOOD_DEFAULTS, c || {});
    this._items = this._items || null;
    this._last = {};
    if (!this.shadowRoot) {
      this.attachShadow({ mode: 'open' });
      this.shadowRoot.innerHTML = '<style>' + FOOD_CSS + '</style><div id="head"></div><div class="cols"><section class="g" id="meals"></section><div class="side"><section class="g" id="next"></section><section class="g" id="picks" style="flex:1"></section></div></div><div id="toast" role="status"></div>';
      this.shadowRoot.addEventListener('click', (e) => this._click(e));
    }
    this._render();
  }
  connectedCallback() {
    if (!document.querySelector('link[href*="Plus+Jakarta+Sans"]')) {
      const l = document.createElement('link');
      l.rel = 'stylesheet';
      l.href = 'https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700&display=swap';
      document.head.appendChild(l);
    }
    this._tick = setInterval(() => this._render(), 10000);
    this._subscribe();
    this._render();
  }
  disconnectedCallback() {
    clearInterval(this._tick);
    clearTimeout(this._undoT);
    this._undo = null;
    this._unsubscribe();
  }
  set hass(h) {
    this._hass = h;
    this._subscribe();
    this._render();
  }
  getCardSize() { return 12; }
  getGridOptions() { return { columns: 'full', rows: 'auto' }; }

  _subscribe() {
    const h = this._hass;
    if (!h || !this.isConnected || !this._c || !h.states[this._c.meals]) return;
    if (this._sub && this._conn === h.connection) return;
    this._unsubscribe();
    this._conn = h.connection;
    const sub = h.connection.subscribeMessage((m) => { this._items = (m && m.items) || []; this._render(); }, { type: 'todo/item/subscribe', entity_id: this._c.meals });
    this._sub = sub;
    sub.catch((e) => { console.warn('hov food: meals', e); if (this._sub === sub) this._sub = null; });
  }
  _unsubscribe() {
    const s = this._sub;
    this._sub = null;
    if (s) s.then((f) => f && f()).catch(() => {});
  }
  _mark(uid, status) {
    const it = (this._items || []).find((x) => x.uid === uid);
    if (!it) return;
    const before = it.status;
    it.status = status;
    this._render();
    this._hass.callService('todo', 'update_item', { item: uid, status }, { entity_id: this._c.meals }).catch((e) => {
      console.warn('hov food: save', e);
      it.status = before;
      this._undo = { error: 'Couldn' + APOS + 't save that. Try again.' };
      this._toastTimer();
    });
  }
  _toastTimer() {
    clearTimeout(this._undoT);
    this._undoT = setTimeout(() => { this._undo = null; this._render(); }, UNDO_MS);
    this._render();
  }
  _click(e) {
    const b = e.target.closest('[data-made],[data-undo],[data-nav]');
    if (!b) return;
    if (b.dataset.nav) return go(b.dataset.nav);
    if (b.dataset.made) {
      const it = (this._items || []).find((x) => x.uid === b.dataset.made);
      if (!it) return;
      this._undo = { uid: it.uid, name: it.summary };
      this._mark(it.uid, 'completed');
      this._toastTimer();
    } else if (this._undo) {
      const uid = this._undo.uid;
      clearTimeout(this._undoT);
      this._undo = null;
      this._mark(uid, 'needs_action');
    }
  }
  _meal(it) {
    const f = {};
    String(it.description || '').split('\n').forEach((l) => { const i = l.indexOf(':'); if (i > 0) f[l.slice(0, i).trim()] = l.slice(i + 1).trim(); });
    return { uid: it.uid, name: it.summary, servings: (f.servings || '').replace(/^(\d+) each$/, 'Makes $1'), delivered: day(f.delivered), image: /^https:\/\//.test(f.image || '') ? f.image : '' };
  }
  _put(id, html) {
    if (this._last[id] === html) return;
    this._last[id] = html;
    const el = this.shadowRoot.getElementById(id);
    el.innerHTML = html;
    el.querySelectorAll('img').forEach((i) => { i.onerror = () => i.remove(); });
  }
  _render() {
    if (!this._hass || !this._c || !this.shadowRoot) return;
    const h = this._hass, c = this._c, now = new Date(), today = midnight();
    const all = (this._items || []).map((x) => Object.assign(this._meal(x), { open: x.status !== 'completed' }));
    const left = all.filter((m) => m.open);
    const st = (id) => (bad(h.states[id]) ? null : h.states[id]);

    const sub = !this._items ? '' : left.length ? left.length + (left.length === 1 ? ' meal' : ' meals') + ' left to make' : all.length ? 'Everything' + APOS + 's made' : 'No meals here yet';
    const t = now.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }).split(/\s/);
    this._put('head', '<div class="head"><div><div class="date">' + WEEKDAYS[now.getDay()] + ' ' + now.getDate() + ' ' + MONTH[now.getMonth()] + '</div><h1>Food</h1><div class="sub">' + sub + '&nbsp;</div></div><div class="clock"><b>' + t[0] + '</b><span>' + (t[1] || '') + '</span></div></div>');

    // Next Prefare delivery: the next-delivery sensor keeps a closed week until its day has passed.
    const nd = st(c.next_delivery), pd = nd && day(nd.state);
    const prefare = pd && pd >= today ? pd : null;

    const got = all.length && all[0].delivered;
    const ago = got ? -daysAway(got) : null;
    const gotText = !got ? '' : 'Delivered ' + (ago === 0 ? 'today' : ago === 1 ? 'yesterday' : ago < 7 ? WEEKDAYS[got.getDay()] : mdy(got));
    this._put('meals', '<div class="pt"><h2>In the fridge</h2><span>' + gotText + '</span></div>' + (left.length
      ? '<div class="meals">' + left.map((m) => '<article class="meal"><div class="ph">' + icon(ICONS.plate, 44, 1.5) + (m.image ? '<img alt="" src="' + esc(m.image) + '">' : '') + '</div><div class="mb"><div class="mn">' + esc(m.name) + '</div><div class="mf"><span>' + esc(m.servings) + '</span><button class="made" data-made="' + esc(m.uid) + '" aria-label="Made ' + esc(m.name) + '">' + icon(ICONS.check, 18, 2.6) + 'Made it</button></div></div></article>').join('') + '</div>'
      : !h.states[c.meals] || !this._items ? '<div class="none">' + (h.states[c.meals] ? 'Loading' : 'The meal list isn' + APOS + 't available') + '</div>'
        : '<div class="none"><b>' + (all.length ? 'Everything' + APOS + 's made' : 'Nothing here yet') + '</b>' + (prefare ? 'More Prefare meals arrive ' + (daysAway(prefare) < 2 ? when(prefare).toLowerCase() : when(prefare)) + '.' : '') + '</div>'));

    const nl = st(c.nurturelife), nlD = nl && day(nl.state);
    const ks = st(c.groceries), ksD = ks && !isNaN(new Date(ks.state)) ? new Date(ks.state) : null;
    const rows = [
      { name: 'NurtureLife', d: nlD && nlD >= today ? nlD : null, color: '#3E8E5E', icon: ICONS.box, none: 'No date yet' },
      { name: 'Prefare', d: prefare, color: '#C8741A', icon: ICONS.bag, none: 'No date yet', nav: c.picker_path },
      { name: 'King Soopers', d: ksD && daysAway(ksD) >= 0 ? ksD : null, color: '#2F6FD0', icon: ICONS.cart, none: 'No order yet', nav: c.groceries_path }
    ].sort((a, b) => (a.d ? +a.d : Infinity) === (b.d ? +b.d : Infinity) ? 0 : (a.d ? +a.d : Infinity) - (b.d ? +b.d : Infinity));
    this._put('next', '<div class="pt" style="margin-bottom:6px"><h2>Coming up</h2></div>' + rows.map((r) => {
      const tag = r.nav ? 'button' : 'div';
      const far = r.d && daysAway(r.d) > 6;
      return '<' + tag + ' class="row"' + (r.nav ? ' data-nav="' + esc(r.nav) + '"' : '') + '><span class="ic" style="background:' + r.color + '">' + icon(r.icon, 22) + '</span><span class="rn">' + r.name + '</span><span class="rw">' +
        (r.d ? '<b>' + when(r.d) + '</b>' + (far ? WEEKDAYS[r.d.getDay()] : daysAway(r.d) > 1 ? mdy(r.d) : wmd(r.d)) : r.none) + '</span></' + tag + '>';
    }).join(''));

    const weeks = c.weeks.map(st).filter(Boolean).map((w) => ({ d: day(w.state), a: w.attributes })).filter((w) => w.d && w.d >= today).sort((a, b) => a.d - b.d);
    let todo = null;
    const list = weeks.map((w) => {
      const cut = w.a.cutoff ? new Date(w.a.cutoff) : null, open = cut && cut > now;
      if (!w.a.updated && open && !todo) todo = w;
      const n = w.a.meal_count || 0;
      return '<div class="wk"><div><b>' + wmd(w.d) + '</b><span>' + (w.a.updated || !open ? n + (n === 1 ? ' meal' : ' meals') : 'Choose by ' + wmd(cut)) + '</span></div><span class="pill ' + (w.a.updated ? 'yes">' + icon(ICONS.check, 15, 3) + 'Picked' : 'no">' + (open ? 'Not picked' : 'Default order')) + '</span></div>';
    }).join('');
    this._put('picks', '<div class="pt" style="margin-bottom:6px"><h2>Prefare picks</h2></div>' + (list || '<div class="none">No open weeks right now</div>') +
      (todo ? '<button class="pick" data-nav="' + esc(c.picker_path + '?week=' + todo.a.delivery_date) + '">Pick meals for ' + mdy(todo.d) + '</button>' : ''));

    const u = this._undo;
    this._put('toast', !u ? '' : u.error ? '<div class="toast" style="padding:16px 26px"><span>' + u.error + '</span></div>' : '<div class="toast"><span>' + esc(u.name) + ' made</span><button data-undo="1">Undo</button></div>');
  }
}

window.customCards = window.customCards || [];
[['hov-tab-bar', HovTabBar, 'House overview: tab bar', 'Floating tabs along the bottom'], ['hov-food-card', HovFoodCard, 'House overview: food', 'Meals to make, food deliveries and Prefare picks']].forEach(([tag, cls, name, description]) => {
  if (!customElements.get(tag)) {
    customElements.define(tag, cls);
    window.customCards.push({ type: tag, name, description, preview: false });
  }
});
console.info('house tabs ' + TABS_VERSION);
