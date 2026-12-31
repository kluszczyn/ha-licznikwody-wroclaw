"""Stałe integracji MPWiK Wrocław."""

from datetime import timedelta

DOMAIN = "licznik_wody_wroclaw"

CONF_COOKIE = "cookie"
# Identyfikator webhooka, pod który rozszerzenie Chrome wysyła świeże ciasteczko.
CONF_WEBHOOK_ID = "webhook_id"
# Opcja: brakujące godziny uzupełniane ze stanu wodomierza.
CONF_FILL_GAPS = "fill_gaps"
DEFAULT_FILL_GAPS = True
# Opcja: godziny dopisane ze stanu wodomierza trafiają do osobnej statystyki.
CONF_SPLIT_ESTIMATE = "split_estimate"
DEFAULT_SPLIT_ESTIMATE = False
CONF_PODMIOT = "podmiot"
CONF_PUNKT = "punkt"
CONF_ADRES = "adres"
CONF_BACKFILL_DAYS = "backfill_days"
# Opcjonalna data początku historii (RRRR-MM-DD), zastępuje liczbę dni.
CONF_HISTORY_FROM = "history_from"

DEFAULT_BACKFILL_DAYS = 30
MAX_BACKFILL_DAYS = 365

# Częste zapytanie o /session/info podtrzymuje sesję eBOK przy życiu
# (sesja wygasa po ok. 45 min bez aktywności). Ustawiane w opcjach integracji.
CONF_KEEPALIVE_MINUTES = "keepalive_minutes"
DEFAULT_KEEPALIVE_MINUTES = 5
MIN_KEEPALIVE_MINUTES = 1
MAX_KEEPALIVE_MINUTES = 30
# Pełne pobranie danych (dobowe + import godzinowych do statystyk).
FETCH_INTERVAL = timedelta(hours=3)
# Losowe opóźnienie pobrania, żeby instalacje nie pytały eBOK w tym samym momencie.
FETCH_JITTER = timedelta(minutes=30)

TIMEZONE = "Europe/Warsaw"
