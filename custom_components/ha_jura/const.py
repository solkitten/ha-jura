from datetime import timedelta

DOMAIN = "ha_jura"
CONF_PIN = "pin"
CONF_TOKEN = "pairing_token"
CONF_PROFILE = "profile_code"
CONF_MODEL = "model"
CONF_FIRMWARE = "firmware"
CONF_MODULE = "module_firmware"
STATUS_INTERVAL = timedelta(seconds=5)
STATS_INTERVAL = timedelta(minutes=10)
STATS_RETRY_INTERVAL = timedelta(seconds=15)
PLATFORMS = ["sensor", "binary_sensor", "event"]
