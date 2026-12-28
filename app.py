import os
import random
import secrets
from datetime import datetime
from flask import Flask, render_template, request, jsonify, session, redirect, url_for
from database.db import init_db, get_db_connection
from backend.auth import get_current_user, login_required, register_user, authenticate_user
from backend.payment_engine import initiate_payment, verify_otp_and_capture, process_refund

app = Flask(__name__)
app.secret_key = os.environ.get("PAYSAFE_SECRET", "paysafe-dev-secret-key-2026")

# Initialize SQLite database on startup
init_db()


# ---------------------------------------------------------------------------
# Web Page Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index_page():
    user = get_current_user()
    return render_template("index.html", user=user)


@app.route("/login")
def login_page():
    user = get_current_user()
    if user:
        return redirect(url_for(f"{user['role']}_dashboard_page"))
    return render_template("login.html", user=None)


@app.route("/register")
def register_page():
    user = get_current_user()
    if user:
        return redirect(url_for(f"{user['role']}_dashboard_page"))
    return render_template("register.html", user=None)


@app.route("/logout")
def logout_page():
    session.clear()
    return redirect(url_for("index_page"))


@app.route("/checkout")
def checkout_page():
    user = get_current_user()
    amount = request.args.get("amount", "1999.00")
    order_id = request.args.get("order_id", f"ORD-{random.randint(1000, 9999)}")
    merchant_id = request.args.get("merchant_id", "1")
    product_name = request.args.get("item", "TechKart Order")
    return render_template(
        "checkout.html",
        user=user,
        amount=amount,
        order_id=order_id,
        merchant_id=merchant_id,
        product_name=product_name,
    )


@app.route("/customer")
@login_required(role="customer")
def customer_dashboard_page():
    return render_template("customer_dashboard.html", user=get_current_user())


@app.route("/merchant")
@login_required(role="merchant")
def merchant_dashboard_page():
    return render_template("merchant_dashboard.html", user=get_current_user())


@app.route("/admin")
@login_required(role="admin")
def admin_dashboard_page():
    return render_template("admin_dashboard.html", user=get_current_user())


# ---------------------------------------------------------------------------
# Authentication APIs
# ---------------------------------------------------------------------------

@app.route("/api/auth/login", methods=["POST"])
def api_login():
    data = request.get_json(silent=True) or {}
    email = data.get("email", "")
    password = data.get("password", "")
    user = authenticate_user(email, password)
    if not user:
        return jsonify({"error": "Invalid email or password"}), 401

    session["user_id"] = user["id"]
    session["role"] = user["role"]
    return jsonify({
        "message": "Login successful",
        "user": {
            "id": user["id"],
            "full_name": user["full_name"],
            "email": user["email"],
            "role": user["role"],
        },
        "redirect": url_for(f"{user['role']}_dashboard_page"),
    })


@app.route("/api/auth/register", methods=["POST"])
def api_register():
    data = request.get_json(silent=True) or {}
    full_name = data.get("full_name", "")
    email = data.get("email", "")
    password = data.get("password", "")
    phone = data.get("phone", "")
    role = data.get("role", "customer")

    if not full_name or not email or not password:
        return jsonify({"error": "Full name, email, and password are required."}), 400
    if role not in ("customer", "merchant"):
        return jsonify({"error": "Invalid role selected."}), 400

    user, err = register_user(
        full_name=full_name,
        email=email,
        password=password,
        phone=phone,
        role=role,
        business_name=data.get("business_name"),
        bank_account=data.get("bank_account"),
        ifsc_code=data.get("ifsc_code"),
    )
    if err:
        return jsonify({"error": err}), 400

    session["user_id"] = user["id"]
    session["role"] = user["role"]
    return jsonify({
        "message": "Registration successful",
        "user": user,
        "redirect": url_for(f"{user['role']}_dashboard_page"),
    }), 201


# ---------------------------------------------------------------------------
# Payment Processing APIs (DFD 2.0, 3.0, 4.0)
# ---------------------------------------------------------------------------

@app.route("/api/payments/initiate", methods=["POST"])
def api_initiate_payment():
    data = request.get_json(silent=True) or {}
    user = get_current_user()

    merchant_id = int(data.get("merchant_id", 1))
    customer_id = user["id"] if user and user["role"] == "customer" else None
    customer_email = (data.get("customer_email") or (user["email"] if user else "")).strip()
    order_id = (data.get("order_id") or f"ORD-{random.randint(1000, 9999)}").strip()
    payment_method = data.get("payment_method", "card")
    idempotency_key = data.get("idempotency_key")

    try:
        amount = round(float(data.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid payment amount."}), 400

    if not customer_email:
        return jsonify({"error": "Customer email is required."}), 400

    txn, err = initiate_payment(
        merchant_id=merchant_id,
        customer_id=customer_id,
        customer_email=customer_email,
        order_id=order_id,
        amount=amount,
        payment_method=payment_method,
        instrument_data=data.get("instrument", {}),
        idempotency_key=idempotency_key,
    )
    if err and not txn:
        return jsonify({"error": err}), 400
    if err and txn:
        return jsonify({"error": err, "transaction": txn}), 400

    return jsonify({"message": "OTP challenge initiated", "transaction": txn}), 201


@app.route("/api/payments/verify-otp", methods=["POST"])
def api_verify_otp():
    data = request.get_json(silent=True) or {}
    txn_ref = data.get("txn_ref", "")
    otp = data.get("otp", "")
    txn, err = verify_otp_and_capture(txn_ref, otp)
    if err:
        return jsonify({"error": err, "transaction": txn}), 400
    return jsonify({"message": "Payment captured successfully", "transaction": txn})


@app.route("/api/payments/<txn_ref>", methods=["GET"])
def api_get_payment(txn_ref):
    conn = get_db_connection()
    txn = conn.execute(
        """
        SELECT t.*, m.business_name
        FROM transactions t
        JOIN merchants m ON t.merchant_id = m.id
        WHERE t.txn_ref = ?
        """,
        (txn_ref,),
    ).fetchone()
    conn.close()
    if not txn:
        return jsonify({"error": "Transaction not found"}), 404
    return jsonify(dict(txn))


# ---------------------------------------------------------------------------
# Customer Dashboard APIs
# ---------------------------------------------------------------------------

@app.route("/api/customer/overview", methods=["GET"])
@login_required(role="customer")
def api_customer_overview():
    user = get_current_user()
    conn = get_db_connection()
    methods = conn.execute(
        "SELECT id, method_type, token, masked_label, card_brand, expiry_month, expiry_year FROM payment_methods WHERE user_id = ? ORDER BY id DESC",
        (user["id"],),
    ).fetchall()
    txns = conn.execute(
        """
        SELECT t.*, m.business_name
        FROM transactions t
        JOIN merchants m ON t.merchant_id = m.id
        WHERE t.customer_id = ? OR t.customer_email = ?
        ORDER BY t.id DESC LIMIT 30
        """,
        (user["id"], user["email"]),
    ).fetchall()
    conn.close()
    return jsonify({
        "user": user,
        "payment_methods": [dict(m) for m in methods],
        "transactions": [dict(t) for t in txns],
    })


@app.route("/api/customer/wallet/topup", methods=["POST"])
@login_required(role="customer")
def api_customer_topup():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    try:
        amount = round(float(data.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid amount"}), 400
    if amount <= 0 or amount > 50000:
        return jsonify({"error": "Top-up amount must be between INR 1 and INR 50,000"}), 400

    conn = get_db_connection()
    conn.execute("UPDATE users SET wallet_balance = wallet_balance + ? WHERE id = ?", (amount, user["id"]))
    conn.execute(
        "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
        (user["email"], "WALLET_TOPUP", f"Added INR {amount:.2f} to PaySafe Wallet"),
    )
    conn.commit()
    new_bal = conn.execute("SELECT wallet_balance FROM users WHERE id = ?", (user["id"],)).fetchone()["wallet_balance"]
    conn.close()
    return jsonify({"message": "Wallet topped up successfully", "wallet_balance": new_bal})


@app.route("/api/customer/payment-methods/<int:pm_id>", methods=["DELETE"])
@login_required(role="customer")
def api_delete_payment_method(pm_id):
    user = get_current_user()
    conn = get_db_connection()
    conn.execute("DELETE FROM payment_methods WHERE id = ? AND user_id = ?", (pm_id, user["id"]))
    conn.commit()
    conn.close()
    return jsonify({"message": "Saved payment method removed"})


# ---------------------------------------------------------------------------
# Merchant Dashboard APIs
# ---------------------------------------------------------------------------

@app.route("/api/merchant/overview", methods=["GET"])
@login_required(role="merchant")
def api_merchant_overview():
    user = get_current_user()
    conn = get_db_connection()
    merchant = conn.execute("SELECT * FROM merchants WHERE user_id = ?", (user["id"],)).fetchone()
    if not merchant:
        conn.close()
        return jsonify({"error": "Merchant profile not found"}), 404

    txns = conn.execute(
        "SELECT * FROM transactions WHERE merchant_id = ? ORDER BY id DESC LIMIT 50",
        (merchant["id"],),
    ).fetchall()
    settlements = conn.execute(
        "SELECT * FROM settlements WHERE merchant_id = ? ORDER BY id DESC LIMIT 20",
        (merchant["id"],),
    ).fetchall()
    webhooks = conn.execute(
        "SELECT * FROM webhook_logs WHERE merchant_id = ? ORDER BY id DESC LIMIT 20",
        (merchant["id"],),
    ).fetchall()

    stats = conn.execute(
        """
        SELECT
            COUNT(*) AS total_txns,
            COALESCE(SUM(CASE WHEN status = 'CAPTURED' THEN amount ELSE 0 END), 0) AS gross_volume,
            COALESCE(SUM(CASE WHEN status = 'CAPTURED' THEN net_amount ELSE 0 END), 0) AS net_revenue,
            COALESCE(SUM(CASE WHEN status IN ('REFUNDED', 'PARTIALLY_REFUNDED') THEN amount ELSE 0 END), 0) AS refunded_volume
        FROM transactions WHERE merchant_id = ?
        """,
        (merchant["id"],),
    ).fetchone()
    conn.close()
    return jsonify({
        "merchant": dict(merchant),
        "stats": dict(stats),
        "transactions": [dict(t) for t in txns],
        "settlements": [dict(s) for s in settlements],
        "webhooks": [dict(w) for w in webhooks],
    })


@app.route("/api/merchant/refund", methods=["POST"])
@login_required(role="merchant")
def api_merchant_refund():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    conn = get_db_connection()
    merchant = conn.execute("SELECT id FROM merchants WHERE user_id = ?", (user["id"],)).fetchone()
    conn.close()
    if not merchant:
        return jsonify({"error": "Merchant not found"}), 404

    try:
        amount = round(float(data.get("amount", 0)), 2)
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid refund amount"}), 400

    res, err = process_refund(data.get("txn_ref", ""), merchant["id"], amount, data.get("reason", ""))
    if err:
        return jsonify({"error": err}), 400
    return jsonify({"message": "Refund processed", "refund": res})


@app.route("/api/merchant/settle", methods=["POST"])
@login_required(role="merchant")
def api_merchant_settle():
    user = get_current_user()
    conn = get_db_connection()
    merchant = conn.execute("SELECT id FROM merchants WHERE user_id = ?", (user["id"],)).fetchone()
    if not merchant:
        conn.close()
        return jsonify({"error": "Merchant not found"}), 404

    # Sum captured transactions not yet settled (for demo, creates a settlement batch of captured txns)
    totals = conn.execute(
        """
        SELECT COUNT(*) AS cnt, COALESCE(SUM(amount), 0) AS gross,
               COALESCE(SUM(gateway_fee), 0) AS fee, COALESCE(SUM(net_amount), 0) AS net
        FROM transactions
        WHERE merchant_id = ? AND status = 'CAPTURED'
        """,
        (merchant["id"],),
    ).fetchone()

    if totals["cnt"] == 0:
        conn.close()
        return jsonify({"error": "No captured transactions available for settlement."}), 400

    s_ref = f"STL{datetime.now().strftime('%Y%m%d')}{random.randint(1000, 9999)}"
    conn.execute(
        """
        INSERT INTO settlements (settlement_ref, merchant_id, gross_amount, total_fee, net_payout, txn_count, status)
        VALUES (?, ?, ?, ?, ?, ?, 'SETTLED')
        """,
        (s_ref, merchant["id"], totals["gross"], totals["fee"], totals["net"], totals["cnt"]),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": f"Settlement batch {s_ref} processed for INR {totals['net']:.2f}"})


@app.route("/api/merchant/webhook", methods=["POST"])
@login_required(role="merchant")
def api_update_webhook():
    user = get_current_user()
    data = request.get_json(silent=True) or {}
    webhook_url = (data.get("webhook_url") or "").strip()
    if not webhook_url.startswith(("http://", "https://")):
        return jsonify({"error": "Webhook URL must start with http:// or https://"}), 400

    conn = get_db_connection()
    conn.execute("UPDATE merchants SET webhook_url = ? WHERE user_id = ?", (webhook_url, user["id"]))
    conn.commit()
    conn.close()
    return jsonify({"message": "Webhook URL updated successfully"})


# ---------------------------------------------------------------------------
# Admin Dashboard APIs
# ---------------------------------------------------------------------------

@app.route("/api/admin/overview", methods=["GET"])
@login_required(role="admin")
def api_admin_overview():
    conn = get_db_connection()
    stats = conn.execute(
        """
        SELECT
            COUNT(*) AS total_txns,
            COALESCE(SUM(CASE WHEN status = 'CAPTURED' THEN amount ELSE 0 END), 0) AS total_volume,
            COALESCE(SUM(CASE WHEN status = 'CAPTURED' THEN gateway_fee ELSE 0 END), 0) AS platform_revenue,
            COALESCE(SUM(CASE WHEN status = 'FAILED' THEN 1 ELSE 0 END), 0) AS failed_txns
        FROM transactions
        """
    ).fetchone()
    merchants = conn.execute(
        """
        SELECT m.*, u.email, u.full_name
        FROM merchants m JOIN users u ON m.user_id = u.id
        ORDER BY m.id DESC
        """
    ).fetchall()
    rules = conn.execute("SELECT * FROM fraud_rules ORDER BY id ASC").fetchall()
    txns = conn.execute(
        """
        SELECT t.*, m.business_name
        FROM transactions t JOIN merchants m ON t.merchant_id = m.id
        ORDER BY t.id DESC LIMIT 40
        """
    ).fetchall()
    audits = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 30").fetchall()
    conn.close()

    return jsonify({
        "stats": dict(stats),
        "merchants": [dict(m) for m in merchants],
        "fraud_rules": [dict(r) for r in rules],
        "transactions": [dict(t) for t in txns],
        "audit_logs": [dict(a) for a in audits],
    })


@app.route("/api/admin/fraud-rules/<int:rule_id>", methods=["POST"])
@login_required(role="admin")
def api_toggle_fraud_rule(rule_id):
    data = request.get_json(silent=True) or {}
    conn = get_db_connection()
    if "is_enabled" in data:
        conn.execute("UPDATE fraud_rules SET is_enabled = ? WHERE id = ?", (1 if data["is_enabled"] else 0, rule_id))
    if "threshold_value" in data:
        conn.execute("UPDATE fraud_rules SET threshold_value = ? WHERE id = ?", (float(data["threshold_value"]), rule_id))
    conn.execute(
        "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
        ("admin@paysafe.demo", "FRAUD_RULE_UPDATED", f"Updated fraud rule ID {rule_id}"),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": "Fraud rule updated"})


@app.route("/api/admin/merchants/<int:merchant_id>/status", methods=["POST"])
@login_required(role="admin")
def api_update_merchant_status(merchant_id):
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("approved", "pending", "suspended"):
        return jsonify({"error": "Invalid merchant status"}), 400
    conn = get_db_connection()
    conn.execute("UPDATE merchants SET status = ? WHERE id = ?", (status, merchant_id))
    conn.execute(
        "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
        ("admin@paysafe.demo", "MERCHANT_STATUS", f"Merchant ID {merchant_id} set to {status}"),
    )
    conn.commit()
    conn.close()
    return jsonify({"message": f"Merchant status updated to {status}"})


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
