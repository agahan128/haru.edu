"""Импорт расписания из PDF колледжа (формат «Расписание занятий / Группа X / день / время предмет / преподаватель / каб. / аудитория»)
в YAML, который понимает бот."""
from __future__ import annotations

import io
import re

import yaml
from pypdf import PdfReader

from schedule import DAY_ALIASES, ScheduleError

_DAYS = {"понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"}
_DAY_KEY = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_TIME_RE = re.compile(r"^(\d{1,2}[:.]\d{2})\s*[-\u2010\u2011\u2012\u2013\u2014]\s*(\d{1,2}[:.]\d{2})\s*(.*)$")
_GROUP_RE = re.compile(r"^Группа\s+(.+)$")
_TEACHER_RE = re.compile(r"[А-ЯЁA-Z][а-яёa-z\-]+\s+[А-ЯЁA-Z]\.\s?([А-ЯЁA-Z]\.?)?$")
_SKIP_RE = re.compile(r"^(\d+\s+пар[аы]?|занятий нет|В этот день занятий нет|Сформировано.*|"
                      r"Расписание занятий|Колледж.*)$", re.IGNORECASE)

# Звонки колледжа: номер пары по времени начала (будни и суббота отдельно)
BELLS_WEEKDAY = ["08:20", "10:00", "11:40", "13:30", "15:10", "16:50", "18:30"]
BELLS_SATURDAY = ["08:00", "09:40", "11:20", "13:00", "14:40", "16:20"]


def _norm_time(t: str) -> str:
    h, m = re.split(r"[:.]", t)
    return f"{int(h):02d}:{m}"


def pdf_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def text_to_dict(text: str) -> dict:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    group = None
    days: dict[str, list[dict]] = {}
    day = None
    cur: dict | None = None
    pre_room: list[str] = []
    expect_room = False

    def flush():
        nonlocal cur, pre_room, expect_room
        if cur is not None:
            extra = list(pre_room)
            # Предмет стоит в строке со временем, значит следующая строка - преподаватель
            # (даже без инициалов, например «Хабиева»). Если предмета в строке нет, ищем по инициалам.
            if extra and (cur["subject"] or len(extra) > 1 or _TEACHER_RE.search(extra[-1])):
                cur["teacher"] = extra.pop()
            if extra:
                cur["subject"] = " ".join([cur["subject"], *extra]).strip()
            days[day].append({k: v for k, v in cur.items() if v not in ("", None)})
        cur, pre_room, expect_room = None, [], False

    for line in lines:
        if group is None and (m := _GROUP_RE.match(line)):
            group = m.group(1).strip()
            continue
        first = line.split()[0].lower()
        if first in _DAYS:  # "Понедельник" или "Понедельник 2 пары" / "Четверг занятий нет"
            flush()
            day = _DAY_KEY[DAY_ALIASES[first]]
            days.setdefault(day, [])
            continue
        if _SKIP_RE.match(line):
            continue
        if day is None:
            continue
        if m := _TIME_RE.match(line):
            flush()
            start, end = _norm_time(m.group(1)), _norm_time(m.group(2))
            bells = BELLS_SATURDAY if day == "saturday" else BELLS_WEEKDAY
            cur = {"pair": bells.index(start) + 1 if start in bells else None,
                   "time": f"{start}-{end}", "subject": m.group(3).strip()}
            continue
        if cur is None:
            continue
        if line.lower().rstrip(".") == "каб":
            expect_room = True
            continue
        if expect_room:
            cur["room"] = "" if line in ("-", "\u2014", "\u2013") else line
            expect_room = False
            continue
        if "room" not in cur:
            pre_room.append(line)
    flush()

    if not group:
        raise ScheduleError("В PDF не нашёл строку «Группа ...»")
    days = {d: ls for d, ls in days.items() if ls}
    if not days:
        raise ScheduleError("В PDF не нашёл ни одной пары")
    for ls in days.values():
        for l in ls:
            if not l.get("subject"):
                raise ScheduleError(f"Пара {l.get('time')} без названия предмета")
    return {"group": group, "days": days}


def pdf_to_yaml(data: bytes) -> str:
    d = text_to_dict(pdf_text(data))
    header = (f"# Расписание группы {d['group']}, импортировано из PDF.\n"
              "# Можно править вручную и загрузить снова через /upload.\n")
    return header + yaml.safe_dump(d, allow_unicode=True, sort_keys=False, width=200)
