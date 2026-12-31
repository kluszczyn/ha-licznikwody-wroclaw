"""Encja zdarzeń integracji: nowe dane i wynik importu historii."""

from __future__ import annotations

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MpwikConfigEntry
from .const import DOMAIN
from .coordinator import MpwikCoordinator


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MpwikConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([MpwikZdarzeniaIntegracji(entry.runtime_data)])


class MpwikZdarzeniaIntegracji(CoordinatorEntity[MpwikCoordinator], EventEntity):
    _attr_has_entity_name = True
    _attr_translation_key = "data_events"
    _attr_event_types = ["new_data", "history_imported", "history_import_failed"]

    def __init__(self, coordinator: MpwikCoordinator) -> None:
        super().__init__(coordinator)
        base_id = f"{coordinator.podmiot}_{coordinator.punkt}"
        self._attr_unique_id = f"{base_id}_events"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, base_id)})

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # pierwsze pobranie kończy się przed dodaniem encji
        self._oglos()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._oglos()
        super()._handle_coordinator_update()

    @callback
    def _oglos(self) -> None:
        while self.coordinator.do_ogloszenia:
            typ, dane = self.coordinator.do_ogloszenia.popleft()
            self._trigger_event(typ, dane)
            self.async_write_ha_state()
