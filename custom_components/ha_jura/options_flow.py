"""User-selected operation categories, notification destinations and edges."""
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant.config_entries import OptionsFlowWithReload
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig, SelectSelectorMode
from jura_connect import load_profile

from .const import CONF_PROFILE
from .operations import MAINTENANCE_OPERATIONS, NOTIFY_TARGET, NOTIFY_OPERATIONS, NOTIFY_START, NOTIFY_END, operation_label
from .notifications import available_targets


class JuraOptionsFlow(OptionsFlowWithReload):
    async def async_step_init(self, user_input=None):
        options = self.config_entry.options
        profile = await self.hass.async_add_executor_job(load_profile, self.config_entry.data[CONF_PROFILE])
        language = self.hass.config.language
        choices = [{"value": f"drink:{p.name}", "label": operation_label(p.name, language)}
                   for p in profile.product_by_code.values()]
        choices += [{"value": f"maintenance:{name}", "label": operation_label(name, language)}
                    for name in MAINTENANCE_OPERATIONS]
        targets = available_targets(self.hass)
        target_values = {item["value"] for item in targets}
        old_target = options.get(NOTIFY_TARGET, "disabled")
        if old_target not in target_values:
            targets.append({"value": old_target, "label": f"{old_target} (unavailable)"})
        errors = {}
        if user_input is not None:
            if user_input[NOTIFY_TARGET] not in target_values and user_input[NOTIFY_TARGET] != old_target:
                errors[NOTIFY_TARGET] = "invalid_target"
            else:
                return self.async_create_entry(title="", data=user_input)
        all_operations = [choice["value"] for choice in choices]
        selected = [k for k in options.get(NOTIFY_OPERATIONS, all_operations) if k in all_operations]
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema({
                vol.Required(NOTIFY_TARGET, default=old_target): SelectSelector(SelectSelectorConfig(options=targets, mode=SelectSelectorMode.DROPDOWN)),
                vol.Required(NOTIFY_OPERATIONS, default=selected): SelectSelector(SelectSelectorConfig(options=choices, multiple=True, mode=SelectSelectorMode.LIST)),
                vol.Required(NOTIFY_START, default=options.get(NOTIFY_START, True)): bool,
                vol.Required(NOTIFY_END, default=options.get(NOTIFY_END, True)): bool,
            }),
            errors=errors,
        )
