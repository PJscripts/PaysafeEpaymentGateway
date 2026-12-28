import os
import sqlite3
from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "database", "paysafe.db")
SCHEMA_PATH = os.path.join(BASE_DIR, "database", "schema.sql")


def get_db_connection():
    """Return a SQLite connection with dictionary-like row access."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db():
    """Create tables from schema.sql and seed demo data if empty."""
    conn = get_db_connection()
    with open(SCHEMA_PATH, "r", encoding="utf-8") as f:
        conn.executescript(f.read())

    existing_user = conn.execute("SELECT id FROM users LIMIT 1").fetchone()
    if not existing_user:
        _seed_data(conn)

    conn.commit()
    conn.close()


def _seed_data(conn):
    """Populate initial demo users, merchant, fraud rules, and sample transactions."""
    # 1. Seed Users (Customer, Merchant, Admin)
    users = [
        ("Aarav Sharma", "customer@paysafe.demo", generate_password_hash("demo123"), "9876543210", "customer", 15000.00),
        ("Priya Verma", "merchant@paysafe.demo", generate_password_hash("demo123"), "9811223344", "merchant", 0.00),
        ("System Admin", "admin@paysafe.demo", generate_password_hash("admin123"), "9000000000", "admin", 0.00),
    ]
    conn.executemany(
        """
        INSERT INTO users (full_name, email, password_hash, phone, role, wallet_balance)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        users,
    )

    customer_id = conn.execute("SELECT id FROM users WHERE email = 'customer@paysafe.demo'").fetchone()["id"]
    merchant_user_id = conn.execute("SELECT id FROM users WHERE email = 'merchant@paysafe.demo'").fetchone()["id"]

    # 2. Seed Merchant Profile
    conn.execute(
        """
        INSERT INTO merchants (
            user_id, business_name, business_category, api_key, secret_key,
            webhook_url, bank_account, ifsc_code, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            merchant_user_id,
            "TechKart Electronics",
            "Electronics & Gadgets",
            "pk_test_paysafe_9f8a7b6c5d4e",
            "sk_test_paysafe_1a2b3c4d5e6f7g8h",
            "https://techkart.demo/api/paysafe-webhook",
            "309812345678",
            "SBIN0001234",
            "approved",
        ),
    )
    merchant_id = conn.execute("SELECT id FROM merchants WHERE user_id = ?", (merchant_user_id,)).fetchone()["id"]

    # 3. Seed Saved Tokenized Payment Method for Demo Customer
    conn.execute(
        """
        INSERT INTO payment_methods (user_id, method_type, token, masked_label, card_brand, expiry_month, expiry_year)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (customer_id, "card", "tok_visa_4242_demo", "**** **** **** 4242", "Visa", "12", "2028"),
    )
    conn.execute(
        """
        INSERT INTO payment_methods (user_id, method_type, token, masked_label)
        VALUES (?, ?, ?, ?)
        """,
        (customer_id, "upi", "tok_upi_aarav_demo", "aarav@okicici"),
    )

    # 4. Seed Default Fraud Rules
    rules = [
        ("Max Single Transaction Limit", "MAX_AMOUNT", 100000.0, 1, "Rejects single transactions exceeding INR 1,00,000"),
        ("High-Value Review Flag", "HIGH_AMOUNT_SCORE", 50000.0, 1, "Adds +40 risk score for transactions above INR 50,000"),
        ("Velocity Check (Per Minute)", "MAX_TXN_PER_MIN", 5.0, 1, "Blocks more than 5 payment attempts within 60 seconds"),
    ]
    conn.executemany(
        """
        INSERT INTO fraud_rules (rule_name, rule_type, threshold_value, is_enabled, description)
        VALUES (?, ?, ?, ?, ?)
        """,
        rules,
    )

    # 5. Seed Sample Transactions
    sample_txns = [
        (
            "TXN20261214001", "idem_seed_001", merchant_id, customer_id, "customer@paysafe.demo",
            "ORD-1001", 2499.00, 49.98, 2449.02, "INR", "card", "Visa **** 4242",
            "CAPTURED", 10, "Low risk", "BNKREF8839201", None
        ),
        (
            "TXN20261214002", "idem_seed_002", merchant_id, customer_id, "customer@paysafe.demo",
            "ORD-1002", 1299.00, 25.98, 1273.02, "INR", "upi", "aarav@okicici",
            "CAPTURED", 5, "Low risk", "UPIREF7748192", None
        ),
        (
            "TXN20261214003", "idem_seed_003", merchant_id, customer_id, "customer@paysafe.demo",
            "ORD-1003", 125000.00, 0.0, 0.0, "INR", "card", "Mastercard **** 5555",
            "FAILED", 95, "Exceeded Max Single Transaction Limit (100000)", None, "Blocked by Fraud Engine"
        ),
    ]
    conn.executemany(
        """
        INSERT INTO transactions (
            txn_ref, idempotency_key, merchant_id, customer_id, customer_email,
            order_id, amount, gateway_fee, net_amount, currency, payment_method,
            masked_instrument, status, fraud_score, fraud_reason, bank_ref, failure_reason
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        sample_txns,
    )

    conn.execute(
        """
        INSERT INTO audit_logs (actor_email, action, details)
        VALUES (?, ?, ?)
        """,
        ("admin@paysafe.demo", "SYSTEM_INIT", "Initialized PaySafe database with demo accounts and fraud rules."),
    )
