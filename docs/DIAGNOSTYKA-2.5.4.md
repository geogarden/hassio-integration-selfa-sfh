# Harmonogram SELFA SFH 2.5.4

Po aktualizacji uruchom ponownie Home Assistant. Encje czasu, limitu, działania i źródła korzystają z tych samych odczytów co diagnostyka. W każdym cyklu ustawień integracja pobiera maskę 53006 oraz sześć bloków po siedem słów od 53007 do 53048. Po udanym odczycie nie odpytuje składowych osobno. Po wyjątku 2 lub 3 próbuje standardowego odczytu pól danego okresu. Powrót pełnego bloku usuwa wcześniejsze błędy jego adresów.

Po pierwszym odświeżeniu sprawdź atrybuty raw_hex, block_error i invalid_or_missing diagnostyki okresów. Dla źródła 0xFFFF podczas rozładowania przyjęto interpretację „Nie dotyczy” na podstawie obserwacji urządzenia. Ta etykieta nie ma kodu zapisu. To samo pole przy ładowaniu nadal jest zgłaszane jako nieprawidłowe. Surowe słowa są zachowane.

Przykład dla 53024 przy 0x01F4 daje 500, czyli ułamek 0,500 i limit 50%. Nie należy utożsamiać tego wyniku z docelowym SOC ani przeliczać go automatycznie na kW. Zapis okresów nie był testowany na fizycznym urządzeniu. Do edycji używaj aplikacji SELFA. G12w, BACKUP i planowanie pogodowe pozostają bez zmian.
