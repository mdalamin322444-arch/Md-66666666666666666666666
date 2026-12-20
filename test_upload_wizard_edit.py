import os as _os; _os.environ.setdefault("DB_PATH", ":memory:")  # আসল bot.db ছোঁয়া চলবে না
"""ZIP আপলোড উইজার্ড: AI নাম/ক্যাপশনের পর এডিট, আবার-AI, বাদ দেওয়া এবং ক্যাপশন সেভ হওয়া যাচাই।"""
import sys
import types
import unittest
from unittest.mock import AsyncMock

import upload_wizard as w
from db import db

UID = 4242


def _msg():
    return types.SimpleNamespace(from_user=types.SimpleNamespace(id=UID), answer=AsyncMock(), delete=AsyncMock(), edit_reply_markup=AsyncMock(), text="")


def _query(data):
    return types.SimpleNamespace(data=data, from_user=types.SimpleNamespace(id=UID), answer=AsyncMock(), message=_msg())


def _buttons(call):
    markup = call.kwargs.get("reply_markup")
    return {b.callback_data for row in markup.inline_keyboard for b in row} if markup else set()


class WizardAiEditTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.calls = 0
        outer = self

        async def fake_generate(data, password, name):
            outer.calls += 1
            return {"name": f"AI Name {outer.calls}", "caption": f"AI Caption {outer.calls}", "file_name": "ai_file.zip"}

        self._orig = sys.modules.get("zip_ai")
        import zip_ai
        self._real = zip_ai.generate_zip_metadata
        zip_ai.generate_zip_metadata = fake_generate
        w._state[UID] = {"step": "caption_mode", "data": b"zip", "password": "pw", "file_id": "F1",
                         "file_name": "orig.zip", "pid": 0}

    def tearDown(self):
        import zip_ai
        zip_ai.generate_zip_metadata = self._real
        w._state.pop(UID, None)
        db.execute("DELETE FROM shop_products WHERE name LIKE 'AI Name%' OR name='Edited Name'")

    async def click(self, data):
        q = _query(data)
        await w.wizard_click(q, bot=None)
        return q.message.answer

    async def test_ai_result_offers_edit_regenerate_and_discard(self):
        answer = await self.click("wiz:ai")
        last = answer.call_args_list[-1]
        self.assertIn("AI Caption 1", last.args[0])
        self.assertTrue({"wiz:keep", "wiz:editname", "wiz:editdesc", "wiz:regen", "wiz:discard"} <= _buttons(last))
        self.assertEqual(w._state[UID]["step"], "ai_review")
        self.assertIn("data", w._state[UID])  # আবার-AI এর জন্য ZIP ডাটা থাকে

    async def test_edited_caption_is_what_gets_saved(self):
        await self.click("wiz:ai")
        await self.click("wiz:editdesc")
        self.assertEqual(w._state[UID]["step"], "edit_desc")
        m = _msg(); m.text = "আমার নিজের ক্যাপশন"
        await w.got_text(m)
        self.assertEqual(w._state[UID]["step"], "ai_review")
        self.assertEqual(w._state[UID]["desc"], "আমার নিজের ক্যাপশন")
        await self.click("wiz:editname")
        m = _msg(); m.text = "Edited Name"
        await w.got_text(m)
        await self.click("wiz:keep")
        m = _msg(); m.text = "250"
        await w.got_text(m)
        row = db.execute("SELECT name,description,price FROM shop_products WHERE name='Edited Name'").fetchone()
        self.assertEqual(tuple(row), ("Edited Name", "আমার নিজের ক্যাপশন", 250.0))
        self.assertNotIn(UID, w._state)
        shown = " ".join(c.args[0] for c in m.answer.call_args_list)
        self.assertNotIn("বিবরণ লিখুন", shown)  # AI ক্যাপশন থাকলে আবার বিবরণ চায় না

    async def test_ai_caption_kept_without_edit_is_saved(self):
        await self.click("wiz:ai")
        await self.click("wiz:keep")
        m = _msg(); m.text = "100"
        await w.got_text(m)
        row = db.execute("SELECT description FROM shop_products WHERE name='AI Name 1'").fetchone()
        self.assertEqual(row[0], "AI Caption 1")

    async def test_regenerate_calls_ai_again(self):
        await self.click("wiz:ai")
        answer = await self.click("wiz:regen")
        self.assertEqual(self.calls, 2)
        self.assertIn("AI Caption 2", answer.call_args_list[-1].args[0])

    async def test_discard_drops_ai_text_and_goes_manual(self):
        await self.click("wiz:ai")
        await self.click("wiz:discard")
        st = w._state[UID]
        self.assertEqual(st["step"], "name")
        self.assertNotIn("desc", st)
        self.assertNotIn("name", st)
        self.assertEqual(st["file_name"], "orig.zip")
        m = _msg(); m.text = "Edited Name"
        await w.got_text(m)
        m = _msg(); m.text = "50"
        await w.got_text(m)
        self.assertEqual(w._state[UID]["step"], "desc")  # নিজে লিখলে আগের মতো বিবরণ/Skip

    async def _ai_with_caption(self, caption):
        import zip_ai

        async def gen(data, password, name):
            return {"name": "AI Name 9", "caption": caption, "file_name": "f.zip"}
        zip_ai.generate_zip_metadata = gen
        await self.click("wiz:ai")

    async def test_line_picker_keeps_only_selected_lines(self):
        await self._ai_with_caption("লাইন এক\nলাইন দুই\nলাইন তিন")
        answer = await self.click("wiz:lines")
        self.assertEqual(w._state[UID]["step"], "ai_lines")
        self.assertEqual({"wiz:ln:0", "wiz:ln:1", "wiz:ln:2", "wiz:lndone"} <= _buttons(answer.call_args_list[-1]), True)
        await self.click("wiz:ln:1")
        self.assertEqual(w._state[UID]["keep"], [True, False, True])
        answer = await self.click("wiz:lndone")
        self.assertEqual(w._state[UID]["desc"], "লাইন এক\nলাইন তিন")
        self.assertEqual(w._state[UID]["step"], "ai_review")
        self.assertIn("লাইন তিন", answer.call_args_list[-1].args[0])
        self.assertNotIn("লাইন দুই", answer.call_args_list[-1].args[0])

    async def test_line_picker_needs_at_least_one_line(self):
        await self._ai_with_caption("এক\nদুই")
        await self.click("wiz:lines")
        await self.click("wiz:ln:0"); await self.click("wiz:ln:1")
        answer = await self.click("wiz:lndone")
        self.assertIn("কমপক্ষে একটি লাইন", answer.call_args_list[-1].args[0])
        self.assertEqual(w._state[UID]["step"], "ai_lines")

    async def test_find_replace_delete_via_text(self):
        await self._ai_with_caption("আকর্ষণীয় প্রিসেট।\nআজই সংগ্রহ করুন।")
        await self.click("wiz:find")
        self.assertEqual(w._state[UID]["step"], "edit_find")
        m = _msg(); m.text = "আকর্ষণীয় => সুন্দর\n- আজই সংগ্রহ করুন।\n+ অর্ডার করুন"
        await w.got_text(m)
        self.assertEqual(w._state[UID]["desc"], "সুন্দর প্রিসেট।\nঅর্ডার করুন")
        self.assertEqual(w._state[UID]["step"], "ai_review")

    def test_apply_find_edits_reports_missing_and_unknown(self):
        out, report = w.apply_find_edits("abc def", "xyz => q\n- zzz\nhello\n^ TOP")
        self.assertEqual(out, "TOP\nabc def")
        self.assertTrue(report[0].startswith("❌") and report[1].startswith("❌") and report[2].startswith("⚠️"))
        out, _ = w.apply_find_edits("a b c", "- b")
        self.assertEqual(out, "a c")

    async def test_back_from_line_picker_keeps_caption(self):
        await self._ai_with_caption("এক\nদুই")
        await self.click("wiz:lines"); await self.click("wiz:ln:0")
        await self.click("wiz:back")
        self.assertEqual(w._state[UID]["desc"], "এক\nদুই")
        self.assertNotIn("lines", w._state[UID])

    async def test_stale_buttons_do_not_crash(self):
        w._state.pop(UID, None)
        for d in ("wiz:keep", "wiz:editname", "wiz:editdesc", "wiz:regen", "wiz:discard", "wiz:back", "wiz:lines", "wiz:find", "wiz:ln:0", "wiz:lndone"):
            answer = await self.click(d)
            self.assertIn("আবার ZIP পাঠান", answer.call_args_list[-1].args[0])


if __name__ == "__main__":
    unittest.main()
