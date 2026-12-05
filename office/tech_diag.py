import os
import sys
import time
import traceback
from django.conf import settings
from django.db import connection
from django.test import Client
from django.utils import timezone

from .models import (
    CameraDevice,
    CommunicationSettings,
    DispatchMessage,
    DocumentDispatch,
    Recipient,
    RecipientZone,
    Shelf,
)


def run_full_diagnostics() -> dict:
    checks = []
    started = time.time()

    # 1. Baza danych i modele
    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
        counts = {
            "shelves": Shelf.objects.count(),
            "cameras": CameraDevice.objects.count(),
            "recipients": Recipient.objects.count(),
            "zones": RecipientZone.objects.count(),
            "dispatches": DocumentDispatch.objects.count(),
            "messages": DispatchMessage.objects.count(),
        }
        checks.append({
            "category": "Baza danych",
            "name": "Połączenie SQL i tabele modeli",
            "status": "ok",
            "detail": f"OK  Półki: {counts['shelves']}, Kamery: {counts['cameras']}, Adresaci: {counts['recipients']}, Strefy: {counts['zones']}, Sprawy: {counts['dispatches']}",
        })
    except Exception as exc:
        checks.append({"category": "Baza danych", "name": "Połączenie SQL", "status": "err", "detail": str(exc)})

    # 2. Stan kamery i klatek na żywo
    cam = CameraDevice.objects.first()
    raw_cam_path = "/app/media/latest_cam.jpg"
    if cam and os.path.exists(raw_cam_path):
        age = round(time.time() - os.path.getmtime(raw_cam_path), 1)
        st = "ok" if age < 30 else ("warn" if age < 300 else "err")
        checks.append({
            "category": "Kamera AI",
            "name": f"Klatka na żywo ({cam.name})",
            "status": st,
            "detail": f"Ostatnia klatka {age}s temu ({'aktywna' if age < 30 else 'stara klatka  sprawdź telefon/kamerę'})",
        })
    else:
        checks.append({
            "category": "Kamera AI",
            "name": "Strumień klatek",
            "status": "warn",
            "detail": "Brak pliku /app/media/latest_cam.jpg lub brak skonfigurowanej kamery.",
        })

    # 3. Audyt linków i kodów HTTP (Smoke Test URL)
    urls_to_test = [
        "/omnipost-portal/office/cockpit/",
        "/omnipost-portal/office/staff-desk/",
        "/omnipost-portal/office/comm-settings/",
        "/omnipost-portal/office/operations/",
        "/omnipost-portal/office/documents/",
        "/omnipost-portal/office/greek/",
        "/omnipost-portal/office/console/",
        "/omnipost-portal/office/api/staff/state/",
        "/static/office/omnipost_theme.css",
        "/static/office/omnipost_theme.js",
    ]
    client = Client(HTTP_HOST="localhost")
    for url in urls_to_test:
        if url.startswith("/static/"):
            disk_path = "/app/office" + url
            exists = os.path.exists(disk_path)
            checks.append({
                "category": "Linki i Widoki",
                "name": url,
                "status": "ok" if exists else "err",
                "detail": f"Plik statyczny OK ({os.path.getsize(disk_path)} B)" if exists else "Brak pliku na dysku",
            })
            continue
        try:
            resp = client.get(url)
            code = resp.status_code
            st = "ok" if code in (200, 302) else "err"
            checks.append({
                "category": "Linki i Widoki",
                "name": url,
                "status": st,
                "detail": f"HTTP {code}" + (f" -> {resp.url}" if code == 302 else ""),
            })
        except Exception as exc:
            checks.append({
                "category": "Linki i Widoki",
                "name": url,
                "status": "err",
                "detail": f"Wyjątek Pythona: {exc}",
            })

    # 4. Kanały komunikacji i Głos AI
    cfg = CommunicationSettings.get_solo()
    checks.append({
        "category": "Komunikacja",
        "name": "Poczta SMTP / IMAP",
        "status": "ok" if (cfg.smtp_enabled and cfg.smtp_host) else "warn",
        "detail": f"SMTP: {'WŁ (' + cfg.smtp_host + ')' if cfg.smtp_enabled else 'WYŁ'} | IMAP: {'WŁ (' + cfg.imap_host + ')' if cfg.imap_enabled else 'WYŁ'}",
    })
    checks.append({
        "category": "Komunikacja",
        "name": "Telegram / WhatsApp",
        "status": "ok" if (cfg.telegram_enabled or cfg.whatsapp_enabled) else "warn",
        "detail": f"Telegram: {'WŁ' if cfg.telegram_enabled else 'WYŁ'} | WhatsApp: {'WŁ' if cfg.whatsapp_enabled else 'WYŁ'}",
    })
    checks.append({
        "category": "Głos AI & Klient",
        "name": "Silnik TTS i plik OmniPost_Pracownik.exe",
        "status": "ok" if os.path.exists("/app/media/downloads/OmniPost_Pracownik.exe") else "warn",
        "detail": f"TTS: {cfg.tts_engine} ({cfg.tts_voice}) | Plik .exe: {'Dostępny' if os.path.exists('/app/media/downloads/OmniPost_Pracownik.exe') else 'Brak pliku'}",
    })

    # 5. Ostatnie logi z bazy (DispatchMessage)
    recent_logs = [
        {
            "time": timezone.localtime(m.created_at).strftime("%Y-%m-%d %H:%M:%S"),
            "channel": m.channel.upper(),
            "direction": m.direction,
            "sender": m.sender_label,
            "body": m.body[:180],
        }
        for m in DispatchMessage.objects.order_by("-created_at")[:15]
    ]

    summary = {
        "ok": sum(1 for c in checks if c["status"] == "ok"),
        "warn": sum(1 for c in checks if c["status"] == "warn"),
        "err": sum(1 for c in checks if c["status"] == "err"),
        "elapsed_ms": round((time.time() - started) * 1000, 1),
        "allowed_hosts": list(settings.ALLOWED_HOSTS),
        "debug": settings.DEBUG,
    }
    return {"summary": summary, "checks": checks, "recent_logs": recent_logs}
