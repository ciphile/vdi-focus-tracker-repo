"""Bản 2.16.0: sơ đồ tập trung sâu mỗi 30 phút (chỉ icon, tin mới thay tin cũ, tính lại lúc gửi) và tự xoá tin có
file báo cáo đính kèm sau 37 giờ."""
import datetime as dt
import json
import threading
import time
from pathlib import Path
from unittest import mock

from focus import focusbar
from focus.config import ConfigError, validate
from focus.storage import db_path, get_pref, open_db, set_pref
from focus.telegram_bot import DELETE_LIMIT_SECONDS, TelegramBot
from tests.helpers import TOKEN, FakeTelegramAPI, TempCase, insert_run, msg

MON = "2026-12-14"
SAT = "2026-12-12"


def at(day, hhmm):
    return dt.datetime.combine(dt.date.fromisoformat(day), dt.time(int(hhmm[:2]), int(hhmm[3:])))


class BarTest(TempCase):
    def test_bar_rows_goal_pace_and_overflow(self):
        rows = focusbar.bar_rows(3600, 0, 4, expected=2 * 3600)
        self.assertEqual(rows, ["🟩" * 4 + "🟨" * 4 + "⬜" * 8 + "🏁"])
        rows = focusbar.bar_rows(3600, 0, 4, expected=1800)
        self.assertNotIn("🟨", rows[0], "đang kịp nhịp thì không có ô vàng")
        rows = focusbar.bar_rows(5 * 3600, 3600, 4)
        self.assertEqual(rows[0], "🟩" * 16 + "🏁")
        self.assertEqual(rows[1], "🟪" * 4, "vượt 4h xuống dòng, phần OT tô tím")

    def test_scale_line(self):
        self.assertEqual(focusbar.scale_line(4), "0h      1h      2h      3h      4h")

    def test_render_has_chart_legend_tasks_and_hours(self):
        db = open_db(db_path(self.cfg))
        self.addCleanup(db.close)
        insert_run(db, MON, "08:30", 50)
        from focus import tasks
        from focus.analysis import off_day
        tasks.ensure_started(db, self.cfg, MON, off_day)
        tasks.apply(db, self.cfg, MON, [("add", "A", None), ("add", "B", None)], off_day)
        tasks.apply(db, self.cfg, MON, [("done", [1])], off_day)
        text = focusbar.render(self.cfg, db, MON, now=at(MON, "10:00"))
        chart = text.split("</pre>")[0]
        self.assertTrue(chart.startswith("<pre>⏱ 10:00 · 🎯"))
        self.assertIn("🏁", chart)
        self.assertIn("🕗 ", chart)
        self.assertIn("📋 ✅⬜", chart)
        self.assertIn("▫️", chart, "giờ chưa tới")
        self.assertIn("chậm so với nhịp", text.split("</pre>")[1], "chú thích ngắn bên dưới")
        chart_text = chart.replace("<pre>", "")
        self.assertFalse(any(w in chart_text for w in ("tập trung", "giờ làm")), "sơ đồ không có chữ")

    def test_render_off_day_no_hour_strip(self):
        db = open_db(db_path(self.cfg))
        self.addCleanup(db.close)
        text = focusbar.render(self.cfg, db, SAT, now=at(SAT, "20:00"), off=True)
        self.assertIn("🌙 20:00", text)
        self.assertNotIn("🕗", text.split("</pre>")[0])
        self.assertNotIn("🟨", text.split("</pre>")[0])

    def test_render_recomputes_with_new_samples(self):
        db = open_db(db_path(self.cfg))
        self.addCleanup(db.close)
        insert_run(db, MON, "08:00", 30)
        first = focusbar.render(self.cfg, db, MON, now=at(MON, "09:00"))
        insert_run(db, MON, "08:30", 30)
        second = focusbar.render(self.cfg, db, MON, now=at(MON, "09:00"))
        self.assertNotEqual(first, second, "mẫu mới ghi thì số giờ phải tính lại")


class DueTest(TempCase):
    def due(self, hhmm, day=MON, **kw):
        args = dict(work=True, off=False, lunch=False, leave_now=False, paused=False, worked_recently=False)
        args.update(kw)
        return focusbar.due(self.cfg, at(day, hhmm), **args)

    def test_work_hours(self):
        self.assertFalse(self.due("08:15"), "mốc đầu 30 phút sau giờ vào làm")
        self.assertTrue(self.due("08:30"))
        self.assertFalse(self.due("11:30", work=False, lunch=True))
        self.assertFalse(self.due("10:00", paused=True))
        self.assertFalse(self.due("10:00", leave_now=True))
        self.cfg["focus_bar_enabled"] = False
        self.assertFalse(self.due("10:00"))

    def test_off_hours_toggle(self):
        self.assertFalse(self.due("18:00", work=False, worked_recently=True), "mặc định tắt ngoài giờ")
        self.cfg["focus_bar_off_hours"] = True
        self.assertTrue(self.due("18:00", work=False, worked_recently=True))
        self.assertFalse(self.due("18:00", work=False, worked_recently=False), "không làm thì không gửi")

    def test_slot(self):
        self.assertEqual(focusbar.slot(self.cfg, at(MON, "10:44")), "10:30")
        self.assertEqual(focusbar.slot(self.cfg, at(MON, "10:00")), "10:00")

    def test_config_validation(self):
        for key, bad in (("focus_bar_minutes", 5), ("focus_bar_minutes", 200), ("report_file_delete_at", "25:00"), ("focus_bar_keep", 0),
                         ("focus_bar_off_hours", "yes")):
            cfg = dict(self.cfg)
            cfg[key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaises(ConfigError):
                validate(cfg)


class TrackerTest(TempCase):
    def make(self, now):
        from focus.tracker import Tracker
        t = Tracker.__new__(Tracker)
        t.state = {"manual": False}
        t.cfg, t.bot, t.db, t.day, t.week_id, t.manual = self.cfg, mock.Mock(), open_db(db_path(self.cfg)), MON, "W", False
        self.addCleanup(t.db.close)
        t.last_vdi_work = None
        t.now = lambda: now
        t.clock = time.time
        t._writer = mock.Mock()
        self.sent = []
        t.submit = lambda name, fn, *a: self.sent.append((name, a))
        return t

    def test_once_per_slot_and_flush_first(self):
        t = self.make(at(MON, "10:31"))
        t.run_jobs("10:31", True, None, {})
        t.run_jobs("10:32", True, None, {})
        bars = [a for n, a in self.sent if n == "focus_bar"]
        self.assertEqual(bars, [(MON, False)])
        t._writer.flush.assert_called_once()
        self.assertIn("report_file_delete", [n for n, _ in self.sent])

    def test_purge_job_only_when_files_due(self):
        t = self.make(at(MON, "10:31"))
        t.bot.files_due.return_value = False
        t.run_jobs("10:31", True, None, {})
        self.assertNotIn("report_file_delete", [n for n, _ in self.sent], "không có tin tới hạn: không ghi log mỗi phút")
        t._purge_at = None
        t.bot.files_due.return_value = True
        t.run_jobs("10:32", True, None, {})
        self.assertIn("report_file_delete", [n for n, _ in self.sent])

    def test_not_after_hours_by_default(self):
        t = self.make(at(MON, "18:00"))
        t.last_vdi_work = time.time()
        t.run_jobs("18:00", True, None, {})
        self.assertNotIn("focus_bar", [n for n, _ in self.sent])
        self.cfg["focus_bar_off_hours"] = True
        t.run_jobs("18:00", True, None, {})
        self.assertIn("focus_bar", [n for n, _ in self.sent])


class BotTest(TempCase):
    def setUp(self):
        super().setUp()
        self.api = FakeTelegramAPI()
        self.cfg.update(telegram_bot_token=TOKEN, telegram_chat_id="42", ai_provider="off")
        self.state = {"paused": threading.Event(), "recheck": threading.Event(), "quit": threading.Event(),
                      "last": None, "perf": "", "manual": False}
        self.bot = TelegramBot(self.cfg, self.state, api=self.api)
        self.addCleanup(lambda: self.bot.db.close())

    def methods(self, name):
        return [p for m, p, f in self.api.calls if m == name]

    def test_keeps_three_latest_charts(self):
        ids = []
        for _ in range(5):
            self.assertTrue(self.bot.send_focus_bar(MON))
            ids.append(json.loads(get_pref(self.bot.db, "focus_bar_msgs"))[-1])
        self.assertEqual(json.loads(get_pref(self.bot.db, "focus_bar_msgs")), ids[-3:])
        self.assertEqual([p["message_id"] for p in self.methods("deleteMessage")], ids[:2],
                         "chỉ xoá từ tin thứ 4 trở về trước")
        sends = self.methods("sendMessage")
        self.assertEqual(sends[-1]["parse_mode"], "HTML")
        self.assertTrue(sends[-1]["text"].startswith("<pre>"))

    def test_chart_old_single_pref_migrated(self):
        set_pref(self.bot.db, "focus_bar_msg", "5")
        for _ in range(3):
            self.bot.send_focus_bar(MON)
        self.assertEqual([p["message_id"] for p in self.methods("deleteMessage")], [5])
        self.assertIsNone(get_pref(self.bot.db, "focus_bar_msg"))

    def send_report(self, sent_at):
        path = Path(self.tmp) / "r.html"
        path.write_text("<html></html>", encoding="utf-8")
        with mock.patch("focus.telegram_bot.time.time", return_value=sent_at.timestamp()):
            return self.bot.send_file(str(path), "Báo cáo ngày")

    def test_report_deleted_at_2245_same_day(self):
        self.bot.send("tin thường")
        mid = self.send_report(at(MON, "17:35"))
        self.assertEqual(self.bot.delete_due_files(now=at(MON, "22:44").timestamp()), 0)
        self.assertEqual(self.bot.delete_due_files(now=at(MON, "22:45").timestamp()), 1)
        self.assertEqual([p["message_id"] for p in self.methods("deleteMessage")], [mid], "tin thường giữ nguyên")
        self.assertEqual(json.loads(get_pref(self.bot.db, "file_delete_queue") or "[]"), [])

    def test_leftover_deleted_next_morning_on_start(self):
        a = self.send_report(at("2026-12-13", "17:35"))
        b = self.send_report(at(MON, "23:10"))  # gửi sau 22:45: xoá từ sáng hôm sau
        self.assertEqual(self.bot.delete_due_files(now=at(MON, "23:30").timestamp()), 1)
        self.assertEqual(self.bot.delete_due_files(now=at("2026-12-15", "08:05").timestamp()), 1)
        self.assertEqual([p["message_id"] for p in self.methods("deleteMessage")], [a, b])

    def test_files_due_reads_only(self):
        self.send_report(at(MON, "17:35"))
        self.assertFalse(self.bot.files_due(now=at(MON, "22:44").timestamp()))
        self.assertTrue(self.bot.files_due(now=at(MON, "22:45").timestamp()))
        self.assertEqual(self.methods("deleteMessage"), [], "chỉ kiểm, không xoá")

    def test_failures_silent(self):
        import urllib.error
        mid = self.send_report(at(MON, "17:35"))
        self.api.call = mock.Mock(side_effect=urllib.error.HTTPError("u", 400, "message to delete not found", {}, None))
        self.bot.send = mock.Mock()
        self.assertEqual(self.bot.delete_due_files(now=at(MON, "22:45").timestamp()), 0)
        self.bot.send.assert_not_called()
        self.assertEqual(json.loads(get_pref(self.bot.db, "file_delete_queue") or "[]"), [], "không thử lại mãi")

    def test_network_error_retried(self):
        mid = self.send_report(at(MON, "17:35"))
        self.api.fail = 1
        self.assertEqual(self.bot.delete_due_files(now=at(MON, "22:45").timestamp()), 0)
        self.assertEqual(self.bot.delete_due_files(now=at(MON, "22:46").timestamp()), 1)
        self.assertEqual([p["message_id"] for p in self.methods("deleteMessage")], [mid])

    def test_expired_item_dropped_without_call(self):
        set_pref(self.bot.db, "file_delete_queue", json.dumps([[7, "42", 0, 10]]))
        self.assertEqual(self.bot.delete_due_files(now=DELETE_LIMIT_SECONDS + 100), 0)
        self.assertEqual(self.methods("deleteMessage"), [])
        self.assertEqual(json.loads(get_pref(self.bot.db, "file_delete_queue") or "[]"), [])

    def test_delete_off(self):
        self.cfg["report_file_delete_at"] = ""
        path = Path(self.tmp) / "r.html"
        path.write_text("x", encoding="utf-8")
        self.bot.send_file(str(path), "x")
        self.assertIsNone(get_pref(self.bot.db, "file_delete_queue"))

    def say(self, text):
        self.api.clear()
        self.bot.handle(msg(text))
        return self.api.sent()

    def test_tudong_command(self):
        sent = self.say("/tudong")
        self.assertTrue(any("ĐANG BẬT" in s for s in sent))
        self.assertTrue(sent[-1].startswith("<pre>"), "không tham số: gửi sơ đồ ngay")
        self.say("/tudong off")
        self.say("OK")
        self.assertFalse(self.cfg["focus_bar_enabled"])
        self.say("/tudong ngoaigio on")
        self.say("OK")
        self.assertTrue(self.cfg["focus_bar_off_hours"])
        self.assertIn("Gõ /tudong on", self.say("/tudong abc")[-1])
