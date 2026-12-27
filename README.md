# Jura Monitor — Home Assistant
A small local, **read-only** custom integration for the JURA Wi-Fi Connect V2 protocol, designed for E8 (ED), model EF1120, module TT237W V08.27. No firmware changes, cloud, brew buttons, services, configuration writes or maintenance resets. The repository does not include credentials.

## Installation
1. Copy the directory `custom_components/ha_jura` into the Home Assistant configuration directory's `custom_components` folder. Home Assistant installs the pinned Python dependency `jura-connect==0.16.1` from PyPI. Alternatively add this repository to HACS after publishing it to your own GitHub.
2. Restart HA. Go to **Settings → Devices & services → Add integration → Jura Monitor**.
3. Enter the reserved IPv4 address and the existing J.O.E. setup PIN. Switch the Jura on, close J.O.E., and confirm the pairing prompt on the coffee machine within 90 seconds. PIN and pairing token are stored by HA in its normal config entry; protect HA backups.
4. Open the created device, select the available sensors and add gauge/history/statistic cards. A maintenance value of 100% indicates service due, 0% just serviced; after a successful maintenance read, unreported percentages are unknown with `not_applicable: true` (not a fabricated zero). Before the first read, those percentages are unavailable.

Local firewall: allow HA → Jura TCP/UDP 51515 and associated return traffic only. No port forwarding. Live UDP refresh 5s; maintenance/product statistics 10 minutes, skipping TCP reads while the machine is preparing a product or finishing Wi-Fi configuration. If the machine is busy, statistics retry after 15 seconds and resume the normal interval after a successful read. While a product runs the device reports progress instead of idle alert flags; the last reported alert bank remains visible and is marked cached. During the switch-off delay the E8 still answers UDP: Machine status is off and Connected remains on until the module stops responding. When UDP is unreachable, Machine status and Current operation show Off (inferred, not proof of power loss), Connected is off, and live preparation is false. A network fault can also make UDP unreachable. Counters, maintenance percentages and the last reported UDP alert bank are stored durably and restored after a Home Assistant restart. Alert attributes cached and last_saved distinguish historical readings from a fresh report; no prior sample means unknown/unavailable, never a fabricated value. Statistics last read records when the statistics were received. Statistics refresh promptly when the machine powers on or reconnects; no TCP reads during switch-off.

## Entities
- Machine status, connectivity, current operation, progress (%), running and coffee preparing.
- Statistics last read (timestamp of the last successful statistics read).
- Native Operation events entity: operation_started, operation_finished (explicit successful completion), operation_ended (returned to idle without a confirmed completion). The event provides the operation name and drink/maintenance category. It stays available when the coffee machine is off; its state is the time of the last real event, or unknown before the first event.
- All profile-defined alert flags (water, beans, tray, grounds, filter, maintenance, etc.).
- Maintenance due percentages and cycle counts.
- Total drinks, per-product numeric counters and additional special counter slots that the machine actually reports.
- Native HA numeric state classes allow gauges, history, and long-term statistics where the recorder supports them.

## Notification setup (no YAML)
Open **Settings → Devices & services → Jura Monitor → Configure**. Select a notification destination (Home Assistant persistent notification, a notify entity, or a registered mobile app), choose the drinks and maintenance procedures, and independently select start/end notifications. The default destination is disabled. Returning to idle without an explicit completion reports that the operation ended, not that it succeeded. Repeated completion frames do not send duplicates; losing the network connection does not generate an end notification.

## Optional automation example
Use the actual entity ID (look up **Coffee preparing** on the device). Create a Home Assistant automation for an off → on transition. Replace the notification action with your actual phone's notify service:
```yaml
alias: Jura coffee preparation started
triggers:
  - trigger: state
    entity_id: binary_sensor.e8_ed_coffee_preparing
    from: "off"
    to: "on"
actions:
  - action: notify.mobile_app_your_phone
    data:
      message: Coffee is being prepared.
mode: single
```
For advanced automations use the Operation events entity, or the `ha_jura_operation` event and filter its `operation` and `event_type` attributes. Direct notifications remain opt-in in the integration options; no automation is created automatically.

## Development
Protocol tests: `python -m pip install jura-connect==0.16.1`, then `python -m unittest discover -s tests -v`. The tests use a local simulator and never command a real appliance. The separate Linux smoke test (`python -B tests/ha_smoke.py`, with Home Assistant 2026.12.3 and jura-connect installed) verifies the real HA flow, registered sensors, state changes during simulated operations, selected notifications to a fake local target, automatic statistics retry, no TCP requests during brewing or power-off, and retention of counters and alert flags through an offline reload, a fresh HA process, and reconnection.
Sources: [Juras V2 protocol](https://github.com/kykc/juras/blob/master/PROTOCOL.md), [jura-connect](https://github.com/makefu/jura-connect), [Home Assistant config flows](https://developers.home-assistant.io/docs/config_entries_config_flow_handler/). Actual V2 UDP identity and status were validated on EF1120M V01.06; authenticated real-device reads require the owner's PIN and physical pairing confirmation. No data/control writes are implemented.
