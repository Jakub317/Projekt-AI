from django.views.decorators.csrf import csrf_exempt
import json
import os
from datetime import timedelta, datetime
from django.conf import settings
from django.shortcuts import render, redirect, get_object_or_404
from django.core.cache import cache
from django.http import JsonResponse, FileResponse, Http404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.contrib import messages
from django.utils import timezone
from django.core.files.storage import default_storage
from submissions.models import UploadedMaterial
from .models import (
    Shelf, Recipient, RecipientZone, DetectedFrame,
    Letter, Notification, DetectionConfig, CameraQueueItem,
    Administrator, PileScan, PileArchiveEntry, ArchiveConfig,
    ChaosReport
)
from .detection import detect_frames, crop_zone_for_mms, ocr_pile_image, detect_zone_changes


from .api import *

def _send_personalized_notification(letter, shelf, zone, photo_for_mms):
    rec = letter.recipient
    channel = getattr(rec, "preferred_channel", "mms") or "mms"
    zone_label = zone.name if zone and zone.name else (zone.shelf.name if zone else shelf.name)
    base_msg = f"Nowa przesyłka '{letter.document_type}' w strefie {zone_label}. Termin odbioru: {letter.due_date}."
    mms_rel_path = ""
    if channel == "mms" and zone and photo_for_mms:
        mms_rel_path = crop_zone_for_mms(photo_for_mms, zone)
    if channel == "mms":
        content = f"MMS do {rec.phone or 'brak nr'}: {base_msg}" + (" [Załączono wycinek strefy]" if mms_rel_path else "")
    elif channel == "voice_call":
        content = f"VOICE CALL do {rec.phone or 'brak nr'}: Halo {rec.first_name}, tu OmniPost AI. {base_msg}"
    elif channel == "email":
        content = f"E-MAIL do {rec.email or 'brak e-mail'}: {base_msg}"
    else:
        content = f"SMS do {rec.phone or 'brak nr'}: {base_msg}"
    return Notification.objects.create(letter=letter, channel=channel, content=content, mms_image=mms_rel_path)


def _send_admin_notification(admin, message_text):
    channel = admin.preferred_channel or "email"
    if channel == "email":
        content = f"E-MAIL do {admin.email or 'brak e-mail'}: {message_text}"
    elif channel == "voice_call":
        content = f"VOICE CALL do {admin.phone or 'brak nr'}: Halo {admin.first_name}, tu OmniPost AI. {message_text}"
    elif channel == "mms":
        content = f"MMS do {admin.phone or 'brak nr'}: {message_text}"
    elif channel == "telegram":
        content = f"TELEGRAM do {admin.phone or 'brak nr'}: {message_text}"
    else:
        content = f"SMS do {admin.phone or 'brak nr'}: {message_text}"
    return {
        "channel": channel,
        "content": content,
        "admin_name": f"{admin.first_name} {admin.last_name}",
    }


def _detect_chaos_outside_zones(photo_before, photo_after, zones):
    """
    Wykrywa zmiany POZA zdefiniowanymi strefami pracowników (bałagan).
    Zwraca JEDNĄ ramkę (bounding box) obejmującą cały obszar bałaganu.
    """
    try:
        if not photo_before or not photo_after:
            return []
        if not default_storage.exists(photo_before.file.name) or not default_storage.exists(photo_after.file.name):
            return []
        from PIL import Image, ImageChops
        import numpy as np
        img_a = Image.open(default_storage.open(photo_before.file.name, "rb")).convert("RGB")
        img_b = Image.open(default_storage.open(photo_after.file.name, "rb")).convert("RGB")
        width, height = img_a.size
        diff_full = ImageChops.difference(img_a, img_b).convert("L")
        diff_array = np.array(diff_full)
        # Zamazuj strefy pracowników
        for zone in zones:
            x1 = int((zone.x_pct / 100.0) * width)
            y1 = int((zone.y_pct / 100.0) * height)
            x2 = int(((zone.x_pct + zone.w_pct) / 100.0) * width)
            y2 = int(((zone.y_pct + zone.h_pct) / 100.0) * height)
            x1 = max(0, x1); y1 = max(0, y1)
            x2 = min(width, x2); y2 = min(height, y2)
            if x2 > x1 and y2 > y1:
                diff_array[y1:y2, x1:x2] = 0
        # Znajdź piksele z różnicą > próg
        threshold = 35
        diff_pixels = np.where(diff_array > threshold)
        if len(diff_pixels[0]) == 0:
            return []
        # Oblicz bounding box
        min_y, max_y = diff_pixels[0].min(), diff_pixels[0].max()
        min_x, max_x = diff_pixels[1].min(), diff_pixels[1].max()
        # Konwersja na %
        x_pct = (min_x / width) * 100
        y_pct = (min_y / height) * 100
        w_pct = ((max_x - min_x) / width) * 100
        h_pct = ((max_y - min_y) / height) * 100
        # Sprawdź czy to nie za małe (szum)
        if w_pct < 2 or h_pct < 2 or w_pct > 50 or h_pct > 50:
            print(f"[CHAOS-FILTER] Box {w_pct:.0f}%x{h_pct:.0f}% = szum AI, ignoruję")
            return []
        mean_diff = diff_array[diff_pixels].mean()
        return [{
            "x_pct": x_pct,
            "y_pct": y_pct,
            "w_pct": w_pct,
            "h_pct": h_pct,
            "confidence": min(0.99, 0.70 + (mean_diff / 150.0))
        }]
    except Exception as e:
        print(f"[ERROR] _detect_chaos_outside_zones: {e}")
        return []


@login_required
def demo_office(request):
    if not Recipient.objects.exists():
        Recipient.objects.create(first_name="Eryk", last_name="Kowalski", phone="+48123456789", preferred_channel="mms")
    shelf = Shelf.objects.first() or Shelf.objects.create(name="Regał Główny", location="Biuro")
    config, _ = DetectionConfig.objects.get_or_create(id=1)
    front_photos = UploadedMaterial.objects.filter(material_type="photo", camera_source="front").order_by("-id")
    top_photos = UploadedMaterial.objects.filter(material_type="photo", camera_source="top").order_by("-id")
    baseline = CameraQueueItem.objects.filter(shelf=shelf, status="baseline").order_by("-id").first()
    pending_queue = CameraQueueItem.objects.filter(shelf=shelf, status="pending").order_by("id")
    history_queue = CameraQueueItem.objects.filter(shelf=shelf, status="processed").order_by("-id")[:5]
    recent_notifications = Notification.objects.select_related("letter__recipient").order_by("-sent_at")[:8]
    return render(request, "office/demo.html", {
        "shelf": shelf, "config": config, "front_photos": front_photos, "top_photos": top_photos,
        "baseline": baseline, "pending_queue": pending_queue, "history_queue": history_queue,
        "recent_notifications": recent_notifications,
    })


@login_required

@login_required

@login_required

@login_required

@login_required
def public_photo(request, pk):
    m = UploadedMaterial.objects.filter(pk=pk).first()
    if not m:
        s = Shelf.objects.filter(pk=pk).first()
        m = s.photo if s else None
    if m and m.file and default_storage.exists(m.file.name):
        return FileResponse(default_storage.open(m.file.name, "rb"), content_type="image/jpeg")
    raise Http404("Zdjecie nie istnieje")


@login_required
def public_mms_crop(request, rel_path):
    abs_path = os.path.join(settings.MEDIA_ROOT, rel_path)
    if os.path.exists(abs_path):
        return FileResponse(open(abs_path, "rb"), content_type="image/jpeg")
    raise Http404("Wycinek MMS nie istnieje")


@login_required
def system_console(request):
    notifications = Notification.objects.all().select_related("letter__recipient", "letter__frame__shelf").order_by("-sent_at")
    return render(request, "office/system_console.html", {"notifications": notifications})


@login_required
def employee_documents(request):
    recipients = Recipient.objects.all().order_by("last_name", "first_name")
    recipient_docs = []
    total_pending = total_picked = total_overdue = 0
    for r in recipients:
        letters = Letter.objects.filter(recipient=r).select_related("frame__shelf").order_by("-created_at")
        pending = letters.filter(status="pending").count()
        delivered = letters.filter(status="delivered").count()
        overdue = letters.filter(status="overdue").count()
        total_pending += pending; total_picked += delivered; total_overdue += overdue
        recipient_docs.append({"recipient": r, "letters": letters,
            "pending": pending, "delivered": delivered, "overdue": overdue, "total": letters.count()})
    return render(request, "office/employee_documents.html", {
        "recipient_docs": recipient_docs, "total_pending": total_pending,
        "total_picked": total_picked, "total_overdue": total_overdue,
    })


@login_required
def operations_panel(request):
    recipients = Recipient.objects.all().order_by("last_name", "first_name")
    shelves = Shelf.objects.all().order_by("name")
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add_recipient":
            first_name = request.POST.get("first_name", "").strip()
            last_name = request.POST.get("last_name", "").strip()
            email = request.POST.get("email", "").strip()
            phone = request.POST.get("phone", "").strip()
            preferred_channel = request.POST.get("preferred_channel", "mms")
            if first_name and last_name:
                Recipient.objects.create(first_name=first_name, last_name=last_name,
                    email=email, phone=phone, preferred_channel=preferred_channel)
                messages.success(request, f"Dodano pracownika: {first_name} {last_name} (kanal: {preferred_channel.upper()})")
            else:
                messages.error(request, "Imie i nazwisko sa wymagane.")
        elif action == "update_channel":
            rec = get_object_or_404(Recipient, id=request.POST.get("recipient_id"))
            rec.preferred_channel = request.POST.get("preferred_channel", "mms")
            rec.save()
            messages.success(request, f"Zmieniono kanal powiadomien dla {rec}: {rec.get_preferred_channel_display()}")
        elif action == "add_document":
            recipient_id = request.POST.get("recipient")
            doc_type = request.POST.get("doc_type", "Pismo ogolne").strip()
            due_date_str = request.POST.get("due_date")
            if recipient_id and due_date_str:
                recipient = get_object_or_404(Recipient, id=recipient_id)
                dummy_shelf = shelves.first()
                if dummy_shelf:
                    frame = DetectedFrame.objects.create(shelf=dummy_shelf, frame_index=0, confidence=1.0)
                    letter = Letter.objects.create(frame=frame, recipient=recipient, document_type=doc_type,
                        due_date=datetime.strptime(due_date_str, "%Y-%m-%d").date(), status="pending")
                    zone = RecipientZone.objects.filter(shelf=dummy_shelf, recipient=recipient).first()
                    _send_personalized_notification(letter, dummy_shelf, zone, dummy_shelf.photo)
                    messages.success(request, f"Wystawiono dokument '{doc_type}' i wyslano powiadomienie ({recipient.get_preferred_channel_display()})")
        elif action == "upload_file":
            uploaded_file = request.FILES.get("file")
            shelf_id = request.POST.get("shelf")
            if uploaded_file and shelf_id:
                shelf = get_object_or_404(Shelf, id=shelf_id)
                material = UploadedMaterial.objects.create(uploaded_by=request.user, material_type="photo",
                    file=uploaded_file, original_name=uploaded_file.name)
                shelf.photo = material
                shelf.save()
                messages.success(request, f"Wgrano plik i przypisano do polki: {shelf.name}")
        return redirect("office:operations")
    return render(request, "office/operations.html", {"recipients": recipients, "shelves": shelves})


@login_required

@login_required

@login_required

@login_required
def list_shelves(request):
    shelves = Shelf.objects.all().order_by("name")
    return render(request, "office/list_shelves.html", {"shelves": shelves})


@login_required
def edit_shelf_zones(request, shelf_id):
    shelf = get_object_or_404(Shelf, id=shelf_id)
    zones = shelf.zones.all().select_related("recipient")
    recipients = Recipient.objects.all().order_by("last_name", "first_name")
    return render(request, "office/zone_editor.html", {"shelf": shelf, "zones": zones, "recipients": recipients})


@login_required
@require_http_methods(["POST"])
def save_zone(request):
    try:
        data = json.loads(request.body)
        shelf = get_object_or_404(Shelf, id=data["shelf_id"])
        recipient = get_object_or_404(Recipient, id=data["recipient_id"])
        zone = RecipientZone.objects.create(shelf=shelf, recipient=recipient,
            name=data.get("name", recipient.first_name),
            slot_number=data.get("slot_number") or None,
            x_pct=float(data.get("x_pct", 0)), y_pct=float(data.get("y_pct", 0)),
            w_pct=float(data.get("w_pct", 0)), h_pct=float(data.get("h_pct", 0)))
        return JsonResponse({"status": "ok", "id": zone.id, "slot_number": zone.slot_number})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=400)


@login_required
@require_http_methods(["POST"])
def delete_zone(request, zone_id):
    try:
        get_object_or_404(RecipientZone, id=zone_id).delete()
        return JsonResponse({"status": "ok"})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=400)


@login_required

@login_required

@login_required
def document_editor(request):
    recipients = Recipient.objects.all().order_by("last_name", "first_name")
    letters = Letter.objects.select_related("recipient", "frame__shelf").order_by("-due_date")
    
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "add":
            recipient = get_object_or_404(Recipient, id=request.POST.get("recipient_id"))
            doc_type = request.POST.get("doc_type", "Inne").strip()
            due_date = datetime.strptime(request.POST.get("due_date"), "%Y-%m-%d").date()
            shelf = Shelf.objects.first()
            if not shelf:
                shelf = Shelf.objects.create(name="Regał Główny", location="Biuro")
            frame = DetectedFrame.objects.create(shelf=shelf, frame_index=0, confidence=1.0)
            Letter.objects.create(
                recipient=recipient, document_type=doc_type,
                due_date=due_date, status="pending", frame=frame
            )
            messages.success(request, f"Dodano dokument: {doc_type} dla {recipient}")
        elif action == "update_status":
            letter = get_object_or_404(Letter, id=request.POST.get("letter_id"))
            letter.status = request.POST.get("status", "pending")
            letter.save()
            messages.success(request, f"Zmieniono status: {letter.get_status_display()}")
        elif action == "delete":
            get_object_or_404(Letter, id=request.POST.get("letter_id")).delete()
            messages.success(request, "Usunięto dokument")
        return redirect("office:document_editor")
    
    today = timezone.localdate()
    stats = {
        "total": letters.count(),
        "pending": letters.filter(status="pending").count(),
        "delivered": letters.filter(status="delivered").count(),
        "overdue": letters.filter(status="pending", due_date__lt=today).count(),
        "urgent": letters.filter(status="pending", due_date__lte=today + timedelta(days=3), due_date__gte=today).count(),
    }
    
    return render(request, "office/document_editor.html", {
        "letters": letters, "recipients": recipients, "stats": stats, "today": today,
    })




# ==============================================================================
# PULPIT OPERATORA KAMERY, KALIBRACJA WIELOKĄTÓW I DIAGNOSTYKA NA ŻYWO
# ==============================================================================
import json
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_POST
from .models import CameraDevice, Letter, RecipientZone, Shelf
from .camera_service import analyze_uploaded_frame, calculate_polygon_area_pct, capture_and_analyze_frame, load_live_cockpit_snapshot, save_live_cockpit_snapshot


def operator_cockpit(request, shelf_id=None):
    """G??wny Desktop / Pulpit Operatora z podgl?dem na ?ywo, kalibracj? i diagnostyk?."""
    import socket, json, io, re
    from .models import Recipient

    shelves = Shelf.objects.all().order_by("id")
    if not shelves.exists():
        shelf = Shelf.objects.create(name="Rega? G??wny #1", location="Biuro / Sekretariat")
        shelves = Shelf.objects.all()
    elif shelf_id:
        shelf = get_object_or_404(Shelf, id=shelf_id)
    else:
        shelf = shelves.first()

    CameraDevice.objects.filter(shelf__isnull=True).delete()
    camera, _ = CameraDevice.objects.get_or_create(
        shelf=shelf,
        defaults={
            "name": f"Kamera - {shelf.name}",
            "source_type": "ip_wifi",
            "source_address": "/omnipost-portal/office/live-frame.jpg",
            "is_active": True,
        },
    )
    zones = shelf.zones.select_related("recipient").all()
    zones_list = [{"id": z.id, "name": z.name, "points": z.polygon_points or [], "recipient_id": z.recipient_id, "recipient": f"{z.recipient.first_name} {z.recipient.last_name}".strip() if z.recipient else ""} for z in zones]
    recipients = Recipient.objects.all().order_by("last_name", "first_name")

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        local_ip = "192.168.1.100"

    mobile_url = "https://192.168.230.86:8443/omnipost-portal/office/mobile-cam/"
    qr_svg = ""
    try:
        import qrcode, qrcode.image.svg
        qr = qrcode.QRCode(version=2, box_size=10, border=2)
        qr.add_data(mobile_url)
        qr.make(fit=True)
        img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
        buf = io.BytesIO()
        img.save(buf)
        raw_svg = buf.getvalue().decode("utf-8")
        raw_svg = re.sub(r'width="[^"]+"', 'width="156"', raw_svg, count=1)
        raw_svg = re.sub(r'height="[^"]+"', 'height="156"', raw_svg, count=1)
        qr_svg = raw_svg
    except Exception as e:
        qr_svg = f"<small style='color:#000'>{e}</small>"

    zones_json = json.dumps(zones_list) if False else json.dumps([
        {
            "id": z.id,
            "name": z.name,
            "recipient_name": f"{z.recipient.first_name} {z.recipient.last_name}" if z.recipient else "Brak odbiorcy",
            "points": z.polygon_points or [],
        }
        for z in zones
    ])

    return render(request, "office/operator_cockpit.html", {
        "shelves": shelves,
        "shelf": shelf,
        "camera": camera,
        "zones": zones,
        "recipients": recipients,
        "mobile_url": mobile_url,
        "qr_svg": qr_svg,
        "zones_json": json.dumps(zones_list), "_old_zones_json": zones_json,
        "calibration_json": json.dumps(camera.calibration_corners if isinstance(camera.calibration_corners, dict) else {}),
    })


@csrf_exempt

def mobile_camera_view(request):
    """Dedykowany widok aparatu dla smartfona w przeglądarce (bez reklam)."""
    shelves = Shelf.objects.all().order_by("id")
    return render(request, "office/mobile_cam.html", {"shelves": shelves})
from django.http import FileResponse
def live_frame_jpg(request):
    import os, cv2
    from django.http import HttpResponse
    from .camera_service import warp_frame_with_calibration
    raw_path = '/app/media/latest_cam_raw.jpg'
    path = raw_path if os.path.exists(raw_path) else '/app/media/latest_cam.jpg'
    if not os.path.exists(path):
        return HttpResponse(status=404)
    if request.GET.get('raw') == '1':
        return FileResponse(open(path, 'rb'), content_type='image/jpeg')
    rack_id = request.GET.get('rack')
    sid = request.GET.get('shelf_id')
    cam = CameraDevice.objects.filter(shelf_id=sid).first() if sid else CameraDevice.objects.first()
    if not cam:
        cam = CameraDevice.objects.first()
    racks = cam.calibration_corners if (cam and isinstance(cam.calibration_corners, dict)) else {}
    if rack_id and rack_id in racks:
        corners = racks[rack_id].get('corners', [])
        if len(corners) == 4:
            frame = cv2.imread(path)
            if frame is not None:
                warped = warp_frame_with_calibration(frame, corners)
                ok, buf = cv2.imencode('.jpg', warped, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
                if ok:
                    return HttpResponse(buf.tobytes(), content_type='image/jpeg')
    return FileResponse(open(path, 'rb'), content_type='image/jpeg')
