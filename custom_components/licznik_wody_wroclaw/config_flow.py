"""Konfiguracja integracji MPWiK Wrocław przez interfejs."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.core import callback
from homeassistant.util import dt as dt_util
from homeassistant.helpers.selector import (
    DateSelector,
    BooleanSelector,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
)
from homeassistant.helpers.network import NoURLAvailableError

from . import create_client
from .api import MpwikAuthError, MpwikError
from .const import (
    CONF_ADRES,
    CONF_BACKFILL_DAYS,
    CONF_COOKIE,
    CONF_HISTORY_FROM,
    CONF_FILL_GAPS,
    CONF_SPLIT_ESTIMATE,
    DEFAULT_SPLIT_ESTIMATE,
    DEFAULT_FILL_GAPS,
    CONF_KEEPALIVE_MINUTES,
    CONF_PODMIOT,
    CONF_PUNKT,
    CONF_WEBHOOK_ID,
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_KEEPALIVE_MINUTES,
    DOMAIN,
    MAX_BACKFILL_DAYS,
    MAX_KEEPALIVE_MINUTES,
    MIN_KEEPALIVE_MINUTES,
)

_LOGGER = logging.getLogger(__name__)

_COOKIE_SELECTOR = TextSelector(TextSelectorConfig(multiline=True))


class MpwikConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> MpwikOptionsFlow:
        return MpwikOptionsFlow()

    def __init__(self) -> None:
        self._user_input: dict[str, Any] = {}
        self._punkty: list[dict[str, Any]] = []

    async def _validate(self, cookie: str, podmiot: str) -> tuple[dict[str, str], list]:
        errors: dict[str, str] = {}
        punkty: list[dict[str, Any]] = []
        client = create_client(self.hass, cookie)
        try:
            await client.session_info()
            punkty = await client.punkty_sieci(podmiot)
            if not punkty:
                errors["base"] = "no_points"
        except MpwikAuthError:
            errors["base"] = "invalid_auth"
        except MpwikError:
            _LOGGER.exception("Błąd połączenia z eBOK")
            errors["base"] = "cannot_connect"
        return errors, punkty

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            user_input[CONF_PODMIOT] = user_input[CONF_PODMIOT].strip()
            errors, self._punkty = await self._validate(
                user_input[CONF_COOKIE], user_input[CONF_PODMIOT]
            )
            od = user_input.get(CONF_HISTORY_FROM)
            if od and date.fromisoformat(od) > dt_util.now().date():
                errors[CONF_HISTORY_FROM] = "date_in_future"
            if not errors:
                self._user_input = user_input
                return await self.async_step_punkt()

        schema = vol.Schema(
            {
                vol.Required(CONF_PODMIOT): str,
                vol.Required(CONF_COOKIE): _COOKIE_SELECTOR,
                vol.Required(CONF_BACKFILL_DAYS, default=DEFAULT_BACKFILL_DAYS): NumberSelector(
                    NumberSelectorConfig(min=1, max=MAX_BACKFILL_DAYS, mode=NumberSelectorMode.BOX)
                ),
                vol.Optional(CONF_HISTORY_FROM): DateSelector(),
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input),
            errors=errors,
        )

    async def async_step_punkt(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            punkt = next(p for p in self._punkty if p["numer"] == user_input[CONF_PUNKT])
            podmiot = self._user_input[CONF_PODMIOT]
            await self.async_set_unique_id(f"{podmiot}_{punkt['numer']}")
            self._abort_if_unique_id_configured()
            od = self._user_input.get(CONF_HISTORY_FROM)
            return self.async_create_entry(
                title=punkt["adres"],
                data={
                    **({CONF_HISTORY_FROM: od} if od else {}),
                    CONF_PODMIOT: podmiot,
                    CONF_COOKIE: self._user_input[CONF_COOKIE].strip(),
                    CONF_BACKFILL_DAYS: int(self._user_input[CONF_BACKFILL_DAYS]),
                    CONF_PUNKT: punkt["numer"],
                    CONF_ADRES: punkt["adres"],
                },
            )

        options = [
            SelectOptionDict(value=p["numer"], label=f"{p['numer']} - {p['adres']}")
            for p in self._punkty
        ]
        return self.async_show_form(
            step_id="punkt",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_PUNKT, default=options[0]["value"]): SelectSelector(
                        SelectSelectorConfig(options=options)
                    )
                }
            ),
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors, _ = await self._validate(user_input[CONF_COOKIE], entry.data[CONF_PODMIOT])
            if not errors:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_COOKIE: user_input[CONF_COOKIE].strip()}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_COOKIE): _COOKIE_SELECTOR}),
            errors=errors,
        )


class MpwikOptionsFlow(OptionsFlowWithReload):
    """Opcje: co ile minut podtrzymywać sesję eBOK."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_KEEPALIVE_MINUTES: int(user_input[CONF_KEEPALIVE_MINUTES]),
                    CONF_FILL_GAPS: user_input[CONF_FILL_GAPS],
                    CONF_SPLIT_ESTIMATE: user_input[CONF_SPLIT_ESTIMATE],
                }
            )
        current = self.config_entry.options.get(CONF_KEEPALIVE_MINUTES, DEFAULT_KEEPALIVE_MINUTES)
        adres = "-"
        if webhook_id := self.config_entry.data.get(CONF_WEBHOOK_ID):
            try:
                adres = webhook.async_generate_url(self.hass, webhook_id)
            except NoURLAvailableError:
                adres = webhook.async_generate_path(webhook_id)
        return self.async_show_form(
            step_id="init",
            description_placeholders={"webhook_url": adres},
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_KEEPALIVE_MINUTES, default=current): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_KEEPALIVE_MINUTES,
                            max=MAX_KEEPALIVE_MINUTES,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="min",
                        )
                    ),
                    vol.Required(
                        CONF_FILL_GAPS,
                        default=self.config_entry.options.get(CONF_FILL_GAPS, DEFAULT_FILL_GAPS),
                    ): BooleanSelector(),
                    vol.Required(
                        CONF_SPLIT_ESTIMATE,
                        default=self.config_entry.options.get(CONF_SPLIT_ESTIMATE, DEFAULT_SPLIT_ESTIMATE),
                    ): BooleanSelector(),
                }
            ),
        )
