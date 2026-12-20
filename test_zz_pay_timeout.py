"""পেমেন্টের ধাপ (TrxID → নম্বর → টাকা), ❌ বাতিল বোতাম ও সময় শেষে অটো-বাতিল।"""
import testsupport  # noqa: F401
import asyncio
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

import commerce
import pay_timeout
from db import db

BUYER = 991
_n = [0]


def run(coro):
    return asyncio.run(coro)


def msg(text, uid=BUYER):
    return SimpleNamespace(text=text, from_user=SimpleNamespace(id=uid, full_name="B", username="b"), answer=AsyncMock())


def new_order(stage="txid", created=None):
    _n[0] += 1
    n = _n[0] + 9000
    db.execute("INSERT INTO shop_products(id,category,name,price,file_id,file_name,created) VALUES(?,?,?,?,?,?,0)",
               (n, "c", "P", 200, "F", "a.xmp"))
    db.execute("INSERT INTO shop_orders(id,order_code,user_id,product_id,amount,created,updated) VALUES(?,?,?,?,?,0,0)",
               (n, f"MAX-Z{n}", BUYER, n, 200))
    db.execute("INSERT INTO shop_payments(id,order_id,user_id,method,created) VALUES(?,?,?,?,0)", (n, n, BUYER, "bkash"))
    db.execute("INSERT OR REPLACE INTO shop_payment_sessions(user_id,payment_id,stage,created) VALUES(?,?,?,?)",
               (BUYER, n, stage, time.time() if created is None else created))
    return n


class PayTimeoutTest(unittest.TestCase):
    def test_fields_asked_one_by_one_with_cancel_button(self):
        n = new_order()
        bot = AsyncMock()
        m1 = msg("TXZ123ABCD")
        run(commerce.collect_payment_details(m1, bot))
        self.assertIn("দ্বিতীয় ঘর", m1.answer.await_args.args[0])
        self.assertIsNotNone(m1.answer.await_args.kwargs["reply_markup"])
        m2 = msg("01712345678")
        run(commerce.collect_payment_details(m2, bot))
        self.assertIn("তৃতীয় ঘর", m2.answer.await_args.args[0])
        self.assertIsNotNone(m2.answer.await_args.kwargs["reply_markup"])
        m3 = msg("200")
        run(commerce.collect_payment_details(m3, bot))
        self.assertIn("তথ্য জমা হয়েছে", m3.answer.await_args.args[0])
        self.assertIsNone(db.execute("SELECT 1 FROM shop_payment_sessions WHERE user_id=?", (BUYER,)).fetchone())

    def test_user_cancel_button_cancels_order_and_frees_chat(self):
        n = new_order()
        run(commerce.collect_payment_details(msg("TXCANCEL01"), AsyncMock()))
        q = SimpleNamespace(data=f"paycancel:{n}", from_user=SimpleNamespace(id=BUYER),
                            answer=AsyncMock(), message=SimpleNamespace(answer=AsyncMock(), edit_reply_markup=AsyncMock()))
        run(pay_timeout.cancel_by_user(q))
        self.assertEqual(db.execute("SELECT status FROM shop_orders WHERE id=?", (n,)).fetchone()[0], "Cancelled")
        self.assertEqual(db.execute("SELECT status,transaction_id FROM shop_payments WHERE id=?", (n,)).fetchone(),
                         ("Cancelled", None))
        self.assertIsNone(db.execute("SELECT 1 FROM shop_payment_sessions WHERE user_id=?", (BUYER,)).fetchone())
        self.assertIn("বাতিল", q.message.answer.await_args.args[0])

    def test_other_user_cannot_cancel(self):
        n = new_order()
        q = SimpleNamespace(data=f"paycancel:{n}", from_user=SimpleNamespace(id=12345), answer=AsyncMock(),
                            message=SimpleNamespace(answer=AsyncMock(), edit_reply_markup=AsyncMock()))
        run(pay_timeout.cancel_by_user(q))
        self.assertEqual(db.execute("SELECT status FROM shop_orders WHERE id=?", (n,)).fetchone()[0], "Pending")

    def test_timeout_cancels_only_stale_sessions(self):
        stale = new_order(created=time.time() - 3600)
        found = pay_timeout.expired_sessions(time.time(), 10)
        self.assertIn((BUYER, stale), [tuple(r) for r in found])
        fresh = new_order(created=time.time())
        found = [tuple(r) for r in pay_timeout.expired_sessions(time.time(), 10)]
        self.assertNotIn((BUYER, fresh), found)
        self.assertEqual(pay_timeout.expired_sessions(time.time(), 0), [])  # ০ = বন্ধ

    def test_background_cancels_notifies_and_unblocks_chat(self):
        n = new_order(created=time.time() - 3600)
        bot = AsyncMock()

        async def one_round():
            task = asyncio.create_task(pay_timeout.background(bot))
            await asyncio.sleep(0.1)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        run(one_round())
        self.assertEqual(db.execute("SELECT status FROM shop_orders WHERE id=?", (n,)).fetchone()[0], "Cancelled")
        self.assertIn("সময় শেষ", bot.send_message.await_args.args[1])
        self.assertIsNone(db.execute("SELECT 1 FROM shop_payment_sessions WHERE user_id=?", (BUYER,)).fetchone())

    def test_admin_can_change_time(self):
        cmd = SimpleNamespace(args="25")
        m = SimpleNamespace(from_user=SimpleNamespace(id=1), answer=AsyncMock())
        run(pay_timeout.set_timeout(m, cmd))
        self.assertEqual(pay_timeout.timeout_minutes(), 25)
        run(pay_timeout.set_timeout(m, SimpleNamespace(args="0")))
        self.assertEqual(pay_timeout.timeout_minutes(), 0)
        run(pay_timeout.set_timeout(m, SimpleNamespace(args="abc")))
        self.assertEqual(pay_timeout.timeout_minutes(), 0)
        run(pay_timeout.set_timeout(m, SimpleNamespace(args="10")))


if __name__ == "__main__":
    unittest.main()
