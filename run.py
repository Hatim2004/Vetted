"""Run Vetted once from the command line (also used by Windows Task Scheduler).

    python run.py                          use DEFAULT_TOPIC, don't send
    python run.py --topic "LLM" --send     choose a topic and send to Telegram
"""
import argparse
import sys

from vetted import config, pipeline, store


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Vetted once")
    parser.add_argument("--topic", default=config.DEFAULT_TOPIC)
    parser.add_argument("--count", type=int, default=config.STORIES, choices=range(1, 11), metavar="1-10")
    parser.add_argument("--send", action="store_true", help="send approved stories to Telegram")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(errors="replace")  # never crash on characters the console can't show

    store.init()
    try:
        run = pipeline.start(args.topic, args.count, "command")
    except store.Busy as e:
        print(e)
        return 1
    try:
        pipeline.execute(run, send=args.send)
    except KeyboardInterrupt:
        run.update(status="stopped", message="Stopped")
        store.save_run(run)
        return 1

    for story in run["stories"]:
        if story["status"] == "approved":
            print(f"\n{story['title']} ({story['source']})\n{story['summary']}\n{story['url']}")
    print(f"\n{run['error'] or run['message']}")
    if run.get("send_error"):
        print(f"Not sent: {run['send_error']}")
    return 1 if run["status"] == "failed" or run.get("send_error") else 0


if __name__ == "__main__":
    sys.exit(main())
