"""Manual IPv4 and PIN, followed by physical pairing confirmation."""
from __future__ import annotations

from ipaddress import IPv4Address
import asyncio
try:
    import probatio as vol
except ImportError:
    import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .const import DOMAIN, CONF_PIN, CONF_TOKEN, CONF_PROFILE, CONF_MODEL, CONF_FIRMWARE, CONF_MODULE
from .protocol import AuthError, InvalidPacket, PairingTimeout, pair, poll_status
from .options_flow import JuraOptionsFlow


class JuraConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return JuraOptionsFlow()

    def __init__(self):
        self._data = {}
        self._errors = {}
        self._pair_task: asyncio.Task | None = None

    async def async_step_user(self, user_input=None):
        if user_input is not None:
            self._errors = {}
            try:
                ip = IPv4Address(user_input[CONF_HOST].strip())
                if ip.is_multicast or ip.is_unspecified or int(ip) == 0xFFFFFFFF:
                    raise ValueError
            except ValueError:
                self._errors[CONF_HOST] = "invalid_ip"
            pin = user_input[CONF_PIN].strip()
            if not pin.isascii() or not pin.isdecimal() or len(pin) > 16:
                self._errors[CONF_PIN] = "invalid_pin"
            if not self._errors:
                host = str(ip)
                await self.async_set_unique_id(host)
                self._abort_if_unique_id_configured()
                try:
                    status = await self.hass.async_add_executor_job(poll_status, host)
                except InvalidPacket:
                    self._errors["base"] = "unsupported"
                except (OSError, ValueError):
                    self._errors["base"] = "cannot_connect"
                else:
                    if status.running:
                        self._errors["base"] = "machine_busy"
                    else:
                        self._data = {
                            CONF_HOST: host, CONF_PIN: pin,
                            CONF_PROFILE: status.profile_code, CONF_MODEL: status.model,
                            CONF_FIRMWARE: status.machine_firmware, CONF_MODULE: status.module_firmware,
                        }
                        return await self.async_step_pair()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PIN): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
            }),
            errors=self._errors,
        )

    async def _async_pair(self):
        return await self.hass.async_add_executor_job(pair, self._data[CONF_HOST], self._data[CONF_PIN])

    async def async_step_pair(self, user_input=None):
        if self._pair_task is not None and self._pair_task.done():
            self._errors = {}
            try:
                self._data[CONF_TOKEN] = self._pair_task.result()
            except AuthError:
                self._errors["base"] = "invalid_auth"
            except PairingTimeout:
                self._errors["base"] = "pairing_timeout"
            except (OSError, RuntimeError, ValueError):
                self._errors["base"] = "cannot_connect"
            finally:
                self._pair_task = None
            return self.async_show_progress_done(next_step_id="user" if self._errors else "finish")
        if self._pair_task is None:
            self._pair_task = self.hass.async_create_task(self._async_pair())
        return self.async_show_progress(step_id="pair", progress_action="confirm_on_machine",
                                        progress_task=self._pair_task)

    async def async_step_finish(self, user_input=None):
        return self.async_create_entry(title=self._data[CONF_MODEL], data=self._data)
