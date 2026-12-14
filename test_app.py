import unittest
from unittest.mock import patch

with patch("newrelic.agent.initialize"):
    from app import (app, calculate_discount, fraud_score, screen_for_fraud, apply_loyalty_discount,
                     ORDER_COUNTS)


class CheckoutTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()

    def test_calculate_discount(self):
        for coupon, expected in (
            ("SAVE10", 90.0),
            ("SAVE20", 80.0),
            ("HALFOFF", 50.0),
            ("UNKNOWN", 100.0),
            ("", 100.0),
        ):
            with self.subTest(coupon=coupon):
                self.assertAlmostEqual(calculate_discount(100.0, coupon), expected)

    def test_checkout_coupon_totals(self):
        with app.test_client() as client:
            for coupon, expected in (
                ("SAVE10", 143.98),
                ("SAVE20", 127.98),
                ("HALFOFF", 79.99),
                ("UNKNOWN", 159.98),
                ("", 159.98),
            ):
                with self.subTest(coupon=coupon):
                    response = client.post("/checkout", json={
                        "product_id": "item-003",
                        "quantity": 2,
                        "coupon_code": coupon,
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.get_json()["status"], "success")
                    self.assertEqual(response.get_json()["total"], expected)

    def test_invalid_payment_with_coupon_remains_client_error(self):
        with app.test_client() as client:
            response = client.post("/checkout", json={
                "coupon_code": "SAVE10",
                "card_number": "123",
            })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.get_json()["message"], "Invalid card number")

    @patch("app.time.sleep")
    def test_checkout_bulk_discount_totals(self, mock_sleep):
        for quantity, bulk_rate in (
            (2, 0.0),
            (3, 0.0),
            (4, 0.0),
            (5, 0.05),
            (6, 0.0),
            (9, 0.0),
            (10, 0.10),
            (11, 0.0),
        ):
            for coupon, coupon_rate in (("", 0.0), ("SAVE20", 0.20)):
                with self.subTest(quantity=quantity, coupon=coupon):
                    response = self.client.post("/checkout", json={
                        "product_id": "item-003",
                        "quantity": quantity,
                        "coupon_code": coupon,
                    })

                    self.assertEqual(response.status_code, 200)
                    result = response.get_json()
                    self.assertEqual(result["status"], "success")
                    self.assertEqual(
                        result["total"],
                        round(79.99 * quantity * (1 - coupon_rate) * (1 - bulk_rate), 2),
                    )

    def test_checkout_handles_inventory_tuple(self):
        for quantity in (1, 40, 41, 50):
            with self.subTest(quantity=quantity):
                response = self.client.post("/checkout", json={
                    "product_id": "item-001",
                    "quantity": quantity,
                })

                self.assertEqual(response.status_code, 200)
                result = response.get_json()
                self.assertEqual(result["status"], "success")
                self.assertEqual(result["product"], "Laptop")
                self.assertEqual(result["quantity"], quantity)
                self.assertEqual(result["total"], round(999.99 * quantity, 2))
                self.assertRegex(result["order_id"], r"^ORD-\d{5}$")

    def test_checkout_preserves_validation_errors(self):
        for payload, message in (
            ({"product_id": "missing"}, "Product missing not found"),
            ({"quantity": 51}, "Insufficient stock for item-001"),
            ({"card_number": "123"}, "Invalid card number"),
            ({"quantity": 0}, "Amount must be positive"),
        ):
            with self.subTest(payload=payload):
                response = self.client.post("/checkout", json=payload)

                self.assertEqual(response.status_code, 400)
                result = response.get_json()
                self.assertEqual(result["status"], "error")
                self.assertIn(message, result["message"])


class FraudScreeningTests(unittest.TestCase):
    @patch("app.time.sleep")
    def test_ordinary_orders_score_zero(self, _sleep):
        self.assertEqual(fraud_score("4111111111111111", 1, ""), 0.0)
        self.assertEqual(fraud_score("4111111111111111", 3, "SAVE10"), 0.0)

    @patch("app.time.sleep")
    def test_large_order_or_deep_coupon_alone_is_allowed(self, _sleep):
        self.assertEqual(fraud_score("4111111111111111", 6, ""), 0.5)
        self.assertEqual(fraud_score("4111111111111111", 1, "SAVE20"), 0.5)
        screen_for_fraud("4111111111111111", 6, "")
        screen_for_fraud("4111111111111111", 1, "SAVE20")

    @patch("app.time.sleep")
    def test_large_order_with_deep_coupon_is_rejected(self, _sleep):
        with self.assertRaises(ValueError) as caught:
            screen_for_fraud("4111111111111111", 6, "SAVE20")
        self.assertEqual(str(caught.exception), "Order flagged by fraud screening")

    @patch("app.time.sleep")
    def test_every_order_pays_the_scoring_round_trip(self, sleep):
        fraud_score("4111111111111111", 1, "")
        sleep.assert_called_once_with(1.5)


class LoyaltyDiscountTests(unittest.TestCase):
    def setUp(self):
        ORDER_COUNTS.clear()

    @patch("app.time.sleep")
    def test_new_customer_pays_full_price(self, _sleep):
        ORDER_COUNTS["4111111111111111"] = 9
        self.assertAlmostEqual(apply_loyalty_discount(100.0, "4111111111111111"), 100.0)

    @patch("app.time.sleep")
    def test_repeat_customer_gets_two_percent_off(self, _sleep):
        ORDER_COUNTS["4111111111111111"] = 10
        self.assertAlmostEqual(apply_loyalty_discount(100.0, "4111111111111111"), 98.0)

    @patch("app.time.sleep")
    def test_every_order_pays_the_loyalty_round_trip(self, sleep):
        apply_loyalty_discount(100.0, "4111111111111111")
        sleep.assert_called_once_with(1.5)


if __name__ == "__main__":
    unittest.main()
