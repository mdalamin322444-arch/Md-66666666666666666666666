import os
os.environ.setdefault("DB_PATH", ":memory:")
import unittest
import testsupport  # noqa
from config import config
from admins import (add_admin, remove_admin, has_section_permission,
                    set_section_permission, permission_overrides)

class PermissionSystemTests(unittest.TestCase):
    uid = 987654321
    def tearDown(self):
        remove_admin(self.uid)
    def test_owner_has_all_permissions(self):
        self.assertTrue(has_section_permission(config.admin_id, "admins"))
        self.assertTrue(has_section_permission(config.admin_id, "backup"))
    def test_admin_default_access_and_owner_only_sections(self):
        add_admin(self.uid, config.admin_id)
        self.assertTrue(has_section_permission(self.uid, "shop"))
        self.assertTrue(has_section_permission(self.uid, "ai"))
        self.assertFalse(has_section_permission(self.uid, "admins"))
        self.assertFalse(has_section_permission(self.uid, "backup"))
        self.assertFalse(has_section_permission(self.uid, "pay"))
    def test_owner_can_narrow_and_restore_admin_section_access(self):
        add_admin(self.uid, config.admin_id)
        self.assertTrue(set_section_permission(self.uid, "shop", False, config.admin_id))
        self.assertFalse(has_section_permission(self.uid, "shop"))
        self.assertTrue(set_section_permission(self.uid, "shop", True, config.admin_id))
        self.assertTrue(has_section_permission(self.uid, "shop"))
        self.assertEqual(permission_overrides(self.uid)["shop"], True)
    def test_admin_cannot_grant_permissions_or_enable_owner_sections(self):
        add_admin(self.uid, config.admin_id)
        self.assertFalse(set_section_permission(self.uid, "shop", False, self.uid))
        self.assertFalse(set_section_permission(self.uid, "backup", True, config.admin_id))

if __name__ == "__main__":
    unittest.main()
