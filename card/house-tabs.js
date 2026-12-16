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
 *
 * type: custom:hov-house-card
 * floors:                                 # top floor first; rooms left to right
 *   - - { id: den, name: Den, art: den, width: 1.2, lights: [{ entity: light.x, name: Lamp }] }
 *   - - { id: tv, name: Entertainment, art: tv, tv: { entity: media_player.y, name: TV }, lights: [...] }
 *     # art: bed | kitchen | living | den | tv | play | kids. Light option keep: true = "Lights off" leaves it on.
 *     # living also takes tree: switch.z
 * status:                                 # chips above the house
 *   - { kind: lock | door | garage | leak, name: Front door, entities: [lock.x], names: [Front] }
 * climate: climate.x
 * toggles:
 *   - { entity: switch.z, name: Christmas tree, note: Off at midnight, confirm: "Ask this before turning on" }
 */
const TABS_VERSION = '1.1.0';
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
  lock: '<rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  door: '<path d="M6 21V4h12v17M3.5 21h17M14.5 12.5v.1"/>',
  garage: '<path d="M3 20V9l9-5 9 5v11M7 20v-8h10v8M7 16h10"/>',
  leak: '<path d="M12 3.5s6 6.3 6 10.5a6 6 0 0 1-12 0c0-4.2 6-10.5 6-10.5z"/>',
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

/* ---------- house: a cutaway drawing where rooms glow with their lights ---------- */
const WOOD = '#6E5B48';
const floorLamp = (x, y, f) => '<path d="M' + x + ' ' + y + 'v-58" stroke="' + WOOD + '" stroke-width="4"/><path d="M' + (x - 12) + ' ' + y + 'h24" stroke="' + WOOD + '" stroke-width="5" stroke-linecap="round"/><path d="M' + (x - 11) + ' ' + (y - 82) + 'h22l8 26h-38z" fill="' + f + '"/>';
const tableLamp = (x, y, f) => '<path d="M' + x + ' ' + y + 'v-14" stroke="' + WOOD + '" stroke-width="4"/><path d="M' + (x - 8) + ' ' + (y - 32) + 'h16l6 20h-28z" fill="' + f + '"/>';
const pendant = (x, y, f) => '<path d="M' + x + ' 0v' + y + '" stroke="' + WOOD + '" stroke-width="3"/><path d="M' + (x - 22) + ' ' + (y + 16) + 'a22 18 0 0 1 44 0z" fill="' + f + '"/>';
const ART = {
  bed: (f) => [186, 130, '<rect x="44" y="60" width="98" height="50" rx="9" fill="#A98A6B"/><rect x="40" y="92" width="106" height="32" rx="8" fill="#F7F2EA"/><rect x="52" y="80" width="36" height="18" rx="7" fill="#fff"/><rect x="98" y="80" width="36" height="18" rx="7" fill="#fff"/><rect x="6" y="98" width="28" height="30" rx="4" fill="' + WOOD + '"/><rect x="152" y="98" width="28" height="30" rx="4" fill="' + WOOD + '"/>' + tableLamp(20, 98, f[0]) + tableLamp(166, 98, f[1])],
  kitchen: (f) => [140, 160, '<rect x="8" y="106" width="124" height="54" rx="4" fill="#A98A6B"/><rect x="48" y="106" width="46" height="54" fill="#57483B"/><rect x="54" y="122" width="34" height="26" rx="3" fill="#8B7A69"/><path d="M54 62h34l8 18H46z" fill="' + WOOD + '"/><rect x="56" y="80" width="30" height="6" rx="3" fill="' + f[0] + '"/><path d="M8 103h124" stroke="#F7F2EA" stroke-width="6"/>'],
  living: (f, x) => [206, 160, (x.tree == null ? '' : '<path d="M48 40l22 34H58l18 28H62l20 34H14l20-34H20l18-28H26z" fill="#4F7A55"/>' + [[48, 38], [42, 66], [57, 70], [36, 92], [52, 96], [64, 99], [28, 126], [45, 122], [60, 128], [72, 130]].map((p) => '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="4.5" fill="' + x.tree + '"/>').join('') + '<path d="M43 136h10v14H43zM34 150h28v10H34z" fill="' + WOOD + '"/>') + pendant(148, 52, f[0]) + '<path d="M104 116h88M114 116v42M182 116v42" stroke="' + WOOD + '" stroke-width="7" stroke-linecap="round"/><path d="M98 158v-52M198 158v-52" stroke="#A98A6B" stroke-width="5" stroke-linecap="round"/>'],
  den: (f) => [196, 130, '<rect x="10" y="84" width="84" height="32" rx="10" fill="#A98A6B"/><rect x="6" y="100" width="92" height="26" rx="8" fill="#C2A27F"/>' + floorLamp(112, 128, f[0]) + '<path d="M134 128V84h54v44" fill="#57483B"/><path d="M130 98h62v7h-62z" fill="#F7F2EA"/>' + tableLamp(161, 84, f[1])],
  tv: (f, x) => [206, 120, '<rect x="31" y="7" width="144" height="88" rx="13" fill="' + (x.halo || 'none') + '" opacity="0.85"/><rect x="38" y="14" width="130" height="74" rx="6" fill="#2B2621"/><rect x="43" y="19" width="120" height="64" rx="3" fill="' + (x.tv ? '#7FA6D6' : '#4A433C') + '"/><rect x="22" y="98" width="162" height="21" rx="4" fill="#A98A6B"/><path d="M103 98v21" stroke="' + WOOD + '" stroke-width="3"/>'],
  play: (f) => [220, 120, '<path d="M66 118L112 34l46 84z" fill="#E9D7BC"/><path d="M98 118l14-38 14 38z" fill="#8B6F52"/><path d="M66 118L112 34l46 84" fill="none" stroke="' + WOOD + '" stroke-width="4" stroke-linejoin="round"/>' + [[78, 98], [89, 78], [100, 58], [112, 40], [124, 58], [135, 78], [146, 98]].map((p) => '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="5" fill="' + f[0] + '"/>').join('') + '<rect x="176" y="96" width="22" height="22" rx="4" fill="#C96B4B"/><rect x="18" y="98" width="20" height="20" rx="4" fill="#5C8AC2"/>'],
  kids: (f) => [240, 120, '<rect x="10" y="78" width="84" height="26" rx="7" fill="#7E9CC4"/><path d="M10 118V62M94 118V74" stroke="' + WOOD + '" stroke-width="6" stroke-linecap="round"/><rect x="18" y="68" width="26" height="15" rx="6" fill="#fff"/><rect x="146" y="78" width="80" height="26" rx="7" fill="#8DB58F"/><path d="M226 118V62M146 118V74" stroke="' + WOOD + '" stroke-width="6" stroke-linecap="round"/><rect x="192" y="68" width="26" height="15" rx="6" fill="#fff"/><rect x="106" y="92" width="28" height="26" rx="4" fill="' + WOOD + '"/>' + tableLamp(120, 92, f[0]) + '<path d="M170 0v10" stroke="' + WOOD + '" stroke-width="3"/><path d="M152 24a18 14 0 0 1 36 0z" fill="' + f[1] + '"/><circle cx="60" cy="18" r="8" fill="' + f[2] + '"/>']
};
const HOUSE_CSS = FOOD_CSS + `
.cols{grid-template-columns:minmax(0,1fr) 330px}
.chips{display:flex;gap:10px;margin-bottom:12px;flex-wrap:wrap}
.chip{flex:1 1 auto;display:flex;align-items:center;gap:10px;text-align:left;color:inherit;border-radius:999px;padding:6px 16px 6px 6px;border:1px solid rgba(255,255,255,0.95);background:linear-gradient(180deg,rgba(255,255,255,0.9),rgba(255,255,255,0.66));box-shadow:0 8px 16px -8px rgba(60,45,30,0.25)}
.chip i{width:38px;height:38px;flex:none;border-radius:50%;display:flex;align-items:center;justify-content:center;background:#D6E8D8;color:#1F5A36}
.chip.warn i{background:#FBE0B5;color:#6B3F05}
.chip.bad{background:#B3261E;color:#fff}
.chip.bad i{background:#fff;color:#B3261E}
.chip.bad span span{color:#fff}
.chip b{display:block;font-size:15px;line-height:1.2}
.chip span span{font-size:13px;color:#6E655B}
.chip.off{justify-content:center;font-size:15px;font-weight:700;padding:6px 20px;min-height:52px}
.chip.off:disabled{opacity:.5;cursor:default}
.roof{display:block;width:100%;height:84px}
.up{margin:0 20px;padding:9px;background:#F4EFE7;display:flex;gap:8px;height:clamp(206px,27vh,300px);box-shadow:0 18px 36px -12px rgba(60,45,30,0.4)}
.grass{position:relative;height:8px;background:#7F8F62;border-radius:4px 4px 0 0}
.earth{position:relative;background:#A08C76;border-radius:0 0 26px 26px;padding:0 20px 18px}
.down{padding:9px;background:#F4EFE7;border-radius:0 0 14px 14px;display:flex;gap:8px;height:clamp(178px,23vh,260px)}
.room{position:relative;overflow:hidden;min-width:0;border:0;border-radius:10px;padding:10px 12px;color:#2B2621;text-align:left;display:flex;justify-content:space-between;align-items:flex-start;gap:6px}
.room svg{position:absolute;left:0;bottom:0;width:100%}
.room.on{box-shadow:inset 0 0 0 3px #2B2621}
.room b{position:relative;font-size:15px;line-height:1.25}
.room span{position:relative;font-size:14px;font-weight:700;white-space:nowrap;line-height:1.35}
.side{gap:14px}
.side .g{padding:16px 20px}
#panel{min-height:232px}
.ph2{display:flex;justify-content:space-between;align-items:center;gap:12px;margin-bottom:6px}
.ph2 h2{font-size:22px;font-weight:700;letter-spacing:-0.01em}
.ph2 p{margin:0;font-size:14px;color:#6E655B}
.lamp{margin-top:8px}
.lamp div{display:flex;justify-content:space-between;font-size:15px;margin-bottom:5px}
.lamp div b{font-weight:600}
.lamp div span{color:#6E655B}
input[type=range]{-webkit-appearance:none;appearance:none;display:block;margin:0;width:100%;height:30px;border-radius:999px;cursor:pointer;touch-action:pan-y}
input[type=range]:focus-visible{outline:3px solid #2F6FD0;outline-offset:2px}
input[type=range]::-webkit-slider-thumb{-webkit-appearance:none;width:8px;height:26px;border-radius:4px;background:#fff;box-shadow:0 1px 4px rgba(40,30,20,0.45)}
input[type=range]::-moz-range-thumb{width:8px;height:26px;border:0;border-radius:4px;background:#fff;box-shadow:0 1px 4px rgba(40,30,20,0.45)}
.sw{width:60px;height:44px;padding:4px 0;border:0;background:none;flex:none}
.sw i{display:block;width:60px;height:36px;border-radius:999px;padding:3px;background:#B9AFA2;transition:background .15s}
.sw i:before{content:'';display:block;width:30px;height:30px;border-radius:50%;background:#fff;box-shadow:0 2px 5px rgba(0,0,0,0.2);transition:transform .15s}
.sw[aria-checked=true] i{background:#F3B152}
.sw[aria-checked=true] i:before{transform:translateX(24px)}
.sw:disabled{opacity:.45;cursor:default}
.line{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:46px}
.line b{display:block;font-size:16px}
.line p{margin:1px 0 0;font-size:14px;line-height:1.35;color:#6E655B}
.heat{display:flex;align-items:center;justify-content:space-between}
.heat b{font-size:54px;font-weight:300;letter-spacing:-0.04em;line-height:1.05}
.heat button{width:50px;height:50px;border-radius:50%;border:0;background:#fff;color:#2B2621;font-size:26px;line-height:1;box-shadow:0 4px 12px -2px rgba(60,45,30,0.28)}
.cap{text-align:center;font-size:14px;color:#6E655B;margin-top:4px}
.ask{display:flex;gap:8px;margin-top:10px}
.ask button{flex:1;border:0;border-radius:999px;min-height:46px;font-weight:700;font-size:15px;background:#F3B152;color:#2B2621}
.ask button+button{background:rgba(43,38,33,0.10)}
#toggles{display:flex;flex-direction:column;gap:14px}
#toggles .g{padding:10px 20px}
@media (max-width:960px){.cols{grid-template-columns:minmax(0,1fr)}}
@media (max-width:720px){.roof{height:44px}.up{margin:0 8px;padding:6px;gap:5px;height:190px}.earth{padding:0 8px 8px}.down{padding:6px;gap:5px;height:170px}.room{flex-direction:column;justify-content:flex-start;gap:0;padding:7px 8px}.room b{font-size:13px}.room span{font-size:12px}.chip{flex:1 1 44%}}
@media (prefers-reduced-motion:reduce){.sw i,.sw i:before{transition:none}}
`;
const TRACK = (n) => 'linear-gradient(90deg,#F3B152 ' + n + '%,rgba(74,58,42,0.14) ' + n + '%)';

class HovHouseCard extends HTMLElement {
  setConfig(c) {
    if (!c || !Array.isArray(c.floors) || !c.floors.length) throw new Error('List the floors and their rooms');
    this._c = c;
    this._rooms = [].concat(...c.floors);
    this._sel = this._sel || this._rooms[0].id;
    this._last = {};
    this._opt = {};
    if (!this.shadowRoot) {
      this.attachShadow({ mode: 'open' });
      const root = this.shadowRoot;
      root.innerHTML = '<style>' + HOUSE_CSS + '</style><div id="head"></div><div class="cols"><div><div id="chips" class="chips"></div><div id="house"></div></div><div class="side"><section class="g" id="panel"></section><section class="g" id="heat"></section><div id="toggles"></div></div></div>';
      root.addEventListener('click', (e) => this._click(e));
      root.addEventListener('input', (e) => this._slide(e, false));
      root.addEventListener('change', (e) => this._slide(e, true));
    }
    this._render();
  }
  connectedCallback() { this._tick = setInterval(() => this._render(), 10000); this._render(); }
  disconnectedCallback() { clearInterval(this._tick); this._drag = null; this._ask = null; }
  set hass(h) {
    this._hass = h;
    // Drop a shown-early change as soon as the real state agrees with it.
    Object.keys(this._opt || {}).forEach((id) => { const o = this._opt[id], s = h.states[id]; if (s && o.on === (s.state !== 'off') && (o.level == null || Math.abs(this._real(s) - o.level) < 3)) delete this._opt[id]; });
    this._render();
  }
  getCardSize() { return 12; }
  getGridOptions() { return { columns: 'full', rows: 'auto' }; }

  _real(s) { return bad(s) || s.state === 'off' ? 0 : s.attributes.brightness != null ? Math.max(1, Math.round(s.attributes.brightness / 2.55)) : 100; }
  _early(id, on, level) { this._opt[id] = { on, level, until: Date.now() + 4000 }; setTimeout(() => this._render(), 4100); }
  _o(id) { const o = this._opt[id]; if (o && o.until < Date.now()) { delete this._opt[id]; return null; } return o; }
  _on(id) { const o = this._o(id), s = this._hass.states[id]; return o ? o.on : !bad(s) && s.state !== 'off' && s.state !== 'standby'; }
  _light(l) {
    const s = this._hass.states[l.entity], o = this._o(l.entity), gone = bad(s);
    const modes = (s && s.attributes.supported_color_modes) || [];
    const level = gone ? 0 : o ? (o.on ? (o.level == null ? this._real(s) || 100 : o.level) : 0) : this._real(s);
    return { l, s, gone, level, on: level > 0, dim: modes.some((m) => m !== 'onoff'), label: gone ? 'Offline' : level ? (modes.some((m) => m !== 'onoff') ? level + '%' : 'On') : 'Off' };
  }
  _room(r) {
    const ls = (r.lights || []).map((l) => this._light(l)), lit = ls.filter((x) => x.on);
    const avg = lit.length ? Math.round(lit.reduce((a, x) => a + x.level, 0) / lit.length) : 0;
    const tv = r.tv ? this._on(r.tv.entity) : false;
    const n = ls.length, alive = ls.filter((x) => !x.gone).length;
    const sum = !n ? '' : !alive ? 'Offline' : !lit.length ? (n === 1 ? ls[0].l.name + ' off' : 'All off') : n === 1 ? ls[0].l.name + ' on' : lit.length === n ? (n === 2 ? 'Both on' : 'All ' + n + ' on') : lit.length + ' of ' + n + ' on';
    return { r, ls, lit, avg, tv, sum, alive, short: tv ? 'TV on' : lit.length ? (lit.some((x) => x.dim) ? avg + '%' : 'On') : n && !alive ? 'Offline' : 'Off' };
  }
  _call(d, s, data, id) {
    this._hass.callService(d, s, data || {}, { entity_id: id }).catch((e) => { console.warn('hov house:', d + '.' + s, e); [].concat(id).forEach((x) => delete this._opt[x]); this._render(); });
    this._render();
  }
  _slide(e, done) {
    const el = e.target, id = el.dataset && el.dataset.light;
    if (!id) return;
    const v = Number(el.value);
    el.style.background = TRACK(v);
    const lab = el.parentNode.querySelector('span');
    if (lab) lab.textContent = v ? v + '%' : 'Off';
    this._drag = done ? null : id;
    if (!done) return;
    this._early(id, v > 0, v);
    if (v) this._call('light', 'turn_on', { brightness_pct: v }, id); else this._call('light', 'turn_off', {}, id);
  }
  _click(e) {
    const b = e.target.closest('button');
    if (!b || b.disabled) return;
    const d = b.dataset;
    if (d.room) { this._sel = d.room; return this._render(); }
    if (d.more) { const ev = new Event('hass-more-info', { bubbles: true, composed: true }); ev.detail = { entityId: d.more }; return this.dispatchEvent(ev); }
    if (d.lights) {
      const x = this._room(this._rooms.find((r) => r.id === d.lights)), off = x.lit.length > 0;
      const ids = (off ? x.lit : x.ls.filter((l) => !l.gone)).map((l) => l.l.entity);
      ids.forEach((id) => this._early(id, !off, null));
      if (ids.length) this._call('light', off ? 'turn_off' : 'turn_on', {}, ids);
    } else if (d.alloff) {
      const ids = this._offable().map((l) => l.l.entity);
      ids.forEach((id) => this._early(id, false, null));
      if (ids.length) this._call('light', 'turn_off', {}, ids);
    } else if (d.tv) {
      const on = this._on(d.tv);
      this._early(d.tv, !on, null);
      this._call('media_player', on ? 'turn_off' : 'turn_on', {}, d.tv);
    } else if (d.toggle) {
      const t = this._c.toggles.find((x) => x.entity === d.toggle), on = this._on(t.entity);
      if (!on && t.confirm && !d.sure) { this._ask = t.entity; return this._render(); }
      this._ask = null;
      this._early(t.entity, !on, null);
      this._call('homeassistant', on ? 'turn_off' : 'turn_on', {}, t.entity);
    } else if (d.cancel) { this._ask = null; this._render(); } else if (d.temp) {
      const a = this._hass.states[this._c.climate].attributes;
      const now = this._want == null ? Math.round(a.temperature) : this._want;
      this._want = Math.min(this._c.max_temp || 78, Math.max(this._c.min_temp || 58, now + Number(d.temp)));
      clearTimeout(this._wantT);
      this._wantT = setTimeout(() => {
        const t = this._want;
        this._call('climate', 'set_temperature', { temperature: t }, this._c.climate);
        this._wantT = setTimeout(() => { this._want = null; this._render(); }, 5000);
      }, 900);
      this._render();
    }
  }
  _offable() { return [].concat(...this._rooms.map((r) => (r.lights || []).map((l) => this._light(l)))).filter((l) => l.on && !l.l.keep); }
  _status(x) {
    const ids = x.entities || [], st = ids.map((id) => this._hass.states[id]);
    const gone = st.filter(bad).length === st.length;
    if (gone) return { c: 'warn', t: 'Offline' };
    if (x.kind === 'lock') return st[0].state === 'locked' ? { c: '', t: 'Locked' } : { c: 'warn', t: st[0].state === 'unlocked' ? 'Unlocked' : st[0].state.charAt(0).toUpperCase() + st[0].state.slice(1) };
    if (x.kind === 'leak') return st.some((s) => s && s.state === 'on') ? { c: 'bad', t: 'Water found' } : { c: '', t: 'Dry' };
    if (x.kind === 'garage') return st[0].state === 'closed' ? { c: '', t: 'Closed' } : { c: 'warn', t: st[0].state.charAt(0).toUpperCase() + st[0].state.slice(1) };
    const open = ids.filter((id, i) => st[i] && st[i].state === 'on').map((id) => (x.names || [])[ids.indexOf(id)] || 'One');
    if (open.length) return { c: 'warn', t: open.join(' and ') + ' open' };
    const lost = ids.filter((id, i) => bad(st[i])).map((id) => (x.names || [])[ids.indexOf(id)] || 'One');
    return lost.length ? { c: 'warn', t: lost.join(' and ') + ' offline' } : { c: '', t: 'Closed' };
  }
  _put(id, html) {
    if (this._last[id] === html) return;
    this._last[id] = html;
    const root = this.shadowRoot, el = root.getElementById(id), f = root.activeElement;
    // Keep keyboard focus on the same control when its section is redrawn.
    const key = f && el.contains(f) ? ['room', 'light', 'lights', 'tv', 'toggle', 'temp', 'alloff'].filter((k) => f.dataset[k]).map((k) => '[data-' + k + '="' + f.dataset[k] + '"]')[0] : null;
    el.innerHTML = html;
    const again = key && el.querySelector(key);
    if (again) again.focus({ preventScroll: true });
  }
  _render() {
    if (!this._hass || !this._c || !this.shadowRoot) return;
    const h = this._hass, c = this._c, now = new Date();
    const rooms = this._rooms.map((r) => this._room(r));
    const n = rooms.reduce((a, x) => a + x.lit.length, 0);
    const stat = (c.status || []).map((x) => Object.assign({ x }, this._status(x)));
    const wrong = stat.filter((s) => s.c);
    const sub = (n === 0 ? 'No lights on' : n === 1 ? '1 light on' : n + ' lights on') + ' ' + U(183) + ' ' + (wrong.length ? wrong.map((s) => s.x.name + ': ' + s.t.toLowerCase()).join(', ') : 'everything' + APOS + 's closed up');
    const t = now.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }).split(/\s/);
    this._put('head', '<div class="head"><div><div class="date">' + WEEKDAYS[now.getDay()] + ' ' + now.getDate() + ' ' + MONTH[now.getMonth()] + '</div><h1>House</h1><div class="sub">' + esc(sub) + '</div></div><div class="clock"><b>' + t[0] + '</b><span>' + (t[1] || '') + '</span></div></div>');
    this._put('chips', stat.map((s) => '<button class="chip ' + s.c + '" data-more="' + esc((s.x.entities || [])[0]) + '"><i>' + icon(ICONS[s.x.kind], 20) + '</i><span><b>' + esc(s.x.name) + '</b><span>' + esc(s.t) + '</span></span></button>').join('') +
      '<button class="chip off" data-alloff="1"' + (this._offable().length ? '' : ' disabled') + '>Lights off</button>');

    const draw = (x) => {
      const r = x.r, fill = x.ls.map((l) => (l.gone ? '#CFC7BC' : l.on ? '#F3B152' : '#fff'));
      const glowLamp = x.ls.find((l) => l.on), rgb = r.tv && glowLamp && glowLamp.s.attributes.rgb_color;
      const extra = { tv: x.tv, halo: r.tv && glowLamp ? (rgb ? 'rgb(' + rgb.join(',') + ')' : '#F3B152') : null, tree: r.tree ? (this._on(r.tree) ? '#F3B152' : '#E8E1D6') : null };
      const a = (ART[r.art] || ART.den)(fill, extra);
      const bg = x.tv ? 'linear-gradient(0deg,#D3DAE4,#B4C1D3)' : x.lit.length ? 'linear-gradient(0deg,rgba(255,226,160,' + (0.35 + x.avg / 160).toFixed(2) + '),rgba(252,205,120,' + (0.25 + x.avg / 135).toFixed(2) + '))' : 'linear-gradient(0deg,#C9C0B6,#B9B0A6)';
      return '<button class="room' + (r.id === this._sel ? ' on' : '') + '" data-room="' + esc(r.id) + '" aria-pressed="' + (r.id === this._sel) + '" style="flex:' + (r.width || 1) + ' 1 0;background:' + bg + '"><svg viewBox="0 0 ' + a[0] + ' ' + a[1] + '" height="' + a[1] + '" preserveAspectRatio="xMidYMax meet" aria-hidden="true">' + a[2] + '</svg><b>' + esc(r.name) + '</b><span>' + x.short + '</span></button>';
    };
    const fl = c.floors.map((f) => f.map((r) => draw(rooms.find((x) => x.r === r))).join(''));
    this._put('house', '<svg class="roof" viewBox="0 0 760 84" preserveAspectRatio="none" aria-hidden="true"><path d="M2 84L150 6H610L758 84z" fill="#8A6E57" stroke="#735A46" stroke-width="3"/></svg><div class="up">' + fl[0] + '</div>' + (fl[1] ? '<div class="grass"></div><div class="earth"><div class="down">' + fl[1] + '</div></div>' : ''));

    if (!this._drag) {
      const x = rooms.find((y) => y.r.id === this._sel) || rooms[0], r = x.r;
      this._put('panel', '<div class="ph2"><div><h2>' + esc(r.name) + '</h2><p>' + esc(x.sum) + '</p></div>' + (x.ls.length ? '<button class="sw" role="switch" data-lights="' + esc(r.id) + '" aria-checked="' + (x.lit.length > 0) + '" aria-label="' + esc(r.name) + ' lights"' + (x.alive ? '' : ' disabled') + '><i></i></button>' : '') + '</div>' +
        x.ls.map((l) => '<div class="lamp"><div><b>' + esc(l.l.name) + '</b><span>' + l.label + '</span></div>' + (l.dim && !l.gone ? '<input type="range" min="0" max="100" value="' + l.level + '" data-light="' + esc(l.l.entity) + '" aria-label="' + esc(l.l.name) + ' brightness" style="background:' + TRACK(l.level) + '">' : '') + '</div>').join('') +
        (r.tv ? '<div class="line" style="margin-top:12px"><div><b>' + esc(r.tv.name) + '</b><p>' + (bad(h.states[r.tv.entity]) ? 'Asleep or offline' : x.tv ? 'On' : 'Off') + '</p></div><button class="sw" role="switch" data-tv="' + esc(r.tv.entity) + '" aria-checked="' + x.tv + '" aria-label="' + esc(r.tv.name) + '"' + (bad(h.states[r.tv.entity]) ? ' disabled' : '') + '><i></i></button></div>' : ''));
    }

    const cl = h.states[c.climate], D = U(176);
    if (bad(cl)) this._put('heat', '<div class="pt" style="margin:0"><h2>Heat</h2><span>Offline</span></div>');
    else {
      const a = cl.attributes, one = a.temperature != null, act = { heating: 'Heating now', cooling: 'Cooling now' }[a.hvac_action] || (cl.state === 'off' ? 'Off' : 'Idle');
      this._put('heat', '<div class="pt" style="margin-bottom:4px"><h2>' + (cl.state === 'cool' ? 'Cooling' : 'Heat') + '</h2><span>' + act + '</span></div>' +
        (cl.state === 'off' ? '' : one ? '<div class="heat"><button data-temp="-1" aria-label="Lower temperature">' + U(8211) + '</button><b>' + (this._want == null ? Math.round(a.temperature) : this._want) + D + '</b><button data-temp="1" aria-label="Raise temperature">+</button></div>' : '<div class="heat" style="justify-content:center"><b style="font-size:40px">' + Math.round(a.target_temp_low) + U(8211) + Math.round(a.target_temp_high) + D + '</b></div>') +
        '<div class="cap">' + Math.round(a.current_temperature) + D + ' inside now' + (a.current_humidity != null ? ' ' + U(183) + ' ' + a.current_humidity + '% humidity' : '') + '</div>');
    }
    this._put('toggles', (c.toggles || []).map((g) => {
      const s = h.states[g.entity], on = this._on(g.entity), asking = this._ask === g.entity && !on;
      return '<section class="g"><div class="line"><div><b>' + esc(g.name) + '</b><p>' + esc(bad(s) ? 'Offline' : asking ? g.confirm : g.note || '') + '</p></div>' + (asking ? '' : '<button class="sw" role="switch" data-toggle="' + esc(g.entity) + '" aria-checked="' + on + '" aria-label="' + esc(g.name) + '"' + (bad(s) ? ' disabled' : '') + '><i></i></button>') + '</div>' +
        (asking ? '<div class="ask"><button data-toggle="' + esc(g.entity) + '" data-sure="1">Turn on</button><button data-cancel="1">Cancel</button></div>' : '') + '</section>';
    }).join(''));
  }
}

window.customCards = window.customCards || [];
[['hov-tab-bar', HovTabBar, 'House overview: tab bar', 'Floating tabs along the bottom'], ['hov-food-card', HovFoodCard, 'House overview: food', 'Meals to make, food deliveries and Prefare picks'], ['hov-house-card', HovHouseCard, 'House overview: house', 'Cutaway of the house with its lights, doors and heat']].forEach(([tag, cls, name, description]) => {
  if (!customElements.get(tag)) {
    customElements.define(tag, cls);
    window.customCards.push({ type: tag, name, description, preview: false });
  }
});
console.info('house tabs ' + TABS_VERSION);
