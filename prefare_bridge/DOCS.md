# Prefare Bridge

Brings your [Prefare](https://prefaremeals.com) delivery weeks into Home Assistant: each open week's delivery date, edit cutoff, current order, total and full menu.

From version 0.2 it can also change a week's order when asked (see **Changing an order**). It never skips a delivery and never changes anything on its own.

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
| `max_kits` | 10 | Safety limit: refuses any order with more kits than this in a week (1–60). |
| `max_per_item` | 4 | Refuses any order with more kits than this of one meal (0 = no limit). |
| `confirm_over` | 300 | Orders with a total above this many dollars need a second, confirming request (0 = off). |
| `gmail_user` / `gmail_app_password` | — | Optional. A Gmail inbox that receives (forwarded) Prefare emails, and a Google app password for it. |
| `mail_poll_minutes` | 5 | How often to check that inbox (1–120). |
| `debug_dumps` | true | Saves a copy of each page the bridge reads (in `/data/debug`, private to the app) to help fix the page reader if Prefare changes its site. |

## Entities

| Entity | State | Attributes |
| --- | --- | --- |
| `sensor.prefare_week_1` … `_4` | Delivery date, soonest first | `menu_id`, `url`, `cutoff`, `open`, `status`, `order` (name, qty, servings, price), `meal_count`, `kit_count`, `subtotal`, `delivery_fee`, `total`, `menu` (name, section, price, tags, in_order, qty, favorite, image) |
| `sensor.prefare_next_delivery` | Soonest delivery still to come — unlike the week sensors, it keeps a week after its menu closes (Friday) until delivery day (Sunday) has passed | Same as the week sensors (no `menu`), plus `listed` (still on Prefare's menu pages) |
| `sensor.prefare_next_cutoff` | Next edit deadline still ahead | `menu_id`, `delivery_date`, `meal_count`, `url` |
| `sensor.prefare_status` | `ok`, `ok_with_warnings`, `refreshing`, `login_failed`, `error` | `last_success`, `last_error` |
| `sensor.prefare_last_update` | Time of the last good read | — |

## Changing an order

Publish JSON to MQTT topic `prefare/command` (for example with the `mqtt.publish` action):

```json
{"action": "set_order", "week": 1, "items": {"Birria Ramen": 2, "Beef Burrito Bowl with Guacamole": 2}}
```

| Field | Meaning |
| --- | --- |
| `week` or `menu_id` | Which delivery: `week` 1–4 matches `sensor.prefare_week_N`; `menu_id` is Prefare's own number. |
| `items` | Meal name (as in the week sensor's `menu` attribute, any capitalization) → number of kits. 0 removes it. |
| `replace` | Default `true`: meals you don't list are removed. `false`: only the listed meals change. |
| `dry_run` | `true` returns the planned changes without touching the order. |
| `id` | Optional; copied into the result so an automation can match it. |
| `confirm_token` | Only for orders over `confirm_over`: the token from the first answer, to confirm. |

The bridge refuses closed weeks, names that aren't on that week's menu, more than `max_per_item` kits of one meal, and orders over `max_kits`. If the total would be over `confirm_over`, nothing is saved: the result has `needs_confirmation: true`, the total and a `confirm_token`; send the same request again with that `confirm_token` to save. It checks the cart before pressing **Save order**, discards the changes if anything doesn't match, and reads the page again afterwards to confirm. The outcome is published to `prefare/command/result` and kept in `sensor.prefare_status` → `last_command`. `{"action": "refresh"}` re-reads Prefare right away.

## Prefare emails

With Gmail set up, the bridge reads messages from `prefaremeals.com` (read-only; they stay unread).

- **"Order updated" emails** mark that delivery week as updated. So do saves from Home Assistant and the `mark_updated` command: `{"action": "mark_updated", "week": 1, "updated": true, "by": "keep"}` (`updated: false` clears it). Week sensors show `updated`, `updated_at`, `updated_by`.
- **Delay or problem emails** (words like delayed, late, cancelled, out of stock, substitution, refund, sorry; Prefare's standard footer is ignored) are published once to MQTT `prefare/email/problem` with `subject`, `received`, `excerpt`.
- `sensor.prefare_last_email` shows the newest Prefare email's subject, with `kind`, `received` and a short `excerpt` (taken from above the footer, so no address).

## Web page

**Open Web UI** shows a status page with a **Refresh now** button. The same server answers `api/state` (JSON), `api/order` (POST, same JSON as the MQTT command) and `debug/` (saved page copies).

## How it works

Prefare has no public API, so the bridge runs a headless Chromium browser (Playwright), signs in and reads each week's page like a person would. Expect about 500 MB of memory while a check runs, and nothing in between.

## NurtureLife emails

With Gmail set up, the bridge also reads NurtureLife emails in the same inbox (from `nurturelife.com`, or forwards that mention it). `sensor.nurturelife_next_delivery` shows the delivery date from the newest one that names a date ("...for delivery on Wednesday, December 16"), with `edit_by` (the "make any changes by" deadline, when given), `subject` and `received`. Nothing else from those emails is published.
