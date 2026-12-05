// Runs inside a Prefare /menus/<id> page and returns what's on it.
// Written against the page as seen 2026-12-05. It leans on visible text and
// accessibility labels (not CSS class names) so cosmetic redesigns don't break it.
() => {
  const T = (el) => ((el && (el.innerText || el.textContent)) || "").replace(/\s+/g, " ").trim();
  const money = (s) => {
    const m = /\$\s*([\d,]+\.\d{2})/.exec(s || "");
    return m ? parseFloat(m[1].replace(/,/g, "")) : null;
  };
  const abs = (u) => { try { return u ? new URL(u, location.href).href : null; } catch (e) { return null; } };
  const leaves = [...document.querySelectorAll("body *")].filter((e) => e.children.length === 0 && T(e));
  const leafText = (re) => { const e = leaves.find((x) => re.test(T(x))); return e ? T(e) : null; };
  const label = (el) => (el.getAttribute("aria-label") || el.getAttribute("title") || T(el) || "").trim();
  const buttonsIn = (root) => [...root.querySelectorAll("button, [role=button]")];
  const hasButton = (root, re) => buttonsIn(root).some((b) => re.test(label(b)));

  const dayRe = /^(Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday), /;
  const heading = [...document.querySelectorAll("h1,h2,h3,h4")].find((h) => dayRe.test(T(h)));

  const out = {
    url: location.pathname,
    delivery_date_text: heading ? T(heading) : null,
    cutoff_text: leafText(/^Edit by /i),
    status: leafText(/^(Scheduled for Delivery|Skipped|Menu Closed|Delivered|Not Scheduled|Paused|Preparing.*)$/i),
    order_number: null,
    can_skip: hasButton(document, /^Skip delivery$/i),
    can_unskip: hasButton(document, /^(Unskip|Resume)/i),
    unsaved_changes: hasButton(document, /^Save order$/i),
    cart: [],
    subtotal: null,
    delivery_fee: null,
    total: null,
    menu: [],
    warnings: [],
  };

  // ---- Cart panel (right side) ----
  const orderLeaf = leaves.find((x) => /^Order\s*#/i.test(T(x)));
  if (orderLeaf) out.order_number = T(orderLeaf).replace(/^Order\s*#\s*/i, "");
  let cartRoot = null;
  const subLeaf = leaves.find((x) => /^Subtotal$/i.test(T(x)));
  if (subLeaf) {
    cartRoot = subLeaf;
    // Climb until the box also holds the cart rows (or at least the Total line).
    while (cartRoot.parentElement && !(hasButton(cartRoot, /^Remove$/i) && /\bTotal\b/.test(T(cartRoot).replace(/Subtotal/g, "")))) {
      cartRoot = cartRoot.parentElement;
      if (cartRoot === document.body) break;
    }
    if (cartRoot === document.body) { cartRoot = null; out.warnings.push("cart root not isolated"); }
  }
  const amountAfter = (root, re) => {
    if (!root) return null;
    const l = [...root.querySelectorAll("*")].find((e) => e.children.length === 0 && re.test(T(e)));
    if (!l) return null;
    let p = l.parentElement;
    for (let i = 0; i < 3 && p; i++, p = p.parentElement) {
      const v = money(T(p).replace(T(l), ""));
      if (v !== null) return v;
    }
    return null;
  };
  if (cartRoot) {
    out.subtotal = amountAfter(cartRoot, /^Subtotal$/i);
    out.delivery_fee = amountAfter(cartRoot, /^Delivery Fee$/i);
    out.total = amountAfter(cartRoot, /^Total$/i);
    // Prefare renders each cart row twice (one copy hidden, for the other screen size):
    // keep only visible rows, and never the same item twice.
    const seenCart = new Set();
    for (const b of buttonsIn(cartRoot).filter((b) => /^Remove$/i.test(label(b)))) {
      if (!b.getClientRects().length) continue;
      let row = b;
      while (row.parentElement && row !== cartRoot && !row.querySelector("img")) row = row.parentElement;
      if (!row || row === cartRoot) continue;
      const img = row.querySelector("img");
      const rt = T(row);
      const serv = /(\d+)\s+(servings?|each)/i.exec(rt);
      const qtyLeaf = [...row.querySelectorAll("*")].find((e) => e.children.length === 0 && /^\d+$/.test(T(e)));
      const qtyInput = row.querySelector("input");
      let name = img && img.alt ? img.alt.replace(/^Photo of\s*/i, "") : "";
      if (!name) {
        const nl = [...row.querySelectorAll("*")].find((e) => e.children.length === 0 && T(e) && !/\$|servings?|each|Remove|^\d+$/i.test(T(e)));
        name = nl ? T(nl) : rt;
      }
      name = name.trim();
      if (seenCart.has(name)) continue;
      seenCart.add(name);
      out.cart.push({
        name,
        qty: qtyInput && /^\d+$/.test(qtyInput.value) ? parseInt(qtyInput.value, 10) : (qtyLeaf ? parseInt(T(qtyLeaf), 10) : null),
        servings_label: serv ? `${serv[1]} ${serv[2].toLowerCase()}` : null,
        price: money(rt),
      });
    }
  } else {
    out.warnings.push("no cart panel found");
  }

  // ---- Menu cards (left side) ----
  const sectionHeads = [...document.querySelectorAll("h2,h3")].filter((h) => !dayRe.test(T(h)) && !(cartRoot && cartRoot.contains(h)));
  const seen = new Set();
  for (const img of document.querySelectorAll("img[alt]")) {
    if (!/^Photo of /i.test(img.alt)) continue;
    if (cartRoot && cartRoot.contains(img)) continue;
    let card = img;
    while (card.parentElement && !/\/\s*(kit|each)\b/i.test(T(card))) card = card.parentElement;
    if (!card || card === document.body || seen.has(card)) continue;
    // Too big if it wrapped several cards.
    if (card.querySelectorAll('img[alt^="Photo of"]').length > 1) { out.warnings.push(`ambiguous card for ${img.alt}`); continue; }
    seen.add(card);
    const ct = T(card);
    const priceM = /\$\s*([\d,]+\.\d{2})\s*\/\s*(kit|each)/i.exec(ct);
    // Prefare draws the parentheses with CSS, so they aren't in the text.
    const perServ = /\$\s*([\d.]+)\s*per\s*serving/i.exec(ct);
    const serv = /(\d+)\s+(servings?|each)\b/i.exec(ct);
    const inOrder = !hasButton(card, /^Add to order$/i);
    const qtyLeaf = [...card.querySelectorAll("*")].find((e) => e.children.length === 0 && /^\d+$/.test(T(e)));
    const tags = [...card.querySelectorAll("[title],[aria-label]")]
      .map((e) => e.getAttribute("title") || e.getAttribute("aria-label") || "")
      .filter((t) => /^This recipe is /i.test(t))
      .map((t) => t.replace(/^This recipe is\s*/i, ""));
    let section = null;
    for (const h of sectionHeads) {
      if (h.compareDocumentPosition(card) & Node.DOCUMENT_POSITION_FOLLOWING) section = T(h);
    }
    out.menu.push({
      name: img.alt.replace(/^Photo of\s*/i, "").trim(),
      section,
      price: priceM ? parseFloat(priceM[1].replace(/,/g, "")) : null,
      unit: priceM ? priceM[2].toLowerCase() : null,
      price_per_serving: perServ ? parseFloat(perServ[1]) : null,
      servings_label: serv ? `${serv[1]} ${serv[2].toLowerCase()}` : null,
      tags: [...new Set(tags)],
      in_order: inOrder,
      qty: inOrder && qtyLeaf ? parseInt(T(qtyLeaf), 10) : 0,
      favorite: hasButton(card, /^Remove from favorites$/i),
      image: abs(img.currentSrc || img.src),
    });
  }
  if (!out.menu.length) out.warnings.push("no menu cards found");
  return out;
}
