"""Each review owns a private batch. Route buttons by draft AND Telegram message."""

import hashlib
import json
from datetime import datetime, timedelta

from . import admin, cloud, inbox, telegram, tick

LIMIT = 5


def pack(raw):
    return cloud.cipher().encrypt(raw.encode()).decode()


def unpack(slot):
    return cloud.cipher().decrypt(slot["batch"].encode()).decode()


def migrate(state, legacy):
    if "drafts" in state:
        return
    from .codex_queue import read_post
    from .config import load_brand

    slots = []
    p = state.get("pending")
    if p:
        raw = cloud.queue(state, legacy)
        posts = json.loads(raw)
        if not isinstance(posts, list):
            posts = [posts]
        keys = [read_post(json.dumps(x), load_brand())[0] for x in posts]
        if state["codex_key"] not in keys:
            raise ValueError("Missing original review batch")
        slots.append(dict(pending=p, batch=pack(raw), codex_key=state["codex_key"]))
        state.pop("cloud_queue", None)
    state["drafts"] = slots
    state["pending"] = None
    state.pop("codex_key", None)
    state["legacy_seen"] = hashlib.sha256(legacy.encode()).hexdigest()
    if state.get("awaiting_topic"):
        state["awaiting_topic"] = p["id"] if p else "create"


def local(ctx, slot):
    state = dict(ctx.state, pending=slot.get("pending"), codex_key=slot.get("codex_key"))
    for k in ("topic_request", "awaiting_topic", "cloud_queue"):
        state.pop(k, None)
    return ctx.with_(state=state)


def show(ctx, now, raw, old=None):
    from .codex_queue import review

    state = ctx.state
    slots = state["drafts"]
    if not old and len(slots) >= LIMIT:
        return
    active = local(ctx, {})
    result = review(active, now, raw, events=[])
    p = result.state["pending"]
    if not p:
        raise ValueError("Preview was not created")
    item = dict(pending=p, codex_key=result.state["codex_key"], batch=pack(raw))
    if old:
        slots[slots.index(old)] = item
        telegram.clear_buttons(
            ctx.secrets.tg_token, ctx.secrets.tg_admin_id, old["pending"]["preview_msg_id"]
        )
    else:
        slots.append(item)
    return item


def remind(ctx, now):
    s = ctx.secrets
    for slot in ctx.state["drafts"]:
        p = slot["pending"]
        if p["status"] != "waiting" or p.get("reminded_at"):
            continue
        if now - datetime.fromisoformat(p["created_at"]) < timedelta(hours=24):
            continue
        try:
            telegram.send_text(
                s.tg_token,
                s.tg_admin_id,
                "Этот черновик ещё ждёт Вашего решения. Кнопки в исходном сообщении работают. Без одобрения пост не выйдет.",
                reply_to=p["preview_msg_id"],
            )
        except telegram.TelegramError:
            print("Reminder delivery failed", flush=True)
        else:
            p["reminded_at"] = now.isoformat()


def find(slots, pid):
    return next((x for x in slots if x["pending"]["id"] == pid), None)


def handle(ctx, now, upd):
    from .codex_queue import read_post, seal_topic

    state, s = ctx.state, ctx.secrets
    slots = state["drafts"]
    intent = admin.parse_update(upd, s.tg_admin_id, state)
    if not intent:
        return ctx
    if intent.kind == "reactions":
        return tick.add_reactions(ctx, intent)
    if intent.callback_id:
        item = find(slots, intent.draft_id)
        if not item:
            return ctx
        p = item["pending"]
        if p["status"] != "waiting" or intent.message_id != p["preview_msg_id"]:
            return ctx
        if not state.get("hook_cursor"):
            telegram.answer_callback(s.tg_token, intent.callback_id)
        if intent.kind == "own":
            if state.get("topic_request") or state.get("cloud_queue"):
                tick.notify(ctx, "Сначала дождитесь ответа на предыдущую заявку.")
                return ctx
            state["awaiting_topic"] = p["id"]
            tick.notify(ctx, "Пришлите тему для замены этого черновика. Отмена — /cancel.")
            return ctx
        if intent.kind == "new":
            if state.get("paused"):
                tick.notify(ctx, "Бот на паузе. Для продолжения — /resume.")
                return ctx
            posts = json.loads(unpack(item))
            posts = posts if isinstance(posts, list) else [posts]
            if len(posts) < 2:
                tick.notify(ctx, "Нет запасных вариантов. Можно предложить свою тему.")
                return ctx
            show(ctx, now, json.dumps(posts[1:] + posts[:1]), item)
        elif intent.kind in ("pub", "rej"):
            if intent.kind == "pub":
                p.update(status="approved", approved_at=now.isoformat())
                tick.notify(
                    ctx,
                    "Одобрено. Публикация после /resume."
                    if state.get("paused")
                    else "Одобрено. Подготовлю материалы для Instagram и Telegram.",
                )
            else:
                slots.remove(item)
                tick.notify(ctx, "Черновик отклонён.")
            telegram.clear_buttons(s.tg_token, s.tg_admin_id, p["preview_msg_id"])
        if state.get("awaiting_topic") == p["id"]:
            state.pop("awaiting_topic", None)
        return ctx
    if str(upd.get("message", {}).get("chat", {}).get("id")) != str(s.tg_admin_id):
        return ctx
    cmd = intent.extra.get("name")
    if cmd in ("pause", "resume"):
        updated = tick.handle_command(ctx, intent, now)
        state.update(updated.state)
        return updated.with_(state=state)
    if cmd == "status":
        lines = ["На паузе" if state.get("paused") else "Работаю", f"Черновиков: {len(slots)} из {LIMIT}"]
        for item in slots:
            p = item["pending"]
            post = json.loads(unpack(item))
            if isinstance(post, list):
                post = next(x for x in post if read_post(json.dumps(x), ctx.brand)[0] == item["codex_key"])
            status = {"waiting": "ждёт решения", "approved": "одобрен"}.get(p["status"], "нужна проверка")
            lines.append(f"• {post['topic']} — {status}")
        tick.notify(ctx, "\n".join(lines))
    elif cmd == "cancel":
        state.pop("awaiting_topic", None)
        tick.notify(ctx, "Ввод темы отменён.")
    elif cmd == "topic":
        if len(slots) >= LIMIT or state.get("topic_request") or state.get("cloud_queue"):
            tick.notify(ctx, "Нет свободного места. Можно заменить тему кнопкой под черновиком.")
        else:
            state["awaiting_topic"] = "create"
            tick.notify(ctx, "Напишите тему одним сообщением. Отмена — /cancel.")
    elif state.get("awaiting_topic") and intent.kind in ("chat", "rewrite"):
        if len(intent.arg) > 1500:
            tick.notify(ctx, "Сократите тему до 1500 символов.")
            return ctx
        if state.get("cloud_queue") or state.get("topic_request"):
            tick.notify(ctx, "Дождитесь готового черновика и повторите сообщение.")
            return ctx
        target = state.pop("awaiting_topic")
        if target == "create" and len(slots) >= LIMIT:
            tick.notify(ctx, "Очередь заполнена. Используйте кнопку под черновиком.")
            return ctx
        state["topic_request"] = {
            **cloud.topic_request(upd["update_id"], intent.arg, seal_topic),
            "target": target,
        }
        tick.notify(ctx, "Тему получил. Пришлю черновик на согласование.")
    else:
        tick.notify(ctx, "/status — очередь, /topic — своя тема, /pause и /resume — управление публикациями.")
    return ctx


def cycle(ctx, now, legacy):
    from .codex_queue import review

    state = ctx.state
    upgrading = "drafts" not in state and state.get("pending") is not None
    migrate(state, legacy)
    if upgrading:
        state["catch_up_date"] = str(now.date())
    slots = state["drafts"]
    for upd in inbox.updates(ctx.secrets, state):
        ctx = handle(ctx, now, upd)
        state["tg_offset"] = max(state.get("tg_offset", 0), upd["update_id"] + 1)
    if state.get("paused"):
        return ctx
    remind(ctx, now)
    # One delivery per runner. Other approvals survive in the committed queue.
    approved = [x for x in slots if x["pending"]["status"] == "approved"]
    if approved:
        item = min(approved, key=lambda x: x["pending"]["approved_at"])
        result = review(local(ctx, item), now, unpack(item), events=[])
        if not result.state["pending"]:
            slots.remove(item)
        if len(approved) > 1 and (item not in slots or item["pending"]["status"] != "approved"):
            inbox.followup()
        return ctx
    req = state.get("topic_request", {})
    target = req.get("target", "create")
    old = find(slots, target)
    if target != "create" and (not old or old["pending"]["status"] != "waiting"):
        state.pop("topic_request", None)
        state.pop("cloud_queue", None)
        tick.notify(ctx, "Исходный черновик уже изменён. Чтобы создать новый, нажмите /topic.")
        return ctx
    digest = hashlib.sha256(legacy.encode()).hexdigest()
    if not state.get("cloud_queue") and legacy and digest != state.get("legacy_seen"):
        if not req or json.loads(legacy)[0].get("request_id") == req["id"]:
            state["cloud_queue"] = pack(legacy)
            state["legacy_seen"] = digest
    if state.get("cloud_queue"):
        raw = cloud.queue(state, "")
        if show(ctx, now, raw, old):
            state.pop("cloud_queue")
            state.pop("topic_request", None)
            state["last_draft_at"] = now.isoformat()
            state.pop("catch_up_date", None)
            if not req:
                state["scheduled_at"] = [*state.get("scheduled_at", []), now.isoformat()][-12:]
        return ctx
    cloud.prepare(ctx, now)
    if state.get("cloud_queue"):
        inbox.followup()
    return ctx
