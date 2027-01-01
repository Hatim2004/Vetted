"""Telegram: one message per story."""
import time

import requests

from . import config

LIMIT = 4096


def configured() -> bool:
    return bool(config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID)


def api(method: str, **params) -> dict:
    url = f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/{method}"
    for attempt in range(2):
        try:
            data = requests.post(url, json=params, timeout=30).json()
        except requests.RequestException as e:
            # The exception text contains the URL, which contains the token.
            raise RuntimeError(f"Couldn't reach Telegram ({type(e).__name__})") from None
        except ValueError:
            raise RuntimeError("Telegram sent a reply that couldn't be read") from None
        if data.get("ok"):
            return data["result"]
        wait = (data.get("parameters") or {}).get("retry_after")
        if wait and attempt == 0 and wait <= 60:
            time.sleep(wait)
            continue
        raise RuntimeError(f"Telegram: {data.get('description', 'unknown error')}")
    raise RuntimeError("Telegram: too many messages, try again later")


def send(text: str) -> None:
    if not configured():
        raise RuntimeError("Add TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID to .env first")
    api("sendMessage", chat_id=config.TELEGRAM_CHAT_ID, text=text[:LIMIT])


def story_message(story: dict) -> str:
    source = f"\n{story['source']}" if story.get("source") else ""
    return f"{story['title']}{source}\n\n{story['summary']}\n\n{story['url']}"
