import os, smtplib
from email.message import EmailMessage
from pathlib import Path
from dotenv import load_dotenv


def _load_mail_env() -> None:
    load_dotenv()
    extra_env = os.getenv("ALGO_EXTRA_ENV_FILE", "").strip()
    if extra_env:
        ep = Path(extra_env).expanduser()
        if ep.exists():
            load_dotenv(ep, override=False)


def send_feed_email(txt_path: Path, subject_prefix: str = "My Own Algorithm - Napi Hírfolyam") -> bool:
    _load_mail_env()
    to_addr = (os.getenv("ALGO_EMAIL_TO") or os.getenv("EMAIL_TO") or os.getenv("MAIL_TO") or "").strip()
    user = (os.getenv("ALGO_SMTP_USER") or os.getenv("SMTP_USER") or os.getenv("GMAIL_USER") or to_addr).strip()
    pwd = (os.getenv("ALGO_SMTP_PASS") or os.getenv("SMTP_PASS") or os.getenv("GMAIL_APP_PASSWORD") or "").strip()
    host = (os.getenv("SMTP_HOST") or "smtp.gmail.com").strip()
    port = int(os.getenv("SMTP_PORT") or 465)
    if not (to_addr and user and pwd):
        print("[EMAIL] Kimaradt: hiányzó SMTP hitelesítés (.env vagy ALGO_EXTRA_ENV_FILE: SMTP_USER, SMTP_PASS, ALGO_EMAIL_TO).")
        return False
    body = txt_path.read_text(encoding="utf-8")
    msg = EmailMessage()
    msg["Subject"] = f"{subject_prefix} ({txt_path.stem.replace('feed-', '')})"
    msg["From"] = user
    msg["To"] = to_addr
    msg.set_content(body)
    msg.add_attachment(body.encode("utf-8"), maintype="text", subtype="plain", filename=txt_path.name)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as s:
                s.login(user, pwd)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as s:
                s.starttls()
                s.login(user, pwd)
                s.send_message(msg)
        print(f"[EMAIL] Sikeresen elküldve: {to_addr} ({txt_path.name})")
        return True
    except Exception as exc:
        print(f"[EMAIL-HIBA] Nem sikerült elküldeni: {exc}")
        return False
