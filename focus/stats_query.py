"""Hỏi số liệu bằng câu thường (bản 2.15.0): một action hoi_so_lieu = đo cái gì × khoảng thời gian nào.

App tự cộng số từ số liệu từng ngày (daily_stats, hôm nay tính lại mới nhất) và tự viết câu trả lời: không gọi AI,
không bịa số.

Đo (metric):  vdi (giờ trong VDI = trong giờ làm + OT) · sau (tập trung sâu) · ot · ngoai (ngoài VDI) ·
              thu_nho (thu nhỏ VDI) · roi_may · diem · tat_ca (mọi thứ, gọn)
Khoảng (period): hom_nay · hom_qua · N_ngay (N ngày gần nhất kể cả hôm nay) · tuan_nay · tuan_truoc · thang_nay ·
                 thang_truoc · tu_den (from / to YYYY-MM-DD)
so_sanh: so với khoảng liền trước cùng độ dài (hôm nay vs hôm qua, tuần này vs cùng số ngày tuần trước...).
"""
import datetime as dt
import re

from .analysis import daily_stats, fmt_dur

METRICS = {"vdi": "Giờ trong VDI", "sau": "Tập trung sâu", "ot": "OT (ngoài giờ, trong VDI)",
           "ngoai": "Ngoài VDI", "thu_nho": "Thu nhỏ VDI", "roi_may": "Rời máy", "diem": "Điểm",
           "tat_ca": "Số liệu"}
MAX_DAYS = 93
WEEKDAY_SHORT = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
NUM_WORDS = {"mot": 1, "hai": 2, "ba": 3, "bon": 4, "tu": 4, "nam": 5, "sau": 6, "bay": 7, "tam": 8, "chin": 9,
             "muoi": 10}
DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?")


def _fold(text):
    from .actions import _plain
    return " " + re.sub(r"[^a-z0-9/]+", " ", _plain(text)) + " "


def _has(f, *words):
    return any(f" {w} " in f for w in words)


def metric_of(text):
    f = _fold(text)
    if _has(f, "thu nho", "minimize"):
        return "thu_nho"
    if _has(f, "ngoai vdi", "ra ngoai", "ngoai may ao"):
        return "ngoai"
    if _has(f, "roi may", "vang mat", "roi ban"):
        return "roi_may"
    if _has(f, "diem"):
        return "diem"
    if _has(f, "ot", "ngoai gio", "lam them", "tang ca", "lam bu"):
        return "ot"
    if _has(f, "tap trung", "deep"):
        return "sau"
    if _has(f, "vdi", "may ao", "lam viec", "lam duoc"):
        return "vdi"
    return "tat_ca"


def _parse_date(m, today):
    d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
    year = today.year if not y else (int(y) + 2000 if len(y) == 2 else int(y))
    try:
        out = dt.date(year, mo, d)
    except ValueError:
        return None
    if not y and out > today:
        out = out.replace(year=year - 1)
    return out


def parse_query(text, today):
    """Câu hỏi -> {metric, period, from?, to?, so_sanh?} (đọc bằng từ khoá)."""
    f = _fold(text)
    q = {"metric": metric_of(text)}
    compare = _has(f, "so voi", "so sanh", "hon hom qua", "hon tuan truoc", "vs")
    dates = [d for d in (_parse_date(m, today) for m in DATE_RE.finditer(text)) if d]
    n = re.search(r" (\d{1,2}|" + "|".join(NUM_WORDS) + r") ngay (nay|gan|qua|vua|truoc|lien)", f)
    if len(dates) >= 2:
        q.update(period="tu_den", **{"from": dates[0].isoformat(), "to": dates[1].isoformat()})
    elif len(dates) == 1 and _has(f, "tu", "tu ngay", "ke tu"):
        q.update(period="tu_den", **{"from": dates[0].isoformat(), "to": today.isoformat()})
    elif len(dates) == 1:
        q.update(period="tu_den", **{"from": dates[0].isoformat(), "to": dates[0].isoformat()})
    elif n:
        word = n.group(1)
        q["period"] = f"{int(word) if word.isdigit() else NUM_WORDS[word]}_ngay"
    elif _has(f, "tuan truoc", "tuan roi"):
        q["period"] = "tuan_truoc"
    elif _has(f, "tuan nay", "dau tuan", "tuan"):
        q["period"] = "tuan_nay"
    elif _has(f, "thang truoc", "thang roi"):
        q["period"] = "thang_truoc"
    elif _has(f, "thang nay", "dau thang", "thang"):
        q["period"] = "thang_nay"
    elif _has(f, "hom qua") and not (compare and _has(f, "hom nay")):
        q["period"] = "hom_qua"
    else:
        q["period"] = "hom_nay"
    if compare:
        q["so_sanh"] = True
    return q


def _month_start(d):
    return d.replace(day=1)


def period_range(q, today):
    """(ngày đầu, ngày cuối, nhãn) của khoảng hỏi; ngày cuối không quá hôm nay. None nếu không hiểu."""
    p = str(q.get("period") or "hom_nay")
    if p == "hom_nay":
        return today, today, "hôm nay"
    if p == "hom_qua":
        d = today - dt.timedelta(days=1)
        return d, d, "hôm qua"
    m = re.fullmatch(r"(\d{1,3})_ngay", p)
    if m:
        n = max(1, min(int(m.group(1)), MAX_DAYS))
        return today - dt.timedelta(days=n - 1), today, f"{n} ngày gần nhất"
    monday = today - dt.timedelta(days=today.weekday())
    if p == "tuan_nay":
        return monday, today, "tuần này"
    if p == "tuan_truoc":
        return monday - dt.timedelta(days=7), monday - dt.timedelta(days=1), "tuần trước"
    if p == "thang_nay":
        return _month_start(today), today, "tháng này"
    if p == "thang_truoc":
        end = _month_start(today) - dt.timedelta(days=1)
        return _month_start(end), end, "tháng trước"
    if p == "tu_den":
        try:
            a = dt.date.fromisoformat(str(q.get("from")))
            b = dt.date.fromisoformat(str(q.get("to") or today.isoformat()))
        except ValueError:
            return None
        a, b = min(a, b), min(max(a, b), today)
        a = max(a, b - dt.timedelta(days=MAX_DAYS - 1))
        return a, b, "ngày " + a.strftime("%d/%m") if a == b else f"từ {a:%d/%m} tới {b:%d/%m}"
    return None


def previous_range(a, b, period):
    """Khoảng liền trước để so sánh, cùng số ngày (tuần/tháng: cùng số ngày tính từ đầu tuần/tháng trước)."""
    n = (b - a).days
    if period in ("tuan_nay", "tuan_truoc"):
        pa = a - dt.timedelta(days=7)
    elif period in ("thang_nay", "thang_truoc"):
        pa = _month_start(a - dt.timedelta(days=1))
        end_prev = a - dt.timedelta(days=1)
        return pa, min(pa + dt.timedelta(days=n), end_prev)
    else:
        pa = a - dt.timedelta(days=n + 1)
    return pa, pa + dt.timedelta(days=n)


def collect(db, cfg, a, b):
    """Cộng số liệu các ngày a..b. Trả dict tổng + danh sách (ngày, số liệu) của ngày có số liệu."""
    days, d = [], a
    while d <= b:
        rec = daily_stats(db, cfg, d.isoformat())
        if rec:
            days.append((d, rec))
        d += dt.timedelta(days=1)
    tot = {k: sum(r.get(k) or 0 for _, r in days)
           for k in ("vdi", "ot", "deep", "other", "minimized", "away", "minimize_count", "away_count")}
    scored = [r for _, r in days if not r.get("off") and "total" in r]
    tot["total_avg"] = sum(r["total"] for r in scored) / len(scored) if scored else None
    tot["score_avg"] = sum(r.get("score") or 0 for r in scored) / len(scored) if scored else None
    tot["n"] = len(days)
    return tot, days


def _value(metric, t):
    """Số chính của metric (giây, hoặc điểm) để so sánh."""
    return {"vdi": t["vdi"] + t["ot"], "sau": t["deep"], "ot": t["ot"], "ngoai": t["other"],
            "thu_nho": t["minimized"], "roi_may": t["away"], "diem": t["total_avg"]}.get(metric)


def _fmt(metric, v):
    if v is None:
        return "chưa có"
    return f"{v:.0f}/100" if metric == "diem" else fmt_dur(v)


def _day_value(metric, r):
    return _value(metric, {"vdi": r.get("vdi") or 0, "ot": r.get("ot") or 0, "deep": r.get("deep") or 0,
                           "other": r.get("other") or 0, "minimized": r.get("minimized") or 0,
                           "away": r.get("away") or 0, "total_avg": r.get("total")})


def _main_lines(metric, t):
    n = max(t["n"], 1)
    avg = lambda v: f" · trung bình {fmt_dur(v / n)}/ngày" if t["n"] > 1 else ""
    if metric == "vdi":
        total = t["vdi"] + t["ot"]
        return [f"Tổng {fmt_dur(total)} (trong giờ làm {fmt_dur(t['vdi'])} + OT {fmt_dur(t['ot'])}){avg(total)}"]
    if metric == "sau":
        return [f"Tổng {fmt_dur(t['deep'])}{avg(t['deep'])}"]
    if metric == "ot":
        return [f"Tổng {fmt_dur(t['ot'])}{avg(t['ot'])}"]
    if metric == "ngoai":
        return [f"Tổng {fmt_dur(t['other'])}{avg(t['other'])} (tính cả lúc thu nhỏ VDI)"]
    if metric == "thu_nho":
        return [f"Tổng {fmt_dur(t['minimized'])}, {t['minimize_count']} lần{avg(t['minimized'])}"]
    if metric == "roi_may":
        return [f"Tổng {fmt_dur(t['away'])}, {t['away_count']} lần{avg(t['away'])}"]
    if metric == "diem":
        if t["total_avg"] is None:
            return ["Chưa có ngày làm việc nào được chấm điểm."]
        return [f"Điểm tổng trung bình {t['total_avg']:.0f}/100 (điểm tập trung trung bình {t['score_avg']:.0f}/100)"]
    return ([f"• Trong VDI {fmt_dur(t['vdi'] + t['ot'])} (OT {fmt_dur(t['ot'])})",
            f"• Tập trung sâu {fmt_dur(t['deep'])}",
            f"• Ngoài VDI {fmt_dur(t['other'])} (thu nhỏ VDI {fmt_dur(t['minimized'])}, {t['minimize_count']} lần)",
            f"• Rời máy {fmt_dur(t['away'])}, {t['away_count']} lần"]
            + ([f"• Điểm tổng trung bình {t['total_avg']:.0f}/100"] if t["total_avg"] is not None else []))


def answer(db, cfg, q, today):
    """Câu trả lời cho hoi_so_lieu (văn bản thường, số do app tính)."""
    metric = q.get("metric") if q.get("metric") in METRICS else "tat_ca"
    rng = period_range(q, today)
    if rng is None:
        return "Mình chưa hiểu khoảng thời gian. Ví dụ: hôm nay, hôm qua, 3 ngày gần nhất, tuần này, tháng trước, từ 01/12 tới 05/12."
    a, b, label = rng
    if a > today:
        return "Khoảng đó chưa tới nên chưa có số liệu."
    t, days = collect(db, cfg, a, b)
    span = _day(a) if a == b else f"{_day(a)} – {_day(b)}"
    head = f"📊 {METRICS[metric]} {label} ({span}"
    head += f", {t['n']} ngày có số liệu)" if a != b else ")"
    if not t["n"]:
        return head + "\nChưa có số liệu nào trong khoảng này."
    lines = [head] + _main_lines(metric, t)
    if metric != "tat_ca" and 1 < len(days) <= 7:
        lines.append("Từng ngày: " + " · ".join(f"{_day(d)} {_fmt(metric, _day_value(metric, r))}" for d, r in days))
    if q.get("so_sanh"):
        pa, pb = previous_range(a, b, str(q.get("period") or "hom_nay"))
        pt, _ = collect(db, cfg, pa, pb)
        m = metric if metric != "tat_ca" else "vdi"
        now_v, prev_v = _value(m, t), _value(m, pt)
        prev_span = _day(pa) if pa == pb else f"{_day(pa)} – {_day(pb)}"
        line = f"So với {prev_span}: {METRICS[m].lower()} {_fmt(m, prev_v)}"
        if now_v is not None and prev_v is not None and pt["n"]:
            diff = now_v - prev_v
            if m == "diem":
                line += f" → {'cao hơn' if diff >= 0 else 'thấp hơn'} {abs(diff):.0f} điểm"
            elif abs(diff) < 60:
                line += " → gần như bằng nhau"
            else:
                line += f" → {'nhiều hơn' if diff > 0 else 'ít hơn'} {fmt_dur(abs(diff))}"
        elif not pt["n"]:
            line += " (khoảng đó không có số liệu)"
        lines.append(line + ".")
    return "\n".join(lines)


def _day(d):
    return f"{WEEKDAY_SHORT[d.weekday()]} {d:%d/%m}"
