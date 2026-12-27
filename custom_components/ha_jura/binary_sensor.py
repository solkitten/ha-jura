"""Live activity and per-machine alerts; no control entities."""
from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from .entity import JuraEntity, label


class ConnectivitySensor(JuraEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_available = True

    def __init__(self, coordinator, entry):
        super().__init__(coordinator, entry, "connected", "Connected")

    @property
    def available(self):
        return True

    @property
    def is_on(self):
        return self.coordinator.last_update_success


class ActivitySensor(JuraEntity, BinarySensorEntity):
    def __init__(self, coordinator, entry, key, name):
        super().__init__(coordinator, entry, key, name)
        self.key = key
    @property
    def available(self):
        return True
    @property
    def is_on(self):
        if not self.coordinator.last_update_success or self.coordinator.data.state == "off":
            return False
        return getattr(self.coordinator.data, self.key, None)


class AlertSensor(JuraEntity, BinarySensorEntity):
    def __init__(self, coordinator, entry, name, severity):
        super().__init__(coordinator, entry, f"alert_{name}", label(name))
        self.alert_name = name
        if severity in ("error", "process") and name != "switch_off_delay_active":
            self._attr_device_class = BinarySensorDeviceClass.PROBLEM
    @property
    def available(self):
        return self.coordinator.last_alerts is not None
    @property
    def is_on(self):
        alerts = self.coordinator.last_alerts
        return None if alerts is None else self.alert_name in alerts
    @property
    def extra_state_attributes(self):
        return {"cached": self.coordinator.alerts_cached,
                "last_saved": self.coordinator.last_alerts_saved_at}


async def async_setup_entry(hass, entry, async_add_entities):
    status = entry.runtime_data.status
    async_add_entities([
        ConnectivitySensor(status, entry),
        ActivitySensor(status, entry, "running", "Machine running"),
        ActivitySensor(status, entry, "coffee_preparing", "Coffee preparing"),
        *[AlertSensor(status, entry, alert.name, alert.severity)
          for alert in status.profile.alert_by_bit.values()],
    ])
