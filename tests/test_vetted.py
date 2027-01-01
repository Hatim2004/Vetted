import time

import pytest

import app as web
from vetted import config, llm, pipeline, sources, store, telegram
from vetted.agents import editor, reviewer, writer

REAL_JUDGE = editor.judge
TEXT = "Acme released a coding agent on Monday. It costs $40 a month and has 1,200 users. " * 8


def make(n):
    return [{"title": f"Headline number {i}", "link": f"https://n/{i}", "url": f"https://n/{i}",
             "source": "Src", "published": "", "text": TEXT} for i in range(1, n + 1)]


def decide(*rows):
    return lambda *a, **k: {"decisions": [
        {"id": i, "score": s, "same_event_as": t, "reason": "r"} for i, s, t in rows]}


@pytest.fixture
def telegram_on(monkeypatch):
    sent = []
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "x")
    monkeypatch.setattr(config, "TELEGRAM_CHAT_ID", "1")
    monkeypatch.setattr(telegram, "api", lambda method, **p: sent.append(p["text"]) or {})
    monkeypatch.setattr(pipeline.time, "sleep", lambda s: None)
    return sent


@pytest.fixture
def world(monkeypatch):
    """A working pipeline. Tests override the part they care about."""
    monkeypatch.setattr(sources, "fetch", lambda *a: (make(4), []))
    monkeypatch.setattr(editor, "judge", lambda t, s: ([{"keep": True, "score": 4, "reason": "r"} for _ in s], False))
    monkeypatch.setattr(writer, "write", lambda s, d="", p=None: "Good summary.")
    monkeypatch.setattr(reviewer, "review", lambda s, d: [])


def go(count=2, send=False):
    return pipeline.execute(pipeline.start("AI", count, "manual"), send=send)


# --- model replies ---

@pytest.mark.parametrize("raw", ["<think>x</think>Good.", "no open tag</think>\n\nGood.", "Good.", "a</think>b</think>Good."])
def test_thinking_is_removed(raw):
    assert llm.strip_thinking(raw) == "Good."


def test_bad_json_is_retried_then_reported(monkeypatch):
    replies = iter(["nope", 'Sure: {"a": 1}', "nope", "nope"])
    monkeypatch.setattr(llm, "chat", lambda *a, **k: next(replies))
    assert llm.chat_json("s", "p", {}) == {"a": 1}
    with pytest.raises(llm.BadAnswer):
        llm.chat_json("s", "p", {})


# --- Editor ---

def test_editor_cuts_weak_and_duplicate_stories(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", decide((1, 5, 0), (2, 5, 1), (3, 1, 0), (99, 5, 0)))
    decisions, fallback = editor.judge("AI", make(4))
    assert [d["keep"] for d in decisions] == [True, False, False, False] and not fallback
    assert decisions[1]["reason"] == "Same event as: Headline number 1"


def test_editor_ignores_impossible_duplicates(monkeypatch):
    # 1 and 2 blame each other, 3 blames itself: one story per event must survive.
    monkeypatch.setattr(llm, "chat_json", decide((1, 4, 2), (2, 4, 1), (3, 4, 3)))
    assert [d["keep"] for d in editor.judge("AI", make(3))[0]] == [True, False, True]


@pytest.mark.parametrize("answer", [{}, {"decisions": "x"}, {"decisions": [1, None]}, {"decisions": [{"id": "?"}]}])
def test_editor_falls_back_on_nonsense(monkeypatch, answer):
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: answer)
    decisions, fallback = editor.judge("AI", make(2))
    assert fallback and all(d["keep"] for d in decisions)


# --- Reviewer ---

def test_numbers_are_checked_without_the_model(monkeypatch):
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: pytest.fail("model not needed"))
    assert "95" in reviewer.review(make(1)[0], "It is 95% faster.")[0]
    assert reviewer.exact_checks("It costs $40 and has 1200 users.", TEXT) == []
    assert reviewer.exact_checks("السعر ٤٠ دولارا", TEXT) == []
    assert reviewer.exact_checks("", TEXT)


@pytest.mark.parametrize("answer,ok", [
    ({"problems": [], "approved": True}, True), ({"problems": ["Wrong name"], "approved": False}, False),
    ({"problems": [], "approved": False}, False), ({}, False)])
def test_reviewer_only_passes_a_clear_yes(monkeypatch, answer, ok):
    monkeypatch.setattr(llm, "chat_json", lambda *a, **k: answer)
    assert (reviewer.review(make(1)[0], "It costs $40.") == []) is ok


# --- the workflow ---

def test_rejected_draft_goes_back_with_the_notes(world, monkeypatch):
    calls = []
    monkeypatch.setattr(writer, "write", lambda s, d="", p=None: calls.append((d, p)) or f"draft{len(calls)}")
    monkeypatch.setattr(reviewer, "review", lambda s, d: ["Wrong name"] if d == "draft1" else [])
    run = go(count=1)
    assert calls == [("", []), ("draft1", ["Wrong name"])]
    assert run["stories"][0]["summary"] == "draft2" and run["stories"][0]["status"] == "approved"


def test_withheld_story_is_replaced_by_the_next_one(world, monkeypatch):
    monkeypatch.setattr(reviewer, "review", lambda s, d: ["bad"] if s["title"].endswith("1") else [])
    run = go(count=2)
    assert [s["status"] for s in run["stories"]] == ["withheld", "approved", "approved", "spare"]
    assert len(run["stories"][0]["drafts"]) == 3


def test_best_scores_go_first(world, monkeypatch):
    monkeypatch.setattr(llm, "chat_json", decide((1, 3, 0), (2, 1, 0), (3, 5, 0), (4, 4, 0)))
    monkeypatch.setattr(editor, "judge", REAL_JUDGE)
    run = go(count=2)
    assert [s["title"][-1] for s in run["stories"] if s["status"] == "approved"] == ["3", "4"]


def test_ollama_down_fails_with_advice_and_frees_the_slot(world, monkeypatch):
    def down(*a):
        raise llm.OllamaError("Ollama isn't running.")
    monkeypatch.setattr(editor, "judge", down)
    run = go()
    assert run["status"] == "failed" and "Ollama" in run["error"]
    assert pipeline.start("again", 1, "manual")


def test_stop(world, monkeypatch):
    monkeypatch.setattr(writer, "write", lambda *a: pipeline.request_stop() or "x")
    run = go(send=True)
    assert run["status"] == "stopped"
    monkeypatch.setattr(writer, "write", lambda *a: "x")
    assert go()["status"] == "done"


def test_only_one_run_at_a_time(world):
    pipeline.start("a", 1, "manual")
    with pytest.raises(store.Busy):
        pipeline.start("b", 1, "manual")
    store.close_interrupted()
    pipeline.start("b", 1, "manual")


# --- sending ---

def test_one_message_per_story_and_never_twice(world, telegram_on):
    run = go(count=3, send=True)
    assert len(telegram_on) == 3 and "Good summary." in telegram_on[0]
    pipeline.send_run(run)
    assert len(telegram_on) == 3
    assert store.sent_checker()("https://n/1", "x") and not store.sent_checker()("https://n/9", "Something else")


def test_failed_message_can_be_sent_again(world, telegram_on, monkeypatch):
    real = telegram.send
    monkeypatch.setattr(telegram, "send", lambda t: (_ for _ in ()).throw(RuntimeError("down")) if "number 1" in t else real(t))
    run = go(count=2, send=True)
    assert run["send_error"] == "down" and len(telegram_on) == 1
    monkeypatch.setattr(telegram, "send", real)
    assert pipeline.send_run(run) == [] and len(telegram_on) == 2


def test_you_are_told_when_nothing_passed(world, telegram_on, monkeypatch):
    monkeypatch.setattr(reviewer, "review", lambda s, d: ["bad"])
    go(send=True)
    assert len(telegram_on) == 1 and "No story passed" in telegram_on[0]


def test_token_never_appears_in_errors(monkeypatch):
    monkeypatch.setattr(config, "TELEGRAM_BOT_TOKEN", "SECRET")
    def fail(url, **k):
        raise telegram.requests.ConnectionError(url)
    monkeypatch.setattr(telegram.requests, "post", fail)
    with pytest.raises(RuntimeError) as e:
        telegram.api("getMe")
    assert "SECRET" not in str(e.value)


# --- fetching ---

def test_fetch_skips_and_explains(monkeypatch):
    items = [dict(title=t, link=t, source="S", published="") for t in
             ("Blocked piece", "Undecodable link", "Old story", "Fresh robot launch", "Fresh robot launch today")]
    monkeypatch.setattr(sources, "search", lambda t: items)
    monkeypatch.setattr(sources, "resolve", lambda l: None if l.startswith("Und") else f"https://x/{l}")
    monkeypatch.setattr(sources, "read_article", lambda u: "" if "Blocked" in u else TEXT)
    found, skipped = sources.fetch("AI", lambda u, t: t == "Old story", lambda *a: None, lambda: None)
    assert [f["title"] for f in found] == ["Fresh robot launch"]
    assert [s["reason"] for s in skipped] == ["Paywalled or blocked", "Link couldn't be opened", "Already sent to you"]


# --- dashboard ---

@pytest.fixture
def client():
    web.create_app()
    yield web.app.test_client()
    store.set_schedule({"enabled": False})
    web.apply_schedule()


def test_run_from_the_dashboard(world, client):
    run_id = client.post("/api/runs", json={"topic": "AI", "count": 2}).get_json()["id"]
    for _ in range(100):
        run = client.get(f"/api/runs/{run_id}").get_json()
        if run["status"] != "running":
            break
        time.sleep(.05)
    assert run["status"] == "done" and "text" not in run["stories"][0]
    assert client.get("/api/runs").get_json()[0]["approved"] == 2
    assert client.get("/").status_code == 200
    response = client.post(f"/api/runs/{run_id}/send", json={})
    assert response.status_code == 502 and ".env" in response.get_json()["error"]


@pytest.mark.parametrize("data", [{}, {"topic": " ", "count": 3}, {"topic": "a", "count": 99}, {"topic": "a", "count": "x"}, []])
def test_bad_run_requests(client, data):
    assert client.post("/api/runs", json=data).status_code == 400


def test_other_websites_cannot_use_it(client):
    assert client.post("/api/runs", data="topic=a").status_code == 415
    assert client.get("/api/runs", headers={"Host": "evil.example"}).status_code == 403


def test_schedule(client):
    good = {"enabled": True, "day": "*", "time": "18:00", "topic": "LLM", "count": 5}
    saved = client.post("/api/schedule", json=good).get_json()
    assert 0 < saved["next"] - time.time() <= 86400
    assert client.post("/api/schedule", json={**good, "time": "25:00"}).status_code == 400
    assert client.post("/api/schedule", json={**good, "day": "someday"}).status_code == 400
    assert client.post("/api/schedule", json={**good, "enabled": False}).get_json()["next"] is None


def test_scheduled_run_sends(world, telegram_on):
    store.set_schedule({"enabled": True, "day": "*", "time": "18:00", "topic": "LLM", "count": 2})
    web.scheduled_run()
    assert len(telegram_on) == 2 and store.list_runs()[0]["trigger"] == "schedule"
