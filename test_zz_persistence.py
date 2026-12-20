"""নতুন করে চালুতে ডাটা ফেরত (পিন করা ব্যাকআপ), শেষ ব্যাকআপ পিন, আর "সব ডাটা মুছুন"।"""
import testsupport  # noqa: F401
import asyncio
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import autorestore
import datawipe
import shop_extra
from config import config


def make_backup(path, with_data=True, ours=True):
    conn = sqlite3.connect(path)
    if ours:
        conn.execute("CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT)")
        conn.execute("CREATE TABLE users(user_id INTEGER PRIMARY KEY)")
        if with_data:
            conn.execute("INSERT INTO settings VALUES('gemini_key','SECRET')")
            conn.execute("INSERT INTO users VALUES(5)")
    else:
        conn.execute("CREATE TABLE other(x)")
    conn.commit()
    conn.close()


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class AutoRestoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.db_path = str(self.dir / "data" / "bot.db")
        self.backup = self.dir / "b.db"
        make_backup(self.backup)
        self.env = patch.dict(os.environ, {"DB_PATH": self.db_path, "BOT_TOKEN": "1:abc", "ADMIN_ID": "111"})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def _patches(self, pinned=True, blob=None):
        blob = self.backup.read_bytes() if blob is None else blob

        def fake_api(token, method, params):
            if method == "getChat":
                return {"pinned_message": {"date": 1, "document": {"file_id": "F"}}} if pinned else {}
            return {"file_path": "docs/x.db"}
        return patch.object(autorestore, "_api", fake_api), patch("urllib.request.urlopen",
                                                                 lambda *a, **k: FakeResp(blob))

    def test_fresh_start_restores_everything_including_ai_key(self):
        a, b = self._patches()
        with a, b:
            self.assertTrue(autorestore.run())
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='gemini_key'").fetchone()[0], "SECRET")
        conn.close()

    def test_existing_data_is_never_overwritten(self):
        os.makedirs(os.path.dirname(self.db_path))
        make_backup(self.db_path)
        conn = sqlite3.connect(self.db_path)
        conn.execute("UPDATE settings SET value='MINE' WHERE key='gemini_key'")
        conn.commit()
        conn.close()
        a, b = self._patches()
        with a, b:
            self.assertFalse(autorestore.run())
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT value FROM settings WHERE key='gemini_key'").fetchone()[0], "MINE")
        conn.close()

    def test_no_pinned_backup_or_foreign_file_changes_nothing(self):
        a, b = self._patches(pinned=False)
        with a, b:
            self.assertFalse(autorestore.run())
        a, b = self._patches(blob=b"not a database")
        with a, b:
            self.assertFalse(autorestore.run())
        self.assertFalse(os.path.exists(self.db_path))
        other = self.dir / "o.db"
        make_backup(other, ours=False)
        a, b = self._patches(blob=other.read_bytes())
        with a, b:
            self.assertFalse(autorestore.run())
        self.assertFalse(os.path.exists(self.db_path))

    def test_cleared_marker_blocks_restore_until_real_data_exists(self):
        os.makedirs(os.path.dirname(self.db_path))
        Path(autorestore.marker_path(self.db_path)).write_text("cleared")
        a, b = self._patches()
        with a, b:
            self.assertFalse(autorestore.run())
        self.assertFalse(os.path.exists(self.db_path))

    def test_can_be_switched_off(self):
        a, b = self._patches()
        with a, b, patch.dict(os.environ, {"AUTO_RESTORE": "0"}):
            self.assertFalse(autorestore.run())

    def test_real_data_ignores_internal_keys(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE settings(key TEXT, value TEXT)")
        conn.execute("INSERT INTO settings VALUES('last_backup','1'),('pinned_backup_msg','9')")
        self.assertEqual(autorestore.real_data_count(lambda sql: conn.execute(sql).fetchone()[0]), 0)
        conn.execute("INSERT INTO settings VALUES('gemini_key','k')")
        self.assertEqual(autorestore.real_data_count(lambda sql: conn.execute(sql).fetchone()[0]), 1)


class PinTest(unittest.TestCase):
    def test_pin_new_and_unpin_old_only_when_real_data(self):
        bot = AsyncMock()
        with patch.object(autorestore, "real_data_count", lambda scalar: 3), \
                patch.object(shop_extra, "get_setting", lambda k, d=None: "50"), \
                patch.object(shop_extra, "set_setting") as saved:
            asyncio.run(shop_extra._pin_backup(bot, 77))
        bot.pin_chat_message.assert_awaited_once()
        self.assertEqual(bot.pin_chat_message.await_args.args[1], 77)
        saved.assert_called_with("pinned_backup_msg", "77")
        self.assertEqual(bot.unpin_chat_message.await_args.args[1], 50)

    def test_empty_database_is_never_pinned(self):
        bot = AsyncMock()
        with patch.object(autorestore, "real_data_count", lambda scalar: 0):
            asyncio.run(shop_extra._pin_backup(bot, 77))
        bot.pin_chat_message.assert_not_awaited()


class WipeTest(unittest.TestCase):
    def test_wipe_files_removes_db_and_local_backups_and_sets_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbf = Path(tmp) / "bot.db"
            dbf.write_text("x")
            Path(str(dbf) + "-wal").write_text("x")
            backups = Path(tmp) / "backups"
            backups.mkdir()
            (backups / "maxbot-backup-1.db").write_text("x")
            (backups / "keep.txt").write_text("x")
            datawipe.wipe_files(str(dbf), backups)
            self.assertFalse(dbf.exists() or Path(str(dbf) + "-wal").exists())
            self.assertFalse((backups / "maxbot-backup-1.db").exists())
            self.assertTrue((backups / "keep.txt").exists())
            self.assertTrue(Path(autorestore.marker_path(str(dbf))).exists())

    def test_two_step_confirmation_then_wipe_unpins_and_restarts(self):
        bot = AsyncMock()

        def q(step):
            return SimpleNamespace(data=f"wipe:{step}", answer=AsyncMock(),
                                   message=SimpleNamespace(edit_text=AsyncMock(), answer=AsyncMock()))
        no = q("no")
        asyncio.run(datawipe.wipe_steps(no, bot))
        self.assertIn("মোছা হয়নি", no.message.edit_text.await_args.args[0])
        one = q("1")
        asyncio.run(datawipe.wipe_steps(one, bot))
        self.assertIn("শেষবার", one.message.edit_text.await_args.args[0])
        bot.unpin_all_chat_messages.assert_not_awaited()
        go = q("go")
        with patch.object(datawipe, "wipe_files", MagicMock(return_value=3)) as wiped, \
                patch.object(datawipe, "_restart") as restart, patch("asyncio.sleep", AsyncMock()):
            asyncio.run(datawipe.wipe_steps(go, bot))
        wiped.assert_called_once()
        bot.unpin_all_chat_messages.assert_awaited_once_with(config.admin_id)
        restart.assert_called_once()

    def test_first_prompt_has_confirm_button(self):
        m = SimpleNamespace(from_user=SimpleNamespace(id=config.admin_id), answer=AsyncMock())
        asyncio.run(datawipe.ask_clear(m))
        kb = m.answer.await_args.kwargs["reply_markup"]
        self.assertEqual(kb.inline_keyboard[0][0].callback_data, "wipe:1")


if __name__ == "__main__":
    unittest.main()
