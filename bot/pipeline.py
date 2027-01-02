"""Draft → preview for the admin → publication on every platform."""
import logging
import random
import secrets as pysecrets
import shutil
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path

from . import captions, instagram, llm, media_store, render, stock, telegram, video, voice, writer
from .config import MEDIA_DIR, OUT_DIR, Secrets

log = logging.getLogger(__name__)
FORMAT_NAMES = {"photo": "фото", "carousel": "карусель", "reels": "рилс"}
MEDIA_WAIT = timedelta(minutes=45)  # how long to wait for GitHub Pages before posting to Telegram only


@dataclass(frozen=True)
class Ctx:
    brand: dict
    secrets: Secrets
    strategy: dict
    state: dict
    history: dict
    rng: random.Random

    def with_(self, **changes) -> "Ctx":
        return replace(self, **changes)


class NotReady(Exception):
    """Media is not public yet; try again on the next run."""


def new_id(now: datetime) -> str:
    return f"{now:%Y%m%d-%H%M}-{pysecrets.token_hex(2)}"


def choose_photo(ctx: Ctx, post: dict, work: Path) -> tuple[Path, str]:
    """Cover photo: a free stock photo for the topic (share set in brand.yaml) or one of the company's own photos.
    Returns the file and the key remembered in history so photos do not repeat."""
    if post.get("preview_photo"):
        name = post["preview_photo"]
        fixed = render.ASSETS_DIR / "photos" / Path(name).name
        if fixed.is_file() and fixed.suffix == ".jpg":
            return fixed, fixed.name
    used = [p.get("photo", "") for p in ctx.history.get("posts", [])]
    query = str(post.get("photo_query", "")).strip()
    if query and ctx.rng.random() < ctx.brand.get("stock_photo_share", 0.6):
        for found in stock.candidates(query, used, ctx.rng, ctx.secrets.pexels_key, ctx.secrets.pixabay_key):
            path = stock.download(found, work / "stock.jpg")
            if path and _photo_fits(ctx, path, post):
                return path, found.key
    own = render.pick_photo(post.get("photo_tag", ""), used, ctx.rng)
    return own, own.name


def _photo_fits(ctx: Ctx, path: Path, post: dict) -> bool:
    """Tags can lie (a passport tagged "customs"), so Claude looks at the photo itself.
    When no model can look, the stock photo is not used."""
    try:
        fits, reason = llm.photo_fits(ctx.secrets, ctx.brand, path, f"{post.get('topic', '')} ({post.get('photo_query', '')})")
    except llm.LLMError as err:
        log.warning("photo check unavailable, using own photo: %s", err)
        return False
    log.info("photo check: %s, %s", "fits" if fits else "rejected", reason)
    return fits


def render_media(ctx: Ctx, post: dict, post_id: str) -> dict:
    work = OUT_DIR / post_id
    photo, photo_key = choose_photo(ctx, post, work)
    clips = []
    if post["format"] == "reels" and not shutil.which("ffmpeg"):
        # The runner could not install ffmpeg: post the same slides as a carousel instead of failing.
        log.warning("ffmpeg missing, reels become a carousel")
        post["format"] = "carousel"
    if post["format"] == "reels":
        frames = render.render_slides(post, ctx.brand, work, "story", photo)
        reel, clips = _voiced_reel(ctx, post, frames, work)
        files = [reel or video.make_reel(frames, work / "reel.mp4", ctx.rng)]
    else:
        files = render.render_slides(post, ctx.brand, work, "feed", photo)
    stored = media_store.store(post_id, files)
    return {"files": [f.relative_to(MEDIA_DIR).as_posix() for f in stored], "photo": photo_key, "clips": clips}


def _clip_for(ctx: Ctx, query: str, topic: str, used: list[str], work: Path, i: int) -> tuple[Path, str] | None:
    """A stock clip for one scene; Claude checks its preview frame like a cover photo."""
    for found in stock.videos(query, used, ctx.secrets.pixabay_key)[:3]:
        thumb = stock.download_file(found.thumb, work / f"thumb-{i}.jpg", "image/") if found.thumb else None
        if not thumb or not _photo_fits(ctx, thumb, {"topic": topic, "photo_query": query}):
            continue
        clip = stock.download_file(found.url, work / f"clip-{i}.mp4", "video/")
        if clip:
            return clip, found.key
    return None


def _voiced_reel(ctx: Ctx, post: dict, frames: list[Path], work: Path) -> tuple[Path | None, list[str]]:
    """Reel with a Russian voice-over over stock clips: the cover opens it, the last slide closes it.
    Any failure falls back to the plain slideshow reel."""
    scenes_text = post.get("voiceover") or []
    if not scenes_text or not ctx.secrets.pixabay_key:
        return None, []
    try:
        phrases = voice.synthesize([s["text"] for s in scenes_text], work / "voice")
        used = [c for p in ctx.history.get("posts", []) for c in p.get("clips", [])]
        scenes, keys = [], []
        for i, scene in enumerate(scenes_text):
            if i == 0 or i == len(scenes_text) - 1:
                scenes.append(frames[0] if i == 0 else frames[-1])
                continue
            found = _clip_for(ctx, str(scene.get("video_query", "")), post.get("topic", ""), used + keys, work, i)
            if not found:
                # a scene without a fitting clip shows a slide instead of something off-topic
                scenes.append(frames[min(i, len(frames) - 1)])
                continue
            scenes.append(found[0])
            keys.append(found[1])
        if not keys:
            return None, []
        return video.make_voiced_reel(scenes, phrases, work / "reel.mp4", ctx.rng), keys
    except Exception as err:  # the plain reel is always a safe fallback
        log.warning("voiced reel failed, using slideshow: %s", err)
        return None, []


def make_draft(ctx: Ctx, now: datetime, publish_at: datetime, wish: str = "",
               fmt: str | None = None, content_type: str | None = None) -> dict:
    post = writer.write_post(ctx.secrets, ctx.brand, ctx.strategy, ctx.history, now, ctx.rng,
                             wish=wish, fmt=fmt, content_type=content_type)
    post_id = new_id(now)
    return {"id": post_id, "created_at": now.isoformat(), "publish_at": publish_at.isoformat(),
            "status": "waiting", "post": post, "media": render_media(ctx, post, post_id), "edits": 0, "wish": wish}


def media_paths(pending: dict) -> list[Path]:
    return [MEDIA_DIR / f for f in pending["media"]["files"]]


def keyboard(draft_id: str) -> dict:
    return {"inline_keyboard": [
        [{"text": "✅ Опубликовать сейчас", "callback_data": f"pub:{draft_id}"}],
        [{"text": "✏️ Изменить текст", "callback_data": f"edit:{draft_id}"},
         {"text": "🔄 Другая тема", "callback_data": f"new:{draft_id}"}],
        [{"text": "🎞 Другой формат", "callback_data": f"fmt:{draft_id}"},
         {"text": "❌ Отклонить", "callback_data": f"rej:{draft_id}"}],
    ]}


def preview_text(ctx: Ctx, pending: dict) -> str:
    post = pending["post"]
    mode = ctx.brand.get("approval_mode", "auto_after_timeout")
    when = datetime.fromisoformat(pending["publish_at"])
    lines = [
        f"📝 Черновик {pending['id']}",
        f"Тема: {post.get('topic', '')}",
        f"Тип: {post['content_type']} · формат: {FORMAT_NAMES.get(post['format'], post['format'])}",
    ]
    if post.get("sources"):
        lines.append("Источники: " + "; ".join(map(str, post["sources"]))[:600])
    if post.get("needs_fact_check"):
        lines.append("⚠️ В посте есть цифры или нормы — проверьте их.")
    if mode == "manual":
        lines.append("Опубликую только после кнопки «Опубликовать».")
    else:
        lines.append(f"⏰ Если не ответите, опубликую сам в {when:%H:%M} ({when:%d.%m}).")
    lines.append("Чтобы поправить текст — ответьте на это сообщение, что изменить.")
    return "\n".join(lines)


def send_preview(ctx: Ctx, pending: dict) -> dict:
    s = ctx.secrets
    caption = captions.build(pending["post"], ctx.brand, "telegram")
    telegram.send_post(s.tg_token, s.tg_admin_id, pending["post"]["format"], media_paths(pending), caption,
                       markup=telegram.url_buttons(ctx.brand.get("telegram_buttons")))
    msg = telegram.send_text(s.tg_token, s.tg_admin_id, preview_text(ctx, pending), markup=keyboard(pending["id"]))
    return {**pending, "preview_msg_id": msg["message_id"]}


def _media_urls(ctx: Ctx, pending: dict) -> list[str]:
    base = ctx.secrets.media_base_url
    return [media_store.public_url(base, p) for p in media_paths(pending)] if base else []


def publish(ctx: Ctx, pending: dict, now: datetime, approved_by: str) -> tuple[dict, list[str]]:
    """Returns the history entry and a list of problems to report to the admin."""
    post, s, platforms = pending["post"], ctx.secrets, ctx.brand.get("platforms", {})
    urls = _media_urls(ctx, pending)
    want_ig = platforms.get("instagram", True) and s.instagram_ready
    live = bool(urls) and all(media_store.is_live(u) for u in urls)
    waited = now - datetime.fromisoformat(pending.get("approved_at") or pending["created_at"])
    if want_ig and not live and waited < MEDIA_WAIT:
        raise NotReady("media is not on GitHub Pages yet")

    entry = {
        "id": pending["id"], "created_at": pending["created_at"], "published_at": now.isoformat(),
        "topic": post.get("topic", ""), "content_type": post["content_type"], "format": post["format"],
        "photo": pending["media"]["photo"], "photo_query": post.get("photo_query", ""),
        "clips": pending["media"].get("clips", []), "approved_by": approved_by, "edits": pending.get("edits", 0),
        "metrics": {},
    }
    problems = []
    if platforms.get("telegram", True):
        try:
            ids = telegram.send_post(s.tg_token, s.tg_channel, post["format"], media_paths(pending),
                                     captions.build(post, ctx.brand, "telegram", pending["id"]),
                                     first_image_url=urls[0] if live else None,
                                     markup=telegram.url_buttons(ctx.brand.get("telegram_buttons")))
            entry["tg_message_ids"] = ids
        except telegram.TelegramError as err:
            problems.append(f"Telegram: {err}")
    if want_ig:
        if not live:
            problems.append("Instagram: файлы не появились на GitHub Pages — проверьте, что Pages включён")
        else:
            try:
                res = instagram.publish(s.ig_user_id, s.ig_token, post["format"], urls,
                                        captions.build(post, ctx.brand, "instagram", pending["id"]))
                entry["ig_id"], entry["ig_permalink"] = res["id"], res["permalink"]
            except instagram.InstagramError as err:
                problems.append(f"Instagram: {err}")
    if "tg_message_ids" not in entry and "ig_id" not in entry:
        entry["published_at"] = None
        entry["status"] = "failed"
    return entry, problems
