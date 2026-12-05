# Prefare Bridge for Home Assistant

A Home Assistant app that brings [Prefare](https://prefaremeals.com) meal-kit menus and orders into Home Assistant, so the weekly pick can happen from a dashboard and never gets missed.

## Install

1. Settings → Apps → App store → ⋮ → **Repositories** → add `https://github.com/skylescraper/ha-prefare-bridge`
2. Install **Prefare Bridge**, enter your Prefare email and password in its Configuration tab, and start it.

See [prefare_bridge/DOCS.md](prefare_bridge/DOCS.md) for entities and options.

## Picker card

`card/prefare-picker-card.js` is a dashboard card for picking each week's meals. Put it in `/config/www/`, add `/local/prefare-picker-card.js?v=<version>` as a JavaScript module resource, then use `type: custom:prefare-picker-card` (options: `max_kits`, `max_per_item`, `confirm_over`, matching the app's settings).

## Roadmap

- [x] 0.1 — read menus and orders (read-only)
- [x] 0.2 — set meal quantities and save the order from Home Assistant
- [x] Picker dashboard card
- [x] Cutoff reminders (Home Assistant automations)
- [x] 0.3 — read Prefare's emails: track updated weeks, flag delays/problems

Not affiliated with Prefare.
