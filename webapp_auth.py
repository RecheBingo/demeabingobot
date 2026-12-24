import os
import json
import hmac
import hashlib
import time
from urllib.parse import parse_qsl


def verify_telegram_init_data(init_data: str):
    token = os.getenv("BOT_TOKEN")
    if not token or not init_data:
        return None

    try:
        pairs = parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)

        if len(data) != len(pairs):
            return None

        received_hash = data.pop("hash", None)
        if not received_hash:
            return None

        check_string = "\n".join(
            f"{key}={value}" for key, value in sorted(data.items())
        )

        secret_key = hmac.new(
            b"WebAppData",
            token.encode(),
            hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            secret_key,
            check_string.encode(),
            hashlib.sha256
        ).hexdigest()

        if not hmac.compare_digest(calculated_hash, received_hash):
            return None

        auth_date = int(data.get("auth_date", "0"))
        now = int(time.time())

        if auth_date <= 0 or auth_date > now + 30:
            return None

        if now - auth_date > 86400:
            return None

        user = json.loads(data.get("user", "{}"))

        if not isinstance(user, dict) or not user.get("id"):
            return None

        return user

    except (ValueError, TypeError, json.JSONDecodeError):
        return None
