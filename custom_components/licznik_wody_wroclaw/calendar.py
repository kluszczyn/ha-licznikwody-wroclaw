"""Kalendarz awarii i planowanych wyłączeń wody ."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import MpwikConfigEntry
from .const import DOMAIN, TIMEZONE
from .coordinator import MpwikCoordinator

_TZ = ZoneInfo(TIMEZONE)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MpwikConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([MpwikZdarzenia(entry.runtime_data)])


def _czas(wartosc: str | None) -> datetime | None:
    if not wartosc:
        return None
    try:
        return datetime.fromisoformat(wartosc).replace(tzinfo=_TZ)
    except ValueError:
        return None


def _wydarzenie(z: dict) -> CalendarEvent | None:
    start = _czas(z.get("data_wylaczenia_wody"))
    if start is None:
        return None
    koniec = _czas(z.get("data_wlaczenia_wody"))
    if koniec is None or koniec <= start:
        koniec = start + timedelta(hours=1)
    return CalendarEvent(
        start=start,
        end=koniec,
        # "rodzaj_rdarzenia" to pisownia z API eBOK
        summary=z.get("rodzaj_rdarzenia") or z.get("rodzaj_zdarzenia") or "Zdarzenie sieci",
        description=(z.get("tresc_ogloszenia") or "").strip(),
        uid=str(z.get("id_zdarzenia") or ""),
    )


class MpwikZdarzenia(CoordinatorEntity[MpwikCoordinator], CalendarEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "zdarzenia"

    def __init__(self, coordinator: MpwikCoordinator) -> None:
        super().__init__(coordinator)
        base_id = f"{coordinator.podmiot}_{coordinator.punkt}"
        self._attr_unique_id = f"{base_id}_zdarzenia"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, base_id)})

    def _wydarzenia(self) -> list[CalendarEvent]:
        lista = [w for z in self.coordinator.data.zdarzenia if (w := _wydarzenie(z))]
        return sorted(lista, key=lambda w: w.start)

    @property
    def event(self) -> CalendarEvent | None:
        teraz = dt_util.now()
        return next((w for w in self._wydarzenia() if w.end > teraz), None)

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        return [w for w in self._wydarzenia() if w.end > start_date and w.start < end_date]
