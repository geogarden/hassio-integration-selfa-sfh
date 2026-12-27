## Selfa SFH 2.5.5

- Ręczna synchronizacja RTC jednym zapisem FC16 (20000–20002), następnie odczyt kontrolny FC03 (10100–10102) z tolerancją 3 s.
- Status, etap błędu i data ostatniej udanej synchronizacji. Brak automatycznego zapisu zegara.
- Po restarcie sprawdź czas i strefę HA. Testy na symulatorze, bez potwierdzenia na fizycznym falowniku.

Jeśli odczyt kontrolny się nie powiedzie, sprawdź czas na falowniku przed kolejną próbą. Zapis mógł się udać.
