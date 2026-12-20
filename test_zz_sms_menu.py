"""SMS Forwarder সেটআপ: মেনুতে লিংক, লিংক না থাকলে করণীয়, আর SMS পৌঁছানোর অবস্থা।"""
import testsupport  # noqa: F401
import asyncio
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import autopay
import botset
import menu_settings
from db import db


def run(coro):
    return asyncio.run(coro)


def msg():
    return SimpleNamespace(answer=AsyncMock())


class SmsMenuTest(unittest.TestCase):
    def tearDown(self):
        botset.save("public_url", "")

    def test_link_shown_with_secret_when_address_known(self):
        botset.save("public_url", "https://my-bot.onrender.com/")
        m = msg()
        run(autopay.setup_help(m))
        text = m.answer.await_args.args[0]
        self.assertIn(f"https://my-bot.onrender.com/sms/{autopay.secret()}", text)
        self.assertIn("%from%", text)
        self.assertEqual(m.answer.await_args.kwargs["parse_mode"], "HTML")

    def test_without_address_tells_where_to_set_it(self):
        with patch.dict(os.environ, {"RENDER_EXTERNAL_URL": ""}):
            m = msg()
            run(autopay.setup_help(m))
        self.assertIn("ওয়েব ঠিকানা", m.answer.await_args.args[0])
        self.assertNotIn("/sms/", m.answer.await_args.args[0])

    def test_render_address_is_picked_up_automatically(self):
        with patch.dict(os.environ, {"RENDER_EXTERNAL_URL": "https://x.onrender.com"}):
            m = msg()
            run(autopay.setup_help(m))
        self.assertIn("https://x.onrender.com/sms/", m.answer.await_args.args[0])

    def test_status_reports_received_sms(self):
        db.execute("DELETE FROM shop_sms")
        m = msg()
        run(autopay.sms_status(m))
        self.assertIn("এখনো কোনো SMS", m.answer.await_args.args[0])
        db.execute("INSERT INTO shop_sms(trxid,method,amount,created) VALUES('ABCD1234EF','bkash',200,?)", (time.time(),))
        m = msg()
        run(autopay.sms_status(m))
        self.assertIn("ABCD1234EF", m.answer.await_args.args[0])

    def test_menu_has_its_own_section_with_link_status_and_guide(self):
        sms = [a for a in menu_settings.ACTIONS if a[0] == "sms"]
        cmds = {a[3] for a in sms}
        self.assertTrue({"/smssetup", "/smsstatus"} <= cmds)
        self.assertTrue(any(a[2] == "info" for a in sms))
        self.assertIn("sms", [k for k, _ in botset.SECTIONS])


if __name__ == "__main__":
    unittest.main()
