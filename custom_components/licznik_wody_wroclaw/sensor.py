"""Sensory MPWiK Wrocław."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from . import MpwikConfigEntry
from .const import CONF_ADRES, DOMAIN
from .coordinator import MpwikCoordinator, MpwikData


@dataclass(frozen=True, kw_only=True)
class MpwikSensorDescription(SensorEntityDescription):
    value_fn: Callable[[MpwikData], Any]
    attrs_fn: Callable[[MpwikData], dict[str, Any]] = lambda _: {}


SENSORS: tuple[MpwikSensorDescription, ...] = (
    MpwikSensorDescription(
        key="stan_wodomierza",
        translation_key="stan_wodomierza",
        device_class=SensorDeviceClass.WATER,
        state_class=SensorStateClass.TOTAL_INCREASING,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda d: d.stan_wodomierza,
        attrs_fn=lambda d: {"czas_odczytu": d.stan_wodomierza_czas, "licznik": d.licznik},
    ),
    MpwikSensorDescription(
        key="zuzycie_dzienne",
        translation_key="zuzycie_dzienne",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda d: d.zuzycie_dzienne,
        attrs_fn=lambda d: {"dzien": d.zuzycie_dzienne_dzien, "do_godziny": d.ostatnia_godzina},
    ),
    MpwikSensorDescription(
        key="zuzycie_godzinowe",
        translation_key="zuzycie_godzinowe",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        suggested_display_precision=3,
        value_fn=lambda d: d.zuzycie_godzinowe,
        attrs_fn=lambda d: {
            "od": d.ostatnia_godzina - timedelta(hours=1) if d.ostatnia_godzina else None,
            "do": d.ostatnia_godzina,
        },
    ),
    MpwikSensorDescription(
        key="ostatnia_godzina",
        translation_key="ostatnia_godzina",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda d: d.ostatnia_godzina,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MpwikConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(MpwikSensor(coordinator, description) for description in SENSORS)
    async_add_entities([MpwikOstatnieZapytanie(coordinator), MpwikOstatnieNoweDane(coordinator)])

    # Czujnik dla każdego parametru jakości wody, także dodanego później.
    znane: set[str] = set()

    def dodaj_jakosc() -> None:
        nowe = [n for n in coordinator.data.jakosc if n not in znane]
        znane.update(nowe)
        if nowe:
            async_add_entities(MpwikJakosc(coordinator, n) for n in nowe)

    dodaj_jakosc()
    entry.async_on_unload(coordinator.async_add_listener(dodaj_jakosc))


class MpwikSensor(CoordinatorEntity[MpwikCoordinator], SensorEntity):
    _attr_has_entity_name = True
    entity_description: MpwikSensorDescription

    def __init__(self, coordinator: MpwikCoordinator, description: MpwikSensorDescription) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        base_id = f"{coordinator.podmiot}_{coordinator.punkt}"
        self._attr_unique_id = f"{base_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, base_id)},
            name=f"Wodomierz {coordinator.config_entry.data.get(CONF_ADRES, coordinator.punkt)}",
            manufacturer="ML",
            model=f"Punkt {coordinator.punkt}",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url=f"https://ebok.mpwik.wroc.pl/trust/zuzycie-wody?p={coordinator.podmiot}",
        )

    @property
    def native_value(self) -> Any:
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.entity_description.attrs_fn(self.coordinator.data)


# Znane parametry jakości wody mają tłumaczone nazwy, pozostałe nazwę z eBOK.
_KLUCZE = {"Magnez": "magnez", "Sód": "sod", "Twardość": "twardosc"}


class MpwikJakosc(CoordinatorEntity[MpwikCoordinator], SensorEntity):
    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def __init__(self, coordinator: MpwikCoordinator, parametr: str) -> None:
        super().__init__(coordinator)
        self._parametr = parametr
        base_id = f"{coordinator.podmiot}_{coordinator.punkt}"
        self._attr_unique_id = f"{base_id}_jakosc_{parametr}"
        if klucz := _KLUCZE.get(parametr):
            self._attr_translation_key = klucz
        else:
            self._attr_name = parametr
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, base_id)})
        jednostka = coordinator.data.jakosc[parametr].get("jednostka") or ""
        self._attr_native_unit_of_measurement = "mg/L" if jednostka.startswith("mg/l") else jednostka or None

    @property
    def _wpis(self) -> dict[str, Any]:
        return self.coordinator.data.jakosc.get(self._parametr, {})

    @property
    def native_value(self) -> Any:
        return self._wpis.get("wynik")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = {"norma": self._wpis.get("norma") or None, "nazwa_ebok": self._parametr}
        if self._parametr == "Twardość" and self.native_value is not None:
            attrs["stopnie_niemieckie_dH"] = round(self.native_value / 17.848, 1)
        return attrs


class MpwikDiagnostyka(CoordinatorEntity[MpwikCoordinator], RestoreSensor):
    """Czas ostatniego zdarzenia; dostępny także wtedy, gdy eBOK nie odpowiada."""

    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _klucz: str
    _pole: str

    def __init__(self, coordinator: MpwikCoordinator) -> None:
        super().__init__(coordinator)
        base_id = f"{coordinator.podmiot}_{coordinator.punkt}"
        self._attr_translation_key = self._klucz
        self._attr_unique_id = f"{base_id}_{self._klucz}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, base_id)})

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # po restarcie bez nowych danych zostaje to, co było
        if getattr(self.coordinator.data, f"{self._pole}_czas") is None:
            dane, stan = await self.async_get_last_sensor_data(), await self.async_get_last_state()
            if dane and dane.native_value and stan:
                setattr(self.coordinator.data, f"{self._pole}_czas", dane.native_value)
                setattr(
                    self.coordinator.data,
                    self._pole,
                    {k: v for k, v in stan.attributes.items() if k in self._atrybuty},
                )

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> Any:
        return getattr(self.coordinator.data, f"{self._pole}_czas")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return dict(getattr(self.coordinator.data, self._pole))


class MpwikOstatnieZapytanie(MpwikDiagnostyka):
    _klucz = "last_query"
    _pole = "zapytanie"
    _atrybuty = ("result", "error", "days_queried", "first_day", "last_day", "hours_received", "new_hours", "next_fetch")


class MpwikOstatnieNoweDane(MpwikDiagnostyka):
    _klucz = "last_new_data"
    _pole = "nowe_dane"
    _atrybuty = ("new_hours", "consumption", "first_reading", "last_reading", "meter_reading", "delay_hours")
