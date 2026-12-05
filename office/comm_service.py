from .models import VoiceMessageTemplate
import email
from email.header import decode_header
from email.message import EmailMessage
import imaplib
import json
import logging
import re
import smtplib
import ssl
import urllib.request

from django.utils import timezone

from .models import CommunicationSettings, DispatchMessage, DocumentDispatch, Recipient

logger = logging.getLogger(__name__)
CASE_TAG_RE = re.compile(r"\[OMNIPOST\s*#(\d+)\]", re.IGNORECASE)


def _decode_mime_header(value: str) -> str:
    if not value:
        return ""
    decoded = []
    for chunk, encoding in decode_header(value):
        if isinstance(chunk, bytes):
            decoded.append(chunk.decode(encoding or "utf-8", errors="replace"))
        else:
            decoded.append(chunk)
    return "".join(decoded)


def _extract_email_body(msg: email.message.Message) -> str:
    body = ""
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition") or ""):
                payload = part.get_payload(decode=True)
                if payload:
                    body = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                    break
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            body = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")

    lines = []
    for line in body.splitlines():
        s = line.strip()
        if s.startswith(">"):
            continue
        if (s.startswith("W dniu ") and s.endswith("napisał(a):")) or (s.startswith("On ") and s.endswith("wrote:")):
            break
        lines.append(line)
    return "\n".join(lines).strip()


def _http_json_request(url: str, payload: dict = None, headers: dict = None, timeout: int = 12) -> dict:
    req_headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw else {}



def render_dispatch_text(dispatch) -> str:
    tpl = getattr(dispatch.recipient, "notification_template", None) or VoiceMessageTemplate.ensure_defaults()
    due_str = dispatch.due_at.strftime("%Y-%m-%d %H:%M") if dispatch.due_at else "jak najszybciej"
    zone_label = (getattr(dispatch.zone, "name", "") or str(dispatch.zone)) if dispatch.zone else "wyznaczonej"
    text = tpl.render_for(
        recipient_name=dispatch.recipient.name,
        title=dispatch.title,
        case_tag=dispatch.case_tag,
        zone_label=zone_label,
        due_str=due_str,
    )
    if dispatch.notes:
        text += f" | Uwagi: {dispatch.notes}"
    return text


class CommunicationRouter:
    """Centralny router wysyłki powiadomień i odbioru odpowiedzi zwrotnych."""

    def __init__(self, settings_obj: CommunicationSettings = None):
        self.cfg = settings_obj or CommunicationSettings.get_solo()

    def send_email(self, to_email: str, subject: str, body: str) -> tuple[bool, str]:
        if not self.cfg.smtp_enabled:
            return False, "SMTP jest wyłączony w ustawieniach."
        if not (self.cfg.smtp_host and to_email):
            return False, "Brak hosta SMTP lub adresu e-mail odbiorcy."
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = self.cfg.smtp_from_email or self.cfg.smtp_username
        msg["To"] = to_email
        msg.set_content(body)
        try:
            if self.cfg.smtp_use_ssl:
                with smtplib.SMTP_SSL(self.cfg.smtp_host, self.cfg.smtp_port, context=ssl.create_default_context(), timeout=15) as server:
                    if self.cfg.smtp_username:
                        server.login(self.cfg.smtp_username, self.cfg.smtp_password)
                    server.send_message(msg)
            else:
                with smtplib.SMTP(self.cfg.smtp_host, self.cfg.smtp_port, timeout=15) as server:
                    server.ehlo()
                    if self.cfg.smtp_use_tls:
                        server.starttls(context=ssl.create_default_context())
                        server.ehlo()
                    if self.cfg.smtp_username:
                        server.login(self.cfg.smtp_username, self.cfg.smtp_password)
                    server.send_message(msg)
            return True, "Wysłano e-mail pomyślnie."
        except Exception as exc:
            logger.exception("Błąd wysyłki SMTP")
            return False, f"Błąd SMTP: {exc}"

    def send_telegram(self, chat_id: str, text: str) -> tuple[bool, str, str]:
        if not self.cfg.telegram_enabled:
            return False, "Telegram jest wyłączony w ustawieniach.", ""
        if not (self.cfg.telegram_bot_token and chat_id):
            return False, "Brak tokenu bota Telegram lub Chat ID odbiorcy.", ""
        url = f"https://telegram.org{self.cfg.telegram_bot_token}/sendMessage"
        try:
            res = _http_json_request(url, payload={"chat_id": chat_id, "text": text})
            if res.get("ok"):
                return True, "Wysłano wiadomość Telegram.", str(res.get("result", {}).get("message_id", ""))
            return False, f"Telegram API błąd: {res}", ""
        except Exception as exc:
            logger.exception("Błąd wysyłki Telegram")
            return False, f"Błąd Telegram: {exc}", ""

    def send_whatsapp(self, phone_number: str, text: str) -> tuple[bool, str, str]:
        if not self.cfg.whatsapp_enabled:
            return False, "WhatsApp jest wyłączony w ustawieniach.", ""
        if not (self.cfg.whatsapp_api_url and self.cfg.whatsapp_api_token and phone_number):
            return False, "Brak URL/Tokenu WhatsApp API lub numeru telefonu.", ""
        clean_phone = re.sub(r"[^\d]", "", phone_number)
        payload = {"messaging_product": "whatsapp", "to": clean_phone, "type": "text", "text": {"body": text}}
        headers = {"Authorization": f"Bearer {self.cfg.whatsapp_api_token}"}
        try:
            res = _http_json_request(self.cfg.whatsapp_api_url, payload=payload, headers=headers)
            ext_id = str(res["messages"][0].get("id", "")) if isinstance(res.get("messages"), list) and res["messages"] else ""
            return True, "Wysłano wiadomość WhatsApp.", ext_id
        except Exception as exc:
            logger.exception("Błąd wysyłki WhatsApp")
            return False, f"Błąd WhatsApp: {exc}", ""

    def notify_dispatch(self, dispatch: DocumentDispatch, custom_message: str = "") -> dict:
        recipient = dispatch.recipient
        zone_label = str(dispatch.zone) if dispatch.zone else "Nieprzypisana przegródka"
        due_str = timezone.localtime(dispatch.due_at).strftime("%Y-%m-%d %H:%M") if dispatch.due_at else "Brak określonego terminu"
        subject = f"{dispatch.case_tag} Nowy dokument do odbioru: {dispatch.title}"
        body = custom_message.strip() or (
            f"Dzień dobry {recipient.first_name},\n\n"
            f"W Twojej przegródce ({zone_label}) umieszczono nowy dokument / przesyłkę:\n"
            f" Sprawa: {dispatch.case_tag}\n"
            f" Dokument: {dispatch.title}\n"
            f" Termin odbioru: {due_str}\n"
            f"{f' Uwagi: {dispatch.notes}' if dispatch.notes else ''}\n\n"
            f"Możesz odpowiedzieć bezpośrednio na tę wiadomość (zachowując identyfikator {dispatch.case_tag})."
        )
        pref = recipient.preferred_channel
        channels = ["email", "telegram", "whatsapp"] if pref not in ("email", "telegram", "whatsapp") else [pref]
        results = {}
        any_success = False
        for ch in channels:
            if ch == "email" and recipient.email:
                ok, info = self.send_email(recipient.email, subject, body)
                results["email"] = {"ok": ok, "detail": info}
                if ok:
                    any_success = True
                    DispatchMessage.objects.create(dispatch=dispatch, direction="outbound", channel="email", sender_label=self.cfg.smtp_from_email or "System OmniPost", subject=subject, body=body, is_read=True)
            elif ch == "telegram" and recipient.telegram_chat_id:
                ok, info, ext_id = self.send_telegram(recipient.telegram_chat_id, f"{subject}\n\n{body}")
                results["telegram"] = {"ok": ok, "detail": info}
                if ok:
                    any_success = True
                    DispatchMessage.objects.create(dispatch=dispatch, direction="outbound", channel="telegram", sender_label="Telegram Bot", subject=subject, body=body, external_id=ext_id, is_read=True)
            elif ch == "whatsapp" and recipient.whatsapp_number:
                ok, info, ext_id = self.send_whatsapp(recipient.whatsapp_number, f"{subject}\n\n{body}")
                results["whatsapp"] = {"ok": ok, "detail": info}
                if ok:
                    any_success = True
                    DispatchMessage.objects.create(dispatch=dispatch, direction="outbound", channel="whatsapp", sender_label="WhatsApp Business", subject=subject, body=body, external_id=ext_id, is_read=True)
        if any_success and dispatch.status in ("registered", "confirmed_on_shelf"):
            dispatch.status = "notified"
            dispatch.save(update_fields=["status", "updated_at"])
        return {"any_success": any_success, "results": results}

    def _register_inbound_reply(self, dispatch: DocumentDispatch, channel: str, sender_label: str, body: str, subject: str = "", external_id: str = "") -> bool:
        if external_id and DispatchMessage.objects.filter(channel=channel, external_id=external_id).exists():
            return False
        DispatchMessage.objects.create(dispatch=dispatch, direction="inbound", channel=channel, sender_label=sender_label, subject=subject, body=body.strip() or "(Pusta wiadomość)", external_id=external_id, is_read=False)
        if dispatch.status != "picked_up":
            dispatch.status = "replied"
            dispatch.save(update_fields=["status", "updated_at"])
        return True

    def _resolve_dispatch(self, text: str, subject: str = "", recipient: Recipient = None):
        match = CASE_TAG_RE.search(f"{subject}\n{text}")
        if match:
            disp = DocumentDispatch.objects.filter(pk=int(match.group(1))).first()
            if disp:
                return disp
        if recipient:
            return DocumentDispatch.objects.filter(recipient=recipient).exclude(status="picked_up").order_by("-updated_at").first()
        return None

    def poll_imap_replies(self) -> dict:
        if not (self.cfg.imap_enabled and self.cfg.imap_host and self.cfg.imap_username):
            return {"ok": False, "imported": 0, "detail": "IMAP nie jest skonfigurowany."}
        imported = 0
        try:
            mail = imaplib.IMAP4_SSL(self.cfg.imap_host, self.cfg.imap_port) if self.cfg.imap_use_ssl else imaplib.IMAP4(self.cfg.imap_host, self.cfg.imap_port)
            mail.login(self.cfg.imap_username, self.cfg.imap_password)
            mail.select(self.cfg.imap_folder or "INBOX")
            status, data = mail.search(None, "UNSEEN")
            if status != "OK":
                mail.logout()
                return {"ok": False, "imported": 0, "detail": "Błąd wyszukiwania UNSEEN w IMAP."}
            for num in data[0].split():
                res_status, msg_data = mail.fetch(num, "(RFC822)")
                if res_status != "OK":
                    continue
                msg = email.message_from_bytes(msg_data[0][1])
                subject = _decode_mime_header(msg.get("Subject", ""))
                sender = _decode_mime_header(msg.get("From", ""))
                message_id = (msg.get("Message-ID") or "").strip()
                body = _extract_email_body(msg)
                em = re.search(r"[\w\.-]+@[\w\.-]+\.\w+", sender)
                recipient = Recipient.objects.filter(email__iexact=em.group(0)).first() if em else None
                dispatch = self._resolve_dispatch(body, subject=subject, recipient=recipient)
                if dispatch and self._register_inbound_reply(dispatch, "email", sender, body, subject=subject, external_id=message_id):
                    imported += 1
            mail.logout()
            return {"ok": True, "imported": imported, "detail": f"Pobrano {imported} odpowiedzi e-mail."}
        except Exception as exc:
            logger.exception("Błąd odbioru IMAP")
            return {"ok": False, "imported": imported, "detail": f"Błąd IMAP: {exc}"}

    def process_telegram_update(self, update: dict) -> bool:
        message = update.get("message") or update.get("edited_message")
        if not message:
            return False
        chat = message.get("chat", {})
        chat_id = str(chat.get("id", ""))
        username = chat.get("username", "")
        text = message.get("text") or message.get("caption") or ""
        msg_id = f"tg_{update.get('update_id')}_{message.get('message_id')}"
        recipient = Recipient.objects.filter(telegram_chat_id=chat_id).first() if chat_id else None
        if not recipient and username:
            recipient = Recipient.objects.filter(telegram_chat_id__iexact=f"@{username}").first()
        dispatch = None
        reply_to = message.get("reply_to_message")
        if reply_to:
            orig_msg = DispatchMessage.objects.filter(channel="telegram", external_id=str(reply_to.get("message_id", ""))).first()
            if orig_msg:
                dispatch = orig_msg.dispatch
        if not dispatch:
            dispatch = self._resolve_dispatch(text, recipient=recipient)
        if not dispatch:
            return False
        sender_label = f"{chat.get('first_name', '')} {chat.get('last_name', '')}".strip() or f"Telegram ({chat_id})"
        return self._register_inbound_reply(dispatch, "telegram", sender_label, text, external_id=msg_id)

    def poll_telegram_replies(self) -> dict:
        if not (self.cfg.telegram_enabled and self.cfg.telegram_bot_token):
            return {"ok": False, "imported": 0, "detail": "Telegram nie jest skonfigurowany."}
        offset = (self.cfg.telegram_last_update_id or 0) + 1
        url = f"https://telegram.org{self.cfg.telegram_bot_token}/getUpdates?offset={offset}&timeout=2"
        imported = 0
        try:
            res = _http_json_request(url)
            if not res.get("ok"):
                return {"ok": False, "imported": 0, "detail": f"Błąd Telegram getUpdates: {res}"}
            max_id = self.cfg.telegram_last_update_id or 0
            for upd in res.get("result", []):
                uid = int(upd.get("update_id", 0))
                max_id = max(max_id, uid)
                if self.process_telegram_update(upd):
                    imported += 1
            if max_id > (self.cfg.telegram_last_update_id or 0):
                self.cfg.telegram_last_update_id = max_id
                self.cfg.save(update_fields=["telegram_last_update_id"])
            return {"ok": True, "imported": imported, "detail": f"Pobrano {imported} wiadomości z Telegrama."}
        except Exception as exc:
            logger.exception("Błąd pollingu Telegram")
            return {"ok": False, "imported": imported, "detail": f"Błąd Telegram: {exc}"}

    def process_whatsapp_webhook(self, payload: dict) -> int:
        imported = 0
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                for msg in change.get("value", {}).get("messages", []):
                    from_num = re.sub(r"[^\d]", "", str(msg.get("from", "")))
                    ext_id = f"wa_{msg.get('id', '')}"
                    text = msg.get("text", {}).get("body", "") if msg.get("type") == "text" else msg.get("button", {}).get("text", "")
                    recipient = Recipient.objects.filter(whatsapp_number__icontains=from_num[-9:]).first() if from_num else None
                    dispatch = self._resolve_dispatch(text, recipient=recipient)
                    if dispatch and self._register_inbound_reply(dispatch, "whatsapp", f"WhatsApp (+{from_num})", text, external_id=ext_id):
                        imported += 1
        return imported

    def sync_all_inbound(self) -> dict:
        email_res = self.poll_imap_replies() if self.cfg.imap_enabled else {"ok": True, "imported": 0, "detail": "IMAP wyłączony"}
        tg_res = self.poll_telegram_replies() if self.cfg.telegram_enabled else {"ok": True, "imported": 0, "detail": "Telegram wyłączony"}
        return {"email": email_res, "telegram": tg_res, "total_imported": email_res.get("imported", 0) + tg_res.get("imported", 0)}
