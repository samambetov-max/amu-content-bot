"""One private Codex draft at a time. Public state contains only review metadata."""
import base64
import subprocess
from pathlib import Path
import hashlib
import json
import os
import random
from datetime import datetime

from . import inbox, cloud, admin, captions, instagram, learn, media_store, pipeline, storage, telegram, tick, writer
from .config import load_brand, load_secrets, tz


def read_post(raw, brand):
    post = json.loads(raw)
    assert post["format"] in ("photo", "carousel", "reels")
    post = writer.validate(post, brand, post["format"])
    post.update(photo_query="", voiceover=[])
    key = hashlib.sha256(json.dumps(post, sort_keys=True).encode()).hexdigest()[:24]
    return key, post


def seal_topic(text):
    cert = Path(__file__).resolve().parents[1] / "config" / "topic.pem"
    result = subprocess.run(["openssl","cms","-encrypt","-binary","-aes-256-gcm",
                             "-outform","DER",str(cert)], input=text.encode(),
                            capture_output=True, check=True, timeout=10)
    return base64.b64encode(result.stdout).decode("ascii")


def buttons(pid):
    return {"inline_keyboard": [
        [{"text":"✅ Опубликовать в Instagram и Telegram","callback_data":"pub:"+pid}],
        [{"text":"✍️ Своя тема","callback_data":"own:"+pid}],
        [{"text":"🔄 Сменить тему","callback_data":"new:"+pid},
         {"text":"❌ Отклонить","callback_data":"rej:"+pid}]]}


def deliver(ctx, now, p, post):
    # Confirm Instagram before sending anything to the public Telegram channel.
    s = ctx.secrets
    ready = {**p, "post":post}
    if not p.get("ig_id"):
        urls = pipeline._media_urls(ctx, ready)
        if not s.instagram_ready or not urls or not all(media_store.is_live(u) for u in urls):
            if not p.get("warned"):
                tick.notify(ctx, "Instagram пока недоступен. Проверю снова. Telegram ждёт.")
                p["warned"] = True
            return ctx
        caption = captions.build(post, ctx.brand, "instagram", p["id"])
        try:
            result = instagram.publish(s.ig_user_id, s.ig_token, post["format"], urls, caption)
        except instagram.InstagramError as err:
            try:
                recent = instagram._call("GET", s.ig_user_id+"/media", s.ig_token,
                    fields="id,caption,permalink,timestamp", limit=10)["data"]
                result = next((m for m in recent if m.get("caption","").strip() == caption.strip()
                    and datetime.fromisoformat(m["timestamp"]) >= datetime.fromisoformat(p["approved_at"])), None)
            except (instagram.InstagramError, KeyError, ValueError):
                result = None
            if not result:
                p["ig_errors"] = p.get("ig_errors",0)+1
                if p["ig_errors"] == 1:
                    tick.notify(ctx, "Instagram не подтвердил пост. Проверю повторно. Telegram ждёт.")
                if p["ig_errors"] >= 3 or isinstance(err, instagram.UnconfirmedPublish):
                    p["status"] = "check_instagram"
                    tick.notify(ctx, "Нужна проверка Instagram в Codex. Автоповторы остановлены.")
                return ctx
        p.update(ig_id=result["id"], ig_permalink=result.get("permalink",""))
    tg = ctx.with_(brand={**ctx.brand, "platforms":{"telegram":True,"instagram":False}})
    entry, problems = pipeline.publish(tg, ready, now, "admin")
    if not entry.get("tg_message_ids"):
        p["status"] = "check_telegram"
        tick.notify(ctx, "Instagram опубликован. Проверьте Telegram в Codex перед повтором.")
        return ctx
    entry.update(ig_id=p["ig_id"], ig_permalink=p["ig_permalink"])
    ctx.history["posts"].append(entry)
    ctx.state["pending"] = None
    tick.notify(ctx, "✅ Опубликовано на обеих площадках\nInstagram: "+(entry["ig_permalink"] or entry["ig_id"])
                +"\nTelegram: "+s.tg_channel)
    return ctx


def review(ctx, now, raw):
    s, state = ctx.secrets, ctx.state
    p = state.get("pending")
    items = json.loads(raw) if raw else []
    choices = [read_post(json.dumps(x), ctx.brand) for x in (items if isinstance(items,list) else [items])]
    selected = next((i for i,(k,_) in enumerate(choices) if k == state.get("codex_key")), None)
    swap = False
    for upd in inbox.updates(s,state):
        state["tg_offset"] = max(state.get("tg_offset", 0), upd["update_id"] + 1)
        intent = admin.parse_update(upd, s.tg_admin_id, state)
        if not intent:
            continue
        msg = upd.get("message", {})
        private = str(msg.get("chat", {}).get("id")) == str(s.tg_admin_id)
        cmd = intent.extra.get("name") if intent.kind == "cmd" else None
        if private and cmd == "cancel" and state.pop("awaiting_topic", None):
            tick.notify(ctx, "Ввод отменён. Предыдущий черновик сохранён.")
            continue
        if private and cmd == "topic":
            if (p and p["status"] != "waiting") or state.get("topic_request"):
                tick.notify(ctx, "Предыдущая заявка ещё обрабатывается.")
                continue
            state["awaiting_topic"] = True
            tick.notify(ctx, "Напишите тему одним сообщением. Для отмены — /cancel.")
            continue
        if private and intent.kind in ("chat","rewrite") and state.get("awaiting_topic"):
            if len(intent.arg) > 1500:
                tick.notify(ctx, "Сократите тему до 1500 символов и пришлите ещё раз.")
                continue
            state["topic_request"] = cloud.topic_request(upd["update_id"],intent.arg,seal_topic)
            state.pop("awaiting_topic", None)
            state.pop("cloud_queue", None)
            if p:
                telegram.clear_buttons(s.tg_token, s.tg_admin_id, p["preview_msg_id"])
            state["pending"] = p = None
            tick.notify(ctx, "Тему получил. Пришлю новый черновик на согласование. Публикация только после вашего одобрения.")
            continue
        if intent.kind == "reactions":
            ctx = tick.add_reactions(ctx, intent)
        elif intent.kind == "cmd" and intent.extra["name"] in ("pause", "resume", "status"):
            ctx = tick.handle_command(ctx, intent, now)
            if state is not ctx.state:
                state.update(ctx.state)
                ctx = ctx.with_(state=state)
        elif intent.kind in ("pub", "rej", "new", "own") and p and p["status"] == "waiting" and (
                intent.draft_id == p["id"] and intent.message_id == p["preview_msg_id"]):
            if not state.get("hook_cursor"):
                telegram.answer_callback(s.tg_token, intent.callback_id)
            if intent.kind == "own":
                state["awaiting_topic"] = True
                tick.notify(ctx, "Напишите тему одним сообщением. Можно сразу указать аудиторию, формат и пожелания. Отмена — /cancel.")
                continue
            state.pop("awaiting_topic", None)
            if intent.kind == "new" and (len(choices)<2 or selected is None or state.get("paused")):
                tick.notify(ctx, "Сейчас нет доступной замены. Черновик сохранён.")
                continue
            telegram.clear_buttons(s.tg_token, s.tg_admin_id, p["preview_msg_id"])
            if intent.kind == "new":
                selected = (selected + 1) % len(choices)
                state["pending"] = p = None
                swap = True
            elif intent.kind == "rej":
                state["pending"] = p = None
                tick.notify(ctx, "Черновик отклонён.")
            else:
                p.update(status="approved", approved_at=now.isoformat())
                tick.notify(ctx, "Одобрено. Загружаю материалы для публикации.")
        elif intent.callback_id:
            # A delayed or repeated click must never approve another draft.
            continue
        else:
            tick.notify(ctx, "Для новой темы нажмите «Своя тема» или введите /topic. В боте доступны /status, /pause и /resume.")
    request = state.get("topic_request")
    if request and (not choices or choices[0][1].get("request_id") != request["id"]):
        return ctx
    if state.get("awaiting_topic") or not raw or state.get("paused"):
        return ctx
    if not choices or (not p and selected is not None and not swap):
        return ctx
    key, post = choices[selected or 0]
    if not p:
        if state.get("codex_key") == key:
            return ctx
        pid = pipeline.new_id(now)
        media = pipeline.render_media(ctx, post, pid)
        telegram.send_post(s.tg_token, s.tg_admin_id, post["format"], pipeline.media_paths({"media": media}),
                           captions.build(post, ctx.brand, "telegram"))
        msg = telegram.send_text(s.tg_token, s.tg_admin_id,
            "AMU Logistics · " + post["topic"] + "\nПубликация в Telegram и Instagram только после вашего одобрения. Для новой темы нажмите «Своя тема» или введите /topic.",
            markup=buttons(pid))
        state.pop("topic_request", None)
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
        inbox.followup()
        return ctx
    return deliver(ctx, now, p, post)


def run():
    brand = {**load_brand(), "approval_mode":"manual", "stock_photo_share":0}
    now = datetime.now(tz(brand))
    ctx = pipeline.Ctx(brand=brand, secrets=load_secrets(), strategy=storage.load("strategy", {}),
        history=storage.load("history", {"posts":[]}), state=storage.load("state", tick.DEFAULT_STATE),
        rng=random.Random(0))
    legacy = os.getenv("CODEX_POST", "")
    had_pending = bool(ctx.state.get("pending"))
    # Retire only a completed batch. Never replay the old GitHub secret.
    if ctx.state.get("cloud_queue") and not had_pending and ctx.state.get("codex_key"):
        ctx.state.pop("cloud_queue")
        ctx.state["legacy_seen"] = hashlib.sha256(legacy.encode()).hexdigest()
    if ctx.state.get("legacy_seen") == hashlib.sha256(legacy.encode()).hexdigest():
        legacy = ""
    ctx = review(ctx, now, cloud.queue(ctx.state, legacy))
    if not ctx.state.get("pending") and (not had_pending or ctx.state.get("topic_request")):
        cloud.prepare(ctx, now)
        if ctx.state.get("cloud_queue") and not ctx.state.get("codex_key"):
            inbox.followup()
    ctx.state["cloud_enabled"] = cloud.enabled()
    storage.save("state", ctx.state)
    storage.save("history", ctx.history)
    if learn.metrics_due(ctx.state, now):
        storage.save("history", learn.collect_metrics(ctx.secrets, ctx.history, now))
        storage.save("state", {**ctx.state, "last_metrics_at":now.isoformat()})


if __name__ == "__main__":
    run()
