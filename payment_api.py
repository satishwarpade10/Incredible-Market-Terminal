
import os
import json
import hmac
import hashlib
from datetime import datetime, timedelta, timezone

import razorpay
import firebase_admin
from firebase_admin import credentials, auth, firestore
from fastapi import FastAPI, HTTPException, Header, Request
from pydantic import BaseModel

app = FastAPI(title="Incredible Market Terminal Payment API")

# ---------- Configuration ----------

FIREBASE_SERVICE_ACCOUNT_JSON = os.environ.get(
    "FIREBASE_SERVICE_ACCOUNT_JSON"
)
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET")
ADMIN_UID = os.environ.get("ADMIN_UID")

# Configure plans later using Render environment variables.
PLANS = json.loads(os.environ.get("SUBSCRIPTION_PLANS_JSON", "{}"))

if not all([
    FIREBASE_SERVICE_ACCOUNT_JSON,
    RAZORPAY_KEY_ID,
    RAZORPAY_KEY_SECRET,
    RAZORPAY_WEBHOOK_SECRET,
    ADMIN_UID
]):
    raise RuntimeError("Required environment variables are missing.")

if not firebase_admin._apps:
    service_account = json.loads(FIREBASE_SERVICE_ACCOUNT_JSON)
    cred = credentials.Certificate(service_account)
    firebase_admin.initialize_app(cred)

db = firestore.client()

razorpay_client = razorpay.Client(
    auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET)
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
            "duration_days": plan["duration_days"]
        }
        for plan_id, plan in PLANS.items()
    }


# ---------- Create Razorpay order ----------

@app.post("/create-order")
def create_order(
    data: OrderRequest,
    authorization: str = Header(None)
):
    user = verify_user(authorization)

    plan = PLANS.get(data.plan_id)
    if not plan:
        raise HTTPException(status_code=400, detail="Invalid plan")

    amount = int(plan["amount"])  # Amount in paise

    if amount <= 0 or int(plan["duration_days"]) <= 0:
        raise HTTPException(status_code=400, detail="Invalid plan settings")

    order = razorpay_client.order.create({
        "amount": amount,
        "currency": "INR",
        "receipt": f"imt_{user['uid'][:12]}_{int(datetime.now().timestamp())}",
        "notes": {
            "firebase_uid": user["uid"],
            "plan_id": data.plan_id
        }
    })

    db.collection("payment_orders").document(order["id"]).set({
        "uid": user["uid"],
        "plan_id": data.plan_id,
        "amount": amount,
        "status": "created",
        "created_at": firestore.SERVER_TIMESTAMP
    })

    return {
        "order_id": order["id"],
        "amount": amount,
        "currency": "INR",
        "key_id": RAZORPAY_KEY_ID
    }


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

    if old_expiry and old_expiry > now:
        start = old_expiry
    else:
        start = now

    expiry = start + timedelta(days=int(plan["duration_days"]))

    subscriptions[module_key] = {
        "status": "active",
        "plan_id": plan_id,
        "expires_at": expiry,
        "last_payment_id": payment_id
    }

    user_ref.set({
        "subscriptions": subscriptions,
        "last_payment_id": payment_id
    }, merge=True)

    order_ref.update({
        "status": "paid",
        "payment_id": payment_id,
        "paid_at": firestore.SERVER_TIMESTAMP
    })



@app.post("/verify-payment")
def verify_payment(
    data: PaymentVerification,
    authorization: str = Header(None)
):
    user = verify_user(authorization)

    order_ref = db.collection("payment_orders").document(
        data.razorpay_order_id
    )
    order_doc = order_ref.get()

    if not order_doc.exists:
        raise HTTPException(status_code=404, detail="Order not found")

    order_data = order_doc.to_dict()

    if order_data["uid"] != user["uid"]:
        raise HTTPException(status_code=403, detail="Order does not belong to you")

    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{data.razorpay_order_id}|{data.razorpay_payment_id}".encode(),
        hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(expected, data.razorpay_signature):
        raise HTTPException(status_code=400, detail="Invalid payment signature")

    payment = razorpay_client.payment.fetch(data.razorpay_payment_id)

    if payment.get("status") != "captured":
        raise HTTPException(status_code=400, detail="Payment not captured")

    if payment.get("order_id") != data.razorpay_order_id:
        raise HTTPException(status_code=400, detail="Order mismatch")

    if int(payment.get("amount", 0)) != int(order_data["amount"]):
        raise HTTPException(status_code=400, detail="Amount mismatch")

    activate_subscription(data.razorpay_order_id, data.razorpay_payment_id)

    return {"success": True, "message": "Subscription activated"}


# ---------- Razorpay webhook ----------

@app.post("/razorpay-webhook")
async def razorpay_webhook(request: Request):
    body = await request.body()
    signature = request.headers.get("X-Razorpay-Signature", "")

    expected = hmac.new(
        RAZORPAY_WEBHOOK_SECRET.encode(),
        body,
        hashlib.sha256
    ).hexdigest()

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

                if (
                    int(payment.get("amount", 0)) == int(order_data["amount"])
                    and order_data.get("status") != "paid"
                ):
                    activate_subscription(order_id, payment["id"])

    return {"received": True}


# ---------- Subscriber status ----------


@app.get("/subscription-status")
def subscription_status(authorization: str = Header(None)):
    user = verify_user(authorization)

    user_doc = db.collection("users").document(user["uid"]).get()

    if not user_doc.exists:
        return {
            "active": False,
            "subscriptions": {}
        }

    user_data = user_doc.to_dict()
    subscriptions = user_data.get("subscriptions", {}) or {}
    now = datetime.now(timezone.utc)

    result = {}

    for module_key in ["fno_index", "swing", "investment"]:
        subscription = subscriptions.get(module_key, {}) or {}
        expiry = subscription.get("expires_at")

        active = (
            subscription.get("status") == "active"
            and expiry is not None
            and expiry > now
        )

        result[module_key] = {
            "active": active,
            "plan_id": subscription.get("plan_id") if active else None,
            "expires_at": expiry.isoformat() if active else None
        }

    return {
        "active": any(item["active"] for item in result.values()),
        "subscriptions": result
    }




# ---------- Admin submits daily stock list ----------

@app.post("/submit-stock-list")
def submit_stock_list(
    data: StockListRequest,
    authorization: str = Header(None)
):
    require_admin(authorization)

    stocks = list(dict.fromkeys(
        stock.strip().upper()
        for stock in data.stocks
        if stock.strip()
    ))

    if not stocks:
        raise HTTPException(status_code=400, detail="Enter at least one stock")

    db.collection("daily_stock_lists").document(
        datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ).set({
        "stocks": stocks,
        "submitted_at": firestore.SERVER_TIMESTAMP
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
    expiry = user_data.get("subscription_expiry")

    if (
        user_data.get("subscription_status") != "active"
        or not expiry
        or expiry <= datetime.now(timezone.utc)
    ):
        raise HTTPException(status_code=403, detail="Subscription expired")

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    stock_doc = db.collection("daily_stock_lists").document(today).get()

    if not stock_doc.exists:
        return {"stocks": []}

    return {"stocks": stock_doc.to_dict().get("stocks", [])}
