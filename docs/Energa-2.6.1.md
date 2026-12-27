# Historia i diagnostyka SELFA 2.6.1

Po aktualizacji uruchom ponownie HA. W ustawieniach SELFA sprawdź opcję całego domu na BACKUP, pobieranie PSE oraz własne ceny i aktualną miesięczną opłatę stałą brutto. Nie zmieniamy konfiguracji panelu Energia ani sterowania sprzętem.

## Historia

Integracja odczytuje godzinowe statystyki Recorder przy starcie i co około godzinę. Po uruchomieniu poczekaj na odświeżenie czujników. Dla każdej godziny potrzebne są kolejne sumy statystyczne w kWh. Luki, cofnięcia i nietypowe przyrosty ponad 50,21 kWh są pomijane. Pełne godziny z własnego zapisu mają pierwszeństwo. Dane trafiają do lokalnego modelu SELFA, bez przepisywania historii HA.

- Nauka wykorzystuje do 14 poprzednich dób po 24 godziny z licznika całkowitego BACKUP lub LOAD, zależnie od konfiguracji. Oddzielne profile dni roboczych i wolnych. Do kalibracji PV potrzebna jest dodatkowo wcześniej zapisana prognoza. Miesięczne oddanie do sieci nie określa zużycia domu.
- Rozliczenia wymagają jednoczesnych przyrostów SELFA poboru, oddania, domu i PV. Dla historii godzinowej stosujemy obecne stawki i równy podział eksportu na cztery kwadranse. Wynik może różnić się od faktury. Przy braku cen dla oddania prognoza pozostaje niedostępna.
- Prognoza ekstrapoluje dostępne godziny miesiąca, dolicza ustawioną opłatę raz i uwzględnia depozyt. Wymaga 24 godzin i pokrycia minimum 90% albo siedmiu kompletnych poprzednich dób w tym miesiącu. Przy mniejszym pokryciu atrybut partial_month oznacza większą niepewność. Nie wyliczamy brakującego zużycia do historycznych sum.
- W Narzędziach deweloperskich wyszukaj sensor.selfa_fin_. Sprawdź history_status, imported, coverage, before_start, gaps, learning_pct i fee. Początek to najstarsza zachowana godzina pracy modułu w miesiącu lub pierwsze uruchomienie tej wersji, jeśli brak wcześniejszych wierszy. Pokrycie nauki dotyczy zużycia, nie liczby par korekty PV.

## PSE

Status pse pokazuje daty, liczbę kwadransów lub rodzaj problemu. Atrybut errors_by_day zawiera szczegóły. last_pse to czas ostatniego pobrania co najmniej jednej poprawnej ceny, również dla dni archiwalnych. Stara cena nie zastępuje brakującego kwadransa. Sprawdzenie co godzinę, przy brakach ponowienie po około 10 minutach. Oprócz dziś, jutra i wczoraj każda seria pobiera do trzech brakujących dni eksportu w bieżącym miesiącu. Przy braku danych na jutro sprawdź później status publikacji. Przy DNS, TLS lub HTTP sprawdź łączność z api.raporty.pse.pl z hosta HA.
