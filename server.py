import os
import json
import time
import sqlite3
import base64
import requests
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder="static")
CORS(app)

DB_PATH = os.environ.get("APEX_DB_PATH", "apex_retail.db")


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with get_db() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS shop_state (
                shop_key TEXT PRIMARY KEY,
                payload TEXT NOT NULL,
                updated_at INTEGER NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS mpesa_callbacks (
                checkout_request_id TEXT PRIMARY KEY,
                merchant_request_id TEXT,
                result_code INTEGER,
                result_desc TEXT,
                mpesa_receipt TEXT,
                amount REAL,
                phone TEXT,
                raw_json TEXT,
                created_at INTEGER NOT NULL
            )
            """
        )
        conn.commit()


init_db()


@app.get("/")
def index():
    return send_from_directory("static", "index.html")


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "server_time": int(time.time() * 1000)})


@app.get("/api/sync/<shop_key>")
def pull_state(shop_key):
    with get_db() as conn:
        row = conn.execute(
            "SELECT payload, updated_at FROM shop_state WHERE shop_key = ?",
            (shop_key,),
        ).fetchone()
    if not row:
        return jsonify({"found": False, "payload": None, "updated_at": 0})
    return jsonify(
        {
            "found": True,
            "payload": json.loads(row["payload"]),
            "updated_at": row["updated_at"],
        }
    )


@app.post("/api/sync/<shop_key>")
def push_state(shop_key):
    data = request.get_json(silent=True) or {}
    payload = data.get("payload")
    if payload is None:
        return jsonify({"error": "Missing payload"}), 400
    now_ms = int(time.time() * 1000)
    with get_db() as conn:
        conn.execute(
            """
            INSERT INTO shop_state (shop_key, payload, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(shop_key) DO UPDATE SET
                payload = excluded.payload,
                updated_at = excluded.updated_at
            """,
            (shop_key, json.dumps(payload), now_ms),
        )
        conn.commit()
    return jsonify({"ok": True, "updated_at": now_ms})


def get_daraja_token():
    key = os.environ.get("DARAJA_CONSUMER_KEY", "")
    secret = os.environ.get("DARAJA_CONSUMER_SECRET", "")
    env = os.environ.get("DARAJA_ENV", "sandbox")
    if not key or not secret:
        return None
    base = (
        "https://api.safaricom.co.ke"
        if env == "production"
        else "https://sandbox.safaricom.co.ke"
    )
    resp = requests.get(
        f"{base}/oauth/v1/generate?grant_type=client_credentials",
        auth=(key, secret),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json().get("access_token")

@app.route("/")
def index():
    return 'OK', 200
    
@app.post("/api/mpesa/stk-push")
def stk_push():
    body = request.get_json(silent=True) or {}
    phone = str(body.get("phone", "")).strip()
    amount = int(float(body.get("amount", 0)))
    account_ref = str(body.get("accountRef", "APEX")).strip()[:12]
    if not phone or amount <= 0:
        return jsonify({"error": "Valid phone and amount required"}), 400

    token = get_daraja_token()
    shortcode = os.environ.get("DARAJA_SHORTCODE", "")
    passkey = os.environ.get("DARAJA_PASSKEY", "")
    callback_url = os.environ.get("DARAJA_CALLBACK_URL", "")
    env = os.environ.get("DARAJA_ENV", "sandbox")

    if not token or not shortcode or not passkey or not callback_url:
        return (
            jsonify(
                {
                    "error": "Daraja credentials not configured on server. Set DARAJA_CONSUMER_KEY, DARAJA_CONSUMER_SECRET, DARAJA_SHORTCODE, DARAJA_PASSKEY, and DARAJA_CALLBACK_URL."
                }
            ),
            503,
        )

    ts = time.strftime("%Y%m%d%H%M%S")
    password = base64.b64encode(f"{shortcode}{passkey}{ts}".encode()).decode()
    base = (
        "https://api.safaricom.co.ke"
        if env == "production"
        else "https://sandbox.safaricom.co.ke"
    )
    payload = {
        "BusinessShortCode": shortcode,
        "Password": password,
        "Timestamp": ts,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": amount,
        "PartyA": phone,
        "PartyB": shortcode,
        "PhoneNumber": phone,
        "CallBackURL": callback_url,
        "AccountReference": account_ref,
        "TransactionDesc": "Apex Retail Sale",
    }
    resp = requests.post(
        f"{base}/mpesa/stkpush/v1/processrequest",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
        timeout=20,
    )
    return jsonify(resp.json()), resp.status_code


@app.post("/api/mpesa/callback")
def mpesa_callback():
    raw = request.get_json(silent=True) or {}
    stk = raw.get("Body", {}).get("stkCallback", {})
    checkout_id = stk.get("CheckoutRequestID", "")
    merchant_id = stk.get("MerchantRequestID", "")
    code = stk.get("ResultCode", -1)
    desc = stk.get("ResultDesc", "")
    receipt = ""
    amount = 0.0
    phone = ""
    for item in stk.get("CallbackMetadata", {}).get("Item", []):
        n = item.get("Name")
        if n == "MpesaReceiptNumber":
            receipt = str(item.get("Value", ""))
        elif n == "Amount":
            amount = float(item.get("Value", 0) or 0)
        elif n == "PhoneNumber":
            phone = str(item.get("Value", ""))
    if checkout_id:
        with get_db() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO mpesa_callbacks
                (checkout_request_id, merchant_request_id, result_code, result_desc, mpesa_receipt, amount, phone, raw_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    checkout_id,
                    merchant_id,
                    code,
                    desc,
                    receipt,
                    amount,
                    phone,
                    json.dumps(raw),
                    int(time.time() * 1000),
                ),
            )
            conn.commit()
    return jsonify({"ResultCode": 0, "ResultDesc": "Accepted"})


@app.get("/api/mpesa/status/<checkout_request_id>")
def mpesa_status(checkout_request_id):
    with get_db() as conn:
        row = conn.execute(
            "SELECT * FROM mpesa_callbacks WHERE checkout_request_id = ?",
            (checkout_request_id,),
        ).fetchone()
    if not row:
        return jsonify({"pending": True})
    return jsonify(
        {
            "pending": False,
            "result_code": row["result_code"],
            "result_desc": row["result_desc"],
            "mpesa_receipt": row["mpesa_receipt"],
            "amount": row["amount"],
            "phone": row["phone"],
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    app.run(host="0.0.0.0", port=port)
