import os
import json
import hmac
import hashlib
import secrets
import logging
import html
import urllib.request
import urllib.error
from urllib.parse import parse_qs, quote
from datetime import datetime, timedelta, timezone

import razorpay
import firebase_admin
from firebase_admin import credentials, auth, firestore
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import RedirectResponse, HTMLResponse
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
PUBLIC_PAYMENT_API_URL = os.environ.get(
    "PUBLIC_PAYMENT_API_URL", "https://imt-payment-api.onrender.com"
).rstrip("/")
PUBLIC_APP_URL = os.environ.get("PUBLIC_APP_URL", "https://incredmt.com").rstrip("/")
CHECKOUT_SESSION_MINUTES = max(10, int(os.environ.get("CHECKOUT_SESSION_MINUTES", "45")))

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


class RecommendationCreate(BaseModel):
    module: str
    setup_type: str
    symbol: str
    direction: str = "LONG"
    timeframe: str
    entry: float
    stop_loss: float
    target_1: float
    target_2: float
    rationale: str = ""
    risk_note: str = ""
    expiry_at: str | None = None


class RecommendationLevelUpdate(BaseModel):
    entry: float | None = None
    stop_loss: float | None = None
    target_1: float | None = None
    target_2: float | None = None
    rationale: str | None = None


class MarketPriceUpdate(BaseModel):
    symbol: str
    price: float
    atr: float | None = None
    trend_reversal: bool = False
    session_closed: bool = False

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
    try:
        amount = int(plan["amount"])
        duration_days = int(plan["duration_days"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(status_code=500, detail="Plan configuration is invalid")
    if amount <= 0 or duration_days <= 0:
        raise HTTPException(status_code=500, detail="Plan amount or duration is invalid")

    receipt = f"imt_{user['uid'][:10]}_{int(datetime.now(timezone.utc).timestamp())}_{secrets.token_hex(3)}"
    order = razorpay_client.order.create({
        "amount": amount,
        "currency": "INR",
        "receipt": receipt,
        "notes": {"firebase_uid": user["uid"], "plan_id": data.plan_id},
    })
    checkout_token = secrets.token_urlsafe(32)
    checkout_token_hash = hashlib.sha256(checkout_token.encode("utf-8")).hexdigest()
    checkout_expires_at = datetime.now(timezone.utc) + timedelta(minutes=CHECKOUT_SESSION_MINUTES)
    db.collection("payment_orders").document(order["id"]).set({
        "uid": user["uid"],
        "plan_id": data.plan_id,
        "plan_name": str(plan.get("name", data.plan_id)),
        "amount": amount,
        "currency": "INR",
        "duration_days": duration_days,
        "status": "created",
        "checkout_token_hash": checkout_token_hash,
        "checkout_expires_at": checkout_expires_at,
        "created_at": firestore.SERVER_TIMESTAMP,
    })
    checkout_url = (
        f"{PUBLIC_PAYMENT_API_URL}/checkout/{quote(order['id'], safe='')}"
        f"?token={quote(checkout_token, safe='')}"
    )
    return {"order_id": order["id"], "amount": amount, "currency": "INR", "key_id": RAZORPAY_KEY_ID, "checkout_url": checkout_url}


def activate_subscription(order_id, payment_id):
    """Atomically activate a plan once per paid Razorpay order."""
    transaction = db.transaction()
    order_ref = db.collection("payment_orders").document(order_id)

    @firestore.transactional
    def _activate(txn):
        order_doc = order_ref.get(transaction=txn)
        if not order_doc.exists:
            raise HTTPException(status_code=404, detail="Payment order not found")
        order_data = order_doc.to_dict() or {}
        if order_data.get("status") == "paid":
            return {"activated": False, "already_paid": True}

        uid = order_data.get("uid")
        if not uid:
            raise HTTPException(status_code=400, detail="Payment order has no associated user")
        plan_id = order_data.get("plan_id")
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

        duration_days = int(plan.get("duration_days", 0))
        if duration_days <= 0:
            raise HTTPException(status_code=500, detail="Plan duration is invalid")
        user_ref = db.collection("users").document(uid)
        user_doc = user_ref.get(transaction=txn)
        existing = user_doc.to_dict() if user_doc.exists else {}
        subscriptions = (existing or {}).get("subscriptions", {}) or {}
        current = subscriptions.get(module_key, {}) or {}
        old_expiry = current.get("expires_at")
        now = datetime.now(timezone.utc)
        start_at = old_expiry if old_expiry and old_expiry > now else now
        expiry = start_at + timedelta(days=duration_days)
        subscriptions[module_key] = {
            "status": "active", "plan_id": plan_id,
            "expires_at": expiry, "last_payment_id": payment_id,
        }
        txn.set(user_ref, {"subscriptions": subscriptions, "last_payment_id": payment_id}, merge=True)
        txn.update(order_ref, {
            "status": "paid", "payment_id": payment_id,
            "paid_at": firestore.SERVER_TIMESTAMP,
            "activated_module": module_key, "expires_at": expiry,
        })
        return {"activated": True, "already_paid": False, "module": module_key, "expires_at": expiry}

    return _activate(transaction)


@app.get("/checkout/{order_id}", response_class=HTMLResponse)
def hosted_checkout(order_id: str, token: str):
    """Render Razorpay Checkout as a full-page, top-level browser experience."""
    order_doc = db.collection("payment_orders").document(order_id).get()
    if not order_doc.exists:
        raise HTTPException(status_code=404, detail="Checkout session not found")
    order_data = order_doc.to_dict() or {}
    supplied_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    stored_hash = order_data.get("checkout_token_hash", "")
    if not stored_hash or not hmac.compare_digest(stored_hash, supplied_hash):
        raise HTTPException(status_code=403, detail="Checkout link is invalid or expired")

    if order_data.get("status") == "paid":
        return HTMLResponse(f"""<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Payment complete</title></head>
        <body style="margin:0;background:#f4f7fb;font-family:Inter,Arial,sans-serif;color:#142033;display:grid;place-items:center;min-height:100vh;padding:24px;box-sizing:border-box">
        <main style="max-width:480px;background:white;border:1px solid #e2e8f0;border-radius:22px;padding:32px;text-align:center;box-shadow:0 16px 50px rgba(15,23,42,.08)">
        <div style="font-size:42px;color:#059669">✓</div><h1 style="margin:12px 0">Payment already confirmed</h1><p>Your subscription has already been activated.</p>
        <a style="display:inline-block;background:#047857;color:white;padding:14px 22px;border-radius:12px;text-decoration:none;font-weight:700" href="{html.escape(PUBLIC_APP_URL, quote=True)}">Return to Incredible Market Terminal</a></main></body></html>""")

    checkout_expiry = order_data.get("checkout_expires_at")
    if checkout_expiry and checkout_expiry <= datetime.now(timezone.utc):
        raise HTTPException(status_code=410, detail="This secure checkout link has expired. Return to the app and create a new checkout.")

    plan = PLANS.get(order_data.get("plan_id"), {})
    plan_name = str(order_data.get("plan_name") or plan.get("name") or "Scanner subscription")
    amount = int(order_data.get("amount", 0))
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Invalid checkout amount")
    amount_display = f"₹{amount / 100:,.2f}"
    config = {
        "key": RAZORPAY_KEY_ID,
        "amount": amount,
        "currency": order_data.get("currency", "INR"),
        "name": "Incredible Market Terminal",
        "description": plan_name,
        "order_id": order_id,
        "verify_url": f"{PUBLIC_PAYMENT_API_URL}/verify-payment-checkout",
        "status_url": f"{PUBLIC_PAYMENT_API_URL}/checkout-status/{quote(order_id, safe='')}?token={quote(token, safe='')}",
        "return_url": PUBLIC_APP_URL,
        "amount_display": amount_display,
        "plan_name": plan_name,
    }
    config_json = json.dumps(config, ensure_ascii=False).replace("</", "<\\/")

    page = r'''<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0b1728"><title>Secure Checkout | Incredible Market Terminal</title>
<style>
:root{color-scheme:light;font-family:Inter,ui-sans-serif,system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}
*{box-sizing:border-box}body{margin:0;min-height:100vh;background:radial-gradient(circle at 10% 0%,#e6f4ef 0,transparent 32%),#f3f6fb;color:#122033}
.shell{max-width:980px;margin:0 auto;padding:34px 22px 50px}.brand{display:flex;align-items:center;gap:12px;margin-bottom:30px}.logo{width:42px;height:42px;border-radius:13px;background:linear-gradient(135deg,#0f766e,#10b981);display:grid;place-items:center;color:white;font-weight:900;font-size:18px;box-shadow:0 8px 20px #0f766e33}.brand-name{font-weight:800;letter-spacing:-.3px}.brand-sub{font-size:12px;color:#718096;margin-top:2px}
.layout{display:grid;grid-template-columns:1.1fr .9fr;gap:22px;align-items:start}.panel{background:white;border:1px solid #e2e8f0;border-radius:22px;box-shadow:0 16px 45px rgba(15,23,42,.07);overflow:hidden}.intro{padding:30px}.eyebrow{font-size:12px;text-transform:uppercase;letter-spacing:1.4px;color:#0f8a70;font-weight:800}.intro h1{font-size:30px;line-height:1.15;letter-spacing:-1px;margin:12px 0}.intro p{color:#64748b;line-height:1.65;margin:0}.features{display:grid;gap:15px;margin-top:28px}.feature{display:flex;gap:12px;align-items:flex-start;color:#475569;font-size:14px}.tick{width:24px;height:24px;flex:none;border-radius:50%;background:#e7f7f1;color:#047857;display:grid;place-items:center;font-weight:800}.summary{padding:26px}.summary h2{font-size:17px;margin:0 0 20px}.plan{border:1px solid #e5eaf0;background:#f8fafc;border-radius:15px;padding:17px}.plan-label{font-size:13px;color:#64748b}.plan-name{font-weight:750;margin-top:5px}.price{font-size:30px;font-weight:850;letter-spacing:-.8px;color:#047857;margin-top:10px}.price small{font-size:13px;font-weight:600;color:#64748b;letter-spacing:0}.rule{height:1px;background:#edf1f5;margin:20px 0}.total{display:flex;justify-content:space-between;font-weight:700}.secure{font-size:12px;color:#718096;line-height:1.6;margin-top:18px}.paybtn{width:100%;border:0;border-radius:13px;padding:16px 18px;background:linear-gradient(135deg,#047857,#059669);color:white;font-size:16px;font-weight:800;cursor:pointer;box-shadow:0 8px 20px #05966933}.paybtn:disabled{opacity:.6;cursor:wait}.status{display:none;margin-top:14px;border-radius:12px;padding:13px 14px;font-size:13px;line-height:1.5}.status.show{display:block}.status.info{background:#eff6ff;color:#1d4ed8}.status.error{background:#fff1f2;color:#be123c}.status.success{background:#ecfdf5;color:#047857}.back{display:inline-block;margin-top:18px;color:#475569;text-decoration:none;font-size:13px;font-weight:650}.footer{text-align:center;color:#94a3b8;font-size:12px;margin-top:25px}
@media(max-width:720px){.shell{padding:20px 14px 34px}.brand{margin-bottom:20px}.layout{grid-template-columns:1fr;gap:15px}.intro{padding:23px}.intro h1{font-size:26px}.summary{padding:22px}.features{margin-top:20px}}
</style></head>
<body><div class="shell"><header class="brand"><div class="logo">IM</div><div><div class="brand-name">Incredible Market Terminal</div><div class="brand-sub">Secure subscription checkout</div></div></header>
<div class="layout"><section class="panel intro"><div class="eyebrow">Secure payment</div><h1>Complete your subscription</h1><p>You are one step away from unlocking your scanner. Payments are securely processed by Razorpay. Your access is enabled only after payment verification.</p>
<div class="features"><div class="feature"><span class="tick">✓</span><span>Secure payment processing by Razorpay</span></div><div class="feature"><span class="tick">✓</span><span>UPI, Net Banking, cards and other methods available when enabled on your Razorpay account</span></div><div class="feature"><span class="tick">✓</span><span>Subscription access is activated after server-side payment verification</span></div></div></section>
<section class="panel summary"><h2>Order summary</h2><div class="plan"><div class="plan-label">Selected subscription</div><div class="plan-name" id="plan-name"></div><div class="price" id="price"></div></div><div class="rule"></div><div class="total"><span>Total payable</span><span id="total"></span></div><p class="secure">🔒 Your payment details are handled by Razorpay. Do not close this page while payment confirmation is in progress.</p>
<button class="paybtn" id="pay-button" type="button">Pay securely with Razorpay</button><button class="paybtn" id="check-button" type="button" style="margin-top:10px;background:#eef5f3;color:#047857;box-shadow:none;border:1px solid #d7e9e2;font-size:14px;padding:13px">Check payment status</button><div id="status" class="status info" aria-live="polite"></div><a class="back" href="__RETURN_URL__">← Return to Incredible Market Terminal</a></section></div>
<div class="footer">Incredible Market Terminal · Secure checkout</div></div>
<script src="https://checkout.razorpay.com/v1/checkout.js"></script>
<script>
const cfg = __CONFIG_JSON__;
const statusBox = document.getElementById('status');
const payButton = document.getElementById('pay-button');
const checkButton = document.getElementById('check-button');
let paymentResponseReceived = false;
document.getElementById('plan-name').textContent = cfg.plan_name;
document.getElementById('price').innerHTML = cfg.amount_display + ' <small>INR</small>';
document.getElementById('total').textContent = cfg.amount_display;
function showStatus(message, kind){statusBox.textContent=message;statusBox.className='status show '+kind;}
function paymentConfirmed(){
  showStatus('Payment confirmed and your subscription has been activated. Switch back to your original Incredible Market Terminal tab and tap “Refresh subscription access”.','success');
  payButton.disabled=true;payButton.textContent='Payment successful';checkButton.disabled=true;
}
async function checkPaymentStatus(){
  checkButton.disabled=true;checkButton.textContent='Checking…';
  try{
    const response=await fetch(cfg.status_url,{method:'GET',cache:'no-store'});
    const body=await response.json().catch(()=>({}));
    if(!response.ok)throw new Error(body.detail||('Status check failed (HTTP '+response.status+')'));
    if(body.status==='paid'){paymentConfirmed();return;}
    if(body.status==='expired'){showStatus('This checkout link has expired. Return to the app and create a new checkout. If you already paid, do not pay again until support checks it.','error');return;}
    showStatus('Payment is not confirmed yet. If you just completed payment, wait a few seconds and check again. Do not pay again while the status is pending.','info');
  }catch(error){
    showStatus('Could not check payment status: '+error.message+'. Please retry the status check.','error');
  }finally{
    if(!statusBox.classList.contains('success')){
      checkButton.disabled=false;
      checkButton.textContent='Check payment status';
    }
  }
}
async function verifyPayment(response){
  paymentResponseReceived=true;payButton.disabled=true;payButton.textContent='Verifying payment…';
  showStatus('Payment received. Verifying securely and activating your subscription…','info');
  try{
    const result=await fetch(cfg.verify_url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({razorpay_order_id:response.razorpay_order_id,razorpay_payment_id:response.razorpay_payment_id,razorpay_signature:response.razorpay_signature})});
    const body=await result.json().catch(()=>({}));
    if(!result.ok)throw new Error(body.detail||('Verification failed (HTTP '+result.status+')'));
    paymentConfirmed();
  }catch(error){
    showStatus('Payment may have been received, but confirmation is still pending. Do not pay again. Use “Check payment status” again shortly. '+error.message,'error');
    checkButton.disabled=false;
  }
}
payButton.addEventListener('click', function(){
  if(typeof Razorpay === 'undefined'){showStatus('Secure checkout could not load. Check your internet connection and reload this page.', 'error');return;}
  payButton.disabled=true;payButton.textContent='Opening secure checkout…';
  const options={
    key:cfg.key,amount:cfg.amount,currency:cfg.currency,name:cfg.name,
    description:cfg.description,order_id:cfg.order_id,
    handler:verifyPayment,
    modal:{ondismiss:function(){
      if(!paymentResponseReceived){payButton.disabled=false;payButton.textContent='Pay securely with Razorpay';}
      showStatus('Checkout was closed. If you completed a payment, use “Check payment status” before trying again.','info');
    }},
    theme:{color:'#047857'},
    retry:{enabled:true}
  };
  const checkout=new Razorpay(options);
  checkout.on('payment.failed',function(response){
    const err=response&&response.error?response.error:{};
    paymentResponseReceived=false;payButton.disabled=false;payButton.textContent='Try payment again';
    showStatus('Payment was not completed: '+(err.description||err.reason||'Please choose another available payment method.'),'error');
  });
  checkout.open();
});
checkButton.addEventListener('click',checkPaymentStatus);
document.addEventListener('visibilitychange',function(){if(!document.hidden){checkPaymentStatus();}});
</script></body></html>'''
    page = page.replace("__CONFIG_JSON__", config_json)
    page = page.replace("__RETURN_URL__", html.escape(PUBLIC_APP_URL, quote=True))
    return HTMLResponse(page)


@app.get("/checkout-status/{order_id}")
def checkout_status(order_id: str, token: str):
    """Expose only payment state to the holder of the secure checkout link."""
    order_doc = db.collection("payment_orders").document(order_id).get()
    if not order_doc.exists:
        raise HTTPException(status_code=404, detail="Checkout session not found")
    order_data = order_doc.to_dict() or {}
    supplied_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    stored_hash = order_data.get("checkout_token_hash", "")
    if not stored_hash or not hmac.compare_digest(stored_hash, supplied_hash):
        raise HTTPException(status_code=403, detail="Checkout session is invalid.")
    if order_data.get("status") == "paid":
        return {"status": "paid", "module": order_data.get("activated_module")}
    expiry = order_data.get("checkout_expires_at")
    if expiry and expiry <= datetime.now(timezone.utc):
        return {"status": "expired"}
    return {"status": order_data.get("status", "pending")}


@app.post("/verify-payment-checkout")
def verify_payment_checkout(data: PaymentVerification):
    """Verify a Razorpay Checkout handler response without exposing Firebase tokens."""
    order_ref = db.collection("payment_orders").document(data.razorpay_order_id)
    order_doc = order_ref.get()
    if not order_doc.exists:
        raise HTTPException(status_code=404, detail="Payment order not found")
    order_data = order_doc.to_dict() or {}

    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode("utf-8"),
        f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected, data.razorpay_signature):
        raise HTTPException(status_code=400, detail="Payment signature could not be verified")

    if order_data.get("status") == "paid":
        if order_data.get("payment_id") != data.razorpay_payment_id:
            raise HTTPException(status_code=409, detail="This order has already been paid with a different payment.")
        return {"success": True, "message": "Subscription is already active", "already_activated": True}

    if not order_data.get("uid") or not order_data.get("plan_id"):
        raise HTTPException(status_code=400, detail="Payment order is missing subscription details")

    payment = razorpay_client.payment.fetch(data.razorpay_payment_id)
    if payment.get("order_id") != data.razorpay_order_id:
        raise HTTPException(status_code=400, detail="Payment does not belong to this order")
    if int(payment.get("amount", 0)) != int(order_data.get("amount", 0)):
        raise HTTPException(status_code=400, detail="Payment amount does not match the order")
    if payment.get("currency") != order_data.get("currency", "INR"):
        raise HTTPException(status_code=400, detail="Payment currency does not match the order")

    if payment.get("status") == "authorized":
        try:
            payment = razorpay_client.payment.capture(
                data.razorpay_payment_id,
                {"amount": int(order_data["amount"]), "currency": order_data.get("currency", "INR")},
            )
        except Exception as exc:
            logger.exception("Capture failed for order %s", data.razorpay_order_id)
            raise HTTPException(
                status_code=409,
                detail="Payment is authorised but capture is still pending. Do not pay again; contact support.",
            ) from exc

    if payment.get("status") != "captured":
        raise HTTPException(
            status_code=409,
            detail=f"Payment is not captured yet (status: {payment.get('status', 'unknown')}). Do not retry payment until status is checked.",
        )

    activation = activate_subscription(data.razorpay_order_id, data.razorpay_payment_id)
    logger.info(
        "Checkout verification complete: order=%s plan=%s activated=%s",
        data.razorpay_order_id,
        order_data.get("plan_id"),
        activation.get("activated", False),
    )
    return {"success": True, "message": "Payment verified and subscription active", "already_activated": not activation.get("activated", False)}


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

    activation = activate_subscription(data.razorpay_order_id, data.razorpay_payment_id)
    return {"success": True, "message": "Subscription active", "already_activated": not activation.get("activated", False)}


# ---------- Razorpay browser callback (mobile-safe redirect flow) ----------

@app.post("/razorpay-callback")
async def razorpay_callback(request: Request):
    logger.info("Razorpay browser callback received")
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
            url=f"{PUBLIC_APP_URL}/?payment=success",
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
    logger.info("Razorpay webhook received; payload_bytes=%s", len(body))
    signature = request.headers.get("X-Razorpay-Signature", "")
    expected = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise HTTPException(status_code=400, detail="Invalid webhook signature")
    try:
        event = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise HTTPException(status_code=400, detail="Invalid webhook JSON")
    if event.get("event") == "payment.captured":
        payment = event.get("payload", {}).get("payment", {}).get("entity", {})
        order_id = payment.get("order_id")
        if not order_id:
            logger.warning("payment.captured webhook had no order_id")
            return {"received": True, "activated": False}

        order_ref = db.collection("payment_orders").document(order_id)
        order_doc = order_ref.get()
        if not order_doc.exists:
            logger.warning("payment.captured webhook order not found: %s", order_id)
            raise HTTPException(status_code=404, detail="Payment order not found")

        order_data = order_doc.to_dict() or {}
        if order_data.get("status") == "paid":
            logger.info("Webhook duplicate ignored; order already paid: %s", order_id)
            return {"received": True, "activated": True, "duplicate": True}

        if payment.get("status") != "captured":
            logger.warning("Webhook payment status not captured for order %s", order_id)
            return {"received": True, "activated": False}
        if payment.get("currency") != "INR":
            raise HTTPException(status_code=400, detail="Payment currency mismatch")
        if int(payment.get("amount", 0)) != int(order_data.get("amount", 0)):
            raise HTTPException(status_code=400, detail="Payment amount mismatch")

        activate_subscription(order_id, payment["id"])
        logger.info(
            "Webhook activated subscription: order=%s plan=%s",
            order_id,
            order_data.get("plan_id"),
        )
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

# ---------- Recommendation review, publishing and automatic exit alerts ----------

VALID_MODULES = {"fno_index", "swing", "investment"}
VALID_SETUP_TYPES = {"intraday", "positional", "swing", "investment"}

def _active_module_for_user(uid: str, module_key: str) -> bool:
    user_doc = db.collection("users").document(uid).get()
    if not user_doc.exists:
        return False
    sub = ((user_doc.to_dict() or {}).get("subscriptions", {}) or {}).get(module_key, {}) or {}
    expiry = sub.get("expires_at")
    return sub.get("status") == "active" and expiry is not None and expiry > datetime.now(timezone.utc)

def _recommendation_dict(doc):
    data = doc.to_dict() or {}
    data["id"] = doc.id
    for key in ("created_at", "published_at", "updated_at", "closed_at", "expiry_at"):
        value = data.get(key)
        if hasattr(value, "isoformat"):
            data[key] = value.isoformat()
    return data

@app.post("/recommendations")
def create_recommendation(data: RecommendationCreate, authorization: str = Header(None)):
    require_admin(authorization)
    if data.module not in VALID_MODULES or data.setup_type not in VALID_SETUP_TYPES:
        raise HTTPException(status_code=422, detail="Invalid module or setup type")
    if data.direction not in {"LONG", "SHORT"}:
        raise HTTPException(status_code=422, detail="Direction must be LONG or SHORT")
    vals = [data.entry, data.stop_loss, data.target_1, data.target_2]
    if not all(float(v) > 0 for v in vals):
        raise HTTPException(status_code=422, detail="All price levels must be positive")
    if data.direction == "LONG" and not (data.stop_loss < data.entry < data.target_1 < data.target_2):
        raise HTTPException(status_code=422, detail="For LONG: SL < Entry < Target 1 < Target 2 is required")
    if data.direction == "SHORT" and not (data.stop_loss > data.entry > data.target_1 > data.target_2):
        raise HTTPException(status_code=422, detail="For SHORT: SL > Entry > Target 1 > Target 2 is required")
    doc = db.collection("recommendations").document()
    payload = data.model_dump() if hasattr(data, "model_dump") else data.dict()
    payload.update({
        "status": "pending", "created_by": require_admin(authorization)["uid"],
        "created_at": firestore.SERVER_TIMESTAMP, "updated_at": firestore.SERVER_TIMESTAMP,
        "high_water": data.entry, "low_water": data.entry,
        "trailing_stop": data.stop_loss, "t1_alerted": False, "t2_alerted": False,
        "sl_alerted": False, "reversal_alerted": False, "session_close_alerted": False,
        "last_price": data.entry,
    })
    doc.set(payload)
    return {"success": True, "recommendation": _recommendation_dict(doc.get())}

@app.get("/recommendations/admin")
def admin_recommendations(authorization: str = Header(None)):
    require_admin(authorization)
    docs = db.collection("recommendations").order_by("created_at", direction=firestore.Query.DESCENDING).limit(250).stream()
    return {"recommendations": [_recommendation_dict(d) for d in docs]}

@app.post("/recommendations/{recommendation_id}/approve")
def approve_recommendation(recommendation_id: str, authorization: str = Header(None)):
    admin = require_admin(authorization)
    ref = db.collection("recommendations").document(recommendation_id)
    doc = ref.get()
    if not doc.exists:
        raise HTTPException(status_code=404, detail="Recommendation not found")
    if (doc.to_dict() or {}).get("status") not in {"pending", "rejected"}:
        raise HTTPException(status_code=409, detail="Only pending or rejected recommendations can be published")
    ref.update({"status":"published","published_by":admin["uid"],"published_at":firestore.SERVER_TIMESTAMP,"updated_at":firestore.SERVER_TIMESTAMP})
    return {"success":True,"status":"published"}

@app.post("/recommendations/{recommendation_id}/reject")
def reject_recommendation(recommendation_id: str, authorization: str = Header(None)):
    require_admin(authorization)
    ref=db.collection("recommendations").document(recommendation_id)
    if not ref.get().exists:
        raise HTTPException(status_code=404,detail="Recommendation not found")
    ref.update({"status":"rejected","updated_at":firestore.SERVER_TIMESTAMP})
    return {"success":True,"status":"rejected"}

@app.patch("/recommendations/{recommendation_id}/levels")
def update_recommendation_levels(recommendation_id: str, data: RecommendationLevelUpdate, authorization: str = Header(None)):
    require_admin(authorization)
    ref=db.collection("recommendations").document(recommendation_id)
    doc=ref.get()
    if not doc.exists:
        raise HTTPException(status_code=404,detail="Recommendation not found")
    old=doc.to_dict() or {}
    updates=(data.model_dump(exclude_unset=True) if hasattr(data,"model_dump") else data.dict(exclude_unset=True))
    merged={**old,**updates}
    direction=merged.get("direction","LONG")
    e,sl,t1,t2=[float(merged[k]) for k in ("entry","stop_loss","target_1","target_2")]
    valid=(sl<e<t1<t2) if direction=="LONG" else (sl>e>t1>t2)
    if not valid:
        raise HTTPException(status_code=422,detail="Price levels are inconsistent with trade direction")
    updates["updated_at"]=firestore.SERVER_TIMESTAMP
    updates["levels_revised_at"]=firestore.SERVER_TIMESTAMP
    ref.update(updates)
    return {"success":True,"updated":True}

@app.post("/recommendations/{recommendation_id}/close")
def close_recommendation(recommendation_id: str, authorization: str = Header(None)):
    require_admin(authorization)
    ref=db.collection("recommendations").document(recommendation_id)
    if not ref.get().exists:
        raise HTTPException(status_code=404,detail="Recommendation not found")
    ref.update({"status":"closed","closed_at":firestore.SERVER_TIMESTAMP,"updated_at":firestore.SERVER_TIMESTAMP})
    return {"success":True,"status":"closed"}

@app.get("/recommendations")
def subscriber_recommendations(authorization: str = Header(None)):
    user=verify_user(authorization)
    user_doc=db.collection("users").document(user["uid"]).get()
    subscriptions=(user_doc.to_dict() or {}).get("subscriptions",{}) if user_doc.exists else {}
    now=datetime.now(timezone.utc)
    active=[]
    for module, sub in (subscriptions or {}).items():
        sub=sub or {}
        expiry=sub.get("expires_at")
        if module in VALID_MODULES and sub.get("status")=="active" and expiry is not None and expiry>now:
            active.append(module)
    if not active:
        raise HTTPException(status_code=403,detail="An active scanner subscription is required")
    results=[]
    for module in active:
        docs=db.collection("recommendations").where("module","==",module).where("status","in",["published","closed"]).limit(100).stream()
        results.extend(_recommendation_dict(d) for d in docs)
    results.sort(key=lambda x:x.get("published_at") or "",reverse=True)
    return {"recommendations":results}

@app.post("/recommendations/market-update")
def update_recommendation_market_price(data: MarketPriceUpdate, authorization: str = Header(None)):
    """Trusted scanner/admin price feed; evaluates exit rules and writes idempotent alerts."""
    require_admin(authorization)
    if data.price <= 0:
        raise HTTPException(status_code=422,detail="Price must be positive")
    matches=db.collection("recommendations").where("symbol","==",data.symbol.strip().upper()).where("status","==","published").stream()
    created=[]
    for doc in matches:
        rec=doc.to_dict() or {}
        direction=rec.get("direction","LONG")
        price=float(data.price)
        high=max(float(rec.get("high_water",rec.get("entry",price))),price)
        low=min(float(rec.get("low_water",rec.get("entry",price))),price)
        sl=float(rec["stop_loss"]); entry=float(rec["entry"]); t1=float(rec["target_1"]); t2=float(rec["target_2"])
        trail=float(rec.get("trailing_stop",sl))
        if data.atr and data.atr>0:
            candidate=high-2.0*data.atr if direction=="LONG" else low+2.0*data.atr
            trail=max(trail,candidate) if direction=="LONG" else min(trail,candidate)
        ref=doc.reference
        ref.update({"last_price":price,"high_water":high,"low_water":low,"trailing_stop":trail,"updated_at":firestore.SERVER_TIMESTAMP})
        events=[]
        if direction=="LONG":
            if price<=sl and not rec.get("sl_alerted"): events.append(("STOP_LOSS","Stop-loss triggered",True))
            elif price<=trail and trail>sl and not rec.get("trailing_alerted"): events.append(("TRAILING_STOP","Trailing stop-loss triggered",True))
            if price>=t1 and not rec.get("t1_alerted"): events.append(("TARGET_1","Target 1 reached — consider partial profit booking",False))
            if price>=t2 and not rec.get("t2_alerted"): events.append(("TARGET_2","Target 2 reached — full exit",True))
        else:
            if price>=sl and not rec.get("sl_alerted"): events.append(("STOP_LOSS","Stop-loss triggered",True))
            elif price>=trail and trail<sl and not rec.get("trailing_alerted"): events.append(("TRAILING_STOP","Trailing stop-loss triggered",True))
            if price<=t1 and not rec.get("t1_alerted"): events.append(("TARGET_1","Target 1 reached — consider partial profit booking",False))
            if price<=t2 and not rec.get("t2_alerted"): events.append(("TARGET_2","Target 2 reached — full exit",True))
        if data.trend_reversal and not rec.get("reversal_alerted"):
            events.append(("TREND_REVERSAL","Confirmed trend reversal warning",False))
        if data.session_closed and rec.get("setup_type")=="intraday" and not rec.get("session_close_alerted"):
            events.append(("SESSION_CLOSE","Intraday session ended — close the position",True))
        for event, message, closes in events:
            alert_ref=db.collection("recommendation_alerts").document()
            alert_ref.set({"recommendation_id":doc.id,"module":rec.get("module"),"symbol":rec.get("symbol"),"event":event,"message":message,"trigger_price":price,"direction":direction,"created_at":firestore.SERVER_TIMESTAMP,"status":"new"})
            created.append(alert_ref.id)
            flag={"STOP_LOSS":"sl_alerted","TARGET_1":"t1_alerted","TARGET_2":"t2_alerted","TRAILING_STOP":"trailing_alerted","TREND_REVERSAL":"reversal_alerted","SESSION_CLOSE":"session_close_alerted"}.get(event)
            if flag: ref.update({flag:True})
            if closes: ref.update({"status":"closed","closed_at":firestore.SERVER_TIMESTAMP,"close_reason":event})
    return {"success":True,"alerts_created":len(created),"alert_ids":created}

@app.get("/recommendation-alerts")
def subscriber_recommendation_alerts(authorization: str = Header(None)):
    user=verify_user(authorization)
    user_doc=db.collection("users").document(user["uid"]).get()
    subscriptions=(user_doc.to_dict() or {}).get("subscriptions",{}) if user_doc.exists else {}
    now=datetime.now(timezone.utc)
    modules=[]
    for module,sub in (subscriptions or {}).items():
        sub=sub or {}; expiry=sub.get("expires_at")
        if module in VALID_MODULES and sub.get("status")=="active" and expiry is not None and expiry>now:
            modules.append(module)
    if not modules:
        raise HTTPException(status_code=403,detail="Active scanner subscription required")
    alerts=[]
    for module in modules:
        docs=db.collection("recommendation_alerts").where("module","==",module).order_by("created_at",direction=firestore.Query.DESCENDING).limit(100).stream()
        alerts.extend(_recommendation_dict(d) for d in docs)
    alerts.sort(key=lambda x:x.get("created_at") or "",reverse=True)
    return {"alerts":alerts}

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
