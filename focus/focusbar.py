"""Sơ đồ tập trung sâu bằng icon (bản 2.16.0): tự gửi mỗi focus_bar_minutes phút, không chữ, không ảnh.

    ⏱ 14:47 · 🎯 2h 15m / 4h
    🟩🟩🟩🟩🟩🟩🟩🟩🟩🟨🟨⬜⬜⬜⬜⬜🏁      mỗi ô 15 phút, 🏁 = mục tiêu (4h, nghỉ nửa ngày 2h)
    0h      1h      2h      3h      4h
    🕗 🟩🟩🟨⬜🍜🟩🟨▫️▫️▫️               từng giờ làm (ngày làm việc)
    📋 ✅✅⬜⬜⬜                          việc: ✅ xong hôm nay, ⬜ còn tồn
    🔥 35m                                 khối tập trung đang chạy

🟩 tập trung sâu trong giờ làm · 🟪 tập trung sâu ngoài giờ (OT) · 🟨 thiếu so với nhịp cần lúc này · ⬜ còn thiếu
tới mục tiêu. Vượt mục tiêu thì phần dư xuống dòng sau cờ. Chỉ ĐỌC số liệu app đã tính (analysis.analyze).
"""
import datetime as dt
import html

from .analysis import analyze, fmt_dur
from .logs import get_logger
from .pace import work_minutes

log = get_logger()

CELL = 15 * 60          # mỗi ô 15 phút
ROW = 16                # tối đa 16 ô một dòng (vừa màn hình điện thoại)
MAX_TASK_ICONS = 10
LEGEND = ("🟩 tập trung sâu · 🟪 ngoài giờ · ⬜ còn thiếu tới 🏁 mục tiêu\n"
          "🟨 chậm so với nhịp cần lúc này (không có ô vàng là đang kịp)\n"
          "🕗 từng giờ làm: 🟩 ≥ 40 phút · 🟨 15–40 · ⬜ ít · 🍜 trưa · ▫️ chưa tới\n"
          "📋 ✅ việc xong hôm nay · ⬜ việc còn · 🔥 khối đang chạy liền")


def _cells(sec):
    return int((sec or 0) // CELL)


def bar_rows(deep, deep_ot, goal_h, expected=0.0):
    """Các dòng của cây ngang. deep, deep_ot, expected: giây (deep đã gồm deep_ot)."""
    goal = int(round(goal_h * 4))
    work = _cells(max(deep - deep_ot, 0))
    total = _cells(deep)
    ot = max(total - work, 0)
    filled = ["🟩"] * work + ["🟪"] * ot
    need = min(_cells(expected), goal)
    first = filled[:goal]
    first += ["🟨"] * max(need - len(first), 0)
    first += ["⬜"] * (goal - len(first))
    rows = ["".join(first) + "🏁"]
    extra = filled[goal:]
    for i in range(0, len(extra), ROW):
        rows.append("".join(extra[i:i + ROW]))
    return rows


def scale_line(goal_h):
    """«0h      1h      2h      3h      4h»: mỗi giờ 4 ô = 8 ký tự rộng."""
    hours = int(round(goal_h))
    return "".join(f"{h}h".ljust(8) for h in range(hours)) + f"{goal_h:g}h"


def hour_strip(cfg, a, now, day):
    """Một ô cho mỗi giờ làm (work_start -> work_end): mức tập trung sâu trong giờ đó."""
    d0 = dt.datetime.combine(dt.date.fromisoformat(day), dt.time()).timestamp()
    h0, h1 = int(cfg["work_start"][:2]), int(cfg["work_end"][:2])
    if cfg["work_end"][3:5] == "00":
        h1 -= 1
    ls = d0 + int(cfg["lunch_start"][:2]) * 3600 + int(cfg["lunch_start"][3:5]) * 60
    le = d0 + int(cfg["lunch_end"][:2]) * 3600 + int(cfg["lunch_end"][3:5]) * 60
    now_ts = now.timestamp()
    out = []
    for h in range(h0, h1 + 1):
        s, e = d0 + h * 3600, d0 + (h + 1) * 3600
        if s >= now_ts:
            out.append("▫️")
            continue
        if min(e, le) - max(s, ls) > 1800:
            out.append("🍜")
            continue
        mins = sum(max(0, min(e, b["end"]) - max(s, b["start"])) for b in a.get("blocks") or []) / 60
        out.append("🟩" if mins >= 40 else "🟨" if mins >= 15 else "⬜")
    return "".join(out)


def _tasks_line(db, day):
    try:
        from . import tasks
        if not tasks.since(db):
            return ""
        done, left = len(tasks.done_on(db, day)), len(tasks.open_tasks(db, day))
    except Exception as e:  # danh sách việc lỗi không được làm mất sơ đồ
        log.warning("Sơ đồ tập trung: không đọc được danh sách việc: %s", e)
        return ""
    if not done and not left:
        return ""
    icons = lambda n, i: i * n if n <= MAX_TASK_ICONS else f"{i}×{n}"
    return "📋 " + icons(done, "✅") + icons(left, "⬜")


def render(cfg, db, day, now=None, off=False):
    """Toàn bộ tin (HTML cho Telegram: sơ đồ trong <pre>, vài dòng chú thích bên dưới)."""
    now = now or dt.datetime.now()
    a = analyze(db, cfg, day)
    has = a.get("has_data")
    deep = a["deep"] if has else 0
    deep_ot = a.get("deep_ot", 0) if has else 0
    goal = a.get("goal_h") or cfg["daily_focus_goal_hours"]
    at = now.strftime("%H:%M")
    work_day = not off and not a.get("off")
    expected = 0.0
    if work_day:
        leave = a.get("leave")
        total = work_minutes(cfg, cfg["work_end"], leave) or 1
        elapsed = work_minutes(cfg, min(at, cfg["work_end"]), leave)
        expected = goal * 3600 * elapsed / total
    icon = "⏱" if work_day and cfg["work_start"] <= at < cfg["work_end"] else "🌙"
    lines = [f"{icon} {at} · 🎯 {fmt_dur(deep)} / {goal:g}h"]
    lines += bar_rows(deep, deep_ot, goal, expected)
    lines.append(scale_line(goal))
    if work_day:
        lines.append("🕗 " + hour_strip(cfg, a, now, day))
    t = _tasks_line(db, day)
    if t:
        lines.append(t)
    blocks = a.get("blocks") or []
    if blocks and now.timestamp() - blocks[-1]["end"] <= 120:
        lines.append(f"🔥 {fmt_dur(blocks[-1]['end'] - blocks[-1]['start'])}")
    return "<pre>" + html.escape("\n".join(lines)) + "</pre>\n" + html.escape(LEGEND)


def slot(cfg, now):
    """Mốc gửi (HH:MM, làm tròn xuống theo focus_bar_minutes tính từ 00:00)."""
    step = cfg.get("focus_bar_minutes", 30)
    m = (now.hour * 60 + now.minute) // step * step
    return f"{m // 60:02d}:{m % 60:02d}"


def due(cfg, now, *, work, off, lunch, leave_now, paused, worked_recently):
    """Có tới lúc gửi sơ đồ không (chưa xét đã gửi mốc này chưa).
    work: đang trong giờ làm chính thức (không trưa, không nghỉ phép). Ngoài giờ (trước / sau giờ làm, ngày nghỉ
    làm bù) chỉ khi bật focus_bar_off_hours VÀ focus_bar_minutes phút qua có làm trong VDI."""
    if not cfg.get("focus_bar_enabled", True) or paused or lunch or leave_now:
        return False
    hhmm = now.strftime("%H:%M")
    if work:
        start = dt.datetime.strptime(cfg["work_start"], "%H:%M") + dt.timedelta(minutes=cfg.get("focus_bar_minutes", 30))
        return hhmm >= start.strftime("%H:%M")  # mốc đầu: 30 phút sau giờ vào làm
    return bool(cfg.get("focus_bar_off_hours", False) and worked_recently)
