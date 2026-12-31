"""Przyjmowanie świeżego ciasteczka eBOK z rozszerzenia Chrome.

Każdy wpis ma własny losowy identyfikator webhooka, dostępnego tylko z sieci lokalnej.
Ciasteczko jest zapisywane dopiero, gdy eBOK potwierdzi, że to zalogowana sesja z dostępem
do skonfigurowanego podmiotu.
"""

from __future__ import annotations

from functools import partial
import logging

from aiohttp import CookieJar, web

from homeassistant.components import webhook
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import MpwikAuthError, MpwikClient, MpwikError, parse_cookie
from .const import CONF_COOKIE, CONF_PODMIOT, CONF_WEBHOOK_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)


@callback
def async_register_webhook(hass: HomeAssistant, entry: ConfigEntry) -> None:
    if not (webhook_id := entry.data.get(CONF_WEBHOOK_ID)):
        webhook_id = webhook.async_generate_id()
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, CONF_WEBHOOK_ID: webhook_id}
        )
    # nie przez async_on_unload: po nieudanym starcie (wygasła sesja) webhook ma zostać
    webhook.async_unregister(hass, webhook_id)
    webhook.async_register(
        hass,
        DOMAIN,
        entry.title,
        webhook_id,
        partial(_obsluz, entry.entry_id),
        local_only=True,
        allowed_methods=["POST"],
    )


@callback
def async_unregister_webhook(hass: HomeAssistant, webhook_id: str) -> None:
    webhook.async_unregister(hass, webhook_id)


def _odpowiedz(wynik: str, status: int = 200) -> web.Response:
    return web.json_response({"wynik": wynik}, status=status)


async def _obsluz(
    entry_id: str, hass: HomeAssistant, webhook_id: str, request: web.Request
) -> web.Response:
    try:
        cookie = str((await request.json())["cookie"])
        nowe = parse_cookie(cookie)
    except (ValueError, KeyError, TypeError):
        return _odpowiedz("zle_dane", 400)
    if len(cookie) > 8000 or "JSESSIONID" not in nowe:
        return _odpowiedz("zle_dane", 400)

    entry = hass.config_entries.async_get_entry(entry_id)
    if entry is None or entry.disabled_by:
        return _odpowiedz("brak_wpisu")
    if entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
        return _odpowiedz("zajete")
    stare = parse_cookie(entry.data[CONF_COOKIE])
    if entry.state is ConfigEntryState.LOADED and all(
        nowe.get(k) == stare.get(k) for k in ("JSESSIONID", "SERVERG1")
    ):
        return _odpowiedz("bez_zmian")

    client = MpwikClient(async_create_clientsession(hass, cookie_jar=CookieJar()), cookie)
    try:
        await client.session_info()
        if not await client.punkty_sieci(entry.data[CONF_PODMIOT]):
            return _odpowiedz("inne_konto")
    except MpwikAuthError:
        return _odpowiedz("niezalogowany")
    except MpwikError as err:
        _LOGGER.warning("Nie udało się sprawdzić ciasteczka: %s", err)
        return _odpowiedz("blad_ebok")

    hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_COOKIE: cookie})
    for flow in hass.config_entries.flow.async_progress_by_handler(DOMAIN):
        context = flow["context"]
        if context.get("source") == SOURCE_REAUTH and context.get("entry_id") == entry_id:
            hass.config_entries.flow.async_abort(flow["flow_id"])
    hass.config_entries.async_schedule_reload(entry_id)
    return _odpowiedz("zapisane")
