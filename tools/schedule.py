"""Разбор файла расписания (YAML/JSON) и его отображение в сообщения Telegram."""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

import yaml

DAY_NAMES = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"]
DAY_SHORT = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"]
MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
              "августа", "сентября", "октября", "ноября", "декабря"]

_DAY_KEYS = {
    0: ["monday", "mon", "пн", "понедельник"],
    1: ["tuesday", "tue", "вт", "вторник"],
    2: ["wednesday", "wed", "ср", "среда"],
    3: ["thursday", "thu", "чт", "четверг"],
    4: ["friday", "fri", "пт", "пятница"],
    5: ["saturday", "sat", "сб", "суббота"],
    6: ["sunday", "sun", "вс", "воскресенье"],
}
DAY_ALIASES = {alias: i for i, names in _DAY_KEYS.items() for alias in names}

ODD = {"odd", "нечет", "нечёт", "нечетная", "нечётная", "числитель"}
EVEN = {"even", "чет", "чёт", "четная", "чётная", "знаменатель"}

# Разделитель во времени "08:30-10:00": дефис, а также en/em dash из копипасты.
_RANGE_RE = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*[-\u2010\u2011\u2012\u2013\u2014]\s*(\d{1,2})[:.](\d{2})\s*$")
_HM_RE = re.compile(r"^\s*(\d{1,2})[:.](\d{2})\s*$")


class ScheduleError(ValueError):
    pass


@dataclass
class Lesson:
    start: time
    end: time
    subject: str
    num: int | None = None
    kind: str = ""
    room: str = ""
    teacher: str = ""
    note: str = ""
    weeks: object = "all"  # "all" | "odd" | "even" | set[int]

    def on_week(self, n: int | None) -> bool:
        if self.weeks == "all" or n is None:
            return True
        if self.weeks == "odd":
            return n % 2 == 1
        if self.weeks == "even":
            return n % 2 == 0
        return n in self.weeks


@dataclass
class Schedule:
    group: str
    semester_start: date | None
    days: dict[int, list[Lesson]]
    overrides: dict[date, list[Lesson]]

    def week_number(self, d: date) -> int | None:
        if not self.semester_start:
            return None
        start_monday = self.semester_start - timedelta(days=self.semester_start.weekday())
        return (d - start_monday).days // 7 + 1

    def lessons_on(self, d: date) -> list[Lesson]:
        if d in self.overrides:
            return self.overrides[d]
        n = self.week_number(d)
        return [l for l in self.days.get(d.weekday(), []) if l.on_week(n)]

    def lessons_per_week(self) -> int:
        return sum(len(v) for v in self.days.values())


# ---------------------------------------------------------------- parsing

def parse_hm(s: str) -> time:
    m = _HM_RE.match(str(s))
    if not m:
        raise ScheduleError(f"Не понял время '{s}', нужно ЧЧ:ММ")
    h, mi = int(m.group(1)), int(m.group(2))
    if h > 23 or mi > 59:
        raise ScheduleError(f"Неверное время '{s}'")
    return time(h, mi)


def _parse_range(s: str, where: str) -> tuple[time, time]:
    m = _RANGE_RE.match(str(s))
    if not m:
        raise ScheduleError(f"{where}: не понял время '{s}', нужно вида 08:30-10:00")
    h1, m1, h2, m2 = map(int, m.groups())
    if h1 > 23 or h2 > 23 or m1 > 59 or m2 > 59:
        raise ScheduleError(f"{where}: неверное время '{s}'")
    start, end = time(h1, m1), time(h2, m2)
    if end <= start:
        raise ScheduleError(f"{where}: конец пары раньше начала ('{s}')")
    return start, end


def _parse_weeks(raw, where: str):
    if raw is None or str(raw).strip().lower() in ("", "all", "все", "всегда"):
        return "all"
    if isinstance(raw, list):
        try:
            return {int(x) for x in raw}
        except (TypeError, ValueError):
            raise ScheduleError(f"{where}: weeks должен быть списком номеров недель")
    v = str(raw).strip().lower()
    if v in ODD:
        return "odd"
    if v in EVEN:
        return "even"
    raise ScheduleError(f"{where}: weeks может быть odd, even, all или список номеров, а не '{raw}'")


def _parse_date(raw, where: str) -> date:
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    try:
        return date.fromisoformat(str(raw).strip())
    except ValueError:
        raise ScheduleError(f"{where}: дата '{raw}' должна быть в формате ГГГГ-ММ-ДД")


def _parse_lesson(raw, bells: dict[int, tuple[time, time]], where: str) -> Lesson:
    if not isinstance(raw, dict):
        raise ScheduleError(f"{where}: пара должна быть словарём с полями subject, pair/time и т.д.")
    subject = raw.get("subject")
    if not subject:
        raise ScheduleError(f"{where}: не указан subject (название предмета)")
    num = raw.get("pair")
    if num is not None:
        try:
            num = int(num)
        except (TypeError, ValueError):
            raise ScheduleError(f"{where}: pair должен быть числом")
    if raw.get("time"):
        start, end = _parse_range(raw["time"], where)
    elif num is not None:
        if num not in bells:
            raise ScheduleError(f"{where}: пара {num} не описана в bells, укажи time")
        start, end = bells[num]
    else:
        raise ScheduleError(f"{where}: укажи pair (номер пары) или time")
    weeks = _parse_weeks(raw.get("weeks"), where)

    def s(key):
        v = raw.get(key)
        return "" if v is None else str(v).strip()

    return Lesson(start=start, end=end, subject=str(subject).strip(), num=num,
                  kind=s("type"), room=s("room"), teacher=s("teacher"), note=s("note"),
                  weeks=weeks)


def _parse_lesson_list(raw, bells, where) -> list[Lesson]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ScheduleError(f"{where}: ожидается список пар")
    lessons = [_parse_lesson(x, bells, f"{where}, пара #{i + 1}") for i, x in enumerate(raw)]
    lessons.sort(key=lambda l: (l.start, l.num or 0))
    return lessons


def parse_schedule(text: str) -> Schedule:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ScheduleError(f"Файл не читается как YAML/JSON: {e}")
    if not isinstance(data, dict):
        raise ScheduleError("Ожидается YAML/JSON с полями group, bells, days")

    group = str(data.get("group") or "").strip()
    if not group:
        raise ScheduleError("Не указано поле group (название группы)")

    semester_start = None
    if data.get("semester_start"):
        semester_start = _parse_date(data["semester_start"], "semester_start")

    bells: dict[int, tuple[time, time]] = {}
    for k, v in (data.get("bells") or {}).items():
        try:
            n = int(k)
        except (TypeError, ValueError):
            raise ScheduleError(f"bells: ключ '{k}' должен быть номером пары")
        bells[n] = _parse_range(v, f"bells, пара {n}")

    days: dict[int, list[Lesson]] = {}
    for k, v in (data.get("days") or {}).items():
        idx = DAY_ALIASES.get(str(k).strip().lower())
        if idx is None:
            raise ScheduleError(f"days: не понял день недели '{k}'")
        days[idx] = _parse_lesson_list(v, bells, DAY_NAMES[idx])

    overrides: dict[date, list[Lesson]] = {}
    for k, v in (data.get("overrides") or {}).items():
        d = _parse_date(k, "overrides")
        overrides[d] = _parse_lesson_list(v, bells, f"overrides {d.isoformat()}")

    sched = Schedule(group=group, semester_start=semester_start, days=days, overrides=overrides)
    uses_parity = any(l.weeks != "all" for ls in days.values() for l in ls)
    if uses_parity and not semester_start:
        raise ScheduleError("Есть пары по чётным/нечётным неделям, но не указан semester_start "
                            "(дата начала семестра, от неё считаются недели)")
    if not days and not overrides:
        raise ScheduleError("В расписании нет ни одной пары (раздел days пуст)")
    return sched


# ---------------------------------------------------------------- rendering

def esc(s) -> str:
    return html.escape(str(s), quote=False)


def hm(t: time) -> str:
    return t.strftime("%H:%M")


def week_label(s: Schedule, d: date) -> str:
    n = s.week_number(d)
    if n is None:
        return ""
    return f"неделя {n}, {'нечётная' if n % 2 else 'чётная'}"


_NUM_EMOJI = ["0️⃣", "1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣"]


def plural_pairs(n: int) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} пара"
    if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        return f"{n} пары"
    return f"{n} пар"


def _num(l: Lesson) -> str:
    return _NUM_EMOJI[l.num] if l.num is not None and 0 <= l.num < 10 else "▫️"


def _room(l: Lesson) -> str:
    return f"каб. <b>{esc(l.room)}</b>" if l.room else ""


def _lesson_block(l: Lesson) -> str:
    """1️⃣ Биология (лекция)
       08:20-09:50 · каб. 108
       Осмонова М.А."""
    title = f"{_num(l)} <b>{esc(l.subject)}</b>" + (f" <i>({esc(l.kind)})</i>" if l.kind else "")
    where = " · ".join(x for x in (f"🕗 {hm(l.start)}-{hm(l.end)}", _room(l)) if x)
    lines = [title, f"      {where}"]
    if l.teacher:
        lines.append(f"      👤 {esc(l.teacher)}")
    if l.note:
        lines.append(f"      📝 {esc(l.note)}")
    return "\n".join(lines)


def _minutes(a: time, b: time) -> int:
    return (b.hour * 60 + b.minute) - (a.hour * 60 + a.minute)


def render_day(s: Schedule, d: date, title: str | None = None) -> str:
    title = title or f"{DAY_NAMES[d.weekday()]}, {d.day} {MONTHS_GEN[d.month - 1]}"
    lessons = s.lessons_on(d)
    head = f"📅 <b>{title}</b>\n👥 {esc(s.group)}"
    wl = week_label(s, d)
    if wl:
        head += f" · {wl}"
    if not lessons:
        return f"{head}\n\nПар нет 🎉"
    head += f"\n<b>{plural_pairs(len(lessons))}</b>, с {hm(lessons[0].start)} до {hm(lessons[-1].end)}"
    blocks = []
    for i, l in enumerate(lessons):
        if i:
            gap = _minutes(lessons[i - 1].end, l.start)
            if gap >= 30:  # окно между парами (больше обычной перемены)
                h, m = divmod(gap, 60)
                blocks.append(f"☕ <i>окно {f'{h} ч ' if h else ''}{f'{m} мин' if m else ''}</i>".replace(" </i>", "</i>"))
        blocks.append(_lesson_block(l))
    return head + "\n\n" + "\n\n".join(blocks)


def render_week(s: Schedule, monday: date, today: date | None = None) -> str:
    sunday = monday + timedelta(days=6)
    head = f"🗓 <b>{esc(s.group)}</b> · {monday:%d.%m}-{sunday:%d.%m}"
    wl = week_label(s, monday)
    if wl:
        head += f"\n{wl}"
    parts = [head]
    for i in range(7):
        d = monday + timedelta(days=i)
        lessons = s.lessons_on(d)
        if not lessons and i >= 5:
            continue
        mark = "  👈 сегодня" if d == today else ""
        lines = [f"<b>{DAY_SHORT[i]}, {d:%d.%m}</b>{mark}"]
        if not lessons:
            lines.append("   пар нет")
        for l in lessons:
            line = f"<code>{hm(l.start)}</code> {esc(l.subject)}"
            if l.kind:
                line += f" <i>({esc(l.kind)})</i>"
            if l.room:
                line += f" · {esc(l.room)}"
            lines.append(line)
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def render_reminder(lessons: list[Lesson], minutes: int) -> str:
    when = "Сейчас начнётся" if minutes <= 1 else f"Через {minutes} мин"
    blocks = []
    for l in lessons:
        lines = [f"🔔 <b>{when}: {esc(l.subject)}</b>" + (f" <i>({esc(l.kind)})</i>" if l.kind else "")]
        if l.room:
            lines.append(f"🚪 Кабинет <b>{esc(l.room)}</b>")
        lines.append(f"🕗 {hm(l.start)}-{hm(l.end)}" + (f" · {l.num} пара" if l.num else ""))
        if l.teacher:
            lines.append(f"👤 {esc(l.teacher)}")
        if l.note:
            lines.append(f"📝 {esc(l.note)}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def render_now(s: Schedule, now: datetime) -> str:
    d, t = now.date(), now.time()
    lessons = s.lessons_on(d)
    cur = [l for l in lessons if l.start <= t < l.end]
    nxt = [l for l in lessons if l.start > t]
    out = []
    if cur:
        l = cur[0]
        out.append(f"▶️ <b>Сейчас</b> (до {hm(l.end)}):\n{_lesson_block(l)}")
    if nxt:
        out.append(f"⏭ <b>Дальше</b>:\n{_lesson_block(nxt[0])}")
    if not out:
        out.append("На сегодня пар больше нет 🎉" if lessons else "Сегодня пар нет 🎉")
    return "\n\n".join(out)


def render_now_short(s: Schedule, now: datetime) -> str:
    """Короткий текст для всплывающего окна (Telegram ограничивает его 200 символами)."""
    d, t = now.date(), now.time()
    lessons = s.lessons_on(d)

    def one(l: Lesson) -> str:
        num = f"{l.num} пара " if l.num else ""
        room = f", каб. {l.room}" if l.room else ""
        return f"{num}{hm(l.start)}-{hm(l.end)}\n{l.subject}{room}"

    cur = [l for l in lessons if l.start <= t < l.end]
    nxt = [l for l in lessons if l.start > t]
    parts = []
    if cur:
        parts.append("Сейчас: " + one(cur[0]))
    if nxt:
        parts.append("Дальше: " + one(nxt[0]))
    if not parts:
        parts.append("На сегодня пар больше нет" if lessons else "Сегодня пар нет")
    text = "\n\n".join(parts)
    return text if len(text) <= 200 else text[:197] + "..."
