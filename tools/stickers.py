"""Draw the AMU Logistics sticker set and upload it to Telegram.

    python tools/stickers.py render [kaa]    # PNGs into out/stickers[/kaa] for a look
    python tools/stickers.py upload [kaa]    # create the pack (or add new stickers to it)

`kaa` builds the Karakalpak twin pack: same art and emoji, captions from KAA.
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
F = 'stroke="#fff" stroke-width="9" stroke-linejoin="round"'  # white outline for filled shapes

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
    "loading": f'<path d="M16 58h112v74H16zM128 84h30l24 24v24h-54z" {W}/>'
               f'<circle cx="50" cy="142" r="14" fill="{BLUE}" {A}/><circle cx="152" cy="142" r="14" fill="{BLUE}" {A}/>'
               f'<rect x="34" y="80" width="30" height="30" rx="4" fill="{ACCENT}"/><path d="M76 95h32m-12-12 12 12-12 12" {A}/>',
    "pin": f'<path d="M100 176s-52-50-52-94a52 52 0 0 1 104 0c0 44-52 94-52 94z" {W}/><circle cx="100" cy="82" r="20" fill="{ACCENT}"/>',
    "rubber": f'<path d="M84 34h32v40H84zM56 74h88v28H56z" {W}/><path d="M44 120h112" {W}/>'
              f'<path d="M60 146h80M76 168h48" {A}/>',
    "sunrise": f'<path d="M58 140a42 42 0 0 1 84 0" {A}/><path d="M28 140h144M100 52v22M44 82l16 14M156 82l-16 14M60 166h80" {W}/>',
    "gift": f'<path d="M42 92h116v72H42zM34 66h132v26H34z" {W}/><path d="M100 66v98M100 66c-10-26-44-26-32-2M100 66c10-26 44-26 32-2" {A}/>',
    "card": f'<rect x="28" y="52" width="144" height="96" rx="14" {W}/><path d="M28 82h144" {W}/><path d="M50 120h44" {A}/>',
    "barcode": f'<path d="M30 52V36h20M150 36h20v16M170 148v16h-20M50 164H30v-16" {A}/>'
               + "".join(f'<path d="M{x} 62v76" stroke="#fff" stroke-width="{w}"/>' for x, w in ((52, 8), (68, 14), (86, 6), (100, 12), (118, 6), (132, 14), (150, 8))),
    "barrier": f'<path d="M44 172V70M28 172h32" {W}/><rect x="44" y="66" width="132" height="26" rx="8" {W}/>'
               f'<path d="M78 66l-14 26M112 66l-14 26M146 66l-14 26" {A}/><circle cx="44" cy="79" r="10" fill="{ACCENT}"/>',
    "bolt": f'<path d="M114 22 52 112h44l-12 66 66-94h-46z" fill="{ACCENT}" stroke="#fff" stroke-width="9" stroke-linejoin="round"/>',
    "check": f'<circle cx="100" cy="100" r="68" {W}/><path d="M68 102l22 22 44-44" {A} stroke-width="14"/>',
    "search": f'<circle cx="88" cy="88" r="46" {W}/><path d="M122 122l42 42" {A} stroke-width="16"/>',
    "container": f'<path d="M100 26v26M84 52h32" {W}/><rect x="24" y="66" width="152" height="86" rx="6" {W}/>'
                 f'<path d="M54 80v58M82 80v58M110 80v58M138 80v58" {A}/>',
    "pickup": f'<path d="M64 70l46-22 46 22v62l-46 22-46-22zM64 70l46 22 46-22M110 92v62" {W}/><path d="M50 116H18m12-12-12 12 12 12" {A}/>',
    "flag": f'<path d="M52 176V28" {W}/><path d="M52 36h104l-20 32 20 32H52" fill="{ACCENT}" {F}/>',
    "passed": f'<path d="M44 172V70M28 172h32" {W}/><path d="M44 80l104-60" {W} stroke-width="22"/><path d="M44 80l104-60" stroke="{BLUE}" stroke-width="6" stroke-dasharray="14 14"/>'
              f'<circle cx="140" cy="142" r="30" fill="{ACCENT}"/><path d="M126 142l10 10 20-20" {W} stroke-width="8"/>',
    "wrench": f'<path d="M132 34a36 36 0 0 0-44 46l-56 56a14 14 0 0 0 20 20l56-56a36 36 0 0 0 46-44l-22 22-20-20z" {W}/><circle cx="148" cy="148" r="22" fill="{ACCENT}"/>'
              '<path d="M148 136v14M148 158v2" stroke="#fff" stroke-width="7" stroke-linecap="round"/>',
    "invoice": f'<path d="M48 26h76l30 30v118H48zM124 26v30h30" {W}/><path d="M68 92h64M68 116h64M68 140h36" {A}/>',
    "docs": f'<path d="M66 50h80v124H66z" {W}/><path d="M46 30h80M46 30v124" {W}/><path d="M86 88h40M86 112h40M86 136h26" {A}/>',
    "coins": f'<ellipse cx="100" cy="58" rx="56" ry="20" {W}/><path d="M44 58v32c0 11 25 20 56 20s56-9 56-20V58M44 90v32c0 11 25 20 56 20s56-9 56-20V90" {W}/>'
             f'<path d="M44 122v32c0 11 25 20 56 20s56-9 56-20v-32" {A}/>',
    "envelope": f'<rect x="26" y="54" width="148" height="100" rx="12" {W}/><path d="M28 62l72 52 72-52" {A}/>',
    "phone": f'<path d="M58 30h30l14 38-20 14c10 22 26 38 48 48l14-20 38 14v30c0 10-8 16-18 16C96 170 30 104 30 48c0-10 8-18 18-18z" {W}/><path d="M118 40a44 44 0 0 1 42 42M118 66a18 18 0 0 1 16 16" {A}/>',
    "thumb": f'<path d="M30 92h30v80H30zM60 166h78c10 0 18-6 20-16l14-50c2-10-6-18-16-18h-40l8-36c2-12-6-20-16-20l-48 60" {W}/><circle cx="45" cy="156" r="6" fill="{ACCENT}"/>',
    "speed": f'<path d="M84 52l48 48-48 48M120 52l48 48-48 48" {W}/><path d="M24 76h40M14 100h50M24 124h40" {A}/>',
    "star": f'<path d="M100 22l23 48 52 6-38 36 10 52-47-26-47 26 10-52-38-36 52-6z" fill="{ACCENT}" {F}/>',
    "gear": f'<circle cx="100" cy="100" r="26" fill="{ACCENT}"/><path d="M88 26h24l4 22 18 8 18-12 18 18-12 18 8 18 22 4v24l-22 4-8 18 12 18-18 18-18-12-18 8-4 22H88l-4-22-18-8-18 12-18-18 12-18-8-18-22-4V88l22-4 8-18-12-18 18-18 18 12 18-8z" {W}/>',
    "tree": f'<path d="M100 22l44 54h-22l38 46h-24l32 40H32l32-40H40l38-46H56z" {W}/><path d="M100 162v18" {W}/>'
            f'<circle cx="86" cy="92" r="7" fill="{ACCENT}"/><circle cx="118" cy="128" r="7" fill="{ACCENT}"/><circle cx="80" cy="146" r="7" fill="{ACCENT}"/>',
    "cake": f'<path d="M40 104h120v66H40zM40 134c20 12 40-12 60 0s40 12 60 0" {W}/><path d="M72 104V80M100 104V80M128 104V80" {W}/>'
            f'<path d="M72 54c6 8 6 14 0 18-6-4-6-10 0-18zM100 54c6 8 6 14 0 18-6-4-6-10 0-18zM128 54c6 8 6 14 0 18-6-4-6-10 0-18z" fill="{ACCENT}"/>',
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
    ("21_paid", "card", "Оплата получена", "💳"),
    ("22_track", "barcode", "Жду трек-номер", "🔢"),
    ("23_border", "barrier", "Груз на границе", "🛃"),
    ("24_urgent", "bolt", "Срочно!", "⚡"),
    ("25_deal", "check", "Договорились!", "🤝"),
    ("26_check", "search", "Уточню и вернусь", "🔍"),
    ("27_loading", "container", "Грузим контейнер", "🏗️"),
    ("28_goodday", "sunrise", "Хорошего дня!", "☀️"),
    ("20_holiday", "gift", "С праздником!", "🎉"),
    ("29_truckload", "loading", "Грузим фуру", "🚛"),
    ("30_uzbekistan", "pin", "Груз в Узбекистане", "📍"),
    ("31_clearing", "rubber", "Растамаживаем груз", "🧾"),
    ("32_pickup", "pickup", "Забрали у поставщика", "📤"),
    ("33_china_wh", "warehouse", "На складе в Китае", "🏬"),
    ("34_passed", "passed", "Груз прошёл границу", "🚧"),
    ("35_arrived", "flag", "Груз прибыл", "🏁"),
    ("36_delay", "wrench", "Задержка, разбираемся", "🛠️"),
    ("37_invoice", "invoice", "Пришлите инвойс", "📄"),
    ("38_docs", "docs", "Нужны документы", "📑"),
    ("39_await_pay", "coins", "Ждём оплату", "💰"),
    ("40_bill_sent", "envelope", "Счёт отправлен", "📨"),
    ("41_callback", "phone", "Перезвоню", "📞"),
    ("42_accepted", "thumb", "Принято!", "👍"),
    ("43_soon", "speed", "Скоро будет", "🔜"),
    ("44_good_choice", "star", "Отличный выбор", "🌟"),
    ("45_working", "gear", "Работаем!", "💪"),
    ("46_new_year", "tree", "С Новым годом!", "🎄"),
    ("47_birthday", "cake", "С днём рождения!", "🎂"),
]

# Karakalpak captions (Cyrillic, w as ў), checked with the qaraqalpaq-tili dictionary.
KAA = {
    "01_hello": "Сәлем!",
    "02_truck": "Жүк жолда",
    "03_ship": "Жүк кемеде",
    "04_plane": "Авиа – тез",
    "05_train": "Темир жол менен",
    "06_delivered": "Жеткерилди!",
    "07_calc": "Есаплап беремиз",
    "08_customs": "Бажыдан өтти",
    "09_wait": "Бир минут…",
    "10_thanks": "Рахмет!",
    "11_write": "Бизге жазың",
    "12_warehouse": "Складта",
    "13_juma": "Жума мубарак",
    "20_holiday": "Байрамыңыз менен!",
    "21_paid": "Төлем алынды",
    "22_track": "Трек-номерди күтемен",
    "23_border": "Жүк шегарада",
    "24_urgent": "Шуғыл!",
    "25_deal": "Келистик!",
    "26_check": "Анықлап айтаман",
    "27_loading": "Контейнерге жүклеймиз",
    "28_goodday": "Күниңиз жақсы өтсин!",
    "29_truckload": "Фураға жүклеймиз",
    "30_uzbekistan": "Жүк Өзбекстанда",
    "31_clearing": "Бажыдан өткерип атырмыз",
    "32_pickup": "Сатыўшыдан алдық",
    "33_china_wh": "Қытайдағы складта",
    "34_passed": "Жүк шегарадан өтти",
    "35_arrived": "Жүк келди",
    "36_delay": "Иркилиў бар, шешемиз",
    "37_invoice": "Инвойс жибериң",
    "38_docs": "Хүжжетлер керек",
    "39_await_pay": "Төлемди күтемиз",
    "40_bill_sent": "Есап жиберилди",
    "41_callback": "Қайта қоңыраў етемен",
    "42_accepted": "Қабыл етилди!",
    "43_soon": "Тез арада болады",
    "44_good_choice": "Әжайып таңлаў",
    "45_working": "Ислеп атырмыз!",
    "46_new_year": "Жаңа жылыңыз менен!",
    "47_birthday": "Туўылған күниңиз менен!",
}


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
  font: {44 if len(caption) <= 13 else 38 if len(caption) <= 16 else 34 if len(caption) <= 18 else 30}px/1 S, sans-serif; white-space: nowrap; transform: rotate(2deg); }}
</style></head><body><div class="wrap">
<div class="badge"><svg viewBox="0 0 200 200">{ICONS[icon]}</svg></div><div class="cap">{caption}</div>
</div></body></html>"""


def _captions(lang: str) -> list[tuple[str, str, str, str]]:
    if lang != "kaa":
        return STICKERS
    missing = [name for name, *_ in STICKERS if name not in KAA]
    assert not missing, f"no Karakalpak caption for {missing}"
    return [(name, icon, KAA[name], emoji) for name, icon, _, emoji in STICKERS]


# Shrinks a caption that would overflow the 512 px canvas, once the embedded font has loaded.
FIT = """async () => { await document.fonts.ready; const c = document.querySelector('.cap');
  let s = parseFloat(getComputedStyle(c).fontSize); while (c.offsetWidth > 480 && s > 20) { s -= 1; c.style.fontSize = s + 'px'; } }"""


def render(lang: str = "ru") -> list[Path]:
    out = OUT / lang if lang != "ru" else OUT
    out.mkdir(parents=True, exist_ok=True)
    font = base64.b64encode((ROOT / "assets/fonts/DejaVuSans-Bold.ttf").read_bytes()).decode()
    files = []
    with sync_playwright() as p:
        browser = _launch(p)
        page = browser.new_page(viewport={"width": 512, "height": 512})
        for name, icon, caption, _ in _captions(lang):
            page.set_content(_html(icon, caption, font))
            page.evaluate(FIT)
            target = out / f"{name}.png"
            page.screenshot(path=str(target), omit_background=True)
            files.append(target)
        browser.close()
    return files


def _api(token: str, method: str, data: dict, files: dict | None = None) -> dict:
    try:
        res = requests.post(f"https://api.telegram.org/bot{token}/{method}", data=data, files=files, timeout=60).json()
    except requests.RequestException as e:  # the URL carries the token, so never let it reach the traceback
        raise RuntimeError(f"{method}: network error {type(e).__name__}, run again to resume") from None
    if not res.get("ok"):
        raise RuntimeError(f"{method}: {res.get('description')}")
    return res["result"]


def upload(lang: str = "ru") -> str:
    token, owner = os.environ["TG_BOT_TOKEN"], os.environ["TG_ADMIN_ID"]
    bot = _api(token, "getMe", {})["username"]
    name = f"{SET_SUFFIX}{'_' + lang if lang != 'ru' else ''}_by_{bot}"
    title = TITLE + (" — қарақалпақша" if lang == "kaa" else "")
    paths = render(lang)
    try:
        existing = {s["emoji"] for s in _api(token, "getStickerSet", {"name": name})["stickers"]}
    except RuntimeError:
        existing = None
    for i, (path, (_, _, _, emoji)) in enumerate(zip(paths, STICKERS)):
        sticker = {"sticker": f"attach://f{i}", "format": "static", "emoji_list": [emoji]}
        files = {f"f{i}": path.open("rb")}
        if existing is None:
            _api(token, "createNewStickerSet",
                 {"user_id": owner, "name": name, "title": title, "stickers": json.dumps([sticker])}, files)
            existing = {emoji}
        elif emoji not in existing:
            _api(token, "addStickerToSet", {"user_id": owner, "name": name, "sticker": json.dumps(sticker)}, files)
    return f"https://t.me/addstickers/{name}"


if __name__ == "__main__":
    command, lang = (sys.argv[1:] + ["render"])[0], (sys.argv[2:] + ["ru"])[0]
    print(upload(lang) if command == "upload" else "\n".join(map(str, render(lang))))
