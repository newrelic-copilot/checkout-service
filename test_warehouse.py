import unittest
from unittest.mock import patch

with patch("newrelic.agent.initialize"):
    import app as app_module
    from app import catalog_availability, process_inventory


class WarehouseLookupTests(unittest.TestCase):
    @patch("app.time.sleep")
    def test_checkout_asks_the_warehouse_about_the_ordered_product_only(self, _sleep):
        with patch.object(app_module, "fetch_warehouse_stock", return_value=50) as fetch:
            process_inventory("item-001", 1)
        fetch.assert_called_once_with("item-001")

    @patch("app.time.sleep")
    def test_catalog_availability_does_not_call_the_warehouse(self, _sleep):
        with patch.object(app_module, "fetch_warehouse_stock") as fetch:
            availability = catalog_availability()
        fetch.assert_not_called()
        self.assertEqual(set(availability), set(app_module.PRODUCTS))
        self.assertTrue(all(availability.values()))

    @patch("app.time.sleep")
    def test_catalog_availability_reflects_local_stock(self, _sleep):
        with patch.dict(app_module.PRODUCTS["item-002"], {"stock": 0}):
            self.assertFalse(catalog_availability()["item-002"])

    @patch("app.time.sleep")
    def test_unknown_product_is_rejected_without_a_warehouse_call(self, _sleep):
        with patch.object(app_module, "fetch_warehouse_stock") as fetch:
            with self.assertRaises(KeyError):
                process_inventory("item-999", 1)
        fetch.assert_not_called()


if __name__ == "__main__":
    unittest.main()
