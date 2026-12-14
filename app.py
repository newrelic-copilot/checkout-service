import newrelic.agent
newrelic.agent.initialize('newrelic.ini')

import math
import random
import time
from flask import Flask, request, jsonify

app = Flask(__name__)

PRODUCTS = {
    "item-001": {"name": "Laptop", "price": 999.99, "stock": 50},
    "item-002": {"name": "Phone", "price": 499.99, "stock": 100},
    "item-003": {"name": "Headphones", "price": 79.99, "stock": 200},
    "item-004": {"name": "Tablet", "price": 349.99, "stock": 75},
}


def normalize_coupon_code(coupon_code):
    """Make coupon codes case- and whitespace-insensitive ("  save10 " -> "SAVE10")."""
    return coupon_code.strip().upper()


def calculate_discount(price, coupon_code):
    """Apply discount based on coupon code."""
    discounts = {
        "SAVE10": 0.10,
        "SAVE20": 0.20,
        "HALFOFF": 0.50,
    }
    rate = discounts.get(coupon_code, 0.0)
    discounted = price * (1 - rate)
    if rate > 0:
        max_discount = MAX_COUPON_DISCOUNT[coupon_code]
        discounted = max(discounted, price - max_discount)
    return discounted


def apply_bulk_discount(total, quantity):
    """Give a volume discount on larger orders."""
    if quantity < BULK_MIN_QUANTITY:
        return total
    rate = BULK_TIER_DISCOUNTS.get(quantity, 0.0)
    return total * (1 - rate)


def add_handling_fee(total, product_id, quantity):
    """Add the per-unit handling fee charged for packing and carrying the product."""
    return total + HANDLING_FEES.get(product_id) * quantity


def add_sales_tax(total, region):
    """Add sales tax for the destination region."""
    rate = TAX_RATES.get(region, 0.0)
    return total * (1 + rate)


def add_shipping_fee(total, region):
    """Add the flat shipping fee for the destination region."""
    return total + SHIPPING_RATES.get(region)


def enforce_order_limit(product_id, quantity):
    """Reject orders that exceed the per-product purchase limit."""
    limit = ORDER_LIMITS.get(product_id)
    if quantity > limit:
        raise ValueError(f"Order limit of {limit} exceeded for {product_id}")


def effective_unit_price(total, quantity):
    """Price per unit after discounts, shown to the customer on the receipt."""
    return round(total / quantity, 2)


def mask_card_number(card_number):
    """Mask all but the last four digits for display on the receipt."""
    return "**** **** **** " + card_number[-4:]


def suggest_related_product(product_id):
    """Pick a complementary product to recommend on the receipt."""
    related_id = RELATED_PRODUCTS[product_id][0]
    return PRODUCTS[related_id]["name"]


def reject_duplicate_order(card_number, product_id, quantity):
    """Reject an order identical to one this card placed recently, e.g. a double-clicked Pay button."""
    now = time.time()
    key = (card_number, product_id, quantity)
    last_seen = RECENT_ORDERS.get(key)
    if last_seen is not None and now - last_seen < DUPLICATE_ORDER_WINDOW_SECONDS:
        raise ValueError("Duplicate order detected")
    RECENT_ORDERS[key] = now


def validate_payment(card_number, amount):
    """Validate payment details."""
    if not card_number or len(str(card_number)) < 16:
        raise ValueError("Invalid card number")
    if amount <= 0:
        raise ValueError("Amount must be positive")
    return True


PAYMENT_GATEWAY_TIMEOUT_SECONDS = 0.3


class PaymentGatewayTimeout(Exception):
    """The payment gateway did not answer within the client timeout."""


@newrelic.agent.function_trace()
def charge_payment(card_number, amount):
    """Charge the card through the payment gateway."""
    gateway_latency = random.uniform(0.05, 0.4)  # gateway response time varies per call
    if gateway_latency > PAYMENT_GATEWAY_TIMEOUT_SECONDS:
        time.sleep(PAYMENT_GATEWAY_TIMEOUT_SECONDS)
        raise PaymentGatewayTimeout(
            f"Payment gateway timed out after {PAYMENT_GATEWAY_TIMEOUT_SECONDS}s"
        )
    time.sleep(gateway_latency)


DUPLICATE_ORDER_WINDOW_SECONDS = 120
RECENT_ORDERS = {}  # (card, product, quantity) -> time of the last order
MAX_PAYMENT_ATTEMPTS = 3
PAYMENT_RETRY_BACKOFF_SECONDS = 1.0  # doubles after each failed attempt


def charge_payment_with_retry(card_number, amount):
    """Charge the card, retrying with exponential backoff when the gateway times out."""
    for attempt in range(MAX_PAYMENT_ATTEMPTS):
        try:
            return charge_payment(card_number, amount)
        except PaymentGatewayTimeout:
            if attempt == MAX_PAYMENT_ATTEMPTS - 1:
                raise
            time.sleep(PAYMENT_RETRY_BACKOFF_SECONDS * 2 ** attempt)


FRAUD_SCREEN_SECONDS = 1.5  # round trip to the risk-scoring service
FRAUD_SCORE_THRESHOLD = 0.9  # scores at or above this are rejected
LARGE_ORDER_QUANTITY = 4  # units; orders this big are scored as riskier
LARGE_ORDER_RISK = 0.5
DEEP_DISCOUNT_COUPONS = {"SAVE20", "HALFOFF"}  # the biggest discounts, often abused with bulk orders
DEEP_DISCOUNT_RISK = 0.5


@newrelic.agent.function_trace()
def fraud_score(card_number, quantity, coupon_code):
    """Score how risky an order is, from 0.0 (safe) to 1.0 (almost certainly fraud).

    A large order is somewhat risky and so is a deep-discount coupon; both together
    cross the rejection threshold. The scoring service is called for every order,
    which costs a round trip.
    """
    time.sleep(FRAUD_SCREEN_SECONDS)
    score = 0.0
    if quantity >= LARGE_ORDER_QUANTITY:
        score += LARGE_ORDER_RISK
    if coupon_code in DEEP_DISCOUNT_COUPONS:
        score += DEEP_DISCOUNT_RISK
    return score


def screen_for_fraud(card_number, quantity, coupon_code):
    """Reject orders scored as high risk, before the card is charged."""
    if fraud_score(card_number, quantity, coupon_code) >= FRAUD_SCORE_THRESHOLD:
        raise ValueError("Order flagged by fraud screening")


LOYALTY_LOOKUP_SECONDS = 1.5  # round trip to the loyalty service
LOYALTY_MIN_ORDERS = 10  # orders a card needs before it earns the loyalty discount
LOYALTY_DISCOUNT = 0.02
ORDER_COUNTS = {}  # card -> orders placed so far


@newrelic.agent.function_trace()
def fetch_order_count(card_number):
    """Ask the loyalty service how many orders this card has placed."""
    time.sleep(LOYALTY_LOOKUP_SECONDS)
    return ORDER_COUNTS.get(card_number, 0)


def apply_loyalty_discount(total, card_number):
    """Give repeat customers a small discount once their card has placed enough orders."""
    if fetch_order_count(card_number) >= LOYALTY_MIN_ORDERS:
        return total * (1 - LOYALTY_DISCOUNT)
    return total


LOW_STOCK_THRESHOLD = 10
BULK_MIN_QUANTITY = 3
BULK_TIER_DISCOUNTS = {5: 0.05, 10: 0.10}  # quantity -> discount rate
ORDER_LIMITS = {"item-001": 5, "item-002": 10, "item-003": 20}  # max units per order
SHIPPING_RATES = {"US": 5.99, "CA": 9.99, "EU": 14.99}  # region -> flat fee
TAX_RATES = {"US": 8.25, "CA": 13.0, "EU": 20.0}  # region -> tax rate, in percent
HANDLING_FEES = {"item-001": 15.0, "item-002": 5.0, "item-003": 2.0}  # product -> fee per unit
RELATED_PRODUCTS = {  # product -> complementary products, best match first
    "item-001": ["item-003", "item-004"],
    "item-002": ["item-003"],
    "item-003": [],
    "item-004": ["item-001"],
}
DEFAULT_PAGE_SIZE = 2  # products per page on /products
MAX_COUPON_DISCOUNT = {"SAVE10": 50.0, "SAVE20": 100.0}  # coupon -> max amount off an order
WAREHOUSE_LOOKUP_SECONDS = 0.4  # round trip to the warehouse stock API


@newrelic.agent.function_trace()
def fetch_warehouse_stock(product_id):
    """Look up the warehouse's current stock count for a product."""
    time.sleep(WAREHOUSE_LOOKUP_SECONDS)
    return PRODUCTS[product_id]["stock"]


def sync_stock_level(product_id):
    """Reconcile one product's local stock count with the warehouse so checkout never oversells it."""
    PRODUCTS[product_id]["stock"] = fetch_warehouse_stock(product_id)


def catalog_availability():
    """Report which products are currently in stock, for the receipt's "keep shopping" widget.

    Uses the local stock counts, so it costs no warehouse round trip.
    """
    return {
        product_id: product["stock"] > 0
        for product_id, product in PRODUCTS.items()
    }


def process_inventory(product_id, quantity):
    """Check inventory and report whether the item is running low."""
    product = PRODUCTS.get(product_id)
    if not product:
        raise KeyError(f"Product {product_id} not found")
    sync_stock_level(product_id)
    if product["stock"] < quantity:
        raise ValueError(f"Insufficient stock for {product_id}")
    low_stock = product["stock"] - quantity < LOW_STOCK_THRESHOLD
    return product, low_stock


@app.route("/health")
def health():
    return jsonify({"status": "ok"}), 200


@app.route("/checkout", methods=["POST"])
@newrelic.agent.background_task()
def checkout():
    data = request.get_json(force=True)

    product_id = data.get("product_id", "item-001")
    quantity = int(data.get("quantity", 1))
    coupon_code = data.get("coupon_code", "")
    card_number = data.get("card_number", "4111111111111111")
    region = data.get("region", "US")

    newrelic.agent.add_custom_attribute("product_id", product_id)
    newrelic.agent.add_custom_attribute("quantity", quantity)
    newrelic.agent.add_custom_attribute("coupon_code", coupon_code)
    newrelic.agent.add_custom_attribute("region", region)

    try:
        coupon_code = normalize_coupon_code(coupon_code)
        enforce_order_limit(product_id, quantity)
        product, low_stock = process_inventory(product_id, quantity)

        unit_price = product["price"]
        total = unit_price * quantity

        if coupon_code:
            total = calculate_discount(total, coupon_code)

        total = apply_bulk_discount(total, quantity)
        total = apply_loyalty_discount(total, card_number)
        total = add_handling_fee(total, product_id, quantity)
        total = add_shipping_fee(total, region)
        total = add_sales_tax(total, region)
        unit_price_paid = effective_unit_price(total, quantity)
        newrelic.agent.add_custom_attribute("effective_unit_price", unit_price_paid)

        validate_payment(card_number, total)
        reject_duplicate_order(card_number, product_id, quantity)
        screen_for_fraud(card_number, quantity, coupon_code)
        charge_payment_with_retry(card_number, total)
        ORDER_COUNTS[card_number] = ORDER_COUNTS.get(card_number, 0) + 1

        order_id = f"ORD-{random.randint(10000, 99999)}"

        newrelic.agent.record_custom_event("CheckoutCompleted", {
            "order_id": order_id,
            "product_id": product_id,
            "quantity": quantity,
            "total": round(total, 2),
            "coupon_code": coupon_code or "none",
        })

        newrelic.agent.add_custom_attribute("order_id", order_id)
        newrelic.agent.add_custom_attribute("order_total", round(total, 2))

        return jsonify({
            "status": "success",
            "order_id": order_id,
            "product": product["name"],
            "quantity": quantity,
            "unit_price_paid": unit_price_paid,
            "card": mask_card_number(card_number),
            "you_may_also_like": suggest_related_product(product_id),
            "catalog_availability": catalog_availability(),
            "total": round(total, 2),
        }), 200

    except (KeyError, ValueError) as e:
        newrelic.agent.notice_error()
        newrelic.agent.record_custom_event("CheckoutFailed", {
            "product_id": product_id,
            "reason": str(e),
            "quantity": quantity,
        })
        return jsonify({"status": "error", "message": str(e)}), 400

    except PaymentGatewayTimeout as e:
        newrelic.agent.notice_error()
        newrelic.agent.record_custom_event("CheckoutFailed", {
            "product_id": product_id,
            "reason": "payment_gateway_timeout",
            "quantity": quantity,
        })
        return jsonify({"status": "error", "message": "Payment service unavailable"}), 503

    except Exception as e:
        newrelic.agent.notice_error()
        newrelic.agent.record_custom_event("CheckoutFailed", {
            "product_id": product_id,
            "reason": "internal_error",
            "quantity": quantity,
        })
        return jsonify({"status": "error", "message": "Internal server error"}), 500


@app.route("/products", methods=["GET"])
def list_products():
    page = int(request.args.get("page", 1))
    page_size = int(request.args.get("page_size", DEFAULT_PAGE_SIZE))

    product_ids = list(PRODUCTS.keys())
    total_pages = math.ceil(len(product_ids) / page_size)
    start = (page - 1) * page_size

    return jsonify({
        "products": product_ids[start:start + page_size],
        "page": page,
        "total_pages": total_pages,
    }), 200


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=False)
