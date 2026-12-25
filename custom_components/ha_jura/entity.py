from homeassistant.const import CONF_HOST
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN, CONF_MODEL, CONF_FIRMWARE, CONF_MODULE


class JuraEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, entry, key, name):
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)}, name=entry.data[CONF_MODEL],
            manufacturer="JURA", model=entry.data[CONF_MODEL],
            sw_version=entry.data[CONF_FIRMWARE], hw_version=entry.data[CONF_MODULE],
        )


def label(value):
    return value.replace("_", " ").capitalize()
