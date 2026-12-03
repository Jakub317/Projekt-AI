# Szukajmy się (OptiFind) - Aplikacja do koordynacji zespołu w terenie

Projekt mobilny tworzony w ramach pracy zespołowej. Aplikacja ma na celu ułatwienie komunikacji i zarządzania grupą osób w trudnych warunkach terenowych (np. akcje poszukiwawcze, wycieczki).

---

## Zrealizowane funkcje (Branch: mobile_project_krzysztof)

### Architektura i model danych
- [x] Struktura projektu: pakiety, zależności Gradle, katalogi (model, data, sensor, service)
- [x] Model danych: Participant, Role, Team, Command, CommandResponse, FixedPoint, GeoPosition
- [x] Repozytorium uczestników: ParticipantRepository + InMemoryParticipantRepository (CRUD + filtrowanie po zespole)

### Zarządzanie zespołem
- [x] TeamManager: tworzenie zespołu, dołączanie uczestników, awans na zastępcę, przekazywanie dowodzenia, zmiana roli
- [x] CommandService: wysyłanie poleceń (walidacja roli dowódcy/zastępcy), rejestracja odpowiedzi, ustawianie punktu spotkania

### Czujniki i stan urządzenia
- [x] GpsSource: odczyt lokalizacji przez LocationManager (GPS + network provider)
- [x] BatterySource: odczyt poziomu baterii przez BatteryManager
- [x] NetworkSignalSource: siła sygnału WiFi (RSSI) + fallback ConnectivityManager
- [x] DeviceStateProvider: agregacja baterii i stanu łącza -> ConnectionState
- [x] LocationService: polling pozycji co 2 s + PositionListener
- [x] GeoPosition.distanceTo(): odległość haversine w metrach

### Ekran i biometria
- [x] Ekran startowy: MainActivity z informacją o statusie użytkownika
- [x] Weryfikacja lidera (biometria): integracja z BiometricPrompt - lider potwierdza tożsamość odciskiem palca

### Testy
- [x] 29 testów jednostkowych (JUnit 4.13.2), 0 błędów:
  - InMemoryParticipantRepositoryTest (7)
  - TeamManagerTest (11)
  - CommandServiceTest (10)
  - ExampleUnitTest (1, szablon)

---

## W trakcie realizacji (Roadmap)

- [ ] SyncService - synchronizacja stanu między urządzeniami (wymaga decyzji o protokole: MQTT / REST / WebSocket / BLE / WiFi Direct)
- [ ] MapPresenter - nanoszenie uczestników i punktów stałych na mapę (osmdroid), okrąg widzialności, dobór ikon
- [ ] Pozostałe sensory - akcelerometr, barometr, kompas, żyroskop (obecnie stuby)
- [ ] Podłączenie do UI - MainActivity z realnymi danymi (bateria, łącze, pozycja, polecenia)
- [ ] Runtime permissions - request ACCESS_FINE_LOCATION przy starcie
- [ ] Testy Robolectric - dla klas wymagających Context (DeviceStateProvider, LocationService)

---

## Architektura

app/src/main/java/com/szukajmysie/
- MainActivity.java - ekran główny (mapa, biometria)
- TeamListActivity.java - lista zespołów
- model/ - klasy danych (POJO + enumy): Participant, Team, Role, Command, CommandResponse, CommandType, ResponseType, FixedPoint, FixedPointType, GeoPosition, Resource, ResourceType, ConnectionState
- data/ - repozytoria: ParticipantRepository (interfejs), InMemoryParticipantRepository
- sensor/ - źródła danych z czujników: SensorSource (interfejs), SensorReading, SensorRegistry, GpsSource, BatterySource, NetworkSignalSource, AccelerometerSource, BarometerSource, CompassSource, GyroscopeSource, BiometricAuthSource
- service/ - logika biznesowa: TeamManager, CommandService, LocationService, DeviceStateProvider, SyncService (stub), MapPresenter (stub)

---

## Stack technologiczny

| Warstwa | Technologia |
|---|---|
| Język | Java 11 |
| Platforma | Android (minSdk 24, targetSdk 37) |
| Build | Gradle 9.6.0 (Kotlin DSL) |
| Mapa | osmdroid 6.1.20 |
| Biometria | androidx.biometric |
| Testy | JUnit 4.13.2 |
| Inne | androidx.preference, AppCompat, Material |

---

## Testy

Uruchomienie testów jednostkowych:

Windows (PowerShell):