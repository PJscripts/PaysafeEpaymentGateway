import secrets
from functools import wraps
from flask import session, jsonify, redirect, url_for, request
from werkzeug.security import generate_password_hash, check_password_hash
from database.db import get_db_connection


def get_current_user():
    """Return the logged-in user row from session, or None."""
    user_id = session.get("user_id")
    if not user_id:
        return None
    conn = get_db_connection()
    user = conn.execute(
        "SELECT id, full_name, email, phone, role, wallet_balance, is_active FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    conn.close()
    return dict(user) if user else None


def login_required(role=None):
    """Decorator to protect web pages and API endpoints with optional role check."""
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = get_current_user()
            if not user:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Authentication required"}), 401
                return redirect(url_for("login_page"))
            if role and user["role"] != role:
                if request.path.startswith("/api/"):
                    return jsonify({"error": f"Access denied. {role} role required."}), 403
                return redirect(url_for("index_page"))
            return fn(*args, **kwargs)
        return wrapper
    return decorator


def register_user(full_name, email, password, phone, role="customer", business_name=None, bank_account=None, ifsc_code=None):
    """Register a new customer or merchant account."""
    conn = get_db_connection()
    existing = conn.execute("SELECT id FROM users WHERE email = ?", (email.lower().strip(),)).fetchone()
    if existing:
        conn.close()
        return None, "Email is already registered."

    initial_wallet = 5000.0 if role == "customer" else 0.0
    cur = conn.execute(
        """
        INSERT INTO users (full_name, email, password_hash, phone, role, wallet_balance)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (full_name.strip(), email.lower().strip(), generate_password_hash(password), phone.strip(), role, initial_wallet),
    )
    user_id = cur.lastrowid

    if role == "merchant":
        api_key = f"pk_test_{secrets.token_hex(12)}"
        secret_key = f"sk_test_{secrets.token_hex(16)}"
        conn.execute(
            """
            INSERT INTO merchants (user_id, business_name, api_key, secret_key, bank_account, ifsc_code, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                business_name or f"{full_name}'s Store",
                api_key,
                secret_key,
                bank_account or "000012345678",
                ifsc_code or "SBIN0000001",
                "approved",
            ),
        )

    conn.execute(
        "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
        (email.lower().strip(), "USER_REGISTERED", f"New {role} account created."),
    )
    conn.commit()
    user = conn.execute(
        "SELECT id, full_name, email, phone, role, wallet_balance FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    conn.close()
    return dict(user), None


def authenticate_user(email, password):
    """Verify credentials and return user dict or None."""
    conn = get_db_connection()
    user = conn.execute(
        "SELECT * FROM users WHERE email = ? AND is_active = 1",
        (email.lower().strip(),),
    ).fetchone()
    conn.close()
    if user and check_password_hash(user["password_hash"], password):
        return dict(user)
    return None
