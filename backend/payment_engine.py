import json
import random
import secrets
from datetime import datetime
from database.db import get_db_connection

GATEWAY_FEE_RATE = 0.02  # 2.0% standard gateway fee
DEMO_OTP = "123456"


def luhn_check(card_number: str) -> bool:
    """Validate credit/debit card number using Luhn algorithm."""
    digits = [int(d) for d in card_number if d.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    checksum = 0
    reverse_digits = digits[::-1]
    for i, d in enumerate(reverse_digits):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        checksum += d
    return checksum % 10 == 0


def detect_card_brand(card_number: str) -> str:
    digits = "".join(d for d in card_number if d.isdigit())
    if digits.startswith("4"):
        return "Visa"
    if digits.startswith(("51", "52", "53", "54", "55")):
        return "Mastercard"
    if digits.startswith("6"):
        return "RuPay"
    if digits.startswith(("34", "37")):
        return "Amex"
    return "Card"


def evaluate_fraud_rules(conn, customer_email: str, amount: float):
    """Run active rule-based fraud checks from DB and return (allowed, score, reason)."""
    rules = conn.execute("SELECT * FROM fraud_rules WHERE is_enabled = 1").fetchall()
    score = 5
    reasons = []

    for rule in rules:
        rtype = rule["rule_type"]
        threshold = float(rule["threshold_value"])

        if rtype == "MAX_AMOUNT" and amount > threshold:
            return False, 95, f"Exceeded {rule['rule_name']} (INR {threshold:,.0f})"

        if rtype == "HIGH_AMOUNT_SCORE" and amount >= threshold:
            score += 40
            reasons.append(f"High-value txn >= INR {threshold:,.0f}")

        if rtype == "MAX_TXN_PER_MIN":
            recent_count = conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM transactions
                WHERE customer_email = ?
                  AND created_at >= datetime('now', '-1 minute')
                """,
                (customer_email,),
            ).fetchone()["cnt"]
            if recent_count >= threshold:
                return False, 90, f"Velocity limit exceeded ({int(threshold)} txns/min)"

    reason_text = "; ".join(reasons) if reasons else "Low risk"
    return True, min(score, 85), reason_text


def initiate_payment(merchant_id, customer_id, customer_email, order_id, amount, payment_method, instrument_data, idempotency_key=None):
    """
    DFD 2.0 -> 3.0 -> 4.1-4.3:
    Validate payment, run fraud rules, tokenize if requested, and generate OTP challenge.
    """
    conn = get_db_connection()

    # 1. Idempotency check
    if idempotency_key:
        existing = conn.execute("SELECT * FROM transactions WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if existing:
            conn.close()
            return dict(existing), None

    if amount <= 0:
        conn.close()
        return None, "Amount must be greater than zero."

    # 2. Validate payment instrument
    masked_instrument = ""
    if payment_method == "card":
        if instrument_data.get("saved_token"):
            pm = conn.execute(
                "SELECT * FROM payment_methods WHERE token = ? AND user_id = ?",
                (instrument_data["saved_token"], customer_id),
            ).fetchone()
            if not pm:
                conn.close()
                return None, "Saved card token not found."
            masked_instrument = f"{pm['card_brand']} {pm['masked_label'][-9:]}"
        else:
            raw_card = "".join(c for c in instrument_data.get("card_number", "") if c.isdigit())
            if not luhn_check(raw_card):
                conn.close()
                return None, "Invalid card number (failed Luhn check)."
            brand = detect_card_brand(raw_card)
            last4 = raw_card[-4:]
            masked_instrument = f"{brand} **** {last4}"

            # Save tokenized card if customer opted in
            if customer_id and instrument_data.get("save_card"):
                token = f"tok_{brand.lower()}_{secrets.token_hex(6)}"
                conn.execute(
                    """
                    INSERT INTO payment_methods (user_id, method_type, token, masked_label, card_brand, expiry_month, expiry_year)
                    VALUES (?, 'card', ?, ?, ?, ?, ?)
                    """,
                    (
                        customer_id,
                        token,
                        f"**** **** **** {last4}",
                        brand,
                        instrument_data.get("exp_month", "12"),
                        instrument_data.get("exp_year", "2028"),
                    ),
                )

    elif payment_method == "upi":
        upi_id = (instrument_data.get("upi_id") or "").strip()
        if "@" not in upi_id:
            conn.close()
            return None, "Please enter a valid UPI ID (e.g., name@okicici)."
        masked_instrument = upi_id

    elif payment_method == "netbanking":
        bank_name = (instrument_data.get("bank_name") or "").strip()
        if not bank_name:
            conn.close()
            return None, "Please select a bank for NetBanking."
        masked_instrument = f"{bank_name} NetBanking"

    elif payment_method == "wallet":
        if not customer_id:
            conn.close()
            return None, "Please log in as a customer to pay with PaySafe Wallet."
        user = conn.execute("SELECT wallet_balance FROM users WHERE id = ?", (customer_id,)).fetchone()
        if not user or user["wallet_balance"] < amount:
            conn.close()
            return None, "Insufficient PaySafe Wallet balance."
        masked_instrument = "PaySafe Wallet"
    else:
        conn.close()
        return None, "Unsupported payment method."

    # 3. Fraud & Risk Evaluation (DFD 3.0)
    allowed, fraud_score, fraud_reason = evaluate_fraud_rules(conn, customer_email, amount)
    txn_ref = f"TXN{datetime.now().strftime('%Y%m%d')}{random.randint(1000, 9999)}"
    idem = idempotency_key or f"idem_{secrets.token_hex(8)}"

    if not allowed:
        conn.execute(
            """
            INSERT INTO transactions (
                txn_ref, idempotency_key, merchant_id, customer_id, customer_email,
                order_id, amount, gateway_fee, net_amount, currency, payment_method,
                masked_instrument, status, fraud_score, fraud_reason, failure_reason
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0, 'INR', ?, ?, 'FAILED', ?, ?, ?)
            """,
            (
                txn_ref, idem, merchant_id, customer_id, customer_email,
                order_id, amount, payment_method, masked_instrument,
                fraud_score, fraud_reason, "Blocked by Fraud Engine",
            ),
        )
        conn.execute(
            "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
            (customer_email, "FRAUD_BLOCK", f"{txn_ref} blocked: {fraud_reason}"),
        )
        conn.commit()
        txn = dict(conn.execute("SELECT * FROM transactions WHERE txn_ref = ?", (txn_ref,)).fetchone())
        conn.close()
        return txn, fraud_reason

    # 4. Create PENDING_OTP transaction (DFD 4.3)
    conn.execute(
        """
        INSERT INTO transactions (
            txn_ref, idempotency_key, merchant_id, customer_id, customer_email,
            order_id, amount, currency, payment_method, masked_instrument,
            status, fraud_score, fraud_reason, otp_code
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'INR', ?, ?, 'PENDING_OTP', ?, ?, ?)
        """,
        (
            txn_ref, idem, merchant_id, customer_id, customer_email,
            order_id, amount, payment_method, masked_instrument,
            fraud_score, fraud_reason, DEMO_OTP,
        ),
    )
    conn.commit()
    txn = dict(conn.execute("SELECT * FROM transactions WHERE txn_ref = ?", (txn_ref,)).fetchone())
    conn.close()
    return txn, None


def verify_otp_and_capture(txn_ref: str, submitted_otp: str):
    """
    DFD 4.4 -> 4.6:
    Verify 3DS/OTP, simulate bank authorization, update ledger, and dispatch webhook.
    """
    conn = get_db_connection()
    txn = conn.execute("SELECT * FROM transactions WHERE txn_ref = ?", (txn_ref,)).fetchone()
    if not txn:
        conn.close()
        return None, "Transaction not found."
    if txn["status"] != "PENDING_OTP":
        conn.close()
        return dict(txn), f"Transaction already finalized with status {txn['status']}."

    # Check OTP
    if submitted_otp.strip() != txn["otp_code"]:
        conn.execute(
            """
            UPDATE transactions
            SET status = 'FAILED', failure_reason = 'Invalid 3DS/OTP verification code', updated_at = CURRENT_TIMESTAMP
            WHERE txn_ref = ?
            """,
            (txn_ref,),
        )
        _log_webhook(conn, txn["merchant_id"], txn_ref, "payment.failed", txn["amount"], "FAILED")
        conn.commit()
        updated = dict(conn.execute("SELECT * FROM transactions WHERE txn_ref = ?", (txn_ref,)).fetchone())
        conn.close()
        return updated, "Invalid OTP. Payment declined by bank simulator."

    # Deduct wallet if paid via PaySafe Wallet
    if txn["payment_method"] == "wallet" and txn["customer_id"]:
        user = conn.execute("SELECT wallet_balance FROM users WHERE id = ?", (txn["customer_id"],)).fetchone()
        if not user or user["wallet_balance"] < txn["amount"]:
            conn.execute(
                """
                UPDATE transactions
                SET status = 'FAILED', failure_reason = 'Insufficient wallet balance', updated_at = CURRENT_TIMESTAMP
                WHERE txn_ref = ?
                """,
                (txn_ref,),
            )
            conn.commit()
            updated = dict(conn.execute("SELECT * FROM transactions WHERE txn_ref = ?", (txn_ref,)).fetchone())
            conn.close()
            return updated, "Insufficient wallet balance."
        conn.execute(
            "UPDATE users SET wallet_balance = wallet_balance - ? WHERE id = ?",
            (txn["amount"], txn["customer_id"]),
        )

    # Calculate fee & net merchant payout
    fee = round(txn["amount"] * GATEWAY_FEE_RATE, 2)
    net_amount = round(txn["amount"] - fee, 2)
    bank_ref = f"BNK{random.randint(1000000, 9999999)}"

    conn.execute(
        """
        UPDATE transactions
        SET status = 'CAPTURED', gateway_fee = ?, net_amount = ?, bank_ref = ?, updated_at = CURRENT_TIMESTAMP
        WHERE txn_ref = ?
        """,
        (fee, net_amount, bank_ref, txn_ref),
    )

    _log_webhook(conn, txn["merchant_id"], txn_ref, "payment.captured", txn["amount"], "CAPTURED", bank_ref)
    conn.execute(
        "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
        (txn["customer_email"], "PAYMENT_CAPTURED", f"{txn_ref} captured INR {txn['amount']:.2f} via {txn['payment_method']}"),
    )
    conn.commit()
    updated = dict(conn.execute("SELECT * FROM transactions WHERE txn_ref = ?", (txn_ref,)).fetchone())
    conn.close()
    return updated, None


def process_refund(txn_ref: str, merchant_id: int, refund_amount: float, reason: str):
    """DFD 5.0: Process full or partial refund for a captured transaction."""
    conn = get_db_connection()
    txn = conn.execute(
        "SELECT * FROM transactions WHERE txn_ref = ? AND merchant_id = ?",
        (txn_ref, merchant_id),
    ).fetchone()
    if not txn:
        conn.close()
        return None, "Transaction not found for this merchant."

    if txn["status"] not in ("CAPTURED", "PARTIALLY_REFUNDED"):
        conn.close()
        return None, f"Cannot refund transaction in {txn['status']} state."

    already_refunded = conn.execute(
        "SELECT COALESCE(SUM(amount), 0) AS total FROM refunds WHERE transaction_id = ?",
        (txn["id"],),
    ).fetchone()["total"]

    remaining = round(txn["amount"] - already_refunded, 2)
    if refund_amount <= 0 or refund_amount > remaining:
        conn.close()
        return None, f"Refund amount must be between INR 1 and INR {remaining:.2f}."

    refund_ref = f"RFD{datetime.now().strftime('%Y%m%d')}{random.randint(1000, 9999)}"
    conn.execute(
        """
        INSERT INTO refunds (refund_ref, transaction_id, amount, reason, status)
        VALUES (?, ?, ?, ?, 'PROCESSED')
        """,
        (refund_ref, txn["id"], refund_amount, reason or "Merchant initiated refund"),
    )

    new_status = "REFUNDED" if round(already_refunded + refund_amount, 2) >= txn["amount"] else "PARTIALLY_REFUNDED"
    conn.execute(
        "UPDATE transactions SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (new_status, txn["id"]),
    )

    # Credit customer wallet if they have an account
    if txn["customer_id"]:
        conn.execute(
            "UPDATE users SET wallet_balance = wallet_balance + ? WHERE id = ?",
            (refund_amount, txn["customer_id"]),
        )

    _log_webhook(conn, merchant_id, txn_ref, "payment.refunded", refund_amount, new_status)
    conn.execute(
        "INSERT INTO audit_logs (actor_email, action, details) VALUES (?, ?, ?)",
        ("merchant", "REFUND_PROCESSED", f"{refund_ref} for {txn_ref}: INR {refund_amount:.2f}"),
    )
    conn.commit()
    conn.close()
    return {"refund_ref": refund_ref, "status": new_status, "amount": refund_amount}, None


def _log_webhook(conn, merchant_id, txn_ref, event_type, amount, status, bank_ref=None):
    merchant = conn.execute("SELECT webhook_url FROM merchants WHERE id = ?", (merchant_id,)).fetchone()
    target_url = merchant["webhook_url"] if merchant else "https://merchant.local/webhook"
    payload = json.dumps(
        {
            "event": event_type,
            "txn_ref": txn_ref,
            "amount": amount,
            "currency": "INR",
            "status": status,
            "bank_ref": bank_ref,
            "timestamp": datetime.utcnow().isoformat() + "Z",
        }
    )
    conn.execute(
        """
        INSERT INTO webhook_logs (merchant_id, txn_ref, event_type, target_url, payload_json, delivery_status)
        VALUES (?, ?, ?, ?, ?, 'DELIVERED')
        """,
        (merchant_id, txn_ref, event_type, target_url, payload),
    )
