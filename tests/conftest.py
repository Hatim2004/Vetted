import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vetted import config, store  # noqa: E402


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    """Every test gets an empty database and no real Telegram account."""
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "")
    monkeypatch.setattr(config, "MAX_REWRITES", 2)
    monkeypatch.setattr(config, "MIN_SCORE", 3)
    store.init()
