# Licznik wody Wrocław – integracja Home Assistant

<img src="custom_components/licznik_wody_wroclaw/brand/icon.png" width="96" alt="Ikona">

Niestandardowa integracja Home Assistant (instalowana przez HACS), która pobiera **godzinowe zużycie wody**
z [eBOK MPWiK Wrocław](https://ebok.mpwik.wroc.pl) i importuje je do statystyk HA.
Dzięki temu dane da się pokazać w panelu **Energia → Zużycie wody**.

## Co dostajesz

- **Statystykę zewnętrzną** `licznik_wody_wroclaw:<podmiot>_<punkt>` z godzinowym zużyciem (m³). Każde zużycie trafia
  pod właściwą godzinę, mimo że eBOK publikuje dane z 2–3 dniowym opóźnieniem.
  Integracja pyta eBOK co 3 godziny (z losowym opóźnieniem do 30 minut) tylko o dni od ostatniego odczytu,
  a raz na dobę także o dni z ostatnich dwóch tygodni, w których brakuje godzin.
- Sensory:
  - *Stan wodomierza* (m³, `total_increasing`)
  - *Ostatni odczyt godzinowy* – data i godzina ostatniego odczytu (koniec godziny)
  - *Zużycie w ostatnim dniu z danymi* – suma godzin z ostatniego dnia, dla którego eBOK ma odczyty (zwykle 1–3 dni
    wstecz, nie dzisiaj); atrybut `dzien` mówi który. Rośnie, gdy dochodzą godziny tego dnia, i zaczyna od nowa
    przy następnym. Doba jak w eBOK: od 23:00 dnia poprzedniego. Wykres dzienny daje panel Energia lub statystyka.
  - *Zużycie w ostatniej godzinie z danymi* – zużycie w godzinie ostatniego odczytu
- Parametry **jakości wody** (np. magnez, sód, twardość; przy twardości atrybut w °dH).
- **Kalendarz** awarii i planowanych wyłączeń wody.

## Ważne: logowanie

Formularz logowania eBOK jest chroniony przez **Google reCAPTCHA**, więc integracja nie loguje się
loginem i hasłem. Używa sesji, którą zakładasz w przeglądarce:

1. Zaloguj się na <https://ebok.mpwik.wroc.pl> i wejdź w *Zużycie wody*.
2. Otwórz narzędzia deweloperskie (F12) i przejdź do karty **Sieć / Network**.
3. Kliknij dowolne zapytanie do `frontend-api/...`, a w *Request Headers* skopiuj **całą** wartość nagłówka `Cookie`.
   Muszą się w niej znaleźć co najmniej `JSESSIONID` i `SERVERG1`.
4. Wklej ją podczas konfiguracji integracji.

Integracja co 5 minut odpytuje `/session/info`, żeby sesja nie wygasła. Odstęp zmienisz w
*Ustawienia → Urządzenia i usługi → Licznik wody Wrocław → Konfiguruj* (1–30 min; sesja wygasa po ok. 45 min
bez aktywności, więc zalecane 5–15). Sesja przepada m.in. przy dłuższej
przerwie (np. wyłączony HA) albo po wylogowaniu w przeglądarce. Wtedy HA pokaże powiadomienie o ponownym
uwierzytelnieniu i wystarczy wkleić nowe ciasteczko.
> Nie klikaj „Wyloguj” w przeglądarce, z której skopiowałeś ciasteczko, bo to zakończy także sesję integracji.
> Najlepiej po skopiowaniu po prostu zamknij kartę.

## Rozszerzenie Chrome (opcjonalne)

Po zalogowaniu w eBOK samo wysyła ciasteczko sesji do Home Assistant, więc nie trzeba go kopiować
z narzędzi deweloperskich. Dodaj najpierw integrację (pierwsze ciasteczko wklejasz ręcznie).

1. Pobierz [mpwik-chrome-extension.zip](dist/mpwik-chrome-extension.zip) i rozpakuj.
2. W `chrome://extensions` włącz „Tryb dewelopera”, kliknij „Załaduj rozpakowane” i wskaż rozpakowany folder.
3. W HA otwórz *Licznik wody Wrocław → Konfiguruj*, skopiuj adres i wklej go w opcjach rozszerzenia.
4. Zaloguj się w eBOK. Ikona pokaże `OK` albo `!` (opis po najechaniu).

Webhook przyjmuje tylko połączenia z sieci lokalnej i zapisuje ciasteczko dopiero po sprawdzeniu go w eBOK.
Przy adresie `http://` ciasteczko idzie przez sieć domową bez szyfrowania.

## Po przerwie w działaniu

Gdy Home Assistant był wyłączony dłużej niż ok. 45 minut, sesja eBOK najpewniej wygasła. Po starcie:

1. HA pokazuje powiadomienie o ponownym uwierzytelnieniu, a sensory są niedostępne. Historia w statystykach zostaje.
2. Zaloguj się w eBOK i podaj integracji nowe ciasteczko.
3. Integracja sama pobiera wszystkie dni od ostatniego zapisanego odczytu do dziś, bez względu na długość przerwy,
   i przelicza sumy. Niczego nie trzeba dodawać ani usuwać.

Jeśli sesja jeszcze działa, punkt 3 następuje od razu po starcie.

### Powiadomienie o wygaśnięciu sesji

Gdy sesja wygaśnie, HA zakłada w *Naprawach* zgłoszenie o ponownym uwierzytelnieniu. Ta automatyzacja reaguje
na to zgłoszenie: pokazuje powiadomienie w HA i na telefonie, a po zalogowaniu oba usuwa.
Zamień `notify.mobile_app_twoj_telefon` na akcję swojego telefonu (aplikacja Home Assistant).

```yaml
alias: MPWiK – sesja eBOK wygasła
mode: queued
triggers:
  - trigger: event
    event_type: repairs_issue_registry_updated
    event_data:
      domain: homeassistant
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.issue_id.startswith('config_entry_reauth_licznik_wody_wroclaw_') }}"
actions:
  - if:
      - condition: template
        value_template: "{{ trigger.event.data.action == 'remove' }}"
    then:
      - action: persistent_notification.dismiss
        data:
          notification_id: mpwik_sesja
      - action: notify.mobile_app_twoj_telefon
        data:
          message: clear_notification
          data:
            tag: mpwik_sesja
    else:
      - action: persistent_notification.create
        data:
          notification_id: mpwik_sesja
          title: "Wodomierz MPWiK: zaloguj się w eBOK"
          message: >-
            Sesja wygasła i odczyty wody nie są pobierane.
            [Zaloguj się w eBOK](https://ebok.mpwik.wroc.pl) i podaj nowe ciasteczko.
      - action: notify.mobile_app_twoj_telefon
        data:
          title: "Wodomierz MPWiK: zaloguj się w eBOK"
          message: Sesja wygasła i odczyty wody nie są pobierane.
          data:
            tag: mpwik_sesja
            url: https://ebok.mpwik.wroc.pl
            clickAction: https://ebok.mpwik.wroc.pl
```

## Czujniki diagnostyczne

| Czujnik | Stan | Atrybuty |
|---|---|---|
| *Ostatnie zapytanie do eBOK* | czas ostatniego pobrania odczytów | `result`, `error`, `days_queried`, `first_day`, `last_day`, `hours_received`, `new_hours`, `next_fetch` |
| *Ostatnie nowe dane* | czas pobrania, które przyniosło nowe godziny | `new_hours`, `consumption` (m³), `first_reading`, `last_reading`, `meter_reading`, `delay_hours` |

`delay_hours` to czas od końca ostatniej nowej godziny do jej pobrania. `next_fetch` to najwcześniejsza pora
następnego pobrania; faktycznie następuje przy kolejnym podtrzymaniu sesji.

## Zdarzenia

Encja *Zdarzenia danych* (`event`) zgłasza:

| `event_type` | Kiedy | Atrybuty |
|---|---|---|
| `new_data` | pobranie przyniosło nowe godziny | `new_hours`, `consumption` (m³), `last_reading`, `meter_reading` |
| `history_imported` | akcja `import_history` się zakończyła | `from_date`, `new_hours` |
| `history_import_failed` | akcja `import_history` się nie udała | `from_date`, `error` |

Zdarzenie z pierwszego pobrania zaraz po starcie HA może się pojawić, zanim automatyzacje zaczną nasłuchiwać.

```yaml
triggers:
  - trigger: state
    entity_id: event.licznik_wody_zdarzenia_danych  # sprawdź nazwę swojej encji
conditions:
  - condition: state
    entity_id: event.licznik_wody_zdarzenia_danych
    attribute: event_type
    state: new_data
actions:
  - action: persistent_notification.create
    data:
      title: Nowe dane z wodomierza
      message: "{{ trigger.to_state.attributes.consumption }} m³, stan {{ trigger.to_state.attributes.meter_reading }} m³"
```

## Brakujące godziny i starsze dane

- eBOK nie zawsze ma wszystkie godziny. Opcja *Konfiguruj → Uzupełniaj brakujące godziny ze stanu wodomierza*
  (domyślnie włączona) rozkłada różnicę wskazań po równo na brakujące godziny, więc suma zużycia zgadza się
  z licznikiem. Wartości w tych godzinach są szacowane.
  Dopisane godziny nie mają wskazania wodomierza, a gdy eBOK później je uzupełni i integracja je pobierze,
  prawdziwe wartości zastępują szacowane. Wyłączenie opcji usuwa dopisane wartości (suma to wtedy tylko
  godziny z eBOK). Zmiana opcji w obie strony przelicza całą historię. Skoki powyżej 0,5 m³ na godzinę
  (np. po wymianie wodomierza) nie są rozkładane.
- Opcja *Szacowane godziny jako osobna statystyka* (domyślnie wyłączona) przenosi dopisane godziny do
  `licznik_wody_wroclaw:<podmiot>_<punkt>_estimated`, a główna statystyka zawiera wtedy tylko pomiary z eBOK.
  Dodaj tę drugą w panelu Energia jako kolejne źródło wody: będzie miała inny odcień, a suma obu się nie zmienia.
  Po wyłączeniu opcji dopisane godziny wracają do głównej statystyki, a szacunek jest zerowany.
  Gdy eBOK uzupełni brakujące godziny z ostatnich 14 dni, integracja pobiera je przy codziennym sprawdzeniu dziur,
  a ich słupek w panelu Energia sam przechodzi z jasnego odcienia (szacunek) w ciemny (pomiar).
  Starsze dni przeniesie akcja `import_history` z datą sprzed tych dni.
- Akcja `licznik_wody_wroclaw.import_history` z polem *Od daty* pobiera dane ponownie od wybranego dnia
  (np. starszą historię albo poprawione w eBOK wartości). Działa w tle, rok danych to kilka minut.
  Akcję uruchomisz w *Narzędzia deweloperskie → Akcje*. Przyjmuje datę z ostatnich 10 lat, a drugiego importu
  nie zacznie, dopóki trwa poprzedni:

  ```yaml
  action: licznik_wody_wroclaw.import_history
  data:
    from_date: "2024-01-01"
  ```

## Instalacja (HACS)

1. HACS → menu ⋮ → *Custom repositories* → dodaj adres tego repozytorium, kategoria **Integration**.
2. Zainstaluj „Licznik wody Wrocław” i zrestartuj Home Assistant.
3. *Ustawienia → Urządzenia i usługi → Dodaj integrację → Licznik wody Wrocław*.
4. Podaj **kod podmiotu** (liczba z parametru `?p=` w adresie eBOK), nagłówek `Cookie` oraz liczbę dni historii do pobrania (albo datę, od której importować dane).
5. Wybierz punkt sieci (wodomierz).
6. *Ustawienia → Panele → Energia → Zużycie wody → Dodaj źródło wody* i wybierz statystykę **Licznik wody …**.

Instalacja ręczna: skopiuj katalog `custom_components/licznik_wody_wroclaw` do `config/custom_components/`.

## Samodzielny skrypt (bez Home Assistant)

```bash
pip install aiohttp
```

```bash
MPWIK_COOKIE='JSESSIONID=...; SERVERG1=...' python3 tools/mpwik_fetch.py --podmiot 380281 --od 2026-10-01 --do 2026-10-15 -o zuzycie.csv
```

## Ikona

Ikona leży w `custom_components/licznik_wody_wroclaw/brand/` (nowsze wersje HA wczytują ją lokalnie; sprawdzone na 2026.10).
Żeby ją wygenerować ponownie: `pip install pillow && python3 tools/make_icon.py`.

## Historia zmian

- **0.5.0** – odstęp podtrzymania sesji ustawiany w opcjach integracji (*Konfiguruj*).
- **0.4.0** – identyfikator integracji zmieniony na `licznik_wody_wroclaw` (zmiana łamiąca zgodność):
  po aktualizacji usuń starą integrację, dodaj ją od nowa i wybierz nową statystykę w panelu Energia.
- **0.3.0** – nazwa „Licznik wody Wrocław”; „Ostatni odczyt godzinowy” pokazuje datę i godzinę;
  nowe encje „Dzienne zużycie wody” i „Godzinowe zużycie wody” (zastępują dwie poprzednie encje zużycia).
- **0.2.0** – ikona integracji, producent urządzenia „ML”; zużycie dobowe liczone z danych godzinowych
  (ostatnia pełna doba 23:00–23:00, wcześniej bywało 0); „Ostatni odczyt godzinowy” pokazuje datę ostatniego dnia z danymi.
- **0.1.0** – pierwsza wersja.

## Użyte API eBOK

| Endpoint | Opis |
|---|---|
| `GET /frontend-api/v1/session/info` | stan sesji (`user_login` obecny = zalogowany) |
| `GET /frontend-api/v1/podmioty/{p}/punkty-sieci?status=AKTYWNE` | punkty sieci |
| `GET .../punkty-sieci/{punkt}/odczyty/godzinowe?dataOd=…&dataDo=…` | odczyty godzinowe, **maks. 1 doba na zapytanie** |
| `GET .../punkty-sieci/{punkt}/odczyty/dobowe?dataOd=…&dataDo=…` | odczyty dobowe |
| `GET .../punkty-sieci/{punkt}/jakosc-wody` | parametry jakości wody |
| `GET /frontend-api/v1/podmioty/{p}/zdarzenia-sieci` | awarie i planowane wyłączenia |

Numer punktu `0670/5550` trafia do URL jako `0670-5550`. Czasy są lokalne (Europe/Warsaw) i oznaczają koniec godziny.

Projekt nieoficjalny, niezwiązany z MPWiK S.A. API może się zmienić bez uprzedzenia.
