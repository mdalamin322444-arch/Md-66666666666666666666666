import os
os.environ.setdefault('BOT_TOKEN', '123456:TEST_TOKEN_FOR_UNIT_TESTS')
os.environ.setdefault('ADMIN_ID', '123456789')
os.environ['DB_PATH'] = ':memory:'

import unittest
import premium_features
from db import db

class PremiumFeatureSchemaTests(unittest.TestCase):
    def test_additive_tables_exist(self):
        for table in ('shop_wishlist','shop_abandoned_notices','shop_affiliate_earnings','shop_campaigns'):
            self.assertIsNotNone(db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone())

    def test_wishlist_unique_per_user_product(self):
        db.execute("INSERT OR IGNORE INTO shop_wishlist(user_id,product_id,created) VALUES(?,?,?)", (777, 9, 1))
        db.execute("INSERT OR IGNORE INTO shop_wishlist(user_id,product_id,created) VALUES(?,?,?)", (777, 9, 2))
        self.assertEqual(db.execute("SELECT COUNT(*) FROM shop_wishlist WHERE user_id=? AND product_id=?", (777,9)).fetchone()[0], 1)

    def test_campaign_cost_persists(self):
        db.execute("INSERT INTO shop_campaigns(name,cost,created) VALUES(?,?,?)", ('test-campaign', 50, 1))
        self.assertEqual(db.execute("SELECT cost FROM shop_campaigns WHERE name=?", ('test-campaign',)).fetchone()[0], 50)

if __name__ == '__main__': unittest.main()
