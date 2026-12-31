"""Integracja MPWiK Wrocław (eBOK) - godzinowe zużycie wody."""

from __future__ import annotations

from aiohttp import CookieJar

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import MpwikClient
from .const import CONF_COOKIE, CONF_WEBHOOK_ID, DOMAIN
from .cookie_webhook import async_register_webhook, async_unregister_webhook
from .coordinator import MpwikCoordinator
from .services import async_setup_services

PLATFORMS = [Platform.SENSOR, Platform.CALENDAR, Platform.EVENT]

type MpwikConfigEntry = ConfigEntry[MpwikCoordinator]


def create_client(hass: HomeAssistant, cookie: str) -> MpwikClient:
    """Klient z własnym słoikiem ciasteczek (sesja eBOK nie może być współdzielona)."""
    session = async_create_clientsession(hass, cookie_jar=CookieJar())
    return MpwikClient(session, cookie)


CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    async_setup_services(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MpwikConfigEntry) -> bool:
    # przed pierwszym pobraniem: webhook ma działać także wtedy, gdy sesja już wygasła
    async_register_webhook(hass, entry)
    client = create_client(hass, entry.data[CONF_COOKIE])
    coordinator = MpwikCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: MpwikConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def async_remove_entry(hass: HomeAssistant, entry: MpwikConfigEntry) -> None:
    if webhook_id := entry.data.get(CONF_WEBHOOK_ID):
        async_unregister_webhook(hass, webhook_id)
