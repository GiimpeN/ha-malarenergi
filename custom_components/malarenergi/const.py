DOMAIN = "malarenergi"
CONF_TOKENS = "tokens"
CONF_FACILITY_KEY = "facility_key"
CONF_METERING_POINT_ID = "metering_point_id"
CONF_FACILITY_NAME = "facility_name"
CONF_CUSTOMER_ID = "customer_id"

SCAN_MINUTES = 30
DEFAULT_HISTORY_START = "2025-01-01"
DEFAULT_POLL_MINUTES = 240
DEFAULT_THRESHOLD = 17.0
DEFAULT_PRICE = 0.975
DEFAULT_NORMAL_DD = 4000.0
DEFAULT_FAST_DAYS = 30
DEFAULT_TAU = 12.0
DEFAULT_MIN_HOURS = 200
DEFAULT_MEASURE_DATES: tuple[str, ...] = ("2026-09-29",)
DEFAULT_INDOOR_SENSORS: tuple[str, ...] = (
    "sensor.sovrum_temp_temperature",
    "sensor.tvattstuga_temp_temperature",
)
DEFAULT_INDOOR_START = "2026-07-01"

AUTH_VALID = "Giltig"
AUTH_EXPIRED = "Utgången"
