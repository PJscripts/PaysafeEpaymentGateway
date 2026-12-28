# PaySafe — E-Payment Processing System

A full-stack **E-Payment Gateway** web application built with **Python (Flask), SQLite, HTML, CSS, and jQuery**. PaySafe simulates an end-to-end online payment processing workflow—including hosted checkout, card tokenization, 3D Secure OTP verification, rule-based fraud detection, refunds, merchant settlements, and role-based dashboards—without real money.

## Features

- **Demo Merchant Storefront & Hosted Checkout** — Supports **Card** (Luhn validation & tokenization), **UPI**, **NetBanking**, and **PaySafe Wallet** with idempotency protection.
- **3D Secure / OTP Verification** — Simulated bank authorization step (Demo OTP: `123456`; any other code simulates a decline).
- **Rule-Based Fraud & Risk Engine** — Configurable SQLite rules for max single-transaction limit (₹1,00,000), high-value risk scoring, and per-minute velocity checks.
- **Role-Based Portals**
  - **Customer:** Wallet balance & top-up, saved tokenized payment methods, transaction history.
  - **Merchant:** Gross/net revenue (after 2% fee), API & secret keys, webhook configuration, full/partial refunds, and settlement batches.
  - **Admin:** Platform analytics, fraud rule toggles, merchant approval/suspension, global transaction monitor, and audit logs.
- **Printable Receipts & Webhook Logs** — Tracks full transaction lifecycle (`PENDING_OTP` → `CAPTURED` / `FAILED` → `REFUNDED` / `PARTIALLY_REFUNDED`).

## Tech Stack

- **Frontend:** HTML5, CSS3, JavaScript, jQuery 3.7.1 (bundled locally for offline use)
- **Backend:** Python 3, Flask, Werkzeug Security
- **Database:** SQLite3 (auto-initialized from `database/schema.sql` on startup)

## Project Structure

```text
E-payment_gateway/
├── app.py                  # Flask entry point & API/page routes
├── requirements.txt        # Python dependencies
├── backend/
│   ├── auth.py             # Session auth & role-based access control
│   └── payment_engine.py   # Luhn check, tokenization, fraud engine, OTP, refunds
├── database/
│   ├── schema.sql          # SQLite database schema
│   └── db.py               # DB initialization & demo seed data
├── static/
│   ├── css/style.css       # Application styles
│   └── js/                 # jQuery, shared helpers & checkout controller
└── templates/              # HTML templates (Storefront, Checkout, Dashboards)
```

## Getting Started

1. **Clone the repository**
   ```bash
   git clone <your-repo-url>
   cd E-payment_gateway
   ```
2. **Create a virtual environment & install dependencies**
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\pip install -r requirements.txt
   ```
3. **Run the application**
   ```powershell
   .\.venv\Scripts\python app.py
   ```
4. **Open in your browser:** `http://127.0.0.1:5000`

## Demo Credentials

| Role | Email | Password |
|------|-------|----------|
| **Customer** | `customer@paysafe.demo` | `demo123` |
| **Merchant** | `merchant@paysafe.demo` | `demo123` |
| **Admin** | `admin@paysafe.demo` | `admin123` |

- **Test Visa Card:** `4111 1111 1111 1111` (Expiry `12/28`, CVV `123`)
- **Demo 3DS OTP:** `123456`
