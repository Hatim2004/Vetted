"""The workflow.

    fetch (code) -> Editor -> [ Writer <-> Reviewer ] -> send (code)

The run is saved after every step, so the dashboard can show it live and
you can open it later to see why each story was kept, cut or sent back.
"""
import threading
import time
import traceback

from . import config, llm, sources, store, telegram
from .agents import editor, reviewer, writer

EXTRA_TRIES = 3  # how many withheld stories may be replaced by the next-best one

_stop = threading.Event()
_send_lock = threading.Lock()


class Stopped(Exception):
    pass


def request_stop() -> None:
    _stop.set()


def _check_stop() -> None:
    if _stop.is_set():
        raise Stopped


def start(topic: str, count: int, trigger: str) -> dict:
    """Reserve the run. Raises store.Busy if one is already going."""
    run = store.create_run(topic, trigger, count)
    _stop.clear()
    return run


def execute(run: dict, send: bool) -> dict:
    """Run every step. Never raises: problems end up in run["error"]."""
    try:
        _collect(run)
        if run["stories"]:
            _edit(run)
            _write_and_review(run)
        run["status"] = "done"
        run["message"] = _result_message(run)
    except Stopped:
        run.update(status="stopped", message="Stopped")
    except llm.OllamaError as e:
        run.update(status="failed", error=str(e))
    except Exception as e:
        traceback.print_exc()
        run.update(status="failed", error=f"{type(e).__name__}: {e}")
    run["finished"] = time.time()
    store.save_run(run)

    if send and run["status"] != "stopped":
        send_run(run, tell_if_empty=True)
    return run


def _step(run: dict, stage: str, message: str) -> None:
    _check_stop()
    run.update(stage=stage, message=message)
    print(f"[{stage}] {message}")
    store.save_run(run)


def _collect(run: dict) -> None:
    _step(run, "fetch", f"Searching for news about {run['topic']}")

    def progress(found, skipped):
        run["skipped"] = [{k: s[k] for k in ("title", "source", "url", "reason")} for s in skipped]
        _step(run, "fetch", f"Read {len(found)} of up to {config.CANDIDATES} articles")

    found, _ = sources.fetch(run["topic"], store.sent_checker(), progress, _check_stop)
    run["stories"] = [
        {**s, "status": "waiting", "score": 0, "reason": "", "summary": "", "drafts": [], "sent": None}
        for s in found
    ]


def _edit(run: dict) -> None:
    _step(run, "editor", f"Editor is judging {len(run['stories'])} stories")
    decisions, used_fallback = editor.judge(run["topic"], run["stories"])
    if used_fallback:
        run["notes"].append("The Editor gave no usable answer, so stories were taken in search order.")
    for story, d in zip(run["stories"], decisions):
        story.update(score=d["score"], reason=d["reason"], status="kept" if d["keep"] else "cut")
    # Best first. sort() is stable, so equal scores stay in search order.
    run["stories"].sort(key=lambda s: (s["status"] != "kept", -s["score"]))


def _write_and_review(run: dict) -> None:
    approved = 0
    kept = [s for s in run["stories"] if s["status"] == "kept"]
    for story in kept[:run["count"] + EXTRA_TRIES]:
        if approved == run["count"]:
            break
        _vet(run, story, approved + 1)
        approved += story["status"] == "approved"
    for story in kept:
        if story["status"] == "kept":
            story["status"] = "spare"


def _vet(run: dict, story: dict, number: int) -> None:
    """Writer and Reviewer pass one story back and forth until it holds up."""
    where = f"story {number} of {run['count']}"
    draft, problems = "", []
    story["status"] = "writing"
    for attempt in range(config.MAX_REWRITES + 1):
        _step(run, "writer", f"Writer is {'rewriting' if attempt else 'writing'} {where}")
        try:
            draft = writer.write(story, draft, problems)
            _step(run, "reviewer", f"Reviewer is checking {where}")
            problems = reviewer.review(story, draft)
        except llm.BadAnswer as e:
            story["drafts"].append({"text": draft, "problems": [f"Couldn't be checked: {e}"]})
            break
        story["drafts"].append({"text": draft, "problems": problems})
        if not problems:
            story.update(status="approved", summary=draft)
            return
    story["status"] = "withheld"


def _result_message(run: dict) -> str:
    approved = sum(s["status"] == "approved" for s in run["stories"])
    if not run["stories"]:
        return "No readable news found. Try a broader topic."
    if not approved:
        return "No story passed the checks this time."
    return f"{approved} {'story' if approved == 1 else 'stories'} approved"


def send_run(run: dict, tell_if_empty: bool = False) -> list[str]:
    """Send every approved story that hasn't been sent yet. Returns the errors."""
    with _send_lock:
        # Use the saved "sent" marks, in case another request just sent them.
        saved = store.get_run(run["id"]) or run
        errors, first = [], True
        waiting = [s for s in saved["stories"] if s["status"] == "approved" and not s["sent"]]
        for story in waiting:
            if not first:
                time.sleep(1)  # Telegram allows about one message per second per chat
            first = False
            try:
                telegram.send(telegram.story_message(story))
            except RuntimeError as e:
                errors.append(str(e))
                continue
            story["sent"] = time.time()
            store.mark_sent(story)
            store.save_run(saved)
        if tell_if_empty and not any(s["status"] == "approved" for s in saved["stories"]):
            try:
                telegram.send(f"Vetted: {saved['error'] or saved['message']} (topic: {saved['topic']})")
            except RuntimeError as e:
                errors.append(str(e))
        errors = list(dict.fromkeys(errors))
        saved["send_error"] = "; ".join(errors)
        store.save_run(saved)
        run.update(saved)
    return errors
