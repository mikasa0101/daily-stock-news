"""Multi-channel notification senders: WeChat (ServerChan / PushPlus / WeCom) + Email."""

from __future__ import annotations

import logging
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import markdown
import requests

logger = logging.getLogger(__name__)


def send_serverchan(title: str, md_content: str) -> bool:
    sendkey = os.getenv("SERVERCHAN_SENDKEY", "").strip()
    if not sendkey:
        return False

    url = f"https://sctapi.ftqq.com/{sendkey}.send"
    try:
        resp = requests.post(
            url,
            data={"title": title[:32], "desp": md_content},
            timeout=20,
        )
        resp.raise_for_status()
        res = resp.json()
        if res.get("code") == 0:
            logger.info("ServerChan push succeeded.")
            return True
        logger.error("ServerChan push failed: %s", res)
    except Exception as exc:
        logger.error("ServerChan push error: %s", exc)
    return False


def send_pushplus(title: str, md_content: str) -> bool:
    token = os.getenv("PUSHPLUS_TOKEN", "").strip()
    if not token:
        return False

    url = "https://www.pushplus.plus/send"
    try:
        resp = requests.post(
            url,
            json={
                "token": token,
                "title": title,
                "content": md_content,
                "template": "markdown",
            },
            timeout=20,
        )
        resp.raise_for_status()
        res = resp.json()
        if res.get("code") == 200:
            logger.info("PushPlus push succeeded.")
            return True
        logger.error("PushPlus push failed: %s", res)
    except Exception as exc:
        logger.error("PushPlus push error: %s", exc)
    return False


def _split_markdown_by_bytes(text: str, max_bytes: int = 3800) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_bytes = 0

    for line in text.splitlines(keepends=True):
        line_bytes = len(line.encode("utf-8"))
        if current_bytes + line_bytes > max_bytes and current:
            chunks.append("".join(current))
            current = [line]
            current_bytes = line_bytes
        else:
            current.append(line)
            current_bytes += line_bytes

    if current:
        chunks.append("".join(current))
    return chunks


def send_wecom(title: str, md_content: str) -> bool:
    webhook = os.getenv("WECOM_WEBHOOK", "").strip()
    if not webhook:
        return False

    # WeCom markdown limit is 4096 bytes per message; split cleanly if longer
    chunks = _split_markdown_by_bytes(md_content, max_bytes=3800)
    ok = True
    for i, chunk in enumerate(chunks, 1):
        try:
            resp = requests.post(
                webhook,
                json={"msgtype": "markdown", "markdown": {"content": chunk}},
                timeout=20,
            )
            resp.raise_for_status()
            res = resp.json()
            if res.get("errcode") != 0:
                logger.error("WeCom push part %d failed: %s", i, res)
                ok = False
        except Exception as exc:
            logger.error("WeCom push part %d error: %s", i, exc)
            ok = False

    if ok:
        logger.info("WeCom push succeeded (%d message(s)).", len(chunks))
    return ok


def send_email(title: str, md_content: str) -> bool:
    host = os.getenv("SMTP_HOST", "").strip()
    port = int(os.getenv("SMTP_PORT", "465").strip() or "465")
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASS", "").strip()
    to_addr = os.getenv("EMAIL_TO", "").strip() or user

    if not (host and user and password and to_addr):
        return False

    html_body = markdown.markdown(md_content, extensions=["tables", "fenced_newlines"])
    styled_html = f"""
    <html>
    <head>
      <meta charset="utf-8">
      <style>
        body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif; line-height: 1.6; color: #222; max-width: 780px; margin: 0 auto; padding: 16px; }}
        h1 {{ font-size: 20px; border-bottom: 2px solid #2b6cb0; padding-bottom: 6px; }}
        h2 {{ font-size: 16px; margin-top: 22px; color: #1a365d; }}
        h3 {{ font-size: 14px; margin-top: 14px; color: #2d3748; }}
        blockquote {{ background: #f7fafc; border-left: 4px solid #4299e1; margin: 10px 0; padding: 8px 12px; color: #4a5568; font-size: 13px; }}
        table {{ border-collapse: collapse; width: 100%; margin: 10px 0; font-size: 13px; }}
        th, td {{ border: 1px solid #e2e8f0; padding: 6px 8px; text-align: left; }}
        th {{ background-color: #edf2f7; font-weight: 600; }}
        code {{ background: #edf2f7; padding: 1px 4px; border-radius: 3px; font-size: 12px; }}
        a {{ color: #2b6cb0; text-decoration: none; }}
      </style>
    </head>
    <body>{html_body}</body>
    </html>
    """

    msg = MIMEMultipart("alternative")
    msg["Subject"] = title
    msg["From"] = user
    msg["To"] = to_addr
    msg.attach(MIMEText(md_content, "plain", "utf-8"))
    msg.attach(MIMEText(styled_html, "html", "utf-8"))

    recipients = [addr.strip() for addr in to_addr.split(",") if addr.strip()]
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as server:
                server.login(user, password)
                server.sendmail(user, recipients, msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=20) as server:
                server.starttls()
                server.login(user, password)
                server.sendmail(user, recipients, msg.as_string())
        logger.info("Email push succeeded to %s.", recipients)
        return True
    except Exception as exc:
        logger.error("Email push error: %s", exc)
        return False


def dispatch_notifications(title: str, md_content: str) -> dict[str, bool]:
    results: dict[str, bool] = {}

    if os.getenv("SERVERCHAN_SENDKEY", "").strip():
        results["serverchan"] = send_serverchan(title, md_content)
    if os.getenv("PUSHPLUS_TOKEN", "").strip():
        results["pushplus"] = send_pushplus(title, md_content)
    if os.getenv("WECOM_WEBHOOK", "").strip():
        results["wecom"] = send_wecom(title, md_content)
    if os.getenv("SMTP_HOST", "").strip():
        results["email"] = send_email(title, md_content)

    if not results:
        logger.warning(
            "No notification channel configured. Set SERVERCHAN_SENDKEY, PUSHPLUS_TOKEN, "
            "WECOM_WEBHOOK, or SMTP_* env vars."
        )
    return results
