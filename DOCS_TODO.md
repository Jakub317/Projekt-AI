#  BLUEPRINT DOKUMENTACJI SYSTEMU OMNIPOST & SMARTSHELF AI
**STATUS:** `ZAKTUALIZOWANO README.md (WERSJA PO WDROŻENIU MODUŁÓW KOMUNIKACJI, STANOWISKA URZĘDNIKA, .EXE I CHECK-IN TECHNIKA)`  
**Data utworzenia notatki:** 2026-12-05

> **INSTRUKCJA DLA ASYSTENTA AI / DEVELOPERA:**  
> Podczas przeglądania repozytorium lub aktualizacji `README.md` pamiętaj, że poniższe moduły zostały już wdrożone w kodzie i wymagają opisania w finalnej dokumentacji (instrukcji administratora, instrukcji urzędnika oraz dokumentacji API) po zakończeniu testów terenowych w biurze.

---

## 1. Zaimplementowane moduły do ujęcia w finalnej dokumentacji

### A. Modele bazy danych (`office/models.py`)
* `CommunicationSettings` (singleton `pk=1`): konfiguracja SMTP (wysyłka), IMAP (odbiór odpowiedzi), Telegram Bot API, WhatsApp Business Cloud API oraz Głosu AI (TTS: `edge_tts`, `offline`, `openai`, lektor, szybkość, głośność).
* `Recipient` (rozszerzenie): nowe pola `telegram_chat_id`, `whatsapp_number` oraz kanały `email`, `telegram`, `whatsapp`, `all`.
* `DocumentDispatch`: rejestr dokumentów wkładanych na półkę (`recipient`, `zone`, `title`, `notes`, `due_at`, `status` z cyklem życia: `registered` -> `confirmed_on_shelf` -> `notified` -> `replied` -> `picked_up`, tag sprawy `[OMNIPOST #ID]`).
* `DispatchMessage`: historia wiadomości wychodzących (`outbound`) i odpowiedzi przychodzących (`inbound`) dla każdej sprawy.

### B. Silnik Wielokanałowej Komunikacji (`office/comm_service.py`)
* `CommunicationRouter`:
  * Wysyłka powiadomień przez E-mail (SMTP), Telegram (`sendMessage`) i WhatsApp Cloud API z identyfikatorem `[OMNIPOST #ID]`.
  * Dwukierunkowy odbiór odpowiedzi: polling skrzynki IMAP (`UNSEEN`), polling/webhook Telegrama (`getUpdates` + `/api/comm/webhook/telegram/`), webhook WhatsApp (`/api/comm/webhook/whatsapp/`).

### C. Widoki WWW, Sygnalizacja Świetlna i REST API (`office/comm_views.py`, `office/api.py`, `office/urls.py`)
* **Stanowisko Urzędnika (`/omnipost-portal/office/staff-desk/`):** formularz rejestracji pism z opisem i terminem odbioru, sygnalizacja świetlna na żywo (** Wysłano / Czeka na skan** -> ** Kamera potwierdziła na półce** -> ** Odebrane** / ** Odpowiedź adresata**), podgląd korespondencji i powiadomienia głosowe AI.
* **Panel Komunikacji & Głosu AI (`/omnipost-portal/office/comm-settings/`):** formularze SMTP/IMAP, Telegram, WhatsApp z przyciskami *Wyślij test*, konfigurator lektora AI z suwakami i przyciskiem *Odsłuchaj próbkę głosu*, edycja kanałów odbiorców.
* **Automatyczna integracja z kamerą AI (`office/api.py` -> `api_cockpit_tick`):** wykrycie obiektu w przegródce przełącza sprawę na `confirmed_on_shelf` (), a opróżnienie strefy na `picked_up` ().
* **REST API dla aplikacji klienckiej:** `/api/staff/state/`, `/api/staff/dispatch/`, `/api/staff/dispatch/<id>/action/`, `/api/staff/sync/`, `/download/staff-client/`.

### D. System Wyglądu, Dostępności WCAG i Pomocy (`office/static/office/omnipost_theme.css`, `omnipost_theme.js`)
* Ujednolicona nawigacja główna we wszystkich widokach roboczych (z pominięciem `landing.html`, `demo.html`, `mobile_cam.html`).
* 5 motywów kolorystycznych zgodnych z normami dostępności WCAG AA/AAA: **Nocny**, **Dzienny**, **Hawajski**, **Afrykański**, **Wysoki Kontrast** + skalowanie czcionki (`A-` / `A` / `A+`).
* Kontekstowy samouczek ** Co mam zrobić?** z odczytem głosowym AI.

### E. Aplikacja Desktopowa dla Pracowników Biura (`staff_client/`)
* `staff_client/staff_tray_client.py` oraz `staff_client/build_exe.ps1` -> generuje przenośny plik `OmniPost_Pracownik.exe` (serwowany także z `/omnipost-portal/office/download/staff-client/`).
* Działa w zasobniku systemowym Windows, posiada zakładkę ustawień łączności, sygnalizację ///, 5 motywów oraz lokalny syntezator Głosu AI.

---

## 2. Check-lista do wykonania po testach terenowych w biurze
- [x] Zebrać uwagi z pracy na żywo (kamera, czułość świateł //, odbiór IMAP/Telegram, aplikacja `.exe` na stanowiskach).
- [x] Wprowadzić ewentualne poprawki po testach.
- [x] Zaktualizować główny plik `README.md` oraz wygenerować finalną instrukcję obsługi dla pracowników biura i administratora.
- [x] Zaktualizować scenariusz w `_local_demo_studio/make_demo_video.py` i nagrać finalny film instruktażowy.

### F. Furtka Technika i Diagnostyka Systemu (office/tech_diag.py, /omnipost-portal/office/tech-check/)
* Automatyczny Check-in bazy danych, świeżości klatek kamery AI, audyt kodów HTTP wszystkich widoków/API oraz podgląd logów i eksport JSON.

