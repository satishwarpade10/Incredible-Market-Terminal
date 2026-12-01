import os
import json
import hmac
import hashlib
import secrets
import logging
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

import razorpay
import firebase_admin
from firebase_admin import credentials, auth, firestore
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

app = FastAPI(title="Incredible Market Terminal Payment API")
logger = logging.getLogger("imt.email_otp")

# ---------- Configuration ----------

FIREBASE_SERVICE_ACCOUNT_JSON = os.environ.get("FIREBASE_SERVICE_ACCOUNT_JSON")
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET")
ADMIN_UID = os.environ.get("ADMIN_UID")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY")
# Use a sender on a domain verified in Resend. For initial testing only,
# Resend permits onboarding@resend.dev to send to the account owner's address.
RESEND_FROM_EMAIL = os.environ.get("RESEND_FROM_EMAIL", "onboarding@resend.dev")
PLANS = json.loads(os.environ.get("SUBSCRIPTION_PLANS_JSON", "{}"))

if not all([
    FIREBASE_SERVICE_ACCOUNT_JSON,
    RAZORPAY_KEY_ID,
    RAZORPAY_KEY_SECRET,
    RAZORPAY_WEBHOOK_SECRET,
    ADMIN_UID,
]):
    raise RuntimeError("Required environment variables are missing.")

if not firebase_admin._apps:
    service_account = json.loads(FIREBASE_SERVICE_ACCOUNT_JSON)
    cred = credentials.Certificate(service_account)
    firebase_admin.initialize_app(cred)

# Use a dedicated secret in production. Fallback keeps existing deployments
# working while deriving a high-entropy secret from the Firebase private key.
_service_account = json.loads(FIREBASE_SERVICE_ACCOUNT_JSON)
OTP_SECRET = os.environ.get("OTP_SECRET") or hashlib.sha256(
    (_service_account.get("private_key", "") + "|IMT_EMAIL_OTP_V1").encode()
).hexdigest()

db = firestore.client()
razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))

# Browser requests from the Streamlit site need CORS for the OTP endpoints.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://incredible-market-terminal.onrender.com",
        "https://incredmt.com",
        "https://www.incredmt.com",

        
        "http://localhost:8501",
        "http://127.0.0.1:8501",
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# ---------- Authentication ----------

def verify_user(authorization):
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Login required")
    token = authorization.split(" ", 1)[1]
    try:
        return auth.verify_id_token(token)
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid login token")


def require_admin(authorization):
    user = verify_user(authorization)
    if user.get("uid") != ADMIN_UID:
        raise HTTPException(status_code=403, detail="Admin access required")
    return user

# ---------- Models ----------

class OrderRequest(BaseModel):
    plan_id: str


class PaymentVerification(BaseModel):
    razorpay_order_id: str
    razorpay_payment_id: str
    razorpay_signature: str


class StockListRequest(BaseModel):
    stocks: list[str]


class EmailOTPRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)


class EmailOTPVerify(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    otp: str = Field(min_length=6, max_length=6, pattern=r"^\d{6}$")

# ---------- Email OTP helpers ----------

OTP_LIFETIME_MINUTES = 5
OTP_MAX_ATTEMPTS = 5
OTP_RESEND_SECONDS = 60


def _normalise_email(value: str) -> str:
    email = value.strip().lower()
    import re
    if not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(status_code=422, detail="Enter a valid email address")
    return email


def _otp_doc_id(email: str) -> str:
    return hashlib.sha256(_normalise_email(email).encode()).hexdigest()


def _otp_digest(email: str, otp: str, salt: str) -> str:
    message = f"{_normalise_email(email)}|{otp}|{salt}".encode()
    return hmac.new(OTP_SECRET.encode(), message, hashlib.sha256).hexdigest()


def _send_resend_email(to_email: str, otp: str):
    if not RESEND_API_KEY:
        raise HTTPException(status_code=503, detail="Email OTP service is not configured")

    payload = {
        "from": f"Incredible Market Terminal <{RESEND_FROM_EMAIL}>",
        "to": [to_email],
        "subject": "Your Incredible Market Terminal login code",
        "html": (
            "<div style='font-family:Arial,sans-serif;max-width:520px;margin:auto'>"
            "<h2>Incredible Market Terminal</h2>"
            "<p>Your one-time login code is:</p>"
            f"<p style='font-size:32px;font-weight:700;letter-spacing:8px'>{otp}</p>"
            f"<p>This code expires in {OTP_LIFETIME_MINUTES} minutes. Do not share it.</p>"
            "<p>If you did not request this code, you can ignore this email.</p>"
            "</div>"
        ),
    }
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {RESEND_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            # Resend rejects urllib's default User-Agent with HTTP 403 / code 1010.
            "User-Agent": "Incredible-Market-Terminal/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status not in (200, 201, 202):
                raise HTTPException(status_code=502, detail="Email provider rejected the request")
    except urllib.error.HTTPError as exc:
        # Log Resend's rejection reason for diagnosis, but never expose it to the browser.
        try:
            provider_error = exc.read().decode("utf-8", errors="replace")[:1000]
        except Exception:
            provider_error = "<could not read provider response>"
        logger.error(
            "Resend rejected OTP email: HTTP %s; response=%s",
            exc.code,
            provider_error,
        )
        raise HTTPException(
            status_code=502,
            detail="Resend rejected the email request. Check Render application logs for the provider error.",
        ) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        logger.exception("Could not contact Resend email API: %s", getattr(exc, "reason", str(exc)))
        raise HTTPException(status_code=502, detail="Unable to contact the email service") from exc


@app.post("/auth/email/send-otp")
def send_email_otp(data: EmailOTPRequest, request: Request):
    email = _normalise_email(data.email)
    doc_ref = db.collection("email_login_otps").document(_otp_doc_id(email))
    existing = doc_ref.get()
    now = datetime.now(timezone.utc)

    if existing.exists:
        previous = existing.to_dict() or {}
        last_sent = previous.get("last_sent_at")
        if last_sent and (now - last_sent).total_seconds() < OTP_RESEND_SECONDS:
            raise HTTPException(status_code=429, detail="Please wait 60 seconds before requesting another OTP")

    otp = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(16)
    expires_at = now + timedelta(minutes=OTP_LIFETIME_MINUTES)

    # Send first; only store an active OTP if the provider accepted the email.
    _send_resend_email(email, otp)
    doc_ref.set({
        "email": email,
        "otp_hash": _otp_digest(email, otp, salt),
        "salt": salt,
        "expires_at": expires_at,
        "last_sent_at": now,
        "attempts": 0,
        "created_at": firestore.SERVER_TIMESTAMP,
    })
    return {"success": True, "message": "OTP sent. Check your email.", "expires_in_seconds": OTP_LIFETIME_MINUTES * 60}


@app.post("/auth/email/verify-otp")
def verify_email_otp(data: EmailOTPVerify):
    email = _normalise_email(data.email)
    doc_ref = db.collection("email_login_otps").document(_otp_doc_id(email))
    doc = doc_ref.get()
    if not doc.exists:
        raise HTTPException(status_code=400, detail="OTP not found. Request a new OTP.")

    record = doc.to_dict() or {}
    now = datetime.now(timezone.utc)
    expires_at = record.get("expires_at")
    if not expires_at or expires_at <= now:
        doc_ref.delete()
        raise HTTPException(status_code=400, detail="OTP expired. Request a new OTP.")

    attempts = int(record.get("attempts", 0))
    if attempts >= OTP_MAX_ATTEMPTS:
        doc_ref.delete()
        raise HTTPException(status_code=429, detail="Too many incorrect attempts. Request a new OTP.")

    expected = record.get("otp_hash", "")
    supplied = _otp_digest(email, data.otp, record.get("salt", ""))
    if not hmac.compare_digest(expected, supplied):
        doc_ref.update({"attempts": attempts + 1})
        remaining = max(0, OTP_MAX_ATTEMPTS - attempts - 1)
        raise HTTPException(status_code=400, detail=f"Incorrect OTP. Attempts remaining: {remaining}")

    # Auto-provision Firebase account on first verified email login.
    try:
        try:
            firebase_user = auth.get_user_by_email(email)
        except auth.UserNotFoundError:
            firebase_user = auth.create_user(email=email, email_verified=True)
        if not firebase_user.email_verified:
            firebase_user = auth.update_user(firebase_user.uid, email_verified=True)
        custom_token = auth.create_custom_token(firebase_user.uid).decode("utf-8")
    except Exception as exc:
        raise HTTPException(status_code=500, detail="Could not create the secure login session") from exc

    # One-time use: remove the OTP after successful verification.
    doc_ref.delete()
    return {
        "success": True,
        "custom_token": custom_token,
        "uid": firebase_user.uid,
        "email": email,
        "message": "Email verified successfully",
    }

# ---------- Health and plans ----------

@app.get("/")
def home():
    return {"service": "Incredible Market Terminal API", "status": "running"}


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/plans")
def get_plans():
    return {
        plan_id: {
            "name": plan["name"],
            "amount": plan["amount"],
            "duration_days": plan["duration_days"],
        }
        for plan_id, plan in PLANS.items()
    }

# ---------- Create Razorpay order ----------

@app.post("/create-order")
def create_order(data: OrderRequest, authorization: str = Header(None)):
    user = verify_user(authorization)
    plan = PLANS.get(data.plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Invalid plan")
    amount = int(plan["amount"])
    if amount <= 0 or int(plan["duration_days"]) <= 0:
        raise HTTPException(status_code=400, detail="Invalid plan settings")
    order = razorpay_client.order.create({
        "amount": amount,
        "currency": "INR",
        "receipt": f"imt_{user['uid'][:12]}_{int(datetime.now().timestamp())}",
        "notes": {"firebase_uid": user["uid"], "plan_id": data.plan_id},
    })
    db.collection("payment_orders").document(order["id"]).set({
        "uid": user["uid"],
        "plan_id": data.plan_id,
        "amount": amount,
        "status": "created",
        "created_at": firestore.SERVER_TIMESTAMP,
    })
    return {"order_id": order["id"], "amount": amount, "currency": "INR", "key_id": RAZORPAY_KEY_ID}

# ---------- Verify payment ----------

def activate_subscription(order_id, payment_id):
    order_ref = db.collection("payment_orders").document(order_id)
    order_doc = order_ref.get()
    if not order_doc.exists:
        raise HTTPException(status_code=404, detail="Order not found")
    order_data = order_doc.to_dict()
    if order_data.get("status") == "paid":
        return
    plan_id = order_data["plan_id"]
    plan = PLANS.get(plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Plan configuration missing")
    if plan_id.startswith("fno_"):
        module_key = "fno_index"
    elif plan_id.startswith("swing_"):
        module_key = "swing"
    elif plan_id.startswith("investment_"):
        module_key = "investment"
    else:
        raise HTTPException(status_code=400, detail="Unknown subscription plan")

    now = datetime.now(timezone.utc)
    user_ref = db.collection("users").document(order_data["uid"])
    user_doc = user_ref.get()
    existing = user_doc.to_dict() if user_doc.exists else {}
    subscriptions = existing.get("subscriptions", {}) or {}
    current = subscriptions.get(module_key, {}) or {}
    old_expiry = current.get("expires_at")
    start = old_expiry if old_expiry and old_expiry > now else now
    expiry = start + timedelta(days=int(plan["duration_days"]))
    subscriptions[module_key] = {
        "status": "active",
        "plan_id": plan_id,
        "expires_at": expiry,
        "last_payment_id": payment_id,
    }
    user_ref.set({"subscriptions": subscriptions, "last_payment_id": payment_id}, merge=True)
    order_ref.update({"status": "paid", "payment_id": payment_id, "paid_at": firestore.SERVER_TIMESTAMP})


@app.post("/verify-payment")
def verify_payment(data: PaymentVerification, authorization: str = Header(None)):
    user = verify_user(authorization)
    order_ref = db.collection("payment_orders").document(data.razorpay_order_id)
    order_doc = order_ref.get()
    if not order_doc.exists:
        raise HTTPException(status_code=404, detail="Order not found")
    order_data = order_doc.to_dict()
    if order_data["uid"] != user["uid"]:
        raise HTTPException(status_code=403, detail="Order does not belong to you")
    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, data.razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid payment signature")
    payment = razorpay_client.payment.fetch(data.razorpay_payment_id)

    # Validate the payment against the stored order before attempting capture.
    if payment.get("order_id") != data.razorpay_order_id:
        raise HTTPException(status_code=400, detail="Order mismatch")
    if int(payment.get("amount", 0)) != int(order_data["amount"]):
        raise HTTPException(status_code=400, detail="Amount mismatch")
    if payment.get("currency") != "INR":
        raise HTTPException(status_code=400, detail="Payment currency mismatch")

    # Some Razorpay accounts are configured for manual capture. In that case,
    # a successful UPI/netbanking authorization is not yet a captured payment.
    if payment.get("status") == "authorized":
        try:
            payment = razorpay_client.payment.capture(
                data.razorpay_payment_id,
                {
                    "amount": int(order_data["amount"]),
                    "currency": "INR",
                },
            )
        except Exception as exc:
            logger.exception("Razorpay payment capture failed for order %s", data.razorpay_order_id)
            raise HTTPException(
                status_code=409,
                detail="Payment is authorized but could not be captured yet. Please do not pay again; contact support with your payment ID.",
            ) from exc

    if payment.get("status") != "captured":
        raise HTTPException(
            status_code=400,
            detail=f"Payment is not captured (current status: {payment.get('status', 'unknown')}).",
        )

    activate_subscription(data.razorpay_order_id, data.razorpay_payment_id)
    return {"success": True, "message": "Subscription activated"}


# ---------- Razorpay browser callback (mobile-safe redirect flow) ----------

@app.post("/razorpay-callback")
async def razorpay_callback(request: Request):
    """
    Razorpay posts payment_id, order_id and signature here after successful
    authorisation. The order record ties the payment to the Firebase user.
    Signature + Razorpay API status are verified before subscription activation.
    """
    try:
        raw_body = await request.body()
        fields = parse_qs(raw_body.decode("utf-8"), keep_blank_values=True)

        def field_value(name: str):
            values = fields.get(name) or []
            return values[0] if values else None

        payment_id = field_value("razorpay_payment_id")
        order_id = field_value("razorpay_order_id")
        signature = field_value("razorpay_signature")

        if not all([payment_id, order_id, signature]):
            error_description = field_value("error[description]") or "Payment was not completed."
            logger.warning("Razorpay callback returned without successful payment fields: %s", error_description)
            return HTMLResponse(
                "<h2>Payment not completed</h2><p>" +
                error_description.replace("<", "&lt;").replace(">", "&gt;") +
                "</p><p>Return to Incredible Market Terminal and try again if no amount was charged.</p>",
                status_code=400,
            )

        order_ref = db.collection("payment_orders").document(order_id)
        order_doc = order_ref.get()
        if not order_doc.exists:
            raise HTTPException(status_code=404, detail="Payment order not found")
        order_data = order_doc.to_dict()

        expected_signature = hmac.new(
            RAZORPAY_KEY_SECRET.encode(),
            f"{order_id}|{payment_id}".encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected_signature, signature):
            raise HTTPException(status_code=400, detail="Invalid Razorpay payment signature")

        # Idempotent handling: a webhook or earlier callback may already have
        # activated this order.
        if order_data.get("status") != "paid":
            payment = razorpay_client.payment.fetch(payment_id)

            if payment.get("order_id") != order_id:
                raise HTTPException(status_code=400, detail="Payment/order mismatch")
            if int(payment.get("amount", 0)) != int(order_data.get("amount", 0)):
                raise HTTPException(status_code=400, detail="Payment amount mismatch")
            if payment.get("currency") != "INR":
                raise HTTPException(status_code=400, detail="Payment currency mismatch")

            if payment.get("status") == "authorized":
                try:
                    payment = razorpay_client.payment.capture(
                        payment_id,
                        {"amount": int(order_data["amount"]), "currency": "INR"},
                    )
                except Exception as exc:
                    logger.exception("Capture failed in Razorpay callback for order %s", order_id)
                    raise HTTPException(
                        status_code=409,
                        detail="Payment is authorised but capture is pending. Please do not pay again; contact support.",
                    ) from exc

            if payment.get("status") != "captured":
                raise HTTPException(
                    status_code=400,
                    detail=f"Payment not captured (status: {payment.get('status', 'unknown')})",
                )

            activate_subscription(order_id, payment_id)

        logger.info(
            "Razorpay callback verified and subscription activated: order=%s plan=%s",
            order_id,
            order_data.get("plan_id"),
        )
        return RedirectResponse(
            url="https://incredmt.com/?payment=success",
            status_code=303,
        )

    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unexpected error in Razorpay callback")
        return HTMLResponse(
            "<h2>Payment received, but subscription verification needs attention.</h2>"
            "<p>Please do not pay again. Return to Incredible Market Terminal and contact support with your Razorpay payment ID.</p>",
            status_code=500,
        )

# ---------- Razorpay webhook ----------

@app.post("/razorpay-webhook")
async def razorpay_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")
    expected = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    event = json.loads(body)
    if event.get("event") == "payment.captured":
        payment = event["payload"]["payment"]["entity"]
        order_id = payment.get("order_id")
        if order_id:
            order_ref = db.collection("payment_orders").document(order_id)
            order_doc = order_ref.get()
            if order_doc.exists:
                order_data = order_doc.to_dict()
                if int(payment.get("amount", 0)) == int(order_data["amount"]) and order_data.get("status") != "paid":
                    activate_subscription(order_id, payment["id"])
    return {"received": True}

# ---------- Subscriber status ----------

@app.get("/subscription-status")
def subscription_status(authorization: str = Header(None)):
    user = verify_user(authorization)
    user_doc = db.collection("users").document(user["uid"]).get()
    if not user_doc.exists:
        return {"active": False, "subscriptions": {}}
    user_data = user_doc.to_dict()
    subscriptions = user_data.get("subscriptions", {}) or {}
    now = datetime.now(timezone.utc)
    result = {}
    for module_key in ["fno_index", "swing", "investment"]:
        subscription = subscriptions.get(module_key, {}) or {}
        expiry = subscription.get("expires_at")
        active = subscription.get("status") == "active" and expiry is not None and expiry > now
        result[module_key] = {
            "active": active,
            "plan_id": subscription.get("plan_id") if active else None,
            "expires_at": expiry.isoformat() if active else None,
        }
    return {"active": any(item["active"] for item in result.values()), "subscriptions": result}

# ---------- Admin submits daily stock list ----------

@app.post("/submit-stock-list")
def submit_stock_list(data: StockListRequest, authorization: str = Header(None)):
    require_admin(authorization)
    stocks = list(dict.fromkeys(stock.strip().upper() for stock in data.stocks if stock.strip()))
    if not stocks:
        raise HTTPException(status_code=400, detail="Enter at least one stock")
    db.collection("daily_stock_lists").document(datetime.now(timezone.utc).strftime("%Y-%m-%d")).set({
        "stocks": stocks,
        "submitted_at": firestore.SERVER_TIMESTAMP,
    })
    return {"success": True, "count": len(stocks)}

# ---------- Subscriber-only stock list ----------

@app.get("/stock-list")
def get_stock_list(authorization: str = Header(None)):
    user = verify_user(authorization)
    user_doc = db.collection("users").document(user["uid"]).get()
    if not user_doc.exists:
        raise HTTPException(status_code=403, detail="Active subscription required")
    user_data = user_doc.to_dict()
    now = datetime.now(timezone.utc)
    subscriptions = user_data.get("subscriptions", {}) or {}
    has_active_subscription = any(
        (sub or {}).get("status") == "active"
        and (sub or {}).get("expires_at") is not None
        and (sub or {}).get("expires_at") > now
        for sub in subscriptions.values()
    )
    if not has_active_subscription:
        raise HTTPException(status_code=403, detail="Active subscription required")
    today = now.strftime("%Y-%m-%d")
    stock_doc = db.collection("daily_stock_lists").document(today).get()
    if not stock_doc.exists:
        return {"stocks": []}
    return {"stocks": stock_doc.to_dict().get("stocks", [])}
