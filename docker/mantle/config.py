"""Production settings, mounted read-only into the container."""

GEONET_STATIONS_PATH = "/stations/geonet.ll"
SESSION_COOKIE_NAME = "nzgd_session"
SESSION_COOKIE_PATH = "/nzgd"
SESSION_COOKIE_SECURE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
