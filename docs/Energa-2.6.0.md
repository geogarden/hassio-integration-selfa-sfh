# SELFA SFH 2.6.0 • miesięczne szacunki G12w

Po aktualizacji uruchom ponownie HA. W opcjach SELFA włącz pobieranie RCE z PSE, jeśli chcesz korzystać z cen internetowych. Publiczne API api.raporty.pse.pl/api/rce-pln dostaje daty wczoraj, dziś i jutro co godzinę. Integracja nie wysyła odczytów domu. Brak danych jutro jest normalny przed publikacją. Do pulpitu dodaj kartę ręczną z Selfa-wykresy.yaml. Przy kilku falownikach sprawdź końcówki identyfikatorów encji.

## Konfiguracja

- Przy całym domu na BACKUP zaznacz odpowiednią opcję. Model uczy się z przyrostów energii BACKUP (31106) w oknach 7 i 14 dni. Brak historii oznacza profil zastępczy. Włącz obserwację, automatykę pogodową i skonfiguruj oba stringi Forecast.Solar, aby uzyskać rekomendacje.
- Ustaw brutto dla obu stref osobno za samą energię czynną oraz łącznie z opłatami zmiennymi. Sprawdź bieżący cennik. Ceny domyślne to przykład. Wprowadź sumę miesięcznych opłat stałych brutto (domyślnie 0). Dla dostępnego depozytu podaj kwotę w PLN i miesiąc RRRR-MM. Saldo nie przechodzi automatycznie na kolejny miesiąc.
- Przy jednym liczniku Energa My Meter encje operator_in, operator_out i compare z prefiksem sensor.selfa_fin_ pokazują stany i różnicę przyrostów poboru od pierwszej wspólnej próbki miesiąca. Opóźnienia operatora powodują rozbieżności. Przy wielu urządzeniach wybór jest wyłączony. Włączenie cen Energi zastępuje obie stawki łączne pod warunkiem dostępności pary cen PLN/kWh. Sprawdź, czy obejmują opłaty zmienne. Nie wykorzystujemy bilansu opustów 0,8.
- Ustaw odczyt co najwyżej co kilka minut. Pierwsza niepełna godzina i luki ponad 10 minut nie wchodzą do obliczeń. Brak importu historycznego sprzed instalacji. Pomiary oraz ceny godzinowe zapisują się lokalnie w bieżącym miesiącu. Nowe stawki działają od następnej godziny. Historia wykresów zależy od rejestratora HA.

## Metoda i ograniczenia

Model przypisuje przyrosty liczników do kwadransów proporcjonalnie do czasu i bilansuje zakup ze sprzedażą w każdej godzinie. Pozostały eksport dzieli proporcjonalnie do oddania w kwadransach. Wycena stosuje dodatnią część RCE w PLN/MWh × kWh / 1000 × 1,23. Brakujące ceny dla eksportu blokują wycenę i prognozę. Zapisane ceny pozostają dostępne po wyłączeniu pobierania. To przybliżenie z falownika. Korekty operatora, zaokrąglenia, wygasanie depozytów i szczegóły bilansowania mogą zmieniać kwotę faktury.

Prognoza wymaga co najmniej 24 pełnych godzin i pokrycia 90% zakończonych godzin miesiąca. Skaluje koszt zmienny i wartość oddania według czasu, odejmuje depozyt maksymalnie do kosztu energii czynnej i dodaje opłaty stałe. Saldo po rozliczeniu dotyczy tylko zebranych godzin. Oszczędność PV porównuje dom z wariantem bez baterii (pobór równy dodatniej różnicy zużycia i generacji). Wkład baterii porównuje ten wariant z poborem zbilansowanym. Wynik może być ujemny. Pomija wartość utraconego eksportu, zmianę zapasu baterii i amortyzację. Stare wykresy od startu nadal pokazują surowy pobór przed bilansowaniem.

Rekomendacja nocna porównuje średnią wartość oddania 09–15 z tanią stawką i uwzględnia prognozę porannego zużycia. Przyjęto 10,66 kWh i ok. 90% sprawności cyklu. To wskazówka dla tej pojemności. Żadna nowa funkcja nie zapisuje parametrów falownika. Dotychczasowy przełącznik G12w działa niezależnie.
