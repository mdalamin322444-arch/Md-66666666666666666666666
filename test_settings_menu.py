import os as _os; _os.environ.setdefault("DB_PATH", ":memory:")  # আসল bot.db ছোঁয়া চলবে না
"""মেনু সেটিংস, রিঅ্যাকশন ও গ্রুপ-উত্তরের পরীক্ষা। আসল টেলিগ্রাম লাগে না।
aiogram না থাকলে test_promo-র নকল মডিউল ব্যবহার হয়।"""
import asyncio
import glob
import os
import re
import unittest
from types import SimpleNamespace

import test_promo  # noqa: F401  (env + নকল aiogram বসায়)

import ai  # noqa: E402
import botset  # noqa: E402
import menu_settings  # noqa: E402
import reactions  # noqa: E402
import social  # noqa: E402
from config import config  # noqa: E402
from db import db, set_setting  # noqa: E402


def run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def reset():
    db.execute("DELETE FROM settings")
    reactions._seen.clear()
    ai._last_reply.clear()


class FakeBot:
    id = 777

    def __init__(self):
        self.reactions = []

    async def set_message_reaction(self, chat_id, message_id, reaction):
        self.reactions.append((chat_id, message_id, reaction[0].emoji))

    async def me(self):
        return SimpleNamespace(username="MaxBot")


def msg(text="দাম কত?", chat_id=-1001, username=None, user_id=5, is_bot=False, reply=None,
        auto=False, ctype="text", thread=None):
    chat = SimpleNamespace(id=chat_id, username=username, type="supergroup")
    return SimpleNamespace(
        chat=chat, text=text, caption=None, content_type=ctype, message_id=10,
        from_user=SimpleNamespace(id=user_id, is_bot=is_bot), is_automatic_forward=auto,
        reply_to_message=reply, message_thread_id=thread, is_topic_message=None)


class RegistryTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_keys_unique_and_sections_known(self):
        keys = [s.key for s in botset.SETTINGS]
        self.assertEqual(len(keys), len(set(keys)))
        sections = {k for k, _ in botset.SECTIONS}
        self.assertTrue(all(s.section in sections for s in botset.SETTINGS))

    def test_defaults_parse_cleanly(self):
        for s in botset.SETTINGS:
            if s.kind in ("int", "float", "choice", "bool") or s.key == "react_emojis":
                ok, _, note = botset.parse(s, s.default or "0") if s.default or s.kind in ("int", "float") else (True, "", "")
                self.assertTrue(ok, f"{s.key}: {note}")

    def test_parse_rules(self):
        item = botset.BY_KEY["promo_minutes"]
        self.assertEqual(botset.parse(item, "১৫"), (True, "15", ""))
        self.assertFalse(botset.parse(item, "1")[0])
        self.assertFalse(botset.parse(item, "abc")[0])
        self.assertFalse(botset.parse(botset.BY_KEY["promo_target"], "x")[0])
        self.assertTrue(botset.parse(botset.BY_KEY["promo_target"], "group")[0])
        self.assertFalse(botset.parse(botset.BY_KEY["group_id"], "abc")[0])
        self.assertEqual(botset.parse(botset.BY_KEY["group_id"], "-1001234")[1], "-1001234")
        self.assertEqual(botset.parse(botset.BY_KEY["footer_text"], "-")[1], "")
        self.assertFalse(botset.parse(botset.BY_KEY["admin_whatsapp"], "12")[0])

    def test_emojis(self):
        good, bad = botset.parse_emojis("👍 ❤️ 🔥 🧿 abc ❤")
        self.assertEqual(good, ["👍", "❤", "🔥"])
        self.assertEqual(bad, ["🧿", "abc"])
        self.assertTrue(botset.emojis())  # ডিফল্ট
        botset.save("react_emojis", "🔥 🎉")
        self.assertEqual(botset.emojis(), ["🔥", "🎉"])
        self.assertFalse(botset.parse(botset.BY_KEY["react_emojis"], "🧿")[0])

    def test_save_applies_to_running_config(self):
        old = config.mute_after
        try:
            botset.save("mute_after", "7")
            self.assertEqual(config.mute_after, 7)
            botset.save("allowed_domains", "a.com, b.com")
            self.assertEqual(config.allowed_domains, ("a.com", "b.com"))
            botset.save("ai_limit", "9")
            self.assertEqual(config.ai_limit, 9)
        finally:
            botset.save("mute_after", str(old))

    def test_module_targets(self):
        import order_rules
        import pw_cleanup
        import pw_request
        old = (order_rules.MAX_PENDING, pw_request.LIMIT, pw_cleanup.TTL_SECONDS)
        try:
            botset.save("max_pending", "5")
            botset.save("pw_limit", "4")
            botset.save("pw_delete_seconds", "300")
            botset.save("point_value", "0.5")
            self.assertEqual((order_rules.MAX_PENDING, pw_request.LIMIT, pw_cleanup.TTL_SECONDS), (5, 4, 300))
            self.assertEqual(order_rules.POINT_VALUE, 0.5)
            self.assertEqual(pw_cleanup.ttl_text(), "5 মিনিট")  # ডিফল্ট আর্গুমেন্ট নতুন মান নেয়
        finally:
            order_rules.MAX_PENDING, pw_request.LIMIT, pw_cleanup.TTL_SECONDS = old
            order_rules.POINT_VALUE = 1

    def test_apply_all_after_restore(self):
        set_setting("ban_after", "9")
        old = config.ban_after
        try:
            botset.apply_all()
            self.assertEqual(config.ban_after, 9)
        finally:
            object.__setattr__(config, "ban_after", old)


class MenuTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_every_setting_has_a_button_and_callbacks_fit(self):
        shown = set()
        for sec, _ in botset.SECTIONS:
            text, markup = menu_settings.section_view(sec)
            for row in markup.inline_keyboard:
                for b in row:
                    self.assertLessEqual(len(b.callback_data.encode()), 64, b.callback_data)
                    m = re.match(r"ms:[tci]:(\w+)", b.callback_data)
                    if m:
                        shown.add(m.group(1))
        owner_keys = {"zip_ai_filename_enabled", "zip_ai_upload_enabled"}
        self.assertEqual(shown, {s.key for s in botset.SETTINGS} - owner_keys)
        _, owner_markup = menu_settings.section_view("ai", owner=True)
        owner_shown = {m.group(1) for row in owner_markup.inline_keyboard for b in row
                       if (m := re.match(r"ms:[tci]:(\w+)", b.callback_data or ""))}
        self.assertTrue(owner_keys.issubset(owner_shown))

    def test_actions_point_to_real_commands(self):
        source = ""
        for path in glob.glob(os.path.join(os.path.dirname(__file__), "*.py")):
            if not os.path.basename(path).startswith(("test_", "menu_settings")):
                with open(path, encoding="utf-8") as fh:
                    source += fh.read()
        known = set(re.findall(r'"([a-z_]+)"', " ".join(re.findall(r"Command\(([^)]*)\)", source))))
        callbacks = set(re.findall(r'F\.data\.startswith\("([^"]+)"\)', source)) | set(
            re.findall(r'F\.data == "([^"]+)"', source))
        for sec, label, kind, value, prompt in menu_settings.ACTIONS:
            self.assertIn(sec, dict(botset.SECTIONS))
            if kind in ("cmd", "ask"):
                self.assertIn(value.lstrip("/"), known, f"{label}: {value} নেই")
                self.assertTrue(prompt or kind == "cmd")
            elif kind == "cb":
                self.assertTrue(any(value.startswith(c) for c in callbacks), f"{label}: {value}")

    def test_all_text_covers_everything_and_fits(self):
        chunks = menu_settings.all_text()
        self.assertTrue(all(len(c) < 4000 for c in chunks))
        joined = "".join(chunks)
        owner_keys = {"zip_ai_filename_enabled", "zip_ai_upload_enabled"}
        for s in botset.SETTINGS:
            if s.key not in owner_keys:
                self.assertIn(s.label, joined)
        self.assertNotIn("Owner-only: ZIP AI metadata", joined)

    def test_home_view(self):
        text, markup = menu_settings.home_view()
        self.assertIn("মেনু সেটিংস", text)
        self.assertGreaterEqual(len(markup.inline_keyboard), len(botset.SECTIONS) // 2)
        coadmin_data = [b.callback_data for row in markup.inline_keyboard for b in row]
        self.assertNotIn("ms:owner", coadmin_data)
        _, owner_markup = menu_settings.home_view(owner=True)
        owner_data = [b.callback_data for row in owner_markup.inline_keyboard for b in row]
        self.assertIn("ms:owner", owner_data)


class ReactionTests(unittest.TestCase):
    def setUp(self):
        reset()
        self.bot = FakeBot()

    def test_own_post_reacts_and_can_be_turned_off(self):
        sent = SimpleNamespace(message_id=55)
        self.assertTrue(run(reactions.react_to_post(self.bot, "@chan", sent)))
        self.assertEqual(self.bot.reactions[0][:2], ("@chan", 55))
        self.assertIn(self.bot.reactions[0][2], botset.ALLOWED_REACTIONS)
        botset.save("react_posts_on", "0")
        self.assertFalse(run(reactions.react_to_post(self.bot, "@chan", SimpleNamespace(message_id=56))))
        self.assertEqual(len(self.bot.reactions), 1)

    def test_same_message_not_reacted_twice(self):
        run(reactions.react(self.bot, 1, 9))
        run(reactions.react(self.bot, 1, 9))
        self.assertEqual(len(self.bot.reactions), 1)

    def test_api_error_does_not_raise(self):
        class Boom(FakeBot):
            async def set_message_reaction(self, **k):
                raise RuntimeError("REACTION_INVALID")
        self.assertFalse(run(reactions.react(Boom(), 1, 2)))

    def test_member_message_reaction(self):
        set_setting("group_id", "-1001")
        self.assertFalse(run(social._react_member(msg(), self.bot)))  # ফিল্টার সবসময় False
        self.assertEqual(len(self.bot.reactions), 1)
        run(social._react_member(msg(is_bot=True), self.bot))
        run(social._react_member(msg(text="/start"), self.bot))
        run(social._react_member(msg(chat_id=-999), self.bot))  # অন্য গ্রুপ
        self.assertEqual(len(self.bot.reactions), 1)

    def test_member_reaction_toggles_and_percent(self):
        set_setting("group_id", "-1001")
        botset.save("react_group_on", "0")
        run(social._react_member(msg(), self.bot))
        self.assertEqual(self.bot.reactions, [])
        botset.save("react_group_on", "1")
        botset.save("react_percent", "0")
        run(social._react_member(msg(), self.bot))
        self.assertEqual(self.bot.reactions, [])

    def test_comment_uses_its_own_switch(self):
        set_setting("group_id", "-1001")
        fwd = SimpleNamespace(is_automatic_forward=True, sender_chat=None, from_user=None)
        comment = msg(reply=fwd)
        self.assertTrue(reactions.is_comment(comment))
        botset.save("react_comments_on", "0")
        run(social._react_member(comment, self.bot))
        self.assertEqual(self.bot.reactions, [])
        run(social._react_member(msg(user_id=6), self.bot))
        self.assertEqual(len(self.bot.reactions), 1)  # সাধারণ গ্রুপ-মেসেজে চলে

    def test_channel_post(self):
        post = SimpleNamespace(chat=SimpleNamespace(id=-100777, username="chan", type="channel"), message_id=3)
        run(social.react_channel_post(post, self.bot))
        self.assertEqual(self.bot.reactions[0][:2], (-100777, 3))
        botset.save("react_channel_on", "0")
        post.message_id = 4
        run(social.react_channel_post(post, self.bot))
        self.assertEqual(len(self.bot.reactions), 1)

    def test_group_match_by_username_or_id(self):
        set_setting("group_id", "@Max_editor_group")
        self.assertTrue(reactions.our_group(SimpleNamespace(id=-5, username="Max_editor_group")))
        self.assertFalse(reactions.our_group(SimpleNamespace(id=-6, username="other")))
        set_setting("group_id", "-6")
        self.assertTrue(reactions.our_group(SimpleNamespace(id=-6, username="other")))


class GroupReplyTests(unittest.TestCase):
    def setUp(self):
        reset()
        set_setting("group_id", "-1001")
        self.bot = FakeBot()

    def target(self, m):
        return run(ai.group_target(m, self.bot))

    def test_replies_to_everyone_by_default(self):
        self.assertEqual(self.target(msg("হ্যালো সবাই")), {"text": "হ্যালো সবাই", "user_id": 5, "emoji": False})
        self.assertTrue(self.target(msg("প্রিসেট ভালো লেগেছে", user_id=6)))

    def test_ignores_bots_commands_noise_and_other_groups(self):
        self.assertFalse(self.target(msg(is_bot=True)))
        self.assertFalse(self.target(msg("/ask দাম")))
        self.assertFalse(self.target(msg("???")))
        self.assertFalse(self.target(msg(auto=True)))
        self.assertFalse(self.target(msg(chat_id=-42)))

    def test_cooldown_per_user(self):
        self.assertTrue(self.target(msg("প্রশ্ন ১")))
        self.assertFalse(self.target(msg("প্রশ্ন ২")))  # একই জন, ১০ সেকেন্ডের মধ্যে
        self.assertTrue(self.target(msg("প্রশ্ন ৩", user_id=8)))  # অন্য জন
        botset.save("reply_cooldown", "0")
        self.assertTrue(self.target(msg("প্রশ্ন ৪")))

    def test_switches(self):
        botset.save("reply_group_on", "0")
        self.assertFalse(self.target(msg("হ্যালো")))
        botset.save("reply_group_on", "1")
        fwd = SimpleNamespace(is_automatic_forward=True, sender_chat=None, from_user=None)
        botset.save("reply_comments_on", "0")
        self.assertFalse(self.target(msg("কমেন্ট", reply=fwd)))
        botset.save("reply_comments_on", "1")
        self.assertTrue(self.target(msg("কমেন্ট", reply=fwd, user_id=9)))

    def test_modes(self):
        botset.save("reply_cooldown", "0")
        botset.save("reply_mode", "question")
        self.assertFalse(self.target(msg("আজকের ছবিটা সুন্দর")))
        self.assertTrue(self.target(msg("প্রিসেটের দাম কত?")))
        self.assertTrue(self.target(msg("how to install")))
        botset.save("reply_mode", "mention")
        self.assertFalse(self.target(msg("প্রিসেটের দাম কত?")))
        self.assertTrue(self.target(msg("@MaxBot দাম কত")))
        bot_msg = SimpleNamespace(from_user=SimpleNamespace(id=777), is_automatic_forward=False, sender_chat=None)
        self.assertTrue(self.target(msg("ধন্যবাদ", reply=bot_msg)))

    def test_emoji_only_gets_emoji_back(self):
        self.assertTrue(ai.is_emoji_only("👍"))
        self.assertTrue(ai.is_emoji_only("❤️ 🔥"))
        self.assertTrue(ai.is_emoji_only("👨‍💻"))
        self.assertFalse(ai.is_emoji_only("ভালো 👍"))
        self.assertFalse(ai.is_emoji_only("hello"))
        self.assertFalse(ai.is_emoji_only("?"))
        got = self.target(msg("👍"))
        self.assertTrue(got and got["emoji"])
        botset.save("reply_cooldown", "0")
        botset.save("reply_mode", "mention")  # ইমোজিতে মোড লাগে না
        self.assertTrue(self.target(msg("🔥"))["emoji"])
        self.assertFalse(self.target(msg("হ্যালো সবাই"))) 
        botset.save("emoji_reply_on", "0")
        self.assertFalse(self.target(msg("???")))
        self.assertIn(ai.emoji_back(), botset.ALLOWED_REACTIONS)

    def test_sticker_counts_as_emoji(self):
        m = msg(text=None)
        m.sticker = SimpleNamespace(emoji="😍")
        got = self.target(m)
        self.assertTrue(got and got["emoji"])

    def test_quota_limit_is_silent(self):
        m = SimpleNamespace(from_user=SimpleNamespace(id=31))
        old = config.ai_limit
        try:
            botset.save("ai_limit", "1")
            self.assertTrue(ai.use_quota(m))
            self.assertFalse(ai.use_quota(m))
        finally:
            botset.save("ai_limit", str(old))


if __name__ == "__main__":
    unittest.main()


class PaymentNumberMenuTests(unittest.TestCase):
    """মেনু থেকে বিকাশ/নগদ নম্বর বদল: সাথে সাথে চালু হয়, রিস্টার্টের পরেও থাকে।"""

    def setUp(self):
        reset()
        import commerce
        self.commerce = commerce
        self.old = dict(commerce.PAYMENT_NUMBERS)

    def tearDown(self):
        self.commerce.PAYMENT_NUMBERS.update(self.old)

    def test_section_shows_both_numbers(self):
        text, markup = menu_settings.section_view("pay")
        labels = " ".join(b.text for row in markup.inline_keyboard for b in row)
        self.assertIn("বিকাশ", labels)
        self.assertIn("নগদ", labels)

    def test_change_applies_live_and_after_restart(self):
        item = botset.BY_KEY["bkash_number"]
        ok, value, _ = botset.parse(item, "০১৮১২৩৪৫৬৭৮৯")  # বাংলা সংখ্যাও চলে
        self.assertTrue(ok)
        botset.save("bkash_number", value)
        self.assertEqual(value, "018123456789")
        self.assertEqual(self.commerce.PAYMENT_NUMBERS["bkash"], value)
        self.commerce.PAYMENT_NUMBERS["bkash"] = "x"
        botset.apply_all()  # রিস্টার্টের সময়
        self.assertEqual(self.commerce.PAYMENT_NUMBERS["bkash"], value)
        self.assertEqual(self.commerce.PAYMENT_NUMBERS["nagad"], self.old["nagad"])

    def test_nagad_independent_and_invalid_rejected(self):
        item = botset.BY_KEY["nagad_number"]
        self.assertFalse(botset.parse(item, "123")[0])
        botset.save("nagad_number", "01911111111")
        self.assertEqual(self.commerce.PAYMENT_NUMBERS["nagad"], "01911111111")
        self.assertEqual(self.commerce.PAYMENT_NUMBERS["bkash"], self.old["bkash"])

    def test_clear_returns_to_env_default(self):
        botset.save("bkash_number", "01811111111")
        ok, value, _ = botset.parse(botset.BY_KEY["bkash_number"], "-")
        self.assertTrue(ok)
        botset.save("bkash_number", value)
        self.assertTrue(self.commerce.PAYMENT_NUMBERS["bkash"])
        self.assertNotEqual(self.commerce.PAYMENT_NUMBERS["bkash"], "01811111111")


class PersonaNameSettingsMenuTests(unittest.TestCase):
    def setUp(self):
        reset()

    def test_ai_section_has_direct_persona_name_button(self):
        text, markup = menu_settings.section_view("ai")
        self.assertIn("বর্তমান AI-এর নাম", text)
        callbacks = [b.callback_data for row in markup.inline_keyboard for b in row]
        self.assertIn("ms:i:ai_persona_name", callbacks)

    def test_persona_name_is_saved_from_settings_and_used_immediately(self):
        import ai_brain
        item = botset.BY_KEY["ai_persona_name"]
        ok, value, _ = botset.parse(item, "আফিয়া")
        self.assertTrue(ok)
        botset.save(item.key, value)
        self.assertEqual(ai_brain._persona_name(), "আফিয়া")
        # DB-backed setting survives module-level reads (same path used after restart).
        self.assertEqual(botset.get("ai_persona_name"), "আফিয়া")

    def test_persona_name_validation_and_reset(self):
        item = botset.BY_KEY["ai_persona_name"]
        self.assertFalse(botset.parse(item, "")[0])
        self.assertFalse(botset.parse(item, "x" * 61)[0])
        self.assertEqual(botset.parse(item, "-")[:2], (True, "Max"))
