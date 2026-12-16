# Changelog

## 0.7.0

- `sensor.prefare_next_delivery`: each meal in `order` now carries its photo (`image`), so a dashboard can show the delivered meals after Prefare has taken the menu down.

## 0.6.1

- **Delivery day fixed.** Prefare delivers on Mondays, but its pages sometimes show the date a day early, so a week could be saved under both Sunday and Monday and `sensor.prefare_next_delivery` showed the Sunday. A Sunday is now read as the Monday after it, in dates and labels. Records already saved under a Sunday are moved on start.
- Each menu keeps one delivery record: if Prefare moves a week to another day, the old day is dropped.

## 0.6.0

- **Reads King Soopers order confirmations** from the same Gmail inbox ("Order Confirmed, ..."; sent by King Soopers, auto-forwarded, or forwarded by hand). Each one is published once to MQTT `kingsoopers/order` (retained): `order_number`, `delivery_start`, `delivery_end` (Denver time), `item_count`, `total`, `received`. The King Soopers Groceries integration records it. The email's address and phone are never read out or kept.

## 0.5.1

- On start, weeks that closed before 0.5.0 are recovered from the saved page copies (`/data/debug/menu_*.json`), so their order and meal count show in `sensor.prefare_next_delivery`.

## 0.5.0

- **New `sensor.prefare_next_delivery`**: the soonest delivery still to come, including a week whose menu has already closed. Prefare stops listing a week at its Friday cutoff, days before the Sunday delivery, so the week sensors skip ahead; this one doesn't. It keeps the last read of each week (order, meal/kit count, total, `updated`) in `/data/deliveries.json` until the delivery day has passed, then moves on just after midnight. Attributes match the week sensors (no menu), plus `listed` (still on Prefare's menu pages) and `open`.

## 0.4.0

- **Reads NurtureLife emails** from the same Gmail inbox (sent by NurtureLife, auto-forwarded, or forwarded by hand). New `sensor.nurturelife_next_delivery` (device "NurtureLife"): state = delivery date from the newest NurtureLife email that names one, e.g. "Please Review Your Upcoming Order" ("...for delivery on Wednesday, December 16"). Attributes: `edit_by` (order-change deadline when the email gives one), `subject`, `received`. Only dates are kept; nothing else from those emails is published.

## 0.3.0

- **Reads Prefare's emails** from a Gmail inbox they're forwarded to (options `gmail_user`, `gmail_app_password`; checked every `mail_poll_minutes`). Read-only: messages stay unread and are never moved or deleted.
- Each week now carries `updated` / `updated_at` / `updated_by`: set by a Prefare "order updated" email (so edits on Prefare's website count too), by a save from Home Assistant, or by the new `mark_updated` command.
- Emails that mention a delay or problem are published to MQTT `prefare/email/problem`. New `sensor.prefare_last_email`.

## 0.2.2

- New `max_per_item` (default 4): no meal can have more kits than this (0 = no limit).
- `max_kits` default is now 10 per week.

## 0.2.1

- Kit limit now defaults to 6.
- New `confirm_over` (default $300): an order whose total would be above it isn't saved. The bridge answers with `needs_confirmation` and a `confirm_token`; sending the same order again with that token saves it. The token only matches that exact order, on that day. The page's own total is checked again just before Save. 0 turns this off.

## 0.2.0

- **Change orders from Home Assistant.** Send a `set_order` command (MQTT topic `prefare/command`, or `POST api/order`) with a week and meal quantities; the bridge clicks the meals to match and presses Save.
- Safety: refuses closed weeks, unknown meal names and orders over `max_kits` (default 20); checks the cart matches before saving and discards everything if it doesn't; re-reads the page afterwards to confirm Prefare kept the change; `dry_run` shows the plan without clicking.
- Results go to MQTT topic `prefare/command/result` and the status sensor's `last_command` attribute.

## 0.1.2

- Find every open week (the week tabs load a moment after the page).
- Order items were counted twice (Prefare renders a hidden copy of the cart); hidden rows are now skipped.
- Read the per-serving price; trim stray spaces from meal names.

## 0.1.1

- Fix: install the Playwright Python package (the base image only had the browser), which stopped the app from starting.

## 0.1.0

- First version, read-only: signs in, finds the open delivery weeks, reads each week's menu and current order, and publishes them to Home Assistant over MQTT discovery.
- Status page with a Refresh button and debug page copies through ingress.
