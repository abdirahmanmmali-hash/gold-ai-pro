"""Alerts to Gmail, Telegram and/or ntfy (phone push). Any you configure are used.
Test all: python -m app.notify"""
import json, smtplib, ssl, urllib.request
from email.message import EmailMessage
from app import config

def configured():
    c = []
    if config.TG_TOKEN and config.TG_CHAT: c.append("telegram")
    if config.GMAIL_USER and config.GMAIL_PASS: c.append("email")
    if config.NTFY_TOPIC: c.append("ntfy")
    return c

def tg_api(method, payload):
    req = urllib.request.Request(f"https://api.telegram.org/bot{config.TG_TOKEN}/{method}",
        data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req, timeout=20))

def _telegram(subject, text, buttons=None):
    p = {"chat_id": config.TG_CHAT, "text": text}
    if buttons:                                   # [[("label", "callback data"), ...], ...]
        p["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]}
    tg_api("sendMessage", p)

def _email(subject, text):
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = subject, config.GMAIL_USER, config.EMAIL_TO
    m.set_content(text)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=20) as s:
        s.login(config.GMAIL_USER, config.GMAIL_PASS)
        s.send_message(m)

def _ntfy(subject, text):
    title = subject.encode("ascii", "ignore").decode()
    req = urllib.request.Request(f"https://ntfy.sh/{config.NTFY_TOPIC}", data=text.encode(),
        headers={"Title": title, "Priority": "high", "Tags": "chart_with_upwards_trend"})
    urllib.request.urlopen(req, timeout=15)

def send(text, subject=None, buttons=None):
    """Returns {channel: 'ok' | error text}. Never raises. `buttons` only show on Telegram."""
    subject = subject or text.splitlines()[0][:120]
    print("[alert]", text.replace("\n", " | "))
    out = {}
    for name, fn in (("telegram", _telegram), ("email", _email), ("ntfy", _ntfy)):
        if name not in configured():
            continue
        try:
            fn(subject, text, buttons) if name == "telegram" else fn(subject, text)
            out[name] = "ok"
        except Exception as e:
            out[name] = f"failed: {e}"
            print(f"[{name}] failed: {e}")
    if not out:
        print("[alert] no notification channel configured (see .env)")
    return out

if __name__ == "__main__":
    print(send("Gold AI Pro test: alerts are working.", "Gold AI Pro test alert") or "No channel configured in .env")
