"""Jura Monitor."""
from homeassistant.core import callback
from homeassistant.helpers.storage import Store

from .const import PLATFORMS
from .coordinator import make_runtime, statistics_storage_key, alerts_storage_key
from .notifications import attach_operation_monitor


async def async_setup_entry(hass, entry):
    runtime = await make_runtime(hass, entry)
    entry.runtime_data = runtime
    # A powered-off machine is normal; load cached entities without waiting
    # for the appliance to become reachable.
    await runtime.status.async_refresh()
    # Status remains useful even if the single-session TCP channel is busy.
    await runtime.statistics.async_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    attach_operation_monitor(hass, entry, runtime.status)
    was_powered = runtime.status.last_update_success and runtime.status.data.state != "off"

    @callback
    def refresh_after_reconnect():
        nonlocal was_powered
        powered = runtime.status.last_update_success and runtime.status.data.state != "off"
        if powered and not was_powered:
            hass.async_create_task(runtime.statistics.async_request_refresh())
        was_powered = powered

    entry.async_on_unload(runtime.status.async_add_listener(refresh_after_reconnect))
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass, entry):
    await Store(hass, 1, statistics_storage_key(entry)).async_remove()
    await Store(hass, 1, alerts_storage_key(entry)).async_remove()
