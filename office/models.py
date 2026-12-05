from django.db import models
import uuid
from submissions.models import UploadedMaterial


class DetectionConfig(models.Model):
    MODE_CHOICES = [
        ("local", "Lokalny wzorzec / Model"),
        ("apn", "Zewnętrzne API / APN"),
    ]
    mode = models.CharField(max_length=16, choices=MODE_CHOICES, default="local")
    apn_url = models.URLField(blank=True, default="https://omnipost.local")
    apn_token = models.CharField(max_length=255, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class Shelf(models.Model):
    name = models.CharField(max_length=120)
    location = models.CharField(max_length=120, blank=True)
    photo = models.ForeignKey(UploadedMaterial, null=True, blank=True,
                              on_delete=models.SET_NULL, related_name="shelves")
    created_at = models.DateTimeField(auto_now_add=True)


class CameraQueueItem(models.Model):
    STATUS_CHOICES = [
        ("baseline", "Zdjęcie bazowe (Referencyjne)"),
        ("pending", "Oczekuje w kolejce"),
        ("processed", "Przetworzone (Nowa baza)"),
    ]
    shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name="queue_items")
    photo = models.ForeignKey(UploadedMaterial, on_delete=models.CASCADE)
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    diff_summary = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class Recipient(models.Model):
    CHANNEL_CHOICES = [
        ("email", "E-mail"),
        ("telegram", "Telegram"),
        ("whatsapp", "WhatsApp"),
        ("all", "Wszystkie skonfigurowane kanały"),
        ("sms", "SMS tekstowy"),
        ("mms", "MMS (wycinek strefy)"),
        ("voice_call", "Połączenie głosowe AI"),
    ]
    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=40, blank=True)
    telegram_chat_id = models.CharField(max_length=64, blank=True, help_text="ID czatu lub @username w Telegramie")
    whatsapp_number = models.CharField(max_length=40, blank=True, help_text="Numer WhatsApp w formacie międzynarodowym, np. +48500600700")
    notification_template = models.ForeignKey('VoiceMessageTemplate', on_delete=models.SET_NULL, null=True, blank=True, related_name='recipients')
    preferred_channel = models.CharField(max_length=16, choices=CHANNEL_CHOICES, default="email")

    def __str__(self):
        return f"{self.first_name} {self.last_name}"


class DetectedFrame(models.Model):
    shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name="frames")
    frame_index = models.IntegerField()
    x_pct = models.FloatField(default=0.0)
    y_pct = models.FloatField(default=0.0)
    w_pct = models.FloatField(default=0.0)
    h_pct = models.FloatField(default=0.0)
    confidence = models.FloatField(default=0.0)
    detected_at = models.DateTimeField(auto_now_add=True)


class Letter(models.Model):
    STATUS_CHOICES = [("pending","Oczekuje"),("delivered","Odebrane"),("overdue","Przeterminowane")]
    frame = models.OneToOneField(DetectedFrame, on_delete=models.CASCADE, related_name="letter")
    recipient = models.ForeignKey(Recipient, on_delete=models.CASCADE, related_name="letters")
    due_date = models.DateField()
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default="pending")
    delivered_at = models.DateTimeField(null=True, blank=True)
    document_type = models.CharField(max_length=64, blank=True, default="Pismo ogólne")
    description = models.TextField(blank=True, default="Brak dodatkowego opisu.")
    notification_sent = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)


class Notification(models.Model):
    letter = models.ForeignKey(Letter, on_delete=models.CASCADE, related_name="notifications")
    channel = models.CharField(max_length=12, choices=[("sms","SMS"),("mms","MMS"),("email","E-mail"),("voice_call","Rozmowa AI")])
    sent_at = models.DateTimeField(auto_now_add=True)
    content = models.TextField()
    mms_image = models.CharField(max_length=255, blank=True)


class RecipientZone(models.Model):
    shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name="zones")
    recipient = models.ForeignKey(Recipient, on_delete=models.CASCADE)
    x_pct = models.FloatField(default=0.0)
    y_pct = models.FloatField(default=0.0)
    w_pct = models.FloatField(default=0.0)
    h_pct = models.FloatField(default=0.0)
    name = models.CharField(max_length=100, blank=True, help_text="Np. Półka Anny")
    
    # NOWE POLE: Numer przegródki (np. 1-14). Może się powtarzać dla jednego pracownika!
    slot_number = models.IntegerField(null=True, blank=True, help_text="Numer przegródki na półce (np. 1-14)")
    polygon_points = models.JSONField(default=list, blank=True, help_text="Lista wierzchołków wielokąta [[x, y], ...] w % obrazu (min. 4 punkty)")
    area_pct = models.FloatField(default=0.0, help_text="Obliczone pole powierzchni strefy (% całego kadru)")

    class Meta:
        ordering = ['slot_number', 'name']
        verbose_name = 'Strefa pracownika'
        verbose_name_plural = 'Strefy pracowników'

    def __str__(self):
        slot_display = f"Slot #{self.slot_number}" if self.slot_number else "Bez slotu"
        return f"{self.name or self.recipient} ({slot_display} - {self.shelf.name})"

class NotificationConfig(models.Model):
    """Konfiguracja dostawców powiadomień (SMS/MMS/Email)"""
    PROVIDER_CHOICES = [
        ('demo', 'Tryb Demo (Tylko logi w konsoli - bezpieczne dla studentów)'),
        ('twilio', 'Twilio (Płatne SMS/MMS)'),
        ('smsapi', 'SMSAPI.pl'),
        ('telegram', 'Telegram Bot (Darmowy)'),
    ]
    
    sms_provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default='demo')
    mms_provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default='demo')
    email_provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default='demo')
    
    class Meta:
        verbose_name = "Konfiguracja Powiadomień"
        verbose_name_plural = "Konfiguracja Powiadomień"

    def __str__(self):
        return "Ustawienia dostawców powiadomień"

class ChaosReport(models.Model):
    """Zgłoszenie bałaganu (Porządek Grecki)"""
    REPORT_TYPE_CHOICES = [
        ('out_of_zone', 'Obiekt poza strefą'),
        ('unidentified', 'Niezidentyfikowany obiekt'),
    ]
    STATUS_CHOICES = [
        ('pending', 'Oczekuje na review'),
        ('reviewed', 'Przejrzane'),
        ('resolved', 'Rozwiązane'),
        ('rejected', 'Odrzucone'),
    ]
    
    shelf = models.ForeignKey(Shelf, on_delete=models.CASCADE, related_name='chaos_reports')
    zone = models.ForeignKey(RecipientZone, on_delete=models.SET_NULL, null=True, blank=True)
    report_type = models.CharField(max_length=20, choices=REPORT_TYPE_CHOICES, default='out_of_zone')
    object_type = models.CharField(max_length=100, blank=True)
    confidence = models.FloatField(default=0.0)
    image_path = models.ImageField(upload_to='chaos_reports/', blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    notes = models.TextField(blank=True, help_text='Notatki administratora')
    reported_by = models.CharField(max_length=50, default='AI System')
    reviewed_by = models.ForeignKey('auth.User', on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Zgłoszenie bałaganu'
        verbose_name_plural = 'Zgłoszenia bałaganu'
    
    def __str__(self):
        return f"{self.get_report_type_display()} - {self.shelf.name} ({self.get_status_display()})"

class Administrator(models.Model):
    """Administrator systemu - otrzymuje powiadomienia o balaganie"""
    CHANNEL_CHOICES = [
        ('sms', 'SMS'),
        ('mms', 'MMS'),
        ('email', 'E-mail'),
        ('telegram', 'Telegram'),
        ('voice_call', 'Voice Call'),
    ]
    
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=20, blank=True)
    preferred_channel = models.CharField(max_length=20, choices=CHANNEL_CHOICES, default='email')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['last_name', 'first_name']
        verbose_name = 'Administrator'
        verbose_name_plural = 'Administratorzy'
    
    def __str__(self):
        return f"{self.first_name} {self.last_name}"


class PileScan(models.Model):
    """Wynik OCR ze sterty pism (Porzadek Grecki - osobna kamera)"""
    recipient = models.ForeignKey('Recipient', on_delete=models.SET_NULL, null=True, blank=True)
    sender = models.CharField(max_length=200, blank=True)
    tracking_number = models.CharField(max_length=100, blank=True)
    document_type = models.CharField(max_length=100, blank=True)
    document_date = models.DateField(null=True, blank=True)
    detected_at = models.DateTimeField(auto_now_add=True)
    image_path = models.ImageField(upload_to='pile_scans/', blank=True, null=True)
    raw_ocr_text = models.TextField(blank=True)
    confidence = models.FloatField(default=0.0)
    
    class Meta:
        ordering = ['-detected_at']
        verbose_name = 'Skan sterty'
        verbose_name_plural = 'Skany sterty'
    
    def __str__(self):
        return f"Scan #{self.id} - {self.recipient or 'Nieznany'} ({self.detected_at.strftime('%Y-%m-%d %H:%M')})"


class PileArchiveEntry(models.Model):
    """Archiwum zmian w obrebie sterty pism"""
    scan = models.ForeignKey(PileScan, on_delete=models.CASCADE, related_name='archive_entries')
    change_type = models.CharField(max_length=50)
    description = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'Wpis archiwum sterty'
        verbose_name_plural = 'Wpisy archiwum sterty'
    
    def __str__(self):
        return f"{self.change_type} - {self.timestamp.strftime('%Y-%m-%d %H:%M')}"


class ArchiveConfig(models.Model):
    """Konfiguracja okresu archiwizacji"""
    retention_days = models.IntegerField(default=1, help_text="Ile dni przechowywac archiwum zmian")
    auto_cleanup = models.BooleanField(default=False, help_text="Automatycznie usuwac stare wpisy")
    last_updated = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name = 'Konfiguracja archiwum'
        verbose_name_plural = 'Konfiguracja archiwum'
    
    def __str__(self):
        return f"Archiwum: {self.retention_days} dni"

class CameraDevice(models.Model):
    """Konfiguracja kamery / smartfona podpiętego pod regał lub stertę"""

    SOURCE_TYPE_CHOICES = [
        ("usb", "Kamera USB / Wbudowana (indeks 0, 1...)"),
        ("phone_usb", "Smartfon po kablu USB (ADB localhost:8080)"),
        ("ip_wifi", "Kamera IP / Smartfon po WiFi (HTTP/RTSP)"),
    ]
    TRIGGER_MODE_CHOICES = [
        ("interval", "Harmonogram: Co określony czas (interwał)"),
        ("motion", "Nasłuch ruchu: Reakcja po odejściu petenta/listonosza"),
        ("manual", "Ręcznie: Tylko na żądanie operatora z pulpitu"),
    ]

    shelf = models.OneToOneField(
        Shelf,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="camera",
        verbose_name="Monitorowany regał / strefa",
    )
    name = models.CharField(max_length=100, default="Kamera Główna", verbose_name="Nazwa kamery")
    source_type = models.CharField(max_length=20, choices=SOURCE_TYPE_CHOICES, default="ip_wifi", verbose_name="Typ połączenia")
    source_address = models.CharField(
        max_length=255,
        default="http://192.168.1",
        help_text="Dla USB wpisz '0' lub '1'. Dla telefonu/IP wpisz pełny URL strumienia.",
        verbose_name="Adres / Indeks źródła",
    )
    is_active = models.BooleanField(default=True, verbose_name="Kamera aktywna")

    trigger_mode = models.CharField(max_length=20, choices=TRIGGER_MODE_CHOICES, default="motion", verbose_name="Tryb wyzwalania")
    interval_seconds = models.PositiveIntegerField(default=15, verbose_name="Interwał (sekundy)")
    motion_settle_seconds = models.PositiveIntegerField(default=2, verbose_name="Czas stabilizacji po ruchu (s)")
    motion_threshold = models.PositiveIntegerField(default=5000, verbose_name="Próg ruchu (px)")

    blur_threshold = models.FloatField(default=80.0, verbose_name="Min. ostrość obiektywu (brud)")
    contrast_threshold = models.FloatField(default=25.0, verbose_name="Min. kontrast (zadymienie)")
    min_brightness = models.FloatField(default=35.0, verbose_name="Min. jasność kadru")

    calibration_corners = models.JSONField(
        default=list,
        blank=True,
        help_text="4 wierzchołki całego regału [[x1,y1], [x2,y2], [x3,y3], [x4,y4]]",
        verbose_name="Narożniki kalibracji regału",
    )

    is_healthy = models.BooleanField(default=True, verbose_name="Stan obiektywu OK")
    last_health_message = models.CharField(max_length=255, default="Oczekuje na pierwsze połączenie...", verbose_name="Ostatni raport diagnostyczny")
    last_blur_score = models.FloatField(default=0.0)
    last_contrast_score = models.FloatField(default=0.0)
    last_brightness_score = models.FloatField(default=0.0)
    last_checked_at = models.DateTimeField(null=True, blank=True)
    token = models.UUIDField(default=uuid.uuid4, editable=False, null=True, blank=True)
    last_heartbeat = models.DateTimeField(null=True, blank=True)
    battery_level = models.IntegerField(null=True, blank=True)
    current_shelf = models.ForeignKey('Shelf', on_delete=models.SET_NULL, null=True, blank=True, related_name='active_cameras')

    class Meta:
        verbose_name = "Konfiguracja kamery"
        verbose_name_plural = "Konfiguracje kamer"

    def __str__(self):
        return f"{self.name} ({self.shelf.name}) - {self.get_source_type_display()}"

import uuid

# --- Nowe modele dla uniwersalnej architektury ---

class ExaminationSession(models.Model):
    """Grupuje seri? zdj?? z jednego 'egzaminu' p??ki, aby wyeliminowa? b??dy pojedynczych klatek."""
    shelf = models.ForeignKey('Shelf', on_delete=models.CASCADE, related_name='examinations')
    camera = models.ForeignKey(CameraDevice, on_delete=models.SET_NULL, null=True, blank=True)
    started_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=[
        ('pending', 'Oczekuj?ca'),
        ('processing', 'Przetwarzanie'),
        ('completed', 'Zako?czona'),
        ('failed', 'B??d')
    ], default='pending')
    trigger_reason = models.CharField(max_length=50, blank=True, help_text="Np. 'motion_detected', 'scheduled'")

    class Meta:
        ordering = ['-started_at']
        verbose_name = "Sesja Egzaminacyjna"
        verbose_name_plural = "Sesje Egzaminacyjne"



class VoiceMessageTemplate(models.Model):
    """Wersje / szablony komunikatów głosowych i tekstowych przypisywane do odbiorców."""
    name = models.CharField(max_length=120, unique=True)
    body = models.TextField(
        default="Uwaga {odbiorca}. Nowy dokument: {tytul} ({sprawa}) został umieszczony w przegródce {przegrodka}. Termin odbioru: {termin}."
    )
    is_default = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "name"]

    def render_for(self, recipient_name="", title="", case_tag="", zone_label="", due_str=""):
        text = self.body
        repl = {
            "{odbiorca}": recipient_name or "Adresacie",
            "{tytul}": title or "Dokument",
            "{sprawa}": case_tag or "",
            "{przegrodka}": zone_label or "wyznaczonej",
            "{termin}": due_str or "jak najszybciej",
        }
        for k, v in repl.items():
            text = text.replace(k, v)
        return text

    @classmethod
    def ensure_defaults(cls):
        obj, _ = cls.objects.get_or_create(
            name="Standardowy (domyślny)",
            defaults={
                "body": "Uwaga {odbiorca}. Nowy dokument {tytul} ({sprawa}) został umieszczony w przegródce {przegrodka}. Termin odbioru: {termin}.",
                "is_default": True,
            },
        )
        return obj

    def __str__(self):
        return self.name


class CommunicationSettings(models.Model):
    """Singleton z konfiguracją SMTP/IMAP, Telegram, WhatsApp oraz Głosu AI (TTS)."""
    TTS_ENGINE_CHOICES = [
        ("offline", "Lokalny syntezator Windows / Offline (pyttsx3)"),
        ("edge_tts", "Microsoft Edge Neural TTS (wysoka jakość PL)"),
        ("openai", "OpenAI TTS (tts-1 / alloy, nova, onyx)"),
    ]

    # SMTP (wysyłka)
    smtp_enabled = models.BooleanField(default=False)
    smtp_host = models.CharField(max_length=150, blank=True)
    smtp_port = models.IntegerField(default=587)
    smtp_use_tls = models.BooleanField(default=True)
    smtp_use_ssl = models.BooleanField(default=False)
    smtp_username = models.CharField(max_length=150, blank=True)
    smtp_password = models.CharField(max_length=255, blank=True)
    smtp_from_email = models.EmailField(blank=True)

    # IMAP (odbiór odpowiedzi zwrotnych)
    imap_enabled = models.BooleanField(default=False)
    imap_host = models.CharField(max_length=150, blank=True)
    imap_port = models.IntegerField(default=993)
    imap_use_ssl = models.BooleanField(default=True)
    imap_username = models.CharField(max_length=150, blank=True)
    imap_password = models.CharField(max_length=255, blank=True)
    imap_folder = models.CharField(max_length=80, default="INBOX")

    # Telegram Bot API
    telegram_enabled = models.BooleanField(default=False)
    telegram_bot_token = models.CharField(max_length=200, blank=True)
    telegram_last_update_id = models.BigIntegerField(default=0)

    # WhatsApp API (Cloud API / bramka REST)
    whatsapp_enabled = models.BooleanField(default=False)
    whatsapp_api_url = models.URLField(blank=True, help_text="Np. https://facebook.com<PHONE_ID>/messages")
    whatsapp_api_token = models.CharField(max_length=300, blank=True)
    whatsapp_verify_token = models.CharField(max_length=120, blank=True)

    # Konfiguracja Głosu AI (TTS)
    tts_enabled = models.BooleanField(default=True)
    tts_engine = models.CharField(max_length=20, choices=TTS_ENGINE_CHOICES, default="edge_tts")
    tts_voice = models.CharField(max_length=80, default="pl-PL-ZofiaNeural")
    tts_rate = models.FloatField(default=1.0, help_text="Szybkość mowy: 0.5 - 2.0")
    tts_volume = models.IntegerField(default=90, help_text="Głośność: 0 - 100")
    tts_openai_api_key = models.CharField(max_length=255, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Ustawienia Komunikacji i Głosu AI"
        verbose_name_plural = "Ustawienia Komunikacji i Głosu AI"

    def __str__(self):
        return "Globalna konfiguracja komunikacji i Głosu AI"

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj


class DocumentDispatch(models.Model):
    """Rejestr dokumentów / przesyłek wkładanych przez pracowników na półkę."""
    STATUS_CHOICES = [
        ("registered", "Zarejestrowany przez pracownika"),
        ("confirmed_on_shelf", "Potwierdzony na półce (AI / kamera)"),
        ("notified", "Powiadomiono adresata"),
        ("replied", "Adresat odpowiedział"),
        ("picked_up", "Odebrany"),
    ]

    recipient = models.ForeignKey(Recipient, on_delete=models.CASCADE, related_name="dispatches")
    zone = models.ForeignKey(RecipientZone, on_delete=models.SET_NULL, null=True, blank=True, related_name="dispatches")
    title = models.CharField(max_length=200, help_text="Tytuł / opis dokumentu lub przesyłki")
    notes = models.TextField(blank=True)
    due_at = models.DateTimeField(null=True, blank=True, help_text="Termin odbioru")
    status = models.CharField(max_length=25, choices=STATUS_CHOICES, default="registered")
    registered_by = models.ForeignKey(
        "auth.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="registered_dispatches"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Dyspozycja dokumentu"
        verbose_name_plural = "Dyspozycje dokumentów"

    @property
    def case_tag(self):
        return f"[OMNIPOST #{self.id}]"

    def __str__(self):
        return f"{self.case_tag} {self.title} -> {self.recipient}"


class DispatchMessage(models.Model):
    """Historia wiadomości wychodzących i odpowiedzi przychodzących dla danego dokumentu."""
    DIRECTION_CHOICES = [
        ("outbound", "Wychodząca do adresata"),
        ("inbound", "Przychodząca od adresata"),
    ]
    CHANNEL_CHOICES = [
        ("email", "E-mail"),
        ("telegram", "Telegram"),
        ("whatsapp", "WhatsApp"),
        ("system", "System"),
    ]

    dispatch = models.ForeignKey(DocumentDispatch, on_delete=models.CASCADE, related_name="messages")
    direction = models.CharField(max_length=12, choices=DIRECTION_CHOICES)
    channel = models.CharField(max_length=16, choices=CHANNEL_CHOICES, default="system")
    sender_label = models.CharField(max_length=150, blank=True)
    subject = models.CharField(max_length=250, blank=True)
    body = models.TextField()
    external_id = models.CharField(max_length=200, blank=True, db_index=True)
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Wiadomość sprawy"
        verbose_name_plural = "Wiadomości spraw"

    def __str__(self):
        return f"[{self.get_direction_display()} | {self.channel}] {self.dispatch.case_tag}"


class NotificationTemplate(models.Model):
    name = models.CharField(max_length=120, blank=True)
    language = models.CharField(max_length=16, default="pl")
    subject = models.CharField(max_length=200, blank=True)
    body = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
