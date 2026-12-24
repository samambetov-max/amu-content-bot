"""One private Codex draft at a time. Public state contains only review metadata."""
import hashlib
import json
import os
import random
from datetime import datetime

from . import admin, captions, learn, media_store, pipeline, storage, telegram, tick, writer
from .config import load_brand, load_secrets, tz


def read_post(raw, brand):
    post = json.loads(raw)
    assert post["format"] in ("photo", "carousel", "reels")
    post = writer.validate(post, brand, post["format"])
    post.update(photo_query="", voiceover=[])
    key = hashlib.sha256(json.dumps(post, sort_keys=True).encode()).hexdigest()[:24]
    return key, post


def review(ctx, now, raw):
    s, state = ctx.secrets, ctx.state
    p = state.get("pending")
    for upd in telegram.get_updates(s.tg_token, state.get("tg_offset", 0)):
        state["tg_offset"] = upd["update_id"] + 1
        intent = admin.parse_update(upd, s.tg_admin_id, state)
        if not intent:
            continue
        if intent.kind == "reactions":
            ctx = tick.add_reactions(ctx, intent)
        elif intent.kind == "cmd" and intent.extra["name"] in ("pause", "resume", "status"):
            ctx = tick.handle_command(ctx, intent, now)
            state = ctx.state
        elif intent.kind in ("pub", "rej") and p and p["status"] == "waiting" and (
                intent.draft_id == p["id"] and intent.message_id == p["preview_msg_id"]):
            telegram.answer_callback(s.tg_token, intent.callback_id)
            if intent.kind == "rej":
                state["pending"] = p = None
                tick.notify(ctx, "Черновик отклонён.")
            else:
                p.update(status="approved", approved_at=now.isoformat())
                tick.notify(ctx, "Одобрено. Загружаю материалы для публикации.")
        else:
            tick.notify(ctx, "Правки напишите в Codex. В боте доступны /status, /pause и /resume.")
    if not raw or state.get("paused"):
        return ctx
    key, post = read_post(raw, ctx.brand)
    if not p:
        if state.get("codex_key") == key:
            return ctx
        pid = pipeline.new_id(now)
        media = pipeline.render_media(ctx, post, pid)
        telegram.send_post(s.tg_token, s.tg_admin_id, post["format"], pipeline.media_paths({"media": media}),
                           captions.build(post, ctx.brand, "telegram"))
        msg = telegram.send_text(s.tg_token, s.tg_admin_id,
            "AMU Logistics · " + post["topic"] + "\nПубликация в Telegram и Instagram только после вашего одобрения. Правки напишите в Codex.",
            markup={"inline_keyboard": [[{"text":"✅ Опубликовать","callback_data":"pub:"+pid},
                                         {"text":"❌ Отклонить","callback_data":"rej:"+pid}]]})
        state.update(codex_key=key,last_draft_at=now.isoformat(),pending=dict(id=pid,status="waiting",
            created_at=now.isoformat(),publish_at=now.isoformat(),preview_msg_id=msg["message_id"],
            post={"topic":"На согласовании"}))
        return ctx
    if p["status"] != "approved" or key != state.get("codex_key"):
        return ctx
    media_store.pull()
    if not p.get("media"):
        p["media"] = pipeline.render_media(ctx, post, p["id"])
        media_store.cleanup(now, {p["id"]})
        media_store.push()
        return ctx
    ready = {**p, "post": post}
    return tick.maybe_publish(ctx.with_(state={**state, "pending": ready}), now)


def run():
    brand = {**load_brand(), "approval_mode":"manual", "stock_photo_share":0}
    now = datetime.now(tz(brand))
    ctx = pipeline.Ctx(brand=brand, secrets=load_secrets(), strategy=storage.load("strategy", {}),
        history=storage.load("history", {"posts":[]}), state=storage.load("state", tick.DEFAULT_STATE),
        rng=random.Random(0))
    ctx = review(ctx, now, os.getenv("CODEX_POST", ""))
    storage.save("state", ctx.state)
    storage.save("history", ctx.history)
    if learn.metrics_due(ctx.state, now):
        storage.save("history", learn.collect_metrics(ctx.secrets, ctx.history, now))
        storage.save("state", {**ctx.state, "last_metrics_at":now.isoformat()})


if __name__ == "__main__":
    run()
