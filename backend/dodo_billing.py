import base64
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.request


PRODUCT_ENV_MAP = {
    ("starter", "monthly"): "DODO_PRODUCT_STARTER_MONTHLY",
    ("starter", "yearly"): "DODO_PRODUCT_STARTER_YEARLY",
    ("pro", "monthly"): "DODO_PRODUCT_PRO_MONTHLY",
    ("pro", "yearly"): "DODO_PRODUCT_PRO_YEARLY",
    ("business", "monthly"): "DODO_PRODUCT_BUSINESS_MONTHLY",
    ("business", "yearly"): "DODO_PRODUCT_BUSINESS_YEARLY",
}

USD_CENTS_MAP = {
    ("starter", "monthly"): 500,
    ("starter", "yearly"): 4800,
    ("pro", "monthly"): 1200,
    ("pro", "yearly"): 11500,
    ("business", "monthly"): 3900,
    ("business", "yearly"): 37400,
}


def get_dodo_api_key() -> str:
    return (
        os.getenv("DODO_PAYMENTS_API_KEY", "").strip()
        or os.getenv("DODO_API_KEY", "").strip()
    )


def get_dodo_webhook_key() -> str:
    return (
        os.getenv("DODO_PAYMENTS_WEBHOOK_KEY", "").strip()
        or os.getenv("DODO_WEBHOOK_SECRET", "").strip()
    )


def get_dodo_base_url() -> str:
    explicit = os.getenv("DODO_PAYMENTS_BASE_URL", "").strip().rstrip("/")
    if explicit:
        return explicit
    api_key = get_dodo_api_key()
    env_flag = os.getenv("DODO_ENV", "").strip().lower()
    if env_flag == "test" or api_key.startswith("dodo_test_"):
        return "https://test.dodopayments.com"
    return "https://live.dodopayments.com"


def get_dodo_product_id(plan: str, billing_cycle: str = "monthly") -> str:
    env_name = PRODUCT_ENV_MAP.get((plan, billing_cycle))
    if not env_name:
        return ""
    val = os.getenv(env_name, "").strip()
    if not val and billing_cycle == "yearly":
        # Graceful fallback if only monthly product IDs are configured
        fallback_env = PRODUCT_ENV_MAP.get((plan, "monthly"))
        if fallback_env:
            val = os.getenv(fallback_env, "").strip()
    return val


def is_dodo_configured() -> bool:
    if not get_dodo_api_key():
        return False
    return any(bool(os.getenv(env_name, "").strip()) for env_name in PRODUCT_ENV_MAP.values())


def create_dodo_checkout_session(
    user_id: int,
    user_email: str,
    user_name: str,
    plan: str,
    billing_cycle: str,
    return_url: str,
    coupon_code: str | None = None
) -> dict:
    api_key = get_dodo_api_key()
    if not api_key:
        raise ValueError("International checkout is not configured yet.")

    product_id = get_dodo_product_id(plan, billing_cycle)
    if not product_id:
        raise ValueError(f"Dodo Payments product ID is not configured for {plan} ({billing_cycle}).")

    duration_days = 365 if billing_cycle == "yearly" else 30
    payload = {
        "product_cart": [{"product_id": product_id, "quantity": 1}],
        "customer": {
            "email": user_email,
            "name": (user_name or "StatementFlow User").strip()[:100]
        },
        "return_url": return_url,
        "metadata": {
            "user_id": str(user_id),
            "plan": plan,
            "billing_cycle": billing_cycle,
            "duration_days": str(duration_days),
            "coupon_code": (coupon_code or "").strip().upper()
        }
    }
    if coupon_code and coupon_code.strip():
        payload["discount_codes"] = [coupon_code.strip().upper()]

    url = get_dodo_base_url() + "/checkouts"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "StatementFlow/1.0"
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="ignore")[:240]
        raise ValueError(f"International checkout error ({exc.code}): {err_body}")
    except Exception:
        raise ValueError("Could not reach international payment gateway. Please try again.")

    checkout_url = data.get("checkout_url") or ""
    session_id = data.get("session_id") or ""
    if not checkout_url:
        raise ValueError("International checkout did not return a payment URL.")

    return {
        "session_id": session_id,
        "checkout_url": checkout_url,
        "provider": "dodo",
        "plan": plan,
        "billing_cycle": billing_cycle,
        "duration_days": duration_days
    }


def verify_dodo_webhook_signature(
    raw_body: bytes,
    webhook_id: str,
    webhook_timestamp: str,
    webhook_signature: str,
    secret: str | None = None
) -> bool:
    wh_secret = (secret if secret is not None else get_dodo_webhook_key()).strip()
    if not wh_secret or not webhook_id or not webhook_timestamp or not webhook_signature:
        return False

    try:
        ts_int = int(webhook_timestamp)
    except ValueError:
        return False
    if abs(int(time.time()) - ts_int) > 300:
        return False

    raw_secret = wh_secret[len("whsec_"):] if wh_secret.startswith("whsec_") else wh_secret
    try:
        signing_key = base64.b64decode(raw_secret)
    except Exception:
        return False

    signed_content = f"{webhook_id}.{webhook_timestamp}.{raw_body.decode('utf-8')}".encode("utf-8")
    expected_sig = base64.b64encode(
        hmac.new(signing_key, signed_content, hashlib.sha256).digest()
    ).decode("ascii")

    for token in webhook_signature.strip().split():
        parts = token.split(",", 1)
        if len(parts) == 2 and parts[0] == "v1":
            if hmac.compare_digest(parts[1], expected_sig):
                return True
    return False
