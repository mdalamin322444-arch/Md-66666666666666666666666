import os as _os; _os.environ.setdefault("DB_PATH", ":memory:")  # আসল bot.db ছোঁয়া চলবে না
"""প্যাকেজ সম্পূর্ণ কি না: প্রয়োজনীয় ফাইল, মডিউল ও import যাচাই।"""
import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parent
REQUIRED = (".env.example", ".gitignore", ".dockerignore", "Dockerfile", "docker-compose.yml",
            "render.yaml", "requirements.txt", "start.sh", "start.bat", "main.py", "config.py", "db.py", "zip_ai.py",
            "product_info.txt", "banned_words.txt", "faq.json", "DOCS_ALL_BN.md", "START_HERE.txt", "run_tests.py", "test_menu_complete.py", "test_buttons.py")


class PackageTests(unittest.TestCase):
    def test_no_live_database_or_secrets_shipped(self):
        for bad in (".env", "bot.db", "bot.db-journal"):
            self.assertFalse((ROOT / bad).exists(), f"{bad} ZIP-এ থাকা চলবে না")

    def test_required_files_exist(self):
        missing = [f for f in REQUIRED if not (ROOT / f).is_file()]
        self.assertEqual(missing, [])

    def test_modules_list_has_no_duplicates_and_routers_attach(self):
        """একই মডিউল দুইবার থাকলে aiogram RuntimeError দিয়ে বট চালুই হয় না।"""
        import importlib
        from aiogram import Dispatcher
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        names = re.findall(r'"(\w+)"', re.search(r"MODULES = \((.*?)\)", src, re.S).group(1))
        self.assertEqual(len(names), len(set(names)), "MODULES-এ ডুপ্লিকেট আছে")
        dp = Dispatcher()
        for name in names:
            dp.include_router(importlib.import_module(name).router)

    def test_commands_apply_runs_on_startup(self):
        """commands.apply-এ NameError থাকলে বট চালুর পরপরই বন্ধ হয়ে যায়।"""
        import asyncio
        import commands

        class FakeBot:
            def __init__(self):
                self.calls = []

            async def set_my_commands(self, cmds, scope=None):
                self.calls.append((len(cmds), scope))

        bot = FakeBot()
        asyncio.run(commands.apply(bot))
        self.assertGreaterEqual(len(bot.calls), 2)  # সাধারণ + অন্তত একজন অ্যাডমিন

    def test_no_undefined_names_in_modules(self):
        import subprocess, sys
        r = subprocess.run([sys.executable, "-m", "pyflakes", *map(str, ROOT.glob("*.py"))],
                           capture_output=True, text=True)
        if "No module named pyflakes" in r.stderr:
            self.skipTest("pyflakes নেই")
        bad = [l for l in r.stdout.splitlines() if "undefined name" in l]
        self.assertEqual(bad, [])

    def test_catch_all_agent_handler_skips_when_not_waiting(self):
        """অপেক্ষায় না থাকলে হ্যান্ডলারকে SkipHandler দিতে হবে; নইলে অ্যাডমিনের /start, /panel চুপচাপ খেয়ে ফেলে।"""
        import asyncio
        from types import SimpleNamespace
        from aiogram.dispatcher.event.bases import SkipHandler
        import ai_agent_settings as m
        from admins import ADMIN_IDS
        uid = next(iter(ADMIN_IDS))
        msg = SimpleNamespace(from_user=SimpleNamespace(id=uid), chat=SimpleNamespace(type="private"), text="/start")
        m._waiting.pop(uid, None)
        with self.assertRaises(SkipHandler):
            asyncio.run(m.receive_agent_instruction(msg))

    def test_full_startup_reaches_polling_with_fake_telegram(self):
        """নকল Telegram দিয়ে main() শুরু থেকে পোলিং পর্যন্ত চালায় (যেমন commands.apply-এর NameError এখানে ধরা পড়ে)।"""
        import subprocess, sys, tempfile, textwrap, os
        code = textwrap.dedent("""
            import asyncio, time
            from aiogram.client.session.aiohttp import AiohttpSession
            from aiogram.types import User, Message, Chat
            async def fake(self, bot, method, timeout=None):
                n = type(method).__name__
                if n == "GetMe":
                    return User(id=1, is_bot=True, first_name="b", username="maxbot", can_read_all_group_messages=True)
                if n == "GetUpdates":
                    await asyncio.sleep(0.3); return []
                if n in ("SendMessage", "SendDocument", "EditMessageText"):
                    return Message(message_id=1, date=int(time.time()), chat=Chat(id=1, type="private"), text="x")
                if n == "GetChatMember":
                    raise RuntimeError("no member")
                return True
            AiohttpSession.make_request = fake
            import main
            async def go():
                try:
                    await asyncio.wait_for(main.main(), 8)
                except asyncio.TimeoutError:
                    print("STARTUP_OK")
            asyncio.run(go())
        """)
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, DB_PATH=os.path.join(tmp, "t.db"), BOT_TOKEN="123456:ABCdefGhIJKlmNoPQRsTUVwxyZ",
                       ADMIN_ID="111", PORT="0", PYTHONPATH=str(ROOT), AUTO_RESTORE="0")
            r = subprocess.run([sys.executable, "-c", code], cwd=tmp, env=env, capture_output=True, text=True,
                               encoding="utf-8", timeout=60)
        self.assertIn("STARTUP_OK", r.stdout, r.stderr[-1500:])

    def test_no_function_local_import_shadows_module_level_name(self):
        """ফাংশনের ভেতরে এমন import থাকা চলবে না যা মডিউল-লেভেলের নাম ঢেকে দেয়: অন্য শাখায় সেই নাম ব্যবহার হলে UnboundLocalError হয়।"""
        problems = []
        for path in sorted(ROOT.glob("*.py")):
            if path.name.startswith("test_"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            top = set()
            for n in tree.body:
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    top.update((a.asname or a.name).split(".")[0] for a in n.names)
                elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    top.add(n.name)
            for fn in ast.walk(tree):
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                stack = list(fn.body)
                while stack:
                    n = stack.pop()
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                        continue
                    if isinstance(n, (ast.Import, ast.ImportFrom)):
                        for a in n.names:
                            nm = (a.asname or a.name).split(".")[0]
                            if nm in top:
                                problems.append(f"{path.name}:{n.lineno} {fn.name}() -> {nm}")
                    stack.extend(ast.iter_child_nodes(n))
        self.assertEqual(problems, [])

    def test_every_registered_module_exists_with_router(self):
        src = (ROOT / "main.py").read_text(encoding="utf-8")
        names = re.findall(r'"(\w+)"', re.search(r"MODULES = \((.*?)\)", src, re.S).group(1))
        self.assertIn("promo", names)
        for name in names:
            path = ROOT / f"{name}.py"
            self.assertTrue(path.is_file(), name)
            self.assertIn("router = Router()", path.read_text(encoding="utf-8"), name)

    def test_all_local_imports_resolve(self):
        local = {p.stem for p in ROOT.glob("*.py")}
        for path in ROOT.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                        else [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
                for mod in mods:
                    top = mod.split(".")[0]
                    if top in {p.stem for p in ROOT.glob("*.py")} or top in local:
                        self.assertIn(top, local, f"{path.name}: {mod}")
        # প্রতিটি from-import করা নাম আসলেই আছে কি
        for path in ROOT.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.module in local:
                    target = ast.parse((ROOT / f"{node.module}.py").read_text(encoding="utf-8"))
                    defined = {n.id for t in ast.walk(target) if isinstance(t, (ast.Assign, ast.AnnAssign))
                               for n in ast.walk(t) if isinstance(n, ast.Name)}
                    defined |= {t.name for t in ast.walk(target)
                                if isinstance(t, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
                    defined |= {a.asname or a.name.split(".")[0] for t in ast.walk(target)
                                if isinstance(t, (ast.Import, ast.ImportFrom)) for a in t.names}
                    for alias in node.names:
                        self.assertIn(alias.name, defined, f"{path.name}: {node.module}.{alias.name}")

    def test_requirements_cover_third_party_imports(self):
        reqs = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        for pkg in ("aiogram", "aiohttp", "python-dotenv", "tzdata", "pyzipper"):
            self.assertIn(pkg, reqs)

    def test_env_files_have_new_settings_and_no_secrets(self):
        for name in (".env.example",):
            text = (ROOT / name).read_text(encoding="utf-8")
            for key in ("BOT_TOKEN=", "GROUP_ID=", "PROMO_MINUTES=", "GEMINI_API_KEY="):
                self.assertIn(key, text, f"{name}: {key}")
            self.assertRegex(text, r"(?m)^BOT_TOKEN=$")
            self.assertRegex(text, r"(?m)^GEMINI_API_KEY=$")

    def test_docker_copies_everything(self):
        self.assertIn("COPY . .", (ROOT / "Dockerfile").read_text(encoding="utf-8"))

    def test_settings_have_runtime_controls_for_new_features(self):
        text = (ROOT / "botset.py").read_text(encoding="utf-8")
        for key in ("group", "channel", "whatsapp", "buttons", "backup"):
            self.assertIn(f'("{key}",', text)
        for key in ("channel_id", "whatsapp_button_label", "post_button_text", "post_button_url",
                    "post_target", "backup_retention_days", "backup_on", "backup_dir"):
            self.assertIn(f'Setting("{key}"', text)

    def test_album_preview_approval_and_scheduling_are_wired(self):
        text = (ROOT / "publisher.py").read_text(encoding="utf-8")
        for token in ("collect_album", "album_approval", "save_album_caption", "save_album_schedule",
                      "send_media_group", "alb:publish:both", "album_queue"):
            self.assertIn(token, text)
        schema = (ROOT / "db.py").read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE IF NOT EXISTS album_queue", schema)

    def test_ai_styled_auto_caption_is_wired_for_blank_media_and_albums(self):
        brain = (ROOT / "ai_brain.py").read_text(encoding="utf-8")
        publisher = (ROOT / "publisher.py").read_text(encoding="utf-8")
        self.assertIn("async def generate_post_caption", brain)
        self.assertIn("স্টাইলিশ", brain)
        self.assertIn("দাম, ছাড়, ফ্রি, অফার", brain)
        self.assertIn("await generate_post_caption(\"একটি ছবি/ভিডিওর অ্যালবাম\")", publisher)
        self.assertIn("if kind == \"media\" and not body.strip()", publisher)

    def test_ninety_day_backup_retention_is_implemented(self):
        text = (ROOT / "shop_extra.py").read_text(encoding="utf-8")
        self.assertIn("def prune_backups", text)
        self.assertIn("backup_retention_days", text)
        self.assertIn("maxbot-backup-*.db", text)

    def test_live_env_file_is_not_in_release_package(self):
        self.assertFalse((ROOT / ".env").exists(), "live credentials must not be packaged")


if __name__ == "__main__":
    unittest.main()
