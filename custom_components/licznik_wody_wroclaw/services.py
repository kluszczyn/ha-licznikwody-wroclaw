"""Akcje integracji: ponowne pobranie historii od wybranej daty."""

from __future__ import annotations

from datetime import timedelta

import voluptuous as vol

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.util import dt as dt_util

from .const import DOMAIN

SERVICE_IMPORT_HISTORY = "import_history"
ATTR_FROM_DATE = "from_date"


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    async def import_history(call: ServiceCall) -> None:
        od = call.data[ATTR_FROM_DATE]
        dzis = dt_util.now().date()
        if not dzis - timedelta(days=3660) <= od <= dzis:
            raise ServiceValidationError("Data musi być z ostatnich 10 lat i nie z przyszłości")
        wpisy = [
            e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED
        ]
        if not wpisy:
            raise ServiceValidationError("Integracja nie jest załadowana (zaloguj się ponownie?)")
        if any(e.runtime_data.import_w_toku for e in wpisy):
            raise ServiceValidationError("Poprzedni import historii jeszcze trwa")
        for wpis in wpisy:
            # w tle, bo kilka lat historii to kilkanaście minut
            wpis.runtime_data.import_w_toku = True
            wpis.async_create_background_task(
                hass, wpis.runtime_data.async_import_history(od), "mpwik_import_history"
            )

    hass.services.async_register(
        DOMAIN,
        SERVICE_IMPORT_HISTORY,
        import_history,
        schema=vol.Schema({vol.Required(ATTR_FROM_DATE): cv.date}),
    )
