"""Jura Monitor."""
from .const import PLATFORMS
from .coordinator import make_runtime


async def async_setup_entry(hass, entry):
    runtime = await make_runtime(hass, entry)
    entry.runtime_data = runtime
    await runtime.status.async_config_entry_first_refresh()
    # Status remains useful even if the single-session TCP channel is busy.
    await runtime.statistics.async_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
