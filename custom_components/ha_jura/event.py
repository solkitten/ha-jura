"""Native HA event entity for operation edges."""
from homeassistant.components.event import EventEntity
from homeassistant.core import callback
from .entity import JuraEntity
from .notifications import EVENT_TYPE


class JuraOperationEvent(JuraEntity, EventEntity):
    _attr_event_types = ["operation_started", "operation_finished", "operation_ended"]
    _attr_icon = "mdi:coffee-maker"

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "operation_event", "Operation events")
        self.entry_id = entry.entry_id

    @property
    def available(self):
        # The event receiver remains available while the appliance is off.
        return True

    async def async_added_to_hass(self):
        await super().async_added_to_hass()

        @callback
        def listen(event):
            data = event.data
            if data["entry_id"] == self.entry_id:
                self._trigger_event(data["event_type"], {
                    "operation": data["operation"], "operation_kind": data["operation_kind"],
                    "operation_label": data["operation_label"],
                })
                self.async_write_ha_state()

        self.async_on_remove(self.hass.bus.async_listen(EVENT_TYPE, listen))


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([JuraOperationEvent(entry.runtime_data.status, entry)])
