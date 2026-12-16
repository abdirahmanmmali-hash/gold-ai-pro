"""Alerts to Gmail, Telegram and/or ntfy (phone push). Any you configure are used.
Test all: python -m app.notify"""
import json, smtplib, ssl, urllib.request, urllib.error
from email.message import EmailMessage
from app import config

def configured():
    c = []
    if config.TG_TOKEN and config.TG_CHAT: c.append("telegram")
    if config.GMAIL_USER and config.GMAIL_PASS: c.append("email")
    if config.NTFY_TOPIC: c.append("ntfy")
    return c

def tg_api(method, payload, tries=3):
    """Telegram call with retries: their servers sometimes drop a connection."""
    import time
    for i in range(tries):
        try:
            req = urllib.request.Request(f"https://api.telegram.org/bot{config.TG_TOKEN}/{method}",
                data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
            return json.load(urllib.request.urlopen(req, timeout=20))
        except urllib.error.HTTPError:
            raise                                 # a real refusal (bad chat id, etc.): don't retry
        except Exception:
            if i == tries - 1:
                raise
            time.sleep(2 * (i + 1))

def groups():
    """Group chats that also receive every alert: added automatically when YOU add the bot to a group
    (see app/inbox.py), plus any ids in TELEGRAM_GROUP_IDS (comma separated)."""
    ids = [g.strip() for g in (config.TG_GROUPS or "").split(",") if g.strip()]
    try:
        from app import db
        ids += [str(g["id"]) for g in (db.get_state("tg_groups") or [])]
    except Exception:
        pass
    return list(dict.fromkeys(i for i in ids if i != str(config.TG_CHAT)))

def tg_message(chat, text, buttons=None):
    p = {"chat_id": chat, "text": text}
    if buttons:                                   # [[("label", "callback data"), ...], ...]
        p["reply_markup"] = {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in buttons]}
    return tg_api("sendMessage", p)

def shorten(text, n=5):
    """Group version of a long message: at most n short lines, no paragraphs."""
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return "\n".join(l if len(l) <= 160 else l[:157].rsplit(" ", 1)[0] + "…" for l in lines[:n])

def _telegram(subject, text, buttons=None, private=False, group_text=None):
    tg_message(config.TG_CHAT, text, buttons)     # your own chat: full detail + the "I took it" buttons
    if private or not group_text:
        return                                    # group chats only get signals and trade actions
    for g in groups():                            # group chats: short version, no personal buttons
        try:
            tg_message(g, group_text)
        except Exception as e:
            print(f"[telegram] group {g} failed: {e}")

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

def send(text, subject=None, buttons=None, private=False, group_text=None):
    """Returns {channel: 'ok' | error text}. Never raises. `buttons` only show in your own Telegram chat.
    Group chats only receive messages that come with a short `group_text` (signals and trade actions);
    everything else (status, briefings, reports, health) stays in your private chat."""
    subject = subject or text.splitlines()[0][:120]
    print("[alert]", text.replace("\n", " | "))
    out = {}
    for name, fn in (("telegram", _telegram), ("email", _email), ("ntfy", _ntfy)):
        if name not in configured():
            continue
        try:
            fn(subject, text, buttons, private, group_text) if name == "telegram" else fn(subject, text)
            out[name] = "ok"
        except Exception as e:
            out[name] = f"failed: {e}"
            print(f"[{name}] failed: {e}")
    if not out:
        print("[alert] no notification channel configured (see .env)")
    return out

if __name__ == "__main__":
    print(send("Gold AI Pro test: alerts are working.", "Gold AI Pro test alert") or "No channel configured in .env")
