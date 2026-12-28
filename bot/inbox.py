"""Consume durable Telegram deliveries. Acknowledge only the last committed cursor."""
import os
import time
from pathlib import Path
import requests
from . import telegram

URL = "https://amu-content-webhook.samambetov97-44c.workers.dev"


def call(path, **payload):
    response = requests.post(URL+path, json=payload, timeout=20, allow_redirects=False,
        headers={"Authorization":"Bearer "+os.environ["AMU_HOOK_READ"]})
    response.raise_for_status()
    return response.json()


def read_queue(cursor):
    # Repeating the same committed cursor is safe. Never retry publication here.
    for delay in (1, 3, 7, None):
        try:
            return call("/queue", after=cursor)
        except requests.HTTPError as exc:
            if delay is None or exc.response.status_code not in (408, 429, 500, 502, 503, 504):
                raise
        except (requests.ConnectionError, requests.Timeout):
            if delay is None:
                raise
        print(f"Transient inbox error. Retrying in {delay}s", flush=True)
        time.sleep(delay)


def updates(secrets, state):
    # Telegram already delivers to the Worker. Reading stored events does not
    # require a second live Telegram API connection on every scheduled tick.
    if not os.getenv("AMU_HOOK_READ"):
        if os.getenv("GITHUB_ACTIONS") == "true":
            raise RuntimeError("Missing AMU_HOOK_READ for webhook inbox")
        yield from telegram.get_updates(secrets.tg_token, state.get("tg_offset", 0))
        return
    cursor = state.get("hook_cursor", 0)
    rows = read_queue(cursor)
    print("Webhook deliveries:", len(rows), flush=True)
    for row in rows:
        if row["seq"] <= cursor:
            continue
        cursor = row["seq"]
        state["hook_cursor"] = cursor
        yield row["update"]


def followup():
    # A new runner must read the committed state, never a half-written draft.
    if os.getenv("AMU_HOOK_READ") and os.getenv("RUNNER_TEMP"):
        (Path(os.environ["RUNNER_TEMP"])/"amu-next").touch()


if __name__ == "__main__":
    if call("/wake").get("status") not in (200,204):
        raise RuntimeError("Follow-up dispatch failed")
