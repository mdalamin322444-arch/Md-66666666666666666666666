import os
os.environ.setdefault("DB_PATH", ":memory:")
import unittest
from unittest.mock import patch
from db import get_setting, set_setting
import ai_agents

class AdvancedAgentTests(unittest.TestCase):
    def setUp(self):
        self.keys = ["agent_supervisor", "agent_business", "agent_marketing",
                     "ai_agent_instruction_business", "ai_agent_instruction_sales"]
        self.old = {k: get_setting(k) for k in self.keys}

    def tearDown(self):
        from db import db
        for k, v in self.old.items():
            if v is None:
                db.execute("DELETE FROM settings WHERE key=?", (k,))
            else:
                set_setting(k, v)

    def test_business_has_dedicated_playbook(self):
        with patch.object(ai_agents, "enabled_agents", return_value=[a for a in ai_agents.AGENTS if a[0] in ("business", "main", "supervisor")]):
            text = ai_agents.system_instruction("আমার ব্যবসার লাভ ও খরচ বিশ্লেষণ করো")
        self.assertIn("Business Manager", text)
        self.assertIn("লাভ = আয় - খরচ", text)

    def test_multi_domain_routes_to_supervisor(self):
        with patch.object(ai_agents, "enabled_agents", return_value=list(ai_agents.AGENTS)):
            chosen = ai_agents.select_agent("ব্যবসার মার্কেটিং ও বিক্রি কীভাবে বাড়াব")
        self.assertEqual(chosen[0], "supervisor")

    def test_custom_agent_instruction_is_injected(self):
        set_setting("ai_agent_instruction_sales", "সবসময় সংক্ষিপ্ত বিক্রির স্ক্রিপ্ট দেবে")
        with patch.object(ai_agents, "enabled_agents", return_value=[a for a in ai_agents.AGENTS if a[0] in ("sales", "main")]):
            text = ai_agents.system_instruction("দাম কত")
        self.assertIn("সংক্ষিপ্ত বিক্রির স্ক্রিপ্ট", text)

if __name__ == "__main__":
    unittest.main()
