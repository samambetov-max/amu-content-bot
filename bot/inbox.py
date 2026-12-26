"""Consume durable Telegram deliveries. Acknowledge only the last committed cursor."""
import os
from pathlib import Path
import requests
from . import telegram

URL = "https://amu-content-webhook.samambetov97-44c.workers.dev"


def call(path, **payload):
    response = requests.post(URL+path, json=payload, timeout=20, allow_redirects=False,
        headers={"Authorization":"Bearer "+os.environ["AMU_HOOK_READ"]})
    response.raise_for_status()
    return response.json()


def updates(secrets, state):
    if os.getenv("AMU_HOOK_READ"):
        info = telegram.api(secrets.tg_token, "getWebhookInfo")
        if info.get("url"):
            if info["url"] != URL+"/telegram":
                raise RuntimeError("Unexpected Telegram webhook")
            cursor = state.get("hook_cursor",0)
            rows = call("/queue",after=cursor)
            print("Webhook deliveries:",len(rows),flush=True)
            for row in rows:
                if row["seq"] <= cursor:
                    continue
                cursor = row["seq"]
                state["hook_cursor"] = cursor
                yield row["update"]
            return
    yield from telegram.get_updates(secrets.tg_token,state.get("tg_offset",0))


def followup():
    # A new runner must read the committed state, never a half-written draft.
    if os.getenv("AMU_HOOK_READ") and os.getenv("RUNNER_TEMP"):
        (Path(os.environ["RUNNER_TEMP"])/"amu-next").touch()


if __name__ == "__main__":
    if call("/wake").get("status") not in (200,204):
        raise RuntimeError("Follow-up dispatch failed")
