"""Constants for the 352 Water Purifier integration."""

from __future__ import annotations

DOMAIN = "water_352"
NAME = "352 Water Purifier"
MANUFACTURER = "352"

# Configuration keys
CONF_ACCOUNT = "account"
CONF_PASSWORD = "password"
CONF_DEVICES = "devices"
CONF_SCAN_INTERVAL = "scan_interval"
CONF_INCLUDE_UNKNOWN = "include_unknown"

# Polling
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 30
MAX_SCAN_INTERVAL = 900
DEFAULT_DEVICE_REFRESH_INTERVAL = 1800

# 352 cloud endpoints (unofficial, reverse engineered from the 352Life app)
API_BASE_URL = "https://app.352air.com"
APP_ID_352 = "8d5018f2bc0f11ea8e6388e9fe5ac5b6"

# Aliyun IoT / OpenAccount credentials shipped inside the official Android app.
ALI_APP_KEY = "27554844"
ALI_APP_SECRET = "b66d2c9767cd15a7c5a088341055d134"
IOT_GATEWAY_HOST = "api.link.aliyun.com"
OA_HOST = "sdk.openaccount.aliyun.com"
OA_LEGACY_HOST = "living-account.cn-shanghai.aliyuncs.com"

USER_AGENT_352 = "352Life/1.8.0"
USER_AGENT_GATEWAY = "ALIYUN-ANDROID-DEMO"

OA_LOGIN_PATH = "/api/prd/loginbyoauth.json"
IOT_PROPERTIES_GET = "/thing/properties/get"
IOT_PROPERTIES_SET = "/thing/properties/set"
IOT_THING_INFO = "/thing/info/get"
IOT_DEVICE_LIST = "/uc/listBindingByAccount"
IOT_CREATE_SESSION = "/account/createSessionByAuthCode"

PLATFORMS: tuple[str, ...] = ("sensor", "binary_sensor", "switch", "number", "select", "button")

SERVICE_REFRESH = "refresh"
SERVICE_SET_PROPERTY = "set_property"
ATTR_DEVICE_ID = "device_id"
ATTR_PROPERTY = "property"
ATTR_VALUE = "value"
