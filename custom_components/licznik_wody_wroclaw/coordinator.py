"""Koordynator: podtrzymanie sesji, pobieranie danych i import statystyk godzinowych."""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
import logging
import random
from zoneinfo import ZoneInfo

from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_add_external_statistics,
    get_last_statistics,
    statistics_during_period,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfVolume
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util, slugify
from homeassistant.util.unit_conversion import VolumeConverter

from .api import MpwikAuthError, MpwikClient, MpwikError, parse_cookie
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
    DEFAULT_BACKFILL_DAYS,
    DEFAULT_KEEPALIVE_MINUTES,
    DOMAIN,
    FETCH_INTERVAL,
    FETCH_JITTER,
    TIMEZONE,
)

_LOGGER = logging.getLogger(__name__)
_TZ = ZoneInfo(TIMEZONE)
# Tyle ostatnich dni czytamy przy każdym pobraniu: eBOK uzupełnia dziury z opóźnieniem.
_REREAD_DAYS = 14
# Ciasteczka, których zmiana oznacza nową sesję i warto ją zapisać w konfiguracji.
_SESSION_COOKIES = ("JSESSIONID", "SERVERG1")


@dataclass
class MpwikData:
    """Ostatnie znane wartości dla sensorów."""

    stan_wodomierza: float | None = None
    stan_wodomierza_czas: datetime | None = None
    # koniec godziny ostatniego odczytu i zużycie w tej godzinie
    ostatnia_godzina: datetime | None = None
    zuzycie_godzinowe: float | None = None
    # zużycie od początku doby (eBOK: od 23:00 dnia poprzedniego) do ostatniego odczytu
    zuzycie_dzienne: float | None = None
    zuzycie_dzienne_dzien: date | None = None
    licznik: str | None = None
    # diagnostyka: ostatnie zapytanie o odczyty i ostatnie nowe dane
    zapytanie_czas: datetime | None = None
    zapytanie: dict = field(default_factory=dict)
    nowe_dane_czas: datetime | None = None
    nowe_dane: dict = field(default_factory=dict)
    # jakość wody: nazwa parametru -> wpis z eBOK
    jakosc: dict[str, dict] = field(default_factory=dict)
    zdarzenia: list[dict] = field(default_factory=list)


class MpwikCoordinator(DataUpdateCoordinator[MpwikData]):
    """Co kilka minut (opcja integracji) podtrzymuje sesję, co godzinę pobiera dane."""

    config_entry: ConfigEntry

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, client: MpwikClient) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                minutes=entry.options.get(CONF_KEEPALIVE_MINUTES, DEFAULT_KEEPALIVE_MINUTES)
            ),
        )
        self.client = client
        self.podmiot: str = entry.data[CONF_PODMIOT]
        self.punkt: str = entry.data[CONF_PUNKT]
        self.statistic_id = f"{DOMAIN}:{slugify(f'{self.podmiot}_{self.punkt}')}"
        self.estimate_id = f"{self.statistic_id}_estimated"
        self._nastepne_pobranie: datetime | None = None
        self._nastepne_dziury: datetime | None = None
        # pierwszy import po starcie przelicza całą historię, żeby opcja zadziałała też wstecz
        self._cala_historia = True
        self._blokada = asyncio.Lock()
        self.import_w_toku = False
        # zdarzenia czekające na encję event
        self.do_ogloszenia: deque[tuple[str, dict]] = deque(maxlen=10)
        self._data = MpwikData()

    async def _async_update_data(self) -> MpwikData:
        try:
            await self.client.session_info()
            now = dt_util.utcnow()
            if self._nastepne_pobranie is None or now >= self._nastepne_pobranie:
                await self._fetch()
                self._nastepne_pobranie = now + FETCH_INTERVAL + random.random() * FETCH_JITTER
                self._data.zapytanie["next_fetch"] = self._nastepne_pobranie.isoformat()
        except MpwikAuthError as err:
            raise ConfigEntryAuthFailed(
                "Sesja eBOK wygasła - wklej nowe ciasteczko z przeglądarki"
            ) from err
        except MpwikError as err:
            self._data.zapytanie_czas = dt_util.utcnow()
            self._data.zapytanie = {"result": "error", "error": str(err)}
            raise UpdateFailed(str(err)) from err
        self._persist_cookie()
        return self._data

    def _persist_cookie(self) -> None:
        """Zapisuje odświeżone przez serwer ciasteczka sesji, by przetrwały restart HA."""
        current = self.client.cookie_header()
        stored = self.config_entry.data[CONF_COOKIE]
        old, new = parse_cookie(stored), parse_cookie(current) if current else {}
        if any(new.get(k) and new.get(k) != old.get(k) for k in _SESSION_COOKIES):
            self.hass.config_entries.async_update_entry(
                self.config_entry, data={**self.config_entry.data, CONF_COOKIE: current}
            )

    async def _fetch(self) -> None:
        # gdy trwa ręczny import historii, zwykłe pobranie go nie dubluje
        if not self._blokada.locked():
            async with self._blokada:
                await self._import_hourly(dt_util.now(_TZ).date())
        await self._jakosc_wody()
        await self._zdarzenia()

    async def _zdarzenia(self) -> None:
        try:
            zdarzenia = await self.client.zdarzenia_sieci(self.podmiot)
        except MpwikError as err:
            _LOGGER.warning("Nie udało się pobrać zdarzeń sieci: %s", err)
            return
        if zdarzenia is not None:
            self._data.zdarzenia = zdarzenia

    async def _jakosc_wody(self) -> None:
        """Błąd tego zapytania nie może zatrzymać odczytów (sesję sprawdza session_info)."""
        try:
            parametry = await self.client.jakosc_wody(self.podmiot, self.punkt)
        except MpwikError as err:
            _LOGGER.warning("Nie udało się pobrać jakości wody: %s", err)
            return
        if parametry:
            self._data.jakosc = {p["nazwa"]: p for p in parametry}

    async def _odczyty_z_ponowieniem(self, day: date):
        """Długi import nie przepada przez pojedynczy błąd połączenia."""
        for proba in range(3):
            try:
                return await self.client.odczyty_godzinowe(self.podmiot, self.punkt, day)
            except MpwikAuthError:
                raise
            except MpwikError:
                if proba == 2:
                    raise
                await asyncio.sleep(10)

    async def async_import_history(self, od: date) -> None:
        """Pobiera historię od podanej daty i przelicza sumy (akcja import_history)."""
        try:
            async with self._blokada:
                await self._import_hourly(dt_util.now(_TZ).date(), od)
            _LOGGER.info("Import historii od %s zakończony", od)
        except MpwikAuthError:
            self._import_nieudany(od, "sesja eBOK wygasła")
            self.config_entry.async_start_reauth(self.hass)
        except MpwikError as err:
            _LOGGER.error("Import historii od %s nieudany: %s", od, err)
            self._import_nieudany(od, str(err))
        finally:
            self.import_w_toku = False
            self.async_update_listeners()

    def _import_nieudany(self, od: date, blad: str) -> None:
        self.do_ogloszenia.append(("history_import_failed", {"from_date": od.isoformat(), "error": blad}))

    async def _import_hourly(self, today: date, od_daty: date | None = None) -> None:
        """Dopisuje nowe godziny do statystyk zewnętrznych (panel Energia -> Woda).

        Przy okazji aktualizuje wartości sensorów. Zużycie dzienne liczymy z odczytów
        godzinowych (do godziny ostatniego odczytu), bo ostatni wpis endpointu dobowego
        bywa zerowy. Doba w eBOK trwa od 23:00 dnia poprzedniego do 23:00.
        """
        recorder = get_instance(self.hass)
        last = await recorder.async_add_executor_job(
            get_last_statistics, self.hass, 1, self.statistic_id, True, {"sum"}
        )
        rows = last.get(self.statistic_id)
        if od_daty or not rows:
            if od_daty:
                day = od_daty
            else:
                backfill = self.config_entry.data.get(CONF_BACKFILL_DAYS, DEFAULT_BACKFILL_DAYS)
                if od := self.config_entry.data.get(CONF_HISTORY_FROM):
                    day = date.fromisoformat(od)
                else:
                    day = today - timedelta(days=backfill)
            dni = [day + timedelta(days=i) for i in range((today - day).days + 1)]
        else:
            koniec = dt_util.utc_from_timestamp(rows[0]["start"])
            ostatnie = await recorder.async_add_executor_job(
                statistics_during_period,
                self.hass,
                koniec - timedelta(days=_REREAD_DAYS + 2),
                None,
                {self.statistic_id},
                "hour",
                None,
                {"state"},
            )
            teraz = dt_util.utcnow()
            z_dziurami = self._nastepne_dziury is None or teraz >= self._nastepne_dziury
            if z_dziurami:
                self._nastepne_dziury = teraz + timedelta(days=1)
            dni = _dni_do_pobrania(
                [
                    dt_util.utc_from_timestamp(r["start"])
                    for r in ostatnie.get(self.statistic_id, [])
                    if r.get("state") is not None
                ],
                today,
                z_dziurami,
            )

        # początek godziny -> (zużycie, wskazanie)
        pobrane: dict[datetime, tuple[float, float | None]] = {}
        prev_end: datetime | None = None
        for day in dni:
            # pusty dzień nie kończy pętli: późniejsze dni mogą już mieć dane
            odczyty = await self._odczyty_z_ponowieniem(day)
            # pierwszy odczyt to 23:00 dnia poprzedniego - należy do poprzedniej doby
            doba = [o for o in odczyty if o.data.date() == day and o.zuzycie is not None]
            if doba:
                self._data.zuzycie_dzienne = round(sum(o.zuzycie for o in doba), 3)
                self._data.zuzycie_dzienne_dzien = day
            for o in odczyty:
                end = _to_utc(o.data)
                if prev_end and end <= prev_end:
                    # zmiana czasu z letniego na zimowy: ta sama godzina lokalna drugi raz
                    end = o.data.replace(tzinfo=_TZ, fold=1).astimezone(UTC)
                    if end <= prev_end:
                        continue  # duplikat (np. 23:00 dnia poprzedniego)
                prev_end = end
                if o.zuzycie is None:
                    continue
                self._data.ostatnia_godzina = end
                self._data.zuzycie_godzinowe = o.zuzycie
                self._data.licznik = o.licznik or self._data.licznik
                if o.wskazanie is not None:
                    self._data.stan_wodomierza = o.wskazanie
                    self._data.stan_wodomierza_czas = end
                pobrane[end - timedelta(hours=1)] = (o.zuzycie, o.wskazanie)
            await asyncio.sleep(0.3)  # nie zasypujemy eBOK zapytaniami przy backfillu

        self._data.zapytanie_czas = dt_util.utcnow()
        self._data.zapytanie = {
            "result": "ok",
            "days_queried": len(dni),
            "first_day": min(dni).isoformat() if dni else None,
            "last_day": max(dni).isoformat() if dni else None,
            "hours_received": len(pobrane),
            "new_hours": 0,
        }

        if not pobrane:
            if od_daty:
                self.do_ogloszenia.append(("history_imported", {"from_date": od_daty.isoformat(), "new_hours": 0}))
            return
        # Sumę liczymy od nowa od pierwszej pobranej godziny, razem z godzinami już zapisanymi.
        pierwsza = datetime(2000, 1, 1, tzinfo=UTC) if od_daty or self._cala_historia else min(pobrane)
        zapisane = await recorder.async_add_executor_job(
            statistics_during_period,
            self.hass,
            pierwsza - timedelta(days=400),
            None,
            {self.statistic_id, self.estimate_id},
            "hour",
            None,
            {"sum", "state"},
        )
        # Godziny ze wskazaniem są prawdziwe. Te bez wskazania dopisaliśmy sami, więc liczymy je od nowa.
        wiersze = []
        poprzednia = 0.0
        for row in zapisane.get(self.statistic_id, []):
            suma = row["sum"] or 0.0
            wiersze.append((dt_util.utc_from_timestamp(row["start"]), suma - poprzednia, row.get("state"), suma))
            poprzednia = suma
        kotwica = next((w for w in reversed(wiersze) if w[0] < pierwsza and w[2] is not None), None)
        od = kotwica[0] if kotwica else pierwsza
        total = kotwica[3] - kotwica[1] if kotwica else next((w[3] for w in reversed(wiersze) if w[0] < od), 0.0)
        godziny = {start: (z, stan) for start, z, stan, _ in wiersze if start >= od and stan is not None}
        godziny.update(pobrane)
        godziny = _popraw_litry(godziny)
        if self.config_entry.options.get(CONF_FILL_GAPS, DEFAULT_FILL_GAPS):
            godziny = _dopelnij(godziny)
        # wcześniej dopisane godziny, które już nie są potrzebne, muszą dostać nową sumę
        for start, *_ in wiersze:
            if start >= od:
                godziny.setdefault(start, (0.0, None))

        rozdziel = self.config_entry.options.get(CONF_SPLIT_ESTIMATE, DEFAULT_SPLIT_ESTIMATE)
        stare_szacunki = zapisane.get(self.estimate_id, [])
        total_szacunek = next(
            (r["sum"] or 0.0 for r in reversed(stare_szacunki) if dt_util.utc_from_timestamp(r["start"]) < od),
            0.0,
        )
        zmierzone, szacowane = _serie(godziny, pobrane, total, total_szacunek, rozdziel)

        _LOGGER.debug("Import %d godzin do %s", len(zmierzone), self.statistic_id)
        nazwa = f"Licznik wody {self.config_entry.data.get(CONF_ADRES, self.punkt)}"
        self._zapisz_statystyke(self.statistic_id, nazwa, zmierzone)
        # Po wyłączeniu rozdzielania istniejącą serię zerujemy, żeby nic nie liczyło się podwójnie.
        if rozdziel or stare_szacunki:
            self._zapisz_statystyke(self.estimate_id, f"{nazwa} (szacunek)", szacowane)
        self._cala_historia = False
        self._zapisz_zdarzenie(pobrane, {w[0] for w in wiersze if w[2] is not None}, od_daty)

    def _zapisz_statystyke(self, statistic_id: str, nazwa: str, stats: list[StatisticData]) -> None:
        metadata = StatisticMetaData(
            mean_type=StatisticMeanType.NONE,
            has_sum=True,
            name=nazwa,
            source=DOMAIN,
            statistic_id=statistic_id,
            unit_class=VolumeConverter.UNIT_CLASS,
            unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        )
        async_add_external_statistics(self.hass, metadata, stats)

    def _zapisz_zdarzenie(self, pobrane: dict, juz_zapisane: set, od_daty: date | None) -> None:
        nowe = [s for s, (_, wskazanie) in pobrane.items() if wskazanie is not None and s not in juz_zapisane]
        self._data.zapytanie["new_hours"] = len(nowe)
        # import starej historii nie jest „nowymi danymi”
        if nowe and not od_daty:
            koniec = max(nowe) + timedelta(hours=1)
            teraz = dt_util.utcnow()
            self._data.nowe_dane_czas = teraz
            self._data.nowe_dane = {
                "new_hours": len(nowe),
                "consumption": round(sum(pobrane[s][0] for s in nowe), 3),
                "first_reading": (min(nowe) + timedelta(hours=1)).isoformat(),
                "last_reading": koniec.isoformat(),
                "meter_reading": pobrane[max(nowe)][1],
                "delay_hours": round((teraz - koniec).total_seconds() / 3600, 1),
            }
        if od_daty:
            self.do_ogloszenia.append(("history_imported", {"from_date": od_daty.isoformat(), "new_hours": len(nowe)}))
        elif nowe:
            ostatnia = max(nowe)
            self.do_ogloszenia.append(
                (
                    "new_data",
                    {
                        "new_hours": len(nowe),
                        "consumption": round(sum(pobrane[s][0] for s in nowe), 3),
                        "last_reading": (ostatnia + timedelta(hours=1)).isoformat(),
                        "meter_reading": pobrane[ostatnia][1],
                    },
                )
            )


def _popraw_litry(godziny: dict) -> dict:
    """eBOK potrafi podać wskazanie w litrach zamiast w m3 (np. 160256 zamiast 160,256)."""
    wynik = dict(godziny)
    poprzedni = None  # ostatnie poprawne wskazanie
    po_bledzie = False
    for start in sorted(godziny):
        zuzycie, wskazanie = godziny[start]
        if wskazanie is None:
            continue
        if poprzedni and wskazanie > 100 * poprzedni:
            wskazanie /= 1000
            wynik[start] = (wskazanie - poprzedni, wskazanie)
            po_bledzie = True
        elif po_bledzie:
            wynik[start] = (wskazanie - poprzedni, wskazanie)
            po_bledzie = False
        poprzedni = wskazanie
    return wynik


def _dni_do_pobrania(godziny: list[datetime], dzis: date, z_dziurami: bool) -> list[date]:
    """Dni, o które warto zapytać eBOK; godziny to początki godzin już pobranych.

    Zawsze: od dnia ostatniego odczytu do dziś. Raz na dobę (z_dziurami) także te
    z ostatnich _REREAD_DAYS dni, w których brakuje godzin. Pełne dni są pomijane.
    """
    ile: dict[date, int] = {}
    for start in godziny:
        dzien = (start + timedelta(hours=1)).astimezone(_TZ).date()
        ile[dzien] = ile.get(dzien, 0) + 1
    ostatni = max(ile, default=dzis - timedelta(days=_REREAD_DAYS))
    dni = []
    if z_dziurami:
        dzien = dzis - timedelta(days=_REREAD_DAYS)
        while dzien < ostatni:
            polnoc = datetime.combine(dzien, datetime.min.time(), _TZ).astimezone(UTC)
            nastepna = datetime.combine(dzien + timedelta(days=1), datetime.min.time(), _TZ).astimezone(UTC)
            if ile.get(dzien, 0) < min(24, (nastepna - polnoc) // timedelta(hours=1)):
                dni.append(dzien)
            dzien += timedelta(days=1)
    return dni + [ostatni + timedelta(days=i) for i in range((dzis - ostatni).days + 1)]


def _serie(
    godziny: dict, pobrane: dict, total: float, total_szacunek: float, rozdziel: bool
) -> tuple[list[StatisticData], list[StatisticData]]:
    """Sumy narastające: zmierzone i (przy rozdzielaniu) dopisane godziny osobno."""
    zmierzone: list[StatisticData] = []
    szacowane: list[StatisticData] = []
    for start in sorted(godziny):
        zuzycie, wskazanie = godziny[start]
        dopisane = rozdziel and wskazanie is None and start not in pobrane
        if dopisane:
            total_szacunek += zuzycie
        else:
            total += zuzycie
        zmierzone.append(StatisticData(start=start, state=wskazanie, sum=round(total, 3)))
        szacowane.append(StatisticData(start=start, sum=round(total_szacunek, 3)))
    return zmierzone, szacowane


def _dopelnij(godziny: dict) -> dict:
    """Uzupełnia dziury w godzinowych tak, żeby suma zgadzała się ze stanem wodomierza.

    Różnicę wskazań, której nie tłumaczy zużycie, rozkłada po równo na brakujące godziny.
    Dopisane godziny nie mają wskazania. Skoki ponad 0,5 m3 na godzinę (np. wymiana
    wodomierza) zostają bez zmian.
    """
    wynik = dict(godziny)
    poprzedni = None  # (początek godziny, wskazanie)
    for start in sorted(godziny):
        zuzycie, wskazanie = godziny[start]
        if wskazanie is None:
            continue
        if poprzedni:
            n = int((start - poprzedni[0]).total_seconds() // 3600) - 1
            brak = wskazanie - poprzedni[1] - zuzycie
            if n > 0 and 0.001 < brak <= 0.5 * n:
                for i in range(1, n + 1):
                    wynik[poprzedni[0] + timedelta(hours=i)] = (brak / n, None)
        poprzedni = (start, wskazanie)
    return wynik


def _to_utc(local_naive: datetime) -> datetime:
    return local_naive.replace(tzinfo=_TZ).astimezone(UTC)
