# Changelog

## 0.1.2

- Find every open week (the week tabs load a moment after the page).
- Order items were counted twice (Prefare renders a hidden copy of the cart); hidden rows are now skipped.
- Read the per-serving price; trim stray spaces from meal names.

## 0.1.1

- Fix: install the Playwright Python package (the base image only had the browser), which stopped the app from starting.

## 0.1.0

- First version, read-only: signs in, finds the open delivery weeks, reads each week's menu and current order, and publishes them to Home Assistant over MQTT discovery.
- Status page with a Refresh button and debug page copies through ingress.
