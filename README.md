# Prefare Bridge for Home Assistant

A Home Assistant app that brings [Prefare](https://prefaremeals.com) meal-kit menus and orders into Home Assistant, so the weekly pick can happen from a dashboard and never gets missed.

## Install

1. Settings → Apps → App store → ⋮ → **Repositories** → add `https://github.com/skylescraper/ha-prefare-bridge`
2. Install **Prefare Bridge**, enter your Prefare email and password in its Configuration tab, and start it.

See [prefare_bridge/DOCS.md](prefare_bridge/DOCS.md) for entities and options.

## Picker card

`card/prefare-picker-card.js` is a dashboard card for picking each week's meals. Put it in `/config/www/`, add `/local/prefare-picker-card.js?v=<version>` as a JavaScript module resource, then use `type: custom:prefare-picker-card` (options: `max_kits`, `max_per_item`, `confirm_over`, matching the app's settings).

`?week=YYYY-MM-DD` on the dashboard's URL opens that delivery week.

## House tabs

`card/house-tabs.js` adds `custom:hov-tab-bar` (floating tabs along the bottom of a dashboard), `custom:hov-food-card` (delivered meals to tick off, upcoming food deliveries, Prefare picks) and `custom:hov-house-card` (a cutaway drawing of the house whose rooms glow with their lights, plus doors, heat and switches). Options are at the top of the file.

## Roadmap

- [x] 0.1 — read menus and orders (read-only)
- [x] 0.2 — set meal quantities and save the order from Home Assistant
- [x] Picker dashboard card
- [x] Cutoff reminders (Home Assistant automations)
- [x] 0.3 — read Prefare's emails: track updated weeks, flag delays/problems

Not affiliated with Prefare.


## King Soopers Groceries (Home Assistant integration)

This repo also holds `custom_components/kingsoopers`, a Home Assistant integration that turns a shared shopping list (a to-do list) into a King Soopers delivery cart through Kroger's public API. Install it by adding this repo to the Marketplace as an **Integration** repository.

- Sign-in: Kroger developer app (Products, Cart, Locations, Identity; redirect `https://my.home-assistant.io/redirect/oauth`), entered under Application credentials.
- It remembers what each list phrase means ("good cheese" -> one product), guesses unknown items from past orders and King Soopers search, asks before substituting, never adds alcohol, and keeps a weekly spending limit.
- Kroger's API can add to the cart but can't check out, read the cart, or read order history. Checkout stays in the King Soopers app; the Prefare Bridge app reads order confirmation emails so HA knows an order went through.
- Services: `kingsoopers.build_draft`, `get_draft`, `choose`, `search`, `push_cart`, `record_order`, `import_history`, `forget`, `get_memory`. Review card: `custom:kingsoopers-review-card` (resource `/kingsoopers_static/kingsoopers-review-card.js`).
