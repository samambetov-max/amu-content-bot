"""Draw the AMU Logistics sticker set and upload it to Telegram.

    python tools/stickers.py render          # PNGs into out/stickers for a look
    python tools/stickers.py upload          # create the pack (or add new stickers to it)
"""
import base64
import json
import os
import sys
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from bot.render import _launch  # noqa: E402

OUT = ROOT / "out" / "stickers"
TITLE = "AMU Logistics"
SET_SUFFIX = "amulogistics"

NAVY, BLUE, ACCENT = "#0B1E4A", "#1D4DB5", "#F6A623"
W = 'fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"'
A = f'fill="none" stroke="{ACCENT}" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"'

# Each icon is drawn in a 200x200 box on the blue badge.
ICONS = {
    "logo": '<path d="M46 156 93 50a8 8 0 0 1 14 0l47 106" fill="none" stroke="#fff" stroke-width="20" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<path d="M44 124c14-13 27-13 40 0s26 13 39 0 22-12 33 0" fill="none" stroke="{ACCENT}" stroke-width="15" stroke-linecap="round"/>',
    "truck": f'<path d="M22 64h96v70H22zM118 88h34l26 26v20h-60z" {W}/>'
             f'<circle cx="56" cy="142" r="15" fill="{BLUE}" {A}/><circle cx="146" cy="142" r="15" fill="{BLUE}" {A}/>',
    "ship": f'<path d="M24 120h152l-20 38H44z" {W}/><path d="M54 120V96h30v24M90 120V78h30v42M126 120V96h24v24" {A}/>'
            f'<path d="M20 172c12 8 24 8 36 0s24-8 36 0 24 8 36 0 24-8 36 0" {W} stroke-width="7"/>',
    "plane": f'<path d="M100 26c8 0 12 10 12 22v34l60 34v16l-60-16v30l18 14v12l-30-8-30 8v-12l18-14v-30l-60 16v-16l60-34V48c0-12 4-22 12-22z" {W}/>',
    "train": f'<rect x="50" y="30" width="100" height="116" rx="22" {W}/><path d="M50 92h100" {W}/>'
             f'<circle cx="76" cy="120" r="7" fill="{ACCENT}"/><circle cx="124" cy="120" r="7" fill="{ACCENT}"/>'
             f'<path d="M70 146l-20 26M130 146l20 26M60 162h80" {A}/>',
    "box": f'<path d="M100 28l66 32v80l-66 32-66-32V60z M34 60l66 32 66-32M100 92v80" {W}/>'
           f'<circle cx="150" cy="148" r="30" fill="{ACCENT}"/><path d="M136 148l10 10 20-20" {W} stroke-width="8"/>',
    "calc": f'<rect x="48" y="24" width="104" height="152" rx="16" {W}/><rect x="66" y="44" width="68" height="30" rx="6" fill="{ACCENT}"/>'
            + "".join(f'<circle cx="{x}" cy="{y}" r="8" fill="#fff"/>' for x in (74, 100, 126) for y in (100, 126, 152)),
    "stamp": f'<rect x="34" y="28" width="104" height="136" rx="10" {W}/><path d="M58 64h56M58 90h56M58 116h30" {W} stroke-width="7"/>'
             f'<circle cx="138" cy="138" r="38" fill="{ACCENT}"/><path d="M120 138l12 12 24-24" {W} stroke-width="9"/>',
    "clock": f'<circle cx="100" cy="100" r="68" {W}/><path d="M100 60v42l28 18" {A}/>',
    "heart": f'<path d="M100 166S30 124 30 76c0-24 18-40 38-40 14 0 26 8 32 20 6-12 18-20 32-20 20 0 38 16 38 40 0 48-70 90-70 90z" fill="{ACCENT}" stroke="#fff" stroke-width="9" stroke-linejoin="round"/>',
    "chat": f'<path d="M30 46h140v86H86l-34 30v-30H30z" {W}/>'
            f'<circle cx="70" cy="90" r="9" fill="{ACCENT}"/><circle cx="100" cy="90" r="9" fill="{ACCENT}"/><circle cx="130" cy="90" r="9" fill="{ACCENT}"/>',
    "warehouse": f'<path d="M24 80l76-46 76 46v86H24z" {W}/><path d="M60 166v-56h80v56M60 130h80M60 148h80" {A}/>',
    "mosque": f'<path d="M24 164h152M60 164v-52c0-24 18-38 40-54 22 16 40 30 40 54v52M100 58V40M36 164V82M164 164V82" {W}/>'
              f'<path d="M30 82l6-14 6 14M158 82l6-14 6 14M88 164v-18a12 12 0 0 1 24 0v18" {A}/>',
    "lantern": f'<path d="M78 54h44l12 22v66l-12 22H78l-12-22V76zM100 54V34M66 76h68M66 142h68" {W}/>'
               f'<path d="M100 92c10 12 12 20 12 26a12 12 0 0 1-24 0c0-6 2-14 12-26z" fill="{ACCENT}"/>',
    "crescent": f'<path d="M112 34a68 68 0 1 0 50 108 54 54 0 1 1-50-108z" fill="{ACCENT}" stroke="#fff" stroke-width="9" stroke-linejoin="round"/>'
                '<path d="M140 62l6 14 15 1-11 10 4 15-14-8-14 8 4-15-11-10 15-1z" fill="#fff"/>',
    "tulip": f'<path d="M100 178V108" {W}/><path d="M100 160c-28 0-42-18-42-34 22 0 42 12 42 34zM100 146c24 0 38-16 38-30-20 0-38 10-38 30z" {A}/>'
             f'<path d="M68 46l16 14 16-22 16 22 16-14v30c0 18-14 30-32 30S68 94 68 76z" fill="{ACCENT}" stroke="#fff" stroke-width="9" stroke-linejoin="round"/>',
    "teapot": f'<path d="M54 92h92v38c0 22-20 36-46 36s-46-14-46-36zM76 92c0-14 10-22 24-22s24 8 24 22M54 106c-22 0-26 28-2 32" {W}/>'
              f'<circle cx="100" cy="62" r="7" fill="{ACCENT}"/><path d="M146 108c18-6 28-16 32-32" {A}/>',
    "sunrise": f'<path d="M58 140a42 42 0 0 1 84 0" {A}/><path d="M28 140h144M100 52v22M44 82l16 14M156 82l-16 14M60 166h80" {W}/>',
    "sparkle": f'<path d="M96 30c6 40 14 48 54 54-40 6-48 14-54 54-6-40-14-48-54-54 40-6 48-14 54-54z" fill="{ACCENT}" stroke="#fff" stroke-width="9" stroke-linejoin="round"/>'
               '<path d="M150 126c3 16 6 19 22 22-16 3-19 6-22 22-3-16-6-19-22-22 16-3 19-6 22-22z" fill="#fff"/>',
    "gift": f'<path d="M42 92h116v72H42zM34 66h132v26H34z" {W}/><path d="M100 66v98M100 66c-10-26-44-26-32-2M100 66c10-26 44-26 32-2" {A}/>',
}

# (file, icon, caption, emoji Telegram suggests the sticker for)
STICKERS = [
    ("01_hello", "logo", "Привет!", "👋"),
    ("02_truck", "truck", "Груз в пути", "🚚"),
    ("03_ship", "ship", "Плывёт к вам", "🚢"),
    ("04_plane", "plane", "Авиа — быстро", "✈️"),
    ("05_train", "train", "Ж/Д из Китая", "🚆"),
    ("06_delivered", "box", "Доставлено!", "📦"),
    ("07_calc", "calc", "Посчитаем", "🧮"),
    ("08_customs", "stamp", "Растаможено", "✅"),
    ("09_wait", "clock", "Секунду…", "⏳"),
    ("10_thanks", "heart", "Спасибо!", "❤️"),
    ("11_write", "chat", "Пишите нам", "💬"),
    ("12_warehouse", "warehouse", "На складе", "🏭"),
    ("13_juma", "mosque", "Жума мубарак", "🕌"),
    ("14_ramadan", "lantern", "Рамадан мубарак", "🌙"),
    ("15_ait", "crescent", "Айт мубарак", "⭐"),
    ("16_navruz", "tulip", "С Наврузом!", "🌷"),
    ("17_salam", "teapot", "Ассаламу алейкум", "🤝"),
    ("18_inshallah", "sunrise", "Ин ша Аллах", "🤲"),
    ("19_alhamdulillah", "sparkle", "Альхамдулиллах", "🙏"),
    ("20_holiday", "gift", "С праздником!", "🎉"),
]


def _html(icon: str, caption: str, font: str) -> str:
    return f"""<!doctype html><html><head><style>
@font-face {{ font-family: S; src: url(data:font/ttf;base64,{font}); }}
html, body {{ margin: 0; width: 512px; height: 512px; background: transparent; }}
.wrap {{ width: 512px; height: 512px; display: flex; flex-direction: column; align-items: center; justify-content: center;
  filter: drop-shadow(0 0 0 #fff) drop-shadow(5px 0 0 #fff) drop-shadow(-5px 0 0 #fff) drop-shadow(0 5px 0 #fff)
          drop-shadow(0 -5px 0 #fff) drop-shadow(0 8px 10px rgba(11,30,74,.35)); }}
.badge {{ width: 330px; height: 330px; border-radius: 96px; background: linear-gradient(150deg, {BLUE}, {NAVY});
  display: flex; align-items: center; justify-content: center; transform: rotate(-4deg); }}
.badge svg {{ width: 250px; height: 250px; }}
.cap {{ margin-top: -34px; padding: 14px 30px 16px; border-radius: 40px; background: {ACCENT}; color: {NAVY};
  font: {44 if len(caption) <= 13 else 38}px/1 S, sans-serif; white-space: nowrap; transform: rotate(2deg); }}
</style></head><body><div class="wrap">
<div class="badge"><svg viewBox="0 0 200 200">{ICONS[icon]}</svg></div><div class="cap">{caption}</div>
</div></body></html>"""


def render() -> list[Path]:
    OUT.mkdir(parents=True, exist_ok=True)
    font = base64.b64encode((ROOT / "assets/fonts/DejaVuSans-Bold.ttf").read_bytes()).decode()
    files = []
    with sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_page(viewport={"width": 512, "height": 512})
        for name, icon, caption, _ in STICKERS:
            page.set_content(_html(icon, caption, font))
            target = OUT / f"{name}.png"
            page.screenshot(path=str(target), omit_background=True)
            files.append(target)
        browser.close()
    return files


def _api(token: str, method: str, data: dict, files: dict | None = None) -> dict:
    res = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=data, files=files, timeout=60).json()
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res.get('description')}")
    return res["result"]


def upload() -> str:
    token, owner = os.environ["TG_BOT_TOKEN"], os.environ["TG_ADMIN_ID"]
    bot = _api(token, "getMe", {})["username"]
    name = f"{SET_SUFFIX}_by_{bot}"
    paths = render()
    try:
        existing = {s["emoji"] for s in _api(token, "getStickerSet", {"name": name})["stickers"]}
    except RuntimeError:
        existing = None
    for i, (path, (_, _, _, emoji)) in enumerate(zip(paths, STICKERS)):
        sticker = {"sticker": f"attach://f{i}", "format": "static", "emoji_list": [emoji]}
        files = {f"f{i}": path.open("rb")}
        if existing is None:
            _api(token, "createNewStickerSet",
                 {"user_id": owner, "name": name, "title": TITLE, "stickers": json.dumps([sticker])}, files)
            existing = {emoji}
        elif emoji not in existing:
            _api(token, "addStickerToSet", {"user_id": owner, "name": name, "sticker": json.dumps(sticker)}, files)
    return f"https://t.me/addstickers/{name}"


if __name__ == "__main__":
    print(upload() if sys.argv[1:] == ["upload"] else "\n".join(map(str, render())))
