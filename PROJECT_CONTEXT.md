#  OmniPost: Project Context & Roadmap

## 1. High-Level Goal
Budowa uniwersalnego systemu komunikacji lidera z uczestnikami/pracownikami w czasie rzeczywistym (Smart Shelf / Logistics). System obsługuje zarządzanie scenariuszami akcji, detekcję AI (YOLO/Gemini) oraz komunikację z urządzeniami mobilnymi (Android/Symulatory Python).

## 2. Tech Stack
* **Backend:** Django 4.2, Django REST Framework (DRF), MariaDB.
* **Environment:** Docker Compose (WSL2/Windows).
* **AI/ML:** Google Gemini API (OCR, analiza kontekstowa), YOLO (detekcja obiektów/ruchu).
* **Frontend:** Django Templates (HTML/CSS/JS), Canvas API dla kokpitu operatora.

## 3. Current Architecture (Refactored)
* `office/api.py`: Wszystkie endpointy JSON/API (18+ funkcji).
* `office/views.py`: Tylko widoki HTML (renderowanie stron).
* `office/urls.py`: Jawne importy modułów `views` i `api`.
* `office/models.py`: Rozszerzone o modele dla urządzeń i sesji.
* `office/services/`: Szkielet dla przyszłych usług biznesowych.

## 4.  Achieved Milestones
- [x] **Refactoring Codebase:** Wyodrębnienie API, usunięcie martwego kodu (`detection_fix.py`).
- [x] **Device Management:** Model `CameraDevice` z tokenami UUID, statusem online i przypisaniem do półek.
- [x] **Smart Sessions:** Model `ExaminationSession` grupujący klatki z jednego zdarzenia (eliminacja błędów pojedynczych zdjęć).
- [x] **Localization:** Model `NotificationTemplate` z obsługą wielu języków (PL/EN/DE).
- [x] **Infrastructure:** Instalacja DRF, migracje bazy danych, konfiguracja Admin Panelu.
- [x] **Trigger Endpoint:** `api_trigger_examination` gotowy do przyjmowania sygnałów z zewnętrznych urządzeń.

## 5.  In Progress / Missing Features
- [ ] **Activity Trigger Logic:** Automatyczne wykrywanie ruchu/człowieka (YOLO) jako wyzwalacz sesji.
- [ ] **Frame Processing Pipeline:** Logika "Stop-klatki"  pobieranie serii 3-5 klatek i wybór najlepszej jakościowo.
- [ ] **Greek Scenario (OCR):** Integracja Gemini do odczytu etykiet i detekcji przesyłek poza strefami (`RecipientZone`).
- [ ] **Multi-Camera Support:** Dynamiczne przełączanie widoku w kokpicie między różnymi urządzeniami `CameraDevice`.
- [ ] **Operator Notifications:** System powiadomień oparty na `NotificationTemplate` (np. alert o bałaganie).
- [ ] **Python Simulator:** Osobny skrypt symulujący telefon (wysyłanie heartbeatów i fake'owych obrazów).

## 6.  Important Notes for AI Agents
* **Bind Mounts:** Zmiany w kontenerze `/app` są widoczne na hoście Windows (`C:\Users\HP\omnipost-test`).
* **Encoding:** Pliki muszą być zapisywane w UTF-8 bez BOM (uwaga na `sed` i PowerShell).
* **API Style:** Nowe endpointy powinny używać DRF (`@api_view`), stare mogą zostać przy `JsonResponse` do czasu pełnej migracji.
* **Testing:** Przed commitowaniem zmian w `models.py` zawsze uruchamiaj `makemigrations` i `migrate`.

🚀 Phase 2: Production Features & Client Ecosystem
1. Intelligent Operator Cockpit (AR & Calibration)
Interactive ROI Selection: Operator musi mieć możliwość ręcznego zaznaczania na żywym obrazie z kamery obszarów półek (Region of Interest).︎ System nie może działać na całym kadrze,⁭ jeśli kamera widzi też otoczenie biura.︆
Augmented Reality (AR) Overlay: Na ekranie operatora,‪ po nałożeniu stref,︍ powinny wyświetlać się etykiety informujące o zawartości każdej półki (np. "Półka A3: 3 przesyłki, termin odbioru: Jutro").
Manual Trigger & Status Dashboard: Panel musi pokazywać stan urządzeń (Online/Offline/Bateria) i pozwalać na ręczne wyzwolenie sesji egzaminacyjnej dla konkretnej strefy.⁠
2. Client-Side Registry Module ("Mini-Klon")
Aby uniknąć błędów typu "oznaczenie przesyłki jako nieodebranej",︂ gdy klient faktycznie ją przygotował:
External Client Portal: Lekka aplikacja/webapp dla punktów klienckich (sieci sklepów, firm kurierskich).
Pre-Notification System: Klienci rejestrują przygotowane przesyłki w bazie centralnej przed ich fizycznym dostarczeniem na halę.⁣ System zna więc "oczekiwany stan" i nie generuje fałszywych alertów.⁠
Deadline Management: Integracja terminów odbioru z systemem powiadomień.⁠
3. Advanced Notification & Communication Hub
Centralny punkt zarządzania komunikacją wychodzącą i przychodzącą:
Multi-Channel Support: Konfiguracja dostawców: SMS (Twilio/SMSAPI), Messengers (WhatsApp Business API,​ Telegram Bot), Email.
Two-Way Communication: System musi nie tylko wysyłać wezwania,︅ ale też odbierać i parsować odpowiedzi pracowników/klientów (np. "Będę za 15 min" lub "Anuluj przesyłkę").
AI Voice Assistant: Integracja z TTS (Text-to-Speech) i STT (Speech-to-Text) dla powiadomień głosowych.⁣ Możliwość ustawienia "głosu AI" w panelu admina.​
Admin Editor: Zaawansowany edytor szablonów powiadomień z podglądem miniatur MMS i dynamicznymi polami (np. {recipient_name},⁮ {deadline_date}).⁮
4. Production-Grade Reliability
Image Quality Gate: Automatyczna ocena ostrości i jasności klatek przed wysłaniem do AI (OpenCV). Odrzucanie "śmieciowych" zdjęć.
Secure API: Pełna autoryzacja tokenowa dla wszystkich endpointów mobilnych i zewnętrznych.⁪
Health Monitoring: Automatyczne wykrywanie awarii kamer i brakujących heartbeatów.⁭
