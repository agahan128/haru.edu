"""Облачный импорт расписаний: PDF из папки Google Диска -> sources/*.yaml, pdfs/, data.json.

Запускается GitHub Actions (.github/workflows/import.yml). PDF отдаёт скрипт бота на Google Apps Script
(HARU_URL, HARU_KEY в секретах репозитория). Разбор тот же, что был на компьютере (pdf_import.py).
"""
from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).parent))
from pdf_import import pdf_to_yaml  # noqa: E402
from schedule import ScheduleError, hm, parse_schedule  # noqa: E402

SRC = ROOT / "sources"
STATE = SRC / "state.json"
TZ = "Asia/Bishkek"
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]


def call(**params):
    q = urllib.parse.urlencode({"key": os.environ["HARU_KEY"], **params})
    with urllib.request.urlopen(os.environ["HARU_URL"] + "?" + q, timeout=180) as r:
        return json.loads(r.read().decode("utf-8"))


def groups_by_name() -> dict[str, int]:
    out = {}
    for p in SRC.glob("*.yaml"):
        try:
            out[parse_schedule(p.read_text("utf-8")).group] = int(p.stem)
        except ScheduleError:
            pass
    return out


def _lesson(l) -> dict:
    d = {"s": hm(l.start), "e": hm(l.end), "subj": l.subject}
    for key, val in (("n", l.num), ("kind", l.kind), ("room", l.room), ("teacher", l.teacher), ("note", l.note)):
        if val:
            d[key] = val
    if l.weeks != "all":
        d["weeks"] = sorted(l.weeks) if isinstance(l.weeks, set) else l.weeks
    return d


def build(state: dict):
    groups = []
    for p in sorted(SRC.glob("*.yaml"), key=lambda p: int(p.stem)):
        s = parse_schedule(p.read_text("utf-8"))
        gid = int(p.stem)
        item = {
            "id": gid, "name": s.group,
            "semester_start": s.semester_start.isoformat() if s.semester_start else None,
            "days": {str(k): [_lesson(l) for l in v] for k, v in s.days.items()},
            "overrides": {d.isoformat(): [_lesson(l) for l in v] for d, v in s.overrides.items()},
        }
        if (ROOT / "pdfs" / f"g{gid}.pdf").exists():
            item["pdf"] = f"pdfs/g{gid}.pdf?v={state['pdf_versions'].get(str(gid), 0)}"
        groups.append(item)
    groups.sort(key=lambda g: g["name"])
    now = datetime.now(ZoneInfo(TZ))
    data = {"tz": TZ, "updated": now.isoformat(timespec="minutes"),
            "updated_text": f"{now.day} {MONTHS[now.month - 1]} в {now:%H:%M}", "groups": groups}
    if (ROOT / "holidays.json").exists():  # каникулы: в эти дни пар нет и бот молчит
        data["holidays"] = json.loads((ROOT / "holidays.json").read_text("utf-8"))
    (ROOT / "data.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


def main():
    state = json.loads(STATE.read_text("utf-8"))
    files = call(do="files")["files"]
    names = groups_by_name()
    report, changed = [], False
    for f in files:
        if state["drive"].get(f["id"]) == f["modified"]:
            continue
        state["drive"][f["id"]] = f["modified"]
        changed = True  # даже ошибку запоминаем, чтобы не разбирать тот же файл каждый раз
        try:
            pdf = base64.b64decode(call(do="file", id=f["id"])["data"])
            text = pdf_to_yaml(pdf)
            s = parse_schedule(text)
        except Exception as e:  # noqa: BLE001
            report.append(f"❌ {f['name']}: {e}")
            continue
        gid = names.get(s.group) or max(list(names.values()) + [0]) + 1
        names[s.group] = gid
        old = SRC / f"{gid}.yaml"
        same = old.exists() and old.read_text("utf-8") == text
        old.write_text(text, encoding="utf-8")
        (ROOT / "pdfs").mkdir(exist_ok=True)
        (ROOT / "pdfs" / f"g{gid}.pdf").write_bytes(pdf)
        state["pdf_versions"][str(gid)] = f["modified"] // 1000
        report.append(f"{'➖' if same else '✅'} {s.group}: {s.lessons_per_week()} пар в неделю"
                      + (" (без изменений)" if same else ""))
    if not changed:
        print("Новых PDF нет")
        return
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    build(state)
    try:  # картинки для Telegram: до публикации, чтобы бот сразу взял новые
        import render_cards
        render_cards.main()
    except Exception as e:  # noqa: BLE001
        print("Картинки не получились:", type(e).__name__, e)
    git = lambda *a: subprocess.run(["git", "-C", str(ROOT), *a], check=True)  # noqa: E731
    git("add", "-A")
    git("commit", "-m", "Расписания с Google Диска: " + "; ".join(report)[:200])
    git("push")
    msg = "📥 <b>Расписания с Google Диска</b>\n" + "\n".join(report) + "\n\nБот подхватит изменения в течение 10 минут."
    if os.getenv("QUIET") != "1" or any(r.startswith("❌") for r in report):
        call(do="report", msg=msg[:1500])
    print(msg)


if __name__ == "__main__":
    main()
