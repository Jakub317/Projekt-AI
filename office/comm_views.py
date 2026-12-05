from .comm_service import render_dispatch_text
from .models import VoiceMessageTemplate
import asyncio
import json
import urllib.request

from django.contrib import messages
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from .comm_service import CommunicationRouter
from .models import CommunicationSettings, DispatchMessage, DocumentDispatch, Recipient, RecipientZone


def _parse_json_body(request) -> dict:
    try:
        return json.loads(request.body.decode("utf-8") or "{}")
    except Exception:
        return {}


def comm_settings_view(request):
    cfg = CommunicationSettings.get_solo()
    router = CommunicationRouter(cfg)

    if request.method == "POST":
        action = request.POST.get("action", "save_settings")

        if action == "save_settings":
            cfg.smtp_enabled = request.POST.get("smtp_enabled") == "on"
            cfg.smtp_host = request.POST.get("smtp_host", "").strip()
            cfg.smtp_port = int(request.POST.get("smtp_port") or 587)
            cfg.smtp_use_tls = request.POST.get("smtp_use_tls") == "on"
            cfg.smtp_use_ssl = request.POST.get("smtp_use_ssl") == "on"
            cfg.smtp_username = request.POST.get("smtp_username", "").strip()
            if request.POST.get("smtp_password"):
                cfg.smtp_password = request.POST.get("smtp_password")
            cfg.smtp_from_email = request.POST.get("smtp_from_email", "").strip()

            cfg.imap_enabled = request.POST.get("imap_enabled") == "on"
            cfg.imap_host = request.POST.get("imap_host", "").strip()
            cfg.imap_port = int(request.POST.get("imap_port") or 993)
            cfg.imap_use_ssl = request.POST.get("imap_use_ssl") == "on"
            cfg.imap_username = request.POST.get("imap_username", "").strip()
            if request.POST.get("imap_password"):
                cfg.imap_password = request.POST.get("imap_password")
            cfg.imap_folder = request.POST.get("imap_folder", "INBOX").strip() or "INBOX"

            cfg.telegram_enabled = request.POST.get("telegram_enabled") == "on"
            cfg.telegram_bot_token = request.POST.get("telegram_bot_token", "").strip()

            cfg.whatsapp_enabled = request.POST.get("whatsapp_enabled") == "on"
            cfg.whatsapp_api_url = request.POST.get("whatsapp_api_url", "").strip()
            if request.POST.get("whatsapp_api_token"):
                cfg.whatsapp_api_token = request.POST.get("whatsapp_api_token").strip()
            cfg.whatsapp_verify_token = request.POST.get("whatsapp_verify_token", "").strip()

            cfg.tts_enabled = request.POST.get("tts_enabled") == "on"
            cfg.tts_engine = request.POST.get("tts_engine", "edge_tts")
            cfg.tts_voice = request.POST.get("tts_voice", "pl-PL-ZofiaNeural").strip()
            cfg.tts_rate = float(request.POST.get("tts_rate") or 1.0)
            cfg.tts_volume = int(request.POST.get("tts_volume") or 90)
            if request.POST.get("tts_openai_api_key"):
                cfg.tts_openai_api_key = request.POST.get("tts_openai_api_key").strip()
            cfg.save()
            messages.success(request, "Zapisano ustawienia Wielokanałowej Komunikacji i Głosu AI.")
            return redirect("office:comm_settings")

        if action == "save_template":
            tpl_id = request.POST.get("template_id")
            t_name = (request.POST.get("template_name") or "").strip()
            t_body = (request.POST.get("template_body") or "").strip()
            t_def = request.POST.get("template_default") == "on"
            if t_name and t_body:
                if t_def:
                    VoiceMessageTemplate.objects.update(is_default=False)
                if tpl_id:
                    tpl_obj = VoiceMessageTemplate.objects.filter(pk=tpl_id).first()
                    if tpl_obj:
                        tpl_obj.name = t_name
                        tpl_obj.body = t_body
                        if t_def:
                            tpl_obj.is_default = True
                        tpl_obj.save()
                else:
                    VoiceMessageTemplate.objects.update_or_create(
                        name=t_name,
                        defaults={"body": t_body, "is_default": t_def},
                    )
                messages.success(request, f"Zapisano wersję komunikatu: {t_name}")
            return redirect("office:comm_settings")

        if action == "delete_template":
            tpl_id = request.POST.get("template_id")
            if tpl_id:
                VoiceMessageTemplate.objects.filter(pk=tpl_id, is_default=False).delete()
                messages.success(request, "Usunięto wybraną wersję komunikatu.")
            return redirect("office:comm_settings")

        if action == "save_recipients":
            for rec in Recipient.objects.all():
                rec.preferred_channel = request.POST.get(f"channel_{rec.id}", rec.preferred_channel)
                tpl_raw = request.POST.get(f"tpl_{rec.id}")
                rec.notification_template_id = int(tpl_raw) if tpl_raw else None
                rec.email = request.POST.get(f"email_{rec.id}", rec.email).strip()
                rec.telegram_chat_id = request.POST.get(f"tg_{rec.id}", rec.telegram_chat_id).strip()
                rec.whatsapp_number = request.POST.get(f"wa_{rec.id}", rec.whatsapp_number).strip()
                rec.save(update_fields=["preferred_channel", "notification_template", "email", "telegram_chat_id", "whatsapp_number"])
            messages.success(request, "Zaktualizowano kanały komunikacji adresatów.")
            return redirect("office:comm_settings")

        if action == "sync_inbound":
            res = router.sync_all_inbound()
            messages.info(request, f"Synchronizacja zakończona. Zaimportowano nowych odpowiedzi: {res['total_imported']}.")
            return redirect("office:comm_settings")

    context = {
        "cfg": cfg,
        "recipients": Recipient.objects.select_related("notification_template").all().order_by("last_name", "first_name"),
        "templates": VoiceMessageTemplate.objects.all(),
        "zones": RecipientZone.objects.select_related("shelf", "recipient").all(),
        "dispatches": DocumentDispatch.objects.select_related("recipient", "zone").prefetch_related("messages")[:25],
    }
    return render(request, "office/comm_settings.html", context)

@csrf_exempt
@require_http_methods(["POST"])
def api_comm_test(request):
    data = _parse_json_body(request)
    channel = data.get("channel")
    target = (data.get("target") or "").strip()
    router = CommunicationRouter()
    test_text = "[OMNIPOST #0] Wiadomość testowa z systemu OmniPost & SmartShelf AI. Połączenie działa poprawnie!"

    if channel == "email":
        ok, detail = router.send_email(target, "[OMNIPOST #0] Test połączenia SMTP", test_text)
    elif channel == "telegram":
        ok, detail, _ = router.send_telegram(target, test_text)
    elif channel == "whatsapp":
        ok, detail, _ = router.send_whatsapp(target, test_text)
    else:
        return JsonResponse({"ok": False, "detail": "Nieznany kanał testowy."}, status=400)
    return JsonResponse({"ok": ok, "detail": detail})


@csrf_exempt
@require_http_methods(["POST"])
def api_tts_preview(request):
    data = _parse_json_body(request)
    cfg = CommunicationSettings.get_solo()
    engine = data.get("engine") or cfg.tts_engine
    voice = data.get("voice") or cfg.tts_voice or "pl-PL-ZofiaNeural"
    rate = float(data.get("rate") or cfg.tts_rate or 1.0)
    text = (data.get("text") or "Uwaga. Nowy dokument został umieszczony na półce i oczekuje na odbiór.").strip()

    if engine == "edge_tts":
        try:
            import edge_tts
            pct = int(round((rate - 1.0) * 100))
            rate_str = f"{pct:+d}%"

            async def _synth():
                comm = edge_tts.Communicate(text, voice, rate=rate_str)
                chunks = []
                async for chunk in comm.stream():
                    if chunk["type"] == "audio":
                        chunks.append(chunk["data"])
                return b"".join(chunks)

            audio_bytes = asyncio.run(_synth())
            return HttpResponse(audio_bytes, content_type="audio/mpeg")
        except Exception as exc:
            return JsonResponse({"ok": False, "fallback_browser": True, "detail": f"Edge-TTS niedostępny na serwerze ({exc})  używam głosu lokalnego."})

    if engine == "openai" and (data.get("openai_key") or cfg.tts_openai_api_key):
        api_key = data.get("openai_key") or cfg.tts_openai_api_key
        oa_voice = voice if voice in ("alloy", "echo", "fable", "onyx", "nova", "shimmer") else "nova"
        try:
            req = urllib.request.Request(
                "https://openai.com",
                data=json.dumps({"model": "tts-1", "input": text, "voice": oa_voice, "speed": max(0.25, min(4.0, rate))}).encode("utf-8"),
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                return HttpResponse(resp.read(), content_type="audio/mpeg")
        except Exception as exc:
            return JsonResponse({"ok": False, "fallback_browser": True, "detail": f"OpenAI TTS błąd ({exc})"})

    return JsonResponse({"ok": False, "fallback_browser": True, "detail": "Silnik lokalny offline  odtwarzanie po stronie urządzenia."})


@csrf_exempt
def api_telegram_webhook(request):
    if request.method == "POST":
        payload = _parse_json_body(request)
        ok = CommunicationRouter().process_telegram_update(payload)
        return JsonResponse({"ok": True, "processed": ok})
    return JsonResponse({"ok": True})


@csrf_exempt
def api_whatsapp_webhook(request):
    cfg = CommunicationSettings.get_solo()
    if request.method == "GET":
        mode = request.GET.get("hub.mode")
        token = request.GET.get("hub.verify_token")
        challenge = request.GET.get("hub.challenge", "")
        if mode == "subscribe" and token and token == cfg.whatsapp_verify_token:
            return HttpResponse(challenge, content_type="text/plain")
        return HttpResponse("Forbidden", status=403)
    if request.method == "POST":
        payload = _parse_json_body(request)
        count = CommunicationRouter(cfg).process_whatsapp_webhook(payload)
        return JsonResponse({"ok": True, "imported": count})
    return JsonResponse({"ok": False}, status=405)


@csrf_exempt
@require_http_methods(["GET"])
def api_staff_state(request):
    cfg = CommunicationSettings.get_solo()
    recipients = [
        {
            "id": r.id,
            "name": f"{r.first_name} {r.last_name}",
            "email": r.email,
            "telegram_chat_id": r.telegram_chat_id,
            "whatsapp_number": r.whatsapp_number,
            "preferred_channel": r.preferred_channel,
        }
        for r in Recipient.objects.all().order_by("last_name", "first_name")
    ]
    zones = [
        {
            "id": z.id,
            "label": str(z),
            "recipient_id": z.recipient_id,
            "slot_number": z.slot_number,
        }
        for z in RecipientZone.objects.select_related("shelf", "recipient").all()
    ]
    dispatches = []
    for d in DocumentDispatch.objects.select_related("recipient", "zone").prefetch_related("messages")[:40]:
        msgs = [
            {
                "id": m.id,
                "direction": m.direction,
                "channel": m.channel,
                "sender_label": m.sender_label,
                "body": m.body,
                "is_read": m.is_read,
                "created_at": timezone.localtime(m.created_at).strftime("%Y-%m-%d %H:%M"),
            }
            for m in d.messages.all()
        ]
        dispatches.append({
            "id": d.id,
            "case_tag": d.case_tag,
                "spoken_text": render_dispatch_text(d),
            "title": d.title,
            "notes": d.notes,
            "recipient_id": d.recipient_id,
            "recipient_name": str(d.recipient),
            "zone_label": str(d.zone) if d.zone else "",
            "status": d.status,
            "status_display": d.get_status_display(),
            "due_at": timezone.localtime(d.due_at).strftime("%Y-%m-%d %H:%M") if d.due_at else "",
            "created_at": timezone.localtime(d.created_at).strftime("%Y-%m-%d %H:%M"),
            "unread_replies": sum(1 for m in msgs if m["direction"] == "inbound" and not m["is_read"]),
            "messages": msgs,
        })
    return JsonResponse({
        "ok": True,
        "tts": {
            "enabled": cfg.tts_enabled,
            "engine": cfg.tts_engine,
            "voice": cfg.tts_voice,
            "rate": cfg.tts_rate,
            "volume": cfg.tts_volume,
        },
        "recipients": recipients,
        "zones": zones,
        "dispatches": dispatches,
    })


@csrf_exempt
@require_http_methods(["POST"])
def api_staff_create_dispatch(request):
    data = _parse_json_body(request)
    recipient = get_object_or_404(Recipient, pk=data.get("recipient_id"))
    zone_id = data.get("zone_id")
    zone = RecipientZone.objects.filter(pk=zone_id).first() if zone_id else RecipientZone.objects.filter(recipient=recipient).first()
    title = (data.get("title") or "").strip()
    if not title:
        return JsonResponse({"ok": False, "detail": "Tytuł dokumentu jest wymagany."}, status=400)

    due_at = None
    if data.get("due_at"):
        dt = parse_datetime(data["due_at"])
        if dt:
            due_at = timezone.make_aware(dt) if timezone.is_naive(dt) else dt

    dispatch = DocumentDispatch.objects.create(
        recipient=recipient,
        zone=zone,
        title=title,
        notes=(data.get("notes") or "").strip(),
        due_at=due_at,
        status="registered",
    )
    notify_now = data.get("notify_now", True)
    notify_res = CommunicationRouter().notify_dispatch(dispatch) if notify_now else {"any_success": False, "results": {}}
    return JsonResponse({
        "ok": True,
        "dispatch_id": dispatch.id,
        "case_tag": dispatch.case_tag,
        "status": dispatch.status,
        "notify": notify_res,
    })


@csrf_exempt
@require_http_methods(["POST"])
def api_staff_dispatch_action(request, dispatch_id: int):
    dispatch = get_object_or_404(DocumentDispatch, pk=dispatch_id)
    data = _parse_json_body(request)
    action = data.get("action")
    if action == "mark_picked_up":
        dispatch.status = "picked_up"
        dispatch.save(update_fields=["status", "updated_at"])
    elif action == "confirm_on_shelf":
        dispatch.status = "confirmed_on_shelf"
        dispatch.save(update_fields=["status", "updated_at"])
    elif action == "notify":
        res = CommunicationRouter().notify_dispatch(dispatch, custom_message=data.get("message", ""))
        return JsonResponse({"ok": True, "notify": res})
    elif action == "mark_read":
        dispatch.messages.filter(direction="inbound", is_read=False).update(is_read=True)
    return JsonResponse({"ok": True, "status": dispatch.status})


@csrf_exempt
@require_http_methods(["POST"])
def api_staff_sync(request):
    res = CommunicationRouter().sync_all_inbound()
    return JsonResponse({"ok": True, "sync": res})


def staff_desk_view(request):
    return render(request, "office/staff_desk.html")


def tech_check_view(request):
    from .tech_diag import run_full_diagnostics
    return render(request, "office/tech_check.html", {"diag": run_full_diagnostics()})


def api_tech_check(request):
    from .tech_diag import run_full_diagnostics
    return JsonResponse({"ok": True, **run_full_diagnostics()})


def download_staff_client(request):
    import os
    from django.http import FileResponse, HttpResponseNotFound
    exe_path = "/app/media/downloads/OmniPost_Pracownik.exe"
    if not os.path.exists(exe_path):
        return HttpResponseNotFound("Plik OmniPost_Pracownik.exe nie zostal jeszcze zbudowany na serwerze.")
    return FileResponse(open(exe_path, "rb"), as_attachment=True, filename="OmniPost_Pracownik.exe")
