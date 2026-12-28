"""End-to-end runs of the scheduler with fake Telegram, Instagram, model and renderer."""
import json
import random
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from bot import llm, pipeline, storage, tick
from bot.config import Secrets, load_brand
from bot.pipeline import Ctx

TZ = ZoneInfo("Asia/Tashkent")
SAMPLE = json.loads((Path(__file__).parent / "fixtures" / "sample_post.json").read_text(encoding="utf-8"))
# live strategy, pinned to the frequency these tests were written for
STRATEGY = {**json.loads((Path(__file__).parent.parent / "data" / "strategy.json").read_text(encoding="utf-8")), "posts_per_week": 5}
SECRETS = Secrets(gemini_key="g", anthropic_key="", tg_token="t", tg_admin_id="42", tg_channel="@chan",
                  ig_user_id="ig", ig_token="tok", media_base_url="https://u.github.io/r")


class FakeTelegram:
    def __init__(self):
        self.updates, self.sent, self.posts, self.next_id = [], [], [], 100
        self.polls, self.later = [], []

    def get_updates(self, token, offset, timeout=0):
        self.polls.append(timeout)
        if timeout and self.later:  # a long poll returns the next button press as it happens
            self.updates.append(self.later.pop(0))
        return [u for u in self.updates if u["update_id"] >= offset]

    def send_text(self, token, chat_id, text, markup=None, reply_to=None, preview_url=None):
        self.next_id += 1
        self.sent.append({"chat": chat_id, "text": text, "markup": markup})
        return {"message_id": self.next_id}

    def send_post(self, token, chat_id, fmt, files, caption, first_image_url=None, markup=None):
        self.next_id += 1
        self.posts.append({"chat": chat_id, "fmt": fmt, "caption": caption, "markup": markup})
        return [self.next_id]

    def answer_callback(self, *a, **k):
        pass

    def clear_buttons(self, *a, **k):
        pass

    def texts(self):
        return "\n".join(m["text"] for m in self.sent)


@pytest.fixture
def env(monkeypatch, tmp_path):
    tg = FakeTelegram()
    for name in ("get_updates", "send_text", "send_post", "answer_callback", "clear_buttons"):
        monkeypatch.setattr(f"bot.telegram.{name}", getattr(tg, name))
    calls = {"write": 0, "ig": []}

    def write_post(*a, wish="", fmt=None, content_type=None, **k):
        calls["write"] += 1
        return {**SAMPLE, "topic": f"тема {calls['write']} {wish}".strip(), "format": fmt or "carousel"}

    monkeypatch.setattr("bot.writer.write_post", write_post)
    monkeypatch.setattr("bot.writer.rewrite_post", lambda s, b, st, post, instr: {**post, "caption_ru": instr})
    def render_media(ctx, post, pid):
        (tmp_path / pid).mkdir(exist_ok=True)
        (tmp_path / pid / "feed-1.jpg").write_bytes(b"x")
        return {"files": [f"{pid}/feed-1.jpg"], "photo": "a.jpg"}

    monkeypatch.setattr("bot.pipeline.render_media", render_media)
    monkeypatch.setattr("bot.media_store.is_live", lambda url: True)
    monkeypatch.setattr("bot.instagram.publish", lambda *a: calls["ig"].append(a) or {"id": "m1", "permalink": "https://ig/p/1"})
    monkeypatch.setattr("bot.instagram.insights", lambda *a: {"reach": 100, "likes": 5})
    monkeypatch.setattr("bot.pipeline.MEDIA_DIR", tmp_path)
    monkeypatch.setattr("bot.tick.MEDIA_DIR", tmp_path)
    monkeypatch.setattr("bot.media_store.MEDIA_DIR", tmp_path)
    monkeypatch.setattr("bot.storage.DATA_DIR", tmp_path)
    return tg, calls


def make_ctx(brand=None, state=None, history=None):
    return Ctx(brand=brand or load_brand(), secrets=SECRETS, strategy=dict(STRATEGY),
               state={**tick.DEFAULT_STATE, **(state or {})}, history=history or {"posts": []}, rng=random.Random(1))


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=TZ)


def step(ctx, now):
    ctx = tick.process_updates(ctx, now)
    ctx = tick.maybe_publish(ctx, now)
    ctx = tick.maybe_draft(ctx, now)
    return tick.maybe_publish(ctx, now)


def button(uid, action, draft_id):
    return {"update_id": uid, "callback_query": {"id": f"c{uid}", "from": {"id": 42}, "data": f"{action}:{draft_id}",
                                                 "message": {"message_id": 1}}}


def test_draft_then_admin_approves(env):
    tg, calls = env
    ctx = step(make_ctx(), at(2, 7))
    draft = ctx.state["pending"]
    assert draft and draft["publish_at"] == at(2, 9).isoformat()
    assert tg.posts[0]["chat"] == "42" and "Черновик" in tg.texts()

    tg.updates.append(button(1, "pub", draft["id"]))
    ctx = step(ctx, at(2, 7, 15))
    assert ctx.state["pending"] is None
    post = ctx.history["posts"][-1]
    assert post["approved_by"] == "admin" and post["ig_permalink"] == "https://ig/p/1"
    assert tg.posts[-1]["chat"] == "@chan" and "Опубликовано" in tg.texts()
    assert "Рассчитать доставку" in str(tg.posts[-1]["markup"])
    assert calls["ig"][0][2] == "carousel"


def test_no_answer_publishes_at_slot_time(env):
    tg, _ = env
    ctx = step(make_ctx(brand={**load_brand(), "approval_mode": "auto_after_timeout"}), at(2, 7))
    ctx = step(ctx, at(2, 8, 45))
    assert ctx.state["pending"] is not None
    ctx = step(ctx, at(2, 9))
    assert ctx.history["posts"][-1]["approved_by"] == "timeout"


def test_manual_mode_waits_for_button(env):
    brand = {**load_brand(), "approval_mode": "manual"}
    ctx = step(make_ctx(brand=brand), at(2, 7))
    ctx = step(ctx, at(2, 12))
    assert ctx.state["pending"] and not ctx.history["posts"]


def test_reply_rewrites_draft(env):
    tg, _ = env
    ctx = step(make_ctx(), at(2, 7))
    old = ctx.state["pending"]
    tg.updates.append({"update_id": 1, "message": {"from": {"id": 42}, "text": "сделай короче",
                                                    "reply_to_message": {"message_id": old["preview_msg_id"]}}})
    ctx = step(ctx, at(2, 7, 15))
    new = ctx.state["pending"]
    assert new["post"]["caption_ru"] == "сделай короче" and new["edits"] == 1 and new["id"] != old["id"]


def test_reject_and_new_topic(env):
    tg, calls = env
    ctx = step(make_ctx(), at(2, 7))
    tg.updates.append(button(1, "new", ctx.state["pending"]["id"]))
    ctx = step(ctx, at(2, 7, 15))
    assert calls["write"] == 2 and ctx.history["posts"][-1]["status"] == "replaced"
    tg.updates.append(button(2, "rej", ctx.state["pending"]["id"]))
    ctx = step(ctx, at(2, 7, 30))
    assert ctx.state["pending"] is None and ctx.history["posts"][-1]["status"] == "rejected"


def test_stale_button_is_ignored(env):
    tg, _ = env
    ctx = step(make_ctx(), at(2, 7))
    tg.updates.append(button(1, "pub", "old-id"))
    ctx = step(ctx, at(2, 7, 15))
    assert ctx.state["pending"]["status"] == "waiting"


def test_now_command_with_format(env):
    tg, _ = env
    tg.updates.append({"update_id": 5, "message": {"from": {"id": 42}, "text": "/now рилс про ЖД"}})
    ctx = step(make_ctx(), at(2, 15))
    assert ctx.state["pending"]["post"]["format"] == "reels"
    assert ctx.state["tg_offset"] == 6


def test_pause_stops_drafts(env):
    tg, calls = env
    tg.updates.append({"update_id": 1, "message": {"from": {"id": 42}, "text": "/pause"}})
    ctx = step(make_ctx(), at(2, 7))
    assert ctx.state["paused"] and calls["write"] == 0


def test_generation_error_is_reported_once(env, monkeypatch):
    tg, _ = env
    monkeypatch.setattr("bot.writer.write_post", lambda *a, **k: (_ for _ in ()).throw(llm.LLMError("quota")))
    ctx = step(make_ctx(), at(2, 7))
    ctx = step(ctx, at(2, 7, 15))
    assert tg.texts().count("quota") == 1 and ctx.state["pending"] is None


def test_waits_for_github_pages(env, monkeypatch):
    tg, _ = env
    monkeypatch.setattr("bot.media_store.is_live", lambda url: False)
    ctx = step(make_ctx(), at(2, 7))
    tg.updates.append(button(1, "pub", ctx.state["pending"]["id"]))
    ctx = step(ctx, at(2, 7, 15))
    assert ctx.state["pending"]["status"] == "approved"  # postponed, not lost
    ctx = step(ctx, at(2, 8, 5))
    post = ctx.history["posts"][-1]
    assert post.get("tg_message_ids") and "ig_id" not in post and "GitHub Pages" in tg.texts()


def test_reactions_and_weekly_learning(env, monkeypatch):
    tg, _ = env
    posts = [{"id": f"p{i}", "published_at": (at(2, 9) - timedelta(days=i)).isoformat(), "topic": f"t{i}",
              "content_type": "customs_faq", "format": "photo", "ig_id": f"m{i}", "tg_message_ids": [i]} for i in range(1, 4)]
    tg.updates.append({"update_id": 1, "message_reaction_count": {"message_id": 2, "reactions": [{"total_count": 4}]}})
    monkeypatch.setattr("bot.llm.generate_json", lambda *a, **k: ({"posts_per_week": 2, "summary_ru": "Больше рилс"}, []))
    ctx = tick.process_updates(make_ctx(history={"posts": posts}), at(2, 10))
    ctx = tick.maybe_learn(ctx, at(2, 10))
    assert ctx.history["posts"][1]["metrics"]["tg_reactions"] == 4
    assert ctx.history["posts"][0]["metrics"]["ig"]["reach"] == 100
    assert ctx.strategy["posts_per_week"] == 2 and "Больше рилс" in tg.texts()
    assert storage.load("strategy_log", {"entries": []})["entries"]


def test_status_and_settings_commands(env):
    tg, _ = env
    tg.updates += [{"update_id": 1, "message": {"from": {"id": 42}, "text": "/status"}},
                   {"update_id": 2, "message": {"from": {"id": 42}, "text": "/freq 3"}},
                   {"update_id": 3, "message": {"from": {"id": 7}, "text": "/pause"}}]
    ctx = tick.process_updates(make_ctx(), at(2, 15))
    assert "Работаю" in tg.texts() and ctx.strategy["posts_per_week"] == 3 and not ctx.state["paused"]


def test_redo_rebuilds_same_type_and_format(env):
    tg, calls = env
    ctx = step(make_ctx(), at(2, 7))
    old = ctx.state["pending"]
    tg.updates.append({"update_id": 1, "message": {"from": {"id": 42}, "text": "/redo про ЖД"}})
    ctx = step(ctx, at(2, 7, 15))
    new = ctx.state["pending"]
    assert new["id"] != old["id"] and new["post"]["format"] == old["post"]["format"]
    assert "про ЖД" in new["post"]["topic"] and ctx.history["posts"][-1]["status"] == "replaced"


def test_watch_answers_buttons_within_the_run(env, monkeypatch):
    tg, calls = env
    monkeypatch.setattr(tick, "WATCH", timedelta(milliseconds=300))  # fake polls return at once
    ctx = step(make_ctx(), at(2, 7))
    draft = ctx.state["pending"]
    tg.later = [button(1, "new", draft["id"])]
    ctx = tick.watch(ctx, datetime.now(TZ))  # a long poll brings the press; the new draft keeps waiting
    new = ctx.state["pending"]
    assert new["id"] != draft["id"] and calls["write"] == 2 and "Готовлю новый вариант" in tg.texts()
    tg.later = [button(2, "pub", new["id"])]
    ctx = tick.watch(ctx, datetime.now(TZ))
    assert ctx.state["pending"] is None and ctx.history["posts"][-1]["approved_by"] == "admin"
    assert tg.polls[-1] == tick.LONG_POLL_SECONDS


def test_watch_stops_when_time_is_up(env):
    tg, _ = env
    ctx = step(make_ctx(), at(2, 7))
    ctx = tick.watch(ctx, datetime.now(TZ) - tick.WATCH)
    assert ctx.state["pending"] and tg.polls == [0]


def test_lost_media_drops_draft_instead_of_crashing(env):
    tg, _ = env
    ctx = step(make_ctx(), at(2, 7))
    pid = ctx.state["pending"]["id"]
    (tick.MEDIA_DIR / pid / "feed-1.jpg").unlink()
    ctx.state["pending"]["status"] = "approved"
    ctx = tick.maybe_publish(ctx, at(2, 9))
    assert ctx.state["pending"] is None
    assert ctx.history["posts"][-1]["status"] == "media_lost"
    assert all(p["chat"] != "@chan" for p in tg.posts)


def test_codex_review(env):
    from bot.codex_queue import review
    import json
    tg, calls = env
    raw = json.dumps({**SAMPLE, "format":"carousel"})
    ctx = review(make_ctx(), at(2,7), raw)
    p = ctx.state["pending"]
    assert "caption_ru" not in json.dumps(ctx.state)
    action = button(2,"pub",p["id"])
    action["callback_query"]["message"]["message_id"] = p["preview_msg_id"]
    action["callback_query"]["from"]["id"] = 99
    tg.updates.append(action)
    ctx = review(ctx, at(3,10), raw)
    assert not calls["ig"] and p["status"] == "waiting"
    action["update_id"] = 3
    action["callback_query"]["from"]["id"] = 42
    tg.updates.append(action)
    ctx = review(ctx, at(3,11), raw)
    assert p["status"] == "approved" and not calls["ig"]
    ctx = review(ctx, at(3,12), raw)
    assert len(calls["ig"]) == 1 and not ctx.state["pending"]
    assert not review(ctx, at(4,12), raw).state["pending"]


def test_codex_topics_and_instagram_gate(env, monkeypatch):
    from bot.codex_queue import review
    from bot import instagram
    tg, calls = env
    raw = json.dumps([{**SAMPLE,"format":"carousel","topic":t} for t in ("a","b")])
    ctx = review(make_ctx(), at(2,7), raw)
    def click(kind, uid):
        p = ctx.state["pending"]
        event = button(uid, kind, p["id"])
        event["callback_query"]["message"]["message_id"] = p["preview_msg_id"]
        tg.updates.append(event)
    first = ctx.state["codex_key"]
    click("new",1)
    ctx = review(ctx, at(2,8),raw)
    assert first != ctx.state["codex_key"] and ctx.state["pending"]["status"] == "waiting"
    click("pub",2)
    ctx = review(ctx, at(2,9),raw)
    with monkeypatch.context() as m:
        def fail(*args):
            raise instagram.InstagramError("failed")
        m.setattr(instagram,"publish",fail)
        m.setattr(instagram,"_call",lambda *args,**kw: {"data":[]})
        ctx = review(ctx, at(2,10),raw)
        assert not ctx.history["posts"] and len(tg.posts)==2
    ctx = review(ctx, at(2,11),raw)
    assert ctx.history["posts"][0]["topic"]=="b" and len(tg.posts)==3
    assert not review(ctx, at(2,12),raw).state["pending"]


def test_private_topic(env):
    from bot.codex_queue import review
    tg, calls = env
    raw = json.dumps({**SAMPLE,"format":"carousel"})
    ctx = review(make_ctx(), at(2,7), raw)
    p = ctx.state["pending"]
    click = button(3,"own",p["id"])
    click["callback_query"]["message"]["message_id"] = p["preview_msg_id"]
    def text(uid, body, user=42):
        return {"update_id":uid,"message":{"chat":{"id":user},"from":{"id":user},"text":body}}
    tg.updates.extend([click,text(4,"private topic",66)])
    ctx = review(ctx, at(2,8),raw)
    assert ctx.state["awaiting_topic"] and not ctx.state.get("topic_request")
    tg.updates.append(text(5,"/cancel"))
    ctx = review(ctx, at(2,9),raw)
    assert ctx.state["pending"] == p and not ctx.state.get("awaiting_topic")
    tg.updates.extend([text(6,"/topic"),text(7,"private topic")])
    ctx = review(ctx, at(2,10),raw)
    assert not ctx.state["pending"] and "private topic" not in json.dumps(ctx.state)
    assert ctx.state["topic_request"]["id"]=="7"
    ctx = review(ctx, at(2,11),json.dumps([{**SAMPLE,"format":"carousel","request_id":"7"}]))
    assert not ctx.state.get("topic_request") and ctx.state["pending"]["status"]=="waiting"
    assert not calls["ig"] and len(tg.posts)==2


def test_cloud_private_generation(env, monkeypatch):
    from bot import cloud, codex_queue
    from cryptography.fernet import Fernet
    monkeypatch.setenv("AMU_QUEUE_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("OPENAI_API_KEY","mock")
    ctx = make_ctx()
    now = at(2,9)
    ctx.state["topic_request"] = cloud.topic_request(42, "private subject", None)
    posts = [{**SAMPLE,"format":"photo","topic":str(i),"photo_tag":"truck",
              "slides":[{"title_ru":"Title","text_ru":"Details"}]} for i in range(3)]
    def response(*args, **kwargs):
        assert "private subject" in kwargs["json"]["input"]
        assert "json" in kwargs["json"]["input"].lower()
        assert kwargs["json"]["store"] is False
        class Result:
            def raise_for_status(self): pass
            def json(self):
                return {"status":"completed","output":[{"content":[{"type":"output_text",
                       "text":json.dumps(dict(zip(("primary","alternative","third"),posts)))}]}]}
        return Result()
    monkeypatch.setattr(cloud.requests,"post",response)
    cloud.prepare(ctx,now)
    assert "private subject" not in json.dumps(ctx.state)
    assert "Details" not in json.dumps(ctx.state)
    raw = cloud.queue(ctx.state,"")
    ctx = codex_queue.review(ctx,now,raw)
    assert ctx.state["pending"]["status"]=="waiting" and not ctx.state.get("topic_request")
    assert not cloud.due(ctx,now+timedelta(days=2))
    assert len(env[0].posts)==1 and not env[1]["ig"]


def test_cloud_schedule_error_and_cooldown(env,monkeypatch):
    from bot import cloud
    from cryptography.fernet import Fernet
    monkeypatch.setenv("AMU_QUEUE_KEY",Fernet.generate_key().decode())
    monkeypatch.setenv("OPENAI_API_KEY","mock")
    ctx=make_ctx()
    now=at(2,9)
    assert cloud.due(ctx,now)
    ctx.state["last_draft_at"]=(now-timedelta(hours=35)).isoformat()
    assert not cloud.due(ctx,now)
    ctx.state["last_draft_at"]=None
    calls=[]
    def fail(*a):
        calls.append(1)
        raise ValueError()
    monkeypatch.setattr(cloud,"generate",fail)
    cloud.prepare(ctx,now)
    cloud.prepare(ctx,now+timedelta(minutes=10))
    assert calls==[1] and not ctx.state.get("pending") and not env[0].posts


def test_webhook_replay_and_approval(env,monkeypatch):
    from bot import codex_queue, inbox
    tg,calls=env
    raw=json.dumps({**SAMPLE,"format":"carousel"})
    ctx=codex_queue.review(make_ctx(),at(2,7),raw)
    p=ctx.state["pending"]
    event=button(45,"pub",p["id"])
    event["callback_query"]["message"]["message_id"]=p["preview_msg_id"]
    monkeypatch.setenv("AMU_HOOK_READ","test")
    monkeypatch.delenv("RUNNER_TEMP",raising=False)
    monkeypatch.setattr(inbox.telegram,"api",lambda *a: {"url":inbox.URL+"/telegram"})
    monkeypatch.setattr(inbox,"call",lambda *a,**kw: [{"seq":1,"update":event}])
    monkeypatch.setattr(inbox.telegram,"get_updates",lambda *a: pytest.fail("polling while webhook active"))
    ctx=codex_queue.review(ctx,at(2,8),raw)
    assert ctx.state["hook_cursor"]==1 and p["status"]=="approved" and not calls["ig"]
    ctx=codex_queue.review(ctx,at(2,9),raw)
    ctx=codex_queue.review(ctx,at(2,10),raw)
    assert len(calls["ig"])==1 and not ctx.state["pending"]


@pytest.fixture
def multi(env, monkeypatch):
    from bot import codex_queue, drafts
    from cryptography.fernet import Fernet
    monkeypatch.setenv("AMU_QUEUE_KEY",Fernet.generate_key().decode())
    monkeypatch.setenv("OPENAI_API_KEY","mock")
    monkeypatch.setattr("bot.cloud.generate",lambda *args: batch(10))
    raw = json.dumps(batch(0))
    ctx = codex_queue.review(make_ctx(),at(2,9),raw)
    drafts.migrate(ctx.state, raw)
    return ctx,raw,*env


def batch(n):
    return [{**SAMPLE,"topic":f"private {n+i}","format":"photo","photo_tag":"truck",
             "slides":[{"title_ru":"Title","text_ru":"Text"}]} for i in range(3)]


def press(tg, slot, action, uid):
    p = slot["pending"]
    event = button(uid,action,p["id"])
    event["callback_query"]["message"]["message_id"]=p["preview_msg_id"]
    tg.updates.append(event)
    return event


def test_old_waiting_review_reminder_and_schedule(multi):
    from bot import drafts
    ctx,raw,tg,calls=multi
    slots=ctx.state["drafts"]
    original=slots[0]["pending"].copy()
    drafts.cycle(ctx,at(3,8),raw)
    assert not slots[0]["pending"].get("reminded_at")
    drafts.cycle(ctx,at(3,9),raw)
    drafts.cycle(ctx,at(4,9),raw)
    assert ctx.state.get("cloud_queue")
    drafts.cycle(ctx,at(4,9,5),raw)
    assert tg.texts().count("ещё ждёт")==1 and len(slots)==2
    assert slots[0]["pending"]["preview_msg_id"]==original["preview_msg_id"]
    assert "private " not in json.dumps(ctx.state)
    assert not calls["ig"]
    press(tg,slots[0],"pub",1)
    drafts.cycle(ctx,at(4,10),raw)
    drafts.cycle(ctx,at(4,11),raw)
    assert len(calls["ig"])==1 and len(slots)==1
    assert ctx.history["posts"][0]["topic"]=="private 0"
    assert slots[0]["pending"]["status"]=="waiting"


def test_limit_and_independent_removal(multi):
    from bot import drafts,cloud
    ctx,raw,tg,calls=multi
    slots=ctx.state["drafts"]
    for i in range(1,6):
        drafts.show(ctx,at(2,9),json.dumps(batch(i*10)))
    assert len(slots)==5 and len(tg.posts)==5 and not cloud.due(ctx,at(4,9))
    stale=press(tg,slots[1],"pub",1)
    stale["callback_query"]["message"]["message_id"]=slots[0]["pending"]["preview_msg_id"]
    press(tg,slots[2],"new",2)
    press(tg,slots[4],"rej",3)
    drafts.cycle(ctx,at(2,10),raw)
    assert len(slots)==4 and cloud.due(ctx,at(4,9))
    assert all(slot["pending"]["status"]=="waiting" for slot in slots)
    assert json.loads(drafts.unpack(slots[2]))[0]["topic"]=="private 21"
    assert not calls["ig"]


def test_two_approvals_are_serial_and_independent(multi):
    from bot import drafts
    ctx,raw,tg,calls=multi
    drafts.show(ctx,at(2,9),json.dumps(batch(20)))
    for i,item in enumerate(ctx.state["drafts"],1):
        press(tg,item,"pub",i)
    for hour in (10,11,12,13,14):
        drafts.cycle(ctx,at(2,hour),raw)
    assert len(calls["ig"])==2
    assert [p["topic"] for p in ctx.history["posts"]]==["private 0","private 20"]
    assert not ctx.state["drafts"]


def test_custom_replaces_only_selected_slot(multi):
    from bot import drafts
    ctx,raw,tg,calls=multi
    slots=ctx.state["drafts"]
    drafts.show(ctx,at(2,9),json.dumps(batch(20)))
    untouched=slots[1]["pending"].copy()
    press(tg,slots[0],"own",1)
    tg.updates.append({"update_id":2,"message":{"chat":{"id":42},"from":{"id":42},"text":"requested topic"}})
    drafts.cycle(ctx,at(2,10),raw)
    drafts.cycle(ctx,at(2,11),raw)
    assert len(slots)==2 and slots[1]["pending"]==untouched
    assert json.loads(drafts.unpack(slots[0]))[0]["topic"]=="private 10"
    assert not calls["ig"]
