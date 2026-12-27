## Diagnostyka 2.5.3

Po restarcie HA otwórz urządzenie Selfa SFH → Diagnostyka. Nowe encje tylko odczytują dane.

- Data, godzina i odchylenie zegara pochodzą ze wspólnego odczytu 10100–10102. Odchylenie w sekundach liczone jest względem czasu lokalnego HA przy odbiorze. Dodatnie oznacza, że falownik się spieszy. Błędna data lub brak spójnego odczytu oznacza niedostępność. To próbka z normalnego cyklu odczytu, bez automatycznej synchronizacji.
- Diagnostyka okresu 1–6 odczytuje po siedem słów od adresów 53007, 53014, 53021, 53028, 53035 i 53042 w cyklu ustawień. W atrybutach sprawdź raw_hex, block_error, invalid_or_missing, enabled i limit_percent. Gdy blok jest odrzucony, encja pokazuje dostępne odczyty standardowe. Brak danych oznacza null. Przy błędzie transportu pozostałe bloki mają status skipped. Rejestry zarezerwowane pokazujemy wyłącznie w HEX. 0x2001 pozostaje poza zakresem limitu. Te bloki nie służą do sterowania i nie potwierdzają odwzorowania ToU w danym firmware.
- Rejestry z błędem odczytu pokazują liczbę błędnych adresów standardowych, register_errors zawiera adresy i kody, block_errors osobno błędy pełnych bloków. Kody Modbus 2 i 3 oznaczają odpowiednio niedozwolony adres i wartość danych. Do ponownego sprawdzenia użyj przycisku Ponów brakujące odczyty.
- Dodatkowy odczyt trybu 50000 co 10 sekund pomija zajętą magistralę i przerwy w komunikacji. Pozostałe interwały oraz G12w bez zmian.
