"""Opt-in local Home Assistant notification delivery."""
import logging
from homeassistant.core import callback

from .operations import OperationTracker, notification_selected, operation_label, NOTIFY_TARGET

EVENT_TYPE = "ha_jura_operation"
_LOGGER = logging.getLogger(__name__)


def available_targets(hass):
    """Explicit targets only; never choose the first generic notifier."""
    options = [{"value": "disabled", "label": "Disabled"},
               {"value": "persistent", "label": "Home Assistant notifications"}]
    for state in sorted(hass.states.async_all("notify"), key=lambda s: s.name):
        options.append({"value": f"entity:{state.entity_id}", "label": state.name})
    for service in sorted(hass.services.async_services().get("notify", {})):
        if service.startswith("mobile_app_"):
            options.append({"value": f"service:{service}", "label": service.replace("mobile_app_", "").replace("_", " ") + " (mobile app)"})
    return options


async def deliver(hass, target, event):
    language = hass.config.language
    name = operation_label(event.operation, language)
    if language.startswith("ru"):
        verb = {"operation_started": "Начало", "operation_finished": "Завершено", "operation_ended": "Операция закончилась"}[event.event_type]
    else:
        verb = {"operation_started": "Started", "operation_finished": "Finished", "operation_ended": "Operation ended"}[event.event_type]
    data = {"title": "JURA", "message": f"{verb}: {name}"}
    try:
        if target == "persistent":
            await hass.services.async_call("persistent_notification", "create", data, blocking=True)
        elif target.startswith("entity:notify."):
            await hass.services.async_call("notify", "send_message", data, target={"entity_id": target.removeprefix("entity:")}, blocking=True)
        elif target.startswith("service:mobile_app_"):
            await hass.services.async_call("notify", target.removeprefix("service:"), data, blocking=True)
    except Exception:  # A failed notifier must not interrupt appliance polling.
        _LOGGER.warning("Jura operation notification could not be delivered")


@callback
def attach_operation_monitor(hass, entry, coordinator):
    tracker = OperationTracker()
    tracker.update(coordinator.data if coordinator.last_update_success else None)

    @callback
    def handle():
        status = coordinator.data if coordinator.last_update_success else None
        for event in tracker.update(status):
            hass.bus.async_fire(EVENT_TYPE, {
                "entry_id": entry.entry_id,
                "event_type": event.event_type,
                "operation": event.operation,
                "operation_kind": event.kind,
                "operation_label": operation_label(event.operation, hass.config.language),
            })
            if notification_selected(event, entry.options):
                hass.async_create_task(deliver(hass, entry.options[NOTIFY_TARGET], event))

    entry.async_on_unload(coordinator.async_add_listener(handle))
