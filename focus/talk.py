"""Câu nói thường ngày (bản 2.15.0).

- xa_giao: cảm ơn, chào, tạm biệt, «ok bro» -> trả lời ngắn như người, luân phiên theo giọng /style, không trích dẫn,
  không gọi AI. Chào trong giờ làm / tạm biệt thì kèm 1 dòng số liệu hôm nay (app tính, không bịa).
- hoi_gio: còn bao lâu tới giờ nghỉ trưa, mấy giờ về, lễ tới khi nào, còn bao lâu tới cuối tuần, «đừng tắt bot tối
  nay» -> app tự tính từ giờ làm trong settings.json, lịch lễ và giờ tắt bot.

Than mệt, chán, cần động viên vẫn là tro_chuyen (câu trích + gợi ý, như cũ).
"""
import datetime as dt
import re

from . import holidays, persona
from .analysis import analyze, fmt_dur, off_detail

KINDS = ("cam_on", "chao", "tam_biet")
WEEKDAY_SHORT = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]

# Mỗi giọng ~7 câu cho mỗi loại, luân phiên không lặp (persona.lead_from). Giọng sếp khó tính: không đùa, không emoji.
LINES = {
    "cam_on": {
        "than_mat": ["Có gì đâu {u}, {me} luôn ở đây mà.", "Không có chi nha {u}.", "{Me} vui vì giúp được {u}.",
                     "Chuyện nhỏ thôi {u} ơi.", "Cần gì cứ gọi {me} nha {u}.", "Có gì đâu, {u} làm tốt lắm.",
                     "Không cần cảm ơn đâu {u}, mình cùng một đội mà."],
        "vui_tuoi": ["Có gì đâu {u} 😎", "Hông có chi nha {u}! ✨", "Chuyện nhỏ như con thỏ 🐰",
                     "{Me} sẵn sàng 24/7 luôn nha {u}! 🚀", "Cảm ơn gì, quẩy tiếp thôi {u}! 🎉",
                     "Okela {u}, cần gì cứ hú {me} 📣", "Yeah, {me} vui lắm luôn! 🌟"],
        "hai_huoc": ["Cảm ơn thì nhận, nhưng {me} thích cà phê hơn ☕", "Không có chi, hoá đơn gửi sau nha {u} 🧾",
                     "{Me} là bot mà được khen cũng đỏ mặt đó 😳", "Chuyện nhỏ, {me} chỉ tốn 0,01% CPU thôi 🤖",
                     "Khỏi khách sáo, người nhà cả mà 😄", "Ghi nhận: điểm dễ thương của {u} +1 📈",
                     "Để {me} in câu này ra dán tường 🖼️"],
        "sep_kho_tinh": ["Không cần cảm ơn. Làm tiếp.", "Ghi nhận.", "Được. Quay lại việc.",
                         "Không có gì. Tập trung.", "Rồi. Làm việc tiếp.", "Biết rồi. Đừng để mất nhịp.",
                         "Ổn. Còn việc thì làm cho xong."],
    },
    "chao": {
        "than_mat": ["Chào {u}, chúc {u} một ngày nhẹ nhàng.", "{Me} chào {u} nha.",
                     "Chào {u}, hôm nay mình cùng làm cho tốt nhé.", "Chào {u}, {me} đang theo dõi giúp {u} đây.",
                     "Chào {u}, có gì cần cứ nhắn {me}.", "Chào {u}, chúc {u} làm việc suôn sẻ.",
                     "{U} ơi, chào nha, {me} đây."],
        "vui_tuoi": ["Hello {u}! ☀️", "Chào {u}, quẩy thôi! 🚀", "Hế lô {u}, {me} đây! 👋",
                     "Chào {u} nha, năng lượng tràn trề nào! ⚡", "Yo {u}! Hôm nay chiến nha! 💪",
                     "Chào buổi làm việc nha {u}! 🌈", "Hi {u}, {me} có mặt! 🙋"],
        "hai_huoc": ["Chào {u}, {me} thức từ nãy chờ {u} đó 😴", "Hello {u}, cà phê lên chưa? ☕",
                     "Chào {u}, bàn phím đang nhớ {u} lắm 🎹", "Ồ, {u} đây rồi! {Me} tưởng {u} bị bắt cóc 🛸",
                     "Chào {u}, hôm nay mình bắt bug hay bị bug bắt? 🐛", "Chào {u}, máy ảo đang ngóng {u} đó 🖥️",
                     "Hello {u}, {me} khởi động xong rồi, còn {u}? 🔋"],
        "sep_kho_tinh": ["Chào. Bắt đầu làm việc.", "Chào. Vào việc.", "Đã thấy. Làm việc đi.",
                         "Chào. Mục tiêu hôm nay vẫn như cũ.", "Chào. Đừng lan man.", "Có mặt. Vào VDI.",
                         "Chào. Ưu tiên việc chính."],
    },
    "tam_biet": {
        "than_mat": ["Tạm biệt {u}, nghỉ ngơi cho khoẻ nha.", "{U} về cẩn thận nhé.", "Hẹn gặp lại {u}.",
                     "Nghỉ ngơi đi {u}, hôm nay vất vả rồi.", "Chào {u}, về vui vẻ nha.",
                     "Bye {u}, mai gặp lại nhé.", "Tạm biệt {u}, {me} giữ số liệu giúp {u} rồi."],
        "vui_tuoi": ["Bye bye {u}! 👋", "Về thôi {u}, xoã đi! 🎉", "Hẹn {u} ngày mai nha! 🌙",
                     "Tạm biệt {u}, sạc pin đầy nha! 🔋", "See ya {u}! ✨", "Nghỉ ngơi xịn xò nha {u}! 🛋️",
                     "Bái bai {u}, mai quẩy tiếp! 🚀"],
        "hai_huoc": ["Về đi {u}, ghế cũng cần nghỉ ngơi 🪑", "Bye {u}, {me} canh máy giùm cho 🤖",
                     "Tạm biệt {u}, nhớ tắt bếp... à không, tắt VDI 😄", "Về lẹ kẻo kẹt xe {u} ơi 🚗",
                     "{U} về rồi, {me} ngồi nói chuyện với màn hình vậy 😢", "Bye {u}, mai nhớ cà phê cho {me} ☕",
                     "Chuồn lẹ đi {u}, trước khi có meeting mới 🏃"],
        "sep_kho_tinh": ["Được. Mai làm tiếp.", "Về đi. Mai đúng giờ.", "Ghi nhận. Mai tiếp tục.",
                         "Kết thúc ngày. Mai vào việc sớm.", "Được. Nhớ việc còn dở.", "Về. Mai không trễ.",
                         "Ghi nhận giờ về."],
    },
}

_BYE = ("tam biet", "bye", "ve nha", "ve day", "nghi day", "ve thoi", "di ngu", "good night", "goodnight",
        "het gio roi", "off day", "chao nhe", "hen mai", "mai gap")
_HELLO = ("chao", "hello", "hi", "xin chao", "good morning", "buoi sang", "alo", "yo")
_THANKS = ("cam on", "thank", "thanks", "tks", "thx", "ok", "oke", "okie", "okay", "ghi nhan", "tuyet", "good job")


def _fold(text):
    from .actions import _plain
    return " " + re.sub(r"[^a-z0-9]+", " ", _plain(text)) + " "


def _has(folded, words):
    return any(f" {w} " in folded for w in words)


def social_kind(text, hint=None):
    """Loại câu xã giao: cam_on | chao | tam_biet. hint = loại AI đã chọn (dùng khi hợp lệ)."""
    if hint in KINDS:
        return hint
    f = _fold(text)
    if _has(f, _BYE):
        return "tam_biet"
    if _has(f, _THANKS):
        return "cam_on"
    if _has(f, _HELLO):
        return "chao"
    return "cam_on"


def _at(day, hhmm):
    """datetime của giờ HH:MM trong ngày (24:00 = nửa đêm cuối ngày)."""
    h, m = int(hhmm[:2]), int(hhmm[3:5])
    return dt.datetime.combine(day, dt.time()) + dt.timedelta(hours=h, minutes=m)


def _left(delta):
    """timedelta -> «1h 05m» / «42m» / «2 ngày 3h 10m»."""
    sec = max(0, int(delta.total_seconds()))
    days, sec = divmod(sec, 86400)
    parts = [f"{days} ngày"] if days else []
    if sec >= 30 or not days:
        parts.append(fmt_dur(sec))
    return " ".join(parts)


def _day_name(d):
    return f"{WEEKDAY_SHORT[d.weekday()]} {d:%d/%m}"


def today_line(db, cfg, day):
    """Một dòng số liệu hôm nay (tập trung sâu, VDI, OT) hoặc "" khi chưa có số liệu."""
    a = analyze(db, cfg, day)
    if not a.get("has_data"):
        return ""
    if a.get("off"):
        return f"Hôm nay (ngày nghỉ) làm bù trong VDI {fmt_dur(a['ot'])}."
    line = f"Hôm nay: tập trung sâu {fmt_dur(a['deep'])} / mục tiêu {a['goal_h']:g}h, trong VDI {fmt_dur(a['vdi'])}"
    if a.get("ot"):
        line += f" + OT {fmt_dur(a['ot'])}"
    return line + "."


def social_reply(cfg, db, text, hint=None, now=None):
    """Câu trả lời xã giao (đã điền cách xưng hô theo persona)."""
    now = now or dt.datetime.now()
    p = cfg.get("persona") or persona.DEFAULT
    kind = social_kind(text, hint)
    tone = p.get("giong") if p.get("giong") in LINES[kind] else "than_mat"
    lead = persona.lead_from(("talk", kind, tone), LINES[kind][tone], p)
    extra = ""
    day = now.date().isoformat()
    in_work = cfg["work_start"] <= now.strftime("%H:%M") < cfg["work_end"]
    if kind == "tam_biet" or (kind == "chao" and in_work):
        extra = today_line(db, cfg, day)
    return "\n".join(x for x in (lead, extra) if x)


# ------------------------------------------------------------------ hoi_gio

ASK_KINDS = ("nghi_trua", "ve", "le", "cuoi_tuan", "toi_nay")


def time_kind(text, hint=None):
    """Hỏi giờ gì: nghi_trua | ve | le | cuoi_tuan | toi_nay | "" (= giờ trưa + giờ về)."""
    if hint in ASK_KINDS:
        return hint
    f = _fold(text)
    if (_has(f, ("tat bot", "tat app", "tat may", "tat tracker")) and _has(f, ("dung", "khong", "dung co", "chua"))) \
            or _has(f, ("toi nay", "dem nay", "code tiep", "lam khuya", "lam toi")):
        return "toi_nay"
    if _has(f, ("le", "ngay le", "nghi le", "holiday", "nghi bu")):
        return "le"
    if _has(f, ("cuoi tuan", "weekend", "thu bay", "thu 7")):
        return "cuoi_tuan"
    if _has(f, ("trua", "an trua", "lunch")):
        return "nghi_trua"
    if _has(f, ("ve", "tan lam", "het gio", "nghi", "xong ngay")):
        return "ve"
    return ""


def _lunch_line(cfg, now):
    day = now.date()
    ls, le = _at(day, cfg["lunch_start"]), _at(day, cfg["lunch_end"])
    if now < ls:
        return f"🍜 Còn {_left(ls - now)} nữa tới giờ nghỉ trưa ({cfg['lunch_start']})."
    if now < le:
        return f"🍜 Đang giờ nghỉ trưa, còn {_left(le - now)} nữa vào làm lại ({cfg['lunch_end']})."
    return f"🍜 Giờ nghỉ trưa hôm nay ({cfg['lunch_start']}–{cfg['lunch_end']}) đã qua."


def _end_line(cfg, db, now):
    day = now.date()
    end = _at(day, cfg["work_end"])
    if now >= end:
        return (f"🏁 Đã qua giờ về {cfg['work_end']} được {_left(now - end)}. "
                "Làm tiếp trong VDI lúc này được tính là OT.")
    ls, le = _at(day, cfg["lunch_start"]), _at(day, cfg["lunch_end"])
    lunch_left = max(dt.timedelta(), min(le, end) - max(ls, now)) if now < le else dt.timedelta()
    line = f"🏁 Còn {_left(end - now)} tới giờ về ({cfg['work_end']})"
    if lunch_left:
        line += f", trong đó giờ làm thật còn {_left(end - now - lunch_left)} (trừ nghỉ trưa)"
    line += "."
    a = analyze(db, cfg, day.isoformat())
    if a.get("has_data") and not a.get("off"):
        need = a["goal_h"] * 3600 - a["deep"]
        line += (f"\nTập trung sâu còn thiếu {fmt_dur(need)} cho đủ {a['goal_h']:g}h." if need > 0
                 else f"\nTập trung sâu đã đủ {a['goal_h']:g}h rồi 🎉.")
    return line


def _holiday_line(cfg, now):
    hit = holidays.next_holiday(cfg, now.date(), within_days=200)
    if not hit:
        return "🎌 Trong 200 ngày tới chưa thấy ngày lễ nào trong lịch (có thể chưa có lịch lễ năm sau)."
    d, name = hit
    days = (d - now.date()).days
    when = "hôm nay" if days == 0 else "ngày mai" if days == 1 else f"còn {days} ngày"
    return f"🎌 Lễ tới: {name}, {_day_name(d)} ({when})."


def _weekend_line(cfg, now):
    day = now.date()
    if day.weekday() >= 5:
        return "🌴 Đang cuối tuần rồi, nghỉ ngơi đi nha."
    friday = day + dt.timedelta(days=4 - day.weekday())
    end = _at(friday, cfg["work_end"])
    if now >= end:
        return f"🌴 Đã qua {cfg['work_end']} thứ Sáu, cuối tuần bắt đầu rồi."
    workdays = 4 - day.weekday() + 1
    return (f"🌴 Còn {_left(end - now)} tới cuối tuần ({cfg['work_end']} thứ Sáu {friday:%d/%m}); "
            f"còn {workdays} ngày làm việc kể cả hôm nay.")


def _tonight_line(cfg, db, now, manual=False):
    day = now.date().isoformat()
    stop, start = cfg["auto_stop_at"], cfg["auto_start_at"]
    kind, reason = off_detail(db, cfg, day)
    if kind and not manual and not cfg.get("run_on_off_days"):
        return (f"🌙 Hôm nay là ngày nghỉ ({reason}) nên bot không ghi giờ. Muốn ghi giờ làm bù tối nay: gõ /lambu on.")
    if stop >= "21:00":
        return (f"🌙 Ok, tối nay bot chạy tới {stop}, cứ code thoải mái. Sau {cfg['work_end']} giờ làm trong VDI "
                "tính là OT, bot không nhắc sao nhãng.")
    return (f"🌙 Bot đang tự tắt lúc {stop}. Muốn chạy tới khuya: gõ /giobot {start} 24:00 "
            f"(đổi cho cả các ngày sau; đổi lại: /giobot {start} {stop}).")


def time_reply(cfg, db, text, hint=None, now=None, manual=False):
    now = now or dt.datetime.now()
    kind = time_kind(text, hint)
    if kind == "toi_nay":
        return _tonight_line(cfg, db, now, manual)
    if kind == "le":
        return _holiday_line(cfg, now)
    if kind == "cuoi_tuan":
        return _weekend_line(cfg, now)
    off_kind, reason = off_detail(db, cfg, now.date().isoformat())
    if off_kind:
        return f"Hôm nay là ngày nghỉ ({reason}), không có giờ làm. " + _holiday_line(cfg, now)
    if kind == "nghi_trua":
        return _lunch_line(cfg, now)
    if kind == "ve":
        return _end_line(cfg, db, now)
    return _lunch_line(cfg, now) + "\n" + _end_line(cfg, db, now)
