"""
Create a realistic, reproducible e-commerce SQLite database (data/ecommerce.db).

Tables:
- customers: customer profiles, segments, regions, signup dates
- products: product catalog with categories, sub-categories, costs, and prices
- orders: order headers across 2024-2025 with status (completed, returned, cancelled)
- order_items: line items linking orders to products with quantity and sale price
- campaigns: marketing campaigns by channel, category, date range, and spend

Intentional business patterns baked in (with fixed seed for reproducibility):
1. Electronics has a noticeable Q3 2025 revenue drop (~35-40% vs Q2 2025).
2. Q4 shows seasonal holiday uplift across Electronics and Home & Kitchen.
3. Apparel has a much higher return rate (~18%) than other categories (~4%).
4. Enterprise customers place fewer orders but with much higher item quantities.
5. A small set of customers have never placed an order (useful for LEFT JOIN tests).
"""

import random
import sqlite3
from datetime import date, timedelta
from pathlib import Path

SEED = 42
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "ecommerce.db"

FIRST_NAMES = [
    "Aarav", "Maya", "Liam", "Sofia", "Noah", "Priya", "Ethan", "Chloe",
    "Lucas", "Zara", "Mateo", "Hannah", "Owen", "Nadia", "Leo", "Elena",
    "Caleb", "Riya", "Julian", "Amara", "Daniel", "Mei", "Sam", "Tara",
    "Victor", "Leila", "Isaac", "Kira", "Henry", "Ananya",
]

LAST_NAMES = [
    "Patel", "Chen", "Garcia", "Smith", "Kim", "Okafor", "Miller", "Silva",
    "Johnson", "Singh", "Brown", "Martinez", "Nguyen", "Davis", "Wilson",
    "Lopez", "Taylor", "Anderson", "Thomas", "Moore", "Jackson", "White",
    "Harris", "Clark", "Lewis", "Walker", "Hall", "Young", "Allen", "King",
]

SEGMENTS = ["Consumer", "Corporate", "Enterprise"]
SEGMENT_WEIGHTS = [0.62, 0.26, 0.12]

REGIONS = ["North America", "Europe", "Asia-Pacific", "Latin America"]
REGION_WEIGHTS = [0.42, 0.28, 0.20, 0.10]

# (product_name, category, sub_category, unit_cost, unit_price)
PRODUCT_CATALOG = [
    # Electronics
    ("Noise-Canceling Headphones", "Electronics", "Audio", 110.0, 229.0),
    ("Wireless Mechanical Keyboard", "Electronics", "Peripherals", 55.0, 129.0),
    ("27-inch 4K Monitor", "Electronics", "Displays", 210.0, 389.0),
    ("USB-C Docking Station", "Electronics", "Accessories", 42.0, 99.0),
    ("Smart Fitness Watch", "Electronics", "Wearables", 95.0, 199.0),
    ("Portable SSD 2TB", "Electronics", "Storage", 78.0, 159.0),
    ("Webcam 4K Pro", "Electronics", "Peripherals", 48.0, 119.0),
    ("Bluetooth Travel Speaker", "Electronics", "Audio", 32.0, 79.0),
    # Home & Kitchen
    ("Espresso Machine Compact", "Home & Kitchen", "Appliances", 145.0, 299.0),
    ("Cast Iron Dutch Oven", "Home & Kitchen", "Cookware", 45.0, 115.0),
    ("Air Purifier HEPA", "Home & Kitchen", "Appliances", 85.0, 189.0),
    ("Chef Knife 8-inch", "Home & Kitchen", "Cutlery", 34.0, 89.0),
    ("Smart LED Desk Lamp", "Home & Kitchen", "Lighting", 22.0, 59.0),
    ("Electric Kettle Gooseneck", "Home & Kitchen", "Appliances", 28.0, 69.0),
    ("Weighted Cotton Blanket", "Home & Kitchen", "Bedding", 38.0, 95.0),
    ("Bamboo Organizer Set", "Home & Kitchen", "Storage", 16.0, 44.0),
    # Apparel
    ("Merino Wool Crewneck", "Apparel", "Tops", 30.0, 88.0),
    ("Waterproof Trail Jacket", "Apparel", "Outerwear", 54.0, 149.0),
    ("Stretch Chino Pants", "Apparel", "Bottoms", 24.0, 74.0),
    ("Running Sneakers Lite", "Apparel", "Footwear", 42.0, 118.0),
    ("Organic Cotton Hoodie", "Apparel", "Tops", 22.0, 68.0),
    ("Linen Button-Down Shirt", "Apparel", "Tops", 20.0, 64.0),
    ("Thermal Base Layer", "Apparel", "Activewear", 18.0, 52.0),
    ("Leather Belt Classic", "Apparel", "Accessories", 14.0, 45.0),
    # Sports & Outdoors
    ("Carbon Trekking Poles", "Sports & Outdoors", "Hiking", 35.0, 89.0),
    ("Insulated Water Bottle 1L", "Sports & Outdoors", "Hydration", 11.0, 34.0),
    ("2-Person Backpacking Tent", "Sports & Outdoors", "Camping", 115.0, 259.0),
    ("Non-Slip Yoga Mat Pro", "Sports & Outdoors", "Fitness", 18.0, 54.0),
    ("Adjustable Dumbbell Pair", "Sports & Outdoors", "Fitness", 92.0, 219.0),
    ("Daypack 28L Waterproof", "Sports & Outdoors", "Hiking", 44.0, 109.0),
    ("LED Rechargeable Headlamp", "Sports & Outdoors", "Camping", 14.0, 39.0),
    ("Cycling Helmet Aero", "Sports & Outdoors", "Cycling", 36.0, 94.0),
    # Books
    ("Designing Data Systems", "Books", "Technology", 16.0, 48.0),
    ("Practical SQL Handbook", "Books", "Technology", 14.0, 42.0),
    ("Modern Operations Strategy", "Books", "Business", 12.0, 36.0),
    ("Behavioral Economics Today", "Books", "Business", 11.0, 32.0),
    ("World Culinary Atlas", "Books", "Lifestyle", 15.0, 44.0),
    ("Minimalist Home Design", "Books", "Lifestyle", 13.0, 38.0),
    ("Applied Machine Learning", "Books", "Technology", 18.0, 54.0),
    ("Product Analytics Playbook", "Books", "Business", 12.0, 35.0),
]

CAMPAIGNS = [
    ("New Year Tech Refresh", "Paid Search", "Electronics", "2024-01-05", "2024-02-15", 14500.0),
    ("Spring Home Makeover", "Social Media", "Home & Kitchen", "2024-03-10", "2024-04-30", 9800.0),
    ("Summer Trail Kickoff", "Social Media", "Sports & Outdoors", "2024-05-15", "2024-07-15", 11200.0),
    ("Back to School Apparel", "Email", "Apparel", "2024-08-01", "2024-09-15", 6400.0),
    ("Autumn Readers Club", "Referral", "Books", "2024-09-15", "2024-11-01", 4100.0),
    ("Holiday Mega Electronics", "Paid Search", "Electronics", "2024-11-01", "2024-12-28", 24000.0),
    ("Holiday Cozy Home", "Email", "Home & Kitchen", "2024-11-10", "2024-12-26", 12500.0),
    ("Winter Fitness Push", "Social Media", "Sports & Outdoors", "2025-01-02", "2025-02-20", 10400.0),
    ("Q1 Enterprise Tech Bundle", "Paid Search", "Electronics", "2025-01-15", "2025-03-31", 16800.0),
    ("Spring Wardrobe Drop", "Social Media", "Apparel", "2025-03-01", "2025-05-15", 13200.0),
    ("Kitchen Upgrade Event", "Email", "Home & Kitchen", "2025-04-01", "2025-06-15", 9500.0),
    ("Summer Adventure Sale", "Paid Search", "Sports & Outdoors", "2025-06-01", "2025-08-20", 14100.0),
    ("Q3 Tech Clearance Pause", "Email", "Electronics", "2025-07-15", "2025-08-31", 5200.0),
    ("Fall Learning Month", "Referral", "Books", "2025-09-01", "2025-10-31", 5600.0),
    ("Holiday Tech Spectacular", "Paid Search", "Electronics", "2025-11-01", "2025-12-29", 27500.0),
    ("Year-End Home & Gifts", "Social Media", "Home & Kitchen", "2025-11-12", "2025-12-27", 15800.0),
]


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        PRAGMA foreign_keys = ON;

        DROP TABLE IF EXISTS order_items;
        DROP TABLE IF EXISTS orders;
        DROP TABLE IF EXISTS campaigns;
        DROP TABLE IF EXISTS products;
        DROP TABLE IF EXISTS customers;

        CREATE TABLE customers (
            customer_id INTEGER PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            segment TEXT NOT NULL CHECK (segment IN ('Consumer', 'Corporate', 'Enterprise')),
            region TEXT NOT NULL CHECK (region IN ('North America', 'Europe', 'Asia-Pacific', 'Latin America')),
            signup_date TEXT NOT NULL
        );

        CREATE TABLE products (
            product_id INTEGER PRIMARY KEY,
            product_name TEXT NOT NULL,
            category TEXT NOT NULL,
            sub_category TEXT NOT NULL,
            unit_cost REAL NOT NULL,
            unit_price REAL NOT NULL
        );

        CREATE TABLE orders (
            order_id INTEGER PRIMARY KEY,
            customer_id INTEGER NOT NULL,
            order_date TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('completed', 'returned', 'cancelled')),
            shipping_cost REAL NOT NULL,
            discount_pct REAL NOT NULL,
            FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
        );

        CREATE TABLE order_items (
            order_item_id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            quantity INTEGER NOT NULL,
            unit_price REAL NOT NULL,
            FOREIGN KEY (order_id) REFERENCES orders(order_id),
            FOREIGN KEY (product_id) REFERENCES products(product_id)
        );

        CREATE TABLE campaigns (
            campaign_id INTEGER PRIMARY KEY,
            campaign_name TEXT NOT NULL,
            channel TEXT NOT NULL,
            category TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            spend REAL NOT NULL
        );

        CREATE INDEX idx_orders_customer_id ON orders(customer_id);
        CREATE INDEX idx_orders_order_date ON orders(order_date);
        CREATE INDEX idx_order_items_order_id ON order_items(order_id);
        CREATE INDEX idx_order_items_product_id ON order_items(product_id);
        """
    )


def generate_customers(rng: random.Random, count: int = 260) -> list[tuple]:
    customers = []
    start = date(2023, 1, 1)
    used_emails = set()

    for cid in range(1, count + 1):
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        full_name = f"{first} {last}"
        base_email = f"{first.lower()}.{last.lower()}"
        email = f"{base_email}{cid}@example.com"
        while email in used_emails:
            email = f"{base_email}{cid}_{rng.randint(1, 99)}@example.com"
        used_emails.add(email)

        segment = rng.choices(SEGMENTS, weights=SEGMENT_WEIGHTS, k=1)[0]
        region = rng.choices(REGIONS, weights=REGION_WEIGHTS, k=1)[0]
        signup = start + timedelta(days=rng.randint(0, 760))
        customers.append((cid, full_name, email, segment, region, signup.isoformat()))

    return customers


def category_weight_for_date(order_dt: date) -> dict[str, float]:
    """Return category selection weights with realistic seasonality + Q3 2025 Electronics drop."""
    weights = {
        "Electronics": 0.28,
        "Home & Kitchen": 0.24,
        "Apparel": 0.20,
        "Sports & Outdoors": 0.16,
        "Books": 0.12,
    }

    month = order_dt.month
    year = order_dt.year

    # Summer boost for Sports & Outdoors
    if month in (5, 6, 7, 8):
        weights["Sports & Outdoors"] *= 1.35

    # Holiday Q4 surge for Electronics and Home & Kitchen
    if month in (11, 12):
        weights["Electronics"] *= 1.45
        weights["Home & Kitchen"] *= 1.35

    # Intentional story: sharp Electronics slowdown in Q3 2025 (Jul-Sep 2025)
    if year == 2025 and month in (7, 8, 9):
        weights["Electronics"] *= 0.45
        weights["Home & Kitchen"] *= 1.15
        weights["Apparel"] *= 1.10

    return weights


def generate_orders_and_items(
    rng: random.Random,
    customers: list[tuple],
    products: list[tuple],
) -> tuple[list[tuple], list[tuple]]:
    # Leave the last 12 customers with zero orders so LEFT JOIN queries are meaningful
    active_customers = customers[:-12]

    products_by_category: dict[str, list[tuple]] = {}
    for prod in products:
        products_by_category.setdefault(prod[2], []).append(prod)

    orders = []
    order_items = []
    order_id = 1
    item_id = 1

    start = date(2024, 1, 1)
    end = date(2025, 12, 31)
    total_days = (end - start).days + 1

    for day_offset in range(total_days):
        current_dt = start + timedelta(days=day_offset)
        month = current_dt.month

        # Daily order volume: higher in Q4, slight YoY growth in 2025
        base_daily = 2.2 if current_dt.year == 2024 else 2.5
        if month in (11, 12):
            base_daily *= 1.45
        elif month in (1, 2):
            base_daily *= 0.88

        num_orders = max(1, int(rng.gauss(base_daily, 1.0)))

        cat_weights_map = category_weight_for_date(current_dt)
        categories = list(cat_weights_map.keys())
        cat_weights = list(cat_weights_map.values())

        for _ in range(num_orders):
            # Pick a customer whose signup_date <= current_dt (fallback to any active customer)
            cust = rng.choice(active_customers)
            if cust[5] > current_dt.isoformat():
                eligible = [c for c in active_customers if c[5] <= current_dt.isoformat()]
                if eligible:
                    cust = rng.choice(eligible)

            cust_id, _, _, segment, region, _ = cust

            # Decide line items first so primary category can influence return probability
            num_items = rng.choices([1, 2, 3, 4], weights=[0.42, 0.34, 0.17, 0.07], k=1)[0]
            chosen_products = []
            primary_category = rng.choices(categories, weights=cat_weights, k=1)[0]

            for idx in range(num_items):
                cat = primary_category if idx == 0 else rng.choices(categories, weights=cat_weights, k=1)[0]
                prod = rng.choice(products_by_category[cat])
                if prod[0] not in [p[0] for p in chosen_products]:
                    chosen_products.append(prod)

            # Intentional story: Apparel has ~18% return rate vs ~4% for other categories
            has_apparel = any(p[2] == "Apparel" for p in chosen_products)
            return_prob = 0.18 if has_apparel else 0.04
            cancel_prob = 0.04
            roll = rng.random()
            if roll < cancel_prob:
                status = "cancelled"
            elif roll < cancel_prob + return_prob:
                status = "returned"
            else:
                status = "completed"

            # Shipping varies by region
            region_shipping = {
                "North America": 8.5,
                "Europe": 11.0,
                "Asia-Pacific": 13.5,
                "Latin America": 15.0,
            }
            shipping_cost = round(region_shipping[region] + rng.uniform(-2.0, 4.0), 2)

            # Discount varies slightly by segment and Q4 promos
            discount_choices = [0.0, 0.05, 0.10, 0.15, 0.20]
            if segment == "Enterprise":
                discount_pct = rng.choices(discount_choices, weights=[0.25, 0.20, 0.30, 0.18, 0.07], k=1)[0]
            elif month in (11, 12):
                discount_pct = rng.choices(discount_choices, weights=[0.30, 0.15, 0.25, 0.20, 0.10], k=1)[0]
            else:
                discount_pct = rng.choices(discount_choices, weights=[0.60, 0.15, 0.15, 0.07, 0.03], k=1)[0]

            orders.append(
                (order_id, cust_id, current_dt.isoformat(), status, shipping_cost, discount_pct)
            )

            for prod in chosen_products:
                prod_id, _, _, _, _, list_price = prod
                if segment == "Enterprise":
                    qty = rng.randint(2, 8)
                elif segment == "Corporate":
                    qty = rng.randint(1, 4)
                else:
                    qty = rng.choices([1, 2, 3], weights=[0.70, 0.22, 0.08], k=1)[0]

                order_items.append((item_id, order_id, prod_id, qty, list_price))
                item_id += 1

            order_id += 1

    return orders, order_items


def build_database() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)

    conn = sqlite3.connect(DB_PATH)
    try:
        create_schema(conn)

        customers = generate_customers(rng, count=260)
        products = [(idx + 1, *item) for idx, item in enumerate(PRODUCT_CATALOG)]
        orders, order_items = generate_orders_and_items(rng, customers, products)
        campaigns = [(idx + 1, *camp) for idx, camp in enumerate(CAMPAIGNS)]

        conn.executemany(
            "INSERT INTO customers VALUES (?, ?, ?, ?, ?, ?)", customers
        )
        conn.executemany(
            "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?)", products
        )
        conn.executemany(
            "INSERT INTO orders VALUES (?, ?, ?, ?, ?, ?)", orders
        )
        conn.executemany(
            "INSERT INTO order_items VALUES (?, ?, ?, ?, ?)", order_items
        )
        conn.executemany(
            "INSERT INTO campaigns VALUES (?, ?, ?, ?, ?, ?, ?)", campaigns
        )
        conn.commit()
    finally:
        conn.close()

    size_kb = DB_PATH.stat().st_size / 1024
    print(f"Created database at: {DB_PATH} ({size_kb:.1f} KB)")
    print(f"  customers:   {len(customers)}")
    print(f"  products:    {len(products)}")
    print(f"  orders:      {len(orders)}")
    print(f"  order_items: {len(order_items)}")
    print(f"  campaigns:   {len(campaigns)}")


if __name__ == "__main__":
    build_database()
