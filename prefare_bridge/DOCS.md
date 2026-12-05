# Prefare Bridge

Brings your [Prefare](https://prefaremeals.com) delivery weeks into Home Assistant: each open week's delivery date, edit cutoff, current order, total and full menu.

**Version 0.1 is read-only.** It never adds, removes, saves or skips anything on your Prefare account.

## Setup

1. Make sure the **Mosquitto broker** app and the MQTT integration are set up (the bridge finds the broker automatically).
2. In this app's **Configuration** tab, enter your Prefare email and password, then start the app.
3. A **Prefare** device appears under Settings → Devices & services → MQTT.

Your login is stored only in this app's settings on your Home Assistant machine. The app keeps a signed-in browser session in its private `/data` folder so it doesn't sign in on every check.

## Options

| Option | Default | What it does |
| --- | --- | --- |
| `email` / `password` | — | Your Prefare sign-in. |
| `poll_minutes` | 180 | How often to check Prefare (30–1440). |
| `debug_dumps` | true | Saves a copy of each page the bridge reads (in `/data/debug`, private to the app) to help fix the page reader if Prefare changes its site. |

## Entities

| Entity | State | Attributes |
| --- | --- | --- |
| `sensor.prefare_week_1` … `_4` | Delivery date, soonest first | `menu_id`, `url`, `cutoff`, `open`, `status`, `order` (name, qty, servings, price), `meal_count`, `kit_count`, `subtotal`, `delivery_fee`, `total`, `menu` (name, section, price, tags, in_order, qty, favorite, image) |
| `sensor.prefare_next_cutoff` | Next edit deadline still ahead | `menu_id`, `delivery_date`, `meal_count`, `url` |
| `sensor.prefare_status` | `ok`, `ok_with_warnings`, `refreshing`, `login_failed`, `error` | `last_success`, `last_error` |
| `sensor.prefare_last_update` | Time of the last good read | — |

## Web page

**Open Web UI** shows a status page with a **Refresh now** button. The same server answers `api/state` (JSON) and `debug/` (saved page copies).

## How it works

Prefare has no public API, so the bridge runs a headless Chromium browser (Playwright), signs in and reads each week's page like a person would. Expect about 500 MB of memory while a check runs, and nothing in between.
