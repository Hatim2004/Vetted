"""Talking to Ollama: plain text or JSON that matches a schema."""
import json

import requests

from . import config


class OllamaError(RuntimeError):
    """Ollama can't be used at all (not running, model missing). Stops the run."""


class BadAnswer(RuntimeError):
    """The model replied, but the reply is unusable. Callers handle this per step."""


def strip_thinking(text: str) -> str:
    """Remove model reasoning, including when a <think> tag is missing its pair."""
    if "</think>" in text:
        text = text.rsplit("</think>", 1)[1]
    return text.split("<think>", 1)[0].strip()


def chat(system: str, prompt: str, model: str | None = None, schema: dict | None = None) -> str:
    model = model or config.OLLAMA_MODEL
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "stream": False,
        "think": False,
        "options": {"temperature": 0.2, "num_ctx": 8192, "num_predict": 2000},
    }
    if schema:
        body["format"] = schema
    try:
        resp = requests.post(f"{config.OLLAMA_HOST}/api/chat", json=body, timeout=config.LLM_TIMEOUT)
    except requests.ConnectionError:
        raise OllamaError("Ollama isn't running. Open the Ollama app, then try again.")
    except requests.Timeout:
        raise OllamaError(f"{model} took longer than {config.LLM_TIMEOUT} seconds. Try a smaller model.")
    if resp.status_code == 404:
        raise OllamaError(f"The model {model} isn't installed. Run: ollama pull {model}")
    if not resp.ok:
        raise OllamaError(f"Ollama error {resp.status_code}: {resp.text[:200]}")
    try:
        content = resp.json()["message"]["content"]
    except (ValueError, KeyError, TypeError):
        raise BadAnswer("Ollama sent a reply that couldn't be read")
    return strip_thinking(content)


def chat_json(system: str, prompt: str, schema: dict, model: str | None = None) -> dict:
    """Like chat(), but returns a dict. Tries twice before giving up."""
    for _ in range(2):
        text = chat(system, prompt, model=model, schema=schema)
        start, end = text.find("{"), text.rfind("}")
        try:
            data = json.loads(text[start:end + 1])
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    raise BadAnswer("The model didn't return valid JSON")
