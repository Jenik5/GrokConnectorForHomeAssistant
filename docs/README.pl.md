# Grok Connector — instrukcja po polsku

Społecznościowy konektor MCP udostępnia wybrane encje Home Assistant do odczytu oraz nazwane sekwencje akcji do wykonania. Można wybrać encje dowolnego typu. Warunki ustalasz samodzielnie w akcjach, skryptach lub automatyzacjach HA.

Pierwsza stabilna wersja `2026.10.4.1` opiera się na przetestowanej becie `0.1.0b7`. Wersje beta przeszły testy, GitHub CI, instalację przez HACS oraz sprawdzenie konfiguracji HA i edytora akcji. OAuth i odczyt stanów przez Nabu Casa działają w Groku w Chrome; użytkownik potwierdził również włączanie i wyłączanie światła. Klient w Tesli i inne akcje wymagają osobnych testów praktycznych. Stabilna wersja nie wymaga włączenia wersji beta w HACS. [Pełna dokumentacja i stan](../README.md).

## Konfiguracja przez HACS

Wymagane są HA 2026.9.4+, HACS i publiczny dostęp HTTPS przez Nabu Casa lub własną domenę z ważnym certyfikatem TLS. Dodaj `https://github.com/Jenik5/GrokConnectorForHomeAssistant` w HACS jako własne repozytorium typu **Integracja**, pobierz wersję i uruchom HA ponownie. Dodaj **Grok Connector** w **Ustawienia → Urządzenia i usługi**.

Podaj publiczny adres HTTPS bez ścieżki, np. `https://twoja-instancja.ui.nabu.casa` lub `https://ha.example.org:8125`, i wybierz język narzędzi MCP. Własne domeny są obsługiwane od wersji `2026.10.5.1`; starsze wydanie `2026.10.4.1` pozostaje ograniczone do Nabu Casa. Adres musi być dostępny dla Groka i mieć ważny certyfikat. Port jest częścią uprawnień; zmiana adresu wymaga ponownego parowania. [Własny adres i reverse proxy](../README.md#using-your-own-public-address).

Wybierz encje do odczytu. W **Konfiguruj → Akcje** dodaj nazwę, opis dla Groka i sekwencję w edytorze HA. Wybranie encji do odczytu nie pozwala samo w sobie na jej sterowanie.

## Przykłady akcji

- Włączenie światła: `light.turn_on` ze stałym celem. Akcja działa również wtedy, gdy światło już jest włączone.
- Uruchomienie automatyzacji: `automation.trigger`; ustaw `skip_condition: false`, jeśli jej warunki mają być sprawdzane.
- Uruchomienie skryptu: `script.turn_on`. Istniejący skrypt określa własne działanie.
- Inne akcje, warunki i sekwencje: przygotuj je w standardowym edytorze HA.

Grok może wywołać tylko przygotowane narzędzie, bez podawania innego celu lub dodatkowych parametrów. Lista encji do odczytu ogranicza ujawniane dane; zakres skonfigurowanej akcji określa jej sekwencja. Opcjonalnie **Konfiguruj → Ogólne narzędzia encji** pozwala czytać i sterować kolejnymi encjami przez `entity_id`. Opcja jest domyślnie wyłączona, a jej włączenie cofa dostęp, chyba że zachowanie dostępu jest włączone. Szczegóły są w [angielskiej instrukcji](../README.md#optional-generic-entity-tools).

Od wersji `2026.10.5.2` narzędzia akcji mają czytelne nazwy: `Otwórz bramę` staje się na przykład `otworz_brame`. Identyczne i zastrzeżone nazwy otrzymują unikalny sufiks. Stare identyfikatory nadal działają; sama aktualizacja nie wymaga ponownego parowania. Klient może wyświetlać stare nazwy do odświeżenia listy narzędzi. Zmiana nazwy akcji domyślnie wymaga ponownego parowania, chyba że włączono opcję zachowania dostępu.

## Połączenie z Grokiem

**Konfiguruj → Kod parowania** pokazuje dokładny adres MCP i jednorazowy kod ważny przez dziesięć minut. Adres ma postać `https://twoja-instancja.ui.nabu.casa/api/grok_connector/mcp`. Utwórz własny konektor MCP w Groku i wpisz kod w jego oknie autoryzacji.

Nie potrzebujesz dodatkowego użytkownika HA ani długoterminowego tokenu HA. Konektor wydaje własne poświadczenia. Domyślnie zmiany encji lub akcji cofają dotychczasowy dostęp i wymagają ponownego parowania. Opcja **Konfiguruj → Zachowaj dostęp po zmianach** zachowuje dotychczasowe parowanie także dla nowo dodanych encji i akcji; usunięte elementy przestają być dostępne. Klient otwiera nową sesję MCP bez ponownego parowania. Sama zmiana języka zachowuje dostęp. **Cofnij dostęp Groka** unieważnia tokeny i oczekującą autoryzację.

Najpierw odczytaj stan i porównaj go z HA. Następnie świadomie sprawdź jedną prostą akcję. Zakończenie sekwencji nie potwierdza fizycznego efektu. Dostępność w Tesli zależy również od możliwości jej klienta Groka. Inna integracja MCP może pozostać zainstalowana równolegle.

Dostępne języki: EN/CS/DE/PL/SK. Nowy język wymaga dwóch plików w `translations` i `locales`; lista języków wykrywa go automatycznie. [Tłumaczenia i rozwój](../CONTRIBUTING.md).
