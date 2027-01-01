"""Fetch: find recent stories and read the full articles. Plain code, no model."""
import re
from urllib.parse import quote_plus, urlparse

import feedparser
import requests
import trafilatura
from googlenewsdecoder import gnewsdecoder

from . import config

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; VettedNewsBot/1.0)"}
MIN_TEXT_CHARS = 400   # less than this is not enough to summarize
MAX_TEXT_CHARS = 6000  # keeps the article and the prompt inside the model's context

STOPWORDS = set(
    "a an and are as at by for from in is of on or s says say the to with new ai its it "
    "after over how why what will في من على إلى عن مع أن إن هذا هذه التي الذي بعد".split()
)


def headline_words(title: str) -> set[str]:
    found = re.findall(r"\w+", title.lower())
    # crude singular, so "models" matches "model"
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if w not in STOPWORDS}


def same_headline(a: str, b: str, threshold: float = 0.6) -> bool:
    """Near-identical headlines only. Spotting the same event is the Editor's job."""
    wa, wb = headline_words(a), headline_words(b)
    return bool(wa and wb) and len(wa & wb) / min(len(wa), len(wb)) >= threshold


def search(topic: str) -> list[dict]:
    """Search Google News. Returns title, link, source and date, in Google's order."""
    lang, country = config.NEWS_LANGUAGE, config.NEWS_COUNTRY
    url = (
        f"https://news.google.com/rss/search?q={quote_plus(f'{topic} when:{config.NEWS_MAX_AGE}')}"
        f"&hl={lang}-{country}&gl={country}&ceid={country}:{lang}"
    )
    resp = requests.get(url, headers=HEADERS, timeout=20)
    resp.raise_for_status()
    found = []
    for entry in feedparser.parse(resp.content).entries:
        source = (entry.get("source") or {}).get("title", "")
        title = entry.get("title", "").strip()
        if source:
            title = title.removesuffix(f" - {source}")
        if title and entry.get("link"):
            found.append({
                "title": title,
                "link": entry["link"],
                "source": source,
                "published": entry.get("published", ""),
            })
    return found


def resolve(link: str) -> str | None:
    """Google News links hide the publisher's URL behind JavaScript, so decode them."""
    if urlparse(link).hostname == "news.google.com":
        try:
            link = gnewsdecoder(link, interval=1).get("decoded_url") or ""
        except Exception:
            return None
    return link if urlparse(link).scheme in ("http", "https") else None


def read_article(url: str) -> str:
    """The article body without menus and ads, or "" if it can't be read."""
    try:
        resp = requests.get(url, headers=HEADERS, timeout=15)
        resp.raise_for_status()
        return (trafilatura.extract(resp.content) or "")[:MAX_TEXT_CHARS]
    except Exception:
        return ""


def fetch(topic: str, already_sent, on_progress, should_stop) -> tuple[list[dict], list[dict]]:
    """Collect up to CANDIDATES readable stories. Returns (found, skipped).

    already_sent(url, title) -> bool filters out news you've already received.
    on_progress(found, skipped) is called after every article.
    """
    found, skipped = [], []
    for item in search(topic):
        if len(found) >= config.CANDIDATES or len(found) + len(skipped) >= config.CANDIDATES * 3:
            break
        should_stop()
        if any(same_headline(item["title"], f["title"]) for f in found):
            continue
        url = resolve(item["link"])
        if not url:
            skipped.append({**item, "url": item["link"], "reason": "Link couldn't be opened"})
        elif already_sent(url, item["title"]):
            skipped.append({**item, "url": url, "reason": "Already sent to you"})
        else:
            text = read_article(url)
            if len(text) < MIN_TEXT_CHARS:
                skipped.append({**item, "url": url, "reason": "Paywalled or blocked"})
            else:
                found.append({**item, "url": url, "text": text})
        on_progress(found, skipped)
    return found, skipped
