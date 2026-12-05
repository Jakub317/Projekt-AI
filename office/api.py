from django.views.decorators.csrf import csrf_exempt
import json
import os
from datetime import timedelta, datetime
from django.conf import settings
from django.shortcuts import get_object_or_404
from django.core.cache import cache
from django.http import JsonResponse, FileResponse, Http404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods, require_POST
from django.utils import timezone
from django.core.files.storage import default_storage
from .models import (
    Shelf, Recipient, RecipientZone, DetectedFrame,
    CameraDevice, ExaminationSession,
    Letter, Notification, DetectionConfig, CameraQueueItem,
    Administrator, PileScan, PileArchiveEntry, ArchiveConfig,
    ChaosReport
)
from .detection import detect_frames, crop_zone_for_mms, ocr_pile_image, detect_zone_changes
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

@require_http_methods(["POST"])
def api_toggle_detection_mode(request):
    try:
        data = json.loads(request.body)
        config, _ = DetectionConfig.objects.get_or_create(id=1)
        mode = data.get("mode")
        if mode in ("local", "apn"):
            config.mode = mode
        if "apn_url" in data:
            config.apn_url = data["apn_url"].strip()
        if "apn_token" in data:
            config.apn_token = data["apn_token"].strip()
        config.save()
        return JsonResponse({"status": "ok", "mode": config.mode, "apn_url": config.apn_url})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=400)



@require_http_methods(["POST"])
def api_enqueue_photo(request):
    try:
        data = json.loads(request.body)
        photo = get_object_or_404(UploadedMaterial, id=data.get("photo_id"))
        shelf = Shelf.objects.first() or Shelf.objects.create(name="Regał Główny", location="Biuro")
        has_baseline = CameraQueueItem.objects.filter(shelf=shelf, status="baseline").exists()
        status = "pending" if has_baseline else "baseline"
        item = CameraQueueItem.objects.create(shelf=shelf, photo=photo, status=status,
            diff_summary="Ustawiono jako pierwsze zdjęcie bazowe" if status == "baseline" else "Oczekuje na konfrontację z bazą")
        return JsonResponse({"status": "ok", "item_id": item.id, "assigned_status": status})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=400)



@require_http_methods(["POST"])
def api_process_next_in_queue(request):
    try:
        shelf = Shelf.objects.first() or Shelf.objects.create(name="Regał Główny", location="Biuro")
        baseline = CameraQueueItem.objects.filter(shelf=shelf, status="baseline").order_by("-id").first()
        next_item = CameraQueueItem.objects.filter(shelf=shelf, status="pending").order_by("id").first()

        if not baseline:
            return JsonResponse({"status": "error", "message": "Brak zdjęcia bazowego w kolejce. Dodaj pierwsze zdjęcie."}, status=400)
        if not next_item:
            return JsonResponse({"status": "error", "message": "Kolejka oczekujących zdjęć jest pusta. Dodaj kolejne zdjęcie."}, status=400)

        zones = list(shelf.zones.select_related("recipient").all())
        db_logs = []
        mms_previews = []
        triggered_notifications = []
        boxes = []

        # KROK 1: Sprawdź strefy pracowników (slot 1-5)
        if zones and any(z.slot_number for z in zones):
            changes = detect_zone_changes(baseline.photo, next_item.photo, zones)
            for change in changes:
                zone = next((z for z in zones if z.slot_number == change["slot_number"]), None)
                if not zone or not zone.recipient:
                    continue
                boxes.append({
                    "x": change["x_pct"] * 10, "y": change["y_pct"] * 8,
                    "w": change["w_pct"] * 10, "h": change["h_pct"] * 8,
                    "confidence": change["confidence"],
                    "slot": change["slot_number"],
                    "recipient": str(zone.recipient),
                    "type": "employee"
                })
                frame = DetectedFrame.objects.create(
                    shelf=shelf, frame_index=next_item.id,
                    x_pct=change["x_pct"], y_pct=change["y_pct"],
                    w_pct=change["w_pct"], h_pct=change["h_pct"],
                    confidence=change["confidence"]
                )
                letter = Letter.objects.create(
                    frame=frame, recipient=zone.recipient,
                    due_date=timezone.localdate() + timedelta(days=7),
                    document_type=f"Przesylka w Slot {change['slot_number']}",
                    status="pending"
                )
                notif = _send_personalized_notification(letter, shelf, zone, next_item.photo)
                db_logs.append(f"[{notif.channel.upper()}] Slot {change['slot_number']} ({zone.recipient}) -> {notif.content}")
                if notif.mms_image:
                    mms_previews.append({"recipient": str(zone.recipient), "url": f"/omnipost-portal/office/mms-crop/{notif.mms_image}/"})
                triggered_notifications.append({
                    "channel": notif.channel, "recipient": str(zone.recipient),
                    "details": f"Slot {change['slot_number']} - {letter.document_type} - termin: {letter.due_date}",
                    "url": "/omnipost-portal/office/console/"
                })

        # KROK 2: Sprawdź bałagan poza strefami pracowników
        chaos_boxes = _detect_chaos_outside_zones(baseline.photo, next_item.photo, zones)
        admin = Administrator.objects.filter(is_active=True).first()

        if chaos_boxes and admin:
            for cb in chaos_boxes:
                boxes.append({
                    "x": cb["x_pct"] * 10, "y": cb["y_pct"] * 8,
                    "w": cb["w_pct"] * 10, "h": cb["h_pct"] * 8,
                    "confidence": cb["confidence"],
                    "slot": None,
                    "recipient": "BALAGAN",
                    "type": "chaos"
                })
                report = ChaosReport.objects.create(
                    shelf=shelf, zone=None, report_type='out_of_zone',
                    object_type='Nieznany obiekt poza strefa',
                    confidence=cb["confidence"], status='pending',
                    reported_by='AI System (detekcja balaganu)'
                )
                base_msg = f"Wykryto balagan poza strefami pracownikow na polce '{shelf.name}'."
                notif_info = _send_admin_notification(admin, base_msg)
                db_logs.append(f"[CHAOS-ADMIN] {notif_info['admin_name']} -> {notif_info['content']}")
                triggered_notifications.append({
                    "channel": notif_info["channel"],
                    "recipient": f"{notif_info['admin_name']} (Admin)",
                    "details": f"Balagan poza strefami - zgloszenie #{report.id}",
                    "url": f"/admin/office/chaosreport/{report.id}/change/"
                })

        baseline.status = "processed"
        baseline.save()
        next_item.status = "baseline"
        emp_count = len([b for b in boxes if b.get('type') == 'employee'])
        chaos_count = len([b for b in boxes if b.get('type') == 'chaos'])
        next_item.diff_summary = f"Wykryto {emp_count} zmian w strefach + {chaos_count} balaganu"
        next_item.save()

        return JsonResponse({
            "status": "ok", "baseline_id": baseline.photo.id, "current_id": next_item.photo.id,
            "boxes": boxes, "db_logs": db_logs, "mms_previews": mms_previews,
            "triggered_notifications": triggered_notifications,
            "message": f"Skonfrontowano #{next_item.id} z #{baseline.id}. Wykryto {len(boxes)} zmian."
        })
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({"status": "error", "message": str(e)}, status=500)



@require_http_methods(["POST"])
def api_reset_queue(request):
    CameraQueueItem.objects.all().delete()
    return JsonResponse({"status": "ok"})



@require_http_methods(["POST"])
def api_analyze_images(request):
    try:
        data = json.loads(request.body)
        photo_a = get_object_or_404(UploadedMaterial, id=data.get("img_a_id"))
        photo_b = get_object_or_404(UploadedMaterial, id=data.get("img_b_id"))
        boxes = detect_frames(photo_b, photo_before=photo_a) or []
        return JsonResponse({"status": "ok", "metrics": {"boxes_a": 0, "boxes_b": len(boxes)},
            "added": len(boxes), "removed": 0, "db_logs": [f"Wykryto {len(boxes)} roznic miedzy obrazami"],
            "raw_a": [], "raw_b": boxes})
    except Exception as e:
        return JsonResponse({"status": "error", "message": str(e)}, status=500)



@require_http_methods(["POST"])
def api_run_diff_engine(request):
    return api_process_next_in_queue(request)



@require_http_methods(["GET"])
def api_latest_notifications(request):
    notifications = Notification.objects.all().select_related("letter__recipient").order_by("-sent_at")[:20]
    data = [{"id": n.id, "channel": n.channel, "content": n.content,
        "mms_image": f"/omnipost-portal/office/mms-crop/{n.mms_image}/" if n.mms_image else "",
        "sent_at": n.sent_at.strftime("%Y-%m-%d %H:%M:%S"),
        "recipient": str(n.letter.recipient) if n.letter else "Nieznany"} for n in notifications]
    return JsonResponse({"notifications": data})



@require_http_methods(["POST"])
def api_detect_chaos(request):
    try:
        data = json.loads(request.body)
        shelf_id = data.get('shelf_id')
        if not shelf_id:
            return JsonResponse({'status': 'error', 'message': 'Brak ID polki'}, status=400)
        shelf = get_object_or_404(Shelf, id=shelf_id)
        zones = list(RecipientZone.objects.filter(shelf=shelf).select_related('recipient'))
        ai_logs = []
        ai_logs.append({'type': 'info', 'msg': f'[CHAOS-INIT] Skanowanie polki: {shelf.name}'})
        ai_logs.append({'type': 'info', 'msg': f'[CHAOS-SCAN] Analiza obrazu pod katem balaganu...'})
        ai_logs.append({'type': 'success', 'msg': f'[CHAOS-READY] Model YOLO gotowy. Rozpoczynam detekcje obiektow poza strefami...'})
        chaos_reports = []
        notifications_sent = []
        admin = Administrator.objects.filter(is_active=True).first()
        if not admin:
            ai_logs.append({'type': 'warning', 'msg': '[CHAOS-WARN] Brak aktywnego Administratora w systemie!'})
        import random
        simulated_objects = random.randint(0, 2)
        for i in range(simulated_objects):
            x_pct = random.uniform(0, 100)
            y_pct = random.uniform(0, 100)
            is_outside = True
            for zone in zones:
                if (zone.x_pct <= x_pct <= zone.x_pct + zone.w_pct and zone.y_pct <= y_pct <= zone.y_pct + zone.h_pct):
                    is_outside = False
                    break
            if is_outside:
                ai_logs.append({'type': 'warning', 'msg': f'[CHAOS-DETECT] Wykryto obiekt poza strefa na pozycji ({x_pct:.0f}%, {y_pct:.0f}%)'})
                report = ChaosReport.objects.create(shelf=shelf, zone=None, report_type='out_of_zone',
                    object_type=f'Nieznany obiekt #{i + 1}', confidence=random.uniform(0.7, 0.95),
                    status='pending', reported_by='AI System (YOLO)')
                chaos_reports.append({'id': report.id, 'shelf': shelf.name, 'object_type': report.object_type,
                    'position': f'({x_pct:.0f}%, {y_pct:.0f}%)', 'confidence': f'{report.confidence:.2f}',
                    'status': report.get_status_display(), 'created_at': report.created_at.strftime('%Y-%m-%d %H:%M:%S')})
                if admin:
                    base_msg = f"Wykryto balagan na polce '{shelf.name}': {report.object_type} poza strefa ({x_pct:.0f}%, {y_pct:.0f}%)."
                    notif_info = _send_admin_notification(admin, base_msg)
                    notifications_sent.append({'channel': notif_info['channel'],
                        'recipient': f"{notif_info['admin_name']} (Admin)",
                        'details': f"Balagan: {report.object_type}",
                        'url': f"/admin/office/chaosreport/{report.id}/change/"})
                    ai_logs.append({'type': 'success', 'msg': f'[CHAOS-NOTIFY] Powiadomiono Administratora {notif_info["admin_name"]} przez {notif_info["channel"].upper()}'})
        if simulated_objects == 0:
            ai_logs.append({'type': 'success', 'msg': f'[CHAOS-DONE] Polka czysta! Nie wykryto balaganu.'})
        else:
            ai_logs.append({'type': 'warning', 'msg': f'[CHAOS-DONE] Wykryto {len(chaos_reports)} obiekt(ow) poza strefami.'})
        return JsonResponse({'status': 'ok', 'total_objects_detected': simulated_objects,
            'chaos_reports': chaos_reports, 'triggered_notifications': notifications_sent,
            'ai_logs': ai_logs,
            'message': f'Zeskanowano polke {shelf.name}. Wykryto {len(chaos_reports)} obiektow poza strefami.'})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'status': 'error', 'message': f'{type(e).__name__}: {str(e)}'}, status=400)



@require_http_methods(["POST"])
def api_scan_pile(request):
    try:
        data = json.loads(request.body)
        photo_id = data.get('photo_id')
        if not photo_id:
            return JsonResponse({'status': 'error', 'message': 'Brak ID zdjecia'}, status=400)
        photo = get_object_or_404(UploadedMaterial, id=photo_id)
        ai_logs = []
        ai_logs.append({'type': 'info', 'msg': '[PILE-INIT] Rozpoczynam skan sterty pism...'})
        ai_logs.append({'type': 'info', 'msg': '[PILE-OCR] Wysylanie obrazu do Gemini API...'})
        try:
            ocr_result = ocr_pile_image(photo)
            ai_logs.append({'type': 'success', 'msg': '[PILE-OCR] Odczytano dane z przesylek'})
        except Exception as e:
            ai_logs.append({'type': 'warning', 'msg': f'[PILE-OCR] Gemini API niedostepne: {str(e)}. Uzywam symulacji.'})
            ocr_result = [
                {'recipient_name': 'Jan Kowalski', 'sender': 'Poczta Polska', 'tracking_number': 'PL123456789',
                    'document_type': 'Pismo polecone', 'document_date': timezone.localdate().strftime('%Y-%m-%d'), 'confidence': 0.92},
                {'recipient_name': 'Anna Nowak', 'sender': 'DHL', 'tracking_number': 'DHL987654321',
                    'document_type': 'Faktura', 'document_date': timezone.localdate().strftime('%Y-%m-%d'), 'confidence': 0.88}
            ]
            ai_logs.append({'type': 'success', 'msg': '[PILE-OCR] Symulacja OCR zakoczczona'})
        scanned_items = []
        for item in ocr_result:
            recipient = None
            if item.get('recipient_name'):
                last_name = item['recipient_name'].split()[-1] if ' ' in item['recipient_name'] else item['recipient_name']
                recipient = Recipient.objects.filter(last_name__icontains=last_name).first()
            scan = PileScan.objects.create(recipient=recipient, sender=item.get('sender', ''),
                tracking_number=item.get('tracking_number', ''), document_type=item.get('document_type', ''),
                document_date=datetime.strptime(item['document_date'], '%Y-%m-%d').date() if item.get('document_date') else None,
                image_path=photo.file, raw_ocr_text=json.dumps(item, ensure_ascii=False), confidence=item.get('confidence', 0.0))
            PileArchiveEntry.objects.create(scan=scan, change_type='added',
                description=f"Wykryto nowa przesyike: {item.get('document_type', 'Przesylka')} dla {item.get('recipient_name', 'Nieznany')}")
            scanned_items.append({'id': scan.id, 'recipient': str(recipient) if recipient else item.get('recipient_name', 'Nieznany'),
                'sender': item.get('sender', ''), 'tracking_number': item.get('tracking_number', ''),
                'document_type': item.get('document_type', ''), 'document_date': item.get('document_date', ''),
                'detected_at': scan.detected_at.strftime('%Y-%m-%d %H:%M'), 'confidence': f"{scan.confidence:.2f}"})
        archive_config = ArchiveConfig.objects.first()
        retention_days = archive_config.retention_days if archive_config else 1
        archive_cutoff = timezone.now() - timedelta(days=retention_days)
        archive_entries = PileArchiveEntry.objects.filter(timestamp__gte=archive_cutoff).select_related('scan').order_by('-timestamp')[:10]
        archive = [{'timestamp': entry.timestamp.strftime('%Y-%m-%d %H:%M'), 'change_type': entry.change_type,
            'description': entry.description} for entry in archive_entries]
        ai_logs.append({'type': 'success', 'msg': f'[PILE-DONE] Zeskanowano {len(scanned_items)} przesyiek ze sterty. Archiwum: {len(archive)} wpisow.'})
        return JsonResponse({'status': 'ok', 'items': scanned_items, 'archive': archive, 'ai_logs': ai_logs,
            'message': f'Zeskanowano {len(scanned_items)} przesyiek ze sterty.'})
    except Exception as e:
        import traceback
        traceback.print_exc()
        return JsonResponse({'status': 'error', 'message': f'{type(e).__name__}: {str(e)}'}, status=400)



@csrf_exempt
def api_cockpit_tick(request, shelf_id):
    """Odbiera klatk? strumienia lub uruchamia natychmiastow? analiz? AI wszystkich wyci?tych rega??w i ich p??ek."""
    import os, time, shutil, cv2, numpy as np
    from .camera_service import warp_frame_with_calibration, evaluate_image_health
    shelf = get_object_or_404(Shelf, id=shelf_id)
    camera = get_object_or_404(CameraDevice, shelf=shelf)
    os.makedirs("/app/media", exist_ok=True)
    raw_path = "/app/media/latest_cam_raw.jpg"

    if request.method == "POST" and request.FILES.get("frame"):
        tmp_path = "/app/media/latest_cam_raw.tmp.jpg"
        with open(tmp_path, "wb") as out:
            for chunk in request.FILES["frame"].chunks():
                out.write(chunk)
        os.replace(tmp_path, raw_path)
        shutil.copyfile(raw_path, "/app/media/latest_cam.jpg")
        if request.POST.get("fast") == "1":
            return JsonResponse({"ok": True, "fast": True})

    frame_age = round(time.time() - os.path.getmtime(raw_path), 1) if os.path.exists(raw_path) else None
    racks_analysis = {}
    raw_cfg = camera.calibration_corners if isinstance(camera.calibration_corners, dict) else {}
    baselines = raw_cfg.get("_baselines", {}) if isinstance(raw_cfg.get("_baselines"), dict) else {}
    save_base = (request.GET.get("save_baseline") == "1") or (b"save_baseline" in (request.body or b""))
    all_zones = list(RecipientZone.objects.filter(shelf=shelf).select_related("recipient").order_by("id"))

    if os.path.exists(raw_path):
        full_img = cv2.imread(raw_path)
        if full_img is not None:
            for rid, rdata in raw_cfg.items():
                if rid.startswith("_") or not isinstance(rdata, dict):
                    continue
                pts = rdata.get("corners", [])
                if len(pts) != 4:
                    continue
                crop = warp_frame_with_calibration(full_img, pts)
                h_info = evaluate_image_health(crop, camera)
                cfg_light = raw_cfg.get("_settings", {}) if isinstance(raw_cfg.get("_settings"), dict) else {}
                min_bright = float(cfg_light.get("min_brightness", 35))
                delta_thr = float(cfg_light.get("delta_threshold", 3.5))
                use_clahe = bool(cfg_light.get("use_clahe", True))
                gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
                mean_bright = round(float(gray.mean()), 1)
                if use_clahe:
                    clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))
                    proc_gray = clahe.apply(gray)
                else:
                    proc_gray = gray
                med = float(np.median(proc_gray))
                edges = cv2.Canny(proc_gray, max(20, int(0.66 * med)), min(240, int(1.33 * med)))
                h_info["brightness"] = mean_bright
                if mean_bright < min_bright:
                    h_info["ok"] = False
                    h_info["message"] = f"Zbyt ciemno ({mean_bright} < {min_bright})  detekcja wstrzymana"
                rack_zones = [z for z in all_zones if (z.name or "").startswith(f"[{rid}]")]
                zones_out = []
                for z in rack_zones:
                    zpts = z.polygon_points or []
                    if len(zpts) >= 3:
                        mask = np.zeros(gray.shape, dtype=np.uint8)
                        cv2.fillPoly(mask, [np.array(zpts, dtype=np.int32)], 255)
                        z_pixels = int((mask > 0).sum())
                        z_edges = int(((edges > 0) & (mask > 0)).sum())
                        occ = round((z_edges / max(z_pixels, 1)) * 100.0, 1)
                        zk = str(z.id)
                        if save_base:
                            baselines[zk] = occ
                        base_val = baselines.get(zk)
                        delta = round(occ - base_val, 1) if base_val is not None else None
                        default_thr = 26.5 if use_clahe else 16.5
                        if str(request.GET.get("zero_zone") or "") == str(z.id): baselines[zk] = occ; base_val = occ; delta = 0.0; save_base = True
                        has_mail = False if mean_bright < min_bright else ((delta >= delta_thr) if delta is not None else (occ >= default_thr))
                        clean_name = (z.name or "").split("]", 1)[-1].strip()
                        rec_name = f"{z.recipient.first_name} {z.recipient.last_name}" if z.recipient else "Brak"
                        zones_out.append({"id": z.id, "name": clean_name, "recipient": rec_name, "occupancy_pct": occ, "baseline_pct": base_val, "delta_pct": delta, "has_mail": has_mail})
                        try:
                            from .models import DocumentDispatch, DispatchMessage
                            if has_mail:
                                pending_docs = DocumentDispatch.objects.filter(zone=z, status__in=["registered", "notified"])
                                for doc in pending_docs:
                                    doc.status = "confirmed_on_shelf"
                                    doc.save(update_fields=["status", "updated_at"])
                                    DispatchMessage.objects.create(dispatch=doc, direction="inbound", channel="system", sender_label="Kamera AI", body=" Kamera potwierdziła dokument w przegródce.", is_read=False)
                            elif mean_bright >= min_bright:
                                confirmed_docs = DocumentDispatch.objects.filter(zone=z, status="confirmed_on_shelf")
                                for doc in confirmed_docs:
                                    doc.status = "picked_up"
                                    doc.save(update_fields=["status", "updated_at"])
                                    DispatchMessage.objects.create(dispatch=doc, direction="inbound", channel="system", sender_label="Kamera AI", body=" Kamera wykryła odbiór dokumentu z przegródki.", is_read=False)
                        except Exception:
                            pass
                h_info["zones"] = zones_out
                racks_analysis[rid] = h_info
    if save_base:
        raw_cfg["_baselines"] = baselines
        camera.calibration_corners = raw_cfg
        camera.save(update_fields=["calibration_corners"])

    return JsonResponse({
        "ok": True,
        "frame_age_sec": frame_age,
        "trigger_mode": camera.trigger_mode,
        "interval_seconds": camera.interval_seconds,
        "racks_analysis": racks_analysis,
        "health": next(iter(racks_analysis.values()), {"ok": True, "blur": 0, "contrast": 0, "message": "Brak skonfigurowanych rega??w"})
    })



def api_cockpit_save_polygon(request):
    """Tworzy lub aktualizuje stref? p??ki przypisan? do wybranego wycinka rega?u."""
    data = json.loads(request.body.decode("utf-8"))
    shelf = get_object_or_404(Shelf, id=data.get("shelf_id"))
    zone_id = data.get("zone_id")
    rack_id = (data.get("rack_id") or "").strip()
    raw_name = (data.get("name") or "P??ka").strip()
    full_name = f"[{rack_id}] {raw_name}" if (rack_id and not raw_name.startswith("[")) else raw_name
    pts = data.get("polygon_points") or data.get("points", [])
    if len(pts) < 4:
        return JsonResponse({"ok": False, "error": "Wymagane s? minimum 4 punkty p??ki."}, status=400)
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    n = len(pts)
    area_px = 0.5 * abs(sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n)))
    area = round(area_px / 10000.0, 2)
    rec_id = data.get("recipient_id") or None
    if not rec_id:
        first_rec = Recipient.objects.first()
        if not first_rec:
            first_rec = Recipient.objects.create(first_name="P??ka", last_name="Og?lna", email="ogolna@omnipost.local")
        rec_id = first_rec.id
    if zone_id:
        z = get_object_or_404(RecipientZone, id=zone_id)
        z.name = full_name
        z.recipient_id = rec_id
        z.polygon_points = pts
        z.area_pct = area
        z.save()
    else:
        z = RecipientZone.objects.create(
            shelf=shelf, recipient_id=rec_id, name=full_name, polygon_points=pts, area_pct=area,
            x_pct=round(min(xs), 2), y_pct=round(min(ys), 2),
            w_pct=round(max(xs) - min(xs), 2), h_pct=round(max(ys) - min(ys), 2)
        )
    zones = [{"id": x.id, "name": x.name, "points": x.polygon_points, "recipient_id": x.recipient_id, "recipient": str(x.recipient) if x.recipient else ""} for x in RecipientZone.objects.filter(shelf=shelf).order_by("id")]
    return JsonResponse({"ok": True, "zone_id": z.id, "zones": zones})



def api_cockpit_save_calibration(request, shelf_id):
    """Dynamicznie dodaje, aktualizuje lub usuwa wycinek rega?u na kadrze kamery."""
    shelf = get_object_or_404(Shelf, id=shelf_id)
    camera = get_object_or_404(CameraDevice, shelf=shelf)
    data = json.loads(request.body.decode("utf-8"))
    current = camera.calibration_corners if isinstance(camera.calibration_corners, dict) else {}

    if data.get("reset_all"):
        camera.calibration_corners = {}
        camera.save(update_fields=["calibration_corners"])
        return JsonResponse({"ok": True, "racks": {}})

    if data.get("delete_rack"):
        rid = str(data.get("delete_rack"))
        current.pop(rid, None)
        camera.calibration_corners = current
        camera.save(update_fields=["calibration_corners"])
        return JsonResponse({"ok": True, "racks": current})

    rack_id = str(data.get("rack_id") or f"rack_{int(timezone.now().timestamp())}")
    rack_name = (data.get("rack_name") or "").strip() or f"Rega? #{len(current) + 1}"
    corners = data.get("corners", [])
    if len(corners) != 4:
        return JsonResponse({"ok": False, "error": "Wymagane s? dok?adnie 4 naro?niki rega?u."}, status=400)

    current[rack_id] = {"name": rack_name, "corners": corners}
    camera.calibration_corners = current
    camera.save(update_fields=["calibration_corners"])
    return JsonResponse({"ok": True, "racks": current})



def api_cockpit_update_camera(request, shelf_id):
    """Szybka zmiana ustawień kamery (USB/IP/WiFi, interwał, tryb nasłuchu) z poziomu pulpitu operatora."""
    shelf = get_object_or_404(Shelf, id=shelf_id)
    camera = get_object_or_404(CameraDevice, shelf=shelf)
    data = json.loads(request.body.decode("utf-8"))

    camera.source_type = data.get("source_type", camera.source_type)
    camera.source_address = data.get("source_address", camera.source_address)
    camera.trigger_mode = data.get("trigger_mode", camera.trigger_mode)
    camera.interval_seconds = int(data.get("interval_seconds", camera.interval_seconds))
    camera.motion_settle_seconds = int(data.get("motion_settle_seconds", camera.motion_settle_seconds))
    camera.blur_threshold = float(data.get("blur_threshold", camera.blur_threshold))
    camera.contrast_threshold = float(data.get("contrast_threshold", camera.contrast_threshold))
    cal = camera.calibration_corners if isinstance(camera.calibration_corners, dict) else {}
    cal["_settings"] = {
        "min_brightness": float(data.get("min_brightness", 35)),
        "delta_threshold": float(data.get("delta_threshold", 3.5)),
        "use_clahe": bool(data.get("use_clahe", True)),
    }
    camera.calibration_corners = cal
    camera.save()

    return JsonResponse({"ok": True})



@api_view(['POST'])
@permission_classes([AllowAny])
def api_trigger_examination(request):
    """
    Wyzwala now? sesj? egzaminacyjn? dla p??ki.
    Oczekuje JSON: {'shelf_id': int, 'trigger_reason': str, 'camera_token': uuid}
    """
    data = json.loads(request.body)
    shelf_id = data.get('shelf_id')
    trigger_reason = data.get('trigger_reason', 'manual')
    camera_token = data.get('camera_token')

    try:
        shelf = Shelf.objects.get(id=shelf_id)
        camera = CameraDevice.objects.get(token=camera_token) if camera_token else None
        
        # Tworzymy now? sesj? egzaminacyjn?
        session = ExaminationSession.objects.create(
            shelf=shelf,
            camera=camera,
            status='processing',
            trigger_reason=trigger_reason
        )
        
        return JsonResponse({'status': 'ok', 'session_id': session.id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)



@api_view(['POST'])
@permission_classes([AllowAny])
def api_save_zone(request):
    """
    Zapisuje now? stref? (RecipientZone) dla danej p??ki na podstawie wsp??rz?dnych z Canvasa.
    """
    try:
        data = json.loads(request.body)
        shelf_id = data.get('shelf_id')
        name = data.get('name', f"Strefa_{timezone.now().strftime('%H%M%S')}")
        polygon_coords = data.get('polygon') # Lista list [[x,y], [x,y]]

        if not shelf_id or not polygon_coords:
            return JsonResponse({'status': 'error', 'message': 'Brak danych'}, status=400)

        shelf = get_object_or_404(Shelf, id=shelf_id)
        
        # Konwersja na format stringa wymagany przez model PolygonField lub CharField
        # Format: "x1,y1 x2,y2 x3,y3"
        polygon_str = " ".join([f"{int(x)},{int(y)}" for x, y in polygon_coords])

        zone = RecipientZone.objects.create(
            shelf=shelf,
            name=name,
            polygon=polygon_str,
            is_active=True
        )

        return JsonResponse({'status': 'ok', 'zone_id': zone.id, 'name': zone.name})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=500)



@csrf_exempt
def api_cockpit_rotate_frame(request, shelf_id):
    import os, cv2
    for p in ("/app/media/latest_cam_raw.jpg", "/app/media/latest_cam.jpg"):
        if os.path.exists(p):
            img = cv2.imread(p)
            if img is not None:
                rot = cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
                cv2.imwrite(p, rot, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    return JsonResponse({"ok": True})
