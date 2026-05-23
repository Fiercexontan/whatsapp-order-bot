import os
import gspread
from flask import Flask, request
from twilio.rest import Client
from twilio.twiml.messaging_response import MessagingResponse
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)

# ── Twilio ────────────────────────────────────────────────
TWILIO_SID    = os.getenv("TWILIO_ACCOUNT_SID")
TWILIO_TOKEN  = os.getenv("TWILIO_AUTH_TOKEN")
TWILIO_FROM   = os.getenv("TWILIO_WHATSAPP_FROM")   # e.g. whatsapp:+14155238886
twilio_client = Client(TWILIO_SID, TWILIO_TOKEN)

# ── Google Sheets ─────────────────────────────────────────
SCOPES       = ["https://www.googleapis.com/auth/spreadsheets"]
SHEET_ID     = os.getenv("GOOGLE_SHEET_ID")
creds        = Credentials.from_service_account_file("service_account.json", scopes=SCOPES)
gc           = gspread.authorize(creds)
sheet        = gc.open_by_key(SHEET_ID).sheet1

# ── Status messages sent to customers ────────────────────
STATUS_MESSAGES = {
    "Confirmed": (
        "✅ Hi {name}! Your order #{order_id} has been *confirmed* by {business}.\n"
        "We'll notify you once it's picked up. Thank you for choosing us! 🙏"
    ),
    "Picked Up": (
        "🚚 Great news, {name}! Your order #{order_id} has been *picked up* and is on its way.\n"
        "Estimated delivery: {eta}. Track updates right here on WhatsApp."
    ),
    "In Transit": (
        "📦 Your order #{order_id} is *in transit*, {name}!\n"
        "Our rider is heading to your location. Estimated arrival: {eta}."
    ),
    "Delivered": (
        "🎉 Delivered! Hi {name}, your order #{order_id} has been *successfully delivered*.\n"
        "Thank you for using {business}. We'd love your feedback — reply with a ⭐ rating!"
    ),
    "Delayed": (
        "⏳ Hi {name}, we want to keep you informed — your order #{order_id} is experiencing a *slight delay*.\n"
        "New estimated arrival: {eta}. We apologise for the inconvenience."
    ),
    "Cancelled": (
        "❌ Hi {name}, unfortunately your order #{order_id} has been *cancelled*.\n"
        "Please contact {business} for a refund or to place a new order. Sorry for the inconvenience."
    ),
}

BUSINESS_NAME = os.getenv("BUSINESS_NAME", "Lagos Delivery Co.")


def send_whatsapp(to_number: str, message: str):
    """Send a WhatsApp message via Twilio."""
    twilio_client.messages.create(
        from_=TWILIO_FROM,
        to=f"whatsapp:{to_number}",
        body=message
    )


def notify_all_pending():
    """
    Scan the sheet for rows where Notified = No, send the right
    message, then mark the row as Notified = Yes.

    Expected sheet columns (row 1 = headers):
    A: Order ID  B: Customer Name  C: Phone (+234...)
    D: Status    E: ETA            F: Notified (Yes/No)
    """
    rows = sheet.get_all_records()
    for i, row in enumerate(rows, start=2):          # row 2 onwards (row 1 = headers)
        if str(row.get("Notified", "")).strip().lower() == "yes":
            continue

        status   = str(row.get("Status", "")).strip()
        template = STATUS_MESSAGES.get(status)
        if not template:
            continue

        phone    = str(row.get("Phone", "")).strip()
        name     = str(row.get("Customer Name", "")).strip()
        order_id = str(row.get("Order ID", "")).strip()
        eta      = str(row.get("ETA", "TBD")).strip()

        message = template.format(
            name=name,
            order_id=order_id,
            business=BUSINESS_NAME,
            eta=eta
        )

        try:
            send_whatsapp(phone, message)
            sheet.update_cell(i, 6, "Yes")   # Column F = Notified
            print(f"[OK] Notified {name} ({phone}) — {status}")
        except Exception as e:
            print(f"[ERR] Failed for {phone}: {e}")


# ── Routes ────────────────────────────────────────────────

@app.route("/notify", methods=["GET"])
def notify():
    """
    Trigger manually or via cron.
    Hit GET /notify to scan the sheet and send pending messages.
    """
    notify_all_pending()
    return "Notifications sent.", 200


@app.route("/webhook", methods=["POST"])
def webhook():
    """
    Receive inbound WhatsApp messages from customers.
    Replies with order status when they send their Order ID.
    """
    incoming = request.form.get("Body", "").strip().upper()
    sender   = request.form.get("From", "").replace("whatsapp:", "")
    resp     = MessagingResponse()

    if incoming.startswith("ORDER"):
        # Customer texted their order ID e.g. "ORDER-001"
        rows = sheet.get_all_records()
        match = next((r for r in rows if str(r.get("Order ID","")).upper() == incoming), None)
        if match:
            reply = (
                f"📦 *Order Status Update*\n\n"
                f"Order ID: {match['Order ID']}\n"
                f"Status: {match['Status']}\n"
                f"ETA: {match.get('ETA', 'TBD')}\n\n"
                f"Reply HELP for assistance."
            )
        else:
            reply = f"Sorry, we couldn't find order *{incoming}*. Please check the ID and try again."
    elif incoming == "HELP":
        reply = (
            f"👋 Welcome to *{BUSINESS_NAME}* support!\n\n"
            f"• Send your *Order ID* (e.g. ORDER-001) to check your status\n"
            f"• Reply TRACK for live updates\n"
            f"• Call us for urgent issues\n\n"
            f"We're here 24/7 🕐"
        )
    else:
        reply = (
            f"Hi! 👋 Welcome to *{BUSINESS_NAME}*.\n"
            f"Send your *Order ID* to check your delivery status.\n"
            f"Example: ORDER-001\n\nReply HELP for more options."
        )

    resp.message(reply)
    return str(resp), 200


@app.route("/", methods=["GET"])
def index():
    return f"<h2>{BUSINESS_NAME} WhatsApp Bot — Running ✅</h2>", 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)