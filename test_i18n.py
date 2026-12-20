import os as _os; _os.environ.setdefault("DB_PATH", ":memory:")  # আসল bot.db ছোঁয়া চলবে না
import asyncio
import json
import re
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import testsupport  # noqa: F401
from aiogram.methods import AnswerCallbackQuery, SendDocument, SendMessage, SetMyCommands
from aiogram.types import BotCommand, InlineKeyboardButton, InlineKeyboardMarkup, MessageEntity

import ai_brain
import i18n
from db import db, get_setting, set_setting

DICT = {
    "স্বাগতম": "Welcome",
    "⬅️ মেনু সেটিংস": "⬅️ Menu settings",
    "অর্ডার ⟦1⟧ অনুমোদিত": "Order ⟦1⟧ approved",
    "🔐 ZIP পাসওয়ার্ড: ⟦1⟧": "🔐 ZIP password: ⟦1⟧",
    "ধন্যবাদ": "Thanks",
}


class FakeAI:
    """generate_text-এর নকল: JSON তালিকা পেয়ে DICT থেকে অনুবাদ ফেরত দেয়।"""
    def __init__(self, mapping=None, mangle=None):
        self.calls = []
        self.mapping = DICT if mapping is None else mapping
        self.mangle = mangle

    async def __call__(self, system, contents, temperature=None):
        items = json.loads(contents[0]["parts"][0]["text"])
        self.calls.append(items)
        out = [self.mapping.get(i, "UNKNOWN") for i in items]
        if self.mangle:
            out = [self.mangle(x) for x in out]
        return json.dumps(out, ensure_ascii=False)


def run(coro):
    return asyncio.run(coro)


class I18nBase(unittest.TestCase):
    def setUp(self):
        self._lang = get_setting("ai_reply_language")
        i18n._MEM.clear()
        i18n._FAILED.clear()
        i18n._init()
        db.execute("DELETE FROM i18n_cache")
        set_setting("ai_reply_language", "en")
        self.ai = FakeAI()
        self._p1 = patch.object(ai_brain, "ai_available", lambda: True)
        self._p2 = patch.object(ai_brain, "generate_text", self.ai)
        self._p1.start(); self._p2.start()

    def tearDown(self):
        self._p1.stop(); self._p2.stop()
        if self._lang is None:
            db.execute("DELETE FROM settings WHERE key='ai_reply_language'")
        else:
            set_setting("ai_reply_language", self._lang)


class MaskTests(unittest.TestCase):
    def test_sensitive_parts_are_locked(self):
        text = "🔐 ZIP পাসওয়ার্ড: <code>Ab#1x</code> অর্ডার MX-2024 দেখুন https://t.me/x/1 /start @maxbot"
        masked, tokens = i18n.mask(text)
        self.assertNotIn("Ab#1x", masked)
        self.assertNotIn("MX-2024", masked)
        self.assertNotIn("https://", masked)
        self.assertNotIn("/start", masked)
        self.assertNotIn("@maxbot", masked)
        self.assertEqual(i18n.unmask(masked, tokens), text)

    def test_same_shape_shares_cache_key(self):
        a, _ = i18n.mask("অর্ডার AB12CD অনুমোদিত")
        b, _ = i18n.mask("অর্ডার XY99ZZ অনুমোদিত")
        self.assertEqual(a, b)


class TranslateTests(I18nBase):
    def test_translate_and_cache(self):
        self.assertEqual(run(i18n.translate_many(["স্বাগতম"])), ["Welcome"])
        self.assertEqual(run(i18n.translate_many(["স্বাগতম"])), ["Welcome"])
        self.assertEqual(len(self.ai.calls), 1)  # দ্বিতীয়বার এআই ডাকেনি
        i18n._MEM.clear()  # রিস্টার্টের পরও ডাটাবেস ক্যাশ থেকে আসে
        self.assertEqual(run(i18n.translate_many(["স্বাগতম"])), ["Welcome"])
        self.assertEqual(len(self.ai.calls), 1)

    def test_password_survives_translation(self):
        out = run(i18n.translate_many(["🔐 ZIP পাসওয়ার্ড: <code>Ab#1x&lt;</code>"]))
        self.assertEqual(out, ["🔐 ZIP password: <code>Ab#1x&lt;</code>"])

    def test_one_call_for_many_and_codes_are_not_sent_to_ai(self):
        out = run(i18n.translate_many(["অর্ডার AB12CD অনুমোদিত", "অর্ডার XY99ZZ অনুমোদিত", "ধন্যবাদ"]))
        self.assertEqual(out, ["Order AB12CD approved", "Order XY99ZZ approved", "Thanks"])
        self.assertEqual(len(self.ai.calls), 1)
        self.assertEqual(len(self.ai.calls[0]), 2)  # দুটি অর্ডার-বাক্য একই masked রূপ
        self.assertFalse(any("AB12CD" in s for s in self.ai.calls[0]))

    def test_mangled_placeholder_keeps_original(self):
        self.ai.mangle = lambda x: x.replace("⟦1⟧", "")
        original = "অর্ডার AB12CD অনুমোদিত"
        self.assertEqual(run(i18n.translate_many([original])), [original])

    def test_broken_html_keeps_original(self):
        self.ai.mapping = {"<b>স্বাগতম</b>": "<b>Welcome"}
        # মাস্কে <b> ও </b> আলাদা চিহ্ন; অনুবাদে একটি হারালে placeholder মেলে না
        original = "<b>স্বাগতম</b>"
        self.assertEqual(run(i18n.translate_many([original])), [original])

    def test_no_ai_key_keeps_bangla(self):
        with patch.object(ai_brain, "ai_available", lambda: False):
            self.assertEqual(run(i18n.translate_many(["স্বাগতম"])), ["স্বাগতম"])

    def test_non_bangla_is_untouched(self):
        self.assertEqual(run(i18n.translate_many(["Hello 123", ""])), ["Hello 123", ""])
        self.assertEqual(self.ai.calls, [])


class MethodTests(I18nBase):
    def _markup(self):
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="⬅️ মেনু সেটিংস", callback_data="ms:home"),
            InlineKeyboardButton(text="Open", url="https://example.com")]])

    def test_private_message_and_buttons_translated(self):
        method = SendMessage(chat_id=555, text="স্বাগতম", reply_markup=self._markup())
        run(i18n.translate_method(method))
        self.assertEqual(method.text, "Welcome")
        buttons = method.reply_markup.inline_keyboard[0]
        self.assertEqual(buttons[0].text, "⬅️ Menu settings")
        self.assertEqual(buttons[0].callback_data, "ms:home")  # বোতামের কাজ অক্ষত
        self.assertEqual(buttons[1].url, "https://example.com")

    def test_channel_and_group_untouched(self):
        for chat in (-1001234567890, "@mychannel", -4455):
            method = SendMessage(chat_id=chat, text="স্বাগতম")
            run(i18n.translate_method(method))
            self.assertEqual(method.text, "স্বাগতম")

    def test_bangla_mode_untouched(self):
        set_setting("ai_reply_language", "bn")
        method = SendMessage(chat_id=555, text="স্বাগতম", reply_markup=self._markup())
        run(i18n.translate_method(method))
        self.assertEqual(method.text, "স্বাগতম")
        self.assertEqual(self.ai.calls, [])

    def test_message_with_entities_untouched(self):
        method = SendMessage(chat_id=555, text="স্বাগতম", entities=[MessageEntity(type="bold", offset=0, length=3)])
        run(i18n.translate_method(method))
        self.assertEqual(method.text, "স্বাগতম")

    def test_document_caption_with_password(self):
        method = SendDocument(chat_id=555, document="FILEID",
                              caption="🔐 ZIP পাসওয়ার্ড: <code>Zq9!pass</code>", parse_mode="HTML")
        run(i18n.translate_method(method))
        self.assertEqual(method.caption, "🔐 ZIP password: <code>Zq9!pass</code>")

    def test_callback_answer_and_commands(self):
        method = AnswerCallbackQuery(callback_query_id="1", text="ধন্যবাদ")
        run(i18n.translate_method(method))
        self.assertEqual(method.text, "Thanks")
        self.ai.mapping = {"স্বাগতম": "Welcome"}
        cmds = SetMyCommands(commands=[BotCommand(command="start", description="স্বাগতম")])
        run(i18n.translate_method(cmds))
        self.assertEqual(cmds.commands[0].description, "Welcome")
        self.assertEqual(cmds.commands[0].command, "start")

    def test_too_long_translation_is_rejected(self):
        self.ai.mapping = {"ধন্যবাদ": "x" * 300}
        method = AnswerCallbackQuery(callback_query_id="1", text="ধন্যবাদ")  # সীমা ২০০
        run(i18n.translate_method(method))
        self.assertEqual(method.text, "ধন্যবাদ")

    def test_middleware_translates_then_sends_and_survives_errors(self):
        sent = []

        async def make_request(bot, method):
            sent.append(method.text)
            return "ok"
        method = SendMessage(chat_id=555, text="স্বাগতম")
        self.assertEqual(run(i18n.TranslateMiddleware()(make_request, None, method)), "ok")
        self.assertEqual(sent, ["Welcome"])
        with patch.object(i18n, "translate_method", AsyncMock(side_effect=RuntimeError("boom"))):
            method = SendMessage(chat_id=555, text="স্বাগতম")
            self.assertEqual(run(i18n.TranslateMiddleware()(make_request, None, method)), "ok")
        self.assertEqual(sent[-1], "স্বাগতম")  # ত্রুটিতেও মেসেজ যায়


class SourceAndWarmupTests(I18nBase):
    def test_source_strings_cover_menus_but_not_docstrings(self):
        strings = i18n.source_strings()
        self.assertGreater(len(strings), 300)
        self.assertIn("🌐 Reply Language বদলান", strings)
        self.assertFalse(any(s.startswith("Admin-only") for s in strings))

    def test_warmup_fills_cache_and_reports(self):
        self.ai.mapping = {}
        bot = SimpleNamespace(send_message=AsyncMock())
        with patch.object(i18n, "source_strings", lambda: ["স্বাগতম", "ধন্যবাদ"]):
            self.ai.mapping = DICT
            run(i18n.warmup(bot, 7, pause=0))
        self.assertEqual(i18n._lookup("স্বাগতম"), "Welcome")
        bot.send_message.assert_awaited()
        self.assertIn("ready", bot.send_message.await_args.args[1])

    def test_warmup_without_ai_gives_partial_notice(self):
        bot = SimpleNamespace(send_message=AsyncMock())
        strings = [f"বাক্য {i}" for i in range(100)]
        with patch.object(i18n, "source_strings", lambda: strings), patch.object(ai_brain, "ai_available", lambda: False):
            run(i18n.warmup(bot, 7, pause=0))
        self.assertIn("partly", bot.send_message.await_args.args[1])


class LanguageSwitchTests(I18nBase):
    def test_commands_module_lists_are_intact(self):
        import commands
        names = [c for c, _ in commands.USER_COMMANDS]
        for expected in ("start", "ask", "txid", "password", "myid"):
            self.assertIn(expected, names)
        self.assertEqual([c for c, _ in commands.ADMIN_COMMANDS][:2], ["settings", "aitest"])


if __name__ == "__main__":
    unittest.main()
