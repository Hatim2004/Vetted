<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="static/vetted-logo-dark.svg">
    <img src="static/vetted-logo-light.svg" alt="Vetted" width="320">
  </picture>
</h1>
News that an Editor picked, a Writer wrote and a Reviewer checked. It runs on
your own computer with Ollama and sends one Telegram message per story.

![The Vetted dashboard with sample stories](docs/dashboard.png)

## How it works

```
[code]   Fetch      finds recent stories, opens the real links, reads the articles
            |
[agent]  Editor     scores every story for you, cuts weak ones and repeats
            |
[agent]  Writer     writes a 2-3 sentence summary
            |  ^
            v  |    sent back with notes, up to 2 rewrites
[agent]  Reviewer   checks every claim against the article
            |
[code]   Send       one Telegram message per story
```

This is an evaluator-optimizer workflow: one model writes, another checks and
sends the work back. Only the steps that need judgment use a model.

- A story that never passes the Reviewer is withheld, and the next-best story takes its place.
- Numbers are checked in code before the model is asked, because small models miss them.
- If the Editor gives an unusable answer, the search order is kept and the dashboard says so.
- Stories already sent to you are skipped for 14 days.

## Features

- Choose any installed Ollama model from the dashboard
- Watch each agent work live, and stop a run at any time
- See why each story was kept or cut, and the drafts the Reviewer rejected
- Daily or weekly schedule, and a history of past runs
- Arabic and other languages for both the news search and the summaries

Built with Python, Flask, Ollama, SQLite, APScheduler and the Telegram Bot API.

## Set up (Windows PowerShell)

Needs Python 3.10 or newer and [Ollama](https://ollama.com).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
ollama pull gemma3:4b
Copy-Item .env.example .env
notepad .env
```

In `.env`, fill in `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`. Never commit this file.

To get them, message [@BotFather](https://t.me/BotFather) on Telegram and send
`/newbot` for the token. Then send your new bot any message and open
`https://api.telegram.org/bot<TOKEN>/getUpdates`. The chat ID is the number
after `"chat":{"id":`.

## Run

```powershell
.venv\Scripts\python app.py
```

Open http://localhost:5050

One run without the dashboard:

```powershell
.venv\Scripts\python run.py --topic "AI agents" --send
```

## Choose a model

Pick one from the Model list in the dashboard. It is used by all three agents
and saved to `.env`, so scheduled and command-line runs use it too. To add a
model to the list, download it and refresh the page:

```powershell
ollama pull qwen3:1.7b
```

Bigger models follow the instructions better but take longer. If you set
`REVIEWER_MODEL` in `.env`, the Reviewer keeps using that one.

## Send news every day

Use one of these, not both.

**Dashboard:** tick "Send news automatically", choose a time and save. The
dashboard has to be running at that time.

**Windows Task Scheduler:** nothing has to stay open except Ollama. Run this in
the project folder:

```powershell
$action = New-ScheduledTaskAction -Execute "$PWD\.venv\Scripts\python.exe" -Argument 'run.py --topic "AI agents" --send' -WorkingDirectory "$PWD"
$trigger = New-ScheduledTaskTrigger -Daily -At 6pm
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName "Vetted" -Action $action -Trigger $trigger -Settings $settings -Force
```

To remove it: `Unregister-ScheduledTask Vetted`

## Settings worth changing in .env

| Setting | What it does |
|---|---|
| `AUDIENCE` | Who the news is for. The Editor scores stories for this reader |
| `OLLAMA_MODEL` | The model for all three agents. The dashboard's Model list changes this |
| `REVIEWER_MODEL` | A different model for the Reviewer, so it doesn't check its own writing |
| `NEWS_MAX_AGE` | `1d` for the last day, `7d` for the last week |
| `SUMMARY_LANGUAGE` | For example `Arabic` |
| `NEWS_LANGUAGE`, `NEWS_COUNTRY` | For example `ar` and `SA` |

Restart the app after changing `.env`.

## Files

```
app.py               dashboard, API and schedule
run.py               one run from the command line
vetted/pipeline.py   the workflow and the rewrite loop
vetted/agents/       editor.py, writer.py, reviewer.py
vetted/sources.py    finding and reading articles
vetted/llm.py        Ollama calls
vetted/telegram.py   sending
vetted/store.py      SQLite: runs, sent stories, schedule
tests/               run with: python -m pytest
```

## Limits

- Paywalled sites and sites that block scripts can't be read. They are listed under "Couldn't use".
- The Reviewer is a model too. It catches many mistakes, not all of them.
