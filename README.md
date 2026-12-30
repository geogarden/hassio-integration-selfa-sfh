# SELFA SFH 2.6.6 dla Home Assistant

Integracja łączy Home Assistant z falownikiem przez bramkę RS485. Pokazuje produkcję PV, przepływy energii, obciążenie BACKUP, stan magazynu i dane BMS. Pozwala porównać harmonogram TOU z rzeczywistą mocą baterii oraz sprawdzić jakość komunikacji Modbus.

## Zegar falownika

Przycisk synchronizacji wykonuje pojedynczy zapis czasu Home Assistant na początku minuty. Integracja czeka bez zajmowania magistrali. Jeśli magistrala jest zajęta, sprawdza maksymalnie trzy kolejne początki minut. Po potwierdzeniu zapisu kontroluje zegar od razu oraz po około 1, 5, 15 i 30 sekundach. O wyniku decyduje ostatnia kontrola z tolerancją 3 sekund. Spóźnione kontrole pośrednie mogą zostać pominięte.

**Automatyczna synchronizacja zegara** jest domyślnie wyłączona. Włączenie przełącznika zezwala na zapis RTC niezależnie od trybu obserwacji planera. Sprawdź najpierw czas i strefę czasową Home Assistant. Integracja co minutę sprawdza odchylenie. Dwa różne odczyty z ostatnich 90 sekund muszą kolejno przekroczyć 10 sekund w tym samym kierunku. Przed zapisem ponownie sprawdza warunki. Kolejną automatyczną próbę ogranicza odstęp 24 godzin. Ręczna synchronizacja pozostaje dostępna.

## Ładowanie i diagnostyka

- W encji **Diagnostyka limitów i ładowania TOU** stan oznacza liczbę próbek w pamięci. Atrybuty zawierają trzy ostatnie próbki, sześć bloków TOU z pamięci podręcznej, wyniki kontroli RTC, ograniczenia sterowania i ostatni test limitów. Można je odczytać szablonem HA, także przez MCP z dostępem do szablonów.
- Plik diagnostyczny zawiera do 1500 próbek. Integracja przywraca zapisaną historię po restarcie. Próbki trafiają do historii zwykle raz na minutę. Dopasowanie okresu według zegara HA nie potwierdza wykonania polecenia przez falownik.
- Opcjonalny przycisk **Diagnostyka limitów i TOU (odczyt)** jest domyślnie ukryty jako wyłączona encja. Po włączeniu i naciśnięciu odczytuje 50012, 50015, 50017 i 50018. Znaczenie i skale tych pól zależą od oprogramowania falownika. Wartość 65535 pozostaje bez przeliczenia. Wynik nie służy do sterowania.
- Wykresy i plan ładowania korzystają z danych instalacji. Zalecany SOC i szacowane koszty zależą od dostępności historii i konfiguracji taryfy.

## Instalacja przez Marketplace (HACS)

1. Marketplace (HACS) → menu → **Niestandardowe repozytoria**.
2. Dodaj `https://github.com/geogarden/hassio-integration-selfa-sfh`, kategoria **Integracja**.
3. Pobierz **Selfa SFH** i uruchom ponownie Home Assistant.
4. Ustawienia → Urządzenia i usługi → Dodaj integrację → **Selfa SFH**.

Instalacja ręczna: skopiuj cały katalog `custom_components/selfa_sfh` do
`/config/custom_components/selfa_sfh` i zrestartuj HA. Wymagany HA 2025.1 lub nowszy.

## Podłączenie bramki

1. Podłącz A/B bramki do właściwego portu komunikacyjnego RS485 falownika,
   zgodnie z oznaczeniami i instrukcją obu urządzeń. Nie używaj portu BMS/CAN baterii.
2. Ustaw port szeregowy bramki tak jak działające ESPHome: **9600 bit/s, 8N1**
   (8 bitów danych, brak parzystości, 1 bit stopu), jeżeli nie zmieniono tego w falowniku.
3. Wybierz tryb **TCP Server** bramki i sprawdź jej rzeczywisty port nasłuchu.
   Port nie musi wynosić 502; niektóre serwery używają np. 8899 lub innej ustawionej wartości.
4. Podaj w integracji **IP bramki**, a nie dawny adres ESPHome `192.168.88.44`.
5. Przed uruchomieniem tej integracji zatrzymaj odczyty ESPHome z tej samej
   magistrali. Dwa niezależne mastery na jednej RS485 mogą zakłócać odpowiedzi.

| Pole | Ustawienie |
|---|---|
| Host | Rzeczywisty IP / nazwa sieciowa bramki RS485 |
| Port | Port TCP Server skonfigurowany w bramce; domyślnie 502 |
| Unit ID | **247**, zgodnie z dotychczasowym ESPHome |
| `rtu_over_tcp` | Transparentny serwer szeregowy: przenosi surowe ramki RTU z CRC |
| `tcp` | Bramka konwertująca Modbus TCP (nagłówek MBAP) na Modbus RTU |
| `udp` | Modbus UDP z nagłówkiem MBAP; nie jest to transparentne RTU przez UDP |

Przy dodawaniu integracja sprawdza odczyt rejestrów **10008** i **10105**.
Samo otwarcie portu TCP nie jest uznawane za prawidłowe połączenie z falownikiem.
O ile falownik udostępnia numer seryjny, jest on używany do wykrywania duplikatów.

Opcje integracji: dane bieżące domyślnie **30 s**, ustawienia **300 s**, przerwa
między zapytaniami **200 ms**, limit odpowiedzi **3 s**. Dla wolnej bramki można
zwiększyć odstępy i timeout. Dane po utracie połączenia stają się niedostępne.

## Karta na pulpicie

Edytuj pulpit, dodaj kartę **Selfa SFH** albo wklej:

```yaml
type: custom:selfa-card
title: Selfa SFH 8.1
```

Dla kilku falowników opcjonalnie dodaj `device_id` urządzenia z rejestru HA.
Karta rozpoznaje encje po kluczach integracji, więc zmiana ich nazw w HA nie
wymaga poprawiania konfiguracji karty. Nie wymaga zewnętrznych kart ani bibliotek.

Plik karty jest udostępniany automatycznie pod
`/selfa_sfh_static/selfa-card.js?v=2.2.4` po załadowaniu integracji.
Po aktualizacji uruchom ponownie HA i odśwież stronę przez Ctrl+F5.
Animacje można wyłączyć przez `animate: false`; karta respektuje też preferencję
ograniczenia ruchu przeglądarki. Przy braku połączenia przepływy są zatrzymane.
Panele szczegółów PV1/PV2, sześć energii dziennych i tabela faz są stale widoczne;
karta jest wyłącznie do odczytu i nie wywołuje usług sterowania.
PV1 i PV2 pokazują osobno moc, napięcie i prąd z odczytów integracji.
Sieć, falownik i bateria mają równą wysokość, a ikony mieszczą się wewnątrz kafelków.
Półprzezroczyste tło dopasowuje kartę do pulpitu; opcjonalnie ustaw własny kolor CSS
`--selfa-card-background`. Pozostałe dane dzienne, fazowe i backup pozostają poniżej.

## Znaczenie odczytów i sterowania

- Adresy z dokumentacji są używane bez odejmowania 1. Nie stosujemy starej,
  niezgodnej mapy `0x0000…0x00AD` z wersji 1.0.0 tego repozytorium.
- U16/I16/U32/I32, kolejność big-endian i dzielniki pochodzą z tabeli PDF.
  `SOC` i `SOH` mają dzielnik 100; moce w kW zwykle 1000.
- Kierunek baterii pochodzi z **30256**: 0 = rozładowywanie, 1 = ładowanie.
  Ten rejestr nie określa osobnego stanu oczekiwania. Nie zgadujemy kierunku
  na podstawie znaku prądu lub mocy. Karta wyświetla „Oczekiwanie”, gdy bezwzględna
  moc baterii jest mniejsza od 0,01 kW; jest to próg wizualny, nie dodatkowy stan BMS.
- Wykres pokazuje moce sieci i baterii ze znakiem zwracanym przez falownik.
  Moc domu jest szacunkiem bilansu AC: `P_AC − eksport netto z licznika`.
  Domyślnie dodatnia moc licznika oznacza eksport; dla odwrotnej konwencji dodaj
  `grid_export_positive: false` do konfiguracji karty. Szacunek wymaga licznika
  obejmującego całą instalację; nie zastępuje dedykowanego pomiaru zużycia domu.
  Backup jest pokazany osobno i nie jest ponownie dodawany do bilansu.
- Energia PV w panelu dziennym pochodzi z **31005**. Rejestry **11018/11020**
  są nazwane energią inwertera, bo PDF opisuje je jako `Energy-today/total`.
- Limity opisane w PDF jako `N/A` z dzielnikiem 1000 pozostają ułamkami według
  tabeli, bez dopisywania niepotwierdzonej jednostki %. Ich atrybuty pokazują adres i dzielnik.
- Czasy zabezpieczeń w jednostce `Prd` pozostają w jednostce producenta,
  a zapakowane godziny harmonogramów mają atrybut `time` z formatem HH:MM.
- Temperatury BMS mają typ U16 zgodnie z tabelą; nie stosujemy nieudokumentowanego
  przesunięcia ani zmiany na typ ze znakiem.
- Dwa przełączniki zapisują wyłącznie **50006** (asymetria On-Grid) i **50007**
  (Peak Load Shifting), wartości 0/1. Po zapisie następuje odczyt potwierdzający.
  Nie ma zapisu przy dodawaniu integracji ani przy zwykłym odświeżaniu danych.
- Rejestry WO, emulacja BMS i pola zarezerwowane są pominięte. Harmonogramy,
  zabezpieczenia i pozostałe ustawienia są dostępne wyłącznie do podglądu.

## Aktualizacja z wersji 1.0.0

Zachowano domenę `selfa_sfh`, wpis połączenia i klucze istniejących pomiarów,
aby ich identyfikatory encji mogły pozostać stabilne. Parametry starego połączenia
(także stary Unit ID 1) nie są zmieniane automatycznie — popraw je przez
**Zmień konfigurację**, jeżeli dotyczą innego ustawienia niż działające ESPHome.

Stare encje `select`, `number`, przełączniki limitu eksportu / trybu off-grid oraz
usługi EMS nie są już tworzone: poprzednia implementacja używała niewłaściwej
mapy adresów. Zastępują je poprawne odczyty ustawień i dwa przełączniki z ESPHome.
Nie usuwamy ręcznie wpisów użytkownika z rejestru encji HA; stare nieużywane encje
można usunąć w ustawieniach po sprawdzeniu nowej integracji.

**Statystyki historyczne starej wersji mogą mieć błędną skalę** (zwłaszcza moc i SOC).
Nowe odczyty mają skalę z PDF; aktualizacja nie przelicza starych danych w bazie HA.

Pełna tabela protokołu nie gwarantuje, że firmware konkretnego falownika obsłuży
każdy rejestr. Instalację na fizycznym SFH trzeba zweryfikować po podłączeniu bramki.

## Testy deweloperskie

```bash
pip install 'homeassistant==2025.1.4' 'pymodbus>=3.10.0,<4.0.0' pytest pytest-asyncio ruff
python -m pytest tests -q
ruff check custom_components tests
node --check custom_components/selfa_sfh/www/selfa-card.js
```

Testy uruchamiają lokalny serwer symulujący ramki Modbus TCP oraz RTU przez TCP
z CRC. Sprawdzają dekodowanie, skalowanie, Unit ID 247, potwierdzanie zapisów,
rozłączenie / ponowne połączenie i pomijanie nieobsługiwanych rejestrów.
Nie łączą się z urządzeniami użytkownika.

## Ikona integracji

Ikona Selfa znajduje się w `custom_components/selfa_sfh/brand/` jako `icon.png` (256×256) i `icon@2x.png` (512×512), z przezroczystym tłem. Home Assistant 2026.3 lub nowszy wyświetla ją automatycznie po aktualizacji integracji i restarcie; w razie potrzeby odśwież interfejs przez Ctrl+F5. Starsze wersje HA nie obsługują lokalnych ikon `brand/`.

Źródło grafiki: [Selfa PV](https://www.selfa-pv.com/materials/icon_oferta_svg_2/icon10.svg). Zachowano oryginalny kształt i kolor.


## Motyw karty Selfa

Od wersji 2.2.1 `type: custom:selfa-card` automatycznie korzysta z kolorów aktywnego motywu Home Assistant: tła, tekstu, opisów, obramowań, kafelków i kolorów energii. Przełączenie jasnego/ciemnego motywu działa na już otwartej karcie. Karta zachowuje delikatnie przezroczyste tło. YAML karty nie wymaga zmian.

Opcjonalne zmienne motywu `selfa-card-background` i `selfa-node-background` pozwalają nadpisać tła. Wpisanie stałego koloru w tych zmiennych lub przez `card_mod` ma pierwszeństwo przed automatycznym tłem motywu.

Po aktualizacji integracji uruchom ponownie HA, aby zarejestrował zasób karty z nową wersją; potem odśwież panel.


### Wersja mini — sam schemat

```yaml
type: custom:selfa-card
mini: true
```

Wariant mini ma zwarty układ z niskim paskiem domu na dole, mniejszymi odstępami i półprzezroczystymi powierzchniami. Kolory i obramowania dziedziczy z motywu Home Assistant (jasnego i ciemnego); zachowuje nadpisania `selfa-card-background` i `selfa-node-background`. Pokazuje dwa stringi PV, łączną moc i dzisiejszą energię PV, sieć, falownik, baterię oraz dom. Ukrywa nagłówek, pasek SOC i wszystkie informacje pod schematem (dodatkowe odczyty baterii, energię dzienną, tabelę faz oraz backup/EPS). Stan połączenia pozostaje w kafelku falownika. Zachowuje aktywny motyw i konfigurację `device_id`, `animate`, `grid_export_positive`. Domyślny wariant pełny pozostaje dostępny bez `mini: true`. Moc domu jest szacowana z bilansu AC również w wersji mini.

Po aktualizacji do 2.4.0 uruchom ponownie Home Assistant i odśwież pulpit (Ctrl+F5).


## Sterowanie i harmonogram — 2.3.0

Dodano encje select, number i time oraz rozszerzone przełączniki i przyciski.
Tryb pracy, UPS, progi SOC i 6 okresów baterii można ustawiać w HA.
Zapisy mocy wymagają podania limitu instalacji w opcjach integracji;
ustawienia serwisowe i wybór EMS są domyślnie wyłączone.
Wybór EMS nie zastępuje zewnętrznego sterownika EMS.
[Pełny opis, zasady zapisu i ograniczenia](docs/CONTROLS.md).

## Automatyka G12w w wersji 2.4.0

Tryb pracy rozpoznaje ToU (rejestr 50000, 0x0400 zaobserwowane na SFH 8.1).
Oddzielny przełącznik **Automatyka G12w** jest domyślnie wyłączony.
Przed włączeniem zapisz ustawienia i sprawdź pod nadzorem, czy po ręcznym
przejściu z ToU na ogólny i z powrotem w HA falownik zachowuje wszystkie
przedziały oraz limity w aplikacji SELFA. Zapisy testowano w symulacji.

- Od 22:00 czasu polskiego wybór zależy od następnego dnia. W dni robocze
  działa ToU, w soboty, niedziele i polskie święta ustawowe tryb ogólny.
  Kalendarz nie uwzględnia jednorazowych zmian ustawowych.
- HA pamięta włączenie po restarcie i sprawdza tryb co minutę. Zapisuje
  tylko zmianę trybu i potwierdza ją odczytem. Nie zapisuje progów SOC,
  ustawień UPS, prądu ani przedziałów czasowych.
- Wyłącz przełącznik przed ręczną zmianą. Zatrzymanie HA lub automatyki
  pozostawia ostatni tryb. Wykrycie innego trybu wyłącza automatykę.
- Atrybuty register_50000, mode, target i status pokazują odczyt, tryb,
  cel i wynik kontroli. waiting oznacza oczekiwanie na dane, error błąd
  komunikacji lub potwierdzenia, blocked tryb poza obsługiwanym zakresem.

## Prognoza i samouczenie w wersji 2.5.0

Po aktualizacji uruchom ponownie HA. Na urządzeniu Selfa SFH znajdziesz trzy przełączniki.

- **Samouczenie** działa domyślnie. Zatrzymanie wstrzymuje zbieranie nowych próbek. Historia ostatnich 14 dni i ustawienia pozostają lokalnie w HA.
- **Automatyka pogodowa** domyślnie wyłączona. Włącz po sprawdzeniu sumy prognoz. Wymaga dwóch osobnych zestawów Forecast.Solar w kWh. Odczytywane są sensor.energy_production_today, sensor.energy_production_tomorrow i sensor.energy_production_today_remaining oraz ich odpowiedniki z końcówką _2. Każdy zestaw powinien obejmować inną część instalacji. Brak lub nieprawidłowa jednostka jednego składnika blokuje daną sumę.
- **Tryb obserwacji** domyślnie włączony. Wyłączenie ukrywa zalecenia. Moduł pogodowy nigdy nie zapisuje ustawień falownika. Dotychczasowy przełącznik G12w działa niezależnie.

Model pobiera pierwsze wskazania liczników 31114 (31106 w trybie BACKUP) i 31112 w ciągu pierwszych pięciu minut każdej godziny czasu polskiego. Pierwszy pełny dzień pojawia się po dwóch kolejnych północach. Doby z brakującymi granicami godzin, spadkiem lub brakiem przyrostu licznika zużycia są pomijane. Zmiana czasu wiosną pomija dobę, jesienią powtórzona godzina jest łączona. Średnie 7 i 14 dni obejmują dostępne pełne doby. Profil godzinowy ma osobne warianty dla dni roboczych i wolnych. Ostatnie siedem dni ma wagę 70%, wcześniejsze siedem 30%. Przy jednej dostępnej grupie używana jest jej średnia, przy braku danych 20 kWh równomiernie na dobę.

Prognoza na następny dzień jest zapamiętywana między 21:55 a 22:00. Po co najmniej trzech pełnych parach z prognozą od 1 kWh korekta to iloraz sum produkcji i prognoz ograniczony do 50–150%. Atrybuty decyzji pokazują liczbę par i profil na jutro.

Zalecenia orientacyjne są dostosowane do 10,66 kWh, rezerwy odczytanej z falownika i szacowanej sprawności rozładowania 95%. Rano 06–13 model uwzględnia do 45% skorygowanej prognozy dobowej, maksymalnie zużycie 09–13. Po południu 15–22 uwzględnia do 40% skorygowanej pozostałej produkcji, maksymalnie zużycie 15–18. To przybliżenia dla dwóch połaci bliskich południu. Nocny cel dotyczy następnego poranka, do 06:00 bieżącego dnia. Cel popołudniowy jest dostępny od 12:00 do 15:00. W dzień wolny rekomendacja dla tej doby równa się aktualnemu SOC. Zalecenia nie uwzględniają ograniczeń mocy ładowania. Prognozy nigdy nie wymuszają rozładowania.

## Wykresy 2.5.1

Po aktualizacji uruchom ponownie Home Assistant. Na pulpicie wybierz Edytuj → Dodaj kartę → Ręcznie i wklej [Selfa-wykresy.yaml](Selfa-wykresy.yaml). Karta korzysta z ośmiu sensorów selfa_chart_* i standardowych kart HA. Przy kilku falownikach lub konflikcie nazw sprawdź identyfikatory encji. Historia wymaga rejestracji encji w Recorder. Statystyki przyrastają od instalacji, pierwsza doba będzie niepełna.

Dodatnia moc sieci oznacza pobór, dodatnia moc baterii ładowanie. W trybie standardowym moc domu to bilans AC przy założeniu dodatniego eksportu licznika. Domyślne stawki zmienne brutto G12w to 1,299 i 0,649 zł/kWh, przykładowe dane z listopada 2026. Stałe HIGH, LOW i EXPORT_SIGN w chart_data.py są wspólne dla instalacji. Sprawdź zgodność z taryfą i kierunkiem licznika. Aktualizacja zastępuje lokalne modyfikacje.

Wykres dzienny pokazuje zmianę sumy szacowanych oszczędności całej instalacji. Dla kolejnych próbek różnicę przyrostów liczników zużycia domu i poboru z sieci mnożymy przez stawkę w połowie okresu. Ładowanie z sieci może dać ujemny wynik. Obliczenia pomijają rozliczenie sald godzinowych, sprzedaż, depozyt, opłaty stałe, amortyzację oraz zmianę zapasu baterii. Reset, duży skok lub przerwa ponad 10 minut powoduje pominięcie okresu. Atrybut pominiete_okresy pokazuje liczbę takich zdarzeń.

## Cały dom na wyjściu BACKUP • 2.5.2

Po aktualizacji uruchom ponownie HA. Tylko jeśli cały dom korzysta z wyjścia BACKUP, otwórz Ustawienia → Urządzenia i usługi → Selfa SFH → Konfiguruj, zaznacz **Cały dom na wyjściu BACKUP** i zapisz. Opcja domyślnie wyłączona.

- Wykres mocy domu korzysta z 30230, samouczenie i koszt bazowy z 31106. Przy braku danych nie następuje zamiana na LOAD. Do odczytu dobowego użyj sensora energii Backup 31002. Surowe sensory i karta mini pozostają bez zmian.
- Każde źródło ma osobną historię modelu, przełączniki planera i liczniki finansowe. Po pierwszym włączeniu BACKUP sprawdź przełączniki. Liczniki startują od zera, wcześniejsze punkty HA pozostają na wykresie. Pomiń dzień zmiany przy porównaniach. Automatyka G12w jest niezależna.
- Wykres baterii pokazuje rozładowanie jako moc ujemną dla kodu 0, ładowanie jako dodatnią dla kodu 1. Planer wymaga aktywnej ochrony SOC on-grid i używa progu 52503.
- Limity okresów poza zakresem 0–100% są niedostępne w encjach sterujących. Sensory rejestrów pozostają dostępne do diagnostyki. Mapowanie parametrów harmonogramu nadal wymaga potwierdzenia. Przy rozbieżnościach edytuj okresy w aplikacji SELFA.

## 2.6.5 – diagnostyka trybu pracy

Dodatkowe sprawdzanie rejestru 50000 odbywa się co 30 s. Integracja pomija je przy zajętej magistrali, po nieudanym cyklu lub gdy od ostatniego poprawnego odczytu trybu upłynęło mniej niż 25 s. Zmiana z panelu może być widoczna z opóźnieniem. Kontrola G12w i potwierdzanie zapisów nadal wymagają odczytu z urządzenia.

Na encji błędów odczytu Modbus znajdziesz liczniki z 24 godzin i osobną sekcję since_start od załadowania integracji. mode_50000 rozróżnia regular (cykl podstawowy), extra (dodatkowy odczyt) i control (sterowanie, w tym G12w i potwierdzenia). Liczniki źródeł zaczynają się po aktualizacji. skipped_fresh zlicza pominięcia ze względu na świeży odczyt. last_50000 pokazuje ostatni błąd oraz czas odpowiedzi udanej próby w ms, bez oczekiwania na dostęp do magistrali. Czas dotyczy całego zapytania obejmującego ten rejestr.

Na encji pomiaru nocnego atrybut audit_capacity_kwh pokazuje pojemność ustawioną do wyceny, cost_reason wyjaśnia dostępność szacunku. Zmiana pojemności nie przelicza historii.
