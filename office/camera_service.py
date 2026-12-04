from django.core.cache import cache
import base64
import time
import cv2
import numpy as np
from django.utils import timezone


def parse_camera_source(camera_device):
    """Zamienia konfigurację z bazy na źródło rozumiane przez OpenCV."""
    addr = (camera_device.source_address or "").strip()
    if camera_device.source_type == "usb":
        try:
            return int(addr)
        except ValueError:
            return 0
    return addr


def evaluate_image_health(frame, camera_device):
    """
    Diagnostyka obiektywu:
    1. Ostrość / zabrudzenie (wariancja Laplasjanu)
    2. Zadymienie / zasłonięcie / mgła (odchylenie standardowe kontrastu)
    3. Oświetlenie (średnia jasność)
    """
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    contrast_score = float(np.std(gray))
    brightness_score = float(np.mean(gray))

    issues = []
    if brightness_score < camera_device.min_brightness:
        issues.append(f"ZBYT CIEMNO ({brightness_score:.0f} < {camera_device.min_brightness:.0f})")
    if contrast_score < camera_device.contrast_threshold:
        issues.append(f"ZADYMIENIE / ZASŁONIĘCIE (kontrast {contrast_score:.1f} < {camera_device.contrast_threshold:.1f})")
    if blur_score < camera_device.blur_threshold:
        issues.append(f"BRUDNY OBIEKTYW / BRAK OSTROŚCI ({blur_score:.0f} < {camera_device.blur_threshold:.0f})")

    is_healthy = len(issues) == 0
    message = "OBIEKTYW CZYSTY I SKALIBROWANY" if is_healthy else " | ".join(issues)

    camera_device.is_healthy = is_healthy
    camera_device.last_health_message = message[:255]
    camera_device.last_blur_score = round(blur_score, 1)
    camera_device.last_contrast_score = round(contrast_score, 1)
    camera_device.last_brightness_score = round(brightness_score, 1)
    camera_device.last_checked_at = timezone.now()
    camera_device.save(update_fields=[
        "is_healthy", "last_health_message", "last_blur_score",
        "last_contrast_score", "last_brightness_score", "last_checked_at"
    ])

    return {
        "is_healthy": is_healthy,
        "message": message,
        "blur": round(blur_score, 1),
        "contrast": round(contrast_score, 1),
        "brightness": round(brightness_score, 1),
    }


def calculate_polygon_area_pct(points):
    """Oblicza pole wielokąta (w % kadru 0-100x0-100) dla 4 lub więcej wierzchołków."""
    if not points or len(points) < 4:
        return 0.0
    pts = np.array(points, dtype=np.float32)
    area = float(cv2.contourArea(pts))
    # Maksymalne pole całego obrazu w układzie procentowym to 100 * 100 = 10000
    area_pct = (area / 10000.0) * 100.0
    return round(area_pct, 2)


def detect_human_presence(prev_frame, curr_frame, motion_threshold=5000):
    """Wykrywa obecność człowieka / ruch przed regałem (porównanie dwóch klatek)."""
    if prev_frame is None or curr_frame is None:
        return False, 0
    g1 = cv2.GaussianBlur(cv2.cvtColor(prev_frame, cv2.COLOR_BGR2GRAY), (21, 21), 0)
    g2 = cv2.GaussianBlur(cv2.cvtColor(curr_frame, cv2.COLOR_BGR2GRAY), (21, 21), 0)
    diff = cv2.absdiff(g1, g2)
    _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
    changed_pixels = int(cv2.countNonZero(thresh))
    return changed_pixels > motion_threshold, changed_pixels


def capture_and_analyze_frame(camera_device, zones_data):
    """
    Pobiera dwie krótkie klatki ze źródła (do wykrycia ruchu ludzi),
    sprawdza zdrowie obiektywu, sprawdza zmiany w wielokątach półek i generuje podgląd HUD.
    """
    source = parse_camera_source(camera_device)
    cap = cv2.VideoCapture(source)
    if not cap.isOpened():
        camera_device.is_healthy = False
        camera_device.last_health_message = f"BRAK POŁĄCZENIA ZE ŹRÓDŁEM: {source}"
        camera_device.last_checked_at = timezone.now()
        camera_device.save(update_fields=["is_healthy", "last_health_message", "last_checked_at"])
        return {
            "ok": False,
            "error": camera_device.last_health_message,
        }

    ret1, frame1 = cap.read()
    time.sleep(0.25)
    ret2, frame2 = cap.read()
    cap.release()

    if not ret2 or frame2 is None:
        return {"ok": False, "error": "Kamera połączona, ale nie zwraca klatek wideo."}

    h, w, _ = frame2.shape
    health = evaluate_image_health(frame2, camera_device)
    human_present, motion_px = detect_human_presence(
        frame1 if ret1 else None, frame2, camera_device.motion_threshold
    )

    # Analiza wypełnienia / zmian wewnątrz każdej strefy (wielokąta)
    gray = cv2.cvtColor(frame2, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)

    zone_statuses = []
    mapping_valid = True

    for z in zones_data:
        pts_pct = z.get("polygon_points") or []
        if len(pts_pct) < 4:
            # Fallback do prostokąta jeśli nie wyklikano jeszcze wielokąta
            x, y, zw, zh = z["x_pct"], z["y_pct"], z["w_pct"], z["h_pct"]
            if zw > 0 and zh > 0:
                pts_pct = [[x, y], [x + zw, y], [x + zw, y + zh], [x, y + zh]]

        area_pct = calculate_polygon_area_pct(pts_pct)
        if len(pts_pct) < 4 or area_pct <= 0.1:
            mapping_valid = False

        # Maska wielokąta w pikselach
        mask = np.zeros((h, w), dtype=np.uint8)
        if len(pts_pct) >= 4:
            pts_px = np.array([[int(p[0] * w / 100.0), int(p[1] * h / 100.0)] for p in pts_pct], dtype=np.int32)
            cv2.fillPoly(mask, [pts_px], 255)

            # Gęstość krawędzi w półce (wykrywa obecność kartek / bałaganu)
            zone_edges = cv2.bitwise_and(edges, edges, mask=mask)
            zone_area_px = max(1, cv2.countNonZero(mask))
            edge_density = (cv2.countNonZero(zone_edges) / zone_area_px) * 100.0
        else:
            edge_density = 0.0

        # Budowanie komunikatu operatora
        slot_label = f"Półka #{z['slot_number']}" if z.get("slot_number") else z["name"]
        if human_present:
            status_text = f"{slot_label}: Wstrzymano (obecność człowieka przed regałem)"
            state_code = "PAUSED_HUMAN"
        elif z.get("pending_letter"):
            info = z["pending_letter"]
            if edge_density > 4.5:
                status_text = f"W {slot_label} oczekuje pismo dla {info['recipient']} (termin: {info['due_date']}) + wykryto kolejne kartki"
                state_code = "OCCUPIED_EXTRA"
            else:
                status_text = f"W {slot_label} oczekuje pismo dla {info['recipient']} (termin: {info['due_date']})"
                state_code = "OCCUPIED"
        else:
            if edge_density > 6.5:
                status_text = f"{slot_label}: Wykryłem bałagan / niezarejestrowane kartki!"
                state_code = "CHAOS"
            elif edge_density > 2.2:
                status_text = f"{slot_label}: Wykryłem zmianę: dołożenie nowych kartek"
                state_code = "NEW_PAPERS"
            else:
                status_text = f"{slot_label}: Pusta, gotowa do odbioru"
                state_code = "EMPTY"

        zone_statuses.append({
            "zone_id": z["id"],
            "name": slot_label,
            "recipient": z["recipient_name"],
            "vertices_count": len(pts_pct),
            "area_pct": area_pct,
            "edge_density": round(edge_density, 2),
            "state_code": state_code,
            "status_text": status_text,
            "polygon_points": pts_pct,
        })

    # Kodujemy surową klatkę do Base64 JPEG (nakładki rysuje interaktywny Canvas po stronie operatora)
    _, buffer = cv2.imencode(".jpg", frame2, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
    open("/app/media/latest_cam.jpg","wb").write(buffer.tobytes()); img_base64 = base64.b64encode(buffer).decode("utf-8")

    return {
        "ok": True,
        "image_b64": f"data:image/jpeg;base64,{img_base64}",
        "resolution": f"{w}x{h}",
        "health": health,
        "human_present": human_present,
        "motion_px": motion_px,
        "mapping_valid": mapping_valid,
        "zones": zone_statuses,
        "calibration_corners": camera_device.calibration_corners or [],
    }

def apply_perspective_calibration(frame, calibration_corners):
    """Prostuje perspektywę regału na podstawie 4 narożników kalibracyjnych (w % kadru)."""
    if not calibration_corners or len(calibration_corners) != 4:
        return frame
    h, w, _ = frame.shape
    src_pts = np.array([[p[0] * w / 100.0, p[1] * h / 100.0] for p in calibration_corners], dtype=np.float32)
    dst_pts = np.array([[0, 0], [w, 0], [w, h], [0, h]], dtype=np.float32)
    matrix = cv2.getPerspectiveTransform(src_pts, dst_pts)
    return cv2.warpPerspective(frame, matrix, (w, h))

def save_live_cockpit_snapshot(shelf_id, payload):
    import json, os, time
    os.makedirs("/app/media", exist_ok=True)
    payload["saved_ts"] = time.time()
    with open(f"/app/media/live_cockpit_{shelf_id}.json", "w", encoding="utf-8") as f:
        json.dump(payload, f)


def load_live_cockpit_snapshot(shelf_id, max_age=10):
    import json, os, time
    path = f"/app/media/live_cockpit_{shelf_id}.json"
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if time.time() - data.get("saved_ts", 0) <= max_age:
            return data
    except Exception:
        pass
    return None


def analyze_uploaded_frame(frame_bytes, camera_device, zones_data):
    nparr = np.frombuffer(frame_bytes, np.uint8)
    frame = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    if frame is None:
        return {"ok": False, "error": "Błąd dekodowania klatki."}
    h, w, _ = frame.shape
    health = evaluate_image_health(frame, camera_device)
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 150)
    zone_statuses = []
    for z in zones_data:
        pts_pct = z.get("polygon_points") or [[z["x_pct"], z["y_pct"]], [z["x_pct"]+z["w_pct"], z["y_pct"]], [z["x_pct"]+z["w_pct"], z["y_pct"]+z["h_pct"]], [z["x_pct"], z["y_pct"]+z["h_pct"]]]
        area_pct = calculate_polygon_area_pct(pts_pct)
        mask = np.zeros((h, w), dtype=np.uint8)
        if len(pts_pct) >= 4:
            pts_px = np.array([[int(p[0]*w/100.0), int(p[1]*h/100.0)] for p in pts_pct], dtype=np.int32)
            cv2.fillPoly(mask, [pts_px], 255)
            ed = (cv2.countNonZero(cv2.bitwise_and(edges, edges, mask=mask)) / max(1, cv2.countNonZero(mask))) * 100.0
        else:
            ed = 0.0
        lbl = f"Półka #{z['slot_number']}" if z.get("slot_number") else z["name"]
        st = f"{lbl}: Wykryto zmianę ({ed:.1f}%)" if ed > 2.2 else f"{lbl}: Pusta"
        zone_statuses.append({"zone_id": z["id"], "name": lbl, "recipient": z["recipient_name"], "vertices_count": len(pts_pct), "area_pct": area_pct, "edge_density": round(ed, 2), "state_code": "CHAOS" if ed > 2.2 else "EMPTY", "status_text": st, "polygon_points": pts_pct})
    _, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
    open("/app/media/latest_cam.jpg", "wb").write(buf.tobytes())
    b64 = base64.b64encode(buf).decode("utf-8")
    return {"ok": True, "image_b64": f"data:image/jpeg;base64,{b64}", "resolution": f"{w}x{h}", "health": health, "human_present": False, "motion_px": 0, "mapping_valid": True, "zones": zone_statuses, "calibration_corners": camera_device.calibration_corners or []}


def warp_frame_with_calibration(frame_bgr, corners):
    """Wycina i prostuje perspektyw? rega?u na podstawie 4 naro?nik?w (LG, PG, PD, LD)."""
    if not corners or len(corners) != 4:
        return frame_bgr
    try:
        import numpy as np
        pts = np.array(corners, dtype="float32")
        # Sortowanie punkt?w: LG, PG, PD, LD
        s = pts.sum(axis=1)
        diff = np.diff(pts, axis=1)
        rect = np.zeros((4, 2), dtype="float32")
        rect[0] = pts[np.argmin(s)]
        rect[2] = pts[np.argmax(s)]
        rect[1] = pts[np.argmin(diff)]
        rect[3] = pts[np.argmax(diff)]
        (tl, tr, br, bl) = rect
        wA = np.linalg.norm(br - bl)
        wB = np.linalg.norm(tr - tl)
        maxW = max(int(max(wA, wB)), 320)
        hA = np.linalg.norm(tr - br)
        hB = np.linalg.norm(tl - bl)
        maxH = max(int(max(hA, hB)), 240)
        dst = np.array([[0, 0], [maxW - 1, 0], [maxW - 1, maxH - 1], [0, maxH - 1]], dtype="float32")
        M = cv2.getPerspectiveTransform(rect, dst)
        warped = cv2.warpPerspective(frame_bgr, M, (maxW, maxH))
        kernel = np.array([[0, -1, 0], [-1, 5, -1], [0, -1, 0]], dtype="float32")
        return cv2.filter2D(warped, -1, kernel)
    except Exception:
        return frame_bgr
