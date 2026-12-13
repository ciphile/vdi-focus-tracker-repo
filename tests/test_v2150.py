"""Bản 2.15.0: câu nói thường ngày. A xa_giao (cảm ơn/chào/tạm biệt), C hoi_gio (giờ giấc), B hoi_so_lieu (số liệu
theo khoảng thời gian)."""
import datetime as dt
import threading
from unittest import mock

from focus import intent, persona, stats_query, talk
from focus.storage import db_path, open_db
from focus.telegram_bot import TelegramBot
from tests.helpers import TOKEN, FakeTelegramAPI, TempCase, insert_run, msg

FRI = dt.date(2026, 12, 11)  # thứ Sáu
THU = dt.date(2026, 12, 10)


def rules(text, today=FRI):
    found = intent.by_rules(text, today.isoformat())
    return found[0].name if found else None


class RoutingTest(TempCase):
    def test_natural_sentences_pick_new_actions(self):
        cases = {
            "Cám ơn bro": "xa_giao", "thanks": "xa_giao", "ok bro": "xa_giao", "chào buổi sáng": "xa_giao",
            "về nha Bíp": "xa_giao",
            "sắp tới giờ nghỉ chưa": "hoi_gio", "còn bao lâu tới giờ nghỉ trưa": "hoi_gio",
            "hôm nay làm mấy tiếng nửa được nghỉ": "hoi_gio", "lễ tới khi nào": "hoi_gio",
            "Hôm nay còn mấy ngày mấy tiếng tới weekend?": "hoi_gio",
            "Đừng có tắt bot nha tối nay mình code tiếp": "hoi_gio",
            "tuần này OT bao lâu rồi": "hoi_so_lieu", "hai ngày nay mình ở trong VDI tổng bao lâu": "hoi_so_lieu",
            "tổng thời gian tập trung hôm nay bao nhiêu": "hoi_so_lieu",
            "tổng thời gian trong vdi từ đầu tuần": "hoi_so_lieu",
            "tháng này điểm trung bình bao nhiêu": "hoi_so_lieu", "hôm qua so với hôm nay sao": "hoi_so_lieu",
        }
        for text, name in cases.items():
            with self.subTest(text=text):
                self.assertEqual(rules(text), name)

    def test_old_routes_unchanged(self):
        self.assertEqual(rules("tắt bot lúc 18:00"), "gio_bot")
        self.assertEqual(rules("bot tắt lúc mấy giờ?"), "gio_bot")
        self.assertEqual(rules("đã xong báo cáo tuần cho sếp"), "ghi_output")
        self.assertEqual(rules("báo cáo tuần"), "xem_tuan")
        self.assertEqual(rules("hôm qua thế nào"), "xem_hom_nay")

    def test_ai_prompt_mentions_new_actions(self):
        self.assertIn("xa_giao", intent.PROMPT)
        self.assertIn("hoi_gio", intent.PROMPT)
        self.assertIn("hoi_so_lieu", intent.PROMPT)

    def test_ai_choice_keeps_full_text(self):
        with mock.patch.object(intent.ai_client, "provider", return_value="gemini"), \
                mock.patch.object(intent.ai_client, "generate",
                                  return_value=('{"action":"hoi_so_lieu","args":{"metric":"ot","period":"tuan_nay"}}', None)):
            action, args, source, err = intent.understand(self.cfg, "tuần này OT bao lâu rồi", FRI.isoformat())
        self.assertEqual((action.name, source, err), ("hoi_so_lieu", "ai", None))
        self.assertEqual(args["text"], "tuần này OT bao lâu rồi")
        self.assertEqual(args["period"], "tuan_nay")


class SocialTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db = open_db(db_path(self.cfg))
        self.addCleanup(self.db.close)

    def test_kind(self):
        self.assertEqual(talk.social_kind("cám ơn bro"), "cam_on")
        self.assertEqual(talk.social_kind("ok bro"), "cam_on")
        self.assertEqual(talk.social_kind("chào buổi sáng"), "chao")
        self.assertEqual(talk.social_kind("về nha, bye"), "tam_biet")
        self.assertEqual(talk.social_kind("hi", hint="tam_biet"), "tam_biet")

    def test_thanks_is_short_no_quote_and_rotates(self):
        self.cfg["persona"] = dict(persona.DEFAULT, goi_nguoi_dung="sếp", bot_xung="em", giong="vui_tuoi")
        seen = {talk.social_reply(self.cfg, self.db, "cám ơn bro") for _ in range(7)}
        self.assertEqual(len(seen), 7, "7 câu khác nhau, không lặp")
        for line in seen:
            self.assertNotIn("\n", line)
            self.assertLess(len(line), 80)

    def test_strict_tone_no_emoji(self):
        self.cfg["persona"] = dict(persona.DEFAULT, giong="sep_kho_tinh")
        for kind in talk.KINDS:
            for line in talk.LINES[kind]["sep_kho_tinh"]:
                self.assertTrue(all(ord(c) < 0x2600 for c in line), line)

    def test_every_tone_has_seven_lines(self):
        for kind in talk.KINDS:
            for tone in ("than_mat", "vui_tuoi", "hai_huoc", "sep_kho_tinh"):
                self.assertGreaterEqual(len(set(talk.LINES[kind][tone])), 7, (kind, tone))

    def test_bye_adds_today_numbers(self):
        insert_run(self.db, FRI.isoformat(), "09:00", 60)
        out = talk.social_reply(self.cfg, self.db, "về nha", now=dt.datetime(2026, 12, 11, 17, 40))
        self.assertIn("tập trung sâu 1h 00m", out)

    def test_hello_outside_work_hours_no_numbers(self):
        insert_run(self.db, FRI.isoformat(), "09:00", 60)
        out = talk.social_reply(self.cfg, self.db, "hello", now=dt.datetime(2026, 12, 11, 7, 30))
        self.assertNotIn("tập trung sâu", out)


class TimeTest(TempCase):
    def setUp(self):
        super().setUp()
        self.cfg.update(work_start="08:00", work_end="17:30", lunch_start="11:25", lunch_end="12:30")
        self.db = open_db(db_path(self.cfg))
        self.addCleanup(self.db.close)

    def ask(self, text, hh, mm, day=FRI, **kw):
        return talk.time_reply(self.cfg, self.db, text, now=dt.datetime.combine(day, dt.time(hh, mm)), **kw)

    def test_lunch(self):
        self.assertIn("Còn 42m nữa tới giờ nghỉ trưa (11:25)", self.ask("còn bao lâu tới giờ nghỉ trưa", 10, 43))
        self.assertIn("Đang giờ nghỉ trưa, còn 20m", self.ask("sắp tới giờ trưa chưa", 12, 10))

    def test_end_of_day_with_focus_gap(self):
        insert_run(self.db, FRI.isoformat(), "13:00", 120)
        out = self.ask("hôm nay làm mấy tiếng nửa được nghỉ", 15, 15)
        self.assertIn("Còn 2h 15m tới giờ về (17:30)", out)
        self.assertIn("Tập trung sâu còn thiếu 2h 00m cho đủ 4h", out)

    def test_end_before_lunch_subtracts_lunch(self):
        out = self.ask("mấy giờ về", 10, 0)
        self.assertIn("Còn 7h 30m tới giờ về", out)
        self.assertIn("giờ làm thật còn 6h 25m", out)

    def test_after_hours_is_ot(self):
        self.assertIn("Đã qua giờ về 17:30 được 30m", self.ask("mấy giờ về", 18, 0))

    def test_default_shows_lunch_and_end(self):
        out = self.ask("/gio", 9, 0)
        self.assertIn("nghỉ trưa", out)
        self.assertIn("giờ về", out)

    def test_weekend(self):
        out = self.ask("Hôm nay còn mấy ngày mấy tiếng tới weekend?", 7, 19, day=THU)
        self.assertIn("Còn 1 ngày 10h 11m tới cuối tuần (17:30 thứ Sáu 11/12)", out)
        self.assertIn("còn 2 ngày làm việc", out)

    def test_tonight(self):
        self.cfg["auto_stop_at"] = "23:59"
        self.assertIn("tối nay bot chạy tới 23:59", self.ask("đừng tắt bot nha tối nay code tiếp", 17, 0))
        self.cfg["auto_stop_at"] = "18:00"
        self.assertIn("/giobot 07:00 24:00", self.ask("đừng tắt bot nha tối nay code tiếp", 17, 0))

    def test_tonight_on_weekend_suggests_lambu(self):
        out = self.ask("tối nay code tiếp, đừng tắt bot", 20, 0, day=dt.date(2026, 12, 12))
        self.assertIn("/lambu on", out)
        self.assertNotIn("/lambu on", self.ask("tối nay code tiếp", 20, 0, day=dt.date(2026, 12, 12), manual=True))

    def test_holiday(self):
        out = self.ask("lễ tới khi nào", 9, 0)
        self.assertIn("Lễ tới: Christmas Day, T6 25/12 (còn 14 ngày)", out)


class StatsTest(TempCase):
    def setUp(self):
        super().setUp()
        self.db = open_db(db_path(self.cfg))
        self.addCleanup(self.db.close)
        insert_run(self.db, THU.isoformat(), "09:00", 60)            # 1h trong VDI
        insert_run(self.db, FRI.isoformat(), "09:00", 120)           # 2h trong VDI
        insert_run(self.db, FRI.isoformat(), "18:00", 30)            # 30m OT

    def ask(self, text, **over):
        q = stats_query.parse_query(text, FRI)
        q.update(over)
        return stats_query.answer(self.db, self.cfg, q, FRI)

    def test_parse(self):
        p = lambda t: stats_query.parse_query(t, FRI)
        self.assertEqual(p("hai ngày nay mình ở trong VDI tổng bao lâu"), {"metric": "vdi", "period": "2_ngay"})
        self.assertEqual(p("tuần này OT bao lâu rồi"), {"metric": "ot", "period": "tuan_nay"})
        self.assertEqual(p("tổng thời gian trong vdi từ đầu tuần"), {"metric": "vdi", "period": "tuan_nay"})
        self.assertEqual(p("tháng này điểm trung bình bao nhiêu"), {"metric": "diem", "period": "thang_nay"})
        self.assertEqual(p("hôm qua so với hôm nay sao"), {"metric": "tat_ca", "period": "hom_nay", "so_sanh": True})
        self.assertEqual(p("tập trung sâu từ 01/12 tới 05/12"),
                         {"metric": "sau", "period": "tu_den", "from": "2026-12-01", "to": "2026-12-05"})
        self.assertEqual(p("tổng thời gian tập trung hôm nay"), {"metric": "sau", "period": "hom_nay"})

    def test_two_days_vdi(self):
        out = self.ask("hai ngày nay mình ở trong VDI tổng bao lâu")
        self.assertIn("Tổng 3h 30m (trong giờ làm 3h 00m + OT 30m)", out)
        self.assertIn("2 ngày có số liệu", out)
        self.assertIn("T5 10/12 1h 00m · T6 11/12 2h 30m", out)

    def test_week_ot(self):
        self.assertIn("Tổng 30m", self.ask("tuần này OT bao lâu rồi"))

    def test_compare_today_yesterday(self):
        out = self.ask("tổng thời gian trong VDI hôm nay so với hôm qua")
        self.assertIn("So với T5 10/12", out)
        self.assertIn("nhiều hơn 1h 30m", out)

    def test_empty_range(self):
        self.assertIn("Chưa có số liệu", self.ask("tuần trước OT bao lâu"))

    def test_bad_period_from_ai(self):
        self.assertIn("chưa hiểu khoảng", stats_query.answer(self.db, self.cfg, {"metric": "vdi", "period": "abc"}, FRI))

    def test_previous_ranges(self):
        a, b, _ = stats_query.period_range({"period": "tuan_nay"}, FRI)
        self.assertEqual(stats_query.previous_range(a, b, "tuan_nay"), (dt.date(2026, 11, 30), dt.date(2026, 12, 4)))
        a, b, _ = stats_query.period_range({"period": "thang_nay"}, FRI)
        self.assertEqual(stats_query.previous_range(a, b, "thang_nay"), (dt.date(2026, 11, 1), dt.date(2026, 11, 11)))


class BotFlowTest(TempCase):
    def setUp(self):
        super().setUp()
        self.cfg.update(telegram_bot_token=TOKEN, telegram_chat_id="42", ai_provider="off")
        self.api = FakeTelegramAPI()
        state = {"paused": threading.Event(), "recheck": threading.Event(), "quit": threading.Event(),
                 "last": None, "perf": "", "manual": False}
        self.bot = TelegramBot(self.cfg, state, api=self.api)
        self.addCleanup(lambda: self.bot.db.close())
        p = mock.patch.object(TelegramBot, "today", return_value=FRI.isoformat())
        p.start()
        self.addCleanup(p.stop)

    def say(self, text):
        self.api.clear()
        self.bot.handle(msg(text))
        return "\n".join(self.api.sent())

    def test_thanks_no_ai_no_quote(self):
        with mock.patch.object(self.bot, "encourage") as enc:
            out = self.say("cám ơn bro")
        enc.assert_not_called()
        self.assertNotIn("hiểu là", out, "câu xã giao không cần dòng «Bíp hiểu là»")
        self.assertEqual(len(out.splitlines()), 1)

    def test_commands(self):
        self.assertIn("giờ về", self.say("/gio"))
        self.assertIn("📊", self.say("/solieu ot tuần này"))

    def test_help_lists_new_commands(self):
        out = self.say("/help")
        self.assertIn("/gio", out)
        self.assertIn("/solieu", out)
