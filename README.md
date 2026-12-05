#  OmniPost & SmartShelf AI  Inteligentna Półka Biurowa i Wielokanałowy System Powiadomień

Kompletny system inteligentnej półki biurowej (**SmartShelf AI**) łączący wizyjny monitoring przegródek z automatyczną, dwukierunkową komunikacją wielokanałową (**E-mail SMTP/IMAP, Telegram, WhatsApp**), syntezatorem **Głosu AI (TTS)**, **Stanowiskiem Urzędnika**, samodzielną aplikacją desktopową dla Windows (**`OmniPost_Pracownik.exe`**) oraz **Furtką Diagnostyczną Technika**.

---

##  Wymagania wstępne

* **Docker Desktop** z włączonym backendem WSL 2 (Windows) lub Docker Engine (Linux/macOS)
* **Git** (do klonowania repozytorium)
* *(Opcjonalnie, tylko do budowy lokalnego pliku `.exe` na Windows)*: **Python 3.10+**

---

##  Instalacja i uruchomienie (krok po kroku)

### Krok 1: Sklonuj repozytorium
```bash
git clone -b feature/omnipost-portal https://github.com/Jakub317/Projekt-AI.git
cd Projekt-AI
```

### Krok 2: Utwórz plik konfiguracyjny `.env` (UTF-8)
```powershell
Copy-Item .env.example .env
```

### Krok 3: Zbuduj i uruchom kontenery
```bash
docker compose up -d --build
```
System automatycznie zbuduje obraz Django, uruchomi bazę danych MariaDB, wykona migracje i wystartuje serwer pod adresem **`http://localhost:8000/omnipost-portal/office/cockpit/`**.

---

##  Główne moduły i adresy w portalu

| Moduł | Adres URL | Przeznaczenie |
| :--- | :--- | :--- |
| ** Pulpit Operatora** | `/omnipost-portal/office/cockpit/` | Podgląd kamery na żywo, kalibracja regałów, wycinanie stref przegródek i zapis klatki bazowej. |
| ** Stanowisko Urzędnika** | `/omnipost-portal/office/staff-desk/` | Rejestracja dokumentów z opisem i terminem odbioru, sygnalizacja świetlna na żywo oraz podgląd korespondencji. |
| ** Komunikacja & Głos AI** | `/omnipost-portal/office/comm-settings/` | Konfiguracja SMTP/IMAP, Telegrama, WhatsAppa, lektora AI (próbka głosu, szybkość, głośność) oraz kanałów odbiorców. |
| ** Check-in Technika** | `/omnipost-portal/office/tech-check/` | Furtka diagnostyczna: audyt bazy danych, świeżości klatek kamery, kodów HTTP wszystkich widoków/API oraz logów. |
| ** Pobierz program `.exe`** | `/omnipost-portal/office/download/staff-client/` | Pobranie przenośnego asystenta biura **`OmniPost_Pracownik.exe`** na komputery pracowników w sieci lokalnej. |
| ** Kamera / Symulator** | `/omnipost-portal/office/mobile-cam/` | Strumieniowanie obrazu z telefonu lub kamery stanowiskowej do silnika wizyjnego. |

---

##  Sygnalizacja świetlna i cykl życia dokumentu

Każdy dokument zarejestrowany na **Stanowisku Urzędnika** lub w aplikacji desktopowej przechodzi automatyczny cykl kontrolowany przez kamerę AI i system powiadomień:

1. ** Żółte światło (`registered` / `notified`)**  Urzędnik zarejestrował dokument i wysłał powiadomienie do adresata; system oczekuje na potwierdzenie fizycznej obecności pisma przez kamerę.
2. ** Zielone światło (`confirmed_on_shelf`)**  Kamera AI wykryła nowy obiekt w przegródce adresata i automatycznie potwierdziła umieszczenie dokumentu na półce.
3. ** Fioletowe światło (`replied`)**  Adresat odpowiedział na powiadomienie (przez E-mail, Telegram lub WhatsApp z zachowaniem identyfikatora sprawy `[OMNIPOST #ID]`).
4. ** Niebieskie światło (`picked_up`)**  Dokument został odebrany z półki (wykryte automatycznie przez kamerę po opróżnieniu przegródki lub zatwierdzone przyciskiem przez urzędnika).

---

##  Wielokanałowa Komunikacja i Głos AI (TTS)

* **Poczta E-mail (SMTP + IMAP):** Automatyczna wysyłka powiadomień oraz cykliczny lub ręczny odbiór odpowiedzi zwrotnych (`UNSEEN`) dopasowywanych po znaczniku `[OMNIPOST #ID]`.
* **Telegram Bot API:** Wysyłka wiadomości przez `sendMessage` oraz odbiór odpowiedzi przez polling `getUpdates` lub webhook `/omnipost-portal/office/api/comm/webhook/telegram/`.
* **WhatsApp Business Cloud API:** Wysyłka komunikatów oraz odbiór odpowiedzi przez webhook `/omnipost-portal/office/api/comm/webhook/whatsapp/`.
* **Głos AI (TTS):** Obsługa silników **Microsoft Edge Neural TTS** (`pl-PL-ZofiaNeural`, `pl-PL-MarekNeural`), **OpenAI TTS** oraz lokalnego syntezatora **Windows SAPI5 (Offline)** z regulacją tempa (`0.5x2.0x`) i głośności (`0100%`).

---

##  Aplikacja desktopowa dla pracowników (`staff_client/`)

Lekki program okienkowy dla systemu Windows działający w zasobniku systemowym (System Tray), komunikujący się z serwerem głównym przez REST API (`/omnipost-portal/office/api/staff/...`):

* **Budowa pliku `.exe` (jednorazowo na Windows):**
  ```powershell
  powershell -ExecutionPolicy Bypass -File staff_client\build_exe.ps1
  ```
* Gotowy plik **`OmniPost_Pracownik.exe`** można dystrybuować bezpośrednio z portalu WWW poprzez przycisk ** Pobierz .exe** lub skopiować na komputery pracowników w sieci LAN (adres serwera ustawia się w zakładce *Ustawienia łączności i dźwięku*).

---

##  Dostępność WCAG AA/AAA i wbudowany samouczek

* **5 motywów kolorystycznych:** ** Nocny**, ** Dzienny**, ** Hawajski**, ** Afrykański** oraz ** Wysoki Kontrast (WCAG AAA)**  przełączane w nagłówku każdej strony oraz w aplikacji `.exe`.
* **Skalowanie typografii:** Przyciski **`A-` / `A` / `A+`** w górnym pasku nawigacji.
* **Kontekstowa pomoc:** Przycisk ** Co mam zrobić?** wyświetla instrukcję krok po kroku dopasowaną do bieżącej zakładki wraz z odczytem głosowym AI.

---

##  Furtka Technika i Diagnostyka (`Check-in`)

* **Panel WWW:** `/omnipost-portal/office/tech-check/` (oraz eksport JSON: `/omnipost-portal/office/api/tech-check/`).
* **Szybki check-in z terminala:**
  ```powershell
  docker exec omnipost_web python manage.py shell -c "from office.tech_diag import run_full_diagnostics; import pprint; pprint.pprint(run_full_diagnostics()['summary'])"
  ```

---

##  Kierunek dalszego rozwoju (koncepcja)

* **Stereoskopowy monitoring 3D (Dual-Camera / RGB-D):** Rozszerzenie detekcji 2D o pomiar wysokości stosu dokumentów w milimetrach nad dnem przegródki, eliminację fałszywych alarmów od cieni oraz detekcję przesłoniętych przesyłek.

---

##  Audyt jakości, spójności kodu i diagnostyka systemu

W repozytorium znajduje się automatyczny skrypt kontrolny **`scripts/audit_omnipost.py`**, który w kilka sekund weryfikuje spójność całego projektu (bez ingerencji w dane produkcyjne).

### Jak uruchomić pełny test kontrolny?
```powershell
docker exec omnipost_web python /app/scripts/audit_omnipost.py
```

### Co sprawdza audytor `scripts/audit_omnipost.py`?
1. **Składnię i kodowanie plików `.py`**  wykrywa błędy składni, ukryte nagłówki UTF-8 BOM (`\ufeff`) oraz zduplikowane klasy i funkcje.
2. **Spójność modeli i migracji bazy danych**  uruchamia `makemigrations --check --dry-run` i potwierdza pełną synchronizację schematu MariaDB.
3. **Szablony HTML i skrypty JS**  wykrywa powtórzone identyfikatory `id="..."` mogące powodować konflikty w przeglądarce.
4. **Testy End-to-End (HTTP 200) wszystkich kluczowych podstron i API**:
   - `/`  Wizytówka główna z animowanym cyklem semafora
   - `/omnipost-portal/office/`  Panel demonstracyjny i podgląd detekcji
   - `/omnipost-portal/office/cockpit/`  Pulpit Operatora (Kamera AI i kalibracja stref)
   - `/omnipost-portal/office/staff-desk/`  Stanowisko Urzędnika (Rejestracja spraw, Semafor, Głos AI)
   - `/omnipost-portal/office/comm-settings/`  Wielokanałowa Komunikacja (SMTP/IMAP, Telegram, WhatsApp), Lektor AI (`edge-tts`: Zofia / Marek) oraz edytor wersji komunikatów
   - `/omnipost-portal/office/tech-check/`  Furtka diagnostyczna technika (Check-in sprzętu)
   - `/omnipost-portal/office/download/staff-client/`  Pobieranie klienta desktopowego Windows (`OmniPost_Pracownik.exe`)
   - `/omnipost-portal/office/api/staff/state/`  Główne API stanu spraw i komunikatów głosowych

### Szybka diagnostyka kontenera (gdy strona nie odpowiada)
```powershell
docker ps -a
docker logs --tail 40 omnipost_web
docker exec omnipost_web python manage.py check
```
