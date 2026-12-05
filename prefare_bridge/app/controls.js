// Finds one meal's controls on a Prefare /menus/<id> page and tags them with
// data-pb attributes so Playwright can click them. Returns what it found.
// Card layout (seen 2026-12-05): photo (img alt "Photo of <name>"), price
// "/ kit", and either an "Add to order" button or a stepper:
//   <button>[minus or trash]</button><span class="tabular-nums">2</span><button>[plus]</button>
(name) => {
  const T = (el) => ((el && (el.innerText || el.textContent)) || "").replace(/\s+/g, " ").trim();
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim().toLowerCase();
  document.querySelectorAll("[data-pb]").forEach((e) => e.removeAttribute("data-pb"));

  // The cart panel holds its own (partly hidden) copy of each meal; use the menu card only.
  const subLeaf = [...document.querySelectorAll("body *")].find((e) => e.children.length === 0 && /^Subtotal$/i.test(T(e)));
  let cartRoot = subLeaf;
  while (cartRoot && cartRoot.parentElement && !/\bRemove\b/.test(T(cartRoot))) cartRoot = cartRoot.parentElement;

  const imgs = [...document.querySelectorAll("img[alt]")].filter(
    (i) => norm(i.alt.replace(/^Photo of\s*/i, "")) === norm(name) && !(cartRoot && cartRoot.contains(i))
  );
  if (!imgs.length) return { found: false };
  let card = imgs[0];
  while (card.parentElement && !/\/\s*(kit|each)\b/i.test(T(card))) card = card.parentElement;

  const add = [...card.querySelectorAll("button")].find((b) => /^Add to order$/i.test(T(b)) && b.getClientRects().length);
  if (add) {
    add.setAttribute("data-pb", "add");
    return { found: true, qty: 0, add: true };
  }
  const qtyEl = [...card.querySelectorAll("span, div")].find(
    (e) => e.children.length === 0 && /^\d+$/.test(T(e)) && e.getClientRects().length &&
      e.previousElementSibling && e.previousElementSibling.tagName === "BUTTON" &&
      e.nextElementSibling && e.nextElementSibling.tagName === "BUTTON"
  );
  if (!qtyEl) return { found: true, qty: null, error: "no stepper on card" };
  qtyEl.previousElementSibling.setAttribute("data-pb", "dec");
  qtyEl.nextElementSibling.setAttribute("data-pb", "inc");
  return {
    found: true,
    qty: parseInt(T(qtyEl), 10),
    dec_disabled: qtyEl.previousElementSibling.disabled,
    inc_disabled: qtyEl.nextElementSibling.disabled,
  };
}
