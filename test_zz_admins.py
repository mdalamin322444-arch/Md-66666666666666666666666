"""একাধিক অ্যাডমিন: শুধু মূল অ্যাডমিন যোগ/বাদ করে; যোগ করা অ্যাডমিন সেটিংস/ফিল্টারে অ্যাডমিন হিসেবে গণ্য হয়।"""
import testsupport  # noqa: F401
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import admins
import commerce
from aiogram import F
from config import config
from db import db

NEW = 424242


def run(coro):
    return asyncio.run(coro)


def msg(uid):
    return SimpleNamespace(from_user=SimpleNamespace(id=uid), answer=AsyncMock())


class AdminsTest(unittest.TestCase):
    def tearDown(self):
        admins.remove_admin(NEW)

    def test_owner_adds_admin_and_filters_see_it_live(self):
        probe = SimpleNamespace(from_user=SimpleNamespace(id=NEW))
        self.assertFalse(admins.is_admin(probe.from_user.id))
        bot = AsyncMock()
        m = msg(config.admin_id)
        run(admins.admin_add(m, SimpleNamespace(args=str(NEW)), bot))
        self.assertIn(NEW, admins.ADMIN_IDS)
        self.assertTrue(admins.is_admin(probe.from_user.id))
        self.assertEqual(db.execute("SELECT user_id FROM bot_admins WHERE user_id=?", (NEW,)).fetchone()[0], NEW)
        self.assertEqual(bot.send_message.await_args.args[0], NEW)  # নতুন অ্যাডমিনকে জানানো হয়েছে

    def test_bad_input_is_rejected(self):
        bot = AsyncMock()
        for bad in ("", "abc", "-5", "1 2"):
            m = msg(config.admin_id)
            run(admins.admin_add(m, SimpleNamespace(args=bad), bot))
        self.assertEqual(admins.extra_admins(), [])

    def test_owner_cannot_be_removed_and_removal_works(self):
        admins.add_admin(NEW, config.admin_id)
        m = msg(config.admin_id)
        run(admins.admin_remove(m, SimpleNamespace(args=str(config.admin_id)), AsyncMock()))
        self.assertIn(config.admin_id, admins.ADMIN_IDS)
        run(admins.admin_remove(m, SimpleNamespace(args=str(NEW)), AsyncMock()))
        self.assertNotIn(NEW, admins.ADMIN_IDS)
        self.assertIsNone(db.execute("SELECT 1 FROM bot_admins WHERE user_id=?", (NEW,)).fetchone())

    def test_manage_commands_are_owner_only(self):
        self.assertTrue(admins.is_owner(config.admin_id))
        admins.add_admin(NEW, config.admin_id)
        self.assertFalse(admins.is_owner(NEW))  # সহ-অ্যাডমিন নয়

    def test_payment_card_goes_to_all_admins(self):
        admins.add_admin(NEW, config.admin_id)
        n = 7700
        db.execute("INSERT INTO shop_products(id,category,name,price,file_id,file_name,created) VALUES(?,?,?,?,?,?,0)",
                   (n, "c", "P", 200, "F", "a.xmp"))
        db.execute("INSERT INTO shop_orders(id,order_code,user_id,product_id,amount,created,updated) VALUES(?,?,?,?,?,0,0)",
                   (n, "MAX-ADM1", 5, n, 200))
        db.execute("INSERT INTO shop_payments(id,order_id,user_id,method,created) VALUES(?,?,?,?,0)", (n, n, 5, "bkash"))
        bot = AsyncMock()
        run(commerce._send_payment_to_admin(bot, n))
        sent = [c.args[0] for c in bot.send_message.await_args_list]
        self.assertEqual(sent[0], config.admin_id)
        self.assertIn(NEW, sent)


if __name__ == "__main__":
    unittest.main()
