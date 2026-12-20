"""Картинки расписания для Telegram: карточка дня (утренний закреп) и карточка недели (рассылка в группы).

Рисует Chrome без окна, кладёт PNG на Google Диск через бота (do=put&card=1). Бот берёт их оттуда сам.
Запуск: python tools/render_cards.py           - сегодня, завтра и неделя для всех групп
        python tools/render_cards.py --out DIR - только сохранить в папку (для проверки)
"""
from __future__ import annotations

import base64
import html
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
TZ = ZoneInfo("Asia/Bishkek")
COLORS = ["#5b8def", "#e8743b", "#2bb673", "#9b59b6", "#e0a800", "#e0525e", "#5a6675"]
DAY = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября", "ноября", "декабря"]
e = html.escape


def chrome() -> str:
    for c in (os.getenv("CHROME_BIN"), shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser"),
              r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
        if c and Path(c).exists():
            return c
    raise RuntimeError("Нет Chrome")


def plural(n: int) -> str:
    w = "пара" if n % 10 == 1 and n % 100 != 11 else "пары" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "пар"
    return f"{n} {w}"


def week_no(g: dict, d: date):
    if not g.get("semester_start"):
        return None
    s = date.fromisoformat(g["semester_start"])
    return ((d - timedelta(d.weekday())) - (s - timedelta(s.weekday()))).days // 7 + 1


HOLIDAYS: list[dict] = []


def holiday(d: date):
    return next((h for h in HOLIDAYS if h["from"] <= d.isoformat() <= h["to"]), None)


def lessons_on(g: dict, d: date) -> list[dict]:
    if holiday(d):
        return []
    if d.isoformat() in (g.get("overrides") or {}):
        return g["overrides"][d.isoformat()]
    n = week_no(g, d)

    def on(l):
        w = l.get("weeks")
        if not w or w == "all" or n is None:
            return True
        return n % 2 == 1 if w == "odd" else n % 2 == 0 if w == "even" else n in w
    return [l for l in g["days"].get(str(d.weekday()), []) if on(l)]


def room(l: dict) -> str:
    return str(l.get("room", "")).replace("/", "\\").replace(" ", "")


CSS = """
@import url('https://fonts.googleapis.com/css2?family=Manrope:wght@500;600;700;800&display=block');
*{box-sizing:border-box;margin:0} body{background:#f4f5f8;font-family:Manrope,'Segoe UI',Arial,sans-serif;color:#1d2330}
.pill{background:#1d2330;color:#fff;font-weight:800;border-radius:40px;letter-spacing:1px;white-space:nowrap}
.r{background:#eef0ff;color:#5a4fd6;font-weight:800;border-radius:12px;white-space:nowrap}
.foot{display:flex;justify-content:space-between;color:#8a92a3} .foot b{color:#1d2330}
"""


def lesson_rows(ls: list[dict], big: bool) -> str:
    out = []
    for i, l in enumerate(ls):
        if big and i:
            a, b = ls[i - 1]["e"], l["s"]
            gap = int(b[:2]) * 60 + int(b[3:]) - int(a[:2]) * 60 - int(a[3:])
            if gap >= 30:
                h, m = divmod(gap, 60)
                out.append(f"<div class=gap>☕ окно {' '.join(x for x in (f'{h} ч' if h else '', f'{m} мин' if m else '') if x)}</div>")
        out.append(f"<div class=l><div class=t>{l['s']}<small>{l['e']}</small></div><div class=s><b>{e(l['subj'])}</b>"
                   f"<span>{e(l.get('teacher', ''))}</span></div>{f'<div class=r>{e(room(l))}</div>' if room(l) else ''}</div>")
    return "".join(out)


def week_html(g: dict, mon: date, term: str) -> str:
    cols = []
    for i in range(6):
        ls = lessons_on(g, mon + timedelta(i))
        cols.append(f"<div class=d><div class=h style='background:{COLORS[i]}'>{DAY[i]}<span>{plural(len(ls)) if ls else ''}</span></div>"
                    f"{lesson_rows(ls, False) or ('<div class=no>🎄 Каникулы</div>' if holiday(mon + timedelta(i)) else '<div class=no>Нет пар</div>')}</div>")
    return f"""<!doctype html><meta charset=utf-8><style>{CSS}
body{{width:1600px;padding:44px 48px}}
.top{{display:flex;align-items:center;justify-content:space-between;margin-bottom:28px}}
.top h1{{font-size:46px;font-weight:800}} .top .sub{{color:#6b7385;font-size:22px;margin-top:4px}}
.pill{{font-size:34px;padding:12px 30px}}
.grid{{display:grid;grid-template-columns:repeat(3,1fr);gap:22px}}
.d{{background:#fff;border-radius:22px;overflow:hidden;box-shadow:0 2px 10px rgba(0,0,0,.06)}}
.h{{color:#fff;font-size:26px;font-weight:800;padding:14px 22px;display:flex;justify-content:space-between;align-items:center}} .h span{{font-size:20px;opacity:.9}}
.l{{display:flex;gap:16px;align-items:center;padding:14px 22px;border-top:1px solid #eef0f4}}
.t{{width:78px;font-size:22px;font-weight:800}} .t small{{display:block;font-size:16px;color:#8a92a3;font-weight:600}}
.s{{flex:1;min-width:0}} .s b{{display:block;font-size:21px;line-height:1.2}} .s span{{font-size:16px;color:#8a92a3}}
.r{{font-size:19px;padding:6px 12px}} .no{{padding:18px 22px;color:#8a92a3;font-size:20px}}
.foot{{margin-top:24px;font-size:19px}}
</style><div class=top><div><h1>Расписание занятий</h1><div class=sub>Колледж КРСУ · {e(term)}</div></div><div class=pill>{e(g['name'])}</div></div>
<div class=grid>{''.join(cols)}</div><div class=foot><span>Каждый день в закрепе чата группы</span><span><b>haru.edu</b> · @krsu_schedule_bot</span></div>"""


def day_html(g: dict, d: date) -> str:
    ls, i = lessons_on(g, d), d.weekday()
    n = week_no(g, d)
    info = (f"{plural(len(ls))} · с {ls[0]['s']} до {ls[-1]['e']}" if ls else "Пар нет") + (f" · неделя {n}, {'нечётная' if n % 2 else 'чётная'}" if n else "")
    return f"""<!doctype html><meta charset=utf-8><style>{CSS}
body{{width:1080px;padding:40px}}
.card{{background:#fff;border-radius:30px;overflow:hidden;box-shadow:0 2px 12px rgba(0,0,0,.07)}}
.h{{background:{COLORS[i]};color:#fff;padding:30px 36px;display:flex;justify-content:space-between;align-items:center;gap:20px}}
.h h1{{font-size:50px;font-weight:800;line-height:1.05}} .h .sub{{font-size:25px;font-weight:600;opacity:.92;margin-top:8px}}
.pill{{font-size:32px;padding:12px 28px;background:rgba(0,0,0,.28)}}
.l{{display:flex;gap:24px;align-items:center;padding:24px 36px;border-top:1px solid #eef0f4}} .l:first-child{{border-top:0}}
.t{{width:110px;font-size:34px;font-weight:800}} .t small{{display:block;font-size:22px;color:#8a92a3;font-weight:600}}
.s{{flex:1;min-width:0}} .s b{{display:block;font-size:32px;line-height:1.15}} .s span{{font-size:23px;color:#8a92a3}}
.r{{font-size:28px;padding:10px 18px;border-radius:16px}}
.gap{{padding:12px 36px;background:#fafbfc;color:#8a92a3;font-size:22px;font-weight:600;border-top:1px solid #eef0f4}}
.no{{padding:50px 36px;font-size:34px;font-weight:700;text-align:center}}
.foot{{margin-top:22px;padding:0 6px;font-size:22px}}
</style><div class=card><div class=h><div><h1>{DAY[i]}, {d.day} {MONTHS[d.month - 1]}</h1><div class=sub>{e(info)}</div></div><div class=pill>{e(g['name'])}</div></div>
<div>{lesson_rows(ls, True) or '<div class=no>Пар нет 🎉</div>'}</div></div>
<div class=foot><span>Напомню за 5 минут до каждой пары</span><span><b>haru.edu</b> · @krsu_schedule_bot</span></div>"""


def shoot(htm: str, width: int) -> bytes:
    from PIL import Image
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        src, dst = Path(tmp) / "c.html", Path(tmp) / "c.png"
        src.write_text(htm, encoding="utf-8")
        subprocess.run([chrome(), "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars", "--no-first-run",
                        f"--user-data-dir={Path(tmp) / 'p'}", f"--window-size={width},2600", "--force-device-scale-factor=1",
                        "--virtual-time-budget=6000", f"--screenshot={dst}", src.as_uri()], capture_output=True, timeout=120)
        im = Image.open(dst).convert("RGB")
    px, bg = im.load(), im.getpixel((2, im.height - 2))
    y = im.height - 1
    while y > 0 and all(px[x, y] == bg for x in range(0, im.width, 7)):
        y -= 1
    buf = __import__("io").BytesIO()
    im.crop((0, 0, im.width, min(im.height, y + 40))).save(buf, "PNG", optimize=True)
    return buf.getvalue()


def term_now(d: date) -> str:
    y = d.year if d.month >= 8 else d.year - 1
    return f"{1 if d.month >= 8 or d.month == 1 else 2} семестр {y}-{y + 1} учебный год"


def jobs(data: dict, today: date) -> list[tuple[str, str, int]]:
    """(имя файла, html, ширина): сегодня, завтра и неделя (в воскресенье уже следующая)."""
    mon = today - timedelta(today.weekday()) + (timedelta(7) if today.weekday() == 6 else timedelta(0))
    out = []
    for g in data["groups"]:
        for d in (today, today + timedelta(1)):
            if d.weekday() < 6 or lessons_on(g, d):
                out.append((f"g{g['id']}_{d.isoformat()}.png", day_html(g, d), 1080))
        out.append((f"g{g['id']}_week.png", week_html(g, mon, term_now(today)), 1600))
    return out


def upload(name: str, png: bytes):
    url, key = os.environ["HARU_URL"], os.environ["HARU_KEY"]
    q = urllib.parse.urlencode({"key": key, "do": "put", "card": "1", "n": urllib.parse.quote(name)})
    req = urllib.request.Request(f"{url}?{q}", data=base64.b64encode(png), headers={"Content-Type": "text/plain"}, method="POST")

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    try:
        urllib.request.build_opener(NoRedirect).open(req, timeout=120).read()
    except urllib.error.HTTPError as err:
        if err.code not in (301, 302, 303):
            raise


def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else None
    data = json.loads((ROOT / "data.json").read_text("utf-8"))
    HOLIDAYS[:] = data.get("holidays", [])
    today = datetime.now(TZ).date()
    todo = jobs(data, today)
    with ThreadPoolExecutor(4) as ex:
        pngs = list(ex.map(lambda j: (j[0], shoot(j[1], j[2])), todo))
    for name, png in pngs:
        if out:
            Path(out, name).write_bytes(png)
        else:
            upload(name, png)
    print(f"Картинок: {len(pngs)}" + ("" if out else ", на Диске"))


if __name__ == "__main__":
    main()
