import time
import uuid
from datetime import timedelta
import cv2
import numpy as np
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from office.models import (
    CameraDevice,
    ChaosReport,
    DetectedFrame,
    Letter,
    Notification,
    NotificationConfig,
)
from office.camera_service import (
    apply_perspective_calibration,
    detect_human_presence,
    evaluate_image_health,
    parse_camera_source,
)


class Command(BaseCommand):
    help = "Worker 24/7: nasłuch ruchu, kalibracja perspektywy, rejestracja i odbiór pism + powiadomienia."

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS("=== START WORKERA KAMER OMNIPOST AI (PEŁNA AUTOMATYZACJA) ==="))
        prev_frames = {}
        last_motion_times = {}
        pending_analysis = {}
        last_interval_runs = {}

        while True:
            cameras = CameraDevice.objects.select_related("shelf").filter(is_active=True)
            if not cameras.exists():
                time.sleep(5)
                continue

            for cam in cameras:
                if cam.trigger_mode == "manual":
                    continue

                source = parse_camera_source(cam)
                cap = cv2.VideoCapture(source)
                if not cap.isOpened():
                    cam.is_healthy = False
                    cam.last_health_message = f"WORKER: Brak połączenia ze źródłem {source}"
                    cam.last_checked_at = timezone.now()
                    cam.save(update_fields=["is_healthy", "last_health_message", "last_checked_at"])
                    continue

                ret, frame = cap.read()
                cap.release()
                if not ret or frame is None:
                    continue

                health = evaluate_image_health(frame, cam)
                if not health["is_healthy"]:
                    self.stdout.write(self.style.WARNING(f"[{cam.name}] ALERTY OBIEKTYWU: {health['message']}"))
                    prev_frames[cam.id] = frame
                    continue

                now = time.time()
                should_analyze = False

                if cam.trigger_mode == "interval":
                    if now - last_interval_runs.get(cam.id, 0) >= cam.interval_seconds:
                        should_analyze = True
                        last_interval_runs[cam.id] = now
                elif cam.trigger_mode == "motion":
                    human_present, motion_px = detect_human_presence(prev_frames.get(cam.id), frame, cam.motion_threshold)
                    if human_present:
                        last_motion_times[cam.id] = now
                        pending_analysis[cam.id] = True
                        self.stdout.write(f"[{cam.name}] Wykryto ruch ({motion_px} px) - czekam aż petent odejdzie...")
                    elif pending_analysis.get(cam.id) and (now - last_motion_times.get(cam.id, 0) >= cam.motion_settle_seconds):
                        should_analyze = True
                        pending_analysis[cam.id] = False

                prev_frames[cam.id] = frame

                if should_analyze:
                    calibrated_frame = apply_perspective_calibration(frame, cam.calibration_corners)
                    self.process_shelf_state(cam, calibrated_frame)

            time.sleep(1.0)

    def send_auto_notification(self, letter, zone_name):
        """Tworzy wpis powiadomienia zgodnie z konfiguracją NotificationConfig."""
        config = NotificationConfig.objects.first()
        provider = config.sms_provider if config else "demo"
        channel = letter.recipient.preferred_channel
        msg = (
            f"[OmniPost AI] Witaj {letter.recipient.first_name}, w strefie '{zone_name}' "
            f"zarejestrowano nowe pismo. Termin odbioru: {letter.due_date.strftime('%d.%m.%Y')}."
        )
        Notification.objects.create(letter=letter, channel=channel, content=f"[{provider.upper()}] {msg}")
        letter.notification_sent = True
        letter.save(update_fields=["notification_sent"])
        self.stdout.write(self.style.SUCCESS(f"     [POWIADOMIENIE {channel.upper()}] -> {letter.recipient}: {msg}"))

    def process_shelf_state(self, cam, frame):
        shelf = cam.shelf
        h, w, _ = frame.shape
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray, 50, 150)

        self.stdout.write(self.style.NOTICE(f"[{cam.name}] Analiza stanu półek dla: {shelf.name}"))

        for idx, zone in enumerate(shelf.zones.select_related("recipient").all(), start=1):
            pts_pct = zone.polygon_points or []
            if len(pts_pct) < 4 and zone.w_pct > 0 and zone.h_pct > 0:
                pts_pct = [
                    [zone.x_pct, zone.y_pct],
                    [zone.x_pct + zone.w_pct, zone.y_pct],
                    [zone.x_pct + zone.w_pct, zone.y_pct + zone.h_pct],
                    [zone.x_pct, zone.y_pct + zone.h_pct],
                ]
            if len(pts_pct) < 4:
                continue

            mask = np.zeros((h, w), dtype=np.uint8)
            pts_px = np.array([[int(p[0] * w / 100.0), int(p[1] * h / 100.0)] for p in pts_pct], dtype=np.int32)
            cv2.fillPoly(mask, [pts_px], 255)

            zone_edges = cv2.bitwise_and(edges, edges, mask=mask)
            zone_area = max(1, cv2.countNonZero(mask))
            edge_density = (cv2.countNonZero(zone_edges) / zone_area) * 100.0

            pending_letters = Letter.objects.filter(
                recipient=zone.recipient,
                frame__shelf=shelf,
                status__in=["pending", "overdue"]
            )

            # 1. ODBIÓR PISMA: było pismo, teraz półka pusta
            if pending_letters.exists() and edge_density < 1.8:
                updated = pending_letters.update(status="delivered", delivered_at=timezone.now())
                self.stdout.write(self.style.SUCCESS(f"  -> {zone}: Półka pusta! Oznaczono {updated} pism jako ODEBRANE."))

            # 2. BAŁAGAN (ChaosReport): bardzo wysoka gęstość krawędzi / stos bez rejestracji
            elif not pending_letters.exists() and edge_density > 6.5:
                if not ChaosReport.objects.filter(shelf=shelf, zone=zone, status="pending").exists():
                    _, buf = cv2.imencode(".jpg", frame)
                    report = ChaosReport(
                        shelf=shelf,
                        zone=zone,
                        report_type="out_of_zone",
                        object_type=f"Wykryto bałagan / stos dokumentów ({edge_density:.1f}%)",
                        confidence=min(0.99, round(edge_density / 10.0, 2)),
                        reported_by="Camera Worker AI",
                    )
                    report.image_path.save(f"chaos_{uuid.uuid4().hex[:8]}.jpg", ContentFile(buf.tobytes()), save=True)
                    self.stdout.write(self.style.ERROR(f"  -> {zone}: WYKRYTO BAŁAGAN! Utworzono ChaosReport #{report.id}."))

            # 3. NOWE PISMO NA PUSTEJ PÓŁCE -> Automatyczna rejestracja Letter + Powiadomienie
            elif not pending_letters.exists() and edge_density > 2.2:
                frame_obj = DetectedFrame.objects.create(
                    shelf=shelf,
                    frame_index=idx,
                    x_pct=zone.x_pct,
                    y_pct=zone.y_pct,
                    w_pct=zone.w_pct,
                    h_pct=zone.h_pct,
                    confidence=min(0.99, round(edge_density / 5.0, 2)),
                )
                new_letter = Letter.objects.create(
                    frame=frame_obj,
                    recipient=zone.recipient,
                    due_date=(timezone.now() + timedelta(days=3)).date(),
                    status="pending",
                    document_type="Dokument wykryty przez kamerę AI",
                    description=f"Automatyczna rejestracja po zmianie stanu w strefie {zone.name or zone.id}.",
                )
                self.stdout.write(self.style.WARNING(f"  -> {zone}: Zarejestrowano NOWE PISMO #{new_letter.id} dla {zone.recipient}!"))
                self.send_auto_notification(new_letter, zone.name or f"Slot #{zone.slot_number}")