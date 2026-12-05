# Changelog

## 0.1.1

- Fix: install the Playwright Python package (the base image only had the browser), which stopped the app from starting.

## 0.1.0

- First version, read-only: signs in, finds the open delivery weeks, reads each week's menu and current order, and publishes them to Home Assistant over MQTT discovery.
- Status page with a Refresh button and debug page copies through ingress.
