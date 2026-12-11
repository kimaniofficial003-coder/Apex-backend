# Apex Retail Manager — Multi-Phone Sync & M-Pesa Backend

This lightweight Python/Flask + SQLite server connects your **Owner phone** and **Cashier phones** to a shared database and handles **Safaricom Daraja STK Push** callbacks securely.

## Quick Start
```bash
pip install -r requirements.txt
python server.py
```
For production hosting (Render, Railway, Fly.io, or Ubuntu VPS with HTTPS):
```bash
gunicorn -w 2 -b 0.0.0.0:8080 server:app
```

## Optional Environment Variables (for Live M-Pesa Daraja)
- `DARAJA_ENV` (`sandbox` or `production`)
- `DARAJA_CONSUMER_KEY`
- `DARAJA_CONSUMER_SECRET`
- `DARAJA_SHORTCODE`
- `DARAJA_PASSKEY`
- `DARAJA_CALLBACK_URL` (e.g. `https://your-domain.com/api/mpesa/callback`)
- `APEX_DB_PATH` (defaults to `apex_retail.db`)

## Connecting Phones
1. Deploy this backend on an HTTPS URL.
2. In **Apex Retail Manager**, tap the **Online / Sync** button in the top bar, enter your HTTPS backend URL and a shared **Shop Sync Key**, and tap **Save & Sync**.
