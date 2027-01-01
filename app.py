"""Vetted dashboard. Run `python app.py`, then open http://localhost:5050"""
import re
import threading

import requests
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger
from flask import Flask, abort, jsonify, render_template, request

from vetted import config, pipeline, store, telegram

DAYS = {"*", "sun", "mon", "tue", "wed", "thu", "fri", "sat"}

app = Flask(__name__)
scheduler = BackgroundScheduler(timezone=config.TIMEZONE)


@app.before_request
def local_only():
    """Only this computer's own pages may use the dashboard."""
    if request.host.rsplit(":", 1)[0] not in ("localhost", "127.0.0.1"):
        abort(403)
    if request.method == "POST" and not request.is_json:
        abort(415)  # other websites can't send JSON here without the browser blocking it


def bad(message: str, code: int = 400):
    return jsonify(error=message), code


def read_topic_and_count(data: dict) -> tuple[str, int]:
    topic = str(data.get("topic") or "").strip()
    if not topic:
        raise ValueError("Enter a topic")
    if len(topic) > 120:
        raise ValueError("Use a shorter topic (120 characters at most)")
    try:
        count = int(data.get("count"))
    except (TypeError, ValueError):
        count = 0
    if not 1 <= count <= 10:
        raise ValueError("Choose between 1 and 10 stories")
    return topic, count


def body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@app.get("/")
def index():
    return render_template("index.html", topic=config.DEFAULT_TOPIC, count=config.STORIES,
                           timezone=config.TIMEZONE, max_rewrites=config.MAX_REWRITES)


@app.get("/api/runs")
def runs():
    return jsonify(store.list_runs())


@app.get("/api/runs/<int:run_id>")
def run_detail(run_id):
    run = store.get_run(run_id)
    if not run:
        return bad("That run doesn't exist", 404)
    for story in run["stories"]:
        story.pop("text", None)
        story.pop("link", None)
    return jsonify(run)


@app.post("/api/runs")
def new_run():
    data = body()
    try:
        topic, count = read_topic_and_count(data)
        run = pipeline.start(topic, count, "manual")
    except ValueError as e:
        return bad(str(e))
    except store.Busy as e:
        return bad(str(e), 409)
    threading.Thread(target=pipeline.execute, args=(run, data.get("send") is True), daemon=True).start()
    return jsonify(id=run["id"]), 202


@app.post("/api/stop")
def stop():
    pipeline.request_stop()
    return jsonify(ok=True)


@app.post("/api/runs/<int:run_id>/send")
def send(run_id):
    run = store.get_run(run_id)
    if not run:
        return bad("That run doesn't exist", 404)
    if run["status"] == "running":
        return bad("Wait for the run to finish first", 409)
    errors = pipeline.send_run(run)
    return bad("; ".join(errors), 502) if errors else jsonify(ok=True)
# ---------- model picker ----------
import os
from dotenv import set_key


def installed_models():
    """Chat models Ollama has on this computer."""
    resp = requests.get(f"{config.OLLAMA_HOST}/api/tags", timeout=5)
    resp.raise_for_status()
    return sorted(m["name"] for m in resp.json().get("models", []) if "embed" not in m["name"])


@app.get("/api/models")
def list_models():
    try:
        models = installed_models()
    except requests.RequestException:
        return bad("Ollama isn't running. Open the Ollama app.", 503)
    return jsonify(models=models, current=config.OLLAMA_MODEL)


@app.post("/api/models")
def choose_model():
    model = str(body().get("model") or "")
    try:
        if model not in installed_models():
            return bad("That model isn't installed")
    except requests.RequestException:
        return bad("Ollama isn't running. Open the Ollama app.", 503)
    if any(run["status"] == "running" for run in store.list_runs(1)):
        return bad("Wait for the run to finish before changing the model", 409)
    try:
        set_key(str(config.ROOT / ".env"), "OLLAMA_MODEL", model, quote_mode="never")
    except OSError:
        return bad("Couldn't save the choice. Close .env if it's open somewhere.", 500)
    config.OLLAMA_MODEL = model
    if not os.getenv("REVIEWER_MODEL"):  # a separate Reviewer model in .env stays as it is
        config.REVIEWER_MODEL = model
    return jsonify(current=model)

@app.get("/api/status")
def status():
    """Is everything the pipeline needs ready?"""
    try:
        resp = requests.get(f"{config.OLLAMA_HOST}/api/tags", timeout=4)
        resp.raise_for_status()
        installed = {m["name"].removesuffix(":latest") for m in resp.json().get("models", [])}
        needed = {config.OLLAMA_MODEL, config.REVIEWER_MODEL}
        missing = sorted(m for m in needed if m.removesuffix(":latest") not in installed)
        ollama = (
            {"ok": False, "text": f"Model missing. Run: ollama pull {missing[0]}"} if missing
            else {"ok": True, "text": f"Ollama ready, {' and '.join(sorted(needed))}"}
        )
    except Exception:
        ollama = {"ok": False, "text": "Ollama isn't running. Open the Ollama app."}

    if not telegram.configured():
        tg = {"ok": False, "text": "Telegram isn't set up. Add the token and chat ID to .env."}
    else:
        try:
            tg = {"ok": True, "text": f"Telegram ready, @{telegram.api('getMe').get('username', 'bot')}"}
        except RuntimeError as e:
            tg = {"ok": False, "text": str(e)}
    return jsonify(ollama=ollama, telegram=tg)


def scheduled_run():
    schedule = store.get_schedule()
    try:
        run = pipeline.start(schedule["topic"], schedule["count"], "schedule")
    except store.Busy as e:
        print(f"[schedule] skipped: {e}")
        return
    pipeline.execute(run, send=True)


def apply_schedule() -> None:
    schedule = store.get_schedule()
    if scheduler.get_job("dispatch"):
        scheduler.remove_job("dispatch")
    if schedule["enabled"]:
        hour, minute = schedule["time"].split(":")
        scheduler.add_job(
            scheduled_run,
            CronTrigger(day_of_week=schedule["day"], hour=hour, minute=minute, timezone=config.TIMEZONE),
            id="dispatch", coalesce=True, misfire_grace_time=3600,
        )


def schedule_view() -> dict:
    job = scheduler.get_job("dispatch")
    return {**store.get_schedule(), "next": job.next_run_time.timestamp() if job else None}


@app.get("/api/schedule")
def get_schedule():
    return jsonify(schedule_view())


@app.post("/api/schedule")
def save_schedule():
    data = body()
    try:
        topic, count = read_topic_and_count(data)
    except ValueError as e:
        return bad(str(e))
    day, at = str(data.get("day")), str(data.get("time"))
    if day not in DAYS:
        return bad("Choose a day")
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", at):
        return bad("Choose a time")
    store.set_schedule({"enabled": data.get("enabled") is True, "day": day, "time": at, "topic": topic, "count": count})
    apply_schedule()
    return jsonify(schedule_view())


def create_app() -> Flask:
    store.init()
    store.close_interrupted()
    if not scheduler.running:
        scheduler.start()
    apply_schedule()
    return app


if __name__ == "__main__":
    create_app()
    print(f"Vetted is running: http://localhost:{config.PORT}  (Ctrl+C to stop)")
    app.run(host="127.0.0.1", port=config.PORT, debug=False, threaded=True)
