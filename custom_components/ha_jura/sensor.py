"""Read-only numerical and text sensors."""
from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import callback

from .entity import JuraEntity, label
from .operations import operation_label

MAINT_LABELS = {
    "cleaning": "Cleaning", "descale": "Descaling", "filter_change": "Filter replacement",
    "cappu_rinse": "Milk system rinses", "coffee_rinse": "Coffee system rinses",
    "cappu_clean": "Milk system cleaning",
}


class StatusSensor(JuraEntity, SensorEntity):
    def __init__(self, coordinator, entry, key, name):
        super().__init__(coordinator, entry, key, name)
        self.key = key
        if key == "progress":
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_icon = "mdi:progress-clock"
        else:
            self._attr_icon = "mdi:coffee-maker"
    @property
    def available(self):
        return True

    @property
    def native_value(self):
        if not self.coordinator.last_update_success:
            if self.key == "state":
                return "off"
            if self.key == "subject":
                return "Выключена" if self.hass.config.language.startswith("ru") else "Off"
            return None
        status = self.coordinator.data
        if self.key == "subject" and status is not None:
            if status.state == "off":
                return "Выключена" if self.hass.config.language.startswith("ru") else "Off"
            if status.subject:
                return operation_label(status.subject, self.hass.config.language)
            if status.running:
                return label(status.state)
            return "Idle" if not self.hass.config.language.startswith("ru") else "Ожидание"
        return getattr(status, self.key, None)
    @property
    def extra_state_attributes(self):
        if self.key != "state":
            return None
        if not self.coordinator.last_update_success:
            return {"state_inferred": True, "connected": False,
                    "active_alerts": self.coordinator.last_alerts, "alerts_cached": True}
        value = self.coordinator.data
        if value is None:
            return None
        return {"state_inferred": False, "connected": True,
                "active_alerts": self.coordinator.last_alerts,
                "alerts_cached": self.coordinator.alerts_cached, "errors": value.errors,
                "maintenance_reminders": value.reminders, "article_number": value.article}


class StatisticSensor(JuraEntity, SensorEntity):
    def __init__(self, coordinator, entry, key, name):
        super().__init__(coordinator, entry, key, name)
        self.key = key
        if key.endswith("_percent"):
            self._attr_native_unit_of_measurement = PERCENTAGE
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_icon = "mdi:chart-donut"
        elif key.startswith("drink_") or key == "drinks_total" or key.startswith("special_"):
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_icon = "mdi:coffee"
        else:
            # Service counters' reset behavior is not established on every firmware.
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_icon = "mdi:counter"

    @property
    def available(self):
        return self.native_value is not None or (
            self.key.endswith("_percent") and self.coordinator.last_read is not None
        )

    @property
    def native_value(self):
        return (self.coordinator.data or {}).get(self.key)

    @property
    def extra_state_attributes(self):
        if self.key.endswith("_percent") and self.coordinator.last_read is not None:
            # The maintenance bank was received, but some slots are not applicable.
            return {"not_applicable": self.native_value is None}
        return None


class StatisticsTimestampSensor(JuraEntity, SensorEntity):
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "statistics_last_read", "Statistics last read")

    @property
    def available(self):
        return self.native_value is not None

    @property
    def native_value(self):
        return self.coordinator.last_read


async def async_setup_entry(hass, entry, async_add_entities):
    status = entry.runtime_data.status
    stats = entry.runtime_data.statistics
    profile = stats.profile
    async_add_entities([
        StatusSensor(status, entry, "state", "Machine status"),
        StatusSensor(status, entry, "subject", "Current operation"),
        StatusSensor(status, entry, "progress", "Current progress"),
        StatisticsTimestampSensor(stats, entry),
    ])
    labels = {"drinks_total": "Total drinks"}
    for kind in profile.maintenance_percent_fields:
        labels[f"maintenance_{kind}_percent"] = f"{MAINT_LABELS.get(kind, label(kind))} due"
    for kind in profile.maintenance_counter_fields:
        labels[f"maintenance_{kind}_cycles"] = f"{MAINT_LABELS.get(kind, label(kind))} cycles"
    for code, product in profile.product_by_code.items():
        labels[f"drink_{code:02X}"] = f"{label(product.name)} count"
    known = set()

    @callback
    def add_new_sensors():
        # Include every slot actually reported, even if the catalogue lacks a name.
        all_keys = labels.keys() | (stats.data or {}).keys()
        new = sorted(all_keys - known)
        if new:
            known.update(new)
            async_add_entities([StatisticSensor(stats, entry, key, labels.get(key, label(key.replace("special_named_", "special_")))) for key in new])

    add_new_sensors()
    entry.async_on_unload(stats.async_add_listener(add_new_sensors))
